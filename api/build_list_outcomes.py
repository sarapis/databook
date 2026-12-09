"""Build `list_certification` and `list_terminated`: what became of the City's eligible lists.

docs/TITLE-EXPLORER-PLAN.md step 10 (question A17: how many on a list were reached,
and how long a list lasts). Groundwork: no page reads these yet.

Two NYC Open Data datasets, both one row per NAMED candidate:
- Civil Service List Certification (a9md-ynri): 6,787,744 rows on 2026-10-21, one per
  candidate per certification. A certification is DCAS sending an agency names from
  a list to fill vacancies (`cert_issue_no`), 27,149 of them since 2007-11-07.
- Civil Service List (Terminated) (qu8g-sxqf): 714,948 rows, one per candidate on a
  list that has ended.

⚠ AGGREGATES ONLY, NEVER NAMES. Each is fetched as ONE SoQL summary, as
build_time_to_list fetches the lists, so no candidate's name reaches Databook's
database: certification x exam x title x agency (38,846 rows), and list x agency x
established x terminated (2,145 rows). Each fetch is hashed (modules/provenance)
and archived (modules/rawarchive) like every City fetch, and recorded against its
table. A summary that comes back at the 50,000-row page limit was cut: the build
fails rather than store part of it.

Tables:
- `list_certification`: cert_issue_no, exam_key (padded to 4, the exam pages' key),
  title_code (padded to 5), agency_code, org_id, requested, certified, expires,
  no_certified, no_requested, no_vacancies (the certification's own figures, the
  same on each of its rows at source), provisional_replacement (Y: the vacancies are
  held by provisionals), names (candidate rows at source for this title and agency),
  reached (the highest list number it certified: how far down the list it went).
- `list_terminated`: exam_key, title_code, agency_code, org_id, established,
  terminated, names.

`org_id`: the agency code through the Civil List's own codes (one org per code), as
build_provisionals resolves them; a code that maps to no single org stays NULL.

Weekly, by hand until its cron is added:
`docker compose run --rm --no-deps -T api python build_list_outcomes.py --apply </dev/null`.
Guarded by test_list_outcomes.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, examschedule, provenance, rawarchive
except ImportError:                                  # pragma: no cover
    import dbcreds, examschedule, provenance, rawarchive  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None

LIMIT = 50000
BASE = "https://data.cityofnewyork.us/resource/{id}.json?"
UA = "Databook (databook.nyc; sarapis.org) list-outcomes"

QUERIES = {
    "list_certification": ("a9md-ynri", {
        "$select": ("cert_issue_no,exam_no,list_title_code,list_agency_code,"
                    "min(request_date) as requested,min(cert_date) as certified,"
                    "max(cert_expiration_date) as expires,max(no_certified) as no_certified,"
                    "max(no_requested) as no_requested,max(no_vacancies) as no_vacancies,"
                    "max(provisional_replacement) as provisional_replacement,count(*) as names,"
                    # The highest list number this certification sent (2026-10-27): how far
                    # down the list it reached. A rank, still an aggregate: no name is read.
                    "max(list_no) as reached"),
        "$group": "cert_issue_no,exam_no,list_title_code,list_agency_code",
        "$order": "cert_issue_no,exam_no,list_title_code,list_agency_code",
    }),
    "list_terminated": ("qu8g-sxqf", {
        "$select": ("exam_no,list_title_code,list_agency_code,established_date,termination_date,"
                    "count(*) as names"),
        "$group": "exam_no,list_title_code,list_agency_code,established_date,termination_date",
        "$order": "exam_no,list_title_code,list_agency_code,established_date,termination_date",
    }),
}


def url_for(table: str) -> str:
    dataset, q = QUERIES[table]
    return BASE.format(id=dataset) + urllib.parse.urlencode({**q, "$limit": LIMIT}, safe="(),*$",
                                                            quote_via=urllib.parse.quote)


def fetch(table: str) -> tuple[list[dict], dict]:
    """(rows, provenance digest + raw body) of one summary. Raises on an empty answer
    or one at the page limit (cut)."""
    url = url_for(table)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        body = resp.read()
    src = provenance.digest(body, url)
    rows = json.loads(body)
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"{table}: an empty or unreadable summary")
    if len(rows) >= LIMIT:
        raise RuntimeError(f"{table}: {len(rows)} rows, the summary was cut at the page limit")
    return rows, {**src, "body": body}


def _date(v):
    s = (v or "")[:10]
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _int(v):
    try:
        return int(float(v)) if v not in (None, "") else None
    except ValueError:
        return None


def _number(v):
    """A list number as the source prints it: a NUMBER with fractions (ties are split, 1.100,
    0.500; FOLLOWING-PLAN §5.3, measured 2026-11-08). `_int` truncated it."""
    try:
        return round(float(v), 3) if v not in (None, "") else None
    except ValueError:
        return None


def _code(v):
    c = (v or "").strip().upper()
    return c.rjust(5, "0") if c else None


def _agency(v):
    c = (v or "").strip()
    return c.lstrip("0") or ("0" if c else None)


def certification_rows(rows: list[dict]) -> list[dict]:
    return [{"cert_issue_no": (r.get("cert_issue_no") or "").strip() or None,
             "exam_key": examschedule.exam_key(r.get("exam_no")) or None,
             "title_code": _code(r.get("list_title_code")), "agency_code": _agency(r.get("list_agency_code")),
             "requested": _date(r.get("requested")), "certified": _date(r.get("certified")),
             "expires": _date(r.get("expires")), "no_certified": _int(r.get("no_certified")),
             "no_requested": _int(r.get("no_requested")), "no_vacancies": _int(r.get("no_vacancies")),
             "provisional_replacement": {"Y": True, "N": False}.get((r.get("provisional_replacement") or "").strip().upper()),
             "names": _int(r.get("names")), "reached": _number(r.get("reached"))} for r in rows]


def terminated_rows(rows: list[dict]) -> list[dict]:
    return [{"exam_key": examschedule.exam_key(r.get("exam_no")) or None,
             "title_code": _code(r.get("list_title_code")), "agency_code": _agency(r.get("list_agency_code")),
             "established": _date(r.get("established_date")), "terminated": _date(r.get("termination_date")),
             "names": _int(r.get("names"))} for r in rows]


COLS = {
    "list_certification": ("cert_issue_no", "exam_key", "title_code", "agency_code", "requested", "certified",
                           "expires", "no_certified", "no_requested", "no_vacancies", "provisional_replacement",
                           "names", "reached"),
    "list_terminated": ("exam_key", "title_code", "agency_code", "established", "terminated", "names"),
}
DDL = {
    "list_certification": """CREATE TABLE list_certification_new (
        cert_issue_no text, exam_key text, title_code text, agency_code text, org_id text,
        requested date, certified date, expires date, no_certified int, no_requested int, no_vacancies int,
        provisional_replacement boolean, names int, reached numeric, built_at timestamptz NOT NULL DEFAULT now())""",
    "list_terminated": """CREATE TABLE list_terminated_new (
        exam_key text, title_code text, agency_code text, org_id text, established date, terminated date,
        names int, built_at timestamptz NOT NULL DEFAULT now())""",
}
# The Civil List's own agency codes, one org per code (build_provisionals' rule).
ORG_SQL = """
WITH codes AS MATERIALIZED (
    SELECT ltrim("AGENCY CODE", '0') AS code, min("wegov-org-id") AS org_id FROM civillist
    WHERE "wegov-org-id" IS NOT NULL AND "wegov-org-id" <> '' AND "AGENCY CODE" IS NOT NULL
    GROUP BY 1 HAVING count(DISTINCT "wegov-org-id") = 1)
UPDATE {t}_new n SET org_id = c.org_id FROM codes c WHERE c.code = n.agency_code
"""


class _Rollback(Exception):
    def __init__(self, result):
        self.result = result


async def build(conn, apply: bool = False, fetched=None) -> dict:
    """Fetch both summaries, write `*_new`, resolve orgs and swap, in ONE transaction:
    a dry run, a refused build or an error rolls it all back (CLAUDE.md)."""
    if fetched is None:
        fetched = {t: await asyncio.to_thread(fetch, t) for t in QUERIES}
    shaped = {"list_certification": certification_rows(fetched["list_certification"][0]),
              "list_terminated": terminated_rows(fetched["list_terminated"][0])}
    res = {"rows": {t: len(r) for t, r in shaped.items()},
           "certifications": len({r["cert_issue_no"] for r in shaped["list_certification"]}),
           "source_names": {t: sum(r["names"] or 0 for r in rs) for t, rs in shaped.items()}}
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL statement_timeout = 0")
            for t, rows in shaped.items():
                await conn.execute(f"DROP TABLE IF EXISTS {t}_new")
                await conn.execute(DDL[t])
                await conn.copy_records_to_table(f"{t}_new", columns=list(COLS[t]),
                                                 records=[tuple(r[c] for c in COLS[t]) for r in rows])
                await conn.execute(ORG_SQL.format(t=t))
            res["with_org"] = {t: await conn.fetchval(f"SELECT count(*) FROM {t}_new WHERE org_id IS NOT NULL")
                               for t in shaped}
            empty = [t for t, n in res["rows"].items() if not n]
            if empty:
                raise _Rollback({"status": "fail", "error": f"built 0 rows: {', '.join(empty)}", **res})
            for t in shaped:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"public.{t}"):
                    live = await conn.fetchval(f"SELECT count(*) FROM {t}")
                    if live and res["rows"][t] < live * 0.5:
                        raise _Rollback({"status": "fail", "error": f"refusing swap: {t} {res['rows'][t]} vs {live} live", **res})
            if not apply:
                raise _Rollback({"status": "dry-run", **res})
            for t in shaped:
                await conn.execute(f"DROP TABLE IF EXISTS {t}")
                await conn.execute(f"ALTER TABLE {t}_new RENAME TO {t}")
            # No GRANT: the schema's default privileges give databook_mcp SELECT on
            # every table the api or postgres creates (split-postgres-roles-phase2.sh).
    except _Rollback as r:
        out = r.result
    else:
        out = {"status": "ok", **res}
    # With --apply every City fetch is archived and recorded, whatever became of the
    # build (a failed load is evidence too). A dry run touches nothing, R2 included.
    for t, (rows, src) in fetched.items():
        body = src.pop("body", None)
        if not apply:
            continue
        if body is not None and rawarchive.configured():
            await rawarchive.archive_async(body, src["sha256"], table=t, source_url=src["url"])
        await provenance.record(conn, t, {"source": src, "status": "success" if out["status"] == "ok" else "fail",
                                          "rows": len(rows)})
    return out


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="swap the new tables in (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    import asyncpg
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:15s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
