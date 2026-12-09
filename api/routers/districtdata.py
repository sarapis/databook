"""District pages' live panels: NYC Open Data tabs and the census panel.

  GET /get/district-data/{type}/{id}/opendata/{key}   newest rows + total count
  GET /get/district-data/{type}/{id}/census           ACS indicators

⚠ A PREFIX OF ITS OWN, NOT `/get/districts/…`. main.py serves
`/get/districts/{type}/{id}/{tbl}`, which would swallow `…/{id}/census` or not
depending on registration order.

⚠⚠ THE BROWSER NEVER CALLS SOCRATA OR FACTFINDER; this router does, and it is
the only place that may. Rules that follow from being a request-time client of
a City service (docs/MAP-CONVERGENCE-PLAN.md, Risks):
  * one shared, bounded, TTL'd cache, and one in-flight fetch per key, so a
    crawler walking district pages costs one upstream call per key per TTL;
  * a semaphore caps concurrent upstream calls — the box has been IP-blocked by
    a City WAF before (Checkbook, 2026-07-26);
  * Socrata credentials (`opendata.socrata_credentials`: an API key as basic
    auth, or an app token) go on every Socrata call — and ONLY Socrata calls;
  * a FAILURE IS NEVER AN EMPTY RESULT: it is a 503 with `no-store`, so neither
    Cloudflare (which caches 200s on /get/*) nor this cache keeps it, and the
    page says it could not load rather than "no records for this district".
"""
from __future__ import annotations

import asyncio
import datetime
import json
import logging
import os

import aiohttp
import duckdb
from cachetools import TTLCache
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from modules import census
from modules import opendata
from modules.errfmt import exc_str
from modules.duckpool import to_duckdb_thread

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/get/district-data", tags=["Districts"])

_OPENDATA_TTL = 6 * 3600          # the daily datasets; a tab is at most 6h behind
_CENSUS_TTL = 7 * 24 * 3600       # ACS changes once a year
_opendata_cache: TTLCache = TTLCache(maxsize=3000, ttl=_OPENDATA_TTL)
_census_cache: TTLCache = TTLCache(maxsize=600, ttl=_CENSUS_TTL)
# ⚠ THE NEGATIVE CACHE (review 2026-11-14 M16): FactFinder answers a geography it does not have
# with `[]` (measured 2026-11-14: cdtas/MN99, tracts/1999999), which read as "implausible", was
# logged at ERROR and was fetched again on every request. Such an id is now a 404, kept 6h.
_census_missing: TTLCache = TTLCache(maxsize=2000, ttl=6 * 3600)


class NoSuchGeography(Exception):
    """FactFinder has no figures for this geography: the id names no district."""
_inflight: dict = {}
# ⚠ Created lazily, inside the running loop: on Python 3.9 (the api image) an
# asyncio primitive made at import time binds to whatever loop get_event_loop()
# returned then, which need not be uvicorn's.
_upstream_sem: asyncio.Semaphore | None = None
# ⚠⚠ TWO CLOCKS. Socrata's time for one district query is unpredictable:
# measured 2026-09-28, HPD Violations' newest 1,000 rows for Brooklyn CD 2 took
# 45s and Greenpoint 55s, while other districts took 2–3s, and the same rodent
# query took 0.8s once and 76.8s later. So the UPSTREAM fetch gets 120s and
# runs detached from the request, and the REQUEST waits only `_REQUEST_WAIT`:
# past that it answers 504 "still fetching" and the fetch finishes into the
# cache, so the next visitor gets the rows at once instead of every visitor
# waiting a minute.
_TIMEOUT = aiohttp.ClientTimeout(total=120)
_REQUEST_WAIT = 25
_COUNT_TIMEOUT = 12
_session: aiohttp.ClientSession | None = None

_geo_seed: dict | None = None


def _seed() -> dict:
    global _geo_seed
    if _geo_seed is None:
        _geo_seed = census.load_geo_seed()
    return _geo_seed


def _upstream() -> asyncio.Semaphore:
    global _upstream_sem
    if _upstream_sem is None:
        _upstream_sem = asyncio.Semaphore(int(os.getenv("DISTRICT_DATA_UPSTREAM_CONCURRENCY", "4")))
    return _upstream_sem


def _http() -> aiohttp.ClientSession:
    """One shared session with NO credentials on it: it also calls FactFinder,
    so Socrata's are added per request by `_socrata_kwargs`."""
    global _session
    if _session is None or _session.closed:
        headers = {"Accept": "application/json", "User-Agent": "databook.nyc district pages"}
        _session = aiohttp.ClientSession(timeout=_TIMEOUT, headers=headers)
    return _session


def _socrata_kwargs(url: str) -> dict:
    if not opendata.is_socrata(url):
        return {}
    cred = opendata.socrata_credentials()
    if not cred:
        return {}
    if cred[0] == "basic":
        return {"auth": aiohttp.BasicAuth(cred[1], cred[2])}
    return {"headers": {"X-App-Token": cred[1]}}


class StillFetching(Exception):
    """The upstream fetch is running and will land in the cache; ask again."""


async def _once(cache: TTLCache, key, fetch):
    """Serve from cache, else run `fetch` ONCE however many requests are waiting
    for the same key, and wait for it at most `_REQUEST_WAIT` seconds.

    The fetch is a detached task that stores its own result, so a request that
    gives up (StillFetching) does not cancel it — that is the point. Only a
    successful result is cached; a failure clears the in-flight slot so the
    next request tries again."""
    if key in cache:
        return cache[key]
    task = _inflight.get(key)
    if task is None:
        async def run():
            try:
                result = await fetch()
                cache[key] = result
                return result
            finally:
                _inflight.pop(key, None)
        task = asyncio.ensure_future(run())
        # ⚠ A fetch that fails after every request has stopped waiting would be
        # an exception nobody retrieves, which asyncio logs at ERROR — a Sentry
        # event per slow district. The requests that ARE waiting still see it
        # through the shield; this only marks it observed.
        task.add_done_callback(lambda t: t.cancelled() or t.exception())
        _inflight[key] = task
    try:
        return await asyncio.wait_for(asyncio.shield(task), _REQUEST_WAIT)
    except asyncio.TimeoutError:
        raise StillFetching()


async def _get_json(url: str, params: dict | None = None):
    async with _upstream():
        async with _http().get(url, params=params, **_socrata_kwargs(url)) as resp:
            if resp.status != 200:
                body = (await resp.text())[:200]
                raise RuntimeError(f"HTTP {resp.status} from {url}: {body}")
            return await resp.json(content_type=None)


async def _post_json(url: str, payload: dict):
    async with _upstream():
        async with _http().post(url, json=payload, **_socrata_kwargs(url)) as resp:
            if resp.status != 200:
                body = (await resp.text())[:200]
                raise RuntimeError(f"HTTP {resp.status} from {url}: {body}")
            return await resp.json(content_type=None)


def _unavailable(detail: str, status: int = 503) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail},
                        headers={"Cache-Control": "no-store"})


def _listed(dist_type: str, dist_id: str) -> bool:
    """Whether a district exists, for the types with a COMPLETE list on hand at no cost (the geo
    seed: council and school districts, NTAs; the five boroughs). Any other type passes on its id
    pattern alone (opendata.valid_id), which bounds it but does not prove it.

    ⚠ Each regex-valid id was a distinct upstream query and cache key (review 2026-11-14 M16), so a
    crawler walking ids that name no district cost one Socrata call per id per tab."""
    seed = _seed()
    if dist_type in ("cc", "sd"):
        listed = (seed.get("tracts") or {}).get(dist_type)
        return not listed or (dist_id.isascii() and dist_id.isdigit() and str(int(dist_id)) in listed)
    if dist_type == "nta":
        names = seed.get("nta_names")
        return not names or dist_id in names
    if dist_type == "bb":
        return dist_id in ("1", "2", "3", "4", "5")
    return True


def _nta_name(dist_type: str, dist_id: str) -> str | None:
    if dist_type != "nta":
        return None
    return _seed().get("nta_names", {}).get(dist_id)


@router.get("/{dist_type}/{dist_id}/opendata")
async def opendata_index(dist_type: str, dist_id: str):
    """Which open-data tabs exist for this district type."""
    if not opendata.valid_id(dist_type, dist_id) or not _listed(dist_type, dist_id):
        raise HTTPException(status_code=404, detail="Unknown district")
    return {"rows": [{"key": k, "name": opendata.DATASETS[k]["name"],
                      "citation": opendata.citation_url(k)}
                     for k in opendata.dataset_keys_for(dist_type)]}


def _copy_query(key: str, where: str, params: list):
    """A `store: copy` tab's rows and exact count, from its Parquet file (runs on
    the DuckDB pool, never the loop). None when there is no copy yet: no file,
    or no state — the state is the proof a --full finished and swapped a file in."""
    try:
        with open(opendata.copy_state_file(), encoding="utf-8") as fh:
            st = json.load(fh).get(key)
    except FileNotFoundError:
        return None
    path = opendata.copy_file(key)
    if not st or not os.path.exists(path):
        return None
    d = opendata.DATASETS[key]
    cols = ", ".join(f'"{c}"' for c in d["select"])
    con = duckdb.connect()
    try:
        # A copy built before its dataset gained a filter column (a type's tab added, the file not yet
        # rebuilt --full) cannot answer that filter: read live meanwhile, as when there is no copy.
        have = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()}
        if not set(opendata.filter_columns(key)) <= have:
            return None
        con.execute("SET memory_limit='1GB'; SET threads=2;")
        cur = con.execute(
            f"SELECT {cols} FROM read_parquet('{path}') WHERE {where} AND \"{d['order']}\" IS NOT NULL "
            f"ORDER BY \"{d['order']}\" DESC, sid LIMIT {int(opendata.ROW_LIMIT)}", params)
        names = [c[0] for c in cur.description]
        rows = [dict(zip(names, r)) for r in cur.fetchall()]
        total = con.execute(f"SELECT count(*) FROM read_parquet('{path}') WHERE {where}", params).fetchone()[0]
    finally:
        con.close()
    return {"rows": rows, "total": int(total), "as_of": st.get("last_success")}


async def _copy_rows(key: str, dist_type: str, dist_id: str):
    """A `store: copy` tab, read from Databook's own copy (a Parquet file on the
    lake disk: modules/opendata.py, "copies"). None when there is no copy yet —
    the caller then reads live, so CI's empty stack and a box before its first
    --full still work.

    ⚠ The same filter as the live path, rendered as parameterised SQL by
    `opendata.where_duck` — never a value pasted into the string. The count is
    exact here (<= 5 ms measured), not the minutes-long Socrata count(*)."""
    built = opendata.where_duck(key, dist_type, dist_id, _nta_name(dist_type, dist_id))
    if built is None:
        return None
    got = await to_duckdb_thread(_copy_query, key, built[0], built[1])
    if got is None:
        return None
    d = opendata.DATASETS[key]
    return {
        "rows": got["rows"],
        "total": got["total"],
        "limit": opendata.ROW_LIMIT,
        "source": {"name": d["name"], "url": opendata.citation_url(key)},
        "copy": True,
        "as_of": got["as_of"],
    }


@router.get("/{dist_type}/{dist_id}/opendata/{key}")
async def opendata_rows(dist_type: str, dist_id: str, key: str):
    if opendata.valid_id(dist_type, dist_id) and not _listed(dist_type, dist_id):
        raise HTTPException(status_code=404, detail="Unknown district")      # review 2026-11-14 M16
    where = opendata.where_clause(key, dist_type, dist_id, _nta_name(dist_type, dist_id))
    if where is None:
        raise HTTPException(status_code=404, detail="No such tab for this district")

    if opendata.is_copy(key):
        try:
            copied = await _copy_rows(key, dist_type, dist_id)
        except Exception as e:
            # ERROR: the copy exists (its state row was read) and still could not
            # be queried — a broken table, not an outage. Falls through to live.
            logger.error(f"[district-data] copy read {key} {dist_type}/{dist_id} failed: {exc_str(e)}")
            copied = None
        if copied is not None:
            return copied

    async def best_effort_count(url):
        """⚠ The count NEVER blocks the rows. Measured 2026-09-28, a district
        count(*) on the 11M-row HPD or 12M-row Fire Dispatch set ran past 120s
        while the same district's newest 1,000 rows came back in 1–12s. So it
        gets its own short timeout, and a miss means "newest 1,000 of an
        unknown total" (`total: null`), which the page says in those words."""
        try:
            count = await asyncio.wait_for(_get_json(url, opendata.count_params(where)), _COUNT_TIMEOUT)
            return int((count[0] or {}).get("n", 0)) if isinstance(count, list) and count else None
        except Exception as e:
            logger.info(f"[district-data] count {key} {dist_type}/{dist_id} skipped: {exc_str(e)}")
            return None

    async def fetch():
        url = opendata.resource_url(key)
        rows, total = await asyncio.gather(
            _get_json(url, opendata.rows_params(key, where)),
            best_effort_count(url),
        )
        if not isinstance(rows, list):
            raise RuntimeError(f"unexpected payload shape from {url}")
        return {
            "rows": rows,
            "total": total,
            "limit": opendata.ROW_LIMIT,
            "source": {"name": opendata.DATASETS[key]["name"],
                       "url": opendata.citation_url(key)},
            "fetched_at": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
        }

    try:
        return await _once(_opendata_cache, ("od", key, dist_type, dist_id), fetch)
    except StillFetching:
        return _unavailable("NYC Open Data is slow for this district; it is being fetched now. Reload in a minute.", 504)
    except Exception as e:
        # WARNING, not ERROR: the tab says it could not load (never "no records"),
        # and an upstream outage heals itself; an event per crawler hit would be
        # noise. A broken MAPPING cannot reach here — it returns rows or zero,
        # which is what scripts/district-data-probe.py exists to catch.
        logger.warning(f"[district-data] open data {key} {dist_type}/{dist_id} unavailable: {exc_str(e)}")
        return _unavailable("NYC Open Data did not answer; try again later")


@router.get("/{dist_type}/{dist_id}/census")
async def census_panel(dist_type: str, dist_id: str):
    from modules import districtgeo
    # ⚠ Which kind of page by the ONE definition, never by opendata.valid_id: the Open Data tabs
    # (2026-11-12) made pp/zipcode/bb/nycongress valid ids there too, and read as "legacy" they
    # had no tract list, so their census tab 404'd.
    page = districtgeo.DEFS.get(dist_type, {}).get("page")
    ok = opendata.valid_id(dist_type, dist_id) if page == "legacy" else (page == "new" and districtgeo.valid(dist_type, dist_id))
    if not ok:
        raise HTTPException(status_code=404, detail="Unknown district")
    tracts = None
    if page == "new" and districtgeo.DEFS[dist_type]["census"] == "tracts":
        # The tracts mostly inside the district: a file on the lake disk that build_district_overlaps.py
        # writes beside the tiles (this router reads files, never Postgres: test_the_copies_never_touch_postgres).
        lists = census.district_tracts()
        if lists is None:
            # Not built yet (a fresh box): never "no census figures for an area this size".
            raise HTTPException(status_code=503, detail="Census figures for this district are not ready yet")
        tracts = lists.get(dist_type, {}).get(dist_id, [])
    plan = census.plan(dist_type, dist_id, _seed(), tracts)
    if plan is None or (dist_type, dist_id) in _census_missing:
        raise HTTPException(status_code=404, detail="No census geography for this district")

    async def fetch():
        explorer = plan.get("explorer")
        if plan["kind"] == "direct":
            records = await _get_json(f"{census.FACTFINDER_BASE}/{plan['path']}")
        else:
            sel = await _post_json(f"{census.FACTFINDER_BASE}/selection",
                                   {"geotype": "tracts", "geoids": plan["geoids"]})
            # ⚠ a NEW selection answers `hash`, an EXISTING one answers `id`
            ref = (sel or {}).get("hash") or (sel or {}).get("id")
            if not ref:
                raise RuntimeError(f"selection returned no reference: {str(sel)[:120]}")
            records = await _get_json(f"{census.FACTFINDER_BASE}/survey/acs/selection/{ref}")
            explorer = f"{census.PUBLIC_EXPLORER}/explorer/selection/{ref}"
        if not isinstance(records, list):
            raise RuntimeError("unexpected payload shape from FactFinder")
        if not records:
            raise NoSuchGeography()
        rows, pop = census.shape(records)
        verdict, reason = census.plausible(dist_type, pop)
        if verdict == "implausible":
            raise ValueError(reason)
        return {
            "rows": rows,
            "population": pop,
            "status": verdict,
            "note": reason,
            "method": plan["method"],
            "geography": plan["label"],
            "survey": "ACS 2020–2024 five-year estimates",
            "source": {"name": "NYC Planning Population FactFinder", "url": explorer},
        }

    try:
        return await _once(_census_cache, ("census", dist_type, dist_id), fetch)
    except StillFetching:
        return _unavailable("NYC Planning's census service is slow; the figures are being fetched now. Reload in a minute.", 504)
    except NoSuchGeography:
        logger.info(f"[district-data] census {dist_type}/{dist_id}: FactFinder has no such geography")
        _census_missing[(dist_type, dist_id)] = True
        raise HTTPException(status_code=404, detail="No census geography for this district")
    except ValueError as e:
        # ERROR: FactFinder answered for the wrong geography. That is our plan or
        # its data being wrong, not an outage, and silence would publish it.
        logger.error(f"[district-data] census {dist_type}/{dist_id} implausible: {exc_str(e)}")
        return _unavailable("Census figures for this district failed a sanity check", 502)
    except Exception as e:
        logger.warning(f"[district-data] census {dist_type}/{dist_id} unavailable: {exc_str(e)}")
        return _unavailable("NYC Planning's census service did not answer; try again later")
