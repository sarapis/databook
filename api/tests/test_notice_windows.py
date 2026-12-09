"""Exam windows from DCAS's own notices, where DCAS's schedule skips the year (owner 2026-11-15).

The schedule (NYC Open Data 4ptz-hmtc) holds no FY2025 exam at all and 3 of FY2021's, though
lists were established from them, so titles with a 2025 list read "no exam window". The
notices state each window in words; modules/noticewindows parses them by rule (no model).

Known answer, measured 2026-11-15 on the 200 notices prod's pdf-ocr had read (exam_notice ⋈
pdf_text) against the schedule's own windows: all 200 parse; 170 give the schedule's exact
window, 10 the same open date with a later close (an extended deadline), and 20 a later
window (rescheduled exams: the notice is DCAS's current version, the snapshot the plan).
"""
import datetime as dt
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, "modules", f"{name}.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


nw, es = _load("noticewindows"), _load("examschedule")

# pdf-ocr's real text shape: the page's columns interleaved (prod pdf_text, exam 7047).
SINGLE = ("ZOHRAN KWAME  DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES MAMDANI   Mayor BUREAU OF "
          "EXAMINATIONS  YUME KITASEI  Commissioner NOTICE OF EXAMINATION  MANAGEMENT AUDITOR  Exam No. 7047"
          "  WHEN TO APPLY: From: October 7, 2026 APPLICATION FEE: $82.00  To: October 27, 2026 Paying by "
          "credit, debit, or gift card  incurs a nonrefundable 2.00% service fee.")
SPACED = ("BILL DE BLASIO Mayor DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES N O T I C E O F E X A M I N A "
          "T I O N ASSISTANT CITY ASSESSOR Exam No. 1100 WHEN TO APPLY: From: July 8, 2020 To: July 28, 2020 "
          "APPLICATION FEE: $68.00")
MULTI = ("NOTICE OF EXAMINATION Commissioner POLICE OFFICER Exam Nos. 6314, 6315, 6316, 6323, 6318, 6319, "
         "6320, 6321, and 6322 AMENDED NOTICE - January 14, 2026 ... Exam No. Application & Scheduling Period "
         "Testing Period 6318 February 2, 2026 – February 17, 2026 March 2, 2026 – March 14, 2026 "
         "6319 March 2, 2026 – March 16, 2026 April 1, 2026 – April 11, 2026")


def test_a_notice_gives_its_window_from_the_interleaved_text():
    p = nw.parse(SINGLE)
    assert (p["exam_no"], p["opened"], p["closed"]) == ("7047", dt.date(2026, 10, 7), dt.date(2026, 10, 27))
    assert p["title"] == "MANAGEMENT AUDITOR"
    s = nw.parse(SPACED)
    assert (s["exam_no"], s["opened"], s["closed"], s["title"]) == \
        ("1100", dt.date(2020, 7, 8), dt.date(2020, 7, 28), "ASSISTANT CITY ASSESSOR")


def test_a_multi_exam_notice_gives_each_exam_its_own_row_never_the_umbrella_dates():
    p = nw.parse(MULTI, "6319")
    assert (p["exam_no"], p["opened"], p["closed"]) == ("6319", dt.date(2026, 3, 2), dt.date(2026, 3, 16))
    assert p["title"] == "POLICE OFFICER"
    assert nw.parse(MULTI)["error"] == "multi-exam notice"
    assert nw.parse(MULTI, "6322")["error"].startswith("multi-exam notice: no row")


def test_text_without_a_window_is_an_error_not_a_guess():
    assert nw.parse("")["error"] == "no text"
    assert nw.parse("NOTICE OF EXAMINATION CLERK Exam No. 5001 APPLICATION FEE: $54")["error"] == "no WHEN TO APPLY"
    assert nw.parse(SINGLE.replace("October 27, 2026", "October 27, 2028"))["error"].startswith("implausible")


def test_the_exam_number_names_its_fiscal_year():
    assert nw.exam_fiscal_year("5027", dt.date(2025, 11, 5)) == 2025      # FY2026 list, FY2025 exam
    assert nw.exam_fiscal_year("1100", dt.date(2021, 9, 1)) == 2021
    assert nw.exam_fiscal_year("6301", dt.date(2026, 3, 1)) == 2026        # same-year list
    assert nw.exam_fiscal_year("0300", dt.date(2020, 2, 1)) == 2020
    assert nw.exam_fiscal_year("D123", dt.date(2020, 2, 1)) is None


def _list(no, est, code="10251", agency="OPEN COMPETITIVE"):
    return {"exam_no": no, "established_date": est + "T00:00:00.000", "list_title_code": code,
            "list_agency_desc": agency, "candidates": "3"}


def test_a_target_is_a_list_whose_exams_year_has_no_window_on_the_schedule():
    wins = es.windows([{"exam_number": "4001", "application_period_start": "01/03/2024",
                        "application_period_end_date": "01/23/2024", "data_current_as_of": "07/22/2025"}])
    t = nw.targets([_list("5027", "2025-11-05"), _list("5027", "2026-01-02", agency="POLICE DEPARTMENT"),
                    _list("5536", "2025-06-01", code="91542", agency="DEPT OF ENVIRONMENT PROT"),
                    _list("4001", "2024-12-01"),              # the schedule has FY2024's window
                    _list("0999", "2010-01-01")],             # before FIRST_FY
                   wins)
    assert [(x["exam_key"], x["notice_year"]) for x in t] == [("5027", 2025), ("5536", 2025)]
    a, b = t
    assert a["noe_url"].endswith("/20255027000.pdf") and a["kind"] == "Open Competitive"
    assert a["list_established"] == dt.date(2025, 11, 5)
    assert b["kind"] == "Promotion" and b["title_code"] == "91542"


def test_a_notice_is_used_only_when_it_agrees_with_its_list():
    t = {"exam_key": "5027", "notice_year": 2025, "list_established": dt.date(2025, 11, 5)}
    good = {"exam_no": "5027", "opened": dt.date(2024, 7, 10), "closed": dt.date(2024, 8, 27)}
    assert nw.accept(t, good) is None
    assert nw.accept(t, {**good, "exam_no": "5028"}) == "notice is exam 5028"
    assert nw.accept(t, {**good, "opened": dt.date(2014, 7, 10), "closed": dt.date(2014, 8, 1)}).startswith("opened in FY2015")
    assert nw.accept({**t, "list_established": dt.date(2024, 8, 1)}, good).startswith("closed")
    assert nw.accept(t, {"error": "no WHEN TO APPLY"}) == "no WHEN TO APPLY"


def test_a_notice_window_joins_the_schedule_marked_and_the_schedules_row_wins_a_tie():
    t = {"exam_key": "5027", "notice_year": 2025, "title_code": "10260", "kind": "Open Competitive",
         "noe_url": "https://a856-exams.nyc.gov/OASysWeb/noe/20255027000.pdf"}
    row = nw.schedule_row(t, {"title": "CALL CENTER REPRESENTATIVE", "opened": dt.date(2024, 7, 10),
                              "closed": dt.date(2024, 8, 27)}, fetched=dt.date(2026, 11, 15), sha256="ab" * 32)
    assert row["Application Period Start Date"] == "07/10/2024" and row["Data Current As Of"] == "11/15/2026"
    served = {f: row[c] for c, f in es.COLUMNS.items()} | {"source": es.NOTICE, "source_url": row["source_url"]}
    [w] = es.windows([served])
    assert (w["source"], w["source_url"], w["application_period_start"][:10]) == \
        (es.NOTICE, t["noe_url"], "2024-07-10")
    same = {**served, "source": es.OPEN_DATA, "source_url": None, "data_current_as_of": "07/22/2025"}
    [w] = es.windows([served, same])
    assert w["source"] == es.OPEN_DATA                      # older snapshot, but DCAS's schedule
    assert es.latest_as_of([served, same]) == "2025-07-22"  # a notice's fetch date is not the schedule's


def test_every_reader_sees_one_schedule_and_the_table_always_exists():
    assert "UNION ALL" in es.SQL and "FROM examschedule_dcas" in es.SQL
    assert "examschedule_dcas" not in es.SQL_OPEN_DATA
    main = open(os.path.join(API, "main.py")).read()
    assert re.search(r"async def ensure_notice_windows_table\(\):.*?noticewindows\.DDL", main, re.S)
    # Targets compare lists with the schedule as DCAS published it, never with notice windows.
    job = open(os.path.join(API, "build_notice_windows.py")).read()
    assert "examschedule.SQL_OPEN_DATA" in job and "examschedule.SQL)" not in job
    # The window comes from the notice by rule: no model in either step.
    for f in ("build_notice_windows.py", "modules/noticewindows.py"):
        assert "genai" not in open(os.path.join(API, f)).read()
    reader = open(os.path.join(API, "read_pdf_text.py")).read()
    assert '"exam-windows": exam_windows' in reader and "noticewindows.accept(" in reader
