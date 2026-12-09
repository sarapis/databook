"""Give the site tasks made before the notice store existed their notices (2026-11-02;
modules/personnotices.backfill, docs/CONTRIBUTION-LOOP-PLAN.md): each task's `task_made`,
dated when it was made, and each Done or Dropped its `task_closed`. Nothing is emailed:
no email goes to anyone until the Notifications page is live (owner, 2026-11-02).

    docker compose run --rm --no-deps -T api python3 backfill_person_notices.py          # dry run
    docker compose run --rm --no-deps -T api python3 backfill_person_notices.py --apply

A dry run writes inside a transaction it rolls back. Safe to run twice: nothing is written
twice. Exits non-zero when it would write nothing on a database that has tasks.
"""
import argparse
import asyncio
import sys

import asyncpg

from modules import dbcreds, personnotices as pn, sitetasks as st

try:
    from config import Config
except ImportError:                                     # pragma: no cover
    Config = None


async def main(apply: bool) -> int:
    conn = await asyncpg.connect(**dbcreds.settings(getattr(Config, "db", {})))
    try:
        await st.ensure_schema(conn)
        await pn.ensure_schema(conn)
        tasks = await conn.fetchval("SELECT count(*) FROM project_site_task")
        before = await conn.fetchval("SELECT count(*) FROM person_notice")
        tr = conn.transaction()
        await tr.start()
        try:
            got = await pn.backfill(conn)
        except Exception:
            await tr.rollback()
            raise
        rows = await conn.fetch("SELECT project, kind, count(*) AS n, count(DISTINCT person_id) AS people "
                                "FROM person_notice GROUP BY 1, 2 ORDER BY 1, 2")
        (await tr.commit()) if apply else (await tr.rollback())
        print(f"{tasks} tasks; {before} notices before; written: {got}")
        for r in rows:
            print(f"  {r['project']:<28} {r['kind']:<12} {r['n']:>4} notices to {r['people']} people")
        print("applied" if apply else "dry run: rolled back")
        if tasks and not before and not sum(got.values()):
            print("nothing to write on a database with tasks: is project_site_comment empty?", file=sys.stderr)
            return 1
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().apply)))
