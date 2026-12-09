"""Building profiles: map convergence Phase 2 (docs/MAP-CONVERGENCE-PLAN.md).

One payload per building for Databook's `/building/{bin}` page, assembled
server-side from the same sources the map's page reads, so the map's
`/building/*` can later redirect here:

- **Databook's own copies of PLUTO and the building footprints**
  (modules/buildingcopies, refresh_building_copies.py, monthly from NYC Open
  Data): BIN -> lot, height, year built; lot, zoning, ownership, units, FAR and
  the districts the lot sits in. Owner decision 2026-10-01 (option C): not the
  map's PostGIS, so databook.nyc does not depend on the map's database.
- **api2 / NYCDB** (`NYCDB_API_URL`, the nycdb-api container on Databook's own
  network): the housing datasets (modules/buildingdatasets), registered owner,
  owner portfolio, managing agent and management portfolio, corporate record,
  violation metrics.
- **NYC Open Data**: the zoned elementary and high school, by point-in-polygon.

⚠ EVERY PART DEGRADES ON ITS OWN. CI's empty stack has no map and no api2, and
either can be down in prod: a part that cannot be read is `None` with a reason,
never a 500 and never an empty list posing as "no records".
⚠ The map's copy names PLUTO's district columns `"community board"` and
`"council district"` (with a SPACE) and the map reads `communityboard`, which does
not exist, so its Community District and Council links never rendered. NYC Open
Data's own names are `cd` and `council`, which is what the copies keep.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re

import aiohttp
import duckdb
from cachetools import TTLCache
from fastapi import APIRouter, HTTPException, Response

from modules import buildingcopies as bc
from modules import buildingdatasets as bd
from modules import opendata
from modules import vendorids
from modules.duckpool import to_duckdb_thread
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/get/building", tags=["Buildings"])

_NYCDB = os.getenv("NYCDB_API_URL", "http://nycdb-api:8000").rstrip("/")
_SODA = "https://data.cityofnewyork.us/resource"
_TIMEOUT = aiohttp.ClientTimeout(total=8, connect=3)
_session: aiohttp.ClientSession | None = None
_profiles: TTLCache = TTLCache(maxsize=2000, ttl=3600)
_failed: TTLCache = TTLCache(maxsize=2000, ttl=60)

# (PLUTO column, district type, label). Databook profiles cd/cc/sd itself; the rest
# link to the map until Phase 3 brings those district types here.
_BOUNDARIES = (
    ("cd", "cd", "Community District"),
    ("council", "cc", "City Council District"),
    ("schooldist", "sd", "School District"),
    ("policeprct", "pp", "Police Precinct"),
    # ⚠ A fire COMPANY ('E007'), not a fire BATTALION (the `fb` boundary set, '46'): its own type, so
    # nothing links it to a battalion's page (2026-11-12).
    ("firecomp", "fc", "Fire Company"),
    ("healthcenterdistrict", "hc", "Health Center District"),
    ("sanitdistrict", "dsny", "Sanitation District"),
    ("zipcode", "zipcode", "ZIP Code"),
)
_BORO_DIGIT = {"MN": "1", "BX": "2", "BK": "3", "QN": "4", "SI": "5"}


def _boundary_id(t: str, pl: dict, col: str) -> str:
    """A boundary's id as its district page keys it (api/seed/district_types.json). PLUTO stores a
    sanitation district as a number within its borough ('1' in MN); the page's id is the 3-digit
    borough+district code ('101')."""
    v = re.sub(r"\.0+$", "", str(pl.get(col)))
    if t == "dsny" and v.isdigit() and _BORO_DIGIT.get(str(pl.get("borough") or "")):
        return _BORO_DIGIT[str(pl["borough"])] + v.zfill(2)
    return v


# The map's school-zone lookups (src/lib/schoolZones.ts), unchanged.
_SCHOOL_ZONES = (
    ("cmjf-yawu", "Zoned elementary school", (("dbn", "School (DBN)"), ("schooldist", "School district"),
                                             ("zoned_dist", "Zone")), "dbn", None),
    ("ruu9-egea", "Zoned high school", (("sch_name", "School"), ("dbn", "DBN"), ("zoned_dist", "Zone")),
     "dbn", "sch_name"),
)


def _http() -> aiohttp.ClientSession:
    global _session
    if _session is None or _session.closed:
        _session = aiohttp.ClientSession(timeout=_TIMEOUT, headers={
            "Accept": "application/json", "User-Agent": "databook.nyc building pages"})
    return _session


def _unread(why: str | None) -> bool:
    """Whether a `_get` reason means the upstream did NOT answer (timeout, refused, 5xx). A 4xx is an
    answer ("no such record"), so it is not a failure (review 2026-11-14 M4)."""
    return bool(why) and not str(why).startswith("HTTP 4")


def _no_store(response: Response | None, status: int | None = None) -> None:
    """Keep a partial or failed answer out of Cloudflare: the /get/ middleware stamps max-age=600 on any
    200 that sends no Cache-Control of its own (main.add_read_api_cache_control). `response` is None
    when another router calls a route function directly (routers/place.py)."""
    if response is not None:
        response.headers["Cache-Control"] = "no-store"
        if status:
            response.status_code = status


async def _get(url: str, params: dict | None = None, **kw):
    """(json, None) or (None, reason). A miss is a reason, never an exception."""
    try:
        async with _http().get(url, params=params, **kw) as r:
            if r.status != 200:
                return None, f"HTTP {r.status}"
            return await r.json(content_type=None), None
    except Exception as exc:  # noqa: BLE001
        return None, exc_str(exc)


def _copy_rows(key: str, col: str, values: list) -> list | None:
    """Rows of one copy whose `col` is in `values`, or None when the copy is absent.
    Blocking: run through to_duckdb_thread. The files are sorted on their key, so a
    one-lot read prunes to one row group."""
    path = bc.copy_file(key)
    if not os.path.exists(path) or not values:
        return None if not os.path.exists(path) else []
    con = duckdb.connect()
    try:
        con.execute("SET memory_limit='1GB'; SET threads=2;")
        cur = con.execute(f"SELECT * FROM read_parquet('{path}') WHERE \"{col}\" IN (SELECT unnest(string_split(?, chr(10))))",
                          ["\n".join(str(v) for v in values)])
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]
    finally:
        con.close()


async def _copies(key: str, col: str, values: list):
    try:
        return await to_duckdb_thread(_copy_rows, key, col, values)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[buildings] %s copy unreadable: %s", key, exc_str(exc))
        return None


async def _bins(bbls: list) -> dict | None:
    """{BBL: one of its BINs} from the footprints copy, or None when the copy is unreadable.

    ⚠ A CONDOMINIUM's BBL is its billing lot (75nn): its footprints carry the condo's base lot in `base_bbl` and
    the billing BBL in `mappluto_bbl`, so a lookup on `base_bbl` alone found no BIN for any condo and its row on
    the owner page was plain text (owner, 2026-11-19: 305 East 108 Street, BIN 1074279 under mappluto_bbl
    1016807501; 23,445 footprints carry a billing BBL). The lot's own `base_bbl` wins; `mappluto_bbl` fills in."""
    base, billed = await asyncio.gather(_copies("footprints", "base_bbl", bbls), _copies("footprints", "mappluto_bbl", bbls))
    if base is None and billed is None:
        return None
    out = {}
    for rows, col in ((base, "base_bbl"), (billed, "mappluto_bbl")):
        for f in rows or []:
            if isinstance(f, dict) and f.get(col) is not None:
                out.setdefault(str(f[col]), f.get("bin"))
    return out


def _main_address(pluto_row: dict | None, api2_row: dict) -> str | None:
    """A lot's MAIN address: PLUTO's, the one a building page's title uses (owner, 2026-11-30), else api2's."""
    a = ((pluto_row or {}).get("address") or "").strip()
    return a or (api2_row.get("address") or "").strip() or None


def _bbl(v) -> str | None:
    """A 10-digit BBL string from PLUTO/buildings text ("2028520033" or "2028520033.0")."""
    m = re.match(r"^(\d{10})(?:\.0+)?$", str(v or "").strip())
    return m.group(1) if m else None


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


async def _schools(lat: float, lng: float) -> tuple[list, bool]:
    """(the zoned schools whose polygon contains the lot (Socrata point-in-polygon), whether every
    lookup answered). ⚠ A failed lookup reads as "no zoned school", so an incomplete list must not
    be kept with the profile for an hour (review 2026-11-14 M4)."""
    cred = opendata.socrata_credentials()
    kw = {}
    if cred and cred[0] == "basic":
        kw["auth"] = aiohttp.BasicAuth(cred[1], cred[2])
    elif cred:
        kw["headers"] = {"X-App-Token": cred[1]}

    async def one(ds):
        did, name, fields, dbn_field, name_field = ds
        data, why = await _get(f"{_SODA}/{did}.json", {
            "$select": ",".join(f for f, _ in fields),
            "$where": f"intersects(the_geom,'POINT({lng} {lat})')", "$limit": "1"}, **kw)
        if why:
            logger.info("[buildings] school zone %s unavailable: %s", did, why)
            return False if _unread(why) else None
        row = (data or [None])[0] if isinstance(data, list) else None
        if not row:
            return None
        code = re.sub(r"^\d+", "", str(row.get(dbn_field) or "").strip())
        slug_src = (row.get(name_field) if name_field else None) or code
        return {"name": name, "dataset": did,
                "fields": [{"label": lab, "value": re.sub(r"^(\d+)\.0+$", r"\1", str(row.get(f) or ""))}
                           for f, lab in fields],
                # Databook's school profile resolves by the code after the district digits.
                "school_code": code if re.match(r"^[A-Za-z]\d+$", code) else None,
                "school_slug": re.sub(r"[^a-z0-9]+", "-", str(slug_src).lower()).strip("-"),
                "link_label": str(row.get(name_field or dbn_field) or "")}

    got = await asyncio.gather(*(one(d) for d in _SCHOOL_ZONES))
    return [s for s in got if s], not any(s is False for s in got)


def _table(key: str, rows: list, count: int) -> dict:
    src = bd.SOURCES.get(key, (key, "", ""))
    cols = bd.COLUMNS.get(key) or []
    return {"key": key, "name": src[0], "agency": src[1], "dataset": src[2], "count": count,
            "columns": [{"label": lab, "format": fmt} for _, lab, fmt in cols],
            "rows": [[bd.pick(r, k) for k, _, _ in cols] for r in (rows or []) if isinstance(r, dict)]}


async def _housing(bbl: str) -> dict:
    """api2's housing datasets: counts, the first rows of each, badges, metrics."""
    (summary, why), (rows, why2), (metrics, _) = await asyncio.gather(
        _get(f"{_NYCDB}/building/{bbl}/summary"),
        _get(f"{_NYCDB}/building/{bbl}", {"limit": "10"}),
        _get(f"{_NYCDB}/building/{bbl}/metrics"))
    if why or not isinstance(summary, dict):
        logger.info("[buildings] api2 summary unavailable for %s: %s", bbl, why)
        return {"available": False, "reason": "NYCDB (api2) did not answer"}
    rows = rows if isinstance(rows, dict) else {}
    with_records = [t for t in bd.TABLES if int(summary.get(t) or 0) > 0]
    return {
        "available": True,
        "rent_stabilized": bool(summary.get("rent_stabilized")),
        "rent_stabilized_programs": summary.get("rent_stabilized_programs") or [],
        "is_nycha": bool(summary.get("is_nycha")),
        "metrics": {
            "open_violations": ((metrics or {}).get("hpd_violations") or {}).get("open"),
            "total_violations": int(summary.get("hpd_violations") or 0),
            "evictions": int(summary.get("evictions") or 0),
        },
        "tables": [_table(t, rows.get(t) or [], int(summary.get(t) or 0)) for t in with_records],
        "empty": [{"key": t, "name": bd.SOURCES[t][0], "agency": bd.SOURCES[t][1], "dataset": bd.SOURCES[t][2]}
                  for t in bd.TABLES if t not in with_records and t in bd.SOURCES],
    }


# The building page's portfolio card reads at most this many of the owner's lots from the copies.
_PORTFOLIO_LOTS = 500


def _manager(m) -> dict | None:
    """api2's `/building/<bbl>/manager` as a page shows it, or None when the lot's registration names no
    managing agent. ⚠ A 404 is api2 WITHOUT management portfolios (not built yet, or an older api2): an
    answer, "not shown", never a failure (`_unread`), so Databook deploys before or after api2 alike."""
    if not isinstance(m, dict) or m.get("mgmt_portfolio_id") is None:
        return None
    name = m.get("agent_corp") or m.get("agent_person") or m.get("portfolio_agent_corp") or m.get("site_manager")
    return {"name": name, "agent_corp": m.get("agent_corp"), "agent_person": m.get("agent_person"),
            "site_manager": m.get("site_manager"), "business_address": m.get("business_address"),
            "building_count": int(m.get("building_count") or 0)}


async def _owner(bbl: str, pluto_owner: str | None) -> tuple[dict, bool]:
    """(registered owner (HPD), corporate record (NY DOS), OWNER portfolio, managing agent
    and the size of its MANAGEMENT portfolio, and the owner's Databook vendor profile when
    a name resolves to ONE supplier (vendorids, never a name join); whether every part
    answered). ⚠ A failed call reads as "no owner on file", so an incomplete answer must
    not be kept for an hour (review 2026-11-14 M4).
    ⚠ Who OWNS and who MANAGES are two groupings (owner, 2026-12-04): the owner portfolio
    links owner-side contacts only; the managing agent's buildings are the management one."""
    (landlord, w1), (portfolio, w2), (corporate, w3), (manager, w4) = await asyncio.gather(
        _get(f"{_NYCDB}/building/{bbl}/landlord"), _get(f"{_NYCDB}/building/{bbl}/portfolio"),
        _get(f"{_NYCDB}/building/{bbl}/corporate"), _get(f"{_NYCDB}/building/{bbl}/manager"))
    complete = not any(_unread(w) for w in (w1, w2, w3, w4))
    out = {"landlord": landlord if isinstance(landlord, dict) else None,
           "corporate": corporate if isinstance(corporate, dict) and corporate.get("matched") else None,
           "portfolio": None, "manager": _manager(manager), "vendor": None}
    blds = (portfolio or {}).get("buildings") if isinstance(portfolio, dict) else None
    if isinstance(blds, list) and blds:
        all_bbls = [_bbl(b.get("bbl")) for b in blds if _bbl(b.get("bbl"))]
        bbls = all_bbls[:_PORTFOLIO_LOTS]
        pl, bins = await asyncio.gather(_copies("pluto", "bbl", bbls), _bins(bbls))
        if pl is None or bins is None:
            complete = False    # a copy not read is not "no units, no BIN": never kept an hour (review 2026-11-20 L18)
        units = {str(p.get("bbl")): int(_num(p.get("unitsres")) or 0) for p in (pl or []) if isinstance(p, dict)}
        bins = bins or {}
        lot = {str(p.get("bbl")): p for p in (pl or []) if isinstance(p, dict)}
        # each building by its MAIN address, the one its page's title uses (PLUTO's), api2's where PLUTO has none
        # (owner, 2026-11-30; modules/mainaddress)
        rows = [{"bbl": b.get("bbl"), "address": _main_address(lot.get(str(b.get("bbl"))), b),
                 "bin": bins.get(str(b.get("bbl"))),
                 "units": units.get(str(b.get("bbl"))), "open_violations": int(b.get("open_violations") or 0)}
                for b in blds]
        # ⚠ The units are summed over the lots READ, which is not every building once the
        # portfolio passes _PORTFOLIO_LOTS: a partial sum beside the full building count reads as
        # the portfolio's units, so none is served then (review 2026-11-14 L27). `units_known`
        # says how many lots a sum covers.
        capped = len(all_bbls) > len(bbls)
        out["portfolio"] = {"building_count": int(portfolio.get("building_count") or len(blds)),
                            "units_total": None if capped else (sum(units.values()) or None),
                            "units_known": len(units), "units_capped": capped,
                            "buildings": rows[:5], "more": max(0, len(rows) - 5)}
    try:
        vmap = await vendorids.unique_map(PostgresModelAsync, logger)
        for name in ((out["landlord"] or {}).get("corp"), pluto_owner):
            vid = vmap.get(vendorids.key(name)) if name else None
            if vid:
                out["vendor"] = {"vendor_id": vid, "name": name}
                break
    except Exception as exc:  # noqa: BLE001
        logger.info("[buildings] vendor map unavailable: %s", exc_str(exc))
        complete = False
    return out, complete


async def _profile(bin_: str) -> dict:
    bldg = await _copies("footprints", "bin", [bin_])
    if bldg is None:
        return {"available": False, "reason": "the building and lot data is not loaded yet"}
    b = bldg[0] if bldg else None
    if not b:
        return {"available": True, "found": False, "bin": bin_}
    pluto = None
    for cand in (_bbl(b.get("mappluto_bbl")), _bbl(b.get("base_bbl"))):
        if cand and pluto is None:
            p = await _copies("pluto", "bbl", [cand])
            pluto = p[0] if p else None
    # ⚠ PLUTO pads some text columns with spaces (ownertype, spdist1 read " " on
    # 2026-10-01), which rendered as blanks instead of "—": trim, and empty is None.
    pl = {k: ((v.strip() or None) if isinstance(v, str) else v) for k, v in (pluto or {}).items()}
    bbl = _bbl(pl.get("bbl")) or _bbl(b.get("mappluto_bbl")) or _bbl(b.get("base_bbl"))
    lat, lng = _num(pl.get("latitude")), _num(pl.get("longitude"))
    yb = _num(b.get("construction_year"))
    parts = await asyncio.gather(
        _housing(bbl) if bbl else asyncio.sleep(0, {"available": False, "reason": "no BBL for this building"}),
        _owner(bbl, pl.get("ownername")) if bbl else asyncio.sleep(0, (None, True)),
        _schools(lat, lng) if lat is not None and lng is not None else asyncio.sleep(0, ([], True)))
    (owner, owner_ok), (schools, schools_ok) = parts[1], parts[2]
    # The parts that could not be read this time (review 2026-11-14 M4): `building` keeps a profile
    # for an hour only when this is empty. A missing BBL is an answer, not a failure.
    unread = [name for name, bad in (("housing", bool(bbl) and not parts[0].get("available")),
                                     ("owner", not owner_ok), ("schools", not schools_ok)) if bad]
    zoning = [z for z in (pl.get("zonedist1"), pl.get("zonedist2")) if z]
    return {
        "available": True, "found": True, "bin": bin_, "bbl": bbl,
        "address": pl.get("address"), "borough": pl.get("borough"),
        "lat": lat, "lng": lng, "pluto_available": pluto is not None, "pluto_version": pl.get("version"),
        "building": {"height_ft": _num(b.get("height_roof")), "ground_elevation_ft": _num(b.get("ground_elevation")),
                     "year_built": int(yb) if yb and yb > 0 else (int(_num(pl.get("yearbuilt")) or 0) or None),
                     "floors": _num(pl.get("numfloors")), "building_class": pl.get("bldgclass"),
                     "building_area": _num(pl.get("bldgarea"))},
        "lot": {"lot_area": _num(pl.get("lotarea")), "zoning": zoning,
                "overlay": " ".join(o for o in (pl.get("overlay1"), pl.get("overlay2")) if o) or None,
                "land_use": bd.LAND_USE.get(str(pl.get("landuse") or "").zfill(2)) if pl.get("landuse") else None,
                "special_district": pl.get("spdist1")},
        "assessment": {"owner": pl.get("ownername"), "owner_type": bd.OWNER_TYPE.get(pl.get("ownertype") or "",
                                                                                     pl.get("ownertype")),
                       "assessed_total": _num(pl.get("assesstot")), "assessed_land": _num(pl.get("assessland")),
                       "exempt_total": _num(pl.get("exempttot"))},
        "units": {k: _num(pl.get(c)) for k, c in (("total", "unitstotal"), ("residential", "unitsres"),
                                                  ("residential_area", "resarea"), ("commercial_area", "comarea"),
                                                  ("office_area", "officearea"), ("retail_area", "retailarea"))},
        "far": {k: _num(pl.get(c)) for k, c in (("built", "builtfar"), ("residential", "residfar"),
                                                ("commercial", "commfar"), ("facility", "facilfar"),
                                                ("buildings_on_lot", "numbldgs"))},
        "boundaries": [{"type": t, "id": _boundary_id(t, pl, c), "label": lab}
                       for c, t, lab in _BOUNDARIES if pl.get(c) not in (None, "", "0")],
        "housing": parts[0],
        "owner": owner,
        "schools": schools,
        "unread": unread,
    }


def _complete(out: dict) -> bool:
    return bool(out.get("available")) and not out.get("unread")


@router.get("/{bin_}")
async def building(bin_: str, response: Response = None):
    """The building profile, or `{"available": false, "reason": …}` when the lot data
    cannot be read. A BIN is 7 digits; anything else is a 404 before any upstream call.

    ⚠ Only a profile whose every part was read is kept for an hour. One with a part
    unread (`unread`) or no lot data is kept a minute and sent `no-store`, and the
    no-lot-data answer is a 503 (review 2026-11-14 M4)."""
    if not re.fullmatch(r"\d{7}", bin_ or ""):
        raise HTTPException(status_code=404, detail="not a BIN")
    if bin_ in _profiles:
        return _profiles[bin_]
    out = _failed.get(bin_)
    if out is None:
        out = await _profile(bin_)
        (_profiles if _complete(out) else _failed)[bin_] = out
    if not _complete(out):
        _no_store(response, None if out.get("available") else 503)
    return out


# The districts an address is in that PLUTO does not record, by point-in-polygon on NYC Open Data
# (dataset, column, key). Measured 2026-11-09 at 509 Pacific St, Brooklyn: Assembly 52, Senate 26,
# Congress 10, Election District 52042. The water-included Assembly and Congress files are the ones
# Socrata answers queries on (the clipped ones read "service unavailable").
_POLITICAL = (
    ("nymm-wb5m", "assem_dist", "assembly"),
    ("afns-vxeu", "st_sen_dist", "state_senate"),
    ("35e4-miqd", "cong_dist", "congressional"),
    ("wwxk-38u4", "elect_dist", "election"),
)
_districts: TTLCache = TTLCache(maxsize=2000, ttl=3600)
# ⚠ A SHORT NEGATIVE CACHE (review 2026-11-14 M16): an answer with a district unread, or for a BIN
# with no building (its point is the caller's), was kept nowhere, so every repeat cost four Socrata
# calls. Keyed on the point too, since a missing BIN's districts are the caller's lat/lng's.
_districts_short: TTLCache = TTLCache(maxsize=2000, ttl=300)


def _in_city(lat, lng) -> bool:
    """A point inside the city's bounding box: anything else is in no NYC district, so it costs no call."""
    return lat is not None and lng is not None and 40.4 < lat < 41.0 and -74.3 < lng < -73.6


async def _political(lat: float, lng: float) -> dict:
    cred = opendata.socrata_credentials()
    kw = {}
    if cred and cred[0] == "basic":
        kw["auth"] = aiohttp.BasicAuth(cred[1], cred[2])
    elif cred:
        kw["headers"] = {"X-App-Token": cred[1]}

    async def one(ds):
        did, col, key = ds
        data, why = await _get(f"{_SODA}/{did}.json", {
            "$select": col, "$where": f"intersects(the_geom,'POINT({lng} {lat})')", "$limit": "1"}, **kw)
        if why or not isinstance(data, list) or not data:
            if why:
                logger.info("[buildings] district %s unavailable: %s", did, why)
            return key, None
        return key, re.sub(r"\.0+$", "", str(data[0].get(col) or "")) or None

    return dict(await asyncio.gather(*(one(d) for d in _POLITICAL)))


@router.get("/{bin_}/districts")
async def building_districts(bin_: str, lat: float | None = None, lng: float | None = None,
                             response: Response = None):
    """Every district an address's building is in, for the districts, schools and projects pages'
    address search (which found the BIN with NYC Planning's GeoSearch; no Geoclient key needed).
    PLUTO's (community, council, school, police, fire company, health, sanitation, ZIP) come from
    the building profile; the state and federal ones from NYC Open Data at the lot's point (the
    caller's `lat`/`lng` when the lot has none). A district that cannot be read is null."""
    if not re.fullmatch(r"\d{7}", bin_ or ""):
        raise HTTPException(status_code=404, detail="not a BIN")
    if bin_ in _districts:
        return _districts[bin_]
    # ⚠ The short cache is keyed on the point READ, not the caller's: a found lot's own point ignores the caller's
    # lat,lng, so varying them no longer costs four Socrata calls each; a caller's point counts to 5 decimals (about a
    # metre, GeoSearch's own precision) so trailing digits are not a new point (review 2026-11-20 L18). The profile
    # read first is itself cached (_profiles, _failed).
    lat = round(lat, 5) if lat is not None else None
    lng = round(lng, 5) if lng is not None else None
    prof = await building(bin_)
    found = bool(prof.get("available") and prof.get("found"))
    b = {x["type"]: x["id"] for x in (prof.get("boundaries") or [])} if found else {}
    plat = prof.get("lat") if found and prof.get("lat") is not None else lat
    plng = prof.get("lng") if found and prof.get("lng") is not None else lng
    short = (bin_, plat, plng)
    if short in _districts_short:
        _no_store(response)
        return _districts_short[short]
    pol = await _political(plat, plng) if _in_city(plat, plng) else {}
    # ⚠ "fc", the fire COMPANY's type (`_BOUNDARIES`); this read "fb" after the rename, so the
    # fire company was always null (review 2026-11-14 L15).
    out = {"available": found or bool(pol), "bin": bin_, "bbl": prof.get("bbl") if found else None,
           "lat": plat, "lng": plng,
           "districts": {"cd": b.get("cd"), "cc": b.get("cc"), "sd": b.get("sd"), "zipcode": b.get("zipcode"),
                         "police": b.get("pp"), "fire_company": b.get("fc"), "health": b.get("hc"),
                         "sanitation": b.get("dsny"), **{k: pol.get(k) for _, _, k in _POLITICAL}}}
    if found and all(pol.get(k) for _, _, k in _POLITICAL):
        _districts[bin_] = out                     # only a complete answer is kept for an hour
    else:
        _districts_short[short] = out
        _no_store(response)
    return out


# "Load all" reads at most this many rows of one dataset.
RECORDS_CAP = 5000


@router.get("/{bin_}/records/{table}")
async def building_records(bin_: str, table: str, response: Response = None):
    """Every row of one housing dataset for this building ("Load all"), up to RECORDS_CAP.

    ⚠ `count` is the dataset's own count for the lot (api2's summary, as the panel shows it), never
    the number of rows read: at the cap those differ, and the cap read as the count (review
    2026-11-14 L27). `capped` says the rows are the first RECORDS_CAP of `count`."""
    if not re.fullmatch(r"\d{7}", bin_ or "") or table not in bd.TABLES:
        raise HTTPException(status_code=404, detail="unknown building or table")
    prof = await building(bin_)
    bbl = prof.get("bbl")
    if not bbl:
        return {"available": False, "reason": "no BBL for this building"}
    data, why = await _get(f"{_NYCDB}/building/{bbl}", {"table": table, "limit": str(RECORDS_CAP)})
    if why or not isinstance(data, dict):
        logger.info("[buildings] api2 records unavailable for %s/%s: %s", bbl, table, why)
        _no_store(response, 503 if _unread(why) or not why else None)
        return {"available": False, "reason": "NYCDB (api2) did not answer"}
    rows = data.get(table) or []
    known = next((t.get("count") for t in ((prof.get("housing") or {}).get("tables") or [])
                  if t.get("key") == table), None)
    capped = len(rows) >= RECORDS_CAP
    count = known if isinstance(known, int) and known >= len(rows) else (None if capped else len(rows))
    return {"available": True, **_table(table, rows, count), "capped": capped, "limit": RECORDS_CAP}


# ── Owner and management portfolios: the map's /owner/{bbl}, and /manager/{bbl} ──
# api2 exposes a portfolio only through one of its buildings (`/building/<bbl>/
# portfolio`, `/building/<bbl>/management`), so a portfolio page is keyed by the BBL
# of ANY building in it, as the map's is. Units and locations come from Databook's
# PLUTO copy, each building's BIN from the footprints copy (api2 has neither).
# ⚠ Two groupings (owner, 2026-12-04): an OWNER portfolio links buildings by their
# owner-side registration contacts; a MANAGEMENT portfolio by their managing agent.
owner_router = APIRouter(prefix="/get/owner", tags=["Buildings"])
management_router = APIRouter(prefix="/get/management", tags=["Buildings"])
KINDS = ("owner", "management")
_owners: TTLCache = TTLCache(maxsize=1000, ttl=3600)
_owners_failed: TTLCache = TTLCache(maxsize=1000, ttl=60)
_trends: TTLCache = TTLCache(maxsize=1000, ttl=3600)
_trends_failed: TTLCache = TTLCache(maxsize=1000, ttl=60)
# The map sums the 24-month timeline over the first 25 buildings (api2 has no
# portfolio timeline): the same cap, stated on the page.
TREND_CAP = 25
_TREND_CONCURRENCY = 6


def _ck(kind: str, bbl: str) -> str:
    """The caches' key: an owner page's is its BBL (as before), a management page's is prefixed."""
    return bbl if kind == "owner" else f"{kind}:{bbl}"


async def _owner_profile(bbl: str, kind: str = "owner") -> dict:
    mgmt = kind == "management"
    got = await asyncio.gather(
        _get(f"{_NYCDB}/building/{bbl}/{'management' if mgmt else 'portfolio'}"),
        _get(f"{_NYCDB}/building/{bbl}/manager"),
        *(() if mgmt else (_get(f"{_NYCDB}/building/{bbl}/landlord"), _get(f"{_NYCDB}/building/{bbl}/corporate"))))
    (portfolio, why), (manager, w_mgr) = got[0], got[1]
    (landlord, w_land), (corporate, w_corp) = got[2:] if not mgmt else ((None, None), (None, None))
    # Parts that could not be read (review 2026-11-14 M4): a page is kept an hour only without any.
    unread = [n for n, w in (("landlord", w_land), ("corporate", w_corp), ("manager", w_mgr)) if _unread(w)]
    if mgmt and why and not _unread(why):
        # api2 answered 404: it has no management portfolios (an older api2, or not built yet). The page 404s.
        return {"available": True, "found": False, "bbl": bbl, "kind": kind}
    if why or not isinstance(portfolio, dict):
        logger.info("[buildings] api2 portfolio unavailable for %s: %s", bbl, why)
        return {"available": False, "reason": "NYCDB (api2) did not answer"}
    blds = [b for b in (portfolio.get("buildings") or []) if isinstance(b, dict) and _bbl(b.get("bbl"))]
    if not blds:
        return {"available": True, "found": False, "bbl": bbl, "kind": kind}
    bbls = [_bbl(b["bbl"]) for b in blds]
    pl, bins = await asyncio.gather(_copies("pluto", "bbl", bbls), _bins(bbls))
    # a copy not read is a part unread, so the page is not kept an hour without homes or BINs (review 2026-11-20 L18)
    unread += [n for n, got in (("lots", pl), ("buildings", bins)) if got is None]
    lot = {str(p.get("bbl")): p for p in (pl or [])}
    bins = bins or {}
    rows = []
    for b in blds:
        k = _bbl(b["bbl"])
        p = lot.get(k) or {}
        rows.append({"bbl": k, "address": _main_address(p, b), "bin": bins.get(k),
                     "units": int(_num(p.get("unitsres")) or 0) if p else None,
                     "open_violations": int(b.get("open_violations") or 0),
                     "lat": _num(p.get("latitude")), "lng": _num(p.get("longitude"))})
    rows.sort(key=lambda r: -r["open_violations"])     # api2 ranks so already; make it a rule

    # ⚠ The 24-month trend is NOT built here: it is GET /get/owner/{bbl}/trend, which
    # the page fetches after it renders (2026-10-02). api2 answers timeline calls about
    # one at a time (~10/s whatever the concurrency: 25 took 2.46-2.49 s at 6, 12 and
    # 25 in parallel, measured on prod), so a 25-building trend held the whole owner
    # page at ~3 s; without it the page is ~0.4-0.6 s.
    landlord = landlord if isinstance(landlord, dict) else None
    mgr = _manager(manager)
    vendor = None
    try:
        vmap = await vendorids.unique_map(PostgresModelAsync, logger)
        name = (mgr or {}).get("agent_corp") if mgmt else (landlord or {}).get("corp")
        vid = vmap.get(vendorids.key(name)) if name else None
        vendor = {"vendor_id": vid, "name": name} if vid else None
    except Exception as exc:  # noqa: BLE001
        logger.info("[buildings] vendor map unavailable: %s", exc_str(exc))
        unread.append("vendor")
    agg = portfolio.get("aggregate") or {}
    units = [r["units"] for r in rows if r["units"] is not None]
    return {
        "available": True, "found": True, "bbl": bbl, "kind": kind, "portfolio_id": portfolio.get("portfolio_id"),
        "landlord": landlord,
        "manager": mgr,
        "corporate": corporate if isinstance(corporate, dict) and corporate.get("matched") else None,
        "vendor": vendor,
        "totals": {"buildings": int(portfolio.get("building_count") or len(rows)),
                   "units": sum(units) if units else None, "units_known": len(units),
                   "open_violations": agg.get("open_violations"), "total_violations": agg.get("total_violations"),
                   "evictions": agg.get("evictions")},
        "lots_available": pl is not None,
        "buildings": rows,
        "trend": None,
        "trend_deferred": bool(rows),
        "unread": unread,
    }


async def _owner_trend(bbl: str, kind: str = "owner") -> dict:
    """The portfolio's 24-month HPD violations / complaints / evictions, summed over its
    first TREND_CAP buildings by open violations (the map's cap, stated on the page)."""
    prof = _owners.get(_ck(kind, bbl))
    if not prof:
        prof = await _owner_profile(bbl, kind)
        (_owners if _complete(prof) else _owners_failed)[_ck(kind, bbl)] = prof
    if not prof.get("available"):
        return {"available": False, "reason": prof.get("reason") or "NYCDB (api2) did not answer"}
    rows = prof.get("buildings") or []
    sem = asyncio.Semaphore(_TREND_CONCURRENCY)

    async def tl(k):
        async with sem:
            d, why = await _get(f"{_NYCDB}/building/{k}/timeline", {"months": "24"})
            if _unread(why):
                return False
            return d if isinstance(d, dict) and d.get("months") else None
    got = await asyncio.gather(*(tl(r["bbl"]) for r in rows[:TREND_CAP]))
    # ⚠ A timeline that did not answer is left out of the sum, so the sum is short: the trend says
    # so (`unread`) and is never kept for an hour (review 2026-11-14 M4).
    unread = sum(1 for s in got if s is False)
    series = [s for s in got if s]
    if not series:
        return {"available": True, "trend": None, "unread": ["timelines"] if unread else []}
    months = series[0]["months"]
    trend = {"months": months, "buildings": len(series), "capped": len(rows) > TREND_CAP,
             "buildings_unread": unread}
    for k in ("hpd_violations", "hpd_complaints", "evictions"):
        total = [0] * len(months)
        for one in series:
            for i, v in enumerate((one.get(k) or [])[:len(months)]):
                total[i] += int(v or 0)
        trend[k] = total
    return {"available": True, "trend": trend, "unread": ["timelines"] if unread else []}


def _cached_or(hit: dict | None, response: Response | None):
    """A short-cache hit is an incomplete answer: it goes out `no-store` (503 if nothing was read)."""
    if hit is not None and not _complete(hit):
        _no_store(response, None if hit.get("available") else 503)
    return hit


async def _trend_route(bbl: str, kind: str, response: Response | None):
    if not re.fullmatch(r"\d{10}", bbl or ""):
        raise HTTPException(status_code=404, detail="not a BBL")
    k = _ck(kind, bbl)
    if k in _trends:
        return _trends[k]
    out = _trends_failed.get(k)
    if out is None:
        out = await _owner_trend(bbl, kind)
        (_trends if _complete(out) else _trends_failed)[k] = out
    return _cached_or(out, response)


async def _profile_route(bbl: str, kind: str, response: Response | None):
    if not re.fullmatch(r"\d{10}", bbl or ""):
        raise HTTPException(status_code=404, detail="not a BBL")
    k = _ck(kind, bbl)
    if k in _owners:
        return _owners[k]
    out = _owners_failed.get(k)
    if out is None:
        out = await _owner_profile(bbl, kind)
        (_owners if _complete(out) else _owners_failed)[k] = out
    return _cached_or(out, response)


@owner_router.get("/{bbl}/trend")
async def owner_trend(bbl: str, response: Response = None):
    """The owner page's trend chart, fetched after the page renders. Kept an hour only when every
    timeline answered (review 2026-11-14 M4)."""
    return await _trend_route(bbl, "owner", response)


@owner_router.get("/{bbl}")
async def owner(bbl: str, response: Response = None):
    """An owner's portfolio, by the BBL of any building in it. A BBL is 10 digits. Kept an hour
    only when every part was read (review 2026-11-14 M4)."""
    return await _profile_route(bbl, "owner", response)


@management_router.get("/{bbl}/trend")
async def management_trend(bbl: str, response: Response = None):
    """The management page's trend chart, as the owner page's."""
    return await _trend_route(bbl, "management", response)


@management_router.get("/{bbl}")
async def management(bbl: str, response: Response = None):
    """A managing agent's portfolio (buildings linked by their HPD registrations' Agent / SiteManager), by
    the BBL of any building in it. `found: false` (the page 404s) when api2 has none for the lot or has no
    management portfolios yet."""
    return await _profile_route(bbl, "management", response)
