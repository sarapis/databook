"""Build the org profile's Workforce tab: three small tables, computed after load.

Handoff 2026-10-19 §7 A2 (the EEPC plan's item 1): headcount by year, hires and
separations, pay by title, on each agency's People section. The City publishes
no hires or separations table, so they come from Citywide Payroll (Fiscal Year),
and a per-agency payroll query is too slow to run per request: measured on prod
2026-10-19, NYPD's alone took 2.9 s and Education holds five times its rows.
So this runs once over the whole table (about 60 s) and the page reads the result.

Tables (each one row per org and year; a few thousand rows, so no index):

- `org_workforce_fy` (payrolldata), per org and FISCAL year:
  - `records`: payroll records;
  - `people`: people paid. The payroll has no employee id, so a person is first
    name + middle initial + last name + agency start date, WITHIN the org (two
    payroll agencies of one org, Education's pedagogical and per-session lines,
    count a person once when the start date agrees);
  - `starts`: people whose AGENCY start date falls inside the fiscal year. A
    transfer from another agency starts here too: it is "started at this
    agency", not "hired by the City";
  - `ceased`: people whose leave status on June 30 is CEASED, the payroll's own
    word for having left;
  - `gross`, `ot`, `other`: Regular Gross Paid, Total OT Paid, Total Other Pay;
  - `named_by_number`: records with no agency name of their own, matched to the org
    by their Payroll Number (below, or the normalizer's fallback field once dataset
    68 uses it), so the Workforce tab marks that year's figures as Databook's.
- `org_workforce_titles` (payrolldata), the org's newest fiscal year only, its 25
  titles with the most people: people, median annual base salary over the
  `per Annum` rows (other pay bases are rates per day or hour, never averaged in),
  Regular Gross Paid.
- `org_workforce_cl` (civillist), per org and CALENDAR year: people on the Civil
  List (one row per person per year, so a count of rows is a count of people).

The Finances section's Payroll page (routers/payroll.py) reads two more, built from
EVERY payrolldata row, not only the rows mapped to an org: a citywide total that
dropped the unmapped agencies would quietly read low.

- `payroll_fy_agency`, per FISCAL year and identity. The identity is the org
  (`wegov-org-id`) when the row is mapped, else the payroll's own trimmed agency
  name (`org_id` NULL), so two spellings of one org count once and an unmapped
  agency still counts. `agency_name` is the spelling with the most records.
  `regular`, `ot`, `other`: Regular Gross Paid, Total OT Paid, Total Other Pay;
  `total_pay` is their sum (Regular Gross Paid alone is NOT total pay).
  `annual_base_sum` / `annual_base_count`: Base Salary over the `per Annum` rows,
  for an average annual base salary. `people` is distinct within the identity.
- `payroll_fy_title`, the same per fiscal year, identity and trimmed title.
  Both carry `named_by_number`: the records whose agency came from the Payroll
  Number (below), so a page can say its name is Databook's, not the City's.

⚠ A ROW WITH NO AGENCY NAME TAKES ITS PAYROLL NUMBER'S. The City published FY2026
(2026-10) with `agency_name` blank on all 561,580 rows; the normalizer then mapped no
org, and the Payroll page listed one blank row holding $36.5B. Payroll Number is
the agency's code: one name and one org per number in every year 2023-2025, and
all 158 FY2026 numbers appear in FY2025. So a row whose own name is blank takes
the name and org its number carries in the newest year that names it
(`payroll_number_tmp`). A row that HAS a name keeps it, mapped or not. A year that
still ends with no named row fails the build, never swapping in one blank agency
(test_a_year_with_no_agency_name_fails_the_build).

⚠ WHY OPEN DATA, NOT CHECKBOOK (owner, 2026-10-27). Checkbook's payroll reports
uniformed overtime as $0 and files it under other payments: Police Officer,
Sergeant, Lieutenant and Firefighter all read overtime 0. Measured FY2025: NYPD
overtime $145M in Checkbook against $1.09B here, citywide $795M against $2.92B;
civilian agencies agree (DOT $102M / $103M).

Amounts are TEXT in payrolldata; a value that is not a number counts as NULL
(pg_input_is_valid). Registered on payrolldata and civillist in
data_scheduler.POST_INGEST_HOOKS; run by hand once with
`docker compose run --rm --no-deps api python build_org_workforce.py --apply`.
Guarded by test_org_workforce.py.
"""
import argparse
import asyncio
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Two imports, apart: the batch container has `modules` but no `config` module, and
# one try for both left dbcreds None there (prod, 2026-10-19). As build_capital_stats.
try:
    from modules import dbcreds
except ImportError:                                  # pragma: no cover
    import dbcreds
try:
    from config import Config
except ImportError:
    Config = None

# The org Workforce tab's three (main.py /get/orgs/workforce/{id}) and the Finances
# Payroll page's two (routers/payroll.py), built and swapped in ONE transaction.
WORKFORCE_TABLES = ("org_workforce_fy", "org_workforce_titles", "org_workforce_cl")
FINANCES_TABLES = ("payroll_fy_agency", "payroll_fy_title")
TABLES = WORKFORCE_TABLES + FINANCES_TABLES

_ISO_START = ("substr(\"Agency Start Date\",7,4)||'-'||substr(\"Agency Start Date\",1,2)||'-'"
              "||substr(\"Agency Start Date\",4,2)")
_START = (f"CASE WHEN \"Agency Start Date\" ~ '^\\d\\d/\\d\\d/\\d{{4}}$' AND pg_input_is_valid({_ISO_START}, 'date') "
          f"THEN ({_ISO_START})::date END")
_PERSON = 'concat_ws(\'|\', "First Name", "Mid Init", "Last Name", "Agency Start Date")'


# The agency each Payroll Number carries, from the newest fiscal year that names it
# (the spelling with the most records that year). Built first: every table reads it.
PAYROLL_NUMBER_SQL = """
CREATE TEMP TABLE payroll_number_tmp ON COMMIT DROP AS
SELECT DISTINCT ON (num) num, agency, org_id
FROM (SELECT trim("Payroll Number") AS num, "Fiscal Year"::int AS fy,
             trim("Agency Name") AS agency, NULLIF(trim("wegov-org-id"), '') AS org_id, count(*) AS n
      FROM payrolldata
      WHERE "Fiscal Year" ~ '^\\d{4}$' AND NULLIF(trim("Agency Name"), '') IS NOT NULL
        AND NULLIF(trim("Payroll Number"), '') IS NOT NULL
      GROUP BY 1, 2, 3, 4) s
ORDER BY num, fy DESC, n DESC, agency
"""

# Joined only where the row's OWN name is blank: a named row is never renamed or
# re-mapped (an unmapped name stays unmapped). `d` is payrolldata.
_BY_NUMBER = ("LEFT JOIN payroll_number_tmp pn ON pn.num = trim(d.\"Payroll Number\") "
              "AND NULLIF(trim(d.\"Agency Name\"), '') IS NULL")
_ORG = "COALESCE(NULLIF(trim(d.\"wegov-org-id\"), ''), pn.org_id)"
_AGENCY = "COALESCE(NULLIF(trim(d.\"Agency Name\"), ''), pn.agency)"


def _num(col: str) -> str:
    return f"CASE WHEN pg_input_is_valid({col}, 'numeric') THEN {col}::numeric END"


FY_SQL = f"""
CREATE TABLE org_workforce_fy_new AS
WITH p AS (
    SELECT {_ORG} AS org_id, "Fiscal Year"::int AS fy, {_PERSON} AS pk, {_START} AS sd,
           upper(trim("Leave Status as of June 30")) AS st,
           {_num('"Regular Gross Paid"')} AS g, {_num('"Total OT Paid"')} AS ot, {_num('"Total Other Pay"')} AS oth,
           -- no name of its own: its org came from the payroll number, here or in the
           -- normalizer (dataset 68's `Agency Name~Payroll Number@Fiscal Year`)
           (NULLIF(trim(d."Agency Name"), '') IS NULL) AS bn
    FROM payrolldata d {_BY_NUMBER}
    WHERE {_ORG} IS NOT NULL AND "Fiscal Year" ~ '^\\d{{4}}$')
SELECT org_id, fy AS fiscal_year, count(*)::int AS records, count(DISTINCT pk)::int AS people,
       (count(DISTINCT pk) FILTER (WHERE sd BETWEEN make_date(fy - 1, 7, 1) AND make_date(fy, 6, 30)))::int AS starts,
       (count(DISTINCT pk) FILTER (WHERE st = 'CEASED'))::int AS ceased,
       round(sum(g), 2) AS gross, round(sum(ot), 2) AS ot, round(sum(oth), 2) AS other,
       (count(*) FILTER (WHERE bn))::int AS named_by_number, now() AS built_at
FROM p GROUP BY org_id, fy
"""

TITLES_SQL = f"""
CREATE TABLE org_workforce_titles_new AS
WITH newest AS (SELECT org_id, max(fiscal_year) AS fy FROM org_workforce_fy_new GROUP BY org_id),
p AS (
    SELECT {_ORG} AS org_id, n.fy, trim(d."Title Description") AS title, {_PERSON} AS pk,
           CASE WHEN d."Pay Basis" ILIKE 'per annum' THEN {_num('d."Base Salary"')} END AS annual,
           {_num('d."Regular Gross Paid"')} AS g
    FROM payrolldata d {_BY_NUMBER} JOIN newest n ON n.org_id = {_ORG} AND d."Fiscal Year" = n.fy::text),
t AS (
    SELECT org_id, fy AS fiscal_year, title, count(DISTINCT pk)::int AS people,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY annual) AS median_annual_base,
           count(annual)::int AS annual_records, round(sum(g), 2) AS gross
    FROM p WHERE title IS NOT NULL AND title <> '' GROUP BY org_id, fy, title),
r AS (SELECT t.*, row_number() OVER (PARTITION BY org_id ORDER BY people DESC, title) AS rank FROM t)
SELECT org_id, fiscal_year, rank::int, title, people, round(median_annual_base::numeric, 2) AS median_annual_base,
       annual_records, gross
FROM r WHERE rank <= 25
"""

CL_SQL = """
CREATE TABLE org_workforce_cl_new AS
SELECT "wegov-org-id" AS org_id, "CALENDAR YEAR"::int AS calendar_year, count(*)::int AS people
FROM civillist
WHERE "wegov-org-id" IS NOT NULL AND "wegov-org-id" <> '' AND "CALENDAR YEAR" ~ '^\\d{4}$'
GROUP BY 1, 2
"""

# ONE scan of payrolldata for both Finances tables: the rows the two aggregations
# need, normalised once. A temp table, dropped with the transaction (a dry run or a
# refused swap rolls it away like everything else).
PAYROLL_BASE_SQL = f"""
CREATE TEMP TABLE payroll_base_tmp ON COMMIT DROP AS
SELECT "Fiscal Year"::int AS fy,
       {_ORG} AS org_id,
       {_AGENCY} AS agency,
       COALESCE('org:' || {_ORG}, 'agency:' || upper(coalesce({_AGENCY}, ''))) AS ident,
       (NULLIF(trim(d."Agency Name"), '') IS NULL AND {_AGENCY} IS NOT NULL) AS by_number,
       NULLIF(trim("Title Description"), '') AS title,
       {_PERSON} AS pk,
       {_num('"Regular Gross Paid"')} AS reg, {_num('"Total OT Paid"')} AS ot, {_num('"Total Other Pay"')} AS oth,
       CASE WHEN "Pay Basis" ILIKE 'per annum' THEN {_num('"Base Salary"')} END AS annual
FROM payrolldata d {_BY_NUMBER}
WHERE "Fiscal Year" ~ '^\\d{{4}}$'
"""

# Money columns shared by both tables. `total_pay` = regular + OT + other.
_PAY_COLS = """count(*)::int AS records, count(DISTINCT pk)::int AS people,
       round(coalesce(sum(reg), 0), 2) AS regular, round(coalesce(sum(ot), 0), 2) AS ot,
       round(coalesce(sum(oth), 0), 2) AS other,
       round(coalesce(sum(reg), 0) + coalesce(sum(ot), 0) + coalesce(sum(oth), 0), 2) AS total_pay,
       round(coalesce(sum(annual), 0), 2) AS annual_base_sum, count(annual)::int AS annual_base_count,
       (count(*) FILTER (WHERE by_number))::int AS named_by_number,
       now() AS built_at"""

# `mode()` is the spelling with the most records; `max(org_id)` is the one org id
# (an identity is either one org or one unmapped name, so there is only one).
PAYROLL_AGENCY_SQL = f"""
CREATE TABLE payroll_fy_agency_new AS
SELECT fy AS fiscal_year, max(org_id) AS org_id,
       mode() WITHIN GROUP (ORDER BY agency) AS agency_name,
       {_PAY_COLS}
FROM payroll_base_tmp GROUP BY fy, ident
"""

PAYROLL_TITLE_SQL = f"""
CREATE TABLE payroll_fy_title_new AS
SELECT fy AS fiscal_year, max(org_id) AS org_id,
       mode() WITHIN GROUP (ORDER BY agency) AS agency_name, title,
       {_PAY_COLS}
FROM payroll_base_tmp WHERE title IS NOT NULL GROUP BY fy, ident, title
"""


# Fiscal years in which NO row has an org or an agency name, comma-joined (NULL: none).
UNNAMED_YEARS_SQL = """
SELECT string_agg(fiscal_year::text, ', ' ORDER BY fiscal_year) FROM (
    SELECT fiscal_year FROM payroll_fy_agency_new GROUP BY fiscal_year
    HAVING bool_and(org_id IS NULL AND agency_name IS NULL)) y
"""


class _Rollback(Exception):
    """Leave the transaction, undoing every statement in it (Postgres DDL is transactional)."""
    def __init__(self, result: dict):
        self.result = result


async def build(conn, apply: bool = False) -> dict:
    """Build the three tables and swap them in, in ONE transaction: a dry run, a
    refused build or an error rolls it all back, so nothing is touched unless
    `apply` and every check passes (CLAUDE.md: dry runs touch nothing)."""
    for dep in ("payrolldata", "civillist"):
        if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{dep}"):
            return {"status": "fail", "error": f"{dep} is missing"}
    try:
        async with conn.transaction():
            # LOCAL: the hook's connection is shared with the other hooks.
            await conn.execute("SET LOCAL statement_timeout = 0")
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}_new")
            for sql in (PAYROLL_NUMBER_SQL, FY_SQL, TITLES_SQL, CL_SQL, PAYROLL_BASE_SQL,
                        PAYROLL_AGENCY_SQL, PAYROLL_TITLE_SQL):
                await conn.execute(sql)
            counts = {t: await conn.fetchval(f"SELECT count(*) FROM {t}_new") for t in TABLES}
            orgs = await conn.fetchval("SELECT count(DISTINCT org_id) FROM org_workforce_fy_new")
            # A job that builds nothing must fail, never swap an empty table in (CLAUDE.md).
            empty = [t for t, n in counts.items() if not n]
            if empty:
                raise _Rollback({"status": "fail", "error": f"built 0 rows: {', '.join(empty)}", "rows": counts})
            # A year whose every row lost its agency is one blank row holding the whole
            # payroll (FY2026, 2026-11-30): refuse it rather than publish it.
            blank = await conn.fetchval(UNNAMED_YEARS_SQL)
            if blank:
                raise _Rollback({"status": "fail", "rows": counts,
                                 "error": f"no agency named in fiscal year(s) {blank}: payroll numbers unknown"})
            for t in TABLES:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{t}"):
                    live = await conn.fetchval(f"SELECT count(*) FROM {t}")
                    if live and counts[t] < live * 0.5:
                        raise _Rollback({"status": "fail", "rows": counts,
                                         "error": f"refusing swap: {t} {counts[t]} vs {live} live"})
            if not apply:
                raise _Rollback({"status": "dry-run", "rows": counts, "orgs": orgs})
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}")
                await conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
            # No GRANT: the schema's default privileges give databook_mcp SELECT on
            # every table the api or postgres creates (split-postgres-roles-phase2.sh).
    except _Rollback as r:
        return r.result
    for t in TABLES:
        await conn.execute(f"ANALYZE {t}")
    return {"status": "ok", "rows": counts, "orgs": orgs}


async def rebuild_org_workforce_hook(conn):
    res = await build(conn, apply=True)
    print(f"[org workforce] {res['status']}: {res.get('rows')} over {res.get('orgs', 0)} orgs")
    if res["status"] == "fail":
        raise RuntimeError(f"org workforce build failed: {res.get('error')}")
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
    print(f"rows   : {res.get('rows')}  orgs: {res.get('orgs')}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
