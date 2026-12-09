"""The Capital Planning map's School Construction Authority layer (owner, 2026-11-18).

/maps/capital-planning recreates the City's Capital Planning Explorer (capitalplanning.nyc.gov, being
decommissioned; its SCA layer froze on the FY2015-19 plan) on the SCA's CURRENT Open Data files:

  * every project from SCA's Capital Project Schedules and Budgets (2xh6-psuq, `scacapitalprojectschedules`),
    counted on schoolfigures' grain (a project is its building, description and DSF numbers), so a
    building's count and money here equal its school page's;
  * placed at its BUILDING. The schedules carry only SCA's building code (K001), no coordinates, so
    `sca_building_location` (build_sca_building_locations.py, monthly) gives each code a point from three
    of the City's own files, in this order: Active Projects Under Construction (8586-3zfm, current),
    Application for State Aid (8gpu-s594, current), and DOE School Locations 2019-20 (wg9x-4ke6, the last
    edition with building codes: a BUILDING's address has not moved, though its schools have; the schools
    themselves come from the school register, modules/schoolregister). Measured 2026-11-18: 1,331 of 1,456 buildings placed (91%); the rest
    are stated, never dropped silently.

A project's STATUS is its phases' (one row per phase): complete when every phase is, planned when no
phase has started (SCA's "PNS"), in progress otherwise. Its KIND follows the City explorer's two
colours: new seats (SCA's capacity, 3-K and pre-K programmes) or repairs and upgrades (everything else).
"""
from __future__ import annotations

import re

TABLE = "sca_building_location"

try:   # the real module in the api; tests load this file by path, where schoolfigures is a sibling
    from modules import schoolfigures as _sf
except ImportError:  # pragma: no cover
    import schoolfigures as _sf  # type: ignore

SCHEDULES = _sf.SCHEDULES_TABLE
ACTIVE = _sf.ACTIVE_TABLE
PROJECT_KEY = _sf._PROJECT_KEY
BUDGET_IS_DOLLARS = _sf._BUDGET
SPENT_IS_DOLLARS = _sf._SPENT

# Where a building code gets its point, best first: (key, Socrata id, code field, address field).
SOURCES = [
    ("active", "8586-3zfm", "buildingid", "building_address"),
    ("state_aid", "8gpu-s594", "building_id", "school_address"),
    ("locations_2019", "wg9x-4ke6", "primary_building_code", "primary_address_line_1"),
]
SOURCE_LABELS = {
    "active": "SCA Active Projects Under Construction",
    "state_aid": "SCA Application for State Aid",
    "locations_2019": "DOE School Locations 2019-20",
}

# The City explorer's blue: projects that add seats. SCA's own programme names in the schedules file.
CAPACITY_TYPES = ("SCA Capacity", "3K", "PRE-K", "DOE Managed PRE-K")
KINDS = {"capacity": "New seats", "repair": "Repairs and upgrades"}
STATUSES = {"planned": "Planned", "in_progress": "In progress", "complete": "Complete"}

_CODE = re.compile(r"^[KMQRX][0-9A-Z]{3}$")
NYC = (-74.3, 40.45, -73.65, 41.0)


def building_code(v) -> str | None:
    """SCA's building code, as the schedules write it (K001, X400, M8AA), or None."""
    s = str(v or "").strip().upper()
    return s if _CODE.match(s) else None


def point(lng, lat) -> tuple | None:
    """A point inside the city, to 6 decimals, or None (a 0,0 or a point in the sea is a bad row)."""
    try:
        x, y = float(lng), float(lat)
    except (TypeError, ValueError):
        return None
    if not (NYC[0] < x < NYC[2] and NYC[1] < y < NYC[3]):
        return None
    return round(x, 6), round(y, 6)


def merge(rows_by_source: dict) -> dict:
    """{code: {lng, lat, address, source}} from each source's rows, the first source in SOURCES that
    places a code winning. A source's rows are dicts with its own field names."""
    out = {}
    for key, _sid, code_f, addr_f in SOURCES:
        for r in rows_by_source.get(key, []):
            code = building_code(r.get(code_f))
            pt = point(r.get("longitude"), r.get("latitude"))
            if not code or not pt or code in out:
                continue
            out[code] = {"lng": pt[0], "lat": pt[1], "address": (r.get(addr_f) or "").strip() or None,
                         "source": key}
    return out


_STATUS = ("CASE WHEN bool_and(\"Project Status Name\" = 'Complete') THEN 'complete' "
           "WHEN bool_and(\"Project Status Name\" = 'PNS') THEN 'planned' ELSE 'in_progress' END")
_KIND = ("CASE WHEN bool_or(\"Project Type\" IN ({})) THEN 'capacity' ELSE 'repair' END"
         .format(", ".join("'%s'" % t for t in CAPACITY_TYPES)))


def projects_cte(where: str = "TRUE") -> str:
    """`p`: one row per PROJECT (schoolfigures' grain) with its building, status, kind and money."""
    return (
        "p AS (SELECT \"Project Building Identifier\" AS bldg, "
        f"{PROJECT_KEY} AS k, "
        "max(\"Project School Name\") AS school, max(\"Project Geographic District\") AS district, "
        "max(\"Project Description\") AS description, max(\"Project Type\") AS ptype, "
        "max(\"DSF Number(s)\") AS dsf, "
        f"{_STATUS} AS status, {_KIND} AS kind, "
        f"sum(CASE WHEN {BUDGET_IS_DOLLARS} THEN cast(\"Project Budget Amount\" AS decimal) END) AS budget, "
        f"sum(CASE WHEN {SPENT_IS_DOLLARS} THEN cast(\"Total Phase Actual Spending Amount\" AS decimal) END) AS spent, "
        "string_agg(DISTINCT \"Project Phase Name\", ', ') AS phases, "
        f"max({_date('Project Phase Planned End Date')}) FILTER (WHERE \"Project Status Name\" <> 'Complete') AS planned_end, "
        f"max({_date('Project Phase Actual End Date')}) FILTER (WHERE \"Project Status Name\" = 'Complete') AS ended "
        f"FROM {SCHEDULES} WHERE {where} GROUP BY 1, 2)"
    )


def _date(col: str) -> str:
    """A schedules date as a date. ⚠ The columns are M/D/YYYY TEXT with programme codes mixed in
    ('TPL'): a text max() sorts 'TPL' after every date and 9/1 after 12/1, so only real dates count."""
    c = '"%s"' % col
    return f"CASE WHEN {c} ~ '^[0-9]{{1,2}}/[0-9]{{1,2}}/[0-9]{{4}}$' THEN to_date({c}, 'MM/DD/YYYY') END"


def buildings_sql() -> str:
    """One row per building with projects: its counts by status and kind, money, point (NULL when
    unplaced) and how many projects SCA lists there under construction now (its own, shorter list)."""
    return (
        f"WITH {projects_cte()} "
        "SELECT p.bldg, max(p.school) AS school, max(p.district) AS district, count(*) AS projects, "
        "count(*) FILTER (WHERE status = 'planned') AS planned, "
        "count(*) FILTER (WHERE status = 'in_progress') AS in_progress, "
        "count(*) FILTER (WHERE status = 'complete') AS complete, "
        "count(*) FILTER (WHERE kind = 'capacity') AS capacity, "
        "sum(budget) AS budget, sum(spent) AS spent, "
        "max(l.lng) AS lng, max(l.lat) AS lat, max(l.address) AS address, max(l.source) AS loc_source, "
        f"(SELECT count(*) FROM {ACTIVE} a WHERE a.\"Building ID\" = p.bldg) AS active_no "
        f"FROM p LEFT JOIN {TABLE} l ON l.bldg = p.bldg "
        "WHERE p.bldg IS NOT NULL AND p.bldg <> '' GROUP BY p.bldg ORDER BY p.bldg"
    )


def building_projects_sql() -> str:
    """One building's projects (`$1` = its code), newest work first: in progress, then planned, then done."""
    return (
        f"WITH {projects_cte(chr(34) + 'Project Building Identifier' + chr(34) + ' = $1')} "
        "SELECT description, ptype, dsf, status, kind, budget, spent, phases, planned_end, ended, school, district "
        "FROM p ORDER BY CASE status WHEN 'in_progress' THEN 0 WHEN 'planned' THEN 1 ELSE 2 END, "
        "budget DESC NULLS LAST, description"
    )


def active_sql() -> str:
    """SCA's projects under construction now, at their building (this list has its own coordinates)."""
    return (f"SELECT \"Building ID\" AS bldg, \"School Name\" AS school, \"Project Description\" AS description, "
            f"\"Construction Award\" AS award, \"Longitude\" AS lng, \"Latitude\" AS lat FROM {ACTIVE}")


def schools_sql() -> str:
    """The schools in one building (`$1` = SCA building code), for their pages' links. A campus houses
    several (M480: five). From the school register (modules/schoolregister): a school whose rooms DOE's
    Building Space Usage puts in that building, its main building or another of its own."""
    return ("SELECT location_code AS code, name FROM school_register "
            "WHERE bldg = $1 OR $1 = ANY(string_to_array(bldgs, ',')) ORDER BY name, location_code")
