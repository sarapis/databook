#!/usr/bin/env python3
"""Retention by hand (modules/retention.py, review 2026-11-14 L12): old project site versions
(the newest 50 per site kept, and every live, published, cited or commented one) and connector
clients registered 30+ days ago and never used. The same run happens daily from the follows
digest; this is for a look first. Without --apply it counts and touches nothing.

    docker compose run --rm --no-deps -T api python3 site_retention.py [--apply]
"""
import argparse
import asyncio

import asyncpg

try:
    from modules import dbcreds, retention
except ImportError:
    import dbcreds
    import retention

try:
    from config import Config
except ImportError:
    Config = None


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="delete (default: count only)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        out = await retention.run(conn, apply=args.apply)
    finally:
        await conn.close()
    verb = "deleted" if args.apply else "would delete (dry run)"
    print(f"{verb}: {out['site_versions']} site version(s), {out['connector_clients']} unused connector client(s)")


if __name__ == "__main__":
    asyncio.run(main())
