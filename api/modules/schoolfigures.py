"""School headline figures: which enrolment snapshot is current, which schools count,
and which capital projects the project tiles count and sum.

One owner for the three queries every school tile shares — `/get/schools/sdstats/all`,
`/get/schools/sdstats/{district}`, `/get/schools/schoolStats/{building}` and the
cached home-page tile (`data_scheduler` globstats) — so the four cannot disagree.

⚠⚠ `scaenrollmentcapacity."Data As Of"` IS MM/DD/YYYY TEXT. A text `max()` sorts
by MONTH first, so `12/18/2019` beat `09/09/2026` and every tile read the
December 2019 snapshot as current (measured 2026-10-12: Brooklyn Tech 5,937 vs
5,659 as of 09/09/2026; citywide 1,012,342 vs 863,190). The snapshot is picked
with `contractterm.sql_date`, the CLAUDE.md term-date rule, and every figure is
returned WITH its snapshot date so a page can say which one it shows —
`test_school_figures.py`.

⚠ A DISTRICT's enrolment uses the SCA report's own `"Geo Dist"`, never a join to
the school list: a join of `"Bldg ID"` to a SCHOOL's `location_code` dropped
campus buildings (whose id is no school's code) and every building opened since
the 2019-20 locations file — 16% of students citywide.

⚠ The schools are the school REGISTER's (modules/schoolregister, since 2026-11-30):
every school with a DOE Quality Report in the newest report year, so every row is
a current school. It replaced the 2019-20 School Locations file (253 Closed and 35
never-opened records beside 1,843 Open, and nothing newer). The count carries the
register's school year.
"""
from modules import contractterm

ENROLLMENT_TABLE = "scaenrollmentcapacity"
# modules/schoolregister.TABLE, spelled here so this module loads with contractterm alone (its tests load
# it by path); test_school_register.py pins that the two agree.
REGISTER = "school_register"

_NUMERIC = "\"Org Enroll\" ~ '^[0-9.]+'"


def _snapshot():
    return contractterm.sql_date('"Data As Of"')


def enrollment_sql(scope: str) -> str:
    """One row: `res` (students) and `as_of` (MM/DD/YYYY of the snapshot used).

    scope:
      'city'     — newest citywide snapshot, no parameter.
      'district' — newest citywide snapshot, `$1` = geographic district.
      'building' — that building's OWN newest snapshot, `$1` = SCA building id
                   (a closed building's last figure, dated, beats a blank).
    `res` is NULL when the snapshot holds no rows for the scope; it is never 0.
    """
    d = _snapshot()
    if scope == "city":
        snap_where, where = "", ""
    elif scope == "district":
        snap_where = ""
        where = " AND ltrim(\"Geo Dist\", '0') = ltrim($1, '0')"
    elif scope == "building":
        snap_where = ' WHERE "Bldg ID" = $1'
        where = ' AND "Bldg ID" = $1'
    else:
        raise ValueError(f"unknown scope {scope!r}")
    snap = f"(SELECT max({d}) FROM {ENROLLMENT_TABLE}{snap_where})"
    return (
        f"SELECT sum(cast(\"Org Enroll\" as decimal)) AS res, "
        f"to_char({snap}, 'MM/DD/YYYY') AS as_of "
        f"FROM {ENROLLMENT_TABLE} "
        f"WHERE {_NUMERIC} AND {d} = {snap}{where}"
    )


def enrollment_by_building_sql() -> str:
    """Rows `bldg`, `res`, `as_of`: `enrollment_sql('building')` for many buildings
    in ONE scan, `$1` = text[] of SCA building ids (the MCP school search's list).

    Same rule as the single-building form, row for row: each building's OWN
    newest snapshot is picked over ALL its rows (numeric or not), then only its
    numeric rows at that snapshot are summed — so a building whose newest row
    carries no enrolment reads NULL here exactly as it does on its page tile.
    """
    d = _snapshot()
    ed = contractterm.sql_date('e."Data As Of"')
    return (
        f"WITH snap AS (SELECT \"Bldg ID\" AS bldg, max({d}) AS d "
        f"FROM {ENROLLMENT_TABLE} WHERE \"Bldg ID\" = ANY($1::text[]) GROUP BY \"Bldg ID\") "
        f"SELECT snap.bldg, "
        f"sum(CASE WHEN e.\"Org Enroll\" ~ '^[0-9.]+' THEN cast(e.\"Org Enroll\" as decimal) END) AS res, "
        f"to_char(snap.d, 'MM/DD/YYYY') AS as_of "
        f"FROM snap JOIN {ENROLLMENT_TABLE} e ON e.\"Bldg ID\" = snap.bldg AND {ed} = snap.d "
        f"GROUP BY snap.bldg, snap.d"
    )


def schools_sql(district: bool = False) -> str:
    """One row: `open_no` and `records_no` (both every register row: a register school is a current
    school), `report_year` (the Quality Reports' newest). `$1` = geographic district when `district`."""
    where = " WHERE geo_district = ltrim($1, '0')" if district else ""
    return (f"SELECT count(*) AS open_no, count(*) AS records_no, max(report_year) AS report_year "
            f"FROM {REGISTER}{where}")


def school_year(fiscal_year):
    """'2020' -> '2019-20' (a DOE fiscal year, or a Quality Report's report year, is the school year
    ending in it)."""
    try:
        y = int(str(fiscal_year).strip())
    except (TypeError, ValueError):
        return None
    if not 1990 <= y <= 2100:
        return None
    return f"{y - 1}-{str(y)[-2:]}"


# ---- Capital projects: one set for the count AND the money ------------------
#
# ⚠⚠ THE TILES' COUNT AND MONEY CAME FROM TWO DIFFERENT SETS. "# of Projects" counted
# SCA's Active Projects Under Construction (8586-3zfm: 965 citywide) while "Projects
# Budget" and "Project Costs" summed SCA's Capital Project Schedules and Budgets
# (2xh6-psuq: 7,534 projects of every status). 965 beside $18.4B read as one set; it
# was not (measured 2026-10-23, reviewer feedback). And a SCHOOL's tile counted
# schedule ROWS, which are phases, not projects. Owner's ruling 2026-10-23: the
# schedules file is the one set; projects under construction are a stated subset.
SCHEDULES_TABLE = "scacapitalprojectschedules"   # 2xh6-psuq, one row per project PHASE
ACTIVE_TABLE = "scaactiveprojects"               # 8586-3zfm, one row per project

# A project is its building, description and DSF number. DSF alone undercounts:
# 23 DSF numbers span several buildings (7,482 DSFs against 7,534 projects).
_PROJECT_KEY = ("concat_ws('|', coalesce(\"Project Building Identifier\", ''), "
                "coalesce(\"Project Description\", ''), coalesce(\"DSF Number(s)\", ''))")
# ⚠ A phase's budget is often a funding-programme CODE ('DOER', 'IEH', 'FTK', ...),
# not dollars: 5,392 of the 7,534 projects have no dollar budget on any phase. They
# are counted as projects and left out of the budget, and `prj_budgeted_no` says how
# many the budget covers. Budgets are per PHASE and differ by phase, so summing the
# rows double-counts nothing (no multi-phase project repeats one amount).
_BUDGET = "\"Project Budget Amount\" ~ '^[0-9.]+'"
_SPENT = "\"Total Phase Actual Spending Amount\" ~ '^[0-9.]+'"


def projects_sql(scope: str) -> str:
    """One row: `prj_no`, `prj_budgeted_no`, `prj_budget`, `prj_costs`, `prj_active_no`.

    Every figure but the last is over the SCHEDULES file, so the count and the money
    describe one set. `prj_active_no` is the subset under construction now, from the
    SCA's own list. scope:
      'city'     — no parameter.
      'district' — `$1` = geographic district, by SCA's OWN district columns (the
                   enrolment rule above: never a join to the 2019-20 locations file).
      'building' — `$1` = SCA building id.
    `prj_budget` is NULL when no project in scope has a dollar budget; `prj_costs`
    is 0 when nothing has been spent.
    """
    if scope == "city":
        where_s = where_a = "TRUE"
    elif scope == "district":
        where_s = "ltrim(\"Project Geographic District\", '0') = ltrim($1, '0')"
        where_a = "ltrim(\"Geographical District\", '0') = ltrim($1, '0')"
    elif scope == "building":
        where_s = "\"Project Building Identifier\" = $1"
        where_a = "\"Building ID\" = $1"
    else:
        raise ValueError(f"unknown scope {scope!r}")
    return (
        f"SELECT count(DISTINCT {_PROJECT_KEY}) AS prj_no, "
        f"count(DISTINCT CASE WHEN {_BUDGET} THEN {_PROJECT_KEY} END) AS prj_budgeted_no, "
        f"sum(CASE WHEN {_BUDGET} THEN cast(\"Project Budget Amount\" as decimal) END) AS prj_budget, "
        f"coalesce(sum(CASE WHEN {_SPENT} THEN cast(\"Total Phase Actual Spending Amount\" as decimal) END), 0) AS prj_costs, "
        f"(SELECT count(*) FROM {ACTIVE_TABLE} WHERE {where_a}) AS prj_active_no "
        f"FROM {SCHEDULES_TABLE} WHERE {where_s}"
    )


def project_fields(row):
    """The tile payload's project fields, from `projects_sql`'s row."""
    r = row or {}
    return {k: r.get(k) for k in
            ("prj_no", "prj_budgeted_no", "prj_budget", "prj_costs", "prj_active_no")}


def figures(schools_row, students_row, prj_costs):
    """The tile payload's school/student fields, from the two rows above.

    ⚠ `pcosts_per_student` is None when enrolment is absent. It used to divide
    by a default of 1, so a missing enrolment made cost-per-student equal the
    whole capital spend.
    """
    s = schools_row or {}
    e = students_row or {}
    students = e.get("res")
    out = {
        "students_no": students,
        "students_as_of": e.get("as_of"),
        "pcosts_per_student": (prj_costs / students) if students else None,
    }
    if schools_row is not None:
        records = s.get("records_no")
        open_no = s.get("open_no")
        out.update({
            "schools_no": open_no,
            "schools_records_no": records,
            "schools_not_open_no": (records - open_no) if records is not None and open_no is not None else None,
            "schools_year": school_year(s.get("report_year") or s.get("fiscal_year")),
        })
    return out


# ---- The Schools map (/maps/schools; owner, 2026-11-19) ----------------------
#
# One point per BUILDING in SCA's newest enrolment report, placed by
# `sca_building_location` (scamap: the City's current files first), with every
# school in it. A building's students are its schools' `"Org Enroll"` summed, the
# same grain as `enrollment_sql`, so the map's total equals the home-page tile.
# Its utilisation is SCA's OWN `"Target Bldg Util"` (enrolment over target
# capacity), published per building, never recomputed here.
#
# A row whose organisation has no enrolment AND is no school in the locations
# file is a service sharing the building (a community-based organisation, a
# school-based health centre, food services): it is not a school, so the map
# lists none of them.

LOCATION_TABLE = "sca_building_location"

# Utilisation bands, in SCA's own percent. 100 is the line SCA itself draws
# ("over capacity"); the 125 band separates the worst crowding from the rest.
UTIL_BANDS = {
    "under80": ("Under 80%", 0, 80),
    "80to99": ("80 to 99%", 80, 100),
    "100to124": ("100 to 124%", 100, 125),
    "125up": ("125% or more", 125, None),
    "none": ("Not reported", None, None),
}


def util_band(util) -> str:
    """The band key for SCA's utilisation percent ('58', 58, '' or None)."""
    try:
        u = float(str(util).strip())
    except (TypeError, ValueError):
        return "none"
    for key, (_label, lo, hi) in UTIL_BANDS.items():
        if lo is not None and u >= lo and (hi is None or u < hi):
            return key
    return "none"


def map_rows_sql() -> str:
    """Every row of SCA's newest citywide snapshot, one per (building, organisation),
    with the building's point and the organisation's entry in the school register.

    Columns: bldg, bldg_name, district, b_enroll, b_cap, b_util, org, org_name, o_enroll,
    o_cap, o_util, as_of, lng, lat, address, category, managed, grades, location_name.
    `category` is the register's level (schoolregister.LEVELS: Elementary, Middle, K-8, ...);
    `grades` is always NULL: no current source publishes a school's grades.
    """
    d = _snapshot()
    ed = contractterm.sql_date('e."Data As Of"')
    snap = f"(SELECT max({d}) FROM {ENROLLMENT_TABLE})"
    return (
        f"SELECT e.\"Bldg ID\" AS bldg, e.\"Bldg Name\" AS bldg_name, e.\"Geo Dist\" AS district, "
        f"e.\"Bldg Enroll\" AS b_enroll, e.\"Target Bldg Cap\" AS b_cap, e.\"Target Bldg Util\" AS b_util, "
        f"e.\"Org ID\" AS org, e.\"Organization Name\" AS org_name, "
        f"CASE WHEN e.{_NUMERIC} THEN cast(e.\"Org Enroll\" as decimal) END AS o_enroll, "
        f"e.\"Org Target Cap\" AS o_cap, e.\"Org Target Util\" AS o_util, "
        f"to_char({snap}, 'MM/DD/YYYY') AS as_of, "
        f"l.lng, l.lat, l.address, r.level AS category, "
        f"CASE WHEN r.charter THEN 'Charter' WHEN r.dbn IS NOT NULL THEN 'DOE' END AS managed, "
        f"NULL::text AS grades, r.name AS location_name "
        f"FROM {ENROLLMENT_TABLE} e "
        f"LEFT JOIN {LOCATION_TABLE} l ON l.bldg = e.\"Bldg ID\" "
        f"LEFT JOIN {REGISTER} r ON r.location_code = upper(trim(e.\"Org ID\")) "
        f"WHERE {ed} = {snap} "
        f"ORDER BY e.\"Bldg ID\", e.\"Org ID\""
    )


def charter_sql() -> str:
    """The register's charter schools with a point: SCA's report covers DOE buildings, so a charter
    school in its own building is on the map only through this list. Columns: code, name, category,
    grades (NULL), address, district, lng, lat, report_year."""
    return (
        f"SELECT location_code AS code, name, level AS category, NULL::text AS grades, "
        f"address, geo_district AS district, lng, lat, report_year "
        f"FROM {REGISTER} WHERE charter AND lng IS NOT NULL ORDER BY name"
    )
