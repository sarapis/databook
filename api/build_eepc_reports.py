"""Load the EEPC's index of its reports into `eepc_report` and fetch their PDFs
(modules/eepcreports; owner 2026-10-29, phase 1 of the EEPC audits plan).

1. Fetch the EEPC's own index (nyc.gov/assets/eepc/data/reports.json); hashed and archived,
   one `pages` provenance record per run, like every City fetch.
2. Resolve each report's agency to an org: the register's exact name, else the Civil List
   code, else api/seed/eepc_agency_codes.csv (modules/eepcreports: why name first).
   Unresolved rows are kept and counted.
3. Fetch each nyc.gov PDF (named User-Agent, one at a time) and archive its exact bytes. A PDF
   fetched in the last REFETCH_DAYS is not fetched again. Publications Portal records are not
   fetched (403 to scripts): status 'portal'.
4. Compare each file's SHA-256 with Symbiosis Lab's collection, where it lists the file
   (best effort: the run never depends on that site).

The text is read afterwards by the pdf-ocr job (read_pdf_text.py eepc). Dry run by default:
fetches the index and up to --limit PDFs and reports; writes nothing, archives nothing.
A run that parses no report, or (with --apply) holds no fetched PDF, exits non-zero.

    docker compose run --rm --no-deps -T api python build_eepc_reports.py </dev/null
    docker compose run --rm --no-deps -T api python build_eepc_reports.py --apply </dev/null

Guarded by test_eepc_reports.py.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, eepcreports, pagelog
except ImportError:                                  # pragma: no cover
    import dbcreds, eepcreports, pagelog  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None

HAND_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "eepc_agency_codes.csv")
REFETCH_DAYS = 28
PAUSE_S = 0.5                                        # one request at a time, spaced: nyc.gov is the City's

# Each Civil List code with exactly ONE org: a code on two orgs resolves nothing.
CODES_SQL = """SELECT code, min(org) AS org FROM (
    SELECT DISTINCT ltrim(trim("AGENCY CODE"::text), '0') AS code, nullif(trim("wegov-org-id"::text), '') AS org
    FROM civillist) c WHERE org IS NOT NULL GROUP BY code HAVING count(DISTINCT org) = 1"""
NAMES_SQL = "SELECT id::text AS org, name FROM wegov_orgs WHERE retired_at IS NULL"


def hand_list(path: str | None = None) -> dict:
    with open(path or HAND_PATH, encoding="utf-8") as fh:
        return {eepcreports.code(r["agency_code"]): r["org_id"].strip() for r in csv.DictReader(fh)}


async def _get(client, url: str):
    try:
        r = await client.get(url, headers={"User-Agent": eepcreports.UA}, timeout=90, follow_redirects=True)
        return r.status_code, r.content
    except Exception as e:  # noqa: BLE001 - one failed fetch never stops the run
        print(f"[eepc] {url}: {type(e).__name__}")
        return None, b""


async def build(conn, apply: bool = False, limit: int | None = None) -> dict:
    import httpx
    log = pagelog.PageLog(eepcreports.INDEX_URL, kind="eepc-reports", archive=apply)
    stats = {"index_rows": 0, "reports": 0, "fetched": 0, "unchanged": 0, "missing": 0, "not_pdf": 0,
             "portal": 0, "moss_listed": 0, "moss_match": 0, "moss_differ": 0}
    async with httpx.AsyncClient() as client:
        status, body = await _get(client, eepcreports.INDEX_URL)
        if status != 200:
            return {"status": "fail", "error": f"the EEPC index answered {status}"}
        try:
            index = json.loads(body)
        except ValueError:
            return {"status": "fail", "error": "the EEPC index is not JSON (has it moved?)"}
        await log.add_async(eepcreports.INDEX_URL, body, label="EEPC reports index")
        rows = eepcreports.parse(index if isinstance(index, list) else [])
        stats["index_rows"], stats["reports"] = len(index) if isinstance(index, list) else 0, len(rows)
        if not rows:
            return {"status": "fail", "stats": stats, "error": "the EEPC index parsed to no report"}

        by_code = {r["code"]: r["org"] for r in await conn.fetch(CODES_SQL)}
        by_name = {}
        for r in await conn.fetch(NAMES_SQL):
            by_name.setdefault(eepcreports.norm_name(r["name"]), set()).add(r["org"])
        by_name = {k: next(iter(v)) for k, v in by_name.items() if len(v) == 1}
        resolved = eepcreports.resolve(rows, by_code, by_name, hand_list())

        moss = {}
        status, mbody = await _get(client, eepcreports.COLLECTION_URL)
        if status == 200:
            try:
                for d in json.loads(mbody).get("documents", []):
                    if d.get("source_url") and (d.get("file") or {}).get("sha256"):
                        moss[eepcreports.source_key(d["source_url"])] = d["file"]["sha256"]
            except ValueError:
                pass

        have = {}
        if await conn.fetchval("SELECT to_regclass('public.eepc_report') IS NOT NULL"):
            have = {r["link"]: dict(r) for r in await conn.fetch(
                f"""SELECT DISTINCT ON (link) link, status, sha256, bytes, fetched_at,
                    fetched_at > now() - interval '{REFETCH_DAYS} days' AS fresh
                    FROM eepc_report ORDER BY link, fetched_at DESC NULLS LAST""")}
        got, tried = {}, 0
        for r in rows:
            link = r["link"]
            if r["host"] != "nyc.gov":
                r.update(status="portal", sha256=None, bytes=None, fetched_at=None)
                stats["portal"] += 1
                continue
            if link not in got:
                prev = have.get(link)
                if prev and prev["status"] == "ok" and prev["fresh"]:
                    got[link] = ("ok", prev["sha256"], prev["bytes"], prev["fetched_at"])
                    stats["unchanged"] += 1
                elif limit is not None and tried >= limit:
                    got[link] = ((prev or {}).get("status") or "missing", (prev or {}).get("sha256"),
                                 (prev or {}).get("bytes"), (prev or {}).get("fetched_at"))
                else:
                    tried += 1
                    code_, pdf = await _get(client, link)
                    await asyncio.sleep(PAUSE_S)
                    if code_ != 200:
                        got[link] = ("missing", None, None, None)
                        stats["missing"] += 1
                    elif not eepcreports.is_pdf(pdf):
                        got[link] = ("not-pdf", None, None, None)
                        stats["not_pdf"] += 1
                    else:
                        page = await log.add_async(link, pdf, label=r["name"][:80])    # archives only with --apply
                        got[link] = ("ok", page["response_sha256"], len(pdf), "now")
                        stats["fetched"] += 1
            st, sha, size, at = got[link]
            r.update(status=st, sha256=sha, bytes=size, fetched_at=at)
            m = moss.get(eepcreports.source_key(link))
            r["moss_sha256"] = m
            if m and sha:
                stats["moss_listed"] += 1
                stats["moss_match" if m == sha else "moss_differ"] += 1

    with_pdf = sum(1 for r in rows if r["status"] == "ok")
    stats["with_pdf"] = with_pdf
    res = {"stats": stats, "resolved": resolved}
    if apply:
        await conn.execute(eepcreports.DDL)
        async with conn.transaction():
            for r in rows:
                await conn.execute("""
                    INSERT INTO eepc_report (report_key, agency_code, agency_name, org_id, resolved_by, report_type,
                        subject, report_year, period_start, period_end, name, link, host, status, sha256, bytes,
                        moss_sha256, fetched_at, last_seen)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,
                        CASE WHEN $18::text = 'now' THEN now() ELSE $18::text::timestamptz END, now())
                    ON CONFLICT (report_key) DO UPDATE SET agency_name = EXCLUDED.agency_name, org_id = EXCLUDED.org_id,
                        resolved_by = EXCLUDED.resolved_by, report_type = EXCLUDED.report_type, subject = EXCLUDED.subject,
                        report_year = EXCLUDED.report_year, period_start = EXCLUDED.period_start,
                        period_end = EXCLUDED.period_end, name = EXCLUDED.name, host = EXCLUDED.host,
                        status = EXCLUDED.status, sha256 = EXCLUDED.sha256, bytes = EXCLUDED.bytes,
                        moss_sha256 = EXCLUDED.moss_sha256, fetched_at = EXCLUDED.fetched_at, last_seen = now()""",
                    r["report_key"], r["agency_code"], r["agency_name"], r["org_id"], r["resolved_by"], r["report_type"],
                    r["subject"], r["report_year"], r["period_start"], r["period_end"], r["name"], r["link"], r["host"],
                    r["status"], r["sha256"], r["bytes"], r["moss_sha256"],
                    None if r["fetched_at"] is None else str(r["fetched_at"]))
        if not with_pdf:
            return {"status": "fail", **res, "error": "no report has its PDF"}
        await log.record(conn, "eepc_report", status="success", rows=len(rows))
    return {"status": "ok" if apply else "dry-run", **res}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write eepc_report and archive the files (default: dry run)")
    ap.add_argument("--limit", type=int, help="fetch at most this many PDFs (a dry run defaults to 5)")
    args = ap.parse_args()
    limit = args.limit if args.limit is not None else (None if args.apply else 5)
    cfg = getattr(Config, "db", {}) if Config else {}
    import asyncpg
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply, limit=limit)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:9s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
