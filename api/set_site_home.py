#!/usr/bin/env python3
"""Set the route a project site names its Home (`project.home` in its content config), then
publish the site once so the live version carries it.

Written for the owner's 2026-10-30 split of Databook Ops from About (docs/ONE-MENU-PLAN.md
§4): while Ops ran About its Home was the route `about`, which is About's own page again; its
Home is `maintenance.home` (/sites/ops). A route name the app does not have makes the site's
Home link fall back to /sites/<slug> (ProjectSite::frame).

Dry run by default: it prints the change and writes nothing.

    docker compose run --rm --no-deps -T api python3 set_site_home.py ops maintenance.home [--apply]
"""
import argparse
import asyncio
import json
import sys

import asyncpg

try:
    from modules import dbcreds, sitebuild
except ImportError:                                     # pragma: no cover
    import dbcreds
    import sitebuild
try:
    from config import Config
except ImportError:                                     # pragma: no cover
    Config = None


def with_home(config: dict, route: str) -> tuple[dict, object]:
    """(the config with project.home = route, the old value). Key order is kept: the config
    is json, not jsonb, and the export writes it as stored."""
    old = (config.get("project") or {}).get("home")
    config.setdefault("project", {})["home"] = route
    return config, old


async def run(conn, project, route, apply):
    # The project's site lock FIRST, then the read, so a Workspace save cannot land between
    # this read of the config and its write (and be overwritten); publish in the same hold.
    async with conn.transaction():
        await sitebuild.lock(conn, project)
        await _run(conn, project, route, apply)


async def _run(conn, project, route, apply):
    row = await conn.fetchrow("SELECT config::text AS config FROM project_site_content WHERE project = $1", project)
    if row is None:
        raise SystemExit(f"{project}: no content rows")
    config, old = with_home(json.loads(row["config"]), route)
    print(f"{project}: project.home {old!r} -> {route!r}")
    if old == route:
        print("already set: nothing to do")
        return
    if not apply:
        print("dry run: nothing written (pass --apply)")
        return
    await conn.execute("UPDATE project_site_content SET config = $2::json, updated_by = $3, updated_at = now() WHERE project = $1",
                       project, json.dumps(config, default=str, ensure_ascii=False), "set_site_home.py")
    r = await sitebuild.publish(conn, project)
    print(f"{project}: published version {r['id']} sha256 {r['sha256'][:12]}")


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("route", help="the app route that serves the site's Home, e.g. maintenance.home")
    ap.add_argument("--apply", action="store_true", help="write the row and publish (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        await run(conn, args.project, args.route, args.apply)
    finally:
        await conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
