#!/usr/bin/env python3
"""Build project sites from their rows and, with --publish, make them live
(PROJECT-SITES-PLAN decision 37; modules/sitebuild.py).

Without --publish it builds and compares with the live version and stores nothing:
the cutover check. "identical" means the site built from the database is, byte for
byte, the site being served.

    docker compose run --rm --no-deps -T api python3 site_content_publish.py [--publish] [slug ...]
"""
import argparse
import asyncio
import sys

import asyncpg

try:
    from modules import dbcreds, sitebuild
except ImportError:
    import dbcreds
    import sitebuild

try:
    from config import Config
except ImportError:
    Config = None


async def prepare(conn, publish: bool) -> bool:
    """With --publish, create the tables it stores into. A dry run touches nothing (CLAUDE.md;
    review 2026-11-14 L12): it only asks whether the content table exists, and False means
    there is nothing to compare."""
    if publish:
        await conn.execute(sitebuild.ps.DDL)          # the versions it stores into
        await sitebuild.sc.ensure_tables(conn)
        return True
    return bool(await conn.fetchval("SELECT to_regclass('public.project_site_content') IS NOT NULL"))


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slugs", nargs="*")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    failed = False
    try:
        if not await prepare(conn, args.publish):
            print("no project_site_content table: nothing to compare")
            sys.exit(1)
        projects = args.slugs or [r["project"] for r in await conn.fetch(
            "SELECT project FROM project_site_content ORDER BY project")]
        if not projects:
            print("no projects have content rows")
            sys.exit(1)
        for p in projects:
            try:
                if args.publish:
                    r = await sitebuild.publish(conn, p)
                    print(f"{p}: published version {r['id']} sha256 {r['sha256'][:12]}"
                          + (" (unchanged: the live version already had these bytes)" if r["unchanged"] else ""))
                    continue
                out = await sitebuild.build(conn, p)
                live = await conn.fetchval(
                    "SELECT v.sha256 FROM project_site_live l JOIN project_site_version v ON v.id = l.version_id "
                    "WHERE l.project = $1", p)
                same = live == out["sha256"]
                failed |= not same
                print(f"{p}: rows {out['sha256'][:12]} | live {(live or 'none')[:12]} "
                      + ("identical" if same else "DIFFERENT"))
            except sitebuild.BuildError as e:
                failed = True
                print(f"{p}: BUILD REFUSED: {'; '.join(e.errors)}")
    finally:
        await conn.close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
