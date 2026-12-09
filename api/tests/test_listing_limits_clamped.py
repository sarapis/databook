"""Every public listing bounds the caller's page size before SQL or a division.

⚠⚠ THE DEFECT (Alix's full review 2026-11-10, M14): `/oce/vendors`,
`/oce/contracts`, `/oce/solicitations`, `/oce/agencies` and the three legacy
`/oce/digital-reform/{vendors,contracts,expiring}` took `limit` straight from
the query string. `limit=0` divided by zero at `math.ceil(total / limit)` or
`(total + limit - 1) // limit` (a 500 to any anonymous client), and
`limit=10**7` asked Postgres for the whole table in one response.
`_query_transactions` divided `offset // limit` unguarded. `/ingestion-log`
passed a negative LIMIT to Postgres, and the eleven `/get/notices/*/{year}`
routes were `SELECT … FROM crol` for a year with no LIMIT at all.

These tests call the handlers with `limit=0` and `limit=10**7`, and check the
LIMIT that actually reaches SQL.
"""
import ast
import asyncio
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402
from routers import oce  # noqa: E402

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Every handler that takes a caller's `limit` and pages with it.
CLAMPED = {
    "list_vendors": oce._LIST_LIMIT_MAX,
    "list_contracts": oce._LIST_LIMIT_MAX,
    "list_solicitations": oce._LIST_LIMIT_MAX,
    "get_digital_vendors": oce._LIST_LIMIT_MAX,
    "get_digital_contracts": oce._LIST_LIMIT_MAX,
    "get_expiring_digital_contracts": oce._LIST_LIMIT_MAX,
    "list_agencies": oce._LIST_LIMIT_MAX,
    "list_transactions": oce._TRANSACTIONS_LIMIT_MAX,
    "_query_transactions": oce._TRANSACTIONS_LIMIT_MAX,
}


@pytest.mark.parametrize("raw,want", [
    (0, 1), (-7, 1), (1, 1), (50, 50), (10 ** 7, oce._LIST_LIMIT_MAX),
    ("25", 25), ("abc", 1), (None, 1),
])
def test_the_clamp_bounds_any_page_size(raw, want):
    assert oce._clamp_limit(raw) == want


def test_no_ceiling_cuts_a_page_size_databook_itself_asks_for():
    # The app's /oce/agencies asks for 50; every other caller takes the default
    # (50, or 25 on the legacy digital-reform endpoints); transactions ask ≤ 10.
    assert oce._LIST_LIMIT_MAX >= 50 and oce._TRANSACTIONS_LIMIT_MAX >= 10


def _fn(name):
    tree = ast.parse(open(os.path.join(API, "routers", "oce.py"), encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"{name} is gone from oce.py: update CLAMPED")


@pytest.mark.parametrize("name", sorted(CLAMPED))
def test_every_paged_handler_clamps_limit_before_it_uses_it(name):
    """The first statement that reads `limit` is `limit = _clamp_limit(limit…)`."""
    fn = _fn(name)
    for stmt in fn.body:
        if isinstance(stmt, ast.Expr) and isinstance(getattr(stmt, "value", None), ast.Constant):
            continue  # docstring
        reads = [n for n in ast.walk(stmt) if isinstance(n, ast.Name) and n.id == "limit"]
        if not reads:
            continue
        ok = (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
              and getattr(stmt.targets[0], "id", None) == "limit"
              and isinstance(stmt.value, ast.Call)
              and getattr(stmt.value.func, "id", None) == "_clamp_limit")
        assert ok, f"{name} reads `limit` at line {stmt.lineno} before clamping it"
        return
    raise AssertionError(f"{name} never reads limit")


# ── the handlers, executed ────────────────────────────────────────────────────

class _Recorder:
    """A Postgres stand-in: counts answer 5, every other query one generic row."""

    def __init__(self):
        self.calls = []

    async def select_safe(self, sql, dd=[]):
        self.calls.append((sql, list(dd)))
        if "count(" in sql.lower():
            return [{"c": 5, "count": 5, "total": 5, "n": 5}]
        return []


@pytest.fixture
def db(monkeypatch):
    rec = _Recorder()
    monkeypatch.setattr(oce, "PostgresModelAsync", rec)

    async def passthrough(_db, rows, *a, **k):
        return rows
    monkeypatch.setattr(oce.agencyalias, "group_by_org", passthrough)
    return rec


class _Resp:
    def __init__(self):
        self.headers = {}


def _bound_limits(calls):
    """Every integer the handler bound or spliced as a LIMIT."""
    out = []
    for sql, params in calls:
        up = sql.upper()
        if "LIMIT" not in up:
            continue
        out += [p for p in params if isinstance(p, int)]
        tail = up.split("LIMIT")[-1].split()
        if tail and tail[0].isdigit():
            out.append(int(tail[0]))
    return out


@pytest.mark.parametrize("limit,rows,pages", [(0, 1, 600), (-3, 1, 600),
                                              (10 ** 7, oce._LIST_LIMIT_MAX, 2)])
def test_the_agency_list_pages_by_a_bounded_size(monkeypatch, limit, rows, pages):
    """The agency list pages in Python after the merge: the slice is what's bounded."""
    calls = []

    async def select_safe(sql, dd=[]):
        calls.append(sql)
        if len(calls) == 1:
            return [{"name": f"A{i}", "total_value": i, "spellings": [f"A{i}"]} for i in range(600)]
        return []

    async def passthrough(_db, rows, *a, **k):
        return rows
    monkeypatch.setattr(oce.PostgresModelAsync, "select_safe", select_safe, raising=False)
    monkeypatch.setattr(oce.agencyalias, "group_by_org", passthrough)
    out = asyncio.run(oce.list_agencies(limit=limit))
    assert len(out["agencies"]) == rows and out["pages"] == pages


@pytest.mark.parametrize("limit", [0, 10 ** 7])
def test_the_vendor_list_never_divides_by_zero_or_reads_the_table(db, limit):
    with patch.object(oce, "_get_contract_spend_map", new=AsyncMock(return_value={})):
        out = asyncio.run(oce.list_vendors(limit=limit))
    assert out["pages"] >= 0
    assert max(_bound_limits(db.calls)) <= oce._LIST_LIMIT_MAX


@pytest.mark.parametrize("limit", [0, 10 ** 7])
def test_the_contract_list_never_divides_by_zero_or_reads_the_table(db, limit):
    with patch.object(oce, "_get_contract_spend_map", new=AsyncMock(return_value={})), \
         patch.object(oce, "_attach_contract_meta", new=AsyncMock()):
        out = asyncio.run(oce.list_contracts(response=_Resp(), limit=limit))
    assert out["pages"] >= 0
    assert max(_bound_limits(db.calls)) <= oce._LIST_LIMIT_MAX


@pytest.mark.parametrize("limit", [0, 10 ** 7])
def test_the_solicitation_list_never_divides_by_zero_or_reads_the_table(db, limit):
    out = asyncio.run(oce.list_solicitations(limit=limit))
    assert out["pages"] >= 0
    assert max(_bound_limits(db.calls)) <= oce._LIST_LIMIT_MAX


# ── main.py: /ingestion-log and the year-of-notices routes ────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("limit,want", [(0, 1), (-1, 1), (10 ** 7, 1000), (100, 100)])
async def test_the_ingestion_log_bounds_its_limit(client, limit, want):
    seen = []

    async def fake(sql, params=()):
        seen.append(list(params))
        return {"rows": []}
    with patch.object(main, "select", new=AsyncMock(side_effect=fake)):
        resp = await client.get(f"/ingestion-log?limit={limit}")
    assert resp.status_code == 200
    assert seen == [[want]]


YEAR_ROUTES = ["all", "changeofpersonnel", "publichearings", "meetings", "contractawards",
               "specialmaterials", "agencyrules", "propertydisposition", "courtnotices",
               "procurement", "events"]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", YEAR_ROUTES)
async def test_a_year_of_notices_is_bounded_newest_first(client, route):
    seen = []

    async def fake(sql, params=()):
        seen.append(sql)
        return {"rows": []}
    with patch.object(main, "select", new=AsyncMock(side_effect=fake)):
        resp = await client.get(f"/get/notices/{route}/2025")
    assert resp.status_code == 200
    sql = seen[0]
    assert sql.rstrip().endswith(f"LIMIT {main._YEAR_NOTICES_CAP}"), sql[-120:]
    # Newest first, ending in ctid: if the ceiling is ever reached, the OLDEST
    # rows drop out, and the same ones every time.
    assert "DESC NULLS LAST" in sql and "ctid LIMIT" in sql
    # A year is ~44,000 rows and the page loads it whole: the ceiling stays well above.
    assert main._YEAR_NOTICES_CAP >= 2 * 44_000
