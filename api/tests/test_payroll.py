"""The Payroll page's router reads NYC Open Data's Citywide Payroll, never Checkbook.

⚠⚠ THE DEFECT (measured 2026-10-27). The page read Checkbook's payroll, which reports
uniformed overtime as $0 and files it under other pay: FY2025 NYPD overtime $145M
there against $1.09B in Open Data, citywide $795M against $2.92B. The owner chose
Open Data, which the org Workforce tab and the MCP salary tools already read, so the
site has one payroll. routers/payroll.py now reads the two tables
build_org_workforce.py builds (`payroll_fy_agency`, `payroll_fy_title`).

The router is loaded by path with stubbed `postgrex`, `modules.errfmt` and
`routers.oce` (conftest replaces `modules` with a MagicMock); `_fy_of` is the real
one, lifted from oce.py.
"""
import ast
import asyncio
import datetime
import importlib.util
import io
import os
import re
import sys
import types

import pytest

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SRC = os.path.join(API, "routers", "payroll.py")


class _UndefinedTable(Exception):
    pass


def _load(select_safe):
    """routers/payroll.py with a fake `select_safe(sql, params)`."""
    oce_src = io.open(os.path.join(API, "routers", "oce.py"), encoding="utf-8").read()
    fn = next(n for n in ast.parse(oce_src).body if isinstance(n, ast.FunctionDef) and n.name == "_fy_of")
    ns: dict = {}
    exec("import re\nfrom typing import Optional\n" + ast.unparse(fn), ns)

    oce = types.ModuleType("routers.oce"); oce._fy_of = ns["_fy_of"]
    pg = types.ModuleType("postgrex")
    pg.PostgresModelAsync = types.SimpleNamespace(select_safe=select_safe)
    errfmt = types.ModuleType("modules.errfmt"); errfmt.exc_str = lambda e: f"{type(e).__name__}: {e}"
    apg = types.ModuleType("asyncpg"); apg.exceptions = types.SimpleNamespace(UndefinedTableError=_UndefinedTable)
    stubs = {"routers.oce": oce, "postgrex": pg, "modules.errfmt": errfmt, "asyncpg": apg}
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("_payroll_under_test", SRC)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def _cur_fy(mod):
    return mod._fy_of(datetime.date.today().isoformat())


# Two complete years and the year in progress, as payroll_fy_agency would hold them.
def _fake(cur):
    years = [{"fiscal_year": cur - 2, "total_pay": 30.0e9, "ot": 2.8e9},
             {"fiscal_year": cur - 1, "total_pay": 34.6e9, "ot": 2.92e9},
             {"fiscal_year": cur, "total_pay": 6.0e9, "ot": 0.5e9}]
    seen = []

    async def select_safe(sql, params):
        seen.append((sql, params))
        if "GROUP BY fiscal_year" in sql:
            return years
        if "count(*) AS n" in sql:
            return [{"n": 2}]
        if "sum(people) AS people" in sql and "GROUP BY title" not in sql:
            return [{"total_pay": 6.01e9, "regular": 4.2e9, "ot": 1.09e9, "other": 0.72e9,
                     "people": 55411, "records": 55424, "avg_annual_base": 90000}]
        if "GROUP BY title" in sql:
            return [{"title": "POLICE OFFICER", "total_pay": 3e9, "regular": 2e9, "ot": 0.7e9,
                     "other": 0.3e9, "people": 30000, "records": 30000, "avg_annual_base": 85000}]
        return [{"org_id": "170010056", "agency_name": "POLICE DEPARTMENT", "title": "POLICE OFFICER",
                 "total_pay": 6.01e9, "regular": 4.2e9, "ot": 1.09e9, "other": 0.72e9,
                 "people": 55411, "records": 55424, "avg_annual_base": 90000}]
    return select_safe, seen


def test_the_router_reads_open_data_never_checkbook():
    src = io.open(SRC, encoding="utf-8").read()
    code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
    assert "payroll_fy_agency" in code and "payroll_fy_title" in code
    for gone in ("read_parquet", "duckdb", "payroll.parquet", "BUDGET_REVENUE_BASE"):
        assert gone not in code.split('"""', 2)[-1], f"payroll.py still reads Checkbook's lake ({gone})"
    assert 'SOURCE = "NYC Open Data Citywide Payroll (k397-673e)"' in src


def test_summary_states_total_pay_as_the_sum_and_names_regular_pay_apart():
    fake, _ = _fake(0)
    mod = _load(fake)
    cur = _cur_fy(mod)
    fake, seen = _fake(cur)
    mod = _load(fake)
    s = asyncio.run(mod._query_summary())
    assert s["available"] and s["source"].startswith("NYC Open Data")
    assert s["latest_year"] == cur - 1, "the newest COMPLETE year leads"
    t = s["totals"]
    assert t["regular"] == 4.2e9 and t["overtime"] == 1.09e9 and t["other"] == 0.72e9
    assert t["people"] == 55411 and t["avg_annual_base"] == 90000
    assert abs(t["ot_share"] - 1.09e9 / 6.01e9) < 1e-9
    assert "gross" not in t, "Regular Gross Paid is not total pay; no field may call the total `gross`"
    assert s["by_agency"][0]["org_id"] == "170010056"
    assert s["by_title"][0]["title"] == "POLICE OFFICER"
    # every money query scopes to the year it leads with
    assert all(p == [cur - 1] for sql, p in seen if "WHERE fiscal_year = $1" in sql)


def test_the_in_progress_year_is_reported_not_drawn():
    fake, _ = _fake(0)
    mod = _load(fake)
    cur = _cur_fy(mod)
    complete, partial = mod._split_years(
        [{"fiscal_year": cur - 1, "total_pay": 35.25e9, "ot": 1}, {"fiscal_year": cur, "total_pay": 6.85e9, "ot": 1}], cur)
    assert [y["year"] for y in complete] == [cur - 1]
    assert [y["year"] for y in partial] == [cur]


def test_the_total_pay_column_is_regular_plus_overtime_plus_other():
    src = io.open(os.path.join(API, "build_org_workforce.py"), encoding="utf-8").read()
    assert re.search(r"coalesce\(sum\(reg\), 0\) \+ coalesce\(sum\(ot\), 0\) \+ coalesce\(sum\(oth\), 0\), 2\) AS total_pay", src)


def test_the_finances_tables_count_every_payroll_row_not_only_mapped_ones():
    sys.path.insert(0, API)
    spec = importlib.util.spec_from_file_location("_bow2", os.path.join(API, "build_org_workforce.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert {"payroll_fy_agency", "payroll_fy_title"} <= set(mod.TABLES)
    base = mod.PAYROLL_BASE_SQL
    assert "FROM payrolldata" in base
    assert '"wegov-org-id" IS NOT NULL' not in base, \
        "an org-only filter drops unmapped agencies and the citywide total reads low"
    # the identity falls back to the payroll's own agency name
    # (its own name, or its Payroll Number's when the City left the name blank)
    assert "'agency:' || upper(coalesce(" + mod._AGENCY + ", ''))" in base
    for sql in (mod.PAYROLL_AGENCY_SQL, mod.PAYROLL_TITLE_SQL):
        assert "FROM payroll_base_tmp" in sql and "GROUP BY fy, ident" in sql
        assert "count(DISTINCT pk)" in sql


def test_an_agency_named_by_its_payroll_number_says_so_and_an_old_table_reads_false():
    """FY2026's agency names are Databook's (build_org_workforce: the City published
    none). Each agency row says so; the column is read through to_jsonb, so a table
    built before it existed answers false instead of failing the endpoint."""
    seen = []

    async def select_safe(sql, params):
        seen.append(sql)
        if "GROUP BY fiscal_year" in sql:
            return [{"fiscal_year": 2026, "total_pay": 36.4e9, "ot": 2.9e9}]
        if "count(*) AS n" in sql:
            return [{"n": 2}]
        return [{"org_id": "170010056", "agency_name": "POLICE DEPARTMENT", "total_pay": 6.2e9, "regular": 4e9,
                 "ot": 1.1e9, "other": 1.1e9, "people": 57282, "records": 57298, "named_by_number": 57298},
                {"org_id": None, "agency_name": "SOME BOARD", "total_pay": 1e6, "regular": 1e6,
                 "ot": 0, "other": 0, "people": 9, "records": 9, "named_by_number": 0}]
    mod = _load(select_safe)
    d = asyncio.run(mod._query_agencies(2026, "total_pay", "desc", 1, 50))
    assert [r["named_by_payroll_number"] for r in d["data"]] == [True, False]
    q = next(s for s in seen if "LIMIT $2 OFFSET $3" in s)
    assert "to_jsonb(a) ->> 'named_by_number'" in q and f"FROM {mod.AGENCY_TABLE} a " in q
    view = io.open(os.path.join(API, "..", "app", "resources", "views", "finances", "payroll.blade.php"), encoding="utf-8").read()
    assert "named_by_payroll_number" in view and '<x-db.provenance-mark tier="derived">' in view


def test_records_filter_takes_an_org_id_or_the_payrolls_own_name():
    fake, _ = _fake(0)
    mod = _load(fake)
    w, p = mod._records_where(2025, "officer", "170010056")
    assert "org_id = $2" in w and p == [2025, "170010056", "%officer%"]
    w, p = mod._records_where(2025, None, "POLICE DEPARTMENT")
    assert "agency_name = $2" in w and p == [2025, "POLICE DEPARTMENT"]


def test_old_checkbook_sort_keys_still_map():
    fake, _ = _fake(0)
    mod = _load(fake)
    assert mod._AGENCY_SORTS["gross"] == "total_pay" and mod._AGENCY_SORTS["base"] == "regular"
    assert mod._REC_SORTS["title"] == "title"


def test_absent_tables_answer_unavailable_never_500():
    async def boom(sql, params):
        raise _UndefinedTable('relation "payroll_fy_agency" does not exist')
    mod = _load(boom)
    assert asyncio.run(mod.payroll_summary())["available"] is False
    assert asyncio.run(mod.payroll_agencies())["available"] is False
    assert asyncio.run(mod.payroll_records())["available"] is False


@pytest.mark.asyncio
async def test_endpoints_routable(client):
    for ep in ("/oce/payroll/summary", "/oce/payroll/agencies", "/oce/payroll/records"):
        resp = await client.get(ep)
        assert resp.status_code != 404, f"{ep} missing"
        assert "available" in resp.json()
