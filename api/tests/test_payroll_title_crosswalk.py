"""Payroll by title (WHERE-I-WORK-PLAN §6 step 4): a payroll title STRING -> title code crosswalk.

Payroll (k397-673e) has no title code and its strings are not the Civil List's. The rules are
modules/payrolltitles.py (loaded by path: conftest replaces `modules` with a MagicMock), the
evidence and tables build_payroll_title_crosswalk.py, the figures routers/title_payroll.py.

Measured on prod 2026-12-02 (dry run, FY2026 x Civil List 2025): 3,128 (string, org) cases
confirmed, 1,917 in review, 184 unmatched (DOE pedagogical and election workers: not on the
Civil List). 10251 at DOT, 13632 at DSS and 70210 at NYPD each confirm by the same people
(99.7%, 97%, 99.3% of their matched people hold the one code).
"""
import asyncio
import importlib.util
import os
import sys
import types

import pytest

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel, stubs=None):
    stubs = stubs or {}
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


pt = _load("_payrolltitles_under_test", "modules/payrolltitles.py")


def _src(rel):
    return open(os.path.join(API, rel), encoding="utf-8").read()


# ── the text rules ──────────────────────────────────────────────────────────

DESCS = [("10251", "CLERICAL ASSOCIATE"), ("10252", "CLERICAL ASSOCIATE"),
         ("13632", "COMPUTER SPECIALIST (SOFTWARE)"), ("13631", "COMPUTER SPECIALIST (OPERATIONS)"),
         ("70210", "POLICE OFFICER"), ("22122", "CIVIL ENGINEER"),
         ("90698", "CITY PARK WORKER & GARDENER"),
         ("10050", "ADMINISTRATIVE PUBLIC INFORMATION SPECIALIST")]


def test_clean_and_norm_fold_case_space_and_punctuation():
    assert pt.clean("  police   officer ") == "POLICE OFFICER"
    assert pt.norm("City Park Worker & Gardener") == "CITY PARK WORKER AND GARDENER"
    assert pt.norm("COMPUTER SPECIALIST (SOFTWARE)") == "COMPUTER SPECIALIST SOFTWARE"


def test_text_candidates_take_the_first_rule_that_finds_a_code():
    idx = pt.TextIndex(DESCS)
    assert idx.candidates("police officer") == ("exact", ("70210",))
    assert idx.candidates("CITY PARK WORKER AND GARDENER") == ("normalized", ("90698",))
    # payroll truncates long titles mid-word
    assert idx.candidates("ADMINISTRATIVE PUBLIC INFORMATION SP") == ("prefix", ("10050",))
    # a short string is the start of many titles: never a prefix candidate
    assert idx.candidates("COMPUTER") == (None, ())
    # one description, two codes: both are named, so neither can be chosen by the text
    assert idx.candidates("CLERICAL ASSOCIATE") == ("exact", ("10251", "10252"))
    assert idx.candidates("") == (None, ())


# ── the decision: never guessed ─────────────────────────────────────────────

def test_the_same_people_confirm_a_string_whose_text_names_no_code():
    # "COMPUTER SPECIALIST" at DSS, measured: 234 of 241 matched people hold 13632, of 258
    v = pt.decide(258, {"13632": 234, "13622": 4, "13631": 2, "95710": 1}, None, ())
    assert (v["status"], v["method"], v["title_code"]) == ("confirmed", "people", "13632")
    v = pt.decide(24338, {"70210": 18541, "60817": 31}, "exact", ("70210",))
    assert (v["status"], v["method"], v["title_code"]) == ("confirmed", "exact+people", "70210")


def test_people_split_between_codes_go_to_review_even_with_an_exact_string():
    # Park Supervisor, measured: 286 of 467 matched people in one code
    v = pt.decide(520, {"81111": 286, "81112": 181}, "exact", ("81111",))
    assert v["status"] == "review" and "split" in v["reason"]


def test_an_ambiguous_string_is_never_confirmed():
    for counts in ({}, {"10251": 1}):
        v = pt.decide(3, counts, "exact", ("10251", "10252"))
        assert v["status"] == "review" and v["title_code"] is None, counts
    v = pt.decide(3, {}, "normalized", ("1", "2"))
    assert v["status"] == "review"
    # a prefix alone is weak evidence: its candidate is shown, never confirmed
    v = pt.decide(40, {}, "prefix", ("10050",))
    assert (v["status"], v["title_code"]) == ("review", "10050")


def test_few_matched_people_who_disagree_with_the_text_hold_it_for_review():
    v = pt.decide(4, {"10173": 0, "99999": 1}, "exact", ("10173",))
    assert v["status"] == "review"
    v = pt.decide(4, {"10173": 3}, "exact", ("10173",))
    assert (v["status"], v["method"]) == ("confirmed", "exact")


def test_a_matched_minority_does_not_confirm_without_the_text():
    # Adjunct Lecturer at CUNY, measured: 1,379 of 2,869 people matched (under MIN_COVERAGE)
    v = pt.decide(2869, {"04294": 1300, "04295": 79}, None, ())
    assert v["status"] == "review"
    v = pt.decide(1, {"04294": 1}, None, ())
    assert v["status"] == "review"
    v = pt.decide(10, {}, None, ())
    assert v["status"] == "unmatched" and v["title_code"] is None


def test_every_verdict_is_a_known_status():
    cases = [(258, {"13632": 234}, None, ()), (3, {}, "exact", ("a", "b")), (9, {}, None, ()),
             (9, {}, "exact", ("a",)), (40, {}, "prefix", ("a",)), (500, {"a": 250, "b": 250}, None, ())]
    for c in cases:
        assert pt.decide(*c)["status"] in pt.STATUSES


# ── the figures: confirmed only, and the minimum cell ───────────────────────

ROW = {"fiscal_year": 2026, "cl_year": 2025, "built_at": "t", "people": 330,
       "median_annual_base": 53479, "annual_records": 320, "regular": 15538962.28,
       "overtime": 2162255.78, "other": 738620.02, "total_pay": 18439838.08, "strings": 1,
       "cl_people": 307, "cl_covered": 284}


def test_no_confirmed_mapping_is_not_available_and_says_how_many_are_in_review():
    got = pt.figures(None, title_code="13632", org_id="170010069", in_review=3)
    assert got == {"available": False, "reason": "no confirmed payroll title",
                   "title_code": "13632", "org_id": "170010069", "in_review": 3}


def test_under_ten_people_returns_no_figures_and_no_count():
    assert pt.MIN_CELL == 10
    for n in (1, 9):
        got = pt.figures({**ROW, "people": n}, title_code="10251")
        assert got["available"] is False and "fewer than 10" in got["reason"]
        for k in ("people", "median_annual_base", "overtime", "regular", "total_pay", "coverage", "annual_records"):
            assert k not in got, k
    got = pt.figures({**ROW, "people": 10}, title_code="10251")
    assert got["available"] is True and got["people"] == 10


def test_the_figures_carry_as_of_and_coverage():
    got = pt.figures(ROW, title_code="10251", org_id="170010841")
    assert got["as_of"] == {"fiscal_year": 2026, "civil_list_year": 2025, "built_at": "t"}
    assert got["coverage"]["civil_list_people"] == 307 and got["coverage"]["covered_people"] == 284
    assert abs(got["coverage"]["share"] - 284 / 307) < 1e-9
    assert got["overtime"] == 2162255.78 and got["median_annual_base"] == 53479.0


# ── the build ───────────────────────────────────────────────────────────────

class _Rec(dict):
    pass


def _builder():
    wf = types.ModuleType("build_org_workforce")
    wf.PAYROLL_NUMBER_SQL, wf._BY_NUMBER, wf._ORG, wf._PERSON = "PNUM", "", "d.org", "d.pk"
    wf._num = lambda c: c
    return _load("_ptx_builder_under_test", "build_payroll_title_crosswalk.py",
                 {"build_org_workforce": wf, "payrolltitles": pt})


bx = _builder()


def test_the_crosswalk_rows_come_from_the_rules_and_never_from_a_guess():
    evidence = [{"title": "COMPUTER SPECIALIST", "org_id": "170010069", "people": 258, "records": 260, "total_pay": 1},
                {"title": "CLERICAL ASSOCIATE", "org_id": "1", "people": 3, "records": 3, "total_pay": 1}]
    codes = [{"title": "COMPUTER SPECIALIST", "org_id": "170010069", "code": "13632", "n": 234},
             {"title": "COMPUTER SPECIALIST", "org_id": "170010069", "code": "13622", "n": 4}]
    rows = {(r["title"], r["org_id"]): r for r in bx.evaluate(evidence, codes, DESCS)}
    assert rows[("COMPUTER SPECIALIST", "170010069")]["status"] == "confirmed"
    assert rows[("COMPUTER SPECIALIST", "170010069")]["title_code"] == "13632"
    assert rows[("CLERICAL ASSOCIATE", "1")]["status"] == "review"


def test_the_figures_read_confirmed_rows_only_and_people_are_matched_on_unique_names():
    roll = bx.pay_rollup_sql(2026, 2025)
    assert "WHERE status = 'confirmed'" in roll
    assert "GROUPING SETS ((title_code, org_id), (title_code))" in roll
    assert "'per annum'" in bx.pay_sql(2026).lower()
    # a name shared by two people on either side is evidence of nothing
    assert "HAVING count(*) = 1" in bx.MATCH_SQL and "HAVING count(DISTINCT pk) = 1" in bx.MATCH_SQL
    # the agency's code on both sides, not its published name
    assert "Payroll Number" in bx._PAY_AG and "AGENCY CODE" in bx._CL_AG


class _Conn:
    def __init__(self, confirmed=1, live=None):
        self.confirmed, self.live, self.run = confirmed, live, []

    def transaction(self):
        conn = self

        class _T:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, et, e, tb):
                conn.rolled_back = et is not None
                return False
        return _T()

    async def execute(self, sql, *a):
        self.run.append(sql)

    async def fetchval(self, sql, *a):
        if "to_regclass" in sql:
            name = a[0].split(".", 1)[1]
            return name in ("payrolldata", "civillist") or (self.live is not None and name == bx.CROSSWALK)
        if "Fiscal Year" in sql:
            return 2026
        if "CALENDAR YEAR" in sql:
            return 2025
        if "WHERE status = 'confirmed'" in sql:
            return self.live
        if f"FROM {bx.PAY}_new" in sql:
            return 5 if self.confirmed else 0
        return 0

    async def fetchrow(self, sql, *a):
        return _Rec(codes=1, codes_with_figures=1, cl_covered=1, cl_people=2, cl_codes=1)

    async def fetch(self, sql, *a):
        if sql == bx.EVIDENCE_SQL:
            return [_Rec(title="POLICE OFFICER", org_id="56", people=20 if self.confirmed else 0,
                         records=20, total_pay=1)]
        if sql == bx.CODES_SQL:
            return [_Rec(title="POLICE OFFICER", org_id="56", code="70210", n=18)] if self.confirmed else []
        if "wegov-service-title-desc" in sql:
            return [_Rec(code="99999", d="SOMETHING ELSE")]
        return []

    async def copy_records_to_table(self, *a, **k):
        self.copied = k["records"]


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_a_dry_run_rolls_back_and_swaps_nothing():
    c = _Conn()
    res = _run(bx.build(c))
    assert res["status"] == "dry-run" and c.rolled_back
    assert not any("RENAME" in s for s in c.run)


def test_a_build_that_confirms_nothing_fails():
    c = _Conn(confirmed=0)
    res = _run(bx.build(c, apply=True))
    assert res["status"] == "fail" and "confirmed 0" in res["error"] and c.rolled_back
    assert not any("RENAME" in s for s in c.run)


def test_a_build_confirming_under_half_the_live_table_is_refused():
    c = _Conn(live=10)
    res = _run(bx.build(c, apply=True))
    assert res["status"] == "fail" and "refusing swap" in res["error"]


def test_an_applied_build_swaps_both_and_ensures_the_declared_indexes(monkeypatch):
    seen = []
    ds = types.ModuleType("data_scheduler")

    async def recreate(conn, t):
        seen.append(t)
        return []
    ds.recreate_table_indexes = recreate
    monkeypatch.setitem(sys.modules, "data_scheduler", ds)
    c = _Conn()
    res = _run(bx.build(c, apply=True))
    assert res["status"] == "ok"
    assert sum("RENAME" in s for s in c.run) == 2
    assert seen == [bx.CROSSWALK, bx.PAY]


def test_the_indexes_are_declared_and_the_build_runs_after_each_load():
    ds = _src("data_scheduler.py")
    assert '"payroll_title_pay": [("idx_payroll_title_pay_code_org", "title_code, org_id")]' in ds
    assert '"payroll_title_crosswalk": [("idx_payroll_title_crosswalk_code", "title_code, status")]' in ds
    for t in ("payrolldata", "civillist"):
        assert f'POST_INGEST_HOOKS.setdefault("{t}", []).append(rebuild_payroll_title_crosswalk_hook)' in ds
    # the endpoint's two reads are what the indexes serve
    assert "title_code = $1" in pt.pay_row_sql() and "title_code = $1" in pt.in_review_sql()


# ── the endpoint ────────────────────────────────────────────────────────────

class _Undefined(Exception):
    pass


def _router(select_safe):
    pg = types.ModuleType("postgrex")
    pg.PostgresModelAsync = types.SimpleNamespace(select_safe=select_safe)
    errfmt = types.ModuleType("modules.errfmt")
    errfmt.exc_str = lambda e: f"{type(e).__name__}: {e}"
    apg = types.ModuleType("asyncpg")
    apg.exceptions = types.SimpleNamespace(UndefinedTableError=_Undefined)
    return _load("_title_payroll_under_test", "routers/title_payroll.py",
                 {"postgrex": pg, "modules.errfmt": errfmt, "asyncpg": apg, "payrolltitles": pt})


def test_the_endpoint_pads_the_code_and_reads_one_org_or_the_city():
    seen = []

    async def sel(sql, params):
        seen.append(params)
        return [{"n": 2}] if "count(*)" in sql else [dict(ROW)]
    r = _router(sel)
    got = _run(r.get_title_payroll("4905", org=170010841))
    assert seen[0] == ["04905", "170010841"] and got["available"] and got["org_id"] == "170010841"
    got = _run(r.get_title_payroll("70210", org=None))
    assert seen[-1] == ["70210", None] and "org_id" not in got and got["in_review"] == 2


def test_the_endpoint_degrades_without_tables_and_fails_closed_otherwise():
    async def missing(sql, params):
        raise _Undefined("no table")
    got = _run(_router(missing).get_title_payroll("70210", org=None))
    assert got == {"available": False, "reason": "not built", "title_code": "70210"}

    async def broken(sql, params):
        raise RuntimeError("boom")
    got = _run(_router(broken).get_title_payroll("70210", org=None))
    assert got.status_code == 503 and got.headers["cache-control"] == "no-store"


def test_the_router_is_included_before_mains_catch_all_title_table_route():
    main = _src("main.py")
    assert main.index("app.include_router(title_payroll_router)") < main.index("@app.get('/get/titles/{id}/{tbl}'")
