"""The Council hearing calendar's rules: which events are upcoming, and which agency a
committee oversees. Pure functions, no I/O; the MCP hearing tools own the fetching.

⚠⚠ UPCOMING MEANS FROM NOW, IN NEW YORK, BY THE MINUTE. Until 2026-10-12
`get_upcoming_hearings` used the server clock (UTC), compared each event at
MIDNIGHT, sorted the window oldest first and cut it at 25. Measured that day at
21:13 UTC: the window held 47 events and the tool printed 15 past + 10 upcoming,
stopping at 10-16 under a header announcing "Oct 05 – Oct 26", so the Land Use
meeting of 10-21 and the Stated Meeting of 10-22 silently did not exist; and a
hearing later TODAY read as past (after 20:00 New York "today" was already
tomorrow). Upcoming is now every event starting at or after this minute in New
York, soonest first; held events are a separate list, newest first; and the
counts printed are the counts in the window, not the counts shown.

⚠⚠ A COMMITTEE NAMES AN AGENCY THROUGH A CURATED MAP, NEVER A KEYWORD. The hearing
brief chose agencies by keyword -> `ILIKE '%DEP%'`, which matches every
"DEPartment": a Sanitation hearing carried DOT's $998M camera contract (the word
"street" in a bill title), CDW's $3B citywide IT master and "1918 open positions".
Each committee below maps to the PASSPort agency strings of the agencies it
oversees, and the caller resolves those strings to org ids through
modules/agencyalias. A committee that oversees no single agency (Finance, Land Use,
Contracts, the Stated Meeting) maps to nothing, and the brief says so instead of
guessing.
"""
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

try:
    import datetext                                     # every date a reader sees: "March 31, 2030" (owner, 2026-12-04)
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import datetext

NY = ZoneInfo("America/New_York")

# committee slug (as `committee_slug(BodyName)` folds it; the mirror's file names use
# the same folding) -> the PASSPort `contracts.agency` strings of the agencies it
# oversees. Strings, not ids: modules/agencyalias resolves them, one owner.
COMMITTEE_AGENCIES = {
    "aging": ["DEPARTMENT FOR THE AGING"],
    "subcommittee-on-senior-centers-and-food-security": ["DEPARTMENT FOR THE AGING"],
    "children-and-youth": ["ADMINISTRATION FOR CHILDREN'S SERVICES",
                           "DEPARTMENT OF YOUTH AND COMMUNITY DEVELOPMENT"],
    "civil-and-human-rights": ["COMMISSION ON HUMAN RIGHTS"],
    "consumer-and-worker-protection": ["DEPT. OF CONSUMER & WORKER PROTECTION"],
    "criminal-justice": ["DEPARTMENT OF CORRECTION", "DEPARTMENT OF PROBATION",
                         "OFFICE OF CRIMINAL JUSTICE (002)"],
    "cultural-affairs-libraries-and-international-relations": ["DEPARTMENT OF CULTURAL AFFAIRS"],
    "education": ["DEPARTMENT OF EDUCATION"],
    "environmental-protection-and-waterfronts": ["DEPARTMENT OF ENVIRONMENTAL PROTECTION"],
    "fire-and-emergency-management": ["FIRE DEPARTMENT", "OFFICE OF EMERGENCY MANAGEMENT"],
    # DSS, not HRA: HRA's own org held 4 contracts, $1.3M (local copy, 2026-10-12); its procurement is filed under DSS.
    "general-welfare": ["DEPARTMENT OF SOCIAL SERVICES",
                        "DEPARTMENT OF HOMELESS SERVICES"],
    "health": ["DEPARTMENT OF HEALTH AND MENTAL HYGIENE"],
    "mental-health-and-substance-use": ["DEPARTMENT OF HEALTH AND MENTAL HYGIENE"],
    "mental-health-and-addiction": ["DEPARTMENT OF HEALTH AND MENTAL HYGIENE"],
    "housing-and-buildings": ["DEPARTMENT OF HOUSING PRESERVATION AND DEVELOPMENT",
                              "DEPARTMENT OF BUILDINGS"],
    "parks-and-recreation": ["DEPARTMENT OF PARKS AND RECREATION"],
    "public-safety": ["NEW YORK CITY POLICE DEPARTMENT"],
    "sanitation-and-solid-waste-management": ["DEPARTMENT OF SANITATION"],
    "small-business": ["DEPARTMENT OF SMALL BUSINESS SERVICES"],
    "technology": ["DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS"],
    "transportation-and-infrastructure": ["DEPARTMENT OF TRANSPORTATION"],
    "veterans": ["DEPARTMENT OF VETERANS' SERVICES"],
}


def committee_slug(name: str) -> str:
    """'Committee on Sanitation and Solid Waste Management' -> 'sanitation-and-solid-
    waste-management': the folding the mirror uses in its file names."""
    s = (name or "").strip().lower()
    s = re.sub(r"^committee on (the )?", "", s)
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def agencies_for_committee(name: str) -> list:
    """The PASSPort agency strings a committee oversees; [] when it oversees no single
    agency (or is not on the map), which the caller must SAY, never fill by keyword."""
    return list(COMMITTEE_AGENCIES.get(committee_slug(name), []))


def parse_event_filename(fname: str, year=None):
    """'2026-10-21_13_00_land-use_22699.json' -> {start (New York, tz-aware), date_str,
    time, committee_slug, event_id, filename, year}; None for anything else."""
    if not (fname or "").endswith(".json"):
        return None
    parts = fname[:-5].split("_")
    if len(parts) < 4:
        return None
    try:
        day = datetime.strptime(parts[0], "%Y-%m-%d")
        hh, mm = int(parts[1]), int(parts[2])
    except ValueError:
        return None
    event_id = parts[-1] if parts[-1].isdigit() else ""
    slug = "-".join(parts[3:-1] if event_id else parts[3:]) or "unknown"
    return {
        "filename": fname,
        "start": day.replace(hour=hh, minute=mm, tzinfo=NY),
        "date_str": parts[0],
        "time": f"{hh:02d}:{mm:02d}",
        "committee_slug": slug,
        "event_id": event_id,
        "year": year if year is not None else day.year,
    }


def now_ny(now=None) -> datetime:
    """This minute in New York (a naive `now` is taken as UTC, the server clock)."""
    if now is None:
        return datetime.now(NY)
    if now.tzinfo is None:
        now = now.replace(tzinfo=ZoneInfo("UTC"))
    return now.astimezone(NY)


def window(now, days_ahead: int, days_behind: int):
    """(now, last instant of the forward window, first instant of the backward one), all
    New York time, whole calendar days: 'next 14 days' runs to the end of day 14."""
    n = now_ny(now)
    today = n.replace(hour=0, minute=0, second=0, microsecond=0)
    end = today + timedelta(days=max(0, days_ahead) + 1) - timedelta(microseconds=1)
    start = today - timedelta(days=max(0, days_behind))
    return n, end, start


def split_events(events, now, days_ahead: int, days_behind: int):
    """(upcoming soonest first, held newest first). Upcoming = starts at or after this
    minute and no later than the end of the window; held = started before now and on
    or after the window's first day. An event under way counts as held: it started."""
    n, end, start = window(now, days_ahead, days_behind)
    upcoming = sorted((e for e in events if n <= e["start"] <= end),
                      key=lambda e: (e["start"], e["event_id"]))
    held = sorted((e for e in events if start <= e["start"] < n),
                  key=lambda e: (e["start"], e["event_id"]), reverse=True)
    return upcoming, held


def matches_committee(ev: dict, term) -> bool:
    """A committee filter over the file name's slug: every word of the term must appear
    (so 'land use' finds 'land-use' and not 'subcommittee-on-zoning-and-franchises')."""
    words = [w for w in re.split(r"[^a-z0-9]+", (term or "").lower()) if w]
    slug_words = set(ev.get("committee_slug", "").split("-"))
    return all(w in slug_words for w in words)


def when_text(start: datetime) -> str:
    """'October 21, 2026, 1:00 pm ET' (datetext)."""
    return f"{datetext.date_time(start)} ET"


# ⚠⚠ A LISTED HEARING MAY BE DEFERRED. The calendar keeps a postponed meeting on file
# with AgendaStatusName "Deferred" (114 of the 614 events of 2026 in the mirror,
# 2026-10-12); it has no separate "cancelled" status. On 2026-10-12 the live
# get_upcoming_hearings printed 7 hearings for Oct 14-15 as "Upcoming", and 5 of them
# (22718, 22721, 22722, 22726, 22727) were marked Deferred in their own files. A
# status can also change after the mirror's last sync, so every list says so and
# links the Council's own calendar.
CALENDAR_URL = "https://legistar.council.nyc.gov/Calendar.aspx"


def event_status(data) -> str:
    """'deferred' when the event's own Legistar status says so, '' when it does not,
    'unknown' when the event file could not be read."""
    if not isinstance(data, dict):
        return "unknown"
    for k in ("AgendaStatusName", "MinutesStatusName"):
        if str(data.get(k) or "").strip().lower() == "deferred":
            return "deferred"
    return ""


def _seq(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def agenda_matters(items):
    """(matters, procedural_count). A matter is an item with a Legistar file number
    (a bill, resolution, land use item, oversight topic); everything else (roll call,
    invocation, adoption of minutes, section headings such as "Report of the Committee
    on Education") is procedural and only counted. Matters come in AGENDA order
    (AgendaSequence; items recorded at the meeting but not on the printed agenda,
    sequence 0, last, by minutes order), each file once, keeping the first action
    recorded for it. Until 2026-10-12 get_hearing_detail printed the Stated Meeting of
    10-08 as 157 "agenda items" in file order, opening with "Invocation" and "Adoption
    of Minutes", the same bill up to three times."""
    matters, procedural = {}, 0
    ordered = sorted(items or [], key=lambda it: (_seq(it.get("AgendaSequence")) == 0,
                                                   _seq(it.get("AgendaSequence")),
                                                   _seq(it.get("MinutesSequence"))))
    for it in ordered:
        f = (it.get("MatterFile") or "").strip()
        if not f:
            procedural += 1
            continue
        m = matters.get(f)
        if m is None:
            matters[f] = {"file": f, "name": (it.get("MatterName") or it.get("Title") or "").strip(),
                          "type": it.get("MatterType") or "", "action": it.get("ActionName") or "",
                          "on_agenda": _seq(it.get("AgendaSequence")) > 0}
        elif not m["action"] and it.get("ActionName"):
            m["action"] = it.get("ActionName")
    return list(matters.values()), procedural
