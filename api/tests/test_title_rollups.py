"""The Title Explorer's rollups (build_title_rollups, docs/TITLE-EXPLORER-PLAN.md step 2).

Known answer, dry run on prod 2026-10-21: title_agency 6,848 rows, title_summary
3,519; titles with people 2,552 and with positions 1,779; totals people 292,165
(Civil List 2025), positions 291,717 (Position Schedule 2026-05-12), provisionals
13,528 (2026-08-31), open postings 1,341; 382 positions at agencies no org resolves.
Each equals its source's own count. Clerical Associate (10251): 2,763 people,
2,249 positions, 59 agencies, 3 active lists, 673 days to a list over 2 windows
(the Exams tab's figure). /titles' 2,629 rows: 0 differ from title_summary.
"""
import datetime as dt
import importlib.util
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
sys.path.insert(0, API)
_spec = importlib.util.spec_from_file_location("build_title_rollups", os.path.join(API, "build_title_rollups.py"))
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


TODAY = dt.date(2026, 10, 21)


def _merge(**over):
    src = dict(
        today=TODAY,
        titles={"10251": {"code": "10251", "title": "CLERICAL ASSOCIATE", "union_description": "DC37",
                          "bargaining_unit": "CLERICAL"}},
        cl=[{"code": "10251", "org_id": "170010068", "agency": "ADMIN FOR CHILDREN'S SVCS", "people": 10, "salaried": 9},
            {"code": "10251", "org_id": "170010826", "agency": "DEPT OF ENVIRONMENTAL PROT", "people": 4, "salaried": 4},
            {"code": "00609", "org_id": None, "agency": "N.Y.C. TRANSIT AUTHORITY", "people": 50, "salaried": 50}],
        ps=[{"code": "10251", "agency": "ADMIN FOR CHILDREN'S SERVICES", "name": "CLERICAL ASSOCIATE",
             "positions": 6, "pmin": 40000, "pmean_x_n": 6 * 50000, "pmax": 60000},
            {"code": "10251", "agency": "ADMIN FOR CHILDREN'S SERVICES", "name": "CLERICAL ASSOCIATE",
             "positions": 2, "pmin": 38000, "pmean_x_n": 2 * 70000, "pmax": 72000},
            {"code": "10251", "agency": "BRONX COMMUNITY BOARD #10", "name": "CLERICAL ASSOCIATE",
             "positions": 1, "pmin": 39000, "pmean_x_n": 39000, "pmax": 39000},
            {"code": "04905", "agency": "DEPARTMENT OF EDUCATION", "name": "SCHOOL AIDE",
             "positions": 100, "pmin": None, "pmean_x_n": None, "pmax": None}],
        ps_orgs={"ADMIN FOR CHILDREN'S SERVICES": 170010068},
        prov=[{"code": "10251", "org_id": "170010068", "agency": "ACS", "provisionals": 3, "title": "CLERICAL ASSOC"}],
        jobs=[{"code": "10251", "org_id": "170010826", "agency": "DEP", "open_postings": 2, "title": "Clerical Associate"}],
        lists={"10251": {"code": "10251", "lists": 3, "eligibles": 3721, "newest_established": dt.date(2025, 4, 30),
                         "latest_expiry": dt.date(2029, 4, 30), "title": "CLERICAL ASSOCIATE"}},
        ttl=[{"code": "10251", "days": 600, "opened": dt.date(2023, 6, 7), "closed": dt.date(2023, 6, 27)},
             {"code": "10251", "days": 700, "opened": dt.date(2022, 6, 8), "closed": dt.date(2022, 6, 28)},
             {"code": "10251", "days": None, "opened": dt.date(2024, 6, 1), "closed": dt.date(2024, 6, 20)},
             {"code": "10251", "days": None, "opened": dt.date(2026, 10, 1), "closed": dt.date(2026, 11, 30)}],
        org_names={170010068: "Administration for Children's Services", 170010826: "Department of Environmental Protection"},
        cl_year=2025, ps_publication=dt.date(2026, 5, 12), prov_date=dt.date(2026, 8, 31))
    src.update(over)
    return b.merge(**src)


def test_one_row_per_title_and_organisation_never_per_spelling():
    agency, _ = _merge()
    acs = [r for r in agency if r["title_code"] == "10251" and r["org_id"] == 170010068]
    assert len(acs) == 1, "the Civil List's and the Position Schedule's spellings of one org split into two rows"
    a = acs[0]
    assert (a["people"], a["positions"], a["provisionals"]) == (10, 8, 3)
    assert a["agency"] == "Administration for Children's Services", "an org row is named as its own page names it"
    # positions-weighted: (6*50,000 + 2*70,000) / 8, never the mean of the two means (60,000)
    assert a["positions_mean"] == 55000.0 and (a["positions_min"], a["positions_max"]) == (38000, 72000)
    board = [r for r in agency if r["agency"] == "BRONX COMMUNITY BOARD #10"]
    assert len(board) == 1 and board[0]["org_id"] is None and board[0]["positions"] == 1, \
        "an unresolved agency keeps its own row, under the source's spelling"


def test_the_summary_sums_its_agencies_and_states_each_period():
    _, summary = _merge()
    s = {r["title_code"]: r for r in summary}["10251"]
    assert (s["people"], s["positions"], s["provisionals"], s["open_postings"]) == (14, 9, 3, 2)
    assert (s["people_agencies"], s["positions_agencies"], s["agencies"]) == (2, 2, 3)
    # (8 x 55,000 + 1 x 39,000) / 9: weighted by positions, never the mean of the two agencies' means
    assert s["positions_mean"] == round((8 * 55000 + 39000) / 9, 2)
    assert (s["lists"], s["list_eligibles"]) == (3, 3721)
    assert (s["cl_year"], s["ps_publication"], s["prov_date"], s["jobs_as_of"]) == \
        (2025, dt.date(2026, 5, 12), dt.date(2026, 8, 31), TODAY)
    assert s["in_titles_dataset"] and s["title"] == "CLERICAL ASSOCIATE" and s["union_description"] == "DC37"


def test_open_postings_are_dated_by_the_citys_publication_never_the_build_day():
    """Open Data republishes NYC Jobs about weekly; "NYC Jobs, Nov 16" printed over a copy whose
    newest posting was Nov 10 (owner, 2026-11-17). The registry's last_source_updated_at wins."""
    _, summary = _merge(jobs_published=dt.date(2026, 11, 10))
    assert {r["title_code"]: r for r in summary}["10251"]["jobs_as_of"] == dt.date(2026, 11, 10)
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build_title_rollups.py"),
               encoding="utf-8").read()
    assert "last_source_updated_at::date FROM dataset_registry WHERE table_name = 'nycjobs'" in src
    assert "jobs_published=jobs_published" in src or "jobs_published," in src


def test_a_code_the_titles_dataset_omits_still_gets_a_row_and_a_name():
    _, summary = _merge()
    s = {r["title_code"]: r for r in summary}["04905"]
    assert not s["in_titles_dataset"] and s["title"] == "SCHOOL AIDE" and s["positions"] == 100
    assert s["people"] is None, "no Civil List row is None, never 0 read as 'nobody'"


def test_time_to_list_is_over_closed_windows_and_an_open_one_is_the_next_exam():
    _, summary = _merge()
    s = {r["title_code"]: r for r in summary}["10251"]
    # median of the two joined windows; the 2024 window closed with no list found; 2026 is still open
    assert (s["ttl_median_days"], s["ttl_windows"], s["ttl_closed_windows"]) == (650, 2, 3)
    assert (s["next_exam_open"], s["next_exam_close"]) == (dt.date(2026, 10, 1), dt.date(2026, 11, 30))
    assert s["last_exam_close"] == dt.date(2024, 6, 20)


def test_every_source_pads_its_title_code_and_the_civil_list_is_one_calendar_year():
    for name in ("CL_SQL", "PS_SQL", "JOBS_SQL", "LISTS_SQL", "TITLES_SQL"):
        sql = getattr(b, name)
        assert "lpad(trim(" in sql and ", 5, '0')" in sql, f"{name} joins on an unpadded title code"
    assert '"CALENDAR YEAR" = $1' in b.CL_SQL, "the Civil List is read across years: a person counts once per year"
    assert '"PUBLICATION DATE" = $1' in b.PS_SQL and "report_date = $1" in b.PROV_SQL


def test_a_list_is_an_exam_number_never_a_candidates_list_number():
    sql = b.LISTS_SQL
    assert 'count(DISTINCT trim("Exam No"))' in sql
    assert '"List No")' not in sql.split("AS lists")[0], "lists counts candidates' places on the list again"


def test_the_build_is_one_transaction_that_a_dry_run_rolls_back():
    src = _read("api/build_title_rollups.py")
    fn = src[src.index("async def build("):src.index("async def rebuild_title_rollups_hook")]
    assert "async with conn.transaction():" in fn
    assert fn.index("if not apply:") < fn.index("RENAME TO"), "a dry run reaches the swap"
    assert "refusing swap" in fn and "built nothing" in fn


def test_each_source_reruns_the_rollups_after_its_own_hooks():
    sched = _read("api/data_scheduler.py")
    i = sched.index('for _tbl in ("civillist", "positionschedule", "provisionals", "nycjobs", "civillistactive",')
    block = sched[i:i + 300]
    assert '"nyccivilservicetitles"' in block and "append(rebuild_title_rollups_hook)" in block
    assert sched.index("append(rebuild_provisionals_hook)") < i, \
        "on provisionals the rollups run before the table they read is rebuilt"
    ttl = _read("api/build_time_to_list.py")
    assert 'if args.apply and res["status"] == "ok":' in ttl and "rebuild_title_rollups_hook(conn)" in ttl


def test_the_profile_route_reads_the_rollups_before_the_generic_table_route():
    main = _read("api/main.py")
    i = main.index("@app.get('/get/titles/{id}/profile'")
    assert i < main.index("@app.get('/get/titles/{id}/{tbl}'"), "the generic route would take 'profile' as a table"
    fn = main[i:main.index("\n@app.", i + 1)]
    assert "_title_code(id)" in fn and "FROM title_summary" in fn and "FROM title_agency" in fn


def test_site_consistency_compares_the_pages_that_repeat_these_figures():
    sc = _read("api/site_consistency.py")
    for name in ("the_titles_tiles_count_the_rollups_positions",
                 "the_low_pay_page_states_the_explorers_totals",
                 "each_title_headers_newest_year_is_the_rollups_people",
                 "each_titles_eligible_list_figure_is_its_candidates_tabs_total",
                 "each_titles_positions_tab_totals_the_rollups_positions"):
        assert re.search(rf"@check\ndef {name}\(", sc), f"{name} is not a registered check"


def test_titles_dashboard_reads_the_rollups_never_a_source_table():
    """/titles' dashboard_data.json (generate_dashboard) prints each title's positions,
    agencies and people from title_summary/title_agency: measured 2026-10-21, 0 of
    2,629 /titles rows changed when it moved onto them."""
    gen = _read("api/generate_dashboard.py")
    code = "\n".join(l for l in gen.split("\n") if not l.lstrip().startswith("#"))
    body = code[code.index("async def generate("):]
    for table in ("positionschedule", "civillist", "civillistactive"):
        assert not re.search(rf"FROM\s+{table}\b", body), f"generate_dashboard counts from {table} itself again"
    assert "FROM title_summary" in body and "FROM title_agency" in body
    assert "title_summary is missing" in body, "a missing rollup must fail, never write an empty dashboard"


def test_the_dashboard_is_regenerated_after_the_rollups_and_never_before_them():
    sched = _read("api/data_scheduler.py")
    assert "generate_titles_dashboard" not in sched, \
        "a hook regenerates /titles before the rollups it reads are rebuilt"
    hook = _read("api/build_title_rollups.py")
    fn = hook[hook.index("async def rebuild_title_rollups_hook("):hook.index("async def main(")]
    assert fn.index("await build(conn, apply=True)") < fn.index("await generate_titles_dashboard(conn)")
    assert fn.index('raise RuntimeError') < fn.index("await generate_titles_dashboard(conn)"), \
        "a failed build still regenerates the dashboard"


def test_a_hand_run_regenerates_the_dashboard_too():
    src = _read("api/build_title_rollups.py")
    fn = src[src.index("async def main("):]
    assert 'if args.apply and res["status"] == "ok":' in fn and "await generate_titles_dashboard(conn)" in fn, \
        "a hand --apply swaps the rollups and leaves /titles on the old figures"


def test_exams_offered_list_life_and_names_per_vacancy():
    """Windows in the last five years count once each (open ones too); list life and
    certifications come from build_list_outcomes' aggregates (2026-10-22 on prod: of
    the 341 titles with more than 100 people, 211 had no window tied to them in 5 years)."""
    _, summary = _merge(life={"10251": {"code": "10251", "lists_terminated": 2, "life_days": 1461}},
                        certs={"10251": {"code": "10251", "certs": 9, "names": 93836, "vacancies": 3490}})
    s = {r["title_code"]: r for r in summary}["10251"]
    # fixture windows close 2023-06-27, 2022-06-28, 2024-06-20 and 2026-11-30: all within five years of 2026-10-21
    assert s["exam_windows_5y"] == 4
    assert (s["list_life_days"], s["lists_terminated"]) == (1461, 2)
    assert (s["certs_5y"], s["cert_names_5y"], s["cert_vacancies_5y"]) == (9, 93836, 3490)
    assert s["names_per_vacancy"] == 26.9
    other = {r["title_code"]: r for r in summary}["04905"]
    assert other["names_per_vacancy"] is None and other["exam_windows_5y"] == 0


def test_certifications_count_each_certification_once_per_title():
    assert "DISTINCT ON (title_code, cert_issue_no)" in b.CERT_SQL and "certified >= $1" in b.CERT_SQL


def test_salaried_staff_are_counted_by_the_rates_own_scale():
    """The agency users' default size (2026-10-23): salaried staff, never hourly ones.
    Prod 2026-10-23: every 2025 rate is under $1,000 or $16,185 and over, save 50 rows."""
    agency, summary = _merge()
    s = {r["title_code"]: r for r in summary}["10251"]
    assert (s["people"], s["salaried"]) == (14, 13)
    acs = [r for r in agency if r["title_code"] == "10251" and r["org_id"] == 170010068][0]
    assert acs["salaried"] == 9
    sql = re.sub(r"\s+", " ", b.CL_SQL)
    assert f">= {b.SALARIED_MIN})::int AS salaried" in sql and "SALARY RATE" in sql
    assert 1000 < b.SALARIED_MIN < 16185
    assert "salaried int" in b._DDL["title_agency"] and "salaried int" in b._DDL["title_summary"]
    assert "salaried" in b.AGENCY_COLS and "salaried" in b.SUMMARY_COLS


def test_a_code_no_city_source_names_says_who_holds_it():
    _, summary = _merge()
    s = {r["title_code"]: r for r in summary}["00609"]
    assert s["title"] is None, "a name is never invented for a code no City source names"
    assert s["held_at"] == "N.Y.C. TRANSIT AUTHORITY" and not s["in_titles_dataset"]
    assert {r["title_code"]: r for r in summary}["10251"]["held_at"] == "Administration for Children's Services"
    assert "held_at text" in b._DDL["title_summary"] and "held_at" in b.SUMMARY_COLS


# ── Exams, the agency users' answers of 2026-10-23 (docs/TITLE-EXPLORER-PLAN.md §11) ──

def _w(code, opened, closed, kind, key):
    return {"code": code, "exam_key": key, "kind": kind, "days": None, "opened": opened, "closed": closed}


def test_a_promotion_exam_and_its_open_competitive_twin_are_one_window_and_flagged():
    """Prod 2026-10-23: 10001 had 0162 Open Competitive and 0565 Promotion, both 2020-02-05 to
    2020-02-25 (110 such groups, 227 windows). A window is (title, opened, closed)."""
    d = dt.date
    ttl = [_w("10001", d(2022, 2, 5), d(2022, 2, 25), "Open Competitive", "0162"),
           _w("10001", d(2022, 2, 5), d(2022, 2, 25), "Promotion", "0565"),       # its twin: same window
           _w("10001", d(2024, 3, 1), d(2024, 3, 21), "Promotion", "4001"),       # promotion alone
           _w("10001", d(2025, 5, 1), d(2025, 5, 21), "QIE", "5001"),             # QIE counts
           _w("10001", d(2025, 9, 1), d(2025, 9, 21), "Qualified Incumbent Exam", "5002"),
           _w("10001", d(2026, 1, 5), d(2026, 1, 25), "Open Competitive", "6001"),
           _w("10001", d(2026, 1, 5), d(2026, 1, 25), "Open Competitive", "6001")]  # a repeated row
    s = {r["title_code"]: r for r in _merge(ttl=ttl)[1]}["10001"]
    assert s["exam_windows_5y"] == 5, "a promotion exam given with its open-competitive twin counted twice"
    assert s["promo_windows_5y"] == 2, "the promotional flag counts windows that had a promotion exam"
    assert "kind" in re.sub(r"\s+", " ", b.TTL_SQL), "the build cannot tell a promotion exam without its kind"


def test_postponed_and_canceled_exams_count_in_neither_and_old_windows_drop_out():
    d = dt.date
    ttl = [_w("20001", d(2025, 1, 1), d(2025, 1, 21), "Open Competitive", "1"),
           _w("20001", d(2025, 6, 1), d(2025, 6, 21), "POSTPONED", "2"),
           _w("20001", d(2025, 7, 1), d(2025, 7, 21), "CANCELED", "3"),
           _w("20001", d(2025, 8, 1), d(2025, 8, 21), "Canceled", "4"),
           _w("20001", d(2025, 8, 1), d(2025, 8, 21), "Promotion", "5"),            # given: counts
           _w("20001", d(2025, 9, 1), d(2025, 9, 21), "canceled", "6"),
           _w("20001", d(2019, 1, 1), d(2019, 1, 21), "Promotion", "7")]           # older than five years
    s = {r["title_code"]: r for r in _merge(ttl=ttl)[1]}["20001"]
    assert (s["exam_windows_5y"], s["promo_windows_5y"]) == (2, 1)
    only_cancelled = {r["title_code"]: r for r in _merge(ttl=[_w("30001", d(2025, 1, 1), d(2025, 1, 2), "CANCELED", "9")])[1]}
    assert only_cancelled["30001"]["exam_windows_5y"] == 0 and not only_cancelled["30001"]["ever_examined"]


def test_a_postponed_or_canceled_window_is_never_the_next_or_the_last_exam():
    """build_title_rollups (handoff 2026-10-23, #1009's judgement call): the Title Overview and
    Compare printed a canceled window as "Next exam window" or "the last one closed"."""
    d = dt.date
    ttl = [_w("40001", d(2024, 3, 1), d(2024, 3, 21), "Open Competitive", "1"),
           _w("40001", d(2025, 2, 1), d(2025, 2, 21), "CANCELED", "2"),           # later, never given
           _w("40001", d(2026, 10, 1), d(2026, 10, 30), "POSTPONED", "3"),        # ahead, never given
           _w("40001", d(2026, 12, 1), d(2026, 12, 21), "Promotion", "4")]        # ahead, given
    s = {r["title_code"]: r for r in _merge(ttl=ttl)[1]}["40001"]
    assert s["last_exam_close"] == d(2024, 3, 21), "a canceled window read as the last exam"
    assert (s["next_exam_open"], s["next_exam_close"]) == (d(2026, 12, 1), d(2026, 12, 21)), \
        "a postponed window read as the next exam"
    only = {r["title_code"]: r for r in _merge(ttl=[_w("40002", d(2026, 11, 1), d(2026, 11, 20), "Canceled", "5"),
                                                   _w("40002", d(2025, 1, 1), d(2025, 1, 20), "postponed", "6")])[1]}
    assert (only["40002"]["next_exam_close"], only["40002"]["last_exam_close"]) == (None, None)
    # Time to list keeps every closed window: the title's Exams tab counts them the same way.
    assert s["ttl_closed_windows"] == 2


# ── The title page's Overview (owner, 2026-10-26: Overview A on the design canvas) ──

def test_a_title_says_how_many_postings_were_seen_and_when_the_last_closed():
    """job_posting_seen keeps every posting since 2026-03-17 (build_job_snapshot), so a title
    with nothing open can say when its last posting closed; a title never posted says 0."""
    postings = {"10251": {"code": "10251", "postings_seen": 41, "last_posted": dt.date(2026, 10, 14),
                          "last_closed": dt.date(2026, 10, 1)}}
    s = {r["title_code"]: r for r in _merge(postings=postings, seen_since=dt.date(2026, 3, 17))[1]}
    assert (s["10251"]["postings_seen"], s["10251"]["last_posting_closed"]) == (41, dt.date(2026, 10, 1))
    assert s["10251"]["jobs_seen_since"] == dt.date(2026, 3, 17)
    assert (s["00609"]["postings_seen"], s["00609"]["last_posting_closed"]) == (0, None)
    sql = re.sub(r"\s+", " ", b.POSTINGS_SEEN_SQL)
    assert "FILTER (WHERE post_until < $1)" in sql, "an open posting's date read as the last one closed"


def test_title_list_is_one_row_per_list_and_agrees_with_the_summary():
    """A list is one exam number, as LISTS_SQL counts `lists`; the build refuses to swap
    when title_list's names and title_summary's list_eligibles disagree."""
    sql = re.sub(r"\s+", " ", b.TITLE_LIST_SQL)
    assert "GROUP BY 1, 2" in sql and 'nullif(trim("Exam No"), \'\')' in sql
    assert "FROM civillistactive WHERE trim(coalesce(\"List Title Code\", '')) <> ''" in sql, \
        "title_list reads other rows than LISTS_SQL, so their totals can drift"
    for col in ("Published Date", "Established Date", "Anniversary Date", "Extension Date"):
        assert b._mdy(f'"{col}"') in b.TITLE_LIST_SQL, f"{col} is read as text, not a date"
    for credit in ('"Residency Credit"', '"Veteran Credit"', '"Parent Lgy Credit"', '"Sibling Lgy Credit"'):
        assert f"trim(coalesce({credit}, '')) <> ''" in b.TITLE_LIST_SQL, f"{credit} is not counted on each list"
    assert "title_list" in b.TABLES
    for col in b.LIST_COLS:
        assert re.search(rf"\b{col}\b", b._DDL["title_list"]), col
    src = _read("api/build_title_rollups.py")
    fn = src[src.index("async def build("):src.index("async def rebuild_title_rollups_hook")]
    assert 'copy_records_to_table("title_list_new"' in fn
    assert fn.index('stats["list_names"] != stats["summary_list_eligibles"]') < fn.index("RENAME TO")


def test_the_snapshot_runs_before_the_rollups_that_read_it():
    sched = _read("api/data_scheduler.py")
    assert sched.index('POST_INGEST_HOOKS.setdefault("nycjobs", []).append(snapshot_job_postings_hook)') < \
        sched.index("append(rebuild_title_rollups_hook)"), "the rollups read the previous load's postings"


def test_the_profile_serves_the_lists_and_survives_a_build_that_has_not_written_them():
    main = _read("api/main.py")
    i = main.index("@app.get('/get/titles/{id}/profile'")
    fn = main[i:main.index("\n@app.", i + 1)]
    assert "FROM title_list WHERE title_code = $1" in fn and "'lists': lists" in fn
    # SELECT * (2026-10-27): every column the build writes, the credits and the certification
    # progress among them, without a deploy that predates the build naming a missing column.
    assert "SELECT * FROM title_list WHERE title_code = $1" in fn, "the Candidates tab's credits are not served"
    j = fn.index("FROM title_list")
    assert "except asyncpg.exceptions.UndefinedTableError" in fn[j:], "a deploy before the build 500s the profile"


def test_ever_examined_is_any_list_window_ended_list_or_certification_on_record():
    """Prod 2026-10-23: of the 250 listed titles with 100+ people, 160 have any of these."""
    d = dt.date
    _, summary = _merge(
        titles={c: {"code": c, "title": c} for c in ("A0001", "A0002", "A0003", "A0004", "A0005", "A0006")},
        lists={"A0001": {"code": "A0001", "lists": 1, "eligibles": 40, "newest_established": None,
                         "latest_expiry": None, "title": None}},
        ttl=[_w("A0002", d(2001, 1, 1), d(2001, 1, 21), "Open Competitive", "1")],   # a window, however old
        life={"A0003": {"code": "A0003", "lists_terminated": 1, "life_days": 900}},
        certs={"A0004": {"code": "A0004", "certs": 1, "names": 5, "vacancies": 2}},
        certs_ever={"A0005"})                                                         # a certification, any year
    s = {r["title_code"]: r for r in summary}
    assert [s[c]["ever_examined"] for c in ("A0001", "A0002", "A0003", "A0004", "A0005", "A0006")] == \
        [True, True, True, True, True, False]
    assert "ever_examined boolean NOT NULL" in b._DDL["title_summary"] and "ever_examined" in b.SUMMARY_COLS
    assert "FROM list_certification" in b.EVER_CERT_SQL and "certified" not in b.EVER_CERT_SQL, \
        "ever examined must see a certification of any year, not only the last five"
    src = _read("api/build_title_rollups.py")
    assert "certs_ever=certs_ever" in src and "EVER_CERT_SQL" in src[src.index("async def _gather"):]


def test_passed_per_vacancy_is_names_on_active_lists_over_certification_vacancies():
    _, summary = _merge(certs={"10251": {"code": "10251", "certs": 9, "names": 93836, "vacancies": 3490}})
    s = {r["title_code"]: r for r in summary}
    assert s["10251"]["eligibles_per_vacancy"] == 1.1          # 3,721 on the active lists over 3,490 vacancies
    assert s["10251"]["names_per_vacancy"] == 26.9, "names certified per vacancy is kept beside it"
    assert s["04905"]["eligibles_per_vacancy"] is None, "no vacancies: no ratio, never zero"
    for col, ddl in (("promo_windows_5y", "promo_windows_5y int"), ("eligibles_per_vacancy", "eligibles_per_vacancy numeric")):
        assert col in b.SUMMARY_COLS and ddl in b._DDL["title_summary"]


# ── 2026-10-27: how far each list's certification has gone ───────────────────────

def test_each_list_meets_its_certifications_on_title_and_padded_exam_key():
    lists = [{"title_code": "70112", "exam_no": "300", "names": 10},     # active lists print "300"
             {"title_code": "70112", "exam_no": "2060", "names": 31309}]
    certs = [{"title_code": "70112", "exam_key": "0300", "certs": 2, "last_certified": dt.date(2026, 9, 1), "reached": 950},
             {"title_code": "99999", "exam_key": "2060", "certs": 9, "last_certified": None, "reached": 1}]
    real = importlib.util.spec_from_file_location("_es", os.path.join(API, "modules", "examschedule.py"))
    es = importlib.util.module_from_spec(real); real.loader.exec_module(es)
    b.examschedule = es                                   # conftest stands `modules` in with a mock
    out = b.with_certifications(lists, certs)
    assert (out[0]["certs"], out[0]["reached"]) == (2, 950), "the raw exam number met its padded key"
    assert (out[1]["certs"], out[1]["reached"], out[1]["last_certified"]) == (0, None, None), \
        "another title's certifications never count"
    assert {"certs", "last_certified", "reached"} <= set(b.LIST_COLS)


def test_the_certification_summary_keeps_how_far_it_reached_and_never_a_name():
    src = open(os.path.join(API, "build_list_outcomes.py"), encoding="utf-8").read()
    sel = re.search(r'"list_certification": \("a9md-ynri", \{\s*"\$select": \((.*?)\),\s*"\$group"', src, re.S).group(1)
    assert "max(list_no) as reached" in sel
    for name in ("first_name", "last_name", "mi"):
        assert not re.search(rf"\b{name}\b", sel), "aggregates only: no candidate's name reaches Databook"


def test_the_lists_endpoint_reads_whatever_columns_the_built_table_has():
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    assert "'SELECT * FROM title_list WHERE title_code = $1" in main


# ── Salaried mean pay and room to grow (owner D21; the agency users, 2026-10-23 and 10-27) ──

def _pay_merge(**over):
    cl = [{"code": "10251", "org_id": "170010068", "agency": "ACS", "people": 10, "salaried": 9, "salaried_in_band": 9,
           "salaried_pay": 9 * 50000, "salaried_min": 48000, "salaried_max": 52000},
          {"code": "10251", "org_id": "170010826", "agency": "DEP", "people": 4, "salaried": 1, "salaried_in_band": 1,
           "salaried_pay": 90000, "salaried_min": 90000, "salaried_max": 90000}]
    return _merge(cl=cl, **over)


def test_salaried_mean_pay_is_weighted_by_people_never_a_mean_of_the_agencies_means():
    agency, summary = _pay_merge()
    s = {r["title_code"]: r for r in summary}["10251"]
    # (9 x 50,000 + 1 x 90,000) / 10 = 54,000; the agencies' means averaged would read 70,000.
    assert s["salaried_mean_pay"] == 54000.0
    by = {r["org_id"]: r for r in agency if r["title_code"] == "10251"}
    assert (by[170010068]["salaried_mean_pay"], by[170010826]["salaried_mean_pay"]) == (50000.0, 90000.0)
    assert all(not any(k.startswith("_") for k in r) for r in agency), "a working field never reaches the table"


def test_the_mean_leaves_out_rates_outside_the_band_and_says_how_many_while_the_range_keeps_them():
    # Agency user's answer, 2026-10-31 (Civil Service Reform T7), reversing D21's "kept".
    cl = [{"code": "10251", "org_id": "170010068", "agency": "ACS", "people": 10, "salaried": 9, "salaried_in_band": 7,
           "salaried_pay": 7 * 50000, "salaried_min": 21000, "salaried_max": 150000}]
    agency, summary = _merge(cl=cl)
    s = {r["title_code"]: r for r in summary}["10251"]
    assert s["salaried_mean_pay"] == 50000.0, "7 in-band rates over 7, never over all 9"
    assert s["salaried_outside_band"] == 2
    assert (s["salaried_min_pay"], s["salaried_max_pay"]) == (21000.0, 150000.0), "the range paid keeps every salaried rate"
    sql = re.sub(r"\s+", " ", b.CL_SQL)
    assert "LEFT JOIN band b ON b.code = c.code" in sql, "a title with no published band keeps every rate"
    assert "c.rate BETWEEN b.band_min AND b.band_max" in sql and "b.band_min IS NULL OR b.band_max IS NULL" in sql
    assert f"count(*) FILTER (WHERE c.rate >= {b.SALARIED_MIN} AND {b._IN_BAND})::int AS salaried_in_band" in sql
    for c in ("salaried_outside_band", "salaried_min_pay", "salaried_max_pay"):
        assert c in b.SUMMARY_COLS and c in b._DDL["title_summary"], c


def test_hourly_rows_are_left_out_of_the_salaried_mean():
    sql = re.sub(r"\s+", " ", b.CL_SQL)
    assert f"sum(c.rate) FILTER (WHERE c.rate >= {b.SALARIED_MIN} AND {b._IN_BAND}) AS salaried_pay" in sql
    _, summary = _merge(cl=[{"code": "10251", "org_id": "170010068", "agency": "ACS", "people": 5, "salaried": 0, "salaried_pay": None}])
    assert {r["title_code"]: r for r in summary}["10251"]["salaried_mean_pay"] is None, "no salaried row, no mean (never $0)"


def test_levels_and_band_come_from_the_titles_dataset_annual_rates_only():
    sql = re.sub(r"\s+", " ", b.BANDS_SQL)
    assert "FROM nyccivilservicetitles" in sql and 'count(DISTINCT nullif(trim("Assignment Level"), \'\'))' in sql
    assert sql.count(f">= {b.SALARIED_MIN}) AS band_") == 2, "an hourly line never widens a yearly band"
    _, summary = _merge(bands={"10251": {"levels": 3, "band_min": 40000, "band_max": 72000}})
    s = {r["title_code"]: r for r in summary}["10251"]
    assert (s["levels"], s["band_min"], s["band_max"]) == (3, 40000, 72000)
    other = {r["title_code"]: r for r in summary}["04905"]
    assert (other["levels"], other["band_min"], other["band_max"]) == (None, None, None)


def test_promotes_to_examined_counts_destinations_with_a_promotion_window_in_five_years():
    titles = {"10251": {"code": "10251", "title": "CLERICAL ASSOCIATE"}, "10252": {"code": "10252", "title": "SUPERVISOR"},
              "10253": {"code": "10253", "title": "PRINCIPAL"}}
    ttl = [{"code": "10252", "days": None, "kind": "Promotion", "opened": dt.date(2025, 1, 2), "closed": dt.date(2025, 1, 20)},
           # a promotion exam that was never given is no window
           {"code": "10253", "days": None, "kind": "CANCELED", "opened": dt.date(2025, 3, 2), "closed": dt.date(2025, 3, 20)}]
    edges = [{"from_code": "10251", "to_code": "10252"}, {"from_code": "10251", "to_code": "10253"},
             {"from_code": "10251", "to_code": "10252"}]
    _, summary = _merge(titles=titles, ttl=ttl, edges=edges)
    s = {r["title_code"]: r for r in summary}
    assert (s["10251"]["promotes_to"], s["10251"]["promotes_to_examined"]) == (2, 1)
    assert (s["10252"]["promotes_to"], s["10252"]["promotes_to_examined"]) == (0, 0)


def test_the_new_columns_are_written_and_read_where_the_table_is_declared():
    for c in ("salaried_mean_pay", "levels", "band_min", "band_max", "promotes_to", "promotes_to_examined"):
        assert c in b.SUMMARY_COLS and c in b._DDL["title_summary"], c
    assert "salaried_mean_pay" in b.AGENCY_COLS and "salaried_mean_pay" in b._DDL["title_agency"]


def test_names_placed_on_lists_in_five_years_count_active_and_ended_lists_established_since():
    """The Exams page's "names placed on lists, 5 yrs" (an agency user, 2026-11-14): every list
    ESTABLISHED in five years, active or since ended, and nothing older."""
    _, summary = _merge(placed={"10251": 5448})
    by = {r["title_code"]: r for r in summary}
    assert by["10251"]["list_names_5y"] == 5448
    assert all(r["list_names_5y"] is None for c, r in by.items() if c != "10251")
    assert "list_names_5y" in b.SUMMARY_COLS and "list_names_5y int" in b._DDL["title_summary"]
    for sql in (b.PLACED_ACTIVE_SQL, b.PLACED_TERMINATED_SQL):
        assert ">= $1" in sql, "a list established before the five-year cut must not count"
    assert 'FROM civillistactive' in b.PLACED_ACTIVE_SQL and 'FROM list_terminated' in b.PLACED_TERMINATED_SQL
