"""Live City data a project site's public assistant reads WITH the site (owner, 2026-10-28).

The corner assistant (agent/site_answer.py) answers from the site's text alone, in one call
with no lookups. A reader asked Civil Service Reform "When is the next police officer
exam?" and got "the site does not state it": the dates are on Databook's exam schedule,
not in the site's pages. A site named here gets that data as one more part of its text,
read when the ticket is redeemed (routers/site_connector.public_parts), so it is as fresh
as the schedule and still costs no lookup at answer time.

Pure: the caller reads the rows (examschedule.SQL) and passes them in.
"""
from __future__ import annotations

import datetime as _dt

try:
    import datetext                                     # every date a reader sees: "March 31, 2030" (owner, 2026-12-04)
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import datetext
try:
    import examschedule
except ImportError:  # pragma: no cover - the api imports modules as a package
    from modules import examschedule

SITE = "https://databook.nyc"

# Which sites read which data. A new entry needs only a builder below.
LIVE = {"civil-service-reform": ("exams",)}

AHEAD = 100            # the next exams to open, soonest first (the schedule holds ~100)


def _day(iso):
    return (iso or "")[:10]


def _fmt(iso) -> str:
    return datetext.date(_dt.date.fromisoformat(_day(iso)))


def _line(w: dict) -> str:
    num = w.get("exam_number") or w.get("exam_key") or ""
    kind = (w.get("open_competitive_promotion") or "").strip().lower()
    code = (w.get("title_code") or "").strip()
    bits = [f"Exam {num}: {w.get('exam_title') or 'untitled'}" + (f" ({kind})" if kind else ""),
            f"applications {_fmt(w['application_period_start'])} to {_fmt(w['application_period_end_date'])}"]
    if code:
        bits.append(f"title page {SITE}/t/{code}")
    return "- " + "; ".join(bits)


def exam_text(windows: list, as_of, today: _dt.date) -> str | None:
    """The exams accepting applications today and the next AHEAD to open, as text the model
    can quote. None when the schedule has neither."""
    t = today.isoformat()
    usable = [w for w in windows if _day(w.get("application_period_start")) and _day(w.get("application_period_end_date"))]
    now = sorted((w for w in usable if _day(w["application_period_start"]) <= t <= _day(w["application_period_end_date"])),
                 key=lambda w: (_day(w["application_period_end_date"]), w.get("exam_key") or ""))
    ahead = sorted((w for w in usable if _day(w["application_period_start"]) > t),
                   key=lambda w: (_day(w["application_period_start"]), w.get("exam_key") or ""))[:AHEAD]
    if not now and not ahead:
        return None
    out = [f"The City's civil service exam schedule (DCAS Annual Examination Schedule, as of "
           f"{_fmt(as_of) if as_of else 'its latest update'}), as Databook shows it at {SITE}/jobs-exams. "
           f"Today is {_fmt(t)}. An exam's notice of examination, linked from its title page, "
           "has the fee, the test and the requirements.",
           "", f"Accepting applications today ({len(now)}):"]
    out += [_line(w) for w in now] or ["- none"]
    out += ["", f"Opening next ({len(ahead)}, soonest first):"]
    out += [_line(w) for w in ahead] or ["- none scheduled"]
    return "\n".join(out)


def exam_part(windows: list, as_of, today: _dt.date) -> dict | None:
    text = exam_text(windows, as_of, today)
    if text is None:
        return None
    return {"source": {"kind": "city", "title": "Civil service exam schedule (open and opening next)",
                       "link": f"{SITE}/jobs-exams", "version": None, "mark": None},
            "text": text}


async def parts(project: str, fetch, today: _dt.date | None = None) -> list:
    """The live-data parts for this site; `fetch(sql)` returns rows as dicts. A failed read
    leaves the part out (the assistant still answers from the site)."""
    out = []
    if "exams" in LIVE.get(project, ()):
        rows = await fetch(examschedule.SQL)
        p = exam_part(examschedule.windows(rows), examschedule.latest_as_of(rows), today or _dt.date.today())
        if p:
            out.append(p)
    return out
