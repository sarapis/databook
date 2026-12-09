"""
Budget & Revenue domains (CheckbookNYC parity) — DuckDB over a single S3 Parquet
per domain (built by build_budget_revenue_parquet.py from the checkbook_budget /
checkbook_revenue extractors).

Schema-tolerant like the M/WBE lens: every endpoint returns `available: false`
with an empty shape until the Parquet has been ingested, so the frontend pages
render a "not yet available" state instead of erroring. Small datasets
(agency/budget-code/revenue-source aggregates), so each is one whole-file read.
"""
from __future__ import annotations

import os
import re
import time
from cachetools import TTLCache
import asyncio
import datetime
from typing import Optional

import logging
import math

import duckdb
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from modules.duckpool import to_duckdb_thread
# ⚠ The ONE owner of "which organisation is this agency string" (CLAUDE.md: group
# and count by identity, never the published string). Checkbook files one agency
# under several spellings ("OFFICE OF CRIMINAL JUSTICE" beside its title-case
# twin), and the pages used to list each spelling as its own agency.
from modules import agencyalias, ombbudget
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync
# ⚠ IMPORTED, NOT REIMPLEMENTED: the site's one definition of the NYC fiscal year,
# so this router and payroll agree on which year is still in progress.
from routers.oce import _fy_of

logger = logging.getLogger("routers.budget_revenue")

router = APIRouter(prefix="/oce", tags=["budget-revenue"])

# Public HTTPS base for the spending bucket (same bucket as spending). Overridable
# for local testing (point at a directory of fixture parquets).
_BASE = os.environ.get("BUDGET_REVENUE_BASE", "https://nyc-databook-spending.s3.amazonaws.com")
_FILES = {"budget": "budget/budget.parquet", "revenue": "revenue/revenue.parquet"}

_YEAR_COL = {"budget": "year", "revenue": "fiscal_year"}

_CACHE_TTL = 86400  # daily-refreshed data
# ⚠ BOUNDED (review 2026-11-14 M7): keys carry caller parameters; a plain dict grew without limit.
_CACHE: TTLCache = TTLCache(maxsize=512, ttl=_CACHE_TTL)
_avail_cache: dict = {"ts": 0.0, "val": {}}


def _file(domain: str) -> str:
    """Parquet location for a domain (single quoted literal for read_parquet)."""
    return f"'{_BASE.rstrip('/')}/{_FILES[domain]}'"


def _con():
    con = duckdb.connect()
    if _BASE.lower().startswith("http"):   # S3 only: 0.10-0.21s per connection on a local lake (#1142)
        con.execute("INSTALL httpfs; LOAD httpfs;")
    # Bound DuckDB memory to the container budget so a scan spills to disk rather
    # than allocating past the cgroup limit and OOM-killing the container (DuckDB
    # defaults to ~80% of host RAM). Mirrors routers/oce.py.
    con.execute("SET memory_limit='1GB'; SET threads=2;")
    return con


# Why a domain last read as not available: "absent" (not ingested yet) or "unreadable" (it exists, or
# may, and the read FAILED). Only "absent" is the labelled empty state.
_avail_why: dict = {}


# A remote file that is not there, as httpfs words it: "…: 404 (Not Found)." or "… (HTTP 403)" (S3's
# answer for a missing key). Any other error is a failed read, even one whose URL or byte count holds
# "403" or "404" ("returned HTTP 500 for HTTP HEAD to '…/4030.parquet'" read as not ingested:
# review 2026-11-20 L22).
_MISSING_STATUS = re.compile(r"\bHTTP\s+40[34]\b|\b40[34]\s+\((?:Not Found|Forbidden)\)")


def _absent(domain: str, exc: Exception) -> bool:
    """Whether a failed probe means the file is not there (never ingested), not that a read failed.
    A local base answers by the file's existence; a remote one by a 404 (or S3's 403 for a missing
    key)."""
    if not _BASE.startswith(("http://", "https://")):
        return not os.path.exists(f"{_BASE.rstrip('/')}/{_FILES[domain]}")
    return _MISSING_STATUS.search(exc_str(exc)) is not None


def _available(domain: str) -> bool:
    """Whether the domain's Parquet exists + reads (cached ~5min). Keeps the
    endpoints error-free before ingestion.

    ⚠ A FAILED READ IS NOT "NOT INGESTED" (review 2026-11-14 M4): both answered the empty
    `available: false` shape as a 200, edge-cached 600s, and this cached the failure for five
    minutes. Now a failure is recorded as "unreadable" and never cached, and `_not_ready` answers
    it with a 503 `no-store`."""
    now = time.time()
    if now - _avail_cache["ts"] < 300 and domain in _avail_cache["val"]:
        return _avail_cache["val"][domain]
    ok = False
    try:
        con = _con()
        con.execute(f"SELECT 1 FROM read_parquet({_file(domain)}) LIMIT 1").fetchone()
        con.close()
        ok = True
    except Exception as exc:
        if not _absent(domain, exc):
            logger.warning(f"[budget/revenue] {domain} parquet unreadable: {exc_str(exc)}")
            _avail_why[domain] = "unreadable"
            return False
    _avail_why[domain] = "ok" if ok else "absent"
    _avail_cache["val"][domain] = ok
    _avail_cache["ts"] = now
    return ok


def _not_ready(domain: str, empty: dict):
    """None when the domain reads. Otherwise the answer: `empty` (a 200) when it is not ingested yet,
    or the same body as a 503 `no-store` when the read failed (review 2026-11-14 M4)."""
    if _available(domain):
        return None
    if _avail_why.get(domain) == "unreadable":
        # `read_failed` lets a page say "could not be loaded", not "not yet available" (owner, 2026-11-16).
        return JSONResponse(status_code=503, content={**empty, "read_failed": True}, headers={"Cache-Control": "no-store"})
    return empty


async def _cached(key: str, fn):
    """Cache wrapper; a MISS is offloaded to the dedicated DuckDB executor.

    ⚠ This used to call fn() inline, which meant a cold DuckDB scan ran ON THE
    EVENT LOOP and stalled every other request in the process for its duration —
    including asyncpg's socket reads and timers, which is one of the ways the
    2026-07-27 connect TimeoutError bursts were produced. The api restarts daily
    at 04:00 UTC (cron), so the cache is cold every morning and the first visitor
    to each endpoint paid that stall. See modules/duckpool.py.
    """
    hit = _CACHE.get(key)
    if hit and (time.time() - hit["ts"]) < _CACHE_TTL:
        return hit["data"]
    data = await to_duckdb_thread(fn)
    _CACHE[key] = {"data": data, "ts": time.time()}
    return data


def _latest_full_fy(max_year):
    """The fiscal year dashboards default to: the latest fully-CLOSED NYC FY.

    NYC FY ends June 30 (labelled by end-year) and its books take months to
    finalize, so we default to neither the in-progress FY nor the just-ended one
    (whose figures are still settling) — a FY is treated as "full" once its books
    have closed (~October). Clamped to the years actually present in the data.
    e.g. mid-July 2026 -> FY2025 (FY2026 just ended; FY2027 in progress). The
    default advances automatically each autumn. Callers still accept an explicit
    ?fiscal_year= to view any year, including the current partial one."""
    if max_year is None:
        return None
    today = datetime.date.today()
    settled = today.year if today.month >= 10 else today.year - 1
    return min(settled, int(max_year))


def _split_years(rows: list) -> tuple:
    """(complete, partial): a year still in progress BY THE CLOCK is never drawn as
    though it were complete. Budget's FY2027 read $30.9B spent against FY2026's
    $120.4B (measured 2026-10-27), a collapse that was only a year not yet over.
    Same rule as payroll's `partial`: excluded from the bars, reported, never dropped."""
    cur = _fy_of(datetime.date.today().isoformat()) or 0
    return [r for r in rows if r["year"] < cur], [r for r in rows if r["year"] >= cur]


async def _by_org(rows: list, sum_keys: list, label_key: str) -> list:
    """Agency rows merged by organisation (agencyalias.group_by_org). A row that
    resolves to no organisation keeps `org_id: None`: Checkbook's budget units that
    are not agencies (debt service, pension contributions) are listed, never folded."""
    return await agencyalias.group_by_org(PostgresModelAsync, rows, "agency", sum_keys,
                                          logger, label_key=label_key)


async def _omb_names(fy) -> dict:
    """{name_key(OMB agency name): org id} for one fiscal year, from the budget
    explorer's table: the second tier of the Budget page's join (ombbudget.join_to_omb).
    Empty before build_budget_stages.py has run, which leaves the register's join as it was."""
    try:
        got = await PostgresModelAsync.select_safe(
            "SELECT agency_name, org_id FROM budget_stage_agency "
            "WHERE fiscal_year = $1 AND org_id IS NOT NULL GROUP BY agency_name, org_id", [int(fy)])
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[budget] OMB names for the join unavailable: {exc_str(exc)}")
        return {}
    return {ombbudget.name_key(r["agency_name"]): int(r["org_id"]) for r in (got or []) if str(r["org_id"]).isdigit()}


async def _name_rows(rows: list) -> None:
    """Each row with an org gets `name`, the register's (agencyalias.org_names): the
    three Finances pages name an organisation the way its own page does. `agency`
    stays the publisher's string."""
    ids = [r["org_id"] for r in rows if r.get("org_id") is not None and str(r["org_id"]).isdigit()]
    if not ids:
        return
    try:
        names = await agencyalias.org_names(PostgresModelAsync, ids, logger)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[finances] org names unavailable: {exc_str(exc)}")
        return
    for r in rows:
        if r.get("org_id") is not None and str(r["org_id"]).isdigit():
            r["name"] = names.get(int(r["org_id"]))


def _sort_page(rows: list, sort_key: str, order: str, page: int, limit: int) -> tuple:
    rev = order != "asc"
    if sort_key == "agency":
        rows = sorted(rows, key=lambda r: (r.get("agency") or "").lower(), reverse=rev)
    else:
        rows = sorted(rows, key=lambda r: ((r.get(sort_key) or 0), (r.get("agency") or "")), reverse=rev)
    total = len(rows)
    start = (max(page, 1) - 1) * limit
    return rows[start:start + limit], total, (math.ceil(total / limit) if limit else 1)


# ---------------------------------------------------------------------------
# Budget
# ---------------------------------------------------------------------------

# Revenue's realization (recognized / modified) is left out under this modified budget.
REALIZATION_FLOOR = 1_000_000

_BUDGET_EMPTY = {"available": False, "latest_year": None, "fiscal_year": None, "totals": {},
                 "by_year": [], "partial": [], "by_category": []}


def _query_budget_summary(fiscal_year: Optional[int] = None) -> dict:
    con = _con()
    src = f"read_parquet({_file('budget')})"
    newest = _latest_full_fy(con.execute(f"SELECT MAX(year) FROM {src}").fetchone()[0])
    # `fiscal_year` moves the tiles and categories; `latest_year` stays the default
    # year, so a page can say which one it is showing.
    latest = fiscal_year or newest
    totals_row = con.execute(
        f"SELECT COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), "
        f"COALESCE(SUM(committed),0), COALESCE(SUM(cash_expense),0) "
        f"FROM {src} WHERE year = ?", [latest]
    ).fetchone()
    by_year = con.execute(
        f"SELECT year, COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), "
        f"COALESCE(SUM(cash_expense),0) FROM {src} GROUP BY year ORDER BY year"
    ).fetchall()
    by_cat = con.execute(
        f"SELECT expense_category, COALESCE(SUM(modified),0) m, COALESCE(SUM(cash_expense),0) sp "
        f"FROM {src} WHERE year = ? AND expense_category IS NOT NULL "
        f"GROUP BY expense_category ORDER BY m DESC, expense_category LIMIT 15", [latest]
    ).fetchall()
    con.close()
    a, m, c, sp = totals_row
    complete, partial = _split_years(
        [{"year": int(y), "adopted": float(ad), "modified": float(mo), "spent": float(s)}
         for (y, ad, mo, s) in by_year if y is not None])
    return {
        "available": True,
        "latest_year": int(newest) if newest else None,
        "fiscal_year": int(latest) if latest else None,
        "totals": {"adopted": float(a), "modified": float(m), "committed": float(c),
                   "spent": float(sp), "utilization": (float(sp) / float(m)) if m else 0.0},
        "by_year": complete,
        "partial": partial,
        "by_category": [{"category": cat, "modified": float(mm), "spent": float(ss),
                         "utilization": (float(ss) / float(mm)) if mm else 0.0}
                        for (cat, mm, ss) in by_cat],
    }


_BUDGET_SORTS = {"modified": "modified", "adopted": "adopted", "spent": "spent",
                 "agency": "agency", "utilization": "util"}


def _query_budget_agency_rows(fiscal_year: Optional[int]) -> tuple:
    """Every agency STRING's totals for one year; grouped and paged by the caller."""
    con = _con()
    src = f"read_parquet({_file('budget')})"
    fy = fiscal_year or _latest_full_fy(con.execute(f"SELECT MAX(year) FROM {src}").fetchone()[0])
    rows = con.execute(
        f"SELECT agency, COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), "
        f"COALESCE(SUM(committed),0), COALESCE(SUM(cash_expense),0) "
        f"FROM {src} WHERE year = ? AND agency IS NOT NULL GROUP BY agency", [fy]
    ).fetchall()
    con.close()
    return int(fy), [{"agency": r[0], "adopted": float(r[1]), "modified": float(r[2]),
                      "committed": float(r[3]), "spent": float(r[4])} for r in rows]


@router.get("/budget/summary")
async def budget_summary(fiscal_year: Optional[int] = None):
    if (nr := _not_ready("budget", _BUDGET_EMPTY)) is not None:
        return nr
    try:
        return await _cached(f"budget:summary:{fiscal_year}", lambda: _query_budget_summary(fiscal_year))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Budget summary failed: {exc}")


@router.get("/budget/agencies")
async def budget_agencies(fiscal_year: Optional[int] = None, sort: str = "modified",
                          order: str = "desc", page: int = 1, limit: int = 50):
    if (nr := _not_ready("budget", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    limit = max(1, min(limit, 200))
    try:
        fy, rows = await _cached(f"budget:agency-rows:{fiscal_year}",
                                 lambda: _query_budget_agency_rows(fiscal_year))
        rows = await _by_org(rows, ["adopted", "modified", "committed", "spent"], "modified")
        rows = ombbudget.join_to_omb(rows, await _omb_names(fy),
                                     ["adopted", "modified", "committed", "spent"], "modified")
        await _name_rows(rows)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Budget agencies failed: {exc}")
    for r in rows:
        r["utilization"] = (r["spent"] / r["modified"]) if r["modified"] else 0.0
    data, total, pages = _sort_page(rows, _BUDGET_SORTS.get(sort, "modified").replace("util", "utilization"),
                                    order, page, limit)
    return {"available": True, "fiscal_year": fy, "data": data, "total": total,
            "page": page, "pages": pages}


# ---------------------------------------------------------------------------
# Revenue
# ---------------------------------------------------------------------------

# The Revenue feed is denormalized, but adopted/modified and recognized are
# denormalized DIFFERENTLY:
#   * adopted/modified are BUDGET snapshots REPEATED across every detail row of a
#     revenue line — so we collapse to the revenue-line grain and MAX() picks the
#     (headline) figure. A naive SUM over-counts these ~460x.
#   * recognized is ACTUAL cash and is ADDITIVE at the raw-row grain — each row is
#     a distinct receipt (many byte-identical, e.g. standardized PVB fines: a
#     single amount can recur 30k+ times), so recognized must be SUM()med, not
#     MAX()ed. MAX() kept only the largest single receipt per line, which read
#     ~31% of modified (FY24 $38B); SUM() of the 'Collected Revenue' rows reads
#     ~92% of modified (FY24 $115B), matching NYC's published actuals. We scope to
#     closing_classification_name='Collected Revenue' (actual collections) and
#     exclude Billed/Roll/Unbilled accrual adjustments. SUM is associative, so the
#     per-grain SUM re-aggregates correctly by year/category/agency downstream.
# Validated on FY22-25: adopted/modified match NYC's budget, recognized 90-96% of
# modified. (Fixed 2026-07-15; prior code MAX()ed recognized.)
_REVENUE_GRAIN = "fiscal_year, agency, revenue_category, revenue_source, revenue_class, fund_class, funding_class"
_RECOGNIZED_SUM = ("SUM(CASE WHEN closing_classification_name = 'Collected Revenue' "
                   "THEN recognized ELSE 0 END)")


def _revenue_lines(src: str) -> str:
    return (
        f"SELECT fiscal_year, agency, revenue_category, "
        f"MAX(adopted) AS adopted, MAX(modified) AS modified, "
        f"{_RECOGNIZED_SUM} AS recognized "
        f"FROM {src} GROUP BY {_REVENUE_GRAIN}"
    )


def _query_revenue_summary(fiscal_year: Optional[int] = None) -> dict:
    con = _con()
    src = f"read_parquet({_file('revenue')})"
    lines = f"WITH lines AS ({_revenue_lines(src)})"
    newest = _latest_full_fy(con.execute(f"SELECT MAX(fiscal_year) FROM {src}").fetchone()[0])
    latest = fiscal_year or newest
    totals = con.execute(
        f"{lines} SELECT COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), COALESCE(SUM(recognized),0) "
        f"FROM lines WHERE fiscal_year = ?", [latest]
    ).fetchone()
    by_year = con.execute(
        f"{lines} SELECT fiscal_year, COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), "
        f"COALESCE(SUM(recognized),0) FROM lines GROUP BY fiscal_year ORDER BY fiscal_year"
    ).fetchall()
    by_cat = con.execute(
        f"{lines} SELECT revenue_category, COALESCE(SUM(modified),0) m, COALESCE(SUM(recognized),0) rec "
        f"FROM lines WHERE fiscal_year = ? AND revenue_category IS NOT NULL "
        f"GROUP BY revenue_category ORDER BY rec DESC, revenue_category LIMIT 15", [latest]
    ).fetchall()
    con.close()
    a, m, rec = totals
    complete, partial = _split_years(
        [{"year": int(y), "adopted": float(ad), "modified": float(mo), "recognized": float(r)}
         for (y, ad, mo, r) in by_year if y is not None])
    return {
        "available": True,
        "latest_year": int(newest) if newest else None,
        "fiscal_year": int(latest) if latest else None,
        "totals": {"adopted": float(a), "modified": float(m), "recognized": float(rec),
                   "realization": (float(rec) / float(m)) if m else 0.0},
        "by_year": complete,
        "partial": partial,
        "by_category": [{"category": cat, "modified": float(mm), "recognized": float(rr),
                         "realization": (float(rr) / float(mm)) if mm else 0.0}
                        for (cat, mm, rr) in by_cat],
    }


_REVENUE_SORTS = {"recognized": "recognized", "modified": "modified",
                  "adopted": "adopted", "agency": "agency"}


def _query_revenue_agency_rows(fiscal_year: Optional[int]) -> tuple:
    """Every agency STRING's totals for one year, over the deduped revenue lines
    (see _revenue_lines), so adopted/modified are not multiplied by their detail-row
    repetition. Grouped and paged by the caller."""
    con = _con()
    src = f"read_parquet({_file('revenue')})"
    fy = fiscal_year or _latest_full_fy(con.execute(f"SELECT MAX(fiscal_year) FROM {src}").fetchone()[0])
    rows = con.execute(
        f"WITH lines AS ({_revenue_lines(src)}) "
        f"SELECT agency, COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), COALESCE(SUM(recognized),0) "
        f"FROM lines WHERE fiscal_year = ? AND agency IS NOT NULL GROUP BY agency", [fy]
    ).fetchall()
    con.close()
    return int(fy), [{"agency": r[0], "adopted": float(r[1]), "modified": float(r[2]),
                      "recognized": float(r[3])} for r in rows]


@router.get("/revenue/summary")
async def revenue_summary(fiscal_year: Optional[int] = None):
    if (nr := _not_ready("revenue", {"available": False, "latest_year": None, "fiscal_year": None, "totals": {},
                "by_year": [], "partial": [], "by_category": []})) is not None:
        return nr
    try:
        return await _cached(f"revenue:summary:{fiscal_year}", lambda: _query_revenue_summary(fiscal_year))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Revenue summary failed: {exc}")


@router.get("/revenue/agencies")
async def revenue_agencies(fiscal_year: Optional[int] = None, sort: str = "recognized",
                           order: str = "desc", page: int = 1, limit: int = 50):
    if (nr := _not_ready("revenue", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    limit = max(1, min(limit, 200))
    try:
        fy, rows = await _cached(f"revenue:agency-rows:{fiscal_year}",
                                 lambda: _query_revenue_agency_rows(fiscal_year))
        rows = await _by_org(rows, ["adopted", "modified", "recognized"], "recognized")
        await _name_rows(rows)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Revenue agencies failed: {exc}")
    for r in rows:
        # No ratio on a revenue budget under the floor: the Board of Elections
        # recognized $2.3M against a $38K modified budget in FY2026, "5,986.5%".
        r["realization"] = (r["recognized"] / r["modified"]) if r["modified"] >= REALIZATION_FLOOR else None
    data, total, pages = _sort_page(rows, _REVENUE_SORTS.get(sort, "recognized"), order, page, limit)
    return {"available": True, "fiscal_year": fy, "data": data, "total": total,
            "page": page, "pages": pages, "realization_floor": REALIZATION_FLOOR}
