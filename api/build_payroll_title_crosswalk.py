"""Payroll by title: a payroll title STRING -> civil-service title code crosswalk, per agency.

WHERE-I-WORK-PLAN §6 step 4 (§3.1 "Measured problems"). NYC Open Data's Citywide Payroll
(`payrolldata`, k397-673e) has no title code, only a title string, and its strings are not
the Civil List's. The rules, and why none of them guesses, are in modules/payrolltitles.py;
this file gathers their evidence and writes two tables, for the NEWEST payroll fiscal year
against the NEWEST Civil List year:

- `payroll_title_crosswalk`: one row per (payroll title string, org): its people, records and
  total pay, the people matched to the Civil List and the share holding the top code, the
  candidate `title_code`, `method`, `status` (confirmed | review | unmatched) and `reason`.
  ⚠ A REVIEW STATE, NOT A QUEUE. `classification_review_candidate` (modules/classificationcases)
  is the Digital Services queues' table: its kinds are pinned, each with ONE writer of its
  decision into a curated seed. A payroll kind there would show in neither queue and could land
  nowhere, so the review cases live here, `status = 'review'`, until a queue is built for them.
- `payroll_title_pay`: per (title code, org) and per title code City-wide (`citywide`), over
  CONFIRMED rows only: people, records, the median annual base salary (`per Annum` rows),
  Regular Gross Paid, Total OT Paid, Total Other Pay and their sum, the number of strings
  mapped, and the coverage: the title's Civil List people (`cl_people`) and how many of them
  were found on a payroll row confirmed to that title (`cl_covered`). Read by
  routers/title_payroll.py (GET /get/titles/{code}/payroll).

The org of a payroll row is build_org_workforce's: its own `wegov-org-id`, else the org its
Payroll Number carries (FY2026 was published with no agency name, #1480/#1487).

Dry run by default: everything is built in ONE transaction and rolled back, so a dry run
touches nothing (CLAUDE.md); `--apply` swaps both tables in. A build that confirms no row
fails, and one confirming under half the live table's rows is refused. `--show CODE[@ORG]`
prints what the endpoint would return from the tables just built (repeatable).

    docker compose run --rm --no-deps -T api python build_payroll_title_crosswalk.py [--apply] </dev/null

Registered on payrolldata and civillist in data_scheduler.POST_INGEST_HOOKS, after the
workforce build. Indexes: data_scheduler.TABLE_INDEXES. Guarded by test_payroll_title_crosswalk.py.
"""
import argparse
import asyncio
import json
from decimal import Decimal
import os
import sys

import asyncpg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))

try:
    from modules import dbcreds
except ImportError:                                  # pragma: no cover
    import dbcreds
try:
    from config import Config
except ImportError:
    Config = None
# The real rules in both worlds (conftest replaces `modules` with a MagicMock).
import payrolltitles as pt  # noqa: E402
from build_org_workforce import PAYROLL_NUMBER_SQL, _BY_NUMBER, _ORG, _PERSON, _num  # noqa: E402

CROSSWALK, PAY = pt.CROSSWALK_TABLE, pt.PAY_TABLE
TABLES = (CROSSWALK, PAY)

FY_SQL = """SELECT max("Fiscal Year"::int) FROM payrolldata WHERE "Fiscal Year" ~ '^\\d{4}$'"""
CL_YEAR_SQL = """SELECT max("CALENDAR YEAR") FROM civillist WHERE "CALENDAR YEAR" ~ '^\\d{4}$'"""

# A person's name as BOTH sources can spell it: the Civil List publishes "F M LASTNAME"
# (first initial, middle initial or a space, then the last name), payroll the three fields.
_PAY_NAME = ("upper(left(trim(d.\"First Name\"), 1)) || '|' || upper(left(trim(coalesce(d.\"Mid Init\", '')), 1)) "
             "|| '|' || regexp_replace(upper(trim(d.\"Last Name\")), '\\s+', ' ', 'g')")
_CL_NAME = ("substr(\"EMPLOYEE NAME\", 1, 1) || '|' || trim(substr(\"EMPLOYEE NAME\", 3, 1)) || '|' "
            "|| regexp_replace(upper(trim(substr(\"EMPLOYEE NAME\", 5))), '\\s+', ' ', 'g')")
# The agency's own code on both sides: payroll's Payroll Number is the Civil List's AGENCY CODE
# (149 of 151 codes agree, 2026-12-02), compared without leading zeros.
_PAY_AG = "ltrim(trim(d.\"Payroll Number\"), '0')"
_CL_AG = "ltrim(trim(\"AGENCY CODE\"), '0')"


def pay_sql(fy: int) -> str:
    """The newest fiscal year's payroll rows, normalised once (a temp table)."""
    return f"""
CREATE TEMP TABLE ptx_pay ON COMMIT DROP AS
SELECT {_ORG} AS org_id, {_PAY_AG} AS ag,
       regexp_replace(upper(trim(d."Title Description")), '\\s+', ' ', 'g') AS title,
       {_PERSON} AS pk, {_PAY_NAME} AS nk,
       CASE WHEN d."Pay Basis" ILIKE 'per annum' THEN {_num('d."Base Salary"')} END AS annual,
       {_num('d."Regular Gross Paid"')} AS reg, {_num('d."Total OT Paid"')} AS ot,
       {_num('d."Total Other Pay"')} AS oth
FROM payrolldata d {_BY_NUMBER}
WHERE d."Fiscal Year" = '{int(fy)}' AND {_ORG} IS NOT NULL
  AND NULLIF(trim(d."Title Description"), '') IS NOT NULL
"""


def cl_sql(cl_year: int) -> str:
    """The newest Civil List year: one row per person (`named` when the name has its usual shape)."""
    return f"""
CREATE TEMP TABLE ptx_cl ON COMMIT DROP AS
SELECT {_CL_AG} AS ag, NULLIF(trim("wegov-org-id"), '') AS org_id, upper(trim("TITLE CODE")) AS code,
       {_CL_NAME} AS nk, ("EMPLOYEE NAME" ~ '^[A-Z ] [A-Z ] \\S') AS named
FROM civillist WHERE "CALENDAR YEAR" = '{int(cl_year)}' AND NULLIF(trim("TITLE CODE"), '') IS NOT NULL
"""


# ⚠ THE SAME PEOPLE, and only where a name is UNIQUE on BOTH sides within the agency: two
# "J SMITH"s on the Civil List, or two payroll people (different start dates) under one name,
# are evidence of nothing and are left out, never matched to the first one found.
MATCH_SQL = """
CREATE TEMP TABLE ptx_match ON COMMIT DROP AS
WITH clu AS (SELECT ag, nk, min(code) AS code FROM ptx_cl WHERE named GROUP BY ag, nk HAVING count(*) = 1),
     pu AS (SELECT ag, nk FROM ptx_pay GROUP BY ag, nk HAVING count(DISTINCT pk) = 1)
SELECT pu.ag, pu.nk, clu.code FROM pu JOIN clu USING (ag, nk)
"""

EVIDENCE_SQL = """
SELECT title, org_id, count(DISTINCT pk)::int AS people, count(*)::int AS records,
       round(coalesce(sum(reg), 0) + coalesce(sum(ot), 0) + coalesce(sum(oth), 0), 2) AS total_pay
FROM ptx_pay GROUP BY title, org_id
"""

CODES_SQL = """
SELECT p.title, p.org_id, m.code, count(DISTINCT p.pk)::int AS n
FROM ptx_pay p JOIN ptx_match m USING (ag, nk) GROUP BY 1, 2, 3
"""

DESCS_SQL_TMPL = """
SELECT DISTINCT upper(trim("TITLE CODE")) AS code, "wegov-service-title-desc" AS d
FROM civillist WHERE "CALENDAR YEAR" = '{y}' AND NULLIF(trim("wegov-service-title-desc"), '') IS NOT NULL
"""

CROSSWALK_DDL = f"""
CREATE TABLE {CROSSWALK}_new (
    fiscal_year int, cl_year int, title text, org_id text,
    people int, records int, total_pay numeric, matched int, share numeric,
    title_code text, method text, status text, reason text, built_at timestamptz DEFAULT now())
"""
CROSSWALK_COLS = ("fiscal_year", "cl_year", "title", "org_id", "people", "records", "total_pay",
                  "matched", "share", "title_code", "method", "status", "reason")


def pay_rollup_sql(fy: int, cl_year: int) -> str:
    """Figures per title code and org, and City-wide (`citywide`), over CONFIRMED rows only."""
    return f"""
CREATE TABLE {PAY}_new AS
WITH x AS (SELECT title, org_id, title_code FROM {CROSSWALK}_new WHERE status = '{pt.CONFIRMED}'),
p AS (SELECT x.title_code, p.org_id, p.org_id || '|' || p.pk AS opk, p.title,
             p.annual, p.reg, p.ot, p.oth
      FROM ptx_pay p JOIN x USING (title, org_id)),
pay AS (
    SELECT title_code, org_id, (grouping(org_id) = 1) AS citywide,
           count(DISTINCT opk)::int AS people, count(*)::int AS records, count(annual)::int AS annual_records,
           round((percentile_cont(0.5) WITHIN GROUP (ORDER BY annual))::numeric, 2) AS median_annual_base,
           round(coalesce(sum(reg), 0), 2) AS regular, round(coalesce(sum(ot), 0), 2) AS overtime,
           round(coalesce(sum(oth), 0), 2) AS other,
           round(coalesce(sum(reg), 0) + coalesce(sum(ot), 0) + coalesce(sum(oth), 0), 2) AS total_pay,
           count(DISTINCT title)::int AS strings
    FROM p GROUP BY GROUPING SETS ((title_code, org_id), (title_code))),
-- A Civil List person is COVERED when their (unique) name is found on a payroll row whose
-- string is confirmed as the SAME title code.
keys AS (SELECT DISTINCT p.ag, p.nk, x.title_code
         FROM ptx_pay p JOIN ptx_match m USING (ag, nk) JOIN x ON x.title = p.title AND x.org_id = p.org_id),
cov AS (
    SELECT c.code AS title_code, c.org_id, (grouping(c.org_id) = 1) AS citywide,
           count(*)::int AS cl_people, count(k.nk)::int AS cl_covered
    FROM ptx_cl c LEFT JOIN keys k ON k.ag = c.ag AND k.nk = c.nk AND k.title_code = c.code
    WHERE c.code IN (SELECT title_code FROM x)
    GROUP BY GROUPING SETS ((c.code, c.org_id), (c.code)))
SELECT {int(fy)} AS fiscal_year, {int(cl_year)} AS cl_year, pay.*,
       coalesce(cov.cl_people, 0) AS cl_people, coalesce(cov.cl_covered, 0) AS cl_covered, now() AS built_at
FROM pay LEFT JOIN cov ON cov.title_code = pay.title_code AND cov.citywide = pay.citywide
                      AND cov.org_id IS NOT DISTINCT FROM pay.org_id
"""


SUMMARY_SQL = f"""
SELECT status, count(*)::int AS pairs, count(DISTINCT title)::int AS strings,
       sum(people)::int AS people, round(sum(total_pay)) AS total_pay
FROM {{t}} GROUP BY status ORDER BY status
"""



def evaluate(evidence, code_rows, descs):
    """The crosswalk rows (dicts) from the evidence queries' rows, by modules/payrolltitles."""
    idx = pt.TextIndex(descs)
    counts = {}
    for r in code_rows:
        counts.setdefault((r["title"], r["org_id"]), {})[r["code"]] = int(r["n"])
    text = {}
    out = []
    for e in evidence:
        key = (e["title"], e["org_id"])
        if e["title"] not in text:
            text[e["title"]] = idx.candidates(e["title"])
        method, codes = text[e["title"]]
        v = pt.decide(int(e["people"]), counts.get(key, {}), method, codes)
        out.append({"title": e["title"], "org_id": e["org_id"], "people": int(e["people"]),
                    "records": int(e["records"]), "total_pay": e["total_pay"], **v})
    return out


def _dec(x):
    return None if x is None else Decimal(str(round(float(x), 4)))


class _Rollback(Exception):
    """Leave the transaction, undoing every statement in it (Postgres DDL is transactional)."""
    def __init__(self, result: dict):
        self.result = result


def _parse_show(items):
    out = []
    for s in items or ():
        code, _, org = str(s).partition("@")
        out.append((code.strip().upper().rjust(5, "0"), org.strip() or None))
    return out


async def _shown(conn, show, suffix):
    res = {}
    for code, org in show:
        row = await conn.fetchrow(pt.pay_row_sql(PAY + suffix), code, org)
        rev = await conn.fetchval(pt.in_review_sql(CROSSWALK + suffix), code, org)
        res[f"{code}@{org or 'city'}"] = pt.figures(dict(row) if row else None, title_code=code,
                                                     org_id=org, in_review=rev)
    return res


async def build(conn, apply: bool = False, show=(), top: int = 0) -> dict:
    """Build both tables and swap them in, in ONE transaction: a dry run, a refused build or an
    error rolls it all back (CLAUDE.md: dry runs touch nothing)."""
    for dep in ("payrolldata", "civillist"):
        if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{dep}"):
            return {"status": "fail", "error": f"{dep} is missing"}
    show = _parse_show(show)
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL statement_timeout = 0")
            fy = await conn.fetchval(FY_SQL)
            cl_year = await conn.fetchval(CL_YEAR_SQL)
            if fy is None or cl_year is None:
                raise _Rollback({"status": "fail", "error": "no payroll fiscal year or Civil List year"})
            fy, cl_year = int(fy), int(cl_year)
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}_new")
            for sql in (PAYROLL_NUMBER_SQL, pay_sql(fy), cl_sql(cl_year), MATCH_SQL):
                await conn.execute(sql)
            evidence = [dict(r) for r in await conn.fetch(EVIDENCE_SQL)]
            code_rows = [dict(r) for r in await conn.fetch(CODES_SQL)]
            descs = [(r["code"], r["d"]) for r in await conn.fetch(DESCS_SQL_TMPL.format(y=int(cl_year)))]
            rows = evaluate(evidence, code_rows, descs)
            await conn.execute(CROSSWALK_DDL)
            await conn.copy_records_to_table(
                f"{CROSSWALK}_new", columns=list(CROSSWALK_COLS),
                records=[(fy, cl_year, r["title"], r["org_id"], r["people"], r["records"], r["total_pay"],
                          r["matched"], _dec(r["share"]), r["title_code"], r["method"], r["status"], r["reason"])
                         for r in rows])
            await conn.execute(pay_rollup_sql(fy, cl_year))
            summary = [dict(r) for r in await conn.fetch(SUMMARY_SQL.format(t=f"{CROSSWALK}_new"))]
            methods = {r["m"]: r["n"] for r in await conn.fetch(
                f"SELECT coalesce(method, '-') || ':' || status AS m, count(*)::int AS n "
                f"FROM {CROSSWALK}_new GROUP BY 1 ORDER BY 1")}
            confirmed = sum(1 for r in rows if r["status"] == pt.CONFIRMED)
            pay_rows = await conn.fetchval(f"SELECT count(*) FROM {PAY}_new")
            res = {"fiscal_year": fy, "cl_year": cl_year, "summary": summary, "methods": methods,
                   "rows": {CROSSWALK: len(rows), PAY: pay_rows}, "confirmed": confirmed}
            # The title codes the endpoint can answer City-wide, and the share of the newest Civil
            # List's people (every title) found on a confirmed payroll row of their own title.
            cov = await conn.fetchrow(
                f"SELECT count(*)::int AS codes, (count(*) FILTER (WHERE people >= {pt.MIN_CELL}))::int AS codes_with_figures, "
                f"sum(cl_covered)::int AS cl_covered, (SELECT count(*) FROM ptx_cl)::int AS cl_people, "
                f"(SELECT count(DISTINCT code) FROM ptx_cl)::int AS cl_codes FROM {PAY}_new WHERE citywide")
            res["coverage"] = dict(cov)
            if show:
                res["show"] = await _shown(conn, show, "_new")
            if top:
                res["top"] = {st: [dict(r) for r in await conn.fetch(
                    f"SELECT title, org_id, people, round(total_pay) AS total_pay, matched, title_code, "
                    f"method, reason FROM {CROSSWALK}_new WHERE status = $1 "
                    f"ORDER BY people DESC, title LIMIT {int(top)}", st)]
                    for st in (pt.REVIEW, pt.UNMATCHED)}
                res["review_reasons"] = {r["k"]: r["n"] for r in await conn.fetch(
                    f"SELECT split_part(reason, ':', 1) || ' / ' || coalesce(method, '-') AS k, "
                    f"count(*)::int AS n FROM {CROSSWALK}_new WHERE status = '{pt.REVIEW}' "
                    f"GROUP BY 1 ORDER BY 2 DESC LIMIT 20")}
            # A job that maps nothing must fail, never swap an empty crosswalk in (CLAUDE.md).
            if not confirmed or not pay_rows:
                raise _Rollback({**res, "status": "fail", "error": "confirmed 0 payroll title strings"})
            if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{CROSSWALK}"):
                live = await conn.fetchval(f"SELECT count(*) FROM {CROSSWALK} WHERE status = '{pt.CONFIRMED}'")
                if live and confirmed < live * 0.5:
                    raise _Rollback({**res, "status": "fail",
                                     "error": f"refusing swap: {confirmed} confirmed vs {live} live"})
            if not apply:
                raise _Rollback({**res, "status": "dry-run"})
            for t in TABLES:
                await conn.execute(f"DROP TABLE IF EXISTS {t}")
                await conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
    except _Rollback as r:
        return r.result
    # The declared indexes (data_scheduler.TABLE_INDEXES), the one place they live; imported
    # here, not at the top: data_scheduler imports this file for its post-ingest hook.
    import data_scheduler
    failed = []
    for t in TABLES:
        failed += await data_scheduler.recreate_table_indexes(conn, t)
    if failed:
        return {**res, "status": "fail", "error": f"indexes not created: {failed}"}
    return {**res, "status": "ok"}


async def rebuild_payroll_title_crosswalk_hook(conn):
    res = await build(conn, apply=True)
    print(f"[payroll titles] {res['status']}: {res.get('rows')} confirmed {res.get('confirmed')}")
    if res["status"] == "fail":
        raise RuntimeError(f"payroll title crosswalk failed: {res.get('error')}")
    return res


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new tables in (default: dry run)")
    ap.add_argument("--show", action="append", default=[], metavar="CODE[@ORG]",
                    help="print what GET /get/titles/{code}/payroll[?org=] would return")
    ap.add_argument("--top", type=int, default=0, metavar="N",
                    help="print the N largest review and unmatched strings (by people)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply, show=args.show, top=args.top)
    finally:
        await conn.close()
    print(json.dumps(res, indent=1, default=str))
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
