"""Where I work, the staff part of the Work tab: GET /get/work/{title_code}/{org_id} and the Civil
List finder POST /work/find (docs/WHERE-I-WORK-PLAN.md, WORKSPACE-PLAN §4; shaping in
`modules/yourwork.py`).

Only PUBLIC keys reach the page payload: a title code and an org id, as only a BIN reaches
/get/place. The person's job and pay stay in the app's accounts DB (App\\Identity\\YourWork); the
api is never told whose job it is, and never receives the salary rate.

The finder searches names, so it is narrower than the public /search/people: a signed-in person
only (the machine key AND the person's token), one agency, the newest Civil List year, a whole last
name, the name in a POST body (never a URL), and never logged. The app rate-limits it per person.

⚠ EVERY PART DEGRADES ON ITS OWN (`available: False`), as /get/place does: CI's empty stack has none
of these tables, and one slow source never fails the page.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

from cachetools import TTLCache
from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from modules import yourwork as yw
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Titles"])

NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}
_cache: TTLCache = TTLCache(maxsize=500, ttl=900)
_year: dict = {}


async def _select(sql: str, params=()):
    out = await PostgresModelAsync.select(sql, list(params))
    return out.get("rows", []) if isinstance(out, dict) else (out or [])


async def _part(name: str, coro):
    """One part's result, or None (logged) when it fails: one part never fails the page."""
    try:
        return await coro
    except Exception as exc:  # noqa: BLE001
        logger.warning("[work] %s unavailable: %s", name, exc_str(exc))
        return None


# ── the neighbours, imported when called so this router loads on its own ──────

async def _profile(code: str):
    from main import get_title_profile
    return await get_title_profile(code)


async def _pay(code: str):
    from main import get_title_pay_spread
    # `org` spelled out: called directly, its default is FastAPI's Query object, never None, so the
    # City-wide spread took the at-agency branch and failed: "Pay could not be read" on every
    # Work page (design review 2026-12-03, M16).
    return await get_title_pay_spread(code, None)


async def _ttl(code: str):
    from main import get_title_time_to_list
    return await get_title_time_to_list(code)


async def _org(org_id: int):
    from main import get_organization_profile
    return await get_organization_profile(org_id)


async def _workforce(org_id: str):
    from main import organization_workforce
    return await organization_workforce(org_id)


async def _budget(org_id: str):
    from routers.budget_stages import agency
    out = await agency(org_id, None, None, None, False, None)   # every Query default spelled out
    return out if isinstance(out, dict) else None          # a JSONResponse is its "could not read"


async def _licences(org_id: int):
    from routers.licenses import licenses
    return await licenses(org_id)


async def _estate(org_id: int):
    from routers.oce import get_digital_reform_agency_web_estate
    out = await get_digital_reform_agency_web_estate(org_id)
    return out if isinstance(out, dict) else None


# ── the page ─────────────────────────────────────────────────────────────────

def _keys(title_code: str, org_id: str) -> tuple[str, int]:
    code = (title_code or "").strip().upper()
    if not re.fullmatch(r"[0-9A-Z]{1,5}", code) or not re.fullmatch(r"\d{1,10}", org_id or "") \
            or int(org_id) > 2_147_483_647:
        raise HTTPException(status_code=404, detail="not a title code and an organization id")
    return code.rjust(5, "0"), int(org_id)


async def _assemble(code: str, org: int) -> dict:
    profile, pay, ttl, org_row, wf, budget, lic, estate = await asyncio.gather(
        _part("title profile", _profile(code)), _part("pay spread", _pay(code)), _part("time to list", _ttl(code)),
        _part("organization", _org(org)), _part("workforce", _workforce(str(org))), _part("budget", _budget(str(org))),
        _part("licences", _licences(org)), _part("web estate", _estate(org)))
    return {"available": True, "title_code": code, "org_id": str(org),
            "job": yw.job(profile, org, pay), "career": yw.career(profile, ttl),
            "agency": yw.agency(org, org_row, budget, wf), "systems": yw.systems(lic, estate)}


def _complete(out: dict) -> bool:
    """Kept in the cache only when nothing degraded: a part that failed is re-read next time."""
    return bool(out["job"].get("available") and out["career"].get("available")
                and out["agency"]["budget"].get("available") and out["agency"]["head_read"]
                and out["agency"]["headcount"]["workforce_read"]
                and out["systems"]["licences"].get("available") and out["systems"]["web_estate"].get("available"))


@router.get("/get/work/{title_code}/{org_id}", summary="A job's context: its title, career, agency and the agency's systems (the app's Work tab)")
async def work(title_code: str, org_id: str):
    code, org = _keys(title_code, org_id)
    key = (code, org)
    if key in _cache:
        return _cache[key]
    out = await _assemble(code, org)
    if _complete(out):
        _cache[key] = out
    return out


# ── the finder ───────────────────────────────────────────────────────────────

async def _civil_list_year():
    if _year.get("at", 0) > time.time() - 3600:
        return _year["y"]
    from build_title_rollups import CL_YEAR_SQL
    rows = await _select(CL_YEAR_SQL)
    y = rows[0]["max"] if rows else None
    if y:
        _year.update(y=y, at=time.time())
    return y


@router.post("/work/find", summary="Find one's own row on the newest Civil List, at one agency (a signed-in person)")
async def find(request: Request, body: dict = Body(...)):
    from routers.org_admin import gate
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    name = yw.last_name((body or {}).get("last_name"))
    org = str((body or {}).get("org_id") or "")
    if not name or not re.fullmatch(r"\d{1,10}", org):
        raise HTTPException(422, "a last name and an agency are needed")
    from build_title_rollups import _rate
    try:
        year = await _civil_list_year()
        first = yw.initial((body or {}).get("first_initial"))
        params = (org, year, name) + ((first,) if first else ())
        rows = await _select(yw.find_sql(_rate('"SALARY RATE"'), bool(first)), params) if year else []
    except Exception as exc:  # noqa: BLE001
        # Never the name in a log line: only that the finder failed.
        logger.warning("[work] finder unavailable: %s", type(exc).__name__)
        raise HTTPException(503, "the Civil List could not be read; try again shortly")
    return JSONResponse(yw.found(rows, year), headers=NO_STORE)


# ── your records (WORKSPACE-PLAN §4, owner 2026-12-01) ───────────────────────
# The person's own rows in the Civil List, payroll, the eligible lists and City Record personnel
# notices, chosen BY THEM from an
# exact-name search, then read back by the keys they kept (modules/yourrecords). Both are a
# signed-in person's, take names in a POST body, and log no name and no key. Nothing is cached.

async def _signed_in(request: Request):
    from routers.org_admin import gate
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    return person


async def _source_rows(source: str, sql: str, params: tuple):
    try:
        return await _select(sql, params)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[work] records %s unavailable: %s", source, type(exc).__name__)
        return None


@router.post("/work/records/find", summary="Find one's own rows in the Civil List, payroll, eligible lists and personnel notices (a signed-in person)")
async def records_find(request: Request, body: dict = Body(...)):
    from modules import yourrecords as yr
    await _signed_in(request)
    first = yr.name_part((body or {}).get("first_name"))
    last = yr.name_part((body or {}).get("last_name"))
    org = str((body or {}).get("org_id") or "")
    if not first or not last or (org and not re.fullmatch(r"\d{1,10}", org)):
        raise HTTPException(422, "a first and a last name are needed")
    pats = yr.patterns(first, last)
    got = await asyncio.gather(*(_source_rows(src, yr.find_sql(src, bool(org)), yr.find_params(src, pats, org or None))
                                 for src in yr.SOURCES))
    return JSONResponse(yr.found(dict(zip(yr.SOURCES, got))), headers=NO_STORE)


@router.post("/work/records/read", summary="Read back the rows a signed-in person kept as theirs, by their keys")
async def records_read(request: Request, body: dict = Body(...)):
    from modules import yourrecords as yr
    await _signed_in(request)
    keys = [(k.get("source"), k.get("key")) for k in ((body or {}).get("keys") or [])[:yr.READ_LIMIT] if isinstance(k, dict)]
    groups = yr.read_groups(keys)
    names = list(groups)
    found = await asyncio.gather(*(_source_rows(src, yr.find_sql(src, False, yr.READ_SCAN), params) for src, params in names))
    out, unread = [], set()
    for (src, _), rows, wanted in zip(names, found, (groups[n] for n in names)):
        if rows is None:
            unread.add(src)
            continue
        out.extend(r for r in (yr.shape(src, row) for row in rows) if r["key"] in wanted)
    return JSONResponse({"rows": out, "unread": sorted(unread), "sources": yr.SOURCES}, headers=NO_STORE)
