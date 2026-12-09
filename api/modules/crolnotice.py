"""How the MCP notice tools print one City Record (`crol`) notice.

One owner for the four things a notice line can get wrong (measured 2026-10-12 on
the public MCP, defects 3, 8 and 37 of the notices tools):

- WHICH DATE. `StartDate` is the day the City Record PUBLISHED the notice;
  `EventDate` is the day the hearing or meeting is HELD (the DCAS lease hearing
  20261002028 was published 10/09/2026 and is held 11/10/2026 10:00 AM). Every
  date is printed with what it is, and a notice with an event says where.
- WHICH BODY. The City Record files its Court Notices under the agency "Supreme
  Court": condemnation proceedings in the New York State Supreme Court of a county.
  The normalizer maps that name to the Supreme Court of the United States
  (`wegov-org-id` 170030002). All 153 rows filed there are Court Notices with
  AgencyName "Supreme Court"; 78 name "Supreme Court of the State of New York" in
  their text and none names the United States court. Until the register is
  corrected (see the PR that added this module), the tools print the State court.
- WHETHER THE TITLE IS WHOLE. "..." only when the title was cut.

Pure functions, no database: tests load this file by path.
"""
import re

# The register's id for the Supreme Court of the United States. It publishes
# nothing in the City Record; every crol row filed under it is the NYS court.
US_SUPREME_COURT_ORG_ID = "170030002"
NYS_SUPREME_COURT = "New York State Supreme Court"
NYS_SUPREME_COURT_NOTE = (
    'the City Record files these as "Supreme Court"; the county is named in the notice. '
    "Databook's register maps them to the Supreme Court of the United States (ID 170030002) "
    "in error: it is not that court"
)

NYS_SUPREME_COURT_ROW_NOTE = 'filed as "Supreme Court"; the county is in the notice; not the US Supreme Court'

TITLE_CHARS = 160

_EVENT_RE = re.compile(r"^\s*(\d{1,2}/\d{1,2}/\d{4})(?:\s+(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp][Mm]))?\s*$")


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def is_us_supreme_court(org_id) -> bool:
    return _s(org_id) == US_SUPREME_COURT_ORG_ID


def agency_name(row: dict) -> str:
    """The body that filed the notice, never the US Supreme Court for a City Record row."""
    if is_us_supreme_court(row.get("wegov-org-id")):
        return f"{NYS_SUPREME_COURT} ({NYS_SUPREME_COURT_ROW_NOTE})"
    return _s(row.get("wegov-org-name")) or "N/A"


def title(row: dict, limit: int = TITLE_CHARS) -> str:
    """The notice's title; ends in "..." only when it was cut."""
    t = " ".join(_s(row.get("ShortTitle")).split())
    if not t:
        return "(no title)"
    if len(t) <= limit:
        return t
    return t[:limit].rstrip() + "..."


def event_when(raw) -> str:
    """'11/10/2026 10:00 AM'; a midnight time is the source's 'no time given'."""
    s = _s(raw)
    if not s:
        return ""
    m = _EVENT_RE.match(s)
    if not m:
        return s
    day, hh, mm, ampm = m.groups()
    if hh is None:
        return f"{day} (no time given)"
    if int(hh) == 12 and mm == "00" and ampm.upper() == "AM":
        return f"{day} (no time given)"
    return f"{day} {int(hh)}:{mm} {ampm.upper()}"


def event_place(row: dict) -> str:
    parts = [_s(row.get(k)) for k in ("EventBuildingName", "EventStreetAddress1", "EventStreetAddress2", "EventCity")]
    tail = " ".join(p for p in (_s(row.get("EventStateCode")), _s(row.get("EventZipCode"))) if p)
    parts.append(tail)
    seen, out = set(), []
    for p in parts:
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return ", ".join(out)


def published(row: dict) -> str:
    """The publication date, labelled as one."""
    return f"Published {_s(row.get('StartDate')) or '(date not given)'}"


# The notice types that ARE a hearing or a meeting. ⚠ The City Record fills `EventDate`
# on other notices too: the Landmarks Preservation Commission's monthly Advisory and
# Binding Reports (Special Materials, "Notice") and a rule's comment-period extension
# (Agency Rules, "Notice") carry one, and "Held on" made them read as meetings
# (found 2026-12-02). Measured on prod 2026-12-03 over notices since 2024: about 94% of
# the rows with an event date are typed "Public Hearings" or "Meeting"; the rest are
# "Notice", "Public Comment" or "Sale". Only the first two say "Held on".
MEETING_TYPES = ("public hearings", "public hearing", "meeting", "meetings")


def is_meeting(row: dict) -> bool:
    """True when the notice's type says it is a hearing or a meeting."""
    return _s(row.get("TypeOfNoticeDescription")).lower() in MEETING_TYPES


def event_line(row: dict) -> str:
    """'' when the notice has no event date; for a hearing or meeting, when it is HELD
    and where; for any other notice, the date it gives, labelled neutrally."""
    when = event_when(row.get("EventDate"))
    if not when:
        return ""
    place = event_place(row)
    if is_meeting(row):
        place = place or "not given in the notice's location fields"
        return f"Held on: {when} (the event date, not the publication date) | Where: {place}"
    return (f"Date given: {when} (a date the notice gives, not the publication date; its type "
            f"is not a hearing or meeting)" + (f" | Place given: {place}" if place else ""))


# The columns event_line reads, for the tools' SELECTs.
EVENT_COLUMNS = ('"EventDate", "EventBuildingName", "EventStreetAddress1", "EventStreetAddress2", '
                 '"EventCity", "EventStateCode", "EventZipCode"')
