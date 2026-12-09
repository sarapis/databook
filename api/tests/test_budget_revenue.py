"""Tests for the Budget & Revenue endpoints (routers/budget_revenue.py).

These verify routing + the schema-tolerant dormant shape (available:false before
ingestion) without needing the Parquet. The revenue-grain dedup logic is checked
as a SQL-shape unit test.
"""

import os

import pytest


@pytest.mark.asyncio
async def test_budget_summary_routable(client):
    resp = await client.get("/oce/budget/summary")
    assert resp.status_code != 404, "budget/summary endpoint is missing"
    assert resp.status_code != 422


@pytest.mark.asyncio
async def test_budget_agencies_routable(client):
    resp = await client.get("/oce/budget/agencies", params={"fiscal_year": 2025, "sort": "utilization"})
    assert resp.status_code != 404, "budget/agencies endpoint is missing"
    assert resp.status_code != 422


@pytest.mark.asyncio
async def test_revenue_summary_routable(client):
    resp = await client.get("/oce/revenue/summary")
    assert resp.status_code != 404, "revenue/summary endpoint is missing"
    assert resp.status_code != 422


@pytest.mark.asyncio
async def test_revenue_agencies_routable(client):
    resp = await client.get("/oce/revenue/agencies", params={"fiscal_year": 2025})
    assert resp.status_code != 404, "revenue/agencies endpoint is missing"
    assert resp.status_code != 422


@pytest.mark.asyncio
async def test_dormant_shape_when_no_parquet(client):
    """Before ingestion the Parquet 404s → endpoints must return available:false
    with the empty shape, never a 500."""
    from routers import budget_revenue as br
    br._avail_cache = {"ts": 0.0, "val": {}}  # force a fresh availability probe
    for path in ("/oce/budget/summary", "/oce/revenue/summary"):
        resp = await client.get(path)
        assert resp.status_code == 200, f"{path} should not error when dormant: {resp.text[:200]}"
        body = resp.json()
        assert "available" in body


def test_revenue_grain_dedup_sql_shape():
    """adopted/modified are repeated BUDGET snapshots — collapse to the line grain
    with MAX (a naive SUM over-counts ~460x). recognized is ADDITIVE actual cash
    (one row per receipt) — it must be SUM()med over the 'Collected Revenue' rows,
    NOT MAX()ed (MAX kept only the largest receipt -> ~31% of modified)."""
    from routers import budget_revenue as br
    lines = br._revenue_lines("read_parquet('x')")
    assert "MAX(adopted)" in lines and "MAX(modified)" in lines
    assert "MAX(recognized)" not in lines
    assert "SUM(CASE WHEN closing_classification_name = 'Collected Revenue'" in lines
    assert "THEN recognized" in lines
    assert "GROUP BY" in lines and "revenue_source" in lines


def test_latest_full_fy_defaults_to_closed_year():
    """Dashboards default to the latest fully-closed FY, never the in-progress or
    just-ended (still-settling) year — and never a year with no data."""
    import datetime
    from routers.budget_revenue import _latest_full_fy
    assert _latest_full_fy(None) is None
    # a year far in the past always clamps to itself (never overshoots the data)
    assert _latest_full_fy(2000) == 2000
    # with abundant data the default is a fully-closed FY: this calendar year
    # (once its FY books close ~Oct) or last year — never the in-progress one
    y = datetime.date.today().year
    assert _latest_full_fy(9999) in (y - 1, y)


# ── Finances section (2026-10-27): the unfinished year, the year picker, identity ──

def test_a_year_still_in_progress_is_reported_never_drawn(monkeypatch):
    """Budget's FY2027 read $30.9B spent against FY2026's $120.4B: a year not yet
    over, drawn as a collapse. Split by the clock, like payroll's `partial`."""
    from routers import budget_revenue as br
    monkeypatch.setattr(br, "_fy_of", lambda d: 2027)
    rows = [{"year": 2025}, {"year": 2026}, {"year": 2027}]
    complete, partial = br._split_years(rows)
    assert [r["year"] for r in complete] == [2025, 2026]
    assert [r["year"] for r in partial] == [2027]
    assert len(complete) + len(partial) == len(rows), "a year is dropped from both"


@pytest.mark.asyncio
async def test_the_summaries_take_a_fiscal_year(client, monkeypatch):
    """The picker moved only the agency table, so a page showed two years at once."""
    from routers import budget_revenue as br
    seen = []
    monkeypatch.setattr(br, "_available", lambda d: True)
    monkeypatch.setattr(br, "_CACHE", {})
    monkeypatch.setattr(br, "_query_budget_summary", lambda fy=None: seen.append(("b", fy)) or {"available": True})
    monkeypatch.setattr(br, "_query_revenue_summary", lambda fy=None: seen.append(("r", fy)) or {"available": True})
    for path in ("/oce/budget/summary", "/oce/revenue/summary"):
        assert (await client.get(path, params={"fiscal_year": 2024})).status_code == 200
    assert seen == [("b", 2024), ("r", 2024)]


@pytest.mark.asyncio
def _real_ombbudget():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "ombbudget_real_br", os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "modules", "ombbudget.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


async def test_agency_lists_merge_spellings_of_one_organisation(client, monkeypatch):
    """Checkbook files one agency under several spellings; the list names an
    organisation once (CLAUDE.md: group by identity, never the published string)."""
    from routers import budget_revenue as br
    monkeypatch.setattr(br, "_available", lambda d: True)
    monkeypatch.setattr(br, "_CACHE", {})
    monkeypatch.setattr(br, "_query_budget_agency_rows", lambda fy: (2026, [
        {"agency": "Office of Criminal Justice", "adopted": 10.0, "modified": 10.0, "committed": 9.0, "spent": 8.0},
        {"agency": "OFFICE OF CRIMINAL JUSTICE", "adopted": 5.0, "modified": 6.0, "committed": 5.0, "spent": 4.0},
        {"agency": "Debt Service", "adopted": 50.0, "modified": 50.0, "committed": 50.0, "spent": 50.0}]))
    calls = []

    async def fake_group(pg, rows, name_key, sum_keys, logger=None, label_key=None, set_keys=()):
        calls.append((name_key, tuple(sum_keys)))
        ocj = [r for r in rows if r["agency"].lower() == "office of criminal justice"]
        merged = {"agency": "Office of Criminal Justice", "org_id": 1,
                  "spellings": [r["agency"] for r in ocj], **{k: sum(r[k] for r in ocj) for k in sum_keys}}
        other = [dict(r, org_id=None, spellings=[r["agency"]]) for r in rows if r not in ocj]
        return [merged] + other

    # The router's OWN reference, never the shared `modules` mock: patching an attribute
    # on that mock leaked into later tests on CI (Python 3.14).
    import types
    async def fake_names(pg, ids, logger=None):
        return {1: "Mayor's Office of Criminal Justice"}

    async def no_omb(fy):
        return {}

    monkeypatch.setattr(br, "agencyalias", types.SimpleNamespace(group_by_org=fake_group, org_names=fake_names))
    monkeypatch.setattr(br, "ombbudget", _real_ombbudget())
    monkeypatch.setattr(br, "_omb_names", no_omb)
    body = (await client.get("/oce/budget/agencies", params={"sort": "modified"})).json()
    assert calls == [("agency", ("adopted", "modified", "committed", "spent"))]
    assert body["total"] == 2
    ocj = next(r for r in body["data"] if r["org_id"] == 1)
    assert ocj["modified"] == 16.0 and ocj["utilization"] == 12.0 / 16.0
    assert [r["agency"] for r in body["data"]] == ["Debt Service", "Office of Criminal Justice"]
    assert ocj["name"] == "Mayor's Office of Criminal Justice", "the register's name, beside the published string"
    assert next(r for r in body["data"] if r["agency"] == "Debt Service")["org_id"] is None, \
        "a budget unit that is no organisation is listed, never folded into one"
