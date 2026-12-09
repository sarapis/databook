"""
NYCHA (NYC Housing Authority) Budget & Revenue domains — CheckbookNYC `_NYCHA`
feeds. DuckDB over a single Parquet per domain (built by
build_budget_revenue_parquet.py from checkbook_{budget,revenue}_nycha.py).

Mirrors routers/budget_revenue.py (schema-tolerant, `available:false` until the
Parquet is ingested, cached daily, DuckDB memory bounded), but NYCHA has NO
`agency` dimension — its org axes are `responsibility_center` (developments +
functional units), `funding_source` (federal Section 8 vs City vs capital),
`expense_category`/`revenue_category`, and `budget_type`. So the breakdowns group
on those instead.
"""
from __future__ import annotations

import os
import re
import io
import csv
import time
import math
import threading
import logging
import datetime
from typing import Optional

import duckdb
from cachetools import TTLCache
from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import JSONResponse

from modules.duckpool import to_duckdb_thread
# ⚠ str() on the commonest exceptions (TimeoutError, KeyError, bare Exception) is
# the EMPTY STRING, so a bare {e} logs a line with no message. See modules/errfmt.
from modules.errfmt import exc_str

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/oce/nycha", tags=["nycha"])

_BASE = os.environ.get("BUDGET_REVENUE_BASE", "https://nyc-databook-spending.s3.amazonaws.com")
_FILES = {
    "nycha_budget": "nycha_budget/nycha_budget.parquet",
    "nycha_revenue": "nycha_revenue/nycha_revenue.parquet",
    "nycha_contracts": "nycha_contracts/nycha_contracts.parquet",
}

_CACHE_TTL = 86400  # daily-refreshed data
# ⚠ BOUNDED. The keys embed the caller's q/sort/order/page, so a plain dict with
# a 24h TTL and no eviction grew by one entry per distinct query string, for a
# day, from any anonymous client (Alix's full review 2026-11-10, M15). A
# TTLCache keeps the same TTL and evicts the least recently used past maxsize.
# Not thread-safe on its own, and `_cached` runs on DuckDB pool threads: every
# read, write and clear takes `_CACHE_LOCK` (never held across `fn()`).
# Guarded by test_bounded_request_caches.py.
_CACHE_MAX = 512
_CACHE: TTLCache = TTLCache(maxsize=_CACHE_MAX, ttl=_CACHE_TTL)
_CACHE_LOCK = threading.Lock()
_MISS = object()
_avail_cache: dict = {"ts": 0.0, "val": {}}


def _file(domain: str) -> str:
    return f"'{_BASE.rstrip('/')}/{_FILES[domain]}'"


def _crosswalk_clause(alias: str):
    """(join_sql, select_sql) to LEFT JOIN the NYCHA→PASSPort vendor crosswalk and
    expose vendor_id — only when the crosswalk parquet exists (guards fresh envs /
    S3 base). `alias`.vendor is matched to the raw crosswalk key. Built by
    build_nycha_vendor_crosswalk.py."""
    path = f"{_BASE.rstrip('/')}/nycha_vendor_crosswalk.parquet"
    if _BASE.lower().startswith("http") or not os.path.exists(path):
        return "", ""
    return (f"LEFT JOIN read_parquet('{path}') xw ON {alias}.vendor = xw.nycha_vendor_name",
            ", xw.passport_supplier_id AS vendor_id")


def _con():
    con = duckdb.connect()
    # httpfs only for an S3 base. Loading it cost 0.10-0.21s per connection on prod (2026-11-22), and a
    # local-lake contract page opened three connections: about half its 1.0-1.4s (performance #1142).
    if _BASE.lower().startswith("http"):
        con.execute("INSTALL httpfs; LOAD httpfs;")
    # Bound memory to the container budget (DuckDB otherwise grabs ~80% of HOST
    # RAM, ignoring the cgroup). Mirrors routers/budget_revenue.py.
    con.execute("SET memory_limit='1GB'; SET threads=2;")
    return con


# Why a domain last read as not available: "absent" (not ingested) or "unreadable" (the read failed).
_avail_why: dict = {}


# A remote file that is not there, as httpfs words it: "…: 404 (Not Found)." or "… (HTTP 403)" (S3's
# answer for a missing key). Any other error is a failed read, even one whose URL or byte count holds
# "403" or "404" ("returned HTTP 500 for HTTP HEAD to '…/4030.parquet'" read as not ingested:
# review 2026-11-20 L22).
_MISSING_STATUS = re.compile(r"\bHTTP\s+40[34]\b|\b40[34]\s+\((?:Not Found|Forbidden)\)")


def _absent(domain: str, exc: Exception) -> bool:
    """A failed probe is "not ingested" only when the file is not there: a local base answers by the
    file's existence, a remote one by a 404 (or S3's 403 for a missing key)."""
    if not _BASE.lower().startswith("http"):
        return not os.path.exists(f"{_BASE.rstrip('/')}/{_FILES.get(domain, domain)}")
    return _MISSING_STATUS.search(exc_str(exc)) is not None


def _available(domain: str) -> bool:
    """Whether the domain's Parquet exists and reads (cached 5 min).

    ⚠ A FAILED READ IS NOT "NOT INGESTED" (review 2026-11-14 M4): both were the empty
    `available: false` 200, edge-cached 600s, and the failure was cached here for five minutes. A
    failure is now "unreadable", never cached, and `_not_ready` answers it with a 503 `no-store`."""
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
            logger.warning(f"[nycha] {domain} parquet unreadable: {exc_str(exc)}")
            _avail_why[domain] = "unreadable"
            return False
    _avail_why[domain] = "ok" if ok else "absent"
    _avail_cache["val"][domain] = ok
    _avail_cache["ts"] = now
    return ok


def _not_ready(domain: str, empty: dict):
    """None when the domain reads; else `empty` (a 200) when not ingested yet, or the same body as a
    503 `no-store` when the read failed (review 2026-11-14 M4)."""
    if _spending_available() if domain == "nycha_spending" else _available(domain):
        return None
    if _avail_why.get(domain) == "unreadable":
        # `read_failed` lets a page say "could not be loaded", not "not yet available" (owner, 2026-11-16).
        return JSONResponse(status_code=503, content={**empty, "read_failed": True}, headers={"Cache-Control": "no-store"})
    return empty


# The empty body of a paged list, the shape every list endpoint answers with.
_LIST_EMPTY = {"available": False, "data": [], "total": 0, "page": 1, "pages": 1}


def _read_failed(what: str, exc: Exception, empty: dict) -> JSONResponse:
    """A query that FAILED: the 503 `no-store` marked `read_failed`, the body a page reads as "could
    not be loaded", never a 500 `{"detail": ...}`. reqOCE decodes any status, so that detail body was
    truthy, the page's fallback never fired, and it read "not yet available" or "No contracts match
    your filters" (review 2026-11-20 M11)."""
    logger.error(f"[nycha] {what} failed: {exc_str(exc)}")
    return JSONResponse(status_code=503, content={**empty, "read_failed": True}, headers={"Cache-Control": "no-store"})


def _cache_get(key: str):
    with _CACHE_LOCK:
        return _CACHE.get(key, _MISS)


def _cache_put(key: str, data) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = data


def clear_cache() -> None:
    """Drop every cached answer (a review decision just changed what they show)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _cached(key: str, fn):
    """SYNC cache wrapper — for callers that are ALREADY running inside the DuckDB
    pool (e.g. `vendor_activity_for_names`, `_query_vendors_all`, both invoked via
    `to_duckdb_thread`). Offloading again from there would deadlock-by-queueing on
    the same bounded executor, so this one deliberately calls `fn()` inline.

    ⚠ NEVER call this from an `async def`. Use `_cached_async`.
    """
    hit = _cache_get(key)
    if hit is not _MISS:
        return hit
    data = fn()
    _cache_put(key, data)
    return data


async def _cached_async(key: str, fn):
    """ASYNC cache wrapper; a MISS is offloaded to the dedicated DuckDB executor.

    ⚠⚠ THE DEFECT THIS FIXES, measured on prod 2026-08-26. Fifteen of this file's
    nineteen endpoints called the SYNC `_cached` straight from an `async def`, so a
    1.76-3.82s Parquet scan over the 21.9M-row NYCHA lake ran **ON THE EVENT LOOP
    THREAD** and stalled every other request in the process for its duration.

    That is what produced 24636cad's residual starvation, and the signature is
    unmistakable once you look for it:

        control (Postgres-only probe)   mean 0.027s   max 0.046s
        during ONE NYCHA search        mean 0.108s   max 0.976s   (3.7x / 21x)
        recovered                      mean 0.029s   max 0.046s
        1 / 2 / 4 concurrent searches  1.9s / 4.2s / 7.7s wall  -> EXACTLY 4x
        api container CPU during a scan: 99.55% = ONE core of eight

    Perfect linear serialization at one core is not a connection lock and not CPU
    saturation — it is every scan queueing on the single event-loop thread.

    ⚠ `routers/budget_revenue.py` ALREADY FIXED THIS for its own endpoints, with a
    docstring describing the same stall; nycha.py simply never got the same
    treatment. Two files, one lesson, applied once.
    """
    hit = _cache_get(key)
    if hit is not _MISS:
        return hit
    data = await to_duckdb_thread(fn)
    _cache_put(key, data)
    return data


def _latest_full_fy(max_year):
    """Default fiscal year: the latest fully-CLOSED NYC FY (books close ~October;
    labelled by June-30 end-year). Not the in-progress FY nor the just-ended one
    whose figures are still settling; clamped to the years present. Mirrors
    routers/budget_revenue.py so NYCHA defaults consistently with the City pages.
    Callers still honor ?fiscal_year= to view any year."""
    if max_year is None:
        return None
    today = datetime.date.today()
    settled = today.year if today.month >= 10 else today.year - 1
    return min(settled, int(max_year))


# ---------------------------------------------------------------------------
# NYCHA Budget  (spent = actual_amount; utilization = actual/modified)
# ---------------------------------------------------------------------------

_BUDGET_EMPTY = {"available": False, "latest_year": None, "totals": {},
                 "by_year": [], "by_category": [], "by_funding_source": []}


def _query_budget_summary() -> dict:
    con = _con()
    src = f"read_parquet({_file('nycha_budget')})"
    latest = _latest_full_fy(con.execute(f"SELECT MAX(year) FROM {src}").fetchone()[0])
    # NYCHA's Checkbook budget feed publishes the appropriated budget
    # (adopted/modified) only for prior years; for current years it carries
    # committed + actual spending instead. So the page is committed/spending-
    # forward: the operative "budget basis" is modified when published, else
    # committed, and utilization is measured against that.
    a, m, cm, sp = con.execute(
        f"SELECT COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), "
        f"COALESCE(SUM(committed),0), COALESCE(SUM(actual_amount),0) "
        f"FROM {src} WHERE year = ?", [latest]
    ).fetchone()
    by_year = con.execute(
        f"SELECT year, COALESCE(SUM(modified),0), COALESCE(SUM(committed),0), "
        f"COALESCE(SUM(actual_amount),0) FROM {src} GROUP BY year ORDER BY year"
    ).fetchall()
    # rank on the budget basis (modified-or-committed) so recent years aren't blank
    basis = "CASE WHEN SUM(modified) > 0 THEN SUM(modified) ELSE SUM(committed) END"
    by_cat = con.execute(
        f"SELECT expense_category, {basis} AS b, COALESCE(SUM(actual_amount),0) sp "
        f"FROM {src} WHERE year = ? AND expense_category IS NOT NULL "
        f"GROUP BY expense_category ORDER BY b DESC, expense_category LIMIT 15", [latest]
    ).fetchall()
    by_fund = con.execute(
        f"SELECT funding_source, {basis} AS b, COALESCE(SUM(actual_amount),0) sp "
        f"FROM {src} WHERE year = ? AND funding_source IS NOT NULL "
        f"GROUP BY funding_source ORDER BY b DESC, funding_source LIMIT 15", [latest]
    ).fetchall()
    con.close()
    basis_total = float(m) if m else float(cm)
    return {
        "available": True,
        "latest_year": int(latest) if latest else None,
        "budget_basis": "modified" if m else "committed",
        "totals": {"adopted": float(a), "modified": float(m), "committed": float(cm),
                   "spent": float(sp), "basis": basis_total,
                   "utilization": (float(sp) / basis_total) if basis_total else 0.0},
        "by_year": [{"year": int(y), "modified": float(mo), "committed": float(co), "spent": float(s)}
                    for (y, mo, co, s) in by_year],
        "by_category": [{"category": c, "basis": float(bb), "spent": float(ss),
                         "utilization": (float(ss) / float(bb)) if bb else 0.0}
                        for (c, bb, ss) in by_cat],
        "by_funding_source": [{"funding_source": fs, "basis": float(bb), "spent": float(ss),
                               "utilization": (float(ss) / float(bb)) if bb else 0.0}
                              for (fs, bb, ss) in by_fund],
    }


_BUDGET_UNIT_SORTS = {"basis": "basis", "committed": "committed", "spent": "spent",
                      "unit": "unit", "utilization": "util"}
# budget basis = appropriated (modified) when published, else committed (see summary)
_BASIS = "CASE WHEN SUM(modified) > 0 THEN SUM(modified) ELSE SUM(committed) END"


def _query_budget_units(fiscal_year: Optional[int], sort: str, order: str,
                        page: int, limit: int) -> dict:
    """Budget by responsibility_center (NYCHA developments + functional units)."""
    con = _con()
    src = f"read_parquet({_file('nycha_budget')})"
    fy = fiscal_year or _latest_full_fy(con.execute(f"SELECT MAX(year) FROM {src}").fetchone()[0])
    col = _BUDGET_UNIT_SORTS.get(sort, "basis")
    order_sql = "ASC" if order == "asc" else "DESC"
    base = (
        f"SELECT responsibility_center AS unit, {_BASIS} AS basis, "
        f"COALESCE(SUM(committed),0) AS committed, COALESCE(SUM(actual_amount),0) AS spent, "
        f"CASE WHEN {_BASIS} > 0 THEN SUM(actual_amount)/({_BASIS}) ELSE 0 END AS util "
        f"FROM {src} WHERE year = ? AND responsibility_center IS NOT NULL GROUP BY responsibility_center"
    )
    total = con.execute(f"SELECT COUNT(*) FROM ({base}) t", [fy]).fetchone()[0]
    rows = con.execute(
        f"{base} ORDER BY {col} {order_sql}, unit LIMIT ? OFFSET ?",
        [fy, int(limit), (max(page, 1) - 1) * int(limit)]
    ).fetchall()
    con.close()
    return {
        "available": True, "fiscal_year": int(fy),
        "data": [{"unit": r[0], "basis": float(r[1]), "committed": float(r[2]),
                  "spent": float(r[3]), "utilization": float(r[4])} for r in rows],
        "total": total, "page": page, "pages": math.ceil(total / limit) if limit else 1,
    }


@router.get("/budget/summary")
async def nycha_budget_summary():
    if (nr := _not_ready("nycha_budget", _BUDGET_EMPTY)) is not None:
        return nr
    try:
        return await _cached_async("nycha:budget:summary", _query_budget_summary)
    except Exception as exc:
        return _read_failed("budget summary", exc, _BUDGET_EMPTY)


@router.get("/budget/units")
async def nycha_budget_units(fiscal_year: Optional[int] = None, sort: str = "basis",
                             order: str = "desc", page: int = 1, limit: int = 50):
    if (nr := _not_ready("nycha_budget", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    limit = max(1, min(limit, 200))
    key = f"nycha:budget:units:{fiscal_year}:{sort}:{order}:{page}:{limit}"
    try:
        return await _cached_async(key, lambda: _query_budget_units(fiscal_year, sort, order, page, limit))
    except Exception as exc:
        return _read_failed("budget units", exc, _LIST_EMPTY)


# --- Budget line record explorer --------------------------------------------
# A record = one budget line, collapsed to the natural line grain (safe against
# any repeated snapshot rows; amounts MAX()ed).
_BUDGET_LINE_GRAIN = ("year, budget_type, budget_name, expense_category, funding_source, "
                      "responsibility_center, program, project")
_BUDGET_REC_SORTS = {"modified": "modified", "committed": "committed", "actual": "actual",
                     "adopted": "adopted", "unit": "responsibility_center"}
_BUDGET_REC_COLS = ["year", "responsibility_center", "expense_category", "funding_source",
                    "budget_type", "budget_name", "program", "project",
                    "adopted", "modified", "committed", "actual", "remaining"]


def _budget_lines(src: str) -> str:
    return (
        "SELECT year, responsibility_center, expense_category, funding_source, budget_type, "
        "budget_name, program, project, MAX(adopted) AS adopted, MAX(modified) AS modified, "
        'MAX(committed) AS "committed", MAX(actual_amount) AS actual, MAX(remaining) AS remaining '
        f"FROM {src} GROUP BY {_BUDGET_LINE_GRAIN}"
    )


def _query_budget_records(fiscal_year, q, sort, order, page, limit) -> dict:
    con = _con()
    src = f"read_parquet({_file('nycha_budget')})"
    if fiscal_year:
        src = f"(SELECT * FROM read_parquet({_file('nycha_budget')}) WHERE year = {int(fiscal_year)})"
    where, params = "", []
    if q:
        where = ("WHERE responsibility_center ILIKE ? OR expense_category ILIKE ? "
                 "OR budget_name ILIKE ? OR funding_source ILIKE ?")
        like = f"%{q}%"; params = [like, like, like, like]
    full = f"WITH b AS ({_budget_lines(src)}) SELECT * FROM b {where}"
    total = con.execute(f"SELECT COUNT(*) FROM ({full}) t", params).fetchone()[0]
    col = _BUDGET_REC_SORTS.get(sort, "modified")
    order_sql = "ASC" if order == "asc" else "DESC"
    # ⚠ The line grain breaks ties: _budget_lines GROUPs BY exactly these columns, so
    # they identify a record. Without it, rows tied on the sort column came back in
    # whatever order DuckDB chose: OFFSET pages repeated or skipped a line, and the
    # 50,000-row export kept different rows on different runs.
    rows = con.execute(f"{full} ORDER BY {col} {order_sql} NULLS LAST, {_BUDGET_LINE_GRAIN} LIMIT ? OFFSET ?",
                       params + [int(limit), (max(page, 1) - 1) * int(limit)]).fetchall()
    cols = [d[0] for d in con.description]
    con.close()
    data = []
    for r in rows:
        d = dict(zip(cols, r))
        for k in ("adopted", "modified", "committed", "actual", "remaining"):
            d[k] = float(d[k]) if d.get(k) is not None else 0.0
        data.append(d)
    return {"available": True, "data": data, "total": total, "page": page,
            "pages": math.ceil(total / limit) if limit else 1}


@router.get("/budget/records")
async def nycha_budget_records(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                               sort: str = "modified", order: str = "desc",
                               page: int = 1, limit: int = 25):
    if (nr := _not_ready("nycha_budget", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    limit = max(1, min(limit, 200))
    key = f"nycha:budget:rec:{fiscal_year}:{q}:{sort}:{order}:{page}:{limit}"
    try:
        return await _cached_async(key, lambda: _query_budget_records(fiscal_year, q, sort, order, page, limit))
    except Exception as exc:
        return _read_failed("budget records", exc, _LIST_EMPTY)


@router.get("/budget/records/export")
async def nycha_budget_records_export(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                                      sort: str = "modified", order: str = "desc"):
    if not _available("nycha_budget"):
        raise HTTPException(status_code=404, detail="NYCHA budget not available")
    try:
        d = await to_duckdb_thread(_query_budget_records, fiscal_year, q, sort, order, 1, 50000)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"NYCHA budget export failed: {exc}")
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(_BUDGET_REC_COLS)
    for row in d.get("data", []):
        w.writerow(["" if row.get(c) is None else row.get(c) for c in _BUDGET_REC_COLS])
    return Response(content=buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="nycha-budget-fy{fiscal_year or "all"}.csv"',
        "X-Row-Count": str(len(d.get("data", []))),
    })


# ---------------------------------------------------------------------------
# NYCHA Revenue  (recognized = collected; realization = recognized/modified)
# ---------------------------------------------------------------------------

# adopted/modified vs recognized are denormalized DIFFERENTLY (mirrors
# routers/budget_revenue.py):
#   * adopted/modified are BUDGET snapshots repeated across a revenue line's detail
#     rows, so we collapse to the revenue-line grain and MAX() picks the headline.
#   * recognized is ACTUAL cash and is ADDITIVE — each row is a distinct receipt
#     (and some grains carry several rows + negative reversal adjustments), so
#     recognized must be SUM()med, not MAX()ed. Unlike the City feed (where MAX
#     read only ~31% of modified because a single amount recurred 30k+ times),
#     NYCHA's feed is already near line-grain so MAX was ~93% of modified — but it
#     still mis-nets multi-row/negative-adjustment grains (e.g. FY2025 MAX $4.81B
#     vs the correct SUM $4.74B). NYCHA's closing_classification_name is a single
#     value 'COLLECTED REVENUE' (uppercase; the City uses 'Collected Revenue'), so
#     we guard case-insensitively to stay correct if accrual rows ever appear.
#     `remaining` is derived as modified - recognized (its own column would pair
#     with the pre-fix MAX). (Fixed 2026-07-17; prior code MAX()ed recognized.)
# ⚠ RE-VALIDATE at ingest: NYCHA revenue is ~$4-5B/yr, Section 8 subsidy ~$1.6B.
_REV_GRAIN = ("budget_fiscal_year, budget_name, budget_type, revenue_expense_category, "
              "funding_source, responsibility_center, revenue_category, revenue_class")
_RECOGNIZED_SUM = ("SUM(CASE WHEN upper(closing_classification_name) = 'COLLECTED REVENUE' "
                   "THEN recognized ELSE 0 END)")


def _revenue_lines(src: str) -> str:
    return (
        f"SELECT budget_fiscal_year AS year, revenue_category, funding_source, "
        f"MAX(adopted) AS adopted, MAX(modified) AS modified, "
        f"{_RECOGNIZED_SUM} AS recognized, "
        f"(MAX(modified) - {_RECOGNIZED_SUM}) AS remaining "
        f"FROM {src} GROUP BY {_REV_GRAIN}"
    )


_REVENUE_EMPTY = {"available": False, "latest_year": None, "totals": {},
                  "by_year": [], "by_category": [], "by_funding_source": []}


def _query_revenue_summary() -> dict:
    con = _con()
    src = f"read_parquet({_file('nycha_revenue')})"
    lines = f"WITH lines AS ({_revenue_lines(src)})"
    latest = _latest_full_fy(con.execute(f"SELECT MAX(budget_fiscal_year) FROM {src}").fetchone()[0])
    a, m, rec, rem = con.execute(
        f"{lines} SELECT COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), "
        f"COALESCE(SUM(recognized),0), COALESCE(SUM(remaining),0) FROM lines WHERE year = ?", [latest]
    ).fetchone()
    by_year = con.execute(
        f"{lines} SELECT year, COALESCE(SUM(adopted),0), COALESCE(SUM(modified),0), "
        f"COALESCE(SUM(recognized),0) FROM lines GROUP BY year ORDER BY year"
    ).fetchall()
    by_cat = con.execute(
        f"{lines} SELECT revenue_category, COALESCE(SUM(modified),0) m, COALESCE(SUM(recognized),0) rec "
        f"FROM lines WHERE year = ? AND revenue_category IS NOT NULL "
        f"GROUP BY revenue_category ORDER BY rec DESC, revenue_category LIMIT 15", [latest]
    ).fetchall()
    by_fund = con.execute(
        f"{lines} SELECT funding_source, COALESCE(SUM(recognized),0) rec "
        f"FROM lines WHERE year = ? AND funding_source IS NOT NULL "
        f"GROUP BY funding_source ORDER BY rec DESC, funding_source LIMIT 15", [latest]
    ).fetchall()
    con.close()
    return {
        "available": True,
        "latest_year": int(latest) if latest else None,
        "totals": {"adopted": float(a), "modified": float(m), "recognized": float(rec),
                   "remaining": float(rem),
                   "realization": (float(rec) / float(m)) if m else 0.0},
        "by_year": [{"year": int(y), "adopted": float(ad), "modified": float(mo), "recognized": float(r)}
                    for (y, ad, mo, r) in by_year],
        "by_category": [{"category": c, "modified": float(mm), "recognized": float(rr),
                         "realization": (float(rr) / float(mm)) if mm else 0.0}
                        for (c, mm, rr) in by_cat],
        "by_funding_source": [{"funding_source": fs, "recognized": float(rr)}
                              for (fs, rr) in by_fund],
    }


_REVENUE_SOURCE_SORTS = {"recognized": "recognized", "modified": "modified",
                         "adopted": "adopted", "source": "source"}


def _query_revenue_sources(fiscal_year: Optional[int], sort: str, order: str,
                           page: int, limit: int) -> dict:
    """Revenue by funding_source (federal Section 8 vs City vs capital, etc.)."""
    con = _con()
    src = f"read_parquet({_file('nycha_revenue')})"
    fy = fiscal_year or _latest_full_fy(con.execute(f"SELECT MAX(budget_fiscal_year) FROM {src}").fetchone()[0])
    col = _REVENUE_SOURCE_SORTS.get(sort, "recognized")
    order_sql = "ASC" if order == "asc" else "DESC"
    base = (
        f"WITH lines AS ({_revenue_lines(src)}) "
        f"SELECT funding_source AS source, COALESCE(SUM(adopted),0) adopted, "
        f"COALESCE(SUM(modified),0) modified, COALESCE(SUM(recognized),0) recognized "
        f"FROM lines WHERE year = ? AND funding_source IS NOT NULL GROUP BY funding_source"
    )
    total = con.execute(f"SELECT COUNT(*) FROM ({base}) t", [fy]).fetchone()[0]
    rows = con.execute(
        f"{base} ORDER BY {col} {order_sql}, source LIMIT ? OFFSET ?",
        [fy, int(limit), (max(page, 1) - 1) * int(limit)]
    ).fetchall()
    con.close()
    return {
        "available": True, "fiscal_year": int(fy),
        "data": [{"source": r[0], "adopted": float(r[1]), "modified": float(r[2]),
                  "recognized": float(r[3]),
                  "realization": (float(r[3]) / float(r[2])) if r[2] else 0.0} for r in rows],
        "total": total, "page": page, "pages": math.ceil(total / limit) if limit else 1,
    }


@router.get("/revenue/summary")
async def nycha_revenue_summary():
    if (nr := _not_ready("nycha_revenue", _REVENUE_EMPTY)) is not None:
        return nr
    try:
        return await _cached_async("nycha:revenue:summary", _query_revenue_summary)
    except Exception as exc:
        return _read_failed("revenue summary", exc, _REVENUE_EMPTY)


@router.get("/revenue/sources")
async def nycha_revenue_sources(fiscal_year: Optional[int] = None, sort: str = "recognized",
                                order: str = "desc", page: int = 1, limit: int = 50):
    if (nr := _not_ready("nycha_revenue", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    limit = max(1, min(limit, 200))
    key = f"nycha:revenue:sources:{fiscal_year}:{sort}:{order}:{page}:{limit}"
    try:
        return await _cached_async(key, lambda: _query_revenue_sources(fiscal_year, sort, order, page, limit))
    except Exception as exc:
        return _read_failed("revenue sources", exc, _LIST_EMPTY)


# --- Revenue line record explorer -------------------------------------------
# A record = one revenue line (deduped line grain). recognized is SUM()med (actual
# additive cash, see _revenue_lines) while adopted/modified are MAX()ed (repeated
# budget snapshots); remaining is derived modified - recognized. Kept consistent
# with the rollup.
_REV_REC_GRAIN = ("budget_fiscal_year, revenue_category, revenue_class, funding_source, "
                  "budget_name, budget_type, revenue_expense_category, responsibility_center")
# _REV_REC_GRAIN as the record's OUTPUT columns (budget_fiscal_year is aliased year):
# the unique key of a revenue record, used to break ties in the list and export.
_REV_REC_KEY = ("year, revenue_category, revenue_class, funding_source, budget_name, "
                "budget_type, revenue_expense_category, responsibility_center")
_REV_REC_SORTS = {"recognized": "recognized", "modified": "modified", "adopted": "adopted",
                  "category": "revenue_category"}
_REV_REC_COLS = ["year", "revenue_category", "revenue_class", "funding_source", "budget_name",
                 "budget_type", "revenue_expense_category", "responsibility_center",
                 "adopted", "modified", "recognized", "remaining"]


def _revenue_record_lines(src: str) -> str:
    return (
        "SELECT budget_fiscal_year AS year, revenue_category, revenue_class, funding_source, "
        "budget_name, budget_type, revenue_expense_category, responsibility_center, "
        f"MAX(adopted) adopted, MAX(modified) modified, {_RECOGNIZED_SUM} recognized, "
        f"(MAX(modified) - {_RECOGNIZED_SUM}) remaining "
        f"FROM {src} GROUP BY {_REV_REC_GRAIN}"
    )


def _query_revenue_records(fiscal_year, q, sort, order, page, limit) -> dict:
    con = _con()
    src = f"read_parquet({_file('nycha_revenue')})"
    if fiscal_year:
        src = f"(SELECT * FROM read_parquet({_file('nycha_revenue')}) WHERE budget_fiscal_year = {int(fiscal_year)})"
    where, params = "", []
    if q:
        where = ("WHERE revenue_category ILIKE ? OR funding_source ILIKE ? "
                 "OR budget_name ILIKE ? OR revenue_class ILIKE ?")
        like = f"%{q}%"; params = [like, like, like, like]
    full = f"WITH r AS ({_revenue_record_lines(src)}) SELECT * FROM r {where}"
    total = con.execute(f"SELECT COUNT(*) FROM ({full}) t", params).fetchone()[0]
    col = _REV_REC_SORTS.get(sort, "recognized")
    order_sql = "ASC" if order == "asc" else "DESC"
    # ⚠ The line grain breaks ties. Measured 2026-10-01: the 50,000-row export sorted
    # by recognized differed in 18,450 rows (all recognized = 0) between DuckDB 1.4.5
    # and 1.5.6, and run to run on one version.
    rows = con.execute(f"{full} ORDER BY {col} {order_sql} NULLS LAST, {_REV_REC_KEY} LIMIT ? OFFSET ?",
                       params + [int(limit), (max(page, 1) - 1) * int(limit)]).fetchall()
    cols = [d[0] for d in con.description]
    con.close()
    data = []
    for r in rows:
        d = dict(zip(cols, r))
        for k in ("adopted", "modified", "recognized", "remaining"):
            d[k] = float(d[k]) if d.get(k) is not None else 0.0
        data.append(d)
    return {"available": True, "data": data, "total": total, "page": page,
            "pages": math.ceil(total / limit) if limit else 1}


@router.get("/revenue/records")
async def nycha_revenue_records(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                                sort: str = "recognized", order: str = "desc",
                                page: int = 1, limit: int = 25):
    if (nr := _not_ready("nycha_revenue", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    limit = max(1, min(limit, 200))
    key = f"nycha:revenue:rec:{fiscal_year}:{q}:{sort}:{order}:{page}:{limit}"
    try:
        return await _cached_async(key, lambda: _query_revenue_records(fiscal_year, q, sort, order, page, limit))
    except Exception as exc:
        return _read_failed("revenue records", exc, _LIST_EMPTY)


@router.get("/revenue/records/export")
async def nycha_revenue_records_export(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                                       sort: str = "recognized", order: str = "desc"):
    if not _available("nycha_revenue"):
        raise HTTPException(status_code=404, detail="NYCHA revenue not available")
    try:
        d = await to_duckdb_thread(_query_revenue_records, fiscal_year, q, sort, order, 1, 50000)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"NYCHA revenue export failed: {exc}")
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(_REV_REC_COLS)
    for row in d.get("data", []):
        w.writerow(["" if row.get(c) is None else row.get(c) for c in _REV_REC_COLS])
    return Response(content=buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="nycha-revenue-fy{fiscal_year or "all"}.csv"',
        "X-Row-Count": str(len(d.get("data", []))),
    })


# ---------------------------------------------------------------------------
# NYCHA Contracts  (line/release-grain feed -> aggregated to contract grain)
# ---------------------------------------------------------------------------

def _contracts_grain(src: str) -> str:
    """One row per contract_id. Contract-level fields are constant across the
    feed's line/release rows (and across the per-FY pulls a multi-year contract
    appears in), so MAX() collapses them safely. `current` is aliased current_amt
    (avoids the SQL keyword)."""
    return (
        f"SELECT contract_id, MAX(vendor) vendor, MAX(purpose) purpose, "
        f"MAX(responsibility_center) responsibility_center, MAX(award_method) award_method, "
        f"MAX(contract_type) contract_type, MAX(industry) industry, "
        f"MAX(funding_source) funding_source, MAX(pin) pin, "
        f"MAX(start_date) start_date, MAX(end_date) end_date, "
        f"MAX(number_of_releases) releases, MAX(contract_original_amount) original, "
        f"MAX(contract_current_amount) current_amt, MAX(contract_invoiced_amount) invoiced, "
        f"MAX(TRY_CAST(fiscal_year AS INTEGER)) fiscal_year "
        f"FROM {src} WHERE contract_id IS NOT NULL GROUP BY contract_id"
    )


_CONTRACTS_EMPTY = {"available": False, "totals": {}, "by_year": [], "top_vendors": []}


# ⚠⚠ THE CONTRACT GRAIN, BUILT ONCE PER SOURCE FILE (performance, 2026-12-01). The list and
# its export rebuilt the grain from the 16.9M-row feed on EVERY page, sort and search, then
# the vendor crosswalk join, twice (count + page): 3.4-4.4s at the origin for any page but
# the cached first one, while the grain is 251k rows. Readers search by vendor name, so
# almost every read was a new key. Written once to a small Parquet (17MB, 3.6s) named by
# both source files' mtimes, so a refresh of either builds a new one; the list then reads
# 43-90ms a page and 444-534ms a search. Same rows, same totals (measured: search
# "SETTLEMENT" 12 both ways). Only the ALL-YEARS set: a fiscal_year filter builds its own
# grain from that year's rows, as before. A local lake only (an S3 base has no mtime).
# test_nycha_contract_grain.py.
_GRAIN_DIR = os.environ.get("NYCHA_GRAIN_DIR", "/tmp")
_grain_lock = threading.Lock()


def _grain_src() -> Optional[str]:
    """read_parquet() of the all-years contract grain (+ vendor_id), building it if this
    pair of source files has none yet. None when it cannot be had (S3 base, a failed
    build): the caller builds the grain inline, as before."""
    base = _BASE.rstrip("/")
    if base.lower().startswith("http"):
        return None
    src = f"{base}/{_FILES['nycha_contracts']}"
    xw = f"{base}/nycha_vendor_crosswalk.parquet"
    try:
        stamp = f"{int(os.path.getmtime(src))}-{int(os.path.getmtime(xw)) if os.path.exists(xw) else 0}"
    except OSError:
        return None
    path = os.path.join(_GRAIN_DIR, f"nycha_contract_grain-{stamp}.parquet")
    if not os.path.exists(path):
        with _grain_lock:
            if not os.path.exists(path):
                tmp = f"{path}.{os.getpid()}.part"
                xj, xsel = _crosswalk_clause("c")
                con = _con()
                try:
                    grain = _contracts_grain(f"read_parquet({_file('nycha_contracts')})")
                    con.execute(f"COPY (WITH c AS ({grain}) SELECT c.*{xsel} FROM c {xj}) TO '{tmp}' (FORMAT parquet)")
                    os.replace(tmp, path)
                except Exception as exc:  # noqa: BLE001 - the inline grain still answers
                    logger.error("[nycha] contract grain build failed: %s", exc_str(exc))
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                    return None
                finally:
                    con.close()
                for old in os.listdir(_GRAIN_DIR):
                    if old.startswith("nycha_contract_grain-") and old != os.path.basename(path):
                        try:
                            os.remove(os.path.join(_GRAIN_DIR, old))
                        except OSError:
                            pass
    return f"read_parquet('{path}')"


def _contracts_set(fiscal_year) -> str:
    """FROM-clause body for the contract list and its export: one row per contract, with
    vendor_id when the crosswalk exists, aliased `c`."""
    if not fiscal_year and (g := _grain_src()) is not None:
        return f"{g} c"
    src = f"read_parquet({_file('nycha_contracts')})"
    if fiscal_year:
        src = f"(SELECT * FROM {src} WHERE TRY_CAST(fiscal_year AS INTEGER) = {int(fiscal_year)})"
    xj, xsel = _crosswalk_clause("c")
    return f"(WITH c AS ({_contracts_grain(src)}) SELECT c.*{xsel} FROM c {xj}) c"


def _query_contracts_summary() -> dict:
    con = _con()
    src = f"read_parquet({_file('nycha_contracts')})"
    g = f"WITH c AS ({_contracts_grain(src)})"
    n, cur, inv = con.execute(
        f"{g} SELECT count(*), COALESCE(SUM(current_amt),0), COALESCE(SUM(invoiced),0) FROM c"
    ).fetchone()
    by_year = con.execute(
        f"SELECT TRY_CAST(fiscal_year AS INTEGER) y, COUNT(DISTINCT contract_id) "
        f"FROM {src} WHERE contract_id IS NOT NULL GROUP BY y ORDER BY y"
    ).fetchall()
    top_v = con.execute(
        f"{g} SELECT vendor, COUNT(*) n, COALESCE(SUM(current_amt),0) v FROM c "
        f"WHERE vendor IS NOT NULL GROUP BY vendor ORDER BY v DESC, vendor LIMIT 15"
    ).fetchall()
    con.close()
    return {
        "available": True,
        "totals": {"contracts": int(n), "current": float(cur), "invoiced": float(inv),
                   "utilization": (float(inv) / float(cur)) if cur else 0.0},
        "by_year": [{"year": int(y), "contracts": int(c)} for (y, c) in by_year if y is not None],
        "top_vendors": [{"vendor": v, "contracts": int(cn), "current": float(cv)}
                        for (v, cn, cv) in top_v],
    }


_CONTRACT_SORTS = {"current": "current_amt", "invoiced": "invoiced", "original": "original",
                   "vendor": "vendor", "end_date": "end_date", "releases": "releases"}


def _query_contracts_list(fiscal_year, q, sort, order, page, limit) -> dict:
    # The set first: building it may open its own connection (_grain_src).
    cset = _contracts_set(fiscal_year)      # optional FY filter: contracts in that fiscal year
    con = _con()
    outer_where, params = "", []
    if q:
        outer_where = "WHERE vendor ILIKE ? OR purpose ILIKE ? OR contract_id ILIKE ?"
        like = f"%{q}%"; params = [like, like, like]
    col = _CONTRACT_SORTS.get(sort, "current_amt")
    order_sql = "ASC" if order == "asc" else "DESC"
    full = f"SELECT c.* FROM {cset} {outer_where}"
    # ONE scan: the page and the match count together (`count(*) OVER ()` is taken before
    # LIMIT). Counting in its own query read the 251k-contract grain twice: a vendor search
    # took 0.26-0.37s, now 0.17-0.22s (prod, 2026-12-02, same rows and totals).
    # ⚠ `c.contract_id` breaks ties (one row per contract: _contracts_grain). Without
    # it, rows tied on the sort column (thousands of $4,950 small purchases) came back
    # in whatever order DuckDB chose, so a page could repeat or skip a contract, and
    # DuckDB 1.4 and 1.5 chose differently (measured 2026-10-01).
    rows = con.execute(
        f"SELECT c.*, count(*) OVER () AS _total FROM {cset} {outer_where} "
        f"ORDER BY {col} {order_sql} NULLS LAST, c.contract_id LIMIT ? OFFSET ?",
        params + [int(limit), (max(page, 1) - 1) * int(limit)]
    ).fetchall()
    cols = [d[0] for d in con.description][:-1]
    if rows:
        total = int(rows[0][-1])
        rows = [r[:-1] for r in rows]
    elif page <= 1:
        # An empty FIRST page is an empty set: nothing to count. Counting anyway made a
        # search that matched nothing scan twice again (0.49-0.98s on prod, 2026-12-03).
        total = 0
    else:
        # A page past the end has no row to carry the count: count on its own (rare).
        total = con.execute(f"SELECT COUNT(*) FROM ({full}) t", params).fetchone()[0]
    con.close()
    data = []
    for r in rows:
        d = dict(zip(cols, r))
        for k in ("original", "current_amt", "invoiced", "releases"):
            d[k] = float(d[k]) if d.get(k) is not None else 0.0
        data.append(d)
    import math
    return {"available": True, "data": data, "total": total, "page": page,
            "pages": math.ceil(total / limit) if limit else 1}


@router.get("/contracts/summary")
async def nycha_contracts_summary():
    if (nr := _not_ready("nycha_contracts", _CONTRACTS_EMPTY)) is not None:
        return nr
    try:
        return await _cached_async("nycha:contracts:summary", _query_contracts_summary)
    except Exception as exc:
        return _read_failed("contracts summary", exc, _CONTRACTS_EMPTY)


@router.get("/contracts")
async def nycha_contracts(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                          sort: str = "current", order: str = "desc",
                          page: int = 1, limit: int = 50):
    if (nr := _not_ready("nycha_contracts", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    limit = max(1, min(limit, 200))
    key = f"nycha:contracts:{fiscal_year}:{q}:{sort}:{order}:{page}:{limit}"
    try:
        return await _cached_async(key, lambda: _query_contracts_list(fiscal_year, q, sort, order, page, limit))
    except Exception as exc:
        return _read_failed("contracts", exc, _LIST_EMPTY)


_CONTRACT_EXPORT_CAP = 50000
_CONTRACT_EXPORT_COLS = ["contract_id", "vendor", "purpose", "responsibility_center",
                         "award_method", "contract_type", "industry", "funding_source",
                         "pin", "start_date", "end_date", "fiscal_year",
                         "original", "current_amt", "invoiced", "releases"]


def _query_contracts_export(fiscal_year, q, sort, order) -> tuple:
    """CSV of the filtered contract set (contract grain), capped. Returns (csv, n)."""
    cset = _contracts_set(fiscal_year)
    con = _con()
    outer_where, params = "", []
    if q:
        outer_where = "WHERE vendor ILIKE ? OR purpose ILIKE ? OR contract_id ILIKE ?"
        like = f"%{q}%"; params = [like, like, like]
    col = _CONTRACT_SORTS.get(sort, "current_amt")
    order_sql = "ASC" if order == "asc" else "DESC"
    cols = ", ".join(_CONTRACT_EXPORT_COLS)
    rows = con.execute(
        f"SELECT {cols} FROM {cset} {outer_where} "
        # contract_id breaks ties: at the cap, WHICH tied rows made the export was
        # arbitrary (164 of 50,000 rows differed between DuckDB 1.4 and 1.5, all at
        # $4,950, measured 2026-10-01).
        f"ORDER BY {col} {order_sql} NULLS LAST, contract_id LIMIT {_CONTRACT_EXPORT_CAP}", params
    ).fetchall()
    con.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(_CONTRACT_EXPORT_COLS)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue(), len(rows)


@router.get("/contracts/export")
async def nycha_contracts_export(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                                 sort: str = "current", order: str = "desc"):
    """Download the current filtered NYCHA contract set as CSV (capped at 50k)."""
    if not _available("nycha_contracts"):
        raise HTTPException(status_code=404, detail="NYCHA contracts not available")
    try:
        csv_text, n = await to_duckdb_thread(_query_contracts_export, fiscal_year, q, sort, order)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"NYCHA contracts export failed: {exc}")
    return Response(content=csv_text, media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="nycha-contracts-fy{fiscal_year or "all"}.csv"',
        "X-Row-Count": str(n), "X-Row-Cap": str(_CONTRACT_EXPORT_CAP),
    })


# ---------------------------------------------------------------------------
# NYCHA Spending  (per-payment transactions -> partitioned lake, aggregated here)
# ---------------------------------------------------------------------------

# NOTE: aggregate `amount_spent`, NOT `check_amount`. The feed explodes each
# payment (document_id) into thousands of rows — one per development ×
# expense-category — and REPEATS the full check_amount on every row (SUM(check_amount)
# over-counts ~377x, e.g. $1.9T vs the real ~$5B). `amount_spent` is the per-row
# allocated share, so it sums correctly at every grain (category/funding/development).
def _spending_glob(fiscal_year=None) -> str:
    """read_parquet arg for the partitioned NYCHA spending lake (hive-partitioned
    on fiscal_year). One FY, or all FYs."""
    base = _BASE.rstrip("/")
    fy = f"fiscal_year={int(fiscal_year)}" if fiscal_year else "fiscal_year=*"
    return f"'{base}/nycha_spending/{fy}/*.parquet'"


_years_cache: dict = {"ts": 0.0, "val": None}


def _spending_years() -> list:
    """The fiscal-year partitions that ACTUALLY EXIST in the spending lake.

    ⚠⚠ WITHOUT THIS AN OUT-OF-RANGE YEAR IS A 500. The spending lake is the only
    NYCHA domain that is hive-PARTITIONED, so `read_parquet` on
    `fiscal_year=2027/*.parquet` matches no files and DuckDB raises
    `IO Error: No files found` — which the handlers turn into an HTTPException
    plus a Sentry event. Measured 2026-08-26: `fiscal_year=2027` and
    `fiscal_year=1999` both returned **HTTP 500** while 2025 returned 200, and a
    crawler probing years produced DATABOOK-API-33/34. The budget / revenue /
    contracts domains are single files, so an unknown year filters to zero rows
    there — which is why only spending was ever affected.

    Discovered by asking DuckDB for the distinct partition values rather than
    listing a directory, so this keeps working when `_BASE` is an http(s) lake.
    Cached like `_avail_cache` (same 300s), because it changes only when the
    monthly refresh adds a partition.
    """
    now = time.time()
    if _years_cache["val"] is not None and now - _years_cache["ts"] < 300:
        return _years_cache["val"]
    years: list = []
    try:
        con = _con()
        rows = con.execute(
            f"SELECT DISTINCT fiscal_year FROM read_parquet({_spending_glob()}, "
            f"hive_partitioning=true) ORDER BY 1").fetchall()
        con.close()
        years = [int(r[0]) for r in rows if r[0] is not None]
    except Exception as exc:  # noqa: BLE001
        # ⚠ Degrade OPEN, never closed: an empty list here would make every year
        # look nonexistent and empty the explorer. On failure the caller falls
        # through to its previous behaviour (a real query, which may itself fail
        # loudly) rather than silently serving "no data for that year".
        logger.warning("[nycha] spending partition list unavailable: %s", exc_str(exc))
        return []
    _years_cache["val"], _years_cache["ts"] = years, now
    return years


def _spending_fy_missing(fiscal_year) -> bool:
    """True when the caller named a year the lake has no partition for.

    ⚠ A POSITIVE test against the discovered list, and it answers False when the
    list could not be read — see `_spending_years`. `None` (meaning "all years")
    is never missing.
    """
    if fiscal_year is None:
        return False
    years = _spending_years()
    if not years:
        return False
    try:
        return int(fiscal_year) not in years
    except (TypeError, ValueError):
        return True


def _spending_available() -> bool:
    now = time.time()
    if now - _avail_cache["ts"] < 300 and "nycha_spending" in _avail_cache["val"]:
        return _avail_cache["val"]["nycha_spending"]
    ok = False
    try:
        con = _con()
        con.execute(f"SELECT 1 FROM read_parquet({_spending_glob()}, hive_partitioning=true) LIMIT 1").fetchone()
        con.close()
        ok = True
    except Exception as exc:
        # As `_available` (review 2026-11-14 M4): no files is "not ingested"; anything else failed.
        if "No files found" not in exc_str(exc) and not _absent("nycha_spending", exc):
            logger.warning(f"[nycha] spending parquet unreadable: {exc_str(exc)}")
            _avail_why["nycha_spending"] = "unreadable"
            return False
    _avail_why["nycha_spending"] = "ok" if ok else "absent"
    _avail_cache["val"]["nycha_spending"] = ok
    _avail_cache["ts"] = now
    return ok


_SPENDING_EMPTY = {"available": False, "latest_year": None, "totals": {}, "by_year": [],
                   "by_category": [], "by_funding_source": [], "section_8": {}}

# Per-row spend: `amount_spent` is the allocated share for the denormalized
# transaction categories (Section 8 / Contracts / Other), but is NULL for Payroll
# (which has no document_id and isn't row-exploded) — there the real value is in
# check_amount. Using check_amount for the denormalized categories over-counts ~377x;
# COALESCE would pull negative reversal checks. This expression is correct at every
# grain. FY2025 total ~= $6.9B (Section 8 $2.25B / Contracts $2.08B / Payroll $1.43B /
# Other $1.13B), consistent with NYCHA's scale.
_SPEND = ("(CASE WHEN amount_spent IS NOT NULL THEN amount_spent "
          "WHEN spending_category = 'Payroll' THEN check_amount ELSE 0 END)")


def _query_spending_summary() -> dict:
    con = _con()
    con.execute("SET memory_limit='2GB';")
    allsrc = f"read_parquet({_spending_glob()}, hive_partitioning=true)"
    latest = _latest_full_fy(con.execute(f"SELECT MAX(fiscal_year) FROM {allsrc}").fetchone()[0])
    src = f"read_parquet({_spending_glob(latest)}, hive_partitioning=true)"
    total = con.execute(f"SELECT COALESCE(SUM({_SPEND}),0) FROM {src}").fetchone()[0]
    by_year = con.execute(
        f"SELECT fiscal_year, COALESCE(SUM({_SPEND}),0) FROM {allsrc} "
        f"GROUP BY fiscal_year ORDER BY fiscal_year"
    ).fetchall()
    by_cat = con.execute(
        f"SELECT spending_category, COALESCE(SUM({_SPEND}),0) v FROM {src} "
        f"WHERE spending_category IS NOT NULL GROUP BY spending_category ORDER BY v DESC, spending_category LIMIT 15"
    ).fetchall()
    by_fund = con.execute(
        f"SELECT funding_source, COALESCE(SUM({_SPEND}),0) v FROM {src} "
        f"WHERE funding_source IS NOT NULL GROUP BY funding_source ORDER BY v DESC, funding_source LIMIT 15"
    ).fetchall()
    top_v = con.execute(
        f"SELECT vendor, COALESCE(SUM({_SPEND}),0) v FROM {src} "
        f"WHERE vendor IS NOT NULL AND vendor NOT IN ('N/A','') GROUP BY vendor ORDER BY v DESC, vendor LIMIT 15"
    ).fetchall()
    s8 = con.execute(
        f"SELECT CASE WHEN upper(section_8)='Y' THEN 'Section 8' ELSE 'Other' END grp, "
        f"COALESCE(SUM({_SPEND}),0) FROM {src} GROUP BY grp"
    ).fetchall()
    con.close()
    return {
        "available": True,
        "latest_year": int(latest) if latest else None,
        "totals": {"spending": float(total)},
        "by_year": [{"year": int(y), "spending": float(v)} for (y, v) in by_year if y is not None],
        "by_category": [{"category": c, "spending": float(v)} for (c, v) in by_cat],
        "by_funding_source": [{"funding_source": fs, "spending": float(v)} for (fs, v) in by_fund],
        "top_vendors": [{"vendor": v, "spending": float(a)} for (v, a) in top_v],
        "section_8": {grp: float(v) for (grp, v) in s8},
    }


_DEV_SORTS = {"spending": "spending", "development": "development", "payments": "payments"}


def _query_spending_by_development(fiscal_year, sort, order, page, limit) -> dict:
    con = _con()
    con.execute("SET memory_limit='2GB';")
    allsrc = f"read_parquet({_spending_glob()}, hive_partitioning=true)"
    fy = fiscal_year or _latest_full_fy(con.execute(f"SELECT MAX(fiscal_year) FROM {allsrc}").fetchone()[0])
    src = f"read_parquet({_spending_glob(fy)}, hive_partitioning=true)"
    col = _DEV_SORTS.get(sort, "spending")
    order_sql = "ASC" if order == "asc" else "DESC"
    base = (
        f"SELECT responsibility_center AS development, COALESCE(SUM({_SPEND}),0) AS spending, "
        f"COUNT(*) AS payments FROM {src} WHERE responsibility_center IS NOT NULL "
        f"GROUP BY responsibility_center"
    )
    total = con.execute(f"SELECT COUNT(*) FROM ({base}) t").fetchone()[0]
    rows = con.execute(
        f"{base} ORDER BY {col} {order_sql}, development LIMIT ? OFFSET ?",
        [int(limit), (max(page, 1) - 1) * int(limit)]
    ).fetchall()
    con.close()
    import math
    return {
        "available": True, "fiscal_year": int(fy),
        "data": [{"development": r[0], "spending": float(r[1]), "payments": int(r[2])} for r in rows],
        "total": total, "page": page, "pages": math.ceil(total / limit) if limit else 1,
    }


@router.get("/spending/summary")
async def nycha_spending_summary():
    if (nr := _not_ready("nycha_spending", _SPENDING_EMPTY)) is not None:
        return nr
    try:
        return await _cached_async("nycha:spending:summary", _query_spending_summary)
    except Exception as exc:
        return _read_failed("spending summary", exc, _SPENDING_EMPTY)


@router.get("/spending/by-development")
async def nycha_spending_by_development(fiscal_year: Optional[int] = None, sort: str = "spending",
                                        order: str = "desc", page: int = 1, limit: int = 50):
    if (nr := _not_ready("nycha_spending", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    # ⚠ `available: True` with no rows, NOT a 500 and NOT `available: False` — the
    # lake is fine, that year simply has no partition. `fiscal_years` is served so
    # a consumer can tell "no data for 2027" from "we are broken".
    if _spending_fy_missing(fiscal_year):
        return {"available": True, "data": [], "total": 0, "page": 1, "pages": 1,
                "fiscal_year": int(fiscal_year), "fiscal_years": _spending_years()}
    limit = max(1, min(limit, 200))
    key = f"nycha:spending:dev:{fiscal_year}:{sort}:{order}:{page}:{limit}"
    try:
        return await _cached_async(key, lambda: _query_spending_by_development(fiscal_year, sort, order, page, limit))
    except Exception as exc:
        return _read_failed("spending by-development", exc, _LIST_EMPTY)


# --- Spending payment-grain record explorer ---------------------------------
# A "record" = one check-level payment (document_id). The feed explodes each
# payment into many rows (one per development x expense-category) repeating the
# full check_amount, so we collapse to document_id and take MAX(check_amount) as
# the payment total. document_id IS NOT NULL excludes Payroll (aggregate-only in
# the feed — no per-payment records). FY-scoped so each query prunes to one
# partition (~3M rows) instead of the full 22.56M-row lake.
_SPEND_REC_SORTS = {"amount": "amount", "date": "issue_date", "vendor": "vendor"}
_SPEND_REC_SELECT = (
    "SELECT document_id, MAX(vendor) vendor, MAX(issue_date) issue_date, "
    "MAX(check_status) check_status, MAX(contract_id) contract_id, MAX(purpose) purpose, "
    "MAX(purchase_order_type) po_type, MAX(section_8) section_8, MAX(industry) industry, "
    "MAX(spending_category) spending_category, MAX(funding_source) funding_source, "
    "MAX(responsibility_center) responsibility_center, MAX(expense_category) expense_category, "
    "MAX(TRY_CAST(check_amount AS DOUBLE)) amount, "
    "MAX(TRY_CAST(fiscal_year AS INTEGER)) fiscal_year"
)


def _spend_rec_where(fiscal_year, spending_category, section_8):
    where, params = ["document_id IS NOT NULL"], []
    if spending_category:
        where.append("spending_category = ?"); params.append(spending_category)
    if section_8 in ("Y", "N"):
        where.append("section_8 = ?"); params.append(section_8)
    return "WHERE " + " AND ".join(where), params


# The aggregate each sortable column is in _SPEND_REC_SELECT (test_nycha_spending_records_speed
# pins that they match), so the key pass sorts exactly as the full row would.
_SPEND_REC_SORT_EXPR = {"amount": "MAX(TRY_CAST(check_amount AS DOUBLE))",
                        "issue_date": "MAX(issue_date)", "vendor": "MAX(vendor)"}


def _query_spending_records(fiscal_year, q, spending_category, section_8, sort, order, page, limit) -> dict:
    """One row per payment (document_id), paginated.

    ⚠ LATE MATERIALIZATION. 23.1M feed rows collapse to 2.49M payments, and building
    every payment's 13 MAX() columns to keep one page took ~20s cold (measured on prod
    2026-10-01; memory was not the limit: 17.4s at 2 GB). So a first pass aggregates
    only document_id + the sort key (+ the searched columns when `q` is set), picks the
    page, and only the page's payments get their full row. Same rows, same order:
    3.2-5.5s on the same queries. The export (a 50,000-row page) takes the same path.
    """
    con = _con()
    src = f"read_parquet({_spending_glob(fiscal_year)}, hive_partitioning=true)"
    base_where, params = _spend_rec_where(fiscal_year, spending_category, section_8)
    col = _SPEND_REC_SORTS.get(sort, "amount")
    order_sql = "ASC" if order == "asc" else "DESC"
    searched, outer, oparams = "", "", []
    if q:
        # The same aggregates the old full-row filter read: MAX(vendor), MAX(purpose), MAX(contract_id).
        searched = ", MAX(vendor) AS q_vendor, MAX(purpose) AS q_purpose, MAX(contract_id) AS q_contract"
        outer = "WHERE q_vendor ILIKE ? OR q_purpose ILIKE ? OR document_id ILIKE ? OR q_contract ILIKE ?"
        like = f"%{q}%"; oparams = [like, like, like, like]
    keys = (f"SELECT * FROM (SELECT document_id, {_SPEND_REC_SORT_EXPR[col]} AS sort_key{searched} "
            f"FROM {src} {base_where} GROUP BY document_id) k {outer}")
    total = con.execute(f"SELECT COUNT(*) FROM ({keys}) t", params + oparams).fetchone()[0]
    # ⚠ document_id breaks ties: one row per payment, and the crosswalk join cannot
    # repeat one (nycha_vendor_name is its primary key).
    page_ids = (f"SELECT document_id FROM ({keys}) k "
                f"ORDER BY sort_key {order_sql} NULLS LAST, document_id LIMIT ? OFFSET ?")
    xj, xsel = _crosswalk_clause("pay")
    pay = (f"{_SPEND_REC_SELECT} FROM {src} {base_where} "
           f"AND document_id IN ({page_ids}) GROUP BY document_id")
    rows = con.execute(f"WITH pay AS ({pay}) SELECT pay.*{xsel} FROM pay {xj} "
                       f"ORDER BY pay.{col} {order_sql} NULLS LAST, pay.document_id",
                       params + params + oparams + [int(limit), (max(page, 1) - 1) * int(limit)]).fetchall()
    cols = [d[0] for d in con.description]
    con.close()
    data = []
    for r in rows:
        d = dict(zip(cols, r))
        d["amount"] = float(d["amount"]) if d.get("amount") is not None else 0.0
        data.append(d)
    return {"available": True, "data": data, "total": total, "page": page,
            "pages": math.ceil(total / limit) if limit else 1}


@router.get("/spending/records")
async def nycha_spending_records(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                                 spending_category: Optional[str] = None, section_8: Optional[str] = None,
                                 sort: str = "amount", order: str = "desc",
                                 page: int = 1, limit: int = 25):
    if (nr := _not_ready("nycha_spending", {"available": False, "data": [], "total": 0, "page": 1, "pages": 1})) is not None:
        return nr
    # See _spending_years: an unknown partition is an empty result, not a 500.
    if _spending_fy_missing(fiscal_year):
        return {"available": True, "data": [], "total": 0, "page": 1, "pages": 1,
                "fiscal_year": int(fiscal_year), "fiscal_years": _spending_years()}
    limit = max(1, min(limit, 200))
    key = f"nycha:spend:rec:{fiscal_year}:{q}:{spending_category}:{section_8}:{sort}:{order}:{page}:{limit}"
    try:
        return await _cached_async(key, lambda: _query_spending_records(fiscal_year, q, spending_category, section_8, sort, order, page, limit))
    except Exception as exc:
        return _read_failed("spending records", exc, _LIST_EMPTY)


_SPEND_EXPORT_CAP = 50000
_SPEND_EXPORT_COLS = ["document_id", "vendor", "issue_date", "check_status", "contract_id",
                      "spending_category", "funding_source", "responsibility_center",
                      "expense_category", "section_8", "po_type", "industry", "amount",
                      "fiscal_year", "purpose"]


@router.get("/spending/records/export")
async def nycha_spending_records_export(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                                        spending_category: Optional[str] = None, section_8: Optional[str] = None,
                                        sort: str = "amount", order: str = "desc"):
    if not _spending_available():
        raise HTTPException(status_code=404, detail="NYCHA spending not available")
    # An unknown partition exports a header-only CSV rather than 500ing — see
    # _spending_years. The row count is in X-Row-Count either way.
    if _spending_fy_missing(fiscal_year):
        d = {"data": []}
    else:
        try:
            d = await to_duckdb_thread(_query_spending_records, fiscal_year, q,
                                       spending_category, section_8, sort, order, 1, _SPEND_EXPORT_CAP)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"NYCHA spending export failed: {exc_str(exc)}")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(_SPEND_EXPORT_COLS)
    for row in d.get("data", []):
        w.writerow(["" if row.get(c) is None else row.get(c) for c in _SPEND_EXPORT_COLS])
    return Response(content=buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="nycha-payments-fy{fiscal_year or "recent"}.csv"',
        "X-Row-Count": str(len(d.get("data", []))), "X-Row-Cap": str(_SPEND_EXPORT_CAP),
    })


# ---------------------------------------------------------------------------
# NYCHA vendor activity — powers the NYCHA section on the City vendor profile
# (routers/oce.py::get_vendor, via the nycha_vendor_crosswalk reverse lookup).
# ---------------------------------------------------------------------------

class NychaUnreadable(RuntimeError):
    """A lake the vendor activity needs FAILED to read (not "not ingested yet")."""


def _refuse_unreadable(out: dict) -> dict:
    """Raise when a side is None because its lake FAILED to read, so no vendor-activity answer is
    built (or cached) with that side as None, which every reader takes for "no NYCHA activity"
    (review 2026-11-20 M12: the rollup is built once at the 04:00 pre-warm and kept 24 h, so one
    failed read hid NYCHA on every vendor profile for a day). "Absent" (not ingested) stays None."""
    bad = [d for side, d in (("contracts", "nycha_contracts"), ("spending", "nycha_spending"))
           if out[side] is None and _avail_why.get(d) == "unreadable"]
    if bad:
        raise NychaUnreadable(f"unreadable: {', '.join(bad)}")
    return out


def _query_vendor_activity(names: list) -> dict:
    """Aggregate NYCHA contract + spending activity for a set of raw NYCHA vendor
    names (one PASSPort vendor can match several name variants). Contracts at
    contract grain via _contracts_grain; spending as SUM(_SPEND) — the per-row
    allocated share, NOT raw check_amount (the feed repeats check_amount on every
    exploded row, see the _SPEND note) — plus distinct payments (document_id;
    Payroll has none, and vendors don't appear in Payroll anyway)."""
    ph = ", ".join("?" for _ in names)
    out = {"contracts": None, "spending": None}
    if _available("nycha_contracts"):
        con = _con()
        try:
            src = f"read_parquet({_file('nycha_contracts')})"
            n, cur, inv = con.execute(
                f"WITH c AS ({_contracts_grain(src)}) "
                f"SELECT COUNT(*), COALESCE(SUM(current_amt),0), COALESCE(SUM(invoiced),0) "
                f"FROM c WHERE vendor IN ({ph})", names
            ).fetchone()
            out["contracts"] = {"count": int(n), "current": float(cur), "invoiced": float(inv)}
        finally:
            con.close()
    if _spending_available():
        con = _con()
        try:
            con.execute("SET memory_limit='2GB';")
            src = f"read_parquet({_spending_glob()}, hive_partitioning=true)"
            total, pays, min_fy, max_fy = con.execute(
                f"SELECT COALESCE(SUM({_SPEND}),0), COUNT(DISTINCT document_id), "
                f"MIN(fiscal_year), MAX(fiscal_year) FROM {src} WHERE vendor IN ({ph})", names
            ).fetchone()
            out["spending"] = {"total": float(total), "payments": int(pays),
                               "min_year": int(min_fy) if min_fy is not None else None,
                               "max_year": int(max_fy) if max_fy is not None else None}
        finally:
            con.close()
    return _refuse_unreadable(out)


def _query_vendor_rollup() -> dict:
    """Every NYCHA vendor NAME's activity, the figures `_query_vendor_activity` gives for
    that one name, from ONE scan of each lake: {"contracts": {name: {...}} | None,
    "spending": {name: {...}} | None} (None = that lake is unavailable, as there).

    ⚠⚠ WHY (performance #1142, measured on prod 2026-11-18). The vendor profile's NYCHA
    section scanned the whole 21.9M-row spending lake for EACH vendor (`vendor IN (?)`
    prunes nothing): 0.88-1.2 s per crosswalked vendor, the one regularly slow api route
    (`/oce/vendor/{id}`, ~360 `[slow]` lines a day), each scan holding a DuckDB pool
    thread. Crawlers visit many distinct vendors, so the per-name cache rarely hit. This
    rollup is 3.5 s (spending, 43,611 names) + 0.5 s (contracts, 3,523) once a day.
    """
    out = {"contracts": None, "spending": None}
    if _available("nycha_contracts"):
        con = _con()
        try:
            src = f"read_parquet({_file('nycha_contracts')})"
            out["contracts"] = {
                v: {"count": int(n), "current": float(cur), "invoiced": float(inv)}
                for v, n, cur, inv in con.execute(
                    f"WITH c AS ({_contracts_grain(src)}) "
                    f"SELECT vendor, COUNT(*), COALESCE(SUM(current_amt),0), COALESCE(SUM(invoiced),0) "
                    f"FROM c WHERE vendor IS NOT NULL GROUP BY vendor").fetchall()}
        finally:
            con.close()
    if _spending_available():
        con = _con()
        try:
            con.execute("SET memory_limit='2GB';")
            src = f"read_parquet({_spending_glob()}, hive_partitioning=true)"
            out["spending"] = {
                v: {"total": float(total), "payments": int(pays),
                    "min_year": int(lo) if lo is not None else None,
                    "max_year": int(hi) if hi is not None else None}
                for v, total, pays, lo, hi in con.execute(
                    f"SELECT vendor, COALESCE(SUM({_SPEND}),0), COUNT(DISTINCT document_id), "
                    f"MIN(fiscal_year), MAX(fiscal_year) FROM {src} "
                    f"WHERE vendor IS NOT NULL GROUP BY vendor").fetchall()}
        finally:
            con.close()
    return _refuse_unreadable(out)


_ROLLUP_BUILD = threading.Lock()


def _vendor_rollup() -> dict:
    """The daily rollup, built ONCE when cold: concurrent first callers wait on the
    build instead of each scanning the lake. Sync, inside the DuckDB pool."""
    key = "nycha:vendor-rollup"
    hit = _cache_get(key)
    if hit is not _MISS:
        return hit
    with _ROLLUP_BUILD:
        return _cached(key, _query_vendor_rollup)


async def prewarm_vendor_rollup():
    """For main.py's sequential startup pre-warm."""
    await to_duckdb_thread(_vendor_rollup)


# What each NYCHA tab on the org profile asks for when opened with no filters, exactly as
# Organizations.php builds it (limit 25 where the controller sends it, else the endpoint's
# default; each tab's default sort). A cached answer is keyed on these arguments, so they
# must match the controller or the warm fills keys no reader asks for —
# test_nycha_tab_prewarm.py reads the controller's defaults and compares.
TAB_DEFAULTS = {
    "budget": {"records": {"sort": "modified", "limit": 25}},
    "revenue": {"records": {"sort": "recognized", "limit": 25}},
    "contracts": {"list": {"sort": "current", "limit": 25}},
    "spending": {"records": {"sort": "amount", "limit": 25},
                 "by_development": {"sort": "spending", "limit": 50}},
    "vendors": {"list": {"sort": "spending", "limit": 25}},
}


async def prewarm_tab_defaults():
    """Warm every NYCHA tab's unfiltered view (#1516).

    The cache lives in process for 24h, so it empties on every api restart (each deploy
    and the 04:00 restart) and on every review decision (`clear_cache`). The first reader
    after either paid the cold scan: the Contracts tab measured 3.8-5.8s at nginx, eight
    times on 2026-12-02, against 0.06s warm. Sequential, one scan at a time, like main.py's
    pre-warm. Each call is the endpoint itself, so the keys are the ones a request makes."""
    t = TAB_DEFAULTS
    await nycha_budget_summary()
    await nycha_budget_units(fiscal_year=None)
    await nycha_budget_records(fiscal_year=None, q=None, order="desc", page=1, **t["budget"]["records"])
    await nycha_revenue_summary()
    await nycha_revenue_sources(fiscal_year=None)
    await nycha_revenue_records(fiscal_year=None, q=None, order="desc", page=1, **t["revenue"]["records"])
    await nycha_contracts_summary()
    await nycha_contracts(fiscal_year=None, q=None, order="desc", page=1, **t["contracts"]["list"])
    summary = await nycha_spending_summary()
    # The Spending tab opens on the latest year (Organizations.php `$sFy`).
    fy = summary.get("latest_year") if isinstance(summary, dict) else None
    await nycha_spending_by_development(fiscal_year=fy, order="desc", page=1, **t["spending"]["by_development"])
    await nycha_spending_records(fiscal_year=fy, q=None, spending_category=None, section_8=None,
                                 order="desc", page=1, **t["spending"]["records"])
    await nycha_vendors(q=None, order="desc", page=1, **t["vendors"]["list"])


def rewarm_soon() -> None:
    """After `clear_cache`, warm the tabs again in the background (no-op without a loop)."""
    import asyncio
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return

    async def _run():
        try:
            await prewarm_tab_defaults()
        except Exception as exc:  # noqa: BLE001 - a warm that fails leaves the old cold path
            logger.warning("[nycha] tab re-warm failed: %s", exc_str(exc))
    loop.create_task(_run())


_NO_CONTRACTS = {"count": 0, "current": 0.0, "invoiced": 0.0}
_NO_SPENDING = {"total": 0.0, "payments": 0, "min_year": None, "max_year": None}


def vendor_activity_for_names(names: list) -> Optional[dict]:
    """Sync (DuckDB) — call via to_duckdb_thread from async handlers. Returns
    None when the vendor has no NYCHA activity at all, so callers can omit the
    section entirely. Cached daily like the other NYCHA rollups.

    ONE name (1,809 of 1,870 crosswalked vendors) reads the daily rollup. Several names
    keep the exact query: payments are DISTINCT documents, and 45 documents carry more
    than one vendor name, so per-name counts must not be summed."""
    names = sorted({(n or "").strip() for n in names} - {""})
    if not names:
        return None
    if len(names) == 1:
        roll = _vendor_rollup()
        act = {"contracts": None if roll["contracts"] is None
                            else dict(roll["contracts"].get(names[0], _NO_CONTRACTS)),
               "spending": None if roll["spending"] is None
                            else dict(roll["spending"].get(names[0], _NO_SPENDING))}
    else:
        key = "nycha:vendor-activity:" + "|".join(names)
        act = _cached(key, lambda: _query_vendor_activity(names))
    c, s = act.get("contracts"), act.get("spending")
    if not (c and c["count"]) and not (s and (s["payments"] or s["total"])):
        return None
    return act


@router.get("/vendor-activity")
async def nycha_vendor_activity(name: str):
    """NYCHA activity rollup for one exact vendor name (as it appears in the
    NYCHA lake). The vendor profile uses the in-process helper; this endpoint
    exists for direct checks and other consumers."""
    try:
        act = await to_duckdb_thread(vendor_activity_for_names, [name])
    except Exception as exc:
        return _read_failed("vendor activity", exc, {"available": False})
    return {"available": act is not None, **(act or {})}


# ---------------------------------------------------------------------------
# NYCHA vendor directory + NYCHA-native vendor profiles.
# NYCHA is a separate authority; a NYCHA vendor with no PASSPort record (~half of
# contract vendors) has no City vendor profile. This lists ALL NYCHA vendors
# (contracts ∪ spending) with their activity + crosswalk match, so matched
# vendors link to the City profile and unmatched vendors get a NYCHA-native one.
# ---------------------------------------------------------------------------

def _crosswalk_name_to_id() -> dict:
    """name → PASSPort id from the crosswalk parquet (empty when absent / S3 base)."""
    xpath = f"{_BASE.rstrip('/')}/nycha_vendor_crosswalk.parquet"
    if _BASE.lower().startswith("http") or not os.path.exists(xpath):
        return {}
    con = _con()
    try:
        rows = con.execute(
            f"SELECT nycha_vendor_name, passport_supplier_id FROM read_parquet('{xpath}')"
        ).fetchall()
    finally:
        con.close()
    return {n: pid for (n, pid) in rows if pid}


def _query_vendors_all() -> list:
    """Every NYCHA vendor (contracts ∪ spending) with contract count/current/
    invoiced (contract grain), spending total + payment count, and the crosswalk
    vendor_id. Aggregations run once and are merged in Python (~43k vendors); the
    spending GROUP BY scans the full lake (~10s cold) so this is cached daily and
    the endpoint paginates/searches the cached list per request."""
    cagg: dict = {}
    if _available("nycha_contracts"):
        con = _con()
        try:
            src = f"read_parquet({_file('nycha_contracts')})"
            for v, n, cur, inv in con.execute(
                f"WITH grain AS ({_contracts_grain(src)}) "
                f"SELECT vendor, COUNT(*), COALESCE(SUM(current_amt),0), COALESCE(SUM(invoiced),0) "
                f"FROM grain WHERE vendor IS NOT NULL AND vendor <> '' GROUP BY vendor"
            ).fetchall():
                cagg[v] = {"contracts": int(n), "current": float(cur), "invoiced": float(inv)}
        finally:
            con.close()
    sagg: dict = {}
    if _spending_available():
        con = _con()
        try:
            con.execute("SET memory_limit='2GB';")
            src = f"read_parquet({_spending_glob()}, hive_partitioning=true)"
            for v, sp, pay in con.execute(
                f"SELECT vendor, COALESCE(SUM({_SPEND}),0), COUNT(DISTINCT document_id) FROM {src} "
                f"WHERE vendor IS NOT NULL AND vendor NOT IN ('N/A','') GROUP BY vendor"
            ).fetchall():
                sagg[v] = {"spending": float(sp), "payments": int(pay)}
        finally:
            con.close()
    xw = _crosswalk_name_to_id()
    out = []
    for v in set(cagg) | set(sagg):
        c = cagg.get(v, {}); s = sagg.get(v, {})
        out.append({
            "vendor": v,
            "contracts": c.get("contracts", 0), "current": c.get("current", 0.0),
            "invoiced": c.get("invoiced", 0.0),
            "spending": s.get("spending", 0.0), "payments": s.get("payments", 0),
            "vendor_id": xw.get(v),
        })
    return out


_VEND_SORTS = {"spending", "current", "invoiced", "contracts", "payments", "vendor"}


def _vendors_page(q, sort, order, page, limit) -> dict:
    rows = _cached("nycha:vendors:all", _query_vendors_all)
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in (r["vendor"] or "").lower()]
    key = sort if sort in _VEND_SORTS else "spending"
    rev = order != "asc"
    if key == "vendor":
        rows = sorted(rows, key=lambda r: (r["vendor"] or "").lower(), reverse=rev)
    else:
        rows = sorted(rows, key=lambda r: r.get(key) or 0, reverse=rev)
    total = len(rows)
    start = (max(page, 1) - 1) * limit
    return {"available": True, "data": rows[start:start + limit], "total": total,
            "page": page, "pages": math.ceil(total / limit) if limit else 1}


@router.get("/vendors")
async def nycha_vendors(q: Optional[str] = None, sort: str = "spending", order: str = "desc",
                        page: int = 1, limit: int = 25):
    """Searchable/sortable/paginated directory of all NYCHA vendors."""
    if not (_available("nycha_contracts") or _spending_available()):
        empty = {"available": False, "data": [], "total": 0, "page": 1, "pages": 1}
        if "unreadable" in (_avail_why.get("nycha_contracts"), _avail_why.get("nycha_spending")):
            return JSONResponse(status_code=503, content={**empty, "read_failed": True},
                                headers={"Cache-Control": "no-store"})
        return empty
    limit = max(1, min(int(limit), 200))
    try:
        return await to_duckdb_thread(_vendors_page, q, sort, order, page, limit)
    except Exception as exc:
        return _read_failed("vendors", exc, _LIST_EMPTY)


_VEND_EXPORT_CAP = 50000
_VEND_EXPORT_COLS = ["vendor", "vendor_id", "contracts", "current", "invoiced", "spending", "payments"]


@router.get("/vendors/export")
async def nycha_vendors_export(q: Optional[str] = None, sort: str = "spending", order: str = "desc"):
    if not (_available("nycha_contracts") or _spending_available()):
        raise HTTPException(status_code=404, detail="NYCHA vendors not available")
    try:
        d = await to_duckdb_thread(_vendors_page, q, sort, order, 1, _VEND_EXPORT_CAP)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"NYCHA vendors export failed: {exc}")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(_VEND_EXPORT_COLS)
    for row in d.get("data", []):
        w.writerow(["" if row.get(c) is None else row.get(c) for c in _VEND_EXPORT_COLS])
    return Response(content=buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="nycha-vendors.csv"',
        "X-Row-Count": str(len(d.get("data", []))), "X-Row-Cap": str(_VEND_EXPORT_CAP),
    })


def _vendor_crosswalk_id(name: str, con=None) -> Optional[str]:
    """`con`: a caller's open connection, reused (the contract page reads everything on one)."""
    xpath = f"{_BASE.rstrip('/')}/nycha_vendor_crosswalk.parquet"
    if _BASE.lower().startswith("http") or not os.path.exists(xpath):
        return None
    own = con is None
    con = _con() if own else con
    try:
        r = con.execute(
            f"SELECT passport_supplier_id FROM read_parquet('{xpath}') "
            f"WHERE nycha_vendor_name = ? AND passport_supplier_id IS NOT NULL LIMIT 1", [name]
        ).fetchone()
    finally:
        if own:
            con.close()
    return r[0] if r else None


def _query_vendor_contracts(name: str) -> list:
    """Contract-grain rows for one exact NYCHA vendor name (capped)."""
    if not _available("nycha_contracts"):
        return []
    con = _con()
    try:
        src = f"(SELECT * FROM read_parquet({_file('nycha_contracts')}) WHERE vendor = ?)"
        rows = con.execute(
            f"WITH c AS ({_contracts_grain(src)}) SELECT c.* FROM c "
            f"ORDER BY current_amt DESC NULLS LAST, contract_id LIMIT 500", [name]
        ).fetchall()
        cols = [d[0] for d in con.description]
    finally:
        con.close()
    data = []
    for r in rows:
        d = dict(zip(cols, r))
        for k in ("original", "current_amt", "invoiced", "releases"):
            d[k] = float(d[k]) if d.get(k) is not None else 0.0
        data.append(d)
    return data


def _vendor_profile(name: str) -> dict:
    act = vendor_activity_for_names([name])
    return {
        "available": act is not None,
        "vendor": name,
        "vendor_id": _vendor_crosswalk_id(name),
        "contracts": (act or {}).get("contracts"),
        "spending": (act or {}).get("spending"),
        "contract_list": _query_vendor_contracts(name),
    }


@router.get("/vendor")
async def nycha_vendor(name: str):
    """NYCHA-native vendor profile (rollup + contract list) for one exact vendor
    name. `vendor_id` is set when the vendor IS crosswalked — the frontend then
    redirects to the richer City vendor profile instead of rendering this."""
    try:
        return await to_duckdb_thread(_vendor_profile, name)
    except Exception as exc:
        return _read_failed("vendor profile", exc, {"available": False, "vendor": name, "contract_list": [], "contracts": None, "spending": None})


# ---------------------------------------------------------------------------
# NYCHA individual contract profile — contract-grain detail + actual payments
# (the spending lake carries the same contract_id, and DuckDB prunes on it fast).
# ---------------------------------------------------------------------------

def _query_nycha_contract(cid: str) -> Optional[dict]:
    """ONE connection, and ONE read of the spending lake: the contract's rows go to a temp table the three
    payment figures read (performance #1142: three connections and three lake scans took 1.0-1.4s quiet
    and 7.8s in a burst; this reads 0.2-0.3s). A fresh connection, so the temp table is this call's own."""
    if not _available("nycha_contracts"):
        return None
    con = _con()
    try:
        src = f"(SELECT * FROM read_parquet({_file('nycha_contracts')}) WHERE contract_id = ?)"
        row = con.execute(f"WITH c AS ({_contracts_grain(src)}) SELECT c.* FROM c LIMIT 1", [cid]).fetchone()
        if not row:
            return None
        contract = dict(zip([d[0] for d in con.description], row))
        for k in ("original", "current_amt", "invoiced", "releases"):
            contract[k] = float(contract[k]) if contract.get(k) is not None else 0.0

        vid = _vendor_crosswalk_id(contract["vendor"], con) if contract.get("vendor") else None

        payments = None
        spending = _spending_available()
        if not spending and _avail_why.get("nycha_spending") == "unreadable":
            # The lake FAILED to read: the page says its payments could not be loaded, never shows
            # the contract as if none were recorded (review 2026-11-22 C12). Not ingested = None.
            payments = {"read_failed": True}
        if spending:
            con.execute("SET memory_limit='2GB';")
            lake = f"read_parquet({_spending_glob()}, hive_partitioning=true)"
            con.execute(f"CREATE TEMP TABLE pay_rows AS SELECT * FROM {lake} WHERE contract_id = ?", [cid])
            total, cnt, mn, mx = con.execute(
                f"SELECT COALESCE(SUM({_SPEND}),0), COUNT(DISTINCT document_id), "
                f"MIN(fiscal_year), MAX(fiscal_year) FROM pay_rows"
            ).fetchone()
            by_year = con.execute(
                f"SELECT fiscal_year, COALESCE(SUM({_SPEND}),0) FROM pay_rows "
                f"GROUP BY fiscal_year ORDER BY fiscal_year"
            ).fetchall()
            plist = con.execute(
                f"WITH pay AS ({_SPEND_REC_SELECT} FROM pay_rows "
                f"WHERE document_id IS NOT NULL GROUP BY document_id) "
                f"SELECT * FROM pay ORDER BY amount DESC NULLS LAST, document_id LIMIT 100"
            ).fetchall()
            pcols = [d[0] for d in con.description]
            plist_out = []
            for r in plist:
                d = dict(zip(pcols, r))
                d["amount"] = float(d["amount"]) if d.get("amount") is not None else 0.0
                plist_out.append(d)
            payments = {
                "total": float(total), "count": int(cnt),
                "min_year": int(mn) if mn is not None else None,
                "max_year": int(mx) if mx is not None else None,
                "by_year": [{"year": int(y), "spending": float(v)} for (y, v) in by_year if y is not None],
                "list": plist_out,
            }
    finally:
        con.close()
    return {"available": True, "contract": contract, "vendor_id": vid, "payments": payments}


def search_vendors(term: str, limit: int = 8) -> list:
    """Name search over NYCHA CONTRACT vendors for global-search federation.
    Scoped to the contracts parquet (small/fast, pruned by the ILIKE before the
    grain) rather than the full 43k contracts∪spending aggregate, so the navbar
    typeahead stays snappy — the meaningful NYCHA-only vendors (e.g. ADAMS
    EUROPEAN) are contract vendors. Attaches the crosswalk vendor_id so matched
    names can link to the City profile. Not ingested yet: []. A read that FAILED raises, so the
    search marks its answer incomplete instead of reading "no NYCHA vendor" (review 2026-11-20 L22)."""
    term = (term or "").strip()
    if not term:
        return []
    if not _available("nycha_contracts"):
        if _avail_why.get("nycha_contracts") == "unreadable":
            raise RuntimeError("nycha_contracts parquet unreadable")
        return []
    try:
        con = _con()
        try:
            # The caller's text is a LITERAL: `\`, `%`, `_` escaped, and DuckDB has no default escape
            # character, so it is named (review 2026-11-14 L28).
            src = (f"(SELECT * FROM read_parquet({_file('nycha_contracts')}) "
                   "WHERE vendor ILIKE ? ESCAPE '\\')")
            esc = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            rows = con.execute(
                f"WITH c AS ({_contracts_grain(src)}) "
                f"SELECT vendor, COUNT(*) contracts, COALESCE(SUM(current_amt),0) cur "
                f"FROM c WHERE vendor IS NOT NULL AND vendor <> '' "
                f"GROUP BY vendor ORDER BY cur DESC, vendor LIMIT ?",  # `current` is a reserved word
                [f"%{esc}%", int(limit)]
            ).fetchall()
        finally:
            con.close()
    except Exception as exc:
        logger.warning(f"[nycha] search_vendors failed for {term!r}: {exc_str(exc)}")
        raise
    xw = _crosswalk_name_to_id()
    return [{"vendor": v, "contracts": int(n), "current": float(cur), "vendor_id": xw.get(v)}
            for (v, n, cur) in rows]


@router.get("/contract")
async def nycha_contract(id: str):
    """Individual NYCHA contract profile: contract-grain detail + actual payments
    (from the spending lake, matched on contract_id)."""
    try:
        data = await to_duckdb_thread(_query_nycha_contract, id)
    except Exception as exc:
        return _read_failed("contract profile", exc, {"available": False})
    if data is None:
        # A lake that FAILED to read is not "no such contract" (the page's 404) (review 2026-11-20 M11).
        if _avail_why.get("nycha_contracts") == "unreadable":
            return _read_failed("contract profile", NychaUnreadable("nycha_contracts unreadable"), {"available": False})
        return {"available": False}
    if (data.get("payments") or {}).get("read_failed"):
        # The contract read; its payments did not. Never edge-cached: the next request tries again.
        return JSONResponse(content=data, headers={"Cache-Control": "no-store"})
    return data
