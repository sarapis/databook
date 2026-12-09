"""The News page's calendar: every Council hearing, City Record hearing or meeting, and community board meeting in
the days ahead, each event ONCE. Pure functions, no I/O; routers/org_news.py reads the rows.

⚠⚠ ONE HEARING, ONE ROW. Measured on 2026-12-07 for the next seven days:
- The Council's Legistar calendar listed 28 events for 16 hearings. A joint hearing is one event PER COMMITTEE
  (Youth Workforce Development: Children and Youth, Civil Service and Labor, Workforce Development, same room, same
  minute), and 3 of the 28 were deferred. Committees at the same minute in the same room are one hearing; a deferred
  event is never merged into a held one (the deferred Civil and Human Rights hearing sat in Council Chambers at the
  minute Public Safety and Transportation met there).
- The City Record republishes the Council's own hearings ("12-8-26 Subcommittee on Zoning and Franchises meeting",
  agency City Council): Legistar is their source, so those notices are dropped.
- The City Record lists one Franchise and Concession Review Committee hearing twice when two agencies file it (OTI's
  notice and DOT's JCDecaux notice, both December 7 at 2:30 pm): notices at the same minute naming the same body are
  one row, the other filer kept in `also`.
- A City Record notice with an event date that is not a hearing or meeting (an LPC report) is no event
  (crolnotice.is_meeting).
"""
from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

try:
    import crolnotice
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import crolnotice

NY = ZoneInfo("America/New_York")
DAYS = 14
CAP = 400                                              # rows any one source may bring

COUNCIL_SQL = ("SELECT event_id, body_name, starts_at, location, status, legistar_url, matters FROM council_hearings "
               "WHERE starts_at >= $1 AND starts_at < $2 ORDER BY starts_at, body_name LIMIT $3")
CROL_SQL = ('SELECT "RequestID", "ShortTitle", "EventDate", "SectionName", "TypeOfNoticeDescription", '
            '"wegov-org-name", "wegov-org-id", event_date_parsed FROM crol '
            "WHERE event_date_parsed >= $1 AND event_date_parsed <= $2 ORDER BY event_date_parsed LIMIT $3")
CROL_URL = "https://a856-cityrecord.nyc.gov/RequestDetail/{}"
COUNCIL_AGENCY = re.compile(r"^\s*(new york )?city council\s*$", re.I)
# Bodies the City Record names in more than one agency's notice of one hearing: (key, pattern).
_BODIES = (("fcrc", re.compile(r"\bFCRC\b|Franchise and Concession Review", re.I)),
           ("lpc", re.compile(r"Landmarks Preservation Commission", re.I)),
           ("bsa", re.compile(r"Board of Standards and Appeals", re.I)),
           ("cpc", re.compile(r"City Planning Commission", re.I)))
_TOPIC = re.compile(r"^\s*Oversight\s*[-–—:]\s*", re.I)
_COMMITTEE = re.compile(r"^(Committee on (the )?|Subcommittee on )", re.I)


def _ny(v) -> dt.datetime:
    if isinstance(v, str):
        v = dt.datetime.fromisoformat(v)
    return (v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)).astimezone(NY)


def _time(d: dt.datetime | None) -> str | None:
    if d is None:
        return None
    return d.strftime("%I:%M %p").lstrip("0").lower() if d.hour or d.minute else None   # "10:00 am", as boards write it


def _short(body: str) -> str:
    """'Committee on Public Safety' -> 'Public Safety'; the Stated Meeting and others as named."""
    return _COMMITTEE.sub("", (body or "").strip()) or (body or "").strip()


def topic(matters) -> str | None:
    """What a hearing is about: its first oversight topic, else its first matter's name; None with no agenda."""
    ms = [m for m in (matters or []) if isinstance(m, dict) and (m.get("name") or "").strip()]
    if not ms:
        return None
    pick = next((m for m in ms if (m.get("type") or "").lower() == "oversight"), ms[0])
    return _TOPIC.sub("", pick["name"].strip()).rstrip(".") or None


def council(rows: list) -> tuple[list, dict]:
    """Council events as calendar items, joint hearings merged: (items, counts {listings, hearings, deferred})."""
    groups, order = {}, []
    for r in rows:
        when = _ny(r["starts_at"])
        deferred = (r.get("status") or "").lower() == "deferred"
        key = (when.isoformat(), " ".join((r.get("location") or "").lower().split()), deferred,
               r["event_id"] if deferred else None)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(r)
    items = []
    for key in order:
        rs = groups[key]
        when = _ny(rs[0]["starts_at"])
        names = [_short(r["body_name"]) for r in rs]
        about = next((t for t in (topic(r.get("matters")) for r in rs) if t), None)
        joint = len(rs) > 1
        lead = "Joint hearing: " + "; ".join(names) if joint else rs[0]["body_name"]
        items.append({"kind": "council", "date": when.date().isoformat(), "time": _time(when),
                      "title": about or lead, "who": lead if about else "City Council",
                      "committees": names, "bodies": [r["body_name"] for r in rs], "borough": None,
                      "joint": joint, "deferred": key[2], "cancelled": False,
                      "url": rs[0].get("legistar_url") or "", "also": [], "_at": when})
    deferred = sum(1 for i in items if i["deferred"])
    return items, {"listings": len(rows), "hearings": len(items) - deferred, "deferred": deferred}


def _body(title: str) -> str | None:
    for key, rx in _BODIES:
        if rx.search(title or ""):
            return key
    return None


def city_record(rows: list) -> tuple[list, dict]:
    """City Record hearings and meetings as calendar items: (items, counts {notices, council_dropped, merged,
    not_events}). The Council's own notices are dropped (Legistar is their source); one body's hearing filed by
    two agencies is one row."""
    items, seen, counts = [], {}, {"notices": len(rows), "council_dropped": 0, "merged": 0, "not_events": 0}
    for r in rows:
        if not crolnotice.is_meeting(r):
            counts["not_events"] += 1
            continue
        agency = crolnotice.agency_name(r)
        if COUNCIL_AGENCY.match(agency or ""):
            counts["council_dropped"] += 1
            continue
        title = crolnotice.title(r)
        when_txt = crolnotice.event_when(r.get("EventDate"))
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?: (\d{1,2}):(\d{2}) ([AP]M))?", when_txt or "")
        if not m:
            continue
        mo, d, y, hh, mm, ap = m.groups()
        at = None
        if hh:
            h = int(hh) % 12 + (12 if ap == "PM" else 0)
            at = dt.datetime(int(y), int(mo), int(d), h, int(mm), tzinfo=NY)
        date = dt.date(int(y), int(mo), int(d)).isoformat()
        body = _body(title)
        key = (date, _time(at), body or " ".join(title.lower().split()))
        if key in seen:
            first = seen[key]
            if agency not in first["also"] and agency != first["who"]:
                first["also"].append(agency)
            counts["merged"] += 1
            continue
        item = {"kind": "city-record", "date": date, "time": _time(at), "title": title, "who": agency,
                "committees": [], "bodies": [], "borough": None, "joint": False, "deferred": False, "cancelled": False,
                "url": CROL_URL.format(r["RequestID"]), "also": [], "_at": at}
        seen[key] = item
        items.append(item)
    return items, counts


BOROUGHS = ("Manhattan", "Bronx", "Brooklyn", "Queens", "Staten Island")


def borough(board: str | None) -> str | None:
    """A community board's borough from its name ("Manhattan Community Board # 2", "Staten Island CB 1")."""
    for b in BOROUGHS:
        if (board or "").strip().lower().startswith(b.lower()) or (board or "").lower().startswith("the " + b.lower()):
            return b
    return None


def boards(meetings: list) -> list:
    """The News page's board meetings (citynews.news_page_payload's, titles already tidied) as calendar items."""
    out = []
    for m in meetings:
        out.append({"kind": "board", "date": m["date"], "time": m.get("time"), "title": m["title"],
                    "who": m.get("board") or "", "committees": [], "bodies": [],
                    "borough": borough(m.get("board_name") or m.get("board")), "joint": False, "deferred": False,
                    "cancelled": bool(m.get("cancelled")), "url": m.get("url") or "", "also": [], "_at": None,
                    "org_id": m.get("org_id")})
    return out


def _minutes(t: str | None) -> int:
    m = re.match(r"^(\d{1,2})(?::(\d\d))? ([ap])m$", t or "")
    if not m:
        return -1                                      # an event with no time leads its day
    return (int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0)) * 60 + int(m.group(2) or 0)


def calendar(council_rows: list, crol_rows: list, meetings: list, today: dt.date, days: int = DAYS) -> dict:
    """{days, items, counts}: every event from today to `days` ahead, soonest first, each {kind (council |
    city-record | board), date, time, title, who, committees, bodies (the Council's full committee names, for a
    committee follow), borough (a board's), joint, deferred, cancelled, url, also}. `counts`
    says what was merged or dropped, so a page can state it: council {listings, hearings, deferred}, city_record
    {notices, council_dropped, merged, not_events}, boards (meetings), and per day the events that will be held."""
    last = (today + dt.timedelta(days=days)).isoformat()
    c_items, c_counts = council(council_rows)
    r_items, r_counts = city_record(crol_rows)
    b_items = boards(meetings)
    items = [i for i in c_items + r_items + b_items if today.isoformat() <= i["date"] <= last]
    rank = {"council": 0, "city-record": 1, "board": 2}
    items.sort(key=lambda i: (i["date"], _minutes(i["time"]), rank[i["kind"]], i["title"]))
    per_day = {}
    for i in items:
        if not (i["deferred"] or i["cancelled"]):
            per_day[i["date"]] = per_day.get(i["date"], 0) + 1
    for i in items:
        i.pop("_at", None)
    return {"days": days, "items": items,
            "counts": {"council": c_counts, "city_record": r_counts, "boards": len(b_items), "per_day": per_day}}
