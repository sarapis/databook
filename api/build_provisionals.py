"""Build `provisionals_by_title` from DCAS's quarterly report on provisionals.

Handoff 2026-10-19 §7 A3. The source is NYC Open Data uxsm-hzx3, "Charter
Mandated Quarterly Report on Provisionals", ingested raw as `provisionals` (TEXT
columns named as the CSV's headers) by the scheduler, which hashes and archives
every fetch (modules/provenance, modules/rawarchive). Measured 2026-10-19:
131,046 rows, 73 report dates from 2008-05-31 to 2026-08-31, 13,528 provisional
employees on the newest date in 62 agency codes.

A provisional employee is appointed to a competitive title without having passed
its exam. The report counts them by agency and title, split into PURE
provisionals and STEP provisionals (serving provisionally in a promotion title),
each by months served: 0-9, 10-24, 25+.

What this table adds to the raw rows:

- ⚠ The source holds TWO UNDATED ROWS that are not data: a grand total (10,499)
  and a row of percentages (0.754548052). They are dropped, as is any row whose
  date does not parse: a sum over the raw table counts the total twice.
- `report_date` as a date (MM/DD/YYYY in the CSV), `title_code` padded to five
  characters (CLAUDE.md: title codes join on lpad(trim(code), 5, '0')).
- `org_id`: the agency code resolved through the Civil List's own codes
  (`civillist."AGENCY CODE"` -> `wegov-org-id`, one org per code). On 2026-10-19
  all 62 codes of the newest date resolved; a code that does not is kept with a
  NULL org and counted in the build's result, never dropped.

Built in one transaction (a dry run or a refused build rolls back). Registered on
`provisionals` in data_scheduler.POST_INGEST_HOOKS; by hand:
`docker compose run --rm --no-deps api python build_provisionals.py --apply`.
Guarded by test_provisionals.py.
"""
import argparse
import asyncio
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Two imports, apart: the batch container has `modules` but no `config` module.
try:
    from modules import dbcreds
except ImportError:                                  # pragma: no cover
    import dbcreds
try:
    from config import Config
except ImportError:
    Config = None

TABLE = "provisionals_by_title"
SOURCE = "provisionals"

# The CSV's count columns -> this table's.
COUNTS = {
    "Pure Prov. 0-9 mos": "pure_0_9", "Pure Prov. 10-24 mos": "pure_10_24", "Pure Prov. 25+ mos": "pure_25",
    "Pure Subtotal": "pure_total",
    "Step Prov. 0-9 mos": "step_0_9", "Step Prov. 10-24 mos": "step_10_24", "Step Prov. 25+ mos": "step_25",
    "Step Subtotal": "step_total",
    "Total Count": "total",
}

_ISO = ("substr(trim(p.\"Report Date\"),7,4)||'-'||substr(trim(p.\"Report Date\"),1,2)||'-'"
        "||substr(trim(p.\"Report Date\"),4,2)")
_DATE_OK = f"trim(p.\"Report Date\") ~ '^\\d\\d/\\d\\d/\\d{{4}}$' AND pg_input_is_valid({_ISO}, 'date')"


def _int(col: str) -> str:
    return f"CASE WHEN trim(p.\"{col}\") ~ '^-?\\d+$' THEN trim(p.\"{col}\")::int END"


BUILD_SQL = f"""
CREATE TABLE {TABLE}_new AS
-- MATERIALIZED: computed once. Inlined, the planner re-ran the Civil List aggregate
-- under a nested loop and a dry run on prod was still going after 5 minutes.
WITH codes AS MATERIALIZED (
    SELECT ltrim("AGENCY CODE", '0') AS code, min("wegov-org-id") AS org_id
    FROM civillist
    WHERE "wegov-org-id" IS NOT NULL AND "wegov-org-id" <> '' AND "AGENCY CODE" IS NOT NULL
    GROUP BY 1 HAVING count(DISTINCT "wegov-org-id") = 1)
SELECT ({_ISO})::date AS report_date,
       ltrim(trim(p."Agency Code"), '0') AS agency_code,
       trim(p."Agency Description") AS agency_name,
       c.org_id,
       lpad(trim(p."Title Code"), 5, '0') AS title_code,
       trim(p."Title Description") AS title_description,
       {", ".join(f"{_int(src)} AS {dst}" for src, dst in COUNTS.items())}
FROM {SOURCE} p
LEFT JOIN codes c ON c.code = ltrim(trim(p."Agency Code"), '0')
WHERE {_DATE_OK}
"""


class _Rollback(Exception):
    def __init__(self, result: dict):
        self.result = result


async def build(conn, apply: bool = False) -> dict:
    """One transaction: a dry run, a refused build or an error rolls back."""
    for dep in (SOURCE, "civillist"):
        if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{dep}"):
            return {"status": "fail", "error": f"{dep} is missing"}
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL statement_timeout = 0")
            await conn.execute(f"DROP TABLE IF EXISTS {TABLE}_new")
            await conn.execute(BUILD_SQL)
            stats = await conn.fetchrow(f"""
                SELECT count(*) AS rows, count(DISTINCT report_date) AS dates, max(report_date) AS newest,
                       (SELECT count(*) FROM {SOURCE}) AS source_rows,
                       count(*) FILTER (WHERE org_id IS NULL) AS unmapped_rows,
                       count(DISTINCT agency_code) FILTER (WHERE org_id IS NULL) AS unmapped_codes
                FROM {TABLE}_new""")
            res = {k: (str(v) if k == "newest" else v) for k, v in dict(stats).items()}
            newest = await conn.fetchrow(f"""
                SELECT sum(total) AS people, count(DISTINCT agency_code) AS codes,
                       sum(total) FILTER (WHERE org_id IS NULL) AS people_unmapped
                FROM {TABLE}_new WHERE report_date = (SELECT max(report_date) FROM {TABLE}_new)""")
            res["newest_date"] = dict(newest)
            # A job that builds nothing must fail (CLAUDE.md).
            if not res["rows"]:
                raise _Rollback({"status": "fail", "error": "built 0 rows", **res})
            if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{TABLE}"):
                live = await conn.fetchval(f"SELECT count(*) FROM {TABLE}")
                if live and res["rows"] < live * 0.5:
                    raise _Rollback({"status": "fail", "error": f"refusing swap: {res['rows']} vs {live} live", **res})
            if not apply:
                raise _Rollback({"status": "dry-run", **res})
            await conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
            await conn.execute(f"ALTER TABLE {TABLE}_new RENAME TO {TABLE}")
    except _Rollback as r:
        return r.result
    await conn.execute(f"ANALYZE {TABLE}")
    return {"status": "ok", **res}


async def rebuild_provisionals_hook(conn):
    res = await build(conn, apply=True)
    print(f"[provisionals] {res['status']}: {res.get('rows')} rows, newest {res.get('newest')}, "
          f"unmapped codes {res.get('unmapped_codes')}")
    if res["status"] == "fail":
        raise RuntimeError(f"provisionals build failed: {res.get('error')}")
    return res


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new table in (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:16s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
