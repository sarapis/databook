"""The budget explorer reads OMB's Expense Budget ONE PUBLICATION AT A TIME.

⚠⚠ THE TRAP (2026-10-12). `expensebudgetonnycopendata` holds every publication of the
City's expense budget, each a full snapshot: summing a fiscal year over its
Preliminary, Executive and Adopted publications made every agency about three times
too big, and the "Adopted Budget Amount" column in a year's rows is the PRIOR year's.
modules/ombbudget.py owns the rule; build_budget_stages.py totals each publication
once; routers/budget_stages.py serves the result. Measured 2026-10-27 against
Checkbook: FY2026 Adopted, PS $60.01B + OTPS $57.78B = $117.79B (Checkbook's adopted);
EEPC $1,606,048 to the dollar.
"""

import asyncio
import importlib.util
import os
import re

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ob = _load("ombbudget_real", "modules/ombbudget.py")

# Every publication on NYC Open Data, 2026-10-27, with the stage it is.
PUBLICATIONS = {
    "20160426": "Executive", "20160615": "Adopted",
    "20170124": "Preliminary", "20170426": "Executive", "20170606": "Adopted",
    "20180201": "Preliminary", "20180426": "Executive", "20180614": "Adopted",
    "20190207": "Preliminary", "20190425": "Executive", "20190619": "Adopted",
    "20200116": "Preliminary", "20200416": "Executive", "20200630": "Adopted",
    "20210114": "Preliminary", "20210426": "Executive", "20210630": "Adopted",
    "20220216": "Preliminary", "20220426": "Executive", "20220614": "Adopted",
    "20230112": "Preliminary", "20230426": "Executive", "20230630": "Adopted",
    "20240116": "Preliminary", "20240424": "Executive", "20240630": "Adopted",
    "20250116": "Preliminary", "20250501": "Executive", "20250630": "Adopted",
    "20260217": "Preliminary", "20260512": "Executive", "20260630": "Adopted",
}


def test_every_published_snapshot_is_one_of_the_three_stages():
    for d, stage in PUBLICATIONS.items():
        assert ob.stage_of(d) == stage, d
    assert ob.stage_of("20261115") is None, "a November plan is not one of the three stages"
    assert ob.stage_of("") is None and ob.stage_of(None) is None


def test_the_sql_stage_rule_is_the_python_one():
    sql = ob.stage_sql("d")
    for month, stage in ob.STAGE_BY_MONTH.items():
        assert f"'{month:02d}'" in sql and stage in sql


def test_a_stage_figure_is_the_publications_financial_plan_amount():
    bbs = open(os.path.join(_API, "build_budget_stages.py")).read()
    assert "'\"Financial Plan Amount\"'" in bbs and "'\"Financial Plan Position\"'" in bbs
    assert "Adopted Budget Amount" not in bbs, "that column is the PRIOR year's adopted budget"
    agency = bbs[bbs.index("AGENCY_SQL"):bbs.index("UOA_SQL")]
    assert "GROUP BY b.publication_date" in agency, "each row is ONE publication"


def test_no_code_totals_the_raw_table_except_the_build():
    """Every other reader goes through build_budget_stages.py's tables."""
    offenders = []
    for dirpath, _, files in os.walk(_API):
        if "/tests" in dirpath or "/node_modules" in dirpath:
            continue
        for f in files:
            if not f.endswith(".py"):
                continue
            src = open(os.path.join(dirpath, f), encoding="utf-8", errors="replace").read()
            if re.search(r"FROM\s+expensebudgetonnycopendata", src, re.I):
                offenders.append(os.path.relpath(os.path.join(dirpath, f), _API))
    assert offenders == [], offenders


def test_ps_and_otps_are_apart_and_add_to_the_total():
    s = ob.ps_otps([{"ps_flag": "P", "amount": 1519493, "positions": 15},
                    {"ps_flag": "O", "amount": 86555, "positions": 0}])
    assert (s["ps"], s["otps"], s["total"], s["positions"]) == (1519493, 86555, 1606048, 15)


def test_suggested_peers_are_within_twice_nearest_first():
    """T12 (the agency user's answer to Q27, 2026-10-31): similar size is within 2x, not 3x."""
    assert ob.PEER_WITHIN == 2.0
    adopted = {"eepc": 1.6e6, "coib": 3.0e6, "ccrb": 2.4e6, "pa": 1.3e6, "boc": 3.6e6, "doi": 60e6, "tiny": 0.4e6}
    # boc is 2.25x, tiny 4x, doi 37x: out
    assert ob.suggest_peers(adopted, "eepc") == (["pa", "ccrb", "coib"], "similar")
    assert ob.suggest_peers(adopted, "missing") == ([], None)


def test_peers_are_never_debt_service_pensions_or_miscellaneous():
    """Measured 2026-10-28: by size alone NYPD and DSS were offered Debt Service,
    Pension Contributions and Miscellaneous, and DOE Miscellaneous."""
    adopted = {"nypd": 6.3e9, "debt": 4.9e9, "pension": 10.5e9, "misc": 8.5e9,
               "fdny": 3.4e9, "dhs": 3.6e9, "acs": 3.2e9}
    agencies = {"nypd", "fdny", "dhs", "acs"}
    peers, basis = ob.suggest_peers(adopted, "nypd", agencies=agencies)
    assert set(peers) == {"fdny", "dhs", "acs"} and basis == "similar"


def test_an_agency_with_too_few_near_peers_gets_the_nearest_and_is_told_so():
    adopted = {"doe": 35e9, "dss": 12e9, "nypd": 6.3e9, "fdny": 2.6e9, "dsny": 2.0e9, "misc": 15.5e9}
    peers, basis = ob.suggest_peers(adopted, "doe", n=3, agencies={"doe", "dss", "nypd", "fdny", "dsny"})
    assert (peers, basis) == (["dss", "nypd", "fdny"], "nearest")


def test_each_budget_unit_is_an_agency_a_community_board_or_not_an_agency():
    assert ob.kind("098", "MISCELLANEOUS") == "not_agency"
    assert ob.kind("98", "MISCELLANEOUS") == "not_agency"          # FY2017 pads differently
    assert ob.kind("99P", "ENERGY ADJUSTMENT") == "not_agency"
    assert ob.kind("095", "PENSION CONTRIBUTIONS") == "not_agency"
    assert ob.kind("346", "MANHATTAN COMMUNITY BOARD #6") == "community_board"
    assert ob.kind("056", "POLICE DEPARTMENT") == "agency"
    assert ob.kind("035,037", "NEW YORK RESEARCH LIBRARIES") == "agency"
    assert ob.kind("133", "EQUAL EMPLOYMENT PRACTICES COMMISSION") == "agency"


def test_checkbooks_rows_land_on_the_org_omb_names_in_the_same_words():
    """The Budget page listed 65 organisations twice (2026-10-28): Checkbook's strings
    resolved to no org, or another id, than OMB's rows for the same unit."""
    omb = {ob.name_key("MANHATTAN COMMUNITY BOARD #6"): 170010346,
           ob.name_key("PUBLIC ADMINISTRATOR-KINGS COUNTY"): 170019009,
           ob.name_key("NEW YORK RESEARCH LIBRARIES"): 170010037,
           ob.name_key("POLICE DEPARTMENT"): 170010056}
    keys = ["adopted", "modified", "spent"]
    rows = [
        {"agency": "Manhattan Community Board #6", "org_id": None, "adopted": 1.0, "modified": 2.0, "spent": 1.0},
        {"agency": "Public Administrator-Kings County", "org_id": 170010943, "adopted": 3.0, "modified": 3.0, "spent": 3.0},
        {"agency": "New York Public Library", "org_id": 170010037, "spellings": ["New York Public Library"],
         "adopted": 190.0, "modified": 196.0, "spent": 196.0},
        {"agency": "New York  Research Libraries", "org_id": None, "adopted": 38.0, "modified": 39.0, "spent": 39.0},
        {"agency": "Police Department", "org_id": 170010056, "adopted": 6.0, "modified": 7.0, "spent": 7.0},
        {"agency": "GENERAL RESERVE", "org_id": None, "adopted": 0.0, "modified": 0.0, "spent": 0.0},
    ]
    out = ob.join_to_omb(rows, omb, keys, "modified")
    by = {r["agency"]: r for r in out}
    assert by["Manhattan Community Board #6"]["org_id"] == 170010346
    assert by["Public Administrator-Kings County"]["org_id"] == 170019009, "OMB's id wins where the register's is not OMB's"
    nypl = by["New York Public Library"]
    assert (nypl["adopted"], nypl["modified"]) == (228.0, 235.0)
    assert nypl["spellings"] == ["New York Public Library", "New York  Research Libraries"]
    assert by["GENERAL RESERVE"]["org_id"] is None, "a line OMB has no agency for keeps what it had"
    assert len(out) == 5 and len({r["org_id"] for r in out if r["org_id"]}) == 4
    assert rows[0]["org_id"] is None, "the caller's rows are not changed"


def test_the_build_runs_after_each_load_and_is_registered():
    sched = open(os.path.join(_API, "data_scheduler.py")).read()
    assert 'POST_INGEST_HOOKS.setdefault("expensebudgetonnycopendata", []).append(rebuild_budget_stages_hook)' in sched


def test_the_build_refuses_an_empty_or_halved_swap_and_dry_runs_touch_nothing():
    bbs = open(os.path.join(_API, "build_budget_stages.py")).read()
    assert "built 0 rows" in bbs and "counts[t] < live * 0.5" in bbs
    assert 'raise _Rollback({"status": "dry-run"' in bbs


def test_the_public_api_reads_the_adopted_stage_not_every_publication():
    src = open(os.path.join(_API, "routers", "public_v1.py")).read()
    assert "FROM budget_stage_agency" in src and "stage = 'Adopted'" in src


def test_the_explorer_answers_unavailable_never_500_before_the_build(monkeypatch):
    import types
    import sys
    import asyncpg

    class PG:
        @staticmethod
        async def select_safe(sql, params=()):
            raise asyncpg.exceptions.UndefinedTableError("relation \"budget_stage_agency\" does not exist")

    stubs = {"postgrex": types.SimpleNamespace(PostgresModelAsync=PG),
             "modules.ombbudget": ob,
             "modules.errfmt": types.SimpleNamespace(exc_str=str),
             "routers.budget_revenue": types.SimpleNamespace(_latest_full_fy=lambda m: m)}
    for k, v in stubs.items():
        monkeypatch.setitem(sys.modules, k, v)
    bs = _load("budget_stages_real", "routers/budget_stages.py")
    assert asyncio.run(bs.stages(None))["available"] is False
    assert asyncio.run(bs.agency("170010133", None, None))["available"] is False


# ── The drill's last level: budget codes (docs/BUDGET-EXPLORER-PLAN.md, PR B) ──

def _bs(monkeypatch, rows_for):
    """routers/budget_stages.py with a fake Postgres answering `rows_for(sql, params)`."""
    import types
    import sys

    class PG:
        @staticmethod
        async def select_safe(sql, params=()):
            return rows_for(sql, list(params))

    for k, v in {"postgrex": types.SimpleNamespace(PostgresModelAsync=PG), "modules.ombbudget": ob,
                 "modules.errfmt": types.SimpleNamespace(exc_str=str),
                 "routers.budget_revenue": types.SimpleNamespace(_latest_full_fy=lambda m: m)}.items():
        monkeypatch.setitem(sys.modules, k, v)
    return _load("budget_stages_codes", "routers/budget_stages.py")


def test_the_code_table_is_one_publication_per_row_with_savings_and_the_prior_modified_apart():
    bbs = open(os.path.join(_API, "build_budget_stages.py")).read()
    assert '"budget_stage_code"' in bbs.split("TABLES = ")[1].split("\n")[0]
    code = bbs[bbs.index("CODE_SQL = "):bbs.index("SUMS_SQL = ")].split('"""\n\n')[0]
    assert "GROUP BY b.publication_date" in code, "each row is ONE publication"
    assert "coalesce(b.savings, false)" in code.split("GROUP BY")[-1], "a savings line is its own row"
    assert '"Current Modified Budget Amount"' in bbs and "AS prior_modified" in bbs


def test_the_build_refuses_a_drill_that_does_not_add_up():
    bbs = open(os.path.join(_API, "build_budget_stages.py")).read()
    assert "'codes vs unit'" in bbs and "'units vs agency'" in bbs
    assert "the drill does not add up" in bbs and "await conn.fetch(SUMS_SQL)" in bbs


def test_a_years_modified_is_the_next_adopted_publications():
    assert ob.modified_year(2026) == 2027
    src = open(os.path.join(_API, "routers", "budget_stages.py")).read()
    assert "SELECT fiscal_year - 1 AS fiscal_year" in src and "stage = 'Adopted'" in src


def _code_rows(sql, params):
    if "FROM budget_stage_agency" in sql and "DISTINCT agency_number" in sql:
        return [{"agency_number": "056"}]
    if "FROM budget_stage_agency" in sql:          # _years()
        return [{"fiscal_year": 2025, "adopted": True}, {"fiscal_year": 2026, "adopted": True}]
    if "FROM budget_stage_uoa" in sql:
        return [{"unit_name": "OPERATIONS"}]
    if "prior_modified" in sql:                    # OMB's modified, already moved back one year
        return [{"fiscal_year": 2025, "budget_code": "0100", "savings": False, "total": 900.0, "positions": 9},
                {"fiscal_year": 2025, "budget_code": "0200", "savings": False, "total": 50.0, "positions": 0}]
    r = lambda fy, st, code, sv, ps, otps, pos: {
        "fiscal_year": fy, "stage": st, "publication_date": f"{fy - 1}0630" if st == "Adopted" else f"{fy - 1}0116",
        "unit_number": "001", "budget_code": code, "name": f"Code {code}", "savings": sv,
        "ps": ps, "otps": otps, "positions": pos}
    return [r(2025, "Adopted", "0100", False, 600, 200, 8), r(2025, "Adopted", "0200", False, 0, 40, 0),
            r(2026, "Preliminary", "0100", False, 650, 200, 8),
            r(2026, "Adopted", "0100", False, 700, 300, 9),
            r(2026, "Adopted", "0100", True, -50, 0, -1),
            r(2026, "Adopted", "0300", False, 0, 20, 0)]


def test_a_unit_lists_its_codes_with_savings_lines_apart_and_new_lines_marked(monkeypatch):
    bs = _bs(monkeypatch, _code_rows)
    d = asyncio.run(bs.unit("1", "001", 2026))
    assert d["available"] and d["unit_name"] == "OPERATIONS" and d["fiscal_year"] == 2026
    assert d["stages"]["Adopted"]["total"] == 970, "the unit is its code lines, savings included"
    codes = [(c["budget_code"], c["savings"]) for c in d["codes"]]
    assert codes == [("0100", False), ("0300", False), ("0100", True)], "largest Adopted first"
    by = {(c["budget_code"], c["savings"]): c for c in d["codes"]}
    assert by[("0100", False)]["prior_adopted"] == 800 and not by[("0100", False)]["new"]
    assert by[("0300", False)]["new"], "a line with no Adopted figure the year before is new"
    assert "0200" not in {c for c, _ in codes}, "a line gone this year is not listed"
    fy25 = next(y for y in d["by_year"] if y["fiscal_year"] == 2025)
    assert fy25["modified"]["total"] == 950 and d["modified"] is None, "FY2026's modified waits on FY2027's Adopted"


def test_a_code_page_states_its_savings_line_beside_it(monkeypatch):
    bs = _bs(monkeypatch, lambda sql, p: [r for r in _code_rows(sql, p) if r.get("budget_code") in (None, "0100")])
    d = asyncio.run(bs.budget_code("1", "001", "0100", 2026))
    assert d["available"] and d["budget_code"] == "0100" and d["name"] == "Code 0100"
    assert [ln["savings"] for ln in d["lines"]] == [False, True]
    assert d["stages"]["Adopted"]["total"] == 950


def test_the_unit_and_code_pages_answer_unavailable_never_500_before_the_build(monkeypatch):
    import asyncpg

    def missing(sql, params):
        raise asyncpg.exceptions.UndefinedTableError('relation "budget_stage_code" does not exist')
    bs = _bs(monkeypatch, missing)
    assert asyncio.run(bs.unit("1", "001", None))["available"] is False
    assert asyncio.run(bs.budget_code("1", "001", "0100", None))["available"] is False
    empty = _bs(monkeypatch, lambda sql, p: [])
    assert asyncio.run(empty.unit("1", "001", None))["available"] is False
