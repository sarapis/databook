"""Agency vacancies on the org Workforce tab (owner, 2026-10-28, decision D23).

Authorized FULL-TIME positions (OMB staffing levels, 2t2c-qih9) against year-end actual
full-time headcount (OMB, dcjb-es8v): the NYC Comptroller's measure. modules/agencyvacancy
owns it; main.py /get/orgs/workforce/{id} serves it; org_workforce.blade.php shows it.

Known answers, measured 2026-10-28 against NYC Open Data: FY2027 authorized full-time at the
June 30, 2026 plan is 307,199 citywide (the Comptroller's dashboard states 307,199). FY2025:
Police authorized 49,344 / actual 47,907; Sanitation authorized 9,587 / actual 9,973 (above,
as the Comptroller shows Sanitation negative); Citywide Administrative Services 2,418 / 2,097.
"""
import datetime as dt
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("agencyvacancy", os.path.join(API, "modules", "agencyvacancy.py"))
av = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(av)


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def _flat(sql):
    return re.sub(r"\s+", " ", sql)


def test_the_rate_is_vacancies_over_authorized_and_above_is_never_negative():
    auth = [{"fiscal_year": 2025, "plan_date": "20250630", "authorized": 49344},
            {"fiscal_year": 2024, "plan_date": "20240630", "authorized": 9587}]
    actual = [{"fiscal_year": 2025, "actual_date": "20260512", "actual": 47907},
              {"fiscal_year": 2024, "actual_date": "20250501", "actual": 9973}]
    y = {r["fiscal_year"]: r for r in av.years(auth, actual)}
    assert y[2025]["vacancies"] == 1437 and y[2025]["rate"] == 2.9 and y[2025]["above"] == 0
    assert y[2024]["vacancies"] == 0 and y[2024]["above"] == 386 and y[2024]["rate"] == 0.0, \
        "actual over authorized is stated as 'above', never a negative rate"
    assert y[2025]["plan_date"] == "20250630" and y[2025]["actual_date"] == "20260512"


def test_a_year_without_both_figures_has_no_rate():
    auth = [{"fiscal_year": 2026, "plan_date": "20260630", "authorized": 100}]
    assert av.years(auth, []) == []
    assert av.years([], [{"fiscal_year": 2025, "actual_date": "x", "actual": 5}]) == []
    assert av.years([{"fiscal_year": 2025, "plan_date": "x", "authorized": 0}],
                    [{"fiscal_year": 2025, "actual_date": "x", "actual": 5}]) == [], "never divides by zero"


def test_authorized_is_full_time_only_from_the_newest_plan_by_the_years_end():
    sql = _flat(av.AUTHORIZED_SQL)
    assert "FROM ftstaffinglevels" in sql
    assert "\"Code for Full-Time & FTEs\"::text) IN ('1', '1.0')" in sql, "FTEs are excluded, as the Comptroller excludes them"
    assert "pub <= fy::text || '0630'" in sql and "max(pub)" in sql, "a year's figure is the newest plan published by June 30"
    assert "fteheadcount" not in av.AUTHORIZED_SQL + av.NEWEST_PLAN_SQL, "84ax-hg3y is full-time PLUS FTE"
    assert "IN ('1', '1.0')" in _flat(av.NEWEST_PLAN_SQL)


def test_actual_sums_both_fundings_from_each_years_newest_publication():
    sql = _flat(av.ACTUAL_SQL)
    assert "FROM headcountactualsfunding" in sql and "sum(r.hc)" in sql and "max(pub)" in sql
    assert "FUNDING" not in sql, "City and non-City funding are both counted"


def test_an_agency_is_its_omb_codes_from_its_own_rows():
    sql = _flat(av.CODES_SQL)
    assert "headcountactualsfunding WHERE \"wegov-org-id\"::text = $1" in sql
    assert "fteheadcount WHERE \"wegov-org-id\"::text = $1" in sql
    for q in (av.AUTHORIZED_SQL, av.NEWEST_PLAN_SQL, av.ACTUAL_SQL):
        assert "= ANY($1::text[])" in q


def test_the_fiscal_year_runs_july_to_june():
    assert av.current_fiscal_year(dt.date(2026, 10, 28)) == 2027
    assert av.current_fiscal_year(dt.date(2026, 6, 30)) == 2026
    assert av.current_fiscal_year(dt.date(2026, 7, 1)) == 2027
    plan = [{"fiscal_year": 2027, "plan_date": "20260630", "authorized": 3}]
    assert av.plan_for(plan, 2027)["authorized"] == 3 and av.plan_for(plan, 2026) is None


def test_the_staffing_levels_are_registered_where_main_registers_them_and_indexed():
    src = _read("api", "setup_data_pipeline.py")
    assert '"ftstaffinglevels":' in src and '"socrata_id": "2t2c-qih9"' in src
    assert re.search(r"EXPLICIT_DATASETS = .*STAFFING_DATASETS", src), \
        "a dataset declared but not in EXPLICIT_DATASETS registers nothing"
    assert 'STAFFING_DATASETS = ["ftstaffinglevels"]' in src
    sched = _read("api", "data_scheduler.py")
    assert '"ftstaffinglevels": [("idx_ftstaffinglevels_agency", \'trim("Agency Number"::text)\')]' in sched
    assert 'trim("Agency Number"::text) = ANY' in av.AUTHORIZED_SQL, "the index must match the query's spelling"


def test_the_workforce_payload_carries_the_vacancies_from_the_module():
    main = _read("api", "main.py")
    assert "'vacancies': await _org_vacancies(id)," in main
    body = main[main.index("async def _org_vacancies"):]
    body = body[:body.index("\n@app.")]
    assert "av.years(auth, actual)" in body and "av.CODES_SQL" in body
    assert "UndefinedTableError" in body, "an unloaded table hides the panel, never a 500"


def test_the_page_prints_the_payloads_figures_and_marks_the_rate():
    view = _read("app", "resources", "views", "org_workforce.blade.php")
    sec = view[view.index('id="vacancies"'):view.index('id="provisionals"')]
    assert "$wf['vacancies']" in view
    assert "{{ $vacLatest['rate'] }}%" in sec and 'tier="derived"' in sec
    assert "above authorized" in sec and "Above its authorized level" in sec
    assert "2t2c-qih9" in sec and "dcjb-es8v" in sec, "both sources are linked"
    # The view divides nothing: the rate comes from the api.
    assert not re.search(r"\$\w+\['vacancies'\]\s*/|/\s*\$\w+\['authorized'\]", sec)
