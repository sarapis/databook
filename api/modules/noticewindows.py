"""Exam application windows read from DCAS's own Notices of Examination, for the exams
DCAS's published schedule leaves out (owner, 2026-11-15).

WHY. The schedule (`examschedule`, NYC Open Data 4ptz-hmtc) is a set of yearly
snapshots that skips FY2025 entirely (no 5000-series exam) and nearly all of FY2021
(3 of the 1000 series), although lists were later established from those exams. So a
title with a 2025 list read "no exam window in five years". Measured 2026-11-15: of the
221 exams numbered 1xxx or 5xxx on today's active lists, DCAS's notice archive holds a
notice for 181.

WHAT. Every list (active vx8i-nprf and terminated qu8g-sxqf) names its exam number. A
list whose exam has no window on the schedule for that exam's fiscal year is a TARGET:
its notice is fetched (build_notice_windows.py: hashed, archived), read by pdf-ocr
(read_pdf_text.py exam-windows), and its "WHEN TO APPLY: From … To …" parsed HERE by
rule. No model reads it: the notice states the dates in words. The parsed window joins
the schedule's own rows through examschedule.SQL as `source = 'dcas-notice'`, so every
reader (the exam pages, time to list, the title rollups, MCP) sees one schedule.

A notice is used only when it agrees with the list it was fetched for: its exam number
is the list's, its window opened in the fiscal year the number says (DCAS numbers exams
by fiscal year: 5xxx is FY2025), and it closed before the list was established.
Anything else is recorded with its reason and left out.

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

import datetime as _dt
import re

SOURCE = "dcas-notice"
UA = "Databook (databook.nyc; sarapis.org) exam-windows"
FIRST_FY = 2019                 # DCAS's notice archive holds none older (0 of 371 for FY2016-18, 2026-11-15)
MAX_SPAN_DAYS = 400             # a window open longer than this is a misread, not a window

# The columns of `examschedule_dcas`, named as `examschedule`'s so one UNION reads both.
DDL = """
CREATE TABLE IF NOT EXISTS examschedule_dcas (
    "Title Code"                text,
    "Examination Title"         text,
    "Examination Number"        text NOT NULL,
    "Application Period Start Date" text NOT NULL,   -- MM/DD/YYYY, as examschedule stores it
    "Application Period End Date"   text NOT NULL,
    "Open Competitive/Promotion/Qualified Incumbent Exam (QIE)" text,
    "Data Current As Of"        text,               -- the day the notice was fetched
    notice_year                 int  NOT NULL,
    source_url                  text NOT NULL,      -- the notice
    sha256                      text NOT NULL,      -- its exact bytes, archived
    PRIMARY KEY ("Examination Number", notice_year)
);
CREATE TABLE IF NOT EXISTS exam_window_notice (
    exam_key        text NOT NULL,
    notice_year     int  NOT NULL,
    noe_url         text NOT NULL,
    status          text NOT NULL,      -- ok | missing | superseded (the schedule now has it)
    sha256          text,
    fetched_at      timestamptz,
    title_code      text,               -- from the exam's earliest list
    kind            text,               -- Open Competitive | Promotion (the list's agency)
    list_established date,              -- its earliest list's established (else published) date
    parse_status    text,               -- used | rejected (read_pdf_text.py exam-windows)
    parse_reason    text,
    PRIMARY KEY (exam_key, notice_year)
);
"""

_MONTHS = {m: i for i, m in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"), 1)}
_DATE = r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})"
_WHEN = re.compile(r"W\s*H\s*E\s*N\s+T\s*O\s+A\s*P\s*P\s*L\s*Y", re.I)
_FROM = re.compile(r"From\s*:\s*" + _DATE, re.I)
_TO = re.compile(r"\bTo\s*:\s*" + _DATE, re.I)
_EXAMNOS = re.compile(r"Exam(?:ination)?\s+Nos?\.?\s*:?\s*((?:\d{3,4}(?:\s*,\s*|\s*,?\s*and\s+|\s+))*\d{3,4})\b", re.I)
_HEAD = re.compile(r"N\s*O\s*T\s*I\s*C\s*E\s+O\s*F\s+E\s*X\s*A\s*M\s*I\s*N\s*A\s*T\s*I\s*O\s*N\s+(?:Commissioner\s+)?(.{3,160}?)\s+Exam(?:ination)?\s+Nos?\b", re.I | re.S)
WINDOW_CHARS = 400              # From and To sit within this many characters after WHEN TO APPLY


def _date(m) -> _dt.date | None:
    mon = _MONTHS.get(m.group(1).lower()) or next(
        (v for k, v in _MONTHS.items() if len(m.group(1)) >= 3 and k.startswith(m.group(1).lower())), None)
    if not mon:
        return None
    try:
        return _dt.date(int(m.group(3)), mon, int(m.group(2)))
    except ValueError:
        return None


def fiscal_year(d: _dt.date) -> int:
    """The City's fiscal year: July 1 starts the next one."""
    return d.year + 1 if d.month >= 7 else d.year


class _M:
    """A stand-in match for _date(): month, day, year as groups 1-3."""
    def __init__(self, *g):
        self._g = g

    def group(self, i):
        return self._g[i - 1]


def _row(t: str, key: str):
    """A multi-exam notice's own row for one exam: "6318 February 2, 2026 – February 17, 2026"."""
    m = re.search(r"\b" + re.escape(key.lstrip("0") or "0") + r"\s+" + _DATE + r"\s*[–—-]\s*" + _DATE, t)
    if not m:
        return None, None
    return _date(_M(*m.group(1, 2, 3))), _date(_M(*m.group(4, 5, 6)))


def parse(text: str | None, key: str | None = None) -> dict:
    """A notice's text (pdf-ocr) -> {exam_nos, exam_no, title, opened, closed} or {error}.
    pdf-ocr interleaves the page's columns ("From: October 7, 2026 APPLICATION FEE:
    $82.00 To: October 27, 2026"), so each date is found in a short span after the
    heading, never by position. A notice naming SEVERAL exams (Police Officer: one per
    month) gives each its own row; its umbrella From/To is never one exam's window, so
    such a notice is read only for `key`, from that exam's row."""
    t = re.sub(r"\s+", " ", text or "")
    if not t:
        return {"error": "no text"}
    n = _EXAMNOS.search(t[:2500])
    nos = [x.zfill(4) for x in re.findall(r"\d{3,4}", n.group(1))] if n else []
    h = _HEAD.search(t[:2500])
    title = re.sub(r"\s+", " ", h.group(1)).strip(" :-") if h else None
    out = {"exam_nos": nos, "exam_no": nos[0] if len(nos) == 1 else None, "title": title or None}
    if len(nos) > 1:
        if not key or key not in nos:
            return {**out, "error": "multi-exam notice"}
        opened, closed = _row(t, key)
        if not opened or not closed:
            return {**out, "error": f"multi-exam notice: no row for exam {key}"}
        out["exam_no"] = key
    else:
        w = _WHEN.search(t)
        if not w:
            return {**out, "error": "no WHEN TO APPLY"}
        span = t[w.end(): w.end() + WINDOW_CHARS]
        f, to = _FROM.search(span), _TO.search(span)
        opened, closed = (_date(f) if f else None), (_date(to) if to else None)
        if not opened or not closed:
            return {**out, "error": "no From/To dates"}
    if closed < opened or (closed - opened).days > MAX_SPAN_DAYS:
        return {**out, "error": f"implausible window {opened} to {closed}"}
    return {**out, "opened": opened, "closed": closed}


def exam_fiscal_year(key: str, established: _dt.date) -> int | None:
    """The fiscal year of the exam behind a list: DCAS numbers exams by fiscal year
    (the first digit is its last digit: 5027 is FY2025's), and the exam was given before
    its list, so it is the latest such year at or before the list's own."""
    if not (key and key.isdigit() and len(key) == 4):
        return None
    last = int(key[0])
    for y in range(fiscal_year(established), fiscal_year(established) - 10, -1):
        if y % 10 == last:
            return y
    return None


def _list_date(r: dict) -> _dt.date | None:
    """A list's date: established, else published (a list published and not yet
    established still proves its exam was given: 31 of FY2025's, 2026-11-15)."""
    d = (r.get("established_date") or r.get("published_date") or "")[:10]
    return _dt.date.fromisoformat(d) if d else None


def targets(lists: list[dict], windows: list[dict], *, first_fy: int = FIRST_FY,
            noe: str = "https://a856-exams.nyc.gov/OASysWeb/noe/{year}{key}000.pdf") -> list[dict]:
    """One target per (exam key, fiscal year) that has a list but no window on the
    schedule. `lists` are list-summary rows (exam_no, established_date, published_date,
    list_title_code, list_agency_desc); `windows` are examschedule.windows() rows of the
    schedule as DCAS published it (SQL_OPEN_DATA). A window filed within a year of the
    number's fiscal year counts as that exam's (DCAS files some a year off), so no exam
    is ever given a second window. Sorted by year, then key."""
    have: dict[str, set] = {}
    for w in windows:
        if w.get("notice_year") and (w.get("source") or "open-data") != SOURCE:
            have.setdefault(w["exam_key"], set()).add(w["notice_year"])
    by: dict[tuple, dict] = {}
    for r in lists:
        raw = (r.get("exam_no") or "").strip()
        key = raw.zfill(4) if raw.isdigit() else raw
        est = _list_date(r)
        if not est or not key:
            continue
        fy = exam_fiscal_year(key, est)
        if fy is None or fy < first_fy or have.get(key, set()) & {fy - 1, fy, fy + 1}:
            continue
        t = by.setdefault((key, fy), {"exam_key": key, "notice_year": fy, "noe_url": noe.format(year=fy, key=key),
                                      "list_established": est, "title_code": None, "kind": "Promotion"})
        code = (r.get("list_title_code") or "").strip()
        if est <= t["list_established"]:
            t["list_established"] = est
            t["title_code"] = code.zfill(5) if code.isdigit() else (code or t["title_code"])
        if (r.get("list_agency_desc") or "").strip().upper() == "OPEN COMPETITIVE":
            t["kind"] = "Open Competitive"
    return sorted(by.values(), key=lambda t: (t["notice_year"], t["exam_key"]))


def accept(target: dict, parsed: dict) -> str | None:
    """None when the notice agrees with the list it was fetched for, else the reason."""
    if parsed.get("error"):
        return parsed["error"]
    # The notice must NAME the list's exam: one with no readable exam number agrees with nothing
    # (the module's rule; it was accepted on the fiscal year alone: review 2026-11-20 L22).
    if not parsed.get("exam_no"):
        return "no exam number read"
    if parsed["exam_no"] != target["exam_key"]:
        return f"notice is exam {parsed['exam_no']}"
    if fiscal_year(parsed["opened"]) != target["notice_year"]:
        return f"opened in FY{fiscal_year(parsed['opened'])}, not FY{target['notice_year']}"
    est = target.get("list_established")
    if est and parsed["closed"] >= est:
        return f"closed {parsed['closed']}, after its list ({est})"
    return None


def reason_kind(why: str) -> str:
    """A rejection reason without its particulars, for a run's tally."""
    for k in ("opened in", "closed", "notice is exam", "no exam number", "implausible window", "multi-exam notice: no row"):
        if why.startswith(k):
            return k
    return why


def _mdy(d: _dt.date) -> str:
    return f"{d.month:02d}/{d.day:02d}/{d.year}"


def schedule_row(target: dict, parsed: dict, *, fetched: _dt.date, sha256: str) -> dict:
    """An examschedule_dcas row: the schedule's own columns, in its own formats."""
    return {"Title Code": target.get("title_code"), "Examination Title": parsed.get("title"),
            "Examination Number": target["exam_key"],
            "Application Period Start Date": _mdy(parsed["opened"]),
            "Application Period End Date": _mdy(parsed["closed"]),
            "Open Competitive/Promotion/Qualified Incumbent Exam (QIE)": target.get("kind"),
            "Data Current As Of": _mdy(fetched), "notice_year": target["notice_year"],
            "source_url": target["noe_url"], "sha256": sha256}
