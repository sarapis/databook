"""The Council's hearings, stored (docs/FOLLOWING-EXPANSION-PLAN.md §7, §8.4; Phase 6).

Until 2026-12-02 no hearing was stored: the /council page and the MCP read the mirror's event files per request.
Since 2026-12-03 the /council page reads this store (routers/data_pipeline.get_hearings and the hearing brief);
the MCP hearing tools still read the mirror. A follow needs a stored copy to compare against, and a calendar needs
one to serve, so `refresh_council_legislation.py` loads `council_hearings` from the SAME archive it already
fetches for the bills (17,581 event files in it, 2026-12-02; no second download).

Pure functions, no I/O:
  - `row_from_event`: one event file -> one row (its agenda's matters, never its roll calls or minutes notes);
  - `hearing_events`: one hearing against the last look -> the follow events (scheduled, moved, deferred);
  - `calendar`: rows -> an iCalendar feed (RFC 5545).

⚠ A LISTED HEARING MAY BE DEFERRED (hearingcalendar: 104 of 731 events of 2026 say "Deferred" in their own
file; Legistar has no "cancelled"). A deferred hearing stays in the calendar with STATUS:CANCELLED, so a
subscriber's copy updates instead of keeping a meeting that will not happen.
⚠ A MOVED HEARING keeps its UID and raises SEQUENCE (the minutes since the epoch of its file's LastModified),
so calendar apps replace it rather than add a second one.
⚠ The mirror syncs every few hours and a status can change after that: the feed's description says so and
links the Council's calendar.
"""
from __future__ import annotations

import datetime as dt
import re

try:  # loaded as `modules.councilhearings` in the api and the batch jobs
    from . import hearingcalendar as hc
except ImportError:  # by path (tests): its sibling, by path too (conftest mocks the `modules` package)
    import importlib.util as _ilu
    import os as _os
    _spec = _ilu.spec_from_file_location("_hearingcalendar", _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "hearingcalendar.py"))
    hc = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(hc)

TABLE = "council_hearings"
NY = hc.NY
CALENDAR_URL = hc.CALENDAR_URL
SITE = "https://databook.nyc"
UPCOMING_DAYS = 60           # a hearing is news when it is scheduled within this many days
ICS_BEHIND_DAYS = 90         # the calendar keeps hearings held in the last 90 days
_INT = re.compile(r"^Int \d{4}-\d{4}$")

COLUMNS = ["event_id", "body_name", "starts_at", "location", "status", "agenda_status", "comment",
           "legistar_url", "agenda_file", "video_url", "matters", "recorded", "procedural", "last_modified"]

DDL_NEXT = f"""
DROP TABLE IF EXISTS {TABLE}_next;
CREATE TABLE {TABLE}_next (
    event_id      INTEGER PRIMARY KEY,
    body_name     TEXT NOT NULL,
    starts_at     TIMESTAMPTZ NOT NULL,
    location      TEXT NOT NULL,
    status        TEXT NOT NULL,
    agenda_status TEXT NOT NULL,
    comment       TEXT NOT NULL,
    legistar_url  TEXT NOT NULL,
    agenda_file   TEXT NOT NULL,
    video_url     TEXT NOT NULL,
    matters       JSONB NOT NULL,
    recorded      JSONB NOT NULL,
    procedural    INTEGER NOT NULL,
    last_modified TEXT
);
CREATE INDEX {TABLE}_next_starts ON {TABLE}_next (starts_at);
CREATE INDEX {TABLE}_next_body ON {TABLE}_next (body_name);
"""


def _start(data: dict, fname: str):
    """The event's start, New York time: its own `Date` ("2026-01-07T12:00:00-05:00"), else the file name's."""
    v = str(data.get("Date") or "")
    try:
        d = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
        return d.astimezone(NY) if d.tzinfo else d.replace(tzinfo=NY)
    except ValueError:
        ev = hc.parse_event_filename(fname)
        return ev["start"] if ev else None


def row_from_event(fname: str, data) -> dict | None:
    """One event file -> one row; None for a file with no id, no body or no start."""
    if not isinstance(data, dict):
        return None
    try:
        eid = int(data.get("ID") or 0)
    except (TypeError, ValueError):
        eid = 0
    body = str(data.get("BodyName") or "").strip()
    start = _start(data, fname)
    if not eid or not body or start is None:
        return None
    matters, procedural = hc.agenda_matters(data.get("Items") or [])
    return {
        "event_id": eid, "body_name": body, "starts_at": start,
        "location": str(data.get("Location") or "").strip(),
        "status": hc.event_status(data),
        "agenda_status": str(data.get("AgendaStatusName") or ""),
        "comment": str(data.get("Comment") or "").strip()[:300],
        "legistar_url": str(data.get("InSiteURL") or f"https://legistar.council.nyc.gov/MeetingDetail.aspx?LEGID={eid}&GID=61"),
        "agenda_file": str(data.get("AgendaFile") or ""),
        "video_url": str(data.get("VideoPath") or ""),
        # The /council page's agenda (routers/data_pipeline.get_hearings): the matters on the printed agenda, in its
        # order, those recorded at the meeting but not on it, each with its first action, and how many procedural
        # entries (roll call, invocation…) were folded away (hearingcalendar.agenda_matters).
        "matters": [_matter(m) for m in matters if m["on_agenda"]],
        "recorded": [_matter(m) for m in matters if not m["on_agenda"]],
        "procedural": procedural,
        "last_modified": data.get("LastModified"),
    }


def _matter(m: dict) -> dict:
    return {"file": m["file"], "name": m["name"][:200], "type": m["type"], "action": m.get("action") or ""}


def bills_of(row: dict) -> list:
    """The Introductions on a hearing's agenda ("Int 0994-2024"), in agenda order."""
    return [m["file"] for m in row.get("matters") or [] if _INT.match(m.get("file") or "")]


def when(start: dt.datetime) -> str:
    """'December 9, 2026, 10:00 am' in New York: the site's one date format (datetext, owner 2026-12-04)."""
    return hc.datetext.date_time(start.astimezone(NY))


def _agenda_words(row: dict) -> str:
    n = len(bills_of(row))
    other = len(row.get("matters") or []) - n
    parts = ([f"{n} bill" + ("" if n == 1 else "s")] if n else []) + ([f"{other} other item" + ("" if other == 1 else "s")] if other else [])
    return " and ".join(parts)


def hearing_state(row: dict) -> dict:
    return {"starts_at": row["starts_at"].astimezone(dt.timezone.utc).isoformat(), "status": row["status"],
            "bills": bills_of(row)}


def hearing_events(prev: dict | None, row: dict, now: dt.datetime) -> list:
    """What changed about one hearing since the last look (follow_state 'council_hearing', keyed by event id).

    - first seen, upcoming within UPCOMING_DAYS and not deferred: "hearing scheduled";
    - its start moved: "moved to …" (said once per new start);
    - it became deferred: "deferred" (said once);
    A hearing already held is never news here: what it did reaches the bills' history (council_events).
    Every event is `council_hearing_scheduled`, the one option both council kinds offer for the calendar;
    `facts.change` says which. Scope: the committee, and each bill on its agenda."""
    start = row["starts_at"]
    if start < now or start > now + dt.timedelta(days=UPCOMING_DAYS):
        return []
    body, eid, state = row["body_name"], row["event_id"], hearing_state(row)
    where = f", {row['location']}" if row["location"] else ""
    agenda = _agenda_words(row)
    on = f", on {agenda}" if agenda else ""
    if prev is None:
        if row["status"] == "deferred":
            return []
        change, text = "scheduled", f"{body}: hearing scheduled {when(start)}{where}{on}."
    elif row["status"] == "deferred" and prev.get("status") != "deferred":
        change, text = "deferred", f"{body}: the hearing of {when(start)} is deferred (the Council's calendar says so)."
    elif state["starts_at"] != prev.get("starts_at") and row["status"] != "deferred":
        change, text = "moved", f"{body}: hearing moved to {when(start)}{where}{on}."
    else:
        return []
    scope = [f"committee:{body}"] + [f"bill:{f}" for f in bills_of(row)]
    return [{"event": "council_hearing_scheduled", "scope": scope,
             "facts": {"event_id": eid, "change": change, "committee": body, "bills": bills_of(row),
                       "starts_at": state["starts_at"]},
             "sentence": text, "record_url": row["legistar_url"], "source_url": CALENDAR_URL,
             "occurred_on": now.astimezone(NY).date().isoformat(),
             "dedupe": f"hearing|{eid}|{change}|{state['starts_at']}"}]


# ── iCalendar (RFC 5545). The exam schedule's feed (modules/examschedule) is the twin: same escaping and folding.

def _esc(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    out.append(cur.decode("utf-8"))
    return [out[0]] + [" " + x for x in out[1:]]


def _seq(row: dict) -> int:
    """SEQUENCE: minutes since 2020 of the file's LastModified, so it only rises as the Council edits it."""
    try:
        d = dt.datetime.fromisoformat(str(row.get("last_modified") or "").replace("Z", "+00:00"))
        return max(0, int((d - dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc)).total_seconds() // 60))
    except ValueError:
        return 0


def as_datetime(v):
    """A timestamptz as the async select hands it back: a datetime, or the ISO string its JSON round trip makes."""
    if isinstance(v, dt.datetime):
        return v
    d = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


HEARING_MINUTES = 120  # Legistar states a start only; two hours is a placeholder end, and the event says so


def calendar(rows: list, *, name: str, stamp: dt.datetime, page_url: str, synced: str | None = None) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Sarapis//Databook Council hearings//EN",
             "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_esc(name)}", "X-WR-TIMEZONE:America/New_York",
             "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H",
             f"X-WR-CALDESC:{_esc('NYC Council hearings from the Council’s Legistar calendar, via the nyc_legislation mirror and Databook. Calendar apps check for changes on their own schedule (Google about once a day); a hearing deferred since then may still show. The Council’s own calendar: ' + CALENDAR_URL + ' ' + page_url)}",
             "BEGIN:VTIMEZONE", "TZID:America/New_York",
             "BEGIN:DAYLIGHT", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0400", "TZNAME:EDT", "DTSTART:19700308T020000",
             "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "END:DAYLIGHT",
             "BEGIN:STANDARD", "TZOFFSETFROM:-0400", "TZOFFSETTO:-0500", "TZNAME:EST", "DTSTART:19701101T020000",
             "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "END:STANDARD", "END:VTIMEZONE"]
    dtstamp = stamp.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for r in sorted(rows, key=lambda r: (as_datetime(r["starts_at"]), r["event_id"])):
        s = as_datetime(r["starts_at"]).astimezone(NY)
        e = s + dt.timedelta(minutes=HEARING_MINUTES)
        bills = [m for m in r.get("matters") or []]
        desc = [f"{r['body_name']}, {when(s)} (New York time)."]
        if r["comment"]:
            desc.append(r["comment"] + ".")
        if bills:
            desc.append("On the agenda: " + "; ".join(f"{m['file']} {m['name']}".strip() for m in bills[:15])
                        + (f"; and {len(bills) - 15} more" if len(bills) > 15 else "") + ".")
        desc.append("The end time is a placeholder: the Council states a start only.")
        if synced:
            desc.append(f"As of the mirror's sync {synced}.")
        desc.append(f"Legistar: {r['legistar_url']}")
        ev = ["BEGIN:VEVENT", f"UID:council-hearing-{r['event_id']}@databook.nyc", f"DTSTAMP:{dtstamp}",
              f"SEQUENCE:{_seq(r)}",
              f"DTSTART;TZID=America/New_York:{s:%Y%m%dT%H%M%S}", f"DTEND;TZID=America/New_York:{e:%Y%m%dT%H%M%S}",
              f"SUMMARY:{_esc(('Deferred: ' if r['status'] == 'deferred' else '') + r['body_name'] + ' hearing')}",
              f"DESCRIPTION:{_esc(' '.join(desc))}", f"URL:{r['legistar_url']}"]
        if r["location"]:
            ev.append(f"LOCATION:{_esc(r['location'])}")
        ev.append("STATUS:CANCELLED" if r["status"] == "deferred" else "STATUS:CONFIRMED")
        ev.append("END:VEVENT")
        lines.extend(ev)
    lines.append("END:VCALENDAR")
    return "\r\n".join(x for line in lines for x in _fold(line)) + "\r\n"
