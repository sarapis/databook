#!/usr/bin/env python3
"""Classify upcoming solicitations as technology or not (docs/UPCOMING-SOLICITATIONS-PLAN.md).

The rules (upcoming, one row per EPIN, the instruction and the model) are
modules/solicitationscope's, shared with the post-ingest hook that runs this
daily after the PASSPort load; this CLI is for a backfill, a re-run and a dry run.

    docker compose run --rm --no-deps api python classify_solicitations.py --dry-run   # calls Gemini, writes nothing
    docker compose run --rm --no-deps api python classify_solicitations.py             # new or changed upcoming ones
    docker compose run --rm --no-deps api python classify_solicitations.py --force     # every upcoming one again

⚠ A row marked curated (a person's correction) is never overwritten. Every run
prints what it spent (tokens and list price), as the contracts' classifier does.
"""
import argparse
import asyncio
import datetime
import os
import sys

import asyncpg

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))
try:
    import dbcreds
    import solicitationscope as ss
except ImportError:                                     # pragma: no cover
    from modules import dbcreds
    from modules import solicitationscope as ss

from config import Config

# --dry-run: call Gemini on a few and print what it returned; write NOTHING. Every
# write goes through _save, whose first statement checks this (test_gemini_dry_runs.py).
DRY_RUN = False
DRY_RUN_LIMIT = 10
MODEL = ss.MODEL


async def _save(conn, sql, *args):
    if DRY_RUN:
        return
    await conn.execute(sql, *args)


async def main():
    global MODEL, DRY_RUN
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--model", default=MODEL, help=f"Gemini model (default {MODEL}, the measured choice)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="re-classify every upcoming one (curated rows still kept)")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    DRY_RUN = args.dry_run
    MODEL = args.model
    conn = await asyncpg.connect(**dbcreds.settings(Config.db))
    try:
        await _save(conn, ss.DDL)
        today = datetime.date.today()
        if args.force:
            todo = await ss.attach_notice(conn, await conn.fetch(ss.UPCOMING_SQL + " ORDER BY u.epin", today))
        else:
            todo = await ss.needing_classification(conn, today)
        limit = DRY_RUN_LIMIT if DRY_RUN else args.limit
        todo = todo[:limit] if limit else todo
        print(f"[solicitations] {len(todo)} to classify ({'dry run: nothing written' if DRY_RUN else 'writing'})")
        tin = tout = written = tech = 0
        for i in range(0, len(todo), 20):
            batch = todo[i:i + 20]
            results, (a, b) = await asyncio.to_thread(ss.classify_batch, batch, MODEL)
            tin, tout = tin + a, tout + b
            hashes = {r["epin"]: ss.fact_hash(r) for r in batch}
            names = {r["epin"]: r["name"] for r in batch}
            for res in results:
                tech += bool(res.get("tech_relevant"))
                if DRY_RUN:
                    print(f"  {'TECH' if res.get('tech_relevant') else '    '} {res.get('function_category', ''):<22} "
                          f"{(names.get(res['id']) or '')[:70]}  | {res.get('rationale', '')[:90]}")
                await _save(conn, ss.UPSERT, *ss.upsert_args(res, hashes, MODEL))
                written += 0 if DRY_RUN else 1
        cost = tin / 1e6 * ss.PRICE[0] + tout / 1e6 * ss.PRICE[1]
        print(f"[solicitations] {len(todo)} classified, {tech} technology, {written} written; "
              f"tokens in {tin:,} out {tout:,}; ${cost:.4f} at {MODEL} list price"
              + ("" if MODEL == ss.MODEL else " (priced as flash-lite: check the model's own rate)"))
        # ⚠ A job that classifies nothing it was asked to must not read as success (CLAUDE.md).
        if todo and not (written or DRY_RUN):
            return 1
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":                              # pragma: no cover
    Config.load(file=os.path.join(os.path.dirname(os.path.abspath(__file__)), "env.yaml"))
    sys.exit(asyncio.run(main()) or 0)
