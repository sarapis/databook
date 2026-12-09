"""Keep `job_posting_seen`: every NYC Jobs posting Databook has seen, so postings can be
counted over time.

docs/TITLE-EXPLORER-PLAN.md §8 item 6 (an agency user asked for "number of vacancies
posted in a year"). NYC Open Data's NYC Jobs (kpav-sd4t, ingested as `nycjobs`) holds
only the postings live on the City's careers portal: on 2026-10-22 its oldest posting
date was 2026-03-17. So a year's count needs Databook to remember each posting after
it leaves: this table is never rebuilt, only added to.

One row per Job ID (a posting; the source lists most twice, Internal and External):
title_code (padded), org_id, agency, posted (its Posting Date), post_until, positions
(# Of Positions), first_seen and last_seen (the dates Databook's loads saw it). A
posting already in the table keeps its first_seen; its last_seen, post_until and
positions follow the newest load.

What it can count: postings by posting date from 2026-03-17 on (and whatever was live
on the first load), by title and agency. What it cannot: vacancies that were never
posted on the portal (the Department of Education, CUNY and others hire elsewhere).

Since 2026-12-01 (docs/FOLLOWING-EXPANSION-PLAN.md §3a J1) it also keeps what a "new posting" line
needs (business title, salary range and its frequency, full or part time, job category), so the
Following detectors read this table and never the live file.

⚠ When it runs. `nycjobs` arrives through the NORMALIZER, which pushes the file to the api's
`/import-csv`; that endpoint ran post-ingest hooks for `crol` only, so this hook never ran from a
load: every row was first and last seen 2026-10-22, the one run by hand (measured 2026-12-01). Now:
- `/import-csv` marks `nycjobs`'s hooks as owed (data_scheduler.IMPORT_CSV_HOOK_TABLES), and the
  scheduler's next daily cycle (~04:01 UTC) runs them: this snapshot, then the title rollups;
- and a daily cron runs it in its own container, the backstop and the healthcheck (05:30 UTC,
  before the Following detectors at 05:50):
  30 5 * * * cd /home/ubuntu/databook && if docker compose run --rm --no-deps -T api python build_job_snapshot.py --apply </dev/null >> scripts/job-snapshot.cron.log 2>&1; then curl -fsS -m 10 --retry 3 -o /dev/null "$HC_URL_JOB_SNAPSHOT"; else curl -fsS -m 10 --retry 3 -o /dev/null "$HC_URL_JOB_SNAPSHOT/fail"; fi
  The cron run also looks up the borough of each work location it has not seen (once, NYC Planning
  GeoSearch; modules/workborough); the api's hook applies only boroughs already known.
  It fails (exit 1, the check's /fail) when `nycjobs` holds no postings, or when Databook's copy is
  older than MAX_SOURCE_AGE_DAYS: NYC Jobs is published weekly, on Tuesdays (J0, 2026-12-01).
  last_seen therefore means "the last day Databook's copy listed it", one run a day.

By hand, dry run by default: `docker compose run --rm --no-deps -T api python build_job_snapshot.py --apply </dev/null`.
Guarded by test_job_snapshot.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, workborough
except ImportError:                                  # pragma: no cover
    import dbcreds, workborough  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None

# NYC Jobs is weekly (Tuesdays); a copy older than this is a stopped source, not a quiet week.
MAX_SOURCE_AGE_DAYS = 9
SOURCE_AGE_SQL = "SELECT last_ingested_at FROM dataset_registry WHERE table_name = 'nycjobs'"

DDL = """CREATE TABLE IF NOT EXISTS job_posting_seen (
    job_id text PRIMARY KEY, title_code text, org_id text, agency text, posted date, post_until date,
    positions int, first_seen date NOT NULL, last_seen date NOT NULL);
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS business_title text;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS salary_from numeric;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS salary_to numeric;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS salary_frequency text;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS full_time text;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS job_category text;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS work_location text;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS borough text;
ALTER TABLE job_posting_seen ADD COLUMN IF NOT EXISTS borough_how text;
CREATE TABLE IF NOT EXISTS work_location_borough (
    location text PRIMARY KEY, borough text, how text NOT NULL, candidates jsonb, looked_up_at date NOT NULL);
CREATE INDEX IF NOT EXISTS job_posting_seen_first ON job_posting_seen (first_seen);
CREATE INDEX IF NOT EXISTS job_posting_seen_title ON job_posting_seen (title_code)"""

# One row per Job ID from the newest load: the latest dates win, as MCP search_jobs folds them.
UPSERT = r"""
WITH l AS (
    SELECT trim("Job ID") AS job_id,
           CASE WHEN trim(coalesce("Title Code No", '')) <> '' THEN lpad(trim("Title Code No"), 5, '0') END AS title_code,
           nullif(trim("wegov-org-id"), '') AS org_id, trim("Agency") AS agency,
           to_date(substring("Posting Date" from '^\d{1,2}/\d{1,2}/\d{4}'), 'MM/DD/YYYY') AS posted,
           CASE WHEN trim("Post Until") ~ '^\d{1,2}-[A-Za-z]{3}-\d{4}$' THEN to_date(trim("Post Until"), 'DD-MON-YYYY') END AS post_until,
           nullif(regexp_replace(coalesce("# Of Positions", ''), '[^0-9]', '', 'g'), '')::int AS positions,
           nullif(trim("Business Title"), '') AS business_title,
           CASE WHEN trim(coalesce("Salary Range From", '')) ~ '^[0-9]+(\.[0-9]+)?$' THEN trim("Salary Range From")::numeric END AS salary_from,
           CASE WHEN trim(coalesce("Salary Range To", '')) ~ '^[0-9]+(\.[0-9]+)?$' THEN trim("Salary Range To")::numeric END AS salary_to,
           nullif(trim("Salary Frequency"), '') AS salary_frequency,
           nullif(upper(trim("Full-Time/Part-Time indicator")), '') AS full_time,
           nullif(trim("Job Category"), '') AS job_category,
           nullif(trim("Work Location"), '') AS work_location
    FROM nycjobs WHERE trim(coalesce("Job ID", '')) <> ''),
p AS (
    SELECT job_id, max(title_code) AS title_code, max(org_id) AS org_id, max(agency) AS agency, min(posted) AS posted,
           max(post_until) AS post_until, max(positions) AS positions, max(business_title) AS business_title,
           min(salary_from) AS salary_from, max(salary_to) AS salary_to, max(salary_frequency) AS salary_frequency,
           max(full_time) AS full_time, max(job_category) AS job_category, max(work_location) AS work_location
    FROM l GROUP BY job_id)
INSERT INTO job_posting_seen (job_id, title_code, org_id, agency, posted, post_until, positions, first_seen, last_seen,
                              business_title, salary_from, salary_to, salary_frequency, full_time, job_category, work_location)
SELECT job_id, title_code, org_id, agency, posted, post_until, positions, $1, $1,
       business_title, salary_from, salary_to, salary_frequency, full_time, job_category, work_location FROM p
ON CONFLICT (job_id) DO UPDATE SET
    last_seen = EXCLUDED.last_seen, post_until = EXCLUDED.post_until, positions = EXCLUDED.positions,
    title_code = coalesce(EXCLUDED.title_code, job_posting_seen.title_code),
    org_id = coalesce(EXCLUDED.org_id, job_posting_seen.org_id),
    business_title = coalesce(EXCLUDED.business_title, job_posting_seen.business_title),
    salary_from = coalesce(EXCLUDED.salary_from, job_posting_seen.salary_from),
    salary_to = coalesce(EXCLUDED.salary_to, job_posting_seen.salary_to),
    salary_frequency = coalesce(EXCLUDED.salary_frequency, job_posting_seen.salary_frequency),
    full_time = coalesce(EXCLUDED.full_time, job_posting_seen.full_time),
    job_category = coalesce(EXCLUDED.job_category, job_posting_seen.job_category),
    work_location = coalesce(EXCLUDED.work_location, job_posting_seen.work_location)
RETURNING (xmax = 0) AS inserted
"""


# ── the borough (§3a J3; modules/workborough) ──────────────────────────────
# A location's one spelling in SQL, the same as workborough.norm (trim, collapse spaces, lower case).
NORM_SQL = "lower(btrim(regexp_replace({c}, '\\s+', ' ', 'g')))"
MAX_LOOKUPS = 400          # per run: the first run sees ~211 distinct locations, a week brings a few dozen
REVIEWED_UPSERT = ("INSERT INTO work_location_borough (location, borough, how, looked_up_at) VALUES ($1, $2, 'reviewed', $3) "
                   "ON CONFLICT (location) DO UPDATE SET borough = EXCLUDED.borough, how = 'reviewed', looked_up_at = EXCLUDED.looked_up_at")
PENDING_SQL = (f"SELECT DISTINCT work_location FROM job_posting_seen p WHERE work_location IS NOT NULL AND NOT EXISTS "
               f"(SELECT 1 FROM work_location_borough c WHERE c.location = {NORM_SQL.format(c='p.work_location')})")
LOOKED_UP_INSERT = ("INSERT INTO work_location_borough (location, borough, how, candidates, looked_up_at) "
                    "VALUES ($1, $2, $3, $4::jsonb, $5) ON CONFLICT (location) DO NOTHING")
APPLY_SQL = (f"UPDATE job_posting_seen p SET borough = c.borough, borough_how = c.how FROM work_location_borough c "
             f"WHERE c.location = {NORM_SQL.format(c='p.work_location')} "
             f"AND (p.borough IS DISTINCT FROM c.borough OR p.borough_how IS DISTINCT FROM c.how)")
SHARE_SQL = ("SELECT count(*) AS listed, count(*) FILTER (WHERE borough IS NOT NULL) AS with_borough, "
             "count(*) FILTER (WHERE borough_how = 'reviewed') AS reviewed FROM job_posting_seen "
             "WHERE last_seen = (SELECT max(last_seen) FROM job_posting_seen)")


LOOKUP_BUDGET_SECONDS = 180  # the most one run spends looking up; the rest wait for the next run
PENDING_NEW_SQL = ("SELECT DISTINCT trim(\"Work Location\") AS work_location FROM nycjobs "
                   "WHERE coalesce(trim(\"Work Location\"), '') <> ''")
KNOWN_SQL = "SELECT location FROM work_location_borough"


async def lookups(conn, lookup, budget: float = LOOKUP_BUDGET_SECONDS, clock=None) -> dict:
    """The web lookups, BEFORE the transaction that writes job_posting_seen (review 12-02: they held its
    row locks for minutes): {location: matches, or None when the lookup failed}, for each work location
    in the City's file that is neither looked up already nor on the reviewed list, within `budget`
    seconds and MAX_LOOKUPS. Reads only; a location not reached is looked up next run."""
    import time as _time
    clock = clock or _time.monotonic
    known = set()
    if await conn.fetchval("SELECT to_regclass('public.work_location_borough') IS NOT NULL"):
        known = {r["location"] for r in await conn.fetch(KNOWN_SQL)}
    known |= set(workborough.load_reviewed())
    todo = [r["work_location"] for r in await conn.fetch(PENDING_NEW_SQL) if workborough.norm(r["work_location"]) not in known]
    out, start = {}, clock()
    for loc in todo[:MAX_LOOKUPS]:
        if clock() - start > budget:
            break
        out[loc] = lookup(loc)
    return out


async def boroughs(conn, today: dt.date, looked_up: dict | None = None) -> dict:
    """Give each posting its borough (modules/workborough), inside the snapshot's transaction. The
    reviewed list is applied every run (an edit to it takes effect); `looked_up` holds this run's lookups
    (made before the transaction, by the daily cron only; never the api's hook, whose process must not
    wait on the web); a failed lookup is retried next run, never stored as "no borough"."""
    import json as _json
    reviewed = workborough.load_reviewed()
    for loc, (b, _ev) in reviewed.items():
        await conn.execute(REVIEWED_UPSERT, loc, b, today)
    looked = failed = 0
    for loc, feats in (looked_up or {}).items():
        if feats is None:
            failed += 1
            continue
        b, how = workborough.decide(loc, feats, reviewed)
        await conn.execute(LOOKED_UP_INSERT, workborough.norm(loc), b, how, _json.dumps(feats), today)
        looked += 1
    await conn.execute(APPLY_SQL)
    share = await conn.fetchrow(SHARE_SQL)
    pending = await conn.fetchval(f"SELECT count(DISTINCT work_location) FROM ({PENDING_SQL}) x")
    return {"locations_looked_up": looked, "lookups_failed": failed, "locations_waiting": pending,
            "listed": share["listed"], "listed_with_borough": share["with_borough"], "listed_reviewed": share["reviewed"]}


class _Rollback(Exception):
    def __init__(self, result):
        self.result = result


async def build(conn, apply: bool = False, today: dt.date | None = None, lookup=None) -> dict:
    """Add the newest load's postings, in ONE transaction; a dry run rolls back, DDL included."""
    if not await conn.fetchval("SELECT to_regclass('public.nycjobs') IS NOT NULL"):
        return {"status": "fail", "error": "nycjobs is missing"}
    today = today or dt.date.today()
    loaded = await conn.fetchval(SOURCE_AGE_SQL)
    age = (today - loaded.date()).days if loaded else None
    looked_up = await lookups(conn, lookup) if lookup is not None else {}      # outside the transaction
    try:
        async with conn.transaction():
            for stmt in [x.strip() for x in DDL.split(";") if x.strip()]:
                await conn.execute(stmt)
            before = await conn.fetchval("SELECT count(*) FROM job_posting_seen")
            rows = await conn.fetch(UPSERT, today)
            res = {"seen_now": len(rows), "new": sum(1 for r in rows if r["inserted"]), "source_age_days": age,
                   "table_before": before, "table_after": await conn.fetchval("SELECT count(*) FROM job_posting_seen"),
                   "oldest_posted": str(await conn.fetchval("SELECT min(posted) FROM job_posting_seen"))}
            res |= await boroughs(conn, today, looked_up)
            # A load with no postings is a broken load, never an empty portal (CLAUDE.md).
            if not rows:
                raise _Rollback({"status": "fail", "error": "nycjobs holds no postings", **res})
            # A weekly source not loaded for longer than a week and a bit has stopped (the plan's
            # healthcheck): nothing is written, so last_seen never claims a posting is still listed.
            if age is None or age > MAX_SOURCE_AGE_DAYS:
                raise _Rollback({"status": "fail", "error": f"nycjobs was last loaded {age} days ago "
                                 f"(more than {MAX_SOURCE_AGE_DAYS}): the source or its load has stopped", **res})
            if not apply:
                raise _Rollback({"status": "dry-run", **res})
    except _Rollback as r:
        return r.result
    return {"status": "ok", **res}


async def snapshot_job_postings_hook(conn):
    res = await build(conn, apply=True)
    print(f"[job snapshot] {res['status']}: {res}")
    if res["status"] == "fail":
        raise RuntimeError(f"job posting snapshot failed: {res.get('error')}")
    return res


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--no-lookup", action="store_true",
                    help="do not look up new work locations' boroughs (GeoSearch); apply only what is known")
    args = ap.parse_args()
    import asyncpg
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        lookup = None
        if not args.no_lookup:
            import requests
            session = requests.Session()
            lookup = lambda loc: workborough.geosearch(loc, session)     # noqa: E731
        res = await build(conn, apply=args.apply, lookup=lookup)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:13s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
