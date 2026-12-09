"""/admin/usage's figures, for admins (owner, 2026-12-07): counts only, never a person.

    GET /restricted/usage/api            the public api's requests by path group and client class
                                         (scripts/usage-rollup.sh's api_usage_daily)
    GET /restricted/usage/traffic        page requests by day, readers and crawlers apart, and the most
                                         requested page classes (scripts/timing-rollup.sh's table)
    GET /restricted/usage/analytics      Google Analytics, as build_ga_usage.py fetched it nightly
                                         (modules/ga4usage): US readers, sections, channels, pages, events
    GET /restricted/usage/contributions  what people send in, site-wide, week by week: each store counted
                                         by its own owner (annotate, taskanswers, sitecomments, pagereports)

Ask Databook's usage is routers/ask_usage.py's; the MCP server's is routers/mcp_usage.py's; following's
is routers/follows.py's (/overview). One owner each.

A signed-in person holding the admin grant only (org_admin.person_gate: no machine-key path), as the
other admin usage pages: the client classes and page classes are counts, but which tools and pages a
handful of callers use can point at them. Off the edge-cached /oce/ prefix; every answer is no-store.

A rollup table that does not exist answers `collected: false` (this server never ran the rollup), never
zeros; a table the api may not read is a 503 naming the GRANT it needs (the rollups grant it each run).
"""
from __future__ import annotations

import datetime as dt
import logging

import asyncpg
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from modules.errfmt import exc_str

try:
    import ga4usage as ga
    import annotate
    import pagereports
    import sitecomments
    import taskanswers
    import usagestats as us
except ImportError:                                     # pragma: no cover
    from modules import ga4usage as ga
    from modules import annotate
    from modules import pagereports
    from modules import sitecomments
    from modules import taskanswers
    from modules import usagestats as us

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/restricted/usage", tags=["Usage (admin)"])
NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}

# The contribution stores, in the page's order: key -> the store's owner (it runs its own count).
CONTRIBUTION_STORES = {"annotations": annotate, "task_answers": taskanswers, "site_comments": sitecomments,
                       "page_reports": pagereports}


async def _admin(request: Request):
    from routers.org_admin import person_gate
    await person_gate(request, "admin")


async def _conn():
    from routers import project_sites as psr
    return await psr._conn()


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers=NO_STORE)


async def _collected(conn, tables) -> bool:
    for t in tables:
        if not await conn.fetchval(us.EXISTS_SQL, t):
            return False
    return True


def _no_grant(exc, tables):
    logger.error("[usage] the api cannot read %s: %s", ", ".join(tables), exc_str(exc))
    raise HTTPException(503, f"the api's role may not read {', '.join(tables)}: run the rollup again "
                             "(it grants SELECT) or GRANT SELECT on them to the api's role",
                        headers=NO_STORE) from exc


@router.get("/api", summary="Admins: the public api's requests by path group and client class")
async def api(request: Request, days: int = Query(us.DEFAULT_DAYS, ge=1, le=us.MAX_DAYS)):
    await _admin(request)
    conn = await _conn()
    try:
        if not await _collected(conn, us.API_TABLES):
            return _ok({"collected": False, "days": days})
        try:
            body = us.api(await conn.fetch(us.API_PATHS_SQL, days))
        except asyncpg.InsufficientPrivilegeError as exc:
            _no_grant(exc, us.API_TABLES)
    finally:
        await conn.close()
    return _ok({"collected": True, "window_days": days, **body})


@router.get("/traffic", summary="Admins: page requests by day, readers and crawlers apart, and the top page classes")
async def traffic(request: Request, days: int = Query(us.DEFAULT_DAYS, ge=1, le=us.MAX_DAYS)):
    await _admin(request)
    conn = await _conn()
    try:
        if not await _collected(conn, us.TRAFFIC_TABLES):
            return _ok({"collected": False, "days": days})
        try:
            body = us.traffic(await conn.fetch(us.TRAFFIC_COVERAGE_SQL, days), await conn.fetch(us.TRAFFIC_DAYS_SQL, days),
                              await conn.fetch(us.TRAFFIC_PAGES_SQL, days))
        except asyncpg.InsufficientPrivilegeError as exc:
            _no_grant(exc, us.TRAFFIC_TABLES)
    finally:
        await conn.close()
    return _ok({"collected": True, "window_days": days, **body})


@router.get("/analytics", summary="Admins: Google Analytics by day, section, channel, page and event (US readers)")
async def analytics(request: Request, days: int = Query(us.DEFAULT_DAYS, ge=1, le=us.MAX_DAYS)):
    await _admin(request)
    conn = await _conn()
    try:
        if not await _collected(conn, ga.TABLES):
            return _ok({"collected": False, "days": days})
        try:
            cov = ga.coverage(await conn.fetch(ga.COVERAGE_SQL, days))
            body = ga.shape(cov, await conn.fetch(ga.SERIES_SQL, days),
                            *[await conn.fetch(ga.BREAKDOWN_SQL, days, scope) for scope in ("section", "channel", "page", "event")],
                            await conn.fetch(ga.WINDOW_SQL, days), await conn.fetchrow(ga.NEWEST_SQL), days)
        except asyncpg.InsufficientPrivilegeError as exc:
            _no_grant(exc, ga.TABLES)
    finally:
        await conn.close()
    return _ok(body)


@router.get("/contributions", summary="Admins: what people send in, site-wide, week by week (counts only)")
async def contributions(request: Request, weeks: int = Query(us.DEFAULT_WEEKS, ge=1, le=us.MAX_WEEKS)):
    await _admin(request)
    today = dt.datetime.now(dt.timezone.utc).date()
    conn = await _conn()
    try:
        stores = {key: await owner.site_weekly(conn, weeks, today) for key, owner in CONTRIBUTION_STORES.items()}
    finally:
        await conn.close()
    return _ok({"weeks": [w.isoformat() for w in us.week_starts(weeks, today)], "stores": stores})
