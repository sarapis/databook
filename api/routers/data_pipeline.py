"""
Data Pipeline API routes — registry CRUD, health dashboard, manual triggers.

Mounted as a FastAPI router at the /pipeline prefix.
"""

import asyncio
import json
import logging
import os
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Optional

import aiohttp
from cachetools import TTLCache
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Security
from fastapi.responses import JSONResponse

from postgrex import PostgresModelAsync
from modules.errfmt import exc_str
from modules.pgint import Int4Id
# ⚠ Vendor-name -> supplier id as a MAP, never a join: 48 names hold >1 row in
# `vendors`, and a join duplicates the contract. See the module docstring.
from modules import vendorids
from modules import solicitationscope  # "Due Date" is M/D/YYYY TEXT: sort the parsed date
from modules import provenance
# The Council hearing calendar's rules (New York time, Deferred, agenda matters, the
# committee -> agency map): one owner, shared with the MCP hearing tools.
from modules import hearingcalendar
from modules import datetext
from modules import crolnotice
from modules import agencyalias

# Errors an ingest does not make stale (see the health status logic). Pinned to
# data_scheduler's constants by test_pipeline_health_markers.py.
LIVE_ERROR_MARKERS = ("metadata poll failed", "post-ingest hooks")

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/pipeline", tags=["Data Pipeline"])


def _require_machine_key(request: Request) -> None:
    """Every WRITE route here needs the machine key in the X-API-Key header.

    ⚠ Until 2026-10-02 none of them checked anything, and nginx does not gate
    /pipeline/ on api.databook.nyc (a GET to /pipeline/unmapped/1/resolve reached
    FastAPI from the internet: 405). So anyone could deactivate a dataset or change
    its natural_key/ingestion_mode (PATCH /registry/{table}), start full data checks
    and stats rebuilds, create normalizer configs, and write notes on unmapped
    entities. No legitimate caller was lost: the admin Data Health buttons POST
    through Laravel's /api/{path} proxy, which is GET|HEAD only, so they already 405.
    Header only: the ?api_key= form lands in the access log (#192).
    """
    try:
        from modules import apikey
    except ImportError:                                 # pragma: no cover
        import apikey
    try:
        from config import Config
        configured = (Config.fastapi or {}).get("key") or ""
    except Exception:                                   # pragma: no cover
        configured = ""
    if not apikey.ok(request.headers.get("X-API-Key"), None, configured):
        raise HTTPException(status_code=401, detail="X-API-Key required")


_KEY = [Depends(_require_machine_key)]


# =============================================================================
# Helpers
# =============================================================================

async def _select(query: str, params: tuple = ()):
    """Run a SELECT and return rows as list of dicts."""
    from main import select
    return await select(query, params)


# =============================================================================
# Dataset Registry CRUD
# =============================================================================

@router.get("/registry", summary="List all datasets in the registry")
async def list_registry(
    source_type: Optional[str] = None,
    category: Optional[str] = None,
    active_only: bool = True,
):
    """
    Get all datasets in the dataset_registry.

    Optionally filter by source_type (socrata, extractor, manual),
    category, or active status.
    """
    conditions = []
    params = []
    idx = 1

    if active_only:
        conditions.append(f"is_active = ${idx}")
        params.append(True)
        idx += 1

    if source_type:
        conditions.append(f"source_type = ${idx}")
        params.append(source_type)
        idx += 1

    if category:
        conditions.append(f"category = ${idx}")
        params.append(category)
        idx += 1

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    return await _select(
        f"SELECT * FROM dataset_registry {where} ORDER BY category, table_name",
        tuple(params)
    )


@router.get("/registry/{table_name}", summary="Get a single dataset entry")
async def get_registry_entry(table_name: str):
    """Get detailed information about a specific dataset."""
    result = await _select(
        "SELECT * FROM dataset_registry WHERE table_name = $1",
        (table_name,)
    )
    rows = result.get('rows', [])
    if not rows:
        return JSONResponse(status_code=404,
                            content={"error": f"Dataset '{table_name}' not found"})
    return {"dataset": rows[0]}


@router.patch("/registry/{table_name}", summary="Update a dataset entry", dependencies=_KEY)
async def update_registry_entry(
    table_name: str,
    is_active: Optional[bool] = None,
    ingestion_mode: Optional[str] = None,
    natural_key: Optional[str] = None,
    needs_normalization: Optional[bool] = None,
    refresh_strategy: Optional[str] = None,
):
    """Update fields on a dataset registry entry."""
    updates = {}
    if is_active is not None:
        updates['is_active'] = is_active
    if ingestion_mode is not None:
        updates['ingestion_mode'] = ingestion_mode
    if natural_key is not None:
        updates['natural_key'] = natural_key
    if needs_normalization is not None:
        updates['needs_normalization'] = needs_normalization

    if not updates:
        return JSONResponse(status_code=400,
                            content={"error": "No fields to update"})

    sets = []
    vals = [table_name]
    for i, (k, v) in enumerate(updates.items(), 2):
        sets.append(f"{k} = ${i}")
        vals.append(v)

    await PostgresModelAsync.execute(
        f"UPDATE dataset_registry SET {', '.join(sets)} WHERE table_name = $1",
        tuple(vals)
    )
    return {"result": "OK", "updated": list(updates.keys())}


# =============================================================================
# Cached Homepage Stats
# =============================================================================

@router.get("/globstats", summary="Cached homepage statistics")
async def get_cached_glob_stats():
    """Return pre-computed homepage stats from the cached_stats table.

    Rebuilt daily by the scheduler after each data check cycle.
    """
    result = await _select(
        "SELECT stats, computed_at FROM cached_stats WHERE id = 1")
    rows = result.get("rows", []) if isinstance(result, dict) else result
    if not rows:
        return {"error": "Stats not yet computed", "stats": {}}
    import json as _json
    row = rows[0]
    stats = _json.loads(row['stats']) if isinstance(row['stats'], str) else row['stats']
    stats['_computed_at'] = row.get('computed_at', '')
    return stats


@router.get("/dataset-counts", summary="Live dataset/record counts from the registry")
async def get_dataset_counts():
    """Return live dataset count, total records, and latest update timestamp.

    Uses a direct DB connection (not the shared pool) to avoid contention
    during startup when the briefing cache rebuild saturates the pool.
    """
    import asyncpg
    from config import Config
    from modules import dbcreds
    try:
        conn = await asyncpg.connect(
            **dbcreds.settings(Config.db),
            timeout=10, statement_cache_size=0)
        try:
            row = await conn.fetchrow(
                """SELECT count(*) as total_datasets_no,
                          COALESCE(SUM(estimated_rows), 0)::bigint as total_records_no,
                          MAX(last_ingested_at) as latest_update
                   FROM dataset_registry
                   WHERE estimated_rows > 0""")
            return {
                "total_datasets_no": row['total_datasets_no'],
                "total_records_no": row['total_records_no'],
                "latest_update": row['latest_update'].isoformat() if row['latest_update'] else None
            }
        finally:
            await conn.close()
    except Exception as e:
        return {"total_datasets_no": 0, "total_records_no": 0, "latest_update": None, "error": str(e)}


# =============================================================================
# Data Health Dashboard
# =============================================================================

UNREGISTERED_SQL = """
    SELECT lower(l.table_name) AS t, max(l.ingested_at)::date AS last_loaded
    FROM ingestion_log l
    WHERE l.status = 'success' AND l.ingested_at > now() - interval '400 days'
      AND NOT EXISTS (SELECT 1 FROM dataset_registry r WHERE lower(r.table_name) = lower(l.table_name))
    GROUP BY 1 ORDER BY 1
"""


@router.get("/health", summary="Data health dashboard")
async def data_health():
    """
    Comprehensive data health view combining registry, ingestion log,
    and unmapped entity counts.

    Returns each dataset with status indicators:
    - 🟢 Active: our dataset was updated after source was last updated
    - 🟡 Update Needed: source has newer data than our last ingestion
    - 🔴 Error: last check failed, dataset is empty, or never ingested
    """
    # Get registry with latest ingestion info + actual Postgres row counts
    registry = await _select("""
        SELECT
            r.*,
            (SELECT COUNT(*) FROM unmapped_entities u
             WHERE u.table_name = r.table_name
               AND u.resolved_at IS NULL) as unmapped_count,
            (SELECT MAX(ingested_at) FROM ingestion_log l
             WHERE l.table_name = r.table_name
               AND l.status = 'success') as log_last_ingested,
            (SELECT status FROM ingestion_log l
             WHERE l.table_name = r.table_name
             ORDER BY l.ingested_at DESC, l.id DESC LIMIT 1) as last_status,
            (SELECT c.reltuples::bigint FROM pg_class c
             JOIN pg_namespace n ON c.relnamespace = n.oid
             WHERE c.relname = r.table_name AND n.nspname = 'public') as actual_row_count,
            (SELECT pg_size_pretty(pg_total_relation_size(c.oid))
             FROM pg_class c
             JOIN pg_namespace n ON c.relnamespace = n.oid
             WHERE c.relname = r.table_name AND n.nspname = 'public') as actual_table_size
        FROM dataset_registry r
        WHERE r.is_active = TRUE AND r.source_type != 'internal'
        ORDER BY r.category, r.table_name
    """)

    rows = registry.get('rows', [])
    now = datetime.now(timezone.utc)

    # ⚠ Tables that LOADED but have no registry row at all are invisible here,
    # unpolled by the scheduler, and on no health page: 5 normalizer tables were,
    # until 2026-10-03 (setup_data_pipeline.NORMALIZER_DATASETS). Listed, so the
    # next one is seen rather than discovered. A deactivated row still counts as
    # registered: that is a decision, not a gap.
    unregistered = (await _select(UNREGISTERED_SQL)).get('rows', [])

    # The City file each table was last loaded from (modules/provenance). A table
    # with no row carries `source_file: None` -- NOT recorded, never "unchanged".
    source_files = {}
    try:
        exists = (await _select(provenance.EXISTS_SQL)).get('rows') or []
        if exists and exists[0].get('ok'):
            source_files = provenance.latest_by_table((await _select(provenance.LATEST_SQL)).get('rows'))
    except Exception as e:  # noqa: BLE001 - the health page must render without it
        logger.error("[health] source provenance unavailable: %s", exc_str(e))

    def _parse_ts(ts):
        """Parse a timestamp string or datetime into a tz-aware datetime."""
        if not ts:
            return None
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts.replace('Z', '+00:00'))
            except ValueError:
                return None
        if not getattr(ts, 'tzinfo', None):
            ts = ts.replace(tzinfo=timezone.utc)
        return ts

    def _format_age(ts, now):
        """Format a timestamp as a human-readable relative label."""
        if not ts:
            return '—'
        days = (now - ts).days
        if days <= 0:
            return 'Today'
        elif days == 1:
            return '1d ago'
        else:
            return f'{days}d ago'

    for row in rows:
        row['source_file'] = source_files.get((row.get('table_name') or '').lower())
        # Build S3 URL from s3_key
        s3_key = row.get('s3_key')
        row['s3_url'] = (
            f"https://databook2.s3.amazonaws.com/{s3_key}" if s3_key else None
        )

        # Parse timestamps
        last_ingested = _parse_ts(row.get('last_ingested_at'))
        log_ingested = _parse_ts(row.get('log_last_ingested'))
        last_updated = max(filter(None, [last_ingested, log_ingested]), default=None)
        last_checked = _parse_ts(row.get('last_checked_at'))
        source_updated = _parse_ts(row.get('last_source_updated_at'))
        actual_rows = row.get('actual_row_count') or 0
        last_status = row.get('last_status', '')
        last_error = row.get('last_error', '')
        source_type = row.get('source_type', '')

        # Human-readable labels
        row['last_checked_label'] = _format_age(last_checked, now)
        row['last_updated_label'] = _format_age(last_updated, now)
        row['source_updated_label'] = _format_age(source_updated, now)

        # ── Status logic ──────────────────────────────────────────
        # Ignore stale/false-positive errors:
        #   - "HTTP 200" stored as error is not a real error
        #   - If data was successfully ingested AFTER the error, treat as resolved
        real_error = last_error and last_error.strip().upper() != 'HTTP 200'
        # ⚠ Two markers are recorded independently of an ingest and cleared only by their own
        # success, so an ingest never makes them stale: a failed metadata poll (the source may have
        # been retired) and post-ingest hooks still owed. They were hidden for every dataset ever
        # ingested (review 2026-11-14 M5). Names: data_scheduler.METADATA_POLL_FAILED / HOOKS_PENDING.
        if real_error and last_updated and not last_error.startswith(LIVE_ERROR_MARKERS):
            # Error happened but data was ingested — stale error, ignore
            real_error = False

        # Internal datasets have no external source — skip status
        if source_type == 'internal':
            row['status'] = 'none'
            row['status_label'] = '—'
        # Never ingested
        elif not last_updated:
            if real_error:
                row['status'] = 'error'
                row['status_label'] = 'Potential Issue'
            else:
                row['status'] = 'error'
                row['status_label'] = 'Never ingested'
        # Has error and no successful ingestion
        elif real_error:
            row['status'] = 'error'
            row['status_label'] = 'Potential Issue'
        elif actual_rows == 0:
            row['status'] = 'error'
            row['status_label'] = 'Empty'
        # Update Needed: source was updated after our last ingestion
        elif source_updated and last_updated < source_updated:
            row['status'] = 'update_needed'
            row['status_label'] = 'Update Needed'
        # Active: our data is current (or no source timestamp to compare)
        else:
            row['status'] = 'active'
            row['status_label'] = 'Active'

    # Map table_name → site sections (derived from dataset config files)
    # Source: OrgsDatasets.php, TitlesDatasets.php, ProjectsDatasets.php,
    #         DistDatasets.php, SchoolDatasets.php, CROLDatasets.php,
    #         AuctionsDatasets.php, UnDatasets.php, ProcurementController.php
    SECTION_MAP = {
        # ── Organizations (OrgsDatasets.php) ──────────────────────
        'expensebudgetonnycopendata': ['Organizations'],
        'capitalprojectsdollarscomp': ['Organizations', 'Projects', 'Districts'],
        'benefitsapi': ['Organizations'],
        'nycgreenbook': ['Organizations', 'People'],
        'agencypmi': ['Organizations'],
        'budgetrequestsregister': ['Organizations', 'Districts'],
        'nycjobs': ['Organizations', 'Titles'],
        'facilitydb': ['Organizations', 'Districts'],
        'onenycindicators': ['Organizations'],
        'fy2021mmragencyperformance': ['Organizations'],
        'fy2021mmragencyresources': ['Organizations'],
        'locallaw251': ['Organizations'],
        'nyccouncildiscretionaryfunding': ['Organizations', 'Districts'],
        'council_discretionary_public': ['Organizations', 'Districts'],
        'opendatareleasetracker': ['Organizations'],
        'expenseplan': ['Organizations'],
        'headcountactualsfunding': ['Organizations'],
        'expenseactualsfunding': ['Organizations'],
        'additionalcostsallocation': ['Organizations'],
        'govpublist': ['Organizations'],
        'govpubrequired': ['Organizations'],
        'fteheadcount': ['Organizations'],
        'positionschedule': ['Organizations', 'Titles'],
        'll18payanddemo': ['Organizations'],
        'civillist': ['Organizations', 'People', 'Titles'],
        'civillistactive': ['Organizations', 'People', 'Titles'],
        'publishedwebsitedata': ['Organizations'],
        'payrolldata': ['Organizations', 'People'],
        'resourcesmmr': ['Organizations'],
        'crol': ['Organizations', 'Notices'],
        # ── Titles (TitlesDatasets.php) ───────────────────────────
        # positionschedule, nycjobs, civillist, civillistactive already above
        'nyccivilservicetitles': ['Titles'],
        # ── People (People.php controller) ────────────────────────
        # civillist, civillistactive, payrolldata, nycgreenbook already above
        # ── Projects (ProjectsDatasets.php, Projects.php) ─────────
        'capitalprojectslist': ['Projects'],
        'capitalprojectsdollars': ['Projects'],
        'capitalprojectscommitments': ['Projects'],
        'capitalprojectsmilestones': ['Projects'],
        'capitalstrategy': ['Projects'],
        'capitalbudget': ['Projects'],
        'capitalcommitmentplan': ['Projects'],
        'capprojectsbudgetandspend': ['Projects'],
        'capprojectsbudgetsandschedule': ['Projects'],
        'capprojectsbudgetspendhistory': ['Projects'],
        'capprojectsschedulehistory': ['Projects'],
        'ceqrprojectlocation': ['Projects'],
        'ceqrprojectmilestones': ['Projects'],
        # ── Districts (DistDatasets.php) ──────────────────────────
        # budgetrequestsregister, facilitydb, nyccouncildiscretionaryfunding,
        # capitalprojectsdollarscomp, scacapitalprojectschedules
        # already above
        'scademostats': ['Districts'],
        'demographics': ['Districts', 'Schools'],
        'councilstatcases': ['Districts'],
        'ccmembers': ['Districts'],
        'nyccommunityboards': ['Districts'],
        # ── Schools (SchoolDatasets.php) ──────────────────────────
        'school_register': ['Schools', 'Districts'],
        'attendance': ['Schools'],
        'scaenrollmentcapacity': ['Schools'],
        'temphousing': ['Schools'],
        'guidancecounsellors': ['Schools'],
        'dohmhinspections': ['Schools'],
        'scaactiveprojects': ['Schools'],
        'scacapitalprojectschedules': ['Schools', 'Districts'],
        'scaschoolprograms': ['Schools'],
        'scacurrentplan': ['Schools'],
        'scaaddedprojects': ['Schools'],
        'schoolcampus': ['Schools'],
        # ── Notices (CROLDatasets.php) ────────────────────────────
        # crol already above
        # ── Procurement (ProcurementController.php) ───────────────
        'contracts': ['Procurement'],
        'solicitations': ['Procurement'],
        'vendors': ['Procurement'],
        'passport': ['Procurement'],
        'passport_contracts': ['Procurement'],
        'passport_solicitations': ['Procurement'],
        # ── Other ─────────────────────────────────────────────────
        'auctions': ['Notices'],
        'ft_fte_staff_levels': ['Organizations'],
        'll18payanddemoreport': ['Organizations'],
        'expenseactualsfundingtest': ['Organizations'],
        'streetandhighwayblock': ['Districts'],
        'streetandhighwayintersection': ['Districts'],
        'websitedata': ['Organizations'],
    }

    # Fetch normalizer task/alert count per dataset.
    #
    # ⚠ This reported 0 for everything. /tasks returns {"tasks": [...]}, a DICT,
    # and the old code did `for t in resp.json()` — iterating a dict yields its
    # KEYS, so `t.get(...)` raised AttributeError on the string "tasks" and the
    # bare `except: pass` swallowed it. Measured 2026-07-29: 2 unresolved tasks
    # existed while /pipeline/health and the admin Data Health page both showed
    # "total_alerts: 0". A failure here must be visible, not silent.
    normalizer_alerts = {}
    # ⚠ None until the normalizer ANSWERED: an unreachable normalizer still summed to
    # `total_alerts: 0`, a clean bill from a check that never ran (review 2026-11-14 L34). The
    # counts are then null, `alerts_status` says "unknown" and `alerts_error` why.
    alerts_error = None
    try:
        import httpx
        base = os.environ.get(
            "NORMALIZER_BASE_URL", "https://normalize.databook.nyc")
        async with httpx.AsyncClient(timeout=5) as client:
            resp = await client.get(f"{base.rstrip('/')}/tasks")
            if resp.status_code == 200:
                payload = resp.json()
                tasks = (payload.get('tasks', [])
                         if isinstance(payload, dict) else payload)
                for t in tasks:
                    if not isinstance(t, dict):
                        continue
                    ds_id = t.get('dataset_id')
                    if ds_id and not t.get('resolved'):
                        normalizer_alerts[ds_id] = (
                            normalizer_alerts.get(ds_id, 0) + 1
                        )
            else:
                alerts_error = f"normalizer /tasks returned HTTP {resp.status_code}"
                print(f"[health] {alerts_error}; alert counts unavailable")
    except Exception as e:
        # Normalizer may genuinely be down — but say so rather than reporting 0
        # unresolved tasks as though that were a measurement.
        alerts_error = f"normalizer /tasks unreachable ({type(e).__name__})"
        print(f"[health] normalizer /tasks unreachable ({type(e).__name__}: "
              f"{e}); alert counts unavailable")
    alerts_known = alerts_error is None

    for row in rows:
        tn = row.get('table_name', '')
        row['sections'] = SECTION_MAP.get(tn, [])
        nid = row.get('normalizer_dataset_id')
        row['alert_count'] = (normalizer_alerts.get(nid, 0) if alerts_known else None) if nid else 0

    # Summary stats
    active = sum(1 for r in rows if r.get('status') == 'active')
    update_needed = sum(1 for r in rows if r.get('status') == 'update_needed')
    error = sum(1 for r in rows if r.get('status') == 'error')
    total_alerts = sum(r.get('alert_count') or 0 for r in rows) if alerts_known else None

    # Flag rows where estimated vs actual row count diverges
    mismatched = 0
    for row in rows:
        est = row.get('estimated_rows') or 0
        actual = row.get('actual_row_count') or 0
        if est > 0 and actual == 0:
            row['sync_status'] = 'not_imported'
        elif est > 0 and abs(est - actual) > max(est * 0.05, 10):
            row['sync_status'] = 'mismatch'
            mismatched += 1
        else:
            row['sync_status'] = 'ok'

    return {
        "summary": {
            "unregistered_tables": [
                {"table_name": u["t"], "last_loaded": str(u["last_loaded"])} for u in unregistered],
            "total_datasets": len(rows),
            "active": active,
            "update_needed": update_needed,
            "error": error,
            "total_alerts": total_alerts,
            "alerts_status": "known" if alerts_known else "unknown",
            "alerts_error": alerts_error,
            "row_count_mismatches": mismatched,
            "checked_at": now.isoformat(),
        },
        "datasets": rows,
    }


@router.get("/verify", summary="Verify S3 ↔ Postgres sync")
async def verify_sync():
    """Compare estimated row counts against actual Postgres rows.

    Why: Detects silent import failures where data reached S3 but
    wasn't fully loaded into Postgres (e.g., 502 timeouts).
    """
    result = await _select("""
        SELECT
            r.table_name,
            r.display_name,
            r.estimated_rows,
            r.s3_key,
            CASE WHEN EXISTS (
                SELECT 1 FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE c.relname = r.table_name AND n.nspname = 'public'
            ) THEN TRUE ELSE FALSE END as table_exists,
            COALESCE(
                (SELECT c.reltuples::bigint FROM pg_class c
                 JOIN pg_namespace n ON c.relnamespace = n.oid
                 WHERE c.relname = r.table_name AND n.nspname = 'public'),
                0
            ) as actual_rows,
            pg_size_pretty(CASE WHEN EXISTS (
                SELECT 1 FROM pg_class c
                JOIN pg_namespace n ON c.relnamespace = n.oid
                WHERE c.relname = r.table_name AND n.nspname = 'public'
            ) THEN pg_total_relation_size(r.table_name::regclass)
            ELSE 0 END) as table_size
        FROM dataset_registry r
        WHERE r.is_active = TRUE
        ORDER BY r.table_name
    """)

    rows = result.get('rows', [])
    issues = []
    for row in rows:
        est = row.get('estimated_rows') or 0
        actual = row.get('actual_rows') or 0
        s3 = row.get('s3_key')

        if not row.get('table_exists'):
            row['issue'] = 'table_missing'
            issues.append(row)
        elif s3 and est > 0 and actual == 0:
            row['issue'] = 'empty_table'
            issues.append(row)
        elif est > 0 and abs(est - actual) > max(est * 0.05, 10):
            row['issue'] = 'row_count_mismatch'
            row['difference'] = est - actual
            issues.append(row)
        else:
            row['issue'] = None

    return {
        "total_datasets": len(rows),
        "issues_found": len(issues),
        "issues": issues,
        "all_datasets": rows,
    }



# ⚠ /pipeline/sync-check is RETIRED (review 2026-11-14 L5, owner): it compared the registry with
# the pre-June Lightsail normalizer at a hardcoded IP, deleted 2026-10-12, so it
# could only ever report that it had not checked. The normalizer now runs on the box
# (/opt/normalizer). test_retired_sync_check.py.


@router.post("/auto-populate", summary="Auto-populate missing normalizer configs", dependencies=_KEY)
async def auto_populate():
    """Find registry datasets with no normalizer config and create them.

    Why: Some datasets in the registry reference normalizer_dataset_ids
    that don't exist. This creates the basic config (data_url, output_path)
    and generates a review task for src_txt_flds in the normalizer.
    """
    import aiohttp
    import os
    import re

    # No default: the old one was the deleted Lightsail box (review 2026-11-14 L5).
    normalizer_url = os.environ.get("NORMALIZER_URL", "").strip().rstrip("/")
    if not normalizer_url:
        return JSONResponse(status_code=503, content={"error": "NORMALIZER_URL is not set"})

    # Get registry entries with normalizer IDs
    registry = await _select("""
        SELECT table_name, display_name, normalizer_dataset_id,
               socrata_id, source_type
        FROM dataset_registry
        WHERE is_active = TRUE AND normalizer_dataset_id IS NOT NULL
        ORDER BY table_name
    """)
    reg_rows = registry.get('rows', [])

    # Get existing normalizer dataset IDs
    normalizer_ids = set()
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{normalizer_url}/datasets",
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    dsets = data.get('datasets', data)
                    if isinstance(dsets, list):
                        normalizer_ids = {
                            d['id'] for d in dsets
                            if isinstance(d, dict) and 'id' in d
                        }
    except Exception as e:
        return JSONResponse(
            status_code=502,
            content={"error": f"Cannot reach normalizer: {e}"})

    # Find orphaned entries
    orphans = []
    for row in reg_rows:
        nid = row.get('normalizer_dataset_id')
        if nid and nid not in normalizer_ids:
            sid = row.get('socrata_id', '')
            table = row.get('table_name', '')

            # Derive data_url from socrata_id
            data_url = ""
            if sid:
                data_url = (
                    f"https://data.cityofnewyork.us/api/views/"
                    f"{sid}/rows.csv?accessType=DOWNLOAD"
                )

            # Derive output_path from table_name (CamelCase + .csv)
            parts = re.split(r'[_\-]', table)
            camel = ''.join(p.capitalize() for p in parts)
            output_path = f"{camel}.csv"

            orphans.append({
                "id": nid,
                "name": row.get('display_name') or table,
                "data_url": data_url,
                "output_path": output_path,
                "socrata_id": sid,
            })

    if not orphans:
        return {
            "created": 0,
            "message": "All normalizer configs exist — nothing to populate",
        }

    # Send to normalizer's /auto-populate
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{normalizer_url}/auto-populate",
                json=orphans,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                result = await resp.json()
                return {
                    "created": result.get("created", 0),
                    "datasets": result.get("datasets", []),
                    "orphans_found": len(orphans),
                }
    except Exception as e:
        return JSONResponse(
            status_code=502,
            content={"error": f"Normalizer /auto-populate failed: {e}"})


# =============================================================================
# Unmapped Entities
# =============================================================================

@router.get("/unmapped", summary="List unmapped entities")
async def list_unmapped(
    table_name: Optional[str] = None,
    resolved: bool = False,
    limit: int = 100,
):
    """
    Get unmapped entities, optionally filtered by dataset.

    By default returns only unresolved entities.
    """
    conditions = []
    params = []
    idx = 1

    if table_name:
        conditions.append(f"table_name = ${idx}")
        params.append(table_name)
        idx += 1

    if not resolved:
        conditions.append("resolved_at IS NULL")

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    return await _select(
        f"""SELECT * FROM unmapped_entities {where}
            ORDER BY first_seen_at DESC, id DESC LIMIT ${idx}""",
        tuple(params) + (limit,)
    )


@router.post("/unmapped/{entity_id}/resolve", summary="Mark entity as resolved", dependencies=_KEY)
async def resolve_unmapped(entity_id: Int4Id, notes: str = ""):
    """Mark an unmapped entity as resolved after manual mapping."""
    await PostgresModelAsync.execute("""
        UPDATE unmapped_entities
        SET resolved_at = NOW(), resolution_notes = $2
        WHERE id = $1
    """, (entity_id, notes))
    return {"result": "OK", "entity_id": entity_id}


# =============================================================================
# City Briefing Feed
# =============================================================================

# In-memory briefing cache — rebuilt every 6 hours via background task.
_briefing_cache = {"data": [], "computed_at": None}


async def _build_briefing():
    """Build the briefing data by querying all sections.

    Called by the background scheduler — never by the endpoint directly.
    """
    import asyncpg
    from config import Config
    from modules import dbcreds
    from datetime import datetime

    print("[briefing] Building briefing cache...", flush=True)

    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    await conn.execute("SET statement_timeout = '60s'")

    items = []

    async def _bq(sql):
        """Run a briefing query with the dedicated connection."""
        rows = await conn.fetch(sql)
        result = []
        for r in rows:
            try:
                result.append({k: v.strip() if isinstance(v, str) else v for k, v in dict(r).items()})
            except Exception:
                pass
        return result

    try:
        # ── 1. Public Hearings & Meetings (CROL events) ──
        try:
            rows = await _bq(
                """SELECT "EventDate", "SectionName", "ShortTitle", "RequestID",
                          "wegov-org-name"
                   FROM crol
                   WHERE "SectionName" = 'Public Hearings and Meetings'
                     AND "EventDate" <> ''
                     AND "EventDate" ~ '^[0-9]{1,2}/'
                     AND TO_DATE(SPLIT_PART("EventDate", ' ', 1), 'MM/DD/YYYY')
                         >= (now() AT TIME ZONE 'America/New_York')::date - 7
                     AND TO_DATE(SPLIT_PART("EventDate", ' ', 1), 'MM/DD/YYYY')
                         <= (now() AT TIME ZONE 'America/New_York')::date + 7
                   ORDER BY TO_DATE(SPLIT_PART("EventDate", ' ', 1), 'MM/DD/YYYY'), ctid
                   LIMIT 200"""
            )
            # ⚠ The window is NEW YORK's 7 days either side (the database clock is UTC),
            # and it is never cut: a 15-row limit over a date-ascending order kept the
            # OLDEST fifteen, so upcoming hearings fell off the feed (1 shown for a day
            # with 31 upcoming in the week, 2026-10-13). 200 is a guard, not a page size.
            # The time is crolnotice.event_when's: a midnight EventDate is the source's
            # "no time given", never "12:00 AM" (defect 10's rule).
            for r in rows:
                dt_raw = r.get("EventDate", "")
                try:
                    from datetime import datetime as _dt
                    iso = _dt.strptime(dt_raw.split(" ")[0], "%m/%d/%Y").strftime("%Y-%m-%d") if dt_raw else None
                except Exception:
                    iso = None
                when = crolnotice.event_when(dt_raw)
                hm = when.split(" ", 1)[1] if when.endswith(("AM", "PM")) else ""   # "10:00 AM", or none
                items.append({
                    "s": "hearing",
                    "title": crolnotice.title(r),
                    "agency": _agency_abbr(r.get("wegov-org-name")),
                    "date": iso,
                    "time": hm,
                    "context": f"City Record #{r.get('RequestID', '')}",
                    "amount": None,
                    "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{r.get('RequestID', '')}"
                })
        except Exception as e:
            print(f"[briefing] hearings error: {exc_str(e)}", flush=True)

        # ── 2. Rules & Regulations (CROL Agency Rules) ──
        try:
            rows = await _bq(
                """SELECT "StartDate", "ShortTitle", "RequestID",
                          "wegov-org-name", "TypeOfNoticeDescription"
                   FROM crol
                   WHERE "SectionName" = 'Agency Rules'
                     AND "StartDate" <> ''
                     AND "StartDate" ~ '^[0-9]{1,2}/'
                     AND TO_DATE(SPLIT_PART("StartDate", ' ', 1), 'MM/DD/YYYY')
                         >= current_date - interval '7 days'
                   ORDER BY TO_DATE(SPLIT_PART("StartDate", ' ', 1), 'MM/DD/YYYY') DESC, ctid
                   LIMIT 15"""
            )
            for r in rows:
                sd = r.get("StartDate", "")
                try:
                    from datetime import datetime as _dt
                    iso = _dt.strptime(sd.split(" ")[0], "%m/%d/%Y").strftime("%Y-%m-%d") if sd else None
                except Exception:
                    iso = None
                notice_type = r.get("TypeOfNoticeDescription", "")
                prefix = "Adopted: " if "adopt" in notice_type.lower() else "Proposed: " if "propos" in notice_type.lower() else ""
                items.append({
                    "s": "rules",
                    "title": f"{prefix}{(r.get('ShortTitle') or 'Untitled')[:110]}",
                    "agency": _agency_abbr(r.get("wegov-org-name")),
                    "date": iso,
                    "time": None,
                    "context": notice_type[:80] if notice_type else None,
                    "amount": None,
                    "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{r.get('RequestID', '')}"
                })
        except Exception as e:
            print(f"[briefing] rules error: {exc_str(e)}", flush=True)

        # ── 3. Contracts (recently started or ending) ──
        try:
            rows = await _bq(
                """SELECT contract_id, ctr_id, contract_title, vendor_name, agency,
                          award_amount, status, start_date, end_date
                   FROM contracts
                   WHERE (
                       start_date ~ '^[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}$'
                       AND TO_DATE(start_date, 'MM/DD/YYYY')
                           BETWEEN current_date - interval '7 days'
                               AND current_date + interval '7 days'
                   ) OR (
                       end_date ~ '^[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}$'
                       AND TO_DATE(end_date, 'MM/DD/YYYY')
                           BETWEEN current_date
                               AND current_date + interval '7 days'
                   )
                   ORDER BY ABS(TO_DATE(start_date, 'MM/DD/YYYY') - current_date),
                          award_amount DESC NULLS LAST, ctid
                   LIMIT 15"""
            )
            for r in rows:
                sd = r.get("start_date", "")
                ed = r.get("end_date", "")
                try:
                    from datetime import datetime as _dt
                    dt_str = _dt.strptime(sd, "%m/%d/%Y").strftime("%Y-%m-%d") if sd and '/' in sd else None
                except Exception:
                    dt_str = None
                if not dt_str:
                    try:
                        dt_str = _dt.strptime(ed, "%m/%d/%Y").strftime("%Y-%m-%d") if ed and '/' in ed else None
                    except Exception:
                        dt_str = None
                amt = r.get("award_amount")
                amt_str = _format_amount(amt) if amt else None
                ctr_id = r.get("ctr_id") or r.get("contract_id")
                items.append({
                    "s": "contracts",
                    "title": (r.get("contract_title") or "Untitled")[:120],
                    "agency": _agency_abbr(r.get("agency")),
                    "date": dt_str,
                    "time": None,
                    "context": f"Vendor: {(r.get('vendor_name') or 'N/A')[:40]} · {r.get('status', '')}",
                    "amount": amt_str,
                    "url": f"/procurement/contract/{ctr_id}" if ctr_id else "/procurement/contracts"
                })
        except Exception as e:
            print(f"[briefing] contracts error: {exc_str(e)}", flush=True)

        # ── 4. Solicitations (due within ±7 days) ──
        try:
            rows = await _bq(
                f"""SELECT "EPIN", "Procurement Name", "Agency", "Due Date",
                          "RFx Status", "Procurement Method"
                   FROM solicitations
                   WHERE "Due Date" IS NOT NULL AND "Due Date" != ''
                     AND TO_DATE(SPLIT_PART("Due Date", ' ', 1), 'MM/DD/YYYY')
                         BETWEEN current_date - interval '7 days'
                             AND current_date + interval '7 days'
                   ORDER BY {solicitationscope.sql_date('"Due Date"')} ASC NULLS LAST, ctid
                   LIMIT 20"""
            )
            for r in rows:
                due_raw = r.get("Due Date", "")
                try:
                    from datetime import datetime as _dt
                    dt_str = _dt.strptime(due_raw.split(' ')[0], "%m/%d/%Y").strftime("%Y-%m-%d")
                except Exception:
                    dt_str = None
                items.append({
                    "s": "solicitations",
                    "title": f"{r.get('Procurement Method', 'RFP')}: {(r.get('Procurement Name') or 'Untitled')[:100]}",
                    "agency": _agency_abbr(r.get("Agency")),
                    "date": dt_str,
                    "time": due_raw.split(' ', 1)[1] if ' ' in due_raw else None,
                    "context": f"Due: {due_raw} · {r.get('RFx Status', '')}",
                    "amount": None,
                    "url": f"/procurement/solicitation/{r.get('EPIN', '')}" if r.get('EPIN') else "/procurement/solicitations"
                })
        except Exception as e:
            print(f"[briefing] solicitations error: {exc_str(e)}", flush=True)

        # ── 5. Jobs (recently posted) ──
        try:
            rows = await _bq(
                """SELECT "Job ID", "Agency", "Business Title", "Salary Range From",
                          "Salary Range To", "Salary Frequency", "Posting Date", "Job Category"
                   FROM nycjobs
                   WHERE "Posting Date" IS NOT NULL
                     AND "Posting Date"::date >= current_date - interval '7 days'
                   ORDER BY "Posting Date" DESC, ctid
                   LIMIT 15"""
            )
            for r in rows:
                dt = r.get("Posting Date")
                try:
                    from datetime import datetime as _dt
                    dt_iso = _dt.strptime(str(dt).split(' ')[0], "%m/%d/%Y").strftime("%Y-%m-%d") if dt else None
                except Exception:
                    dt_iso = dt.strftime("%Y-%m-%d") if hasattr(dt, 'strftime') else str(dt)[:10] if dt else None
                sal_lo = r.get("Salary Range From")
                sal_hi = r.get("Salary Range To")
                sal_str = None
                try:
                    if sal_lo and sal_hi:
                        sal_str = f"${int(float(sal_lo)):,}-${int(float(sal_hi)):,}"
                    elif sal_lo:
                        sal_str = f"${int(float(sal_lo)):,}+"
                except (ValueError, TypeError):
                    pass
                items.append({
                    "s": "jobs",
                    "title": (r.get("Business Title") or "Untitled")[:120],
                    "agency": _agency_abbr(r.get("Agency")),
                    "date": dt_iso,
                    "time": None,
                    "context": f"Salary: {sal_str or 'N/A'} · {r.get('Job Category', '')[:30]}",
                    "amount": None,
                    "url": f"https://cityjobs.nyc.gov/jobs?q={r.get('Job ID', '')}"
                })
        except Exception as e:
            print(f"[briefing] jobs error: {exc_str(e)}", flush=True)

        # ── 6. Personnel Changes (CROL) ──
        try:
            rows = await _bq(
                """SELECT "StartDate", "ShortTitle", "RequestID", "wegov-org-name"
                   FROM crol
                   WHERE "SectionName" = 'Changes in Personnel'
                     AND "StartDate" <> ''
                     AND "StartDate" ~ '^[0-9]{1,2}/'
                     AND TO_DATE(SPLIT_PART("StartDate", ' ', 1), 'MM/DD/YYYY')
                         >= current_date - interval '7 days'
                   ORDER BY TO_DATE(SPLIT_PART("StartDate", ' ', 1), 'MM/DD/YYYY') DESC, ctid
                   LIMIT 10"""
            )
            for r in rows:
                sd = r.get("StartDate", "")
                try:
                    from datetime import datetime as _dt
                    iso = _dt.strptime(sd.split(" ")[0], "%m/%d/%Y").strftime("%Y-%m-%d") if sd else None
                except Exception:
                    iso = None
                items.append({
                    "s": "personnel",
                    "title": (r.get("ShortTitle") or "Untitled")[:120],
                    "agency": _agency_abbr(r.get("wegov-org-name")),
                    "date": iso,
                    "time": None,
                    "context": f"City Record #{r.get('RequestID', '')}",
                    "amount": None,
                    "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{r.get('RequestID', '')}"
                })
        except Exception as e:
            print(f"[briefing] personnel error: {exc_str(e)}", flush=True)

        # ── 7. New Vendors (first-time contract appearance) ──
        # ⚠⚠ NO `LEFT JOIN vendors`, and here the cost of one would be a DROPPED
        # ITEM, not just a repeated one. 48 vendor names hold more than one row in
        # `vendors` (PASSPort duplicate registrations — ABSORB SOFTWARE INC is
        # 1871820/FNR0000088 and 2073456/FNR0000453, identical otherwise), so the
        # join returned such a contract TWICE — and this query is `LIMIT 10`, so the
        # second copy pushes a real new vendor off the briefing entirely.
        #
        # ⚠ MEASURED, AND THIS ONE IS LATENT RATHER THAN LIVE — say so rather than
        # claiming a fix that shows up: all 14 ambiguous names that hold contracts
        # debuted between 2016 and 2024-08, NONE in the last year, and today's window
        # holds 0 new-vendor rows at all. It fires the first time a newly
        # duplicate-registered vendor's first contract lands in the +/-7-day window.
        # Fixed because the mechanism is identical and the consequence here is worse,
        # not because a figure moves today.
        #
        # ⚠ The map is fetched through `_bq`, on the briefing's own dedicated
        # connection, using vendorids.SQL — NOT a second copy of that query. A
        # different spelling of `lower(trim(...))` on either side and the map
        # resolves nothing, silently.
        try:
            vendor_ids = vendorids.from_rows(await _bq(vendorids.SQL))
            rows = await _bq(
                """SELECT v.vendor_name, v.agency, v.contract_title,
                          v.award_amount, v.start_date, v.ctr_id, v.contract_id
                   FROM contracts v
                   WHERE v.start_date ~ '^[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}$'
                     AND TO_DATE(v.start_date, 'MM/DD/YYYY')
                         BETWEEN current_date - interval '7 days'
                             AND current_date + interval '7 days'
                     AND NOT EXISTS (
                         SELECT 1 FROM contracts older
                         WHERE older.vendor_name = v.vendor_name
                           AND older.start_date ~ '^[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}$'
                           AND TO_DATE(older.start_date, 'MM/DD/YYYY')
                               < current_date - interval '7 days'
                     )
                   ORDER BY v.award_amount DESC NULLS LAST, v.ctid
                   LIMIT 10"""
            )
            for r in rows:
                sd = r.get("start_date", "")
                try:
                    from datetime import datetime as _dt
                    dt_str = _dt.strptime(sd, "%m/%d/%Y").strftime("%Y-%m-%d")
                except Exception:
                    dt_str = None
                amt = r.get("award_amount")
                ctr_id = r.get("ctr_id") or r.get("contract_id")
                # ⚠ None for a name resolving to two supplier ids, and the existing
                # fallback below is the RIGHT answer for that: the contract page is a
                # real destination, where an arbitrary one of two companies is a
                # wrong claim. No downstream change needed.
                passport_id = vendor_ids.get(vendorids.key(r.get("vendor_name")))
                if passport_id:
                    url = f"/procurement/vendor/{passport_id}"
                elif ctr_id:
                    url = f"/procurement/contract/{ctr_id}"
                else:
                    url = "/procurement/vendors"
                items.append({
                    "s": "vendors",
                    "title": f"New vendor: {(r.get('vendor_name') or 'Unknown')[:80]}",
                    "agency": _agency_abbr(r.get("agency")),
                    "date": dt_str,
                    "time": None,
                    "context": (r.get("contract_title") or "")[:60],
                    "amount": _format_amount(amt) if amt else None,
                    "url": url
                })
        except Exception as e:
            print(f"[briefing] vendors error: {exc_str(e)}", flush=True)

        # ── 8. Capital Project Milestones ──
        try:
            rows = await _bq(
                """SELECT "PROJECT_ID", "TASK_DESCRIPTION", "TASK_END_DATE",
                          "ORIG_END_DATE"
                   FROM capitalprojectsmilestones
                   WHERE "TASK_END_DATE" IS NOT NULL
                     AND "TASK_END_DATE" != ''
                     AND "TASK_END_DATE" ~ '^[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}'
                     AND TO_DATE(SPLIT_PART("TASK_END_DATE", ' ', 1), 'MM/DD/YYYY')
                         BETWEEN current_date - interval '7 days'
                             AND current_date + interval '7 days'
                   ORDER BY "TASK_END_DATE", ctid
                   LIMIT 15"""
            )
            for r in rows:
                ted = (r.get("TASK_END_DATE") or "").replace(" 12:00:00 AM", "")
                try:
                    from datetime import datetime as _dt
                    dt_str = _dt.strptime(ted, "%m/%d/%Y").strftime("%Y-%m-%d") if ted else None
                except Exception:
                    dt_str = None
                prj_id = r.get("PROJECT_ID", "")
                items.append({
                    "s": "capital",
                    "title": (r.get("TASK_DESCRIPTION") or "Milestone")[:120],
                    "agency": "",
                    "date": dt_str,
                    "time": None,
                    "context": f"Project {prj_id}",
                    "amount": None,
                    "url": f"/projects/capital?prj={prj_id}" if prj_id else "/projects/capital"
                })
        except Exception as e:
            print(f"[briefing] capital milestones error: {exc_str(e)}", flush=True)

        # ── 9. Council Hearings (jehiah/nyc_legislation events) ──
        # ⚠ The /council page's own rows (get_hearings, below; #799), never a second
        # reading of the mirror: the window, "held" and the dates are New York time, a
        # hearing the Council's calendar marks deferred SAYS so in its title (the feed
        # shows titles, not context), and agenda matters are counted without procedural
        # items. This block used to read UTC, list a deferred hearing as if it would be
        # held, and fetch one event file at a time (test_briefing_feed_council.py).
        try:
            cal = await get_hearings(days_ahead=7, days_behind=7)
            if isinstance(cal, dict):
                for r in cal.get("events", []):
                    # The body's own Legistar name ("Subcommittee on Zoning and Franchises",
                    # "City Council"): never prefixed, which made "Committee on Subcommittee …".
                    title = r.get("committee") or "City Council"
                    if r.get("deferred"):
                        title = f"DEFERRED: {title}"
                        context = "Deferred on the Council's calendar: it will not be held as listed"
                    else:
                        n = r.get("agenda_count") or 0
                        context = (f"Council hearing · {n} agenda matter{'s' if n != 1 else ''}"
                                   if n else "Council hearing")
                        if r.get("status") == "unknown":
                            context += " · status unknown (its calendar entry could not be read)"
                    items.append({
                        "s": "council",
                        "title": title,
                        "agency": "City Council",
                        "date": r.get("date"),
                        "time": r.get("time") or "",
                        "context": context,
                        "deferred": bool(r.get("deferred")),
                        "amount": None,
                        "url": r.get("legistar_url") or hearingcalendar.CALENDAR_URL,
                    })
            else:
                print("[briefing] council hearings: the calendar could not be read; none listed", flush=True)
        except Exception as e:
            print(f"[briefing] council hearings error: {exc_str(e)}", flush=True)

        # Filter out items with no date
        items = [i for i in items if i["date"]]

        # Write to cache
        _briefing_cache["data"] = items
        _briefing_cache["computed_at"] = datetime.utcnow().isoformat() + "Z"
        print(f"[briefing] Cache rebuilt: {len(items)} items", flush=True)
        return items
    finally:
        await conn.close()


@router.get("/briefing", summary="Get City Briefing feed items")
async def get_briefing():
    """Return cached briefing feed items.

    Data is rebuilt every 6 hours in the background.
    If cache is empty, triggers an on-demand build.
    """
    if not _briefing_cache["data"]:
        # First request before cache is warm — build on demand
        await _build_briefing()
    return _briefing_cache["data"]


@router.get("/briefing/meta", summary="Get briefing cache metadata")
async def get_briefing_meta():
    """Return cache metadata (item count, last computed time)."""
    return {
        "items": len(_briefing_cache["data"]),
        "computed_at": _briefing_cache["computed_at"]
    }


@router.post("/briefing/refresh", summary="Force-refresh briefing cache", dependencies=_KEY)
async def refresh_briefing():
    """Manually trigger a briefing cache rebuild."""
    import asyncio
    asyncio.create_task(_build_briefing())
    return {"result": "OK", "message": "Briefing cache rebuild started"}


# ---------------------------------------------------------------------------
# The /council page: the hearing calendar and the hearing data brief
# ---------------------------------------------------------------------------
# ⚠⚠ THE RULES ARE modules/hearingcalendar's, NEVER RE-DERIVED HERE. Until 2026-10-12
# these two endpoints were the pre-#769 copies of the MCP hearing tools:
#   - /hearings never surfaced Legistar's "Deferred": measured that night on the live
#     endpoint, 5 of the 7 hearings listed for Oct 14-15 (22718, 22721, 22722, 22726,
#     22727) were Deferred and the page showed each as "Upcoming";
#   - its window and `is_past` ran on the server's UTC clock at midnight, and the page's
#     "Today" was the browser's UTC date (after 20:00 in New York, tomorrow);
#   - it listed procedural entries, and a bill once per calendar it was filed on;
#   - every request listed the year from GitHub's contents API and then fetched every
#     event file one at a time, uncached;
#   - /hearing-briefing chose agencies by keyword (`%DEP%` matches every "Department":
#     a Sanitation hearing carried DOE's $110B budget and "1918 open positions"),
#     SUMMED every publication of the expense budget (~3x, wrong year) and read capital
#     from the series retired in 2023.
# Now: upcoming/held, the window and "today" are New York time (hearingcalendar.window,
# split_events); each event carries its Legistar status (event_status); agendas are
# hearingcalendar.agenda_matters; the brief attaches only the agency the committee
# oversees (agencies_for_committee -> agencyalias), its procurement read from the
# agency Procurement tab's own endpoint, and SAYS budget, capital and jobs are absent.
# `tests/test_council_page.py` pins each.
# READ FROM THE STORE (Following plan §7, Phase 6): `council_hearings` (modules/councilhearings), loaded four
# times a day by refresh_council_legislation.py from the nyc_legislation archive the bills come from, with each
# event's status and agenda already folded by hearingcalendar (event_status, agenda_matters) at load. Until
# 2026-12-03 every page view listed GitHub and read each event file (~80 requests, 5 minutes' cache). An empty or
# unreadable store is a 502, never an empty calendar.
_HEARINGS_SQL = ("SELECT event_id, body_name, starts_at, location, status, agenda_status, legistar_url, agenda_file, "
                 "video_url, matters, recorded, procedural FROM council_hearings WHERE starts_at >= $1 AND starts_at <= $2")
_HEARING_SQL = ("SELECT event_id, body_name, starts_at, location, status, agenda_status, legistar_url, agenda_file, "
                "video_url, matters, recorded, procedural FROM council_hearings WHERE event_id = $1")
_HEARINGS_SYNC_SQL = "SELECT max(mirror_synced_at) AS synced, (SELECT count(*) FROM council_hearings) AS n FROM council_legislation_sync"


def _rows(result) -> list:
    return list(result.get("rows", []) if isinstance(result, dict) else (result or []))


def _json(v, empty):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return empty
    return v if v is not None else empty


def _stored_event(r: dict) -> dict:
    """A stored row as hearingcalendar's event ({start, date_str, time, event_id, year, …}), New York time."""
    start = r["starts_at"]
    if isinstance(start, str):
        start = datetime.fromisoformat(start)
    start = start.astimezone(hearingcalendar.NY)
    return {**r, "start": start, "date_str": start.strftime("%Y-%m-%d"), "time": start.strftime("%H:%M"),
            "event_id": str(r["event_id"]), "year": start.year, "committee_slug": hearingcalendar.committee_slug(r["body_name"])}


async def _hearing_synced():
    """(when the mirror last synced, as 'October 12, 2026, 4:45 pm' in New York (datetext), or None; how many hearings
    the store holds)."""
    row = (_rows(await _select(_HEARINGS_SYNC_SQL)) or [{}])[0]
    v = row.get("synced")
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    if isinstance(v, datetime) and v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return (datetext.date_time(v) if v else None), int(row.get("n") or 0)


def _matter_row(m: dict) -> dict:
    f = m["file"]
    return {"matter_file": f, "matter_name": (m.get("name") or "")[:160], "matter_type": m.get("type") or "",
            "action": m.get("action") or "",
            "intro_link": f"https://intro.nyc/{f[4:]}" if f.startswith("Int ") else ""}


def _hearing_row(ev: dict, is_past: bool) -> dict:
    """One stored hearing for the page. `status` is 'deferred' or '' (hearingcalendar.event_status, at load)."""
    status = ev.get("status") or ""
    on_agenda = [_matter_row(m) for m in _json(ev.get("matters"), []) if isinstance(m, dict) and m.get("file")]
    return {
        "date": ev["date_str"],
        "time": ev["time"],
        "when": hearingcalendar.when_text(ev["start"]),
        "committee": ev.get("body_name") or "",
        "location": ev.get("location") or "",
        "event_id": ev["event_id"],
        "year": ev["year"],
        "status": status,
        "deferred": status == "deferred",
        "agenda_status": ev.get("agenda_status") or "",
        "agenda_items": on_agenda,
        "agenda_count": len(on_agenda),
        "recorded_items": [_matter_row(m) for m in _json(ev.get("recorded"), []) if isinstance(m, dict) and m.get("file")],
        "procedural_count": int(ev.get("procedural") or 0),
        "legistar_url": ev.get("legistar_url") or "",
        "agenda_file": ev.get("agenda_file") or "",
        "video_path": ev.get("video_url") or "",
        "is_past": is_past,
    }


_UNREADABLE = ("The Council hearing calendar could not be read right now. "
               "This is not an empty calendar; try again shortly.")


@router.get("/hearings", summary="Get NYC Council hearing calendar")
async def get_hearings(days_ahead: int = 30, days_behind: int = 14):
    """NYC Council hearings from Databook's stored copy of Legistar (`council_hearings`), for the /council page:
    those held in the last `days_behind` days, then the upcoming ones through the end of day `days_ahead`, oldest
    first, all in New York time.

    `today` is New York's date (the page marks "Today" from it, never from the browser's clock). Each event carries
    `status` ('deferred' when its own Legistar file says so); `deferred_count` counts the deferred UPCOMING events,
    and `calendar_synced` is when the mirror last synced: a hearing can be deferred after that, so the page links
    the Council's calendar (`calendar_url`).
    """
    days_ahead = max(0, min(days_ahead, 60))
    days_behind = max(0, min(days_behind, 60))
    now, end, start = hearingcalendar.window(None, days_ahead, days_behind)
    try:
        synced, held_total = await _hearing_synced()
        events = [_stored_event(r) for r in _rows(await _select(_HEARINGS_SQL, (start, end)))]
    except Exception as e:
        logger.error(f"[hearings] the stored calendar is unreadable: {exc_str(e)}")
        return JSONResponse({"error": _UNREADABLE}, status_code=502)
    if not held_total:
        logger.error("[hearings] council_hearings is empty")
        return JSONResponse({"error": _UNREADABLE}, status_code=502)
    upcoming, held = hearingcalendar.split_events(events, now, days_ahead, days_behind)
    rows = [_hearing_row(e, True) for e in reversed(held)] + [_hearing_row(e, False) for e in upcoming]
    up_rows = [r for r in rows if not r["is_past"]]
    return {
        "events": rows,
        "today": now.date().isoformat(),
        "now": now.isoformat(timespec="minutes"),
        "timezone": "America/New_York",
        "window": {"start": start.date().isoformat(), "end": end.date().isoformat()},
        "total": len(rows),
        "upcoming_count": len(up_rows),
        "held_count": len(rows) - len(up_rows),
        "deferred_count": sum(1 for r in up_rows if r["deferred"]),
        "unknown_count": 0,
        "unread_years": [],
        "calendar_synced": synced,
        "calendar_url": hearingcalendar.CALENDAR_URL,
    }


async def _find_hearing(event_id: str):
    """The stored hearing with this Legistar id, as hearingcalendar's event, or None. Raises when unreadable."""
    try:
        eid = int(event_id)
    except ValueError:
        return None
    if not 0 < eid < 2**31:
        return None
    rows = _rows(await _select(_HEARING_SQL, (eid,)))
    return _stored_event(rows[0]) if rows else None


def _org_slug(text: str) -> str:
    """The org profile URL's slug, as the MCP builds it (the id is what resolves)."""
    s = re.sub(r"[^a-z0-9\s-]", "", (text or "").lower().strip())
    return re.sub(r"-+", "-", re.sub(r"[\s_]+", "-", s))[:50]


# Said absent, never left to read as "none" (as get_hearing_briefing since #769): the old
# blocks summed every expense-budget publication (~3x), read capital from the series
# retired in 2023 (thousands printed as dollars) and counted undated job postings.
_BRIEF_NOT_INCLUDED = (
    "Budget: not included (not yet read per agency by org id here)",
    "Capital projects: not included (same reason)",
    "Job postings: not included (the postings table states no posting date)",
)


async def _brief_agency(oid: int, label: str, name: str) -> dict:
    """One overseen agency: its Procurement tab's own figures (the tab and the brief
    agree by construction) and its City Record notices of the last 30 days. A source
    that fails is `available: False`, which the page says; never 0 or "none"."""
    from routers.oce import get_agency_procurement
    profile = f"/o/{oid}-{_org_slug(label)}"
    out = {"org_id": oid, "name": label, "profile_url": profile,
           "procurement": {"available": False, "url": f"{profile}/procurement-highlights"},
           "notices": {"available": False, "rows": []}}
    try:
        d = await get_agency_procurement(name=name)
    except Exception as e:
        logger.error(f"[hearing-brief] procurement for org {oid} unavailable: {exc_str(e)}")
        d = None
    st = (d or {}).get("stats") or {}
    if st.get("committed") is not None:
        top = sorted((c for c in (d.get("contracts") or []) if c.get("amount_kind") == "committed"),
                     key=lambda c: -float(c.get("value") or 0))[:3]
        out["procurement"].update({
            "available": True,
            "committed": float(st["committed"]),
            "committed_count": int(st.get("committed_count") or 0),
            "ceiling": float(st.get("ceiling") or 0),
            "ceiling_count": int(st.get("ceiling_count") or 0),
            "top": [{"contract_id": str(c.get("contract_id") or c.get("ctr_id") or ""),
                     "title": (c.get("contract_title") or "Untitled")[:80],
                     "vendor": c.get("vendor") or "",
                     "value": float(c.get("value") or 0),
                     "url": "/procurement/contract/" + urllib.parse.quote(
                         str(c.get("contract_id") or c.get("ctr_id") or ""), safe="")}
                    for c in top],
        })
    try:
        result = await _select("""
            SELECT start_date_parsed, "SectionName", "ShortTitle", "RequestID"
            FROM crol
            WHERE "wegov-org-id" = $1 AND start_date_parsed >= current_date - 30
            ORDER BY start_date_parsed DESC, "RequestID" DESC
            LIMIT 3
        """, (str(oid),))
    except Exception as e:
        logger.error(f"[hearing-brief] City Record notices for org {oid} failed: {exc_str(e)}")
    else:
        rows = result.get("rows", []) if isinstance(result, dict) else (result or [])
        out["notices"] = {"available": True, "rows": [
            {"date": str(r.get("start_date_parsed") or "")[:10],
             "section": r.get("SectionName") or "",
             "title": (r.get("ShortTitle") or "untitled")[:90],
             "url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{r.get('RequestID', '')}"}
            for r in rows]}
    return out


@router.get("/hearing-briefing/{event_id}", summary="Generate data briefing for a hearing")
async def get_hearing_briefing_api(event_id: str, year: Optional[int] = None):
    """A data brief for one Council hearing, as the MCP's get_hearing_briefing: its
    agenda matters, and ONLY the agency its committee oversees (the curated committee
    map, resolved to the org through agencyalias), with that agency's procurement as
    its Procurement tab states it and its City Record notices of the last 30 days. A
    committee that oversees no single agency gets the agenda and `agency_note`.
    Budget, capital projects and job postings are listed in `not_included`."""
    event_id = str(event_id).strip()
    try:
        ev = await _find_hearing(event_id)
    except Exception as e:
        logger.error(f"[hearing-brief] the stored calendar is unreadable: {exc_str(e)}")
        return JSONResponse({"error": "The Council hearing calendar could not be read right now."}, status_code=502)
    if not ev:
        return JSONResponse({"error": f"Event {event_id} is not on the Council's calendar."}, status_code=404)

    row = _hearing_row(ev, ev["start"] < hearingcalendar.now_ny())
    committee = row["committee"]
    out = {
        "committee": committee, "date": row["date"], "time": row["time"], "when": row["when"],
        "location": row["location"], "event_id": event_id, "year": ev["year"],
        "status": row["status"], "deferred": row["deferred"], "is_past": row["is_past"],
        "bills": row["agenda_items"] + row["recorded_items"],
        "agencies": [], "agencies_not_shown": 0, "agency_note": "",
        "context_note": ("Context about the agency, not about any bill on the agenda: none of these "
                         "figures is linked to an agenda item."),
        "not_included": list(_BRIEF_NOT_INCLUDED),
        "calendar_url": hearingcalendar.CALENDAR_URL,
    }
    strings = hearingcalendar.agencies_for_committee(committee)
    if not strings:
        out["agency_note"] = (f"Not attached: the {committee} oversees no single City agency on Databook's "
                              "committee map, so no agency's contracts or notices are shown (a keyword "
                              "match would attach unrelated agencies). The agenda is the brief.")
        return out

    omap = await agencyalias.resolve_many(PostgresModelAsync, strings, logger)
    org_ids = list(dict.fromkeys(omap[s] for s in strings if s in omap))
    first_string = {}
    for s in strings:
        if s in omap:
            first_string.setdefault(omap[s], s)
    unresolved = [s for s in strings if s not in omap]
    if unresolved:
        logger.error(f"[hearing-brief] committee agency strings resolve to no org: {unresolved}")
        out["not_included"].append("Agency data for " + "; ".join(unresolved) + ": its name resolves to no org")
    names = await agencyalias.org_names(PostgresModelAsync, org_ids, logger)
    out["agencies"] = list(await asyncio.gather(*(
        _brief_agency(oid, names.get(oid) or first_string[oid], first_string[oid]) for oid in org_ids[:3])))
    out["agencies_not_shown"] = max(0, len(org_ids) - 3)
    return out



def _agency_abbr(name: str) -> str:
    """Extract a short agency abbreviation from a full name."""
    if not name:
        return "NYC"
    # Common abbreviations
    abbrs = {
        "department of transportation": "DOT",
        "department of sanitation": "DSNY",
        "department of buildings": "DOB",
        "department of education": "DOE",
        "department of environmental protection": "DEP",
        "department of city planning": "DCP",
        "department of parks and recreation": "DPR",
        "department of health": "DOHMH",
        "fire department": "FDNY",
        "police department": "NYPD",
        "department of correction": "DOC",
        "department of homeless services": "DHS",
        "department of information technology": "DoITT",
        "department of consumer": "DCWP",
        "department of housing preservation": "HPD",
        "department of design and construction": "DDC",
        "department of youth": "DYCD",
        "department of citywide administrative": "DCAS",
        "economic development": "EDC",
        "school construction authority": "SCA",
        "nyc housing authority": "NYCHA",
        "mayor": "Mayor's Office",
        "office of technology": "OTI",
    }
    lower = name.lower()
    for key, abbr in abbrs.items():
        if key in lower:
            return abbr
    # Fallback: first 8 chars
    return name[:8]


def _format_amount(val) -> str:
    """Format a numeric value as a short dollar string."""
    if val is None:
        return None
    try:
        v = float(val)
    except (ValueError, TypeError):
        return str(val)
    if v >= 1_000_000_000:
        return f"${v / 1_000_000_000:.1f}B"
    if v >= 1_000_000:
        return f"${v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:,.0f}"


# =============================================================================
# Manual Triggers
# =============================================================================

# The two manual triggers, shared by these machine-key routes and the signed-in
# admin's (routers/pipeline_admin.py, the Data Health buttons). Each refuses with
# 409 while a run it would collide with is going: two runs DROP+RENAME the same
# table at once (data_scheduler.full_check_running; _SINGLE_RUNNING below).
_SINGLE_RUNNING: set = set()


def start_full_check():
    """Start a full check cycle in the background, or refuse (409) if one runs."""
    import asyncio
    import data_scheduler
    if data_scheduler.full_check_running() or _SINGLE_RUNNING:
        busy = "a full data check" if data_scheduler.full_check_running() \
            else "a single-dataset check (" + ", ".join(sorted(_SINGLE_RUNNING)) + ")"
        return JSONResponse(status_code=409, content={
            "result": "Busy", "error": f"{busy} is already running; try again when it finishes"})
    asyncio.create_task(data_scheduler.run_data_check())
    return {
        "result": "OK",
        "message": "Data check started in background. "
                   "Monitor via /pipeline/health"
    }


@router.post("/check", summary="Trigger a full data check", dependencies=_KEY)
async def trigger_data_check():
    """
    Manually trigger a data check cycle.

    Polls all active datasets for changes and ingests any that have been
    updated at their source. Runs asynchronously — returns immediately.
    """
    return start_full_check()


@router.post("/rebuild-stats", summary="Rebuild homepage statistics", dependencies=_KEY)
async def trigger_rebuild_stats():
    """Manually recompute cached homepage statistics.

    Why: Stats are normally rebuilt at the end of each scheduler cycle,
    but if the cycle fails mid-way (e.g. normalizer timeout), stats
    go stale. This endpoint allows manual refresh.
    Runs asynchronously to avoid HTTP timeout / OOM on large queries.
    """
    import asyncio
    from data_scheduler import get_db_connection, rebuild_glob_stats

    async def _rebuild():
        conn = await get_db_connection()
        try:
            await rebuild_glob_stats(conn)
        except Exception as e:
            print(f"[stats] Background rebuild failed: {exc_str(e)}", flush=True)
        finally:
            await conn.close()

    asyncio.create_task(_rebuild())
    return {"result": "OK", "message": "Stats rebuild started in background"}

@router.post("/check/{table_name}", summary="Check a single dataset", dependencies=_KEY)
async def trigger_single_check(
    table_name: str,
    skip_normalizer: bool = False
):
    """
    Manually trigger a check and potential refresh for a single dataset.

    Args:
        skip_normalizer: If true, bypass the normalizer and import raw CSV
                         from Socrata directly. Useful for restoring datasets
                         wiped by failed normalizer runs.

    Runs asynchronously — returns immediately while processing continues
    in the background. Monitor results via /pipeline/registry.
    """
    return await start_single_check(table_name, skip_normalizer)


async def start_single_check(table_name: str, skip_normalizer: bool = False):
    """Start one dataset's check in the background; 404 if it is not in the
    registry, 409 while a full cycle or a check of the same table is running."""
    import data_scheduler
    from data_scheduler import get_db_connection
    import asyncio

    if data_scheduler.full_check_running() or table_name in _SINGLE_RUNNING:
        busy = "a full data check" if data_scheduler.full_check_running() \
            else f"a check of '{table_name}'"
        return JSONResponse(status_code=409, content={
            "result": "Busy", "error": f"{busy} is already running; try again when it finishes"})

    conn = await get_db_connection()
    try:
        row = await conn.fetchrow(
            "SELECT * FROM dataset_registry WHERE table_name = $1",
            table_name
        )
        if not row:
            return JSONResponse(status_code=404,
                                content={"error": f"'{table_name}' not in registry"})

        async def _process_single(table: str, raw_import: bool):
            """Background task: process a single dataset."""
            from data_scheduler import (
                get_db_connection as get_conn,
                process_socrata_dataset,
                process_extractor_dataset,
                process_normalized_dataset,
                full_replace_import,
                update_registry,
            )
            import aiohttp
            from datetime import datetime, timezone

            bg_conn = await get_conn()
            try:
                r = await bg_conn.fetchrow(
                    "SELECT * FROM dataset_registry WHERE table_name = $1",
                    table
                )
                if not r:
                    return
                ds = dict(r)
                async with aiohttp.ClientSession() as session:
                    if raw_import and ds.get('socrata_id'):
                        # Bypass normalizer: import raw CSV from Socrata
                        print(f"[single-check] {table}: raw import "
                              f"(skip_normalizer=true)")
                        result = await full_replace_import(
                            bg_conn, ds, session)
                        now = datetime.now(timezone.utc)
                        if result['status'] == 'success':
                            await update_registry(
                                bg_conn, ds['id'],
                                last_ingested_at=now,
                                estimated_rows=result.get('rows'),
                                last_error=None)
                            print(f"[single-check] {table}: raw import "
                                  f"success — {result.get('rows'):,} rows")
                        else:
                            await update_registry(
                                bg_conn, ds['id'],
                                last_error=result.get('error'))
                            print(f"[single-check] {table}: raw import "
                                  f"failed — {result.get('error')}")
                    # ⚠ Routed by normalizer_dataset_id, as the scheduler's own cycle
                    # routes (data_scheduler._run_data_check). This keyed on
                    # needs_normalization, which gates the unmapped-entity scan, not the
                    # ingest path: a manual check of a normalizer-built table flagged
                    # false took the raw Socrata path and dropped its "wegov-org-id"
                    # (2026-10-06; data_scheduler._refuse_if_enrichment_lost now refuses it).
                    elif ds.get('normalizer_dataset_id'):
                        nid = ds['normalizer_dataset_id']
                        import os
                        base = os.environ.get(
                            "NORMALIZER_BASE_URL",
                            "https://normalize.databook.nyc")
                        async with session.post(
                            f"{base}/process/{nid}/async",
                            timeout=aiohttp.ClientTimeout(total=30)
                        ) as resp:
                            body = await resp.json()
                            print(f"[single-check] {table}: "
                                  f"queued → {body.get('status')}")
                    elif ds['source_type'] == 'socrata':
                        await process_socrata_dataset(
                            bg_conn, ds, session)
                    elif ds['source_type'] == 'extractor':
                        # force=True: a manual single-check should re-ingest now,
                        # bypassing the once-daily guard.
                        await process_extractor_dataset(
                            bg_conn, ds, session, force=True)
            except Exception as e:
                print(f"[single-check] Error processing {table}: {exc_str(e)}")
            finally:
                _SINGLE_RUNNING.discard(table)
                await bg_conn.close()

        # Marked before the task starts, so a second click cannot slip in between.
        _SINGLE_RUNNING.add(table_name)
        try:
            asyncio.create_task(_process_single(table_name, skip_normalizer))
        except Exception:
            _SINGLE_RUNNING.discard(table_name)
            raise
        return {
            "result": "OK",
            "message": f"Processing '{table_name}' in background. "
                       "Monitor via /pipeline/registry"
        }
    finally:
        await conn.close()

