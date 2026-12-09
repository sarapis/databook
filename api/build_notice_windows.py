"""Fetch the Notices of Examination for exams that have a list but no window on DCAS's
schedule (modules/noticewindows; owner 2026-11-15). Step 1 of 2:

1. THIS (api image): read both list datasets' summaries (active vx8i-nprf, terminated
   qu8g-sxqf) and the schedule as DCAS published it (examschedule.SQL_OPEN_DATA), find
   each (exam, fiscal year) with a list and no window, fetch its notice, keep the exact
   bytes (hashed, archived: ONE `pages` provenance record per run, lists and notices
   together), and record it in `exam_window_notice`.
2. `read_pdf_text.py exam-windows` (pdf-ocr image): read each notice into pdf_text, parse
   its window by rule, and rebuild `examschedule_dcas`, which examschedule.SQL joins.

Then rebuild what reads the schedule: build_time_to_list.py, then build_title_rollups.py.

Dry run by default: fetches and reports, writes and archives nothing (CLAUDE.md: dry runs
touch nothing). A run that fetches no notice at all exits non-zero.

    docker compose run --rm --no-deps -T api python build_notice_windows.py </dev/null
    docker compose run --rm --no-deps -T api python build_notice_windows.py --apply </dev/null

Guarded by test_notice_windows.py.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, examnotices, examschedule, noticewindows, pagelog
except ImportError:                                  # pragma: no cover
    import dbcreds, examnotices, examschedule, noticewindows, pagelog  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None

# Each list dataset's summary: one row per (exam, dates, title, agency). Only the active
# lists carry a published date (a list published and not yet established).
_GROUP = "exam_no,established_date,{extra}list_title_code,list_agency_desc"
SOQL = ("https://data.cityofnewyork.us/resource/{id}.json?$select=" + _GROUP + ",count(*)%20as%20candidates"
        "&$group=" + _GROUP + "&$limit=50000")
LISTS = {"active": SOQL.format(id="vx8i-nprf", extra="published_date,"),
         "terminated": SOQL.format(id="qu8g-sxqf", extra="")}
PAUSE_S = 0.3                                       # between notices: one client, politely


async def _get(client, url: str) -> bytes | None:
    r = await client.get(url, headers={"User-Agent": noticewindows.UA}, timeout=120, follow_redirects=True)
    return r.content if r.status_code == 200 else None


async def build(conn, apply: bool = False) -> dict:
    import datetime as dt
    import httpx
    if not await conn.fetchval("SELECT to_regclass('public.examschedule') IS NOT NULL"):
        return {"status": "fail", "error": "examschedule is missing"}
    wins = examschedule.windows([dict(r) for r in await conn.fetch(examschedule.SQL_OPEN_DATA)])
    log = pagelog.PageLog("https://a856-exams.nyc.gov/OASysWeb/noe/", kind="exam-window-notices", archive=apply)
    lists = []
    async with httpx.AsyncClient() as client:
        for source, url in LISTS.items():
            body = await _get(client, url)
            rows = json.loads(body) if body else None
            if not isinstance(rows, list) or not rows or len(rows) >= 50000:
                return {"status": "fail", "error": f"{source} lists: empty, unreadable or truncated summary"}
            await log.add_async(url, body, label=f"{source} lists")
            lists += rows
        todo = noticewindows.targets(lists, wins, noe=examschedule.NOE)
        if apply:
            await conn.execute(noticewindows.DDL)
        stats = {"lists": len(lists), "targets": len(todo), "fetched": 0, "missing": 0, "kept": 0}
        # A notice already held (its bytes hashed and archived) stays `ok` when this run's fetch fails:
        # a timeout or a 5xx is not DCAS withdrawing it, and `missing` dropped its window from the next
        # rebuild (review 2026-11-20 L20).
        held = {(r["exam_key"], r["notice_year"]) for r in await conn.fetch(
            "SELECT exam_key, notice_year FROM exam_window_notice WHERE sha256 IS NOT NULL")} \
            if await conn.fetchval("SELECT to_regclass('public.exam_window_notice') IS NOT NULL") else set()
        by_year: dict[int, list[int]] = {}
        for t in todo:
            body = await _get(client, t["noe_url"])
            await asyncio.sleep(PAUSE_S)
            ok = body is not None and examnotices.is_pdf(body)
            by_year.setdefault(t["notice_year"], [0, 0])[0 if ok else 1] += 1
            sha, status = None, "ok"
            if ok:
                stats["fetched"] += 1
                sha = (await log.add_async(t["noe_url"], body, label=f"exam {t['exam_key']} ({t['notice_year']})"))["response_sha256"]
            elif (t["exam_key"], t["notice_year"]) in held:
                stats["kept"] += 1
            else:
                stats["missing"] += 1
                status = "missing"
            if apply:
                await conn.execute("""
                    INSERT INTO exam_window_notice (exam_key, notice_year, noe_url, status, sha256, fetched_at,
                        title_code, kind, list_established)
                    VALUES ($1, $2, $3, $4, $5, CASE WHEN $5::text IS NULL THEN NULL ELSE now() END, $6, $7, $8)
                    ON CONFLICT (exam_key, notice_year) DO UPDATE SET noe_url = EXCLUDED.noe_url,
                        status = EXCLUDED.status, sha256 = coalesce(EXCLUDED.sha256, exam_window_notice.sha256),
                        fetched_at = coalesce(EXCLUDED.fetched_at, exam_window_notice.fetched_at),
                        title_code = EXCLUDED.title_code, kind = EXCLUDED.kind,
                        list_established = EXCLUDED.list_established""",
                    t["exam_key"], t["notice_year"], t["noe_url"], status, sha,
                    t["title_code"], t["kind"], t["list_established"])
    stats["by_year"] = {y: {"fetched": v[0], "missing": v[1]} for y, v in sorted(by_year.items())}
    if apply:
        # An exam the schedule now carries is no longer a target: its notice window steps aside.
        keep = [(t["exam_key"], t["notice_year"]) for t in todo]
        stats["superseded"] = int((await conn.execute("""
            UPDATE exam_window_notice SET status = 'superseded'
            WHERE status <> 'superseded' AND (exam_key, notice_year) NOT IN
                  (SELECT k, y FROM unnest($1::text[], $2::int[]) AS u(k, y))""",
            [k for k, _ in keep], [y for _, y in keep])).split()[-1])
    if not stats["fetched"]:
        return {"status": "fail", "stats": stats, "error": "no notice could be fetched"}
    if apply:
        await log.record(conn, "exam_window_notice", status="success", rows=stats["fetched"])
    return {"status": "ok" if apply else "dry-run", "stats": stats}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write exam_window_notice and archive (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    import asyncpg
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await build(conn, apply=args.apply)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:8s}: {v}")
    if res["status"] == "fail":
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
