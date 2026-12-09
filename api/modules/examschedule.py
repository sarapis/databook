"""DCAS's exam schedule (`examschedule`, NYC Open Data 4ptz-hmtc), as the pages read it.

Until 2026-10-19 /jobs-exams, /jobs, /jobs-dashboard and /t/{id}/exams fetched
4ptz-hmtc LIVE from Socrata in the browser, although the same 2,901 rows are in
Postgres (measured that day: same newest window, 2027-06-02 to 06-22; same
"Data Current As Of", 2026-07-22; 113 windows closing today or later in both).
They now read GET /get/exams, which serves the rows in Socrata's own field names
so the pages' scripts are unchanged past the URL.

⚠ ONE APPLICATION WINDOW PER (exam number, open date, close date). The file holds
yearly SNAPSHOTS (11 "Data Current As Of" dates) and DCAS REUSES exam numbers, so
the pages' old dedupe on the number alone kept one window per number and dropped
the rest. The number is padded to 4 digits first ("300" and "0300" are one exam:
the padding defect that read 309 days to a list as 350). The newest snapshot of a
window wins: a later one can mark it Canceled or Postponed.

⚠ THE SCHEDULE SKIPS WHOLE YEARS (FY2025 entirely, nearly all of FY2021), so windows
that DCAS's own Notices of Examination state, for exams that later produced a list,
join through `examschedule_dcas` (modules/noticewindows, owner 2026-11-15). Every row
says where it came from (`source`: "open-data" or "dcas-notice", with the notice's
`source_url`); where both give the same window, the schedule's row is the one kept.

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

import datetime as _dt
import re

_MDY = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*$")

# The columns as the table stores them, and the Socrata field each one is served as.
COLUMNS = {
    "Title Code": "title_code",
    "Examination Title": "exam_title",
    "Examination Number": "exam_number",
    "Application Period Start Date": "application_period_start",
    "Application Period End Date": "application_period_end_date",
    "Open Competitive/Promotion/Qualified Incumbent Exam (QIE)": "open_competitive_promotion",
    "Data Current As Of": "data_current_as_of",
}
DATES = ("application_period_start", "application_period_end_date", "data_current_as_of")

OPEN_DATA, NOTICE = "open-data", "dcas-notice"
_COLS = ", ".join(f'"{c}" AS {f}' for c, f in COLUMNS.items())
# The schedule alone: what DCAS published, before any notice window joins
# (noticewindows.targets compares lists against THIS, never against SQL).
SQL_OPEN_DATA = f"SELECT {_COLS}, '{OPEN_DATA}' AS source, NULL::text AS source_url FROM examschedule"
# The schedule as every page reads it. examschedule_dcas exists wherever the api has
# started (main.py creates it), so the UNION never meets a missing table.
SQL = SQL_OPEN_DATA + f" UNION ALL SELECT {_COLS}, '{NOTICE}' AS source, source_url FROM examschedule_dcas"


def parse_date(s) -> _dt.date | None:
    """MM/DD/YYYY text (this table's format) to a date; anything else is None."""
    m = _MDY.match(s or "")
    if not m:
        return None
    try:
        return _dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def exam_key(number) -> str:
    """The exam number as one key: digits padded to 4 ("300" -> "0300")."""
    n = (number or "").strip()
    return n.zfill(4) if n.isdigit() else n


NOE = "https://a856-exams.nyc.gov/OASysWeb/noe/{year}{key}000.pdf"


def notice_year(opened: _dt.date | None) -> int | None:
    """The year DCAS files a Notice of Examination under: the City FISCAL year of the
    application open date (July 1 starts the next one). Measured 2026-10-19 on 40
    past windows: this finds the PDF for 35; the pages' old rule, the CURRENT year,
    found 7 (exam 6301, opened 2025-09-03, is filed under 2026, not 2025)."""
    if not opened:
        return None
    return opened.year + 1 if opened.month >= 7 else opened.year


def windows(rows: list[dict]) -> list[dict]:
    """One row per application window, newest snapshot winning, in Socrata's shape:
    ISO dates (`YYYY-MM-DDT00:00:00.000`, as Socrata sends them, so a page's
    `.substring(0, 10)` still reads the date), `exam_key` added. Sorted by open
    date, newest first, then exam number."""
    best: dict[tuple, tuple] = {}
    for r in rows:
        start, end = parse_date(r.get("application_period_start")), parse_date(r.get("application_period_end_date"))
        asof = parse_date(r.get("data_current_as_of")) or _dt.date.min
        rank = (r.get("source") or OPEN_DATA) == OPEN_DATA     # the schedule's own row beats a notice's
        key = (exam_key(r.get("exam_number")), start, end)
        if key not in best or (rank, asof) >= best[key][0]:
            best[key] = ((rank, asof), r)
    out = []
    for (num, start, end), (_asof, r) in best.items():
        row = {f: (r.get(f) or None) for f in COLUMNS.values()}
        for f in DATES:
            d = parse_date(r.get(f))
            row[f] = d.isoformat() + "T00:00:00.000" if d else None
        row["exam_key"] = num
        row["source"] = r.get("source") or OPEN_DATA
        row["source_url"] = r.get("source_url") or None
        ny = notice_year(start)
        row["notice_year"] = ny
        row["noe_url"] = NOE.format(year=ny, key=num) if ny and num.isdigit() else None
        out.append(row)
    out.sort(key=lambda w: (w["application_period_start"] or "", w["exam_key"]), reverse=True)
    return out


def latest_as_of(rows: list[dict]) -> str | None:
    """The schedule's own "Data Current As Of": a notice's fetch date is not it."""
    dates = [d for d in (parse_date(r.get("data_current_as_of")) for r in rows
                         if (r.get("source") or OPEN_DATA) == OPEN_DATA) if d]
    return max(dates).isoformat() if dates else None


# ── iCal ─────────────────────────────────────────────────────────────────────

_CANCELLED = ("canceled", "cancelled", "postponed")


def _esc(s: str) -> str:
    """RFC 5545 TEXT: backslash, semicolon, comma, newline."""
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    """RFC 5545 §3.1: lines of at most 75 octets, continued with a leading space."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    out.append(cur.decode("utf-8"))
    return [out[0]] + [" " + x for x in out[1:]]


def calendar(wins: list[dict], *, today: _dt.date, stamp: _dt.datetime, page_url: str,
             name: str = "NYC civil service exams: application windows",
             since_days: int = 365) -> str:
    """An iCalendar feed of application windows: one all-day event per window, from
    its open date through its close date (DTEND is exclusive, so close + 1 day).
    Windows that closed more than `since_days` ago are left out; a Canceled or
    Postponed window is kept, marked STATUS:CANCELLED so a subscriber's copy updates.
    The schedule has no test dates, so the feed has none."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Sarapis//Databook exam schedule//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_esc(name)}",
             "X-WR-TIMEZONE:America/New_York",
             f"X-WR-CALDESC:{_esc('Application windows from DCAS’s Annual Examination Schedule (NYC Open Data 4ptz-hmtc), via Databook. ' + page_url)}"]
    floor = today - _dt.timedelta(days=since_days)
    dtstamp = stamp.strftime("%Y%m%dT%H%M%SZ")
    for w in sorted(wins, key=lambda w: (w["application_period_start"] or "", w["exam_key"])):
        s, e = w["application_period_start"], w["application_period_end_date"]
        if not s or not e:
            continue
        start, end = _dt.date.fromisoformat(s[:10]), _dt.date.fromisoformat(e[:10])
        if end < floor or end < start:
            continue
        status = (w.get("open_competitive_promotion") or "").strip()
        title = (w.get("exam_title") or "Exam").split("\n")[0].strip()
        summary = f"Apply: {title} (exam {w['exam_key']})"
        desc = [f"Exam {w['exam_key']}: {title}.",
                f"Applications {start.isoformat()} to {end.isoformat()}."]
        if status:
            desc.append(f"Type or status: {status}.")
        if w.get("title_code"):
            desc.append(f"Title code {w['title_code']}.")
        if w.get("source") == NOTICE:
            desc.append(f"Source: DCAS Notice of Examination (not on DCAS's published schedule), {w.get('source_url') or ''}.")
        else:
            desc.append(f"Source: DCAS Annual Examination Schedule, as of {(w.get('data_current_as_of') or '')[:10] or 'unknown'}.")
        ev = ["BEGIN:VEVENT",
              f"UID:exam-{w['exam_key']}-{start:%Y%m%d}-{end:%Y%m%d}@databook.nyc",
              f"DTSTAMP:{dtstamp}",
              f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
              f"DTEND;VALUE=DATE:{end + _dt.timedelta(days=1):%Y%m%d}",
              f"SUMMARY:{_esc(summary)}",
              f"DESCRIPTION:{_esc(' '.join(desc))}",
              f"URL:{page_url}",
              "TRANSP:TRANSPARENT"]
        if status.lower() in _CANCELLED:
            ev.append("STATUS:CANCELLED")
        ev.append("END:VEVENT")
        lines.extend(ev)
    lines.append("END:VCALENDAR")
    return "\r\n".join(x for line in lines for x in _fold(line)) + "\r\n"
