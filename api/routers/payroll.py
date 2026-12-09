"""
Payroll — the Finances section's Payroll page, from NYC Open Data's Citywide
Payroll (k397-673e, `payrolldata`), read through the two tables
build_org_workforce.py builds after every payroll load:

    payroll_fy_agency   fiscal year x identity (the org, else the payroll's own
                        agency name), every payrolldata row counted
    payroll_fy_title    the same, x title

⚠⚠ WHY NOT CHECKBOOK ANY MORE (owner, 2026-10-27). This page used to read
Checkbook's payroll, which reports uniformed overtime as $0 and files it under
other payments: Police Officer, Sergeant, Lieutenant and Firefighter all read
overtime 0. Measured FY2025: NYPD overtime $145M there against $1.09B here,
citywide $795M against $2.92B, while civilian agencies agree (DOT $102M / $103M).
Open Data is also what the org Workforce tab and the MCP salary tools read, so the
site now has ONE payroll.

Money, named for what it is: `regular` is Regular Gross Paid (NOT total pay),
`overtime` is Total OT Paid, `other` is Total Other Pay, and `total_pay` is the sum
of the three. `people` is a distinct person key (name + agency start date) WITHIN
one agency, so a citywide sum counts someone twice only if two agencies paid them
in the year. `avg_annual_base` averages Base Salary over the `per Annum` rows.

Every endpoint answers `available: false` with an empty shape while the tables are
absent (a fresh box, before the first build), never a 500.
"""
from __future__ import annotations

import io
import csv
import math
import datetime
import logging
from typing import Optional

import asyncpg
from cachetools import TTLCache
from fastapi import APIRouter, HTTPException, Response

from postgrex import PostgresModelAsync
from modules import agencyalias
from modules.errfmt import exc_str
# ⚠ IMPORTED, NOT REIMPLEMENTED — `_fy_of` is the site's one definition of the NYC
# fiscal year (Jul 1-Jun 30, labelled by end year). routers/licenses.py imports it
# for exactly this purpose; a second copy here could drift and would then disagree
# with every other chart about which year is still in progress.
from routers.oce import _fy_of

router = APIRouter(prefix="/oce/payroll", tags=["payroll"])
logger = logging.getLogger("routers.payroll")

SOURCE = "NYC Open Data Citywide Payroll (k397-673e)"
AGENCY_TABLE = "payroll_fy_agency"
TITLE_TABLE = "payroll_fy_title"

_MEMO_TTL = 3600  # the tables change once per payroll load; an hour bounds staleness
# ⚠ BOUNDED. Keys embed the caller's q/agency, so a plain dict grew one entry per
# distinct search for an hour with no eviction (Alix's full review 2026-11-10,
# M15). Same TTL, least recently used evicted past maxsize. Only the event loop
# touches it (Postgres, no thread offload), so it needs no lock.
# Guarded by test_bounded_request_caches.py.
_MEMO_MAX = 512
_MEMO: TTLCache = TTLCache(maxsize=_MEMO_MAX, ttl=_MEMO_TTL)
_MISS = object()

_AVG = "CASE WHEN sum(annual_base_count) > 0 THEN sum(annual_base_sum) / sum(annual_base_count) END"

_EMPTY = {"available": False, "source": SOURCE, "latest_year": None, "totals": {},
          "by_year": [], "partial": [], "by_agency": [], "by_title": []}
_EMPTY_PAGE = {"available": False, "source": SOURCE, "data": [], "total": 0, "page": 1, "pages": 1}


# Records whose agency the build took from the Payroll Number because the City
# published the row with no agency name (build_org_workforce: FY2026, 2026-11-30).
# Read through to_jsonb so a table built before the column existed reads 0, never
# an error: the api may start before the tables are rebuilt.
_BY_NUMBER = "coalesce((to_jsonb(a) ->> 'named_by_number')::int, 0)"


async def _rows(sql: str, params=()):
    return await PostgresModelAsync.select_safe(sql, list(params))


async def _memo(key: str, make):
    """An hour's memo of an awaited result. Postgres, not DuckDB: nothing to offload."""
    hit = _MEMO.get(key, _MISS)
    if hit is not _MISS:
        return hit
    data = await make()
    _MEMO[key] = data
    return data


def _f(v) -> float:
    return float(v) if v is not None else 0.0


def _split_years(rows, cur_fy: int):
    """(complete, partial) by the CLOCK, not by MAX(fiscal_year).

    Open Data publishes whole years, so normally there is no partial year at all;
    the split stays because a mid-year load would otherwise draw a few months of pay
    as a collapse. Partial years are REPORTED, never dropped: `by_year` + `partial`
    accounts for every year in the table."""
    yrs = [{"year": int(r["fiscal_year"]), "total_pay": _f(r["total_pay"]), "overtime": _f(r["ot"])}
           for r in rows if r.get("fiscal_year") is not None]
    return [y for y in yrs if y["year"] < cur_fy], [y for y in yrs if y["year"] >= cur_fy]


def _latest(complete) -> Optional[int]:
    return max((y["year"] for y in complete), default=None)


def _money(r: dict) -> dict:
    """One row's money and counts, named for what each is."""
    out = {"total_pay": _f(r.get("total_pay")), "regular": _f(r.get("regular")),
           "overtime": _f(r.get("ot")), "other": _f(r.get("other")),
           "people": int(r.get("people") or 0), "records": int(r.get("records") or 0)}
    avg = r.get("avg_annual_base")
    out["avg_annual_base"] = float(avg) if avg is not None else None
    return out


def _shape_summary(years, totals, by_agency, by_title, cur_fy) -> dict:
    complete, partial = _split_years(years, cur_fy)
    latest = _latest(complete)
    t = _money(totals or {})
    t["ot_share"] = (t["overtime"] / t["total_pay"]) if t["total_pay"] else 0.0
    return {
        "available": True, "source": SOURCE, "latest_year": latest,
        "totals": t,
        "by_year": complete,
        "partial": partial,
        "by_agency": [{"org_id": r.get("org_id"), "agency": r.get("agency_name"), **_money(r)} for r in by_agency],
        "by_title": [{"title": r.get("title"), **_money(r)} for r in by_title],
    }


async def _year_rows():
    return await _rows(
        f"SELECT fiscal_year, sum(total_pay) AS total_pay, sum(ot) AS ot "
        f"FROM {AGENCY_TABLE} GROUP BY fiscal_year ORDER BY fiscal_year")


async def _resolve_fy(fiscal_year: Optional[int]) -> Optional[int]:
    if fiscal_year:
        return int(fiscal_year)
    complete, _ = _split_years(await _year_rows(), _fy_of(datetime.date.today().isoformat()) or 0)
    return _latest(complete)


async def _query_summary(fiscal_year: Optional[int] = None) -> dict:
    cur_fy = _fy_of(datetime.date.today().isoformat()) or 0
    years = await _year_rows()
    newest = _latest(_split_years(years, cur_fy)[0])
    # `fiscal_year` moves the tiles, agencies and titles together (the Finances
    # pages' year picker); `latest_year` stays the default year.
    known = {int(y["fiscal_year"]) for y in years if y.get("fiscal_year") is not None}
    latest = int(fiscal_year) if fiscal_year and int(fiscal_year) in known else newest
    if latest is None:
        return {**_EMPTY, "available": True}
    totals = (await _rows(
        f"SELECT sum(total_pay) AS total_pay, sum(regular) AS regular, sum(ot) AS ot, "
        f"sum(other) AS other, sum(people) AS people, sum(records) AS records, {_AVG} AS avg_annual_base "
        f"FROM {AGENCY_TABLE} WHERE fiscal_year = $1", [latest]))[0]
    by_agency = await _rows(
        f"SELECT org_id, agency_name, total_pay, regular, ot, other, people, records, "
        f"CASE WHEN annual_base_count > 0 THEN annual_base_sum / annual_base_count END AS avg_annual_base "
        f"FROM {AGENCY_TABLE} WHERE fiscal_year = $1 "
        f"ORDER BY total_pay DESC NULLS LAST, agency_name LIMIT 15", [latest])
    # A title held at several agencies is ONE row here: summed across them.
    by_title = await _rows(
        f"SELECT title, sum(total_pay) AS total_pay, sum(regular) AS regular, sum(ot) AS ot, "
        f"sum(other) AS other, sum(people) AS people, sum(records) AS records, {_AVG} AS avg_annual_base "
        f"FROM {TITLE_TABLE} WHERE fiscal_year = $1 "
        f"GROUP BY title ORDER BY total_pay DESC NULLS LAST, title LIMIT 15", [latest])
    out = _shape_summary(years, totals, by_agency, by_title, cur_fy)
    out["latest_year"], out["fiscal_year"] = newest, latest
    return out


@router.get("/summary")
async def payroll_summary(fiscal_year: Optional[int] = None):
    try:
        return await _memo(f"summary:{fiscal_year}", lambda: _query_summary(fiscal_year))
    except asyncpg.exceptions.UndefinedTableError:
        return _EMPTY
    except Exception as exc:
        logger.error(f"[payroll] summary failed: {exc_str(exc)}")
        raise HTTPException(status_code=500, detail="Payroll summary failed")


# Sort keys -> SQL. The old Checkbook keys still map, so a bookmarked URL keeps working.
_AGENCY_SORTS = {"total_pay": "total_pay", "gross": "total_pay", "regular": "regular", "base": "regular",
                 "overtime": "ot", "other": "other", "people": "people", "records": "records",
                 "avg_annual_base": "avg_annual_base", "avg_salary": "avg_annual_base",
                 "agency": "agency_name"}


async def _org_names(ids) -> dict:
    """{org id as text: the register's name} (agencyalias.org_names), so the Payroll
    page names an agency as the Budget and Revenue pages and its own page do; the
    payroll's own string ("DEPT OF ED PEDAGOGICAL") stays in `agency`."""
    ids = [int(i) for i in ids if i and str(i).isdigit()]
    if not ids:
        return {}
    try:
        got = await agencyalias.org_names(PostgresModelAsync, ids, logger)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[payroll] org names unavailable: {exc_str(exc)}")
        return {}
    return {str(k): v for k, v in got.items()}


async def _query_agencies(fiscal_year, sort, order, page, limit) -> dict:
    fy = await _resolve_fy(fiscal_year)
    if fy is None:
        return {**_EMPTY_PAGE, "available": True, "fiscal_year": None}
    col = _AGENCY_SORTS.get(sort, "total_pay")
    order_sql = "ASC" if order == "asc" else "DESC"
    total = int((await _rows(f"SELECT count(*) AS n FROM {AGENCY_TABLE} WHERE fiscal_year = $1", [fy]))[0]["n"])
    rows = await _rows(
        f"SELECT org_id, agency_name, total_pay, regular, ot, other, people, records, "
        f"CASE WHEN annual_base_count > 0 THEN annual_base_sum / annual_base_count END AS avg_annual_base, "
        f"{_BY_NUMBER} AS named_by_number "
        f"FROM {AGENCY_TABLE} a WHERE fiscal_year = $1 "
        f"ORDER BY {col} {order_sql} NULLS LAST, agency_name LIMIT $2 OFFSET $3",
        [fy, int(limit), (max(page, 1) - 1) * int(limit)])
    names = await _org_names([r.get("org_id") for r in rows])
    return {"available": True, "source": SOURCE, "fiscal_year": fy,
            "data": [{"org_id": r.get("org_id"), "agency": r.get("agency_name"),
                      "name": names.get(str(r.get("org_id"))), **_money(r),
                      "named_by_payroll_number": bool(r.get("named_by_number"))} for r in rows],
            "total": total, "page": page, "pages": math.ceil(total / limit) if limit else 1}


@router.get("/agencies")
async def payroll_agencies(fiscal_year: Optional[int] = None, sort: str = "total_pay",
                           order: str = "desc", page: int = 1, limit: int = 50):
    limit = max(1, min(limit, 200))
    key = f"agencies:{fiscal_year}:{sort}:{order}:{page}:{limit}"
    try:
        return await _memo(key, lambda: _query_agencies(fiscal_year, sort, order, page, limit))
    except asyncpg.exceptions.UndefinedTableError:
        return _EMPTY_PAGE
    except Exception as exc:
        logger.error(f"[payroll] agencies failed: {exc_str(exc)}")
        raise HTTPException(status_code=500, detail="Payroll agencies failed")


# --- record explorer: one row per agency and title -----------------------------
_REC_SORTS = {**_AGENCY_SORTS, "title": "title"}


def _like_escape(s: str) -> str:
    """A caller's text as a LITERAL inside an ILIKE pattern (Postgres's escape character is `\\`)."""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _records_where(fy, q, agency):
    """(WHERE sql, params). `agency` is an org id (digits) or the payroll's own name."""
    where, params = ["fiscal_year = $1"], [fy]
    if agency:
        agency = agency.strip()
        if agency.isdigit():
            params.append(agency); where.append(f"org_id = ${len(params)}")
        else:
            params.append(agency); where.append(f"agency_name = ${len(params)}")
    if q:
        params.append(f"%{_like_escape(q.strip())}%")   # a LITERAL: review 2026-11-14 L28
        n = len(params)
        where.append(f"(title ILIKE ${n} OR agency_name ILIKE ${n})")
    return "WHERE " + " AND ".join(where), params


async def _query_records(fiscal_year, q, agency, sort, order, page, limit) -> dict:
    fy = await _resolve_fy(fiscal_year)
    if fy is None:
        return {**_EMPTY_PAGE, "available": True, "fiscal_year": None}
    where_sql, params = _records_where(fy, q, agency)
    col = _REC_SORTS.get(sort, "total_pay")
    order_sql = "ASC" if order == "asc" else "DESC"
    total = int((await _rows(f"SELECT count(*) AS n FROM {TITLE_TABLE} {where_sql}", params))[0]["n"])
    n = len(params)
    # ⚠ agency_name, title break ties: within one fiscal year they are the table's grain.
    rows = await _rows(
        f"SELECT org_id, agency_name, title, total_pay, regular, ot, other, people, records, "
        f"CASE WHEN annual_base_count > 0 THEN annual_base_sum / annual_base_count END AS avg_annual_base "
        f"FROM {TITLE_TABLE} {where_sql} "
        f"ORDER BY {col} {order_sql} NULLS LAST, agency_name, title LIMIT ${n + 1} OFFSET ${n + 2}",
        params + [int(limit), (max(page, 1) - 1) * int(limit)])
    return {"available": True, "source": SOURCE, "fiscal_year": fy,
            "data": [{"org_id": r.get("org_id"), "agency": r.get("agency_name"), "title": r.get("title"),
                      **_money(r)} for r in rows],
            "total": total, "page": page, "pages": math.ceil(total / limit) if limit else 1}


@router.get("/records")
async def payroll_records(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                          agency: Optional[str] = None, sort: str = "total_pay",
                          order: str = "desc", page: int = 1, limit: int = 25):
    limit = max(1, min(limit, 200))
    key = f"rec:{fiscal_year}:{q}:{agency}:{sort}:{order}:{page}:{limit}"
    try:
        return await _memo(key, lambda: _query_records(fiscal_year, q, agency, sort, order, page, limit))
    except asyncpg.exceptions.UndefinedTableError:
        return _EMPTY_PAGE
    except Exception as exc:
        logger.error(f"[payroll] records failed: {exc_str(exc)}")
        raise HTTPException(status_code=500, detail="Payroll records failed")


_EXPORT_CAP = 50000
_EXPORT_COLS = ["fiscal_year", "org_id", "agency", "title", "total_pay", "regular",
                "overtime", "other", "people", "records", "avg_annual_base"]


@router.get("/records/export")
async def payroll_records_export(fiscal_year: Optional[int] = None, q: Optional[str] = None,
                                 agency: Optional[str] = None, sort: str = "total_pay",
                                 order: str = "desc"):
    try:
        d = await _query_records(fiscal_year, q, agency, sort, order, 1, _EXPORT_CAP)
    except asyncpg.exceptions.UndefinedTableError:
        raise HTTPException(status_code=404, detail="Payroll not available")
    except Exception as exc:
        logger.error(f"[payroll] export failed: {exc_str(exc)}")
        raise HTTPException(status_code=500, detail="Payroll export failed")
    fy = d.get("fiscal_year")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(_EXPORT_COLS)
    for row in d.get("data", []):
        row = {**row, "fiscal_year": fy}
        w.writerow(["" if row.get(c) is None else row.get(c) for c in _EXPORT_COLS])
    return Response(content=buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": f'attachment; filename="nyc-payroll-fy{fy or "latest"}.csv"',
        "X-Row-Count": str(len(d.get("data", []))), "X-Row-Cap": str(_EXPORT_CAP),
        "X-Source": SOURCE,
    })
