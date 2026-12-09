"""The /map's point layers (owner, 2026-11-12; handoffs/MAP1-PARITY-2026-11.md).

GET /get/map/stations: police stations and firehouses as GeoJSON points, from Databook's own copy of
the NYC Facilities Database (`facilitydb`, City Planning's ji82-xba5), not map.databook.nyc's static
files (scraped once, 2026-05-01). Each point carries what its popup shows and nothing more.

⚠ THE FILTER IS THE TYPE, EXACTLY. FacDB's "POLICE SERVICES" subgroup also holds NYCHA police service
and community-centre rows; "FIRE SERVICES" holds only FIREHOUSE today, but a type match is the rule a
reader can check ("police stations", "firehouses"). Measured 2026-11-12 (get_facility_types): 80 POLICE
STATION, 219 FIREHOUSE.
"""
from __future__ import annotations

import logging
import re

from cachetools import TTLCache
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from modules import mainaddress
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/get/map", tags=["Map"])


def _unavailable(body: dict) -> JSONResponse:
    """⚠ A read that FAILED is a 503 with `no-store`, never a 200: the /get/ middleware stamps
    `max-age=600` on a 200, so Cloudflare kept "could not be read" for ten minutes (review 2026-11-14
    M4; districtdata._unavailable). The body keeps `available: false` and the reason for the page."""
    return JSONResponse(status_code=503, content=body, headers={"Cache-Control": "no-store"})

# kind -> FacDB factype, exactly
STATION_TYPES = {"police": "POLICE STATION", "fire": "FIREHOUSE"}

_cache: TTLCache = TTLCache(maxsize=4, ttl=6 * 3600)   # FacDB is refreshed a few times a year


def _feature(row: dict) -> dict | None:
    try:
        lng, lat = float(row["longitude"]), float(row["latitude"])
    except (TypeError, ValueError, KeyError):
        return None
    if not (-74.3 < lng < -73.6 and 40.4 < lat < 41.0):      # a point outside the city is a bad row
        return None
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lng, 6), round(lat, 6)]},
            "properties": {"kind": row["kind"], "name": row["facname"], "address": row.get("address"),
                           "borough": row.get("boro"), "operator": row.get("opname")}}


@router.get("/stations")
async def stations():
    """Police stations and firehouses, with the count of each (so an empty layer is never silent)."""
    if "stations" in _cache:
        return _cache["stations"]
    try:
        out = await PostgresModelAsync.select(
            "SELECT CASE factype WHEN $1 THEN 'police' ELSE 'fire' END AS kind, facname, address, boro, opname, "
            "latitude, longitude FROM facilitydb WHERE factype IN ($1, $2) ORDER BY facname",
            [STATION_TYPES["police"], STATION_TYPES["fire"]])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] stations unavailable: %s", exc_str(exc))
        return _unavailable({"type": "FeatureCollection", "features": [], "available": False,
                             "reason": "The facilities database could not be read."})
    feats = [f for f in (_feature(r) for r in rows) if f]
    body = {"type": "FeatureCollection", "features": feats, "available": True,
            "counts": {k: sum(1 for f in feats if f["properties"]["kind"] == k) for k in STATION_TYPES},
            "source": "NYC Facilities Database (City Planning, ji82-xba5)"}
    if feats:
        _cache["stations"] = body
    return body


# ── which districts overlap a district (build_district_overlaps.py; modules/districtgeo) ─────────

_overlaps: TTLCache = TTLCache(maxsize=2000, ttl=6 * 3600)   # rebuilt monthly


@router.get("/overlaps/{dtype}/{did}")
async def overlaps(dtype: str, did: str):
    """Every district of another set that shares area with this one, grouped by set in the map's order,
    each with BOTH shares (how much of this district lies in it; how much of it lies in this one)."""
    from modules import districtgeo as dg
    if not dg.valid(dtype, did):
        return {"available": False, "reason": "Unknown district."}
    key = (dtype, did)
    if key in _overlaps:
        return _overlaps[key]
    try:
        out = await PostgresModelAsync.select(
            "SELECT other_type, other_id, other_label, share_this, share_other FROM district_overlap "
            "WHERE type = $1 AND id = $2 ORDER BY other_type, share_this DESC, other_id", [dtype, did])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] overlaps unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The overlap table could not be read."})
    groups = []
    for code, (plural, _, _) in dg.TYPES.items():
        items = [{"id": r["other_id"], "label": r["other_label"],
                  "share_this": round(float(r["share_this"]), 3), "share_other": round(float(r["share_other"]), 3)}
                 for r in rows if r["other_type"] == code]
        if items:
            groups.append({"type": code, "label": plural, "items": items})
    body = {"available": True, "type": dtype, "id": did, "groups": groups}
    if groups:
        _overlaps[key] = body
    return body


# ── the Capital Planning map's schools layer (modules/scamap.py; /maps/capital-planning) ──────────

_sca: TTLCache = TTLCache(maxsize=2000, ttl=6 * 3600)   # SCA's files change monthly


def _money(v):
    return None if v is None else round(float(v), 2)


def _day(v):
    """A date as YYYY-MM-DD: PostgresModelAsync hands back a date object or its ISO string."""
    if v is None:
        return None
    return v.isoformat()[:10] if hasattr(v, "isoformat") else str(v)[:10]


async def _sca_as_of():
    """The schedules file's OWN date (the registry's last source update), never a load time: a daily
    load can succeed on a file the City last wrote months ago (CLAUDE.md, data rules)."""
    out = await PostgresModelAsync.select(
        "SELECT last_source_updated_at FROM dataset_registry WHERE table_name = $1", ["scacapitalprojectschedules"])
    rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    v = rows[0]["last_source_updated_at"] if rows else None
    if not v:
        return None
    return _day(v)   # a timestamptz on prod; text where an older registry stored it so


@router.get("/sca/buildings")
async def sca_buildings():
    """Every building with an SCA project: a point per PLACED building, with its project counts by status
    and kind and its money, and the unplaced buildings named (never dropped silently)."""
    from modules import scamap
    if "buildings" in _sca:
        return _sca["buildings"]
    try:
        out = await PostgresModelAsync.select(scamap.buildings_sql(), [])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
        as_of = await _sca_as_of()
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] sca buildings unavailable: %s", exc_str(exc))
        return _unavailable({"type": "FeatureCollection", "features": [], "available": False,
                             "reason": "The School Construction Authority's projects could not be read."})
    feats, unplaced = [], []
    for r in rows:
        props = {"bldg": r["bldg"], "school": r["school"], "district": r["district"],
                 "projects": r["projects"], "planned": r["planned"], "in_progress": r["in_progress"],
                 "complete": r["complete"], "capacity": r["capacity"], "active": r["active_no"],
                 "budget": _money(r["budget"]), "spent": _money(r["spent"]), "address": r["address"]}
        if r["lng"] is None:
            unplaced.append({k: props[k] for k in ("bldg", "school", "district", "projects")})
            continue
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lng"], r["lat"]]},
                      "properties": props})
    body = {"type": "FeatureCollection", "features": feats, "available": True, "as_of": as_of,
            "counts": {"buildings": len(rows), "placed": len(feats),
                       "projects": sum(r["projects"] for r in rows),
                       "projects_placed": sum(f["properties"]["projects"] for f in feats)},
            # ⚠ no "under construction" total here: /sca/active owns that figure (every row of SCA's list;
            # 3 of its projects sit at buildings with no schedules row, so a sum over buildings undercounts)
            "unplaced": unplaced, "kinds": scamap.KINDS, "statuses": scamap.STATUSES,
            "source": "NYC School Construction Authority: Capital Project Schedules and Budgets (2xh6-psuq), "
                      "Active Projects Under Construction (8586-3zfm); placed by building code"}
    if feats:
        _sca["buildings"] = body
    return body


@router.get("/sca/building/{code}")
async def sca_building(code: str):
    """One building's SCA projects (the map's click), on the school pages' grain."""
    from modules import scamap
    bldg = scamap.building_code(code)
    if not bldg:
        return {"available": False, "reason": "Unknown building code."}
    if bldg in _sca:
        return _sca[bldg]
    try:
        out = await PostgresModelAsync.select(scamap.building_projects_sql(), [bldg])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] sca building %s unavailable: %s", bldg, exc_str(exc))
        return _unavailable({"available": False, "reason": "This building's projects could not be read."})
    try:
        sout = await PostgresModelAsync.select(scamap.schools_sql(), [bldg])
        schools = [{"code": r["code"], "name": r["name"]}
                   for r in (sout.get("rows", []) if isinstance(sout, dict) else (sout or []))]
    except Exception as exc:  # noqa: BLE001
        # the projects stand without their schools' links; the page says it could not list them
        logger.warning("[map] sca building %s schools unavailable: %s", bldg, exc_str(exc))
        schools = None
    projects = [{"description": r["description"], "type": r["ptype"], "dsf": r["dsf"], "status": r["status"],
                 "kind": r["kind"], "budget": _money(r["budget"]), "spent": _money(r["spent"]),
                 "phases": r["phases"],
                 "planned_end": _day(r["planned_end"]), "ended": _day(r["ended"])} for r in rows]
    body = {"available": True, "bldg": bldg, "school": rows[0]["school"] if rows else None,
            "district": rows[0]["district"] if rows else None, "projects": projects, "schools": schools}
    if schools is None:
        # ⚠ the schools could not be read: never kept six hours, nor edge-cached as a whole answer
        # (review 2026-11-20 L17); the next click reads them again
        return JSONResponse(content=body, headers={"Cache-Control": "no-store"})
    if projects:
        _sca[bldg] = body
    return body


@router.get("/sca/active")
async def sca_active():
    """SCA's projects under construction now, from its OWN list (8586-3zfm, which carries coordinates),
    one point per building. Its count is the school pages' "under construction" figure
    (schoolfigures.prj_active_no): the same table, every row, so the two never disagree."""
    from modules import scamap
    if "active" in _sca:
        return _sca["active"]
    try:
        out = await PostgresModelAsync.select(scamap.active_sql(), [])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] sca active unavailable: %s", exc_str(exc))
        return _unavailable({"type": "FeatureCollection", "features": [], "available": False,
                             "reason": "The School Construction Authority's active projects could not be read."})
    by_bldg, unplaced = {}, 0
    for r in rows:
        pt = scamap.point(r["lng"], r["lat"])
        if not pt:
            unplaced += 1
            continue
        key = r["bldg"] or f"{pt[0]},{pt[1]}"
        b = by_bldg.setdefault(key, {"pt": pt, "bldg": r["bldg"], "school": r["school"], "projects": []})
        b["projects"].append({"description": r["description"], "award": _money(_num(r["award"]))})
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": list(b["pt"])},
              "properties": {"bldg": b["bldg"], "school": b["school"], "count": len(b["projects"]),
                             "projects": b["projects"]}} for b in by_bldg.values()]
    body = {"type": "FeatureCollection", "features": feats, "available": True,
            "counts": {"projects": len(rows), "placed": len(rows) - unplaced, "buildings": len(feats)},
            "source": "NYC School Construction Authority: Active Projects Under Construction (8586-3zfm)"}
    if feats:
        _sca["active"] = body
    return body


def _num(v):
    try:
        return float(str(v).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None


# ── the Capital Planning map's other layers (step 2, owner 2026-11-18): facilities and budget requests ──
#
# Both read tables Databook already loads from NYC Open Data: `facilitydb` (City Planning's Facilities
# Database, ji82-xba5) and `budgetrequestsregister` (OMB's Register of Community Board Budget Requests,
# vn4m-mk4t). A point carries only what the map draws and its id; a click fetches the rest, so the
# 15,000-point education layer stays small.

# City Planning's seven facility domains, as /maps/capital-planning's menu lists them, keyed by a slug
FACILITY_DOMAINS = {
    "education": "EDUCATION, CHILD WELFARE, AND YOUTH",
    "health": "HEALTH AND HUMAN SERVICES",
    "infrastructure": "CORE INFRASTRUCTURE AND TRANSPORTATION",
    "parks": "PARKS, GARDENS, AND HISTORICAL SITES",
    "libraries": "LIBRARIES AND CULTURAL PROGRAMS",
    "government": "ADMINISTRATION OF GOVERNMENT",
    "safety": "PUBLIC SAFETY, EMERGENCY SERVICES, AND ADMINISTRATION OF JUSTICE",
}
_layers: TTLCache = TTLCache(maxsize=64, ttl=6 * 3600)


async def _main_addresses(bins: list) -> dict:
    """{bin: (main address, bbl)} from the building copies (modules/mainaddress), {} when they cannot be read."""
    from modules import buildingcopies as bc
    from modules.duckpool import to_duckdb_thread
    try:
        return await to_duckdb_thread(mainaddress.lookup_bins, bins, bc.copy_file("footprints"), bc.copy_file("pluto"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("[map] main addresses unavailable: %s", exc_str(exc))
        return {}


@router.get("/facilities/{domain}")
async def facilities(domain: str):
    """One domain's facilities: a point each, its uid and its group (an index into `groups`)."""
    if domain not in FACILITY_DOMAINS:
        return {"available": False, "reason": "Unknown facility domain."}
    key = ("fac", domain)
    if key in _layers:
        return _layers[key]
    try:
        out = await PostgresModelAsync.select(
            "SELECT uid, facgroup, latitude, longitude, bin FROM facilitydb WHERE facdomain = $1 ORDER BY facgroup, uid",
            [FACILITY_DOMAINS[domain]])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] facilities %s unavailable: %s", domain, exc_str(exc))
        return _unavailable({"type": "FeatureCollection", "features": [], "available": False,
                             "reason": "The facilities database could not be read."})
    # each facility's building by its MAIN address (owner, 2026-11-30: the popup leads with it, BIN and BBL beneath),
    # joined here, once for the cached payload, never on a click; without the copies the popup says "BIN n"
    addrs = await _main_addresses([r["bin"] for r in rows if r.get("bin")])
    groups, feats, bad = [], [], 0
    for r in rows:
        try:
            lng, lat = float(r["longitude"]), float(r["latitude"])
        except (TypeError, ValueError):
            bad += 1
            continue
        if not (-74.3 < lng < -73.6 and 40.4 < lat < 41.0):
            bad += 1
            continue
        g = r["facgroup"] or "Other"
        if g not in groups:
            groups.append(g)
        props = {"uid": r["uid"], "g": groups.index(g)}
        hit = addrs.get(mainaddress.valid_bin(r.get("bin")))
        if hit:
            props["bldg_addr"], props["bldg_bbl"] = hit
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lng, 6), round(lat, 6)]},
                      "properties": props})
    body = {"type": "FeatureCollection", "features": feats, "available": True, "domain": FACILITY_DOMAINS[domain],
            "groups": groups, "counts": {"facilities": len(rows), "placed": len(feats), "unplaced": bad},
            "source": "NYC Facilities Database (City Planning, ji82-xba5)"}
    if feats:
        _layers[key] = body
    return body


@router.get("/facility/{uid}")
async def facility(uid: str):
    """One facility, for the map's click."""
    # FacDB uids: 32 hex, or a short code (K010001): measured 2026-11-18, every one of 34,446 fits
    if not re.match(r"^[0-9A-Za-z_-]{6,64}$", uid or ""):
        return {"available": False, "reason": "Unknown facility."}
    try:
        out = await PostgresModelAsync.select(
            "SELECT facname, facdomain, facgroup, facsubgrp, factype, address, city, boro, zipcode, opname, "
            "overagency, capacity, captype, bin, bbl FROM facilitydb WHERE uid = $1 LIMIT 1", [uid])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] facility %s unavailable: %s", uid, exc_str(exc))
        return _unavailable({"available": False, "reason": "This facility could not be read."})
    if not rows:
        return {"available": False, "reason": "Unknown facility."}
    return {"available": True, **{k: rows[0][k] for k in rows[0].keys()}}


BUDGET_TABLE = "budgetrequestsregister"
_BR_CODE = '"Tracking  Code"'          # ⚠ two spaces: the register's own column name


# ⚠⚠ THE REGISTER NUMBERS BOROUGHS ALPHABETICALLY: 1 Bronx, 2 Brooklyn, 3 Manhattan, 4 Queens, 5 Staten
# Island. City Planning's district ids (and every other Databook boundary) use 1 Manhattan, 2 Bronx, 3 Brooklyn.
# Measured 2026-11-18 on the latest register: the borough names in every request's address agree with the
# alphabetical order (1: 100 "Bronx", 2: 150 "Brooklyn", 3: 136 "New York, NY"), and 2 is the borough with 18
# boards. Read as City Planning's codes, Brooklyn's board 18 would be a Bronx board that does not exist.
REGISTER_BORO_TO_DCP = {"1": "2", "2": "3", "3": "1", "4": "4", "5": "5"}
DCP_BORO_TO_REGISTER = {v: k for k, v in REGISTER_BORO_TO_DCP.items()}


def register_cd(borough, board) -> str | None:
    """A request's community district id as City Planning numbers it ('207'), or None."""
    b = REGISTER_BORO_TO_DCP.get(str(borough or "").strip())
    cb = str(board or "").strip()
    return f"{b}{int(cb):02d}" if b and cb.isdigit() and 0 < int(cb) < 100 else None


@router.get("/budget-requests/cd/{cd}")
async def budget_requests_for_district(cd: str):
    """One community board's requests in the latest register (a community board IS its community district):
    every request, whether or not the register gives it a location (most have none)."""
    if not re.match(r"^[1-5][0-9]{2}$", cd or ""):
        return {"available": False, "reason": "Unknown community district."}
    key = ("brcd", cd)
    if key in _layers:
        return _layers[key]
    boro, board = DCP_BORO_TO_REGISTER[cd[0]], cd[1:]
    try:
        out = await PostgresModelAsync.select(
            f'SELECT {_BR_CODE} AS code, "Request" AS request, "Explanation" AS explanation, "Response" AS response, '
            f'"Responsible Agency" AS agency, "Priority" AS priority, "Publication" AS pub FROM {BUDGET_TABLE} '
            f"""WHERE "Borough" = $1 AND ltrim("Community Board", '0') = ltrim($2, '0') """
            f'AND "Publication" = (SELECT max("Publication") FROM {BUDGET_TABLE}) '
            f"""ORDER BY CASE WHEN "Priority" ~ '^[0-9]+$' THEN "Priority"::int END NULLS LAST, {_BR_CODE}""", [boro, board])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] budget requests for %s unavailable: %s", cd, exc_str(exc))
        return _unavailable({"available": False, "reason": "This board's budget requests could not be read."})
    body = {"available": True, "cd": cd, "publication": rows[0]["pub"] if rows else None,
            "requests": [{k: r[k] for k in ("code", "request", "explanation", "response", "agency", "priority")}
                         for r in rows],
            "source": "OMB: Register of Community Board Budget Requests (vn4m-mk4t)"}
    _layers[key] = body
    return body


# ── What's here (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 1): every district a point is in, what is near it ─
#
# The districts come from Databook's OWN boundary files (app/public/data/<code>.geojson, read through nginx as the
# tile build and the overlaps job read them; modules/districtgeo), compiled once per process into compact arrays
# (modules/pointin) and tested in memory: no Open Data or Geoclient call, the same shapes the map draws and the
# district pages describe. Election districts and census tracts are left out (thousands of thin pages, index:
# false). What is near the point: capital projects at their published point, and City Planning's facilities.

AT_SETS = ("bb", "cd", "cc", "nta", "sd", "pp", "fb", "dsny", "hc", "sa", "ss", "nycongress", "zipcode", "bid")
AT_RADIUS_M = 250
_shapes: dict = {}                                   # code -> compiled shapes; a set that failed is retried next call
_shapes_lock = None


def _load_shapes(code: str) -> list:
    """Read and compile one set (blocking: urllib + parsing; run on the pool)."""
    import json
    import urllib.request

    from modules import districtgeo as dg
    from modules import pointin
    req = urllib.request.Request(dg.file_url(code, dg.base_url()), headers={"User-Agent": "databook-api"})
    with urllib.request.urlopen(req, timeout=60) as r:
        fc = json.load(r)
    return pointin.compile_set(fc, lambda p: dg.shape_id(code, p), lambda p: dg.label(code, p))


async def _sets() -> tuple:
    """(compiled sets, codes that could not be read)."""
    import asyncio

    from modules.duckpool import to_duckdb_thread
    global _shapes_lock
    if _shapes_lock is None:
        _shapes_lock = asyncio.Lock()
    missing = [c for c in AT_SETS if c not in _shapes]
    if missing:
        async with _shapes_lock:
            for c in [c for c in AT_SETS if c not in _shapes]:
                try:
                    _shapes[c] = await to_duckdb_thread(_load_shapes, c)
                except Exception as exc:  # noqa: BLE001
                    logger.error("[map] district set %s unavailable: %s", c, exc_str(exc))
    return _shapes, [c for c in AT_SETS if c not in _shapes]


def _in_city(lng: float, lat: float) -> bool:
    return -74.3 < lng < -73.6 and 40.45 < lat < 40.95


def _metres(lng1, lat1, lng2, lat2) -> int:
    import math
    dx = (lng2 - lng1) * 111320 * math.cos(math.radians((lat1 + lat2) / 2))
    dy = (lat2 - lat1) * 110540
    return int(round(math.hypot(dx, dy)))


def _box(lng: float, lat: float, m: int) -> list:
    import math
    dlat, dlng = m / 110540, m / (111320 * math.cos(math.radians(lat)))
    return [lat - dlat, lat + dlat, lng - dlng, lng + dlng]


_facpoints: TTLCache = TTLCache(maxsize=1, ttl=6 * 3600)   # FacDB changes a few times a year; ~34,000 small tuples


async def _facility_points() -> list:
    """Every placed facility as (uid, lat, lng), read once per six hours (review 2026-11-20 L13). A failed read raises
    and is never kept; an empty one is not kept either."""
    if "all" in _facpoints:
        return _facpoints["all"]
    num = "^-?[0-9]+(\\.[0-9]+)?$"
    out = await PostgresModelAsync.select(
        "SELECT uid, latitude::float8 AS lat, longitude::float8 AS lng FROM facilitydb "
        "WHERE latitude ~ $1 AND longitude ~ $1", [num])
    rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    pts = [(r["uid"], float(r["lat"]), float(r["lng"])) for r in rows if r["uid"]]
    if pts:
        _facpoints["all"] = pts
    return pts


@router.get("/at")
async def at_point(lng: float, lat: float):
    """Every district the point is in, from Databook's own boundary files, and the capital projects and
    facilities within AT_RADIUS_M metres. A district set that could not be read is named in `incomplete`."""
    if not _in_city(lng, lat):
        return {"available": False, "reason": "That point is outside New York City."}
    from modules import pointin
    sets, missing = await _sets()
    if not sets:
        return _unavailable({"available": False, "reason": "The district boundaries could not be read."})
    districts = []
    for code in AT_SETS:
        hit = pointin.locate(sets[code], lng, lat) if code in sets else None
        if hit:
            districts.append({"code": code, "id": hit[0], "name": hit[1]})
    box = _box(lng, lat, AT_RADIUS_M)
    near, failed = {}, list(missing)
    try:
        out = await PostgresModelAsync.select(
            "SELECT p.maprojid, p.agency_key, p.fms_id, p.description, p.agency_acro, p.current_phase, "
            "g.centroid_lat AS lat, g.centroid_lng AS lng FROM capital_projects p "
            "JOIN capital_project_geometry g ON g.agency_key = p.agency_key AND g.fms_id = p.fms_id "
            "WHERE g.centroid_lat BETWEEN $1 AND $2 AND g.centroid_lng BETWEEN $3 AND $4", box)
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
        near["capital"] = sorted(({"id": r["maprojid"], "agency_key": r["agency_key"], "fms_id": r["fms_id"],
                                   "description": r["description"], "agency": r["agency_acro"], "phase": r["current_phase"],
                                   "metres": _metres(lng, lat, r["lng"], r["lat"])} for r in rows),
                                 key=lambda r: r["metres"])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] capital near a point unavailable: %s", exc_str(exc))
        failed.append("capital")
    try:
        # ⚠ the points come from a cached index, the details by uid: the box was read by regex-casting every row of
        # facilitydb on each call, uncached (review 2026-11-20 L13)
        pts = await _facility_points()
        hits = [(u, la, ln) for u, la, ln in pts if box[0] <= la <= box[1] and box[2] <= ln <= box[3]]
        rows = []
        if hits:
            out = await PostgresModelAsync.select(
                "SELECT uid, facname, factype, facgroup, facdomain, address, opname, bin FROM facilitydb "
                "WHERE uid IN (SELECT unnest(string_to_array($1, chr(10))))", ["\n".join(u for u, _, _ in hits)])
            rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
        at = {u: (la, ln) for u, la, ln in hits}
        near["facilities"] = sorted(({k: r[k] for k in ("uid", "facname", "factype", "facgroup", "facdomain", "address", "opname", "bin")}
                                     | {"metres": _metres(lng, lat, at[r["uid"]][1], at[r["uid"]][0])}
                                     for r in rows if r["uid"] in at),
                                    key=lambda r: r["metres"])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] facilities near a point unavailable: %s", exc_str(exc))
        failed.append("facilities")
    for k in list(near):
        near[k] = [r for r in near[k] if r["metres"] <= AT_RADIUS_M]
    body = {"available": True, "lng": lng, "lat": lat, "districts": districts, "near": near,
            "radius_m": AT_RADIUS_M, "incomplete": failed or None,
            "sources": {"districts": "Databook's boundary files (City Planning, NYC Open Data)",
                        "capital": "Capital Commitment Plan, at the City's published location",
                        "facilities": "NYC Facilities Database (City Planning, ji82-xba5)"}}
    if failed:
        return JSONResponse(content=body, headers={"Cache-Control": "no-store"})
    return body


@router.get("/districts/find")
async def districts_find(q: str = ""):
    """Districts by NAME ("park slope", "times square", "district 16"): every set What's here reads, names holding
    every word first by those that start with it. Each with its bounding box, so a map can fit to it."""
    q = (q or "").strip()
    if len(q) < 3:
        return {"available": True, "results": []}
    from modules import pointin
    sets, missing = await _sets()
    if not sets:
        return _unavailable({"available": False, "reason": "The district boundaries could not be read."})
    res = []
    for code in AT_SETS:
        for sid, name, box in pointin.find(sets.get(code) or [], q, limit=4):
            res.append({"code": code, "id": sid, "name": name, "bbox": [round(v, 5) for v in box]})
    body = {"available": True, "results": res[:12], "incomplete": missing or None}
    return JSONResponse(content=body, headers={"Cache-Control": "no-store"}) if missing else body



# ── City Facilities map (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 3) ────────────────────────────────────────
#
# The facilities themselves are monthly TILES (maptiles.OVERLAYS["facilities"]: about 34,000 points; the map loads
# only those on screen, ~7 MB as one GeoJSON). This is the small part the page cannot read from tiles: how many
# facilities each combination of its filters holds, so "Showing N" is exact for any filter, and the agencies to
# filter by. Counted from the same database (facilitydb, City Planning's ji82-xba5).

@router.get("/facilities-counts")
async def facilities_counts():
    """{rows: [[domain, group, agency abbr, operator type, n]], agencies: [{abbr, name, level, n}], unplaced}."""
    if "faccounts" in _layers:
        return _layers["faccounts"]
    num = "^-?[0-9]+(\\.[0-9]+)?$"
    try:
        out = await PostgresModelAsync.select(
            # unplaced: no coordinate, or one outside the city (as the tiles and the other layers drop it)
            # the agency and operator as the tiles carry them (maptiles.overlay_props: trimmed, a blank dropped), so a
            # count never holds a spelling the map's filter cannot match (review 2026-11-20 L19)
            "SELECT facdomain, facgroup, coalesce(nullif(trim(overabbrev), ''), '?') AS abbr, "
            "coalesce(nullif(trim(optype), ''), '') AS op, count(*) AS n, "
            "max(overagency) AS agency, max(overlevel) AS level, "
            "count(*) FILTER (WHERE NOT coalesce(lat BETWEEN 40.4 AND 41.0 AND lng BETWEEN -74.3 AND -73.6, false)) AS unplaced "
            "FROM (SELECT *, CASE WHEN latitude ~ $1 THEN latitude::float8 END AS lat, "
            "CASE WHEN longitude ~ $1 THEN longitude::float8 END AS lng FROM facilitydb) f GROUP BY 1, 2, 3, 4", [num])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] facility counts unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The facilities database could not be read."})
    ag: dict = {}
    for r in rows:
        if r["abbr"] == "?":
            continue    # no agency on record: counted under "Every agency", never offered as one (its tile carries none)
        a = ag.setdefault(r["abbr"], {"abbr": r["abbr"], "name": r["agency"] or r["abbr"], "level": r["level"], "n": 0})
        a["n"] += int(r["n"]) - int(r["unplaced"])
    body = {"available": True,
            "rows": [[r["facdomain"], r["facgroup"], r["abbr"], r["op"], int(r["n"]) - int(r["unplaced"])] for r in rows],
            "agencies": sorted(ag.values(), key=lambda a: -a["n"]),
            "unplaced": sum(int(r["unplaced"]) for r in rows),
            "source": "NYC Facilities Database (City Planning, ji82-xba5)"}
    if rows:
        _layers["faccounts"] = body
    return body


@router.get("/facilities-find")   # not /facilities/find: /facilities/{domain} is declared first and would take it
async def facilities_find(q: str = ""):
    """Facilities by name for the map search: every word of q in the name, at most 8, with the point to fly to."""
    words = [w for w in re.split(r"\s+", (q or "").strip()) if w][:6]
    if not words or len(" ".join(words)) < 3:
        return {"available": True, "results": []}
    num = "^-?[0-9]+(\\.[0-9]+)?$"
    where = " AND ".join(f"facname ILIKE ${i + 2}" for i in range(len(words)))
    try:
        out = await PostgresModelAsync.select(
            "SELECT uid, facname, factype, address, boro, latitude, longitude FROM facilitydb "
            f"WHERE latitude ~ $1 AND longitude ~ $1 AND {where} ORDER BY length(facname), facname LIMIT 8",
            [num] + [f"%{w}%" for w in words])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] facility search unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "results": [], "reason": "The facilities database could not be read."})
    return {"available": True, "results": [
        {"uid": r["uid"], "name": r["facname"], "type": r["factype"], "address": r["address"], "boro": r["boro"],
         "lng": float(r["longitude"]), "lat": float(r["latitude"])} for r in rows]}


# ── City Council map (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 4): every council district's money and member ──
#
# One payload for the 51 districts, so the map can colour and rank them: this fiscal year's discretionary funding
# (modules/yourplace.DISCRETIONARY_BY_DISTRICT_SQL, the same terms as a resident's /my/place), the capital programme
# (capital_program_stats scope cc, the one owner of those figures), and the member (the ccmembers roster, as
# /my/place reads it). Each part degrades on its own and is named in `incomplete`.

def _add_award(part: dict | None, r: dict) -> dict:
    """A district's (or the citywide) awards and amount with one more grouped row added; the amount stays None only
    while every row's is None."""
    part = dict(part or {"awards": 0, "amount": None})
    part["awards"] += int(r["awards"] or 0)
    if r["amount"] is not None:
        part["amount"] = (part["amount"] or 0) + float(r["amount"])
    return part


@router.get("/council")
async def council_districts():
    if "council" in _layers:
        return _layers["council"]
    from modules import yourplace as yp
    failed, out = [], {str(i): {"id": str(i)} for i in range(1, 52)}
    fy, citywide = None, None
    try:
        res = await PostgresModelAsync.select(yp.DISCRETIONARY_BY_DISTRICT_SQL, [])
        for r in (res.get("rows", []) if isinstance(res, dict) else (res or [])):
            fy = r["fy"]
            cc = str(r["cc"] or "").strip()
            cc = str(int(cc)) if cc.isdigit() else None
            # ⚠ SUMMED, never overwritten: the SQL groups by the published string, so "07" and "7" are two rows of
            # district 7, and every non-district spelling (blank, a word) one more citywide row (review 2026-11-20 L19)
            if cc in out:
                out[cc]["discretionary"] = _add_award(out[cc].get("discretionary"), r)
            elif cc is None:
                citywide = _add_award(citywide, r)
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] council discretionary unavailable: %s", exc_str(exc))
        failed.append("discretionary")
    as_of = None
    try:
        res = await PostgresModelAsync.select(
            # the district pages' own two figures, in their words: "Projects in this district", "Planned commitments"
            "SELECT scope_id, projects, planned_usd, as_of_plan FROM capital_program_stats "
            "WHERE scope_type = 'cc'", [])
        for r in (res.get("rows", []) if isinstance(res, dict) else (res or [])):
            cc = str(r["scope_id"]).strip()
            if cc in out:
                out[cc]["capital"] = {"projects": int(r["projects"] or 0), "planned_usd": r["planned_usd"]}
                as_of = r["as_of_plan"]
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] council capital unavailable: %s", exc_str(exc))
        failed.append("capital")
    try:
        from routers.place import _member
        for cc in out:
            m = await _member(cc)
            if m:
                out[cc]["member"] = m["name"]
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] council members unavailable: %s", exc_str(exc))
        failed.append("members")
    if len(failed) == 3:
        return _unavailable({"available": False, "reason": "The council districts' figures could not be read."})
    body = {"available": True, "fiscal_year": fy, "capital_as_of": str(as_of) if as_of else None,
            "districts": list(out.values()), "citywide_discretionary": citywide, "incomplete": failed or None,
            "sources": {"discretionary": "NYC Council: Discretionary Funding (council_discretionary_public)",
                        "capital": "Capital Commitment Plan (capital_program_stats, by council district)",
                        "members": "NYC Council members (ccmembers)"}}
    if failed:
        return JSONResponse(content=body, headers={"Cache-Control": "no-store"})
    _layers["council"] = body
    return body


@router.get("/council/{cc}")
async def council_district(cc: str):
    """One district's discretionary funding this fiscal year: its total and the organizations that got the most."""
    if not re.match(r"^[0-9]{1,2}$", cc or "") or not 1 <= int(cc) <= 51:
        return {"available": False, "reason": "Unknown council district."}
    from modules import yourplace as yp
    try:
        res = await PostgresModelAsync.select(yp.DISCRETIONARY_SQL, [str(int(cc))])
        rows = res.get("rows", []) if isinstance(res, dict) else (res or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] council district %s discretionary unavailable: %s", cc, exc_str(exc))
        return _unavailable({"available": False, "reason": "This district's discretionary funding could not be read."})
    return {"available": True, "cc": str(int(cc)), "discretionary": yp.discretionary(rows, limit=8)}


# ── Buildings & Lots map (owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 5): exact counts for any filter ──────────
#
# The map draws every lot from monthly tiles (maptiles.OVERLAYS["lotfacts"], from Databook's PLUTO copy) and thins
# them when zoomed out; these counts read the SAME copy (modules/buildingcopies), so "Showing N lots, U homes" is
# exact for any filter, city-wide or in view. Every value reaches DuckDB as a parameter; the copy holds every
# column as text, so each is cast where it is compared.

_lotstats: TTLCache = TTLCache(maxsize=512, ttl=3600)
LOT_OWNERS = {"C": "C", "M": "M", "O": "O", "P": "P", "X": "X", "U": None}   # U: not recorded (usually private)


def _num_sql(col: str) -> str:
    return f"TRY_CAST(nullif(trim({col}), '') AS DOUBLE)"


# ⚠⚠ THE COUNTS READ A TYPED, SORTED COPY OF THE COPY (performance #1388, measured on prod 2026-11-21). The PLUTO
# copy is all text and sorted on bbl, so every count cast every row and read all 697 row groups: 0.27-0.39 s per new
# in-view box, each holding a DuckDB pool thread, and the cache is keyed on the exact box, so a pan never hits it.
# `_typed_lots()` writes the columns these counts read, cast ONCE (the same casts) and sorted by latitude in small
# row groups, so a box prunes to a few groups: 0.016 s mean against 0.166 s over 60 random filters, 0 differing.
# Built on first use (~1 s, 17 MB under the temp dir) and again whenever the copy's file changes (monthly).
# Nothing new is kept in the api's memory. test_lot_counts_typed_copy.py.
_TYPED_LOTS = {"sig": None, "path": None}
_TYPED_LOTS_LOCK = __import__("threading").Lock()


def _typed_lots() -> str:
    """The typed, latitude-sorted lot file for the current PLUTO copy (sync, inside the DuckDB pool)."""
    import os
    import tempfile

    import duckdb

    from modules import buildingcopies as bc
    src = bc.copy_file("pluto")
    st = os.stat(src)
    sig = (src, st.st_mtime_ns, st.st_size)
    with _TYPED_LOTS_LOCK:
        if _TYPED_LOTS["sig"] == sig and _TYPED_LOTS["path"] and os.path.exists(_TYPED_LOTS["path"]):
            return _TYPED_LOTS["path"]
        path = os.path.join(tempfile.gettempdir(), f"lotstats-{st.st_mtime_ns}-{st.st_size}.parquet")
        tmp = path + ".part"
        con = duckdb.connect()
        try:
            con.execute(
                f"COPY (SELECT {_num_sql('longitude')} AS lon, {_num_sql('latitude')} AS lat, "
                f"{_num_sql('unitsres')} AS units, {_num_sql('bldgarea')} AS area, {_num_sql('yearbuilt')} AS year, "
                f"{_num_sql('numfloors')} AS floors, ltrim(trim(landuse), '0') AS lu, ownertype, "
                f"left(zonedist1, 1) AS zone1, version "
                f"FROM read_parquet(?) WHERE latitude IS NOT NULL ORDER BY lat, lon) "
                f"TO '{tmp}' (FORMAT PARQUET, ROW_GROUP_SIZE 8192)", [src])
        finally:
            con.close()
        os.replace(tmp, path)
        old = _TYPED_LOTS["path"]
        _TYPED_LOTS.update(sig=sig, path=path)
        if old and old != path and os.path.exists(old):
            os.remove(old)
        return path


def _lots_stats(where: str, params: list) -> dict:
    import duckdb

    path = _typed_lots()
    con = duckdb.connect()
    try:
        row = con.execute(
            f"SELECT count(*), sum(units), sum(area), max(version) FROM read_parquet(?) WHERE {where}",
            [path] + params).fetchone()
    finally:
        con.close()
    return {"lots": int(row[0] or 0), "units": int(row[1] or 0), "area": int(row[2] or 0), "pluto_version": row[3]}


_COORD = r"-?[0-9]{1,3}(\.[0-9]{1,8})?"


def _bbox(bbox: str) -> list | None:
    """west,south,east,north as four numbers, or None. ⚠ Each part is ONE number: the old pattern let "1.2.3" through
    to float(), a 500 (review 2026-11-20 L12)."""
    if not re.fullmatch(f"{_COORD}(,{_COORD}){{3}}", bbox or ""):
        return None
    return [float(x) for x in bbox.split(",")]


@router.get("/lots/stats")
async def lots_stats(lu: str = "", ymin: int | None = None, ymax: int | None = None, fmin: float | None = None,
                     umin: int | None = None, owner: str = "", zone: str = "", bbox: str = ""):
    """How many lots, homes (residential units) and square feet of building match a filter, from the PLUTO copy:
    lu (land use codes, comma-separated), ymin/ymax (year built), fmin (floors), umin (homes), owner (C, M, O, P,
    X, U for not recorded), zone (the zoning district's first letter), bbox (west,south,east,north: in view)."""
    from modules.duckpool import to_duckdb_thread
    # Column names are _typed_lots()'s (only lots with a latitude are in it): the same casts, done once.
    where, params = ["true"], []
    lus = [x for x in lu.split(",") if re.fullmatch(r"[0-9]{1,2}", x)]
    if lus:
        where.append(f"lu IN ({', '.join('?' for _ in lus)})")
        params += [x.lstrip("0") for x in lus]
    if ymin is not None:
        where.append("year >= ?"); params.append(ymin)
    if ymax is not None:
        where.append("year BETWEEN 1600 AND ?"); params.append(ymax)
    if fmin is not None:
        where.append("floors >= ?"); params.append(fmin)
    if umin is not None:
        where.append("units >= ?"); params.append(umin)
    owners = [x for x in owner.split(",") if x in LOT_OWNERS]
    if owners:
        named = [LOT_OWNERS[x] for x in owners if LOT_OWNERS[x]]
        parts = []
        if named:
            parts.append(f"ownertype IN ({', '.join('?' for _ in named)})"); params += named
        if "U" in owners:
            parts.append("nullif(trim(ownertype), '') IS NULL")
        where.append("(" + " OR ".join(parts) + ")")
    if re.fullmatch(r"[A-Z]", zone or ""):
        where.append("zone1 = ?"); params.append(zone)
    box = _bbox(bbox)
    if box:
        where.append("lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?")
        params += [box[0], box[2], box[1], box[3]]
    key = (" AND ".join(where), tuple(params))
    if key in _lotstats:
        return _lotstats[key]
    try:
        out = await to_duckdb_thread(_lots_stats, key[0], list(params))
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] lot counts unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The lot data (PLUTO) could not be read."})
    body = {"available": True, **out, "source": "DCP: PLUTO (Databook's copy)"}
    _lotstats[key] = body
    return body


# ── the Schools map (/maps/schools; owner, 2026-11-19; schoolfigures "The Schools map") ─────────────

_schools: TTLCache = TTLCache(maxsize=2, ttl=6 * 3600)   # SCA's report changes a few times a year


def _int(v):
    try:
        return int(round(float(str(v).strip())))
    except (TypeError, ValueError):
        return None


def school_buildings(rows: list, charter_rows: list) -> dict:
    """The map's payload from `schoolfigures.map_rows_sql` and `charter_sql` rows: a point per placed
    building with its schools, the unplaced buildings named, and the charter schools SCA's report does
    not hold. Pure, so the grouping is tested without a database."""
    from modules import scamap, schoolfigures as sf
    by_bldg, in_report = {}, set()
    for r in rows:
        b = by_bldg.setdefault(r["bldg"], {
            "bldg": r["bldg"], "name": r["bldg_name"], "district": _int(r["district"]),
            "enroll": _int(r["b_enroll"]), "capacity": _int(r["b_cap"]), "util": _int(r["b_util"]),
            "band": sf.util_band(r["b_util"]), "address": r.get("address"),
            "pt": scamap.point(r.get("lng"), r.get("lat")), "schools": [], "students": 0, "levels": set()})
        in_report.add(r["org"])
        if r["o_enroll"] is None and not r.get("category"):
            continue    # a service sharing the building (CBO, health centre, food services), not a school
        if r["o_enroll"] is not None:
            b["students"] += int(r["o_enroll"])
        if r.get("category"):
            b["levels"].add(r["category"])
        b["schools"].append({"code": r["org"], "name": r.get("location_name") or r["org_name"],
                             "level": r.get("category"), "grades": r.get("grades"), "managed": r.get("managed"),
                             "enroll": _int(r["o_enroll"]), "capacity": _int(r["o_cap"]), "util": _int(r["o_util"])})
    feats, unplaced = [], []
    for b in by_bldg.values():
        pt = b.pop("pt")
        b["levels"] = sorted(b["levels"])
        if not pt:
            unplaced.append({k: b[k] for k in ("bldg", "name", "district", "students")})
            continue
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(pt)}, "properties": b})
    charters, charter_unplaced, charter_year = [], 0, None
    for r in charter_rows:
        charter_year = charter_year or sf.school_year(r.get("report_year") or r.get("fiscal_year"))
        if r["code"] in in_report:
            continue    # a charter school in a DOE building is in SCA's report, with its building
        pt = scamap.point(r.get("lng"), r.get("lat"))
        if not pt:
            charter_unplaced += 1
            continue
        charters.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(pt)},
                         "properties": {"code": r["code"], "name": r["name"], "level": r.get("category"),
                                        "grades": r.get("grades"), "address": r.get("address"),
                                        "district": _int(r.get("district"))}})
    return {"type": "FeatureCollection", "features": feats,
            "counts": {"buildings": len(by_bldg), "placed": len(feats),
                       "students": sum(b["students"] for b in by_bldg.values()),
                       "students_placed": sum(f["properties"]["students"] for f in feats),
                       "schools": sum(len(b["schools"]) for b in by_bldg.values())},
            "unplaced": unplaced,
            "bands": {k: v[0] for k, v in sf.UTIL_BANDS.items()},
            "charter": {"type": "FeatureCollection", "features": charters, "unplaced": charter_unplaced,
                        "school_year": charter_year}}


@router.get("/schools")
async def schools_map():
    """Every building in SCA's newest enrolment report with its schools, students and utilisation, and
    the charter schools outside it (the school register's: modules/schoolregister)."""
    from modules import schoolfigures as sf
    if "all" in _schools:
        return _schools["all"]
    try:
        out = await PostgresModelAsync.select(sf.map_rows_sql(), [])
        rows = out.get("rows", []) if isinstance(out, dict) else (out or [])
        cout = await PostgresModelAsync.select(sf.charter_sql(), [])
        crows = cout.get("rows", []) if isinstance(cout, dict) else (cout or [])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] schools unavailable: %s", exc_str(exc))
        return _unavailable({"type": "FeatureCollection", "features": [], "available": False,
                             "reason": "The School Construction Authority's enrolment report could not be read."})
    body = {"available": True, "as_of": rows[0]["as_of"] if rows else None, **school_buildings(rows, crows),
            "source": "NYC School Construction Authority: Enrollment, Capacity and Utilization Report (Target), "
                      "placed by building code; charter schools from Databook's school register (DOE School Quality "
                      "Reports dnpx-dfnc, placed by DCP's Facilities Database ji82-xba5)"}
    if body["features"]:
        _schools["all"] = body
    return body


# ── the Public safety map (/maps/public-safety; owner, 2026-11-19): complaints by precinct ─────────────────────
#
# From the district pages' own daily copies (opendata "nypd-complaints", "hate-crimes"), so a precinct's count
# here is the precinct page's. ⚠ NYPD's complaint file is YEAR TO DATE (emptied each January) and published
# quarterly: the period is the file's own first and last report dates, always stated. Hate crimes run from 2019
# in their file; only the complaints' year is counted, so the two describe one period.

_safety: TTLCache = TTLCache(maxsize=2, ttl=6 * 3600)
SAFETY_CATEGORIES = {"FELONY": "fel", "MISDEMEANOR": "mis", "VIOLATION": "vio"}


def _precinct_counts() -> dict:
    import duckdb

    from modules import opendata
    comp, hate = opendata.copy_file("nypd-complaints"), opendata.copy_file("hate-crimes")
    con = duckdb.connect()
    try:
        rows = con.execute(
            "SELECT ltrim(trim(addr_pct_cd), '0') AS pct, law_cat_cd, count(*) FROM read_parquet(?) "
            "WHERE nullif(trim(addr_pct_cd), '') IS NOT NULL GROUP BY 1, 2", [comp]).fetchall()
        lo, hi, unplaced = con.execute(
            "SELECT min(left(rpt_dt, 10)), max(left(rpt_dt, 10)), "
            "count(*) FILTER (WHERE nullif(trim(addr_pct_cd), '') IS NULL) FROM read_parquet(?)", [comp]).fetchone()
        hrows = con.execute(
            "SELECT ltrim(trim(complaint_precinct_code), '0') AS pct, count(*) FROM read_parquet(?) "
            "WHERE left(record_create_date, 4) = ? AND nullif(trim(complaint_precinct_code), '') IS NOT NULL GROUP BY 1",
            [hate, (lo or "")[:4]]).fetchall()
        hhi = con.execute("SELECT max(left(record_create_date, 10)) FROM read_parquet(?) WHERE left(record_create_date, 4) = ?",
                          [hate, (lo or "")[:4]]).fetchone()[0]
    finally:
        con.close()
    out = {}
    for pct, cat, n in rows:
        p = out.setdefault(pct, {"n": 0, "fel": 0, "mis": 0, "vio": 0, "hate": 0})
        p["n"] += n
        if SAFETY_CATEGORIES.get(cat):
            p[SAFETY_CATEGORIES[cat]] += n
    for pct, n in hrows:
        out.setdefault(pct, {"n": 0, "fel": 0, "mis": 0, "vio": 0, "hate": 0})["hate"] = n
    return {"precincts": out, "period": {"from": lo, "to": hi}, "hate_to": hhi, "no_precinct": int(unplaced or 0),
            "totals": {k: sum(p[k] for p in out.values()) for k in ("n", "fel", "mis", "vio", "hate")}}


@router.get("/safety/precincts")
async def safety_precincts():
    """NYPD complaints so far this year by precinct and law category (felony, misdemeanour, violation), and
    hate crimes for the same year, from Databook's copies; the period is the file's own."""
    from modules.duckpool import to_duckdb_thread
    if "all" in _safety:
        return _safety["all"]
    try:
        out = await to_duckdb_thread(_precinct_counts)
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] safety precinct counts unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "NYPD's complaint data could not be read."})
    body = {"available": True, **out,
            "source": "NYPD: Complaint Data Current, year to date (5uac-w243), and NYPD Hate Crimes (bqiq-cu78), "
                      "from Databook's daily copies"}
    if out["precincts"]:
        _safety["all"] = body
    return body



# ── the Housing & Development map's citywide totals (owner, 2026-11-19) ─────────────────────────────────────────
#
# From Databook's copy of City Planning's Housing Database (buildingcopies "housingdb"), with the page's own
# filter, rule for rule (maps/housing-development.blade.php filter()): kinds of job, one status, net homes (at
# least N, or "removes homes"), completed since a year. A project the tiles cannot place still counts here;
# `placed` says how many the map draws.

_housing: TTLCache = TTLCache(maxsize=256, ttl=6 * 3600)
HOUSING_TYPES = ("New Building", "Alteration", "Demolition")


def _housing_stats(where: str, params: list) -> dict:
    import duckdb

    from modules import buildingcopies as bc
    con = duckdb.connect()
    try:
        u = "TRY_CAST(classanet AS DOUBLE)"
        row = con.execute(
            f"SELECT count(*), coalesce(sum(CASE WHEN {u} > 0 THEN {u} END), 0), "
            f"coalesce(-sum(CASE WHEN {u} < 0 THEN {u} END), 0), "
            f"count(*) FILTER (WHERE TRY_CAST(latitude AS DOUBLE) BETWEEN 40.4 AND 41.0) "
            f"FROM read_parquet(?) WHERE {where}", [bc.copy_file("housingdb")] + params).fetchone()
    finally:
        con.close()
    return {"projects": int(row[0] or 0), "added": int(row[1] or 0), "removed": int(row[2] or 0), "placed": int(row[3] or 0)}


@router.get("/housing/stats")
async def housing_stats(types: str | None = None, status: str = "", units: str = "", since: int | None = None):
    """Citywide: how many Housing Database projects match the map's filter, the homes they add and remove.
    types: comma-separated kinds of job; status: one job status as the database writes it; units: N (adds at
    least N) or -1 (removes homes); since: completed in or after that year."""
    from modules.duckpool import to_duckdb_thread
    # ⚠ ABSENT is every kind; PRESENT AND EMPTY (`types=`, the page with nothing ticked) is none: the empty string fell
    # back to every kind, so the map drew nothing and the text gave the citywide total (review 2026-11-20 L11)
    picked = list(HOUSING_TYPES) if types is None else [t for t in types.split(",") if t in HOUSING_TYPES]
    if not picked:
        return {"available": True, "projects": 0, "added": 0, "removed": 0, "placed": 0}
    where, params = [f"job_type IN ({', '.join('?' for _ in picked)})"], list(picked)
    if status:
        where.append("job_status = ?"); params.append(status)
    if units == "-1":
        where.append("coalesce(TRY_CAST(classanet AS DOUBLE), 0) < 0")
    elif re.fullmatch(r"[0-9]{1,5}", units or ""):
        where.append("coalesce(TRY_CAST(classanet AS DOUBLE), 0) >= ?"); params.append(int(units))
    if since:
        where.append("coalesce(TRY_CAST(compltyear AS INTEGER), 0) >= ?"); params.append(int(since))
    key = (" AND ".join(where), tuple(params))
    if key in _housing:
        return _housing[key]
    try:
        out = await to_duckdb_thread(_housing_stats, key[0], list(params))
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] housing totals unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The Housing Database copy could not be read."})
    body = {"available": True, **out, "source": "City Planning: Housing Database, project level (br6q-ssj3), Databook's copy"}
    _housing[key] = body
    return body


# ── DOB permits on the same map (owner, 2026-11-20): what a permit is, and its period, are modules/dobpermits' ──
#
# The page's own filter, rule for rule (housing-development.blade.php permitFilter()): kinds of job, and "only jobs
# that change the number of homes". The tiles are built from the same copy with the same window, so the dots and
# these totals are the same jobs.

_permits: TTLCache = TTLCache(maxsize=64, ttl=6 * 3600)


def _permits_stats(kinds: list, homes: bool) -> dict:
    import duckdb

    from modules import buildingcopies as bc
    from modules import dobpermits as dp
    path = bc.copy_file("dobjobs")
    con = duckdb.connect()
    try:
        since, to = dp.window(con, path)
        extra = " AND net <> 0" if homes else ""
        summed = f"kind IN ({', '.join(repr(k) for k in dp.SUMMED)})"
        row = con.execute(
            f"SELECT count(*), coalesce(sum(CASE WHEN {summed} AND net > 0 THEN net END), 0), "
            f"coalesce(-sum(CASE WHEN {summed} AND net < 0 THEN net END), 0), "
            "count(*) FILTER (WHERE TRY_CAST(latitude AS DOUBLE) BETWEEN 40.4 AND 41.0 AND TRY_CAST(longitude AS DOUBLE) BETWEEN -74.3 AND -73.6) "
            f"FROM ({dp.jobs_sql()}) WHERE kind IN ({', '.join('?' for _ in kinds)}){extra}",
            [path, since, to] + kinds).fetchone()
    finally:
        con.close()
    return {"jobs": int(row[0] or 0), "added": int(row[1] or 0), "removed": int(row[2] or 0), "placed": int(row[3] or 0),
            "since": since, "to": to}


@router.get("/permits/stats")
async def permits_stats(kinds: str | None = None, homes: int = 0):
    """Citywide: how many DOB NOW jobs had their first permit in the map's twelve months (`since` exclusive, `to`
    inclusive), and the homes the new buildings and demolitions among them add and remove (never an alteration's:
    modules/dobpermits.SUMMED). kinds: comma-separated nb, alt, dm; homes=1: only jobs whose filing changes the
    number of homes."""
    from modules import dobpermits as dp
    from modules.duckpool import to_duckdb_thread
    # absent is every kind, `kinds=` none: the housing totals' rule (review 2026-11-20 L11)
    picked = list(dp.KINDS) if kinds is None else [k for k in kinds.split(",") if k in dp.KINDS]
    if not picked:
        return {"available": True, "jobs": 0, "added": 0, "removed": 0, "placed": 0}
    key = (tuple(sorted(picked)), bool(homes))
    if key in _permits:
        return _permits[key]
    try:
        out = await to_duckdb_thread(_permits_stats, list(key[0]), key[1])
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] permit totals unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The DOB job filings copy could not be read."})
    body = {"available": True, **out, "source": "DOB NOW: Build – Job Application Filings (w9ak-ipjd), Databook's copy"}
    _permits[key] = body
    return body


# ── Hurricane evacuation centres on the Flood & resilience map (owner, 2026-11-20; docs/FLOOD-MAP-PLAN.md) ───────
#
# All 60 of NYC Emergency Management's centres, from Databook's copy (buildingcopies "evaccentres", monthly), so the
# map can name the nearest centre to ANY point, not only to the ones in the tiles on screen.

_centres: TTLCache = TTLCache(maxsize=1, ttl=6 * 3600)


def _flood_centres() -> list:
    import duckdb

    from modules import buildingcopies as bc
    con = duckdb.connect()
    try:
        rows = con.execute(
            "SELECT bldg_name, bldg_add, city, accessible, bin, bbl, TRY_CAST(latitude AS DOUBLE), TRY_CAST(longitude AS DOUBLE) "
            "FROM read_parquet(?) ORDER BY bldg_name", [bc.copy_file("evaccentres")]).fetchall()
    finally:
        con.close()
    return [{"name": r[0], "address": r[1], "city": r[2], "accessible": r[3] == "Y", "bin": r[4], "bbl": r[5],
             "lat": r[6], "lng": r[7]} for r in rows if r[6] is not None and r[7] is not None]


@router.get("/flood/centres")
async def flood_centres():
    """Every hurricane evacuation centre with its location (NYCEM, p5md-weyf, Databook's monthly copy)."""
    from modules.duckpool import to_duckdb_thread
    if "all" in _centres:
        return _centres["all"]
    try:
        centres = await to_duckdb_thread(_flood_centres)
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] evacuation centres unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The evacuation centres copy could not be read."})
    if not centres:
        logger.error("[map] evacuation centres: the copy holds none")
        return _unavailable({"available": False, "reason": "The evacuation centres copy holds no centre."})
    body = {"available": True, "centres": centres,
            "source": "NYC Emergency Management: Hurricane Evacuation Centers (p5md-weyf), Databook's copy"}
    _centres["all"] = body
    return body


# ── City flood-resilience projects on the Flood & resilience map (owner, 2026-11-20; modules/floodspend) ─────────
#
# OMB's newest Climate Budgeting edition, stored with each project's spine location by build_flood_projects.py
# (monthly, after the copies): read here, never joined per request. One entry per PROJECT, its planned amounts by
# fiscal year as OMB published them (THOUSANDS of dollars), its rating(s) and tracking categories. The totals are PER
# RATING only: an "Aligned Component" project's whole amount is not flood spending (floodspend's note).

_floodprojects: TTLCache = TTLCache(maxsize=1, ttl=6 * 3600)


def _flood_projects() -> dict:
    import duckdb

    from modules import buildingcopies as bc
    con = duckdb.connect()
    try:
        path = bc.copy_file("flood_projects")
        meta = con.execute("SELECT max(edition), max(financial_plan), count(*) FROM read_parquet(?)", [path]).fetchone()
        rows = con.execute(
            "SELECT project_id, any_value(agency_key), any_value(fms_id), any_value(description), any_value(agency), "
            "list(DISTINCT rating ORDER BY rating), list(DISTINCT category ORDER BY category) FILTER (WHERE category IS NOT NULL), "
            "list({'fy': fiscal_year, 'k': amount_thousands, 'r': rating}), any_value(in_spine), any_value(lat), any_value(lng) "
            "FROM read_parquet(?) GROUP BY project_id ORDER BY project_id", [path]).fetchall()
    finally:
        con.close()
    projects = []
    for r in rows:
        years: dict = {}
        by_rating: dict = {}
        for x in r[7]:
            years[x["fy"]] = round(years.get(x["fy"], 0.0) + (x["k"] or 0.0), 3)
            by_rating[x["r"]] = round(by_rating.get(x["r"], 0.0) + (x["k"] or 0.0), 3)
        projects.append({"id": r[0], "agency_key": r[1], "fms_id": r[2], "description": r[3], "agency": r[4],
                         "ratings": r[5], "categories": r[6] or [], "years": dict(sorted(years.items())),
                         "by_rating": by_rating,
                         "in_spine": bool(r[8]), "lat": r[9], "lng": r[10]})
    return {"edition": meta[0], "financial_plan": meta[1], "projects": projects}


def _flood_summary(projects: list) -> list:
    """Per rating: the projects holding it (a project with two ratings counts under each), how many are located, and
    the planned thousands of the rows carrying THAT rating only. Never summed across ratings."""
    from modules import floodspend as fs
    out = []
    for rating in fs.RATINGS:
        ps = [p for p in projects if rating in p["ratings"]]
        out.append({"rating": rating, "projects": len(ps), "located": sum(1 for p in ps if p["lat"] is not None),
                    "planned_thousands": round(sum(p["by_rating"].get(rating, 0.0) for p in ps), 3)})
    return out


@router.get("/flood/projects")
async def flood_projects(format: str = "json"):
    """The capital projects OMB's Climate Budgeting rates for flood resilience (Aligned, Aligned Component, Special
    Projects), newest edition, each with its planned amounts by fiscal year in THOUSANDS of dollars and its location
    when the capital spine has one. format=csv: the same projects, one row each, for download."""
    from modules.duckpool import to_duckdb_thread
    body = _floodprojects.get("all")
    if body is None:
        try:
            data = await to_duckdb_thread(_flood_projects)
        except Exception as exc:  # noqa: BLE001
            logger.error("[map] flood projects unavailable: %s", exc_str(exc))
            return _unavailable({"available": False, "reason": "The flood-resilience projects could not be read."})
        if not data["projects"]:
            logger.error("[map] flood projects: the stored file holds none")
            return _unavailable({"available": False, "reason": "The flood-resilience projects file holds no project."})
        body = {"available": True, **data, "by_rating": _flood_summary(data["projects"]), "unit": "thousands of dollars",
                "source": "OMB: NYC Climate Budgeting Report, Climate Alignment Assessment (c99a-c5ux), Databook's copy"}
        _floodprojects["all"] = body
    if format == "csv":
        import csv
        import io

        from fastapi.responses import Response
        years = sorted({y for p in body["projects"] for y in p["years"]})
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["project_id", "agency", "description", "ratings", "categories", "located"]
                   + [f"FY{y} planned ($ thousands)" for y in years])
        for p in body["projects"]:
            w.writerow([p["id"], p["agency"] or p["agency_key"], p["description"], "; ".join(p["ratings"]),
                        "; ".join(p["categories"]), "yes" if p["lat"] is not None else "no"]
                       + [p["years"].get(y, "") for y in years])
        return Response(content=buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="flood-resilience-projects-{body["edition"]}.csv"'})
    return body


@router.get("/flood/projects/{canon}")
async def flood_project(canon: str):
    """One capital project's flood-resilience rating, by its spine id (agency_key + fms_id, as its page's address
    has it): {rated: false} when OMB's newest edition does not rate it for flood resilience. Read by the capital
    project page, which then says so and links to the Flood & resilience map."""
    canon = (canon or "").strip().upper()
    if not re.fullmatch(r"[0-9A-Z]{3}[0-9A-Z .&'/-]{1,40}", canon):
        return JSONResponse(status_code=404, content={"rated": False, "reason": "not a capital project id"})
    body = await flood_projects()
    if not isinstance(body, dict):
        return body                                    # the 503 from flood_projects, as is
    hit = next((p for p in body["projects"] if (p["agency_key"] + p["fms_id"]).upper() == canon), None)
    if not hit:
        return {"rated": False, "edition": body["edition"]}
    return {"rated": True, "edition": body["edition"], "financial_plan": body["financial_plan"], "id": hit["id"],
            "ratings": hit["ratings"], "categories": hit["categories"], "located": hit["lat"] is not None}


# ── Landlord portfolios on the Buildings & Lots map (owner, 2026-11-19: "a view of Buildings & Lots") ──────────
#
# The way in by name: PLUTO's owner names in Databook's copy, grouped by the name exactly as the tax records spell
# it. ⚠ A NAME IS NOT AN OWNER (CLAUDE.md, vendor names): two owners can share a spelling and one owner spells
# itself many ways, so a name group is labelled as the tax records' name, never as a landlord. The landlord
# PORTFOLIO is NYCDB's (HPD registrations), read through /get/owner/{bbl}; the page draws that when it exists.

_ownernames: TTLCache = TTLCache(maxsize=512, ttl=6 * 3600)
OWNER_LOT_CAP = 2_000


def _owners_find(q: str) -> list:
    import duckdb

    from modules import buildingcopies as bc
    con = duckdb.connect()
    try:
        rows = con.execute(
            "SELECT ownername, count(*) AS lots, sum(coalesce(TRY_CAST(unitsres AS DOUBLE), 0)) AS units, "
            # a residential lot first: NYCDB's portfolios are HPD registrations (homes)
            "arg_max(bbl, coalesce(TRY_CAST(unitsres AS DOUBLE), 0)) AS bbl "
            "FROM read_parquet(?) WHERE ownername ILIKE ? GROUP BY ownername ORDER BY lots DESC LIMIT 8",
            [bc.copy_file("pluto"), f"%{q}%"]).fetchall()
    finally:
        con.close()
    return [{"name": r[0], "lots": int(r[1]), "units": int(r[2] or 0), "bbl": r[3]} for r in rows]


@router.get("/owners/find")
async def owners_find(q: str = ""):
    """Owner names in PLUTO containing `q` (3+ characters), most lots first: the name as the tax records spell
    it, its lots and homes, and one of its lots (the most homes) to reach its landlord portfolio through."""
    from modules.duckpool import to_duckdb_thread
    q = re.sub(r"\s+", " ", (q or "")).strip()
    if len(q) < 3:
        return {"available": True, "results": []}
    key = q.upper()
    if key in _ownernames:
        return _ownernames[key]
    try:
        res = await to_duckdb_thread(_owners_find, q)
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] owner names unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The lot data (PLUTO) could not be read."})
    body = {"available": True, "results": res, "source": "DCP: PLUTO (Databook's copy): owner names as the tax records spell them"}
    _ownernames[key] = body
    return body


def _owner_lots(name: str) -> dict:
    import duckdb

    from modules import buildingcopies as bc
    con = duckdb.connect()
    try:
        path = bc.copy_file("pluto")
        rows = con.execute(
            "SELECT bbl, address, TRY_CAST(unitsres AS DOUBLE), TRY_CAST(latitude AS DOUBLE), TRY_CAST(longitude AS DOUBLE) "
            "FROM read_parquet(?) WHERE ownername = ? ORDER BY TRY_CAST(unitsres AS DOUBLE) DESC NULLS LAST LIMIT ?",
            [path, name, OWNER_LOT_CAP + 1]).fetchall()
        # the name group's own totals over EVERY lot: the page summed the capped list as the group's homes (review
        # 2026-11-20 L16). Counted on /owners/find's terms, so the two never disagree.
        total = con.execute(
            "SELECT count(*), sum(coalesce(TRY_CAST(unitsres AS DOUBLE), 0)) FROM read_parquet(?) WHERE ownername = ?",
            [path, name]).fetchone() if len(rows) > OWNER_LOT_CAP else (len(rows), sum(r[2] or 0 for r in rows))
    finally:
        con.close()
    lots = [{"bbl": r[0], "address": r[1], "units": int(r[2] or 0), "lat": r[3], "lng": r[4]} for r in rows[:OWNER_LOT_CAP]]
    return {"lots": lots, "capped": len(rows) > OWNER_LOT_CAP,
            "lots_total": int(total[0] or 0), "units_total": int(total[1] or 0)}


@router.get("/owners/lots")
async def owner_lots(name: str = ""):
    """Every lot whose PLUTO owner name is exactly `name` (most homes first, up to OWNER_LOT_CAP, `capped` says
    when there are more), each with its point: the name group a search picked."""
    from modules.duckpool import to_duckdb_thread
    name = (name or "").strip()
    if not name or len(name) > 200:
        return {"available": True, "lots": [], "capped": False}
    key = "lots:" + name
    if key in _ownernames:
        return _ownernames[key]
    try:
        out = await to_duckdb_thread(_owner_lots, name)
    except Exception as exc:  # noqa: BLE001
        logger.error("[map] owner lots unavailable: %s", exc_str(exc))
        return _unavailable({"available": False, "reason": "The lot data (PLUTO) could not be read."})
    body = {"available": True, "name": name, **out, "source": "DCP: PLUTO (Databook's copy)"}
    _ownernames[key] = body
    return body
