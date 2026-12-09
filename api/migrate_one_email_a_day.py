"""One email a day (docs/FOLLOWING-EXPANSION-PLAN.md §3b; owner, 2026-12-01): move the right-away follows.

"Right away" is gone. Each active follow set to right away (`delivery = 'immediate'`) becomes "in my
email" (`digest`), and its reader gets the DAILY email, told once, in that first email (`notice`
= 'daily-switch', which the sender prints and /restricted/follows/sent clears). Readers who were
weekly stay weekly; nobody else changes. On 2026-11-30: 64 of the 66 list-position follows.

Run once, after the api with the new code is up (its ensure() has made daily the default and kept
today's weekly readers weekly). Dry run by default; one transaction; prints counts, never an address:
`docker compose run --rm --no-deps -T api python migrate_one_email_a_day.py --apply </dev/null`
Guarded by test_one_email_a_day.py.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from modules import dbcreds, follows as fl
except ImportError:                                  # pragma: no cover
    import dbcreds, follows as fl  # noqa: E401
try:
    from config import Config
except ImportError:
    Config = None


class _Rollback(Exception):
    def __init__(self, result):
        self.result = result


async def migrate(conn, apply: bool = False) -> dict:
    try:
        async with conn.transaction():
            await fl.ensure(conn)              # the cadence column allows daily/none, weekly readers kept
            readers = [r["email_hash"] for r in await conn.fetch(fl.IMMEDIATE_READERS_SQL)]
            moved = await conn.fetch(fl.MAKE_DAILY_SQL, readers, fl.DAILY_NOTICE) if readers else []
            follows = await conn.fetch(fl.IMMEDIATE_TO_DIGEST_SQL)
            kinds: dict = {}
            for r in follows:
                kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
            res = {"readers_made_daily": len(moved), "follows_moved": len(follows), "by_kind": kinds,
                   "still_immediate": await conn.fetchval(fl.IMMEDIATE_LEFT_SQL)}
            if not apply:
                raise _Rollback({"status": "dry-run", **res})
    except _Rollback as r:
        return r.result
    return {"status": "ok", **res}


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    args = ap.parse_args()
    import asyncpg
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        res = await migrate(conn, apply=args.apply)
    finally:
        await conn.close()
    for k, v in res.items():
        print(f"{k:18s}: {v}")


if __name__ == "__main__":
    asyncio.run(main())
