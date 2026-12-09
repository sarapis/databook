"""An organization's own news on its profile (the About band and the News tab), and every newsroom's news on the
home page ("News from the City", /oce/city-news): docs/PROJECT-NEWS-PLAN.md §7.

Public, read-only, edge-cacheable (/oce/). Each source in api/seed/feed_sources.json names the organization that
publishes it, so an org's news is its sources' items in modules/citynews' feed_item store, shaped once by
citynews.org_payload. A failed read is a 503 no-store, never a cacheable empty list (owner, 11-15).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import sys

import asyncpg
from fastapi import APIRouter
from fastapi.responses import JSONResponse

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import citynews as cn
    import datanews as dn
    import errfmt
    import newscalendar as nc
except ImportError:                                     # pragma: no cover
    from modules import citynews as cn
    from modules import datanews as dn
    from modules import errfmt
    from modules import newscalendar as nc

from modules.pgint import Int4Id
from routers.project_sites import _conn

router = APIRouter(prefix="/oce/org-news", tags=["Organizations"])
city_router = APIRouter(prefix="/oce/city-news", tags=["Organizations"])
ORGS_SQL = cn.ORGS_SQL      # each source's organization, retired ones left out (modules/citynews)
logger = logging.getLogger(__name__)


def _today() -> dt.date:
    """New York's date, never the box's UTC one: after 7 pm Eastern the UTC date is tomorrow, and tonight's meetings
    would drop out of "Coming up" (review of #1649)."""
    return dt.datetime.now(nc.NY).date()


def _unavailable(org_id, e: BaseException) -> JSONResponse:
    """A failed read: an ERROR (a Sentry event) and a 503 no-store, never a cacheable empty list (owner, 11-15)."""
    logger.error("[org-news] %s: %s", org_id, errfmt.exc_str(e))
    return JSONResponse({"error": "unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})


@router.get("/orgs", summary="The organizations whose own news Databook reads (each profile with a News tab)")
async def orgs():
    return {"org_ids": cn.org_ids(cn.load_sources())}


@router.get("/{org_id}", summary="An organization's own news: meetings ahead, and the last 90 days of what it posted")
async def org_news(org_id: Int4Id):
    srcs = cn.org_sources(cn.load_sources(), org_id)
    if not srcs:
        return JSONResponse({"error": "Databook reads no news source of this organization"}, status_code=404)
    ids = [s["id"] for s in srcs]
    try:
        conn = await _conn()
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _unavailable(org_id, e)
    try:
        rows, state = [], {}
        if await conn.fetchval(cn.EXISTS_SQL):                 # no store yet: the fetcher has never run here
            rows = await conn.fetch(cn.ORG_ITEMS_SQL, ids, cn.DAYS, cn.ORG_AHEAD_DAYS, cn.ORG_CAP)
            state = {r["id"]: dict(r) for r in await conn.fetch(cn.ORG_STATE_SQL, ids)}
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _unavailable(org_id, e)
    finally:
        await conn.close()
    return cn.org_payload(org_id, srcs, state, [dict(r) for r in rows], _today())


async def _city_read(full: bool):
    """The rows both City news payloads read; (sources, orgs, news, meeting_srcs, rows, meeting rows or counts)."""
    sources = cn.load_sources()
    conn = await _conn()
    try:
        orgs = {r["id"]: dict(r) for r in await conn.fetch(ORGS_SQL, cn.org_ids(sources))}
        news, meeting_srcs = cn.city_sources(sources, orgs)
        rows, meet = [], ([] if full else {})
        if await conn.fetchval(cn.EXISTS_SQL):                 # no store yet: the fetcher has never run here
            rows = await conn.fetch(cn.CITY_ITEMS_SQL, [s["id"] for s in news],
                                    cn.NEWS_DAYS if full else cn.CITY_DAYS, cn.NEWS_CAP if full else cn.CITY_CAP)
            if full:
                meet = [dict(r) for r in await conn.fetch(cn.NEWS_MEETINGS_SQL, [s["id"] for s in meeting_srcs],
                                                          cn.CITY_MEETING_DAYS)]
            else:
                meet = {r["source"]: r["n"] for r in await conn.fetch(
                    cn.CITY_MEETINGS_SQL, [s["id"] for s in meeting_srcs], cn.CITY_MEETING_DAYS)}
        if full:
            meet = (meet, await _calendar_rows_or_none(conn))
    finally:
        await conn.close()
    return orgs, news, meeting_srcs, [dict(r) for r in rows], meet


async def _calendar_rows_or_none(conn) -> tuple[list | None, list | None]:
    """The calendar's two reads, each degrading on its own (review of #1649): a failed Council or City Record read is
    None (an ERROR, the page says that part is missing), never a 503 for the whole News page and its news."""
    today = _today()
    start = dt.datetime.combine(today, dt.time(0), nc.NY)
    end = start + dt.timedelta(days=nc.DAYS + 1)
    council = crol = None
    try:
        council = [dict(r) for r in await conn.fetch(nc.COUNCIL_SQL, start, end, nc.CAP)]
        for r in council:
            if isinstance(r.get("matters"), str):
                r["matters"] = json.loads(r["matters"])
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError, ValueError) as e:
        logger.error("[city-news] council hearings: %s", errfmt.exc_str(e))
        council = None
    try:
        crol = [dict(r) for r in await conn.fetch(nc.CROL_SQL, today, today + dt.timedelta(days=nc.DAYS), nc.CAP)]
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        logger.error("[city-news] City Record notices: %s", errfmt.exc_str(e))
    return council, crol


@city_router.get("/all", summary="The News page: every newsroom's releases of the last month (never a board's), "
                                 "and every board meeting of the next two weeks")
async def city_news_all():
    try:
        orgs, news, meeting_srcs, rows, (meet, (council, crol)) = await _city_read(True)
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _unavailable("city-all", e)
    today = _today()
    page = cn.news_page_payload(news, orgs, rows, meeting_srcs, meet, today)
    page["calendar"] = nc.calendar(council or [], crol or [], page["meetings"], today)
    # The parts that could not be read: the page says each is missing, never that it has nothing.
    page["calendar"]["unavailable"] = [k for k, v in (("council", council), ("city-record", crol)) if v is None]
    return page


@city_router.get("/data-week", summary="What changed citywide in Databook's data over the last 7 days: contracts "
                                       "registered and amended, civil service lists established, exams open, bills introduced")
async def city_data_week():
    today = dt.datetime.now(nc.NY).date()
    start, end = dn.window(today)
    try:
        conn = await _conn()
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _unavailable("data-week", e)
    try:
        contracts = [dict(r) for r in await conn.fetch(dn.CONTRACTS_SQL, start, end)]
        amended = await conn.fetchval(dn.AMENDED_SQL, start, end, list(dn.contractgrain.AMENDMENT_METHODS))
        lists = [dict(r) for r in await conn.fetch(dn.LISTS_SQL, start, end)]
        exams = [dict(r) for r in await conn.fetch(dn.EXAMS_SQL, today)]
        bills = [dict(r) for r in await conn.fetch(dn.BILLS_SQL, start, end)]
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _unavailable("data-week", e)
    finally:
        await conn.close()
    return dn.payload(today, contracts, amended, lists, exams, bills)


@city_router.get("", summary="News from the City: every newsroom's releases of the last two weeks (never a board's), "
                             "and how many board meetings are coming up")
async def city_news():
    try:
        orgs, news, meeting_srcs, rows, counts = await _city_read(False)
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _unavailable("city", e)
    return cn.city_payload(news, orgs, rows, counts, meeting_srcs, _today())
