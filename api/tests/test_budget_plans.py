"""The budget explorer's plans, fringe, funding, inflation and mission groups: the
Civil Service Reform site's tasks T8-T13, each an answer of the agency user's
(build_budget_plans.py, modules/ombbudget.py, routers/budget_stages.py).

Measured 2026-11-02 against NYC Open Data:
- the funding split (39g5-gbp3) totals the Expense Budget: FY2026 Adopted, $117,791,473,676
  in both; City $87.5B, State $19.0B, Federal $7.2B, other $4.1B;
- EEPC's FY2026: the April plan $1,426K after OMB's $180K of savings; the June plan
  $1,394K after $32K more, the June modified $1,393,927; the Expense Budget's
  "Current Modified" in the April publication still $1,606,048 (it lags a plan);
- three November plan files (2018, 2019, 2021) label the year before as "Fiscal Year 1";
- EIRS, SAVP and CIS rows are subtotals of the named rows.
"""

import asyncio
import importlib.util
import os
import sys
import types

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ob = _load("ombbudget_plans_real", "modules/ombbudget.py")


def _bp(monkeypatch):
    prov = _load("provenance_real", "modules/provenance.py")
    mods = types.SimpleNamespace(dbcreds=object(), ombbudget=ob, provenance=prov,
                                 rawarchive=types.SimpleNamespace(configured=lambda: False))
    for k, v in {"modules": mods, "modules.dbcreds": mods.dbcreds, "modules.ombbudget": ob,
                 "modules.provenance": prov, "modules.rawarchive": mods.rawarchive}.items():
        monkeypatch.setitem(sys.modules, k, v)
    return _load("build_budget_plans_real", "build_budget_plans.py")


# ── the builder ─────────────────────────────────────────────────────────────

def test_the_funding_split_adds_up_to_the_total_and_keeps_ps_apart(monkeypatch):
    bp = _bp(monkeypatch)
    raw = [{"publication_date": "20250630", "fiscal_year": "2026", "agency_number": "133", "agency_name": "EEPC",
            "personal_service_other_than_personal_service_indicator": "P", "total_financial_plan_amount": "100",
            "city_funds_financial_plan_amount": "60", "federal_funds_financial_plan_amount": "10",
            "state_funds_financial_plan_amount": "20"},
           {"publication_date": "20250630", "fiscal_year": "2026", "agency_number": "133", "agency_name": "EEPC",
            "personal_service_other_than_personal_service_indicator": "O", "total_financial_plan_amount": "50",
            "city_funds_financial_plan_amount": "50"}]
    rows = {r[4]: r for r in bp.funding_rows(raw)}
    p = rows["P"]
    assert p[:3] == ("20250630", "Adopted", 2026) and p[6:] == (100, 60, 10, 20, 10)  # other = 100-60-10-20
    assert rows["O"][6:] == (50, 50, 0, 0, 0)


def test_fringe_is_published_in_thousands_and_stored_in_dollars(monkeypatch):
    bp = _bp(monkeypatch)
    r = bp.fringe_rows([{"pub_dt": "20260512", "act_pln": "Executive", "fisc_yr": "2027", "agy_cd": "133",
                         "agy_nm": "EEPC", "cst_cat": "Fringe Benefits", "ttl_amt": "427", "city_amt": "427"}])
    assert r == [("20260512", "Executive", 2027, "133", "Fringe Benefits", "EEPC", 427000.0, 427000.0)]


def test_a_plans_year_is_read_from_its_publication_date_never_the_files_fiscal_year_1(monkeypatch):
    bp = _bp(monkeypatch)
    assert bp.plan_year("20181108") == 2019 and bp.plan_year("20260217") == 2026 and bp.plan_year("20260630") == 2026
    assert bp.pub_key("04/25/2019") == "20190425"
    # The November 2018 file says Fiscal Year 1 = 2018; it plans FY2019.
    raw = [{"publication_date": "20181108", "agency_number": "133", "agency_name": "EEPC", "line_number": ln,
            "fiscal_year_1": "2018", "year_1_forecast": v, "year_2_estimate": v}
           for ln, v in (("704", "1156"), ("707", "1100"), ("719", "56"))]
    rows = bp.forecast_rows("plan_november", raw)
    assert ("20181108", "November", 2019, 2019, "133", "EEPC", 1156000.0, 1100000.0, 56000.0) in rows
    assert ("20181108", "November", 2019, 2020, "133", "EEPC", 1156000.0, 1100000.0, 56000.0) in rows


def test_subtotal_rows_are_never_counted_as_changes(monkeypatch):
    bp = _bp(monkeypatch)
    assert {k for k, v in bp.CHANGE_KIND.items() if v == "subtotal"} == {"EIRS", "SAVP", "CIS"}
    assert bp.CHANGE_KIND["BAS"] == "baseline"
    src = open(os.path.join(_API, "routers", "budget_stages.py")).read()
    assert "kind NOT IN ('baseline', 'subtotal')" in src


def test_the_build_checks_funding_against_the_stages_refuses_bad_swaps_and_dry_runs_touch_nothing(monkeypatch):
    src = open(os.path.join(_API, "build_budget_plans.py")).read()
    assert "FUNDING_CHECK_SQL" in src and "do not total the Expense Budget" in src
    assert "built 0 rows" in src and "counts[t] < live * 0.5" in src
    assert 'raise _Rollback({"status": "dry-run"' in src
    assert "provenance.record(" in src and "rawarchive.archive_async(" in src


def test_the_build_runs_after_the_stages_and_on_the_april_plan_load():
    sched = open(os.path.join(_API, "data_scheduler.py")).read()
    stages = sched.index('append(rebuild_budget_stages_hook)')
    plans = sched.index('POST_INGEST_HOOKS["expensebudgetonnycopendata"].append(rebuild_budget_plans_hook)')
    assert stages < plans
    assert 'POST_INGEST_HOOKS.setdefault("expenseplan", []).append(rebuild_budget_plans_hook)' in sched


# ── seeds: mission groups (T12) and price indexes (T10) ─────────────────────

def test_the_mission_groups_are_the_five_the_answer_named_with_eepc_an_oversight_body():
    g = ob.mission_groups()
    assert list(g) == ["Oversight bodies", "Uniformed agencies", "Infrastructure agencies",
                       "Human services agencies", "Administrative agencies"]
    assert ob.group_of("133") == "Oversight bodies" and ob.group_of("56") == "Uniformed agencies"
    assert ob.group_of("999") is None
    every = [n for m in g.values() for n in m]
    assert len(every) == len(set(every)), "an agency is in one group"


def test_every_index_has_every_fiscal_year_the_explorer_shows():
    idx = ob.price_indexes()
    assert set(idx) == set(ob.INDEXES)
    for k, years in idx.items():
        assert all(y in years for y in range(2016, 2026)), k


def test_a_year_after_the_newest_index_carries_it_never_a_forecast():
    idx = ob.price_indexes()["nyc_cpi"]
    base = max(idx)
    assert ob.real_factor("nyc_cpi", base) == (1.0, base)
    assert ob.real_factor("nyc_cpi", base + 1) == (1.0, base)
    f, _ = ob.real_factor("nyc_cpi", 2016)
    assert abs(f - idx[base] / idx[2016]) < 1e-12 and f > 1


def test_a_fiscal_year_is_july_to_june_and_a_year_missing_one_month_still_counts():
    rp = _load("refresh_price_indexes_real", "refresh_price_indexes.py")
    months = [(f"{2025 if m >= 7 else 2026}-{m:02d}-01", 100.0 + m) for m in (7, 8, 9, 11, 12, 1, 2, 3, 4, 5, 6)]
    assert 2026 in rp.fiscal_years(months, 12)                  # no October 2025: the shutdown
    assert 2026 not in rp.fiscal_years(months[:-1], 12)          # no June yet: not complete
    q = [("2025-07-01", 1.0), ("2025-10-01", 2.0), ("2026-01-01", 3.0), ("2026-04-01", 4.0)]
    assert rp.fiscal_years(q, 4) == {2026: 2.5}


# ── the router: fringe and constant dollars applied once, in the api ───────

def _payload():
    st = lambda ps, otps, pos: {"publication_date": "x", "ps": ps, "otps": otps, "total": ps + otps,
                                "positions": pos, "ps_per_position": ps / pos}
    return {"available": True, "fiscal_year": 2026, "trend_base_year": 2017,
            "by_year": [{"fiscal_year": 2017, "stages": {"Adopted": st(1000.0, 100.0, 10)}},
                        {"fiscal_year": 2026, "stages": {"Adopted": st(1500.0, 100.0, 10)}}],
            "stages": {}, "self": None, "peers": [], "citywide": {}, "units": [], "object_classes": [],
            "citywide_adopted": [], "trend": [{"fiscal_year": 2017, "agency": 100.0, "citywide": 100.0},
                                              {"fiscal_year": 2026, "agency": 145.45, "citywide": 150.0}],
            "fringe": {"available": True, "by_year": {"2017": {"Adopted": None}, "2026": {"Adopted": 400.0}}, "orgs": {}},
            "funding": {"available": False}, "plans": {"available": False}}


def _router(monkeypatch):
    class PG:
        @staticmethod
        async def select_safe(sql, params=()):
            return []
    errfmt = types.SimpleNamespace(exc_str=str)
    # conftest makes `modules` a MagicMock: the router's `from modules import ombbudget`
    # must get the real one.
    mods = types.SimpleNamespace(ombbudget=ob, agencyalias=types.SimpleNamespace(), errfmt=errfmt)
    for k, v in {"postgrex": types.SimpleNamespace(PostgresModelAsync=PG), "modules": mods,
                 "modules.ombbudget": ob, "modules.errfmt": errfmt,
                 "routers.budget_revenue": types.SimpleNamespace(_latest_full_fy=lambda m: m)}.items():
        monkeypatch.setitem(sys.modules, k, v)
    return _load("budget_stages_plans_real", "routers/budget_stages.py")


def test_fringe_is_added_to_ps_and_a_year_without_an_allocation_says_so(monkeypatch):
    bs = _router(monkeypatch)
    p = _payload()
    out = bs._adjust(p, True, None)
    now = out["by_year"][1]["stages"]["Adopted"]
    assert (now["ps"], now["total"], now["fringe"], now["ps_per_position"]) == (1900.0, 2000.0, 400.0, 190.0)
    assert out["by_year"][0]["stages"]["Adopted"]["fringe_missing"] is True
    assert out["stages"]["Adopted"]["ps"] == 1900.0
    assert p["by_year"][1]["stages"]["Adopted"]["ps"] == 1500.0, "the cached payload is never changed"
    assert out["adjusted"]["fringe"] is True


def test_constant_dollars_scale_each_year_by_its_own_index(monkeypatch):
    bs = _router(monkeypatch)
    out = bs._adjust(_payload(), False, "nyc_cpi")
    f, base = ob.real_factor("nyc_cpi", 2017)
    assert abs(out["by_year"][0]["stages"]["Adopted"]["total"] - 1100.0 * f) < 1e-6
    assert out["adjusted"] == {"fringe": False, "real": "nyc_cpi", "real_label": "NYC-area CPI", "base_year": base}
    # an unknown index changes nothing
    assert bs._adjust(_payload(), False, "made_up")["by_year"][0]["stages"]["Adopted"]["total"] == 1100.0


def test_inflation_states_all_three_indexes_so_the_differences_show(monkeypatch):
    bs = _router(monkeypatch)
    inf = bs._inflation({2017: 100.0, 2026: 150.0}, 2017, 2026)
    assert inf["nominal"] == 0.5 and [i["key"] for i in inf["indexes"]] == list(ob.INDEXES)
    assert all(i["real"] < 0.5 and i["inflation"] > 0 for i in inf["indexes"])


def test_every_plan_for_a_year_in_order_with_rounding_never_shown_as_a_change(monkeypatch):
    def rows(sql, params):
        if "budget_plan_forecast" in sql:
            return [{"publication_date": "20241120", "plan": "November", "fiscal_year_1": 2025, "fiscal_year": 2026,
                     "total": 1606000, "ps": None, "otps": None},
                    {"publication_date": "20260512", "plan": "Executive", "fiscal_year_1": 2026, "fiscal_year": 2026,
                     "total": 1426000, "ps": None, "otps": None}]
        if "budget_plan_change" in sql:
            return [{"publication_date": "20260512", "plan": "Executive", "fiscal_year_1": 2026, "kind": "savings",
                     "init_group": "Savings initiatives in SAVP", "name": "PS Re-estimate", "description": None,
                     "savings_type": None, "fy1": -180000, "fy2": 0, "fy3": 0, "fy4": 0, "fy5": 0}]
        return []

    class PG:
        @staticmethod
        async def select_safe(sql, params=()):
            return rows(sql, params)
    bs = _router(monkeypatch)
    monkeypatch.setattr(bs, "PostgresModelAsync", PG)
    st = lambda t, pub: {"publication_date": pub, "ps": t, "otps": 0.0, "total": t, "positions": 1, "ps_per_position": t}
    by = {2026: {"Preliminary": st(1606048.0, "20250116"), "Adopted": st(1606048.0, "20250630")}}
    p = asyncio.run(bs._plans(["133"], by, 2026))
    assert [s["key"] for s in p["steps"]] == ["nov_before", "Preliminary", "Adopted", "April"]
    pre = p["steps"][1]
    assert pre["within_rounding"] is True and pre["change"] == 0.0     # $48 against a figure in thousands
    april = p["steps"][3]
    assert april["change"] == 1426000 - 1606048 and april["changes"]["savings"]["total"] == -180000
    assert p["default"] == "Adopted"
