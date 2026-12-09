"""The exam pages read Databook's copy of DCAS's exam schedule, one row per window.

Until 2026-10-19 /jobs-exams, /jobs, /jobs-dashboard and /t/{id}/exams fetched NYC
Open Data 4ptz-hmtc (and the titles list nzjr-3966) LIVE in the browser, and each
deduplicated on the exam number alone. DCAS reuses numbers (114 of them on file),
so the pages showed 1,183 dated application windows of 1,303. Measured on prod's
2,901 rows that day; the windows still open or upcoming (113) were the same.
"""
import datetime as dt
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location("examschedule", os.path.join(ROOT, "api", "modules", "examschedule.py"))
es = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(es)

VIEWS = os.path.join(ROOT, "app", "resources", "views")
PAGES = ("jobs_exams.blade.php", "jobs.blade.php", "titles_overview.blade.php", "titleexams.blade.php")


def _row(num, start, end, asof="07/22/2026", status="Open Competitive", title="Sanitation Worker", code=""):
    return {"exam_number": num, "application_period_start": start, "application_period_end_date": end,
            "data_current_as_of": asof, "open_competitive_promotion": status, "exam_title": title,
            "title_code": code}


def test_a_reused_number_keeps_each_of_its_windows():
    wins = es.windows([_row("4001", "01/01/2024", "01/31/2024"), _row("4001", "03/01/2026", "03/31/2026")])
    assert len(wins) == 2, "dedupe on the number alone drops the earlier window"


def test_the_number_is_padded_and_the_newest_snapshot_wins():
    wins = es.windows([_row("300", "06/27/2019", "07/31/2019", asof="01/04/2023", status="Open Competitive"),
                       _row("0300", "06/27/2019", "07/31/2019", asof="07/22/2026", status="Canceled")])
    assert len(wins) == 1 and wins[0]["exam_key"] == "0300"
    assert wins[0]["open_competitive_promotion"] == "Canceled"


def test_rows_are_served_in_socratas_shape():
    [w] = es.windows([_row("6301", "09/03/2025", "10/29/2025", code="70410")])
    assert w["application_period_start"] == "2025-09-03T00:00:00.000"
    assert w["application_period_end_date"][:10] == "2025-10-29"
    assert w["data_current_as_of"][:10] == "2026-07-22"
    assert set(es.COLUMNS.values()) <= set(w)
    [blank] = es.windows([_row("7001", "", "")])
    assert blank["application_period_start"] is None


def _ics(rows, today=dt.date(2026, 10, 19)):
    return es.calendar(es.windows(rows), today=today, stamp=dt.datetime(2026, 10, 19, 18, tzinfo=dt.timezone.utc),
                       page_url="https://databook.nyc/jobs-exams")


def test_the_calendar_is_valid_icalendar():
    ics = _ics([_row("6301", "09/03/2025", "10/29/2025", title="Correction Officer; NYC, H+H " + "x" * 80)])
    assert ics.startswith("BEGIN:VCALENDAR\r\n") and ics.endswith("END:VCALENDAR\r\n")
    assert "\n" not in ics.replace("\r\n", ""), "lines end in CRLF only"
    assert max(len(l.encode("utf-8")) for l in ics.split("\r\n")) <= 75, "lines are folded at 75 octets"
    unfolded = ics.replace("\r\n ", "")
    assert "DTSTART;VALUE=DATE:20250903" in unfolded
    assert "DTEND;VALUE=DATE:20251030" in unfolded, "an all-day DTEND is the day AFTER the close"
    assert "SUMMARY:Apply: Correction Officer\\; NYC\\, H+H" in unfolded
    assert "UID:exam-6301-20250903-20251029@databook.nyc" in unfolded


def test_the_calendar_keeps_a_year_of_closed_windows_and_marks_cancellations():
    ics = _ics([_row("1111", "01/01/2020", "01/31/2020"),
                _row("2222", "11/01/2026", "11/30/2026", status="POSTPONED"),
                _row("3333", "12/01/2026", "12/20/2026")])
    assert "exam-1111" not in ics, "a window closed years ago is left out"
    assert ics.count("BEGIN:VEVENT") == 2
    block = ics[ics.index("UID:exam-2222"):]
    assert block[:block.index("END:VEVENT")].count("STATUS:CANCELLED") == 1


def test_no_exam_page_reads_socrata_or_dedupes_on_the_number():
    for name in PAGES:
        src = open(os.path.join(VIEWS, name), encoding="utf-8").read()
        assert "4ptz-hmtc.json" not in src and "nzjr-3966.json" not in src, name
        assert "{{ Js::from($examsUrl) }}" in src, name
        assert not re.search(r"var k(ey)? = r\.exam_number", src), f"{name} re-deduplicates on the exam number"


def test_every_exam_page_is_handed_the_api_urls():
    web = open(os.path.join(ROOT, "app", "routes", "web.php"), encoding="utf-8").read()
    assert web.count("'examsUrl' => \\App\\Custom\\DatabookAPI::url('/get/exams')") == 3
    assert "'examsIcalUrl' => \\App\\Custom\\DatabookAPI::url('/get/exams/calendar.ics')" in web
    titles = open(os.path.join(ROOT, "app", "app", "Http", "Controllers", "Titles.php"), encoding="utf-8").read()
    assert "'examsUrl' => DatabookAPI::url('/get/exams')" in titles
    main = open(os.path.join(ROOT, "api", "main.py"), encoding="utf-8").read()
    assert "@app.get('/get/exams', tags=['Titles'])" in main
    assert "@app.get('/get/exams/calendar.ics', tags=['Titles'])" in main


def test_the_notice_link_uses_the_fiscal_year_of_the_open_date():
    """Measured 2026-10-19 on 40 past windows: the fiscal-year rule finds the Notice of
    Examination PDF for 35, the pages' old current-year rule for 7."""
    [w] = es.windows([_row("6301", "09/03/2025", "10/29/2025")])
    assert w["notice_year"] == 2026 and w["noe_url"] == "https://a856-exams.nyc.gov/OASysWeb/noe/20266301000.pdf"
    [w] = es.windows([_row("3583", "06/07/2023", "06/27/2023")])
    assert w["notice_year"] == 2023, "June is the fiscal year's last month"
    for name in PAGES:
        src = open(os.path.join(VIEWS, name), encoding="utf-8").read()
        assert "OASysWeb/noe/' +" not in src, f"{name} builds the notice link itself"
        assert "CURRENT_YEAR + examNo" not in src and "YEAR + n + '000.pdf'" not in src
