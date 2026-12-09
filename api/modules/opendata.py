"""District open-data tabs: which NYC Open Data rows belong to one district.

⚠ THIS IS DATABOOK'S FIRST SECTION THAT READS A SOURCE API AT REQUEST TIME
instead of ingesting through the pipeline. The per-dataset decision (live vs
ingest vs NYCDB) is recorded in docs/MAP-CONVERGENCE-PLAN.md, "Per-dataset
sourcing"; only the LIVE rows live here.

⚠⚠ EVERY MAPPING BELOW WAS MEASURED, NOT COPIED. The map's own mappings
(`map_databook` src/lib/openDatasets.ts) were wrong in three ways, all silent:
  * a community board stored as a bare number ("2", with the borough in its
    own column) was filtered on the number alone, so Brooklyn CD 2 showed CB 2
    from all five boroughs (rodents: ~19% of the rows shown were Brooklyn's);
  * council districts are zero-padded in some datasets ("03") and not in
    others ("3") — DOB Job Filings holds BOTH — and one spelling was sent;
  * several datasets carry 2010-vintage NTA names or codes, which do not
    describe Databook's 2020 NTAs (see CLAUDE.md memory "NTA 2010 vs 2020").
Measured 2026-09-28 with a GROUP BY on each column; `tests/test_opendata.py`
pins the shapes and `scripts/district-data-probe.py` re-measures them live.

Dependency-free on purpose (no aiohttp, no config) so the tests can load it by
path; the HTTP side is `routers/districtdata.py`.
"""
from __future__ import annotations

import re

SOCRATA_BASE = "https://data.cityofnewyork.us/resource"

# Rows returned per tab. A district can hold hundreds of thousands of 311 calls;
# the tab shows the newest N and says so, and the count comes back separately.
ROW_LIMIT = 1000

BOROUGHS = {
    "1": "MANHATTAN",
    "2": "BRONX",
    "3": "BROOKLYN",
    "4": "QUEENS",
    "5": "STATEN ISLAND",
}
# NYPD's arrest data writes the borough as one letter (measured 2026-11-13: B=Bronx, K=Brooklyn).
_NYPD_BORO = {"1": "M", "2": "B", "3": "K", "4": "Q", "5": "S"}
# County names some publishers use instead of the borough name.
_COUNTY_ALIAS = {"BROOKLYN": "KINGS", "MANHATTAN": "NEW YORK", "STATEN ISLAND": "RICHMOND"}

# ⚠ THE ONLY INPUTS THAT REACH SoQL are ids matching these, and NTA names looked
# up from the seed — never a caller's free text. SoQL has no bind parameters.
_ID_PATTERNS = {
    "cd": re.compile(r"^[1-5][0-9]{2}$"),
    "cc": re.compile(r"^[0-9]{1,2}$"),
    "nta": re.compile(r"^(MN|BX|BK|QN|SI)[0-9]{4}$"),
    "sd": re.compile(r"^[0-9]{1,2}$"),
    # the district pages added 2026-11-12 (api/seed/district_types.json ids)
    "bb": re.compile(r"^[1-5]$"),
    "zipcode": re.compile(r"^1[01][0-9]{3}$"),
    "pp": re.compile(r"^[0-9]{1,3}$"),
    "nycongress": re.compile(r"^[0-9]{1,2}$"),
    # the empty types' tabs (owner, 2026-11-13)
    "fb": re.compile(r"^[0-9]{1,2}$"),
    "dsny": re.compile(r"^[1-5][0-9]{2}$"),
    "sa": re.compile(r"^[0-9]{1,2}$"),
    "ss": re.compile(r"^[0-9]{1,2}$"),
}

# HPD's `nta` column truncates names at 50 characters
# ("Breezy Point-Belle Harbor-Rockaway Park-Broad Chan").
_NTA_TRUNCATE = 50


def valid_id(dist_type: str, dist_id: str) -> bool:
    pat = _ID_PATTERNS.get(dist_type)
    return bool(pat and pat.match(dist_id or ""))


def _lit(value: str) -> str:
    """A SoQL string literal. Values are already constrained to the id patterns
    or to seeded NTA names; quotes are doubled anyway so a seed can never break
    out of the literal."""
    return "'" + str(value).replace("'", "''") + "'"


def _in(col: str, values) -> str:
    vals = list(dict.fromkeys(values))  # de-duplicated, order kept
    if len(vals) == 1:
        return f"{col} = {_lit(vals[0])}"
    return f"{col} IN ({', '.join(_lit(v) for v in vals)})"


def _number_forms(n: str):
    """'3' -> ['3', '03']; '03' -> ['3', '03']. Council, school and board numbers
    appear both ways, sometimes inside one dataset."""
    i = int(n)
    return [str(i), f"{i:02d}"]


# ── filter builders, one per stored shape ────────────────────────────────────
# Each is a small object: `.columns` names what it filters on (the copy tables
# must carry them), and `.clauses(dist_id, ctx)` returns the predicate as DATA —
# a conjunction of (column, [values]) — so one filter renders both as SoQL for
# the live tabs and as parameterised SQL for the copies (`where_sql`), and no
# SQL is ever built by pasting a value in. ctx carries the resolved NTA name.

class _Filter:
    columns: tuple = ()

    def clauses(self, i, ctx):  # -> [(column, [values]), ...], ANDed
        raise NotImplementedError

    def __call__(self, i, ctx):
        """The SoQL rendering (kept callable: `where_clause` and the tests use it)."""
        return " AND ".join(_in(col, vals) for col, vals in self.clauses(i, ctx))


class cd_three_digit(_Filter):
    """Community district stored as the full 3-digit code: '302'."""
    def __init__(self, col):
        self.col, self.columns = col, (col,)

    def clauses(self, i, ctx):
        return [(self.col, [i])]


class cd_boro_prefixed(_Filter):
    """311's form: '02 BROOKLYN'."""
    def __init__(self, col):
        self.col, self.columns = col, (col,)

    def clauses(self, i, ctx):
        return [(self.col, [f"{int(i[1:]):02d} {BOROUGHS[i[0]]}"])]


class cd_board_and_borough(_Filter):
    """A bare board number with the borough in its own column. ⚠ Both halves are
    required — the board number alone is the five-borough bug.

    ⚠⚠ EXACT LITERALS, NEVER `upper(col)`. A function over the column costs
    Socrata its index: measured 2026-09-28, bedbugs Brooklyn CD 2 took 7.9s with
    `upper(borough)` and 0.6s without; rodents took over 120s (timed out) and
    0.8s on its `boro_code` column. So each dataset names the column that holds
    the borough as a code where it has one, and otherwise the upper-case name
    plus the county name some rows carry (evictions: 'KINGS' ×74)."""
    def __init__(self, board_col, boro_col, boro_kind="name"):
        self.board_col, self.boro_col, self.boro_kind = board_col, boro_col, boro_kind
        self.columns = (boro_col, board_col)

    def clauses(self, i, ctx):
        if self.boro_kind == "code":
            boro = [i[0]]
        elif self.boro_kind == "title":                  # 'Brooklyn' (the Fire Marshal's fire causes)
            boro = [BOROUGHS[i[0]].title()]
        else:
            name = BOROUGHS[i[0]]
            boro = [name] + ([_COUNTY_ALIAS[name]] if name in _COUNTY_ALIAS else [])
        return [(self.boro_col, boro), (self.board_col, _number_forms(i[1:]))]


class number(_Filter):
    """A citywide-unique district number, padded or not: council, school."""
    def __init__(self, col):
        self.col, self.columns = col, (col,)

    def clauses(self, i, ctx):
        return [(self.col, _number_forms(i))]


class nta_name(_Filter):
    """A 2020 NTA NAME (only datasets measured at >=99.9% 2020 names use this)."""
    def __init__(self, col):
        self.col, self.columns = col, (col,)

    def clauses(self, i, ctx):
        name = ctx["nta_name"]
        return [(self.col, [name, name[:_NTA_TRUNCATE]])]


class borough(_Filter):
    """A borough, by the code the page keys on ('3'), in the form the dataset stores (measured 2026-11-12):
    'code' '3'; 'title' 'Brooklyn'; 'upper' 'BROOKLYN' plus the county name some rows carry; 'fdny'
    upper, but Staten Island as FDNY writes it ('RICHMOND / STATEN ISLAND'); 'letter' NYPD's 'K'."""
    def __init__(self, col, form):
        self.col, self.form, self.columns = col, form, (col,)

    def clauses(self, i, ctx):
        name = BOROUGHS[i]
        if self.form == "code":
            vals = [i]
        elif self.form == "title":
            vals = [name.title()]
        elif self.form == "fdny":
            vals = ["RICHMOND / STATEN ISLAND"] if i == "5" else [name]
        elif self.form == "letter":
            vals = [_NYPD_BORO[i]]
        else:
            vals = [name] + ([_COUNTY_ALIAS[name]] if name in _COUNTY_ALIAS else [])
        return [(self.col, vals)]


class exact(_Filter):
    """The id exactly as stored: a 5-digit ZIP code."""
    def __init__(self, col):
        self.col, self.columns = col, (col,)

    def clauses(self, i, ctx):
        return [(self.col, [i])]


class decimal(_Filter):
    """A district number stored as a decimal string: Parks' forestry datasets write '24.0', a community
    board '503.0' and a ZIP code '11234.0' (measured 2026-11-13)."""
    def __init__(self, col):
        self.col, self.columns = col, (col,)

    def clauses(self, i, ctx):
        return [(self.col, [f"{int(i)}.0"])]


class precinct(_Filter):
    """A police precinct number, unpadded, after an optional prefix (311 stores 'Precinct 75')."""
    def __init__(self, col, prefix=""):
        self.col, self.prefix, self.columns = col, prefix, (col,)

    def clauses(self, i, ctx):
        return [(self.col, [f"{self.prefix}{int(i)}"])]


# ── the registry ─────────────────────────────────────────────────────────────
# key: the section slug on the district page.
# `select`: the columns the tab shows, in order (also the SoQL $select).
# `order`: newest first.
# `where`: {district type: predicate builder}. A type absent here has no tab.
# `why`: the measurement behind each mapping that is not obvious.
DATASETS = {
    "311-requests": {
        # NOT copied (owner, 2026-12-03): 23,354,243 rows would be ~1.2 GB and ~3h more every Saturday. The follow
        # counts ask Socrata to count one week instead (modules/districtweek: a district in 1-8s, a radius in ~1s,
        # measured that day), with this tab's own filter, or `within_circle(location, …)` for `near`.
        "near_point": "location",
        "id": "erm2-nwe9",
        "name": "311 Service Requests",
        "select": ["created_date", "complaint_type", "descriptor", "agency",
                   "status", "incident_address", "closed_date"],
        "order": "created_date",
        "where": {
            "cd": cd_boro_prefixed("community_board"),
            "cc": number("council_district"),         # stored '03'
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("borough", "upper"),
            "zipcode": exact("incident_zip"),
            "pp": precinct("police_precinct", "Precinct "),
        },
    },
    "restaurant-inspections": {
        # ONE ROW PER VIOLATION: a follow count counts INSPECTIONS, one restaurant on one day (week of 2026-11-23:
        # 1,303 rows, 379 inspections). `count_unit` is the SoQL count, `unit` the columns a place's fetch groups by.
        "count_unit": "count(distinct camis || inspection_date)",
        "unit": ("camis", "inspection_date"),
        "points": ("latitude", "longitude"),       # 99% of the newest 2,000 rows (2026-12-04)
        "id": "43nn-pn8j",
        "name": "Restaurant Inspection Results",
        "select": ["inspection_date", "dba", "cuisine_description", "grade",
                   "violation_description", "building", "street", "camis"],
        "order": "inspection_date",
        "where": {
            "cd": cd_three_digit("community_board"),
            "cc": number("council_district"),         # stored '03'
            # no nta: the column holds 2010 NTA CODES ('MN17')
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("boro", "title"),
            "zipcode": exact("zipcode"),
        },
    },
    "dob-permits": {
        "store": "copy",
        "points": ("latitude", "longitude"),       # 98%+ of rows (sampled 2026-12-03): `near` counts
        "id": "rbx6-tga4",
        "name": "DOB NOW: Build – Approved Permits",
        "select": ["issued_date", "work_type", "job_description", "house_no",
                   "street_name", "owner_business_name", "estimated_job_costs",
                   "permit_status"],
        "order": "issued_date",
        "where": {
            "cd": cd_three_digit("community_board"),
            "cc": number("council_district"),         # stored '3'
            "nta": nta_name("nta"),                    # 100% 2020 names
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("borough", "title"),
            "zipcode": exact("zip_code"),
        },
    },
    "dob-job-filings": {
        "store": "copy",
        "id": "ic3t-wcy2",
        "name": "DOB Job Application Filings",
        "select": ["latest_action_date", "job_type", "job_status_descrp",
                   "house__", "street_name", "building_type", "job__"],
        "order": "latest_action_date",
        # ⚠ TEXT 'MM/DD/YYYY' at the source (2,716,085 of 2,716,222 rows; 137 are
        # ISO) — the only order column of the nine that is not a calendar_date.
        # Sorted as text it orders by MONTH, so the copy stores it as ISO.
        "order_format": "mdy",
        "where": {
            "cd": cd_three_digit("community___board"),
            "cc": number("gis_council_district"),     # holds BOTH '04' and '4'
            # no nta: gis_nta_name is 78% 2020 names, the rest 2010
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("borough", "upper")    ,  # no zipcode: `zip` is empty on 3.09M of its rows
        },
    },
    "hpd-violations": {
        "store": "copy",
        "points": ("latitude", "longitude"),       # 98%+ of rows (sampled 2026-12-03): `near` counts
        "id": "wvxf-dwi5",
        "name": "Housing Maintenance Code Violations",
        "select": ["inspectiondate", "class", "novdescription", "housenumber",
                   "streetname", "apartment", "currentstatus", "violationid"],
        "order": "inspectiondate",
        "where": {
            "cd": cd_board_and_borough("communityboard", "boroid", boro_kind="code"),
            "cc": number("councildistrict"),
            "nta": nta_name("nta"),                    # 99.9% 2020; truncated at 50
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("boroid", "code"),
            "zipcode": exact("zip"),
        },
    },
    "rodent-inspections": {
        "store": "copy",
        "points": ("latitude", "longitude"),       # 96% of the newest 2,000 rows (from the box, 2026-12-04): `near` counts
        "id": "p937-wjvj",
        "name": "Rodent Inspections",
        "select": ["inspection_date", "inspection_type", "result",
                   "house_number", "street_name", "job_id"],
        "order": "inspection_date",
        "where": {
            # boro_code '1'-'5' maps 1:1 to borough (measured); the `borough`
            # column is Title Case and slow to filter
            "cd": cd_board_and_borough("community_board", "boro_code", boro_kind="code"),
            "cc": number("council_district"),
            "nta": nta_name("nta"),                    # 100% 2020 names
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("boro_code", "code"),
            "zipcode": exact("zip_code"),
        },
    },
    "evictions": {
        # Follow counts read it live (~230 a week citywide): a district by the tab's filter, a place from the week's
        # points fetched once (89-91% have one; a week under fl.NEAR_POINT_SHARE is left out of near lines).
        "points": ("latitude", "longitude"),
        "id": "6z8x-wfk4",
        "name": "Evictions",
        "select": ["executed_date", "eviction_address", "eviction_apt_num",
                   "residential_commercial_ind", "marshal_last_name",
                   "docket_number"],
        "order": "executed_date",
        "where": {
            # borough holds 'BROOKLYN' and, twice, 'KINGS'
            "cd": cd_board_and_borough("community_board", "borough"),
            "cc": number("council_district"),
            # no nta: 39% 2020 names
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("borough", "upper"),
            "zipcode": exact("eviction_zip"),
        },
    },
    "bedbug-reports": {
        "id": "wz6d-d3jb",
        "name": "Bedbug Reporting",
        "select": ["filing_date", "house_number", "street_name",
                   "of_dwelling_units", "infested_dwelling_unit_count",
                   "eradicated_unit_count", "building_id"],
        "order": "filing_date",
        "where": {
            "cd": cd_board_and_borough("community_board", "borough"),
            "cc": number("city_council_district"),
            "nta": nta_name("nta"),                    # 100% 2020 names
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("borough", "upper"),
            "zipcode": exact("postcode"),
        },
    },
    "fire-dispatch": {
        "id": "8m42-w767",
        "name": "Fire Incident Dispatch Data",
        "select": ["incident_datetime", "incident_classification_group",
                   "incident_classification", "alarm_box_location",
                   "highest_alarm_level", "incident_response_seconds_qy",
                   "starfire_incident_id"],
        "order": "incident_datetime",
        "where": {
            "cd": cd_three_digit("communitydistrict"),
            "cc": number("citycouncildistrict"),
            "sd": number("communityschooldistrict"),
            # boroughs, ZIP codes, precincts, congressional districts (measured 2026-11-12)
            "bb": borough("alarm_box_borough", "fdny"),
            "zipcode": exact("zipcode"),
            "pp": precinct("policeprecinct"),
            "nycongress": number("congressionaldistrict"),
        },
    },
    # ── police precincts, fire battalions, sanitation, Assembly, Senate (owner, 2026-11-13) ──
    # Measured 2026-11-13 with a GROUP BY on each column: every precinct column stores the bare
    # number ('75'); complaints and arrests are NYPD's YEAR-TO-DATE sets (the historic ones are
    # republished once a year), shootings run 2006 to now. Offence fields only, never the people's.
    "nypd-complaints": {
        "stale_days": 100,                              # NYPD publishes it quarterly (the source's own Update Frequency)
        # worst row query 28.3s (Brooklyn, 2026-11-13). ⚠ A year-to-date set: in January NYPD empties it, and
        # last year's rows leave the copy at the Saturday rebuild (a delete is never an update).
        "store": "copy",
        "lead": ("pp",),
        "id": "5uac-w243",
        "name": "NYPD Complaints (year to date)",
        "select": ["rpt_dt", "ofns_desc", "pd_desc", "law_cat_cd", "crm_atpt_cptd_cd",
                   "prem_typ_desc", "cmplnt_num"],
        "order": "rpt_dt",                           # the report date: cmplnt_fr_dt can be years back
        "where": {
            "pp": precinct("addr_pct_cd"),
            "bb": borough("boro_nm", "upper"),
        },
    },
    "nypd-arrests": {
        "lead": ("pp",),
        "id": "uip8-fykc",
        "name": "NYPD Arrests (year to date)",
        "select": ["arrest_date", "ofns_desc", "pd_desc", "law_cat_cd", "arrest_key"],
        "order": "arrest_date",
        "where": {
            "pp": precinct("arrest_precinct"),
            "bb": borough("arrest_boro", "letter"),
        },
    },
    "shootings": {
        "lead": ("pp",),
        "id": "5ucz-vwe8",
        "name": "Shootings",
        "select": ["occur_date", "occur_time", "loc_of_occur_desc", "loc_classfctn_desc",
                   "location_desc", "incident_key"],
        "order": "occur_date",
        "where": {
            "pp": precinct("precinct"),
            "bb": borough("boro", "upper"),              # plus 192 rows 'PBXN'/'PBXS', a patrol borough
        },
    },
    "hate-crimes": {
        "stale_days": 100,                              # quarterly (the source's own Update Frequency)
        "store": "copy",                                 # worst row query 12.0s (2026-11-13), on 4,575 rows
        "lead": ("pp",),
        "id": "bqiq-cu78",
        "name": "NYPD Hate Crimes",
        "select": ["record_create_date", "offense_description", "bias_motive_description",
                   "offense_category", "law_code_category_description", "full_complaint_id"],
        "order": "record_create_date",
        "where": {
            "pp": precinct("complaint_precinct_code"),
            "bb": borough("county", "upper"),            # county names only: 'KINGS', 'NEW YORK'
        },
    },
    "fire-causes": {
        "stale_days": 400,                              # the Fire Marshal publishes it annually (the source's own Update Frequency)
        "store": "copy",                                 # worst row query 11.5s (Staten Island CD 1, 2026-11-13)
        "id": "ii3r-svjz",
        "name": "Fire Marshal: Fire Causes",
        "select": ["incident_datetime", "incident_classification", "cause_fire_description",
                   "fire_code_category", "case_number"],
        "order": "incident_datetime",
        "where": {
            # community_district holds '1' AND '01' beside a Title Case borough (measured 2026-11-13)
            "cd": cd_board_and_borough("community_district", "borough", boro_kind="title"),
            "fb": number("battalion"),                    # '50'; 9,895 of 67,260 rows carry none
            "pp": precinct("precinct"),
            "bb": borough("borough", "title"),
        },
    },
    "dsny-tonnage": {
        "stale_days": 45,                              # monthly (the source's own Update Frequency)
        "store": "copy",                                 # worst row query 11.5s (2026-11-13), on 25,355 rows
        "id": "ebb7-mvp5",
        "name": "DSNY Monthly Tonnage",
        "select": ["month", "refusetonscollected", "papertonscollected", "mgptonscollected",
                   "resorganicstons", "leavesorganictons"],
        "order": "month",                                # 'YYYY / MM': text order is date order
        "where": {
            # a sanitation district is its borough's code plus the district ('311'); the district
            # number is stored '02' beside `borough_id` '3'
            "dsny": cd_board_and_borough("communitydistrict", "borough_id", boro_kind="code"),
            # the same 59 codes as the community districts (DSNY collects by community district)
            "cd": cd_board_and_borough("communitydistrict", "borough_id", boro_kind="code"),
        },
    },
    "tree-requests": {
        "stale_days": 21,                              # Parks publishes it every 2 weeks (the source's own Update Frequency)
        "store": "copy",                                 # worst row query 19.3s (2026-11-13): 1.16M rows
        "id": "mu46-p9is",
        "name": "Street Tree Service Requests",
        "select": ["createddate", "complainttype", "descriptor1", "srstatus", "srresolution",
                   "buildingnumber", "streetname", "complaintnumber"],
        "order": "createddate",
        "where": {
            # stored '24.0' (Parks writes the district numbers as decimals); no nta: 2010 codes ('SI08 /')
            "cd": decimal("communityboard"),              # '503.0': the 3-digit code
            "cc": decimal("citycouncil"),
            "zipcode": decimal("zipcode"),
            "sa": decimal("stateassembly"),
            "ss": decimal("statesenate"),
            "nycongress": decimal("congressional"),
        },
    },
}


def dataset_keys_for(dist_type: str):
    """The type's tabs in the order the page lists them (the first opens): a dataset naming the type in
    `lead` comes first, so a police precinct opens on NYPD's own data, not 311 (owner, 2026-11-13)."""
    keys = [k for k, d in DATASETS.items() if dist_type in d["where"]]
    return sorted(keys, key=lambda k: dist_type not in DATASETS[k].get("lead", ()))


def where_clause(key: str, dist_type: str, dist_id: str, nta_name_value: str | None = None) -> str | None:
    """The SoQL predicate for one dataset and one district, or None when that
    dataset has no mapping for the type or the id is not a valid id for it."""
    d = DATASETS.get(key)
    if not d or dist_type not in d["where"] or not valid_id(dist_type, dist_id):
        return None
    if dist_type == "nta" and not nta_name_value:
        return None
    return d["where"][dist_type](dist_id, {"nta_name": nta_name_value})


def rows_params(key: str, where: str, limit: int = ROW_LIMIT) -> dict:
    d = DATASETS[key]
    return {
        "$select": ", ".join(d["select"]),
        "$where": f"({where}) AND {d['order']} IS NOT NULL",
        # `:id` is Socrata's row id, unique per row: without it, rows sharing the
        # newest-first date come back in arbitrary order, so the 1,000 kept at
        # the cut differ between two identical requests (measured 2026-10-02).
        "$order": f"{d['order']} DESC,:id",
        "$limit": str(int(limit)),
    }


def count_params(where: str) -> dict:
    return {"$select": "count(*) AS n", "$where": where}


def follow_count_params(key: str, where: str) -> dict:
    """A follow count's SoQL: the stream's own unit (restaurant inspections, not violation rows), else rows."""
    return {"$select": f"{DATASETS[key].get('count_unit', 'count(*)')} AS n", "$where": where}


def follow_points_params(key: str, where: str) -> dict:
    """A week's points for a live stream's `near` counts, one per unit: a restaurant inspection is one point, however
    many violations it has."""
    lat, lng = DATASETS[key]["points"]
    unit = DATASETS[key].get("unit")
    if unit:
        return {"$select": ", ".join(unit) + f", max({lat}) AS lat, max({lng}) AS lng", "$group": ", ".join(unit),
                "$where": where, "$limit": 50000}
    return {"$select": f"{lat} AS lat, {lng} AS lng", "$where": where, "$limit": 50000}


SOCRATA_HOST = "data.cityofnewyork.us"


def socrata_credentials(env=None):
    """How to identify ourselves to Socrata, from the environment:
      ("basic", key_id, key_secret)  an API key — SOCRATA_KEY_ID + SOCRATA_KEY_SECRET
      ("token", app_token)           an app token — SOCRATA_APP_TOKEN
      None                           anonymous (the shared per-IP throttle)
    ⚠ They are different credentials: measured 2026-09-29, an API key's ID sent
    as `X-App-Token` is refused with 403 "Invalid app_token specified" — which
    would have failed every live tab — while the same key as basic auth answers.
    ⚠ Never sent anywhere but SOCRATA_HOST (the router also calls FactFinder)."""
    import os
    env = os.environ if env is None else env
    kid, ksec = (env.get("SOCRATA_KEY_ID") or "").strip(), (env.get("SOCRATA_KEY_SECRET") or "").strip()
    if kid and ksec:
        return ("basic", kid, ksec)
    tok = (env.get("SOCRATA_APP_TOKEN") or "").strip()
    return ("token", tok) if tok else None


def is_socrata(url: str) -> bool:
    from urllib.parse import urlparse
    return urlparse(url).hostname == SOCRATA_HOST


def resource_url(key: str) -> str:
    return f"{SOCRATA_BASE}/{DATASETS[key]['id']}.json"


def citation_url(key: str) -> str:
    return f"https://data.cityofnewyork.us/d/{DATASETS[key]['id']}"


# ── copies: the datasets too slow to read live ──────────────────────────────
# ⚠⚠ THE RULE (owner decision 2026-09-29): a dataset whose worst measured row
# query for a district exceeds 10 SECONDS is copied daily and served from the
# copy; the rest stay live. Probe of 2026-09-28 (113 row queries): Rodents 76.8s,
# HPD 55.5s, DOB Job Filings 18.8s, DOB Permits 17.4s — copied; Fire Dispatch 9.2s
# and below — live. Socrata's timing varies per call, so re-run
# scripts/district-data-probe.py and move a dataset when it crosses the line.
#
# ⚠⚠ A COPY IS A PARQUET FILE ON THE LAKE DISK, NEVER A POSTGRES TABLE (owner
# decision 2026-09-29). Measured locally that day on the full history of all four:
#     Postgres tables + indexes   7.65 GB  (prod's whole database is 5.1 GB)
#     zstd Parquet, sorted        0.51 GB  (HPD 0.36 of it)
#     worst district, DuckDB 2 threads / 1 GB:  newest 1,000 rows <= 90 ms,
#     exact count <= 5 ms;  a day's merge + rewrite of HPD 19 s
# Every backup, restore and upgrade of Postgres scales with its size, and a lost
# file is rebuilt from Socrata in ~45 min, so the copies stay out of it.
# One file per dataset, `<DISTRICT_COPIES_DIR>/<key>.parquet`, SORTED by the
# community-district filter then newest first: DuckDB prunes row groups on that
# sort; the other district types still measured <= 90 ms.
# Refresh: daily incremental on Socrata's `:updated_at`, merged and rewritten;
# weekly whole rebuild (a delete never shows up as an update):
# refresh_district_copies.py. State (watermark, counts, dates) is one JSON file.

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
COPY_SORT_TYPE = "cd"
COPY_ROW_GROUP = 100_000


STALE_DAYS = 3   # a daily-published copy whose source has not changed in this long is a failure


def stale_days(key: str) -> int:
    """How long a copy's source may stay unchanged before the daily run fails: 3 days for the daily-published
    sets, the publisher's own cadence plus slack for the rest. ⚠ One limit for all failed every day from
    2026-11-15 on the quarterly, monthly and annual sets added 11-13."""
    return int(DATASETS[key].get("stale_days", STALE_DAYS))


def copy_keys():
    return [k for k, d in DATASETS.items() if d.get("store") == "copy"]


def is_copy(key: str) -> bool:
    return DATASETS.get(key, {}).get("store") == "copy"


def copies_dir(env=None) -> str:
    """Where the copies live: the lake mount (/data on the api container, the
    box's DATA_LAKE_PATH), beside the spending Parquet."""
    import os
    env = os.environ if env is None else env
    return (env.get("DISTRICT_COPIES_DIR") or "/data/district-copies").rstrip("/")


def copy_file(key: str, base: str | None = None) -> str:
    """'hpd-violations' -> '/data/district-copies/hpd-violations.parquet'.
    ⚠ Only a registered copy key reaches a path (it is pasted into SQL)."""
    assert is_copy(key), key
    return f"{base or copies_dir()}/{key}.parquet"


def copy_state_file(base: str | None = None) -> str:
    return f"{base or copies_dir()}/state.json"


def filter_columns(key: str):
    cols = []
    for f in DATASETS[key]["where"].values():
        cols.extend(c for c in f.columns if c not in cols)
    return cols


def copy_columns(key: str):
    """What a copy row carries: Socrata's row id (`sid`, the upsert key), the
    columns the tab shows, every column a district filter reads, then its point (`points`, for `near`).
    A copy written before its point columns were added gains them at the next merge (NULL on old rows,
    `UNION ALL BY NAME`) and in full at the Saturday rebuild. All TEXT,
    exactly as Socrata serves them, so the same filters match the same values.
    ⚠ Every name is checked against `_IDENT` — they reach SQL."""
    d = DATASETS[key]
    cols = ["sid"] + list(d["select"])
    cols += [c for c in filter_columns(key) if c not in cols]
    cols += [c for c in d.get("points", ()) if c not in cols]
    for c in cols:
        assert _IDENT.match(c), (key, c)
    return cols


def copy_sort_type(key: str) -> str:
    """The district type a copy is sorted by: community district where the dataset has one, else its first
    type (tree requests: State Assembly, owner 2026-11-13)."""
    where = DATASETS[key]["where"]
    return COPY_SORT_TYPE if COPY_SORT_TYPE in where else next(iter(where))


def copy_sort(key: str) -> str:
    """The ORDER BY a copy file is written in: its sort type's filter columns
    (`copy_sort_type`), then the order column newest first."""
    d = DATASETS[key]
    cols = [f'"{c}"' for c in d["where"][copy_sort_type(key)].columns]
    return ", ".join(cols + [f'"{d["order"]}" DESC'])


def where_duck(key: str, dist_type: str, dist_id: str, nta_name_value: str | None = None):
    """The same district filter as `where_clause`, as PARAMETERISED DuckDB SQL for
    the copy file: ('"boro_code" IN (?) AND "community_board" IN (?, ?)', ['3', '2', '02']).
    None when the dataset has no mapping for the type or the id is invalid."""
    d = DATASETS.get(key)
    if not d or dist_type not in d["where"] or not valid_id(dist_type, dist_id):
        return None
    if dist_type == "nta" and not nta_name_value:
        return None
    parts, params = [], []
    for col, vals in d["where"][dist_type].clauses(dist_id, {"nta_name": nta_name_value}):
        assert _IDENT.match(col), col
        vals = list(dict.fromkeys(vals))
        parts.append(f'"{col}" IN ({", ".join("?" for _ in vals)})')
        params.extend(vals)
    return " AND ".join(parts), params


def normalize_order(key: str, value):
    """The copy's value for a dataset's order column. A `mdy` column
    ('10/26/2006') is stored as ISO ('2006-10-26') so text order is date order;
    ISO values pass through; anything else is None (a row with no usable date
    sorts nowhere rather than first). Every other dataset's value is unchanged."""
    if value is None or DATASETS[key].get("order_format") != "mdy":
        return value
    v = str(value).strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", v)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    if re.match(r"^\d{4}-\d{2}-\d{2}", v):
        return v[:10]
    return None
