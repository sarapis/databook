"""One exam, or the exams for a title, from DCAS's exam schedule (MCP get_exams, owner 2026-10-28).

The civil-service chat's most likely question is "when is the next X exam?", and no tool
answered it: get_title_profile gives only the next window's close date, and only for a
title the reader already has a code for. This reads the same windows /get/exams serves
(modules/examschedule) with each window's notice as an AI model read it
(modules/examnotices), so the chat states the fee, the test and the requirements with
the AI mark the exam pages show.

Pure: the caller reads the rows and passes them in.
"""
from __future__ import annotations

import datetime as _dt
import re

try:
    import datetext                                     # every date a reader sees: "March 31, 2030" (owner, 2026-12-04)
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import datetext

SITE = "https://databook.nyc"
MAX = 10


def _day(iso) -> str:
    return (iso or "")[:10]


def _words(text: str) -> list:
    return [w for w in re.split(r"[^a-z0-9]+", (text or "").lower()) if w]


def matches(w: dict, query_text: str = "", exam_number: str = "") -> bool:
    """`exam_number`: the exam's number, with or without leading zeros. `query_text`: every
    word must appear in the exam's title (so "police officer" finds POLICE OFFICER and not
    POLICE CADET), or a title code."""
    if exam_number:
        num = re.sub(r"\D", "", exam_number)
        if not num or (w.get("exam_key") or "").lstrip("0") != num.lstrip("0"):
            return False
    q = (query_text or "").strip()
    if q:
        code = (w.get("title_code") or "").strip()
        if q.isdigit() and code and q.rjust(5, "0") == code.rjust(5, "0"):
            return True
        title = set(_words(w.get("exam_title")))
        return all(any(t.startswith(word) for t in title) for word in _words(q))
    return True


def state(w: dict, today: _dt.date) -> str:
    t = today.isoformat()
    start, end = _day(w.get("application_period_start")), _day(w.get("application_period_end_date"))
    if start and end and start <= t <= end:
        return "open"
    return "ahead" if start and start > t else "past"


def ordered(windows: list, today: _dt.date) -> list:
    """Open now (closing soonest), then opening next (soonest), then past (newest first)."""
    by = {"open": [], "ahead": [], "past": []}
    for w in windows:
        by[state(w, today)].append(w)
    return (sorted(by["open"], key=lambda w: _day(w.get("application_period_end_date")))
            + sorted(by["ahead"], key=lambda w: _day(w.get("application_period_start")))
            + sorted(by["past"], key=lambda w: _day(w.get("application_period_start")), reverse=True))


def _fmt(iso) -> str:
    # ⚠ The schedule leaves some dates blank (a "deputy sheriff" search crashed the tool with
    # `Invalid isoformat string: ''`, 2026-11-08): say so, never fail the whole answer.
    try:
        d = _dt.date.fromisoformat(_day(iso))
    except ValueError:
        return "a date not yet published"
    return datetext.date(d)


def line(w: dict, today: _dt.date) -> str:
    s = state(w, today)
    num = w.get("exam_number") or w.get("exam_key") or ""
    kind = (w.get("open_competitive_promotion") or "").strip()
    head = f"**Exam {num}: {w.get('exam_title') or 'untitled'}**" + (f" ({kind})" if kind else "")
    if _day(w.get("application_period_start")) or _day(w.get("application_period_end_date")):
        when = f"applications {_fmt(w.get('application_period_start'))} to {_fmt(w.get('application_period_end_date'))}"
    else:
        when = "application dates not yet published"
    label = {"open": "ACCEPTING APPLICATIONS NOW", "ahead": "opens later", "past": "closed"}[s]
    out = [f"{head}: {label}; {when}"]
    code = (w.get("title_code") or "").strip()
    if code:
        out.append(f"  Title page: {SITE}/t/{code}")
    if w.get("noe_url"):
        out.append(f"  Official notice of examination: {w['noe_url']}")
    n = w.get("notice")
    if n:
        bits = []
        if n.get("fee_usd") is not None:
            fee = f"${n['fee_usd']:,.2f}".replace(".00", "")
            # fee_waiver is a boolean (examnotices.clean): it printed as "(True)" until 2026-12-03.
            bits.append(f"fee {fee}" + (" (the notice says it can be waived for some candidates)"
                                        if n.get("fee_waiver") is True else ""))
        if n.get("test_kind"):
            bits.append(f"test: {n['test_kind']}" + (f", {n['test_date']}" if n.get("test_date") else ""))
        if bits:
            prov = n.get("provenance") or {}
            how = ("as an AI model read it, confirmed against the notice by a Databook reviewer"
                   if prov.get("tier") == "reviewed" else
                   "as an AI model read it, each value found in the notice's own text by a machine check"
                   if prov.get("checked") else "as an AI model read it")
            out.append(f"  From the notice, {how} (check the official notice): " + "; ".join(bits))
        reqs = [r for r in (n.get("requirements") or []) if r][:3]
        if reqs:
            label = "reviewed" if (n.get("provenance") or {}).get("tier") == "reviewed" else "AI-read"
            out.append(f"  Requirements ({label}): " + " | ".join(r[:220] for r in reqs))
    # The schedule has no fee column: the fee is only in the notice. Where no fee was read
    # from it (not read yet: a notice posted after build_exam_notices last ran; or held),
    # say where the fee is, never leave the reader to think there is none.
    if not (n and n.get("fee_usd") is not None):
        where = "the official notice of examination above" if w.get("noe_url") else "DCAS's notice of examination"
        out.append(f"  Fee: not read by Databook for this exam; the fee is stated in {where}.")
    return "\n".join(out)


def text(windows: list, as_of, today: _dt.date, query_text: str = "", exam_number: str = "",
         limit: int = MAX) -> str:
    limit = max(1, min(int(limit or MAX), 25))
    hits = ordered([w for w in windows if matches(w, query_text, exam_number)], today)
    asked = " and ".join(x for x in (f'"{query_text}"' if query_text else "",
                                     f"exam number {exam_number}" if exam_number else "") if x) or "every exam"
    # "as of" is the schedule's own "Data Current As Of": the City republishes the schedule
    # about once a year (2026-07-22 covers windows into mid-2027), so an old date here is the
    # City's publication, not a stalled refresh (dataset-staleness.sh compares it with Socrata).
    src = (f"Source: DCAS Annual Examination Schedule (NYC Open Data 4ptz-hmtc), as of {as_of or 'unknown'} "
           f"(the schedule's own date: the City republishes it about once a year, listing the year's exams "
           f"ahead); today is {today.isoformat()}. Every exam: {SITE}/jobs-exams")
    if not hits:
        return (f"No exam on DCAS's schedule matches {asked}. The schedule lists the exams DCAS has "
                f"announced for the year, so a title with no exam scheduled will not appear.\n{src}")
    n_open = sum(1 for w in hits if state(w, today) == "open")
    n_ahead = sum(1 for w in hits if state(w, today) == "ahead")
    head = (f"{len(hits)} exam window(s) match {asked}: {n_open} accepting applications now, "
            f"{n_ahead} opening later, {len(hits) - n_open - n_ahead} closed"
            + (f"; the first {limit} shown" if len(hits) > limit else "") + ".")
    return "\n".join([head, ""] + [line(w, today) for w in hits[:limit]] + ["", src])
