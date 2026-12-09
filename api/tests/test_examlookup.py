"""MCP get_exams (modules/examlookup, owner 2026-10-28): "when is the next police officer
exam?" answered from DCAS's schedule, open windows first, then the next to open, with the
notice's details marked AI-read."""
import datetime
import importlib.util
import os
import sys

_API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


es = _load("examschedule")
el = _load("examlookup")
TODAY = datetime.date(2026, 10, 28)


def row(num, title, start, end, code="70210", kind="OC"):
    return {"title_code": code, "exam_title": title, "exam_number": num, "application_period_start": start,
            "application_period_end_date": end, "open_competitive_promotion": kind, "data_current_as_of": "10/20/2026"}


ROWS = [row("7315", "POLICE OFFICER", "11/02/2026", "11/16/2026"),
        row("6315", "POLICE OFFICER", "11/05/2025", "11/25/2025"),
        row("7400", "POLICE CADET", "10/01/2026", "10/31/2026", code="70215"),
        row("7016", "SANITATION WORKER", "10/10/2026", "11/05/2026", code="80609")]


def wins():
    w = es.windows(ROWS)
    w[0]["notice"] = None
    for x in w:
        if x["exam_key"] == "7315":
            x["notice"] = {"fee_usd": 39.0, "fee_waiver": None, "test_kind": "computer-based", "test_date": None,
                           "requirements": ["High school diploma or GED", "62 college credits by appointment"]}
    return w


def test_the_next_police_officer_exam_leads_with_its_dates_fee_and_title_page():
    t = el.text(wins(), "2026-10-20", TODAY, query_text="police officer")
    assert t.startswith("2 exam window(s) match \"police officer\": 0 accepting applications now, 1 opening later, 1 closed")
    first = t.split("\n\n")[1]
    assert first.startswith("**Exam 7315: POLICE OFFICER** (OC): opens later; applications November 2, 2026 to November 16, 2026")
    assert "https://databook.nyc/t/70210" in first
    assert "fee $39" in first and "as an AI model read it" in first and "High school diploma" in first
    assert "POLICE CADET" not in t, "every word of the query must be in the title"
    assert t.index("7315") < t.index("6315")
    assert "https://databook.nyc/jobs-exams" in t and "as of 2026-10-20" in t


def test_open_windows_come_first_and_a_number_or_code_finds_one_exam():
    t = el.text(wins(), None, TODAY)
    assert t.index("POLICE CADET") < t.index("SANITATION WORKER") < t.index("7315") < t.index("6315")
    assert "ACCEPTING APPLICATIONS NOW" in t.split("\n\n")[1]
    one = el.text(wins(), None, TODAY, exam_number="07315")
    assert "1 exam window(s)" in one and "7315" in one and "6315" not in one
    assert "SANITATION" in el.text(wins(), None, TODAY, query_text="80609")


def test_no_match_says_what_the_schedule_holds():
    t = el.text(wins(), None, TODAY, query_text="astronaut")
    assert t.startswith("No exam on DCAS's schedule matches \"astronaut\"")


def test_an_exam_with_no_published_dates_is_listed_never_a_crash():
    # 2026-11-08: get_exams("deputy sheriff") failed with `Invalid isoformat string: ''`: the
    # schedule has windows whose application dates are blank.
    w = es.windows([row("7001", "DEPUTY CITY SHERIFF", "", "", code="30312")])
    t = el.text(w, None, TODAY, query_text="deputy sheriff")
    assert "Exam 7001: DEPUTY CITY SHERIFF" in t
    assert "application dates not yet published" in t
    half = es.windows([row("7002", "DEPUTY CITY SHERIFF", "11/02/2026", "", code="30312")])
    assert "a date not yet published" in el.text(half, None, TODAY, query_text="deputy sheriff")


def test_an_exam_with_no_fee_read_says_the_fee_is_in_the_notice():
    # 2026-12-02: get_exams for exam 7316 printed no fee and no word about one. The schedule
    # has no fee column; the fee is only in the notice, read after it is posted.
    t = el.text(wins(), "2026-07-22", TODAY, exam_number="6315")
    assert "Fee: not read by Databook for this exam; the fee is stated in the official notice of examination" in t
    one = el.text(wins(), "2026-07-22", TODAY, exam_number="7315")
    assert "fee $39" in one and "Fee: not read" not in one


def test_a_fee_waiver_reads_as_words_never_as_a_boolean():
    # The tool printed "fee $0 (True)" for every Police Officer exam (2026-12-02).
    w = wins()
    for x in w:
        if x["exam_key"] == "7315":
            x["notice"]["fee_waiver"] = True
    t = el.text(w, None, TODAY, exam_number="7315")
    assert "(True)" not in t and "fee $39 (the notice says it can be waived for some candidates)" in t
    for x in w:
        if x["exam_key"] == "7315":
            x["notice"]["fee_waiver"] = False
    t = el.text(w, None, TODAY, exam_number="7315")
    assert "(False)" not in t and "waived" not in t


def test_the_schedule_date_is_said_to_be_the_citys_publication():
    t = el.text(wins(), "2026-07-22", TODAY, exam_number="7315")
    assert "as of 2026-07-22 (the schedule's own date: the City republishes it about once a year" in t
