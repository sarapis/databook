"""District census panel: ACS estimates from NYC Planning's Population FactFinder.

The API behind popfactfinder.planning.nyc.gov (its config names
`factfinder-api.herokuapp.com` as `SupportServiceHost`) serves ACS 2020–2024
five-year estimates for tracts, NTAs, CDTAs, boroughs and the city, and
aggregates any set of tracts — medians and margins of error included, which is
why it is used rather than summing Census Bureau tracts ourselves.

⚠⚠ IT FAILS SILENTLY, TWO WAYS (measured 2026-09-28, docs/MAP-CONVERGENCE-PLAN.md):
  * an unknown geography TYPE can answer for a different geography — `ccds/1`
    returned 1,629,477 people, which is Manhattan, not Council District 1;
  * an unknown ID returns `200 []`.
So every response passes `plausible()` before it is shown: a population outside
the range for its district type is a wrong answer, not an estimate.

⚠ The map's panel asked for 19 variables and 10 of them do not exist
(`wnh bnh anh onh ohu oocc1 rocc1 cni16pl emplyd uemplyd`), so its race,
tenure and employment rows never rendered. Every name below exists in
`seed/factfinder_acs_variables.json`, and `tests/test_census.py` fails if one
does not.

Dependency-free so the tests can load it by path; HTTP is in
`routers/districtdata.py`.
"""
from __future__ import annotations

import json
import os

FACTFINDER_BASE = "https://factfinder-api.herokuapp.com"
PUBLIC_EXPLORER = "https://popfactfinder.planning.nyc.gov"

_SEED_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "seed")
DISTRICT_GEO_SEED = os.path.join(_SEED_DIR, "district_geo.json")

_BORO_PREFIX = {"1": "MN", "2": "BX", "3": "BK", "4": "QN", "5": "SI"}

# (variable, label, group, format). format: count | money | decimal
INDICATORS = [
    ("pop_1", "Total population", "Population", "count"),
    ("mdage", "Median age", "Population", "decimal"),
    ("wtnh", "White, non-Hispanic", "Race & ethnicity", "count"),
    ("blnh", "Black, non-Hispanic", "Race & ethnicity", "count"),
    ("asnnh", "Asian, non-Hispanic", "Race & ethnicity", "count"),
    ("hsp1", "Hispanic or Latino (any race)", "Race & ethnicity", "count"),
    ("othnh", "Some other race, non-Hispanic", "Race & ethnicity", "count"),
    ("rc2plnh", "Two or more races, non-Hispanic", "Race & ethnicity", "count"),
    ("fb1", "Foreign-born", "Immigration", "count"),
    ("hh1", "Households", "Households", "count"),
    ("avghhsz", "Average household size", "Households", "decimal"),
    ("hu1", "Housing units", "Housing", "count"),
    ("ochu1", "Occupied housing units", "Housing", "count"),
    ("oochu1", "Owner-occupied", "Housing", "count"),
    ("rochu1", "Renter-occupied", "Housing", "count"),
    ("mdgr", "Median gross rent", "Housing", "money"),
    ("mdvl", "Median home value (owner-occupied)", "Housing", "money"),
    ("mdhhinc", "Median household income", "Income", "money"),
    ("percapinc", "Per-capita income", "Income", "money"),
    ("pbwpv", "Below the poverty level", "Income", "count"),
    ("cvlf1", "In the civilian labor force (16+)", "Employment", "count"),
    ("cvlfuem1", "Unemployed", "Employment", "count"),
    ("ea_bchdh", "Bachelor's degree or higher (25+)", "Education", "count"),
    ("nhins", "No health insurance", "Health", "count"),
]

# Upper bound on a plausible population per district type. The largest real
# ones: CD ~250k (QN07 249,029), council ~225k (CC33), SD 2 723,845 (most of
# Manhattan — measured 2026-09-28; the first ceiling, 700k, rejected it), NTA
# ~120k. Above these is a borough or the city answering for the district.
MAX_POPULATION = {"nta": 200_000, "cd": 350_000, "cc": 300_000, "sd": 1_000_000,
                  # the other 12 types (2026-11-12): generous ceilings, each well above the largest real one
                  "bb": 3_000_000, "pp": 400_000, "fb": 600_000, "dsny": 400_000, "hc": 900_000,
                  "sa": 250_000, "ss": 450_000, "nycongress": 1_000_000, "ed": 20_000,
                  "bid": 300_000, "zipcode": 150_000, "ct": 40_000}

# A census tract's GEOID county -> FactFinder's borough digit (its tract id is that digit + the 6-digit tract)
_COUNTY_BORO = {"36061": "1", "36005": "2", "36047": "3", "36081": "4", "36085": "5"}
# A district "has" a tract for a selection when most of the tract lies inside it.
TRACT_SHARE = 0.5


DISTRICT_TRACTS_FILE = os.environ.get("DISTRICT_TRACTS_FILE") or "/data/map-tiles/district_tracts.json"
_tracts_memo: dict = {"mtime": None, "data": {}}


def district_tracts(path: str | None = None) -> dict | None:
    """{type: {id: [tract GEOIDs mostly inside it]}} (build_district_overlaps.py, monthly), re-read when the
    file changes; None when there is none yet (the route says "not ready", never "no figures")."""
    path = path or DISTRICT_TRACTS_FILE
    try:
        m = os.path.getmtime(path)
    except OSError:
        return None
    if _tracts_memo["mtime"] != m:
        with open(path, encoding="utf-8") as fh:
            _tracts_memo.update(mtime=m, data=json.load(fh).get("tracts", {}))
    return _tracts_memo["data"]


def ff_tract(geoid: str) -> str | None:
    """'36047009401' -> '3009401' (FactFinder's tract id)."""
    g = str(geoid or "")
    boro = _COUNTY_BORO.get(g[:5])
    return boro + g[5:] if boro and len(g) == 11 and g.isdigit() else None
# Below this there are too few residents for the ACS to say anything useful —
# parks, cemeteries, airports and joint interest areas.
MIN_POPULATION = 500


def cdta_code(cd_id: str) -> str | None:
    """'302' -> 'BK02'. The CDTA is NYC Planning's tract-built equivalent of a
    community district; joint interest areas (164, 226, 355, 480…) have CDTAs
    too and are caught by MIN_POPULATION."""
    if len(cd_id) != 3 or cd_id[0] not in _BORO_PREFIX:
        return None
    return f"{_BORO_PREFIX[cd_id[0]]}{cd_id[1:]}"


def load_geo_seed(path: str = DISTRICT_GEO_SEED) -> dict:
    with open(path) as fh:
        return json.load(fh)


def plan(dist_type: str, dist_id: str, seed: dict, overlap_tracts=None) -> dict | None:
    """How to ask FactFinder for one district: a direct geography, or a
    selection over tracts. None when the district is unknown.
    `overlap_tracts`: for the 12 types added 2026-11-12, the GEOIDs of the census tracts mostly
    inside the district (`district_overlap`, share of the tract >= TRACT_SHARE), read by the route."""
    if dist_type == "bb":
        if dist_id not in _BORO_PREFIX:
            return None
        return {"kind": "direct", "path": f"survey/acs/boroughs/{dist_id}",
                "explorer": f"{PUBLIC_EXPLORER}/explorer/boroughs/{dist_id}",
                "method": "exact", "label": "the borough"}
    if dist_type == "ct":
        ff = ff_tract(dist_id)
        if not ff:
            return None
        return {"kind": "direct", "path": f"survey/acs/tracts/{ff}",
                "explorer": f"{PUBLIC_EXPLORER}/explorer/tracts/{ff}",
                "method": "exact", "label": "the tract"}
    if overlap_tracts is not None:
        geoids = [g for g in (ff_tract(t) for t in overlap_tracts) if g]
        if not geoids:
            return None
        return {"kind": "selection", "geoids": geoids, "method": "tracts",
                "label": f"{len(geoids)} census tracts mostly inside the district"}
    if dist_type == "nta":
        if dist_id not in seed.get("nta_names", {}):
            return None
        return {"kind": "direct", "path": f"survey/acs/ntas/{dist_id}",
                "explorer": f"{PUBLIC_EXPLORER}/explorer/ntas/{dist_id}",
                "method": "exact", "label": f"NTA {dist_id}"}
    if dist_type == "cd":
        code = cdta_code(dist_id)
        if not code:
            return None
        return {"kind": "direct", "path": f"survey/acs/cdtas/{code}",
                "explorer": f"{PUBLIC_EXPLORER}/explorer/cdtas/{code}",
                "method": "cdta",
                "label": f"Community District Tabulation Area {code}"}
    if dist_type in ("cc", "sd"):
        tracts = seed.get("tracts", {}).get(dist_type, {}).get(str(int(dist_id))) if dist_id.isdigit() else None
        if not tracts:
            return None
        return {"kind": "selection", "geoids": tracts,
                "method": "tracts",
                "label": f"{len(tracts)} census tracts"}
    return None


def plausible(dist_type: str, population) -> tuple[str, str | None]:
    """('ok'|'too_small'|'implausible', reason)."""
    if population is None:
        return "implausible", "no population in the response"
    if population > MAX_POPULATION.get(dist_type, 10_000_000):
        return "implausible", (f"population {population:,.0f} is larger than any "
                               f"{dist_type} district — the API answered for another geography")
    if population < MIN_POPULATION:
        return "too_small", f"population {population:,.0f}: too few residents for ACS estimates"
    return "ok", None


def shape(records: list) -> tuple[list, float | None]:
    """The indicator rows the tab renders, and the population used for the
    plausibility check. Margins of error and the reliability flag are kept:
    the map discarded both."""
    by_var = {r.get("variable"): r for r in records if isinstance(r, dict)}
    pop = (by_var.get("pop_1") or {}).get("sum")
    rows = []
    for var, label, group, fmt in INDICATORS:
        r = by_var.get(var)
        if not r:
            continue
        pct = r.get("percent")
        rows.append({
            "group": group,
            "indicator": label,
            "estimate": r.get("sum"),
            "moe": r.get("marginOfError"),
            # `percent` is 1 for a universe total and absent for medians
            "percent": pct if (pct is not None and fmt == "count" and pct != 1) else None,
            "reliable": bool(r.get("isReliable")),
            "format": fmt,
            "variable": var,
        })
    return rows, pop
