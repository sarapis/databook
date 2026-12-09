from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from typing import Annotated, Optional, List, Dict, Any
from urllib.parse import quote_plus
import asyncio
import duckdb
import os
import math
import json
import re
import time
import csv
import glob
import io
import threading
import logging
from collections import OrderedDict
from datetime import date, datetime, timezone
from postgrex import PostgresModelAsync  # ONE pool per process: test_one_postgres_pool.py
from modules.duckpool import to_duckdb_thread, timed_cursor
from modules.errfmt import exc_str
from modules.pgint import INT4_MAX, Int4Id
# ⚠ The ONE owner of what "digital" means. Seven call sites used to interpolate
# their own vendor_tags IN-lists; the scope (and the tag->derived migration
# gate) now lives in modules/digitalscope.py. Do not query vendor_tags here.
from modules import digitalscope
from modules import webestate
from modules import agencyalias
from modules import orgname  # an org's shown name: one owner
# ⚠ The ONE owner of whether a contract's amount is committed money or a CEILING
# an agency may buy against. Three surfaces used to make that judgement
# separately (the queue headline, the vendor profile's contract list, and the
# lock-in denominator) and none of them made it at all — so 43% of the queue's
# headline was ceiling money captioned as spend. Do not re-derive the MA/MMA
# rule here; `startswith("MA")` silently misses MMA, which is $23.4B.
from modules import contractkind
from modules import contractgrain
from modules import spendgrain  # City payments vs sub-vendor rows: one owner
from modules import solicitationlink
from modules import queuebreakdown
from modules import contractterm
# ⚠ Purchase-class resolution (product grain, family fallback). The Renewal Queue
# and the Licenses page MUST resolve a contract's class through the same module or
# they can disagree about which question a contract deserves — which is how $6.8M
# of AWS ended up rated "low replaceability" and invisible.
from modules import licenseclass
# ⚠ The shared "expiring" window. Both pages used to type the horizon themselves.
from modules import licensewindow
from modules import reviewquestions
from modules import typedrecords
# ⚠ Vendor-name -> supplier id as a MAP, never a join. See the module docstring:
# 48 names hold >1 row in `vendors`, and the join duplicated a contract.
from modules import vendorids
from modules import procmethod  # route labels: one owner (test_identity_grouping)
from modules import masterfigures  # where a master's figures come from, and their as-of: one owner
from modules import vendorhq  # where a vendor is HQ'd: one owner (the map + /admin/vendor-hq)
# ⚠ The Overview's headline lens. The segment axis and the drill-down predicate live
# in ONE module so the bar and the filtered table cannot disagree about what a
# segment contains — see its docstring for why "licences" is not a function.
from modules import techsegments
# ⚠ Unregistered purchasing vehicles. Section-level, `ceiling` never `value`, and
# never merged into a total.
from modules import pipelinevehicles
from modules import solicitationscope  # upcoming tech solicitations: one owner of the rules

logger = logging.getLogger(__name__)

# How many agency rows the LEGACY /digital-reform/charts endpoint serves (nothing
# in the app reads it), cut AFTER `agencyalias.group_by_org`. ⚠ The live pie in
# /digital-reform/all serves EVERY agency: a cap there dropped 37 agencies out of
# the remainder wedge (audit H1, 2026-10-20) — `_slices` folds the whole list.
_AGENCY_CHART_TOP = 8

# ⚠ An unrecorded procurement route is its OWN bucket and never folds into a
# real one. A constant rather than a literal because the SQL writes it and the
# consumer greys it, and two spellings would put the abstention in a hue.
_METHOD_UNRECORDED = "Not recorded"

router = APIRouter(
    prefix="/oce",
    tags=["Procurement (OCE)"],
    responses={404: {"description": "Not found"}},
)

# Spending data lake location. Historically AWS S3 (public-read, queried over
# HTTPS); set SPENDING_DATA_BASE to a local directory to serve the Parquet off
# local disk instead (Hetzner-local, no AWS creds, faster, and DuckDB can glob so
# the per-year chunk map is unused). The value is a base under which the tree is
# `fiscal_year=<FY>/*.parquet`. A "http(s)://" value = S3 mode; anything else =
# local-directory mode. Reversible: flip the env back to the S3 URL.
S3_HTTPS_BASE = "https://nyc-databook-spending.s3.amazonaws.com"
SPENDING_DATA_BASE = os.environ.get("SPENDING_DATA_BASE", S3_HTTPS_BASE).rstrip("/")


def _spending_base_is_local() -> bool:
    return not SPENDING_DATA_BASE.startswith(("http://", "https://"))

# In-memory cache for dashboard stats (expensive S3 Parquet + multi-query aggregation)
# Refreshed explicitly after each daily scheduler cycle; TTL is a safety net.
_dashboard_cache: Dict[str, Any] = {'data': None, 'timestamp': 0}
DASHBOARD_CACHE_TTL = 90000  # 25 hours — just over 1 scheduler cycle as safety net

# In-memory LRU cache for the digital-reform combined endpoint (also used by the
# agency-procurement profile). BOUNDED on purpose: the cache key includes the
# request's page/sort/filter params, so a scraper hammering the endpoint with
# randomized params (e.g. negative page numbers) produces a distinct key per hit.
# With an unbounded dict those keys accumulated forever, growing memory until the
# container hit its cgroup limit and got OOM-killed. The size cap + LRU eviction
# make that impossible; param normalization (see get_digital_reform_all) also
# collapses functionally-identical requests onto one key so the cache stays useful.
_digital_reform_cache: "OrderedDict[str, Any]" = OrderedDict()
DIGITAL_REFORM_CACHE_TTL = 86400  # 24 hours — data refreshes daily
DIGITAL_REFORM_CACHE_MAX = 256    # hard cap on distinct cached param combinations


def _dr_cache_get(key: str):
    """Bounded-LRU read: return fresh cached data, or None (dropping expired)."""
    entry = _digital_reform_cache.get(key)
    if entry is None:
        return None
    if (time.time() - entry['ts']) >= DIGITAL_REFORM_CACHE_TTL:
        _digital_reform_cache.pop(key, None)
        return None
    _digital_reform_cache.move_to_end(key)
    return entry['data']


def _dr_cache_set(key: str, data) -> None:
    """Bounded-LRU write: store, mark most-recently-used, and evict oldest beyond
    the cap so unbounded distinct keys can't grow memory without limit."""
    _digital_reform_cache[key] = {'data': data, 'ts': time.time()}
    _digital_reform_cache.move_to_end(key)
    while len(_digital_reform_cache) > DIGITAL_REFORM_CACHE_MAX:
        _digital_reform_cache.popitem(last=False)

# ⚠⚠ THE PARAM-INDEPENDENT HALF OF /digital-reform/all, CACHED SEPARATELY —
# and this is what stops a crawler taking the site down.
#
# Seven of the ten payload blocks are whole-universe aggregates that do not vary
# with ANY page/sort/filter parameter. Verified by hashing each block across two
# wildly different parameter sets (different pages, sorts, search terms, years,
# agencies, licence flags, products and segments): stats, charts, composition,
# pipeline, calendar, award_by_start_year and contract_options were byte-
# identical; only vendors, contracts and expiring differed.
#
# They were nonetheless recomputed on every miss of the full-param cache — and
# that cache CANNOT HELP under crawling, because it is keyed on every parameter
# and capped at DIGITAL_REFORM_CACHE_MAX (256) while a distributed crawler
# produced 2,854 distinct keys in 20 minutes. The LRU thrashed, so nearly every
# request paid the full cost: ~11-17s, against pm.max_children = 15. All 15
# php-fpm workers blocked and the ENTIRE SITE returned 504 — 18,947 in one hour
# on 2026-08-31.
#
# ⭐ This cache is keyed ONLY on the scope mode, so it holds one or two entries
# and can never thrash however many parameter combinations arrive. That is the
# property that matters, not the hit rate.
_dr_shared_cache: Dict[str, Any] = {}


def _dr_shared_get(key: str):
    entry = _dr_shared_cache.get(key)
    if entry is None:
        return None
    if (time.time() - entry['ts']) >= DIGITAL_REFORM_CACHE_TTL:
        _dr_shared_cache.pop(key, None)
        return None
    return entry['data']


def _dr_shared_set(key: str, data) -> None:
    # ⚠ No LRU and no cap NEEDED — the key space is the scope mode, so this holds
    # at most a couple of entries. A cap is added anyway so a future key change
    # cannot silently reintroduce unbounded growth.
    _dr_shared_cache[key] = {'data': data, 'ts': time.time()}
    # ⚠⚠ AGENCY SLICES (`…:org<id>`) NEVER EVICT THE CITY. The citywide entries
    # are the expensive ones this cache exists to protect; ~43 agency slices
    # under a plain cap of 8 would push them out and bring back the recompute
    # that took the site down. Only agency entries are evicted, oldest first.
    agency_keys = [k for k in _dr_shared_cache if ':org' in k]
    while len(agency_keys) > 64:
        _dr_shared_cache.pop(agency_keys.pop(0), None)
    city_keys = [k for k in _dr_shared_cache if ':org' not in k]
    while len(city_keys) > 8:
        _dr_shared_cache.pop(city_keys.pop(0), None)


# Cache for the digital-contract spend map (one expensive Checkbook Parquet scan,
# shared across all page-filter combinations so a filter click never re-scans S3).
_digital_spend_cache: Dict[str, Any] = {'data': None, 'ts': 0}
_spend_populating: bool = False  # guards against concurrent background scans

# In-memory cache for the /transactions endpoint, keyed by query params.
# The underlying query scans many S3 Parquet files; data refreshes daily.
_transactions_cache: Dict[str, Any] = {}
TRANSACTIONS_CACHE_TTL = 86400  # 24 hours
# 500 -> 2,000 (2026-10-18): replaying 72h of requests, 500 entries served 17.8% of
# them from the cache and 2,000 served 20.9%; a 10-row widget payload is ~1 KB, a
# 50-row page ~25 KB, so 2,000 is at most ~50 MB.
_TRANSACTIONS_CACHE_MAX = 2000
# The longest one transactions or facets query may run (duckpool.timed_cursor). Under
# nginx's 120s and the page's own 30s wait, so a slow query answers 503 quickly
# instead of holding a DuckDB worker until the gateway times out.
TRANSACTIONS_QUERY_SECONDS = float(os.environ.get("TRANSACTIONS_QUERY_SECONDS", "25"))

# Facet lists (distinct agencies / categories / industries + counts) and dashboard
# top-N widgets. Both scan the S3 Parquet, so cache per fiscal-year for 24h.
_spending_facets_cache: Dict[str, Any] = {}
_spending_top_cache: Dict[str, Any] = {}
_subvendor_cache: Dict[str, Any] = {}
_mwbe_cache: Dict[str, Any] = {}
SPENDING_AGG_CACHE_TTL = 86400  # 24 hours — spending data refreshes daily

# Contract spend map — SUM(check_amount) per contract from the spending Parquet,
# keyed by normalized_contract_id (the #20 crosswalk). One full-history scan, cached
# 24h (ideally scheduler-precomputed). Powers spent-to-date / utilization on contracts.
_contract_spend_cache: Dict[str, Any] = {'data': None, 'ts': 0}
CONTRACT_SPEND_CACHE_TTL = 86400  # 24 hours

# Persistent DuckDB connection for spending/transactions queries. Reused across
# requests so DuckDB's HTTP metadata + object cache stay warm — re-reading the
# S3 Parquet footers on every request is the dominant cost. Per-query work uses
# .cursor() so it's safe under to_duckdb_thread.
_spending_con = None

def _persistent_spending_connection():
    global _spending_con
    if _spending_con is None:
        con = duckdb.connect()
        con.execute("INSTALL httpfs; LOAD httpfs;")
        # Cap DuckDB memory to fit the container cgroup. By default DuckDB sizes
        # its budget to ~80% of HOST RAM (~12 GB here) with no knowledge of the
        # container's 3 GB limit, so a heavy Parquet scan could allocate past the
        # cap mid-query and get OOM-killed. 2 GB (not 1) for this shared workhorse
        # connection: it serves the dashboard's heavy scans (Top-N/facets), and
        # 1 GB forced heavy spilling that pushed cold spending/top to ~16s. 2 GB +
        # ~0.25 GB Python stays well under the 3 GB cap; it spills beyond that.
        con.execute("SET memory_limit='2GB'; SET threads=2;")
        # Keep remote file metadata cached between requests. Wrapped defensively
        # since setting names vary across DuckDB versions. (`enable_object_cache`
        # was dropped with DuckDB 1.5: documented there as a legacy no-op; Parquet
        # metadata caching is `enable_external_file_cache`, on by default.)
        for pragma in ("SET enable_http_metadata_cache=true;",):
            try:
                con.execute(pragma)
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[spending] could not apply pragma {pragma!r}: {exc}")
        _spending_con = con
    return _spending_con


# The fiscal year the /procurement/transactions dashboard defaults to. Kept in
# sync with ProcurementController@transactions (currently 2026); the dashboard's
# client-side widgets request this FY, so we pre-warm exactly these response
# caches to avoid the ~15s cold-scan blank-widget window after a restart.
_DASHBOARD_PREWARM_FY = 2026


async def prewarm_transactions_metadata():
    """Warm DuckDB's Parquet metadata cache AND the spending-dashboard response
    caches so the first visitor to /procurement/transactions after a restart
    doesn't hit the cold ~15s scans and see blank Top-N / totals.

    Runs inside the sequential startup pre-warm, so these heavy scans execute one
    at a time (bounded memory), not concurrently on a cold cache.
    """
    def _warm_meta():
        con = _persistent_spending_connection().cursor()
        files = get_spending_files(None)  # default 5 recent years — reads footers only
        con.execute(f"SELECT COUNT(*) FROM read_parquet({files})").fetchone()
        con.close()
        # The distinct values a substring filter is matched against (_resolve_text_filters):
        # ~1.2s for all four columns, so no reader's first search pays it.
        for col in _TEXT_COLS:
            _values_like(files, col, "")

    try:
        logger.info("[cache] Pre-warming transactions metadata + dashboard...")
        await to_duckdb_thread(_warm_meta)
        # Warm the dashboard's actual endpoint response caches for the default FY,
        # in the same order the page loads them. Each is guarded so one slow/failed
        # scan can't abort the rest.
        fy = _DASHBOARD_PREWARM_FY
        warmers = [
            ("spending/top", get_spending_top(fiscal_year=fy, limit=5)),
            ("transactions/facets", get_transactions_facets(fiscal_year=fy)),
            ("spending/subvendors", get_subvendors(fiscal_year=fy, limit=8)),
            ("transactions summary", list_transactions(fiscal_year=fy, limit=1)),
            ("transactions/charts", get_transactions_charts()),
            ("spending/capital-by-year", get_capital_spending_by_year(years=10)),
        ]
        for label, coro in warmers:
            try:
                await coro
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[cache] dashboard warm '{label}' failed: {exc}")
        logger.info("[cache] Transactions metadata + dashboard warmed.")
    except Exception as exc:  # noqa: BLE001
        logger.error(f"[cache] transactions pre-warm failed: {exc}")

# ============================================================================
# Helpers
# ============================================================================

def get_spending_connection():
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    # Bound DuckDB memory to the container budget (spills instead of OOM-killing
    # the container); DuckDB otherwise targets ~80% of host RAM. See the note in
    # _persistent_spending_connection.
    con.execute("SET memory_limit='1GB'; SET threads=2;")
    return con

# Per-year chunk counts — only needed in S3 mode (HTTPS can't list a bucket, so the
# chunk files must be enumerated by name). In local mode DuckDB globs the directory,
# so this map is irrelevant and never consulted. Verified via S3 HEAD (2026-02-13).
_CHUNKS_PER_YEAR = {
    2026: 8, 2025: 14, 2024: 17, 2023: 16, 2022: 16,
    2021: 13, 2020: 8, 2019: 16, 2018: 15, 2017: 15,
    2016: 15, 2015: 14, 2014: 14, 2013: 12, 2012: 12,
    2011: 13, 2010: 7,
}


def _local_spending_years() -> list:
    """Local-lake year-set derived by globbing `fiscal_year=*` dirs on disk, so the
    scheduled refresh (scripts/oce-refresh.sh) picking up a brand-new FY needs no code
    change. Returns [] if the base isn't a readable local directory."""
    base = SPENDING_DATA_BASE
    out = []
    try:
        for name in os.listdir(base):
            if name.startswith("fiscal_year=") and os.path.isdir(os.path.join(base, name)):
                try:
                    out.append(int(name.split("=", 1)[1]))
                except ValueError:
                    pass
    except OSError:
        return []
    return sorted(out, reverse=True)


DEFAULT_SPENDING_YEARS = 5


def default_spending_years() -> list:
    """The Spending pages' default window: the NEWEST five fiscal years in the lake,
    newest first. ⚠ It was the literal [2026 … 2022], so FY2027, the current year,
    sat on disk from July and no default read included it (found 2026-10-08). Local
    mode reads the years from disk, so the window moves on its own when a new FY is
    ingested; S3 mode falls back to the static chunk map."""
    years = (_local_spending_years() if _spending_base_is_local() else []) \
        or sorted(_CHUNKS_PER_YEAR.keys(), reverse=True)
    return sorted(years, reverse=True)[:DEFAULT_SPENDING_YEARS]


def get_spending_files(fiscal_year: int = None, all_years: bool = False) -> str:
    """Return a DuckDB read_parquet() file argument (a `[...]` list literal) for the
    requested fiscal year(s). S3 mode enumerates chunk files; local mode globs each
    year's directory (and skips years not present, so a partial local backfill works)."""
    if fiscal_year:
        years = [fiscal_year]
    elif all_years:
        # Full history — used for contract spent-to-date (cumulative over a contract's life).
        # Local mode derives the year-set from disk (so a newly-ingested FY is included
        # automatically); S3 mode falls back to the static chunk map.
        years = (_local_spending_years() if _spending_base_is_local() else []) \
            or sorted(_CHUNKS_PER_YEAR.keys(), reverse=True)
    else:
        # The newest five fiscal years on disk, for performance (default_spending_years).
        years = default_spending_years()

    base = SPENDING_DATA_BASE
    if _spending_base_is_local():
        # Local disk: DuckDB globs a directory — no chunk enumeration needed.
        pats = [f"'{base}/fiscal_year={fy}/*.parquet'"
                for fy in years if os.path.isdir(f"{base}/fiscal_year={fy}")]
        if not pats:  # requested years not migrated yet — glob them anyway (errors clearly)
            pats = [f"'{base}/fiscal_year={fy}/*.parquet'" for fy in years]
        return "[" + ", ".join(pats) + "]"

    # S3 over HTTPS: enumerate chunk files (no bucket listing available).
    urls = []
    for fy in years:
        for chunk in range(1, _CHUNKS_PER_YEAR.get(fy, 10) + 1):
            urls.append(f"'{base}/fiscal_year={fy}/chunk_{chunk:04d}.parquet'")
    return "[" + ", ".join(urls) + "]"

def format_currency(amount):
    if amount is None:
        return "N/A"
    try:
        return f"${float(amount):,.2f}"
    except (ValueError, TypeError):
        return "N/A"

def _get_checkbook_summary() -> dict:
    """Query Parquet spending for total and yearly breakdown across all FYs.
    
    Returns dict with 'total', 'transactions', and 'by_year' keys.
    Runs synchronously — call via to_duckdb_thread.
    """
    con = get_spending_connection()
    # 5 most recent years for the dashboard summary (the get_spending_files default).
    files = get_spending_files(None)
    try:
        total_row = con.execute(
            f"SELECT SUM(TRY_CAST(check_amount AS DOUBLE)) as t, COUNT(*) as c "
            f"FROM read_parquet({files}) WHERE {spendgrain.CITY_PAYMENT}"
        ).fetchone()
        yearly = con.execute(
            f"SELECT fiscal_year, SUM(TRY_CAST(check_amount AS DOUBLE)) as t, COUNT(*) as c "
            f"FROM read_parquet({files}) WHERE {spendgrain.CITY_PAYMENT} "
            f"GROUP BY fiscal_year ORDER BY fiscal_year"
        ).fetchall()
        return {
            'total': total_row[0] if total_row else 0,
            'transactions': total_row[1] if total_row else 0,
            'by_year': [
                {'year': int(r[0]), 'total': r[1], 'count': r[2]}
                for r in yearly
            ]
        }
    except Exception as e:
        print(f"Checkbook summary error: {exc_str(e)}")
        return {'total': 0, 'transactions': 0, 'by_year': []}
    finally:
        con.close()

# ============================================================================
# Endpoints
# ============================================================================

@router.get("/dashboard/stats")
async def get_dashboard_stats():
    # Serve from cache if fresh (avoids expensive re-computation)
    if _dashboard_cache['data'] and (time.time() - _dashboard_cache['timestamp']) < DASHBOARD_CACHE_TTL:
        age = int(time.time() - _dashboard_cache['timestamp'])
        logger.info(f"Serving dashboard stats from cache (age: {age}s)")
        return _dashboard_cache['data']
    
    logger.info("Dashboard stats cache miss — running full query from oce.db")
    stats = {}
    
    # Query contracts/solicitations/vendors from Postgres
    try:
        async def _query_oce_stats():
            stats_local = {}
            # ⚠⚠ ONE ROW PER CONTRACT, COMMITTED MONEY APART FROM REGISTERED AMOUNTS
            # (audit B2, 2026-10-20). `contracts` holds one row per AMENDMENT, and a
            # master agreement's figure is a REGISTERED AMOUNT, not money committed.
            # This read `count(*)` (63,022 amendment rows as "Contracts") and
            # `SUM(award_amount)` over every row, masters included, and ordered each
            # chart `ORDER BY total DESC`, which sorts NULL first: the Top Vendors
            # chart drew eight vendors at $0. Every figure below is over
            # `contractgrain.current_sql()` (each contract once), REGISTERED contracts
            # only (the site's rule: a row with no contract_id is still in approval).
            cur = contractgrain.current_sql()
            master = contractkind.sql_is_master('contract_id')
            committed = (f"(CASE WHEN ({master}) OR NOT ({contractgrain.REGISTERED}) THEN NULL "
                         f"ELSE {contractgrain.VALUE} END)")
            r = await PostgresModelAsync.select_safe(
                f"SELECT {contractgrain.money_columns(master)} FROM ({cur}) c")
            row = r[0] if r else {}
            stats_local['contracts'] = int(row.get('contract_count') or 0)
            stats_local['committed_count'] = (int(row.get('contract_count') or 0)
                                              - int(row.get('ceiling_count') or 0))
            stats_local['committed'] = float(row.get('committed') or 0)
            # Stated apart, never added to `committed`.
            stats_local['registered_amount'] = float(row.get('ceiling') or 0)
            stats_local['registered_amount_count'] = int(row.get('ceiling_count') or 0)
            r = await PostgresModelAsync.select_safe("SELECT count(*) as c FROM solicitations")
            stats_local['solicitations'] = r[0]['c'] if r else 0
            r = await PostgresModelAsync.select_safe("SELECT count(*) as c FROM vendors")
            stats_local['vendors'] = r[0]['c'] if r else 0
            # ⚠ AGENCIES ARE ORGANISATIONS, not spellings (audit 2026-10-20): the
            # distinct strings of each table, counted through agencyalias.
            r = await PostgresModelAsync.select_safe("SELECT DISTINCT agency AS a FROM contracts WHERE agency IS NOT NULL AND agency != ''")
            ag1 = [x['a'] for x in (r or [])]
            r = await PostgresModelAsync.select_safe("SELECT DISTINCT \"Agency\" AS a FROM solicitations WHERE \"Agency\" IS NOT NULL AND \"Agency\" != ''")
            ag2 = [x['a'] for x in (r or [])]
            ag_ident = await agencyalias.identities(PostgresModelAsync, ag1 + ag2, logger)
            stats_local['agencies'] = max(agencyalias.identity_count(ag_ident, ag1),
                                          agencyalias.identity_count(ag_ident, ag2))

            async def _top(col, n, src=None, merge=None):
                # ⚠ EVERY spelling is fetched and merged on identity BEFORE the cut to n
                # (audit E): one organisation, supplier or route is one bar. `merge` is
                # 'agency' (agencyalias), 'vendor' (vendorids.group_key) or 'route'
                # (procmethod.route); committed money, one row per contract (audit B2).
                rows = await PostgresModelAsync.select_safe(f"""
                    SELECT {col} AS label, SUM({committed}) AS total
                    FROM {src or f'({cur}) c'}
                    WHERE {col} IS NOT NULL AND {col} != ''
                    GROUP BY {col}
                    HAVING SUM({committed}) > 0
                """)
                rows = [dict(r) for r in (rows or [])]
                if merge == 'agency':
                    rows = await agencyalias.group_by_org(PostgresModelAsync, rows, 'label', ['total'], logger)
                elif merge in ('vendor', 'route'):
                    vmap_ = await vendorids.unique_map(PostgresModelAsync, logger) if merge == 'vendor' else None
                    groups = {}
                    for r in rows:
                        k = (vendorids.group_key(r['label'], vendor_ids=vmap_) if merge == 'vendor'
                             else procmethod.route(r['label']))
                        g = groups.setdefault(k, {'label': r['label'] if merge == 'vendor' else k, 'total': 0.0})
                        g['total'] += float(r['total'] or 0)
                    rows = list(groups.values())
                rows = sorted(rows, key=lambda r: (-float(r['total'] or 0), str(r['label'])))[:int(n)]
                return [{'label': str(r['label'])[:30], 'value': float(r['total'] or 0)} for r in rows]

            # Committed money by agency / vendor / industry / method.
            stats_local['agencies_chart'] = await _top('agency', 8, merge='agency')
            stats_local['vendors_chart'] = await _top('vendor_name', 8, merge='vendor')
            stats_local['industries_chart'] = await _top('industry', 10)
            # ⚠ A contract's METHOD is its BASE row's (contractgrain.BASE_ROW): the
            # surviving current row is often a revision whose method reads "Amendment"
            # or "Construction Change Order", which is not how the contract was bought.
            # A contract whose PASSPort file holds only revisions (#628: its value is
            # Checkbook's) has no method on record, and says so.
            key = contractgrain.KEY
            revisions = ", ".join(f"'{m}'" for m in contractgrain.REVISION_METHODS)
            by_base = (f"(SELECT c.*, coalesce(b.base_method, CASE WHEN coalesce(c.procurement_method, '') "
                       f"IN ({revisions}) THEN 'Method not on record' ELSE c.procurement_method END) AS method "
                       f"FROM ({contractgrain.current_sql(with_key=True)}) c LEFT JOIN ("
                       f"SELECT DISTINCT ON ({key}) {key} AS k, procurement_method AS base_method "
                       f"FROM contracts WHERE {contractgrain.BASE_ROW} "
                       f"ORDER BY {key}, award_amount DESC NULLS LAST) b ON b.k = c.contract_key) c")
            stats_local['methods_chart'] = await _top('method', 10, by_base, merge='route')

            return stats_local

        oce_stats = await _query_oce_stats()
        stats['contracts'] = oce_stats['contracts']
        stats['vendors'] = oce_stats['vendors']
        stats['solicitations'] = oce_stats['solicitations']
        stats['agencies'] = oce_stats['agencies']
        for k in ('committed', 'committed_count', 'registered_amount', 'registered_amount_count'):
            stats[k] = oce_stats[k]
    except Exception as e:
        logger.error(f"OCE stats query failed: {exc_str(e)}")
        stats = {'contracts': 0, 'vendors': 0, 'solicitations': 0, 'agencies': 0}
        oce_stats = {}
    
    # Total Spending (from Checkbook S3 Parquet - actual payments)
    try:
        checkbook = await to_duckdb_thread(_get_checkbook_summary)
        stats['spending'] = checkbook['total']
        stats['transactions'] = checkbook['transactions']
    except Exception:
        checkbook = {'total': 0, 'transactions': 0, 'by_year': []}
        # Unknown, never another measure: this fell back to the contracts' award
        # total, so a failed lake read would have published awards as "Total Spending".
        stats['spending'] = None
        stats['transactions'] = None
    
    # Spending Over Time (Checkbook)
    time_data = {'labels': [], 'values': []}
    for yr in checkbook.get('by_year', []):
        time_data['labels'].append(f"FY{yr['year']}")
        time_data['values'].append(yr['total'])
    
    # Charts from oce.db
    agencies_data = {'labels': [r['label'] for r in oce_stats.get('agencies_chart', [])],
                     'values': [r['value'] for r in oce_stats.get('agencies_chart', [])]}
    vendors_data = {'labels': [r['label'] for r in oce_stats.get('vendors_chart', [])],
                    'values': [r['value'] for r in oce_stats.get('vendors_chart', [])]}
    industries_data = {'labels': [r['label'] for r in oce_stats.get('industries_chart', [])],
                       'values': [r['value'] for r in oce_stats.get('industries_chart', [])]}
    methods_data = {'labels': [r['label'] for r in oce_stats.get('methods_chart', [])],
                    'values': [r['value'] for r in oce_stats.get('methods_chart', [])]}

    stats['charts'] = {
        'time': time_data,
        'agencies': agencies_data,
        'vendors': vendors_data,
        'industries': industries_data,
        'methods': methods_data
    }
    
    # Cache the result
    _dashboard_cache['data'] = stats
    _dashboard_cache['timestamp'] = time.time()
    logger.info("Dashboard stats cached successfully")
    
    return stats


async def refresh_dashboard_cache():
    """Force-refresh the dashboard stats cache.
    
    Called by the data scheduler after the daily ingestion cycle completes,
    and at API startup to pre-warm the cache so users never hit a cold query.
    """
    logger.info("[cache] Refreshing procurement dashboard stats...")
    # Invalidate so get_dashboard_stats() runs the full query
    _dashboard_cache['data'] = None
    _dashboard_cache['timestamp'] = 0
    try:
        await get_dashboard_stats()
        logger.info("[cache] Dashboard stats cache refreshed successfully")
    except Exception as e:
        logger.error(f"[cache] Failed to refresh dashboard stats: {exc_str(e)}")


async def refresh_digital_reform_cache():
    """Pre-warm the digital reform combined endpoint cache.
    
    Called at API startup and after the daily data pipeline cycle,
    following the same pattern as refresh_dashboard_cache.
    """
    logger.info("[cache] Pre-warming digital reform cache...")
    _digital_reform_cache.clear()
    # ⚠⚠ THE SHARED BLOCKS MUST GO TOO, and #343 shipped without this.
    # This runs after the daily pipeline cycle (data_scheduler.py:1871), so new
    # contract data has just landed. Clearing only the param cache would leave
    # the filtered tables fresh while stats, composition, calendar and
    # award_by_start_year stayed stale for up to their 24h TTL — the Overview's
    # headline count disagreeing with the table below it, which is the defect
    # class this section already paid for twice (#294's blended ceilings, the
    # 243-vs-242 count).
    #
    # ⚠ The OTHER `_digital_reform_cache.clear()` — in the spend-map populator —
    # deliberately does NOT clear this. Verified: no shared block reads the spend
    # map (both apparent references are the word "spent" in a docstring), and it
    # fires ~60s after every restart, so clearing there would throw away the
    # just-warmed blocks and make the next novel request pay ~16s again.
    _dr_shared_cache.clear()
    try:
        await get_digital_reform_all()  # default params = page 1 for all sections
        logger.info("[cache] Digital reform cache warmed successfully")
    except Exception as e:
        logger.error(f"[cache] Failed to warm digital reform cache: {exc_str(e)}")

# ⚠ A page size comes from the caller, so every paged listing clamps it here
# before it reaches SQL or a division. `limit=0` used to divide by zero at
# `math.ceil(total / limit)` (a 500) and `limit=10**7` asked Postgres for every
# row in one response. The ceiling sits above the largest limit any Databook
# caller sends (the app's /oce/agencies asks for 50; every other caller takes
# the default), so no page loses rows. Guarded by test_listing_limits_clamped.py.
_LIST_LIMIT_MAX = 500
_TRANSACTIONS_LIMIT_MAX = 100  # the Parquet scan's existing ceiling


def _clamp_limit(limit, hi: int = _LIST_LIMIT_MAX) -> int:
    """A caller's page size bounded to 1..hi (a non-number reads as 1)."""
    try:
        n = int(limit)
    except (TypeError, ValueError):
        n = 1
    return max(1, min(n, hi))


@router.get("/vendors")
async def list_vendors(
    page: int = 1, 
    limit: int = 50, 
    q: Optional[str] = None,
    sort: str = 'name',
    order: str = 'asc',
    category: Optional[str] = None,
    mwbe: Optional[str] = None,
    # Data missing for these but kept for API compatibility potential
    filter: Optional[str] = None, 
    tag: Optional[str] = None
):
    limit = _clamp_limit(limit)
    offset = (max(page, 1) - 1) * limit
    
    where_clauses = []
    params = []
    param_idx = 1
    
    if q:
        # Postgres ILIKE is better for case insensitive search
        where_clauses.append(f"(\"Vendor Name\" ILIKE ${param_idx} OR \"PASSPort Supplier-ID\" ILIKE ${param_idx+1})")
        params.extend([f"%{q}%", f"%{q}%"])
        param_idx += 2
        
    if category:
        where_clauses.append(f"\"Business Category\" = ${param_idx}")
        params.append(category)
        param_idx += 1
        
    if mwbe:
        if mwbe == 'Any MWBE':
            where_clauses.append(f"(\"Certification Type\" IS NOT NULL AND \"Certification Type\" != '' AND \"Certification Type\" != 'Non-MWBE')")
        elif mwbe == 'MBE':
             where_clauses.append(f"\"Certification Type\" LIKE ${param_idx}")
             params.append('%MBE%')
             param_idx += 1
        elif mwbe == 'WBE':
             where_clauses.append(f"\"Certification Type\" LIKE ${param_idx}")
             params.append('%WBE%')
             param_idx += 1
        elif mwbe == 'Non-MWBE':
             where_clauses.append(f"\"Certification Type\" = 'Non-MWBE'")
        
    where_str = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""
    
    # Sort mapping
    valid_sorts = {
        'name': 'v."Vendor Name"',
        'contracts': 'contract_count',
        'amount': 'total_awarded'
    }
    sql_sort = valid_sorts.get(sort, '"Vendor Name"')
    sql_order = 'DESC' if order == 'desc' else 'ASC'
    
    # Use CTE for O(n+m) performance instead of O(n*m) correlated subqueries
    # ⚠ ONE ROW PER CONTRACT, REGISTERED ONLY, CEILINGS APART (contractgrain.money_columns).
    # This counted AMENDMENT rows as contracts and summed every row's award, master
    # ceilings included (2026-10-05). `total_awarded` keeps its key: committed money.
    data_sql = f"""
        WITH g AS ({contractgrain.current_sql("WHERE vendor_name IS NOT NULL")}),
        vendor_stats AS (
            SELECT vendor_name, {contractgrain.money_columns(contractkind.sql_is_master('contract_id'))}
            FROM g GROUP BY vendor_name
        )
        SELECT v.*, COALESCE(vs.contract_count, 0) as contract_count, COALESCE(vs.committed, 0) as total_awarded,
               COALESCE(vs.ceiling, 0) as total_ceiling, COALESCE(vs.ceiling_count, 0) as ceiling_count
        FROM vendors v
        LEFT JOIN vendor_stats vs ON vs.vendor_name = v."Vendor Name"
        {where_str}
        ORDER BY {sql_sort} {sql_order}, v.ctid
        LIMIT ${param_idx} OFFSET ${param_idx+1}
    """
    
    count_sql = f"SELECT count(*) as c FROM vendors {where_str}"
    
    rows = await PostgresModelAsync.select_safe(data_sql, params + [limit, offset])
    total_res = await PostgresModelAsync.select_safe(count_sql, params)
    total = total_res[0]['c'] if total_res else 0
    
    # Metadata for Sidebar
    # Ideally distinct queries, but hardcoded for speed/legacy match
    categories = [
        "Commercial Services", "Construction", "Distribution", 
        "Human Services", "Manufacturing", "Nonprofit", 
        "Professional Services", "Retail"
    ]
    mwbe_options = ["Any MWBE", "MBE", "WBE", "Non-MWBE"]
    
    return {
        "data": rows,
        "total": total,
        "page": page,
        "pages": math.ceil(total / limit),
        "categories": categories,
        "mwbe_options": mwbe_options
    }

async def _notices_for_epins(epins: list) -> list:
    """City Record notices whose PIN exactly matches any of these contract EPINs
    (the accurate id-based link). Live indexed join; guarded against blank/short
    EPINs (which would match the ~5M empty-PIN notices)."""
    clean = list({e.strip() for e in epins if e and len(str(e).strip()) >= 6})
    if not clean:
        return []
    try:
        rows = await PostgresModelAsync.select_safe(
            """
            SELECT "RequestID" AS rid, "ShortTitle" AS title, "AgencyName" AS agency,
                   "TypeOfNoticeDescription" AS type, "StartDate" AS date
            FROM crol
            WHERE trim("PIN") = ANY($1)
            ORDER BY start_date_parsed DESC NULLS LAST, ctid
            LIMIT 25
            """,
            [clean],
        )
        return [{
            "title": n.get("title") or "Notice",
            "type": n.get("type") or "",
            "agency": n.get("agency") or "",
            "date": (n.get("date") or "")[:10],
            "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{n['rid']}",
        } for n in (rows or [])]
    except Exception as exc:  # noqa: BLE001
        # ALERTS: the City Record notices panel on solicitation/contract/vendor pages, gone for everyone.
        logger.error(f"[oce] notices-for-epins query failed: {exc}")
        return []


# --- SBS certified-business enrichment ---------------------------------------
# `sbscertifiedbiz` is the Dept of Small Business Services directory of certified
# M/WBE / EBE / LBE firms. It carries what PASSPort does NOT: what the firm
# actually DOES (NAICS sector + free-text description), website/phone, year
# established, bonding capacity, union-signatory status, and up to three
# self-reported past-performance jobs. ~11.5k rows, of which ~6.3k (54%) match a
# PASSPort vendor by normalized name.
#
# Matched LIVE on a normalized name rather than through a stored crosswalk: there
# is no shared identifier between SBS and PASSPort, and the table is small enough
# that the scan is trivial next to the request's other work. Also tries the DBA
# name, since firms are certified under a formal name but contract under a trade
# name. Guarded — a missing table or bad row must never break the vendor profile.
_SBS_JOB_FIELDS = (
    # (client, value, date, description) — note job 1's value column is named
    # inconsistently in the source dataset (`Largest_Value_of_Contract`).
    ("Name_of_Client_Job_Exp_1", "Largest_Value_of_Contract",
     "Date_of_Work_Job_Exp_1", "Description_of_Work_Job_Exp_1"),
    ("Name_of_Client_Job_Exp_2", "Value_of_Contract_Job_Exp_2",
     "Date_of_Work_Job_Exp_2", "Description_of_Work_Job_Exp_2"),
    ("Name_of_Client_Job_Exp_3", "Value_of_Contract_Job_Exp_3",
     "Date_of_Work_Job_Exp_3", "Description_of_Work_Job_Exp_3"),
)

_SBS_SQL = """
    SELECT "Account_Number", "Vendor_Formal_Name", "Vendor_DBA", "Business_Description",
           "Certification", "Certification_Renewal_Date", "Website", "telephone",
           "Date_Of_Establishment", "Aggregate_Bonding_Limit",
           "Signatory_To_Union_Contracts", "NAICS_Title", "NAICS_Sector",
           "NAICS_Subsector", "ID6_digit_NAICS_code",
           "Types_of_Construction_Projects_Performed", "Capacity_Building_Programs",
           "Enrolled_in_PASSPort", "Borough", "City", "State",
           "Name_of_Client_Job_Exp_1", "Largest_Value_of_Contract",
           "Date_of_Work_Job_Exp_1", "Description_of_Work_Job_Exp_1",
           "Name_of_Client_Job_Exp_2", "Value_of_Contract_Job_Exp_2",
           "Date_of_Work_Job_Exp_2", "Description_of_Work_Job_Exp_2",
           "Name_of_Client_Job_Exp_3", "Value_of_Contract_Job_Exp_3",
           "Date_of_Work_Job_Exp_3", "Description_of_Work_Job_Exp_3"
    FROM sbscertifiedbiz
    WHERE upper(regexp_replace("Vendor_Formal_Name", '[^A-Za-z0-9]', '', 'g')) = $1
       OR upper(regexp_replace("Vendor_DBA", '[^A-Za-z0-9]', '', 'g')) = $1
    LIMIT 1
"""


def _s(row: dict, key: str) -> str:
    """Trimmed string cell ('' when absent/blank) — the SBS table is all text."""
    return (row.get(key) or "").strip()


async def _sbs_profile(vendor_name: str) -> Optional[dict]:
    """SBS certified-business record for a vendor name, or None."""
    key = re.sub(r"[^A-Za-z0-9]", "", (vendor_name or "").upper())
    if not key:
        return None
    try:
        rows = await PostgresModelAsync.select_safe(_SBS_SQL, [key])
    except Exception as exc:  # noqa: BLE001 — best-effort enrichment
        logger.warning(f"[oce] SBS lookup failed for {vendor_name!r}: {exc}")
        return None
    if not rows:
        return None
    r = rows[0]
    jobs = []
    for client_f, value_f, date_f, desc_f in _SBS_JOB_FIELDS:
        client = _s(r, client_f)
        if not client:
            continue
        jobs.append({"client": client, "value": _s(r, value_f),
                     "date": _s(r, date_f), "description": _s(r, desc_f)})
    return {
        "account_number": _s(r, "Account_Number"),
        "formal_name": _s(r, "Vendor_Formal_Name"),
        "dba": _s(r, "Vendor_DBA"),
        "description": _s(r, "Business_Description"),
        "certification": _s(r, "Certification"),
        "certification_renewal": _s(r, "Certification_Renewal_Date")[:10],
        "website": _s(r, "Website"),
        "telephone": _s(r, "telephone"),
        "established": _s(r, "Date_Of_Establishment")[:10],
        "bonding_limit": _s(r, "Aggregate_Bonding_Limit"),
        "union_signatory": _s(r, "Signatory_To_Union_Contracts"),
        "naics_title": _s(r, "NAICS_Title"),
        "naics_sector": _s(r, "NAICS_Sector"),
        "naics_subsector": _s(r, "NAICS_Subsector"),
        "naics_code": _s(r, "ID6_digit_NAICS_code"),
        "construction_types": _s(r, "Types_of_Construction_Projects_Performed"),
        "capacity_programs": _s(r, "Capacity_Building_Programs"),
        "enrolled_in_passport": _s(r, "Enrolled_in_PASSPort"),
        "borough": _s(r, "Borough"),
        "city": _s(r, "City"),
        "state": _s(r, "State"),
        "jobs": jobs,
    }


# --- PASSPort vendor sub-tables ----------------------------------------------
# MOCS publishes five companion exports to the vendor list that PASSPort itself
# displays and Databook never has: who runs the company (vendor_principals),
# agency performance ratings (vendor_evaluations), the registered entity record
# incl. the only populated DUNS we have (vendor_entity_summary), the corporate
# family (vendor_related_entities) and DBA history (vendor_other_names).
# Loaded by api/enrich_vendor.py on the daily `vendors` ingest.
#
# All five key on `vendor_name_norm`, the [A-Z0-9] skeleton of the vendor name
# — the same key shape _sbs_profile uses. They come from the same MOCS system
# as `vendors`, so this is effectively a foreign key: 99.4-99.6% of principals /
# other-names / related-entity rows match, and 94% of vendors get a principals
# and entity-summary panel. Joined live; no crosswalk table, no human review.
#
# Caps: a single vendor can carry 1,141 evaluations and 384 related entities, so
# those two are rolled up with a bounded detail list rather than returned whole.
_EVAL_DETAIL_LIMIT = 25
_RELATED_LIMIT = 50
_OTHER_NAMES_LIMIT = 25

# Rating vocabulary, best to worst. Used to order the summary consistently and
# to decide what counts as adverse — the source has exactly these five values.
_RATING_ORDER = ["Excellent", "Good", "Satisfactory", "Poor", "Unsatisfactory"]
_ADVERSE_RATINGS = {"Poor", "Unsatisfactory"}


async def _passport_profile(vendor_name: str) -> Optional[dict]:
    """The five PASSPort sub-table panels for a vendor name, or None.

    Every query is individually guarded: on a fresh environment none of these
    tables exist yet, and a vendor profile must render fine without them.
    """
    key = re.sub(r"[^A-Za-z0-9]", "", (vendor_name or "").upper())
    if not key:
        return None

    # One catalog probe before the eight lookups. "Not loaded yet" is a normal
    # state — a fresh environment, or prod between a deploy and the first
    # enrich_vendor run — and it should cost one cheap query and log nothing,
    # not eight failed lookups and eight warnings on every vendor page view.
    try:
        probe = await PostgresModelAsync.select_safe(
            "SELECT to_regclass('public.vendor_principals') IS NOT NULL "
            "OR to_regclass('public.vendor_entity_summary') IS NOT NULL "
            "AS installed")
        if not (probe and probe[0].get("installed")):
            return None
    except Exception as exc:  # noqa: BLE001
        # ALERTS: this probe gates the WHOLE PASSPort block (principals, ratings, entity) for every vendor.
        logger.error(f"[oce] PASSPort sub-table probe failed: {exc}")
        return None

    async def q(sql: str, params: list) -> list:
        try:
            return await PostgresModelAsync.select_safe(sql, params) or []
        except Exception as exc:  # noqa: BLE001 — best-effort enrichment
            logger.warning(f"[oce] PASSPort sub-table query failed for "
                           f"{vendor_name!r}: {exc}")
            return []

    # ⚠ 80 vendors have two entity_summary rows (duplicate MOCS registrations).
    # Prefer the more complete one rather than an arbitrary LIMIT 1.
    entity_rows = await q(
        """SELECT address1, address2, city, state, zip, country, telephone,
                  symbol, for_profit, duns, revenue
           FROM vendor_entity_summary WHERE vendor_name_norm = $1
           ORDER BY (duns IS NOT NULL) DESC, (telephone IS NOT NULL) DESC,
                    (address1 IS NOT NULL) DESC, ctid
           LIMIT 1""", [key])

    principals = await q(
        """SELECT principal_name, title, ownership_type
           FROM vendor_principals WHERE vendor_name_norm = $1
             AND principal_name IS NOT NULL
           ORDER BY (ownership_type = 'Principal Owner') DESC,
                    principal_name""", [key])

    eval_summary = await q(
        """SELECT rating, count(*) AS n,
                  array_agg(DISTINCT agency) AS agency_names,
                  max(eval_date) AS latest
           FROM vendor_evaluations WHERE vendor_name_norm = $1
           GROUP BY rating""", [key])
    # ⚠ AGENCIES are organisations, not spellings (audit 2026-10-20).
    ev_ident = await agencyalias.identities(
        PostgresModelAsync, [a for r in (eval_summary or []) for a in (r.get("agency_names") or [])], logger)
    eval_summary = [{**dict(r), "agencies": agencyalias.identity_count(ev_ident, r.get("agency_names") or [])}
                    for r in (eval_summary or [])]

    eval_rows = await q(
        f"""SELECT agency, contract_id, purpose, eval_date, start_date,
                   end_date, rating
            FROM vendor_evaluations WHERE vendor_name_norm = $1
            ORDER BY eval_date DESC NULLS LAST, ctid
            LIMIT {_EVAL_DETAIL_LIMIT}""", [key])

    related = await q(
        f"""SELECT related_entity_name, relationship, city, state, country
            FROM vendor_related_entities WHERE vendor_name_norm = $1
              AND related_entity_name IS NOT NULL
            ORDER BY relationship, related_entity_name, ctid
            LIMIT {_RELATED_LIMIT}""", [key])
    related_total = await q(
        "SELECT count(*) AS n FROM vendor_related_entities "
        "WHERE vendor_name_norm = $1", [key])

    other_names = await q(
        f"""SELECT type, other_name, from_date, to_date
            FROM vendor_other_names WHERE vendor_name_norm = $1
              AND other_name IS NOT NULL
            ORDER BY (to_date = 'Present') DESC, type, other_name, ctid
            LIMIT {_OTHER_NAMES_LIMIT}""", [key])

    if not (entity_rows or principals or eval_summary or related or other_names):
        return None

    # Evaluations rollup. `ratings` keeps source order so a profile always reads
    # Excellent -> Unsatisfactory, and `adverse` is called out because a Poor or
    # Unsatisfactory MOCS rating is the single most newsworthy fact here.
    counts = {r["rating"]: int(r["n"] or 0) for r in eval_summary if r.get("rating")}
    total_evals = sum(counts.values())
    evaluations = None
    if total_evals:
        evaluations = {
            "total": total_evals,
            "ratings": [{"rating": r, "count": counts[r]}
                        for r in _RATING_ORDER if counts.get(r)]
                       + [{"rating": r, "count": n}
                          for r, n in sorted(counts.items())
                          if r not in _RATING_ORDER],
            "adverse": sum(n for r, n in counts.items() if r in _ADVERSE_RATINGS),
            "agencies": max((int(r["agencies"] or 0) for r in eval_summary),
                            default=0),
            "latest": max((r["latest"] or "" for r in eval_summary),
                          default="")[:10],
            "showing": len(eval_rows),
            "recent": [{
                "agency": (r.get("agency") or "").strip(),
                "contract_id": (r.get("contract_id") or "").strip(),
                "purpose": (r.get("purpose") or "").strip(),
                "date": (r.get("eval_date") or "")[:10],
                "period_start": (r.get("start_date") or "")[:10],
                "period_end": (r.get("end_date") or "")[:10],
                "rating": (r.get("rating") or "").strip(),
            } for r in eval_rows],
        }

    entity = None
    if entity_rows:
        e = entity_rows[0]
        street = ", ".join(p for p in [_s(e, "address1"), _s(e, "address2")] if p)
        # City and state are separate columns with inconsistent casing
        # ('NEW YORK' / 'New York'); comma-separate them so the two do not run
        # together, and collapse the stray double spaces the source ships.
        locality = ", ".join(p for p in [_s(e, "city"), _s(e, "state")] if p)
        if _s(e, "zip"):
            locality = f"{locality} {_s(e, 'zip')}".strip()
        entity = {
            "address": re.sub(r"\s{2,}", " ",
                              ", ".join(p for p in [street, locality] if p)),
            "country": _s(e, "country"),
            "telephone": _s(e, "telephone"),
            "for_profit": _s(e, "for_profit"),
            # The only populated DUNS we hold — vendors."DUNS Number" is 0% filled.
            # Formatting is inconsistent at source ('008964249' vs '10-150-1608');
            # shown verbatim rather than guessing a canonical form.
            "duns": _s(e, "duns"),
            "revenue": _s(e, "revenue"),
            "symbol": _s(e, "symbol"),
        }
        if not any(entity.values()):
            entity = None

    return {
        "entity": entity,
        "principals": [{
            "name": (p.get("principal_name") or "").strip(),
            "title": (p.get("title") or "").strip(),
            "ownership_type": (p.get("ownership_type") or "").strip(),
        } for p in principals],
        "evaluations": evaluations,
        "related": {
            "total": int(related_total[0]["n"]) if related_total else len(related),
            "showing": len(related),
            "rows": [{
                "name": (r.get("related_entity_name") or "").strip(),
                "relationship": (r.get("relationship") or "").strip(),
                "location": " ".join(p for p in [_s(r, "city"), _s(r, "state")] if p),
            } for r in related],
        } if related else None,
        "other_names": [{
            "type": (n.get("type") or "").strip(),
            "name": (n.get("other_name") or "").strip(),
            "from": (n.get("from_date") or "")[:10],
            "to": (n.get("to_date") or "").strip(),
        } for n in other_names],
    }


# --- NY DOS legal-entity record -----------------------------------------------
# The NY Department of State corporate registry, materialized into
# `dos_entity_enrichment` by api/build_dos_crosswalk.py (a batch job — the
# registry is a 9 GB DuckDB file owned by the nycdb service, so it cannot be
# joined at request time). This is the only source here for how OLD a business
# is, and the only one describing its legal form rather than its procurement
# behaviour.
#
# ⚠ Three limits the UI must state, all inherent to the source:
#   * nycdb filters the registry to the FIVE NYC COUNTIES, so a legitimate
#     out-of-state vendor simply will not match;
#   * it is ACTIVE-only — dissolved entities are absent;
#   * matching is by normalized name (no shared id), 43% of vendors.
_DOS_SQL = """
    SELECT dos_id, entity_name, entity_type, jurisdiction, county,
           initial_filing_date, registered_agent, process_name, process_address, derived_at
    FROM dos_entity_enrichment
    WHERE passport_supplier_id = $1 AND dos_id IS NOT NULL
    LIMIT 1
"""


async def _dos_profile(supplier_id: str) -> Optional[dict]:
    """NY DOS registration record for a vendor, or None when unmatched."""
    if not supplier_id:
        return None
    try:
        rows = await PostgresModelAsync.select_safe(_DOS_SQL, [supplier_id])
    except Exception as exc:  # noqa: BLE001 — table absent until the job runs
        logger.warning(f"[oce] DOS lookup failed for {supplier_id}: {exc}")
        return None
    if not rows:
        return None
    r = rows[0]

    filed = r.get("initial_filing_date")
    filed_iso = filed.isoformat() if hasattr(filed, "isoformat") else (filed or "")
    years = None
    if filed is not None and hasattr(filed, "year"):
        # Whole years since registration — the "business age" the procurement
        # data cannot give us. Guarded against a future-dated filing.
        today = datetime.now(timezone.utc).date()
        years = today.year - filed.year - ((today.month, today.day) < (filed.month, filed.day))
        if years < 0:
            years = None

    etype = (r.get("entity_type") or "").strip()
    return {
        "dos_id": (r.get("dos_id") or "").strip(),
        "entity_name": (r.get("entity_name") or "").strip(),
        # Registry values are SHOUTED ('DOMESTIC LIMITED LIABILITY COMPANY');
        # title-case them for display but leave the wording untouched.
        "entity_type": etype.title() if etype.isupper() else etype,
        "jurisdiction": (r.get("jurisdiction") or "").strip(),
        "county": (r.get("county") or "").strip(),
        "registered": filed_iso,
        "age_years": years,
        "registered_agent": (r.get("registered_agent") or "").strip(),
        "process_name": (r.get("process_name") or "").strip(),
        "process_address": (r.get("process_address") or "").strip(),
        "lookup_url": "https://apps.dos.ny.gov/publicInquiry/",
        # When build_dos_crosswalk.py matched this record (a batch job, not a daily
        # load): the "as of" a reader of the record is owed (procurement plan P2.3).
        "as_of": (r["derived_at"].date().isoformat() if hasattr(r.get("derived_at"), "date")
                  else str(r.get("derived_at") or "")[:10]),
    }


# --- Doing Business Database (MOCS / Local Law 34) ----------------------------
# A second, independently maintained view of who runs a company — collected to
# enforce LL34's campaign-contribution limits rather than self-disclosed at
# vendor registration. Adds registered LOBBYISTS, which PASSPort has not got.
# Loaded by api/enrich_doing_business.py.
#
# ⚠ Joined ONLY through `doing_business_crosswalk.passport_supplier_id`, which
# the generator populates for exact and exact-DBA name matches only. Unreviewed
# near-misses live in `candidate_supplier_id` and therefore cannot leak into a
# profile through this join.
_DB_PEOPLE_LIMIT = 60


async def _doing_business_profile(supplier_id: str) -> Optional[dict]:
    """Doing Business principals for a PASSPort vendor, or None."""
    if not supplier_id:
        return None
    try:
        rows = await PostgresModelAsync.select_safe(
            """SELECT p.full_name, p.role_code, p.role_label, p.role_group,
                      p.is_organization, p.start_date, p.end_date,
                      x.organization_name, x.confidence
               FROM doing_business_crosswalk x
               JOIN doing_business_people p ON p.org_name_norm = x.org_name_norm
               WHERE x.passport_supplier_id = $1
               ORDER BY p.is_organization,
                        CASE p.role_group WHEN 'Principal officer' THEN 0
                                          WHEN 'Owner' THEN 1
                                          WHEN 'Senior manager' THEN 2
                                          WHEN 'Lobbyist' THEN 3 ELSE 4 END,
                        p.full_name, p.ctid""", [supplier_id])
    except Exception as exc:  # noqa: BLE001 — absent on a fresh env
        logger.warning(f"[oce] Doing Business lookup failed for {supplier_id}: {exc}")
        return None
    if not rows:
        return None

    entity = None
    try:
        erows = await PostgresModelAsync.select_safe(
            """SELECT e.ownership_structure_code, e.ownership_structure,
                      e.organization_phone, e.start_date
               FROM doing_business_crosswalk x
               JOIN doing_business_entities e ON e.org_name_norm = x.org_name_norm
               WHERE x.passport_supplier_id = $1 LIMIT 1""", [supplier_id])
        if erows:
            e = erows[0]
            entity = {
                # Falls back to the raw code when MOCS's own data dictionary does
                # not document it (it omits IND/JNT/GOV, and calls JNT "JV").
                "ownership_structure": _s(e, "ownership_structure")
                                       or _s(e, "ownership_structure_code"),
                "phone": _s(e, "organization_phone"),
                # Repaired at load time — every source date is missing its century.
                "doing_business_since": _s(e, "start_date"),
            }
            if not any(entity.values()):
                entity = None
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] Doing Business entity lookup failed: {exc}")

    people, orgs = [], []
    for r in rows[:_DB_PEOPLE_LIMIT]:
        item = {
            "name": (r.get("full_name") or "").strip(),
            # Empty when MOCS publishes no public definition for the code; the
            # frontend then shows the bare code rather than inventing a meaning.
            "role": (r.get("role_label") or "").strip(),
            "role_code": (r.get("role_code") or "").strip(),
            "group": (r.get("role_group") or "").strip(),
            "since": (r.get("start_date") or "")[:10],
            "until": (r.get("end_date") or "")[:10],
        }
        if not item["name"]:
            continue
        # EWN rows are ORGANISATIONS that own >=10%, not people (99.9% have no
        # first name; the surname field holds names like GOLDMAN SACHS). Kept in
        # a separate list so the UI never labels a company as a person.
        (orgs if r.get("is_organization") else people).append(item)

    return {
        "organization_name": (rows[0].get("organization_name") or "").strip(),
        "match": (rows[0].get("confidence") or "").strip(),
        "entity": entity,
        "people": people,
        "organizations": orgs,
        "total": len(rows),
        "showing": min(len(rows), _DB_PEOPLE_LIMIT),
        "lobbyists": sum(1 for r in rows if r.get("role_group") == "Lobbyist"),
    }


async def _doing_business_as_of() -> str:
    """Vintage of the Doing Business feed ('' if unknown).

    ⚠ Always label this. The dataset advertises monthly automated updates but
    `rowsUpdatedAt` has read 2025-11-21 for at least eight months.
    """
    try:
        rows = await PostgresModelAsync.select_safe(
            "SELECT last_modified FROM vendor_enrichment_meta "
            "WHERE table_name = 'doing_business_people'")
    except Exception:  # noqa: BLE001
        return ""
    return ((rows[0].get("last_modified") if rows else "") or "")[:10]


async def _passport_as_of() -> str:
    """Publication date of the PASSPort sub-table exports ('' if unknown).

    ⚠ These five exports are refreshed only a few times a year while the vendor
    list itself is daily, so the pages that show them must say "as of" — an
    ownership panel that looks as fresh as the contract list would be a lie.
    """
    try:
        rows = await PostgresModelAsync.select_safe(
            "SELECT max(last_modified) AS lm FROM vendor_enrichment_meta")
    except Exception:  # noqa: BLE001 — table absent on a fresh env
        return ""
    lm = (rows[0].get("lm") if rows else None) or ""
    try:
        # HTTP date ('Tue, 03 Feb 2026 07:00:52 GMT') -> ISO day.
        return datetime.strptime(lm, "%a, %d %b %Y %H:%M:%S %Z").strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return ""


@router.get("/vendor/{id}")
async def get_vendor(id: str, response: Response):
    """Get a single vendor profile with their contracts.

    Why: The Blade template (vendor_profile.blade.php) uses simplified field
    names like 'name', 'passport_supplier_id', etc. — not the raw DB column
    names. We transform the response to match.
    """
    vendor_res = await PostgresModelAsync.select_safe("SELECT * FROM vendors WHERE \"PASSPort Supplier-ID\" = $1", [id])
    if not vendor_res:
        raise HTTPException(status_code=404, detail="Vendor not found")
    v = vendor_res[0]

    vendor = {
        'name': v.get('Vendor Name', ''),
        'passport_supplier_id': v.get('PASSPort Supplier-ID', ''),
        'status': v.get('PASSPort Vendor Status', ''),
        'fms_vendor_code': v.get('FMS Vendor Code', ''),
        'duns_number': v.get('DUNS Number', ''),
        'certification_type': v.get('Certification Type', ''),
        'ethnicity': v.get('Ethnicity', ''),
        'business_category': v.get('Business Category', ''),
        'corporate_structure': v.get('Corporate Structure', ''),
    }

    # ⚠⚠ ONE ROW PER CONTRACT, NOT PER AMENDMENT. `contracts` carries a row per
    # amendment / change order — 53,260 rows for 36,421 distinct contract_ids,
    # 32% duplicates — and the Checkbook spend map is keyed on contract_id. So
    # listing every row attributed the SAME paid figure to each amendment and then
    # summed them: ACCENTURE's CT1-057-20228806565 appears 4 times, each carrying
    # the whole $13.3M, which is how the profile reported paying 197.9% of what it
    # awarded. Both `paid` and `awarded` were inflated by amendment count.
    #
    # Keeps the row with the largest current value, which is the contract's current
    # state — amendments RESTATE the total, they do not add to it (verified on the
    # Ivalua contract, whose amendment rows run 2.3 / 3.1 / 3.9 / 6.5 / 17.8 / 37.9
    # where 37.9 is the whole agreement, not the sum).
    #
    # ⚠ Keyed on `coalesce(contract_id, ctid)`, NEVER on contract_id alone: 2,546
    # rows across 1,866 vendors have NO contract_id (the unregistered rows keyed on
    # EPIN), and a bare DISTINCT ON would collapse all of one vendor's into a single
    # row — INFOPEOPLE CORPORATION has 11, so ten real contracts would vanish from
    # the page. Verified: all 11 survive.
    contracts = await PostgresModelAsync.select_safe(
        "SELECT * FROM ("
        "  SELECT DISTINCT ON (coalesce(contract_id, 'row:' || ctid::text)) * "
        "  FROM contracts WHERE vendor_name = $1 "
        "  ORDER BY coalesce(contract_id, 'row:' || ctid::text), "
        "           current_amount DESC NULLS LAST, award_amount DESC NULLS LAST"
        f") x ORDER BY {contractgrain.VALUE} DESC NULLS LAST", [v['Vendor Name']])

    # Checkbook ACTUALS for this vendor's contracts, via the #20 normalized-id
    # crosswalk — the same in-process map /oce/contracts already uses. The vendor
    # profile previously showed award amounts only: no paid-to-date anywhere, even
    # though contracts, agencies and NYCHA all show it.
    spend_map = await _get_contract_spend_map()
    _spend_cache_headers(response, spend_map)
    # ⚠⚠ THE CITYWIDE VENDORS LIST'S OWN NUMBERS (contractgrain.money_columns), so the
    # profile and the list agree by construction. This summed `award_amount`: the
    # ORIGINAL award, $0 where the contract's current row is an amendment, and
    # unregistered rows counted as awarded. Measured 2026-10-05 over 7,300 vendors:
    # 3,237 figures moved, 233 from $0, $144.96B -> $158.29B; NYCEDC's $2,093M was
    # two In Progress rows (now `in_approval`) beside $12.3B of master limits.
    money = (await PostgresModelAsync.select_safe(
        f"SELECT {contractgrain.money_columns(contractkind.sql_is_master('contract_id'))}, "
        f"COUNT(*) FILTER (WHERE NOT ({contractgrain.REGISTERED})) AS in_approval_count, "
        f"COALESCE(SUM({contractgrain.VALUE}) FILTER (WHERE NOT ({contractgrain.REGISTERED})), 0) AS in_approval "
        f"FROM ({contractgrain.current_sql('WHERE vendor_name = $1')}) g",
        [v['Vendor Name']]) or [{}])[0]
    awarded = float(money.get('committed') or 0)
    ceiling = float(money.get('ceiling') or 0)
    ceiling_count = int(money.get('ceiling_count') or 0)
    paid = 0.0
    payments = 0
    for c in (contracts or []):
        cur, awd = c.get('current_amount'), c.get('award_amount')
        value = float(cur) if cur is not None else (float(awd) if awd is not None else None)
        c['value'] = value
        key = _normalize_contract_id(c.get('normalized_contract_id') or c.get('contract_id'))
        _add_contract_spend(c, spend_map.get(key) if key else None, available=bool(spend_map), amount=value)
        paid += c.get('spent_to_date') or 0.0
        payments += c.get('payment_count') or 0
        # Per-row, so the Contracts list labels a limit or unsigned paper instead
        # of rendering it identically to committed money.
        if not c.get('contract_id'):
            c['amount_kind'] = 'in_approval'
        elif contractkind.is_master(c.get('contract_id')):
            c['amount_kind'] = 'ceiling'
        else:
            c['amount_kind'] = 'committed'
    spend = {
        # `available` is honest about a cold map: _get_contract_spend_map() returns
        # {} on the first call while it populates in the background, and rendering
        # a $0 "paid" tile for a vendor with real payments would be worse than
        # rendering nothing. The frontend gates on this.
        "available": bool(spend_map),
        # ⚠ `awarded` is now COMMITTED money only, and `pct_used` divides by it.
        # Including master ceilings in that denominator understated utilisation
        # for every vendor holding one, because a master's draws are filed under
        # the purchase orders agencies raise against it, never under its own id.
        "awarded": awarded, "paid": paid, "payments": payments,
        "pct_used": round(paid / awarded * 100, 1) if awarded > 0 else None,
        # Reported beside it, never added into it — the Overview's pipeline block
        # established this convention: name the key `ceiling` so it resists
        # being summed with money.
        "ceiling": ceiling, "ceiling_count": ceiling_count,
        # Unregistered rows: in approval, never committed (contractgrain.REGISTERED).
        "in_approval": float(money.get('in_approval') or 0),
        "in_approval_count": int(money.get('in_approval_count') or 0),
    }

    # SBS certified-business profile (what the firm does, contact, capacity, past
    # performance). Guarded inside the helper.
    sbs = await _sbs_profile(v.get('Vendor Name', ''))

    # PASSPort sub-tables: ownership, MOCS performance ratings, registered
    # entity record, corporate family, DBA history. Guarded inside the helper.
    # NY DOS legal-entity record (age, entity type, county, registered agent).
    dos = await _dos_profile(id)

    passport = await _passport_profile(v.get('Vendor Name', ''))
    if passport:
        passport["as_of"] = await _passport_as_of()

    # Doing Business (LL34): a second custodian's view of the same company, plus
    # registered lobbyists. Linked on exact name only — see _doing_business_profile.
    doing_business = await _doing_business_profile(id)
    if doing_business:
        doing_business["as_of"] = await _doing_business_as_of()

    # Related City Record notices via this vendor's contract EPINs (id-based, not name).
    related_notices = await _notices_for_epins([c.get('epin', '') for c in (contracts or [])])

    # NYCHA activity (crosswalked vendors only): reverse-lookup this PASSPort id
    # in nycha_vendor_crosswalk (built by build_nycha_vendor_crosswalk.py), then
    # aggregate the NYCHA DuckDB lake for the matched raw name(s). Guarded — the
    # crosswalk table and the NYCHA lake are optional (fresh envs), and a hiccup
    # here must never break the vendor profile.
    nycha = None
    names = []
    try:
        xw = await PostgresModelAsync.select_safe(
            "SELECT nycha_vendor_name, confidence, match_score FROM nycha_vendor_crosswalk "
            "WHERE passport_supplier_id = $1", [id])
        names = [r['nycha_vendor_name'] for r in (xw or []) if r.get('nycha_vendor_name')]
        if names:
            from routers.nycha import vendor_activity_for_names
            act = await to_duckdb_thread(vendor_activity_for_names, names)
            if act:
                # Surface HOW the link was made (curated / exact / fuzzy + score) so
                # a name-matched join is auditable rather than presented as fact.
                best = (xw or [])[0]
                nycha = {"names": names,
                         "match": {"confidence": best.get("confidence") or "",
                                   "score": float(best["match_score"]) if best.get("match_score") is not None else None},
                         **act}
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] NYCHA vendor activity lookup failed for {id}: {exc}")
        # A failed read is not "no NYCHA activity" (review 2026-11-20 M12): when the vendor IS
        # crosswalked, say the section could not be loaded, and keep this answer out of every cache.
        if names:
            nycha = {"names": names, "read_failed": True}
            response.headers["Cache-Control"] = "no-store"

    # Is this vendor also a civic actor in the org register? (Track B.) Measured
    # 2026-07-31: 52 of 1,248 orgs are also PASSPort vendors — cultural
    # institutions, BIDs, service-delivery nonprofits, political consultancies.
    #
    # ⚠ Joined on `passport_supplier_id`, which by construction holds ONLY links
    # we stand behind; unreviewed candidates live in `candidate_supplier_id` and
    # therefore cannot leak through this query. That is the #146 lesson made
    # structural rather than left to every consumer to remember.
    #
    # ⚠ MULTIPLE orgs may legitimately share one vendor — `United Federation of
    # Teachers` is three register rows (the union plus two bargaining units), all
    # supplier 1713785 — so this is a LIST, not a single value.
    civic = []
    try:
        civic = await PostgresModelAsync.select_safe(
            "SELECT x.org_id, x.org_name, x.match_tier, x.match_score, "
            "       w.type AS org_type, w.display_name "
            "FROM org_vendor_crosswalk x "
            "JOIN wegov_orgs w ON w.id = x.org_id "
            "WHERE x.passport_supplier_id = $1 AND w.retired_at IS NULL "
            "ORDER BY x.org_name", [id]) or []
    except Exception as exc:  # noqa: BLE001
        # The crosswalk is optional (fresh envs) and a hiccup must never break
        # the vendor profile.
        logger.warning(f"[oce] org crosswalk lookup failed for {id}: {exc}")

    # Software product families this vendor supplies, for the "Software
    # Products" section. Optional and independently guarded: the licence tables
    # are derived, so a fresh environment simply has none and the section
    # does not render.
    # ⚠ Scoped to THIS vendor's own contracts by contract_id, not by name --
    # the name join already happened upstream when the profile was resolved,
    # and re-matching on the name here would risk a different answer.
    software = []
    try:
        software = await PostgresModelAsync.select_safe("""
            WITH mine AS (
                SELECT DISTINCT c.contract_id
                FROM contracts c
                WHERE lower(trim(c.vendor_name)) = (
                    SELECT lower(trim("Vendor Name")) FROM vendors
                    WHERE "PASSPort Supplier-ID" = $1 LIMIT 1)
                  AND c.contract_id IS NOT NULL
            )
            SELECT lf.family, lf.slug,
                   count(DISTINCT e.contract_id)      AS contracts,
                   max(d.summary)                     AS summary
            FROM digital_contract_enrichment e
            JOIN mine m       ON m.contract_id = e.contract_id
            JOIN license_family lf ON lf.product_raw = e.license_product
            LEFT JOIN license_family_description d ON d.family = lf.family
            WHERE e.is_license AND NOT lf.is_generic
            GROUP BY lf.family, lf.slug
            ORDER BY count(DISTINCT e.contract_id) DESC, lf.family
        """, [id]) or []
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[oce] licence families unavailable for {id}: {exc_str(exc)}")

    return {
        "vendor": vendor,
        "contracts": contracts or [],
        "spend": spend,
        "sbs": sbs,
        "passport": passport,
        "doing_business": doing_business,
        "dos": dos,
        "related_notices": related_notices,
        "nycha": nycha,
        "civic_orgs": civic,
        "software": software,
    }


@router.get("/filter-options")
async def get_filter_options():
    """Get distinct values for filter dropdowns."""
    # Get contract statuses
    statuses_res = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT status FROM contracts WHERE status IS NOT NULL ORDER BY status"
    )
    statuses = [r['status'] for r in statuses_res] if statuses_res else []
    
    # Get procurement methods
    methods_res = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT procurement_method FROM contracts WHERE procurement_method IS NOT NULL ORDER BY procurement_method"
    )
    methods = [r['procurement_method'] for r in methods_res] if methods_res else []
    
    # Get industries
    industries_res = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT industry FROM contracts WHERE industry IS NOT NULL ORDER BY industry"
    )
    industries = [r['industry'] for r in industries_res] if industries_res else []

    # Checkbook expense categories (Phase D — checkbook_contract_meta). Guarded so a
    # missing/empty table never breaks the (shared) filter-options endpoint.
    expense_categories = []
    try:
        ec_res = await PostgresModelAsync.select_safe(
            "SELECT DISTINCT expense_category FROM checkbook_contract_meta "
            "WHERE expense_category IS NOT NULL AND expense_category != '' ORDER BY expense_category"
        )
        expense_categories = [r['expense_category'] for r in (ec_res or [])]
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[filter-options] expense_category list failed: {exc}")

    # Get solicitation statuses
    sol_statuses_res = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT \"RFx Status\" as rfx_status FROM solicitations WHERE \"RFx Status\" IS NOT NULL ORDER BY \"RFx Status\""
    )
    sol_statuses = [r['rfx_status'] for r in sol_statuses_res] if sol_statuses_res else []
    
    # Get solicitation methods
    sol_methods_res = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT \"Procurement Method\" as procurement_method FROM solicitations WHERE \"Procurement Method\" IS NOT NULL ORDER BY \"Procurement Method\""
    )
    sol_methods = [r['procurement_method'] for r in sol_methods_res] if sol_methods_res else []
    
    # Get solicitation industries
    sol_industries_res = await PostgresModelAsync.select_safe(
        "SELECT DISTINCT \"Industry\" as industry FROM solicitations WHERE \"Industry\" IS NOT NULL ORDER BY \"Industry\""
    )
    sol_industries = [r['industry'] for r in sol_industries_res] if sol_industries_res else []
    
    return {
        "contracts": {
            "statuses": statuses,
            "methods": methods,
            "industries": industries,
            "expense_categories": expense_categories
        },
        "solicitations": {
            "statuses": sol_statuses,
            "methods": sol_methods,
            "industries": sol_industries
        }
    }

# ----------------------------------------------------------------------------
# Contract spend map — spent-to-date / utilization / timeline from the spending
# Parquet, joined onto the Postgres `contracts` via normalized_contract_id (#20).
# ----------------------------------------------------------------------------

def _normalize_contract_id(v: Optional[str]) -> Optional[str]:
    """Alnum-uppercase form — matches contracts.normalized_contract_id."""
    return re.sub(r"[^A-Z0-9]", "", (v or "").upper()) or None


def _fy_of(date_str: Optional[str]) -> Optional[int]:
    """NYC fiscal year (Jul 1–Jun 30) for an ISO date string; FY labelled by end year."""
    m = re.match(r"(\d{4})-(\d{2})", date_str or "")
    if not m:
        return None
    y, mo = int(m.group(1)), int(m.group(2))
    return y + 1 if mo >= 7 else y


def _query_contract_spend_map(target_keys) -> dict:
    """Full-history scan of spent / payments / first & last payment per contract,
    keyed by normalized_contract_id — but ONLY for `target_keys` (the normalized
    ids present in the contracts table).

    Why scoped: NYC spending has ~8M distinct raw contract_ids (POs/documents), so
    an unfiltered GROUP BY materialized an ~8M-entry dict (~5.5 GB) that OOM-killed
    the container — yet every caller only .get()s a real contract's key, so >99%
    was dead weight. Restricting to the ~30k real contracts gives identical
    per-contract values (verified) at ~75 MB. Normalization + grouping run in SQL,
    matching _normalize_contract_id exactly (upper, strip non-alnum), so two raw
    ids that normalize together are merged by GROUP BY. Must run under
    to_duckdb_thread."""
    if not target_keys:
        return {}
    con = _persistent_spending_connection().cursor()
    files = get_spending_files(all_years=True)
    rows = con.execute(
        f"SELECT nkey, SUM(TRY_CAST(check_amount AS DOUBLE)) AS spent, COUNT(*) AS n, "
        f"MIN(issue_date) AS first_date, MAX(issue_date) AS last_date, "
        # Raw ids that do NOT already equal their normalized form. This is what
        # lets _query_contract_detail filter on the raw column (which the Parquet
        # row-group statistics can prune) instead of re-normalizing every row.
        # Free here: this scan already computes nkey and is already grouped.
        f"ARRAY_AGG(DISTINCT contract_id) FILTER (WHERE contract_id <> nkey) AS variants "
        f"FROM ("
        f"  SELECT REGEXP_REPLACE(UPPER(contract_id), '[^A-Z0-9]', '', 'g') AS nkey, "
        f"         contract_id, check_amount, issue_date "
        f"  FROM read_parquet({files}) WHERE contract_id IS NOT NULL AND contract_id != ''"
        # City payments only: a sub-vendor row is the prime's money reported on (spendgrain).
        f"    AND {spendgrain.CITY_PAYMENT}"
        f") WHERE nkey IN (SELECT unnest(string_split(?, chr(10)))) GROUP BY nkey",
        # One newline-joined string, not a `?::VARCHAR[]` list: ~40k keys, which
        # DuckDB 1.5.6 would convert one by one (#1237). Keys are alphanumeric.
        ["\n".join(str(k) for k in target_keys)],
    ).fetchall()
    con.close()
    out: Dict[str, dict] = {}
    for nkey, spent, n, first_date, last_date, variants in rows:
        if not nkey:
            continue
        out[nkey] = {"spent_to_date": float(spent or 0), "payment_count": int(n or 0),
                     "first_payment": first_date, "last_payment": last_date,
                     "raw_variants": list(variants or [])}
    return out


# A program is a handful of contracts; 4,721 is a calendar. Co-termination is
# only shown for groups at or under this size.
_COTERM_MAX_GROUP = 10

# ⚠⚠ THE DEDUP KEY IS THE CONTRACT, NEVER `ctr_id`. `contracts` holds ONE ROW PER
# AMENDMENT — 55,806 rows for 36,421 distinct contract_ids — and every amendment
# carries its OWN ctr_id, so `DISTINCT ON (ctr_id)` is a no-op against amendments
# and each one reads as a separate contract. This is the #262 defect at a new
# surface. `coalesce(contract_id, ctid)` is #262's key and the trap is the same:
# keying on contract_id ALONE collapses every NULL-id row into one, and 2,546 rows
# carry no contract_id.
_CONTRACT_KEY = "coalesce(contract_id, 'row:' || ctid::text)"


async def _related_contracts(ctr_id: str, contract_id: str, vendor: str,
                             agency: str, end_date: str) -> dict:
    """Other contracts a reader of THIS contract should see, in two clearly
    separate kinds. Never merged, because they carry different evidential weight.

    `same_vendor` is a FACT: the same vendor holds these at the same agency. The
    renewal queue already computes vendor concentration ("this vendor holds $189M
    citywide") but publishes it as a NUMBER on a different page, so the claim was
    never traversable from the contract it is made about.

    `co_terminating` is CIRCUMSTANTIAL and labelled as such. Contracts ending on
    the same day at the same agency are often one program — MOCS's PASSPort is
    2 contracts / $61.9M ending 04/27/2027 (Ivalua's $37.9M platform and
    Accenture's $24.0M maintenance), of which the queue previously showed one row
    with no indication a $37.9M platform licence expires with it.
    ⚠ But it is NOT evidence of a shared program, and the page must not say it
    is: see the standing rule against asserting a product identity from
    co-termination plus a shared agency.

    ⚠⚠ BOTH LISTS ARE AT CONTRACT GRAIN, AND THE FIRST DRAFT WAS NOT. It deduped
    with `DISTINCT ON (ctr_id)`, which cannot collapse an amendment because each
    amendment has its own ctr_id. Measured on prod before the fix, and it failed
    in BOTH directions:
      * standing on Ivalua's PASSPort contract, `same_vendor` listed FIVE rows —
        every one an amendment of the contract being read — publishing $33.67M of
        "other contracts" that do not exist. The true answer is zero. 901
        (vendor, agency) groups hold exactly ONE real contract behind >1 row, so
        3,551 contract pages rendered a wholly phantom block, under a heading
        calling it a FACT;
      * 3,239 of 10,404 (vendor, agency) groups were overstated at all, by 16,837
        phantom rows;
      * and the size cap below was applied to a ROW count, so 149 genuine groups
        were dropped as "too big" and 2,762 pages silently lost the block.
    A wrong number that looks measured is worse than an absent one, and this one
    was about a NAMED VENDOR.

    ⚠⚠ TWO RULES MAKE THE SECOND SIGNAL USABLE AT ALL, and without them it is
    almost pure noise. Measured across all 56,806 contracts:
      * 46,607 contracts co-terminate with a different vendor at the same agency;
      * the largest group is **4,721 contracts** (DYCD, 06/30/2023), then 1,873,
        1,835, 1,751 — and EVERY oversized group lands on **06/30**, the NYC
        fiscal-year boundary, where a shared end date carries no information.
    So: groups larger than _COTERM_MAX_GROUP are dropped, and 06/30 is excluded
    outright. Both rules are stated on the page, because a threshold the reader
    cannot see is indistinguishable from an opinion.
    """
    out = {"same_vendor": [], "co_terminating": [],
           "coterm_max_group": _COTERM_MAX_GROUP}
    cols = ("ctr_id, contract_id, contract_title, vendor_name, agency, "
            "current_amount, award_amount, start_date, end_date")
    self_key = str(contract_id or "")

    def _not_self(rows):
        """Drop the contract being read. Its OWN amendments share its
        contract_id, so excluding by ctr_id alone leaves them in the list — which
        is how a contract came to be listed as related to itself."""
        return [dict(r) for r in rows
                if str(r.get("ctr_id")) != str(ctr_id)
                and not (self_key and str(r.get("contract_id") or "") == self_key)]

    try:
        if vendor and agency:
            out["same_vendor"] = _not_self(await PostgresModelAsync.select_safe(
                f"SELECT DISTINCT ON ({_CONTRACT_KEY}) {cols} FROM contracts "
                "WHERE vendor_name = $1 AND agency = $2 "
                f"AND {_CONTRACT_KEY} <> $3 "
                f"ORDER BY {_CONTRACT_KEY}, current_amount DESC NULLS LAST LIMIT 25",
                [vendor, agency, self_key]) or [])
        # ⚠ `NOT LIKE '06/30/%'` is the fiscal-boundary exclusion; the cap below is
        # the size rule. Dropping either re-admits the 4,721-contract group.
        if agency and end_date and not str(end_date).startswith("06/30"):
            peers = await PostgresModelAsync.select_safe(
                f"SELECT DISTINCT ON ({_CONTRACT_KEY}) {cols} FROM contracts "
                "WHERE agency = $1 AND end_date = $2 "
                f"ORDER BY {_CONTRACT_KEY}, current_amount DESC NULLS LAST",
                [agency, end_date]) or []
            # ⚠ `peers` is CONTRACT-grain, so the cap counts contracts. Counting
            # rows here dropped 149 real groups whose only sin was amendments.
            if 1 < len(peers) <= _COTERM_MAX_GROUP:
                out["co_terminating"] = _not_self(peers)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[contract {ctr_id}] related-contracts lookup failed: {exc_str(exc)}")
    return out


async def _program_for_contract(contract_id: str) -> Optional[dict]:
    """The curated PROGRAMME this contract belongs to, or None.

    ⚠⚠ SCOPED TO `tier = 'curated'`, AND THAT IS THE WHOLE SAFETY ARGUMENT.
    `contract_program` is built by build_program_groups.py from a
    version-controlled seed, and a program asserts far more than the
    co-termination block below it does — that block's own copy says a shared end
    date "is not evidence" of a shared program. An unreviewed grouping therefore
    must not be able to reach a page by omission, which is #146's rule made
    structural for a third time (after licence families and the org<->vendor
    crosswalk).

    ⚠ Returns None rather than an empty program when the contract belongs to
    none, so the caller renders nothing instead of an empty panel — "this
    contract is in no program" and "programs are broken" must not look
    identical to the template.

    ⚠ MONEY IS TWO KEYS. `value` is committed money and `ceiling` is master-
    agreement headroom, and they are never added — #261/#294/#301 found that
    same defect three times. The key is named `ceiling` so it resists summing.
    """
    if not contract_id:
        return None
    try:
        rows = await PostgresModelAsync.select_safe(
            "SELECT program_slug, program_name, note FROM contract_program "
            "WHERE contract_id = $1 AND tier = 'curated' LIMIT 1", [contract_id])
        if not rows:
            return None
        slug = rows[0]["program_slug"]
        # Members at CONTRACT grain. `contract_program` is keyed on contract_id,
        # so the join cannot multiply rows the way a join to raw `contracts`
        # would (#262/#278) — but the contracts side still needs its dedup,
        # because one contract_id has many amendment rows.
        members = await PostgresModelAsync.select_safe(
            f"""SELECT DISTINCT ON (c.contract_id)
                       c.contract_id, c.ctr_id, c.contract_title, c.vendor_name,
                       c.agency, c.end_date,
                       coalesce(c.current_amount, c.award_amount, 0) AS value,
                       {contractkind.sql_is_master('c.contract_id')} AS is_master
                  FROM contract_program p
                  JOIN contracts c ON c.contract_id = p.contract_id
                 WHERE p.program_slug = $1 AND p.tier = 'curated'
                 ORDER BY c.contract_id, coalesce(c.current_amount, 0) DESC,
                          coalesce(c.award_amount, 0) DESC, c.ctr_id""", [slug]) or []
    except Exception as exc:  # noqa: BLE001
        # WARNING, not ERROR: an absent table is the legitimate state before the
        # first build, and the contract page renders perfectly without this.
        logger.warning(f"[contract {contract_id}] program lookup failed: {exc_str(exc)}")
        return None
    if not members:
        return None
    rows_out = [{
        "contract_id": m["contract_id"], "ctr_id": m["ctr_id"],
        "title": m["contract_title"], "vendor": m["vendor_name"],
        "agency": m["agency"], "end_date": m["end_date"],
        "value": float(m["value"] or 0), "is_master": bool(m["is_master"]),
    } for m in members]
    # ⚠ Identities, not spellings (audit 2026-10-20): see agencyalias / vendorids.
    p_ident = await agencyalias.identities(PostgresModelAsync, [r["agency"] for r in rows_out], logger)
    p_vmap = await vendorids.unique_map(PostgresModelAsync, logger)
    return {
        "slug": slug,
        "name": rows[0]["program_name"],
        "note": rows[0]["note"] or "",
        "contracts": len(rows_out),
        "vendors": len({vendorids.group_key(r["vendor"], vendor_ids=p_vmap)
                        for r in rows_out if (r["vendor"] or "").strip()}),
        "agencies": agencyalias.identity_count(p_ident, [r["agency"] for r in rows_out]),
        "value": sum(r["value"] for r in rows_out if not r["is_master"]),
        "ceiling": sum(r["value"] for r in rows_out if r["is_master"]),
        "members": sorted(rows_out, key=lambda r: -r["value"]),
    }


async def _precomputed_spend_map() -> Optional[dict]:
    """The spend map from `contract_spend`, built offline by
    build_contract_timeline.py. Returns None when the table is absent or empty, so
    the caller falls back to the live DuckDB scan.

    ⚠ THIS IS WHAT REMOVES THE ~60s COLD WINDOW. `_populate_contract_spend` scans
    the whole lake in the background and returns {} meanwhile, so for about a
    minute after EVERY api restart — including the daily 04:00 cron — every
    contract page rendered an empty spend section and `/oce/contracts/export` sent
    `no-store`. A Postgres read of ~31.6k rows is fast enough to do inline, so the
    map is populated before the first request instead of a minute after it.
    """
    try:
        rows = await PostgresModelAsync.select_safe(
            "SELECT nkey, spent_to_date, payment_count, first_payment, last_payment, "
            "raw_variants FROM contract_spend")
    except Exception as exc:  # noqa: BLE001
        # WARNING, not ERROR: an absent table is the legitimate state before the
        # first build, and the DuckDB path still serves the page.
        logger.warning(f"[contracts] precomputed spend map unavailable: {exc_str(exc)}")
        return None
    if not rows:
        return None
    return {r["nkey"]: {"spent_to_date": float(r["spent_to_date"] or 0),
                        "payment_count": int(r["payment_count"] or 0),
                        "first_payment": r["first_payment"],
                        "last_payment": r["last_payment"],
                        "raw_variants": list(r["raw_variants"] or [])}
            for r in rows if r["nkey"]}


async def _precomputed_contract_detail(key: str) -> Optional[dict]:
    """One contract's timeline + payee rollup from Postgres, or None to fall back.

    ⚠ Returns None — not an empty detail — when the contract has no precomputed
    rows, because those two states are different and only one of them should
    trigger the Parquet scan. A contract registered since the last lake refresh
    genuinely has no rows here and must still render.
    """
    try:
        tl = await PostgresModelAsync.select_safe(
            "SELECT month, total FROM contract_timeline WHERE nkey = $1 ORDER BY month",
            [key])
        pv = await PostgresModelAsync.select_safe(
            "SELECT payee_name, sub_vendor, prime, spent, n FROM contract_payees "
            "WHERE nkey = $1 ORDER BY rank", [key])
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[contract] precomputed detail unavailable: {exc_str(exc)}")
        return None
    if not tl and not pv:
        return None
    return {
        "timeline": {"labels": [r["month"] for r in tl],
                     "values": [float(r["total"] or 0) for r in tl]},
        # ⚠ The SAME row shape as _query_contract_detail's: the page read
        # `is_sub_vendor` and the chat `sub_vendor`, and each shape carried only one,
        # so on prod (this path) the page badged every sub-vendor as a Prime.
        "vendors": [_payee_row(r["payee_name"], r["sub_vendor"], r["prime"],
                               r["spent"], r["n"]) for r in pv],
    }


_contract_spend_populating = False  # guards against concurrent background scans


async def _populate_contract_spend() -> None:
    """Background: the full-history scan, cached. Never on the request path (the
    all-years scan can take >60s cold). Scoped to the contract ids that exist in
    the contracts table so the in-memory map stays bounded (see
    _query_contract_spend_map) — derives the key set exactly as the lookups do."""
    global _contract_spend_populating
    try:
        crows = await PostgresModelAsync.select_safe(
            "SELECT normalized_contract_id, contract_id FROM contracts"
        )
        targets = set()
        for r in (crows or []):
            k = _normalize_contract_id(r.get('normalized_contract_id') or r.get('contract_id'))
            if k:
                targets.add(k)
        m = await to_duckdb_thread(_query_contract_spend_map, targets)
        _contract_spend_cache['data'] = m
        _contract_spend_cache['ts'] = time.time()
        logger.info(f"[contracts] spend map ready ({len(m)} contracts, {len(targets)} targets)")
    except Exception as exc:  # noqa: BLE001
        # ALERTS: no spend/utilization on any contract, and "no spend" looks identical to "$0 spent".
        logger.error(f"[contracts] spend-map build failed: {exc}")
    finally:
        _contract_spend_populating = False


async def _get_contract_spend_map() -> dict:
    """Non-blocking accessor. Returns the cached map when fresh; otherwise kicks off
    a one-shot background scan and returns whatever's on hand ({} the first time) so
    /oce/contracts never blocks on the S3 read. (Ideally scheduler-precomputed.)"""
    global _contract_spend_populating
    c = _contract_spend_cache
    if c['data'] is not None and (time.time() - c['ts']) < CONTRACT_SPEND_CACHE_TTL:
        return c['data']
    # ⚠ PRECOMPUTE FIRST, DuckDB only as a fallback. Reading ~31.6k rows from
    # Postgres is fast enough to do inline, which is what closes the cold window;
    # the background scan stays for a fresh environment where the builder has not
    # run yet, and is deliberately NOT deleted (see build_contract_timeline.py).
    pre = await _precomputed_spend_map()
    if pre:
        c['data'] = pre
        c['ts'] = time.time()
        return pre
    if not _contract_spend_populating:
        _contract_spend_populating = True
        asyncio.create_task(_populate_contract_spend())
    return c['data'] or {}


def _spend_cache_headers(response: Response, spend_map: dict) -> None:
    """Mark a response built from the contract spend map as cacheable, or not.

    ⚠ THE MAP IS EMPTY FOR ~1 MINUTE AFTER EVERY api RESTART, including the daily
    04:00 cron. `_get_contract_spend_map()` is deliberately non-blocking: it kicks
    off a background scan and returns `{}` meanwhile, and callers render nothing
    rather than a false $0. That is correct for a live request and WRONG to cache —
    Cloudflare's edge TTL would pin an empty spend section for the whole TTL, so a
    routine restart could blank the figures on every contract page for 10 minutes.
    Measured 2026-08-04: `/oce/contract/{id}` went 0.580s -> 0.044s once cached, so
    the cache is worth keeping; this is what makes it safe.

    A cold map is the one state where the response is correct but INCOMPLETE, and
    incomplete is exactly what must not be stored. `no-store` (not `no-cache`)
    because we want it neither kept nor revalidated — the next request should build
    a fresh response, by which point the scan has almost certainly finished.

    ⚠ Has no effect until the Cloudflare Cache Rule uses `respect_origin`; under
    `override_origin` the edge ignores every header we send here. See the ordering
    note in api/main.py — the api ships first, the rule flips second.
    """
    response.headers["Cache-Control"] = (
        f"public, max-age={_EDGE_MAX_AGE}" if spend_map else "no-store"
    )


_EDGE_MAX_AGE = int(os.getenv("API_EDGE_MAX_AGE", "600"))


def _add_contract_spend(contract: dict, spend: Optional[dict], available: bool = True,
                        amount: Optional[float] = None) -> dict:
    """Attach spent_to_date / payment_count / pct_used to a contract row.

    ⚠⚠ `available=False` (a COLD map) is not "no payments": every figure is None and
    the row says `spend_available: False`. Measured 2026-09-30 on a stack without the
    precomputed `contract_spend` table: after an api restart, 28,878 of 35,014
    contracts with real Checkbook payments (e.g. $1,030,188,447 on
    CT1-850-20238807786) were reported as $0.00 spent, 0% used, because a missing
    map entry was read as 0. Prod fills the map before the first request from
    `contract_spend`, so there it happens only if that precompute is missing.
    A WARM map with no entry still means no Checkbook payment matched this contract,
    which is a real 0 — that case is unchanged. test_cold_spend_map.py."""
    contract["spend_available"] = bool(available)
    if not available:
        for k in ("spent_to_date", "payment_count", "first_payment", "last_payment", "pct_used"):
            contract[k] = None
        return contract
    # `amount` is the caller's value for the denominator (the vendor profile passes
    # current-else-award); without it, the row's award as before.
    award = (amount if amount is not None else contract.get("award_amount")) or 0
    try:
        award = float(award)
    except (TypeError, ValueError):
        award = 0.0
    spent = float(spend["spent_to_date"]) if spend else 0.0
    contract["spent_to_date"] = spent
    contract["payment_count"] = spend["payment_count"] if spend else 0
    contract["first_payment"] = spend["first_payment"] if spend else None
    contract["last_payment"] = spend["last_payment"] if spend else None
    contract["pct_used"] = round(spent / award * 100, 1) if award > 0 else None
    return contract


def _payee_row(payee, sub_vendor, prime, spent, n) -> dict:
    """One row of a contract's payee rollup, from either source (precomputed or live).

    A sub-vendor row is money the PRIME reports paying on, out of its own City
    payments (modules/spendgrain): `reported_by_prime` says so, and it is never part
    of the contract's paid figure."""
    is_sub = (sub_vendor == "Yes")
    return {"payee": payee, "sub_vendor": "Yes" if is_sub else "No", "is_sub_vendor": is_sub,
            "reported_by_prime": is_sub,
            "prime_vendor": (prime if prime and prime != "N/A" else None),
            "spent": float(spent or 0), "payments": int(n or 0)}


def _query_contract_detail(normalized_id: str, first_date: Optional[str],
                           last_date: Optional[str],
                           raw_variants: Optional[list] = None) -> dict:
    """Timeline (by month) + top payee/sub-vendor rollup for one contract. Scans only
    the fiscal years the contract has payments in (from the spend map) to bound cost.

    Two things keep this cheap, both measured on prod 2026-07-27 against contract
    CT182620151425458 (1,592 payments spanning FY2015-FY2026, the worst case found):

    1. **Filter the RAW column, never a function of it.** This used to test
       `regexp_replace(upper(contract_id), ...) = ?`, which forces DuckDB to
       decode and re-normalize every row of every scanned partition — no
       row-group pruning is possible against a computed expression. The lake
       already stores contract_id un-dashed and uppercase, so plain equality
       returns byte-identical results while letting the Parquet statistics skip
       whole row groups: 4.53s -> 0.82s on the timeline query alone.

       Correctness is not assumed: 13,783 of 26.3M rows (0.05%) DO carry a raw
       id that normalization would change (dashed `PON...` purchase orders,
       1,131 distinct). `_query_contract_spend_map` collects those per contract
       as `raw_variants` — free, since it already computes nkey — and they are
       added to the IN list here. Today that set is empty for every one of the
       36,421 real contracts, but a future Checkbook refresh introducing one
       will be picked up automatically rather than silently dropping payments.

    2. **One scan, not two.** The timeline and payee rollups need exactly the
       same filtered rows, so they are materialized once and aggregated twice:
       1.59s -> 0.79s. Total for the worst case: 8.69s -> 0.79s (~11x).

    Must run under to_duckdb_thread.
    """
    fys = sorted({fy for fy in (_fy_of(first_date), _fy_of(last_date)) if fy})
    if fys:
        years = list(range(min(fys), max(fys) + 1))
        urls = []
        for fy in years:
            urls.append(get_spending_files(fiscal_year=fy)[1:-1])  # strip the [ ]
        files = "[" + ", ".join(u for u in urls if u) + "]"
    else:
        files = get_spending_files(all_years=True)

    ids = [normalized_id] + [v for v in (raw_variants or []) if v and v != normalized_id]
    ph = ", ".join("?" for _ in ids)
    con = _persistent_spending_connection().cursor()
    row = con.execute(
        f"WITH payments AS MATERIALIZED ("
        f"  SELECT issue_date, check_amount, payee_name, sub_vendor, associated_prime_vendor "
        f"  FROM read_parquet({files}) WHERE contract_id IN ({ph})"
        f"), tl AS ("
        f"  SELECT strftime(TRY_CAST(issue_date AS DATE), '%Y-%m') AS m, "
        f"         COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS t "
        # ⚠ City payments only; the payee rollup below keeps the sub rows, labelled.
        f"  FROM payments WHERE issue_date IS NOT NULL AND {spendgrain.CITY_PAYMENT} GROUP BY m"
        f"), vn AS ("
        f"  SELECT payee_name, sub_vendor, associated_prime_vendor, "
        f"         COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS spent, COUNT(*) AS n "
        f"  FROM payments GROUP BY 1, 2, 3 "
        f"  ORDER BY spent DESC, payee_name, sub_vendor, associated_prime_vendor LIMIT 25"
        f") SELECT "
        f"  (SELECT list({{'m': m, 't': t}} ORDER BY m) FROM tl), "
        f"  (SELECT list({{'p': payee_name, 'sv': sub_vendor, 'pv': associated_prime_vendor, "
        f"                 's': spent, 'n': n}} "
        f"  ORDER BY spent DESC, payee_name, sub_vendor, associated_prime_vendor) FROM vn)",
        ids
    ).fetchone()
    con.close()

    timeline = (row[0] if row else None) or []
    vendors = (row[1] if row else None) or []
    return {
        "timeline": {"labels": [r["m"] for r in timeline],
                     "values": [float(r["t"]) for r in timeline]},
        "vendors": [_payee_row(v["p"], v["sv"], v["pv"], v["s"], v["n"]) for v in vendors],
    }


def _row_figure(c: dict) -> Optional[float]:
    """One contract row's figure, current-else-award (the money rule), or None."""
    v = c.get('current_amount')
    if v is None:
        v = c.get('award_amount')
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _contracts_where(q, agency, status, method, industry, min_amount, max_amount, expense_category=None):
    """Parametrized WHERE for the Postgres `contracts` table. Returns
    (where_sql, params, next_param_index)."""
    clauses, params, i = [], [], 1
    if q:
        clauses.append(f"(contract_title ILIKE ${i} OR contract_id ILIKE ${i+1} OR vendor_name ILIKE ${i+2})")
        params += [f"%{q}%", f"%{q}%", f"%{q}%"]; i += 3
    if agency:
        clauses.append(f"agency ILIKE ${i}"); params.append(f"%{agency}%"); i += 1
    if status:
        clauses.append(f"status = ${i}"); params.append(status); i += 1
    if method:
        clauses.append(f"procurement_method = ${i}"); params.append(method); i += 1
    if industry:
        clauses.append(f"industry = ${i}"); params.append(industry); i += 1
    if expense_category:
        # expense_category lives in checkbook_contract_meta (Phase D) — filter via the id crosswalk.
        clauses.append(f"normalized_contract_id IN (SELECT normalized_contract_id FROM checkbook_contract_meta WHERE expense_category = ${i})")
        params.append(expense_category); i += 1
    # The figure the row prints (current-else-award), not the original award.
    if min_amount not in (None, ""):
        clauses.append(f"coalesce(current_amount, award_amount) >= ${i}"); params.append(float(min_amount)); i += 1
    if max_amount not in (None, ""):
        clauses.append(f"coalesce(current_amount, award_amount) <= ${i}"); params.append(float(max_amount)); i += 1
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    return where, params, i


async def _attach_contract_meta(rows: list) -> None:
    """Merge purpose / expense_category / award_method (Checkbook, checkbook_contract_meta)
    onto contract rows by normalized_contract_id. Missing → None (falls back to title)."""
    keys = sorted({k for c in (rows or [])
                   if (k := _normalize_contract_id(c.get('normalized_contract_id') or c.get('contract_id')))})
    if not keys:
        return
    ph = ",".join(f"${i+1}" for i in range(len(keys)))
    try:
        meta = await PostgresModelAsync.select_safe(
            f"SELECT normalized_contract_id AS n, purpose, expense_category, award_method "
            f"FROM checkbook_contract_meta WHERE normalized_contract_id IN ({ph})", keys)
    except Exception as exc:  # noqa: BLE001
        # ALERTS: purpose + expense_category silently blank on every contract row.
        logger.error(f"[contracts] meta join failed: {exc}")
        meta = []
    mmap = {m['n']: m for m in (meta or [])}
    for c in (rows or []):
        m = mmap.get(_normalize_contract_id(c.get('normalized_contract_id') or c.get('contract_id')))
        c['purpose'] = m['purpose'] if m else None
        c['expense_category'] = m['expense_category'] if m else None
        c['award_method'] = m['award_method'] if m else None


# ⚠⚠ THE /procurement CONTRACTS EXPLORER IS AT CONTRACT GRAIN (audit B2, 2026-10-20).
# It listed `contracts` rows, one per AMENDMENT: 63,022 "contracts", the same contract
# on several rows, and `sort=amount` ordered by `award_amount`, so a master agreement's
# registered amount (CDW, $3.00B) sorted among committed contracts. Now each contract
# once (`contractgrain.current_sql()`, filters applied to its current row), each row
# says its `amount_kind` (the vendor profile's three: committed / ceiling = a master's
# registered amount / in_approval = no contract_id yet, not committed), and the amount
# sort is COMMITTED money: masters and rows in approval (NULL there) come after every
# committed row in either direction.
_CONTRACT_LIST_FROM = (f"(SELECT c.*, CASE WHEN NOT (c.{contractgrain.REGISTERED}) THEN 'in_approval' "
                       f"WHEN {contractkind.sql_is_master('c.contract_id')} THEN "
                       "'ceiling' "   # the payload's code for a registered amount, never shown
                       f"ELSE 'committed' END AS amount_kind "
                       f"FROM ({contractgrain.current_sql(with_key=True)}) c) c")
_CONTRACT_LIST_SORTS = {
    'amount': (f"(CASE WHEN c.amount_kind = 'committed' "
               f"THEN {digitalscope.committed_sql('derived', 'c')} END)"),
    'date': contractterm.sql_date('c.start_date'),
    'vendor': 'c.vendor_name',
    'agency': 'c.agency',
}


@router.get("/contracts")
async def list_contracts(
    response: Response,
    page: int = 1,
    limit: int = 50,
    q: Optional[str] = None,
    agency: Optional[str] = None,
    status: Optional[str] = None,
    method: Optional[str] = None,
    industry: Optional[str] = None,
    expense_category: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    sort: str = 'amount',
    order: str = 'desc'
):
    limit = _clamp_limit(limit)
    offset = (max(page, 1) - 1) * limit
    where_str, params, param_idx = _contracts_where(q, agency, status, method, industry, min_amount, max_amount, expense_category)

    sql_sort = _CONTRACT_LIST_SORTS.get(sort, _CONTRACT_LIST_SORTS['amount'])
    sql_order = 'ASC' if order == 'asc' else 'DESC'

    data_sql = f"""
        SELECT * FROM {_CONTRACT_LIST_FROM}
        {where_str}
        ORDER BY {sql_sort} {sql_order} NULLS LAST, contract_key
        LIMIT ${param_idx} OFFSET ${param_idx+1}
    """

    count_sql = f"SELECT count(*) as c FROM {_CONTRACT_LIST_FROM} {where_str}"
    
    rows = await PostgresModelAsync.select_safe(data_sql, params + [limit, offset])
    total_res = await PostgresModelAsync.select_safe(count_sql, params)
    total = total_res[0]['c'] if total_res else 0

    # Join spent-to-date / utilization from the spending Parquet.
    spend_map = await _get_contract_spend_map()
    _spend_cache_headers(response, spend_map)
    for c in (rows or []):
        key = _normalize_contract_id(c.get('normalized_contract_id') or c.get('contract_id'))
        _add_contract_spend(c, spend_map.get(key) if key else None, available=bool(spend_map), amount=_row_figure(c))
    # Join purpose / expense_category / award_method (Checkbook meta, Phase D).
    await _attach_contract_meta(rows or [])

    return {
        "data": rows,
        # False while the spend map is cold: every row's spend figures are None,
        # never 0 (see _add_contract_spend).
        "spend_available": bool(spend_map),
        "total": total,
        "page": page,
        "pages": math.ceil(total / limit)
    }


@router.get("/contracts/export")
async def export_contracts(
    q: Optional[str] = None, agency: Optional[str] = None, status: Optional[str] = None,
    method: Optional[str] = None, industry: Optional[str] = None,
    expense_category: Optional[str] = None,
    min_amount: Optional[float] = None, max_amount: Optional[float] = None,
    sort: str = 'amount', order: str = 'desc',
):
    """Download the current contract filter set as CSV (with spent-to-date, capped 50k).
    The same rows, in the same order, as the explorer (`_CONTRACT_LIST_FROM`)."""
    where_str, params, _ = _contracts_where(q, agency, status, method, industry, min_amount, max_amount, expense_category)
    sql_sort = _CONTRACT_LIST_SORTS.get(sort, _CONTRACT_LIST_SORTS['amount'])
    sql_order = 'ASC' if order == 'asc' else 'DESC'
    rows = await PostgresModelAsync.select_safe(
        f"SELECT contract_id, contract_title, agency, vendor_name, award_amount, current_amount, "
        f"amount_kind, status, start_date, end_date, procurement_method, industry, normalized_contract_id "
        f"FROM {_CONTRACT_LIST_FROM} {where_str} ORDER BY {sql_sort} {sql_order} NULLS LAST, contract_key LIMIT 50000",
        params,
    ) or []
    spend_map = await _get_contract_spend_map()
    if not spend_map:
        # ⚠ A COLD MAP IS A 503, NEVER A CSV OF ZEROS. The download goes straight
        # from the browser to this endpoint and is saved as a file, where "$0.00
        # spent" reads as a fact (28,878 contracts did, measured 2026-09-30). The map
        # is filled in about a minute — or immediately, from `contract_spend`, on prod.
        return Response(
            content="Spend-to-date is still loading after a restart. Please try the export again in a minute.\n",
            status_code=503, media_type="text/plain",
            headers={"Retry-After": "60", "Cache-Control": "no-store"})
    # `amount` is the row's figure (current-else-award); `amount_kind` says whether it
    # is committed money, a master agreement's registered amount, or in approval
    # (not committed). Never sum across kinds.
    cols = ["contract_id", "title", "agency", "vendor", "amount", "amount_kind", "award_amount",
            "spent_to_date", "pct_used", "status", "start_date", "end_date", "method", "industry"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for c in rows:
        key = _normalize_contract_id(c.get('normalized_contract_id') or c.get('contract_id'))
        sp = spend_map.get(key) if key else None
        figure = _row_figure(c)
        spent = float(sp['spent_to_date']) if sp else 0.0
        pct = round(spent / figure * 100, 1) if figure else ''
        w.writerow([c.get('contract_id', ''), c.get('contract_title', ''), c.get('agency', ''),
                    c.get('vendor_name', ''), '' if figure is None else figure,
                    {'ceiling': 'registered amount', 'in_approval': 'in approval, not committed'}
                    .get(c.get('amount_kind'), 'committed'),
                    c.get('award_amount', ''), spent, pct, c.get('status', ''),
                    c.get('start_date', ''), c.get('end_date', ''),
                    c.get('procurement_method', ''), c.get('industry', '')])
    resp = Response(content=buf.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="databook-contracts.csv"',
        "X-Row-Count": str(len(rows)),
    })
    # ⚠ Set on the RETURNED Response, not an injected one: when a handler returns
    # its own Response, FastAPI does not merge the injected `response` object's
    # headers, so the usual pattern would silently do nothing here. Same rule as
    # the JSON endpoints — a CSV built from a cold spend map must not be stored.
    _spend_cache_headers(resp, spend_map)
    return resp

@router.get("/solicitations")
async def list_solicitations(
    page: int = 1,
    limit: int = 50,
    q: Optional[str] = None,
    agency: Optional[str] = None,
    status: Optional[str] = None,
    method: Optional[str] = None,
    industry: Optional[str] = None,
    sort: str = 'due_date',
    order: str = 'desc'
):
    limit = _clamp_limit(limit)
    offset = (max(page, 1) - 1) * limit
    
    where_clauses = []
    params = []
    param_idx = 1
    
    if q:
        where_clauses.append(f"(\"Procurement Name\" ILIKE ${param_idx} OR \"EPIN\" ILIKE ${param_idx+1} OR \"Agency\" ILIKE ${param_idx+2})")
        params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
        param_idx += 3
        
    if agency:
        where_clauses.append(f"\"Agency\" ILIKE ${param_idx}")
        params.append(f"%{agency}%")
        param_idx += 1
        
    if status:
        where_clauses.append(f"\"RFx Status\" = ${param_idx}")
        params.append(status)
        param_idx += 1
        
    if method:
        where_clauses.append(f"\"Procurement Method\" = ${param_idx}")
        params.append(method)
        param_idx += 1
        
    if industry:
        where_clauses.append(f"\"Industry\" = ${param_idx}")
        params.append(industry)
        param_idx += 1
        
    where_str = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""
    
    valid_sorts = {
        'release_date': 'TO_DATE(NULLIF("Release Date", \'\'), \'MM/DD/YYYY\')',
        'due_date': 'TO_DATE(NULLIF("Due Date", \'\'), \'MM/DD/YYYY\')',
        'agency': '"Agency"',
        'name': '"Procurement Name"'
    }
    sql_sort = valid_sorts.get(sort, 'TO_DATE(NULLIF("Due Date", \'\'), \'MM/DD/YYYY\')')
    sql_order = 'ASC' if order == 'asc' else 'DESC'
    
    data_sql = f"""
        SELECT * FROM solicitations
        {where_str}
        ORDER BY {sql_sort} {sql_order} NULLS LAST, ctid
        LIMIT ${param_idx} OFFSET ${param_idx+1}
    """
    
    count_sql = f"SELECT count(*) as c FROM solicitations {where_str}"
    
    rows = await PostgresModelAsync.select_safe(data_sql, params + [limit, offset])
    total_res = await PostgresModelAsync.select_safe(count_sql, params)
    total = total_res[0]['c'] if total_res else 0
    
    return {
        "data": rows,
        "total": total,
        "page": page,
        "pages": math.ceil(total / limit)
    }

async def _contract_row(id: str) -> Optional[dict]:
    """The CONTRACT behind `id` (a CTR-ID or a Contract ID): its contract-grain row.

    ⚠ `contracts` has one row per AMENDMENT, and this used to return whichever row
    Postgres read first (no ORDER BY): on prod 2026-10-05 that was not the contract's
    own row for 8,211 of 9,732 multi-row contracts. CT1-071-20268800049 showed its
    "Decrease" amendment (award blank, -$60,650,364), so the page read "Award amount
    $0" for a $75,728,088 award whose running total is $15,077,724.

    Every link into the page means "this contract" (none targets an amendment), so
    an amendment's CTR-ID resolves to its contract, and the row is the one every
    list and total uses: modules/contractgrain, the one owner of that rule. A row
    with no Contract ID is a vehicle still in approval and is its own contract.
    """
    hit = await PostgresModelAsync.select_safe(
        "SELECT * FROM contracts WHERE ctr_id = $1 LIMIT 1", [id])
    if hit and not hit[0].get("contract_id"):
        return hit[0]
    cid = hit[0]["contract_id"] if hit else id
    rows = await PostgresModelAsync.select_safe(
        contractgrain.current_sql("WHERE contract_id = $1") + " LIMIT 1", [cid])
    return rows[0] if rows else None


async def _amended_term(contract: dict) -> Optional[dict]:
    """How amendments changed the contract's term, or None when nothing did.

    The loader (data_scheduler._current_term) writes on every row the contract's
    CURRENT registered end into `end_date` (NULL when no row is registered) and the
    end its newest amendment still in approval would set into `pending_end_date`.
    Lists, totals and the queue read the same two columns. This adds the history:

      original_end_date   the end on the contract's FIRST registered row, when the
                          current end differs;
      direction           "extended" | "shortened", current vs original;
      registration_date   when the amendment now in effect was registered;
      pending_end_date    as loaded, when it differs from the current end.

    Guarded: a failed lookup is no "Amended term" flag, never a 500.
    """
    cid, end = contract.get("contract_id"), contract.get("end_date")
    pend = contract.get("pending_end_date")
    if not cid:
        return None
    out = {"end_date": end}
    if pend and pend != end:
        out["pending_end_date"] = pend
    if end:
        reg, rowend = contractterm.sql_date("registration_date"), contractterm.sql_date("row_end_date")
        try:
            rows = await PostgresModelAsync.select_safe(
                f"SELECT (SELECT row_end_date FROM contracts WHERE contract_id = $1 AND {reg} IS NOT NULL "
                f"        AND {rowend} IS NOT NULL ORDER BY {reg}, length(ctr_id), ctr_id LIMIT 1) AS original, "
                f"       (SELECT registration_date FROM contracts WHERE contract_id = $1 AND {reg} IS NOT NULL "
                f"        AND {rowend} IS NOT NULL ORDER BY {reg} DESC, length(ctr_id) DESC, ctr_id DESC LIMIT 1) AS latest_reg",
                [cid])
        except Exception as e:  # noqa: BLE001
            logger.warning("[contract %s] amended term unavailable: %s", cid, exc_str(e))
            rows = []
        r = rows[0] if rows else {}

        def ymd(v):
            try:
                m, d, y = str(v).split("/")
                return (int(y), int(m), int(d))
            except ValueError:
                return None
        orig = r.get("original")
        if orig and orig != end and ymd(orig) and ymd(end):
            out.update(original_end_date=orig, registration_date=r.get("latest_reg"),
                       direction="extended" if ymd(end) > ymd(orig) else "shortened")
    return out if len(out) > 1 else None


async def _contract_amendments(contract: dict) -> list:
    """Every row PASSPort holds for this contract, oldest registration first: the
    contract's own row and each amendment (the chat's amendment history, P1).

    ⚠ What each row's money MEANS (measured 2026-10-08 on the local copy, and the
    rule #602 kept): the contract's own row carries the award and the RUNNING
    TOTAL in `current_amount`; an amendment row carries only its own CHANGE
    (CT 4557990: $342.2M award, $402.7M running total = the award plus three
    amendments of $13.2M, $45.4M and $1.9M). So the rows are never summed here or
    by a reader: `is_contract_row` says which one states the total. A row PASSPort
    has not registered carries its amount in `pending_amount` (not committed).

    ⚠ `SELECT *` and the ordering in Python, so a database without the term
    columns (an older local copy, CI's empty stack) still renders the page.
    """
    cid = contract.get("contract_id")
    if not cid:
        return []
    rows = await PostgresModelAsync.select_safe(
        "SELECT * FROM contracts WHERE contract_id = $1 ORDER BY ctr_id LIMIT 200", [cid]) or []

    def ymd(v):
        m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", str(v or "").strip())
        return (int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else (9999, 99, 99)

    def num(v):
        return float(v) if v is not None else None

    rows.sort(key=lambda r: (ymd(r.get("registration_date")), len(str(r.get("ctr_id") or "")), str(r.get("ctr_id") or "")))
    own = str(contract.get("ctr_id") or "")
    return [{
        "ctr_id": r.get("ctr_id"),
        "is_contract_row": str(r.get("ctr_id") or "") == own,
        "registration_date": r.get("registration_date") or None,
        "status": r.get("status"),
        "award_amount": num(r.get("award_amount")),
        "current_amount": num(r.get("current_amount")),
        "pending_amount": num(r.get("pending_amount")),
        "row_end_date": r.get("row_end_date") or None,
    } for r in rows]


@router.get("/contract/{id}")
async def get_contract(id: str, response: Response):
    """Get a single contract by CTR-ID or Contract ID with linked vendor and solicitation."""
    contract = await _contract_row(id)
    if not contract:
        raise HTTPException(status_code=404, detail="Contract not found")
    contract["term_amended"] = await _amended_term(contract)
    
    # Get linked vendor if vendor_name exists
    vendor = None
    if contract.get('vendor_name'):
        vendor_res = await PostgresModelAsync.select_safe(
            "SELECT * FROM vendors WHERE \"Vendor Name\" = $1", [contract['vendor_name']]
        )
        if vendor_res:
            vendor = vendor_res[0]
    
    # Get linked solicitation via EPIN
    solicitation = None
    if contract.get('epin'):
        sol_res = await PostgresModelAsync.select_safe(
            "SELECT * FROM solicitations WHERE \"EPIN\" = $1", [contract['epin']]
        )
        if sol_res:
            solicitation = sol_res[0]

    # Checkbook meta (purpose / expense_category / award_method) + spend rollup + timeline.
    await _attach_contract_meta([contract])
    key = _normalize_contract_id(contract.get('normalized_contract_id') or contract.get('contract_id'))
    spend_map = await _get_contract_spend_map()
    _spend_cache_headers(response, spend_map)
    _add_contract_spend(contract, spend_map.get(key) if key else None, available=bool(spend_map))
    detail = {"timeline": {"labels": [], "values": []}, "vendors": []}
    if key and spend_map.get(key):
        # ⚠ PRECOMPUTED FIRST. The live DuckDB scan is only 53ms on its own, but
        # under concurrency it starves the event loop and inflates UNRELATED
        # Postgres spans 2.3x (measured 2026-08-18 with a control endpoint). The
        # fix is removing it from the request path, not speeding it up.
        pre = await _precomputed_contract_detail(key)
        if pre is not None:
            detail = pre
        else:
            try:
                e = spend_map[key]
                detail = await to_duckdb_thread(
                    _query_contract_detail, key, e.get("first_payment"), e.get("last_payment"),
                    e.get("raw_variants")
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[contract {id}] detail query failed: {exc}")

    # MOCS performance evaluations for THIS contract. The evaluations export
    # carries a contract id on every row, and 27.7% of our contracts have at
    # least one — the agency's own end-of-period assessment of how the work
    # went, which nothing else on this page reports. Joined on the normalized
    # id (the export uses the same 'CT1-068-20248800127' shape we do).
    evaluations = []
    if key:
        try:
            rows = await PostgresModelAsync.select_safe(
                """SELECT agency, purpose, eval_date, start_date, end_date, rating
                   FROM vendor_evaluations WHERE contract_id_norm = $1
                   ORDER BY eval_date DESC NULLS LAST, ctid LIMIT 25""", [key])
            evaluations = [{
                "agency": (r.get("agency") or "").strip(),
                "purpose": (r.get("purpose") or "").strip(),
                "date": (r.get("eval_date") or "")[:10],
                "period_start": (r.get("start_date") or "")[:10],
                "period_end": (r.get("end_date") or "")[:10],
                "rating": (r.get("rating") or "").strip(),
            } for r in (rows or [])]
        except Exception as exc:  # noqa: BLE001 — table absent on a fresh env
            logger.warning(f"[contract {id}] evaluations lookup failed: {exc}")

    return {
        "contract": contract,
        "vendor": vendor,
        "solicitation": solicitation,
        "spend_timeline": detail["timeline"],
        "spend_vendors": detail["vendors"],
        # Every PASSPort row of this contract (its own row and each amendment): see
        # _contract_amendments for what each row's money means. Read by the chat.
        "amendments": await _contract_amendments(contract),
        "evaluations": evaluations,
        "evaluations_as_of": await _passport_as_of() if evaluations else "",
        "related_notices": await _notices_for_epins([contract.get('epin', '')]),
        # Other contracts a reader of this one should see. Two clearly separate
        # kinds — a fact and a circumstantial signal — never merged. See
        # _related_contracts for the two rules that make the second usable.
        "related_contracts": await _related_contracts(
            str(contract.get('ctr_id') or id), contract.get('contract_id') or '',
            contract.get('vendor_name') or '',
            contract.get('agency') or '', contract.get('end_date') or ''),
        # The curated PROGRAMME this contract is part of, if any. Ranks ABOVE
        # related_contracts on the page because it is a reviewed judgement where
        # the block below it is a prompt to look. None when uncurated.
        "program": await _program_for_contract(contract.get('contract_id') or ''),
    }

@router.get("/solicitation/{epin}")
async def get_solicitation(epin: str):
    """Get a single solicitation by EPIN with resulting contracts.

    Why: solicitation_profile.blade.php uses lowercase keys (epin, procurement_name,
    rfx_status etc.) — not the raw DB column names. We transform the response.
    """
    sol_res = await PostgresModelAsync.select_safe(
        "SELECT * FROM solicitations WHERE \"EPIN\" = $1", [epin]
    )
    if not sol_res:
        raise HTTPException(status_code=404, detail="Solicitation not found")
    
    s = sol_res[0]
    solicitation = {
        'epin': s.get('EPIN', ''),
        'procurement_name': s.get('Procurement Name', ''),
        'agency': s.get('Agency', ''),
        'rfx_status': s.get('RFx Status', ''),
        'release_date': s.get('Release Date', ''),
        'due_date': s.get('Due Date', ''),
        'industry': s.get('Industry', ''),
        'procurement_method': s.get('Procurement Method', ''),
        'main_commodity': s.get('Main Commodity', ''),
        'program': s.get('Program', ''),
    }
    
    # Get resulting contracts
    # ⚠ The contracts AWARDED FROM this solicitation (modules/solicitationlink: the
    # contract EPIN is this 10-char EPIN plus an award suffix; `epin = $1` matched
    # none, 2026-10-05), one row per contract (contractgrain), largest first.
    where = "WHERE " + solicitationlink.contracts_where("$1")
    contracts = await PostgresModelAsync.select_safe(
        f"SELECT * FROM ({contractgrain.current_sql(where)}) g "
        f"ORDER BY {contractgrain.VALUE} DESC NULLS LAST, contract_id", [epin]
    ) or []
    for c in contracts:
        c['amount_kind'] = 'ceiling' if contractkind.is_master(c.get('contract_id')) else 'committed'
    
    # Calculate stats. ⚠ One row per contract, registered, ceilings apart: the list
    # above holds every AMENDMENT, and summing its awards counted a contract once
    # per amendment and added master ceilings in (2026-10-05).
    tot = await PostgresModelAsync.select_safe(
        f"SELECT {contractgrain.money_columns(contractkind.sql_is_master('contract_id'))} "
        f"FROM ({contractgrain.current_sql(where)}) g", [epin]) or [{}]
    total_awarded = float(tot[0].get('committed') or 0)
    total_ceiling = float(tot[0].get('ceiling') or 0)
    contract_total = int(tot[0].get('contract_count') or 0)

    # Related City Record notices — the notice PIN prefixes this 10-char EPIN.
    # Live join (no stored crosswalk: CROL refreshes daily). Guarded so a missing
    # crol table or query failure never breaks the solicitation page.
    related_notices = []
    # Guard: a blank/too-short EPIN would match the ~5M empty-PIN notices.
    if epin and len(epin.strip()) >= 6:
        try:
            notice_rows = await PostgresModelAsync.select_safe(
                """
                SELECT "RequestID" AS rid, "ShortTitle" AS title, "AgencyName" AS agency,
                       "TypeOfNoticeDescription" AS type, "StartDate" AS date
                FROM crol
                WHERE left(trim("PIN"), 10) = $1
                ORDER BY start_date_parsed DESC NULLS LAST, ctid
                LIMIT 25
                """,
                [epin.strip()],
            )
            for n in (notice_rows or []):
                related_notices.append({
                    "title": n.get("title") or "Notice",
                    "type": n.get("type") or "",
                    "agency": n.get("agency") or "",
                    "date": (n.get("date") or "")[:10],
                    "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{n['rid']}",
                })
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[oce] related-notices query failed for {epin}: {exc}")

    return {
        "solicitation": solicitation,
        "contracts": contracts or [],
        "related_notices": related_notices,
        "stats": {
            # Contracts, not amendment rows (the list above shows every amendment).
            "contract_count": contract_total,

            "total_awarded": total_awarded,
            "total_ceiling": total_ceiling
        }
    }

# ============================================================================
# Digital Service Reform — renewal-review signals (editorial heuristics)
# ============================================================================
# These constants drive the "Renewal Review Queue": a systematic way to triage
# the digital contracts expiring before 2030 and surface which ones the city
# should scrutinize before renewing. The flags are transparent (each carries a
# human-readable reason) rather than an opaque score, so reviewers see *why* a
# contract surfaced. The keyword/method lists are intentionally easy to tune.

# Procurement methods that involved genuine competition. Everything else
# (renewals, amendments, sole-source, MWBE non-competitive, GSA/OGS piggybacks,
# micropurchases, subscriptions…) extends or awards without a fresh bid and is
# flagged "non-competitive" — the dominant pattern in this dataset.
# ⚠⚠ THE QUEUE'S "NON-COMPETITIVE" FLAG MEANS THESE TWO, AND ONLY THESE (owner,
# 2026-09-24). "Not in COMPETITIVE_PROCUREMENT_METHODS" flagged 605 of 634 renewals,
# because it counted routes that are not an absence of competition: M/WBE small
# purchases (236, a legal non-competitive route under PPB 3-08), GSA/OGS
# intergovernmental buys (140, competed at federal or state level) and renewals
# (108, non-competitive by definition in a queue of expiring contracts). A flag on
# 95% of rows marks nothing. These two are the routes where no competition took
# place at any level: 69 contracts, $632M, measured on prod 2026-09-24.
NONCOMPETITIVE_REVIEW_METHODS = {
    "sole source",
    "negotiated acquisition",
}

# Queue flags that no longer exist. An old `expiring_flag=` link naming one is
# ignored rather than filtering the queue to nothing.
RETIRED_REVIEW_FLAGS = {"no_rebid"}

COMPETITIVE_PROCUREMENT_METHODS = {
    "competitive sealed bid",
    "competitive sealed proposal",
}

# Methods that extend/renew an existing engagement rather than start a fresh one.
RENEWAL_PROCUREMENT_METHODS = {
    "renewal",
    "amendment",
    "negotiated acquisition extension",
}


def _scan_contract_spend(normed_ids: list) -> dict:
    """SUM(check_amount) per contract over recent-FY Checkbook Parquet, keyed by
    the normalized (upper, alnum-only) contract id so it joins to
    contracts.normalized_contract_id. Blocking DuckDB S3 scan — call via
    to_duckdb_thread. Returns {} on any failure (best-effort enrichment)."""
    if not normed_ids:
        return {}
    con = _persistent_spending_connection().cursor()
    files = get_spending_files(None)  # 5 recent fiscal years
    # ids are already alnum-only uppercase (normalized_contract_id), and the lake
    # stores Checkbook's ids un-dashed and uppercase (0 rows differ from their
    # upper(), all 18 years, measured 2026-11-12), so the RAW column matches them.
    # ⚠⚠ Never `upper(contract_id) IN (<literal list>)`: DuckDB checked each row
    # against the 3,835 literals one by one, 38.1s for this scan against 0.8s for
    # the raw column (same 2,867 contracts, same $5,212,137,171.03). It runs in the
    # background after EVERY api restart on the shared spending connection (2
    # threads), so for ~3 minutes every lake read queued behind it (16-60s each).
    # The ids travel as ONE newline-joined string parameter, split inside DuckDB: never
    # interpolated SQL, and never a `?::VARCHAR[]` list, which DuckDB 1.5.6's Python
    # client converts element by element (licences: ~77s for 718k ids, #1237).
    ids = sorted({str(i).upper() for i in normed_ids})
    sql = ("SELECT contract_id AS n, SUM(TRY_CAST(check_amount AS DOUBLE)) AS s "
           f"FROM read_parquet({files}) "
           f"WHERE contract_id IN (SELECT unnest(string_split(?, chr(10)))) "
           f"AND {spendgrain.CITY_PAYMENT} "
           "GROUP BY 1")
    try:
        return {row[0]: float(row[1] or 0) for row in con.execute(sql, ["\n".join(ids)]).fetchall()}
    finally:
        con.close()


async def _populate_digital_spend(*scopes) -> None:
    """Background: run the expensive Checkbook Parquet scan and cache the result,
    then clear the digital-reform page cache so the next load includes spend.
    Never runs on the request path (the scan can take >60s cold).

    ⚠ THE UNION OF EVERY SCOPE THAT READS THE MAP. There is one cache, shared by
    the dashboard and the Renewal Queue, and those now run in different scopes —
    so building it from one of them would leave the other's contracts with
    `spent = None`, which silently disables the `underused` (shelfware) flag on
    exactly the rows it exists for. A missing spend figure looks identical to a
    contract with no spend.
    """
    global _spend_populating
    try:
        ids = set()
        for sc in scopes:
            idrows = await PostgresModelAsync.select_safe(
                f"""SELECT DISTINCT c.normalized_contract_id AS n FROM {sc.table()} c
                    WHERE {sc.where('c')} AND c.normalized_contract_id IS NOT NULL""")
            ids.update(str(r['n']).upper() for r in (idrows or []) if r.get('n'))
        ids = sorted(ids)
        spend = await to_duckdb_thread(_scan_contract_spend, ids)
        _digital_spend_cache['data'] = spend
        _digital_spend_cache['ts'] = time.time()
        _digital_reform_cache.clear()  # force recompute so spend/utilization show
        logger.info(f"[oce] digital spend map ready ({len(spend)} contracts)")
    except Exception as exc:  # noqa: BLE001
        # ALERTS: disables the `underused` flag queue-wide; a missing spend figure looks like a real one.
        logger.error(f"[oce] digital spend scan failed: {exc}")
    finally:
        _spend_populating = False


async def _get_digital_spend_map(*scopes) -> dict:
    """Non-blocking accessor for the digital-contract spend map. Returns the
    cached map when fresh; otherwise kicks off a one-shot background scan and
    returns whatever is on hand ({} the first time) so the page never blocks on
    the S3 Parquet read. Shared across all page-filter combinations — and across
    scopes, hence the *scopes union in _populate_digital_spend."""
    global _spend_populating
    c = _digital_spend_cache
    fresh = c['data'] is not None and (time.time() - c['ts']) < DIGITAL_REFORM_CACHE_TTL
    if fresh:
        return c['data']
    if not _spend_populating:
        _spend_populating = True
        asyncio.create_task(_populate_digital_spend(*scopes))
    return c['data'] or {}

# "Build-your-own candidate" heuristic: services the city could plausibly stand
# up itself with modern open-source + AI tooling, rather than renew a vendor
# contract. Matched (case-insensitively) against contract_title + program +
# industry. Each bucket maps a set of keywords to the reason shown to reviewers.
# This is a SUGGESTION to investigate, explicitly labeled as heuristic in the UI.
BUILD_YOUR_OWN_KEYWORDS = {
    "Website / CMS / portal": ["website", "web design", "web develop", "web site",
                               "portal", "content management", "drupal", "wordpress", "cms"],
    "Chatbot / virtual assistant": ["chatbot", "chat bot", "virtual assistant",
                                     "conversational", " 311"],
    "Forms / workflow / case mgmt": ["online form", "eform", "e-form", "workflow",
                                      "case management", "permitting"],
    "Document processing / OCR / translation": ["document management", "scanning",
                                                 "digitization", "ocr", "translation",
                                                 "transcription"],
    "Data / dashboard / analytics": ["dashboard", "analytics", "data visualization",
                                      "business intelligence", "reporting tool"],
    "Scheduling / notifications": ["scheduling", "appointment", "notification system"],
    "Survey / feedback": ["survey", "questionnaire"],
}


def _build_your_own_reason(text: str) -> Optional[str]:
    """Return the matching build-your-own bucket label for a contract's text, or None."""
    t = (text or "").lower()
    for label, kws in BUILD_YOUR_OWN_KEYWORDS.items():
        if any(kw in t for kw in kws):
            return label
    return None


# ⚠⚠ THE QUESTION "COULD THE CITY BUILD THIS?" ONLY MAKES SENSE FOR ONE KIND OF
# PURCHASE. Asked of hosting, cloud, support tiers or content subscriptions it
# answers "no" and ends the conversation — which is precisely how Amazon Web
# Services sat at $6.80M rated `low` and appeared in no replaceability view on the
# Licenses page, against a `high` set totalling $10.13M. The Licenses page fixed
# that by hiding the rating outside `software-licence` and giving every other class
# its own lever. The queue was still asking every row the same question.
#
# So: where a contract HAS a resolved purchase class and that class is not
# `software-licence`, the build-your-own flag is withdrawn and the class's own
# lever is flagged instead. The labels are the question a reviewer should actually
# ask, keyed by licenseclass.LEVER_FOR.
CLASS_LEVER_LABELS = {
    "benchmark-then-self-host": "Benchmark the price",
    "price-and-rightsizing": "Benchmark the price",
    "is-the-paid-tier-needed": "Is the paid tier needed?",
    "is-the-content-needed": "Is the content needed?",
    "scope-and-rate-review": "Scope and rate review",
}

# The one class where the substitution question is the right question. A row with
# NO resolved class (every non-licence contract in the queue — staffing, hardware,
# telecom) keeps the existing behaviour: "could we build this instead of buying a
# website" is a fair question about a service, and gating those out would delete
# the flag exactly where the heuristic is most apt.
SUBSTITUTION_CLASS = "software-licence"


_ASCII_MAP = {
    "—": "-", "–": "-", "‒": "-", "−": "-",   # dashes
    "“": '"', "”": '"', "‘": "'", "’": "'",   # smart quotes
    "…": "...", "×": "x", "≤": "<=", "≥": ">=",
    "→": "->", "←": "<-", "·": "-", "•": "-",
    " ": " ", " ": " ", " ": " ",                   # nbsp/thin spaces
}


def _ascii(s):
    """Normalize smart punctuation (em-dash, curly quotes, x, ...) to plain ASCII.
    Applied to AI-/data-derived text rendered into HTML so it never depends on the
    page charset being interpreted correctly downstream (copy-paste, print, etc.)."""
    if not s:
        return s
    for k, v in _ASCII_MAP.items():
        s = s.replace(k, v)
    return s


def _review_flags(row: dict, days_to_expiry: Optional[int],
                  vendor_stats: Optional[dict] = None, va_stats: Optional[dict] = None,
                  spent: Optional[float] = None, days_since_start: Optional[int] = None,
                  enrich: Optional[dict] = None, purchase_class: Optional[dict] = None) -> List[dict]:
    """Compute transparent renewal-review flags for one expiring contract.

    Each flag is {key, label, reason, severity}. severity drives badge colour
    in the UI (high=warn/red, med=amber, info=neutral).
    - vendor_stats: this vendor's footprint across ALL digital contracts
      {cnt, agencies, total} — lock-in signal.
    - va_stats: this vendor+agency relationship {cnt, since, total} — renewal chain.
    - spent: total Checkbook spend on this contract (recent FYs) — utilization.
    - purchase_class: modules/licenseclass.resolve() output, or None/{} for a
      contract with no licence family (every non-licence row). Gates flag 1.
    """
    flags: List[dict] = []
    award = float(row.get("award_amount") or 0)
    current = float(row.get("current_amount") or 0)
    method = (row.get("procurement_method") or "").strip()

    # 1. Build-your-own candidate (top-priority editorial signal). Prefer the AI
    #    enrichment's build_vs_buy rating (with its rationale); fall back to the
    #    keyword heuristic for any contract not yet classified.
    #    ⚠ CLASS-GATED — see CLASS_LEVER_LABELS. The reason is computed first and
    #    the class decides which flag carries it, so a withdrawn build-your-own is
    #    replaced by the right question rather than by silence.
    boyo_reason = None
    if enrich and enrich.get("build_vs_buy"):
        if enrich["build_vs_buy"] == "high":
            boyo_reason = ((enrich.get("rationale") or "Likely replaceable with open-source/AI tooling.")
                           + " (AI assessment — verify.)")
    else:
        boyo = _build_your_own_reason(
            f"{row.get('contract_title','')} {row.get('program','')} {row.get('industry','')}")
        if boyo:
            boyo_reason = (f"Looks like {boyo} — potentially replaceable with "
                           "open-source/AI tooling. Heuristic; verify.")

    if boyo_reason:
        pc = purchase_class or {}
        cls = (pc.get("class") or "").strip()
        lever = (pc.get("lever") or "").strip()
        if cls and cls != SUBSTITUTION_CLASS:
            flags.append({
                "key": "class_lever",
                "label": CLASS_LEVER_LABELS.get(lever, "Wrong question asked"),
                "reason": (f"Rated replaceable, but this is a {cls.replace('-', ' ')} "
                           f"purchase — “could the City build this?” is the wrong "
                           f"question for it. The lever is: {lever or 'unclassified'}. "
                           + boyo_reason),
                "severity": "med"})
        else:
            flags.append({"key": "build_your_own", "label": "Build-your-own candidate",
                          "reason": boyo_reason, "severity": "high"})

    # 2. Awarded with no competition at any level: sole source or negotiated
    #    acquisition. See NONCOMPETITIVE_REVIEW_METHODS for why the other
    #    non-competitive routes do not carry this flag.
    if method and method.lower() in NONCOMPETITIVE_REVIEW_METHODS:
        flags.append({"key": "non_competitive", "label": "Sole source or negotiated",
                      "reason": f"Awarded via “{method}” — no competition took place.",
                      "severity": "med"})

    # ⚠⚠ "No open solicitation" is RETIRED as a flag (owner, 2026-09-24). It looked
    # for a Solicitation / Intent-to-Award notice under the EXPIRING contract's own
    # PIN, but a replacement procurement is issued under a NEW PIN, so it could
    # almost never clear: measured on prod, the queue's own PINs carry 483 Award
    # notices, one Intent to Award and nothing else, and it flagged 633 of 634.
    # Each dossier now states whether a SUCCESSOR is on record instead.

    # 4. Scope grew materially over the original award.
    if award > 0 and current > award * 1.25:
        flags.append({"key": "scope_growth", "label": f"Scope grew {current/award:.1f}×",
                      "reason": f"Current value ${current:,.0f} vs original award ${award:,.0f}.",
                      "severity": "info"})

    # 5. High value expiring in the near term (≤12 months).
    if award >= 1_000_000 and days_to_expiry is not None and 0 <= days_to_expiry <= 365:
        flags.append({"key": "high_value_near_term", "label": "High value, near-term",
                      "reason": f"${award:,.0f} contract expiring in {days_to_expiry} days.",
                      "severity": "high"})

    # 6. Vendor lock-in: this vendor's footprint across all digital contracts is
    #    large enough that renewing extends a concentrated dependency.
    vs = vendor_stats or {}
    vcnt = int(vs.get("cnt") or 0)
    vagencies = int(vs.get("agencies") or 0)
    # ⚠ The threshold tests COMMITTED money, not ceilings. A vendor whose book is
    # mostly master-agreement headroom has not been paid that money and should
    # not trip a concentration test on it. No blended `total` is fetched at all
    # (audit 2026-10-20): a fallback to it was a way back to the blended figure.
    vcommitted = float(vs.get("committed_total") or 0)
    vceiling = float(vs.get("ceiling_total") or 0)
    if vagencies >= 6 or vcommitted >= 150_000_000 or vcnt >= 25:
        bits = []
        if vcnt >= 25: bits.append(f"{vcnt} digital contracts")
        if vagencies >= 6: bits.append(f"{vagencies} agencies")
        if vcommitted >= 150_000_000:
            bits.append(f"${vcommitted/1_000_000:.0f}M in committed contracts")
        # Stated, never added: a ceiling is headroom to buy against, so folding it
        # into the same figure is the defect this whole change exists to end.
        if vceiling >= 10_000_000:
            bits.append(f"a further ${vceiling/1_000_000:.0f}M of master-agreement "
                        f"registered amounts")
        flags.append({"key": "vendor_lock_in", "label": "Vendor lock-in",
                      "reason": "Concentrated dependency — this vendor holds " + ", ".join(bits) + " citywide.",
                      "severity": "info"})

    # 7. Underused / shelfware: a sizable contract, in force long enough to have
    #    been drawn down, with almost no Checkbook spend against it → candidate to
    #    cancel. Guarded to the spend window (started ≥2022) so we don't false-flag
    #    contracts whose spend predates the scanned fiscal years.
    syear = str(row.get("start_year") or "")
    if (spent is not None and award >= 1_000_000 and days_since_start is not None
            and days_since_start >= 540 and syear >= "2022" and spent < award * 0.10):
        flags.append({"key": "underused", "label": "Underused",
                      "reason": f"Only ${spent:,.0f} of ${award:,.0f} awarded has been spent "
                                f"({(spent/award*100):.0f}%) despite being active ~{days_since_start//30} months — possible shelfware.",
                      "severity": "high"})

    # 8. Renewal chain: this award extends an existing engagement, or the same
    #    vendor+agency pairing recurs across many contracts → the city has been
    #    with this vendor for this function a long time, often without recompeting.
    va = va_stats or {}
    va_cnt = int(va.get("cnt") or 0)
    since = va.get("since")
    # Committed money only, and the count it covers: a master agreement's registered
    # amount is not money committed (audit 2026-10-20, H7's class).
    va_total = float(va.get("total") or 0)
    va_committed_cnt = int(va.get("committed_cnt") if va.get("committed_cnt") is not None else va_cnt)
    agency = row.get("agency") or "this agency"
    if method.lower() in RENEWAL_PROCUREMENT_METHODS or va_cnt >= 4:
        parts = []
        if method.lower() in RENEWAL_PROCUREMENT_METHODS:
            parts.append(f"this award is a “{method}”")
        if va_cnt >= 2:
            tail = f" with {agency}" + (f" since {since}" if since else "")
            if va_total >= 1_000_000:
                tail += (f" (${va_total/1_000_000:.0f}M committed)" if va_committed_cnt == va_cnt
                         else f" (${va_total/1_000_000:.0f}M committed on {va_committed_cnt} of them)")
            parts.append(f"{va_cnt} contracts{tail}")
        flags.append({"key": "renewal_chain", "label": "Renewal chain",
                      "reason": "Long-running engagement — " + "; ".join(parts) + ".",
                      "severity": "med"})

    # ASCII-normalize all surfaced text (handles em-dashes etc. baked into the
    # literal reasons above and any smart punctuation in AI rationales).
    for f in flags:
        f["label"] = _ascii(f["label"])
        f["reason"] = _ascii(f["reason"])
    return flags


@router.get("/digital-reform/search")
async def digital_reform_search(q: str = "", limit: int = 6):
    """Scoped search across the Digital Services section (reorg Phase 6).

    ⚠ DELIBERATELY NOT `/get/search`. That endpoint federates the whole site and
    is not scope-aware, so searching "microsoft" there returns notices, people and
    schools — none of which this section is about. Its entity space here is small
    (≈815 product families, ≈970 tech vendors, ~80 agencies), so a dedicated query
    is both cheaper and correct.

    ⚠⚠ EVERY GROUP IS RETURNED EXPLICITLY, INCLUDING EMPTY ONES. `/get/search`
    appends a group only `if res`, which is exactly how the people group returned
    nothing for eight weeks without anybody noticing (#256): "nobody is called
    that" and "this query is broken" were byte-identical to every consumer. Here a
    group with no matches is present with `count: 0`, so the two states are
    distinguishable in the payload.

    ⚠ A vendor NAME is not an identifier — 48 names resolve to more than one
    supplier id — so links come from modules/vendorids.unique_map. An ambiguous
    name is returned WITHOUT a link rather than pointed at an arbitrary company.
    """
    term = (q or "").strip()
    groups = {k: {"key": k, "label": lbl, "rows": [], "count": 0} for k, lbl in (
        ("products", "Products"), ("vendors", "Vendors"),
        ("agencies", "Agencies"), ("contracts", "Contracts"))}
    out = {"query": term, "groups": list(groups.values()), "total": 0}
    if len(term) < 2:
        return out

    lim = max(1, min(int(limit or 6), 25))
    like = f"%{term}%"
    sc = await digitalscope.load(PostgresModelAsync, logger)
    if sc.empty:
        return out

    try:
        fams = await PostgresModelAsync.select_safe(
            """SELECT DISTINCT family, slug FROM license_family
               WHERE family ILIKE $1 AND coalesce(slug,'') <> ''
               ORDER BY family, slug LIMIT $2""", [like, lim]) or []
        groups["products"]["rows"] = [
            {"label": r["family"],
             "url": f"/sites/digital-services/products/{r['slug']}"} for r in fams]
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] section search: products arm failed: {exc_str(exc)}")

    try:
        vrows = await PostgresModelAsync.select_safe(
            f"""SELECT c.vendor_name, count(*) AS n
                FROM {sc.table()} c
                WHERE {sc.where('c')} AND c.vendor_name ILIKE $1
                GROUP BY c.vendor_name ORDER BY count(*) DESC, c.vendor_name LIMIT $2""",
            [like, lim]) or []
        # ⚠ Keyed on lower(trim(name)), and only names resolving to EXACTLY ONE
        # supplier id are present — 48 names resolve to more than one. A missing
        # key means "ambiguous", so the row renders WITHOUT a link rather than
        # sending a reader to an arbitrary one of two companies (#244).
        vmap = await vendorids.unique_map(PostgresModelAsync, logger)
        groups["vendors"]["rows"] = [
            {"label": r["vendor_name"],
             "meta": f"{r['n']} technology contracts",
             "url": (f"/procurement/vendor/{vmap[(r['vendor_name'] or '').strip().lower()]}"
                     if vmap.get((r["vendor_name"] or "").strip().lower()) else "")}
            for r in vrows]
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] section search: vendors arm failed: {exc_str(exc)}")

    try:
        arows = await PostgresModelAsync.select_safe(
            f"""SELECT c.agency, count(*) AS n
                FROM {sc.table()} c
                WHERE {sc.where('c')} AND c.agency ILIKE $1
                GROUP BY c.agency ORDER BY count(*) DESC, c.agency LIMIT $2""",
            [like, lim]) or []
        groups["agencies"]["rows"] = [
            {"label": r["agency"], "meta": f"{r['n']} technology contracts",
             "url": "/sites/digital-services/contracts?expiring_agency="
                    + quote_plus(r["agency"])} for r in arows]
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] section search: agencies arm failed: {exc_str(exc)}")

    try:
        crows = await PostgresModelAsync.select_safe(
            f"""SELECT c.ctr_id, c.contract_id, c.contract_title, c.vendor_name
                FROM {sc.table()} c
                WHERE {sc.where('c')}
                  AND (c.contract_title ILIKE $1 OR c.contract_id ILIKE $1)
                ORDER BY coalesce(c.current_amount, c.award_amount) DESC NULLS LAST, c.contract_id
                LIMIT $2""", [like, lim]) or []
        groups["contracts"]["rows"] = [
            {"label": (r["contract_title"] or r["contract_id"] or "Contract"),
             "meta": f"{r['contract_id'] or ''} · {r['vendor_name'] or ''}".strip(" ·"),
             "url": f"/procurement/contract/{r['ctr_id']}" if r.get("ctr_id") else ""}
            for r in crows]
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] section search: contracts arm failed: {exc_str(exc)}")

    for g in groups.values():
        g["count"] = len(g["rows"])
    out["groups"] = list(groups.values())
    out["total"] = sum(g["count"] for g in groups.values())
    return out


def _master_end(value):
    """A stored `MM/DD/YYYY` string as a `date`, or None.

    ⚠ None on anything unparseable rather than a guess: an agreement whose term
    we cannot read must fall OUT of "active" and out of the year span, never
    into them on a default. A wrong date here silently moves ceiling between
    years, which no count would reveal.
    """
    try:
        return datetime.strptime((value or "").strip(), "%m/%d/%Y").date()
    except (ValueError, TypeError):
        return None


@router.get("/digital-reform/masters")
async def get_digital_reform_masters(org: int = 0):
    """Registered Master Agreements (MA/MMA) in the technology universe — the
    Master Agreements page's index (reorg Phase 1).

    ⚠⚠ EVERY MONEY FIGURE HERE IS A CEILING, NEVER SPEND. A master is an
    instrument agencies buy against; drawdowns are filed under purchase orders
    with their own contract ids, so masters show $0 paid under their own ids
    (measured: 0 of 57 queue masters carry a payment). Keys are named `ceiling`
    so a consumer cannot sum them into a value total by accident — #261's rule.

    ⚠ Grain is the CONTRACT, never the amendment row: `contracts` holds one row
    per amendment and every amendment has its own ctr_id, so the dedup keys on
    coalesce(contract_id, ctid) and the surviving row is the largest restated
    total (#262/#278). The kind test is contractkind.sql_is_master — a leading-
    alpha run, never a prefix match (startswith("MA") is false for MMA).
    """
    # ⚠ An agency slice (`org`) is the masters that agency REGISTERED, not the
    # ones it buys through: drawdowns sit on other agencies' purchase orders
    # under their own ids, and nothing links a PO back to its master.
    agencies = await _ds_agency_spellings_for(org) if org else ()
    if org and not agencies:
        return {"available": False, "agency": {"org_id": org, "in_scope": False}}
    cache_key = f"dr_masters:{digitalscope.mode()}:org{org}"
    cached = _dr_cache_get(cache_key)
    if cached is not None:
        return cached

    sc = await digitalscope.load(PostgresModelAsync, logger, agencies=agencies)
    if sc.empty:
        return {"available": False}

    is_master = contractkind.sql_is_master("c.contract_id")
    # ⚠⚠ REGISTERED ONLY (audit M3, 2026-10-20). The page calls these "registered master
    # agreements"; 10 of the 203 PASSPort rows were still In Progress / Pending, had no end
    # date, and were counted as ENDED with their $29.7M inside the registered total. The
    # filter is on the ROW before the dedup, so an agreement with a registered base and a
    # pending amendment keeps its registered figure. Those still in approval are counted
    # apart (`in_approval`), never added.
    # ⚠⚠ SPENT IS CHECKBOOK'S FIGURE FROM checkbook_master_spent (audit M1), which
    # refresh_master_orders.py re-checks for every master on this list. It used to come from
    # checkbook_contract_meta, which holds few masters: 172 of 203 read "not tracked here"
    # while Checkbook had a figure for 194. A plain LEFT JOIN: master_id is its primary key,
    # so it cannot duplicate the agreement.
    registered = masterfigures.sql_registered("c")
    rows = await PostgresModelAsync.select_safe(f"""
        SELECT m.*, CASE WHEN s.found THEN s.cb_spent_to_date END AS cb_spent_to_date
        FROM (
            SELECT DISTINCT ON (coalesce(c.contract_id, 'row:' || c.ctid::text))
                   c.contract_id, c.ctr_id, c.contract_title, c.vendor_name,
                   c.agency, c.current_amount, c.award_amount,
                   c.start_date, c.end_date
            FROM contracts c
            WHERE {sc.where('c')} AND {is_master} AND {registered}
            ORDER BY coalesce(c.contract_id, 'row:' || c.ctid::text),
                     c.current_amount DESC NULLS LAST
        ) m
        LEFT JOIN checkbook_master_spent s
               ON s.master_id = regexp_replace(upper(m.contract_id), '[^A-Z0-9]', '', 'g')
        ORDER BY m.current_amount DESC NULLS LAST
    """)
    if rows is None:
        return {"available": False}
    rows = [dict(r, source="passport") for r in rows]
    # The agreements PASSPort has not registered yet: counted, never listed or added.
    pend = await PostgresModelAsync.select_safe(f"""
        SELECT count(*) AS n, coalesce(sum(v), 0)::float8 AS amount FROM (
            SELECT c.contract_id, max(coalesce(c.current_amount, c.award_amount))::float8 AS v
            FROM contracts c
            WHERE {sc.where('c')} AND {is_master} AND c.contract_id IS NOT NULL
            GROUP BY c.contract_id
            HAVING NOT bool_or(coalesce({registered}, false))
        ) p
    """) or [{"n": 0, "amount": 0.0}]

    # ⚠⚠ TECHNOLOGY MASTERS PASSPort DOES NOT HOLD (owner, 2026-10-01). DOE procures
    # outside PASSPort and older DCAS agreements predate it; discover_checkbook_masters.py
    # lists every master Checkbook registers and classify_checkbook_masters.py gives each
    # the Digital Services classifier's technology verdict. All of them here (licences
    # AND hardware/services; Products shows only the licences), shaped like a PASSPort
    # row: MM/DD/YYYY text dates, Checkbook's purpose as the title. An agency slice keeps
    # the ones whose agency resolves to that org (Checkbook spells agencies differently).
    # ⚠⚠ AMOUNT AND SPENT FROM checkbook_master_spent (audit M4), never checkbook_masters'
    # own columns: those were written once on 2026-09-30 (version 1 of each record) and
    # never refreshed — 31 of the requirements table's rows disagreed with this list, and
    # the registered total read $6.22B against Checkbook's $8.78B. The snapshot's amount is
    # kept ONLY for a master Checkbook no longer finds (3 on 10-18), so it is not dropped.
    try:
        cbm = await PostgresModelAsync.select_safe("""
            SELECT m.contract_id, '' AS ctr_id, m.purpose AS contract_title, m.vendor AS vendor_name,
                   m.agency,
                   CASE WHEN s.found THEN s.cb_current_amount ELSE m.current_amount END AS current_amount,
                   NULL::numeric AS award_amount,
                   to_char(to_date(nullif(m.start_date, ''), 'YYYY-MM-DD'), 'MM/DD/YYYY') AS start_date,
                   to_char(to_date(nullif(m.end_date, ''), 'YYYY-MM-DD'), 'MM/DD/YYYY') AS end_date,
                   CASE WHEN s.found THEN s.cb_spent_to_date END AS cb_spent_to_date
            FROM checkbook_masters m
            JOIN checkbook_master_enrichment ce ON ce.contract_id = m.contract_id
            LEFT JOIN checkbook_master_spent s
                   ON s.master_id = regexp_replace(upper(m.contract_id), '[^A-Z0-9]', '', 'g')
            WHERE NOT m.in_passport AND ce.tech_relevant
        """) or []
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[oce] Checkbook-only masters unavailable: {exc_str(exc)}")
        cbm = []
    if cbm and org:
        cmap = await _resolve_org_ids([r.get("agency") for r in cbm])
        cbm = [r for r in cbm if cmap.get((r.get("agency") or "").strip()) == org]
    rows += [dict(r, source="checkbook") for r in cbm]
    rows.sort(key=lambda r: -float(r.get("current_amount") or 0))

    # ⚠⚠ NAME -> ID THROUGH `vendorids.unique_map`, NEVER A JOIN. `contracts`
    # identifies a vendor only by free-text name, and 48 names hold more than one
    # row in `vendors` — a LEFT JOIN on the name duplicates the contract, which
    # is exactly how the Renewal Queue once reported 243 expiring licences
    # against the Products page's 242. A map cannot duplicate a row, and an
    # ambiguous name stays UNLINKED rather than pointing a reader at an
    # arbitrary one of two companies.
    vmap = await vendorids.unique_map(PostgresModelAsync, logger)
    # ⚠ Same two-tier resolver the agency listing and an agency's own profile
    # use, so a master's agency links to the org those pages call it.
    omap = await _resolve_org_ids([r.get("agency") for r in rows])

    out_rows = []
    total_ceiling = 0.0
    agencies = set()
    vendors = set()
    tracked = 0          # masters Checkbook reports a spent-to-date for
    with_spending = 0    # of those, ones with any spending through them
    spent_total = 0.0
    for r in rows:
        ceiling = float(r.get("current_amount") or r.get("award_amount") or 0)
        total_ceiling += ceiling
        # ⚠ IDENTITIES, NOT SPELLINGS (audit M5): "Agencies 20" counted 16 orgs spelled 20
        # ways (PASSPort and Checkbook spell agencies differently). An agency counts by its
        # resolved org; a vendor by `vendorids.group_key` (its supplier id, else its name:
        # one owner, never a fuzzy fold — test_identity_grouping.py).
        oid = omap.get((r.get("agency") or "").strip())
        if r.get("agency"):
            agencies.add(("org", oid) if oid else ("name", r["agency"].strip()))
        vid = vmap.get(vendorids.key(r.get("vendor_name")))
        if r.get("vendor_name"):
            vendors.add(vendorids.group_key(r["vendor_name"], vendor_id=vid))
        # ⚠⚠ ABSENCE OF A FIGURE IS NOT EVIDENCE OF NO DRAWDOWN, and this is the
        # whole point of the page. Measured 2026-08-21: of 186 masters, only 22
        # carry a Checkbook record at all and only 8 show any spend ($116.9M
        # against $3,337.4M of ceiling) — because agencies buy against a master
        # on purchase orders carrying their OWN contract ids, so the money is
        # filed elsewhere rather than missing. `spent` is therefore None when
        # untracked, NEVER 0: a rendered "$0" would be a claim the data does not
        # support, the same rule the contract page's cold spend map already
        # follows.
        # ⚠⚠ CHECKBOOK'S SPENT-TO-DATE FOR THE AGREEMENT, which is the sum of the orders
        # placed under it: NOT a payment under the master's own id (0 masters carry one in
        # the payment lake). So it is the same money as `paid_orders`, from Checkbook rather
        # than traced by us, and the two are never added (audit M2).
        spent = r.get("cb_spent_to_date")
        spent = float(spent) if spent is not None else None
        if spent is not None:
            tracked += 1
            if spent > 0:
                with_spending += 1
                spent_total += spent
        out_rows.append({
            # None where the name is ambiguous or unknown — the consumer renders
            # plain text there rather than a link that could name the wrong firm.
            # ⚠ `vendorids.key()`, never a re-typed fold. The module's own comment
            # says the keying lives there "so it cannot differ between callers" —
            # a folding that differs by one strip silently resolves nothing.
            "vendor_id": vid,
            "org_id": oid,
            "spent": spent,
            "contract_id": r.get("contract_id") or "",
            "ctr_id": str(r.get("ctr_id") or ""),
            "title": r.get("contract_title") or "",
            "vendor_name": r.get("vendor_name") or "",
            "agency": r.get("agency") or "",
            "ceiling": ceiling,
            "kind": contractkind.kind(r.get("contract_id")),
            "start_date": r.get("start_date") or "",
            "end_date": r.get("end_date") or "",
            # "checkbook" = registered in Checkbook, not in PASSPort (no contract page here).
            "source": r.get("source") or "passport",
        })

    # ---- served aggregates -------------------------------------------------
    # ⚠⚠ SERVED, NOT COMPUTED BY THE PAGE. "The Overview computes nothing" is
    # this section's own rule — two independent computations of one number is
    # what produced the 243-vs-242 and 1,195-vs-690 defects — and the Agreements
    # page reads the same keys, so the two cannot disagree.
    # ⚠ ACTIVE is a FULL-DATE comparison, never a year test. A year test counts
    # an agreement that ended in March as still running; that exact mistake
    # published 1,195 renewals against the queue's 690.
    today = datetime.now(timezone.utc).date()
    ended = 0
    for r in out_rows:
        e = _master_end(r.get("end_date"))
        r["active"] = bool(e and e >= today)
        ended += 1 if (e and e < today) else 0
    active_rows = [r for r in out_rows if r["active"]]
    active_ceiling = sum(r["ceiling"] for r in active_rows)

    # Vendors, ranked by the ceiling they hold that is still RUNNING.
    # Keyed like the vendor count (vendorids.group_key), so a supplier id spelled two ways is one row.
    by_vendor = {}
    for r in active_rows:
        nm = r.get("vendor_name") or ""
        vk = vendorids.group_key(nm, vendor_id=r.get("vendor_id"))
        v = by_vendor.setdefault(vk, {"vendor_name": nm, "vendor_id": r.get("vendor_id"),
                                      "agreements": 0, "ceiling": 0.0})
        v["agreements"] += 1
        v["ceiling"] += r["ceiling"]
        # ⚠ An id resolves per NAME, so every row of one vendor agrees; keeping
        # the first non-null means an ambiguous name still goes unlinked.
        v["vendor_id"] = v["vendor_id"] or r.get("vendor_id")
    by_vendor_active = sorted(by_vendor.values(), key=lambda v: -v["ceiling"])

    # Soonest to end, ACTIVE only — the ones a renewal decision is due on.
    soonest = sorted(active_rows, key=lambda r: _master_end(r["end_date"]) or date.max)

    # ⚠⚠ CEILING BY YEAR IS "ACTIVE IN THAT YEAR", so an agreement counts in
    # EVERY year of its term and the series does NOT sum to total_ceiling. Said
    # in the key name and stated on the page; a reader who adds these bars gets
    # a number that means nothing.
    # ⚠⚠ AND THERE IS NO SPEND SERIES TO PUT BESIDE IT. Measured 2026-09-18
    # against the spending lake itself: **0 of 182** masters carry a payment row
    # under their own contract id (positive control: 8 of 8 ordinary contracts
    # found by the identical query, so the probe works). `spent_to_date` is
    # Checkbook's own cumulative figure with ONE row per contract — no year
    # dimension, and none derivable. Drawdowns are filed under the purchase
    # orders agencies raise, which carry their own ids.
    span = {}
    for r in out_rows:
        st, en = _master_end(r.get("start_date")), _master_end(r.get("end_date"))
        if not st or not en or en < st:
            continue
        for y in range(st.year, en.year + 1):
            b = span.setdefault(y, {"year": y, "agreements": 0, "ceiling": 0.0})
            b["agreements"] += 1
            b["ceiling"] += r["ceiling"]
    ceiling_by_year = [span[y] for y in sorted(span)]

    # Paid through each master's ORDERS (2026-10-17): refresh_master_orders.py's per-master
    # totals (master_paid_total). None, never 0, where the job has not traced it: the page
    # then says "not tracked here".
    paid_orders = {}
    ids = [masterfigures.norm_id(r.get("contract_id")) for r in out_rows]
    try:
        for t in await PostgresModelAsync.select_safe(
                "SELECT master_id, paid::float8 AS through_orders FROM master_paid_total "
                "WHERE master_id = ANY($1::text[])", [ids]) or []:
            paid_orders[t["master_id"]] = t["through_orders"]
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] master order totals unavailable: {exc_str(exc)}")
    for r in out_rows:
        r["paid_orders"] = paid_orders.get(masterfigures.norm_id(r.get("contract_id")))

    data = {
        "available": True,
        "rows": out_rows,
        "count": len(out_rows),
        # ⚠ TWO UNIVERSES, LABELLED (audit H2/M12): the PASSPort masters are the ones the
        # Overview's contract figures count; the Checkbook-only ones are registered outside
        # PASSPort. A page stating a master count names which.
        "passport_count": sum(1 for r in out_rows if r.get("source") != "checkbook"),
        "checkbook_only": sum(1 for r in out_rows if r.get("source") == "checkbook"),
        "in_approval": {"count": int(pend[0]["n"] or 0), "amount": float(pend[0]["amount"] or 0)},
        "total_ceiling": total_ceiling,
        "agencies": len(agencies),
        "vendors": len(vendors),
        # Checkbook's own spent-to-date per agreement (the sum of its orders), and the
        # payments we traced through the orders: the same money measured twice, never added.
        "checkbook": {"tracked": tracked, "with_spending": with_spending, "spent_total": spent_total,
                      "untracked": len(out_rows) - tracked},
        "orders": {"traced": sum(1 for r in out_rows if r.get("paid_orders") is not None),
                   "paid_total": sum(float(r.get("paid_orders") or 0) for r in out_rows)},
        # How old each batch figure is; the page prints it (test_master_sources.py).
        "as_of": await masterfigures.as_of(PostgresModelAsync, ids),
        "active": {"count": len(active_rows), "ceiling": active_ceiling},
        # ⚠ ENDED is a parsed end date before today, never `count - active`: an agreement
        # whose end date cannot be read is neither (`end_unknown`).
        "ended": ended,
        "end_unknown": len(out_rows) - len(active_rows) - ended,
        "by_vendor_active": by_vendor_active,
        "soonest": soonest,
        "ceiling_by_year": ceiling_by_year,
    }
    _dr_cache_set(cache_key, data)
    return data


@router.get("/digital-reform/stats")
async def get_digital_reform_stats():
    """Get summary stats for Digital Service Reform dashboard.

    ⚠ Legacy standalone endpoint — the live page reads /digital-reform/all.
    Kept on the shared scope so it can never disagree with the page; that adds
    the confirmed-non-tech exclusion it historically lacked."""
    sc = await digitalscope.load(PostgresModelAsync, logger)
    if sc.empty:
        return {"count": 0, "total": 0, "vendor_count": 0}

    stats_query = f"""
        SELECT COUNT(*) FILTER (WHERE NOT {contractkind.sql_is_master('c.contract_id')}) as count,
               COALESCE(SUM({sc.committed('c')}), 0) as total
        FROM {sc.table()} c
        WHERE {sc.where('c')}{sc.exclude_nontech('c')}
    """
    stats_rows = await PostgresModelAsync.select_safe(stats_query)

    return {
        "count": stats_rows[0]['count'] if stats_rows else 0,
        "total": float(stats_rows[0]['total']) if stats_rows and stats_rows[0]['total'] else 0,
        "vendor_count": sc.vendor_count
    }

_CALL_CENTER_SEED = None

_CALL_CENTER_KINDS = {
    "contact-center": "The contact center itself",
    "clinical-or-counseling": "Care or counseling by phone",
    "benefits-information": "Getting help or benefits by phone",
    "interpretation": "Language services by phone",
}


def _call_center_seed():
    """contract_id -> {kind, note}, from api/seed/phone_service_contracts.csv.

    ⚠⚠ A LOOKUP, NOT A PATTERN, AND THE SEED SAYS WHY AT LENGTH: three separate
    title regexes over-matched on 2026-09-15 and the first total they produced
    was $369.3M against a measured $247.8M. `311` matched a geotechnical
    contract number, `988` matched a shelter's street address, and `crisis`
    matched crisis SHELTERS. A pattern that is wrong by a third still reads
    exactly like a measurement.

    ⚠ Degrades to {} rather than raising — a missing seed must leave the lens
    unavailable and say so, never half-populated.
    """
    global _CALL_CENTER_SEED
    if _CALL_CENTER_SEED is not None:
        return _CALL_CENTER_SEED
    out = {}
    try:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "seed", "phone_service_contracts.csv")
        with open(path, newline="", encoding="utf-8") as fh:
            lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
        for r in csv.DictReader(lines):
            cid = (r.get("contract_id") or "").strip()
            kind = (r.get("kind") or "").strip()
            if cid and kind in _CALL_CENTER_KINDS:
                out[cid] = {"kind": kind, "note": (r.get("note") or "").strip(),
                            "program": (r.get("program") or "").strip()}
    except Exception as e:
        logger.warning("[oce] call-center seed unreadable: %s", exc_str(e))
        return {}
    _CALL_CENTER_SEED = out
    return out


@router.get("/digital-reform/call-centers")
async def digital_reform_call_centers(org: int = 0):
    """What the City buys when it buys a phone line — and where our own boundary falls.

    ⚠⚠ THE POINT OF THIS LENS IS THE BOUNDARY, NOT THE TOTAL. The section counts
    a contract as technology when the classifier says so, and for services
    delivered BY PHONE that judgement splits a single, coherent category of
    spending down the middle: NYC 311's staffed channel is inside, NYC Well's
    clinical crisis line is outside, and the UFT BRAVE student helpline has three
    contracts of which ONE is inside and two are not. Publishing only the inside
    half would say the City spends ~$91M on phone-delivered services when it
    spends ~$248M.

    ⚠⚠ AND THE OUTSIDE HALF MUST NEVER BE ADDED TO THE SECTION'S OWN FIGURES.
    Unlike the data lens's two columns — which overlap, and therefore must not be
    summed with each other — these two halves are DISJOINT, so the lens total is
    a real figure. The hazard is different and worse: `outside` is money the
    section has deliberately excluded from "how NYC buys technology", so adding
    it to the committed headline would silently readmit what was excluded on
    purpose. This payload serves no key that does that, and `inside` reconciles
    against the universe rather than being recomputed.

    ⚠ Inside/outside is read LIVE from digital_contract_enrichment, never stored
    in the seed, so the lens reports the classification rather than asserting it
    — and cannot drift from the thing it describes.
    """
    seed = _call_center_seed()
    if not seed:
        return {"available": False, "reason": "seed unavailable"}

    rows = await PostgresModelAsync.select_safe("""
        WITH c AS (SELECT DISTINCT ON (contract_id) contract_id, contract_title,
                          agency, vendor_name, start_date, end_date,
                          coalesce(current_amount, award_amount) AS val
                   FROM contracts WHERE contract_id = ANY($1)
                   ORDER BY contract_id, coalesce(current_amount,0) DESC,
                            coalesce(award_amount,0) DESC)
        SELECT c.*, coalesce(e.tech_relevant, false) AS inside,
               coalesce(e.curated, false) AS reviewed,
               coalesce(nullif(trim(e.function_category), ''), '') AS function_category
        FROM c LEFT JOIN digital_contract_enrichment e ON e.contract_id = c.contract_id
        ORDER BY c.val DESC NULLS LAST
    """, [list(seed.keys())]) or []
    # ⚠ An agency slice filters the ROWS before the loop, so every figure built
    # from them (kinds, inside/outside, totals, programs, vendors) is scoped.
    if org:
        agencies = set(await _ds_agency_spellings_for(org))
        rows = [r for r in rows if r.get("agency") in agencies]

    # ⚠ `time.strftime`, matching routers/licenses.py — in this file `datetime`
    # is the CLASS (`from datetime import datetime`), so `datetime.date` is not
    # a thing here. One idiom for "today" across the two routers.
    _today = time.strftime("%Y-%m-%d")
    kinds, out = {}, []
    for r in rows:
        cid = r["contract_id"]
        meta = seed.get(cid) or {}
        v = float(r.get("val") or 0)
        inside = bool(r.get("inside"))
        k = kinds.setdefault(meta.get("kind") or "", {
            "kind": meta.get("kind") or "", "label": _CALL_CENTER_KINDS.get(meta.get("kind") or "", ""),
            "inside_contracts": 0, "inside_value": 0.0,
            "outside_contracts": 0, "outside_value": 0.0})
        side = "inside" if inside else "outside"
        k[f"{side}_contracts"] += 1
        k[f"{side}_value"] += v
        out.append({
            "contract_id": cid, "title": r.get("contract_title") or "",
            "agency": r.get("agency") or "", "vendor": r.get("vendor_name") or "",
            "value": v, "inside": inside, "reviewed": bool(r.get("reviewed")),
            "function_category": r.get("function_category") or "",
            "kind": meta.get("kind") or "", "note": meta.get("note") or "",
            "program": meta.get("program") or "",
            "start_date": r.get("start_date") or "", "end_date": r.get("end_date") or "",
            "term_years": contractterm.years(r.get("start_date"), r.get("end_date")),
            "annual_value": contractterm.annual(v, r.get("start_date"), r.get("end_date")),
            "active": contractterm.is_active(r.get("start_date"), r.get("end_date"), _today),
        })

    ins = [r for r in out if r["inside"]]
    outs = [r for r in out if not r["inside"]]
    # ⚠ A programme's agency and vendor COUNTS are of identities (audit 2026-10-20):
    # an organisation's two spellings are one agency, a supplier's two names one vendor.
    cc_ident = await agencyalias.identities(PostgresModelAsync, [r["agency"] for r in out], logger)
    cc_vmap = await vendorids.unique_map(PostgresModelAsync, logger)

    def _agg(key_of, label):
        """Group the rows, splitting each group by the boundary.

        ⚠ Counted over the FULL set — nothing here is capped, so a total read off
        one of these tables is the total. The count-before-you-cap rule.
        """
        acc = {}
        for r in out:
            k = key_of(r) or "(unattributed)"
            a = acc.setdefault(k, {label: k, "contracts": 0, "value": 0.0,
                                   "inside_contracts": 0, "inside_value": 0.0,
                                   "outside_contracts": 0, "outside_value": 0.0,
                                   "agencies": set(), "vendors": set(),
                                   "programs": set(), "_rows": []})
            side = "inside" if r["inside"] else "outside"
            a["contracts"] += 1
            a["value"] += r["value"]
            a[f"{side}_contracts"] += 1
            a[f"{side}_value"] += r["value"]
            a["agencies"].add((cc_ident.get(r["agency"]) or {}).get("group") or r["agency"])
            a["vendors"].add(vendorids.group_key(r["vendor"], vendor_ids=cc_vmap))
            if r.get("program"):
                a["programs"].add(r["program"])
            a["_rows"].append(r)
        rows_ = []
        for a in acc.values():
            a["agency_count"] = len(a["agencies"])
            a["vendor_count"] = len(a["vendors"])
            # ⚠ SERVED AS A LIST, not a single value, although measured
            # 2026-09-15 every vendor in this lens serves exactly ONE programme
            # (0 of 14 serve more than one). Rendering a bare string would bake
            # that in, and a vendor picking up a second programme would then
            # silently show only one of them.
            a["programs"] = sorted(a["programs"])
            # ⚠ A programme that falls on BOTH sides is the lens's sharpest
            # evidence; derived here, never typed into copy.
            a["straddles"] = a["inside_contracts"] > 0 and a["outside_contracts"] > 0
            # ⚠⚠ THE ANNUAL FIGURE IS A CURRENT RUN-RATE, NOT A SUM OF RATES, and
            # measuring the terms is what settled that. These programmes are
            # overwhelmingly CONSECUTIVE renewals of one service — NYC Well runs
            # 2021-2024 then 2024-2027, NYC 311 2022-2024 then 2024-2026 — so
            # adding their annual rates would report ~$70M/yr for a programme
            # that costs ~$35M/yr. But the NYC Benefits access line is three
            # vendors running CONCURRENTLY (all 2024-01-01 to 2027-06-30), where
            # the sum IS the right answer. Summing only the contracts running
            # TODAY is correct in both shapes without special-casing either.
            # ⚠ None, never 0, when nothing is running: "this programme has no
            # current contract" and "it costs nothing a year" are different
            # claims, and a rendered $0.00 is the second.
            live = [x for x in a["_rows"] if x["active"] and x["annual_value"] is not None]
            a["current_annual"] = sum(x["annual_value"] for x in live) if live else None
            a["current_contracts"] = len(live)
            a.pop("_rows")
            a.pop("agencies"); a.pop("vendors")
            rows_.append(a)
        return sorted(rows_, key=lambda x: -x["value"])

    programs = _agg(lambda r: r.get("program"), "program")
    vendors = _agg(lambda r: r.get("vendor"), "vendor")
    straddling = [p for p in programs if p["straddles"]]

    return {
        "available": True,
        "contracts": out,
        "kinds": sorted(kinds.values(), key=lambda k: -(k["inside_value"] + k["outside_value"])),
        "inside": {"contracts": len(ins), "value": sum(r["value"] for r in ins)},
        "outside": {"contracts": len(outs), "value": sum(r["value"] for r in outs)},
        # ⚠ The lens's OWN total. Legitimate because the halves are disjoint —
        # but it is the total of PHONE-DELIVERED SERVICES, not of technology
        # spending, and the page says so in as many words.
        "lens_total": {"contracts": len(out), "value": sum(r["value"] for r in out)},
        # ⚠⚠ `vendors` IS SCOPED TO THIS LENS, NEVER THE VENDOR'S WHOLE CITY BOOK.
        # The large social-service providers (Safe Horizon, The Mental Health
        # Association) hold many other City contracts, almost none of them phone
        # lines — a table that implied otherwise would attribute a vendor's entire business to a
        # programme, which is exactly the error the `program` column exists to
        # prevent. The page says so where the table is.
        "programs": programs,
        "vendors": vendors,
        "straddling": straddling,
        "reviewed": sum(1 for r in out if r["reviewed"]),
    }


@router.get("/digital-reform/vendors")
async def get_digital_vendors(
    page: int = 1,
    limit: int = 25,
    sort: str = 'amount',
    order: str = 'desc'
):
    """Get paginated list of digital service vendors with contract counts.

    ⚠ Legacy standalone endpoint — the live page reads /digital-reform/all."""
    limit = _clamp_limit(limit)
    offset = (max(page, 1) - 1) * limit

    sc = await digitalscope.load(PostgresModelAsync, logger)
    if sc.empty:
        return {"vendors": [], "total": 0, "page": page, "total_pages": 0}

    # Get aggregated vendor stats with sorting
    sort_col = 'total' if sort == 'amount' else ('cnt' if sort == 'contracts' else 'vendor_name')
    order_dir = 'DESC' if order == 'desc' else 'ASC'

    query = f"""
        SELECT c.vendor_name, COUNT(*) as cnt, COALESCE(SUM({sc.committed('c')}), 0) as total,
               v."PASSPort Supplier-ID" as vendor_id
        FROM {sc.table()} c
        LEFT JOIN vendors v ON LOWER(c.vendor_name) = LOWER(v."Vendor Name")
        WHERE {sc.where('c')}
        GROUP BY c.vendor_name, v."PASSPort Supplier-ID"
        ORDER BY {sort_col} {order_dir}, c.vendor_name, vendor_id
        LIMIT {limit} OFFSET {offset}
    """
    rows = await PostgresModelAsync.select_safe(query)

    # Get total count
    count_query = f"""
        SELECT COUNT(DISTINCT c.vendor_name) as c FROM {sc.table()} c WHERE {sc.where('c')}
    """
    count_rows = await PostgresModelAsync.select_safe(count_query)
    total = count_rows[0]['c'] if count_rows else 0

    vendors = []
    for r in rows:
        tag_info = sc.meta_for(r['vendor_name'])
        vendors.append({
            'vendor_id': r.get('vendor_id'),
            'vendor_name': r['vendor_name'],
            'classification': tag_info.get('classification', 'Digital'),
            'description': tag_info.get('description', ''),
            'contract_count': r['cnt'],
            'total_awarded': float(r['total'] or 0)
        })
    
    return {
        "vendors": vendors,
        "total": total,
        "page": page,
        "total_pages": (total + limit - 1) // limit if total > 0 else 0
    }

# The states the map counts: one owner, modules/vendorhq (the review queue validates
# against the same set).
_VENDOR_HQ_STATES = vendorhq.MAP_STATES


def _vendor_hq_curated():
    """key -> hand-edited location, from api/seed/vendor_hq_curated.csv. A hand edit
    wins over research (owner, 2026-09-30); a review decision wins over it
    (2026-10-02). Degrades to {}."""
    out = {}
    try:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "seed", "vendor_hq_curated.csv")
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(l for l in f if not l.startswith("#")):
                k = (r.get("key") or "").strip()
                if k:
                    out[k] = {kk: (vv or "").strip() or None for kk, vv in r.items()}
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[oce] vendor_hq_curated seed unavailable: {exc_str(exc)}")
    return out


async def _vendor_hq_reviews():
    """key -> the review decision (`vendor_hq_review`, routers/vendor_hq_review.py).
    Degrades to {} before the table exists (it is created on the first decision)."""
    out = {}
    try:
        for r in await PostgresModelAsync.select_safe(
                "SELECT key, vendor_name, decision, company_city, company_state, company_country, "
                "parent_country, note, source_url, decided_by, decided_at FROM vendor_hq_review") or []:
            out[r["key"]] = dict(r)
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[oce] vendor_hq_review unavailable: {exc_str(exc)}")
    return out


async def _vendor_location_rows(evidence: bool = False):
    """Every vendor on the Vendors page, with where it is and why. None if the
    digital scope is empty. ONE owner of the resolution for the public map and the
    admin review queue (/admin/vendor-hq), so the two cannot disagree.

    The precedence is modules/vendorhq.resolve: review decision -> hand edit
    (api/seed/vendor_hq_curated.csv) -> grounded research (`vendor_hq WHERE
    grounded`) -> PASSPort (`vendor_entity_summary`). With `evidence`, each row
    also carries the inputs (research row with its citations, PASSPort address,
    hand edit, decision) for the review page.
    """
    sc = await digitalscope.load(PostgresModelAsync, logger)
    if sc.empty:
        return None
    dig = sc.is_digital('c')
    master = f"coalesce({contractkind.sql_is_master('c.contract_id')}, false)"
    rows = await PostgresModelAsync.select_safe(f"""
        SELECT c.vendor_name,
               COUNT(*) FILTER (WHERE {dig}) AS contracts,
               COALESCE(SUM({sc.value('c')}) FILTER (WHERE {dig} AND NOT {master}), 0) AS committed,
               COALESCE(SUM({sc.value('c')}) FILTER (WHERE {dig} AND {master}), 0) AS ceiling
        FROM {sc.table()} c
        WHERE {sc.where('c')}
        GROUP BY c.vendor_name
    """) or []
    rows = [r for r in rows if r.get("vendor_name") and int(r.get("contracts") or 0) > 0]
    vendor_ids = await vendorids.unique_map(PostgresModelAsync, logger)
    norm = vendorhq.norm_name

    researched = {}
    try:
        cols = ("key, company_city, company_state, company_country, parent_name, parent_country, "
                "confidence, sources, checked_at")
        if evidence:
            cols += (", vendor_name, is_subsidiary, parent_city, note, passport_city, passport_state, "
                     "passport_country, grounded, model")
        for r in await PostgresModelAsync.select_safe(
                f"SELECT {cols} FROM vendor_hq WHERE grounded") or []:
            researched[r["key"]] = dict(r)
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[oce] vendor_hq unavailable: {exc_str(exc)}")
    passport = {}
    try:
        for r in await PostgresModelAsync.select_safe(
                "SELECT vendor_name_norm AS k, city, state, country FROM vendor_entity_summary") or []:
            passport.setdefault(r["k"], dict(r))
    except Exception as exc:  # noqa: BLE001
        logger.info(f"[oce] vendor_entity_summary unavailable: {exc_str(exc)}")
    curated = _vendor_hq_curated()
    reviews = await _vendor_hq_reviews()

    out = []
    for r in rows:
        vid = vendor_ids.get(vendorids.key(r["vendor_name"]))
        key = vendorhq.vendor_key(vid, r["vendor_name"])
        loc = vendorhq.resolve(key, norm(r["vendor_name"]), reviews, curated, researched, passport)
        v = {"key": key, "vendor_id": vid, "vendor_name": r["vendor_name"],
             "city": loc["city"], "state": loc["state"], "country": loc["country"],
             "parent_country": loc["parent_country"], "source": loc["source"],
             "committed": float(r["committed"] or 0), "ceiling": float(r["ceiling"] or 0),
             "contracts": int(r["contracts"])}
        if evidence:
            v["research"] = researched.get(key)
            v["passport"] = passport.get(norm(r["vendor_name"]))
            v["curated"] = curated.get(key)
            v["review"] = reviews.get(key)
        out.append(v)
    return out


@router.get("/digital-reform/vendor-locations")
async def get_digital_vendor_locations():
    """Where the Vendors page's vendors are headquartered (owner, 2026-09-30).

    - `states`: US states, by the HQ of the company the City PAYS;
    - `countries`: by its ultimate PARENT's HQ (Accenture LLP -> Ireland).
    Each vendor's location comes from, in order (modules/vendorhq.resolve): a review
    decision made at /admin/vendor-hq (`vendor_hq_review`), a hand edit
    (api/seed/vendor_hq_curated.csv), the grounded research (`vendor_hq`, written by
    research_vendor_hq.py, only rows with citations), then the address it registered
    in PASSPort (`vendor_entity_summary`). `sources` counts each, so the page can
    say how much is researched and reviewed.

    ⚠ Money is the page's: the same universe and value as the Vendors table
    (`/digital-reform/all` -> vendors), with a master agreement's figure reported as
    `ceiling`, never added to `committed` (modules/contractkind, NULL-safe).
    ⚠ No api-side cache: a review decision is read on the next call. The app caches
    this payload (ProcurementController::VENDOR_LOCATIONS_CACHE_KEY, forgotten on
    every decision) and Cloudflare holds /oce/* for 600s.
    """
    vendors_out = await _vendor_location_rows()
    if vendors_out is None:
        return {"available": False, "states": [], "countries": []}

    states, countries = {}, {}
    sources = {"reviewed": 0, "curated": 0, "researched": 0, "passport": 0, "unknown": 0}
    for v in vendors_out:
        sources[v["source"]] += 1
        committed, ceiling = v["committed"], v["ceiling"]
        country, state = v["country"], v["state"]
        for bucket, k in ((states, state if country == "United States" else None),
                          (countries, v["parent_country"] or "Not known")):
            if not k:
                continue
            b = bucket.setdefault(k, {"name": k, "vendors": 0, "contracts": 0, "committed": 0.0,
                                      "ceiling": 0.0, "top": []})
            b["vendors"] += 1
            b["contracts"] += v["contracts"]
            b["committed"] += committed
            b["ceiling"] += ceiling
            b["top"].append((committed + 0.0, v["vendor_name"], v["vendor_id"]))

    def _finish(bucket):
        out = []
        for b in bucket.values():
            top = sorted(b.pop("top"), key=lambda t: -t[0])[:3]
            b["top_vendors"] = [{"vendor_name": n, "vendor_id": i} for _, n, i in top]
            out.append(b)
        return sorted(out, key=lambda b: (-b["vendors"], -b["committed"]))

    us = [v for v in vendors_out if v["country"] == "United States"]
    return {
        "available": True,
        "vendors": len(vendors_out),
        "sources": sources,
        "states": _finish(states),
        "countries": _finish(countries),
        "us_without_state": sum(1 for v in us if not v["state"]),
        "committed_total": sum(v["committed"] for v in vendors_out),
        "ceiling_total": sum(v["ceiling"] for v in vendors_out),
    }


@router.get("/digital-reform/contracts")
async def get_digital_contracts(
    page: int = 1,
    limit: int = 25,
    sort: str = 'date',
    order: str = 'desc'
):
    """Get paginated list of digital service contracts.

    ⚠ Legacy standalone endpoint — the live page reads /digital-reform/all."""
    limit = _clamp_limit(limit)
    offset = (max(page, 1) - 1) * limit

    sc = await digitalscope.load(PostgresModelAsync, logger)
    if sc.empty:
        return {"contracts": [], "total": 0, "page": page, "total_pages": 0}

    # Map sort column
    sort_map = {'date': contractterm.sql_date('c.start_date'), 'amount': sc.committed('c'),
                'vendor': 'c.vendor_name', 'end_date': contractterm.sql_date('c.end_date')}
    sort_col = sort_map.get(sort, sort_map['date'])
    order_dir = 'DESC' if order == 'desc' else 'ASC'

    query = f"""
        SELECT c.contract_id, c.ctr_id, c.contract_title, c.vendor_name, c.agency, c.start_date, c.end_date, c.award_amount,
               v."PASSPort Supplier-ID" as vendor_id
        FROM {sc.table()} c
        LEFT JOIN vendors v ON LOWER(c.vendor_name) = LOWER(v."Vendor Name")
        WHERE {sc.where('c')}
        ORDER BY {sort_col} {order_dir} NULLS LAST, c.contract_id, v.ctid
        LIMIT {limit} OFFSET {offset}
    """
    rows = await PostgresModelAsync.select_safe(query)

    # Get total count
    count_query = f"SELECT COUNT(*) as c FROM {sc.table()} c WHERE {sc.where('c')}"
    count_rows = await PostgresModelAsync.select_safe(count_query)
    total = count_rows[0]['c'] if count_rows else 0

    contracts = []
    for r in rows:
        contracts.append({
            'contract_id': r['contract_id'],
            'ctr_id': r.get('ctr_id'),
            'contract_title': _ascii(r.get('contract_title', '')),
            'vendor_id': r.get('vendor_id'),
            'vendor_name': r['vendor_name'],
            'agency': r['agency'],
            'start_date': r['start_date'],
            'end_date': r['end_date'],
            'award_amount': float(r['award_amount'] or 0),
            'classification': sc.meta_for(r['vendor_name']).get('classification') or 'Digital'
        })

    return {
        "contracts": contracts,
        "total": total,
        "page": page,
        "total_pages": (total + limit - 1) // limit if total > 0 else 0
    }

@router.get("/digital-reform/expiring")
async def get_expiring_digital_contracts(
    page: int = 1,
    limit: int = 25,
    sort: str = 'date',
    order: str = 'asc'
):
    """Get digital service contracts expiring in the next 5 years.

    ⚠ Legacy standalone endpoint — the live page reads /digital-reform/all.
    ⚠ On the QUEUE's scope, not the dashboard's: an expiring-contracts endpoint
    that disagreed with the Renewal Queue would be a second answer to the same
    question, which is the whole defect this change is closing. Its own window
    (5 years) is left alone — it is not the queue's window and never was.
    """
    limit = _clamp_limit(limit)
    offset = (max(page, 1) - 1) * limit

    sc = await digitalscope.load(PostgresModelAsync, logger,
                                 mode_override=digitalscope.queue_mode())
    if sc.empty:
        return {"contracts": [], "total": 0, "page": page, "total_pages": 0}

    # Date filter: today to 5 years from now
    # end_date is stored as MM/DD/YYYY format, so we need to convert for comparison
    order_dir = 'ASC' if order == 'asc' else 'DESC'
    # Only the text end_date column may be parsed with TO_DATE; award_amount is
    # numeric (double precision) and must be sorted raw, else to_date() errors.
    order_expr = "TO_DATE(c.end_date, 'MM/DD/YYYY')" if sort == 'date' else "c.award_amount"

    # ⚠⚠ NO `LEFT JOIN vendors` — and this one is a correction to #244, which put
    # this endpoint on the queue's scope precisely so it could not be "a second
    # answer to the same question", then left the duplicating join in place. With
    # the join, one row of this PAGINATED result was a duplicate while `count_query`
    # below (which has no join) reported the undeduplicated total — so the endpoint
    # disagreed both with the page and with its own `total`.
    query = f"""
        SELECT c.contract_id, c.ctr_id, c.contract_title, c.vendor_name, c.agency, c.start_date, c.end_date, c.award_amount
        FROM {sc.table()} c
        WHERE {sc.where('c')}
          AND c.end_date IS NOT NULL
          AND LENGTH(c.end_date) = 10
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') >= CURRENT_DATE
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') <= CURRENT_DATE + INTERVAL '5 years'
        ORDER BY {order_expr} {order_dir} NULLS LAST, c.contract_id ASC
        LIMIT {limit} OFFSET {offset}
    """
    rows = await PostgresModelAsync.select_safe(query)
    # ⚠ A tiebreak, because this endpoint is PAGINATED with OFFSET: without it, two
    # contracts sharing an end_date can swap between page 1 and page 2 and a reader
    # sees one twice. Same reasoning as the queue's.
    legacy_vendor_ids = await vendorids.unique_map(PostgresModelAsync, logger)

    count_query = f"""
        SELECT COUNT(*) as c FROM {sc.table()} c
        WHERE {sc.where('c')}
          AND c.end_date IS NOT NULL
          AND LENGTH(c.end_date) = 10
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') >= CURRENT_DATE
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') <= CURRENT_DATE + INTERVAL '5 years'
    """
    count_rows = await PostgresModelAsync.select_safe(count_query)
    total = count_rows[0]['c'] if count_rows else 0

    contracts = []
    for r in rows:
        contracts.append({
            'contract_id': r['contract_id'],
            'ctr_id': r.get('ctr_id'),
            'contract_title': _ascii(r.get('contract_title', '')),
            'vendor_id': legacy_vendor_ids.get(vendorids.key(r.get('vendor_name'))),
            'vendor_name': r['vendor_name'],
            'agency': r['agency'],
            'start_date': r['start_date'],
            'end_date': r['end_date'],
            'award_amount': float(r['award_amount'] or 0),
            'classification': sc.meta_for(r['vendor_name']).get('classification') or 'Digital'
        })
    
    return {
        "contracts": contracts,
        "total": total,
        "page": page,
        "total_pages": (total + limit - 1) // limit if total > 0 else 0
    }

# One Renewal Review contract for its review page (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md,
# PR 1): the row exactly as the queue serves it, its questions, and the signed
# snapshot of it. ⚠ It reads the queue through get_digital_reform_all, the queue
# page's own (cached) computation, so the page can never show a figure computed a
# second way. The id is checked for shape before anything runs.
_REVIEW_CONTRACT_ID = re.compile(r"[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}")


async def _review_snapshot(contract_id: str):
    """The latest signed snapshot of this contract (typed_record, written by the
    typed-sign job, #671), or None: the table is absent where nothing was signed."""
    ok = await PostgresModelAsync.select_safe("SELECT to_regclass('typed_record') IS NOT NULL AS ok")
    if not (ok and ok[0]["ok"]):
        return None
    rows = await PostgresModelAsync.select_safe(
        """SELECT envelope_hash, created_at, visibility FROM typed_record
            WHERE kind = 'contract-snapshot' AND subject = $1
            ORDER BY created_at DESC LIMIT 1""", [contract_id])
    if not rows:
        return None
    r = rows[0]
    out = {"hash": r["envelope_hash"], "signed_at": r["created_at"].date().isoformat()}
    # Published (plan PR 6): where it is served, for the page's Verify link. A sealed
    # one has no public address, so the page offers none.
    if r["visibility"] == "public":
        out["bundle_url"] = typedrecords.bundle_url(
            typedrecords.host_name("contract-snapshot", contract_id, r["created_at"], r["envelope_hash"]))
    return out


@router.get("/digital-reform/review/{contract_id}")
async def get_review_contract(contract_id: str):
    """One contract of the Renewal Review Queue: {contract, questions, snapshot}.
    `contract` is null when the id is malformed or not in the queue."""
    cid = (contract_id or "").strip()
    if not _REVIEW_CONTRACT_ID.fullmatch(cid):
        return {"contract": None}
    page, row = 1, None
    while True:
        payload = await get_digital_reform_all(expiring_page=page, expiring_limit=1000,
                                               contract_limit=1, vendor_limit=1)
        queue = (payload or {}).get("expiring") or {}
        rows = queue.get("contracts") or []
        row = reviewquestions.find_row(rows, cid)
        if row is not None or not rows or page * 1000 >= int(queue.get("total") or 0):
            break
        page += 1
    if row is None:
        return {"contract": None}
    return {"contract": row,
            "questions": reviewquestions.questions_for(row),
            "groups": reviewquestions.GROUP_LABELS,
            "snapshot": await _review_snapshot(row["contract_id"])}


@router.get("/digital-reform/review/{contract_id}/community")
async def get_review_community(contract_id: str):
    """The community review of one contract, for its PUBLIC page
    (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md PR 5): totals over accepted reviews once
    3 people's count, the reviews their authors published, and the signed summary
    record. Nothing pending, private or unpublished ever leaves here."""
    cid = (contract_id or "").strip()
    if not _REVIEW_CONTRACT_ID.fullmatch(cid):
        return {"summary": None, "published": [], "record": None}
    from routers import contract_review
    return await contract_review.community(cid)


@router.get("/digital-reform/charts")
async def get_digital_charts():
    """Get chart data for Digital Service Reform dashboard."""
    
    sc = await digitalscope.load(PostgresModelAsync, logger)
    if sc.empty:
        return {"trend": {"labels": [], "values": []}, "agencies": {"labels": [], "values": []}}

    # ⚠⚠ RETIRED HERE TOO — this was a SECOND copy of the same defective
    # by-year computation, and the duplication is how it survived: the live page
    # reads /digital-reform/all, so fixing the copy there left this one quietly
    # serving ceilings blended into awarded value under a hardcoded 2018-2030
    # window. Found by a guard scanning for the pattern, not by reading the file.
    # Nothing in the app reads this endpoint (checked tree-wide); it stays as a
    # marker rather than a wrong number, on the `pipeline` precedent. See
    # `_award_by_start_year` in the /all endpoint for the one computation.
    trend = {"moved_to": "award_by_start_year",
             "reason": ("blended master-agreement registered amounts into awarded value and "
                        "silently dropped pre-2018 contracts")}

    # Top agencies by digital spending.
    # ⚠⚠ NO `LIMIT` HERE — the cap comes after the merge below. It used to be
    # `LIMIT 8`, and cutting BEFORE merging is what published DCAS at $190.7M in
    # rank 8 while a further $109.9M of the same organisation sat inside the grey
    # "3 others". 46 groups is a trivial scan; see `agencyalias.group_by_org`.
    # ⚠ Committed money only (audit H1): see `_charts` in /digital-reform/all.
    agency_query = f"""
        SELECT c.agency, SUM({sc.committed('c')}) as total
        FROM {sc.table()} c
        WHERE {sc.where('c')}
          AND c.agency IS NOT NULL AND c.agency != ''
        GROUP BY c.agency
        ORDER BY total DESC
    """
    agency_rows = await PostgresModelAsync.select_safe(agency_query)

    # ⚠⚠ THE TRUNCATION IS THE CONSUMER'S JOB, NOT THIS ENDPOINT'S. `[:40]` cut
    # "DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS" to
    # "DEPARTMENT OF INFORMATION TECHNOLOGY AND", which matches no org name and
    # no alias — so the Overview's agency chart could not be linked at all, and
    # a caller could not tell two long names apart. The full name is served and
    # the chart's own legend shortens it with a MIDDLE ellipsis, which keeps the
    # distinguishing tail. `org_ids` runs alongside so the slices can link.
    # ⚠ ONE ORGANISATION IS ONE SLICE. Grouping by the published string while
    # linking by the resolved org is two identities; the merge makes them one.
    agency_rows = await agencyalias.group_by_org(
        PostgresModelAsync, agency_rows or [], 'agency', ['total'], logger)
    # ⚠⚠ RE-SORT, BECAUSE A MERGE CHANGES THE RANKING. `group_by_org` returns
    # rows in the input order of each group's largest part — the module leaves
    # ordering to the caller — and a merged agency is bigger than either half
    # was. Measured on the served payload before this line existed: DCAS came
    # back at $300.6M sitting BELOW Health and Mental Hygiene at $213.8M, in a
    # chart titled "Value by agency". Sort, then cap.
    agency_rows.sort(key=lambda r: (-float(r.get('total') or 0), str(r.get('agency') or '')))
    agencies = {"labels": [], "values": [], "org_ids": []}
    for r in agency_rows[:_AGENCY_CHART_TOP]:
        agencies['labels'].append(r['agency'])
        agencies['values'].append(float(r['total'] or 0))
        agencies['org_ids'].append(r.get('org_id'))
    
    # Expiring contracts by year (next 5 years)
    # end_date is stored as MM/DD/YYYY format
    expiring_query = f"""
        SELECT substr(c.end_date, 7, 4) as year, COALESCE(SUM({sc.committed('c')}), 0) as total
        FROM {sc.table()} c
        WHERE {sc.where('c')}
          AND c.end_date IS NOT NULL
          AND LENGTH(c.end_date) = 10
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') >= CURRENT_DATE
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') <= CURRENT_DATE + INTERVAL '5 years'
        GROUP BY year
        ORDER BY year
    """
    expiring_rows = await PostgresModelAsync.select_safe(expiring_query)
    
    expiring = {"labels": [], "values": []}
    for r in expiring_rows:
        expiring['labels'].append(r['year'])
        expiring['values'].append(float(r['total'] or 0))
    
    # Expiring contracts by agency (next 5 years)
    expiring_agencies_query = f"""
        SELECT c.agency, COALESCE(SUM({sc.committed('c')}), 0) as total
        FROM {sc.table()} c
        WHERE {sc.where('c')}
          AND c.end_date IS NOT NULL
          AND LENGTH(c.end_date) = 10
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') >= CURRENT_DATE
          AND TO_DATE(c.end_date, 'MM/DD/YYYY') <= CURRENT_DATE + INTERVAL '5 years'
          AND c.agency IS NOT NULL AND c.agency != ''
        GROUP BY c.agency
        ORDER BY total DESC, c.agency
        LIMIT 8
    """
    expiring_agencies_rows = await PostgresModelAsync.select_safe(expiring_agencies_query)
    
    expiring_agencies = {"labels": [], "values": []}
    for r in expiring_agencies_rows:
        expiring_agencies['labels'].append(r['agency'][:40])
        expiring_agencies['values'].append(float(r['total'] or 0))
    
    return {
        "trend": trend,
        "agencies": agencies,
        "expiring": expiring,
        "expiring_agencies": expiring_agencies
    }


async def _suppressed_pipeline():
    return {"suppressed": "agency slice: vehicles are keyed by vendor, not agency"}


async def _ds_agency_spellings():
    """{org id: [published agency strings]} for the section's contract scope.
    The strings come from the CITY payload's contract_options, resolved through
    the one owner (_resolve_org_ids), so the tab's slice and the Contracts
    page's agency filter use exactly the same strings."""
    d = await get_digital_reform_all()
    names = ((d or {}).get("contract_options") or {}).get("agencies") or []
    ids = await _resolve_org_ids(names) or {}
    out = {}
    for name, oid in ids.items():
        if oid:
            out.setdefault(int(oid), []).append(name)
    return {k: sorted(v) for k, v in out.items()}


async def _ds_agency_spellings_for(org_id: int):
    return tuple((await _ds_agency_spellings()).get(int(org_id), ()))


@router.get("/digital-reform/all")
async def get_digital_reform_all(
    vendor_page: int = 1, vendor_limit: int = 25,
    vendor_sort: str = 'amount', vendor_order: str = 'desc',
    vendor_q: str = '',
    contract_page: int = 1, contract_limit: int = 25,
    contract_sort: str = 'date', contract_order: str = 'desc',
    contract_q: str = '', contract_method: str = '',
    expiring_page: int = 1, expiring_limit: int = 25,
    expiring_sort: str = 'date', expiring_order: str = 'asc',
    expiring_year: str = '', expiring_agency: str = '',
    expiring_method: str = '', expiring_min: float = 0,
    expiring_flag: str = '', expiring_category: str = '',
    expiring_license: str = '', expiring_buildbuy: str = '',
    expiring_shownontech: str = '', expiring_product: str = '',
    # The composition bar's drill-down: a segment slug from modules/techsegments.
    contract_segment: str = '',
    # The index's Agency filter: the PUBLISHED agency string, exactly as the
    # dropdown (contract_options.agencies) offers it.
    contract_agency: str = '',
    # ⚠ The Digital Services agency tab: ONE organisation's slice of EVERY block,
    # through the scope's own predicate (Scope.agencies), so no figure is
    # computed a second way. 0 = the city.
    org: int = 0
):
    """Combined digital reform endpoint — fetches vendor tags once, runs all
    queries concurrently. Replaces 5 serial PHP→API calls with 1.
    Results are cached (see TTL). Supports search/filtering on the vendor and
    contract tables, plus a "Renewal Review Queue" over contracts expiring
    before 2030 (triage filters + transparent review flags + City Record links).
    """
    # Normalize params BEFORE building the cache key. The query logic below
    # already clamps pages (max(page,1)) and maps sorts via allow-lists, so
    # results were always correct — but the cache KEY used the raw params, so
    # e.g. vendor_page=-17 and vendor_page=-5 keyed two entries for the same
    # page-1 result. Canonicalizing here collapses those onto one key (a huge
    # reduction in the key space a scraper can generate) without changing any
    # legitimate response. Values map to the same canonical form the queries use.
    vendor_page = max(1, vendor_page)
    contract_page = max(1, contract_page)
    expiring_page = max(1, expiring_page)
    # ⚠ EVERY ROW, ONLY FOR AN AGENCY SLICE, AND ONLY AS `0`. The agency tab lists
    # all of one org's contracts and vendors (the largest, OTI, has 899 / 221) in
    # client-paginated tables. The city clamp stays at 100, and `0` is the only
    # value that lifts it, so a crawler cannot mint a cache entry per limit.
    vendor_limit = 5000 if (org and vendor_limit == 0) else min(max(1, vendor_limit), 100)
    contract_limit = 5000 if (org and contract_limit == 0) else min(max(1, contract_limit), 100)
    # ⚠ 1000, not 100: the Renewal Review Queue's CSV export asks for the whole
    # filtered queue (~650 rows) in one request. Every row is computed either way
    # — the limit only slices — so the ceiling bounds the payload, not the work.
    expiring_limit = min(max(1, expiring_limit), 1000)
    vendor_sort = vendor_sort if vendor_sort in ('amount', 'contracts') else 'name'
    contract_sort = contract_sort if contract_sort in ('date', 'amount', 'vendor', 'end_date') else 'date'
    expiring_sort = expiring_sort if expiring_sort in ('amount', 'priority') else 'date'
    vendor_order = 'desc' if vendor_order == 'desc' else 'asc'
    contract_order = 'desc' if contract_order == 'desc' else 'asc'
    expiring_order = 'desc' if expiring_order == 'desc' else 'asc'

    # Build cache key from all params. ⚠ The scope mode leads it: the mode only
    # changes with a restart (which clears this in-memory cache anyway), but a
    # key that names its scope can never serve tag-mode numbers as derived ones.
    agencies = await _ds_agency_spellings_for(org) if org else ()
    if org and not agencies:
        return {"agency": {"org_id": org, "in_scope": False}}
    cache_key = (
        f"{digitalscope.mode()}:{digitalscope.queue_mode()}:org{org}:"
        f"{vendor_page}:{vendor_limit}:{vendor_sort}:{vendor_order}:{vendor_q}:"
        f"{contract_page}:{contract_limit}:{contract_sort}:{contract_order}:{contract_q}:{contract_method}:{contract_segment}:{contract_agency}:"
        f"{expiring_page}:{expiring_limit}:{expiring_sort}:{expiring_order}:"
        f"{expiring_year}:{expiring_agency}:{expiring_method}:{expiring_min}:{expiring_flag}:"
        f"{expiring_category}:{expiring_license}:{expiring_buildbuy}:{expiring_shownontech}:"
        f"{expiring_product}"
    )
    cached = _dr_cache_get(cache_key)
    if cached is not None:
        return cached

    # ⚠ TWO scope resolutions, on purpose and temporarily. modules/digitalscope.py
    # owns what "digital" means; the Renewal Queue is already on the derived scope
    # while the Overview sections wait for their rebuild, so `sc` serves the
    # dashboard and `qsc` serves the queue (and the two EXPIRING charts, which
    # render only on the queue page — a table and the chart above it disagreeing
    # would be worse than either scope).
    sc = await digitalscope.load(PostgresModelAsync, logger, agencies=agencies)
    qsc = (sc if digitalscope.queue_mode() == sc.mode
           else await digitalscope.load(PostgresModelAsync, logger,
                                        mode_override=digitalscope.queue_mode(),
                                        agencies=agencies))
    # ⚠ BOTH must be empty for the zero-shell. It used to key on the dashboard
    # scope alone, which would now serve an empty queue whenever `vendor_tags` is
    # missing — a table the queue's own scope can populate perfectly well.
    if sc.empty and qsc.empty:
        return {
            "stats": {"count": 0, "total": 0, "vendor_count": 0,
                      "active_count": 0, "active_total": 0,
                      "ended_count": 0, "ended_total": 0},
            "charts": {"trend": {"moved_to": "award_by_start_year"},
                       "agencies": {"labels": [], "values": []},
                       "expiring": {"labels": [], "values": []}, "expiring_agencies": {"labels": [], "values": []}},
            "vendors": {"vendors": [], "total": 0, "page": 1, "total_pages": 0},
            "contracts": {"contracts": [], "total": 0, "page": 1, "total_pages": 0,
                          "segment": "", "segment_slug": ""},
            "composition": {"available": False, "segments": [], "bar": [], "totals": {},
                            "reason": "no contracts in scope"},
            # Explicit, like `composition` above: an absent key and an empty
            # universe read the same to a `?? []` in the view, and only one of
            # them is a state the page should describe.
            "award_by_start_year": {"available": False, "years": [],
                                    "reason": "no contracts in scope"},
            "pipeline": {"rows": [], "count": 0, "ceiling": 0, "masters": 0,
                         "floor": pipelinevehicles.DISPLAY_FLOOR, "vendors": 0},
            "scope": {"mode": digitalscope.mode(), "positive": False, "vendor_count": 0},
            "expiring": {"contracts": [], "total": 0, "page": 1, "total_pages": 0,
                         "summary": {"count": 0, "total_value": 0, "build_your_own": 0,
                                     "class_lever": 0,
                                     "non_competitive": 0, "scope_growth": 0,
                                     "high_value_near_term": 0, "vendor_lock_in": 0,
                                     "underused": 0, "renewal_chain": 0,
                                     "licenses": 0, "licenses_committed": 0, "licenses_committed_count": 0,
                                     "licenses_ceiling": 0, "licenses_ceiling_count": 0,
                                     "nontech_excluded": 0},
                         "scope": {"mode": digitalscope.queue_mode(), "positive": False},
                         "options": {"years": [], "agencies": [], "methods": [], "categories": []}},
            "contract_options": {"methods": []},
        }

    nondigital_exclude = sc.exclude_nontech
    is_digital_expr = sc.is_digital

    # --- Define concurrent query coroutines ---

    async def _stats():
        # ⚠ ACTIVE vs ENDED, because the headline is otherwise read as current
        # exposure and it is not: measured on the derived scope, 3,653 of 4,397
        # contracts have ALREADY ENDED — 83% by count, 45% by value. The licences
        # page learned this the hard way (72% of its inventory had ended with
        # nothing on the page saying so).
        # ⚠ "Ended" is a positive test on a usable end_date, so a contract with no
        # parseable date counts as ACTIVE and the page's label says "not known to
        # have ended". Guessing the other way would quietly shrink the live figure.
        ended = licensewindow.sql_ended('c')   # the ONE rule (C9: 3,735 vs 3,706)
        # ⚠⚠ A CEILING IS NOT SPEND, AND THIS TILE WAS BLENDING THEM — #261/#294 at
        # the top of the page. Measured 2026-09-15 while reviewing the
        # Staffing/consulting segment: of the tech universe's total, **$3,337.4M
        # across 186 master agreements is HEADROOM**, not money committed —
        # 31.6% of the headline, and 47.6% of Staffing/consulting, whose largest
        # cluster is DoITT's SI panel carrying thirteen contracts at exactly
        # $50.00M apiece.
        # ⭐ THE PAGE ALREADY CONTRADICTED ITSELF. The by-start-year chart
        # directly below carries the sentence "A further $3.31B sits in
        # master-agreement ceilings ... headroom that may be bought against, not
        # money committed, so it is not in these bars" — while this tile summed
        # that same money into "Total value". The Master Agreements page
        # publishes it as a ceiling too. Two figures, one page, twenty inches
        # apart: the #294 calendar defect exactly.
        # ⚠ The keys are named `ceiling`, per the convention the pipeline block
        # set, so a consumer cannot add them to committed money by accident. The
        # split is REPORTED, never summed — `total` stays what it always was so
        # nothing downstream silently changes meaning.
        master = contractkind.sql_is_master('c.contract_id')
        q = (f"SELECT COUNT(*) as count, COALESCE(SUM({sc.value('c')}), 0) as total, "
             f"COUNT(*) FILTER (WHERE {ended}) as ended_count, "
             f"COALESCE(SUM({sc.value('c')}) FILTER (WHERE {ended}), 0) as ended_total, "
             f"COUNT(*) FILTER (WHERE {master}) as master_count, "
             # The counts a committed figure is printed beside: the SAME set (audit H7).
             f"COUNT(*) FILTER (WHERE {ended} AND NOT {master}) as committed_ended_count, "
             f"COALESCE(SUM({sc.value('c')}) FILTER (WHERE {master}), 0) as ceiling_total, "
             f"COALESCE(SUM({sc.value('c')}) FILTER (WHERE NOT {master}), 0) as committed_total, "
             # ⚠ The active/ended split must be COMMITTED-SCOPED too, or a tile whose
             # headline is committed money carries a sub-line computed over a
             # different population — /procurement's "no two of the four tiles
             # shared a denominator" defect, on three numbers that sit touching.
             f"COALESCE(SUM({sc.value('c')}) FILTER (WHERE {ended} AND NOT {master}), 0) "
             f"as committed_ended_total, "
             # ⚠ IN THE COUNT, NOT IN ANY TOTAL (audit 2026-10-20, C5): a contract
             # whose only rows are still in approval keeps its id, so it is in scope,
             # but the loader nulls unregistered money (#607). Counted here so the
             # tile can say so, instead of the scope note claiming they are excluded.
             f"COUNT(*) FILTER (WHERE {sc.value('c')} IS NULL) as no_figure_count "
             f"FROM {sc.table()} c WHERE {sc.where('c')}" + nondigital_exclude("c"))
        rows = await PostgresModelAsync.select_safe(q)
        r = rows[0] if rows else {}
        count = r.get('count') or 0
        total = float(r.get('total') or 0)
        ended_count = r.get('ended_count') or 0
        ended_total = float(r.get('ended_total') or 0)
        return {
            "count": count,
            "total": total,
            "vendor_count": sc.vendor_count,
            "ended_count": ended_count,
            "ended_total": ended_total,
            # ⚠ Derived by SUBTRACTION from the same query, never a second predicate.
            # Two independent definitions of "active" on one page is how the two
            # expiring figures on the licences page came to disagree.
            "active_count": count - ended_count,
            "active_total": total - ended_total,
            # ⚠ Both from the SAME query as `total`, so they close against it by
            # construction rather than by a second scan that could disagree.
            "master_count": r.get('master_count') or 0,
            # ⚠ Ordinary contracts only: the count a committed figure sits beside.
            # By subtraction from the same query, like active_count.
            "committed_count": count - (r.get('master_count') or 0),
            "committed_active_count": count - (r.get('master_count') or 0)
                                      - (r.get('committed_ended_count') or 0),
            "ceiling_total": float(r.get('ceiling_total') or 0),
            "committed_total": float(r.get('committed_total') or 0),
            "committed_ended_total": float(r.get('committed_ended_total') or 0),
            # In `count`, carrying no registered figure (in approval, or Checkbook has
            # no record): they add nothing to any total.
            "no_figure_count": int(r.get('no_figure_count') or 0),
            # ⚠ SUBTRACTION, never a second predicate — the same rule as
            # active_total above, for the same reason.
            "committed_active_total": float(r.get('committed_total') or 0)
                                      - float(r.get('committed_ended_total') or 0),
        }

    async def _award_by_start_year():
        """What the City COMMITTED each year, by the year a contract's term starts.

        ⚠⚠ THE BARS ARE COMMITTED MONEY ONLY — master ceilings are carried in
        their OWN keys and never added. This is #294's rule, and this chart is
        exactly where it would break again: measured, 2023 alone carries
        $913.1M of master ceiling against $1,511.0M of committed money, and
        2025 carries $708.8M against $719.3M. Stacking them would make the
        largest bars substantially agreements nobody has drawn against, on the
        page whose job is to size the technology book. A ceiling bar makes an
        undrawn agreement look like the year's largest spend.

        ⚠⚠ THE ACTIVE/ENDED SPLIT IS THE POINT, not decoration. 3,655 of 4,397
        tech contracts have already ended, and the shape is not uniform: every
        contract starting 2011-2019 has ended, while 2026 is almost all live.
        A bare awarded series therefore reads as a live book — the same lie the
        licences page told when 72% of its inventory had ended with nothing
        saying so.

        ⚠ READS `sc.table()`, and the dedup is why. The derived table dedups on
        `contract_id` and drops NULL-id rows; a measurement pass over raw
        `contracts` with its own `coalesce(contract_id, ctid)` dedup reported
        **742 active against this page's 744** — the documented 2-contract
        disagreement. Every expression here is the one `_stats` uses, so the
        series closes to the tiles BY CONSTRUCTION rather than by luck.

        ⚠ This is the ONE figure the Overview computes that no other page
        serves. It publishes no total of its own — `reconciles` carries the
        sums so a drift against `stats` is visible instead of silent, and the
        page renders its totals from `stats`. Two independent computations of
        one number is what produced the 243-vs-242 defect.
        """
        ended = licensewindow.sql_ended('c')   # the ONE rule (C9: 3,735 vs 3,706)
        master = contractkind.sql_is_master("c.contract_id")
        # ⚠ A usable start_date is a POSITIVE test, and rows failing it are
        # reported rather than dropped: a chart that silently loses rows reads as
        # the whole inventory (the calendar's three-bucket disclosure rule).
        # Measured 2026-08-22: 0 of 4,397 fail it, and the payload says so.
        usable = "(c.start_date IS NOT NULL AND LENGTH(c.start_date) = 10)"
        val = sc.value('c')
        try:
            rows = await PostgresModelAsync.select_safe(
                f"""SELECT SUBSTR(c.start_date, 7, 4) AS yr,
                           COUNT(*) AS n,
                           COUNT(*) FILTER (WHERE NOT ({ended})) AS n_active,
                           COALESCE(SUM({val}) FILTER (
                               WHERE NOT ({master}) AND NOT ({ended})), 0) AS committed_active,
                           COALESCE(SUM({val}) FILTER (
                               WHERE NOT ({master}) AND ({ended})), 0) AS committed_ended,
                           COALESCE(SUM({val}) FILTER (WHERE {master}), 0) AS ceiling,
                           COUNT(*) FILTER (WHERE {master}) AS n_master
                    FROM {sc.table()} c
                    WHERE {sc.where('c')} AND {usable}
                    {nondigital_exclude("c")}
                    GROUP BY 1 ORDER BY 1""")
            unusable = await PostgresModelAsync.select_safe(
                f"""SELECT COUNT(*) AS n, COALESCE(SUM({val}), 0) AS total
                    FROM {sc.table()} c
                    WHERE {sc.where('c')} AND NOT {usable}
                    {nondigital_exclude("c")}""")
        except Exception as exc:  # noqa: BLE001
            # ALERTS: removes a whole section of the Overview, so ERROR (a Sentry
            # event) rather than WARNING — the #258 rule. The page renders
            # without the chart; it does not 500.
            logger.error(f"[oce] award-by-start-year failed: {exc_str(exc)}")
            return {"available": False}

        years = [{
            "year": r["yr"],
            "contracts": int(r["n"] or 0),
            "active_contracts": int(r["n_active"] or 0),
            "ended_contracts": int(r["n"] or 0) - int(r["n_active"] or 0),
            "committed_active": float(r["committed_active"] or 0),
            "committed_ended": float(r["committed_ended"] or 0),
            # ⚠ Named `ceiling`, like every master figure in this section, so the
            # key itself resists being summed with the two above it.
            "ceiling": float(r["ceiling"] or 0),
            "master_contracts": int(r["n_master"] or 0),
        } for r in (rows or [])]
        u = (unusable[0] if unusable else {}) or {}
        # ⚠ The CURRENT year is incomplete by definition and must be labelled, or
        # the newest bar reads as a collapse (or, here, as a surge — 2026 carries
        # the largest committed figure of any year on only 61 contracts).
        # Derived from the CLOCK, not from max(year): a max()-based rule marks
        # whatever the data happens to end on as complete.
        current = str(datetime.now().year)
        return {
            "available": bool(years),
            "years": years,
            "current_year": current,
            "unusable_start_date": {"contracts": int(u.get("n") or 0),
                                    "value": float(u.get("total") or 0)},
            # ⚠ NOT a headline — a reconciliation. The page shows totals from
            # `stats`; these exist so that if the series ever stops closing to
            # the tiles it is VISIBLE rather than silent.
            "reconciles": {
                "contracts": sum(y["contracts"] for y in years)
                             + int(u.get("n") or 0),
                "committed": sum(y["committed_active"] + y["committed_ended"]
                                 for y in years),
                "ceiling": sum(y["ceiling"] for y in years),
                "master_contracts": sum(y["master_contracts"] for y in years),
            },
        }

    async def _composition():
        """The Overview's headline: how the technology universe divides up.

        ⚠ ONE ROW PER CONTRACT, one segment per contract — see
        modules/techsegments. The whole set is pulled once (4,397 rows) and
        rolled up in Python, so the bar, the table and the segment totals are the
        same arithmetic rather than three GROUP BYs that can drift apart.
        """
        # ⚠ DERIVED SCOPE ONLY, and it says so rather than approximating. Tag mode is
        # amendment-ROW grain, so a contract with three amendments would be counted
        # three times in its segment and the bar would not be a partition of
        # anything. A page that hides the lens on a rollback is honest; one that
        # shows a triple-counted bar is not.
        if not sc.enr_exists or sc.mode != "derived":
            return {"available": False, "segments": [], "bar": [], "totals": {},
                    "reason": ("the enrichment table is missing" if not sc.enr_exists
                               else f"composition needs one row per contract; scope is '{sc.mode}'")}
        q = f"""
            SELECT {sc.value('c')} AS value, e.is_license, e.function_category,
                   {contractkind.sql_is_master('c.contract_id')} AS is_master,
                   ({licensewindow.sql_ended('c')}) AS ended
            FROM {sc.table()} c
            JOIN digital_contract_enrichment e ON e.contract_id = c.contract_id
            WHERE {sc.where('c')}{nondigital_exclude("c")}
        """
        try:
            rows = await PostgresModelAsync.select_safe(q) or []
        except Exception as exc:  # noqa: BLE001
            # ALERTS: the Overview's whole composition bar; `available: False` renders as nothing.
            logger.error(f"[oce] composition unavailable: {exc_str(exc)}")
            return {"available": False, "segments": [], "bar": [], "totals": {}}
        segments, bar = techsegments.rollup([dict(r) for r in rows])
        return {
            "available": bool(segments),
            "segments": segments,
            "bar": bar,
            # ⚠ The partition's own closure, in the payload, so the page can be
            # checked against itself and a guard can assert it adds up.
            # ⚠⚠ `value` WILL NOT EQUAL `stats.committed_total` TO THE DOLLAR, and that is
            # arithmetic rather than a gap: `award_amount`/`current_amount` are
            # Postgres `real` (float32), so the tile's SUM() is accumulated in float32
            # by Postgres while these segments are summed in float64 by Python over
            # the very same rows. Measured: $10,610,503,478 here against
            # $10,610,510,848 there — $7,370 apart on $10.6B, 7e-7 relative, and
            # invisible at the $0.1M the page prints. The CONTRACT COUNTS match
            # exactly, which is the check that would actually catch a lost segment.
            # ⚠ `value` is committed money and closes against `stats.committed_total`
            # (float32 vs float64 rounding aside, per the note above); `ceiling` is
            # reported beside it and never added (#294).
            "totals": {
                "contracts": sum(a["contracts"] for a in segments),
                "value": sum(a["value"] for a in segments),
                "ceiling": sum(a["ceiling"] for a in segments),
                "masters": sum(a["masters"] for a in segments),
                "segments": len(segments),
                "in_bar": len([b for b in bar if b.get("slug")]),
                "bar_floor_share": techsegments.BAR_MIN_SHARE,
            },
        }

    async def _charts():
        # ⚠⚠ `trend` IS RETIRED, and it was wrong in three ways at once — worth
        # recording, because each is a defect this codebase has a rule for:
        #   1. it summed `sc.value()` with NO kind split, so master CEILINGS were
        #      drawn in a bar labelled "Awarded Amount" — #294's defect, live on
        #      the Overview. Measured: 2023 carried $913.1M of ceiling, 2025
        #      $708.8M.
        #   2. its window was a hardcoded `2018 <= y <= 2030` and it disclosed
        #      NOTHING, so 30 contracts / $162.0M simply were not there — the
        #      "a chart that silently drops rows reads as the whole inventory"
        #      rule (measured 2026-08-22; the 2030 bound dropped nothing).
        #   3. no active/ended split, so it read as a live book while 3,655 of
        #      4,397 contracts had already ended.
        # `award_by_start_year` replaces it and fixes all three. The key stays as
        # a marker rather than being deleted, on the `pipeline` precedent: a
        # consumer that read `trend` gets a shape it cannot plot and goes looking,
        # instead of silently plotting a blended figure. Nothing in the app read
        # it but this one canvas (checked tree-wide before retiring it).
        trend = {"moved_to": "award_by_start_year",
                 "reason": ("blended master-agreement registered amounts into awarded value and "
                            "silently dropped pre-2018 contracts")}

        # Every agency, by COMMITTED money.
        # ⚠⚠ COMMITTED, NEVER `sc.value()`: summing every contract's figure drew OTI
        # at $12.71B in "Value by agency" ($2.90B committed plus $9.81B of master
        # agreements' REGISTERED AMOUNT) beside a "Value by type" pie that is
        # committed only ($9.24B). Audit H1/C1, 2026-10-20.
        # ⚠⚠ NO CAP, NOT EVEN AFTER THE MERGE. The chart folds to five slices plus a
        # named remainder in `ProcurementController::_slices`, and that remainder
        # must be EVERY agency past the shown slices: a top-8 cut here left 37
        # agencies ($1.50B) out of the pie while "3 others" named ranks 6-8 only.
        # The payload is ≈45 rows.
        ag_q = f"""
            SELECT c.agency, SUM({sc.committed('c')}) as total FROM {sc.table()} c
            WHERE {sc.where('c')} AND c.agency IS NOT NULL AND c.agency != ''
              {nondigital_exclude("c")}
            GROUP BY c.agency ORDER BY total DESC
        """
        ag_rows = await PostgresModelAsync.select_safe(ag_q)
        # ⚠⚠ FULL NAMES, NOT `[:40]`. The cut turned "DEPARTMENT OF INFORMATION
        # TECHNOLOGY AND TELECOMMUNICATIONS" into "DEPARTMENT OF INFORMATION
        # TECHNOLOGY AND", which matches no org name and no alias — so the
        # Overview's agency chart could not be linked at all, and two long names
        # could not be told apart. Shortening for a legend is the CONSUMER's job,
        # and the chart does it with a middle ellipsis that keeps the tail.
        # ⚠ ONE ORGANISATION IS ONE SLICE — see `agencyalias.group_by_org`.
        ag_rows = await agencyalias.group_by_org(
            PostgresModelAsync, ag_rows or [], 'agency', ['total'], logger)
        # ⚠⚠ SORT BEFORE THE CAP — a merged agency outranks either of its halves,
        # and the sibling copy of this chart published one below a smaller agency
        # before this line existed. See the comment there.
        ag_rows.sort(key=lambda r: (-float(r.get('total') or 0), str(r.get('agency') or '')))
        # An agency holding only master agreements has no committed money to draw.
        ag_rows = [r for r in ag_rows if float(r.get('total') or 0) > 0]
        agencies = {"labels": [r['agency'] for r in ag_rows],
                    "values": [float(r['total'] or 0) for r in ag_rows],
                    "org_ids": [r.get('org_id') for r in ag_rows]}

        # Expiring by year.
        # ⚠ THE TWO EXPIRING CHARTS USE THE QUEUE'S SCOPE (`qsc`), not the
        # dashboard's — they render only on the Renewal Queue page, directly above
        # the table they describe. The window comes from modules/licensewindow so
        # the chart cannot cover a different span from the table.
        # ⚠ A renewal-pending contract (registered term over, amendment in approval)
        # has no "expires in" year: it is its own bar, after the years.
        # ⚠⚠ THE BARS ARE COMMITTED MONEY. They summed every row's figure, so OTI's
        # agency tab drew $2.64B "expiring before 2030" under a tile reading $1.04B
        # committed: the other $1.60B was master agreements' registered amount
        # (audit C2). The registered amount rides in its own list, never stacked.
        exp_q = f"""
            SELECT CASE WHEN {licensewindow.sql_renewal_pending('c')} THEN '{licensewindow.RENEWAL_PENDING_LABEL}'
                        ELSE substr(c.end_date, 7, 4) END as year,
                   COALESCE(SUM({qsc.committed('c')}), 0) as total,
                   COALESCE(SUM({qsc.registered('c')}), 0) as registered
            FROM {qsc.table()} c WHERE {qsc.where('c')}
              AND {licensewindow.sql_clause('c')}
              {qsc.exclude_nontech("c")}
            GROUP BY year ORDER BY year
        """
        exp_rows = await PostgresModelAsync.select_safe(exp_q)
        expiring_chart = {"labels": [r['year'] for r in (exp_rows or [])],
                          "values": [float(r['total'] or 0) for r in (exp_rows or [])],
                          "registered_values": [float(r['registered'] or 0) for r in (exp_rows or [])]}

        # Expiring by agency (queue scope — see above).
        exp_ag_q = f"""
            SELECT c.agency, COALESCE(SUM({qsc.committed('c')}), 0) as total FROM {qsc.table()} c
            WHERE {qsc.where('c')}
              AND {licensewindow.sql_clause('c')}
              AND c.agency IS NOT NULL AND c.agency != ''
              {qsc.exclude_nontech("c")}
            GROUP BY c.agency ORDER BY total DESC, c.agency LIMIT 8
        """
        exp_ag_rows = await PostgresModelAsync.select_safe(exp_ag_q)
        exp_agencies = {"labels": [r['agency'][:40] for r in (exp_ag_rows or [])],
                        "values": [float(r['total'] or 0) for r in (exp_ag_rows or [])]}

        return {"trend": trend, "agencies": agencies, "expiring": expiring_chart, "expiring_agencies": exp_agencies}

    async def _vendors():
        """Who the City buys technology from.

        ⚠⚠ "DIGITAL SHARE" IS GONE, and its removal is the point of this rebuild.
        The column divided a vendor's tagged-digital spend by their TOTAL City
        spend, which made Inter-Con SECURITY SYSTEMS — a physical-guard company —
        rank 5th at "100% digital share". Under a scope that admits a contract
        because the classifier confirmed it is technology, the honest columns are
        the confirmed ones: how many tech contracts, worth how much. A ratio
        against unrelated spend answered no question anyone had.

        ⚠ NO `LEFT JOIN vendors` — 48 names hold more than one row there, which
        listed a vendor twice (measured 183rd in this very table). Ids come from
        vendorids.unique_map.
        """
        v_offset = (max(vendor_page, 1) - 1) * vendor_limit
        # ⚠⚠ RANKED ON COMMITTED MONEY, never on committed + registered amount.
        # `tech_total` used to sum every technology contract's value, a master
        # agreement's CEILING included, so CDW led at "awarded $3,007.0M" on one
        # $3.0B master (MA1-858-20268807651) that is headroom, not money (eval
        # V01, 2026-10-05). The limit is reported beside it, never added.
        sort_col = ('tech_committed' if vendor_sort == 'amount'
                    else ('tech_cnt' if vendor_sort == 'contracts' else 'vendor_name'))
        order_dir = 'DESC' if vendor_order == 'desc' else 'ASC'
        dig = is_digital_expr('c')
        master = contractkind.sql_is_master('c.contract_id')
        # Optional name search (parameterized — $1 used in both the page + count query).
        params = []
        search_clause = ""
        if vendor_q.strip():
            params.append(f"%{vendor_q.strip().lower()}%")
            search_clause = " AND LOWER(c.vendor_name) LIKE $1"
        q = f"""
            SELECT c.vendor_name,
                   COUNT(*) FILTER (WHERE {dig}) AS tech_cnt,
                   COALESCE(SUM({sc.value('c')}) FILTER (WHERE {dig} AND NOT ({master})), 0) AS tech_committed,
                   COALESCE(SUM({sc.value('c')}) FILTER (WHERE {dig} AND ({master})), 0) AS tech_ceiling,
                   COUNT(*) FILTER (WHERE {dig} AND ({master})) AS ceiling_cnt,
                   array_agg(DISTINCT c.agency) FILTER (WHERE {dig}) AS agency_names
            FROM {sc.table()} c
            WHERE {sc.where('c')}{search_clause}
            GROUP BY c.vendor_name
            ORDER BY {sort_col} {order_dir} NULLS LAST, c.vendor_name ASC
            LIMIT {vendor_limit} OFFSET {v_offset}
        """
        rows = await PostgresModelAsync.select_safe(q, params)
        cnt_q = f"SELECT COUNT(DISTINCT c.vendor_name) as c FROM {sc.table()} c WHERE {sc.where('c')}{search_clause}"
        cnt_rows = await PostgresModelAsync.select_safe(cnt_q, params)
        total = cnt_rows[0]['c'] if cnt_rows else 0

        page_names = [r['vendor_name'] for r in (rows or []) if r.get('vendor_name')]
        vendor_ids = await vendorids.unique_map(PostgresModelAsync, logger)
        # ⚠ "Agencies" per vendor counts ORGANISATIONS (audit P11 class): a vendor
        # selling to DCAS under both its spellings sold to one agency, not two.
        ag_ident = await agencyalias.identities(
            PostgresModelAsync, [a for r in (rows or []) for a in (r.get('agency_names') or [])], logger)
        # ⚠ WHAT A VENDOR SELLS, DERIVED — not a hand-written reseller seed. The plan
        # asked for reseller annotations "where curation knows them"; the licence
        # inventory already knows them, and computing it means the annotation cannot
        # go stale. Measured: DELL MARKETING LP resolves to 18 licence families
        # (Microsoft, Red Hat, McAfee, SolarWinds…), which is what makes it visibly a
        # reseller, while American Traffic Solutions resolves to none.
        sells = {}
        if page_names:
            try:
                srows = await PostgresModelAsync.select_safe(f"""
                    SELECT c.vendor_name,
                           coalesce(lf.family, e.license_product) AS family,
                           SUM({sc.value('c')}) AS val
                    FROM {sc.table()} c
                    JOIN digital_contract_enrichment e ON e.contract_id = c.contract_id
                    LEFT JOIN license_family lf ON lf.product_raw = e.license_product
                    WHERE c.vendor_name = ANY($1) AND e.is_license
                      AND coalesce(lf.family, e.license_product, '') <> ''
                    GROUP BY 1, 2
                """, [page_names]) or []
                for r in srows:
                    sells.setdefault(r['vendor_name'], []).append(
                        (r['family'], float(r['val'] or 0)))
            except Exception as exc:  # noqa: BLE001
                logger.info(f"[oce] vendor licence families unavailable: {exc_str(exc)}")

        vendors_out = []
        for r in (rows or []):
            fams = sorted(sells.get(r['vendor_name'], []), key=lambda a: -a[1])
            vendors_out.append({
                'vendor_id': vendor_ids.get(vendorids.key(r['vendor_name'])),
                'vendor_name': r['vendor_name'],
                # ⚠ Named `tech_*`: these count only contracts the classification
                # confirmed, which is the whole claim the page is making.
                'contract_count': r['tech_cnt'],
                # COMMITTED money only (the key's old name is kept for its readers).
                'total_awarded': float(r['tech_committed'] or 0),
                'total_ceiling': float(r['tech_ceiling'] or 0),
                'ceiling_count': r['ceiling_cnt'],
                'agencies': agencyalias.identity_count(ag_ident, r.get('agency_names') or []),
                # ⚠ CAPPED AT 4, WITH THE FULL COUNT BESIDE IT. Dell resolves to 18;
                # printing 18 names in a table cell is not an annotation, and
                # printing 4 without saying "of 18" is the count-before-you-cap
                # defect this codebase has paid for twice.
                'sells': [f for f, _ in fams[:4]],
                'sells_total': len(fams),
            })
        return {"vendors": vendors_out, "total": total, "page": vendor_page,
                "total_pages": (total + vendor_limit - 1) // vendor_limit if total > 0 else 0}

    async def _contracts():
        c_offset = (max(contract_page, 1) - 1) * contract_limit
        # ⚠ The two date keys order by the PARSED date — the columns are MM/DD/YYYY
        # text, and sorting them raw orders by month (contractterm.sql_date).
        # ⚠ `amount` orders by COMMITTED money, the figure the cell prints and the
        # totals sum (it ordered by award_amount: audit C4); a master's registered
        # amount is NULL there, so NULLS LAST puts masters after every committed row
        # in either direction, never among them (audit C3).
        sort_map = {'date': contractterm.sql_date('c.start_date'), 'amount': sc.committed('c'),
                    'vendor': 'c.vendor_name', 'end_date': contractterm.sql_date('c.end_date')}
        sort_col = sort_map.get(contract_sort, sort_map['date'])
        order_dir = 'DESC' if contract_order == 'desc' else 'ASC'
        # Optional keyword search (vendor/title/agency/id) + procurement-method filter.
        params = []
        filt = ""
        if contract_q.strip():
            params.append(f"%{contract_q.strip().lower()}%")
            i = len(params)
            filt += (f" AND (LOWER(c.vendor_name) LIKE ${i} OR LOWER(c.contract_title) LIKE ${i}"
                     f" OR LOWER(c.agency) LIKE ${i} OR LOWER(c.contract_id) LIKE ${i})")
        if contract_method.strip():
            params.append(contract_method.strip())
            filt += f" AND c.procurement_method = ${len(params)}"
        if contract_agency.strip():
            # ⚠ BY ORGANISATION (audit C12): the option is one agency, so the filter
            # matches every string it is published under. DCAS filtered on one
            # spelling listed 340 of its 399 contracts. A value naming no known
            # agency filters on itself, as before.
            names = await PostgresModelAsync.select_safe(
                f"SELECT DISTINCT c.agency AS a FROM {sc.table()} c WHERE {sc.where('c')}") or []
            ident = await agencyalias.identities(
                PostgresModelAsync, [r['a'] for r in names], logger)
            params.append(sorted(agencyalias.spellings_for(ident, contract_agency)))
            filt += f" AND c.agency = ANY(${len(params)}::text[])"
        # ⚠ THE COMPOSITION BAR'S DRILL-DOWN. Resolved through modules/techsegments,
        # never re-derived here: the bar and this filter must be the same definition
        # or a segment's table will not add up to the segment it was reached from.
        # An unknown slug resolves to "" and filters nothing, rather than emptying
        # the table and looking like "no such contracts".
        seg_name = techsegments.resolve_slug(contract_segment, composition_segments)
        if seg_name:
            pred = techsegments.sql_predicate(seg_name, len(params) + 1)
            if pred:
                sql_frag, seg_params = pred
                params.extend(seg_params)
                filt += (" AND EXISTS (SELECT 1 FROM digital_contract_enrichment e "
                         f"WHERE e.contract_id = c.contract_id AND {sql_frag})")
        filt += nondigital_exclude("c")  # digital-relevant contracts only
        # ⚠ NO `LEFT JOIN vendors` — see _vendors. It also made `total` (computed
        # below without the join) disagree with the rows on this very table.
        # ⚠ A LEFT JOIN on the enrichment is safe here and ONLY here because
        # `digital_contract_enrichment` has `PRIMARY KEY (contract_id)` — verified on
        # prod: 36,413 rows, 36,413 distinct ids, 0 duplicates. That is the property
        # the `vendors` join never had, and the reason to state it rather than assume
        # it. It gives each row its composition segment, which replaces a
        # `classification` badge that read the constant "Digital" on every row.
        # ⚠ Rows with NO registered figure sort after every registered one, whatever
        # the key (C5): the newest start dates are contracts still in approval, and
        # 116 "Not registered" rows led the default view.
        q = f"""
            SELECT c.contract_id, c.ctr_id, c.contract_title, c.vendor_name, c.agency,
                   c.procurement_method, c.start_date, c.end_date, c.award_amount, c.current_amount,
                   e.is_license, e.function_category
            FROM {sc.table()} c
            LEFT JOIN digital_contract_enrichment e ON e.contract_id = c.contract_id
            WHERE {sc.where('c')}{filt}
            ORDER BY ({sc.value('c')} IS NULL), {sort_col} {order_dir} NULLS LAST, c.contract_id ASC
            LIMIT {contract_limit} OFFSET {c_offset}
        """
        rows = await PostgresModelAsync.select_safe(q, params)
        # The MATCHES' own money, split the way `stats` splits the whole scope: an
        # registered amount (a master) is never summed with committed money, and
        # "ended" is the same positive test on a usable end_date. Ask Databook's
        # first chat (2026-10-06) answered "how much is Sanitation spending on
        # Microsoft?" with a list: no tool printed a total for a search, and the
        # chat may not add one up. `::float8` before SUM: the columns are `real`.
        ended = licensewindow.sql_ended('c')   # the ONE rule (C9: 3,735 vs 3,706)
        master = f"coalesce({contractkind.sql_is_master('c.contract_id')}, false)"
        money = f"({sc.value('c')})::float8"
        cnt_q = (f"SELECT COUNT(*) as c, "
                 f"COUNT(*) FILTER (WHERE NOT {master}) as n_committed, "
                 f"COUNT(*) FILTER (WHERE NOT {master} AND {ended}) as n_committed_ended, "
                 f"COALESCE(SUM({money}) FILTER (WHERE NOT {master}), 0) as committed_total, "
                 f"COALESCE(SUM({money}) FILTER (WHERE NOT {master} AND NOT {ended}), 0) as committed_running, "
                 f"COUNT(*) FILTER (WHERE {master}) as n_masters, "
                 f"COALESCE(SUM({money}) FILTER (WHERE {master}), 0) as ceiling_total "
                 f"FROM {sc.table()} c WHERE {sc.where('c')}{filt}")
        cnt_rows = await PostgresModelAsync.select_safe(cnt_q, params)
        cr = cnt_rows[0] if cnt_rows else {}
        total = cr.get('c') or 0
        match_totals = {
            "committed_count": int(cr.get('n_committed') or 0),
            "committed_ended_count": int(cr.get('n_committed_ended') or 0),
            "committed_total": float(cr.get('committed_total') or 0),
            "committed_running_total": float(cr.get('committed_running') or 0),
            "master_count": int(cr.get('n_masters') or 0),
            "ceiling_total": float(cr.get('ceiling_total') or 0),
        }
        vendor_ids = await vendorids.unique_map(PostgresModelAsync, logger)
        contracts_out = []
        for r in (rows or []):
            contracts_out.append({
                'contract_id': r['contract_id'], 'ctr_id': r.get('ctr_id'),
                'contract_title': _ascii(r.get('contract_title', '')),
                'vendor_id': vendor_ids.get(vendorids.key(r.get('vendor_name'))),
                'vendor_name': r['vendor_name'],
                'agency': r['agency'], 'procurement_method': r.get('procurement_method', ''),
                'start_date': r['start_date'], 'end_date': r['end_date'],
                # ⚠ None, never 0, when PASSPort has no award on record: a base-less
                # contract (no base row in the file) or one with no REGISTERED row
                # (#607: unregistered money is not committed). `value_recorded` says
                # whether any registered figure exists; a table prints "Not
                # registered" rather than "$0" (OTI's tab showed 67 such $0 rows).
                'award_amount': float(r['award_amount']) if r.get('award_amount') is not None else None,
                'current_amount': float(r['current_amount']) if r.get('current_amount') is not None else None,
                'value_recorded': r.get('award_amount') is not None or r.get('current_amount') is not None,
                # Which composition segment this row is in — resolved through the
                # same module as the bar, so a row can never show a segment the bar
                # would have counted elsewhere.
                'segment': techsegments.segment_of(r.get('is_license'),
                                                   r.get('function_category')),
                'is_license': bool(r.get('is_license')),
                # A master's figure is a registered amount, never committed money.
                'amount_kind': 'ceiling' if contractkind.is_master(r['contract_id']) else 'committed',
                'ended': licensewindow.is_ended(r.get('end_date'), date.today().isoformat(),
                                               r.get('pending_end_date')),
            })
        return {"contracts": contracts_out, "total": total, "page": contract_page,
                "match_totals": match_totals,
                "total_pages": (total + contract_limit - 1) // contract_limit if total > 0 else 0,
                # What the table is currently scoped to, so the page can show a
                # clearable chip instead of silently displaying a subset.
                "segment": seg_name, "segment_slug": techsegments.slug(seg_name) if seg_name else ""}

    async def _expiring():
        """Renewal Review Queue: every digital contract expiring before the shared
        horizon, enriched with review flags + City Record links, filtered/sorted/paged.

        The full set is small (≤~800 rows), so we pull it once and do flag
        computation, filtering, summary aggregation and pagination in Python —
        this keeps the transparent flags and the flag-based filter consistent
        with the summary counts, and needs only one row scan + two crol lookups.

        ⚠ SCOPED BY `qsc`, NOT `sc`. This page is on the derived scope
        (classification-confirmed technology, one row per contract) ahead of the
        Overview rebuild; see modules/digitalscope.QUEUE_MODE_ENV.
        """
        # 1. Full set: all digital contracts expiring between today and the horizon.
        # ⚠⚠ NO `LEFT JOIN vendors`. It used to resolve the supplier id here, and
        # 48 vendor names hold more than one row in that table, so the join
        # DUPLICATED a contract — CT1-017-20248805602 (Absorb Software LMS, two
        # supplier ids) is why this page reported 243 expiring licences where the
        # Licenses page reported 242. Ids now come from vendorids.unique_map below,
        # which cannot duplicate a row and refuses to guess between two companies.
        base_q = f"""
            SELECT c.contract_id, c.ctr_id, c.epin, c.normalized_contract_id, c.contract_title,
                   c.vendor_name, c.agency, c.procurement_method, c.program, c.industry,
                   c.start_date, c.end_date, c.award_amount, c.current_amount, c.pending_end_date,
                   ({licensewindow.sql_renewal_pending('c')}) AS renewal_pending,
                   (TO_DATE(c.end_date, 'MM/DD/YYYY') - CURRENT_DATE) AS days_to_expiry,
                   CASE WHEN LENGTH(c.start_date) = 10
                        THEN (CURRENT_DATE - TO_DATE(c.start_date, 'MM/DD/YYYY')) END AS days_since_start,
                   substr(c.end_date, 7, 4) AS exp_year,
                   substr(c.start_date, 7, 4) AS start_year
            FROM {qsc.table()} c
            WHERE {qsc.where('c')}
              AND {licensewindow.sql_clause('c')}
            ORDER BY TO_DATE(c.end_date, 'MM/DD/YYYY') ASC, c.contract_id ASC
        """
        # ⚠ `c.contract_id` is a TIEBREAK, not decoration. 693 contracts share ~500
        # distinct end dates, so ordering on the date alone left tied rows in
        # whatever order the plan produced — and removing the vendors join changed
        # the plan, which is how a deep-diff of this payload turned up two rows
        # simply swapped. On a paginated table an unstable order can show one row
        # twice and hide another across two page loads.
        rows = await PostgresModelAsync.select_safe(base_q) or []
        vendor_ids = await vendorids.unique_map(PostgresModelAsync, logger)

        # 2. A SUCCESSOR ON RECORD: a registered contract with the same vendor and
        #    agency that starts no earlier and ends later. Stated in the dossier,
        #    never a flag (owner, 2026-09-24): it replaced "No open solicitation",
        #    which searched the old PIN and so could almost never clear. Measured
        #    on prod: 172 of 634 have one ($742.4M). ⚠ A successor with a
        #    DIFFERENT vendor cannot be matched reliably, so "none on record"
        #    means none with this vendor, and the dossier says exactly that.
        successors = {}
        if rows:
            try:
                sd = contractterm.sql_date
                m = await PostgresModelAsync.select_safe(
                    f"""SELECT DISTINCT ON (q.cid) q.cid, c.contract_id, c.ctr_id, c.end_date
                        FROM unnest($1::text[], $2::text[], $3::text[], $4::text[], $5::text[])
                             AS q(cid, vendor, agency, sdate, edate)
                        JOIN contracts c ON c.vendor_name = q.vendor AND c.agency = q.agency
                         AND c.contract_id IS DISTINCT FROM q.cid
                         AND {sd('c.end_date')} > {sd('q.edate')}
                         AND {sd('c.start_date')} >= {sd('q.sdate')}
                        ORDER BY q.cid, {sd('c.end_date')} DESC""",
                    [[r['contract_id'] for r in rows], [r.get('vendor_name') or '' for r in rows],
                     [r.get('agency') or '' for r in rows], [r.get('start_date') or '' for r in rows],
                     [r.get('end_date') or '' for r in rows]])
                successors = {x['cid']: {'contract_id': x['contract_id'], 'ctr_id': x.get('ctr_id'),
                                         'end_date': x.get('end_date') or ''} for x in (m or [])}
            except Exception as exc:  # noqa: BLE001
                # A dossier line degrades; nothing is flagged on it, so a WARNING.
                logger.warning(f"[oce] expiring successor lookup failed: {exc_str(exc)}")

        # 2b. Vendor footprint across ALL digital contracts (lock-in signal).
        # ⚠ Measured over the QUEUE's universe. Both this and 2c genuinely weaken
        # as the universe widens (lock-in 357 -> 301, renewal chain 391 -> 367):
        # a vendor's concentration is a share of the technology the City buys, so a
        # truer denominator means fewer vendors look concentrated. That is the
        # flags becoming more honest, not fewer problems existing.
        vendor_stats = {}
        try:
            vrows = await PostgresModelAsync.select_safe(
                # ⚠ `total` drives a PUBLISHED claim about a named vendor — the
                # lock-in flag reads "this vendor holds $189M total citywide" —
                # so it must not silently include ceilings the vendor has never
                # been paid against. Split here rather than at the flag, because
                # the flag's THRESHOLD is what the split changes: a vendor whose
                # book is mostly master ceilings should not trip a concentration
                # test on money nobody has spent. `sql_is_master` is the same
                # rule as `contractkind.is_master`, guard-pinned to agree.
                f"""SELECT c.vendor_name, COUNT(*) AS cnt, COUNT(DISTINCT c.agency) AS agencies,
                           COALESCE(SUM({qsc.value('c')}) FILTER (
                               WHERE NOT ({contractkind.sql_is_master('c.contract_id')})),0)
                             AS committed_total,
                           COALESCE(SUM({qsc.value('c')}) FILTER (
                               WHERE {contractkind.sql_is_master('c.contract_id')}),0)
                             AS ceiling_total
                    FROM {qsc.table()} c WHERE {qsc.where('c')}
                    GROUP BY c.vendor_name""")
            vendor_stats = {r['vendor_name']: r for r in (vrows or [])}
        except Exception as exc:  # noqa: BLE001
            # ALERTS: queue-wide signal: every row silently loses its lock-in flag.
            logger.error(f"[oce] vendor concentration lookup failed: {exc}")

        # 2c. Vendor+agency relationship (renewal-chain signal).
        va_stats = {}
        try:
            varows = await PostgresModelAsync.select_safe(
                f"""SELECT c.vendor_name, c.agency, COUNT(*) AS cnt,
                           MIN(substr(c.start_date, 7, 4)) AS since,
                           -- Committed money and the count it covers, from ONE set (audit
                           -- H7): the flag prints "$XM committed" beside a count.
                           COUNT(*) FILTER (WHERE NOT {contractkind.sql_is_master('c.contract_id')}) AS committed_cnt,
                           COALESCE(SUM({qsc.committed('c')}),0) AS total
                    FROM {qsc.table()} c WHERE {qsc.where('c')}
                      AND c.agency IS NOT NULL AND c.agency <> ''
                    GROUP BY c.vendor_name, c.agency""")
            va_stats = {(r['vendor_name'], r['agency']): r for r in (varows or [])}
        except Exception as exc:  # noqa: BLE001
            # ALERTS: queue-wide signal: every row silently loses its renewal-chain flag.
            logger.error(f"[oce] vendor+agency lookup failed: {exc}")

        # 2d. Checkbook spend per contract (cached daily; best-effort).
        spend_map = await _get_digital_spend_map(sc, qsc)

        # 2e. AI enrichment (build-vs-buy, license, function category, tech flag).
        enr_map = {}
        try:
            cids = [r['contract_id'] for r in rows if r.get('contract_id')]
            if cids:
                erows = await PostgresModelAsync.select_safe(
                    """SELECT contract_id, tech_relevant, is_license, license_product,
                              license_purpose, function_category, build_vs_buy, rationale
                       FROM digital_contract_enrichment WHERE contract_id = ANY($1)""", [cids])
                enr_map = {e['contract_id']: e for e in (erows or [])}
        except Exception as exc:  # noqa: BLE001
            # ALERTS: EVERY AI flag on the page. Sentry runs only where that table exists, so firing here means broken, not fresh.
            logger.error(f"[oce] enrichment lookup failed (table missing?): {exc}")

        # 2f. Product -> family (+ slug, + is_generic), for the Licenses page's deep
        # links. ⚠ SEPARATELY guarded on purpose. Folding this join into the query
        # above would mean a missing license_family table takes the whole `try` with
        # it and silently disables EVERY AI flag on this page -- a much larger
        # failure than losing one filter. Absent table => family falls back to
        # the raw product, and the page is merely ungrouped and unlinked.
        # ⚠ The SLUG is what makes a licence row link to its family page. Linking by
        # display name would break the moment a curated merge renamed a family;
        # licenses.py resolves /family/{slug} by slug for exactly that reason.
        family_map = {}
        try:
            frows = await PostgresModelAsync.select_safe(
                "SELECT product_raw, family, slug, is_generic, product_line FROM license_family")
            family_map = {f['product_raw']: f for f in (frows or [])}
        except Exception as exc:  # noqa: BLE001
            logger.info(f"[oce] license_family unavailable, using raw products: {exc_str(exc)}")

        # 2g. Purchase class, resolved through modules/licenseclass at PRODUCT grain
        # with a FAMILY fallback -- the SAME resolver the Licenses page uses, so the
        # two pages cannot disagree about what kind of purchase a contract is.
        # ⚠ Separately guarded, same reasoning as 2f: absent tables mean no class,
        # which restores the pre-gate behaviour (every row asked the build-your-own
        # question) rather than emptying the queue.
        fam_classes, prod_classes = {}, {}
        try:
            crows = await PostgresModelAsync.select_safe(
                "SELECT family, class, lever, why, tier FROM license_family_class")
            fam_classes = {c['family']: dict(c) for c in (crows or [])}
        except Exception as exc:  # noqa: BLE001
            logger.info(f"[oce] license_family_class unavailable: {exc_str(exc)}")
        try:
            prows = await PostgresModelAsync.select_safe(
                "SELECT product_norm, class, lever, why, tier FROM license_product_class")
            prod_classes = {p['product_norm']: dict(p) for p in (prows or [])}
        except Exception as exc:  # noqa: BLE001
            logger.info(f"[oce] license_product_class unavailable: {exc_str(exc)}")

        # 3. Enrich each row with flags + tidy fields.
        enriched = []
        for r in rows:
            epin = (r.get('epin') or '').strip()
            days = r.get('days_to_expiry')
            days = int(days) if days is not None else None
            dss = r.get('days_since_start')
            dss = int(dss) if dss is not None else None
            ncid = (r.get('normalized_contract_id') or '').upper()
            spent = spend_map.get(ncid) if ncid else None
            award_amt = float(r.get('award_amount') or 0)
            enr = enr_map.get(r['contract_id']) or {}
            product = enr.get('license_product') or ''
            fam_row = family_map.get(product) or {}
            family = fam_row.get('family') or product
            # ⚠ Resolved for EVERY row, licence or not: a non-licence contract has
            # no family, so resolve() returns an empty class and the row keeps the
            # unclassified behaviour. That is the intended asymmetry — the gate
            # exists to stop asking "could we build this?" of hosting and support,
            # not to stop asking it of a website-development service.
            pclass = licenseclass.resolve(product, family, prod_classes, fam_classes,
                                          line=fam_row.get('product_line'))
            flags = _review_flags(r, days, vendor_stats.get(r['vendor_name']),
                                   va_stats.get((r['vendor_name'], r.get('agency'))), spent, dss, enr,
                                   pclass)
            enriched.append({
                'contract_id': r['contract_id'], 'ctr_id': r.get('ctr_id'), 'epin': epin,
                'contract_title': _ascii(r.get('contract_title', '')),
                'vendor_id': vendor_ids.get(vendorids.key(r.get('vendor_name'))),
                'vendor_name': r['vendor_name'],
                'agency': r.get('agency', ''), 'procurement_method': r.get('procurement_method', ''),
                'program': r.get('program', ''), 'industry': r.get('industry', ''),
                'start_date': r.get('start_date'), 'end_date': r.get('end_date'),
                'days_to_expiry': days, 'exp_year': r.get('exp_year'),
                # RENEWAL PENDING (owner, 2026-10-05): the registered term has ended,
                # or there is none, and an amendment in approval would run it to
                # `pending_end_date`. Kept in the queue, marked, never dropped.
                'renewal_pending': bool(r.get('renewal_pending')),
                'pending_end_date': r.get('pending_end_date'),
                'award_amount': award_amt,
                'current_amount': float(r.get('current_amount') or 0),
                # ⚠⚠ THE SECTION'S MONEY RULE, byte-for-byte: `coalesce(current,
                # award)` (digitalscope.value_sql). The summary sums THIS, not
                # award_amount — summing the award made the queue read $1,990.8M
                # while the renewal calendar, over the SAME 634 contracts, read
                # $2,107.4M. One set, two totals, twenty inches apart.
                'value': (float(r['current_amount']) if r.get('current_amount') is not None
                          else award_amt),
                # False when PASSPort holds no REGISTERED amount for this contract
                # (owner, 2026-10-05: totals stay with the registered number). `value`
                # is then 0 for the sums; a page or tool says "not registered".
                'value_recorded': r.get('current_amount') is not None or r.get('award_amount') is not None,
                'spent': spent,
                'utilization': (spent / award_amt) if (spent is not None and award_amt > 0) else None,
                # None when no later contract with this vendor and agency is
                # registered — see the successor lookup above.
                'successor': successors.get(r['contract_id']),
                'tech_relevant': enr.get('tech_relevant'),
                'is_license': enr.get('is_license'),
                'license_product': _ascii(product),
                'license_family': _ascii(family),
                # ⚠ Empty for a generic family ("Various", "Unknown"): those are not
                # products, so their family page would tell a reader nothing and the
                # Licenses page itself refuses to rank them. No slug => no link.
                'license_family_slug': ('' if fam_row.get('is_generic')
                                        else (fam_row.get('slug') or '')),
                'license_purpose': _ascii(enr.get('license_purpose') or ''),
                'function_category': _ascii(enr.get('function_category') or ''),
                'build_vs_buy': enr.get('build_vs_buy') or '',
                'ai_rationale': _ascii(enr.get('rationale') or ''),
                # The purchase class, so the page can show which question this
                # contract deserves instead of assuming it is the substitution one.
                'purchase_class': pclass.get('class') or '',
                'purchase_class_lever': pclass.get('lever') or '',
                'purchase_class_source': pclass.get('source') or '',
                'purchase_class_tier': pclass.get('tier') or '',
                'flags': flags, 'flag_keys': [f['key'] for f in flags],
                # ⚠ Whether this row's money is COMMITTED or a CEILING to buy
                # against. A master agreement carries no payments under its own
                # id — measured 0 of 57 on this queue, against 88% of ordinary
                # contracts — so a $50.0M master rendered like a $50.0M contract
                # reads as spend about to renew. Served per row so the page can
                # label it rather than re-deriving the rule in Blade.
                'amount_kind': 'ceiling' if contractkind.is_master(
                    r['contract_id']) else 'committed',
                'contract_kind': contractkind.kind(r['contract_id']),
                # ⚠ `classification` REMOVED (#247). It came from vendor_tags, which the
                # derived scope does not read — so after the flip it returned the
                # constant 'Digital' for every row: a key that looks like data and says
                # nothing. Nothing rendered it (checked across the views, the public API
                # and the MCP server), and a payload deep-diff against prod showed these
                # 17 rows as the ONLY difference in the queue, which is how it surfaced.
            })

        # 4. Filter options derived from the full set (so the dropdowns are stable).
        # ⚠ The agency filter is by ORGANISATION (audit C12): an option, or any one
        # spelling (the agency tab links here with its first), selects every string
        # the organisation is published under.
        q_ident = await agencyalias.identities(
            PostgresModelAsync, [e['agency'] for e in enriched], logger)
        q_agencies = agencyalias.spellings_for(q_ident, expiring_agency) if expiring_agency else set()
        options = {
            'years': sorted({e['exp_year'] for e in enriched if e['exp_year']}),
            'agencies': sorted({e['agency'] for e in enriched if e['agency']}),
            'agency_options': agencyalias.options(q_ident),
            'methods': sorted({e['procurement_method'] for e in enriched if e['procurement_method']}),
            'categories': sorted({e['function_category'] for e in enriched
                                  if e['function_category'] and e['function_category'] != 'Non-tech'}),
        }

        # Likely-non-tech contracts (AI tech_relevant=False) are excluded by default.
        # ⚠⚠ THIS IS A TAG-SCOPE DEVICE AND IT IS RETIRED ON THE DERIVED SCOPE.
        # Under the vendor-name tag, "digital" admitted pest control and ship repair,
        # so the page had to hide 105 confirmed non-tech contracts and disclose that
        # it was hiding them. The derived scope is a POSITIVE condition — a contract
        # is here because the classification confirmed it is technology — so nothing
        # can be admitted and then hidden, and `nontech_excluded` is 0 by
        # construction. Kept computed rather than deleted so the number stays
        # MEASURED: if it is ever non-zero on the derived scope, that is a defect in
        # the scope, not a filter to re-expose.
        # ⚠ `expiring_shownontech` is therefore inert on the derived scope. The UI
        # control is gone; the parameter is still accepted so an old bookmark or the
        # Overview's forwarded query string cannot 422.
        nontech_total = sum(1 for e in enriched if e['tech_relevant'] is False)
        show_nontech = expiring_shownontech in ('1', 'true', 'yes')

        # 5. Apply triage filters.
        def _keep(e):
            if not show_nontech and e['tech_relevant'] is False: return False
            # The by-year chart's "Renewal pending" bar links here with its label as
            # the year: it selects the renewal-pending rows, which have no year.
            if expiring_year == licensewindow.RENEWAL_PENDING_LABEL:
                if not e.get('renewal_pending'): return False
            elif expiring_year and e['exp_year'] != expiring_year: return False
            if expiring_agency and e['agency'] not in q_agencies: return False
            if expiring_method and e['procurement_method'] != expiring_method: return False
            if expiring_min and e['award_amount'] < expiring_min: return False
            if expiring_flag and expiring_flag not in RETIRED_REVIEW_FLAGS \
                    and expiring_flag not in e['flag_keys']: return False
            if expiring_category and e['function_category'] != expiring_category: return False
            if expiring_buildbuy and e['build_vs_buy'] != expiring_buildbuy: return False
            if expiring_license in ('1', 'true', 'yes') and not e['is_license']: return False
            # Matches a FAMILY or a raw product name, so a Licenses-page link
            # works whether or not the family mapping table is present.
            if expiring_product and expiring_product not in (
                    e['license_family'], e['license_product']): return False
            return True
        filtered = [e for e in enriched if _keep(e)]

        # 6. Summary over the filtered set (drives the headline strip).
        # ⚠⚠ COMMITTED MONEY AND CEILINGS ARE NOT THE SAME NUMBER, so the summary
        # reports both and never only their sum. 57 of these rows are master
        # agreements carrying $1,623.9M of ceiling that no agency has drawn
        # against — 0% of masters have a payment under their own id, against 88%
        # of ordinary contracts. See modules/contractkind. `total_value` is kept
        # (it is what the existing tile renders and consumers read) but is now
        # accompanied by the split, so a page can stop captioning it as spend.
        _committed, _ceiling, _n_committed, _n_ceiling = contractkind.split_amounts(
            filtered, amount=lambda e: e['value'])
        # ⚠ Software licences, split the same way (2026-10-06). This was ONE figure,
        # `licenses_value`, summed over every licence row, master agreements included:
        # $699.2M on prod, of which $192.1M was 9 masters' REGISTERED AMOUNT added to
        # $507.1M of committed money, rendered on the queue pages and printed by two
        # MCP tools. Current-else-award is the Licenses page's money rule, so the
        # committed part matches that page's `expiring_committed` figure for figure.
        _lic = [e for e in filtered if e['is_license']]
        _lic_committed, _lic_ceiling, _n_lic_committed, _n_lic_ceiling = contractkind.split_amounts(
            _lic, amount=lambda e: e['current_amount'] or e['award_amount'])
        summary = {
            'count': len(filtered),
            'total_value': sum(e['value'] for e in filtered),
            'committed_value': _committed,
            'ceiling_value': _ceiling,
            'committed_count': _n_committed,
            'ceiling_count': _n_ceiling,
            'build_your_own': sum(1 for e in filtered if 'build_your_own' in e['flag_keys']),
            # Rows where the substitution question was withdrawn because the
            # purchase class implies a different lever. See CLASS_LEVER_LABELS.
            'class_lever': sum(1 for e in filtered if 'class_lever' in e['flag_keys']),
            'non_competitive': sum(1 for e in filtered if 'non_competitive' in e['flag_keys']),
            'scope_growth': sum(1 for e in filtered if 'scope_growth' in e['flag_keys']),
            'high_value_near_term': sum(1 for e in filtered if 'high_value_near_term' in e['flag_keys']),
            'vendor_lock_in': sum(1 for e in filtered if 'vendor_lock_in' in e['flag_keys']),
            'underused': sum(1 for e in filtered if 'underused' in e['flag_keys']),
            'renewal_chain': sum(1 for e in filtered if 'renewal_chain' in e['flag_keys']),
            'licenses': len(_lic),
            # Committed money and the masters' registered amount, apart: never one total.
            'licenses_committed': _lic_committed, 'licenses_committed_count': _n_lic_committed,
            'licenses_ceiling': _lic_ceiling, 'licenses_ceiling_count': _n_lic_ceiling,
            'nontech_excluded': 0 if show_nontech else nontech_total,
        }
        # 6b. The same filtered set, by agency and by vendor (2026-10-02: the civic-AI
        # test set asked "which agency / vendor has the most contracts in the queue"
        # and no consumer could answer). One owner: computed HERE, over the rows the
        # summary above counts, with the same committed/limit split.
        summary.update(await queuebreakdown.breakdowns(filtered, PostgresModelAsync, logger))

        # 7. Sort. 'priority' = most flags first (then value); else date / amount.
        rev = (expiring_order == 'desc')
        if expiring_sort == 'amount':
            filtered.sort(key=lambda e: e['award_amount'], reverse=rev)
        elif expiring_sort == 'priority':
            filtered.sort(key=lambda e: (len(e['flags']), e['award_amount']), reverse=True)
        else:  # date
            filtered.sort(key=lambda e: (e['days_to_expiry'] is None, e['days_to_expiry'] or 0), reverse=rev)

        # 8. Paginate.
        total = len(filtered)
        e_offset = (max(expiring_page, 1) - 1) * expiring_limit
        page_rows = filtered[e_offset:e_offset + expiring_limit]

        # 9. Attach City Record notice details for the visible page only.
        page_epins = list({e['epin'] for e in page_rows if e['epin'] and len(e['epin']) >= 6})
        notices_by_epin: Dict[str, list] = {}
        if page_epins:
            try:
                nrows = await PostgresModelAsync.select_safe(
                    """
                    SELECT trim("PIN") AS pin, "ShortTitle" AS title,
                           "TypeOfNoticeDescription" AS type, "StartDate" AS date, "RequestID" AS rid
                    FROM crol WHERE trim("PIN") = ANY($1)
                    ORDER BY start_date_parsed DESC NULLS LAST
                    """,
                    [page_epins])
                for n in (nrows or []):
                    notices_by_epin.setdefault(n['pin'], []).append({
                        'title': _ascii(n.get('title') or 'Notice'),
                        'type': _ascii(n.get('type') or ''),
                        'date': (n.get('date') or '')[:10],
                        'url': f"https://a856-cityrecord.nyc.gov/RequestDetail/{n['rid']}",
                    })
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[oce] expiring notices lookup failed: {exc}")
        for e in page_rows:
            e['notices'] = notices_by_epin.get(e['epin'], [])[:5]

        return {"contracts": page_rows, "total": total, "page": expiring_page,
                "total_pages": (total + expiring_limit - 1) // expiring_limit if total > 0 else 0,
                "summary": summary, "options": options,
                # ⚠ The page states which scope it is on, from the payload, never
                # from copy. While the Overview and the queue run in different
                # scopes, a reader comparing two pages must be able to see that.
                "scope": {"mode": qsc.mode,
                          "positive": qsc.mode == "derived",
                          "horizon": licensewindow.HORIZON,
                          "one_row_per_contract": qsc.mode == "derived"}}

    async def _pipeline():
        """Citywide vehicles that have not reached registration — the section-level
        blind spot, and this page is its canonical home (the Licenses page points
        here rather than computing a second, narrower figure).

        ⚠ Scoped by the DERIVED tech vendor set, computed in SQL from the same
        predicate the page displays — never from the old vendor-name tag, which
        admits janitorial services and ship repair onto a technology page.
        ⚠ The literal table name is deliberately not written here: the ban guard in
        test_digitalscope.py strips `#` comments but cannot strip docstrings, because
        triple-quoted strings are also where SQL lives. Wording around it keeps the
        guard maximally strict, which is the right trade.
        ⚠ Tag mode returns the block empty rather than a tag-scoped version: the
        whole point of the move is one figure for the section.
        """
        if sc.mode != "derived":
            return {"rows": [], "count": 0, "ceiling": 0.0, "masters": 0,
                    "floor": pipelinevehicles.DISPLAY_FLOOR, "vendors": 0,
                    "unavailable_reason": f"scope is '{sc.mode}'"}
        try:
            vrows = await PostgresModelAsync.select_safe(
                f"""SELECT DISTINCT c.vendor_name FROM {sc.table()} c
                    WHERE {sc.where('c')} AND coalesce(c.vendor_name, '') <> ''""") or []
        except Exception as exc:  # noqa: BLE001
            # ALERTS: the whole pipeline block returns an empty shell that reads as "no vehicles".
            logger.error(f"[oce] pipeline vendor set unavailable: {exc_str(exc)}")
            return {"rows": [], "count": 0, "ceiling": 0.0, "masters": 0,
                    "floor": pipelinevehicles.DISPLAY_FLOOR, "vendors": 0}
        return await pipelinevehicles.load(
            PostgresModelAsync, [r["vendor_name"] for r in vrows], logger)

    async def _calendar():
        """Renewal calendar for the WHOLE technology universe — Phase 2 of the
        reorg. Its ONE home is the Contracts page.

        ⚠⚠ IT REPLACES A LICENCE-ONLY CALENDAR, AND THE SCOPE IS THE POINT. The
        Licenses page computed this over ~1,600 licence contracts; the section's
        universe is ~4,400. Two calendars answering "what renews when?" with
        different denominators is the two-expiring-figures defect this section
        spent a week removing, so the licence one becomes a filtered link here.

        ⚠ Mirrors licenses._by_year's proven shape rather than inventing one, and
        for the same reasons: rows with no parseable end date are reported as
        `no_end_date` and contracts that already ended as `ended`, both as their
        own numbers. Dropping either in silence is how a calendar summing to 262
        came to sit under a tile reading 948. Years + ended + no_end_date must
        equal the contract count — a guard pins it, so a future filter cannot
        quietly drop rows into a gap.

        ⚠ `end_date` is TEXT in MM/DD/YYYY. The year is taken with right(...,4)
        and validated, never parsed with to_date(), which throws on the malformed
        values this column carries.
        """
        try:
            rows = await PostgresModelAsync.select_safe(f"""
                SELECT c.end_date,
                       {sc.value('c')} AS value,
                       ({contractkind.sql_is_master('c.contract_id')}) AS is_ceiling,
                       ({licensewindow.sql_clause('c')}) AS in_queue_window,
                       ({licensewindow.sql_renewal_pending('c')}) AS renewal_pending,
                       ({licensewindow.sql_ended('c')}) AS ended
                FROM {sc.table()} c
                WHERE {sc.where('c')}{sc.exclude_nontech('c')}
            """) or []
        except Exception as exc:  # noqa: BLE001
            # ALERTS: a missing calendar reads as "nothing renews", which is worse
            # than an error — the page's whole subject is what renews when.
            logger.error(f"[oce] renewal calendar unavailable: {exc_str(exc)}")
            return {"available": False, "years": [], "no_end_date": 0,
                    "ended": {"contracts": 0, "value": 0.0},
                    "renewal_pending": {"contracts": 0, "committed": 0.0, "ceiling": 0.0},
                    "total_contracts": 0}

        acc, missing = {}, 0
        ended_c, ended_v = 0, 0.0
        queue_c, queue_v, queue_ceil = 0, 0.0, 0.0
        pend = {"contracts": 0, "committed": 0.0, "ceiling": 0.0}
        for r in rows:
            ed = str(r.get("end_date") or "").strip()
            y = ed[-4:] if len(ed) == 10 and ed[-4:].isdigit() else ""
            val = float(r.get("value") or 0)
            # ⚠ RENEWAL PENDING is its own bucket (owner, 2026-10-05): its registered
            # term has ended or is unknown, so it is neither a future year nor
            # "ended", and it IS in the queue. Counted into the queue-window total
            # here, or the calendar's total and the queue's headline split.
            if r.get("renewal_pending"):
                key = "ceiling" if r.get("is_ceiling") else "committed"
                pend["contracts"] += 1
                pend[key] += val
                queue_c += 1
                if r.get("is_ceiling"):
                    queue_ceil += val
                else:
                    queue_v += val
                continue
            # ⚠ ENDED vs FUTURE IS A FULL-DATE TEST, NOT A YEAR TEST, and it is the
            # ONE rule (licensewindow.sql_ended) that `stats` counts with too, so the
            # tile and this calendar state one figure (C9: 3,735 vs 3,706 when the
            # tile counted renewal-pending contracts as ended). Tested BEFORE the
            # year check, so a row the rule calls ended is ended here as well.
            if r.get("ended"):
                ended_c += 1
                ended_v += val   # ended: blending is harmless, nothing renews
                continue
            if not y or not ("1900" < y < "2100"):
                missing += 1
                continue
            a = acc.setdefault(y, {"year": y, "contracts": 0,
                                   "committed": 0.0, "ceiling": 0.0, "in_queue": 0})
            a["contracts"] += 1
            # ⚠⚠ COMMITTED MONEY AND CEILINGS ARE NOT THE SAME NUMBER and must
            # never share a column (#261). A master agreement's figure is the most
            # that MAY be bought against it — 0% of masters carry a payment under
            # their own id — so blending them produced a calendar reading $3,802M
            # against the queue's $3,637.6M for the SAME 690 contracts. Two
            # figures for one thing, which is the defect this whole reorg is
            # organised around, shipped by me in Phase 2.
            if r.get("is_ceiling"):
                a["ceiling"] += val
            else:
                a["committed"] += val
            if r.get("in_queue_window"):
                a["in_queue"] += 1
                queue_c += 1
                if r.get("is_ceiling"):
                    queue_ceil += val
                else:
                    queue_v += val
        years = sorted(acc.values(), key=lambda a: a["year"])
        return {
            "available": True,
            "years": years,
            "no_end_date": missing,
            "ended": {"contracts": ended_c, "value": ended_v},
            "renewal_pending": pend,
            # The denominator the four buckets must add up to, served so the page
            # can state it rather than a reader assuming the table is everything.
            "total_contracts": sum(a["contracts"] for a in years) + missing + ended_c + pend["contracts"],
            # ⚠ The queue's own window, counted with licensewindow.sql_clause —
            # the SAME predicate the queue itself uses, so the calendar's
            # "renews before the horizon" total and the queue's headline are one
            # figure by construction rather than two that happen to agree.
            "in_queue_window": {"contracts": queue_c, "committed": queue_v,
                                "ceiling": queue_ceil},
            "horizon": licensewindow.HORIZON,
        }

    async def _contract_options():
        """Distinct procurement methods and agencies across all digital contracts —
        feeds the contracts index's Method and Agency dropdowns.

        ⚠ `agencies` stays the PUBLISHED strings: `_ds_agency_spellings` reads it to
        slice an agency tab, and needs every spelling. The DROPDOWN reads
        `agency_options`, one per organisation (agencyalias.options), and the filter
        expands an option to all of its spellings (audit C12: DCAS was listed twice
        and either entry showed part of its contracts).
        """
        rows = await PostgresModelAsync.select_safe(
            f"""SELECT DISTINCT c.procurement_method AS m FROM {sc.table()} c
                WHERE {sc.where('c')}
                  AND c.procurement_method IS NOT NULL AND c.procurement_method <> ''
                ORDER BY 1""")
        ag = await PostgresModelAsync.select_safe(
            f"""SELECT DISTINCT c.agency AS a FROM {sc.table()} c
                WHERE {sc.where('c')}
                  AND c.agency IS NOT NULL AND c.agency <> ''
                ORDER BY 1""")
        names = [r['a'] for r in (ag or [])]
        ident = await agencyalias.identities(PostgresModelAsync, names, logger)
        return {"methods": [r['m'] for r in (rows or [])],
                "agencies": names,
                "agency_options": agencyalias.options(ident)}

    async def _vendor_methods():
        """Vendors classified by the procurement route that carries most of
        their value — sized by HOW MANY VENDORS, not by their money.

        ⚠⚠ THE TWO READINGS GIVE DIFFERENT CHARTS AND THE OWNER CHOSE THIS ONE.
        By vendor COUNT the head is `MWBE Non Competitive Small Purchase` (242
        vendors); by the value those vendors hold it is `Renewal` ($2,672.3M)
        with MWBE sixth at $467.6M. This answers *how do most vendors get in*,
        which is not *where does the money go* — so the wedge is a vendor count
        and `value` rides along, labelled, for a consumer that wants the other
        question. The page never adds the two.

        ⚠ PARAM-INDEPENDENT, which is what lets it live in the shared cache: it
        is the whole universe every time, with no filter reaching it. Pinned by
        api/tests/test_digital_reform_shared_blocks.py.

        ⚠ "Dominant" is by VALUE within the vendor, deliberately, even though the
        wedge counts vendors: a vendor's biggest route is the one that describes
        the relationship. Counting its contracts instead would let a hundred
        small-purchase orders outvote the agreement that is the relationship.
        ⚠ An unrecorded method is its OWN bucket, never folded into a real route
        — "we do not know how this was bought" is not a procurement type.
        """
        # ⚠⚠ COMMITTED MONEY, with ceilings apart (2026-10-05). `v` used to add a
        # master agreement's registered amount to the value, so "Intergovernmental
        # GSA" read $6,989.2M and a vendor's dominant route could be decided by a
        # ceiling. Dominance is now by committed value, falling back to the
        # ceiling only for a vendor that holds masters and nothing else.
        m = contractkind.sql_is_master('c.contract_id')
        rows = await PostgresModelAsync.select_safe(f"""
            WITH v AS (
                SELECT c.vendor_name,
                       COALESCE(NULLIF(TRIM(c.procurement_method), ''), '{_METHOD_UNRECORDED}') AS pm,
                       COALESCE(SUM({sc.value('c')}) FILTER (WHERE NOT ({m})), 0) AS v,
                       COALESCE(SUM({sc.value('c')}) FILTER (WHERE {m}), 0) AS ceil
                FROM {sc.table()} c
                WHERE {sc.where('c')} AND c.vendor_name IS NOT NULL AND c.vendor_name <> ''
                GROUP BY 1, 2
            ), dom AS (
                SELECT DISTINCT ON (vendor_name) vendor_name, pm
                FROM v ORDER BY vendor_name, v DESC, ceil DESC, pm
            ), tot AS (
                SELECT vendor_name, SUM(v) AS tv, SUM(ceil) AS tc FROM v GROUP BY 1
            )
            SELECT d.pm AS method, COUNT(*) AS vendors,
                   COALESCE(SUM(t.tv), 0) AS value, COALESCE(SUM(t.tc), 0) AS ceiling
            FROM dom d JOIN tot t USING (vendor_name)
            GROUP BY 1 ORDER BY 2 DESC, 1
        """)
        items = [{"method": r["method"], "vendors": int(r["vendors"] or 0),
                  "value": float(r["value"] or 0), "ceiling": float(r["ceiling"] or 0)}
                 for r in (rows or [])]
        return {"items": items,
                "vendors": sum(i["vendors"] for i in items),
                "value": sum(i["value"] for i in items)}

    # Run all query groups concurrently
    # ⚠⚠ THE PARAM-INDEPENDENT BLOCKS COME FROM THEIR OWN CACHE. See
    # `_dr_shared_cache` above for why: the full-param cache is keyed on every
    # filter and capped at 256, so under crawling it thrashes and every request
    # recomputes these seven whole-universe aggregates — the cost that took the
    # site down. This cache is keyed only on the scope mode, so it cannot thrash.
    #
    # ⚠ Their param-independence is MEASURED, not assumed (hashed across two
    # wildly different parameter sets), and pinned by
    # api/tests/test_digital_reform_shared_blocks.py. Adding a block here that
    # DOES vary with a parameter would serve one reader another's filtered view.
    shared_key = f"{digitalscope.mode()}:{digitalscope.queue_mode()}" + (f":org{org}" if org else "")
    shared = _dr_shared_get(shared_key)
    if shared is None:
        # ⚠ Composition runs FIRST, not in the gather: _contracts resolves its
        # segment filter against the segments this computes, so the bar and its
        # drill-down are provably the same partition. One query over ~4,400 rows.
        composition = await _composition()
        (stats, charts, contract_options, pipeline, calendar,
         award_by_start_year, vendor_methods) = await asyncio.gather(
            _stats(), _charts(), _contract_options(),
            # ⚠ Not in an agency slice: vehicles are keyed by VENDOR, so scoping
            # them by the agency's vendors would read as the agency's own pipeline.
            (_pipeline() if not org else _suppressed_pipeline()), _calendar(),
            _award_by_start_year(), _vendor_methods()
        )
        shared = {"stats": stats, "charts": charts, "composition": composition,
                  "contract_options": contract_options, "pipeline": pipeline,
                  "calendar": calendar,
                  "award_by_start_year": award_by_start_year,
                  "vendor_methods": vendor_methods}
        _dr_shared_set(shared_key, shared)
    else:
        composition = shared["composition"]
        stats = shared["stats"]
        charts = shared["charts"]
        contract_options = shared["contract_options"]
        pipeline = shared["pipeline"]
        calendar = shared["calendar"]
        award_by_start_year = shared["award_by_start_year"]
        vendor_methods = shared["vendor_methods"]

    # ⚠ Assigned BEFORE the gather below: `_contracts` closes over this name and
    # reads it at call time, so the segment drill-down still resolves against the
    # same partition the composition bar drew — whether composition was just
    # computed or came from the shared cache.
    composition_segments = composition.get("segments") or []

    vendors, contracts, expiring_data = await asyncio.gather(
        _vendors(), _contracts(), _expiring()
    )

    result = {
        "stats": stats, "charts": charts, "vendors": vendors,
        "contracts": contracts, "expiring": expiring_data,
        "contract_options": contract_options,
        "composition": composition,
        # ⚠ Vendors by the route that carries most of their value, sized by
        # VENDOR COUNT. Computed above and nearly lost here: the first build
        # produced it, cached it and never put it in the payload — a value being
        # produced says nothing about it being served, which is #247's seam.
        "vendor_methods": vendor_methods,
        # ⚠⚠ NEVER MERGED INTO A TOTAL — `ceiling`, not `value`. See
        # modules/pipelinevehicles. A test pins the separation on both pages.
        "pipeline": pipeline,
        # The renewal calendar over the whole universe — ONE home, the Contracts
        # page. The Licenses page links here filtered instead of computing its own.
        "calendar": calendar,
        # ⚠⚠ COMMITTED money by start year, with master ceilings in their OWN
        # keys and never added — #294's rule, and 2023 alone would put $913.1M of
        # undrawn ceiling into a "spend" bar without it. Carries the active/ended
        # split because 3,655 of 4,397 contracts have already ended.
        "award_by_start_year": award_by_start_year,
        # What "digital" means for this payload, so the page states its scope from
        # the data rather than from copy.
        "scope": {"mode": sc.mode, "positive": sc.mode == "derived",
                  "vendor_count": sc.vendor_count,
                  # The classifier's measured accuracy, only where the classifier is the scope.
                  "accuracy": digitalscope.CLASSIFIER_ACCURACY if sc.mode == "derived" else None},
    }
    if org:
        result["agency"] = {"org_id": org, "in_scope": True, "spellings": list(agencies)}

    # Cache result
    _dr_cache_set(cache_key, result)

    return result

# ============================================================================
# Agencies Endpoints
# ============================================================================

async def _live_orgs(prefix: str = "AND", alias: str = "") -> str:
    """`AND retired_at IS NULL` for org lookups — see modules/orgfilter.py.

    Without it, `contracts.agency` could resolve to a retired duplicate: both
    `Public Design Commission` rows share a name, and only the id ordering kept
    the live one winning. That is luck, not logic.
    """
    from modules import orgfilter
    return await orgfilter.live_clause(
        lambda sql: PostgresModelAsync.select_safe(sql, []), prefix, alias)


async def _resolve_org_ids(agency_names):
    """{stored agency string: org id}. Delegates to `agencyalias.resolve_many`,
    which owns the whole two-tier rule — see its docstring for why a third
    spelling of it is the defect this replaced."""
    return await agencyalias.resolve_many(PostgresModelAsync, agency_names, logger)


async def _resolve_org_id(agency_name: Optional[str]):
    """Resolve ONE `contracts.agency` string to a `wegov_orgs` id, or None.

    ⚠⚠ DELEGATES, and that is the point. This function used to carry its own
    copy of the exact-match SQL while `/oce/agencies` carried a THIRD — and the
    third skipped the curated seed, so DoITT, DCASDIVISION and NEW YORK CITY
    POLICE DEPARTMENT resolved on a profile and not on the listing. Resolving
    one name is resolving a list of one, so there is now exactly one SQL text
    and one tier order for the whole codebase.

    Still deliberately conservative: an unmatched agency returns None and keeps
    the standalone procurement page, because a fuzzy match could deep-link an
    agency to the WRONG org profile.
    """
    if not agency_name:
        return None
    return (await _resolve_org_ids([agency_name])).get(agency_name.strip())


@router.get("/agencies")
async def list_agencies(
    page: int = 1,
    limit: int = 50,
    q: Optional[str] = None,
    sort: str = 'amount',
    order: str = 'desc'
):
    """Get paginated list of agencies with contract counts, total spending, and top vendor."""
    limit = _clamp_limit(limit)
    offset = (max(page, 1) - 1) * limit

    # ⚠⚠ org_id IS NO LONGER RESOLVED HERE. This query carried its OWN inline
    # correlated subquery against wegov_orgs — a THIRD spelling of a rule that
    # already had two — and because it never consulted `agencyalias` it missed
    # every renamed or malformed agency string: DoITT, DCASDIVISION and NEW YORK
    # CITY POLICE DEPARTMENT among them. Measured 2026-09-16, that is 7 of 182
    # master-agreement rows resolving, and none of the large agencies.
    # `_resolve_org_ids` applies the same two tiers as `_resolve_org_id`, so this
    # listing and an agency's own profile cannot disagree about which org it is.
    # ⚠⚠ EACH CONTRACT ONCE, COMMITTED MONEY APART (audit B2, 2026-10-20). This
    # counted `DISTINCT ctr_id` (one per AMENDMENT) and summed every amendment row's
    # award, masters' registered amounts included, under "Total Spending". Now over
    # `contractgrain.current_sql()`, registered contracts only: `total_value` and
    # `contract_count` are COMMITTED money and the count of the contracts it covers;
    # masters' registered amounts ride apart (`registered_amount`, `registered_count`).
    master = contractkind.sql_is_master('contract_id')
    reg, val = contractgrain.REGISTERED, contractgrain.VALUE
    base_query = f"""
        SELECT
            c.agency as name,
            COUNT(*) FILTER (WHERE {reg} AND NOT {master}) as contract_count,
            COALESCE(SUM({val}) FILTER (WHERE {reg} AND NOT {master}), 0) as total_value,
            COUNT(*) FILTER (WHERE {reg} AND {master}) as registered_count,
            COALESCE(SUM({val}) FILTER (WHERE {reg} AND {master}), 0) as registered_amount
        FROM ({contractgrain.current_sql()}) c
        WHERE c.agency IS NOT NULL AND c.agency != ''
    """

    # ⚠⚠ BOUND, NEVER INTERPOLATED. `q` arrives verbatim from
    # /procurement/agencies?q=, and an f-string here was a live SQL injection: a
    # scanner's `' ORDER BY 1000-- -` reached Postgres as SQL (Sentry
    # DATABOOK-API-3C/3D/3E, 2026-09-24). `%` and `_` are escaped so a search
    # for them matches the character, not everything.
    params = []
    if q:
        needle = q.lower().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        params.append(f'%{needle}%')
        base_query += " AND LOWER(c.agency) LIKE $1"

    base_query += " GROUP BY c.agency"

    # ⚠⚠ SORT AND PAGINATE IN PYTHON, AFTER THE MERGE. This used to ORDER BY and
    # LIMIT in SQL over the published agency STRING — and the City files DCAS
    # under two strings and MOCJ under two more, so the listing showed each of
    # them twice, both rows linking to the SAME org profile and neither carrying
    # its total. Merging after pagination cannot work: a group's two halves can
    # fall on different pages. There are 46 groups, so the whole set is a trivial
    # read; see `agencyalias.group_by_org` for why the merge adds no new claim.
    rows = await PostgresModelAsync.select_safe(base_query, params) or []
    rows = await agencyalias.group_by_org(
        PostgresModelAsync, rows, 'name',
        ['contract_count', 'total_value', 'registered_count', 'registered_amount'],
        logger, label_key='total_value')
    total = len(rows)

    sort_key = {
        'name': lambda r: ((r.get('name') or '').upper(),),
        'count': lambda r: (float(r.get('contract_count') or 0),),
        'amount': lambda r: (float(r.get('total_value') or 0),),
    }.get(sort, lambda r: (float(r.get('total_value') or 0),))
    rows.sort(key=sort_key, reverse=(order.lower() == 'desc'))
    rows = rows[offset:offset + limit]

    # Enrich each agency with its top vendor by total spend
    if rows:
        # ⚠ EVERY SPELLING, not the label. A merged row's top vendor must be the
        # largest across the whole organisation; querying only the label's string
        # would answer for one half of DCAS and report it as DCAS's.
        agency_names = sorted({sp for r in rows for sp in (r.get('spellings') or [])})
        placeholders = ', '.join(f'${i+1}' for i in range(len(agency_names)))
        # Committed money, each contract once (audit B2): a master's registered
        # amount no longer crowns its reseller the agency's "top vendor".
        top_vendor_query = f"""
            SELECT agency, vendor_name,
                   SUM({val}) FILTER (WHERE {reg} AND NOT {master}) as total
            FROM ({contractgrain.current_sql()}) c
            WHERE agency IN ({placeholders})
              AND vendor_name IS NOT NULL AND vendor_name != ''
            GROUP BY agency, vendor_name
        """
        top_vendors = await PostgresModelAsync.select_safe(top_vendor_query, agency_names)
        by_spelling = {}
        for r in (top_vendors or []):
            by_spelling.setdefault(r['agency'], []).append(r)
        for row in rows:
            cand = {}
            for sp in (row.get('spellings') or []):
                for r in by_spelling.get(sp, []):
                    if float(r['total'] or 0) > 0:
                        cand[r['vendor_name']] = cand.get(r['vendor_name'], 0.0) + float(r['total'])
            tv = max(cand.items(), key=lambda kv: kv[1]) if cand else None
            row['top_vendor'] = tv[0] if tv else None
            row['top_vendor_amount'] = tv[1] if tv else 0
            row['contract_count'] = int(row.get('contract_count') or 0)
            row['total_value'] = float(row.get('total_value') or 0)
            row['registered_count'] = int(row.get('registered_count') or 0)
            row['registered_amount'] = float(row.get('registered_amount') or 0)

    return {
        "agencies": rows,
        "total": total,
        "page": page,
        "pages": math.ceil(total / limit) if limit else 1
    }




@router.get("/org/vendor-activity")
async def get_org_vendor_activity(
        org_id: Annotated[int, Query(ge=1, le=INT4_MAX, description="wegov_orgs.id")]):
    """Does this org also hold City contracts, as a PASSPort vendor? (Track B.)

    Deliberately a SEPARATE endpoint rather than extra joins on
    /get/orgs/profile/{id}: that query already carries the Greenbook enrichment
    behind one try/except, so a missing table here would drop THAT too and
    silently strip agency heads and addresses from every org page. Small blast
    radius beats a tidy single query.

    ⚠ Contracts are counted by `vendor_name` EXACT equality — the same predicate
    `get_vendor` uses (`WHERE vendor_name = $1`). If this normalized instead, the
    figures on the org page and the vendor page would disagree, and there would
    be no way to tell which was right.

    ⚠ Only `passport_supplier_id` is read, never `candidate_supplier_id`: an
    unreviewed match must not be able to publish itself as fact.
    """
    try:
        link = await PostgresModelAsync.select_safe(
            "SELECT passport_supplier_id, vendor_name, match_tier, match_score, "
            "       matched_variant "
            "FROM org_vendor_crosswalk "
            "WHERE org_id = $1 AND passport_supplier_id IS NOT NULL", [org_id])
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[oce] org vendor-activity lookup failed for {org_id}: {exc}")
        return {"available": False, "linked": False}
    if not link:
        return {"available": True, "linked": False}

    row = link[0]
    # ⚠ One row per contract, registered, ceilings apart (contractgrain.money_columns).
    # It counted AMENDMENT rows and summed every award; and `max(end_date)` over the
    # MM/DD/YYYY text ordered by MONTH (contractterm.sql_date orders by the date).
    stats = await PostgresModelAsync.select_safe(
        f"SELECT * "
        f"FROM (SELECT {contractgrain.money_columns(contractkind.sql_is_master('contract_id'))}, "
        f"             to_char(max({contractterm.sql_date('end_date')}), 'MM/DD/YYYY') AS latest_end "
        f"      FROM ({contractgrain.current_sql('WHERE vendor_name = $1')}) g) t", [row["vendor_name"]])
    st = (stats or [{}])[0]
    return {
        "available": True,
        "linked": True,
        "supplier_id": row["passport_supplier_id"],
        "vendor_name": row["vendor_name"],
        # Surface HOW the link was made, so a name-based join is auditable
        # rather than presented as fact — the same discipline as the NYCHA block.
        "match": {"tier": row["match_tier"],
                  "score": float(row["match_score"]) if row["match_score"] is not None else None,
                  "matched_on": row["matched_variant"]},
        "contracts": int(st.get("contract_count") or 0),
        # COMMITTED money (current-else-award, contractgrain.VALUE), not master limits.
        "awarded": float(st.get("committed") or 0),
        "current_amount": float(st.get("committed") or 0),
        "ceiling": float(st.get("ceiling") or 0),
        "ceiling_count": int(st.get("ceiling_count") or 0),
        "latest_end": st.get("latest_end"),
    }


@router.get("/agency/summary")
async def get_agency_summary(name: str = Query(..., description="Agency name")):
    """Get lightweight procurement summary stats for an agency by name."""
    
    agency_name = name
    
    # Contracts stats — parameterized ($1) so agency names with apostrophes
    # (e.g. "Administration for Children's Services") don't break the SQL.
    # ⚠ One row per contract, registered, ceilings apart (contractgrain.money_columns).
    # It counted AMENDMENT rows, summed every award with master ceilings in, and
    # called "active" any row whose status said "In Progress", which is PASSPort's
    # word for an amendment NOT yet registered. Active = a registered contract whose
    # current term (#606) is not known to have ended (licensewindow.sql_ended, the
    # one rule: renewal pending is not ended).
    contracts_query = f"""
        SELECT contract_count AS contracts_count, committed AS total_awarded,
               ceiling AS total_ceiling, ceiling_count, active_contracts
        FROM (SELECT {contractgrain.money_columns(contractkind.sql_is_master('contract_id'))},
                     COUNT(*) FILTER (WHERE {contractgrain.REGISTERED}
                         AND NOT {licensewindow.sql_ended('g')}) AS active_contracts
              FROM ({contractgrain.current_sql("WHERE LOWER(TRIM(agency)) = LOWER(TRIM($1))")}) g) t
    """
    contracts_stats = await PostgresModelAsync.select_safe(contracts_query, [agency_name])

    # Solicitations count
    solicitations_query = """
        SELECT COUNT(*) as solicitations_count
        FROM solicitations WHERE LOWER(TRIM("Agency")) = LOWER(TRIM($1))
    """
    solicitations_stats = await PostgresModelAsync.select_safe(solicitations_query, [agency_name])
    
    c = contracts_stats[0] if contracts_stats else {}
    s = solicitations_stats[0] if solicitations_stats else {}
    
    return {
        "agency_name": agency_name,
        "contracts_count": c.get('contracts_count', 0),
        "total_awarded": float(c.get('total_awarded', 0) or 0),
        "total_ceiling": float(c.get('total_ceiling', 0) or 0),
        "ceiling_count": c.get('ceiling_count', 0),
        "active_contracts": c.get('active_contracts', 0),
        "solicitations_count": s.get('solicitations_count', 0)
    }


async def _agency_spellings(name: str):
    """(org id or None, [every `contracts.agency` string naming the same agency]).

    ⚠⚠ ONE AGENCY, EVERY SPELLING (CLAUDE.md, agencies). The City files DCAS under
    two strings and MOCJ under two more, and an org page asks by the ORG's name,
    which for 11 agencies is no string PASSPort uses at all (OTI's contracts sit
    under "DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS"). Exact
    matching on the name read half of DCAS, and none of OTI. The spellings come
    from `_resolve_org_ids` (agencyalias, the one owner): every stored string
    resolving to the name's org is this agency. A name that resolves to no org keeps its own
    exact string (folded), and two unresolved strings are never merged.
    """
    stored = [r["agency"] for r in (await PostgresModelAsync.select_safe(
        "SELECT DISTINCT agency FROM contracts WHERE agency IS NOT NULL AND trim(agency) <> ''") or [])]
    omap = await _resolve_org_ids(stored + [name])
    oid = omap.get((name or "").strip())
    if oid is not None:
        spell = [s for s in stored if omap.get(s.strip()) == oid]
    else:
        spell = [s for s in stored if agencyalias.key(s) == agencyalias.key(name)]
    return oid, sorted(spell)


@router.get("/agency/procurement")
async def get_agency_procurement(name: str = Query(..., description="Agency name")):
    """An agency's procurement profile (the org profile's Procurement tab, and the
    chat's get_contract_stats for one agency). Cached 24h.

    ⚠⚠ CONTRACT GRAIN, THREE KINDS APART (CLAUDE.md data rules). Until 2026-10-08
    this counted AMENDMENT rows as contracts and summed every row's award, master
    registered amounts and unregistered rows included, under "Total Value". Measured
    on the local copy (55,806 rows) that day: SMALL BUSINESS SERVICES read
    $12,462.8M where it has $2,112.4M committed and $11,183.9M of master limits;
    DCASDIVISION read $7,414.7M against $110.8M committed. Now:
      - one row per contract (modules/contractgrain), valued current-else-award;
      - `committed` = registered ordinary contracts; `ceiling` = registered
        masters' registered amounts; `in_approval` = vehicles with no contract id.
        Never added together. `total_value` is kept, and is the committed figure.
    """
    cache_key = f"agency_procurement:{name.lower().strip()}"
    cached = _dr_cache_get(cache_key)
    if cached is not None:
        return cached

    agency_name = name
    org_id, spellings = await _agency_spellings(agency_name)
    if not spellings:
        raise HTTPException(status_code=404, detail="Agency not found")
    # Solicitations share PASSPort's vocabulary (agencyalias); the asked name is
    # kept too, as the exact match this endpoint always made.
    sol_keys = sorted({agencyalias.key(s) for s in spellings} | {agencyalias.key(agency_name)})

    is_master = contractkind.sql_is_master('c.contract_id')
    registered = contractgrain.REGISTERED.replace('contract_id', 'c.contract_id')
    # ⚠ The contracts are those with ANY row filed under the agency; the agency is
    # then read off each contract's CURRENT row (an amendment can change a field,
    # contractgrain.current_sql), so a contract is never half in.
    agency_contracts = f"""
        SELECT c.*, {contractgrain.VALUE} AS value, ({is_master}) AS is_master,
               NOT ({registered}) AS in_approval
        FROM ({contractgrain.current_sql(
            "WHERE contract_id IN (SELECT contract_id FROM contracts WHERE agency = ANY($1) "
            "AND contract_id IS NOT NULL) OR (contract_id IS NULL AND agency = ANY($1))")}) c
        WHERE c.agency = ANY($1)
    """

    contracts_stats = await PostgresModelAsync.select_safe(f"""
        SELECT count(*) FILTER (WHERE NOT in_approval) AS count,
               count(*) FILTER (WHERE NOT in_approval AND NOT is_master) AS committed_count,
               COALESCE(sum(value) FILTER (WHERE NOT in_approval AND NOT is_master), 0) AS committed,
               count(*) FILTER (WHERE NOT in_approval AND is_master) AS ceiling_count,
               COALESCE(sum(value) FILTER (WHERE NOT in_approval AND is_master), 0) AS ceiling,
               count(*) FILTER (WHERE in_approval) AS in_approval_count,
               COALESCE(sum(value) FILTER (WHERE in_approval), 0) AS in_approval
        FROM ({agency_contracts}) a
    """, [spellings])

    solicitations_query = """
        SELECT COUNT(*) as count FROM solicitations
        WHERE UPPER(TRIM("Agency")) = ANY($1)
    """
    solicitations_stats = await PostgresModelAsync.select_safe(solicitations_query, [sol_keys])

    vendors_query = f"""
        SELECT COUNT(DISTINCT vendor_name) as count FROM ({agency_contracts}) a
        WHERE NOT in_approval AND vendor_name IS NOT NULL AND vendor_name != ''
    """
    vendors_stats = await PostgresModelAsync.select_safe(vendors_query, [spellings])

    cs = (contracts_stats or [{}])[0]
    stats = {
        # Registered contracts (each once, amendments merged); masters included.
        "contracts": int(cs.get('count') or 0),
        # COMMITTED money: registered ordinary contracts. The key predates the split.
        "total_value": float(cs.get('committed') or 0),
        "committed": float(cs.get('committed') or 0),
        "committed_count": int(cs.get('committed_count') or 0),
        "ceiling": float(cs.get('ceiling') or 0),
        "ceiling_count": int(cs.get('ceiling_count') or 0),
        "in_approval": float(cs.get('in_approval') or 0),
        "in_approval_count": int(cs.get('in_approval_count') or 0),
        "solicitations": solicitations_stats[0]['count'] if solicitations_stats else 0,
        "vendors": vendors_stats[0]['count'] if vendors_stats else 0
    }

    # Committed contracts by start month / year (registered, ordinary: a master's
    # limit is not money committed). Term dates are MM/DD/YYYY text.
    start = contractterm.sql_date('start_date')
    monthly_activity = await PostgresModelAsync.select_safe(f"""
        SELECT to_char({start}, 'YYYY-MM') AS month, count(*) AS contract_count,
               COALESCE(sum(value), 0) AS total_value
        FROM ({agency_contracts}) a
        WHERE NOT in_approval AND NOT is_master AND {start} IS NOT NULL
        GROUP BY 1 ORDER BY 1 DESC LIMIT 24
    """, [spellings]) or []
    monthly_activity = [{**dict(r), "total_value": float(r["total_value"] or 0)}
                        for r in reversed(monthly_activity)]

    yearly_spending = await PostgresModelAsync.select_safe(f"""
        SELECT EXTRACT(YEAR FROM {start})::INTEGER AS year, COALESCE(sum(value), 0) AS total_value,
               count(*) AS contract_count
        FROM ({agency_contracts}) a
        WHERE NOT in_approval AND NOT is_master AND {start} IS NOT NULL
        GROUP BY 1 ORDER BY 1 DESC LIMIT 10
    """, [spellings]) or []
    yearly_spending = [{**dict(r), "total_value": float(r["total_value"] or 0)}
                       for r in reversed(yearly_spending)]

    # All contracts for table (client-side pagination): one row per contract.
    contracts_list_query = f"""
        SELECT ctr_id, contract_id, epin, contract_title, vendor_name as vendor, award_amount,
               current_amount, value::float8 AS value,
               CASE WHEN in_approval THEN 'in_approval' WHEN is_master THEN 'ceiling'
                    ELSE 'committed' END AS amount_kind,
               start_date, end_date, status
        FROM ({agency_contracts}) a
        ORDER BY {start} DESC NULLS LAST, contract_id, ctr_id
    """
    contracts = await PostgresModelAsync.select_safe(contracts_list_query, [spellings])

    # All solicitations for table (client-side pagination)
    solicitations_list_query = f"""
        SELECT "EPIN" as epin, "Procurement Name" as title, "Release Date" as release_date, "Due Date" as due_date, "RFx Status" as status, "Procurement Method" as method
        FROM solicitations
        WHERE UPPER(TRIM("Agency")) = ANY($1)
        ORDER BY {solicitationscope.sql_date('"Release Date"')} DESC NULLS LAST, "EPIN"
    """
    solicitations = await PostgresModelAsync.select_safe(solicitations_list_query, [sol_keys])

    # All vendors for table (client-side pagination).
    # ⚠⚠ NO `LEFT JOIN vendors`, AND THIS IS WHY. Resolving the supplier id here
    # with `ON LOWER(TRIM(c.vendor_name)) = LOWER(TRIM(v."Vendor Name"))` and then
    # grouping by that id LISTED A VENDOR TWICE, because 48 vendor names hold more
    # than one row in `vendors` — PASSPort duplicate-registrations, 42 of them with
    # a distinct FMS vendor code per record (ABSORB SOFTWARE INC is 1871820 /
    # FNR0000088 and 2073456 / FNR0000453, identical in every other field).
    #
    # Measured on prod 2026-08-12, before this fix: 20 duplicated rows across 12
    # agencies — Department for the Aging listed ALLEN AME CHURCH twice at
    # $16,126,468 each, and 2 more besides. The two copies each linked to a
    # DIFFERENT vendor profile for the same company.
    #
    # ⚠ The sharpest symptom was a page disagreeing with itself: `stats.vendors` is
    # COUNT(DISTINCT vendor_name) and was right, while the Vendors tab badge counts
    # these rows and read 1-3 higher on those 12 agencies.
    #
    # Ids now come from modules/vendorids.unique_map, which accepts a name only
    # where it resolves to exactly ONE supplier id. A map cannot duplicate a row,
    # and an ambiguous name stays unlinked rather than sending a reader to an
    # arbitrary one of two companies.
    # ⚠ Registered contracts only (as stats.vendors); `total_value` is COMMITTED,
    # and a vendor's master-agreement limits are `ceiling`, never added in.
    vendors_list_query = f"""
        SELECT
            c.vendor_name as name,
            count(*) as contract_count,
            COALESCE(sum(c.value) FILTER (WHERE NOT c.is_master), 0) as total_value,
            COALESCE(sum(c.value) FILTER (WHERE c.is_master), 0) as ceiling,
            count(*) FILTER (WHERE c.is_master) as ceiling_count
        FROM ({agency_contracts}) c
        WHERE NOT c.in_approval
        AND c.vendor_name IS NOT NULL AND c.vendor_name != ''
        GROUP BY c.vendor_name
        ORDER BY total_value DESC, ceiling DESC, c.vendor_name ASC
    """
    # ⚠ `c.vendor_name` is a TIEBREAK, and the ties here are large: at DYCD 115
    # vendors share a total of $18,750 in a client-paginated 2,010-row table.
    # Ordering on the value alone leaves those groups in whatever order the plan
    # produces, which can show one vendor twice across two page loads.
    vendor_rows = await PostgresModelAsync.select_safe(vendors_list_query, [spellings])
    agency_vendor_ids = await vendorids.unique_map(PostgresModelAsync, logger)
    vendors = [{**dict(r), "total_value": float(r["total_value"] or 0), "ceiling": float(r["ceiling"] or 0),
                "vendor_id": agency_vendor_ids.get(vendorids.key(r["name"]))}
               for r in (vendor_rows or [])]

    # The org profile this agency maps to (if any), so callers deep-link / redirect
    # into the unified org profile instead of the standalone page.
    org_name = (await agencyalias.org_names(PostgresModelAsync, [org_id], logger)).get(org_id) if org_id else None

    result = {
        "agency": {
            "name": agency_name,
            "org_id": org_id,
            "org_name": org_name,
            # Every published string this profile covers (DCAS is two).
            "spellings": spellings,
        },
        "stats": stats,
        "monthly_activity": monthly_activity or [],
        "yearly_spending": yearly_spending or [],
        "contracts": contracts or [],
        "solicitations": solicitations or [],
        "vendors": vendors or []
    }

    # Cache result
    _dr_cache_set(cache_key, result)

    return result


# ============================================================================
# Transactions / Spending Endpoints (DuckDB + S3 Parquet)
# ============================================================================

# Columns returned per transaction row. The first six are the legacy shape the
# existing UI reads; the rest power the explorer's expandable-row detail panel.
# All exist in the S3 Parquet (verified 2026 schema).
_TRANSACTION_COLS = [
    "payee_name", "agency", "check_amount", "issue_date", "spending_category", "contract_id",
    "expense_category", "department", "industry", "budget_code",
    "sub_vendor", "associated_prime_vendor",
]

# Facetable dimensions: which categorical columns the explorer filters/facets on.
_FACET_DIMS = ["agency", "spending_category", "expense_category", "industry"]

# ----------------------------------------------------------------------------
# Optional (v2) columns — M/WBE + document-level. NOT in the legacy 13-col
# Parquet; added by the v2 re-ingest (api/build_spending_parquet.py, which keeps
# every Checkbook response column instead of the old 13-col narrowing). The API
# references these only when a schema probe confirms they're present, so it stays
# error-free before any backfill and lights up automatically once one lands.
# Reads that touch them use union_by_name=true, so years not yet re-ingested
# simply return NULL for the new columns instead of erroring on a mixed schema.
# ----------------------------------------------------------------------------
_MWBE_COLS = ["mwbe_category", "woman_owned_business", "emerging_business"]

_spending_schema_cache: Dict[str, Any] = {"cols": None, "ts": 0.0}
_SPENDING_SCHEMA_TTL = 3600  # re-probe hourly so a backfill is picked up within the hour


def _spending_columns() -> set:
    """Column names present in the spending Parquet (cached ~1h).

    Probes the newest chunk — the re-ingest lands newest-FY-first — so a partial
    backfill is detected as soon as any recent year carries the new columns.
    """
    now = time.time()
    c = _spending_schema_cache
    if c["cols"] is not None and (now - c["ts"]) < _SPENDING_SCHEMA_TTL:
        return c["cols"]
    cols = set(_TRANSACTION_COLS) | {"fiscal_year"}
    try:
        con = _persistent_spending_connection().cursor()
        newest = get_spending_files(default_spending_years()[0]).strip("[]").split(",")[0].strip()
        rows = con.execute(f"DESCRIBE SELECT * FROM read_parquet({newest})").fetchall()
        cols = {r[0] for r in rows}
        con.close()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[spending] schema probe failed; assuming base columns: {exc}")
    c["cols"], c["ts"] = cols, now
    return cols


def _mwbe_enabled() -> bool:
    """True once the re-ingest has added M/WBE columns to the Parquet."""
    return "mwbe_category" in _spending_columns()


def _spending_source(files: str) -> str:
    """FROM-source for a spending read. Uses union_by_name=true when M/WBE is
    enabled so a mix of re-ingested (v2) and legacy (13-col) chunks reads cleanly
    (missing columns → NULL). Falls back to a plain read when M/WBE is absent."""
    return f"read_parquet({files}, union_by_name=true)" if _mwbe_enabled() else f"read_parquet({files})"


# The row's own position: `filename, file_row_number` is unique per payment row
# (15,855,085 rows, 15,855,085 distinct pairs on prod, 2026-10-01). A payment row has
# no key of its own, so this is the tie-break that keeps a page and the capped export
# the same rows on every call. It is fixed until the weekly lake refresh rewrites the
# files. Measured cost on a deep page: +0.4s (amount sort, 1.65 -> 2.1s), where
# ordering by every selected column cost 3x (#539).
_ROW_TIEBREAK = "filename, file_row_number"


def _spending_source_with_row(files: str) -> str:
    """_spending_source, plus DuckDB's `filename` and `file_row_number` columns."""
    return _spending_source(files)[:-1] + ", filename=true, file_row_number=true)"


_checkbook_agencies_cache: Dict[str, Any] = {}


def _query_checkbook_agencies() -> list:
    con = _persistent_spending_connection().cursor()
    try:
        files = get_spending_files(None)
        return [r[0] for r in con.execute(
            f"SELECT DISTINCT agency FROM read_parquet({files}) "
            f"WHERE agency IS NOT NULL AND trim(agency) <> ''").fetchall()]
    finally:
        con.close()


async def checkbook_agency_spellings(org_id: int) -> list:
    """Every agency string CHECKBOOK publishes for this org, resolved through
    modules/agencyalias (the one owner of agency identity).

    ⚠ The agency tab asked the spending lens by the ORG's name as a substring, and
    for DCWP that is no Checkbook string at all: Checkbook writes "Department of
    Consumer & Worker Protection" and "DEPT OF CONSUMER & WORKER PROTECTION", the org
    is "... Consumer and Worker Protection", so "Actual spending" read $0 against
    $338.8M (prod, 2026-10-08). [] when none resolves: the caller keeps its name."""
    c = _checkbook_agencies_cache
    if not c.get("stored") or (time.time() - c.get("ts", 0)) > SPENDING_AGG_CACHE_TTL:
        c["stored"] = await to_duckdb_thread(_query_checkbook_agencies)
        c["ts"] = time.time()
    stored = c["stored"]
    omap = await _resolve_org_ids(stored)
    return sorted(s for s in stored if omap.get(s.strip()) == int(org_id))


async def _agency_scope(org_id: Optional[int], agency: Optional[str]):
    """(spellings, agency): the org's exact Checkbook spellings when it has any,
    else None and the name for the old substring match."""
    if org_id:
        try:
            spell = await checkbook_agency_spellings(org_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[spending] agency spellings for org {org_id} failed: {exc_str(exc)}")
            spell = []
        if spell:
            return spell, None
    return None, agency


def _agency_clause(spell, agency) -> tuple:
    """(" AND …", params) for the lens queries: exact spellings, else ILIKE name."""
    if spell:
        return f" AND agency IN ({', '.join('?' for _ in spell)})", list(spell)
    if agency:
        return " AND agency ILIKE ?", [f"%{agency}%"]
    return "", []


def _in_clause(col: str, vals) -> str:
    """`col IN (?, …)`, or FALSE for no values (an empty IN is a syntax error)."""
    return f"{col} IN ({', '.join('?' for _ in vals)})" if vals else "FALSE"


def _spending_where(filters: dict) -> tuple:
    """Build a parametrized WHERE clause + params list for the spending Parquet.

    Returns (where_sql, params). Text filters (agency/vendor/q) are ILIKE substring;
    categorical facets are exact equality; amount/date are ranges. Parametrized with
    `?` placeholders so no user input is interpolated into SQL.
    """
    clauses: List[str] = []
    params: List[Any] = []
    if filters.get("agency_in") is not None:
        # The org's own Checkbook spellings, EXACT (checkbook_agency_spellings), or the
        # agency names a substring matched (_resolve_text_filters). Empty: nothing matches.
        spell = list(filters["agency_in"])
        clauses.append(_in_clause("agency", spell)); params += spell
    elif filters.get("agency"):
        clauses.append("agency ILIKE ?"); params.append(f"%{filters['agency']}%")
    if filters.get("vendor_exact"):
        # The payee's exact name: no pattern match, so ~45x cheaper than ILIKE.
        clauses.append("payee_name = ?"); params.append(filters["vendor_exact"])
    if filters.get("vendor_in") is not None:
        # The payee names a substring matched, found in the distinct names (_values_like).
        names = list(filters["vendor_in"])
        clauses.append(_in_clause("payee_name", names)); params += names
    if filters.get("vendor"):
        clauses.append("payee_name ILIKE ?"); params.append(f"%{filters['vendor']}%")
    if filters.get("q_in") is not None:
        # `q` resolved per column (_resolve_text_filters): a row matches when ANY of the
        # four columns holds a value the substring matched, as the ILIKE below.
        ors = []
        for col, vals in filters["q_in"]:
            if vals:
                ors.append(_in_clause(col, vals)); params += list(vals)
        clauses.append("(" + " OR ".join(ors) + ")" if ors else "FALSE")
    if filters.get("q"):
        like = f"%{filters['q']}%"
        clauses.append(
            "(payee_name ILIKE ? OR agency ILIKE ? OR spending_category ILIKE ? "
            "OR expense_category ILIKE ?)"
        )
        params += [like, like, like, like]
    if filters.get("expense_category"):
        clauses.append("expense_category = ?"); params.append(filters["expense_category"])
    if filters.get("spending_category"):
        clauses.append("spending_category = ?"); params.append(filters["spending_category"])
    if filters.get("industry"):
        clauses.append("industry = ?"); params.append(filters["industry"])
    # ⚠⚠ ALWAYS one kind of row (modules/spendgrain): City payments by default, the
    # prime-reported sub-vendor rows only when asked for (`sub_vendor=Yes`). Mixing them
    # counted the subs' money twice in every total, count, facet and ranking built here.
    clauses.append(spendgrain.payment_type(filters.get("sub_vendor")))
    # M/WBE filters — only wired in when the v2 columns are present (otherwise the
    # clause would reference a non-existent column and fail the whole query).
    if _mwbe_enabled():
        if filters.get("mwbe_category"):
            clauses.append("mwbe_category = ?"); params.append(filters["mwbe_category"])
        if filters.get("woman_owned") in ("Yes", "No"):
            clauses.append("woman_owned_business = ?"); params.append(filters["woman_owned"])
        if filters.get("emerging") in ("Yes", "No"):
            clauses.append("emerging_business = ?"); params.append(filters["emerging"])
    if filters.get("min_amount") is not None:
        clauses.append("TRY_CAST(check_amount AS DOUBLE) >= ?"); params.append(filters["min_amount"])
    if filters.get("max_amount") is not None:
        clauses.append("TRY_CAST(check_amount AS DOUBLE) <= ?"); params.append(filters["max_amount"])
    if filters.get("date_from"):
        clauses.append("TRY_CAST(issue_date AS DATE) >= ?"); params.append(filters["date_from"])
    if filters.get("date_to"):
        clauses.append("TRY_CAST(issue_date AS DATE) <= ?"); params.append(filters["date_to"])
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


# ⭐ The vendor widget's substring FALLBACK (#1142). An exact name that finds no payment
# fell back to `payee_name ILIKE '%name%'` over every payment row: 2.5-3.5s per call on prod
# (2026-11-22), 42 of the day's 120 slow /oce/transactions calls, and each of the 4 timed
# found nothing either. The lake holds few NAMES (59,271 in the default five years, built
# in 0.33s), so the same ILIKE runs over the distinct names (~0.05s) and the rows are then
# read by exact name: a row matches the pattern exactly when its name does, so the answer
# is the same. Rebuilt when the lake's files change (count, newest mtime, total size).
_PAYEE_NAMES: Dict[str, Any] = {}
_PAYEE_NAMES_LOCK = threading.Lock()
_PAYEE_NAMES_MAX = 128     # (file set, column) lists kept: four columns × the default window and single years
_PAYEE_IN_MAX = 500        # more matches than this: the row scan, not a long IN list
# The columns a substring filter reads; `q` matches any of them (_spending_where).
_TEXT_COLS = ("payee_name", "agency", "spending_category", "expense_category")


def _files_signature(files: str) -> tuple:
    paths = [p for pat in re.findall(r"'([^']+)'", files) for p in glob.glob(pat)]
    stats = [os.stat(p) for p in paths]
    return (len(stats), max((st.st_mtime_ns for st in stats), default=0), sum(st.st_size for st in stats))


def _values_like(files: str, column: str, text: str) -> Optional[list]:
    """The distinct values of `column` in `files` that `column ILIKE '%text%'` matches,
    read from the distinct values, not the payment rows. None when the answer must come
    from the row scan instead: a lake not on local disk, a value holding a newline, or
    more than _PAYEE_IN_MAX matches."""
    if column not in _TEXT_COLS:
        raise ValueError(column)
    if not _spending_base_is_local():
        return None
    sig = _files_signature(files)
    key = (files, column)
    with _PAYEE_NAMES_LOCK:
        ent = _PAYEE_NAMES.get(key)
        if not ent or ent[0] != sig:
            con = _persistent_spending_connection().cursor()
            try:
                names = [r[0] for r in con.execute(
                    f"SELECT DISTINCT {column} FROM {_spending_source(files)} "
                    f"WHERE {column} IS NOT NULL").fetchall()]
            finally:
                con.close()
            blob = None if any("\n" in n for n in names) else "\n".join(names)
            if len(_PAYEE_NAMES) >= _PAYEE_NAMES_MAX:
                _PAYEE_NAMES.clear()
            ent = _PAYEE_NAMES[key] = (sig, blob)
    if ent[1] is None:
        return None
    con = _persistent_spending_connection().cursor()
    try:
        # ONE newline-joined string, never a list parameter (CLAUDE.md, API code rules).
        found = [r[0] for r in con.execute(
            "SELECT DISTINCT n FROM (SELECT unnest(string_split(?, chr(10))) AS n) WHERE n ILIKE ?",
            [ent[1], f"%{text}%"]).fetchall()]
    finally:
        con.close()
    return None if len(found) > _PAYEE_IN_MAX else sorted(found)


def _payees_like(files: str, name: str) -> Optional[list]:
    """The payee names `payee_name ILIKE '%name%'` matches (_values_like)."""
    return _values_like(files, "payee_name", name)


def _resolve_text_filters(files: str, filters: dict) -> dict:
    """The substring filters (`vendor`, `agency`, `q`) as exact value lists, found in
    each column's distinct values (_values_like), so the rows are read by `IN` rather
    than ILIKE over every payment row. A row matches a substring exactly when its value
    does, so the answer is the same. A filter whose list cannot be built keeps its ILIKE.

    ⭐ Measured on prod 2026-12-02 over the default five years (15.9M rows), alone:
    `q=Kaplan` 4.66 → 0.93s, `q=Magoosh` 4.71 → 0.11s, `vendor=<a full name>` 2.4 →
    0.09s; under load one client's ~40 concurrent `q=` searches each hit the 25s cap
    (503) on 12-01. A term matching millions of rows (`q=Education`, 7M) is bound by
    the rows it reads and stays ~4s; one matching more than _PAYEE_IN_MAX values
    (`q=Inc`) keeps its ILIKE."""
    f = dict(filters)
    if f.get("vendor") and f.get("vendor_in") is None:
        names = _payees_like(files, f["vendor"])
        if names is not None:
            f["vendor_in"], f["vendor"] = tuple(names), None
    if f.get("agency") and f.get("agency_in") is None:
        names = _values_like(files, "agency", f["agency"])
        if names is not None:
            f["agency_in"], f["agency"] = tuple(names), None
    if f.get("q"):
        found = [(c, _values_like(files, c, f["q"])) for c in _TEXT_COLS]
        if all(v is not None for _, v in found):
            f["q_in"], f["q"] = tuple((c, tuple(v)) for c, v in found), None
    return f

def _query_transactions(filters: dict, sort: str, order: str, limit: int, offset: int) -> dict:
    """Run a synchronous DuckDB query against S3 Parquet spending data.

    Must be called via to_duckdb_thread to avoid blocking the event loop.
    """
    limit = _clamp_limit(limit, _TRANSACTIONS_LIMIT_MAX)  # `offset // limit` below
    # Reuse the persistent connection (warm S3 metadata cache) via an independent
    # cursor so it's safe to run inside to_duckdb_thread; interrupted after
    # TRANSACTIONS_QUERY_SECONDS.
    con = timed_cursor(_persistent_spending_connection().cursor(), TRANSACTIONS_QUERY_SECONDS)
    files = get_spending_files(filters.get("fiscal_year"))
    filters = _resolve_text_filters(files, filters)
    where_str, params = _spending_where(filters)

    sort_map = {
        "amount": "TRY_CAST(check_amount AS DOUBLE)",
        "date": "TRY_CAST(issue_date AS DATE)",
        "agency": "agency",
        "vendor": "payee_name",
    }
    sql_sort = sort_map.get(sort, "TRY_CAST(check_amount AS DOUBLE)")
    sql_order = "ASC" if order == "asc" else "DESC"

    source = _spending_source(files)

    # Combined count + sum — one scan over the Parquet files instead of two
    # (they share the same WHERE).
    agg_sql = (
        f"SELECT COUNT(*) AS c, "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS total_amount "
        f"FROM {source} {where_str}"
    )
    agg = con.execute(agg_sql, params).fetchone()
    total = agg[0] if agg else 0
    total_amount = float(agg[1]) if agg else 0.0

    # Data — append M/WBE columns to the row shape once the v2 re-ingest has them.
    cols = list(_TRANSACTION_COLS)
    if _mwbe_enabled():
        cols += [c for c in _MWBE_COLS if c in _spending_columns()]
    # ⚠ The row's position breaks ties (_ROW_TIEBREAK): without it, three runs of the
    # same deep page returned different rows (measured on prod 2026-10-01).
    data_sql = (
        f"SELECT {', '.join(cols)} "
        f"FROM {_spending_source_with_row(files)} {where_str} "
        f"ORDER BY {sql_sort} {sql_order} NULLS LAST, {_ROW_TIEBREAK} "
        f"LIMIT {int(limit)} OFFSET {int(offset)}"
    )
    raw = con.execute(data_sql, params).fetchall()
    rows = [{cols[i]: (str(v) if v is not None else None) for i, v in enumerate(row)} for row in raw]

    # Cursor is disposable; the underlying persistent connection stays open.
    con.close()

    return {
        "data": rows,
        "total": total,
        "total_amount": total_amount,
        "page": (offset // limit) + 1,
        "pages": math.ceil(total / limit) if total > 0 else 0,
    }


@router.get("/transactions")
async def list_transactions(
    page: int = 1,
    limit: int = 50,
    fiscal_year: Optional[int] = None,
    agency: Optional[str] = None,
    vendor: Optional[str] = None,
    q: Optional[str] = None,
    expense_category: Optional[str] = None,
    spending_category: Optional[str] = None,
    industry: Optional[str] = None,
    sub_vendor: Optional[str] = None,
    mwbe_category: Optional[str] = None,
    woman_owned: Optional[str] = None,
    emerging: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    sort: str = "amount",
    order: str = "desc",
    org_id: Optional[int] = None,
    vendor_exact: Optional[str] = None,
    vendor_fallback: bool = True,
):
    """Query Checkbook NYC spending data from S3 Parquet via DuckDB. `org_id` scopes
    to every Checkbook spelling of that org (checkbook_agency_spellings), exactly.
    `vendor_fallback=false` keeps a `vendor_exact` read exact when it finds nothing
    (a fiscal year with no payments to a name already proven exact): the substring
    fallback would rescan the lake by ILIKE for nothing (#1234)."""
    limit = _clamp_limit(limit, _TRANSACTIONS_LIMIT_MAX)
    offset = (max(page, 1) - 1) * limit
    fy = fiscal_year  # None = the default window (default_spending_years)
    filters = {
        "fiscal_year": fy, "agency": agency, "vendor": vendor, "q": q,
        "expense_category": expense_category, "spending_category": spending_category,
        "industry": industry, "sub_vendor": sub_vendor,
        "mwbe_category": mwbe_category, "woman_owned": woman_owned, "emerging": emerging,
        "min_amount": min_amount, "max_amount": max_amount,
        "date_from": date_from, "date_to": date_to,
        "vendor_exact": vendor_exact,
    }
    spell, filters["agency"] = await _agency_scope(org_id, agency)
    filters["agency_in"] = tuple(spell) if spell else None

    # Serve from cache when fresh — the S3 Parquet scan is expensive and the data
    # only changes daily.
    cache_key = "|".join(str(filters[k]) for k in sorted(filters)) + f"|{sort}|{order}|{limit}|{offset}"
    if not vendor_fallback:   # the same filters may answer differently without the fallback
        cache_key += "|exact-only"
    cached = _transactions_cache.get(cache_key)
    if cached and (time.time() - cached["ts"]) < TRANSACTIONS_CACHE_TTL:
        return cached["data"]

    try:
        result = await to_duckdb_thread(
            _query_transactions, filters, sort, order, limit, offset
        )
        # ⭐ The vendor widget asks by the vendor's exact name (`vendor_exact`): an exact
        # match reads the lake in ~0.05s where the ILIKE substring scan takes ~2.3s
        # (measured on prod 2026-10-18), and it agreed with ILIKE for 118 of the 120
        # most-asked vendors (the other 2: ILIKE also caught OTHER payees whose names
        # contain this one). When the exact name finds nothing (a payee Checkbook spells
        # differently), it falls back to the substring match, so no vendor shows fewer
        # rows than "none" where it used to show some.
        if filters.get("vendor_exact") and vendor_fallback and not result.get("total"):
            # The substring match, found in the distinct payee names (_payees_like, #1142);
            # None means that list cannot answer, so the rows are scanned by ILIKE as before.
            like = await to_duckdb_thread(
                _payees_like, get_spending_files(filters.get("fiscal_year")), filters["vendor_exact"])
            if like is None:
                filters = {**filters, "vendor": filters["vendor_exact"], "vendor_exact": None}
            else:
                filters = {**filters, "vendor_in": tuple(like), "vendor_exact": None}
            if like != []:   # no payee name contains it: the empty answer already in hand stands
                result = await to_duckdb_thread(
                    _query_transactions, filters, sort, order, limit, offset
                )
            result["vendor_match"] = "contains"
        elif filters.get("vendor_exact"):
            result["vendor_match"] = "exact"
    except duckdb.InterruptException:
        raise HTTPException(status_code=503, detail=(
            f"This search took longer than {int(TRANSACTIONS_QUERY_SECONDS)}s and was stopped; "
            "narrow it with a fiscal year, agency or vendor."))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Spending query failed: {exc}")

    # Available fiscal years for the filter dropdown
    # Every fiscal year in the lake, newest first (it was the literal 2026 … 2010, so
    # the dropdown could not offer FY2027 once it was on disk).
    result["fiscal_years"] = (_local_spending_years() if _spending_base_is_local() else []) \
        or sorted(_CHUNKS_PER_YEAR.keys(), reverse=True)
    result["fiscal_year"] = fy
    # Tell the UI whether the M/WBE facet/columns are live yet (v2 re-ingest).
    result["mwbe_available"] = _mwbe_enabled()

    # Resolve vendor profile ids (PASSPort Supplier-ID) for the page's payees so the
    # UI can deep-link to vendor profiles. Checkbook payee names exact-match PASSPort
    # vendor names where possible; unmatched payees get vendor_id=None (no link).
    rows = result.get("data") or []
    payees = sorted({(r.get("payee_name") or "").strip() for r in rows if r.get("payee_name")})
    if payees:
        placeholders = ",".join(f"${i+1}" for i in range(len(payees)))
        try:
            vrows = await PostgresModelAsync.select_safe(
                f'SELECT "Vendor Name" AS name, "PASSPort Supplier-ID" AS vid '
                f'FROM vendors WHERE "Vendor Name" IN ({placeholders})',
                payees,
            )
            vmap = {r["name"]: r["vid"] for r in (vrows or []) if r.get("vid")}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[transactions] vendor id resolution failed: {exc}")
            vmap = {}
        for r in rows:
            r["vendor_id"] = vmap.get((r.get("payee_name") or "").strip())

    # Resolve PASSPort contract identity for the page's Checkbook contract_ids so
    # the UI can deep-link to contract profiles. Checkbook ids are un-dashed
    # (e.g. "CT107120268802839"); PASSPort stores a dashed contract_id
    # ("CT1-071-...") plus a normalized_contract_id (dashes stripped). We match on
    # the normalized form (normalized_contract_id is 1:1 with contract_id). Most
    # rows are non-contract document types (DO/PO/PON purchase & delivery orders)
    # that aren't registered PASSPort contracts — those get ctr_id=None (no link).
    def _norm_cid(v: Optional[str]) -> Optional[str]:
        return re.sub(r"[^A-Z0-9]", "", (v or "").upper()) or None

    normed_cids = sorted({
        n for r in rows
        if (n := _norm_cid(r.get("contract_id")))
    })
    if normed_cids:
        placeholders = ",".join(f"${i+1}" for i in range(len(normed_cids)))
        try:
            crows = await PostgresModelAsync.select_safe(
                f"SELECT normalized_contract_id AS n, ctr_id, contract_id "
                f"FROM contracts WHERE normalized_contract_id IN ({placeholders})",
                normed_cids,
            )
            cmap = {r["n"]: r for r in (crows or []) if r.get("n")}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[transactions] contract id resolution failed: {exc}")
            cmap = {}
        for r in rows:
            match = cmap.get(_norm_cid(r.get("contract_id")))
            r["ctr_id"] = match["ctr_id"] if match else None
            r["passport_contract_id"] = match["contract_id"] if match else None

    # Cache (with a simple size cap to bound memory)
    if len(_transactions_cache) >= _TRANSACTIONS_CACHE_MAX:
        oldest = min(_transactions_cache, key=lambda k: _transactions_cache[k]["ts"])
        del _transactions_cache[oldest]
    _transactions_cache[cache_key] = {"data": result, "ts": time.time()}
    return result


def _query_spending_charts() -> dict:
    """Build spending-by-year and last-12-months chart data via DuckDB."""
    con = get_spending_connection()

    # Spending by fiscal year (all years)
    all_files = get_spending_files(None)
    by_year_sql = (
        f"SELECT fiscal_year, "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) as total "
        f"FROM read_parquet({all_files}, hive_partitioning=true) "
        f"WHERE {spendgrain.CITY_PAYMENT} "
        f"GROUP BY fiscal_year ORDER BY fiscal_year"
    )
    by_year_raw = con.execute(by_year_sql).fetchall()
    by_year = {
        "labels": [str(r[0]) for r in by_year_raw],
        "values": [float(r[1]) for r in by_year_raw],
    }

    # Spending by month (last 12 months from the most recent 2 fiscal years)
    recent_files = get_spending_files(None)  # uses default 5 recent years
    by_month_sql = (
        f"SELECT strftime(TRY_CAST(issue_date AS DATE), '%Y-%m') as month, "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) as total "
        f"FROM read_parquet({recent_files}, hive_partitioning=true) "
        f"WHERE issue_date IS NOT NULL AND {spendgrain.CITY_PAYMENT} "
        f"AND TRY_CAST(issue_date AS DATE) >= CURRENT_DATE - INTERVAL '12 months' "
        f"GROUP BY month ORDER BY month"
    )
    by_month_raw = con.execute(by_month_sql).fetchall()
    by_month = {
        "labels": [r[0] for r in by_month_raw if r[0]],
        "values": [float(r[1]) for r in by_month_raw if r[0]],
    }

    con.close()
    return {"by_year": by_year, "by_month": by_month}


@router.get("/transactions/charts")
async def get_transactions_charts():
    """Get spending chart data: by fiscal year and last 12 months.

    Why: Precomputed to /app/shared/spending_charts.json by the scheduler.
    Falls back to live DuckDB query if the cache file doesn't exist.
    """
    cache_path = "/app/shared/spending_charts.json"
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            return json.load(f)

    # Cache miss — compute live and trigger async regeneration
    try:
        result = await to_duckdb_thread(_query_spending_charts)
        # Write cache for next request
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w") as f:
            json.dump(result, f, separators=(",", ":"))
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Chart query failed: {exc}")


# ----------------------------------------------------------------------------
# Facets — distinct filterable values + counts for the explorer's filter rail.
# ----------------------------------------------------------------------------

# Per-dimension cap on how many facet options to return (spending_category is tiny;
# agency ~150; expense_category ~231; industry can be long — cap it).
_FACET_CAPS = {"agency": 400, "spending_category": 20, "expense_category": 400, "industry": 200, "mwbe_category": 30}


def _query_spending_facets(filters: dict) -> dict:
    """Distinct values + count + total per facet dimension — CONTEXTUAL.

    Each dimension's options are computed against every OTHER active filter but not
    its own (so the agency list narrows when you pick an expense category, yet the
    expense-category dropdown still shows all of its options). One scan per dimension
    (4 total); results are cached per filter-set for 24h at the endpoint.
    """
    con = timed_cursor(_persistent_spending_connection().cursor(), TRANSACTIONS_QUERY_SECONDS)
    files = get_spending_files(filters.get("fiscal_year"))
    filters = _resolve_text_filters(files, filters)
    source = _spending_source(files)
    dims = list(_FACET_DIMS)
    if _mwbe_enabled():
        dims.append("mwbe_category")
    out: Dict[str, list] = {}
    for dim in dims:
        # Apply all active filters except this dimension's own selection.
        sub = {k: v for k, v in filters.items()
               if k != dim and not (dim == "agency" and k == "agency_in")}
        where_str, params = _spending_where(sub)
        sql = (
            f"SELECT {dim} AS v, COUNT(*) AS c, "
            f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS amt "
            f"FROM {source} {where_str} GROUP BY {dim}"
        )
        rows = con.execute(sql, params).fetchall()
        items = [
            {"value": str(v), "count": c, "amount": float(a)}
            for (v, c, a) in rows if v is not None and v != ""
        ]
        # The value breaks ties: GROUP BY returns rows in no fixed order, and a
        # stable sort keeps that order among equal amounts, so the cap kept arbitrary ones.
        items.sort(key=lambda r: (-r["amount"], r["value"]))
        out[dim] = items[: _FACET_CAPS.get(dim, 200)]
    con.close()
    return out


@router.get("/transactions/facets")
async def get_transactions_facets(
    fiscal_year: Optional[int] = None,
    q: Optional[str] = None,
    vendor: Optional[str] = None,
    agency: Optional[str] = None,
    expense_category: Optional[str] = None,
    spending_category: Optional[str] = None,
    industry: Optional[str] = None,
    sub_vendor: Optional[str] = None,
    mwbe_category: Optional[str] = None,
    woman_owned: Optional[str] = None,
    emerging: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    org_id: Optional[int] = None,
):
    """Filter-rail options: distinct agencies / spending & expense categories /
    industries (+ M/WBE category once re-ingested) with counts and totals,
    contextual to the other active filters."""
    filters = {
        "fiscal_year": fiscal_year, "q": q, "vendor": vendor,
        "agency": agency, "expense_category": expense_category,
        "spending_category": spending_category, "industry": industry,
        "sub_vendor": sub_vendor,
        "mwbe_category": mwbe_category, "woman_owned": woman_owned, "emerging": emerging,
        "min_amount": min_amount, "max_amount": max_amount,
        "date_from": date_from, "date_to": date_to,
    }
    spell, filters["agency"] = await _agency_scope(org_id, agency)
    filters["agency_in"] = tuple(spell) if spell else None
    cache_key = "|".join(str(filters[k]) for k in sorted(filters))
    cached = _spending_facets_cache.get(cache_key)
    if cached and (time.time() - cached["ts"]) < SPENDING_AGG_CACHE_TTL:
        return cached["data"]
    try:
        result = await to_duckdb_thread(_query_spending_facets, filters)
    except duckdb.InterruptException:
        raise HTTPException(status_code=503, detail=(
            f"The filter lists took longer than {int(TRANSACTIONS_QUERY_SECONDS)}s and were stopped."))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Facet query failed: {exc}")
    if len(_spending_facets_cache) >= 200:
        oldest = min(_spending_facets_cache, key=lambda k: _spending_facets_cache[k]["ts"])
        del _spending_facets_cache[oldest]
    _spending_facets_cache[cache_key] = {"data": result, "ts": time.time()}
    return result


# ----------------------------------------------------------------------------
# Top-N widgets — Checkbook-style "Top agencies / payees / categories / contracts"
# for the spending dashboard, in one Parquet scan.
# ----------------------------------------------------------------------------

def _query_spending_top(fiscal_year: Optional[int], limit: int) -> dict:
    """Top-N by total spend across four dimensions, one GROUPING SETS scan."""
    con = _persistent_spending_connection().cursor()
    files = get_spending_files(fiscal_year)
    dims = ["agency", "payee_name", "expense_category", "contract_id"]
    sets = ",".join(f"({d})" for d in dims)
    sql = (
        f"SELECT {', '.join(dims)}, COUNT(*) AS c, "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS amt "
        f"FROM read_parquet({files}) WHERE {spendgrain.CITY_PAYMENT} "
        f"GROUP BY GROUPING SETS ({sets})"
    )
    raw = con.execute(sql).fetchall()
    con.close()

    buckets: Dict[str, list] = {d: [] for d in dims}
    for row in raw:
        vals = row[: len(dims)]
        count, amt = row[-2], float(row[-1])
        for i, d in enumerate(dims):
            v = vals[i]
            if v is not None and v != "" and v != "N/A":
                buckets[d].append({"value": str(v), "count": count, "amount": amt})
                break
    for d in dims:
        buckets[d].sort(key=lambda r: (-r["amount"], r["value"]))  # value breaks ties
        buckets[d] = buckets[d][:limit]
    return {
        "agencies": buckets["agency"],
        "payees": buckets["payee_name"],
        "expense_categories": buckets["expense_category"],
        "contracts": buckets["contract_id"],
    }


@router.get("/spending/top")
async def get_spending_top(fiscal_year: Optional[int] = None, limit: int = 5):
    """Dashboard 'Top N' lists: agencies, payees, expense categories, contracts."""
    limit = max(1, min(limit, 25))
    cache_key = f"{fiscal_year}|{limit}"
    cached = _spending_top_cache.get(cache_key)
    if cached and (time.time() - cached["ts"]) < SPENDING_AGG_CACHE_TTL:
        return cached["data"]
    try:
        result = await to_duckdb_thread(_query_spending_top, fiscal_year, limit)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Top-N query failed: {exc}")

    # Resolve profile ids so the dashboard can deep-link the ranked lists:
    # payee_name → vendor_id (PASSPort Supplier-ID), contract_id → ctr_id. Same
    # matching as list_transactions. Failures are non-fatal — the UI falls back to
    # an explorer-filtered link when an id is absent.
    payees = result.get("payees") or []
    names = sorted({(p.get("value") or "").strip() for p in payees if p.get("value")})
    if names:
        placeholders = ",".join(f"${i+1}" for i in range(len(names)))
        try:
            vrows = await PostgresModelAsync.select_safe(
                f'SELECT "Vendor Name" AS name, "PASSPort Supplier-ID" AS vid '
                f'FROM vendors WHERE "Vendor Name" IN ({placeholders})', names,
            )
            vmap = {r["name"]: r["vid"] for r in (vrows or []) if r.get("vid")}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[spending/top] vendor id resolution failed: {exc}")
            vmap = {}
        for p in payees:
            p["vendor_id"] = vmap.get((p.get("value") or "").strip())

    def _norm_cid(v: Optional[str]) -> Optional[str]:
        return re.sub(r"[^A-Z0-9]", "", (v or "").upper()) or None

    contracts = result.get("contracts") or []
    normed = sorted({n for c in contracts if (n := _norm_cid(c.get("value")))})
    if normed:
        placeholders = ",".join(f"${i+1}" for i in range(len(normed)))
        try:
            crows = await PostgresModelAsync.select_safe(
                f"SELECT normalized_contract_id AS n, ctr_id, contract_id "
                f"FROM contracts WHERE normalized_contract_id IN ({placeholders})", normed,
            )
            cmap = {r["n"]: r for r in (crows or []) if r.get("n")}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[spending/top] contract id resolution failed: {exc}")
            cmap = {}
        for c in contracts:
            m = cmap.get(_norm_cid(c.get("value")))
            c["ctr_id"] = m["ctr_id"] if m else None
            c["passport_contract_id"] = m["contract_id"] if m else None

    _spending_top_cache[cache_key] = {"data": result, "ts": time.time()}
    return result


# ----------------------------------------------------------------------------
# Sub-vendor lens — payments PRIMES report making on to their sub-vendors
# (spendgrain.SUB_REPORTED), with the prime, plus the primes reporting the most.
# ⚠ Not City payments: that money is already inside the primes' own payments, so
# this lens is stated beside paid and never added to it.
# ----------------------------------------------------------------------------

def _query_subvendors(fiscal_year: Optional[int], limit: int, agency: Optional[str] = None,
                      spell=None) -> dict:
    con = _persistent_spending_connection().cursor()
    files = get_spending_files(fiscal_year)
    # Optional agency scope: the org's exact Checkbook spellings, else the name as a
    # case-insensitive substring (as /transactions does).
    ag, p = _agency_clause(spell, agency)
    total = con.execute(
        f"SELECT COUNT(*) AS n, COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS amt, "
        f"COUNT(DISTINCT payee_name) AS subs, COUNT(DISTINCT associated_prime_vendor) AS primes "
        f"FROM read_parquet({files}) WHERE {spendgrain.SUB_REPORTED}{ag}", p
    ).fetchone()
    # ⚠ A sub-vendor paid under several primes shows the prime that routed it the
    # MOST money (name breaks a tie). It was ANY_VALUE: an arbitrary prime, which
    # DuckDB 1.4 and 1.5 picked differently for the same data (measured 2026-10-01:
    # WELSBACH ELECTRIC showed two different primes on the two versions).
    top_subs = con.execute(
        f"WITH s AS (SELECT payee_name, associated_prime_vendor AS prime, "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS amt, COUNT(*) AS n "
        f"FROM read_parquet({files}) WHERE {spendgrain.SUB_REPORTED}{ag} GROUP BY 1, 2) "
        f"SELECT payee_name, FIRST(prime ORDER BY amt DESC, prime NULLS LAST) AS prime, "
        f"SUM(amt) AS amt, SUM(n) AS n "
        f"FROM s GROUP BY payee_name ORDER BY amt DESC, payee_name LIMIT {int(limit)}", p
    ).fetchall()
    top_primes = con.execute(
        f"SELECT associated_prime_vendor, COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS amt, COUNT(*) AS n "
        f"FROM read_parquet({files}) WHERE {spendgrain.SUB_REPORTED}{ag} "
        f"AND associated_prime_vendor IS NOT NULL AND associated_prime_vendor NOT IN ('', 'N/A') "
        f"GROUP BY associated_prime_vendor ORDER BY amt DESC, associated_prime_vendor LIMIT {int(limit)}", p
    ).fetchall()
    con.close()
    return {
        # What this figure is, in the words every page and tool states it with.
        "label": spendgrain.SUB_REPORTED_LABEL,
        "total_amount": float(total[1]) if total else 0.0,
        "payment_count": int(total[0]) if total else 0,
        "subvendor_count": int(total[2]) if total else 0,
        "prime_count": int(total[3]) if total else 0,
        "top_subvendors": [
            {"payee": r[0], "prime": (r[1] if r[1] and r[1] != "N/A" else None),
             "amount": float(r[2]), "payments": int(r[3])} for r in top_subs
        ],
        "top_primes": [
            {"prime": r[0], "amount": float(r[1]), "payments": int(r[2])} for r in top_primes
        ],
    }


@router.get("/spending/subvendors")
async def get_subvendors(fiscal_year: Optional[int] = None, limit: int = 8, agency: Optional[str] = None,
                        org_id: Optional[int] = None):
    """Sub-vendor lens: what primes report paying on to sub-vendors, top sub-vendors,
    top primes. Part of the primes' City payments, never added to paid
    (modules/spendgrain). Pass `org_id` (every Checkbook spelling of the org) or
    `agency` (a name, as a substring) to scope to one agency (the agency profile)."""
    limit = max(1, min(limit, 25))
    spell, agency = await _agency_scope(org_id, agency)
    cache_key = f"{fiscal_year}|{limit}|{agency or ''}|{','.join(spell or [])}"
    cached = _subvendor_cache.get(cache_key)
    if cached and (time.time() - cached["ts"]) < SPENDING_AGG_CACHE_TTL:
        return cached["data"]
    try:
        result = await to_duckdb_thread(_query_subvendors, fiscal_year, limit, agency, spell)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Sub-vendor query failed: {exc}")

    # Resolve vendor profile ids for the sub-vendor payees + primes so the UI can
    # deep-link them (same matching as list_transactions). Best-effort: unmatched
    # names carry no id and render as plain text.
    subs = result.get("top_subvendors") or []
    primes = result.get("top_primes") or []
    names = sorted({
        (x.get(k) or "").strip()
        for lst, k in ((subs, "payee"), (subs, "prime"), (primes, "prime"))
        for x in lst if (x.get(k) or "").strip()
    })
    if names:
        placeholders = ",".join(f"${i+1}" for i in range(len(names)))
        try:
            vrows = await PostgresModelAsync.select_safe(
                f'SELECT "Vendor Name" AS name, "PASSPort Supplier-ID" AS vid '
                f'FROM vendors WHERE "Vendor Name" IN ({placeholders})', names,
            )
            vmap = {r["name"]: r["vid"] for r in (vrows or []) if r.get("vid")}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[subvendors] vendor id resolution failed: {exc}")
            vmap = {}
        for s in subs:
            s["vendor_id"] = vmap.get((s.get("payee") or "").strip())
            s["prime_id"] = vmap.get((s.get("prime") or "").strip())
        for p in primes:
            p["vendor_id"] = vmap.get((p.get("prime") or "").strip())

    _subvendor_cache[cache_key] = {"data": result, "ts": time.time()}
    return result


# ----------------------------------------------------------------------------
# M/WBE lens — Checkbook classifies every payment by minority/women-owned business
# category, plus woman-owned and emerging (EBE) flags. Dashboard cut: spend split
# by M/WBE category + woman-owned / emerging totals. Requires the v2 re-ingest
# (see build_spending_parquet.py); dormant + `available:false` until then.
# ----------------------------------------------------------------------------

# Categories Checkbook uses for spend NOT attributable to a certified M/WBE. Used
# to derive a "certified M/WBE" rollup vs. the rest.
_MWBE_NONCERTIFIED = {"Non-M/WBE", "Individuals and Others", "", "N/A"}


def _query_mwbe(fiscal_year: Optional[int], limit: int, agency: Optional[str] = None,
                spell=None) -> dict:
    """M/WBE spend over City payments, and the M/WBE sub-vendor payments primes report,
    as two separate blocks.

    ⚠⚠ NEVER SUMMED. Sub rows carry the SUB's M/WBE category, and their money is
    already inside the prime's City payment (modules/spendgrain). Summed, a prime's
    payment counted once under its own category and again under its sub's: FY2026
    certified M/WBE read $3,814.2M where City payments to certified firms were
    $3,596.3M and primes reported a further $217.9M paid on to certified subs."""
    con = _persistent_spending_connection().cursor()
    files = get_spending_files(fiscal_year)
    src = _spending_source(files)
    # Optional agency scope: exact spellings, else the name as a substring.
    ag, p = _agency_clause(spell, agency)
    city = spendgrain.CITY_PAYMENT
    by_cat = con.execute(
        f"SELECT mwbe_category AS v, COUNT(*) AS n, "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) AS amt "
        f"FROM {src} WHERE {city} AND mwbe_category IS NOT NULL AND mwbe_category <> ''{ag} "
        f"GROUP BY mwbe_category ORDER BY amt DESC, mwbe_category LIMIT {int(limit)}", p
    ).fetchall()
    wo = con.execute(
        f"SELECT COUNT(*), COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) "
        f"FROM {src} WHERE {city} AND woman_owned_business = 'Yes'{ag}", p
    ).fetchone()
    eb = con.execute(
        f"SELECT COUNT(*), COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)), 0) "
        f"FROM {src} WHERE {city} AND emerging_business = 'Yes'{ag}", p
    ).fetchone()
    # The sub-vendor side, in one scan of the (small) sub rows.
    noncert = ", ".join("'" + c.replace("'", "''") + "'" for c in sorted(_MWBE_NONCERTIFIED))
    sb = con.execute(
        f"SELECT COUNT(*) FILTER (WHERE mwbe_category NOT IN ({noncert})), "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)) FILTER (WHERE mwbe_category NOT IN ({noncert})), 0), "
        f"COUNT(*) FILTER (WHERE woman_owned_business = 'Yes'), "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)) FILTER (WHERE woman_owned_business = 'Yes'), 0), "
        f"COUNT(*) FILTER (WHERE emerging_business = 'Yes'), "
        f"COALESCE(SUM(TRY_CAST(check_amount AS DOUBLE)) FILTER (WHERE emerging_business = 'Yes'), 0) "
        f"FROM {src} WHERE {spendgrain.SUB_REPORTED}{ag}", p
    ).fetchone()
    con.close()

    cats = [
        {"category": str(v), "payment_count": int(n), "total_amount": float(a)}
        for (v, n, a) in by_cat
    ]
    certified = sum(
        c["total_amount"] for c in cats if c["category"] not in _MWBE_NONCERTIFIED
    )
    certified_n = sum(
        c["payment_count"] for c in cats if c["category"] not in _MWBE_NONCERTIFIED
    )
    sb = sb or (0, 0.0, 0, 0.0, 0, 0.0)
    return {
        "available": True,
        "by_category": cats,
        "certified_mwbe": {"payment_count": certified_n, "total_amount": certified},
        "woman_owned": {"payment_count": int(wo[0]), "total_amount": float(wo[1])},
        "emerging": {"payment_count": int(eb[0]), "total_amount": float(eb[1])},
        # Stated beside the figures above, never added to them (spendgrain).
        "sub_vendor_reported": {
            "label": spendgrain.SUB_REPORTED_LABEL,
            "certified_mwbe": {"payment_count": int(sb[0] or 0), "total_amount": float(sb[1] or 0)},
            "woman_owned": {"payment_count": int(sb[2] or 0), "total_amount": float(sb[3] or 0)},
            "emerging": {"payment_count": int(sb[4] or 0), "total_amount": float(sb[5] or 0)},
        },
    }


_capital_year_cache = {'data': None, 'ts': 0}


@router.get("/spending/capital-by-year")
async def get_capital_spending_by_year(years: int = 10):
    """Actual capital spending — Checkbook 'Capital Contracts' payments — by fiscal
    year, the last N COMPLETE fiscal years (the current FY is partial, so it's
    dropped to avoid a misleading dip). Distinct from CPDB budget/commitment data:
    this is cash the City actually paid out on capital work. Cached 24h."""
    years = max(1, min(years, 17))
    now = time.time()
    c = _capital_year_cache
    if c['data'] is not None and (now - c['ts']) < SPENDING_AGG_CACHE_TTL:
        return c['data']

    def _q():
        con = _persistent_spending_connection().cursor()
        files = get_spending_files(all_years=True)
        rows = con.execute(
            f"SELECT TRY_CAST(fiscal_year AS INT) AS fy, "
            f"SUM(TRY_CAST(check_amount AS DOUBLE)) AS amt "
            f"FROM read_parquet({files}) "
            f"WHERE spending_category = 'Capital Contracts' AND fiscal_year IS NOT NULL "
            # No sub row is ever 'Capital Contracts' (measured), so this changes no figure today.
            f"AND {spendgrain.CITY_PAYMENT} "
            f"GROUP BY 1 ORDER BY 1"
        ).fetchall()
        con.close()
        return rows

    rows = await to_duckdb_thread(_q)
    series = [(int(fy), float(a or 0)) for fy, a in rows if fy is not None]
    if series:
        cur = max(fy for fy, _ in series)  # current FY is partial — exclude it
        series = [(fy, a) for fy, a in series if fy < cur][-years:]
    result = {"labels": [f"FY{fy}" for fy, _ in series],
              "values": [a for _, a in series], "category": "Capital Contracts"}
    c['data'] = result
    c['ts'] = now
    return result


@router.get("/spending/mwbe")
async def get_spending_mwbe(fiscal_year: Optional[int] = None, limit: int = 15, agency: Optional[str] = None,
                            org_id: Optional[int] = None):
    """M/WBE lens: spend by minority/women-owned business category + woman-owned /
    emerging totals. Pass `agency` to scope to a single agency (agency profile).
    Returns `available:false` (empty) until the v2 re-ingest lands the M/WBE
    columns, so callers hide the section gracefully."""
    if not _mwbe_enabled():
        return {
            "available": False, "by_category": [],
            "certified_mwbe": {"payment_count": 0, "total_amount": 0.0},
            "woman_owned": {"payment_count": 0, "total_amount": 0.0},
            "emerging": {"payment_count": 0, "total_amount": 0.0},
        }
    limit = max(1, min(limit, 40))
    spell, agency = await _agency_scope(org_id, agency)
    cache_key = f"{fiscal_year}|{limit}|{agency or ''}|{','.join(spell or [])}"
    cached = _mwbe_cache.get(cache_key)
    if cached and (time.time() - cached["ts"]) < SPENDING_AGG_CACHE_TTL:
        return cached["data"]
    try:
        result = await to_duckdb_thread(_query_mwbe, fiscal_year, limit, agency, spell)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"M/WBE query failed: {exc}")
    _mwbe_cache[cache_key] = {"data": result, "ts": time.time()}
    return result


# ----------------------------------------------------------------------------
# CSV export — the current filter set, capped, streamed as a download.
# ----------------------------------------------------------------------------

_EXPORT_ROW_CAP = 50000  # bound memory / response size; UI warns when truncated


def _query_transactions_export(filters: dict, sort: str, order: str) -> tuple:
    """Fetch up to _EXPORT_ROW_CAP filtered rows and render CSV. Returns (csv, n)."""
    con = _persistent_spending_connection().cursor()
    files = get_spending_files(filters.get("fiscal_year"))
    filters = _resolve_text_filters(files, filters)
    where_str, params = _spending_where(filters)
    sort_map = {
        "amount": "TRY_CAST(check_amount AS DOUBLE)", "date": "TRY_CAST(issue_date AS DATE)",
        "agency": "agency", "vendor": "payee_name",
    }
    sql_sort = sort_map.get(sort, "TRY_CAST(check_amount AS DOUBLE)")
    sql_order = "ASC" if order == "asc" else "DESC"
    cols = list(_TRANSACTION_COLS)
    if _mwbe_enabled():
        cols += [c for c in _MWBE_COLS if c in _spending_columns()]
    sql = (
        f"SELECT {', '.join(cols)} FROM {_spending_source_with_row(files)} {where_str} "
        f"ORDER BY {sql_sort} {sql_order} NULLS LAST, {_ROW_TIEBREAK} LIMIT {_EXPORT_ROW_CAP}"
    )
    raw = con.execute(sql, params).fetchall()
    con.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols)
    for row in raw:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue(), len(raw)


@router.get("/transactions/export")
async def export_transactions(
    fiscal_year: Optional[int] = None,
    agency: Optional[str] = None,
    vendor: Optional[str] = None,
    q: Optional[str] = None,
    expense_category: Optional[str] = None,
    spending_category: Optional[str] = None,
    industry: Optional[str] = None,
    sub_vendor: Optional[str] = None,
    mwbe_category: Optional[str] = None,
    woman_owned: Optional[str] = None,
    emerging: Optional[str] = None,
    min_amount: Optional[float] = None,
    max_amount: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    sort: str = "amount",
    order: str = "desc",
    org_id: Optional[int] = None,
):
    """Download the current filtered transaction set as CSV (capped at 50k rows)."""
    filters = {
        "fiscal_year": fiscal_year, "agency": agency, "vendor": vendor, "q": q,
        "expense_category": expense_category, "spending_category": spending_category,
        "industry": industry, "sub_vendor": sub_vendor,
        "mwbe_category": mwbe_category, "woman_owned": woman_owned, "emerging": emerging,
        "min_amount": min_amount, "max_amount": max_amount,
        "date_from": date_from, "date_to": date_to,
    }
    spell, filters["agency"] = await _agency_scope(org_id, agency)
    filters["agency_in"] = tuple(spell) if spell else None
    try:
        csv_text, n = await to_duckdb_thread(_query_transactions_export, filters, sort, order)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Export failed: {exc}")
    fy_label = fiscal_year or "recent"
    headers = {
        "Content-Disposition": f'attachment; filename="databook-spending-fy{fy_label}.csv"',
        "X-Row-Count": str(n),
        "X-Row-Cap": str(_EXPORT_ROW_CAP),
    }
    return Response(content=csv_text, media_type="text/csv", headers=headers)



# ── Digital Services agency overviews (the org profile tab) ─────────────────
#
# `/digital-reform/agency-orgs` is the scope that decides which org profiles get
# a Digital Services tab: every org behind an agency string in the section's
# contract scope, resolved through the one owner (`_resolve_org_ids`).
#
# ⚠⚠ `/digital-reform/agency/{org_id}/web-estate` reads the PUBLIC web-estate
# tables only, column by column. It must never read web_estate_host_security:
# that is the security posture, served behind a password (2026-09-24;
# tests/test_web_estate_loader.py::test_no_public_route_reads_the_security_table).

def _we_name_cols(rel):
    """The reader-facing site name (webestate.site_name, set at load) and its source.
    Read through to_jsonb so a table loaded before these columns existed answers
    NULL instead of failing: the api deploys before the next load rebuilds it."""
    tier = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in webestate.NAME_SOURCE_TIER.items())
    return (", ".join(f"to_jsonb({rel}) ->> '{c}' AS {c}" for c in webestate.NAME_FIELDS)
            + f", CASE to_jsonb({rel}) ->> 'name_source' {tier} END AS name_tier")


_WEB_ESTATE_HOST_COLS = (
    "host, host_kind, page_kind, http_status, title, discovered_via, family, "
    "has_a11y_link, html_lang, has_viewport, has_skiplink, h1_count, imgs_no_alt")
# ...and the site's name (web_estate_host's own name columns; no security field).
_WEB_ESTATE_HOST_SELECT = _WEB_ESTATE_HOST_COLS + ", " + _we_name_cols("web_estate_host")


@router.get("/digital-reform/agency-orgs")
async def get_digital_reform_agency_orgs():
    sp = await _ds_agency_spellings()
    # ⚠ TWO SCOPES. `org_ids` is the contract scope: those tabs carry the
    # section's bands. `estate_org_ids` is every org with a web-estate host and
    # NO contract scope (owner, 2026-10-01): their Digital tab is the Web estate
    # band alone, so each host has an org page to live under.
    estate = []
    try:
        rows = await PostgresModelAsync.select_safe(
            "SELECT DISTINCT org_id FROM web_estate_host WHERE org_id IS NOT NULL") or []
        estate = sorted(int(r["org_id"]) for r in rows if int(r["org_id"]) not in sp)
    except Exception as exc:  # noqa: BLE001 - the estate may not be loaded yet
        logger.warning(f"[oce] agency orgs: web estate unavailable: {exc_str(exc)}")
    # `spellings` are the PUBLISHED agency strings, exactly as the Contracts
    # page's agency filter (contract_options.agencies) offers them.
    return {"org_ids": sorted(sp), "estate_org_ids": estate,
            "spellings": {str(k): v for k, v in sp.items()},
            "agency_strings": sum(len(v) for v in sp.values())}


async def _org_website(org_id):
    """The org's own website (webestate.org_website over wegov_orgs.url), and the scan's
    row for its host when the scan covers it: `estate` carries that host's org, so the
    page links the host's own page. None when the record names no website."""
    try:
        o = await PostgresModelAsync.select_safe("SELECT url FROM wegov_orgs WHERE id = $1", [org_id])
        site = webestate.org_website((o or [{}])[0].get("url"))
        if not site:
            return None
        live = await _live_orgs("AND", "o")
        h = await PostgresModelAsync.select_safe(
            f"SELECT h.host, h.page_kind, h.org_id, {orgname.sql('o')} AS org_name "
            f"FROM web_estate_host h LEFT JOIN wegov_orgs o ON o.id = h.org_id {live} "
            "WHERE h.host = $1", [site["host"]])
    except Exception as exc:  # noqa: BLE001 - the band still renders without it
        logger.warning(f"[oce] agency web estate: org website unavailable: {exc_str(exc)}")
        return None
    r = (h or [None])[0]
    site["estate"] = ({"host": r["host"], "page_kind": r.get("page_kind"),
                       "org_id": r["org_id"] if r.get("org_name") else None,
                       "org_name": r.get("org_name")} if r else None)
    return site


@router.get("/digital-reform/agency/{org_id}/web-estate")
async def get_digital_reform_agency_web_estate(org_id: Int4Id):
    try:
        hosts = await PostgresModelAsync.select_safe(
            f"SELECT {_WEB_ESTATE_HOST_SELECT} FROM web_estate_host "
            "WHERE org_id = $1 ORDER BY host_kind, host", [org_id])
        scan = await PostgresModelAsync.select_safe(
            "SELECT scanned, loaded_at::text AS loaded_at, hosts, attributed FROM web_estate_scan")
    except Exception as exc:  # noqa: BLE001 - tables absent until the first load
        logger.warning(f"[oce] web estate unavailable: {exc_str(exc)}")
        return {"available": False}
    # ⚠ ONE ROW PER COMPONENT, at its strongest grade on this org's hosts, split
    # on the ladder: `components` is what was seen RUNNING (hosts counts only the
    # hosts with a publishable grade), `components_weak` is allowed or mentioned
    # and nothing stronger. It once listed every (component, grade) pair as
    # "seen running", CSP-only rows included (2026-10-01).
    rank = webestate.EVIDENCE_RANK
    rank_sql = " ".join(f"WHEN '{e}' THEN {i}" for i, e in enumerate(rank))
    pub_sql = ", ".join(f"'{e}'" for e in webestate.PUBLISHED_EVIDENCE)
    rows = await PostgresModelAsync.select_safe(
        "SELECT c.component, min(c.component_kind) AS component_kind, "
        f"min(CASE c.evidence {rank_sql} END) AS best, "
        f"count(DISTINCT c.host) FILTER (WHERE c.evidence IN ({pub_sql})) AS hosts, "
        "count(DISTINCT c.host) AS any_hosts "
        "FROM web_estate_component c JOIN web_estate_host h ON h.host = c.host "
        f"WHERE h.org_id = $1 AND c.evidence IN ({', '.join(repr(e) for e in rank)}) "
        "GROUP BY 1", [org_id]) or []
    comps, weak = [], []
    for r in rows:
        best = rank[int(r["best"])]
        row = {"component": r["component"], "component_kind": r["component_kind"], "evidence": best}
        if best in webestate.PUBLISHED_EVIDENCE:
            comps.append({**row, "hosts": int(r["hosts"])})
        else:
            weak.append({**row, "hosts": int(r["any_hosts"])})
    for lst in (comps, weak):
        lst.sort(key=lambda c: (-c["hosts"], rank.index(c["evidence"]), c["component"]))
    website = await _org_website(org_id)
    rendered = [h for h in hosts if h.get("page_kind") == "rendered"]
    kinds = {}
    for h in hosts:
        kinds[h.get("host_kind") or "unknown"] = kinds.get(h.get("host_kind") or "unknown", 0) + 1
    pages = {}
    for h in hosts:
        pages[h.get("page_kind") or "unknown"] = pages.get(h.get("page_kind") or "unknown", 0) + 1
    return {
        "available": True,
        "scan": (scan or [{}])[0],
        "website": website,
        "hosts": hosts,
        "components": comps,
        "components_weak": weak,
        "summary": {
            "hosts": len(hosts),
            "by_kind": kinds,
            "by_page_kind": pages,
            "rendered": len(rendered),
            "components": len({c["component"] for c in comps}),
            "a11y": {
                "rendered": len(rendered),
                "no_skip_link": sum(1 for h in rendered if not h.get("has_skiplink")),
                "no_h1": sum(1 for h in rendered if not h.get("h1_count")),
                "no_lang": sum(1 for h in rendered if not h.get("html_lang")),
                "imgs_no_alt": sum(1 for h in rendered if (h.get("imgs_no_alt") or 0) > 0),
                "no_viewport": sum(1 for h in rendered if not h.get("has_viewport")),
                "no_a11y_statement": sum(1 for h in hosts if h.get("has_a11y_link") is False),
            },
        },
    }


# ── Digital Services: one web-estate host (the host profile page) ───────────
#
# ⚠⚠ PUBLIC TABLES ONLY, like the agency endpoint above: never the security
# table, so no version string and no raw Server header reaches this payload
# (modules/webestate.split strips both before load). The page shows what a host
# runs and how strongly that is evidenced; the posture stays behind a password.

_WEB_ESTATE_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$")


@router.get("/digital-reform/web-estate/host/{host}")
async def get_digital_reform_web_estate_host(host: str):
    host = (host or "").strip().lower()
    if not _WEB_ESTATE_HOST_RE.match(host):
        return {"available": True, "found": False}
    try:
        rows = await PostgresModelAsync.select_safe(
            f"SELECT {_WEB_ESTATE_HOST_SELECT}, agency, org_id FROM web_estate_host WHERE host = $1", [host])
        scan = await PostgresModelAsync.select_safe(
            "SELECT scanned, loaded_at::text AS loaded_at, hosts FROM web_estate_scan")
    except Exception as exc:  # noqa: BLE001 - tables absent until the first load
        logger.warning(f"[oce] web estate unavailable: {exc_str(exc)}")
        return {"available": False}
    if not rows:
        return {"available": True, "found": False, "scan": (scan or [{}])[0]}
    h = rows[0]
    comps = await PostgresModelAsync.select_safe(
        "SELECT component, component_kind, evidence, spdx, detail FROM web_estate_component "
        "WHERE host = $1 ORDER BY component, evidence", [host]) or []
    org, siblings = None, []
    if h.get("org_id"):
        o = await PostgresModelAsync.select_safe(
            f"SELECT id, {orgname.sql()} AS name FROM wegov_orgs "
            "WHERE id = $1", [h["org_id"]])
        org = (o or [None])[0]
        siblings = await PostgresModelAsync.select_safe(
            "SELECT host, host_kind, page_kind, title, " + _we_name_cols("web_estate_host")
            + " FROM web_estate_host WHERE org_id = $1 AND host <> $2 ORDER BY host",
            [h["org_id"], host]) or []
    return {"available": True, "found": True, "scan": (scan or [{}])[0],
            "host": h, "org": org, "components": comps, "siblings": siblings}


# ── Digital Services: every web-estate host (the Web estate index) ──────────
#
# ⚠⚠ PUBLIC TABLES ONLY, like the host page. One row per host, with its org (live
# orgs only: a retired org's host reads as unmatched) and how many components were
# seen RUNNING there (the four published grades; a CSP allowance is not counted).

@router.get("/digital-reform/web-estate")
async def get_digital_reform_web_estate():
    pub = ", ".join(repr(e) for e in webestate.PUBLISHED_EVIDENCE)
    try:
        live = await _live_orgs("AND", "o")
        hosts = await PostgresModelAsync.select_safe(
            "SELECT h.host, h.host_kind, h.page_kind, h.title, h.org_id, "
            + _we_name_cols("h") + ", "
            f"{orgname.sql('o')} AS org_name, "
            "count(DISTINCT c.component) FILTER (WHERE c.evidence IN (" + pub + ")) AS running, "
            "count(DISTINCT c.component) FILTER (WHERE c.evidence IN (" + pub + ") "
            "AND c.component_kind IN ('oss-platform', 'oss-library')) AS open_source "
            "FROM web_estate_host h "
            f"LEFT JOIN wegov_orgs o ON o.id = h.org_id {live} "
            "LEFT JOIN web_estate_component c ON c.host = h.host "
            "GROUP BY h.host, h.host_kind, h.page_kind, h.title, h.org_id, to_jsonb(h), o.display_name, o.name "
            "ORDER BY h.host", []) or []
        scan = await PostgresModelAsync.select_safe(
            "SELECT scanned, loaded_at::text AS loaded_at, hosts FROM web_estate_scan")
    except Exception as exc:  # noqa: BLE001 - tables absent until the first load
        logger.error(f"[oce] web estate index: web estate unavailable: {exc_str(exc)}")
        return {"available": False}
    out = []
    for r in hosts:
        matched = bool(r.get("org_id") and r.get("org_name"))
        out.append({"host": r["host"], "host_kind": r.get("host_kind"), "page_kind": r.get("page_kind"),
                    "title": r.get("title"), **{c: r.get(c) for c in (*webestate.NAME_FIELDS, "name_tier")},
                    "org_id": int(r["org_id"]) if matched else None,
                    "org_name": r.get("org_name") if matched else None,
                    "running": int(r.get("running") or 0), "open_source": int(r.get("open_source") or 0)})
    return {
        "available": True,
        "scan": (scan or [{}])[0],
        "hosts": out,
        "summary": {
            "hosts": len(out),
            "matched": sum(1 for h in out if h["org_id"]),
            "orgs": len({h["org_id"] for h in out if h["org_id"]}),
            "rendered": sum(1 for h in out if h["page_kind"] == "rendered"),
            "running": sum(1 for h in out if h["running"]),
            "named": sum(1 for h in out if h["name"]),
        },
    }


# ── Digital Services: open source the City runs ──────────────────────────────
#
# ⚠ DATABOOK'S OWN LIST, NOT govoss.cat's (owner, 2026-11-02). govoss.cat stays the
# source for the ALTERNATIVES side (what could replace a licence); this is what the
# City is seen RUNNING, so membership never waits on a catalogue entry.
# ⚠ Only the four published grades count (webestate.PUBLISHED_EVIDENCE): a CSP
# allowance or an inline mention says a site was set up for something, not that it
# runs it. The version and raw header value never reach this table (the split in
# modules/webestate), so naming a server here discloses nothing the Digital tab
# does not already show.

_OSS_PRODUCTS = None


def _oss_products():
    """component -> {licence, homepage}, from api/seed/oss_products.csv: Databook's own
    facts about each product. ⚠ The licence is the PRODUCT's, never the scan's `spdx`
    column (the licence named in a site's shipped code: it put "MIT" on nginx).
    Degrades to {}: every licence then reads "not checked yet", never a guess."""
    global _OSS_PRODUCTS
    if _OSS_PRODUCTS is not None:
        return _OSS_PRODUCTS
    out = {}
    try:
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "seed", "oss_products.csv")
        with open(path, newline="", encoding="utf-8") as fh:
            lines = [ln for ln in fh if not ln.lstrip().startswith("#")]
        for r in csv.DictReader(lines):
            name = (r.get("component") or "").strip()
            if name:
                out[name] = {"licence": (r.get("licence") or "").strip() or None,
                             "homepage": (r.get("homepage") or "").strip() or None}
    except Exception as e:
        logger.warning("[oce] oss products seed unreadable: %s", exc_str(e))
        return {}
    _OSS_PRODUCTS = out
    return out


@router.get("/digital-reform/open-source")
async def get_digital_reform_open_source():
    pub = webestate.PUBLISHED_EVIDENCE
    try:
        live = await _live_orgs("AND", "o")
        rows = await PostgresModelAsync.select_safe(
            "SELECT c.component, c.component_kind, c.evidence, c.host, h.org_id, "
            f"{orgname.sql('o')} AS org_name "
            "FROM web_estate_component c JOIN web_estate_host h ON h.host = c.host "
            f"LEFT JOIN wegov_orgs o ON o.id = h.org_id {live} "
            "WHERE c.component_kind IN ('oss-platform', 'oss-library') "
            f"AND c.evidence IN ({', '.join(repr(e) for e in pub)})", []) or []
        scan = await PostgresModelAsync.select_safe(
            "SELECT scanned, loaded_at::text AS loaded_at, hosts FROM web_estate_scan")
    except Exception as exc:  # noqa: BLE001 - tables absent until the first load
        logger.error(f"[oce] open source in use: web estate unavailable: {exc_str(exc)}")
        return {"available": False}
    facts = _oss_products()
    products = {}
    for r in rows:
        f = facts.get(r["component"], {})
        p = products.setdefault(r["component"], {
            "component": r["component"], "kind": r["component_kind"],
            "licence": f.get("licence"), "homepage": f.get("homepage"),
            "evidence": r["evidence"], "hosts": {}, "orgs": {}})
        if pub.index(r["evidence"]) < pub.index(p["evidence"]):
            p["evidence"] = r["evidence"]
        # A host seen at two grades keeps its strongest.
        prev = p["hosts"].get(r["host"])
        if prev is None or pub.index(r["evidence"]) < pub.index(prev["evidence"]):
            p["hosts"][r["host"]] = {"host": r["host"], "evidence": r["evidence"],
                                     "org_id": r["org_id"] if r.get("org_name") else None,
                                     "org_name": r.get("org_name")}
        if r.get("org_id") and r.get("org_name"):
            p["orgs"][r["org_id"]] = r["org_name"]
    out = []
    for p in products.values():
        hosts = sorted(p["hosts"].values(), key=lambda h: h["host"])
        orgs = sorted(({"id": k, "name": v} for k, v in p["orgs"].items()), key=lambda o: o["name"])
        out.append({**p, "hosts": hosts, "orgs": orgs,
                    "host_count": len(hosts), "org_count": len(orgs)})
    out.sort(key=lambda p: (-p["host_count"], p["component"].lower()))
    platforms = [p for p in out if p["kind"] == "oss-platform"]
    libraries = [p for p in out if p["kind"] == "oss-library"]
    return {
        "available": True,
        "scan": (scan or [{}])[0],
        "platforms": platforms,
        "libraries": libraries,
        "summary": {
            "products": len(out),
            "platforms": len(platforms),
            "libraries": len(libraries),
            "hosts": len({h["host"] for p in out for h in p["hosts"]}),
            "orgs": len({o["id"] for p in out for o in p["orgs"]}),
        },
    }


# ── Digital Services: the Agencies index ─────────────────────────────────────
#
# ⚠⚠ EACH ROW IS THAT AGENCY'S OWN SLICE, NOT A NEW QUERY. The row's figures are
# read from exactly the payload fields the agency's tab renders in its summary
# tiles (/all?org= stats + expiring summary + vendors total; /licenses?org=
# families; the public web-estate host table), so an index row and the tab it
# links to cannot disagree (tests/test_agency_bands.py). The cost is one cached
# slice per agency (~43), so a cold build runs in the BACKGROUND: a request
# waits briefly, then gets `pending` and the page says so.

_AGENCY_INDEX_TASK = None


async def _build_agency_index(key):
    from routers.licenses import licenses as _licenses   # licenses imports this module
    sp = await _ds_agency_spellings()
    names = {}
    if sp:
        rows = await PostgresModelAsync.select_safe(
            f"SELECT id, {orgname.sql()} AS name FROM wegov_orgs "
            "WHERE id = ANY($1::int[])", [sorted(sp)]) or []
        names = {int(r["id"]): r["name"] for r in rows}
    hosts = {}
    try:
        for r in await PostgresModelAsync.select_safe(
                "SELECT org_id, count(*) AS n, count(*) FILTER (WHERE page_kind = 'rendered') AS rendered "
                "FROM web_estate_host WHERE org_id IS NOT NULL GROUP BY org_id") or []:
            hosts[int(r["org_id"])] = (int(r["n"]), int(r["rendered"]))
    except Exception as exc:  # noqa: BLE001 - the estate may not be loaded yet
        logger.warning(f"[oce] agency index: web estate unavailable: {exc_str(exc)}")
    out = []
    # ⚠ Sequential on purpose: ~43 cold slices in parallel would put the api at
    # 100% CPU, which is the state CLAUDE.md warns makes every endpoint queue.
    for oid in sorted(sp):
        d = await get_digital_reform_all(org=oid)
        lic = await _licenses(org=oid)
        st = (d or {}).get("stats") or {}
        qs = ((d or {}).get("expiring") or {}).get("summary") or {}
        h = hosts.get(oid, (0, 0))
        out.append({
            "org_id": oid, "name": names.get(oid) or sp[oid][0], "spellings": sp[oid],
            # ⚠⚠ COMMITTED MONEY, never `st.total`: that sums master-agreement
            # CEILINGS into money the City agreed to pay (#294). Measured locally
            # 2026-09-25: $3,199.7M of the $10,383.6M blended total is ceiling, and
            # OTI's row read $4,933.9M. The ceiling travels in its OWN key and is
            # never added. The contract COUNT still includes masters, as the
            # Overview's does (#261: masters stay counted; only the summing stops).
            # The blended keys are gone from this payload so nothing can pick
            # them up by accident.
            "contracts": int(st.get("count") or 0),
            "committed_value": float(st.get("committed_total") or 0),
            "ceiling_value": float(st.get("ceiling_total") or 0),
            "masters": int(st.get("master_count") or 0),
            "active_count": int(st.get("active_count") or 0),
            "active_committed": float(st.get("committed_active_total") or 0),
            # ⚠ The counts a committed figure is printed beside, from the SAME set
            # (audit H7, 2026-10-20): ordinary contracts only.
            "active_committed_count": int(st.get("committed_active_count") or 0),
            "queue_count": int(qs.get("count") or 0),
            "queue_committed_count": int(qs.get("committed_count") or 0),
            # No blended fallback: a summary without the split yields 0, never total_value.
            "queue_value": float(qs.get("committed_value") or 0),
            "vendors": int(((d or {}).get("vendors") or {}).get("total") or 0),
            "families": len((lic or {}).get("families") or []) if (lic or {}).get("available", True) else 0,
            "hosts": h[0], "hosts_rendered": h[1],
        })
    out.sort(key=lambda r: -r["committed_value"])
    result = {"available": True, "agencies": out, "count": len(out),
              "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    _dr_cache_set(key, result)
    return result


@router.get("/digital-reform/agencies")
async def get_digital_reform_agencies():
    global _AGENCY_INDEX_TASK
    key = f"dr_agencies:{digitalscope.mode()}"
    hit = _dr_cache_get(key)
    if hit is not None:
        return hit
    if _AGENCY_INDEX_TASK is None or _AGENCY_INDEX_TASK.done():
        _AGENCY_INDEX_TASK = asyncio.create_task(_build_agency_index(key))
    try:
        return await asyncio.wait_for(asyncio.shield(_AGENCY_INDEX_TASK), timeout=2.0)
    except asyncio.TimeoutError:
        return {"available": True, "pending": True, "agencies": []}
    except Exception as exc:  # noqa: BLE001 - a failed build is the whole page, so ERROR
        logger.error(f"[oce] agency index build failed: {exc_str(exc)}")
        return {"available": False}


@router.get("/digital-reform/solicitations")
async def get_upcoming_tech_solicitations(include: str = "tech"):
    """Upcoming technology solicitations (owner, 2026-10-08;
    docs/UPCOMING-SOLICITATIONS-PLAN.md): the list the Workspace's "Upcoming
    solicitations" task starts from. What "upcoming", "technology" and "one
    solicitation" mean is modules/solicitationscope's, shared with the classifier.

    `include`: "tech" (default: classified technology), or "all" (every upcoming
    one, with its classification or none). Facts and the classification only: the
    AI briefs stay in the Workspace (owner), served elsewhere.

    ⚠ An upcoming solicitation not yet classified is COUNTED (`unclassified`),
    never silently dropped: a missing classification and "not technology" are
    different answers.
    """
    cache_key = f"dr_solicitations:{include}"
    cached = _dr_cache_get(cache_key)
    if cached is not None:
        return cached
    import datetime
    if not (await PostgresModelAsync.select_safe(
            "SELECT to_regclass('public.solicitation_enrichment') IS NOT NULL AS ok") or [{}])[0].get("ok"):
        return {"available": False}
    rows = await PostgresModelAsync.select_safe(
        f"""SELECT u.epin, u.name, u.agency, u.status, u.release_date, u.due_date, u.commodity,
                   u.industry, u.method, u.org_id, e.tech_relevant, e.is_license, e.license_product,
                   e.function_category, e.rationale, e.model, e.curated
              FROM ({solicitationscope.UPCOMING_SQL}) u
              LEFT JOIN solicitation_enrichment e ON e.epin = u.epin
             ORDER BY coalesce(u.due_date, u.release_date) NULLS LAST, u.epin""",
        [datetime.date.today()]) or []
    total = len(rows)
    unclassified = sum(1 for r in rows if r.get("tech_relevant") is None)
    tech = [r for r in rows if r.get("tech_relevant") is True]
    shown = rows if include == "all" else tech
    data = {
        "available": True,
        "counts": {"upcoming": total, "technology": len(tech), "unclassified": unclassified,
                   "released": sum(1 for r in shown if r["status"] == "Released"),
                   "planned": sum(1 for r in shown if r["status"] == "Planned")},
        "rows": [{**{k: r.get(k) for k in ("epin", "name", "agency", "status", "commodity", "industry",
                                           "method", "org_id", "tech_relevant", "is_license",
                                           "license_product", "function_category", "rationale", "curated")},
                  "release_date": r["release_date"].isoformat() if r.get("release_date") else None,
                  "due_date": r["due_date"].isoformat() if r.get("due_date") else None}
                 for r in shown],
        "rules": {"planned_recent_days": solicitationscope.PLANNED_RECENT_DAYS,
                  "model": solicitationscope.MODEL},
    }
    _dr_cache_set(cache_key, data)
    return data
