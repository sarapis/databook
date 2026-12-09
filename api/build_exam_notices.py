"""Read DCAS's Notices of Examination into `exam_notice` (modules/examnotices; owner 2026-10-27).

For every exam window open, ahead, or closed within a year (the exam schedule, through
modules/examschedule), fetch its notice, keep the exact bytes (hashed, archived; one
`pages` provenance record per run), and when a notice is NEW or CHANGED ask the model to
read it. A notice whose bytes match the stored row (same prompt version) is not sent
again, so a weekly run costs only the new and changed ones.

Dry run by default: fetches and reports, writes nothing and calls no model
(CLAUDE.md: dry runs touch nothing). A run that reads no notice at all exits non-zero.

    docker compose run --rm --no-deps -T api python build_exam_notices.py </dev/null
    docker compose run --rm --no-deps -T api python build_exam_notices.py --apply </dev/null

Needs GEMINI_API_KEY for --apply. Guarded by test_exam_notices.py.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, examnotices, examschedule, pagelog
except ImportError:                                  # pragma: no cover
    import dbcreds, examnotices, examschedule, pagelog  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None


async def _fetch(client, url: str) -> bytes | None:
    r = await client.get(url, headers={"User-Agent": examnotices.UA}, timeout=60, follow_redirects=True)
    return r.content if r.status_code == 200 else None


async def _read(gclient, body: bytes) -> dict:
    from google.genai import types
    resp = await gclient.aio.models.generate_content(
        model=examnotices.MODEL,
        contents=[types.Part.from_bytes(data=body, mime_type="application/pdf"), "Read this notice."],
        config=types.GenerateContentConfig(system_instruction=examnotices.PROMPT, response_mime_type="application/json",
                                           response_schema=examnotices.SCHEMA, temperature=0, max_output_tokens=1200))
    return examnotices.clean(json.loads(resp.text or "{}"))


async def build(conn, apply: bool = False, today: dt.date | None = None) -> dict:
    import httpx
    today = today or dt.date.today()
    if not await conn.fetchval("SELECT to_regclass('public.examschedule') IS NOT NULL"):
        return {"status": "fail", "error": "examschedule is missing"}
    wins = examschedule.windows([dict(r) for r in await conn.fetch(examschedule.SQL)])
    todo = examnotices.targets(wins, today)
    if apply:
        await conn.execute(examnotices.DDL)
    have = {}
    if await conn.fetchval("SELECT to_regclass('public.exam_notice') IS NOT NULL"):
        have = {(r["exam_key"], r["notice_year"]): dict(r) for r in await conn.fetch(
            "SELECT exam_key, notice_year, sha256, prompt_version, status FROM exam_notice")}
    gclient = None
    if apply:
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            return {"status": "fail", "error": "GEMINI_API_KEY not set"}
        from google import genai
        gclient = genai.Client(api_key=key)
    log = pagelog.PageLog("https://a856-exams.nyc.gov/OASysWeb/noe/", kind="exam-notices", archive=apply)
    stats = {"windows": len(todo), "fetched": 0, "missing": 0, "unchanged": 0, "read": 0, "failed": 0}
    async with httpx.AsyncClient() as client:
        for t in todo:
            body = await _fetch(client, t["noe_url"])
            k = (t["exam_key"], t["notice_year"])
            if body is None or not examnotices.is_pdf(body):
                stats["missing"] += 1
                if apply:
                    await conn.execute("""INSERT INTO exam_notice (exam_key, notice_year, noe_url, status)
                        VALUES ($1, $2, $3, 'missing') ON CONFLICT (exam_key, notice_year) DO UPDATE
                        SET noe_url = EXCLUDED.noe_url, status = 'missing' WHERE exam_notice.status <> 'ok'""", *k, t["noe_url"])
                continue
            stats["fetched"] += 1
            page = await log.add_async(t["noe_url"], body, label=f"exam {k[0]} ({k[1]})")   # archives only with --apply
            prev = have.get(k) or {}
            if prev.get("sha256") == page["response_sha256"] and prev.get("prompt_version") == examnotices.PROMPT_VERSION \
                    and prev.get("status") == "ok":
                stats["unchanged"] += 1
                continue
            if not apply:
                continue
            try:
                d = await _read(gclient, body)
            except Exception as e:  # noqa: BLE001 - one unreadable notice never stops the run
                stats["failed"] += 1
                print(f"[exam notices] {k}: {type(e).__name__}: {str(e)[:200]}")
                continue
            stats["read"] += 1
            await conn.execute("""
                INSERT INTO exam_notice (exam_key, notice_year, noe_url, status, sha256, fetched_at, fee_usd, fee_waiver,
                    test_kind, test_date, job_summary, requirements, tier, model, prompt_version, extracted_at)
                VALUES ($1, $2, $3, 'ok', $4, now(), $5, $6, $7, $8, $9, $10::jsonb, 'ai', $11, $12, now())
                ON CONFLICT (exam_key, notice_year) DO UPDATE SET noe_url = EXCLUDED.noe_url, status = 'ok',
                    sha256 = EXCLUDED.sha256, fetched_at = EXCLUDED.fetched_at, fee_usd = EXCLUDED.fee_usd,
                    fee_waiver = EXCLUDED.fee_waiver, test_kind = EXCLUDED.test_kind, test_date = EXCLUDED.test_date,
                    job_summary = EXCLUDED.job_summary, requirements = EXCLUDED.requirements, tier = 'ai',
                    model = EXCLUDED.model, prompt_version = EXCLUDED.prompt_version, extracted_at = EXCLUDED.extracted_at""",
                *k, t["noe_url"], page["response_sha256"], d["fee_usd"], d["fee_waiver"], d["test_kind"], d["test_date"],
                d["job_summary"], json.dumps(d["requirements"]), examnotices.MODEL, examnotices.PROMPT_VERSION)
    if not stats["fetched"]:
        return {"status": "fail", "stats": stats, "error": "no notice could be fetched"}
    if apply:
        await log.record(conn, "exam_notice", status="success", rows=stats["fetched"])
    return {"status": "ok" if apply else "dry-run", "stats": stats}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write exam_notice and call the model (default: dry run)")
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
