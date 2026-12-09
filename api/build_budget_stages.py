"""Build the budget explorer's tables from OMB's Expense Budget, one publication at a time.

The explorer (/finances/budget, and the Finances tab on each agency's profile) shows
each agency's budget at each stage the City publishes it, Preliminary, Executive and
Adopted, with personal services (PS) and other-than-personal services (OTPS) apart
and budgeted positions beside them (docs/FINANCES-SECTION-PLAN.md §0, §3).
`expensebudgetonnycopendata` is about 1.1M rows of text amounts, too many to total
per request, so this totals it once after each load and the pages read the result.
modules/ombbudget.py owns the reading rule (one publication per figure,
`Financial Plan Amount` for the publication's own year).

Tables (each a few thousand to ~150k rows):

- `budget_stage_agency`: per publication and agency: stage, fiscal year, agency
  number and name, org id (the normalizer's `wegov-org-id`, the most common one on
  the agency's rows; NULL where none), PS, OTPS, positions.
- `budget_stage_uoa`: the same per unit of appropriation, for the drill-down.
- `budget_stage_object`: the same per object class (what the money buys).
- `budget_stage_code`: the same per budget code inside its unit, the drill's last level
  (docs/BUDGET-EXPLORER-PLAN.md §2.2, ~6,600 lines per publication). OMB's savings
  lines are their own rows (`savings`), so a reader can be shown what was netted.
  `prior_modified` / `prior_modified_positions` are the publication's
  `Current Modified Budget Amount` / `Position`, the PRIOR fiscal year's modified
  budget: a year's modified is read from the NEXT year's Adopted publication
  (ombbudget.MODIFIED_RULE).

Registered on expensebudgetonnycopendata in data_scheduler.POST_INGEST_HOOKS; run by
hand once with
`docker compose run --rm --no-deps api python build_budget_stages.py --apply`.
Guarded by test_omb_budget.py.
"""
import argparse
import asyncio
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Two imports, apart, as build_org_workforce: the batch container has `modules` but
# no `config` module.
try:
    from modules import dbcreds, ombbudget
except ImportError:                                  # pragma: no cover
    import dbcreds
    import ombbudget
try:
    from config import Config
except ImportError:
    Config = None

SRC = ombbudget.TABLE
TABLES = ("budget_stage_agency", "budget_stage_uoa", "budget_stage_object", "budget_stage_code")

_BASE = f"""
SELECT "Publication Date"::text AS publication_date,
       {ombbudget.stage_sql()} AS stage,
       CASE WHEN "Fiscal Year"::text ~ '^\\d{{4}}(\\.0+)?$' THEN split_part("Fiscal Year"::text, '.', 1)::int END AS fiscal_year,
       trim("Agency Number"::text) AS agency_number, trim("Agency Name"::text) AS agency_name,
       NULLIF(trim("wegov-org-id"::text), '') AS org_id,
       upper(trim({ombbudget.PS_FLAG}::text)) AS ps_flag,
       trim("Unit Appropriation Number"::text) AS unit_number, trim("Unit Appropriation Name"::text) AS unit_name,
       trim("Object Class Number"::text) AS oc_number, trim("Object Class Name"::text) AS oc_name,
       trim("Budget Code Number"::text) AS budget_code, trim("Budget Code Name"::text) AS budget_code_name,
       upper(trim("Financial Plan Savings Flag"::text)) = 'Y' AS savings,
       {ombbudget.num('"Financial Plan Amount"')} AS amount,
       {ombbudget.num('"Financial Plan Position"')} AS positions,
       {ombbudget.num('"Current Modified Budget Amount"')} AS prior_modified,
       {ombbudget.num('"Current Modified Budget Position"')} AS prior_modified_positions
FROM {SRC}
"""

AGENCY_SQL = f"""
CREATE TABLE budget_stage_agency_new AS
WITH b AS ({_BASE}),
ids AS (
    SELECT DISTINCT ON (publication_date, agency_number) publication_date, agency_number, org_id
    FROM b WHERE org_id IS NOT NULL
    GROUP BY publication_date, agency_number, org_id
    ORDER BY publication_date, agency_number, count(*) DESC, org_id),
names AS (
    SELECT DISTINCT ON (publication_date, agency_number) publication_date, agency_number, agency_name
    FROM b GROUP BY publication_date, agency_number, agency_name
    ORDER BY publication_date, agency_number, count(*) DESC, agency_name)
SELECT b.publication_date, b.stage, b.fiscal_year, b.agency_number, n.agency_name, i.org_id,
       round(coalesce(sum(b.amount) FILTER (WHERE b.ps_flag = 'P'), 0), 2) AS ps,
       round(coalesce(sum(b.amount) FILTER (WHERE b.ps_flag IS DISTINCT FROM 'P'), 0), 2) AS otps,
       coalesce(sum(b.positions), 0) AS positions,
       now() AS built_at
FROM b
JOIN names n USING (publication_date, agency_number)
LEFT JOIN ids i USING (publication_date, agency_number)
WHERE b.stage IS NOT NULL AND b.fiscal_year IS NOT NULL
GROUP BY b.publication_date, b.stage, b.fiscal_year, b.agency_number, n.agency_name, i.org_id
"""

UOA_SQL = f"""
CREATE TABLE budget_stage_uoa_new AS
WITH b AS ({_BASE})
SELECT publication_date, stage, fiscal_year, agency_number, unit_number, max(unit_name) AS unit_name,
       round(coalesce(sum(amount) FILTER (WHERE ps_flag = 'P'), 0), 2) AS ps,
       round(coalesce(sum(amount) FILTER (WHERE ps_flag IS DISTINCT FROM 'P'), 0), 2) AS otps,
       coalesce(sum(positions), 0) AS positions
FROM b WHERE stage IS NOT NULL AND fiscal_year IS NOT NULL
GROUP BY publication_date, stage, fiscal_year, agency_number, unit_number
"""

OBJECT_SQL = f"""
CREATE TABLE budget_stage_object_new AS
WITH b AS ({_BASE})
SELECT publication_date, stage, fiscal_year, agency_number, oc_number, max(oc_name) AS oc_name,
       max(ps_flag) AS ps_flag, round(coalesce(sum(amount), 0), 2) AS amount
FROM b WHERE stage IS NOT NULL AND fiscal_year IS NOT NULL
GROUP BY publication_date, stage, fiscal_year, agency_number, oc_number
"""

CODE_SQL = f"""
CREATE TABLE budget_stage_code_new AS
WITH b AS ({_BASE}),
names AS (
    SELECT DISTINCT ON (publication_date, agency_number, unit_number, budget_code)
           publication_date, agency_number, unit_number, budget_code, budget_code_name
    FROM b GROUP BY publication_date, agency_number, unit_number, budget_code, budget_code_name
    ORDER BY publication_date, agency_number, unit_number, budget_code, count(*) DESC, budget_code_name)
SELECT b.publication_date, b.stage, b.fiscal_year, b.agency_number, b.unit_number, b.budget_code,
       n.budget_code_name, coalesce(b.savings, false) AS savings,
       round(coalesce(sum(b.amount) FILTER (WHERE b.ps_flag = 'P'), 0), 2) AS ps,
       round(coalesce(sum(b.amount) FILTER (WHERE b.ps_flag IS DISTINCT FROM 'P'), 0), 2) AS otps,
       coalesce(sum(b.positions), 0) AS positions,
       round(coalesce(sum(b.prior_modified), 0), 2) AS prior_modified,
       coalesce(sum(b.prior_modified_positions), 0) AS prior_modified_positions
FROM b
JOIN names n USING (publication_date, agency_number, unit_number, budget_code)
WHERE b.stage IS NOT NULL AND b.fiscal_year IS NOT NULL
GROUP BY b.publication_date, b.stage, b.fiscal_year, b.agency_number, b.unit_number, b.budget_code,
         n.budget_code_name, coalesce(b.savings, false)
"""

# The drill adds up: per publication, a unit's codes are its total and an agency's
# units are its total. A build where they do not is refused (a GROUP BY that drops
# or doubles rows would otherwise reach the pages as figures that disagree).
SUMS_SQL = """
SELECT 'codes vs unit' AS level, count(*) AS off FROM (
    SELECT u.publication_date, u.agency_number, u.unit_number
    FROM budget_stage_uoa_new u
    LEFT JOIN (SELECT publication_date, agency_number, unit_number, sum(ps) ps, sum(otps) otps, sum(positions) positions
               FROM budget_stage_code_new GROUP BY 1, 2, 3) c USING (publication_date, agency_number, unit_number)
    WHERE abs(u.ps - coalesce(c.ps, 0)) > 1 OR abs(u.otps - coalesce(c.otps, 0)) > 1
       OR abs(u.positions - coalesce(c.positions, 0)) > 0.5) x
UNION ALL
SELECT 'units vs agency', count(*) FROM (
    SELECT a.publication_date, a.agency_number
    FROM budget_stage_agency_new a
    LEFT JOIN (SELECT publication_date, agency_number, sum(ps) ps, sum(otps) otps, sum(positions) positions
               FROM budget_stage_uoa_new GROUP BY 1, 2) u USING (publication_date, agency_number)
    WHERE abs(a.ps - coalesce(u.ps, 0)) > 1 OR abs(a.otps - coalesce(u.otps, 0)) > 1
       OR abs(a.positions - coalesce(u.positions, 0)) > 0.5) y
"""

INDEXES = (
    "CREATE INDEX ON budget_stage_agency_new (org_id)",
    "CREATE INDEX ON budget_stage_agency_new (fiscal_year, stage)",
    "CREATE INDEX ON budget_stage_uoa_new (agency_number, fiscal_year)",
    "CREATE INDEX ON budget_stage_object_new (agency_number, fiscal_year)",
    "CREATE INDEX ON budget_stage_code_new (agency_number, fiscal_year, unit_number)",
)


class _Rollback(Exception):
    """Leave the transaction, undoing every statement in it (Postgres DDL is transactional)."""
    def __init__(self, result: dict):
        self.result = result


async def build(conn, apply: bool = False) -> dict:
    """Build the three tables and swap them in, in ONE transaction: a dry run, a
    refused build or an error rolls it all back, so nothing is touched unless
    `apply` and every check passes (CLAUDE.md: dry runs touch nothing)."""
    if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{SRC}"):
        return {"status": "fail", "error": f"{SRC} is missing"}
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL statement_timeout = 0")
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}_new")
            for sql in (AGENCY_SQL, UOA_SQL, OBJECT_SQL, CODE_SQL):
                await conn.execute(sql)
            for sql in INDEXES:
                await conn.execute(sql)
            counts = {t: await conn.fetchval(f"SELECT count(*) FROM {t}_new") for t in TABLES}
            pubs = await conn.fetchval("SELECT count(DISTINCT publication_date) FROM budget_stage_agency_new")
            mapped = await conn.fetchval(
                "SELECT round(100.0 * count(*) FILTER (WHERE org_id IS NOT NULL) / greatest(count(*), 1), 1) "
                "FROM budget_stage_agency_new")
            # A job that builds nothing must fail, never swap an empty table in (CLAUDE.md).
            empty = [t for t, n in counts.items() if not n]
            if empty:
                raise _Rollback({"status": "fail", "error": f"built 0 rows: {', '.join(empty)}", "rows": counts})
            off = {r["level"]: r["off"] for r in await conn.fetch(SUMS_SQL)}
            if any(off.values()):
                raise _Rollback({"status": "fail", "rows": counts,
                                 "error": f"the drill does not add up: {off}"})
            for t in TABLES:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{t}"):
                    live = await conn.fetchval(f"SELECT count(*) FROM {t}")
                    if live and counts[t] < live * 0.5:
                        raise _Rollback({"status": "fail", "rows": counts,
                                         "error": f"refusing swap: {t} {counts[t]} vs {live} live"})
            result = {"rows": counts, "publications": pubs, "org_mapped_pct": float(mapped or 0)}
            if not apply:
                raise _Rollback({"status": "dry-run", **result})
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}")
                await conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
            # No GRANT: the schema's default privileges give databook_mcp SELECT on
            # every table the api or postgres creates (split-postgres-roles-phase2.sh).
    except _Rollback as r:
        return r.result
    for t in TABLES:
        await conn.execute(f"ANALYZE {t}")
    return {"status": "ok", **result}


async def rebuild_budget_stages_hook(conn):
    res = await build(conn, apply=True)
    print(f"[budget stages] {res['status']}: {res.get('rows')} over {res.get('publications', 0)} publications")
    if res["status"] == "fail":
        raise RuntimeError(f"budget stages build failed: {res.get('error')}")
    return res


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new tables in (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
    finally:
        await conn.close()
    print(f"status : {res['status']}")
    if res.get("error"):
        print(f"error  : {res['error']}")
    print(f"rows   : {res.get('rows')}  publications: {res.get('publications')}  "
          f"org mapped: {res.get('org_mapped_pct')}%")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
