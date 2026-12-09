"""Where I live (/my/place): the pure half of `routers/place.py`. No I/O.

Everything about one address, from a resident's point of view, read from what Databook already
serves for its building and districts (the building profile, the districts an address is in, the
district pages' capital figures, the Council's hearing calendar, the Council's discretionary
disclosure). Nothing here is ingested for this page. Owner's order, 2026-11-09: my home, who
represents me, what's happening near me, my services.

⚠ A part that cannot be read says so (`available: False`); it is never shown as zero or "none".
"""
from __future__ import annotations

import os
import re


def _load_displaycase():
    """modules/displaycase by its path (the tests replace the `modules` package with a mock)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_displaycase", os.path.join(os.path.dirname(os.path.abspath(__file__)), "displaycase.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_dc = _load_displaycase()


def _load_orgname():
    """modules/orgname (an org's shown name: one owner) by its path, as displaycase."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_orgname", os.path.join(os.path.dirname(os.path.abspath(__file__)), "orgname.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_on = _load_orgname()

# Capital projects shown under "What's happening near me": the phases a resident sees on the
# street (the spine's `current_phase`, as /get/capital/projects/by-district serves it).
ACTIVE_PHASES = ("Construction", "Construction Procurement")
PROJECTS_SHOWN = 5
HEARINGS_DAYS = 60
HEARINGS_SHOWN = 5
DISCRETIONARY_SHOWN = 5

# NYPD names three precincts, not numbers, in its page addresses (checked 2026-11-09).
_PRECINCT_PAGES = {"14": "midtown-south-precinct", "18": "midtown-north-precinct", "22": "central-park-precinct"}
_BORO = {"1": "Manhattan", "2": "Bronx", "3": "Brooklyn", "4": "Queens", "5": "Staten Island"}
_BORO_CODE = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}


def ordinal(n: str) -> str:
    n = str(int(n))
    if n.endswith(("11", "12", "13")):
        return n + "th"
    return n + {"1": "st", "2": "nd", "3": "rd"}.get(n[-1], "th")


def precinct_url(p) -> str | None:
    if not re.fullmatch(r"\d{1,3}", str(p or "")):
        return None
    p = str(int(p))
    return f"https://www.nyc.gov/site/nypd/bureaus/patrol/precincts/{_PRECINCT_PAGES.get(p, ordinal(p) + '-precinct')}.page"


def cd_parts(cd) -> tuple[str, str] | None:
    """'302' -> ('Brooklyn', '2')."""
    m = re.fullmatch(r"([1-5])(\d{2})", str(cd or ""))
    return (_BORO[m.group(1)], str(int(m.group(2)))) if m else None


# ── Council hearings that name the district ──────────────────────────────────
# A Council agenda item about a place names it: "Gowanus Green A: Block 471, Lot 1, Brooklyn,
# Community District 6, Council District 39." or "... Council Districts 11 and 15." Council
# districts are numbered citywide (1-51), so the number alone identifies one; a community district
# number does not (every borough has a 2), which is why the match is on the Council district.
_CC_RUN = re.compile(r"Council\s+Districts?\s+((?:\d{1,2}\s*(?:,|and|&|\s)\s*)*\d{1,2})", re.I)


def council_districts_named(text: str) -> set[str]:
    out = set()
    for m in _CC_RUN.finditer(text or ""):
        out |= {str(int(n)) for n in re.findall(r"\d{1,2}", m.group(1))}
    return out


def hearings_for(events: list, cc: str, limit: int = HEARINGS_SHOWN) -> list:
    """Upcoming Council hearings with an agenda item naming Council District `cc`, soonest
    first, each with the items that name it (a Stated Meeting repeats a committee's items)."""
    cc = str(int(cc))
    out = []
    for e in events or []:
        if e.get("is_past") or e.get("deferred"):
            continue
        items = []
        for a in e.get("agenda_items") or []:
            name = str(a.get("matter_name") or "")
            if cc in council_districts_named(name) and name not in items:
                items.append(name)
        if items:
            out.append({"date": e.get("date"), "when": e.get("when"), "committee": e.get("committee"),
                        "location": e.get("location"), "event_id": e.get("event_id"),
                        "url": e.get("legistar_url") or None, "items": items[:3], "more_items": max(0, len(items) - 3)})
    return out[:limit]


# ── My home ──────────────────────────────────────────────────────────────────

def home(profile: dict | None) -> dict:
    """The building's key figures from its profile (GET /get/building/{bin}): the same numbers
    its /building page prints, never recomputed."""
    if not isinstance(profile, dict) or not profile.get("available"):
        return {"available": False, "reason": (profile or {}).get("reason") or "the building profile did not answer"}
    if not profile.get("found"):
        return {"available": True, "found": False}
    h = profile.get("housing") or {}
    o = profile.get("owner") or {}
    counts = {t.get("key"): t.get("count") for t in (h.get("tables") or []) if isinstance(t, dict)}
    housing = None
    if h.get("available"):
        m = h.get("metrics") or {}
        housing = {"open_violations": m.get("open_violations"), "total_violations": m.get("total_violations"),
                   "complaints": counts.get("hpd_complaints", 0), "evictions": m.get("evictions"),
                   "rent_stabilized": bool(h.get("rent_stabilized")), "is_nycha": bool(h.get("is_nycha"))}
    landlord = o.get("landlord") if isinstance(o.get("landlord"), dict) else None
    port = o.get("portfolio") if isinstance(o.get("portfolio"), dict) else None
    owner = None
    if landlord or (profile.get("assessment") or {}).get("owner"):
        # Names in normal case for display (design review 2026-12-03, M6: "THE DAKOTA INC.", "BENJAMIN DOLLER").
        owner = {"registered": _dc.name((landlord or {}).get("corp")), "head_officer": _dc.name((landlord or {}).get("head_officer")),
                 "on_tax_roll": _dc.name((profile.get("assessment") or {}).get("owner")),
                 "buildings": (port or {}).get("building_count"), "units": (port or {}).get("units_total")}
    b = profile.get("building") or {}
    u = profile.get("units") or {}
    return {"available": True, "found": True, "address": profile.get("address"), "bbl": profile.get("bbl"),
            "year_built": b.get("year_built"), "floors": b.get("floors"), "units": u.get("residential"),
            "housing": housing, "housing_reason": None if housing else (h.get("reason") or "not read"),
            "owner": owner}


# ── What's happening near me ─────────────────────────────────────────────────

def active_projects(payload: dict | None, limit: int = PROJECTS_SHOWN) -> dict:
    """The district's capital projects in construction or being procured for it, largest planned
    first, from /get/capital/projects/by-district (the district page's Capital tab)."""
    if not isinstance(payload, dict) or not payload.get("available", True) or not isinstance(payload.get("rows"), list):
        return {"available": False}
    rows = [r for r in payload["rows"] if isinstance(r, dict) and r.get("current_phase") in ACTIVE_PHASES]
    rows.sort(key=lambda r: -(r.get("planned_total_usd") or 0))
    return {"available": True, "count": len(rows), "rows": [
        {"id": r.get("id") or r.get("maprojid"), "description": r.get("description"), "agency": r.get("agency_name"),
         "phase": r.get("current_phase"), "planned_total_usd": r.get("planned_total_usd"),
         "forecast_completion": r.get("forecast_completion")} for r in rows[:limit]]}


def capital_counts(stats: dict | None) -> dict:
    """The district's project counts from /get/capital/stats/{type}/{id}, as its page shows them."""
    if not isinstance(stats, dict) or not stats.get("available") or not stats.get("found"):
        return {"available": False}
    s = stats.get("schedule") or {}
    return {"available": True, "projects": stats.get("projects"), "in_construction": s.get("in_construction"),
            "completed": s.get("completed"), "late_forecast": s.get("late_forecast")}


# The Council's discretionary disclosure (`council_discretionary_public`, FY2009 on), placed by the
# RECIPIENT's address ("Council District" is where the organization is, geocoded, not who funded
# it). The newest fiscal year in the district, every status as published (Cleared and Pending).
# "Amount ($)" is text: a malformed value is skipped, never a failed page.
DISCRETIONARY_SQL = """
WITH d AS (
    SELECT "Fiscal Year" AS fy, "Legal Name of Organization" AS org, "EIN" AS ein, "Source" AS source,
           CASE WHEN "Amount ($)" ~ '^-?[0-9]+(\\.[0-9]+)?$' THEN "Amount ($)"::numeric END AS amount
    FROM council_discretionary_public
    WHERE "Council District" = $1 AND "Fiscal Year" ~ '^[0-9]{4}$'
), latest AS (SELECT max(fy) AS fy FROM d)
SELECT d.fy, d.org, max(d.ein) AS ein, count(*) AS awards, sum(d.amount)::float8 AS amount,
       string_agg(DISTINCT d.source, '; ') AS sources
FROM d, latest WHERE d.fy = latest.fy
GROUP BY d.fy, d.org
ORDER BY amount DESC NULLS LAST, d.org
"""


# Every council district's total in the SAME year and on the SAME terms as DISCRETIONARY_SQL (the City Council map,
# owner 2026-11-19): one owner of what "a district's discretionary funding" means. Awards with no district (citywide,
# borough-wide) belong to none and are counted apart.
DISCRETIONARY_BY_DISTRICT_SQL = """
WITH d AS (
    SELECT "Fiscal Year" AS fy, nullif(trim("Council District"), '') AS cc,
           CASE WHEN "Amount ($)" ~ '^-?[0-9]+(\\.[0-9]+)?$' THEN "Amount ($)"::numeric END AS amount
    FROM council_discretionary_public
    WHERE "Fiscal Year" ~ '^[0-9]{4}$'
), latest AS (SELECT max(fy) AS fy FROM d)
SELECT d.fy, d.cc, count(*) AS awards, sum(d.amount)::float8 AS amount
FROM d, latest WHERE d.fy = latest.fy
GROUP BY d.fy, d.cc
"""


def discretionary(rows: list | None, limit: int = DISCRETIONARY_SHOWN) -> dict:
    """Rows of DISCRETIONARY_SQL (one per organization) -> the year's awards, total, top recipients."""
    if rows is None:
        return {"available": False}
    rows = [r for r in rows if isinstance(r, dict)]
    if not rows:
        return {"available": True, "fiscal_year": None, "awards": 0, "organizations": 0, "amount": None, "top": []}
    amounts = [r.get("amount") for r in rows if r.get("amount") is not None]
    return {"available": True, "fiscal_year": rows[0].get("fy"),
            "awards": sum(int(r.get("awards") or 0) for r in rows), "organizations": len(rows),
            "amount": float(sum(amounts)) if amounts else None,
            "top": [{"organization": r.get("org"), "ein": r.get("ein") or None, "awards": int(r.get("awards") or 0),
                     "amount": r.get("amount"), "sources": _first(r.get("sources"))} for r in rows[:limit]]}


def _first(sources, n: int = 3) -> str | None:
    """'A; B; C; D; E' -> 'A; B; C and 2 more' (the funding initiatives an organization's awards came from)."""
    parts = [x.strip() for x in str(sources or "").split(";") if x.strip()]
    if not parts:
        return None
    return "; ".join(parts[:n]) + (f" and {len(parts) - n} more" if len(parts) > n else "")


# ── Who represents me ───────────────────────────────────────────────────────

def org(rows) -> dict | None:
    """The first live org row of /get/orgs/bycc|bycd's query -> {id, name, url, meeting}."""
    r = next((x for x in (rows or []) if isinstance(x, dict) and x.get("id")), None)
    if not r:
        return None
    # A community board's directory record carries its meeting schedule in its description
    # ("- Board Meeting: Second Wednesday, 6:00pm"): the one schedule Databook has for a board.
    m = re.search(r"Board Meeting:\s*([^\n\\]+)", str(r.get("description") or ""))
    return {"id": int(r["id"]), "name": _on.shown(r), "url": r.get("url") or None,
            "meeting": m.group(1).strip() if m and m.group(1).strip() else None}


def state_and_federal(d: dict) -> list:
    """Assembly, State Senate and Congress from the districts endpoint; a district NYC Open Data
    did not answer for is listed with no number (the page says it could not be read)."""
    zipcode = d.get("zipcode")
    return [
        {"office": "State Assembly", "district": d.get("assembly"),
         "url": f"https://nyassembly.gov/mem/?ad={int(d['assembly']):03d}" if re.fullmatch(r"\d{1,3}", str(d.get("assembly") or "")) else None},
        {"office": "State Senate", "district": d.get("state_senate"),
         "url": f"https://www.nysenate.gov/district/{int(d['state_senate'])}" if re.fullmatch(r"\d{1,2}", str(d.get("state_senate") or "")) else None},
        {"office": "U.S. House of Representatives", "district": d.get("congressional"),
         "url": f"https://ziplook.house.gov/htbin/findrep_house?ZIP={zipcode}" if re.fullmatch(r"\d{5}", str(zipcode or "")) else None},
    ]


# ── My services ─────────────────────────────────────────────────────────────

_BORO_NAME = {"1": "Manhattan", "2": "Bronx", "3": "Brooklyn", "4": "Queens", "5": "Staten Island"}
_FIRE_UNIT = {"E": "Engine", "L": "Ladder", "Q": "Squad", "R": "Rescue"}


def fire_company_name(fc) -> str | None:
    """PLUTO's fire company code as the FDNY names it: "E224" is Engine 224, "L025" Ladder 25 (design
    review 2026-12-03, M13). A code it does not recognise stays as published."""
    m = re.fullmatch(r"([A-Za-z])0*(\d{1,3})", str(fc or "").strip())
    if not m or m.group(1).upper() not in _FIRE_UNIT:
        return fc
    return f"{_FIRE_UNIT[m.group(1).upper()]} {int(m.group(2))}"


def sanitation_name(cd, san) -> str | None:
    """The DSNY district as residents know it, "Brooklyn 2": PLUTO gives the district within the
    borough ("2") or with its borough digit in front ("107")."""
    v = str(san or "").strip()
    boro = str(cd or "")[:1]
    if re.fullmatch(r"[1-5]\d{2}", v):
        boro, v = v[0], v[1:]
    if boro in _BORO_NAME and re.fullmatch(r"\d{1,2}", v) and int(v) > 0:
        return f"{_BORO_NAME[boro]} {int(v)}"
    return san or None


def services(d: dict, schools: list | None, school_names: dict | None = None) -> dict:
    """The service districts PLUTO records for the lot, and its zoned schools. `school_names`: the
    school register's name for each zoned school's location code (a zone file may carry only the code)."""
    cdp = cd_parts(d.get("cd"))
    san = d.get("sanitation")
    names = school_names or {}
    return {
        "police": {"precinct": d.get("police"), "url": precinct_url(d.get("police"))},
        "fire_company": fire_company_name(d.get("fire_company")),
        "fire_company_code": d.get("fire_company"),
        "sanitation": {"district": (f"{_BORO_CODE[str(d['cd'])[0]]}{int(san):02d}"
                                    if cdp and re.fullmatch(r"\d{1,2}", str(san or "")) else san),
                       "name": sanitation_name(d.get("cd"), san)},
        "health": d.get("health"),
        "zipcode": d.get("zipcode"),
        "schools": [{"name": s.get("name"), "label": names.get(str(s.get("school_code") or "").strip().upper()) or s.get("link_label"),
                     "school_code": s.get("school_code"),
                     "school_slug": s.get("school_slug")} for s in (schools or []) if isinstance(s, dict)],
    }


# ── The map ──────────────────────────────────────────────────────────────────
# The lot's point and its community and council district outlines (NYC Open Data, the City's own
# boundary files: dataset, key column, label). One district each: a few tens of KB.
def outline_label(t: str, lab: str, did) -> str:
    """A Places map outline's name: a real community district with its borough ("Brooklyn Community District 2";
    owner, 2026-12-03, the rule modules/districtgeo.cd_name owns), else the type and its number."""
    c = str(did or "").strip()
    top = {"1": ("Manhattan", 12), "2": ("Bronx", 12), "3": ("Brooklyn", 18), "4": ("Queens", 14), "5": ("Staten Island", 3)}.get(c[:1])
    if t == "cd" and top and re.fullmatch(r"[1-5]\d\d", c) and 1 <= int(c[1:]) <= top[1]:
        return f"{top[0]} Community District {int(c[1:])}"
    return f"{lab} {c}"


OUTLINES = (
    ("cd", "5crt-au7u", "boro_cd", "Community District"),
    ("cc", "872g-cjhh", "coundist", "Council District"),
)


def geometry(rows) -> dict | None:
    """The first row's `the_geom` when it is a (Multi)Polygon with coordinates, else None."""
    r = next((x for x in (rows or []) if isinstance(x, dict)), None)
    g = (r or {}).get("the_geom")
    if isinstance(g, dict) and g.get("type") in ("Polygon", "MultiPolygon") and g.get("coordinates"):
        return {"type": g["type"], "coordinates": g["coordinates"]}
    return None


def point(lat, lng) -> dict | None:
    """A point inside New York City's bounding box, or None (a bad or missing location draws no map)."""
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return None
    return {"lat": lat, "lng": lng} if 40.4 < lat < 41.0 and -74.3 < lng < -73.6 else None
