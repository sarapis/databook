"""Databook's own copies of PLUTO and the building footprints (map convergence Phase 2).

Owner decision 2026-10-01 (option C): the building pages read Databook-owned
Parquet copies refreshed from NYC Open Data, not the map's PostGIS. That removes
databook.nyc's dependency on the map's database and its host-network route, puts
the refresh on Databook's schedule, and lets CI test the page. The map keeps its
own copy for its tiles until Phase 3.

Measured 2026-10-01: a live Socrata read of one lot took 4-10s (PLUTO) and
0.1-8s (footprints), too slow per request; the copies answer in milliseconds.

Same machinery as the district copies (refresh_district_copies.py: keyset paging
on `:id`, a 99% count check, an atomic swap), its own definitions here so these
datasets never appear among the district tabs. Every value is stored as TEXT;
BBLs are normalised to 10 digits on the way in (PLUTO serves "2033440102.00000000").
"""
from __future__ import annotations

import os
import re

COPY_ROW_GROUP = 50_000

DATASETS = {
    # MapPLUTO, one row per tax lot. Releases a few times a year (26v2 on 2026-08-24).
    "pluto": {
        "id": "64uk-42ks",
        "key": "bbl",
        "columns": [
            "bbl", "address", "borough", "latitude", "longitude", "yearbuilt", "numfloors", "bldgclass",
            "bldgarea", "lotarea", "zonedist1", "zonedist2", "overlay1", "overlay2", "landuse", "spdist1",
            "ownername", "ownertype", "assesstot", "assessland", "exempttot", "unitstotal", "unitsres",
            "resarea", "comarea", "officearea", "retailarea", "builtfar", "residfar", "commfar", "facilfar",
            "numbldgs", "cd", "council", "schooldist", "policeprct", "firecomp", "healthcenterdistrict",
            "sanitdistrict", "zipcode", "version",
        ],
    },
    # City Planning's Housing Database, one row per DOB job that adds or removes homes (the Housing & Development
    # map's citywide totals, owner 2026-11-19: /get/map/housing/stats). Released about twice a year; 111,909 jobs
    # 2026-11-19. Its columns are the map tiles' (maptiles.OVERLAYS["housing"]), so a filter means the same in both.
    "housingdb": {
        "id": "br6q-ssj3",
        "key": "job_number",
        "columns": ["job_number", "job_type", "job_status", "classanet", "compltyear", "permityear", "boro",
                    "latitude", "longitude", "bin", "bbl"],
    },
    # DOB NOW's job filings, one row per job (a few repeat at source): the Housing & Development map's DOB permits,
    # dots and citywide totals both (modules/dobpermits, owner 2026-11-20). 985,908 rows 2026-11-20.
    "dobjobs": {
        "id": "w9ak-ipjd",
        "key": "job_filing_number",
        "columns": ["job_filing_number", "job_type", "filing_status", "first_permit_date", "existing_dwelling_units",
                    "proposed_dwelling_units", "house_no", "street_name", "latitude", "longitude", "bin", "bbl"],
    },
    # NYC Emergency Management's hurricane evacuation centres (60 on 2026-11-20): the Flood & resilience map names the
    # nearest one to any point (routers/mapdata.py /flood/centres). Its only location is the_geom, a point: `point`
    # turns it into the latitude and longitude columns (refresh_building_copies._write_part).
    "evaccentres": {
        "id": "p5md-weyf",
        "key": "bldg_name",
        "point": "the_geom",
        "columns": ["bldg_name", "bldg_add", "city", "zip_code", "accessible", "bin", "bbl", "latitude", "longitude"],
    },
    # OMB's Climate Budgeting ratings of every capital project (c99a-c5ux; one row per project, budget line and fiscal
    # year; three editions, 259,491 rows on 2026-11-20). The Flood & resilience map's spending is built from it
    # (build_flood_projects.py -> flood_projects.parquet, the owner modules/floodspend). Amounts are in THOUSANDS.
    "climatebudget": {
        "id": "c99a-c5ux",
        "key": "project_id",
        "columns": ["published_date", "project_id", "project_description", "budget_line", "budget_line_title",
                    "flood_resiliency", "flood_resiliency_tracking_category", "financial_plan", "first_fiscal_year",
                    "fiscal_year_amount"],
    },
    # Building footprints, one row per building (BIN), with the lot it stands on.
    "footprints": {
        "id": "5zhs-2jue",
        "key": "bin",
        "columns": ["bin", "base_bbl", "mappluto_bbl", "height_roof", "ground_elevation",
                    "construction_year", "last_status_type"],
    },
}

_BBL_COLS = {"bbl", "base_bbl", "mappluto_bbl"}


def copies_dir(env=None) -> str:
    """The lake mount on the api container (/data), beside the district copies."""
    env = os.environ if env is None else env
    return (env.get("BUILDING_COPIES_DIR") or "/data/building-copies").rstrip("/")


def copy_file(key: str, base: str | None = None) -> str:
    return f"{base or copies_dir()}/{key}.parquet"


def state_file(base: str | None = None) -> str:
    return f"{base or copies_dir()}/state.json"


def normalize(col: str, value):
    """A Socrata value as stored: TEXT, BBLs as 10 digits, BINs as 7, blanks as None."""
    if value is None:
        return None
    v = str(value).strip()
    if v == "":
        return None
    if col in _BBL_COLS:
        m = re.match(r"^(\d{10})(?:\.0*)?$", v)
        return m.group(1) if m else None
    if col == "bin":
        m = re.match(r"^(\d{7})(?:\.0*)?$", v)
        return m.group(1) if m else None
    return v
