"""Titles filtered by how the City uses them: ONE query (modules/titleanalysis) behind
/get/titles/analysis, the /titles explorer, the Civil Service Reform site's Low-paying
titles Page and MCP find_titles (docs/TITLE-EXPLORER-PLAN.md §8-9, S1).

Known answer, prod 2026-10-21 (the new rollup in temporary tables): more than 100 people
and budgeted mean pay under $60,000 -> 39 titles, 35,109 people, 12.0% of the 2025
Civil List; largest Community Associate (6,276); most people at NYPD (9,031).
"""
import importlib.util
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("titleanalysis", os.path.join(API, "modules", "titleanalysis.py"))
ta = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ta)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def test_every_value_is_a_bound_parameter():
    evil = "x'; DROP TABLE users; --"
    f = ta.parse({"q": evil, "union": evil, "min_people": "100", "max_pay": "60000", "agency": "170010056"})
    for build in (ta.rows_sql, ta.totals_sql, ta.agencies_sql):
        sql, params = build(f)
        assert "DROP TABLE" not in sql and any(evil in str(p) for p in params)
        assert sql.count("$") >= len(params), "a value reached the SQL text"


def test_a_filter_that_is_not_accepted_is_refused_not_passed_on():
    for bad in ({"sort": "people; DROP"}, {"limit": "100000"}, {"min_people": "lots"}, {"max_pay": "-5"}):
        with pytest.raises(ta.FilterError):
            ta.parse(bad)


def test_a_pay_filter_needs_a_pay_and_says_so():
    cond, params = ta.where(ta.parse({"max_pay": "60000"}))
    assert "s.positions_mean < $1" in cond and params == [60000]
    t = _read("app/resources/views/partials/title-explorer-results.blade.php")
    assert "Pay filters leave out titles with no budgeted positions" in t
    assert "budgeted pay, not pay received" in t, "the pay column must say what it measures"


def test_single_agency_and_not_at_agency_are_identity_filters():
    cond, params = ta.where(ta.parse({"agency": "170010858", "not_at_agency": "1"}))
    assert "NOT EXISTS" in cond and "a.org_id = $1" in cond and params[0] == 170010858
    assert "s.agencies = 1" in ta.where(ta.parse({"single_agency": "1"}))[0]


def test_one_query_four_readers():
    main = _read("api/main.py")
    i = main.index("@app.get('/get/titles/analysis'")
    assert i < main.index("@app.get('/get/titles/{id}'"), "/get/titles/{id} would take 'analysis' as a code"
    ep = main[i:main.index("\n@app.", i + 1)]
    assert "ta.rows_sql(" in ep and "ta.totals_sql(" in ep and "ta.agencies_sql(" in ep
    assert main.index("@app.get('/get/titles/agencies'") < main.index("@app.get('/get/titles/{id}'")
    mcp = _read("api/mcp_server.py")
    fn = mcp[mcp.index("async def find_titles("):mcp.index("# Notices (CROL) Tools")]
    assert "titleanalysis.parse(" in fn and "titleanalysis.where(" in fn, "find_titles filters on its own again"
    ctrl = _read("app/app/Http/Controllers/Titles.php")
    assert "'/get/titles/analysis?'" in ctrl
    for fn_name in ("public function main()", "public function lowPay()"):
        body = ctrl[ctrl.index(fn_name):]
        body = body[:body.index("\n    }\n")]
        assert "self::explore(" in body, f"{fn_name} queries titles another way"


def test_the_low_pay_page_is_a_site_artifact_on_the_agency_users_defaults():
    web = _read("app/routes/web.php")
    g = web[web.index("Route::middleware('site-artifact:civil-service-reform')"):]
    g = g[:g.index("});")]
    assert "Route::get('/sites/civil-service-reform/titles/low-pay', [Titles::class, 'lowPay'])->name('civil-service.low-pay');" in g
    ctrl = _read("app/app/Http/Controllers/Titles.php")
    assert "self::explore(['min_people' => '100', 'max_pay' => '60000', 'listed' => '1', 'sort' => 'people'], 200)" in ctrl
    view = _read("app/resources/views/civil-service/low-pay.blade.php")
    assert view.startswith("@extends('layout')")
    assert "@include('partials.title-explorer-results'" in view
    assert not re.search(r"\b(39|35,109|12\.0)\b", view), "a measured figure is typed into the Page"


def test_the_explorer_partial_prints_the_payload_only():
    t = _read("app/resources/views/partials/title-explorer-results.blade.php")
    for key in ("titles", "people", "share_of_people_pct", "positions", "cl_year", "ps_publication"):
        assert f"$tot['{key}']" in t
    assert "@if ($result === false)" in t and "could not be loaded" in t
    assert "EMPLOYEE NAME" not in t and "civillist" not in t.lower()


def test_the_titles_page_no_longer_embeds_its_own_list():
    t = _read("app/resources/views/titles.blade.php")
    assert "master_list" not in t, "/titles prints a second list beside the explorer's"
    assert "@include('partials.title-explorer-results'" in t


def test_the_exams_page_is_a_site_artifact_and_states_the_querys_count():
    web = _read("app/routes/web.php")
    g = web[web.index("Route::middleware('site-artifact:civil-service-reform')"):]
    g = g[:g.index("});")]
    assert "Route::get('/sites/civil-service-reform/exams', [Titles::class, 'examsAnalysis'])->name('civil-service.exams');" in g
    view = _read("app/resources/views/civil-service/exams.blade.php")
    assert view.startswith("@extends('layout')") and "$tot['without_exam_5y']" in view
    assert not re.search(r"\b(211|341|1,461)\b", view), "a measured figure is typed into the Page"
    assert "not hires" in view or "counts names, not hires" in view
    cond, _ = ta.where(ta.parse({"no_exam_5y": "1"}))
    assert "coalesce(s.exam_windows_5y, 0) = 0" in cond
    assert "without_exam_5y" in ta.totals_sql(ta.parse({}))[0]


def test_size_counts_salaried_staff_unless_everyone_is_asked_for():
    """The agency users (2026-10-23): count salaried staff by default, others on request,
    with the choice up front. By people, 11,466 hourly Monitors led the list."""
    f = ta.parse({"min_people": "100"})
    assert f["staff"] == "salaried"
    cond, _ = ta.where(f)
    assert "coalesce(s.salaried, 0) >= $1" in cond
    assert "ORDER BY s.salaried DESC" in ta.rows_sql(f)[0]
    t = ta.totals_sql(f)[0]
    assert "sum(s.salaried)" in t and "sum(salaried)" in t, "a share's numerator and denominator count the same staff"
    assert "sum(a.salaried)" in ta.agencies_sql(f)[0]
    g = ta.parse({"min_people": "100", "staff": "all"})
    assert "coalesce(s.people, 0) >= $1" in ta.where(g)[0] and "ORDER BY s.people DESC" in ta.rows_sql(g)[0]
    with pytest.raises(ta.FilterError):
        ta.parse({"staff": "salaried; DROP"})
    for v in ("app/resources/views/titles.blade.php", "app/resources/views/civil-service/low-pay.blade.php",
              "app/resources/views/civil-service/exams.blade.php"):
        form = _read(v)
        form = form[form.index("<form method=\"get\""):]
        first = form[:form.index("</form>")].split("\n")[1]
        assert "@include('partials.title-staff-select'" in first, f"{v}: the count is not the form's first control"
    assert "'staff'" in _read("app/app/Http/Controllers/Titles.php")
    mcp = _read("api/mcp_server.py")
    fn = mcp[mcp.index("async def find_titles("):mcp.index("# Notices (CROL) Tools")]
    assert '"staff": "all"' in fn and "titleanalysis.order_by(f)" in fn, "find_titles' people is everyone"


def test_an_unnamed_code_reads_as_unnamed_never_as_its_code():
    t = _read("app/resources/views/partials/title-explorer-results.blade.php")
    assert "$r['title'] ?? $r['title_code']" not in t
    assert "Unnamed in City data" in t and "$r['held_at']" in t
    assert "held_at" in ta.COLUMNS and "salaried" in ta.COLUMNS


# ── Exams, the agency users' answers of 2026-10-23 (docs/TITLE-EXPLORER-PLAN.md §11) ──

def test_examined_keeps_titles_with_any_exam_evidence_and_is_off_unless_asked():
    cond, params = ta.where(ta.parse({"examined": "1"}))
    assert "s.ever_examined" in cond and not params
    assert "ever_examined" not in ta.where(ta.parse({}))[0]
    assert "ever_examined" not in ta.where(ta.parse({"examined": "0"}))[0], "unticked sends examined=0"
    for c in ("promo_windows_5y", "ever_examined", "eligibles_per_vacancy", "list_eligibles", "cert_vacancies_5y"):
        assert c in ta.COLUMNS, f"{c} is not in the explorer's rows or its CSV"
    assert ta.SORTS["promo_5y"] == "s.promo_windows_5y" and ta.SORTS["passed_per_vacancy"] == "s.eligibles_per_vacancy"


def test_the_exams_page_defaults_to_titles_the_city_has_examined_and_says_why():
    ctrl = _read("app/app/Http/Controllers/Titles.php")
    assert "'examined'" in ctrl[ctrl.index("const FILTERS"):ctrl.index("];", ctrl.index("const FILTERS"))]
    body = ctrl[ctrl.index("public function examsAnalysis()"):]
    body = body[:body.index("\n    }\n")]
    assert "'examined' => '1'" in body, "the Exams Page no longer defaults to examined titles"
    view = _read("app/resources/views/civil-service/exams.blade.php")
    assert '<input type="hidden" name="examined" value="0">' in view, "unticking would bring the default back"
    assert "titles the City has examined" in view and "jurisdictional class" in view
    assert "until DCAS publishes the class" in view


def test_the_promotion_flag_shows_wherever_exam_windows_do():
    partial = _read("app/resources/views/partials/title-explorer-results.blade.php")
    assert "'Of which promotion'" in partial and "$r['promo_windows_5y']" in partial
    assert "one window" in partial, "the explorer does not say a twin counts once"
    ov = _read("app/resources/views/titleoverview.blade.php")
    assert "$s['promo_windows_5y']" in ov and "'promo_windows_5y'" in ov[:ov.index("$rows =")]
    cmp_ = _read("app/resources/views/titles_compare.blade.php")
    assert "'promo_windows_5y'" in cmp_
    assert "promo_windows_5y" in _read("api/mcp_server.py")


def test_passed_per_vacancy_says_what_a_vacancy_is():
    """Ours is neither of the agency users' two meanings: it is the vacancies agencies named
    when they asked DCAS for names (certification requests). Hires are not published."""
    for v in ("app/resources/views/partials/title-explorer-results.blade.php",
              "app/resources/views/civil-service/exams.blade.php"):
        t = " ".join(_read(v).split())                  # the wording, whatever its line breaks
        assert "Passed per vacancy" in t and "certification request" in t, v
        assert "neither a job posting while a list was active nor a hire" in t, v
        assert "hires are not published" in t, v
    ov = _read("app/resources/views/titleoverview.blade.php")
    assert "$s['eligibles_per_vacancy']" in ov and "certification requests" in ov and "not postings, not hires" in ov
    assert "not a posting and not a hire" in _read("api/mcp_server.py")
    assert "names_per_vacancy" in ta.COLUMNS, "names certified per vacancy is kept"


def test_only_titles_in_the_citys_list_by_default_and_listed_0_brings_the_rest_back():
    # The agency users, 2026-10-27: hide the Transit, CUNY and DOE codes by default.
    assert "s.in_titles_dataset" in ta.where(ta.parse({}))[0]
    assert "s.in_titles_dataset" not in ta.where(ta.parse({"listed": "0"}))[0]


def test_the_salaried_mean_filters_beside_the_budgeted_pay_and_sorts():
    cond, params = ta.where(ta.parse({"min_salary": "40000", "max_salary": "60000"}))
    assert "s.salaried_mean_pay >= $" in cond and "s.salaried_mean_pay < $" in cond and params[-2:] == [40000, 60000]
    assert "positions_mean" not in cond, "the salary filter never reads the budgeted figure"
    for k, col in (("salary", "s.salaried_mean_pay"), ("band", "(s.band_max - s.band_min)"), ("levels", "s.levels")):
        assert ta.order_by(ta.parse({"sort": k})).startswith(col)
    for c in ("salaried_mean_pay", "levels", "band_min", "band_max", "promotes_to", "promotes_to_examined"):
        assert c in ta.COLUMNS


def test_the_share_base_follows_the_listed_switch_like_the_totals():
    # Civil Service Reform T2 (agency user's answer, 2026-10-31): hidden codes are counted in
    # no aggregate, the shares' denominator included.
    hidden, _ = ta.totals_sql(ta.parse({}))
    assert "FROM title_summary WHERE in_titles_dataset) AS all_people" in hidden
    shown, _ = ta.totals_sql(ta.parse({"listed": "0"}))
    assert "FROM title_summary) AS all_people" in shown


def test_promotion_exams_alone_use_the_same_window_rule_as_the_counts():
    # Civil Service Reform T3: a window (title, opened, closed) in which every exam GIVEN was a
    # promotion exam; postponed and canceled exams are none; the counts' five years.
    sql = re.sub(r"\s+", " ", ta.PROMOTION_ALONE_SQL)
    assert "GROUP BY 1, 2, 3, 4" in sql and "w.opened, w.closed" in sql
    assert "HAVING bool_and(lower(trim(coalesce(w.kind, ''))) = 'promotion')" in sql
    assert "NOT IN ('postponed', 'canceled', 'cancelled')" in sql and "w.closed >= $1" in sql
    rollups = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build_title_rollups.py")).read()
    assert 'NOT_GIVEN = ("postponed", "canceled", "cancelled")' in rollups, "one list of what was never given"
