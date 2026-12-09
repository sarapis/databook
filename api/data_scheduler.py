"""
Databook Data Scheduler — Automated dataset freshness checking and ingestion.

Runs as a background async task within the Databook2 API. On each daily cycle:
1. Polls Socrata metadata API for change detection on SODA datasets
2. Triggers extractors for non-Socrata datasets (Checkbook, PASSPort)
3. Downloads/imports data using full-replace or incremental-append mode
4. Scans for unmapped entities and sends alert emails
"""

import asyncio
import codecs
import collections
import csv
import json
import io
import logging
import os
import re
from datetime import datetime, timezone
from typing import Optional

import aiohttp
import asyncpg

from config import Config

# ⚠⚠ RAISE THE CSV FIELD LIMIT, or a single large cell kills the whole ingest.
# Python's csv module caps a field at 131,072 bytes. NYC's CPDB geometry exports
# carry a MultiPolygon as WKT in one cell and exceed that, so
# `cpdb_geometry_polygons` failed with "field larger than field limit (131072)"
# — measured 2026-09-05, after the points set (2,776 rows) had ingested fine.
# ⚠ The failure is RECORDED (dataset_registry.last_error) rather than silent,
# which is the only reason it was visible; the run still reported "Full replace"
# on the line before. Read the row count, not the log line.
# ⚠ Bounded rather than sys.maxsize: on a 64-bit platform maxsize overflows the
# C long the module casts to, raising OverflowError. 256 MB is far above any
# real cell and still a limit.
csv.field_size_limit(256 * 1024 * 1024)

# ⚠ getLogger ONLY — never basicConfig here. modules/applog.py owns the api's
# logging configuration, and a second config in a module the api imports would
# double every line in prod (#249). This module is not under `routers.*` or
# `modules.*`, so it inherits root at WARNING: logger.warning and logger.error
# are emitted (and .error becomes a Sentry event via LoggingIntegration's
# EventHandler), while logger.info would be dropped — so nothing here uses info.
logger = logging.getLogger(__name__)

try:
    import orgfilter
except ImportError:
    from modules import orgfilter
# ⚠ ONE owner for the GIN/global-search declarations, shared with main.py's
# /import-csv path — see the module docstring for why two copies existed and what
# that cost.
# ⚠⚠ THE SAME try/except AS orgfilter ABOVE, AND IT IS LOAD-BEARING, NOT STYLE.
# `conftest.py` replaces the whole `modules` package with a MagicMock, whose
# `tables()` returns a mock that `sorted()` reads as EMPTY — so `from modules
# import searchindexes` alone made the hook-registration loop below register
# NOTHING under test, silently. Two guards caught it; the direct import keeps the
# real module in both environments.
try:
    import searchindexes
except ImportError:
    from modules import searchindexes
from enrich_geo_json import enrich_geo_json_hook
from enrich_agency import derive_agency_enrichment_hook
from enrich_vendor import derive_vendor_enrichment_hook
from enrich_doing_business import derive_doing_business_hook
from build_org_vendor_crosswalk import derive_org_vendor_hook
from build_notice_product_links import derive_notice_product_links_hook
from build_program_groups import derive_program_groups_hook
from build_capital_geography import rebuild_capital_geography_hook
from build_capital_projects import rebuild_capital_projects_hook
from build_capital_history import rebuild_capital_history_hook
from build_capital_stats import rebuild_capital_stats_hook
from build_org_workforce import rebuild_org_workforce_hook
from build_payroll_title_crosswalk import rebuild_payroll_title_crosswalk_hook
from build_budget_stages import rebuild_budget_stages_hook
from build_budget_plans import rebuild_budget_plans_hook
from build_provisionals import rebuild_provisionals_hook
from build_title_rollups import rebuild_title_rollups_hook
from build_job_snapshot import snapshot_job_postings_hook
from modules.errfmt import exc_str
from modules import vendorids
from modules import contractgrain
from modules import schoolfigures
from modules import provenance
from modules import rawarchive
from modules import pagelog
from modules import solicitationscope

# Credential resolution lives in one place — see modules/dbcreds.py.
try:
    import dbcreds
except ImportError:  # when imported as part of the modules package
    from modules import dbcreds



def dedupe_columns(columns: list) -> list:
    """Return column names with duplicates suffixed (_1, _2, ...).

    Why: some source CSVs repeat a header name — e.g. mocs-contracts.csv
    carries "wegov-org-name"/"wegov-org-id" twice from a double-enriched
    upstream export. A raw CREATE TABLE built from such a header raises
    Postgres `column "x" specified more than once`. Mirrors the dedupe
    already used by full_replace_import() and the /import-csv endpoint so
    every import path is consistent.
    """
    seen: dict = {}
    clean: list = []
    for col in columns:
        if col in seen:
            seen[col] += 1
            clean.append(f"{col}_{seen[col]}")
        else:
            seen[col] = 0
            clean.append(col)
    return clean


def conform_row(row: list, ncols: int):
    """Coerce a CSV row to exactly ncols fields, or None to skip it.

    Why: some source CSVs are ragged — e.g. mocs-contracts.csv declares a
    26-column header (two spurious trailing wegov-org-* duplicates) but its
    data rows carry only 24 fields. The old strict `len(row) != ncols`
    skip then dropped every row, yielding a bogus "Empty CSV". Padding short
    rows with '' and truncating long ones keeps the data aligned to the
    leading columns (the real schema) instead of losing it. Returns None for
    genuinely blank lines so they aren't inserted.
    """
    if not row:
        return None
    if len(row) < ncols:
        return tuple(row) + ('',) * (ncols - len(row))
    if len(row) > ncols:
        return tuple(row[:ncols])
    return tuple(row)


# =============================================================================
# Constants
# =============================================================================

SOCRATA_BASE = "https://data.cityofnewyork.us"
SOCRATA_META_URL = f"{SOCRATA_BASE}/api/views/{{socrata_id}}.json"
SOCRATA_RESOURCE_URL = f"{SOCRATA_BASE}/resource/{{socrata_id}}.csv"

# Run cycle: 24 hours
SCHEDULER_INTERVAL_SECONDS = 86400
# ⚠ A CYCLE THAT DIES OUTRIGHT USED TO COST A FULL DAY. Every dataset inside
# `run_data_check` is already individually guarded, so the only way to reach the
# loop's own handler is a failure OUTSIDE those guards — in practice the
# `get_db_connection()` at the top of the cycle. Measured on prod 2026-08-18: an
# asyncpg connect TimeoutError under crawler-induced executor starvation (DuckDB
# Parquet scans share the default executor with getaddrinfo) killed the cycle
# before a single dataset was polled, and the loop then slept 86400s. That is a
# routine trigger — ~190 such timeouts per 24h are documented — so a short retry
# is worth far more than it costs.
#
# Deliberately NOT classifying transient-vs-permanent: that judgement is the trap
# (cf. api_exec deciding infra-vs-logic by probing health). A genuine logic error
# simply fails every attempt and costs SCHEDULER_MAX_RETRIES * the delay before
# alerting — a few minutes — which is a price worth paying to avoid guessing.
SCHEDULER_RETRY_DELAY_SECONDS = 120
SCHEDULER_MAX_RETRIES = 3


# =============================================================================
# Dead-man's switch for the scheduler loop
# =============================================================================
# ⚠⚠ WHAT A GREEN CHECK HERE DOES AND DOES NOT MEAN. It means the LOOP RAN a
# cycle to completion. It does NOT mean the data is fresh: individual datasets are
# guarded inside `run_data_check`, so a cycle can complete with several of them
# failing and still ping success. Dataset freshness is `scripts/dataset-staleness.sh`
# (daily) and `dataset_registry.last_error`. Conflating the two would be a green
# monitor that means less than it looks like — the permanently-red monitor's
# cousin, and the more dangerous of the pair.
#
# This exists because NOTHING watched this loop. All 8 healthchecks checks watch
# HOST crons; this runs inside the api process, and the failure line was a bare
# `print` invisible to Sentry. On 2026-08-18 the loop died at 14:15 and the only
# thing that would ever have noticed was dataset-staleness.sh, up to 5 days later
# and only if a source moved.
#
# ⚠ Read from the environment AT PING TIME, not at import: the value arrives from
# the box's gitignored `.env` via compose, so it is baked at container CREATE.
# Changing it needs a recreate, not a restart — the documented trap.
_HC_ENV_VAR = "HC_URL_API_SCHEDULER"


async def _hc_ping(kind: str, body: str = "") -> None:
    """Ping the healthchecks.io check for this loop. No-op when unconfigured.

    ⚠ NO-OP WHEN UNSET IS LOAD-BEARING, and it is what makes the rollout safe:
    the code ships first and does nothing, then the check is created, then the env
    var is set. Creating a check before anything can ping it manufactures a red
    monitor on its first missed schedule — that is why the DOS crosswalk check and
    its `hc_ping` had to ship together.

    ⚠ Never raises. A monitoring call that can break the thing it monitors is
    worse than no monitoring.
    """
    url = (os.environ.get(_HC_ENV_VAR) or "").strip()
    if not url:
        return
    if kind == "start":
        url = f"{url}/start"
    elif kind == "fail":
        url = f"{url}/fail"
    try:
        timeout = aiohttp.ClientTimeout(total=20)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            # healthchecks RETAINS the body, so the alert email carries the
            # reason instead of just "went down".
            await session.post(url, data=(body or "")[:10000])
    except Exception as exc:  # noqa: BLE001 — monitoring must never be fatal
        logger.warning("[scheduler] healthchecks ping (%s) failed: %s",
                       kind, exc_str(exc))

# Normalizer API (Python/FastAPI on Lightsail)
NORMALIZER_BASE_URL = os.environ.get(
    "NORMALIZER_BASE_URL",
    "https://normalize.databook.nyc"
)
# Timeout for normalizer processing — streaming makes two passes over the
# CSV, and a single-worker normalizer queues concurrent requests.
NORMALIZER_TIMEOUT_SECONDS = int(os.environ.get("NORMALIZER_TIMEOUT", "1800"))

# Alert sender (uses alerts@example.org integration)
ALERT_FROM = os.environ.get("PIPELINE_ALERT_FROM", "alerts@example.org")
ALERT_TO = os.environ.get("PIPELINE_ALERT_TO", "alerts-to@example.org")


# =============================================================================
# Post-Ingest Hooks
# =============================================================================
# Maps table names to async callables that should run after successful ingestion.
# Why: Derived analytics (dashboard_data.json, aggregation tables, etc.) must
# be rebuilt when their source datasets are updated.

async def invalidate_vendor_id_map_hook(conn):
    """Drop the cached vendor name -> supplier id map after a `vendors` ingest.

    `modules/vendorids.unique_map` caches the map (measured 2026-09-01 as the
    single largest cost in /digital-reform/all: ~750ms on the critical path of
    every param-cache miss). `vendors` is DROP+RENAMEd on every ingest, so this
    is the moment the map goes stale.

    ⚠ The hook is the PROMPT invalidator, not the only one. The "daily" extractor
    ingest actually runs ~16 days in 21, so vendorids also carries a TTL — a hook
    that fires four days in five is not a staleness bound.

    ⚠ Takes `conn` and ignores it: the signature is the hook contract, and the
    cache lives in this process's memory, not in the database. Safe because the
    api runs a SINGLE uvicorn worker (verified: no --workers flag), so there is
    exactly one cache to clear.
    """
    vendorids.invalidate()


# The SQL is a constant so a test can pin it (test_checkbook_masters_in_passport.py).
CHECKBOOK_MASTERS_IN_PASSPORT_SQL = """
    WITH p AS (SELECT DISTINCT upper(regexp_replace(contract_id, '[^A-Za-z0-9]', '', 'g')) AS k
               FROM contracts WHERE contract_id IS NOT NULL)
    UPDATE checkbook_masters m
       SET in_passport = (m.contract_id IN (SELECT k FROM p))
     WHERE m.in_passport IS DISTINCT FROM (m.contract_id IN (SELECT k FROM p))
"""


async def refresh_checkbook_masters_in_passport_hook(conn):
    """Re-derive `checkbook_masters.in_passport` from the contracts just loaded.

    ⚠⚠ A STORED FLAG THAT WENT STALE AND DOUBLE-COUNTED $7.9B. Checkbook-only
    masters (discover_checkbook_masters.py) are the ones PASSPort does not hold;
    every reader adds them on top of PASSPort's own with `NOT in_passport`. The
    flag was written once, at discovery, while `contracts` was a file frozen at
    2026-02-01. When PASSPort went live (#596, 2026-10-04), 163 masters it had
    since registered were in BOTH: CDW's $3.0B MA1-858-20268807651, SHI's $1.5B
    (a licence, so the Licences page too), $7,943.9M of ceilings in all. The same
    normalization as discovery (alphanumerics, upper case), so the two agree.
    Absent table (a database the job never ran on): nothing to do.
    """
    if not await conn.fetchval("SELECT to_regclass('public.checkbook_masters') IS NOT NULL"):
        return
    status = await conn.execute(CHECKBOOK_MASTERS_IN_PASSPORT_SQL)
    print(f"[hooks] checkbook_masters in_passport re-derived: {status}")


POST_INGEST_HOOKS = {
    # /titles' dashboard_data.json (generate_dashboard) reads the title rollups, so it
    # is regenerated by rebuild_title_rollups_hook right after each build (below),
    # never here, where it would run before the rollups it reads.
    "capitalprojectsdollarscomp": [enrich_geo_json_hook],
    # ── The capital spine, its history, its geography and its stats ────────
    # ⚠⚠ ORDER IS LOAD-BEARING, AND THE DEPENDENCY CROSSES WHAT WERE TWO
    # BRANCHES — so neither side had it right alone. History reads
    # `capital_projects`; stats reads the spine, the history AND the district
    # crosswalk (`build_capital_stats` JOINs `capital_project_districts` for its
    # cd/cc/sd/nta scopes and reads `capital_project_geometry`), while
    # `build_capital_geography` reads none of them. Hence:
    #     spine -> history -> geography -> stats
    # `run_post_ingest_hooks` runs a table's hooks in list order, which is the
    # only reason this works without an explicit dependency graph.
    #
    # ⚠⚠ `capprojectsbudgetsandschedule` WAS REGISTERED BY BOTH BRANCHES, AND A
    # PYTHON DICT LITERAL SILENTLY KEEPS ONLY THE LAST DUPLICATE KEY. Resolving
    # this conflict by pasting both blocks in would have dropped one entire set
    # of hooks with nothing raising and every test still green — the spine would
    # simply never rebuild on that source, or the crosswalk never would. The two
    # lists are therefore COMBINED into one entry, in dependency order.
    #
    # ⚠ Registered on EVERY source that feeds the spine, because a rebuild is
    # cheap (~15s) and a source landing without one leaves the spine describing
    # a plan that no longer exists.
    # ⚠ The Dashboard (`capprojectsbudgetsandschedule`) is in the geography list
    # because the crosswalk is a UNION of geometry and the published
    # community-board TEXT, and the Dashboard is one of the two text sources — a
    # new reporting period changes which projects can be PLACED, not just their
    # schedule. Registering only the two geometry sets would leave `cd` coverage
    # frozen at whatever the last geometry publication implied.
    "capitalprojectslist": [
        rebuild_capital_projects_hook,
        rebuild_capital_history_hook,
        rebuild_capital_stats_hook,
    ],
    "capitalprojectscommitments": [
        rebuild_capital_projects_hook,
        rebuild_capital_stats_hook,
    ],
    "capprojectsbudgetsandschedule": [
        rebuild_capital_projects_hook,
        rebuild_capital_history_hook,
        rebuild_capital_geography_hook,
        rebuild_capital_stats_hook,
    ],
    "capprojectsbudgetspendhistory": [rebuild_capital_history_hook, rebuild_capital_stats_hook],
    "capprojectsschedulehistory": [rebuild_capital_history_hook, rebuild_capital_stats_hook],
    "cpdb_geometry_points":   [rebuild_capital_geography_hook],
    "cpdb_geometry_polygons": [rebuild_capital_geography_hook],
    # FDNY battalion hooks (enrich_fire_data.py) RETIRED 2026-10-01: none of
    # fire_causes / fdny_inspections / fdny_violations / fire_incident_dispatch
    # was ever ingested (no table, no registry row on prod), so they never fired
    # — test_retired_fire_hooks.py. District fire dispatch is a live Socrata tab
    # (modules/opendata.py "fire-dispatch"), not a table.
    # Greenbook drives derived agency leadership + address tables (agency heads
    # aren't in any NYC dataset; wegov_orgs addresses are a thin static seed).
    "nycgreenbook": [derive_agency_enrichment_hook],
    # The five PASSPort vendor sub-tables (principals, evaluations, entity
    # summary, related entities, other names) join to `vendors` on normalized
    # name, so they are reloaded whenever the vendor list is. The hook HEADs
    # each export first and skips unchanged ones, so most days it is a no-op.
    # Doing Business (LL34) is name-matched against the vendor list, so its
    # crosswalk must be rebuilt whenever that list changes — even on the days
    # the MOCS feed itself is unchanged (it has not moved since 2025-11-21).
    # Track B: which orgs in the civic register are also PASSPort vendors. Name-
    # matched against the vendor list, so it is rebuilt whenever that list
    # changes — which also picks up register changes within a day.
    # ⚠ `invalidate_vendor_id_map_hook` is APPENDED, and order genuinely does not
    # matter here: none of the other three reads the cached map, and any that did
    # would repopulate it from the already-swapped table.
    "vendors": [derive_vendor_enrichment_hook, derive_doing_business_hook,
                derive_org_vendor_hook, invalidate_vendor_id_map_hook],
    # Which City Record notices name a product the City licenses, for the panel
    # on each licence family page. Matched against the notice BODY via
    # idx_crol_body_fts, so it belongs to the table that carries that index.
    #
    # ⚠ REGISTERED HERE SO IT LANDS *AFTER* THE INDEX HOOK, and that is
    # load-bearing rather than tidy. The loop below does `insert(0, ...)` for the
    # index lambda on every table in TABLE_INDEXES | searchindexes.tables(), and
    # `crol` is in both — so naming it here leaves the order [indexes, this].
    # Reversed, the 774 product probes become 774 sequential scans of a 464 MB
    # heap instead of 774 bitmap index scans (2.4s measured, with the index).
    #
    # ⚠ crol reloads on SOURCE CHANGE, not daily — observed lagging up to five
    # days (2026-08-06 -> 08-10). The links are therefore as fresh as the last
    # crol ingest, which `notice_product_links.built_at` records.
    "crol": [derive_notice_product_links_hook],
    # Which contracts belong to a curated PROGRAMME (task 2eba1fce (b)).
    # Membership is resolved against contract titles and ids, so it is rebuilt
    # whenever the extractor DROP+RENAMEs this table — daily.
    #
    # ⚠ THAT THIS TABLE'S HOOKS ACTUALLY RUN WAS MEASURED, NOT ASSUMED. crol's
    # hooks were registered, correctly ordered and verified present in the live
    # process for a month while never firing, because its importer bypasses the
    # scheduler entirely. The usual tell — a `[hooks] Running N ...` line in the
    # api log — was unavailable here (the container had restarted past the
    # ingest), so it was checked the durable way instead: all seven declared
    # indexes on `contracts` were present after the 2026-08-26 04:01 ingest, and
    # `recreate_table_indexes` is the only thing that restores them after a
    # DROP+RENAME. Their existence is the evidence.
    #
    # ⚠ Ordered AFTER the index lambda, which the loop below `insert(0, ...)`s —
    # this hook reads `contracts` by contract_id and title.
    "contracts": [derive_program_groups_hook, refresh_checkbook_masters_in_passport_hook],
}


# Performance indexes that must be recreated after pipeline drops/recreates tables.
# Map of table_name -> list of (index_name, column_expression) tuples.
TABLE_INDEXES = {
    # ⚠⚠ THESE NAMES LOOK OFF-CONVENTION ON PURPOSE. `civillist`, `payrolldata` and
    # `civillistactive` were indexed by a SECOND mechanism — CREATE INDEX statements
    # inside `main.py::ensure_people_indexes()`, run at api STARTUP — under different
    # names from the ones declared here. Measured 2026-08-13: the startup names were
    # the ones that existed on prod (`idx_civillist_orgid` 97MB / 2,803 scans,
    # `idx_payrolldata_orgid` 204MB) and the declared `*_wegov_org_id` names existed
    # nowhere. Adopting the LIVE names costs nothing; renaming would have meant
    # building ~300MB of duplicate index and dropping the originals for tidiness.
    # ⚠ And it was not merely redundant. Startup is a WEAK mechanism for a
    # pipeline-loaded table: /import-csv drops the table on every ingest and restores
    # only the GIN half, so these B-trees were absent from each ingest until the next
    # api restart — `idx_civillist_titlecode`, the most-used index on that table
    # (6,528 scans), was declared NOWHERE ELSE. Declared here, the post-ingest hook
    # restores them immediately.
    "civillist": [("idx_civillist_orgid", '"wegov-org-id"'),
                  ("idx_civillist_titlecode", '"TITLE CODE"'),
                  # The title page's civillist tab: WHERE "TITLE CODE" ORDER BY
                  # "wegov-org-id", ctid LIMIT 10000. Measured 2026-10-02, title 70210
                  # (284,886 rows): 2,350 ms without it (sort of every row), 442 ms with
                  # it (sort within each org only); typical titles 75-103 ms.
                  ("idx_civillist_title_org", '"TITLE CODE", "wegov-org-id"')],
    "civillistactive": [("idx_civillistactive_orgid", '"wegov-org-id"'),
                        # the Candidates tab's key (main.get_subdataset_related_to_civil_title)
                        ("idx_civillistactive_listtitle", '"List Title Code"')],
    # The budget-line page (/get/capitalbudget/{blcode}) looks a line up by its
    # "Budget Line" in both tables; neither had any index (2026-10-02).
    "capitalbudget": [("idx_capitalbudget_budget_line", '"Budget Line"')],
    "capitalcommitmentplan": [("idx_capitalcommitmentplan_budget_line", '"Budget Line"')],
    # ⚠⚠ CORRECTED 2026-08-13: this comment used to say `crol` KEEPS its indexes
    # across the daily ingest, so the entries below were "durability insurance
    # rather than because the ingest destroys them". **That is wrong, and the
    # declaration is the only thing that saves them.** `main.py::import_crol_async`
    # does `DROP TABLE IF EXISTS crol` + CREATE on every import (crol is routed
    # away from the generic /import-csv path), then recreates four indexes from its
    # own inline list. Anything outside that list dies daily — which is exactly
    # what happened: `idx_crol_pin` / `idx_crol_pin10` were created by hand on
    # 2026-08-11 and were ALREADY GONE by 08-13, destroyed by the 16:18 ingest.
    # Measured, not inferred: pg_class oids show the importer's four created
    # together, the search-index pair next, and these two only when the hook was
    # run. They survive now because the scheduler calls run_post_ingest_hooks()
    # after the import and this list is what that hook applies.
    # The absence made the related-notices lookup on /oce/contract/{id} a seq scan
    # over all 1.1M rows: 106.8ms and 59,388 buffers, against 0.102ms and 9
    # once indexed (Sentry DATABOOK-API-16).
    "crol": [
        ("idx_crol_wegov_org_id", '"wegov-org-id"'),
        # ⚠ These four were created INLINE by main.py::import_crol_async — and by a
        # verbatim SECOND copy of the same block in import_csv_async. Three
        # declaration sites for one table, with `idx_crol_wegov_org_id` in two of
        # them. Declared here so the importer can call the shared hook instead.
        ("idx_crol_start_date", "start_date_parsed"),
        ("idx_crol_event_date", "event_date_parsed", "event_date_parsed IS NOT NULL"),
        ("idx_crol_section", '"SectionName"'),
        # oce.py related_notices — `WHERE trim("PIN") = ANY($1)`.
        ("idx_crol_pin", 'trim("PIN")'),
        # The notice<->solicitation prefix join: the 10-char EPIN prefixes the PIN.
        ("idx_crol_pin10", 'left(trim("PIN"), 10)'),
    ],
    # ⚠ MANDATORY, not a nicety. The school-profile section runs
    # `WHERE "Geographic Subdivision" = $1` on every page view against 321,002
    # rows; unindexed that is a sequential scan per view. Declared here and
    # never by hand, because the ingest DROPs and recreates the table.
    "graduationoutcomes": [
        ("idx_grad_dbn", '"Geographic Subdivision"'),
        ("idx_grad_slice", '"Report Category", "Category", "Cohort"'),
    ],
    "expensebudgetonnycopendata": [("idx_expensebudget_wegov_org_id", '"wegov-org-id"')],
    # The org profile's MMR tab reads it by org (/get/orgs/section/{id}/mmrindicators): 836,746 rows,
    # no index, 58 of 62 calls slow on 2026-11-21 (#1142).
    "mmrindicators": [("idx_mmrindicators_wegov_org_id", '"wegov-org-id"')],
    # The Workforce tab's vacancies read one agency's rows per request (modules/agencyvacancy).
    "ftstaffinglevels": [("idx_ftstaffinglevels_agency", 'trim("Agency Number"::text)')],
    # ⚠⚠ THE CAPITAL PROFILE'S TWO SLOWEST PANELS (2026-09-24). `/p/{id}` filters
    # both tables on an EXPRESSION over the id columns, so a plain index could not
    # serve it and both ran as sequential scans — twice each per page view (the
    # row query and its "latest vintage" subquery). Measured on prod: ~150ms and
    # 12,094 / 28,148 pages read from disk per query, and the two panels were
    # ~80% of the endpoint. The expressions are spelled EXACTLY as the queries in
    # routers/capital.py write them (`_QUALIFIED` for climate, the lpad/btrim
    # pair for milestones); a guard pins that they match, because an index on a
    # differently-written expression is silently ignored by the planner.
    # ⚠ The milestones table is the RETIRED Oct-2023 series and is not being
    # re-ingested, so its hook may never fire: the declared wegov-org-id index
    # below did not exist on prod. These were also created by hand once.
    "capitalprojectsmilestones": [("idx_capitalprojectsmilestones_wegov_org_id", '"wegov-org-id"'),
                                  ("idx_cpm_agency_project",
                                   'lpad("MANAGING_AGCY_CD"::text, 3, \'0\'), upper(btrim("PROJECT_ID"))')],
    "climatebudgeting": [("idx_climatebudgeting_project",
                          'upper(replace(btrim("Project Id"), \' \', \'\'))')],
    # Every agency project the Dashboard lists under one capital project id
    # (routers/capital.py `_DASH_PROJECTS_SQL`, on every /p/ page and every list
    # page): a 56k-row sequential scan without it (26ms locally, 2026-10-12).
    # Spelled exactly as that query's join; a guard pins the two together.
    "capprojectsbudgetsandschedule": [("idx_cpbs_fms_id", 'upper(btrim("FMS ID"))')],
    # Live name, per the note at the top of this map.
    # The org tab's server pages (#1142, modules/orgsectionrows) filter one org AND one
    # fiscal year, spelled `trim("Fiscal Year"::text) = $n` (both sides trimmed since the
    # 2026-11-22 review, C11). The index must match that spelling: the first one, on the raw
    # column, served only its org prefix (Education FY2025 count 562 -> 308 ms, not 24).
    # Measured on prod 2026-11-30 with this one: the second-largest org's page 53 ms (bitmap).
    # Education's page and count still plan as a seq scan at random_page_cost 4 (90/145 ms
    # at 1.1), a server-wide setting left to the owner.
    "payrolldata": [("idx_payrolldata_orgid", '"wegov-org-id"'),
                    ("idx_payrolldata_org_fy_trim", '"wegov-org-id", trim("Fiscal Year"::text)')],
    # The three PASSPort tables had ZERO indexes — measured on prod 2026-08-04,
    # `pg_indexes` returned no rows for any of them, so every point lookup on
    # the procurement pages was a sequential scan. `SELECT * FROM contracts
    # WHERE ctr_id = $1` (the first thing /oce/contract/{id} does) planned as
    # `Seq Scan ... Rows Removed by Filter: 55805`, 10.7ms warm / 2,477 shared
    # buffers, and the handler runs a second one against contract_id whenever
    # the first misses. Each index below backs a measured equality predicate:
    "contracts": [
        # /oce/contract/{id} — primary lookup, then the contract_id fallback.
        ("idx_contracts_ctr_id", "ctr_id"),
        ("idx_contracts_contract_id", "contract_id"),
        # /oce/solicitation/{epin} resulting-contracts, and the notice<->procurement
        # crosswalk in main.py, which runs `LEFT JOIN LATERAL (SELECT ctr_id FROM
        # contracts WHERE epin = trim(c."PIN") LIMIT 1)` once PER crol ROW for a
        # whole year — the largest single win here.
        ("idx_contracts_epin", "epin"),
        # A solicitation's resulting contracts (modules/solicitationlink): the
        # contract EPIN is the 10-char solicitation EPIN plus an award suffix.
        # ⚠ Spelled EXACTLY as solicitationlink.KEY, or the planner ignores it.
        ("idx_contracts_solicitation_epin", "left(epin, 10)"),
        # Vendor profile contract list (oce.get_vendor, mcp get_vendor_profile).
        ("idx_contracts_vendor_name", "vendor_name"),
        # The vendor profile's software families (oce.get_vendor, `WITH mine`) match on
        # lower(trim(vendor_name)): idx_contracts_vendor_name cannot serve that spelling, so
        # it seq-scanned ~62k rows, 47ms, on every vendor page (performance #1142, 12-01).
        ("idx_contracts_vendor_name_lower_trim", "lower(trim(vendor_name))"),
    ],
    # The vendor profile's SBS certified-business lookup (oce._SBS_SQL), formal name OR
    # DBA, each folded to letters and digits: a seq scan of 11.8k rows, 38ms, on every
    # vendor page, 0.12ms with both (BitmapOr). Spelled EXACTLY as _SBS_SQL
    # (test_vendor_page_indexes.py). Performance #1142, 2026-12-01.
    "sbscertifiedbiz": [
        ("idx_sbs_formal_name_key", 'upper(regexp_replace("Vendor_Formal_Name", \'[^A-Za-z0-9]\', \'\', \'g\'))'),
        ("idx_sbs_dba_key", 'upper(regexp_replace("Vendor_DBA", \'[^A-Za-z0-9]\', \'\', \'g\'))'),
    ],
    "vendors": [
        ("idx_vendors_supplier_id", '"PASSPort Supplier-ID"'),
        ("idx_vendors_vendor_name", '"Vendor Name"'),
    ],
    "solicitations": [("idx_solicitations_epin", '"EPIN"')],
    # A facility's page and its follow (routers/facilities.py, 2026-12-03): one row by uid (34,446 rows; a seq scan
    # measured locally, ~3ms, every page view and every detector look).
    "facilitydb": [("idx_facilitydb_uid", "uid")],
    # The school register (build_school_register.py, monthly; modules/schoolregister). dbn and
    # location_code are its keys (PRIMARY KEY / UNIQUE): these serve the district pages (geo_district),
    # a building's schools (bldg: the SCA map's click, a campus page) and a building's BBL.
    "school_register": [("idx_school_register_geo_district", "geo_district"),
                        ("idx_school_register_bldg", "bldg"),
                        ("idx_school_register_bbl", "bbl")],
    # Payroll by title (build_payroll_title_crosswalk, WHERE-I-WORK-PLAN step 4). The endpoint
    # (routers/title_payroll.py) reads one code's row, City-wide or at one org, and counts the
    # code's strings in review; both tables are built whole and swapped, so the index lives here.
    "payroll_title_pay": [("idx_payroll_title_pay_code_org", "title_code, org_id")],
    "payroll_title_crosswalk": [("idx_payroll_title_crosswalk_code", "title_code, status")],
}


async def recreate_table_indexes(conn: asyncpg.Connection, table_name: str):
    """Recreate performance indexes after pipeline drops/recreates a table.

    Why: The data pipeline does DROP TABLE + CREATE TABLE on every import,
    which destroys manually-created indexes. This hook ensures critical
    indexes (e.g. wegov-org-id for org profile queries) survive data updates.

    ⚠ The extractor path is DROP + RENAME, not TRUNCATE: rows are COPYed into
    `_staging_<table>`, the real table is dropped and the staging one renamed
    over it. The staging table carries no indexes, so the renamed table has
    none either — which is why a hand-run CREATE INDEX cannot survive here and
    this hook is the only durable place to declare one.
    """
    indexes = TABLE_INDEXES.get(table_name, [])
    search = searchindexes.for_table(table_name)
    if not indexes and not search:
        return []
    created = 0
    # Returned, and each one logged at ERROR (a Sentry event): the post-ingest hook
    # raises on them so the table's hooks are re-run next cycle (Alix's review, M6).
    failed = []

    def fail(msg):
        failed.append(msg)
        logger.error("[indexes] %s", msg)
    for entry in indexes:
        # ⚠ A third element is an optional PARTIAL-index predicate. crol's
        # event-date index is `WHERE event_date_parsed IS NOT NULL` (16K of 1.1M
        # rows carry a date), and without this the declaration could not express it
        # — which is why that one lived inline in the importer instead.
        idx_name, col_expr = entry[0], entry[1]
        where = f' WHERE {entry[2]}' if len(entry) > 2 else ''
        try:
            await conn.execute(
                f'CREATE INDEX IF NOT EXISTS {idx_name} ON "{table_name}"({col_expr}){where}'
            )
            created += 1
            # ⚠ "ensured", not "Created": CREATE INDEX IF NOT EXISTS succeeds as a
            # no-op, so this line said "Created" for indexes that already existed —
            # which reads as evidence of work that did not happen. It matters now
            # that the log is actually readable (#249).
            print(f"[indexes] ✓ ensured {idx_name} on {table_name}")
        except Exception as e:
            print(f"[indexes] ✗ Failed to create {idx_name} on {table_name}: {exc_str(e)}")
            fail(f"{idx_name} on {table_name}: {exc_str(e)}")
    # ⚠ THE GIN HALF, and it had no durable home at all until now. TABLE_INDEXES
    # renders `CREATE INDEX ... ON tbl(expr)`, which cannot express
    # `USING gin (col gin_trgm_ops)`, so the global-search indexes were declared in
    # main.py and applied ONLY by /import-csv — a path `contracts` and
    # `solicitations` never take. Measured 2026-08-13: 5 of the 19 were missing on
    # prod, all 5 on those two tables, and contract search was a seq scan of 55,806
    # rows on every keystroke-completed query. Same module now serves both callers.
    if search:
        def search_log(m):
            print(f"[indexes] {m}")
            if "✗" in m or "failed" in m:
                fail(m.replace("[indexes] ", ""))
        created += await searchindexes.ensure(conn, table_name, log=search_log)
    # A freshly renamed table has no statistics until autovacuum gets to it, and
    # the planner will ignore a brand-new index while it thinks the table is
    # empty. ANALYZE makes the index take effect on the next query rather than
    # whenever autovacuum happens to run — otherwise this hook can report
    # success while every lookup still seq-scans.
    if created:
        try:
            await conn.execute(f'ANALYZE "{table_name}"')
            print(f"[indexes] ✓ ANALYZE {table_name}")
        except Exception as e:
            print(f"[indexes] ✗ ANALYZE {table_name} failed: {exc_str(e)}")
            fail(f"ANALYZE {table_name}: {exc_str(e)}")
    return failed


async def _index_hook(conn, table_name: str):
    """The post-ingest form of recreate_table_indexes: every index is still tried
    (one bad one costs no other), then the hook FAILS if any did, so the run is
    recorded as hooks-failed and re-run next cycle."""
    failed = await recreate_table_indexes(conn, table_name)
    if failed:
        raise RuntimeError(f"{len(failed)} index step(s) failed on {table_name}: {'; '.join(failed)}")


# Register index recreation as post-ingest hooks for affected tables.
# Inserted at position 0, not appended: `vendors` already carries three
# enrichment hooks that themselves query the table by name (vendor sub-tables,
# Doing Business, org<->vendor crosswalk), so rebuilding the indexes first
# means those hooks run against an indexed table instead of seq-scanning it.
# ⚠ THE UNION of both index families, not just TABLE_INDEXES. Registering only the
# btree tables is what left `contracts` and `solicitations` — which carry search
# indexes and nothing else — with no hook to restore their GIN indexes after the
# extractor dropped their tables.
for _tbl in sorted(set(TABLE_INDEXES) | searchindexes.tables()):
    if _tbl not in POST_INGEST_HOOKS:
        POST_INGEST_HOOKS[_tbl] = []
    POST_INGEST_HOOKS[_tbl].insert(
        0, lambda conn, t=_tbl: _index_hook(conn, t)
    )


# Upcoming technology solicitations (owner, 2026-10-08): classify what is new or
# changed among the upcoming ones after each PASSPort load, AFTER the index hook
# above restores the table's indexes. Capped per run (solicitationscope.HOOK_LIMIT).
POST_INGEST_HOOKS.setdefault("solicitations", []).append(solicitationscope.classify_hook)
# The org profile's Workforce tab (build_org_workforce, test_org_workforce.py): both
# of its sources. Appended, so each table's index hook (inserted at 0) runs first.
POST_INGEST_HOOKS.setdefault("payrolldata", []).append(rebuild_org_workforce_hook)
POST_INGEST_HOOKS.setdefault("civillist", []).append(rebuild_org_workforce_hook)
# Payroll by title (build_payroll_title_crosswalk, test_payroll_title_crosswalk.py): the same two
# sources, AFTER the workforce build (it reads the same payroll-number recovery).
POST_INGEST_HOOKS.setdefault("payrolldata", []).append(rebuild_payroll_title_crosswalk_hook)
POST_INGEST_HOOKS.setdefault("civillist", []).append(rebuild_payroll_title_crosswalk_hook)
# The budget explorer (build_budget_stages, test_omb_budget.py): OMB's expense budget
# totalled once per publication after each load.
POST_INGEST_HOOKS.setdefault("expensebudgetonnycopendata", []).append(rebuild_budget_stages_hook)
# Its funding split, fringe allocation, financial plans and plan changes (build_budget_plans,
# test_budget_plans.py), fetched from OMB's other files AFTER the stages: the build checks the
# funding against the fresh stage totals. The April plan file is loaded as expenseplan; the
# November plan has no load of its own, so a monthly cron runs the build too.
POST_INGEST_HOOKS["expensebudgetonnycopendata"].append(rebuild_budget_plans_hook)
POST_INGEST_HOOKS.setdefault("expenseplan", []).append(rebuild_budget_plans_hook)
# DCAS's provisionals report (build_provisionals, test_provisionals.py).
POST_INGEST_HOOKS.setdefault("provisionals", []).append(rebuild_provisionals_hook)
# Its org ids come from civillist's code -> wegov-org-id, so a civillist reload that
# re-matches an agency must rebuild it too (2026-10-30: 32 community-board rows kept
# another borough's board until the next provisionals load). BEFORE the rollups below.
POST_INGEST_HOOKS.setdefault("civillist", []).append(rebuild_provisionals_hook)
# Every NYC Jobs posting Databook has seen (build_job_snapshot, test_job_snapshot.py): the
# source holds only live postings, so a year's count needs Databook to remember them. BEFORE the
# title rollups below, which read it (a title's last posting closed).
POST_INGEST_HOOKS.setdefault("nycjobs", []).append(snapshot_job_postings_hook)
# ⚠ Tables the NORMALIZER loads through the api's /import-csv, whose hooks must still run. That
# endpoint ran hooks for `crol` only, and `process_normalized_dataset` (which runs them) has no
# caller: the daily cycle only QUEUES normalizer datasets. So /import-csv marks these tables' hooks
# as owed and the next cycle's rerun_pending_hooks runs them (measured 2026-12-01: job_posting_seen
# frozen since 10-22, five weekly nycjobs loads with no hook). Only tables listed here: other
# normalizer tables have hooks too, unrun the same way, and each needs its own measured change.
# nycgreenbook (2026-12-03): its weekly loads arrive the same way, so the agency heads it derives
# (enrich_agency.py) last ran 07-30 and six agencies' pages named a head the Green Book no longer
# lists (ACS, DORIS, DVS, OTI, SCA, the Board of Correction), and TLC and three others named none.
IMPORT_CSV_HOOK_TABLES = ("nycjobs", "nycgreenbook")
# The Title Explorer's rollups (build_title_rollups, test_title_rollups.py): every
# source it reads. On provisionals it runs AFTER rebuild_provisionals_hook, which
# writes the table it reads; build_time_to_list calls it after its weekly swap.
for _tbl in ("civillist", "positionschedule", "provisionals", "nycjobs", "civillistactive",
             "nyccivilservicetitles"):
    POST_INGEST_HOOKS.setdefault(_tbl, []).append(rebuild_title_rollups_hook)


async def run_post_ingest_hooks(table_name: str,
                                conn: asyncpg.Connection):
    """Run registered post-ingest hooks for a successfully updated table.

    Why: When source data changes, any derived analytics must be regenerated.
    Each hook receives the DB connection so it can query fresh data.
    """
    hooks = POST_INGEST_HOOKS.get(table_name, [])
    if not hooks:
        return []

    print(f"[hooks] Running {len(hooks)} post-ingest hook(s) for {table_name}")
    failed = []
    for hook_fn in hooks:
        name = f"{hook_fn.__module__}.{hook_fn.__name__}"
        try:
            await hook_fn(conn)
            print(f"[hooks] ✓ {name}")
        except Exception as e:
            print(f"[hooks] ✗ {name}: {exc_str(e)}")
            # ERROR, not print: a Sentry event (modules/applog.py). The ingest is
            # already recorded as a success, so this was the only trace (M6).
            logger.error("[hooks] %s failed for %s: %s", name, table_name, exc_str(e))
            failed.append(name)
    return failed


# last_error's prefix while a table's post-ingest hooks are owed. ⚠ Before 2026-11-10
# a hook failure was print-only AFTER the ingest was recorded as a success
# (last_error = NULL), and an api stopped mid-hooks left nothing to say so: the next
# cycle saw "up to date" and never re-ran them (Alix's review, M6). Now the marker is
# set BEFORE the hooks run, replaced by the failures if any, cleared when all pass;
# every cycle re-runs the hooks of each table still marked (rerun_pending_hooks).
# last_error rather than a new column: no schema change to deploy.
# ⚠ So no other write may erase it (review 2026-11-14 L33: a later ingest failure overwrote
# it and the owed hooks were forgotten). The marker is the FIRST LINE of last_error and any
# other error the lines after it: update_registry replaces only those lines, and only
# _set_hooks_marker writes or removes the marker line.
HOOKS_PENDING = "post-ingest hooks"
# last_error = $n, keeping a hooks marker's first line ahead of the new value.
_KEEP_HOOKS_SQL = ("CASE WHEN last_error LIKE '{p}%' AND coalesce(${n}, '') NOT LIKE '{p}%' "
                   "THEN split_part(last_error, E'\\n', 1) || coalesce(E'\\n' || ${n}, '') ELSE ${n} END")
# What last_error says besides a hooks marker: the lines after the marker, or all of it.
_OTHER_ERROR_SQL = ("CASE WHEN last_error LIKE '{p}%' THEN nullif(substr(last_error, CASE WHEN "
                    "strpos(last_error, E'\\n') > 0 THEN strpos(last_error, E'\\n') + 1 "
                    "ELSE length(last_error) + 1 END), '') ELSE last_error END").format(p=HOOKS_PENDING)


async def run_hooks_recorded(conn, table_name: str) -> list:
    """run_post_ingest_hooks with the outcome recorded on the table's registry row."""
    if not POST_INGEST_HOOKS.get(table_name):
        return []
    marker = (f"{HOOKS_PENDING} pending since {datetime.now(timezone.utc).isoformat()} "
              f"(not finished: re-run next cycle)")
    await _set_hooks_marker(conn, table_name, marker)
    failed = await run_post_ingest_hooks(table_name, conn)
    await _set_hooks_marker(conn, table_name,
                            f"{HOOKS_PENDING} failed: {', '.join(failed)} (re-run next cycle)"
                            if failed else None)
    return failed


async def _set_hooks_marker(conn, table_name: str, marker):
    """Write the hooks marker. A NULL only clears a hooks marker, never another error;
    a failure to write is logged, never raised (the load and the hooks stand)."""
    try:
        if marker is None:
            # The marker line goes; an ingest error written after it (update_registry) stays.
            await conn.execute(
                f"UPDATE dataset_registry SET last_error = {_OTHER_ERROR_SQL} "
                "WHERE table_name = $1 AND last_error LIKE $2", table_name, HOOKS_PENDING + "%")
        else:
            # The marker line is (re)written; another error already recorded stays after it.
            await conn.execute(
                f"UPDATE dataset_registry SET last_error = $2 || coalesce(E'\\n' || {_OTHER_ERROR_SQL}, '') "
                "WHERE table_name = $1", table_name, marker)
    except Exception as e:  # noqa: BLE001
        logger.error("[hooks] could not record hooks state for %s: %s", table_name, exc_str(e))


async def rerun_pending_hooks(conn) -> list:
    """Re-run the hooks of every active table whose last run did not finish or failed.
    Returns the tables re-run."""
    try:
        rows = await conn.fetch(
            "SELECT DISTINCT table_name FROM dataset_registry "
            "WHERE is_active = TRUE AND last_error LIKE $1 ORDER BY table_name",
            HOOKS_PENDING + "%")
    except Exception as e:  # noqa: BLE001
        logger.error("[hooks] could not read pending hooks: %s", exc_str(e))
        return []
    tables = [r["table_name"] for r in rows]
    for table_name in tables:
        if not POST_INGEST_HOOKS.get(table_name):
            # No hooks registered any more: nothing is owed. (An ingest no longer clears the
            # marker, so without this it would stay forever.)
            await _set_hooks_marker(conn, table_name, None)
            continue
        print(f"[hooks] {table_name}: re-running post-ingest hooks owed from an earlier run")
        await run_hooks_recorded(conn, table_name)
    return tables



# =============================================================================
# Database Helpers
# =============================================================================

async def get_db_connection() -> asyncpg.Connection:
    """Create a standalone asyncpg connection for scheduler operations."""
    db_cfg = getattr(Config, 'db', {}) or {}
    db_user = os.environ.get('POSTGRES_USER', db_cfg.get('user', 'postgres'))
    db_pass = dbcreds.password(db_cfg.get('pwd', ''))
    db_host = os.environ.get('POSTGRES_HOST', db_cfg.get('host', '127.0.0.1'))
    db_name = os.environ.get('POSTGRES_DB', db_cfg.get('dbname', 'databook'))
    return await asyncpg.connect(
        user=db_user, password=db_pass, host=db_host, database=db_name
    )


async def get_active_datasets(conn: asyncpg.Connection) -> list[dict]:
    """Fetch all active datasets from the registry."""
    rows = await conn.fetch(
        "SELECT * FROM dataset_registry WHERE is_active = TRUE ORDER BY id"
    )
    return [dict(r) for r in rows]


async def update_registry(conn: asyncpg.Connection, dataset_id: int, **kwargs):
    """Update specific fields in the dataset registry."""
    sets = []
    vals = []
    for i, (k, v) in enumerate(kwargs.items(), 1):
        if k == "last_error":
            # Never erase owed hooks (HOOKS_PENDING): the marker line stays ahead of this error.
            sets.append("last_error = " + _KEEP_HOOKS_SQL.format(p=HOOKS_PENDING, n=i + 1))
        else:
            sets.append(f"{k} = ${i + 1}")
        vals.append(v)
    vals.insert(0, dataset_id)
    await conn.execute(
        f"UPDATE dataset_registry SET {', '.join(sets)} WHERE id = $1",
        *vals
    )


def _qident(name: str) -> str:
    """A Postgres identifier, double-quoted with embedded quotes doubled."""
    return '"' + str(name).replace('"', '""') + '"'


# last_error's prefix for a Socrata metadata poll that returned nothing (404, 403,
# timeout, no timestamp). ⚠ Before 2026-11-10 a failed poll wrote
# last_source_updated_at = NULL, and dataset-staleness.sh requires it NOT NULL, so a
# dataset retired or renamed at source silently left the monitor (Alix's review, M4).
METADATA_POLL_FAILED = "metadata poll failed"


async def record_metadata_poll(conn, dataset_id: int, checked_at: datetime,
                               source_updated: Optional[datetime], socrata_id: str):
    """Write one metadata poll to the registry. A failed poll NEVER overwrites
    last_source_updated_at: the last known value stays (so the staleness monitor keeps
    measuring) and last_error says the poll failed, unless a different error is
    already recorded (that one is the louder fact). A good poll clears only a
    metadata-poll error."""
    if source_updated:
        await conn.execute(
            "UPDATE dataset_registry SET last_checked_at = $2, last_source_updated_at = $3, "
            "last_error = CASE WHEN last_error LIKE $4 THEN NULL ELSE last_error END WHERE id = $1",
            dataset_id, checked_at, source_updated, METADATA_POLL_FAILED + "%")
        return
    current = await conn.fetchval("SELECT last_error FROM dataset_registry WHERE id = $1", dataset_id)
    msg = poll_failed_error(current, socrata_id, checked_at)
    if msg is None:
        await conn.execute("UPDATE dataset_registry SET last_checked_at = $2 WHERE id = $1", dataset_id, checked_at)
        return
    await conn.execute(
        "UPDATE dataset_registry SET last_checked_at = $2, last_error = $3 WHERE id = $1",
        dataset_id, checked_at, msg)


# The first failed poll's time, kept in the marker while the polls keep failing, so
# scripts/dataset-staleness.sh can alert on a source that has not answered for N days (a dataset
# retired or renamed at source) instead of leaving it a row on Data Health (review 2026-11-20 M17).
# ⚠ The monitor parses "(since <ISO time>)": change both together.
POLL_FAILED_SINCE = METADATA_POLL_FAILED + " (since "


def poll_failed_error(current: Optional[str], socrata_id: str, checked_at: datetime) -> Optional[str]:
    """The last_error a failed poll writes, or None to leave it. A different error already recorded
    stays (it is the louder fact); a poll failure already dated stays, so its date is the FIRST
    failure; anything else (none, or a marker from before the date was kept) starts the clock now."""
    if current and not current.startswith(METADATA_POLL_FAILED):
        return None
    if current and current.startswith(POLL_FAILED_SINCE):
        return None
    return (f"{POLL_FAILED_SINCE}{checked_at.isoformat()}): Socrata metadata for {socrata_id} gave no "
            f"update time (HTTP error, timeout or no rowsUpdatedAt); the last known source date is kept")


async def table_row_count(conn, table_name: str) -> Optional[int]:
    """The table's real row count, for estimated_rows after an incremental load.
    ⚠ Incremental paths wrote the DELTA's size there, so a no-change day set it to 0
    and the dataset fell out of /pipeline/dataset-counts (Alix's review, M7). None
    when it cannot be counted: the caller then leaves estimated_rows as it was."""
    try:
        return int(await conn.fetchval(f"SELECT count(*) FROM {_qident(table_name)}"))
    except Exception as e:  # noqa: BLE001 - the load stands; the old figure stays
        logger.warning("row count for %s failed: %s", table_name, exc_str(e))
        return None


def _rows_field(count: Optional[int]) -> dict:
    return {} if count is None else {"estimated_rows": count}


async def log_ingestion(conn: asyncpg.Connection, table_name: str,
                        s3_url: str, status: str, row_count: int = None,
                        error_message: str = None):
    """Record an ingestion event in the ingestion_log table."""
    try:
        await conn.execute("""
            INSERT INTO ingestion_log (table_name, s3_url, status, row_count, error_message)
            VALUES ($1, $2, $3, $4, $5)
        """, table_name, s3_url or '', status, row_count, error_message)
    except Exception as e:
        print(f"[scheduler] Failed to log ingestion for {table_name}: {exc_str(e)}")


# =============================================================================
# Socrata Metadata Polling
# =============================================================================

async def check_socrata_metadata(socrata_id: str,
                                 session: aiohttp.ClientSession
                                 ) -> Optional[datetime]:
    """
    Poll the Socrata metadata API to get the last data update timestamp.

    Why: Socrata returns `rowsUpdatedAt` as a Unix timestamp (always present)
    and `dataUpdatedAt` which is often null. We prefer `rowsUpdatedAt` for
    reliable change detection.
    """
    url = SOCRATA_META_URL.format(socrata_id=socrata_id)
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                print(f"[scheduler] Socrata meta {socrata_id}: HTTP {resp.status}")
                return None
            meta = await resp.json()

            # Prefer rowsUpdatedAt (Unix int), fall back to dataUpdatedAt
            ts = meta.get('rowsUpdatedAt') or meta.get('dataUpdatedAt')
            if ts is None:
                return None

            # Unix timestamp (int/float)
            if isinstance(ts, (int, float)):
                return datetime.fromtimestamp(ts, tz=timezone.utc)

            # ISO string fallback
            if isinstance(ts, str):
                return datetime.fromisoformat(
                    ts.replace('Z', '+00:00')
                )
    except Exception as e:
        print(f"[scheduler] Socrata meta {socrata_id} error: {exc_str(e)}")
    return None


# =============================================================================
# Ingestion: Full Replace
# =============================================================================

async def _archive_raw(body: bytes, fetched: dict, ds: dict) -> None:
    """Keep the City's bytes in the raw archive (modules/rawarchive; no-op until
    configured). Off the event loop, on the archive's own pool (not the default
    executor asyncpg needs for DNS): a CROL-size upload must not stall the api."""
    if not rawarchive.configured():
        return
    await rawarchive.archive_async(body, fetched["sha256"], table=ds.get("table_name"),
                                   source_url=fetched.get("url"), fetched_at=fetched.get("fetched_at"))


async def full_replace_import(conn: asyncpg.Connection, ds: dict,
                              session: aiohttp.ClientSession) -> dict:
    """
    Download full CSV from Socrata and replace the table contents.

    Uses TRUNCATE + COPY for atomicity. The result carries `source` (the raw
    file's hash, modules/provenance) whenever bytes were fetched, whatever the
    outcome; the caller records it.
    """
    fetched = {}
    result = await _full_replace_import(conn, ds, session, fetched)
    if fetched and "source" not in result:
        result["source"] = fetched
    return result


async def _enrichment_columns_lost(conn, table_name: str, staging: str) -> list:
    """Databook's own columns (`wegov-…`, added by the normalizer) that the live
    table has and the staged replacement lacks. A swap that would drop them is
    refused (the old table stays), because every org-scoped reader filters on them.

    ⚠ 2026-10-06: a forced raw Socrata reload of 34 normalizer-built tables (selected
    by needs_normalization, the manual check endpoint's rule, not normalizer_dataset_id,
    the scheduler's) swapped in tables without "wegov-org-id": org-profile stats 500'd
    while org tabs silently emptied (the section endpoint returns [] on a missing
    column). The daily cycle routes by normalizer_dataset_id and never took that path;
    the manual check did (fixed in routers/data_pipeline.py). This is the backstop for
    any path that still could. Only Databook's columns are guarded: a column the City
    itself drops is a real change and still loads."""
    try:
        live = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = $1", table_name)
        new = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = $1", staging)
    except Exception:  # noqa: BLE001 - no live table (first import): nothing to lose
        return []
    have = {r["column_name"] for r in new}
    return sorted(r["column_name"] for r in live
                  if r["column_name"].startswith("wegov-") and r["column_name"] not in have)


async def _refuse_if_enrichment_lost(conn, table_name: str, staging: str):
    """None when the swap may proceed; otherwise drops the staging table and returns
    the failure result the caller hands back (the live table is untouched)."""
    lost = await _enrichment_columns_lost(conn, table_name, staging)
    if not lost:
        return None
    msg = (f"refusing swap: the new data lacks Databook's {', '.join(lost)} "
           f"(the live table was built by the normalizer; load it through the normalizer)")
    print(f"[SAFETY] ⚠️  {table_name}: {msg}", flush=True)
    await conn.execute(f'DROP TABLE IF EXISTS "{staging}"')
    return {"status": "fail", "error": msg}


async def _full_replace_import(conn, ds, session, fetched: dict) -> dict:
    socrata_id = ds['socrata_id']
    table_name = ds['table_name']
    url = f"{SOCRATA_BASE}/api/views/{socrata_id}/rows.csv?accessType=DOWNLOAD"

    print(f"[scheduler] Full replace: {table_name} from {socrata_id}")

    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=600)) as resp:
            if resp.status != 200:
                return {"status": "fail", "error": f"HTTP {resp.status}"}
            # Hash the bytes as the City published them, before any decoding.
            body = await resp.read()
            fetched.update(provenance.digest(body, str(resp.url)))
            await _archive_raw(body, fetched, ds)
            csv_text = body.decode(resp.get_encoding())

        reader = csv.DictReader(io.StringIO(csv_text))
        rows = list(reader)
        if not rows:
            # Distinguish the two zero-row cases in the error we store on the
            # registry, because they need different responses. A header with no
            # data rows means the SOURCE is publishing an empty dataset (NYC Open
            # Data jvk9-k4re did exactly this on 2026-07-01) — nothing to retry,
            # and scripts/dataset-staleness.sh will report it against the City's
            # own LL251 row count. No header at all means a truncated or broken
            # response, which is worth investigating on our side.
            if reader.fieldnames:
                return {"status": "fail",
                        "error": f"Source published {len(reader.fieldnames)} "
                                 f"columns and 0 data rows (empty at source)"}
            return {"status": "fail", "error": "Empty CSV (no header in response)"}

        columns = list(rows[0].keys())

        # Deduplicate column names
        clean_cols = dedupe_columns(columns)

        # Atomic swap: create staging → swap
        staging = f"_staging_{table_name}"
        col_defs = ', '.join([f'"{c}" TEXT' for c in clean_cols])

        await conn.execute(f'DROP TABLE IF EXISTS "{staging}"')
        await conn.execute(f'CREATE TABLE "{staging}" ({col_defs})')

        # Batch insert
        batch_size = 5000
        total = 0
        for i in range(0, len(rows), batch_size):
            batch = [tuple(row.get(col, '') for col in columns)
                     for row in rows[i:i + batch_size]]
            await conn.copy_records_to_table(
                staging, records=batch, columns=clean_cols
            )
            total += len(batch)

        # Safety check: compare staging row count against existing table
        # to prevent data loss from truncated imports
        try:
            existing = await conn.fetchval(
                f'SELECT count(*) FROM "{table_name}"')
            if existing and existing > 0 and total < existing * 0.5:
                msg = (f"Safety check: staging has {total:,} "
                       f"rows vs existing {existing:,} "
                       f"({total/existing:.0%}). Aborting swap.")
                print(f"[SAFETY] ⚠️  {table_name}: {msg}", flush=True)
                await conn.execute(
                    f'DROP TABLE IF EXISTS "{staging}"')
                return {"status": "fail", "error": msg}
        except Exception:
            pass  # Table may not exist yet (first import)

        refused = await _refuse_if_enrichment_lost(conn, table_name, staging)
        if refused:
            return refused

        # Atomic swap: DROP old + RENAME staging in ONE transaction. The DDL holds
        # an ACCESS EXCLUSIVE lock, so concurrent readers block until commit and
        # then see the new table — instead of hitting a window where the table is
        # briefly absent (the source of transient UndefinedTable/UndefinedColumn 500s).
        async with conn.transaction():
            await conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
            await conn.execute(
                f'ALTER TABLE "{staging}" RENAME TO "{table_name}"'
            )

        return {"status": "success", "rows": total}

    except Exception as e:
        return {"status": "fail", "error": str(e)}


# =============================================================================
# Ingestion: Incremental Append
# =============================================================================

async def incremental_append(conn: asyncpg.Connection, ds: dict,
                             session: aiohttp.ClientSession) -> dict:
    """Incremental load; like full_replace_import, the result carries `source`."""
    fetched = {}
    result = await _incremental_append(conn, ds, session, fetched)
    if fetched and "source" not in result:
        result["source"] = fetched
    return result


# A delta is fetched in pages of INCREMENTAL_PAGE_SIZE until a short page. Before
# 2026-11-10 it was ONE request with $limit=50000 and the run was stamped fresh, so
# after an outage or a Socrata re-stamp everything past the oldest 50,000 changed rows
# was skipped until the 30-day full refresh (Alix's review, M2). A delta larger than
# INCREMENTAL_MAX_PAGES pages FAILS (nothing loaded, nothing stamped): the rows are
# held in memory before the upsert, and a delta that size wants a full replace.
INCREMENTAL_PAGE_SIZE = 50000
INCREMENTAL_MAX_PAGES = 10


async def _fetch_delta_pages(session, url: str, params: dict, ds: dict, fetched: dict) -> dict:
    """Every page of an incremental delta: {"rows": [...]} or {"error": "..."}.

    Provenance: one page is a file (as before); several are ONE record of kind
    'pages' with a manifest (modules/pagelog, owner decision 2026-10-05). Each
    page's bytes are archived under their own hash as they arrive."""
    log = pagelog.PageLog(SOCRATA_BASE, kind="socrata-pages", archive=False)
    rows: list = []
    error = None
    try:
        for page in range(INCREMENTAL_MAX_PAGES + 1):
            if page == INCREMENTAL_MAX_PAGES:
                error = (f"delta exceeds {INCREMENTAL_MAX_PAGES} pages of "
                         f"{INCREMENTAL_PAGE_SIZE:,} rows; nothing loaded or stamped "
                         f"fresh: run a full refresh")
                break
            q = dict(params, **{"$limit": str(INCREMENTAL_PAGE_SIZE),
                                "$offset": str(page * INCREMENTAL_PAGE_SIZE)})
            async with session.get(url, params=q,
                                   timeout=aiohttp.ClientTimeout(total=300)) as resp:
                if resp.status != 200:
                    error = f"HTTP {resp.status}" + (f" on page {page + 1}" if page else "")
                    break
                # The delta as the City served it (resp.url carries the $where window).
                body = await resp.read()
                requested = str(resp.url)
                encoding = resp.get_encoding()
            got = provenance.digest(body, requested)
            await _archive_raw(body, got, ds)
            await log.add_async(requested, body, label=f"offset {page * INCREMENTAL_PAGE_SIZE}")
            if page == 0:
                fetched.update(got)
            page_rows = list(csv.DictReader(io.StringIO(body.decode(encoding))))
            rows.extend(page_rows)
            if len(page_rows) < INCREMENTAL_PAGE_SIZE:
                break
    finally:
        if len(log.pages) > 1:
            manifest = log.manifest(table=ds.get("table_name"), records=len(rows))
            src = provenance.manifest_source(manifest, archive=False)
            if rawarchive.configured():
                await rawarchive.archive_async(manifest, src["manifest_sha256"], source_url=SOCRATA_BASE,
                                               kind="page-manifest", digest=src["sha256"],
                                               table=ds.get("table_name"))
            fetched.clear()
            fetched.update(src)
    return {"error": error} if error else {"rows": rows}


async def _incremental_append(conn: asyncpg.Connection, ds: dict,
                              session: aiohttp.ClientSession, fetched: dict) -> dict:
    """
    Fetch only rows updated since the last ingestion using Socrata's
    :updated_at system field, then UPSERT using the natural key.

    Why: The SODA resource API returns lowercase column names (e.g. request_id)
    but existing DB tables may have CamelCase columns (e.g. RequestID) from
    prior CSV imports. We build a case-insensitive column mapping to bridge
    this gap.
    """
    socrata_id = ds['socrata_id']
    table_name = ds['table_name']
    natural_key = ds.get('natural_key')
    last_ingested = ds.get('last_ingested_at')

    if not natural_key:
        # Fall back to full replace if no natural key defined
        print(f"[scheduler] No natural key for {table_name}, falling back to full replace")
        return await full_replace_import(conn, ds, session)

    print(f"[scheduler] Incremental append: {table_name} (key={natural_key})")

    # Build the SODA query with :updated_at filter. `:id` breaks ties so a page
    # boundary inside one :updated_at second neither repeats nor skips a row.
    params = {"$order": ":updated_at ASC, :id ASC"}
    if last_ingested:
        since = last_ingested.strftime("%Y-%m-%dT%H:%M:%S")
        params["$where"] = f":updated_at > '{since}'"

    url = SOCRATA_RESOURCE_URL.format(socrata_id=socrata_id)

    try:
        fetch = await _fetch_delta_pages(session, url, params, ds, fetched)
        if "error" in fetch:
            return {"status": "fail", "error": fetch["error"]}
        rows = fetch["rows"]

        if not rows:
            print(f"[scheduler] No new rows for {table_name}")
            return {"status": "success", "rows": 0}

        csv_columns = list(rows[0].keys())

        # Check if table exists; if not, create it with CSV column names
        table_exists = await conn.fetchval("""
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_name = $1 AND table_schema = 'public'
            )
        """, table_name)

        if not table_exists:
            col_defs = ', '.join([f'"{c}" TEXT' for c in csv_columns])
            await conn.execute(f'CREATE TABLE "{table_name}" ({col_defs})')
            # No mapping needed — columns match CSV
            db_columns = csv_columns
            nk_db = natural_key
        else:
            # Build case-insensitive mapping: csv_col (lowercase) → db_col (actual)
            db_cols_result = await conn.fetch("""
                SELECT column_name FROM information_schema.columns
                WHERE table_name = $1 AND table_schema = 'public'
            """, table_name)
            db_col_names = [r['column_name'] for r in db_cols_result]
            db_col_lower_map = {c.lower(): c for c in db_col_names}

            # Map CSV columns → DB columns (skip CSV cols not in DB)
            db_columns = []
            csv_to_db = {}
            for cc in csv_columns:
                db_name = db_col_lower_map.get(cc.lower())
                if db_name:
                    db_columns.append(db_name)
                    csv_to_db[cc] = db_name

            if not db_columns:
                return {"status": "fail",
                        "error": "No matching columns between CSV and DB"}

            # Map the natural key to its DB column name
            nk_db = db_col_lower_map.get(natural_key.lower(), natural_key)
            csv_columns = [cc for cc in csv_columns if cc in csv_to_db]

        # Use a staging table for the UPSERT (with DB column names)
        staging = f"_delta_{table_name}"
        col_defs = ', '.join([f'"{c}" TEXT' for c in db_columns])

        await conn.execute(f'DROP TABLE IF EXISTS "{staging}"')
        await conn.execute(f'CREATE TABLE "{staging}" ({col_defs})')

        # Insert delta rows into staging
        batch_size = 5000
        total = 0
        for i in range(0, len(rows), batch_size):
            batch = [tuple(row.get(col, '') for col in csv_columns)
                     for row in rows[i:i + batch_size]]
            await conn.copy_records_to_table(
                staging, records=batch, columns=db_columns
            )
            total += len(batch)

        # UPSERT from staging into main table
        # First ensure the natural key has a unique constraint
        constraint_name = f"uq_{table_name}_{nk_db.replace(' ', '_').lower()}"
        try:
            await conn.execute(f"""
                ALTER TABLE "{table_name}"
                ADD CONSTRAINT "{constraint_name}"
                UNIQUE ("{nk_db}")
            """)
        except Exception as e:
            # Constraint or backing index may already exist
            if 'already exists' in str(e):
                pass
            else:
                raise

        # Build UPSERT
        insert_cols = ', '.join([f'"{c}"' for c in db_columns])
        update_sets = ', '.join([
            f'"{c}" = EXCLUDED."{c}"'
            for c in db_columns if c != nk_db
        ])

        await conn.execute(f"""
            INSERT INTO "{table_name}" ({insert_cols})
            SELECT {insert_cols} FROM "{staging}"
            ON CONFLICT ("{nk_db}") DO UPDATE SET {update_sets}
        """)

        # Clean up staging
        await conn.execute(f'DROP TABLE IF EXISTS "{staging}"')

        # Post-processing: backfill normalized columns and parse dates
        if ds.get('entity_column') and ds.get('canonical_id_column'):
            await post_normalize(
                conn, table_name,
                ds['entity_column'], ds['canonical_id_column'])
        await post_parse_dates(conn, table_name)

        return {"status": "success", "rows": total}

    except Exception as e:
        # Clean up staging on error
        try:
            await conn.execute(f'DROP TABLE IF EXISTS "_delta_{table_name}"')
        except Exception:
            pass
        return {"status": "fail", "error": str(e)}


async def post_normalize(conn: asyncpg.Connection, table_name: str,
                         entity_col: str, canonical_id_col: str):
    """Backfill entity mappings for newly inserted rows using existing data.

    Why: When rows are UPSERTed directly from Socrata (bypassing the
    normalizer), they lack canonical entity IDs (wegov-org-id, etc.).
    This function fills them via self-join on the entity column, using
    known mappings from previously normalized rows in the same table.
    """
    try:
        # Check if columns exist
        cols = await conn.fetch("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name = $1 AND table_schema = 'public'
        """, table_name)
        col_names = {r['column_name'] for r in cols}

        if entity_col not in col_names or canonical_id_col not in col_names:
            print(f"[post_normalize] {table_name}: columns missing "
                  f"({entity_col}, {canonical_id_col})")
            return

        # Build mapping from existing rows
        updated = await conn.fetchval(f"""
            WITH mappings AS (
                SELECT DISTINCT "{entity_col}" as entity,
                       "{canonical_id_col}" as canonical_id
                FROM "{table_name}"
                WHERE "{canonical_id_col}" IS NOT NULL
                  AND "{canonical_id_col}" != ''
            )
            UPDATE "{table_name}" t
            SET "{canonical_id_col}" = m.canonical_id
            FROM mappings m
            WHERE t."{entity_col}" = m.entity
              AND (t."{canonical_id_col}" IS NULL OR t."{canonical_id_col}" = '')
            RETURNING 1
        """)

        # Also backfill wegov-org-name if it exists
        if 'wegov-org-name' in col_names and canonical_id_col == 'wegov-org-id':
            await conn.execute(f"""
                WITH mappings AS (
                    SELECT DISTINCT "{entity_col}" as entity,
                           "wegov-org-name" as org_name
                    FROM "{table_name}"
                    WHERE "wegov-org-name" IS NOT NULL
                      AND "wegov-org-name" != ''
                )
                UPDATE "{table_name}" t
                SET "wegov-org-name" = m.org_name
                FROM mappings m
                WHERE t."{entity_col}" = m.entity
                  AND (t."wegov-org-name" IS NULL OR t."wegov-org-name" = '')
            """)

        print(f"[post_normalize] {table_name}: backfilled entity mappings")

    except Exception as e:
        print(f"[post_normalize] {table_name}: error — {exc_str(e)}")


async def post_parse_dates(conn: asyncpg.Connection, table_name: str):
    """Fill *_parsed date columns from their raw counterparts.

    Why: The normalizer adds parsed DATE columns (event_date_parsed,
    start_date_parsed) for efficient queries. When rows arrive directly
    from Socrata, these columns are NULL. This parses the raw text dates.
    """
    # Map of parsed column → raw source column
    date_pairs = {
        'event_date_parsed': 'EventDate',
        'start_date_parsed': 'StartDate',
    }

    try:
        cols = await conn.fetch("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name = $1 AND table_schema = 'public'
        """, table_name)
        col_names = {r['column_name'] for r in cols}

        for parsed_col, raw_col in date_pairs.items():
            if parsed_col not in col_names or raw_col not in col_names:
                continue

            # Parse MM/DD/YYYY from the first 10 chars of the raw column
            updated = await conn.execute(f"""
                UPDATE "{table_name}"
                SET "{parsed_col}" = TO_DATE(
                    SUBSTRING("{raw_col}" FROM 1 FOR 10), 'MM/DD/YYYY')
                WHERE "{parsed_col}" IS NULL
                  AND "{raw_col}" IS NOT NULL
                  AND "{raw_col}" != ''
                  AND length("{raw_col}") >= 10
            """)
            print(f"[post_parse_dates] {table_name}: filled {parsed_col}")

            # Recreate partial index if needed
            idx_name = f"idx_{table_name}_{parsed_col.replace('_parsed', '')}"
            await conn.execute(f"""
                CREATE INDEX IF NOT EXISTS "{idx_name}"
                ON "{table_name}" ("{parsed_col}")
                WHERE "{parsed_col}" IS NOT NULL
            """)

    except Exception as e:
        print(f"[post_parse_dates] {table_name}: error — {exc_str(e)}")


async def needs_full_refresh(conn: asyncpg.Connection, ds: dict) -> bool:
    """Check if an incremental dataset needs a full normalizer refresh.

    Why: Incremental Socrata-direct imports bypass the normalizer, so new
    entity names won't get canonical mappings. A full normalizer refresh
    every 30 days catches any drift and ensures complete normalization.
    """
    table_name = ds['table_name']
    try:
        last_full = await conn.fetchval("""
            SELECT MAX(ingested_at) FROM ingestion_log
            WHERE table_name = $1
              AND status = 'success'
              AND s3_url LIKE '%s3%'
        """, table_name)
        if not last_full:
            return True
        return (datetime.now(timezone.utc) - last_full).days >= 30
    except Exception:
        return True


# =============================================================================
# Unmapped Entity Scanner
# =============================================================================

async def scan_unmapped_entities(conn: asyncpg.Connection,
                                ds: dict) -> list[str]:
    """
    After ingestion, check for rows missing canonical entity IDs.

    Returns a list of newly discovered unmapped entity values.
    """
    if not ds.get('needs_normalization') or not ds.get('entity_column'):
        return []

    table_name = ds['table_name']
    entity_col = ds['entity_column']
    id_col = ds.get('canonical_id_column', 'wegov-org-id')

    # Check if both columns exist in the table
    try:
        cols = await conn.fetch("""
            SELECT column_name FROM information_schema.columns
            WHERE table_name = $1 AND table_schema = 'public'
        """, table_name)
        col_names = {r['column_name'] for r in cols}
        if entity_col not in col_names or id_col not in col_names:
            print(f"[scanner] Columns missing in {table_name}: "
                  f"need {entity_col}, {id_col}")
            return []
    except Exception:
        return []

    # Find entity values with no canonical ID
    try:
        unmapped_rows = await conn.fetch(f"""
            SELECT DISTINCT "{entity_col}" as entity_value
            FROM "{table_name}"
            WHERE ("{id_col}" IS NULL OR "{id_col}" = '')
              AND "{entity_col}" IS NOT NULL
              AND TRIM("{entity_col}") != ''
        """)
    except Exception as e:
        print(f"[scanner] Query failed for {table_name}: {exc_str(e)}")
        return []

    new_unmapped = []
    for row in unmapped_rows:
        val = row['entity_value'].strip()
        if not val:
            continue

        # Check if this is a NEW unmapped entity
        existing = await conn.fetchval("""
            SELECT 1 FROM unmapped_entities
            WHERE table_name = $1 AND entity_column = $2 AND entity_value = $3
        """, table_name, entity_col, val)

        if not existing:
            await conn.execute("""
                INSERT INTO unmapped_entities
                    (table_name, entity_column, entity_value, core_dataset)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT DO NOTHING
            """, table_name, entity_col, val, 'orgs')
            new_unmapped.append(val)

    if new_unmapped:
        print(f"[scanner] {len(new_unmapped)} new unmapped entities "
              f"in {table_name}.{entity_col}")

    return new_unmapped


# =============================================================================
# Alert Emails
# =============================================================================

async def send_unmapped_alert(table_name: str, entity_col: str,
                              new_entities: list[str],
                              normalizer_id: int = None):
    """Send an alert email when new unmapped entities are discovered."""
    try:
        import boto3
        ses = boto3.client('ses', region_name='us-east-1')

        entity_list = '\n'.join([f"  • {e}" for e in new_entities[:20]])
        extra = (f"\n  ... and {len(new_entities) - 20} more"
                 if len(new_entities) > 20 else "")

        normalizer_url = ""
        if normalizer_id:
            normalizer_url = (f"\nMap these entities in the normalizer:\n"
                              f"{NORMALIZER_BASE_URL}/admin/matches"
                              f"/{normalizer_id}\n")

        body = (
            f"{len(new_entities)} new unmapped {entity_col} value(s) appeared "
            f"in the {table_name} dataset that aren't mapped to canonical "
            f"Databook organizations:\n\n{entity_list}{extra}\n"
            f"{normalizer_url}\n"
            f"Action required: Manual mapping needed in the normalizer.\n\n"
            f"Dataset: {table_name} | Column: {entity_col} | "
            f"Time: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
        )

        ses.send_email(
            Source=f"Databook Pipeline <{ALERT_FROM}>",
            Destination={"ToAddresses": [ALERT_TO]},
            Message={
                "Subject": {
                    "Data": f"⚠️ Databook: {len(new_entities)} new unmapped "
                            f"entities in {table_name}",
                    "Charset": "UTF-8",
                },
                "Body": {
                    "Text": {"Data": body, "Charset": "UTF-8"},
                },
            },
        )
        print(f"[alert] Unmapped entity alert sent for {table_name}")
    except Exception as e:
        # SES is not reachable from prod: the AWS credentials were removed when
        # the data lake moved off S3 (2026-07-11), so boto3 finds none and every
        # send fails here. Printing alone meant the signal died in a container
        # log. Fall back to Sentry, which IS wired, so the finding still lands
        # somewhere a human looks. The rows are in unmapped_entities regardless,
        # and /pipeline/unmapped + the admin Data Health page read them.
        print(f"[alert] Failed to send alert email: {exc_str(e)}")
        try:
            import sentry_sdk
            sentry_sdk.capture_message(
                f"{len(new_entities)} new unmapped {entity_col} value(s) in "
                f"{table_name} (email alert unavailable: {e}). "
                f"Sample: {', '.join(new_entities[:10])}",
                level="warning",
            )
        except Exception as se:
            print(f"[alert] Sentry fallback also failed: {se}")


async def send_staleness_alert(stale_datasets: list[dict]):
    """Send an alert when datasets haven't been updated within expected window."""
    if not stale_datasets:
        return

    try:
        import boto3
        ses = boto3.client('ses', region_name='us-east-1')

        items = '\n'.join([
            f"  • {ds['table_name']} — last ingested: "
            f"{ds['last_ingested_at'] or 'never'}"
            for ds in stale_datasets
        ])

        ses.send_email(
            Source=f"Databook Pipeline <{ALERT_FROM}>",
            Destination={"ToAddresses": [ALERT_TO]},
            Message={
                "Subject": {
                    "Data": f"⚠️ Databook: {len(stale_datasets)} stale datasets",
                    "Charset": "UTF-8",
                },
                "Body": {
                    "Text": {
                        "Data": f"The following datasets haven't been updated "
                                f"recently:\n\n{items}\n\n"
                                f"Check the data health dashboard for details:\n"
                                f"https://databook.nyc/admin/data-health",
                        "Charset": "UTF-8",
                    },
                },
            },
        )
        print(f"[alert] Staleness alert sent for {len(stale_datasets)} datasets")
    except Exception as e:
        print(f"[alert] Failed to send staleness alert: {exc_str(e)}")


# =============================================================================
# Normalizer Integration
# =============================================================================

async def process_normalized_dataset(conn: asyncpg.Connection, ds: dict,
                                     session: aiohttp.ClientSession,
                                     force: bool = False):
    """Process a dataset through the normalizer API using async + polling.

    Why: The normalizer runs a single uvicorn worker. Synchronous HTTP calls
    block for the entire processing duration (up to 30min for large datasets),
    causing queue contention, nginx 502s, and scheduler timeouts. Async mode
    queues the work and returns immediately; we poll /logs for completion.

    Flow: Socrata change detection → async normalizer trigger → poll for
    completion → S3 import.
    """
    table_name = ds['table_name']
    socrata_id = ds.get('socrata_id')
    normalizer_id = ds['normalizer_dataset_id']
    now = datetime.now(timezone.utc)

    # 1. Change detection (if Socrata dataset)
    if socrata_id:
        source_updated = await check_socrata_metadata(socrata_id, session)
        await record_metadata_poll(conn, ds['id'], now, source_updated, socrata_id)

        if not source_updated:
            print(f"[scheduler] {table_name}: couldn't get source timestamp")
            return

        last_ingested = ds.get('last_ingested_at')
        if not force and last_ingested and source_updated <= last_ingested:
            print(f"[scheduler] {table_name}: up to date "
                  f"(source={source_updated}, ingested={last_ingested})")
            return

        print(f"[scheduler] {table_name}: source changed! "
              f"Triggering normalizer (ID {normalizer_id})...")
    else:
        print(f"[scheduler] {table_name}: triggering normalizer "
              f"(ID {normalizer_id}, no Socrata change detection)...")

    # 2. Trigger normalizer via async HTTP API
    async_url = f"{NORMALIZER_BASE_URL}/process/{normalizer_id}/async"
    sync_url = f"{NORMALIZER_BASE_URL}/process/{normalizer_id}"
    logs_url = f"{NORMALIZER_BASE_URL}/logs"

    try:
        # Try async endpoint first (returns immediately)
        timeout = aiohttp.ClientTimeout(total=30)
        try:
            async with session.post(async_url, timeout=timeout) as resp:
                body = await resp.text()
                if resp.status == 200:
                    print(f"[scheduler] {table_name}: normalizer accepted "
                          f"(async mode)")
                    use_polling = True
                elif resp.status == 404:
                    # Async endpoint not available, fall back to sync
                    use_polling = False
                else:
                    error_msg = (f"Normalizer async HTTP {resp.status}: "
                                 f"{body[:100]}")
                    print(f"[scheduler] {table_name}: {error_msg}")
                    await update_registry(conn, ds['id'],
                                          last_error=error_msg)
                    return
        except Exception:
            # Connection error — fall back to sync
            use_polling = False

        result = None

        if use_polling:
            # 2a. Poll for completion via /logs endpoint
            poll_interval = 15  # seconds
            max_polls = NORMALIZER_TIMEOUT_SECONDS // poll_interval
            print(f"[scheduler] {table_name}: polling for completion "
                  f"(max {max_polls * poll_interval}s)...")

            for i in range(max_polls):
                await asyncio.sleep(poll_interval)

                try:
                    async with session.get(
                        logs_url,
                        params={"dataset_id": normalizer_id, "limit": 1},
                        timeout=aiohttp.ClientTimeout(total=15)
                    ) as resp:
                        if resp.status != 200:
                            continue
                        log_data = await resp.json()
                        logs = log_data.get("logs", [])
                        if not logs:
                            continue

                        latest = logs[0]
                        started = latest.get("started_at", "")
                        status = latest.get("status", "")

                        # Check if this log entry is recent (started after
                        # our trigger)
                        if status in ("success", "error"):
                            result = latest
                            break

                        if (i + 1) % 4 == 0:
                            elapsed = (i + 1) * poll_interval
                            print(f"[scheduler] {table_name}: still "
                                  f"processing ({elapsed}s)...")
                except Exception:
                    continue

            if result is None:
                error_msg = (f"Normalizer timed out after "
                             f"{NORMALIZER_TIMEOUT_SECONDS}s (polling)")
                print(f"[scheduler] {table_name}: {error_msg}")
                await log_ingestion(conn, table_name, async_url, 'fail',
                                    error_message=error_msg)
                await update_registry(conn, ds['id'], last_error=error_msg)
                return

            status = result.get("status", "")
            if status == "error":
                error_msg = result.get("error", "Unknown normalizer error")
                print(f"[scheduler] {table_name}: normalizer failed — "
                      f"{error_msg}")
                await log_ingestion(conn, table_name, async_url, 'fail',
                                    error_message=error_msg)
                await update_registry(conn, ds['id'], last_error=error_msg)
                return

            s3_url = result.get("s3_url", "")
            unmatched = result.get("unmatched_count", 0)
            suffix = ''
            if unmatched:
                suffix = f' ({unmatched} unmatched)'
            print(f"[scheduler] {table_name}: normalizer {status} → "
                  f"{s3_url}{suffix}")

        else:
            # 2b. Fallback: synchronous call (original behaviour)
            print(f"[scheduler] {table_name}: using synchronous mode "
                  f"(async endpoint unavailable)")
            timeout = aiohttp.ClientTimeout(
                total=NORMALIZER_TIMEOUT_SECONDS)
            async with session.post(sync_url, timeout=timeout) as resp:
                body = await resp.text()

                if not body or not body.strip():
                    error_msg = (
                        f"Normalizer returned empty body "
                        f"(HTTP {resp.status})."
                    )
                    print(f"[scheduler] {table_name}: {error_msg}")
                    await log_ingestion(conn, table_name,
                                        sync_url, 'fail',
                                        error_message=error_msg)
                    await update_registry(conn, ds['id'],
                                          last_error=error_msg)
                    return

                try:
                    result = json.loads(body)
                except json.JSONDecodeError as je:
                    error_msg = (
                        f"Normalizer returned invalid JSON "
                        f"(HTTP {resp.status}): "
                        f"{str(je)[:50]}. Body: {body[:100]}"
                    )
                    print(f"[scheduler] {table_name}: {error_msg}")
                    await log_ingestion(conn, table_name,
                                        sync_url, 'fail',
                                        error_message=error_msg)
                    await update_registry(conn, ds['id'],
                                          last_error=error_msg)
                    return

                status = result.get('status', '')
                if resp.status != 200 or status == 'error':
                    error_msg = result.get('error',
                                           f"HTTP {resp.status}")
                    print(f"[scheduler] {table_name}: normalizer "
                          f"failed — {error_msg}")
                    await log_ingestion(conn, table_name,
                                        sync_url, 'fail',
                                        error_message=error_msg)
                    await update_registry(conn, ds['id'],
                                          last_error=error_msg)
                    return

                s3_url = result.get('s3_url', '')
                unmatched = result.get('unmatched_count', 0)
                suffix = ''
                if unmatched:
                    suffix = f' ({unmatched} unmatched)'
                print(f"[scheduler] {table_name}: normalizer "
                      f"{status} → {s3_url}{suffix}")

    except asyncio.TimeoutError:
        error_msg = (f"Normalizer timed out after "
                     f"{NORMALIZER_TIMEOUT_SECONDS}s")
        print(f"[scheduler] {table_name}: {error_msg}")
        await log_ingestion(conn, table_name, sync_url, 'fail',
                            error_message=error_msg)
        await update_registry(conn, ds['id'], last_error=error_msg)
        return
    except Exception as e:
        error_msg = f"Normalizer request failed: {e}"
        print(f"[scheduler] {table_name}: {error_msg}")
        await log_ingestion(conn, table_name, sync_url, 'fail',
                            error_message=error_msg)
        await update_registry(conn, ds['id'], last_error=error_msg)
        return

    # 3. Import normalized data from S3 into PostgreSQL
    if s3_url:
        import_result = await _import_from_url(conn, table_name,
                                               s3_url, session)
        await log_ingestion(conn, table_name, s3_url,
                            import_result['status'],
                            row_count=import_result.get('rows'),
                            error_message=import_result.get('error'))

        if import_result['status'] == 'success':
            await update_registry(conn, ds['id'],
                                  last_ingested_at=now,
                                  estimated_rows=import_result.get('rows'),
                                  last_error=None)
            print(f"[scheduler] {table_name}: imported "
                  f"{import_result.get('rows'):,} rows")

            # Run post-ingest hooks (e.g. rebuild dashboard)
            await run_hooks_recorded(conn, table_name)

            # Post-ingestion: scan for unmapped entities
            new_unmapped = await scan_unmapped_entities(conn, ds)
            if new_unmapped:
                await send_unmapped_alert(
                    table_name, ds.get('entity_column', ''),
                    new_unmapped, normalizer_id
                )
        else:
            await update_registry(conn, ds['id'],
                                  last_error=import_result.get('error'))
            print(f"[scheduler] {table_name}: DB import failed — "
                  f"{import_result.get('error')}")


# =============================================================================
# Homepage Stats Cache
# =============================================================================

async def _safe_val(conn, query, default=0):
    """Run a single-value query, returning default on error."""
    try:
        val = await conn.fetchval(query)
        return val if val is not None else default
    except Exception as e:
        print(f"[stats] Query failed: {exc_str(e)}", flush=True)
        return default


def _nta_count() -> int:
    """How many neighbourhoods (2020 NTAs) the district pages list: the api's own
    seed, the same 262 that app/public/data/nta.geojson draws.

    It was `count(DISTINCT nta_name) FROM demographics`, but `demographics` is the
    SCHOOL demographics table, with no NTA column, so every run logged
    `[stats] Query failed` and the homepage showed the 2010 count, 195.
    """
    from modules import census
    return len(census.load_geo_seed()["nta_names"])


def _clean_stats(stats):
    """Convert Decimal/date types to JSON-safe Python types.

    Why: json.dumps(default=str) converts Decimals to strings like
    '396117566000.0'. The frontend JS (toFinShortK, commaThousands)
    expects numeric values, not strings. This converts Decimals to
    float/int before serialization.
    """
    from decimal import Decimal
    cleaned = {}
    for k, v in stats.items():
        if isinstance(v, Decimal):
            cleaned[k] = float(v)
        elif isinstance(v, list):
            cleaned[k] = [
                {kk: float(vv) if isinstance(vv, Decimal) else vv
                 for kk, vv in item.items()}
                if isinstance(item, dict) else item
                for item in v
            ]
        else:
            cleaned[k] = v
    return cleaned


async def _notice_count(conn, section, days):
    """Count CROL notices for a section in the last N days."""
    if section == 'all':
        return await _safe_val(conn, f"""
            SELECT COUNT(*) FROM crol
            WHERE "StartDate" != ''
              AND start_date_parsed::date >= current_date - INTERVAL '{days} days'
        """)
    elif section == 'changeofpersonnel':
        return await _safe_val(conn, f"""
            SELECT COUNT(*) FROM crol
            WHERE "StartDate" != ''
              AND "SectionName" = 'Changes in Personnel'
              AND "AdditionalDescription1" != ''
              AND start_date_parsed::date >= current_date - INTERVAL '{days} days'
        """)
    else:
        section_map = {
            'publichearings': 'Public Hearings and Meetings',
            'contractawards': 'Contract Award Hearings',
            'specialmaterials': 'Special Materials',
            'agencyrules': 'Agency Rules',
            'propertydisposition': 'Property Disposition',
            'courtnotices': 'Court Notices',
            'procurement': 'Procurement',
        }
        name = section_map.get(section, section)
        return await _safe_val(conn, f"""
            SELECT COUNT(*) FROM crol
            WHERE "StartDate" != ''
              AND "SectionName" = '{name}'
              AND start_date_parsed::date >= current_date - INTERVAL '{days} days'
        """)


async def rebuild_glob_stats(conn: asyncpg.Connection):
    """Recompute all homepage statistics and cache in DB.

    Called at the end of date_check cycle so stats reflect
    the latest ingested data. The result is a single JSON row
    in cached_stats, served by GET /pipeline/globstats.
    """
    print("[stats] Rebuilding homepage statistics...")
    stats = {}

    try:
        # Increase statement timeout for heavy aggregate queries
        await conn.execute("SET statement_timeout = '300s'")

        # ── About the Data ─────────────────────────────────────
        stats['total_datasets_no'] = await _safe_val(
            conn, "SELECT count(*) FROM dataset_registry WHERE display_name IS NOT NULL")
        stats['total_records_no'] = await _safe_val(
            conn, "SELECT sum(n_live_tup)::bigint FROM pg_stat_user_tables")
        latest = await conn.fetchval(
            'SELECT max(last_ingested_at) FROM dataset_registry')
        stats['latest_update'] = (
            latest.isoformat() if hasattr(latest, 'isoformat')
            else latest)

        # ── Organizations ──────────────────────────────────────
        # ⚠ `type = 'City Agency'` alone is wrong since the OTI adoption: 240
        # orgs were retyped onto OTI's vocabulary, taking City Agency from 167
        # to 27, and this tile sits on the very page that broke. The vocabulary
        # lives in modules/orgfilter.py — nowhere else.
        stats['agencies_no'] = await _safe_val(
            conn, "SELECT count(*) FROM wegov_orgs WHERE type IN ("
                  + orgfilter.sql_type_list(orgfilter.CITY_AGENCY_TYPES)
                  + ") AND retired_at IS NULL")
        # Retired rows are merged-away duplicates; they are not organizations
        # the site serves, so they must not be counted as such.
        stats['orgs_no'] = await _safe_val(
            conn, "SELECT count(*) FROM wegov_orgs WHERE retired_at IS NULL")
        stats['orgs_datasets_no'] = await _safe_val(
            conn,
            "SELECT count(*) FROM dataset_registry WHERE is_active = true AND display_name IS NOT NULL")

        # ── People ─────────────────────────────────────────────
        # Filter by latest full year to avoid double-counting
        # employees across multiple years in the historical table
        latest_year = await conn.fetchval(
            'SELECT max("CALENDAR YEAR") FROM civillist')
        year_filter = f"""AND "CALENDAR YEAR" = '{latest_year}'""" if latest_year else ""
        stats['salary'] = float(await _safe_val(conn, f"""
            SELECT SUM(CAST(REGEXP_REPLACE("SALARY RATE", '[$,\\s]', '', 'g')
                   AS NUMERIC))
            FROM civillist
            WHERE "SALARY RATE" ~ '^[\\$0-9,.\\s]+'
              {year_filter}
        """, 0))
        stats['employees_no'] = await _safe_val(
            conn, f"""SELECT count(*) FROM civillist WHERE 1=1 {year_filter}""")
        stats['contacts_no'] = await _safe_val(
            conn, "SELECT count(*) FROM nycgreenbook")

        # ── Titles ─────────────────────────────────────────────
        stats['titles_no'] = await _safe_val(conn, """
            SELECT count(DISTINCT "Title Code")
            FROM nyccivilservicetitles""")
        stats['positions_no'] = await _safe_val(
            conn, "SELECT count(*) FROM positionschedule")
        stats['jobs_no'] = await _safe_val(
            conn, "SELECT count(*) FROM nycjobs")

        # ── Capital Projects ───────────────────────────────────
        # Exclude bogus future PUB_DATEs (e.g. 20260101 from Socrata)
        import datetime
        max_valid_date = datetime.date.today().strftime('%Y%m%d')
        pubdate = await conn.fetchval(
            f"""SELECT max("PUB_DATE") FROM capitalprojectsdollarscomp
                WHERE "PUB_DATE" <= '{max_valid_date}'""")
        if pubdate:
            stats['projects_no'] = await _safe_val(conn, f"""
                SELECT count(*) FROM capitalprojectsdollarscomp
                WHERE "PUB_DATE" = '{pubdate}'""")
            stats['orig_cost'] = float(await _safe_val(conn, f"""
                SELECT sum("BUDG_ORIG") FROM capitalprojectsdollarscomp
                WHERE "PUB_DATE" = '{pubdate}'""", 0))
            stats['curr_cost'] = float(await _safe_val(conn, f"""
                SELECT sum(cast(REPLACE("BUDG_CURR", ',', '.') as decimal))
                FROM capitalprojectsdollarscomp
                WHERE "PUB_DATE" = '{pubdate}'""", 0))
            stats['over_budg_am'] = float(await _safe_val(conn, f"""
                SELECT -sum(cast("BUDG_DIFF" as decimal))
                FROM capitalprojectsdollarscomp
                WHERE "PUB_DATE" = '{pubdate}'""", 0))

            # Top-10 lists
            for list_name, order_col, extra_where in [
                ('most_expensive_list', '"BUDG_CURR" DESC', ''),
                ('longest_running_list', '"DURATION_CURR" DESC',
                 'AND "DURATION_CURR" ~ \'^[0-9.]+$\''),
                ('most_over_budget_list', 'cast("BUDG_DIFF" as decimal) DESC',
                 'AND "BUDG_DIFF" ~ \'^-?[0-9.]+$\''),
                ('latest_list', '"DURATION_DIFF" DESC',
                 'AND "DURATION_DIFF" ~ \'^-?[0-9.]+$\''),
            ]:
                try:
                    rows = await conn.fetch(f"""
                        SELECT "PROJECT_DESCR", "PROJECT_ID",
                               "BUDG_CURR", "BUDG_ORIG", "BUDG_DIFF",
                               "DURATION_CURR", "DURATION_DIFF", "END_DIFF"
                        FROM capitalprojectsdollarscomp
                        WHERE "PUB_DATE" = '{pubdate}' {extra_where}
                        ORDER BY {order_col}
                        LIMIT 10
                    """)
                    stats[list_name] = [dict(r) for r in rows]
                except Exception:
                    stats[list_name] = []
        else:
            stats['projects_no'] = 0
            stats['orig_cost'] = 0
            stats['curr_cost'] = 0
            stats['over_budg_am'] = 0

        # ── Notices ────────────────────────────────────────────
        sections = [
            'all', 'publichearings', 'contractawards', 'specialmaterials',
            'agencyrules', 'propertydisposition', 'courtnotices',
            'procurement', 'changeofpersonnel'
        ]
        for sec in sections:
            for days in [1, 7, 30]:
                key = f"notices_{sec}_{days}"
                stats[key] = await _notice_count(conn, sec, days)

        # ── Schools ────────────────────────────────────────────
        # ⚠ This tile is CACHED, so a raw count here outlives a fixed endpoint
        # by a whole rebuild cycle.
        # ⚠ `modules/schoolfigures` owns the snapshot and the count (the school
        # register's: modules/schoolregister), so this tile and /schools cannot
        # disagree (a TEXT max on "Data As Of" served the December 2019 snapshot
        # as current until 2026-10).
        sch = schoolfigures.schools_sql()
        enr = schoolfigures.enrollment_sql('city')
        stats['schools_no'] = await _safe_val(
            conn, f"SELECT open_no FROM ({sch}) q")
        stats['schools_year'] = schoolfigures.school_year(await _safe_val(
            conn, f"SELECT report_year FROM ({sch}) q", None))
        stats['students_no'] = float(await _safe_val(
            conn, f"SELECT res FROM ({enr}) q", 0))
        stats['students_as_of'] = await _safe_val(
            conn, f"SELECT as_of FROM ({enr}) q", None)
        # ⚠ The project count and money are ONE set, the SCA schedules file, and
        # projects under construction are its stated subset (modules/schoolfigures):
        # this tile counted SCA's under-construction list beside the schedules' money.
        try:
            prj = dict(await conn.fetchrow(schoolfigures.projects_sql('city')) or {})
        except Exception as e:
            print(f"[stats] Query failed: {exc_str(e)}", flush=True)
            prj = {}
        prj_costs = float(prj.get('prj_costs') or 0)
        stats['prj_no'] = prj.get('prj_no') or 0
        stats['prj_active_no'] = prj.get('prj_active_no')
        stats['prj_budget'] = float(prj.get('prj_budget') or 0)
        stats['prj_costs'] = prj_costs
        s_no = stats['students_no']
        stats['pcosts_per_student'] = (prj_costs / s_no) if s_no else None

        # ── Districts ──────────────────────────────────────────
        stats['dist_cd'] = await _safe_val(conn, """
            SELECT count(*)
            FROM nyccommunityboards""")
        stats['dist_cc'] = 51  # Fixed — NYC Council districts
        stats['dist_nta'] = _nta_count()
        stats['dist_sd'] = 33  # Fixed — NYC School districts

        # ── Procurement ────────────────────────────────────────
        stats['procurement_contracts'] = await _safe_val(
            conn, "SELECT count(*) FROM contracts")
        stats['procurement_vendors'] = await _safe_val(
            conn, "SELECT count(*) FROM vendors")
        stats['procurement_solicitations'] = await _safe_val(
            conn, "SELECT count(*) FROM solicitations")

        # Clean Decimal/date types for JSON serialization
        stats = _clean_stats(stats)

        # ── Store in DB ────────────────────────────────────────
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS cached_stats (
                id INTEGER PRIMARY KEY DEFAULT 1,
                stats JSONB NOT NULL,
                computed_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        await conn.execute("""
            INSERT INTO cached_stats (id, stats, computed_at)
            VALUES (1, $1::jsonb, NOW())
            ON CONFLICT (id) DO UPDATE
            SET stats = $1::jsonb, computed_at = NOW()
        """, json.dumps(stats, default=str))

        print(f"[stats] Cached {len(stats)} stats successfully.")

        # Also update the static JSON fallback file
        static_path = os.path.join(
            os.path.dirname(__file__), '..', 'app', 'public', 'data', 'globStats.json')
        try:
            with open(static_path, 'w') as f:
                json.dump(stats, f, default=str)
            print(f"[stats] Updated static fallback: {static_path}")
        except Exception as ef:
            print(f"[stats] Could not update static file: {ef}")


    except Exception as e:
        print(f"[stats] Failed to rebuild stats: {exc_str(e)}")
        import traceback
        traceback.print_exc()


# =============================================================================
# Main Scheduler Loop
# =============================================================================

# How many full check cycles are running right now (the daily loop or a manual
# trigger). ONE uvicorn worker runs both, so a module counter is the whole truth.
# ⚠ Read by the manual triggers (routers/pipeline_admin.py) to refuse a second
# cycle: two cycles DROP+RENAME the same tables at once. A counter, not a flag,
# so the first cycle to finish cannot clear the mark of one still running.
_FULL_CHECKS_RUNNING = 0


def full_check_running() -> bool:
    return _FULL_CHECKS_RUNNING > 0


def single_checks_running() -> set:
    """Tables a manual single-dataset check is processing right now
    (routers/data_pipeline._SINGLE_RUNNING). ⚠ The cycle must skip them: the manual
    route refuses while a cycle runs, but the cycle never looked back, and the daily
    check starts about a minute after every api start, so a check made right after a
    deploy ran twice at once (provisionals, 2026-10-19 20:43: one run failed on
    "_staging_provisionals already exists") — test_pipeline_single_check_race.py.
    An empty set where the router is not loaded (a batch container)."""
    try:
        from routers import data_pipeline
        return data_pipeline._SINGLE_RUNNING
    except Exception:  # noqa: BLE001
        return set()


async def run_data_check(conn: asyncpg.Connection = None):
    """
    Run a single data check cycle: poll all datasets, import changed ones.

    Can be called directly for manual triggers or by the background loop.
    """
    global _FULL_CHECKS_RUNNING
    _FULL_CHECKS_RUNNING += 1
    try:
        return await _run_data_check(conn)
    finally:
        _FULL_CHECKS_RUNNING -= 1


async def _run_data_check(conn: asyncpg.Connection = None):
    own_conn = conn is None
    if own_conn:
        conn = await get_db_connection()

    try:
        datasets = await get_active_datasets(conn)
        print(f"[scheduler] Checking {len(datasets)} active datasets...")

        # Retry previously failed datasets first
        failed = await conn.fetch("""
            SELECT DISTINCT ON (l.table_name) l.table_name, l.error_message
            FROM ingestion_log l
            JOIN dataset_registry r ON r.table_name = l.table_name
            WHERE r.is_active = TRUE
            ORDER BY l.table_name, l.ingested_at DESC
        """)
        retry_tables = {
            row['table_name'] for row in failed
            if row.get('error_message')
        }
        if retry_tables:
            print(f"[scheduler] Retrying {len(retry_tables)} previously failed: "
                  f"{', '.join(sorted(retry_tables))}")

        async with aiohttp.ClientSession() as session:
            # ─── Pass 1: Non-normalizer Socrata + extractor datasets ──────
            # These only need a metadata poll + optional CSV import.
            non_norm = [d for d in datasets
                        if not d.get('normalizer_dataset_id')]
            norm = [d for d in datasets
                    if d.get('normalizer_dataset_id')]

            for ds in non_norm:
                table_name = ds['table_name']
                source_type = ds['source_type']
                force = table_name in retry_tables
                if table_name in single_checks_running():
                    print(f"[scheduler] {table_name}: a manual check is running it; skipped this cycle")
                    continue

                try:
                    if source_type == 'socrata':
                        await process_socrata_dataset(
                            conn, ds, session, force=force)
                    elif source_type == 'extractor':
                        await process_extractor_dataset(
                            conn, ds, session, force=force)
                    else:
                        print(f"[scheduler] Skipping {table_name} "
                              f"(source_type={source_type})")
                except Exception as e:
                    print(f"[scheduler] Error processing {table_name}: {exc_str(e)}")
                    await update_registry(conn, ds['id'],
                                          last_error=str(e),
                                          last_checked_at=datetime.now(timezone.utc))

            print(f"[scheduler] Pass 1 complete: {len(non_norm)} "
                  f"non-normalizer datasets checked.")

            # ─── Pass 2: Normalizer datasets ───────────────────────────────
            # Step 2a: Quick metadata check for ALL normalizer datasets
            changed_incremental = []  # append-mode with natural key
            changed_full = []         # replace-mode or needs 30d refresh
            for ds in norm:
                table_name = ds['table_name']
                socrata_id = ds.get('socrata_id')
                now = datetime.now(timezone.utc)
                if table_name in single_checks_running():
                    print(f"[scheduler] {table_name}: a manual check is running it; skipped this cycle")
                    continue
                try:
                    if socrata_id:
                        source_updated = await check_socrata_metadata(
                            socrata_id, session)
                        await record_metadata_poll(
                            conn, ds['id'], now, source_updated, socrata_id)

                        last_ingested = ds.get('last_ingested_at')
                        force = table_name in retry_tables
                        if force or not last_ingested or (
                                source_updated and source_updated > last_ingested):
                            # Route: incremental vs full
                            if (ds.get('ingestion_mode') == 'append'
                                    and ds.get('natural_key')
                                    and socrata_id):
                                # Check if 30-day full refresh needed
                                if await needs_full_refresh(conn, ds):
                                    print(f"[scheduler] {table_name}: "
                                          f"30-day full refresh needed")
                                    changed_full.append(ds)
                                else:
                                    changed_incremental.append(ds)
                            else:
                                changed_full.append(ds)
                    else:
                        await update_registry(
                            conn, ds['id'], last_checked_at=now)
                except Exception as e:
                    print(f"[scheduler] Error checking {table_name}: {exc_str(e)}")
                    await update_registry(conn, ds['id'],
                                          last_error=str(e),
                                          last_checked_at=now)

            print(f"[scheduler] Pass 2a complete: {len(norm)} normalizer "
                  f"datasets checked. {len(changed_incremental)} incremental, "
                  f"{len(changed_full)} full replace.")

            # Step 2b: Process incremental datasets via Socrata-direct
            for ds in changed_incremental:
                table_name = ds['table_name']
                now = datetime.now(timezone.utc)
                try:
                    print(f"[scheduler] {table_name}: incremental "
                          f"Socrata-direct update")
                    result = await incremental_append(conn, ds, session)
                    await log_ingestion(
                        conn, table_name,
                        f"socrata-direct:{ds.get('socrata_id', '')}",
                        result['status'],
                        row_count=result.get('rows'),
                        error_message=result.get('error'))
                    await provenance.record(conn, table_name, result)

                    if result['status'] == 'success':
                        # estimated_rows is the TABLE's size, not the delta's (M7)
                        await update_registry(
                            conn, ds['id'],
                            last_ingested_at=now,
                            last_error=None,
                            **_rows_field(await table_row_count(conn, table_name)))
                        print(f"[scheduler] {table_name}: incremental "
                              f"done — {result.get('rows', 0)} rows")
                        await run_hooks_recorded(conn, table_name)
                        new_unmapped = await scan_unmapped_entities(conn, ds)
                        if new_unmapped:
                            await send_unmapped_alert(
                                table_name,
                                ds.get('entity_column', ''),
                                new_unmapped,
                                ds.get('normalizer_dataset_id'))
                    else:
                        await update_registry(
                            conn, ds['id'],
                            last_error=result.get('error'))
                        print(f"[scheduler] {table_name}: incremental "
                              f"failed — {result.get('error')}")
                except Exception as e:
                    print(f"[scheduler] Error incremental "
                          f"{table_name}: {e}")
                    await update_registry(
                        conn, ds['id'], last_error=str(e))

            # Step 2c: Fire-and-forget to normalizer queue
            # The normalizer manages its own sequential queue —
            # we just POST /process/{id}/async for each changed dataset.
            if changed_full:
                normalizer_ok = False
                try:
                    async with session.get(
                        f"{NORMALIZER_BASE_URL}/health",
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as resp:
                        normalizer_ok = resp.status == 200
                except Exception:
                    pass

                if normalizer_ok:
                    print(f"[scheduler] Normalizer reachable — queuing "
                          f"{len(changed_full)} datasets.")
                    queued = 0
                    for ds in changed_full:
                        table_name = ds['table_name']
                        nid = ds.get('normalizer_dataset_id')
                        if not nid:
                            print(f"[scheduler] {table_name}: no "
                                  f"normalizer_dataset_id, skipping")
                            continue
                        try:
                            async with session.post(
                                f"{NORMALIZER_BASE_URL}/process"
                                f"/{nid}/async",
                                timeout=aiohttp.ClientTimeout(total=30)
                            ) as resp:
                                body = await resp.json()
                                status = body.get("status", "?")
                                print(f"[scheduler] {table_name}: "
                                      f"queued → {status}")
                                queued += 1
                        except Exception as e:
                            print(f"[scheduler] {table_name}: "
                                  f"queue error — {e}")
                            await update_registry(
                                conn, ds['id'], last_error=str(e))
                    print(f"[scheduler] Queued {queued}/"
                          f"{len(changed_full)} datasets to normalizer.")
                else:
                    print(f"[scheduler] Normalizer unreachable — skipping "
                          f"normalization for {len(changed_full)} datasets.")

        print("[scheduler] Data check cycle complete.")

        # Post-ingest hooks owed from an earlier run (failed, or the api stopped
        # mid-hooks): re-run them now, after this cycle's own loads (M6).
        await rerun_pending_hooks(conn)

        # End-to-end health check: compare Socrata counts vs Postgres. It opens its OWN
        # session: handed the cycle's, it ran after that `async with` had closed it, so every
        # count raised, was skipped, and the check logged "all datasets OK" for its whole life
        # (Alix's review 2026-11-10, H3; test_completeness_check.py).
        await _run_completeness_check(conn)

        # Unmapped-entity sweep, independent of what was ingested this cycle
        await _run_unmapped_scan(conn)

        # Rebuild cached homepage stats
        await rebuild_glob_stats(conn)

        # Pre-compute procurement dashboard stats so users never hit cold query
        from routers.oce import refresh_dashboard_cache, refresh_digital_reform_cache
        await refresh_dashboard_cache()
        await refresh_digital_reform_cache()

        # Pre-compute spending charts (DuckDB/S3 → JSON file)
        from generate_spending_charts import generate_spending_charts
        await generate_spending_charts()

    finally:
        if own_conn:
            await conn.close()


async def _run_unmapped_scan(conn):
    """Scan every scannable dataset for entity values with no canonical id.

    Why this is its own end-of-cycle pass, like _run_completeness_check:

    scan_unmapped_entities() was only ever called as a post-step inside the
    ingest functions, and in production it therefore never ran at all:

      * Normalizer-driven datasets — most of them, and precisely the ones with
        entity columns — are ingested by the NORMALIZER's own daily sweep, which
        pushes to this api's /import-csv. That endpoint does not scan.
      * The api scheduler then reaches the same dataset, sees
        `source_updated <= last_ingested` (already stamped by /import-csv),
        prints "up to date" and returns — before its scan call.

    So the scan was starved by the success of the other path. Measured on prod
    2026-07-29: 18 unmapped values existed across 9 scannable datasets while
    unmapped_entities held 0 rows, and /pipeline/health reported
    "total_alerts: 0" — a clean bill of health from a check that had never run.

    Running it as a sweep decouples it from ingest outcomes entirely: it does not
    matter which scheduler moved the data, or whether anything moved at all.
    Idempotent — scan_unmapped_entities only records values it has not seen.
    """
    datasets = await get_active_datasets(conn)
    scanned = 0
    total_new = 0

    for ds in datasets:
        if not ds.get('needs_normalization') or not ds.get('entity_column'):
            continue
        table_name = ds['table_name']
        try:
            new_unmapped = await scan_unmapped_entities(conn, ds)
            scanned += 1
            if new_unmapped:
                total_new += len(new_unmapped)
                await send_unmapped_alert(
                    table_name,
                    ds.get('entity_column', ''),
                    new_unmapped,
                    ds.get('normalizer_dataset_id'),
                )
        except Exception as e:
            # One bad table must not abort the sweep.
            print(f"[unmapped-scan] {table_name}: failed — {exc_str(e)}")

    print(f"[unmapped-scan] Scanned {scanned} datasets, "
          f"{total_new} new unmapped entities")


# The completeness check (review 2026-11-14 L34): a table up to this size on disk is counted
# for real (count(*) of ~1 GB is seconds); a bigger one uses pg_class.reltuples, the planner's
# estimate, which is unknown (-1) until the table is first analysed. And the check FAILS when
# it compared fewer than this share of the candidate datasets.
COMPLETENESS_EXACT_BYTES = 1024 ** 3
COMPLETENESS_MIN_MEASURED = 0.5


async def _completeness_row_count(conn, table_name: str) -> Optional[int]:
    """The table's row count for the completeness check: exact when cheap, else the
    estimate; None when unknown. 0 when the table does not exist."""
    row = await conn.fetchrow(
        "SELECT reltuples::bigint AS est, pg_relation_size(c.oid) AS bytes, c.relkind::text AS kind FROM pg_class c "
        "JOIN pg_namespace n ON c.relnamespace = n.oid "
        "WHERE c.relname = $1 AND n.nspname = 'public'",
        table_name)
    if row is None:
        return 0
    # Only a plain table's (or materialized view's) own size says what a count(*) costs.
    if row['kind'] in ('r', 'm') and row['bytes'] is not None and row['bytes'] <= COMPLETENESS_EXACT_BYTES:
        return int(await conn.fetchval(f"SELECT count(*) FROM public.{_qident(table_name)}"))
    est = row['est']
    return None if est is None or est < 0 else int(est)


async def _run_completeness_check(conn, session: Optional[aiohttp.ClientSession] = None):
    """Compare Socrata source row counts against our Postgres tables.

    Why: Detects silent data loss anywhere in the pipeline —
    normalizer failures, empty S3 uploads, import timeouts, etc.
    Runs at the end of each daily scheduler cycle.

    ⚠ A check that measured nothing must not report "OK": it counts the datasets it
    actually compared, and zero compared out of any candidates is an ERROR, never a pass.
    """
    if session is None:
        async with aiohttp.ClientSession() as own:
            return await _run_completeness_check(conn, own)
    datasets = await get_active_datasets(conn)
    issues = []
    candidates = measured = 0

    for ds in datasets:
        socrata_id = ds.get('socrata_id')
        table_name = ds['table_name']
        if not socrata_id:
            continue
        candidates += 1

        # Our row count: a REAL count(*) when the table is small enough for it to be cheap,
        # else the planner's estimate (review 2026-11-14 L34: it was always the estimate).
        try:
            our_count = await _completeness_row_count(conn, table_name)
        except Exception:
            continue
        if our_count is None:
            continue   # an unanalysed big table: unknown, not empty

        # Get Socrata source count
        try:
            count_url = (
                f"https://data.cityofnewyork.us/resource/{socrata_id}"
                f".json?$select=count(*)%20as%20cnt&$limit=1"
            )
            async with session.get(count_url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    source_count = int(data[0]['cnt']) if data else 0
                else:
                    continue
        except Exception:
            continue

        if source_count == 0:
            continue
        measured += 1

        ratio = our_count / source_count if source_count > 0 else 0

        if our_count == 0:
            issues.append({
                'table_name': table_name,
                'socrata_id': socrata_id,
                'our_count': our_count,
                'source_count': source_count,
                'issue': 'empty_table',
                'pct': 0,
            })
        elif ratio < 0.95:
            issues.append({
                'table_name': table_name,
                'socrata_id': socrata_id,
                'our_count': our_count,
                'source_count': source_count,
                'issue': 'incomplete',
                'pct': round(ratio * 100, 1),
            })

    if candidates and not measured:
        logger.error("[scheduler] Completeness check measured 0 of %d datasets: "
                     "it could not reach Socrata or read a count, so it checked nothing", candidates)
        return {"candidates": candidates, "measured": 0, "issues": issues, "ok": False}
    if issues:
        print(f"[scheduler] Completeness check: {len(issues)} issues found "
              f"({measured}/{candidates} datasets measured)")
        await _send_completeness_alert(issues)
    if measured < candidates * COMPLETENESS_MIN_MEASURED:
        # Too few compared to call the rest OK (review 2026-11-14 L34: 1 of N printed "OK").
        logger.error("[scheduler] Completeness check measured only %d of %d datasets "
                     "(under %d%%): the rest were not checked", measured, candidates,
                     round(COMPLETENESS_MIN_MEASURED * 100))
        return {"candidates": candidates, "measured": measured, "issues": issues, "ok": False}
    if not issues:
        print(f"[scheduler] Completeness check: all {measured}/{candidates} "
              f"measured datasets OK")
    return {"candidates": candidates, "measured": measured, "issues": issues, "ok": not issues}


async def _send_completeness_alert(issues: list[dict]):
    """Send an email when datasets have significant row count deltas."""
    try:
        import boto3
        ses = boto3.client('ses', region_name='us-east-1')

        items = '\n'.join([
            f"  • {i['table_name']}: {i['our_count']:,} / "
            f"{i['source_count']:,} ({i['pct']}%) — {i['issue']}"
            for i in issues
        ])

        ses.send_email(
            Source=f"Databook Pipeline <{ALERT_FROM}>",
            Destination={"ToAddresses": [ALERT_TO]},
            Message={
                "Subject": {
                    "Data": f"⚠️ Databook: {len(issues)} datasets "
                            f"with incomplete data",
                    "Charset": "UTF-8",
                },
                "Body": {
                    "Text": {
                        "Data": f"The following datasets have fewer rows "
                                f"than their Socrata source:\n\n{items}"
                                f"\n\nCheck the data health dashboard:\n"
                                f"https://databook.nyc/admin/data-health",
                        "Charset": "UTF-8",
                    },
                },
            },
        )
        print(f"[alert] Completeness alert sent for {len(issues)} datasets")
    except Exception as e:
        # An alert that cannot be sent is the finding going nowhere: the api container
        # carries no SES credentials, so make it a Sentry event naming the tables.
        logger.error("[alert] Completeness alert not sent (%s); %d datasets short of source: %s",
                     exc_str(e), len(issues), ", ".join(i['table_name'] for i in issues))


async def process_socrata_dataset(conn: asyncpg.Connection, ds: dict,
                                  session: aiohttp.ClientSession,
                                  force: bool = False):
    """Check a Socrata dataset for updates and ingest if changed."""
    table_name = ds['table_name']
    socrata_id = ds['socrata_id']

    if not socrata_id:
        print(f"[scheduler] {table_name}: no Socrata ID, skipping")
        return

    # Poll metadata
    source_updated = await check_socrata_metadata(socrata_id, session)
    now = datetime.now(timezone.utc)

    await record_metadata_poll(conn, ds['id'], now, source_updated, socrata_id)

    if not source_updated:
        print(f"[scheduler] {table_name}: couldn't get source timestamp")
        return

    # Compare with last ingestion
    last_ingested = ds.get('last_ingested_at')
    if not force and last_ingested and source_updated <= last_ingested:
        print(f"[scheduler] {table_name}: up to date "
              f"(source={source_updated}, ingested={last_ingested})")
        return

    print(f"[scheduler] {table_name}: source changed! "
          f"(source={source_updated}, ingested={last_ingested})")

    # Ingest
    if ds.get('ingestion_mode') == 'append':
        result = await incremental_append(conn, ds, session)
    else:
        result = await full_replace_import(conn, ds, session)

    # Log and update registry
    await log_ingestion(conn, table_name, ds.get('source_url', ''),
                        result['status'],
                        row_count=result.get('rows'),
                        error_message=result.get('error'))
    await provenance.record(conn, table_name, result)

    if result['status'] == 'success':
        # An append's result counts the DELTA; estimated_rows is the table's size (M7)
        rows = ({"estimated_rows": result.get('rows')}
                if ds.get('ingestion_mode') != 'append'
                else _rows_field(await table_row_count(conn, table_name)))
        await update_registry(conn, ds['id'],
                              last_ingested_at=now,
                              last_error=None,
                              **rows)

        # Run post-ingest hooks (e.g. rebuild dashboard)
        await run_hooks_recorded(conn, table_name)

        # Post-ingestion: scan for unmapped entities
        new_unmapped = await scan_unmapped_entities(conn, ds)
        if new_unmapped:
            await send_unmapped_alert(
                table_name, ds.get('entity_column', ''),
                new_unmapped, ds.get('normalizer_dataset_id')
            )
    else:
        await update_registry(conn, ds['id'],
                              last_error=result.get('error'))
        print(f"[scheduler] {table_name}: ingestion failed — "
              f"{result.get('error')}")


def already_ingested_today(last_ingested, now):
    """Has this dataset been ingested on the CURRENT UTC calendar day?

    ⚠⚠ THIS WAS `(now - last_ingested).days < 1`, A 24-HOUR DELTA, and the
    difference cost real ingests. Measured over 21 days: contracts ran on 16,
    solicitations 16, vendors 15, crol 14 — the extractor datasets advertised
    as daily were ingesting on about three days in four.

    The mechanism, proven live on 2026-08-29 to the second. The cycle is
    anchored to process start (60s after boot, then 86400s) and the api is
    restarted daily at 04:00, so it lands at ~04:01 — but any OTHER restart
    that triggers an ingest re-stamps `last_ingested_at` at that time of day,
    and the next 04:01 cycle is then less than 24h later and skips a whole day:

        [scheduler] Starting daily data check at 2026-08-29T04:01:10.468579+00:00
        [scheduler] contracts: already ingested today
        last_ingested_at = 2026-08-28 04:01:24.742212+00
        04:01:10.468 - 04:01:24.742 = 23:59:45.726 -> .days == 0 -> SKIP

    Contracts, solicitations and vendors were all skipped **by 14 seconds**,
    while printing "already ingested today" on a day whose last ingest was
    YESTERDAY. That false message is much of why it went unnoticed, so the
    caller now prints the date it is actually talking about.

    ⚠ THE ACCEPTED PRICE, stated because it is a real behaviour change: a
    calendar-day test re-ingests if a cycle runs shortly after midnight on
    something ingested late the previous evening. That costs one extra ingest,
    occasionally. The alternative of loosening the delta to ~20h was measured
    against the same 21 days and does NOT fix the defect — a 19:00 ingest still
    leaves the next 04:01 cycle 9h later, so the day is still skipped. Only a
    calendar comparison removes the coupling to what time of day the last
    ingest happened to occur.

    ⚠ Not a bare `==`: `>=` also covers a stamp in the future, which a clock
    skew or a restored backup can produce, and which would otherwise re-ingest
    on every cycle forever.
    """
    if not last_ingested:
        return False
    if last_ingested.tzinfo is not None:
        last_ingested = last_ingested.astimezone(timezone.utc)
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc)
    return last_ingested.date() >= now.date()


async def process_extractor_dataset(conn: asyncpg.Connection, ds: dict,
                                    session: aiohttp.ClientSession,
                                    force: bool = False):
    """
    Process an extractor-based dataset (Checkbook, PASSPort).

    These run daily regardless of source change detection. Pass force=True
    (e.g. from a manual /pipeline/check trigger) to bypass the once-daily
    guard and re-ingest immediately.
    """
    table_name = ds['table_name']
    now = datetime.now(timezone.utc)

    # Check if already ingested today
    last_ingested = ds.get('last_ingested_at')
    if not force and already_ingested_today(last_ingested, now):
        # ⚠ "Today" is not the whole test for a spooled table (2026-10-07): a manual
        # reload at 00:45 UTC re-loaded YESTERDAY's spool, stamped today, and the
        # 04:00 cycle then skipped the fresh 03:30 spool, leaving contracts a day
        # stale. A spool fetched after the file last loaded is new data: load it.
        if await _fresher_spool_waiting(conn, table_name):
            print(f"[scheduler] {table_name}: ingested today, but a newer PASSPort spool "
                  f"is waiting: loading it")
        else:
            print(f"[scheduler] {table_name}: already ingested today "
                  f"({last_ingested:%Y-%m-%d %H:%M:%SZ})")
            await update_registry(conn, ds['id'], last_checked_at=now)
            return

    print(f"[scheduler] {table_name}: daily extractor run")

    if table_name in PASSPORT_DIRECT:
        result = await _passport_import(conn, table_name)
        await log_ingestion(conn, table_name, (result.get('source') or {}).get('url') or 'passport',
                            result['status'], row_count=result.get('rows'),
                            error_message=result.get('error'))
        await provenance.record(conn, table_name, result)
        await _after_extractor_load(conn, ds, table_name, result, now)
        return

    # For extractor datasets, download from their S3 location
    source_url = ds.get('source_url')
    if not source_url:
        print(f"[scheduler] {table_name}: no source_url configured")
        return

    # Use full replace import from S3.
    # `contracts` needs a column transform (raw PASSPort CSV → snake_case schema
    # that oce.py queries); the generic raw loader would clobber it with raw
    # column names and break every /oce/contracts query. See
    # _import_contracts_transformed for details.
    if table_name == 'contracts':
        result = await _import_contracts_transformed(
            conn, table_name, source_url, session)
    elif table_name == 'parkscapitaltracker':
        # ⚠ The Parks tracker is JSON, which the CSV loader cannot read, and the
        # extractor->S3->scheduler route is unavailable (no AWS credentials on
        # prod since the lake moved to local disk). Branching here follows the
        # precedent `contracts` set and puts the feed on the SAME daily extractor
        # schedule with no new mechanism.
        from extractors.parks_capital_tracker import import_parks_tracker
        result = await import_parks_tracker(conn, session)
    else:
        result = await _import_from_url(conn, table_name, source_url, session)

    await log_ingestion(conn, table_name, source_url, result['status'],
                        row_count=result.get('rows'),
                        error_message=result.get('error'))
    # The PASSPort branch above always recorded; this one never did, so the Parks
    # tracker loaded daily with no provenance (2026-10-05). A loader that hashes
    # its fetch puts it in result["source"]; one that does not records nothing.
    await provenance.record(conn, table_name, result)
    await _after_extractor_load(conn, ds, table_name, result, now)


async def _after_extractor_load(conn, ds, table_name, result, now):
    """Registry update, post-ingest hooks and the unmapped scan after an
    extractor load (shared by the S3 path and PASSPort-direct)."""
    if result['status'] == 'success':
        await update_registry(conn, ds['id'],
                              last_ingested_at=now,
                              last_checked_at=now,
                              estimated_rows=result.get('rows'),
                              last_error=None)

        # The Socrata and normalizer paths both do this; the extractor path
        # never did, so a hook registered on `vendors`/`contracts` would have
        # been silently dead. Registering a hook that never fires is worse
        # than having no hook, because the data looks maintained.
        await run_hooks_recorded(conn, table_name)

        new_unmapped = await scan_unmapped_entities(conn, ds)
        if new_unmapped:
            await send_unmapped_alert(
                table_name, ds.get('entity_column', ''),
                new_unmapped, ds.get('normalizer_dataset_id')
            )
    else:
        await update_registry(conn, ds['id'],
                              last_checked_at=now,
                              last_error=result.get('error'))


class _CsvTextStream:
    """Decoded text in arbitrary pieces in, rows of ONE continuous csv.reader out.

    ⚠ Before 2026-11-10 `_import_from_url` decoded each 64 KB chunk on its own
    (errors="replace": a multibyte character cut by the boundary became U+FFFD) and
    split rows at the chunk's last newline (a newline inside a quoted cell made two
    rows, which conform_row padded and truncated silently). Alix's review, M5.

    csv.reader resets its state on every row it returns, so it can only be handed
    COMPLETE records: a line is released to it once the quotes since the record
    began balance (RFC 4180 escapes a quote by doubling it, so parity is exact).
    Memory stays one chunk plus the record in progress; a record that never closes
    is refused (csv.Error, naming the line it began on) once it passes MAX_OPEN_RECORD
    characters or csv's own field limit, whichever is smaller.

    ⚠ MAX_OPEN_RECORD is this class's own bound, not only csv's (review 2026-11-14 L32):
    csv.field_size_limit() is process-wide and /import-csv raises it to sys.maxsize in this
    process, after which one stray quote buffered the rest of the file in memory."""

    MAX_OPEN_RECORD = 8 * 1024 * 1024

    def __init__(self):
        self._ready = collections.deque()  # complete records' lines, for the reader
        self._record = []                  # lines of a record with an open quote
        self._record_len = 0
        self._partial = []                 # text after the last newline
        self._quoted = False
        self._lines = 0                    # lines seen, for the error's line number
        self._record_start = 0
        self._reader = csv.reader(self)

    def __iter__(self):
        return self

    def __next__(self):
        if self._ready:
            return self._ready.popleft()
        raise StopIteration                # only ever between records

    def _line(self, line: str):
        self._lines += 1
        if not self._record:
            self._record_start = self._lines
        if line.count('"') % 2:
            self._quoted = not self._quoted
        self._record.append(line)
        self._record_len += len(line)
        if not self._quoted:
            self._ready.extend(self._record)
            self._record, self._record_len = [], 0
            return
        limit = min(csv.field_size_limit(), self.MAX_OPEN_RECORD)
        if self._record_len > limit:
            raise csv.Error(f"unbalanced quote: the record starting on line {self._record_start:,} "
                            f"ran past {limit:,} characters without closing its quote")

    def _rows(self) -> list:
        return list(self._reader) if self._ready else []

    def feed(self, text: str) -> list:
        """Take the next piece of text; return the rows it completed."""
        if "\n" not in text:
            if text:
                self._partial.append(text)
            return []
        parts = text.split("\n")
        parts[0] = "".join(self._partial) + parts[0]
        last = parts.pop()
        self._partial = [last] if last else []
        for part in parts:
            self._line(part + "\n")
        return self._rows()

    def close(self) -> list:
        """End of input: the last line (no trailing newline) and any open record."""
        tail = "".join(self._partial)
        self._partial = []
        if tail:
            self._line(tail)
        self._ready.extend(self._record)
        self._record, self._record_len = [], 0
        return self._rows()


async def _import_from_url(conn: asyncpg.Connection, table_name: str,
                           url: str, session: aiohttp.ClientSession) -> dict:
    """Stream-download CSV from URL and replace table contents.

    Why: The previous implementation loaded the entire CSV into memory twice
    (once as raw text, once as list[dict]), causing OOM for datasets >500K
    rows on a 512MB container. This version streams in 64KB chunks and
    batch-inserts 2000 rows at a time, keeping memory at ~20MB.
    """
    batch_size = 2000

    try:
        timeout = aiohttp.ClientTimeout(total=1200, sock_read=300)
        async with session.get(url, timeout=timeout) as resp:
            if resp.status != 200:
                return {"status": "fail", "error": f"HTTP {resp.status}"}

            columns = None
            staging = f"_staging_{table_name}"
            batch = []
            total = 0
            adjusted = 0  # rows padded/truncated to the column count
            # ONE incremental decoder and ONE csv.reader for the whole file: a
            # multibyte character or a quoted newline cut by a chunk boundary is
            # carried over, never split (see _CsvTextStream).
            decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            stream = _CsvTextStream()

            async def take(rows):
                nonlocal columns, batch, total, adjusted
                for row in rows:
                    if columns is None:
                        # Dedupe before building the schema so a source with
                        # repeated headers (e.g. mocs-contracts.csv duplicates
                        # wegov-org-name/-id) doesn't raise Postgres
                        # `column "..." specified more than once`. Length is
                        # preserved, so the per-row `len(row) != len(columns)`
                        # guard below still aligns.
                        columns = dedupe_columns(row)
                        col_defs = ', '.join(
                            [f'"{c}" TEXT' for c in columns])
                        await conn.execute(
                            f'DROP TABLE IF EXISTS "{staging}"')
                        await conn.execute(
                            f'CREATE TABLE "{staging}" ({col_defs})')
                        continue
                    conformed = conform_row(row, len(columns))
                    if conformed is None:
                        continue
                    if len(row) != len(columns):
                        adjusted += 1
                    batch.append(conformed)
                    if len(batch) >= batch_size:
                        await conn.copy_records_to_table(
                            staging, records=batch,
                            columns=columns)
                        total += len(batch)
                        batch = []
                        if total % 50000 == 0:
                            print(f"[scheduler] {table_name}: "
                                  f"imported {total:,} rows...")

            async for chunk in resp.content.iter_chunked(64 * 1024):
                await take(stream.feed(decoder.decode(chunk)))

            # End of input: the decoder's held bytes and the last record
            await take(stream.feed(decoder.decode(b"", final=True)))
            await take(stream.close())

            # Flush last batch
            if batch and columns:
                await conn.copy_records_to_table(
                    staging, records=batch, columns=columns)
                total += len(batch)

        if total == 0:
            await conn.execute(f'DROP TABLE IF EXISTS "{staging}"')
            return {"status": "fail", "error": "Empty CSV"}

        if adjusted:
            print(f"[scheduler] {table_name}: conformed {adjusted:,} "
                  f"ragged rows to {len(columns)} columns", flush=True)

        # Safety check: compare staging row count against existing table
        # to prevent data loss from truncated imports
        try:
            existing = await conn.fetchval(
                f'SELECT count(*) FROM "{table_name}"')
            if existing and existing > 0 and total < existing * 0.5:
                msg = (f"Safety check: staging has {total:,} "
                       f"rows vs existing {existing:,} "
                       f"({total/existing:.0%}). Aborting swap.")
                print(f"[SAFETY] ⚠️  {table_name}: {msg}", flush=True)
                await conn.execute(
                    f'DROP TABLE IF EXISTS "{staging}"')
                return {"status": "fail", "error": msg}
        except Exception:
            pass  # Table may not exist yet (first import)

        refused = await _refuse_if_enrichment_lost(conn, table_name, staging)
        if refused:
            return refused

        # Atomic swap: DROP old + RENAME staging in ONE transaction. The DDL holds
        # an ACCESS EXCLUSIVE lock, so concurrent readers block until commit and
        # then see the new table — instead of hitting a window where the table is
        # briefly absent (the source of transient UndefinedTable/UndefinedColumn 500s).
        async with conn.transaction():
            await conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
            await conn.execute(
                f'ALTER TABLE "{staging}" RENAME TO "{table_name}"'
            )

        return {"status": "success", "rows": total}

    except Exception as e:
        # Clean up staging table on error
        try:
            await conn.execute(
                f'DROP TABLE IF EXISTS "_staging_{table_name}"')
        except Exception:
            pass
        return {"status": "fail", "error": str(e)}


# --- contracts: transformed import (raw PASSPort CSV → snake_case schema) -----

# Target schema for the `contracts` table. This MUST match the columns oce.py
# queries (ctr_id, contract_id, award_amount, agency, vendor_name, ...) and the
# bootstrap schema in setup_oce_postgres.py. The generic raw loader would import
# the PASSPort column names verbatim ("CTR-ID", "Award Amount", ...) and break
# every /oce/contracts query, so contracts is imported via the transform below.
_CONTRACTS_DDL = """
    ctr_id TEXT, epin TEXT, contract_id TEXT, contract_title TEXT,
    agency TEXT, agency_id TEXT, vendor_name TEXT, program TEXT,
    procurement_method TEXT, contract_type TEXT, status TEXT,
    award_amount REAL, current_amount REAL, start_date TEXT, end_date TEXT,
    industry TEXT, normalized_contract_id TEXT, normalized_epin TEXT,
    registration_date TEXT, row_end_date TEXT, pending_end_date TEXT,
    pending_amount REAL, value_source TEXT
"""
_CONTRACTS_COLS = [
    'ctr_id', 'epin', 'contract_id', 'contract_title', 'agency', 'agency_id',
    'vendor_name', 'program', 'procurement_method', 'contract_type', 'status',
    'award_amount', 'current_amount', 'start_date', 'end_date', 'industry',
    'normalized_contract_id', 'normalized_epin',
    # MM/DD/YYYY, when PASSPort registered THIS row (base or amendment). The latest
    # registered row states the contract's current term: an amendment can extend
    # it or cut it short (CT1-816-20238800291: 2025 -> 2031 -> back to 2025).
    'registration_date',
    # The end date THIS row states, as PASSPort published it. `end_date` is the
    # CONTRACT's current end on every row (_current_term), which is what every
    # list, total and the Renewal Review Queue read.
    'row_end_date',
    # A contract's newest amendment NOT YET REGISTERED: the end it would set (on
    # every row of the contract) and, on that unregistered row only, the amount it
    # carries. Money on unregistered rows is NULL in award/current: totals are the
    # REGISTERED number (owner, 2026-10-05); see _registered_only.
    'pending_end_date',
    'pending_amount',
    # Where a contract's figure came from when PASSPort's file has no base row:
    # 'checkbook' (Checkbook's registered current amount, on the contract's leading
    # row) or 'not_in_passport' (Checkbook has no record either; value NULL, pages
    # say "Not recorded in PASSPort"). NULL = PASSPort's own figure.
    # See _checkbook_value_without_base_row.
    'value_source',
]


def _clean_money(val):
    """Parse a money string like '$586,840,920.00' to a float; None if blank.

    ⚠ The SIGN is kept: PASSPort writes a reduction amendment in accounting style,
    `$(2,354,003.00)`, and stripping the brackets loaded it as +$2.35M (313
    current-amount rows, -$789.6M in all, 2026-10-04). The contract grain keeps
    each contract's LARGEST amendment, so a stripped reduction could win and
    overstate the contract.
    ⚠ Blank is None, not 0.0: `coalesce(current_amount, award_amount)` (the money
    rule) only falls back to the award on NULL; a 0.0 hid it (10 such rows).
    """
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    negative = (s.startswith('(') and s.endswith(')')) or s.startswith('$(') or s.startswith('-') \
        or s.startswith('$-')
    cleaned = re.sub(r'[^0-9.]', '', s)
    if not cleaned:
        return None
    try:
        n = float(cleaned)
    except ValueError:
        return None
    return -n if negative else n


def _normalize_id(value):
    """Uppercase + strip non-alphanumerics, for cross-system id matching."""
    if not value:
        return None
    norm = re.sub(r'[^A-Z0-9]', '', str(value).upper())
    return norm or None


async def _swap_in(conn, table_name: str, ddl: str, cols: list, rows: list) -> dict:
    """Build `rows` into a staging table and swap it in: one owner for the steps
    every full-replace loader shares. Refuses a load that lost >50% of the rows."""
    total = len(rows)
    staging = f"_staging_{table_name}"
    await conn.execute(f'DROP TABLE IF EXISTS "{staging}"')
    await conn.execute(f'CREATE TABLE "{staging}" ({ddl})')
    await conn.copy_records_to_table(staging, records=rows, columns=cols)
    try:
        existing = await conn.fetchval(f'SELECT count(*) FROM "{table_name}"')
        if existing and existing > 0 and total < existing * 0.5:
            msg = (f"Safety check: staging has {total:,} rows vs existing "
                   f"{existing:,} ({total/existing:.0%}). Aborting swap.")
            print(f"[SAFETY] ⚠️  {table_name}: {msg}", flush=True)
            await conn.execute(f'DROP TABLE IF EXISTS "{staging}"')
            return {"status": "fail", "error": msg}
    except Exception:
        pass  # Table may not exist yet (first import)
    async with conn.transaction():
        await conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        await conn.execute(f'ALTER TABLE "{staging}" RENAME TO "{table_name}"')
    return {"status": "success", "rows": total}


# =============================================================================
# PASSPort, fetched on the box (contracts, solicitations, vendors)
# =============================================================================
# ⚠⚠ WHY (measured 2026-10-04). `contracts` and `solicitations` loaded S3 files
# (mocs-contracts.csv, MOCS_solicitations) that NOTHING had written since
# 2026-02-01: the same 55,806 contract rows were "ingested successfully" every
# day for eight months, while PASSPort itself served 62,776 (+4,908 contracts,
# 4,435 starting since February against 316). `vendors` came from a daily S3
# file written by the legacy Databook Pipeline on AWS. Fetching PASSPort here
# makes all three live, and puts the City's bytes through provenance and the raw
# archive like every other source. PASSPort refuses requests' default UA from
# the box (403); passport_mocs sends a named one.
async def _fresher_spool_waiting(conn, table_name: str) -> bool:
    """True when PASSPort's spool holds a fetch newer than the file this table last
    loaded (source_provenance's latest success). Only for the spooled PASSPort tables;
    False whenever it cannot tell, so the once-a-day guard holds as before."""
    spool = os.environ.get("PASSPORT_SPOOL", "").strip()
    if not spool or table_name not in PASSPORT_DIRECT:
        return False
    try:
        from extractors import passport_mocs
        ds = next(d for d in passport_mocs.DATASETS if d["name"] == PASSPORT_DIRECT[table_name])
        spooled = passport_mocs.spool_fetched_at(spool, ds)
        if spooled is None:
            return False
        loaded = await conn.fetchval(
            "SELECT max(fetched_at) FROM source_provenance WHERE lower(table_name) = $1 AND status = 'success'",
            table_name)
    except Exception as e:  # noqa: BLE001 - unknown means the guard holds, as before
        print(f"[scheduler] {table_name}: could not compare the spool with the last load: {exc_str(e)}")
        return False
    return loaded is None or spooled > loaded


PASSPORT_DIRECT = {
    "contracts": "PASSPort Contracts",
    "solicitations": "PASSPort Solicitations (RFx)",
    "vendors": "PASSPort Vendors",
}


def repair_split_titles(rows: list, width: int, title_idx: int = 3) -> tuple:
    """PASSPort's own data splits a title containing commas into several array
    elements ("FY25 Amendment ", " Term Reduction ", " Funding Reduction"), so
    every later column shifts right: Agency reads "Term Reduction" and the money
    lands in the date columns (26 contract rows, 2026-10-04). Re-join the extra
    elements into the title. Returns (rows, number repaired)."""
    out, fixed = [], 0
    for r in rows:
        extra = len(r) - width
        if extra > 0:
            r = (r[:title_idx] + [", ".join(str(x).strip() for x in r[title_idx:title_idx + extra + 1])]
                 + r[title_idx + extra + 1:])
            fixed += 1
        out.append(r)
    return out, fixed


class _ConnPG:
    """The `select_safe` shape modules/agencyalias expects, over an asyncpg conn."""
    def __init__(self, conn):
        self.conn = conn

    async def select_safe(self, sql, params=()):
        return [dict(r) for r in await self.conn.fetch(sql, *(params or []))]


async def _agency_orgs(conn, agencies) -> dict:
    """{agency string: (org id, org name)} through modules/agencyalias, the ONE owner
    of agency resolution (exact match on wegov_orgs, then the curated aliases).
    Replaces the normalizer's wegov-org-* columns the frozen S3 files carried."""
    from modules import agencyalias
    pg = _ConnPG(conn)
    ids = await agencyalias.resolve_many(pg, agencies)
    names = {r["id"]: r["name"] for r in await pg.select_safe(
        "SELECT id, name FROM wegov_orgs WHERE id = ANY($1::int[])", [sorted({int(i) for i in ids.values()})])} \
        if ids else {}
    return {a: (str(i), names.get(int(i), "")) for a, i in ids.items()}


async def _passport_import(conn, table_name: str) -> dict:
    """Load one PASSPort dataset, hash and archive the bytes PASSPort served, and
    replace the table. The result carries `source` (provenance).

    With PASSPORT_SPOOL set (prod) the bytes come from the spool the host-side
    fetch wrote (extractors/passport_mocs SPOOL: PASSPort refuses the box's IPv4,
    the only route this container has), stamped with the time THAT fetch ran.
    Unset (local, CI) it fetches directly."""
    from extractors import passport_mocs
    ds = next(d for d in passport_mocs.DATASETS if d["name"] == PASSPORT_DIRECT[table_name])
    spool = os.environ.get("PASSPORT_SPOOL", "").strip()
    fetched_at = None
    if spool:
        dl, fetched_at = await asyncio.to_thread(passport_mocs.spool_read, spool, ds)
        if dl is None:
            return {"status": "fail", "error": f"PASSPort {fetched_at}"}
        got = await asyncio.to_thread(passport_mocs.parse, ds, dl)   # 25 MB of JSON: off the loop
    else:
        got = await asyncio.to_thread(passport_mocs.fetch_records, ds)
    if not got:
        return {"status": "fail", "error": f"PASSPort returned no data ({ds['url']})"}
    source = provenance.digest(got["bytes"], got["url"])
    if fetched_at is not None:
        source["fetched_at"] = fetched_at
    await rawarchive.archive_async(got["bytes"], source["sha256"], table=table_name,
                                   source_url=got["url"], fetched_at=source["fetched_at"])
    header = [h.strip() for h in got["header"]]
    rows, fixed = repair_split_titles(got["rows"], len(header)) if table_name == "contracts" \
        else (got["rows"], 0)
    if fixed:
        print(f"[scheduler] {table_name}: re-joined {fixed} PASSPort rows whose title was split")
    ai = header.index("Agency") if "Agency" in header else None
    orgs = await _agency_orgs(conn, {str(r[ai]).strip() for r in rows if ai is not None and ai < len(r)}) \
        if ai is not None else {}
    if table_name == "contracts":
        cbv = await _checkbook_contract_values(conn)
        result = await _swap_in(conn, table_name, _CONTRACTS_DDL, _CONTRACTS_COLS,
                                contracts_records(header, rows, orgs, cbv))
    else:
        cols = dedupe_columns(header)
        recs = [conform_row([("" if v is None else str(v)) for v in r], len(cols)) for r in rows]
        recs = [r for r in recs if r is not None]
        if table_name == "solicitations":     # keep the columns org profiles key on
            cols = cols + ["wegov-org-name", "wegov-org-id"]
            recs = [tuple(r) + (orgs.get(str(r[ai]).strip(), ("", ""))[1], orgs.get(str(r[ai]).strip(), ("", ""))[0])
                    for r in recs]
        ddl = ", ".join('"{}" TEXT'.format(c.replace('"', '""')) for c in cols)
        result = await _swap_in(conn, table_name, ddl, cols, recs)
    result["source"] = source
    return result


def contracts_records(header: list, rows: list, orgs: dict,
                      checkbook_values: Optional[dict] = None) -> list:
    """PASSPort contract rows -> _CONTRACTS_COLS tuples (the snake_case schema
    oce.py queries), the same mapping _import_contracts_transformed applies.
    agency_id comes from `orgs` (modules/agencyalias), not a normalizer column."""
    idx = {}
    for i, name in enumerate(header):
        idx.setdefault(name.lstrip('\ufeff').strip(), i)

    def g(row, name):
        i = idx.get(name)
        if i is None or i >= len(row) or row[i] is None:
            return None
        v = str(row[i]).lstrip('\ufeff').strip()
        return v or None

    out = []
    for row in rows:
        if not row:
            continue
        cid, epin, agency = g(row, 'Contract ID'), g(row, 'EPIN'), g(row, 'Agency')
        out.append((
            g(row, 'CTR-ID'), epin, cid, g(row, 'Contract Title'), agency,
            (orgs.get(agency) or (g(row, 'wegov-org-id'),))[0],
            g(row, 'Vendor'), g(row, 'Program'), g(row, 'Procurement Method'),
            g(row, 'Contract Type'), g(row, 'Status'),
            _clean_money(g(row, 'Award Amount')), _clean_money(g(row, 'Current Contract Amount')),
            g(row, 'Contract Start Date'), g(row, 'Contract End Date'), g(row, 'Industry'),
            _normalize_id(cid), _normalize_id(epin),
            g(row, 'Contract Registration Date'),
            g(row, 'Contract End Date'),
            None, None, None,
        ))
    return _current_term(_checkbook_value_without_base_row(
        _unknown_when_only_reductions(_registered_only(out)), checkbook_values))


def _sort_date(v):
    """MM/DD/YYYY -> (YYYY, MM, DD), or None when unusable."""
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", str(v or "").strip())
    return (int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else None


def _is_registered(reg_date, status) -> bool:
    """A row PASSPort has registered: it carries a registration date, or (50 rows,
    2026-10-05) says "Registered" without one."""
    return _sort_date(reg_date) is not None or str(status or "").strip().lower() == "registered"


def _ctr_num(v) -> int:
    d = re.sub(r"[^0-9]", "", str(v or ""))
    return int(d) if d else 0


def _registered_only(recs: list) -> list:
    """Money on a row PASSPort has NOT registered is not committed: its award and
    current amounts move to `pending_amount` and read NULL (owner, 2026-10-05:
    "total should stay with registered number").

    ⚠ Measured 2026-10-05: 2,756 unregistered rows carry a Contract ID ("In
    Progress", "Pending Comptroller Approval", "Draft"...), 816 of them with an
    award. 851 contracts have NO registered row in the file (most are single-row
    pending amendments of contracts registered years ago, e.g.
    CT1-841-20201406714): $5,634.2M was counted as committed from them. Their
    registered value is not in the file, so it reads unknown. A row with no
    Contract ID is a vehicle in approval (modules/pipelinevehicles) and is left
    exactly as it was: that section reports its ceilings on purpose.
    """
    C = _CONTRACTS_COLS
    ci, aw, cur = C.index("contract_id"), C.index("award_amount"), C.index("current_amount")
    reg, st, pa = C.index("registration_date"), C.index("status"), C.index("pending_amount")
    out = []
    for r in recs:
        if r[ci] and not _is_registered(r[reg], r[st]):
            amt = r[cur] if r[cur] is not None else r[aw]
            r = list(r)
            r[aw], r[cur], r[pa] = None, None, amt
            r = tuple(r)
        out.append(r)
    return out


def _current_term(recs: list) -> list:
    """Every row of a contract gets the contract's CURRENT end date in `end_date`:
    the one on its most recently REGISTERED row (ties: the higher CTR-ID). The row's
    own date stays in `row_end_date`. And every row gets `pending_end_date`: the end
    its newest NOT-yet-registered amendment would set, when that amendment was
    created after the registration in effect (a higher CTR-ID).

    ⚠ An amendment can extend a term or cut it short, and PASSPort states the new
    end only on the amendment's row. Before #606 every list and the Renewal Review
    Queue read the end on the largest-amount row: on 2026-10-05, 177 contracts read
    as ended although their latest amendment runs past today, and 61 read as
    running although an amendment had ended them. Not the LATEST date stated:
    CT1-816-20238800291 was extended to 06/30/2031 in 2023 and cut back to
    06/30/2025 in 2026.
    ⚠ A contract with NO registered row has no registered term: `end_date` is NULL
    and only `pending_end_date` says anything. The queue keeps such a contract, and
    one whose registered term has ended, while an amendment is pending
    (modules/licensewindow, "Renewal pending", owner 2026-10-05).
    """
    C = _CONTRACTS_COLS
    ci, ct, end, reg, st = (C.index(c) for c in ("contract_id", "ctr_id", "end_date", "registration_date", "status"))
    pend = C.index("pending_end_date")
    latest, newest_reg, pending, has_id = {}, {}, {}, set()
    for r in recs:
        if not r[ci]:
            continue
        has_id.add(r[ci])
        if _is_registered(r[reg], r[st]):
            newest_reg[r[ci]] = max(newest_reg.get(r[ci], 0), _ctr_num(r[ct]))
            if _sort_date(r[end]) is not None:
                key = (_sort_date(r[reg]) or (0, 0, 0), len(str(r[ct] or "")), str(r[ct] or ""))
                if r[ci] not in latest or key > latest[r[ci]][0]:
                    latest[r[ci]] = (key, r[end])
    for r in recs:
        if r[ci] and not _is_registered(r[reg], r[st]) and _sort_date(r[end]) is not None \
                and _ctr_num(r[ct]) > newest_reg.get(r[ci], 0):
            if r[ci] not in pending or _ctr_num(r[ct]) > pending[r[ci]][0]:
                pending[r[ci]] = (_ctr_num(r[ct]), r[end])
    out = []
    for r in recs:
        if r[ci] in has_id:
            r = list(r)
            r[end] = latest[r[ci]][1] if r[ci] in latest else None
            r[pend] = pending[r[ci]][1] if r[ci] in pending else None
            r = tuple(r)
        out.append(r)
    return out


def _unknown_when_only_reductions(recs: list) -> list:
    """A contract whose EVERY current amount is negative gets NULL (value unknown).

    PASSPort's base row (the one with an Award Amount) carries the contract's
    running total in "Current Contract Amount"; an amendment row carries only its
    own change. When the file holds only a contract's reductions (57 contracts,
    2026-10-04; e.g. CT1-816-20201412092 "Termination #1", -$11.64M), no row states
    what it is worth, and a contract is never worth a negative. They read +$52.5M
    while the sign was stripped. NULL is the house rule for a figure we do not have.
    ⚠ Deliberately narrow. A contract with NO base row but some increases keeps the
    grain's largest-amendment value, like the other ~5,100 base-less contracts
    ($10.3B, 2026-10-04): whether that value is right is a separate question, and
    widening this rule to "any reduction, no base row" moved 70 contracts the sign
    bug never touched (measured: -$527M instead of -$113M).
    """
    ci, cur = _CONTRACTS_COLS.index("contract_id"), _CONTRACTS_COLS.index("current_amount")
    has_non_negative = {r[ci] for r in recs if r[cur] is not None and r[cur] >= 0}
    only_reductions = {r[ci] for r in recs if r[cur] is not None and r[cur] < 0} - has_non_negative
    if not only_reductions:
        return recs
    return [r[:cur] + (None,) + r[cur + 1:] if r[ci] in only_reductions else r for r in recs]


async def _checkbook_contract_values(conn) -> dict:
    """contract_id -> Checkbook's registered current amount (float), or None where
    Checkbook was asked and has no record. Contracts never asked are absent.
    Read from checkbook_contract_value (fetch_checkbook_contract_values.py); a
    database without the table loads exactly as before."""
    try:
        if not await conn.fetchval("SELECT to_regclass('public.checkbook_contract_value') IS NOT NULL"):
            return {}
        rows = await conn.fetch("SELECT contract_id, found, current_amount FROM checkbook_contract_value")
    except Exception as exc:  # noqa: BLE001 - the contracts load must not depend on it
        logger.warning(f"[scheduler] checkbook_contract_value unreadable, loading without it: {exc_str(exc)}")
        return {}
    return {r["contract_id"]: (float(r["current_amount"]) if r["found"] and r["current_amount"] is not None
                               else None)
            for r in rows}


def _checkbook_value_without_base_row(recs: list, checkbook_values: Optional[dict]) -> list:
    """A contract whose file holds no base row takes Checkbook's registered figure.

    PASSPort's base row (the one with an Award Amount) carries the running total;
    6,317 registered contracts (2026-10-05) have only their later changes, so the
    contract grain read their LARGEST CHANGE as their value (CT1-850-20141408086:
    $8,149, "CO#61"; Checkbook: $7,294,787). Checkbook's current amount matched
    PASSPort's own total on 99 of 99 contracts that DO have a base row, to 0.1%
    (docs/BASELESS-CONTRACTS.md). Owner decision 2026-10-05:
      - Checkbook has it: its figure goes on the contract's LEADING row (the one
        contractgrain keeps: largest current amount), value_source 'checkbook'.
      - Checkbook was asked and has no record: value NULL on every row,
        value_source 'not_in_passport' ("Not recorded in PASSPort", never $0).
      - Never asked (or the lookup failed): unchanged.
    ⚠ Skipped, and counted: a contract where a change OTHER than the leading row
    exceeds Checkbook's total. Lowering the leading row would hand the grain to that
    row, so the figure shown would be neither number. (Of 1,174 measured, 2 had any
    change above Checkbook's total; fewer have a second one.)
    """
    if not checkbook_values:
        return recs
    C = _CONTRACTS_COLS
    ci, aw, cur, src = C.index("contract_id"), C.index("award_amount"), C.index("current_amount"), \
        C.index("value_source")
    pm = C.index("procurement_method")
    has_base, by_contract = set(), {}
    for i, r in enumerate(recs):
        if r[ci]:
            by_contract.setdefault(r[ci], []).append(i)
            # ⚠ Not "has an award": a revision row can carry its own change as one.
            if contractgrain.is_base_row(r[aw], r[pm]):
                has_base.add(r[ci])
    out = list(recs)
    applied = missing = skipped = 0
    for cid, idxs in by_contract.items():
        if cid in has_base or cid not in checkbook_values:
            continue
        value = checkbook_values[cid]
        if value is None:
            # ⚠ The award too: no base row here, so any award is a revision's own change, and
            # contractgrain.VALUE (current, else award) would show that change as the value.
            for i in idxs:
                r = list(out[i])
                r[cur], r[aw], r[src] = None, None, "not_in_passport"
                out[i] = tuple(r)
            missing += 1
            continue
        # contractgrain's order: current_amount DESC NULLS LAST, then award DESC NULLS
        # LAST (a revision row may carry an award; no base row is here).
        lead = max(idxs, key=lambda i: (out[i][cur] is not None, out[i][cur] or 0,
                                        out[i][aw] is not None, out[i][aw] or 0))
        # ⚠ $1 of slack: PASSPort's amounts are float32 `real`, so a change EQUAL to
        # Checkbook's total reads a few cents above it (CT1-056-20201402255: $69.48M
        # all three, skipped by a bare `>` on 2026-10-06).
        if any(out[i][cur] is not None and out[i][cur] > value + 1.0 for i in idxs if i != lead):
            skipped += 1
            continue
        r = out[lead]
        out[lead] = r[:cur] + (value,) + r[cur + 1:src] + ("checkbook",) + r[src + 1:]
        applied += 1
    print(f"[scheduler] contracts without a base row: {applied} take Checkbook's figure, "
          f"{missing} not recorded in PASSPort or Checkbook, {skipped} skipped (a change exceeds Checkbook's total)")
    return out


async def _import_contracts_transformed(conn: asyncpg.Connection,
                                        table_name: str, url: str,
                                        session: aiohttp.ClientSession) -> dict:
    """Import mocs-contracts.csv into the snake_case schema oce.py expects.

    Why this exists instead of the generic _import_from_url:
      1. The raw CSV uses PASSPort headers ("CTR-ID", "Contract ID",
         "Award Amount", "wegov-org-id", ...). oce.py queries snake_case
         (ctr_id, contract_id, award_amount, agency_id, ...), so a raw dump
         breaks every contracts endpoint with UndefinedColumnError.
      2. The source header is currently malformed: wegov-org-name / wegov-org-id
         appear TWICE (26 header cols) while data rows have 24 cols. A raw
         CREATE TABLE fails with 'column "wegov-org-name" specified more than
         once'. We dedupe by keeping each column's FIRST occurrence, which is
         the one aligned with the data (the duplicate pair is appended at the
         end of the header only).

    Mirrors setup_oce_postgres.py's transform_contracts, using stdlib csv only
    (pandas is not installed in the API image).
    """
    try:
        timeout = aiohttp.ClientTimeout(total=1200, sock_read=300)
        async with session.get(url, timeout=timeout) as resp:
            if resp.status != 200:
                return {"status": "fail", "error": f"HTTP {resp.status}"}
            text = await resp.text()

        reader = csv.reader(io.StringIO(text))
        try:
            header = next(reader)
        except StopIteration:
            return {"status": "fail", "error": "Empty CSV"}

        # Map column name → first column index (strip BOM/whitespace). Keeping
        # the first occurrence drops the duplicated trailing wegov-org-* pair.
        col_idx: dict[str, int] = {}
        for i, name in enumerate(header):
            key = name.lstrip('﻿').strip()
            if key not in col_idx:
                col_idx[key] = i

        def g(row: list, name: str):
            i = col_idx.get(name)
            if i is None or i >= len(row):
                return None
            val = row[i].lstrip('﻿').strip()
            return val or None

        rows = []
        for row in reader:
            if not row:
                continue
            cid = g(row, 'Contract ID')
            epin = g(row, 'EPIN')
            rows.append((
                g(row, 'CTR-ID'),
                epin,
                cid,
                g(row, 'Contract Title'),
                g(row, 'Agency'),
                g(row, 'wegov-org-id'),
                g(row, 'Vendor'),
                g(row, 'Program'),
                g(row, 'Procurement Method'),
                g(row, 'Contract Type'),
                g(row, 'Status'),
                _clean_money(g(row, 'Award Amount')),
                _clean_money(g(row, 'Current Contract Amount')),
                g(row, 'Contract Start Date'),
                g(row, 'Contract End Date'),
                g(row, 'Industry'),
                _normalize_id(cid),
                _normalize_id(epin),
                g(row, 'Contract Registration Date'),
                g(row, 'Contract End Date'),
                None, None, None,
            ))

        if not rows:
            return {"status": "fail", "error": "Empty CSV"}
        return await _swap_in(conn, table_name, _CONTRACTS_DDL, _CONTRACTS_COLS, rows)

    except Exception as e:
        try:
            await conn.execute(f'DROP TABLE IF EXISTS "_staging_{table_name}"')
        except Exception:
            pass
        return {"status": "fail", "error": str(e)}


# =============================================================================
# Background Task (started on API boot)
# =============================================================================

async def scheduler_loop():
    """
    Background loop that runs the data check cycle daily.

    Designed to be started via asyncio.create_task during API startup.
    """
    print("[scheduler] Data scheduler started. First check in 60 seconds...")
    await asyncio.sleep(60)  # Initial delay to let API fully boot

    while True:
        # Retry a cycle that died outright, before falling back to the daily
        # interval. See SCHEDULER_RETRY_DELAY_SECONDS for why this exists and why
        # it does not try to tell a transient failure from a permanent one.
        completed = False
        last_error = ""
        for attempt in range(1, SCHEDULER_MAX_RETRIES + 2):
            try:
                await _hc_ping("start")
                print(f"[scheduler] Starting daily data check at "
                      f"{datetime.now(timezone.utc).isoformat()}"
                      + (f" (attempt {attempt})" if attempt > 1 else ""))
                await run_data_check()
                completed = True
                break
            except Exception as e:  # noqa: BLE001 — the loop must never die
                import traceback
                if attempt > SCHEDULER_MAX_RETRIES:
                    # ⚠⚠ ERROR, NOT print — THIS IS THE ALERTING FIX. The old
                    # line here was a bare `print`, so a scheduler that had died
                    # was invisible to Sentry: LoggingIntegration raises events
                    # from the LOGGING module at ERROR and never sees a print,
                    # and no healthchecks check covers this loop (all 8 watch
                    # HOST crons; this runs inside the api). The only compensating
                    # control was dataset-staleness.sh, up to 5 days later and
                    # only if the source moved.
                    last_error = exc_str(e)
                    logger.error(
                        "[scheduler] cycle failed %d times, giving up until the "
                        "next interval: %s", attempt, last_error)
                    traceback.print_exc()
                    break
                # WARNING while retries remain: visible in the log (#249) but not
                # an alert, because a blip that self-heals should not page anyone.
                logger.warning(
                    "[scheduler] cycle failed (attempt %d/%d), retrying in %ds: %s",
                    attempt, SCHEDULER_MAX_RETRIES + 1,
                    SCHEDULER_RETRY_DELAY_SECONDS, exc_str(e))
                traceback.print_exc()
                await asyncio.sleep(SCHEDULER_RETRY_DELAY_SECONDS)

        # ⚠ The ping reports whether the LOOP completed a cycle, not whether every
        # dataset ingested — see the note on _hc_ping. It is sent outside the retry
        # loop so exactly one success-or-fail lands per interval.
        if completed:
            await _hc_ping("success", "scheduler cycle completed")
        else:
            await _hc_ping(
                "fail",
                f"scheduler cycle failed {SCHEDULER_MAX_RETRIES + 1} times, "
                f"last error: {last_error}")

        print(f"[scheduler] Next check in {SCHEDULER_INTERVAL_SECONDS}s")
        await asyncio.sleep(SCHEDULER_INTERVAL_SECONDS)
