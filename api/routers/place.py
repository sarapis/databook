"""Where I live: GET /get/place/{bin}, one payload for the app's /my/place.

Everything about an address from a resident's point of view, in the owner's order (2026-11-09):
my home, who represents me, what's happening near me, my services. Assembled in parallel from what
Databook already serves (routers/buildings.py's profile and districts, routers/capital.py's district
figures, the Council's hearing calendar in routers/data_pipeline.py, `ccmembers`, `wegov_orgs` and
`council_discretionary_public`); the shaping is `modules/yourplace.py`. No new ingestion.

The address itself is never sent here: only a building's BIN, which is public (every /building page
has one). The person's saved address stays in the app's accounts DB (App\\Identity\\YourPlace).

⚠ EVERY PART DEGRADES ON ITS OWN (`available: False`), as the building profile does: CI's empty stack
has no copies, no api2 and no Open Data, and in prod NYC Open Data is intermittently down.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import date

from cachetools import TTLCache
from fastapi import APIRouter, HTTPException

from modules import councilmembers
from modules import opendata
from modules import orgfilter
from modules import orgprivate
from modules import orgname  # an org's shown name: one owner
from modules import orgtext
from modules import yourplace as yp
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/get/place", tags=["Buildings"])

_cache: TTLCache = TTLCache(maxsize=1000, ttl=900)
_roster: TTLCache = TTLCache(maxsize=1, ttl=3600)
_outlines: TTLCache = TTLCache(maxsize=200, ttl=86400)   # boundaries change once a decade


async def _select(sql: str, params=()):
    out = await PostgresModelAsync.select(sql, list(params))
    return out.get("rows", []) if isinstance(out, dict) else (out or [])


async def _part(name: str, coro, fallback=None):
    """One part's result, or `fallback` (logged) when it fails: one part never fails the page."""
    try:
        return await coro
    except Exception as exc:  # noqa: BLE001
        logger.warning("[place] %s unavailable: %s", name, exc_str(exc))
        return fallback


# ── the neighbours, imported when called so this router loads on its own ──────

async def _profile(bin_: str):
    from routers.buildings import building
    return await building(bin_)


async def _districts(bin_: str):
    from routers.buildings import building_districts
    return await building_districts(bin_)


async def _capital_stats(t: str, i: str):
    from routers.capital import capital_scope_stats
    return await capital_scope_stats(t, i)


async def _capital_projects(t: str, i: str):
    from routers.capital import capital_projects_by_district
    return await capital_projects_by_district(t, i)


async def _hearings():
    from routers.data_pipeline import get_hearings
    out = await get_hearings(days_ahead=yp.HEARINGS_DAYS, days_behind=0)
    return out if isinstance(out, dict) else None          # a JSONResponse is the 502 "could not read"


async def _orgs(col: str, value: str):
    live = await orgfilter.live_clause(PostgresModelAsync.select)
    return orgname.annotate(orgtext.clean(orgprivate.strip(await _select(f'SELECT * FROM wegov_orgs WHERE "{col}" = $1' + live, ('["{}"]'.format(value),)))))


async def _school_names(codes: list) -> dict:
    """Location code ("K038") → the school register's name, for the few zoned schools of one address."""
    want = sorted({str(v or "").strip().upper() for v in codes if re.fullmatch(r"[MXKQR]\d{3}", str(v or "").strip().upper())})
    if not want:
        return {}
    rows = await _select("SELECT location_code, name FROM school_register WHERE location_code = ANY($1::text[])", (want,))
    return {r["location_code"]: r["name"] for r in rows if r.get("name")}


async def _member(cc: str):
    if "r" not in _roster:
        rows = await _select("SELECT row_to_json(c)::text AS j FROM ccmembers c")
        _roster["r"] = councilmembers.parse_roster(json.loads(r["j"]) for r in rows)
    m = councilmembers.member_for_district(_roster["r"], int(cc), date.today())
    if not m:
        return None
    return {"name": m["name"], "term_end": m["end"].isoformat() if m.get("end") else None,
            "slug": councilmembers.slugify(m["name"])}


async def _outline(did: str, col: str, value: str):
    """One district's outline from NYC Open Data, or None; only a read outline is kept."""
    key = (did, value)
    if key in _outlines:
        return _outlines[key]
    from routers.buildings import _get, _SODA
    cred = opendata.socrata_credentials()
    kw = {}
    if cred and cred[0] == "basic":
        import aiohttp
        kw["auth"] = aiohttp.BasicAuth(cred[1], cred[2])
    elif cred:
        kw["headers"] = {"X-App-Token": cred[1]}
    data, why = await _get(f"{_SODA}/{did}.json", {col: value, "$select": "the_geom", "$limit": "1"}, **kw)
    if why:
        logger.info("[place] outline %s=%s unavailable: %s", did, value, why)
        return None
    g = yp.geometry(data if isinstance(data, list) else None)
    if g:
        _outlines[key] = g
    return g


async def _discretionary(cc: str):
    return await _select(yp.DISCRETIONARY_SQL, (cc,))


# ── the page ─────────────────────────────────────────────────────────────────

async def _assemble(bin_: str) -> dict:
    profile, dist = await asyncio.gather(_part("building", _profile(bin_)), _part("districts", _districts(bin_)))
    d = (dist or {}).get("districts") or {}
    cd, cc = d.get("cd"), d.get("cc")
    cd = cd if re.fullmatch(r"[1-5]\d{2}", str(cd or "")) else None
    cc = str(int(cc)) if re.fullmatch(r"\d{1,2}", str(cc or "")) else None

    async def none():
        return None

    ids = {"cd": cd, "cc": cc}
    (cd_org, cc_org, member, cd_stats, cc_stats, cd_projects, hearings, disc, *shapes) = await asyncio.gather(
        _part("community board", _orgs("communityDistrictId", cd)) if cd else none(),
        _part("council district", _orgs("cityCouncilDistrictId", cc)) if cc else none(),
        _part("council member", _member(cc), False) if cc else none(),
        _part("capital cd", _capital_stats("cd", cd)) if cd else none(),
        _part("capital cc", _capital_stats("cc", cc)) if cc else none(),
        _part("capital projects", _capital_projects("cd", cd)) if cd else none(),
        _part("hearings", _hearings()) if cc else none(),
        _part("discretionary", _discretionary(cc)) if cc else none(),
        *(_part(f"outline {t}", _outline(did, col, ids[t])) if ids[t] else none() for t, did, col, _ in yp.OUTLINES),
    )
    schools = (profile or {}).get("schools") if isinstance(profile, dict) and profile.get("found") else []
    # A zone file may carry only the school's code ("K038"): the school register names it (design review 2026-12-03, M13).
    school_names = await _part("school names", _school_names(
        [str(x.get("school_code") or "") for x in (schools or []) if isinstance(x, dict)]), {}) or {}
    return {
        "available": True, "bin": bin_,
        "districts": {"available": bool(dist and dist.get("available")), **{k: d.get(k) for k in (
            "cd", "cc", "sd", "zipcode", "police", "fire_company", "health", "sanitation",
            "assembly", "state_senate", "congressional")}},
        "home": yp.home(profile),
        "representatives": {
            "council": {"district": cc, "member": member or None, "member_read": member is not False,
                        "org": yp.org(cc_org) if cc_org is not None else None,
                        "url": f"https://council.nyc.gov/district-{cc}/" if cc else None},
            "community_board": {"district": cd, "name_parts": yp.cd_parts(cd),
                                "org": yp.org(cd_org) if cd_org is not None else None},
            "state_federal": yp.state_and_federal(d),
        },
        "nearby": {
            "capital": {"cd": yp.capital_counts(cd_stats) if cd else None,
                        "cc": yp.capital_counts(cc_stats) if cc else None,
                        "active": yp.active_projects(cd_projects) if cd else None},
            "hearings": ({"available": hearings is not None, "days": yp.HEARINGS_DAYS,
                          "events": yp.hearings_for((hearings or {}).get("events"), cc)} if cc else None),
            "discretionary": yp.discretionary(disc) if cc else None,
        },
        "services": yp.services(d, schools, school_names),
        "map": {"point": yp.point((dist or {}).get("lat"), (dist or {}).get("lng")),
                "outlines": [{"type": t, "label": yp.outline_label(t, lab, ids[t]), "geometry": g}
                             for (t, _, _, lab), g in zip(yp.OUTLINES, shapes) if g]},
    }


@router.get("/{bin_}", summary="Everything about one building's address, for a resident (the app's /my/place)")
async def place(bin_: str):
    if not re.fullmatch(r"[1-5]\d{6}", bin_ or ""):
        raise HTTPException(status_code=404, detail="not a BIN")
    if bin_ in _cache:
        return _cache[bin_]
    out = await _assemble(bin_)
    if out["home"].get("available") and out["districts"]["available"]:
        _cache[bin_] = out                                   # a degraded answer is never kept
    return out
