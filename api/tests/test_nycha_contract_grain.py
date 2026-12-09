"""The NYCHA contract list reads a grain built ONCE per source file (performance, 2026-12-01).

Every page, sort and search used to rebuild the 251k-contract grain from the 16.9M-row feed
plus the crosswalk join, twice: 3.4-4.4s at the origin. The grain is now written once to a
small Parquet named by both source files' mtimes. These tests hold it to the same answers as
the inline grain, and to rebuilding when either source changes.
"""
import os
import time

import pytest

duckdb = pytest.importorskip("duckdb")

COLS = ("contract_id, vendor, purpose, responsibility_center, award_method, contract_type, "
        "industry, funding_source, pin, start_date, end_date, number_of_releases, "
        "contract_original_amount, contract_current_amount, contract_invoiced_amount, fiscal_year")


def _lake(tmp_path, vendors=("ACME", "BETA", "SETTLEMENT HOUSE", "GAMMA")):
    (tmp_path / "nycha_contracts").mkdir(exist_ok=True)
    rows = []
    for i, v in enumerate(vendors):
        cid = f"C{i}"
        for fy in ("2023", "2024"):         # each contract on two FY line rows
            amt = 4950.0 if i % 2 else 1000.0 * (i + 1)     # ties on the sort column
            rows.append(f"('{cid}','{v}','purpose {i}','rc','m','t','i','f','PIN{i}','2023-01-01',"
                        f"'2025-01-01',{i},{amt},{amt},{amt / 2},'{fy}')")
    con = duckdb.connect()
    con.execute(f"CREATE TABLE c AS SELECT * FROM (VALUES {','.join(rows)}) t({COLS})")
    con.execute(f"COPY c TO '{tmp_path}/nycha_contracts/nycha_contracts.parquet' (FORMAT PARQUET)")
    con.execute("CREATE TABLE x AS SELECT * FROM (VALUES ('ACME', 'VC001')) t(nycha_vendor_name, passport_supplier_id)")
    con.execute(f"COPY x TO '{tmp_path}/nycha_vendor_crosswalk.parquet' (FORMAT PARQUET)")
    con.close()


@pytest.fixture
def nycha(tmp_path, monkeypatch):
    from routers import nycha as mod
    grains = tmp_path / "grains"
    grains.mkdir()
    _lake(tmp_path)
    monkeypatch.setattr(mod, "_BASE", str(tmp_path))
    monkeypatch.setattr(mod, "_GRAIN_DIR", str(grains))
    return mod, grains


CASES = [(None, "current", "desc", 1, 2), (None, "current", "desc", 2, 2), (None, "original", "asc", 1, 3),
         ("settlement", "current", "desc", 1, 25), ("C1", "current", "desc", 1, 25), ("nobody", "current", "desc", 1, 25)]


@pytest.mark.parametrize("q,sort,order,page,limit", CASES)
def test_the_cached_grain_answers_exactly_as_the_inline_grain(nycha, monkeypatch, q, sort, order, page, limit):
    mod, grains = nycha
    cached = mod._query_contracts_list(None, q, sort, order, page, limit)
    assert any(f.startswith("nycha_contract_grain-") for f in os.listdir(grains)), 'the grain file was not built'
    monkeypatch.setattr(mod, "_grain_src", lambda: None)            # the inline path, as before
    inline = mod._query_contracts_list(None, q, sort, order, page, limit)
    assert cached == inline
    assert cached["total"] == {None: 4, "settlement": 1, "C1": 1, "nobody": 0}[q]


def test_the_export_agrees_too(nycha, monkeypatch):
    mod, _ = nycha
    cached = mod._query_contracts_export(None, None, "current", "desc")
    monkeypatch.setattr(mod, "_grain_src", lambda: None)
    assert cached == mod._query_contracts_export(None, None, "current", "desc")


def test_vendor_id_comes_through_the_crosswalk(nycha):
    mod, _ = nycha
    rows = {r["vendor"]: r for r in mod._query_contracts_list(None, None, "current", "desc", 1, 25)["data"]}
    assert rows["ACME"]["vendor_id"] == "VC001" and rows["BETA"]["vendor_id"] is None


def test_a_fiscal_year_keeps_its_own_grain(nycha, monkeypatch):
    mod, grains = nycha
    called = []
    monkeypatch.setattr(mod, "_grain_src", lambda: called.append(1))
    out = mod._query_contracts_list(2024, None, "current", "desc", 1, 25)
    assert out["total"] == 4 and not called, 'a FY filter must not read the all-years grain'


def test_a_refreshed_source_builds_a_new_grain_and_drops_the_old(nycha, tmp_path):
    mod, grains = nycha
    assert mod._query_contracts_list(None, None, "current", "desc", 1, 25)["total"] == 4
    before = set(os.listdir(grains))
    time.sleep(1.1)                                      # mtimes are whole seconds in the name
    _lake(tmp_path, vendors=("ACME", "BETA", "SETTLEMENT HOUSE", "GAMMA", "DELTA"))
    assert mod._query_contracts_list(None, None, "current", "desc", 1, 25)["total"] == 5
    after = set(os.listdir(grains))
    assert len(after) == 1 and after != before, after


def test_an_s3_base_reads_inline(monkeypatch):
    from routers import nycha as mod
    monkeypatch.setattr(mod, "_BASE", "https://example.invalid/bucket")
    assert mod._grain_src() is None


@pytest.mark.parametrize("q,page,limit,total,n", [
    (None, 1, 3, 4, 3), (None, 2, 3, 4, 1),       # the count rides on the page's rows
    (None, 3, 3, 4, 0),                            # a page past the end still says how many
    ("settlement", 1, 25, 1, 1), ("nobody", 1, 25, 0, 0)])
@pytest.mark.parametrize("fy", [None, 2024])       # the cached grain and the per-year inline one
def test_one_scan_gives_the_page_and_the_whole_count(nycha, q, page, limit, total, n, fy):
    """#1516: the page and its match count come from one query (`count(*) OVER ()`)."""
    mod, _ = nycha
    out = mod._query_contracts_list(fy, q, "current", "desc", page, limit)
    assert out["total"] == total and len(out["data"]) == n
    assert all("_total" not in r for r in out["data"])
    assert out["pages"] == -(-total // limit)


@pytest.mark.parametrize("q,page,scans", [("nobody", 1, 1), ("settlement", 1, 1), (None, 9, 2)])
def test_a_search_scans_once_unless_it_pages_past_the_end(nycha, monkeypatch, q, page, scans):
    """An empty first page is an empty set: only a page PAST the end needs its own count."""
    mod, _ = nycha
    mod._query_contracts_list(None, None, "current", "desc", 1, 25)     # build the grain first
    real, seen = mod._con, []

    class Spy:
        def __init__(self, c): self.c = c
        def execute(self, sql, *a):
            seen.append(sql); return self.c.execute(sql, *a)
        def __getattr__(self, n): return getattr(self.c, n)
    monkeypatch.setattr(mod, "_con", lambda: Spy(real()))
    out = mod._query_contracts_list(None, q, "current", "desc", page, 3)
    assert len(seen) == scans, seen
    assert out["total"] == {"nobody": 0, "settlement": 1, None: 4}[q]
