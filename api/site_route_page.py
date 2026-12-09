#!/usr/bin/env python3
"""Add a Databook page to a project site's MENU (the artifacts across the top of the site
frame), through the site's own content writer: sitewrite.put_route_page + write_page_row
+ write_pages, then sitebuild.publish, in ONE transaction, as the Workspace's page edits
do (routers/project_sites._change). A build the compiler refuses rolls everything back.

Dry run by default: it builds the site WITH the page, from the rows plus this change in
memory, prints the menu it would publish, and writes nothing.

    docker compose run --rm --no-deps -T api python3 site_route_page.py \\
        digital-services opportunities "Opportunities" research.digital-reform.opportunities \\
        --after master-agreements [--apply]

First use: the Digital Services site's "Opportunities" (owner, 2026-10-21), placed after
Master agreements as the section's submenu lists it (App\\Custom\\SiteNav).
"""
import argparse
import asyncio
import contextlib
import sys

import asyncpg

try:
    from modules import dbcreds, sitebuild, sitewrite
except ImportError:                                     # pragma: no cover
    import dbcreds
    import sitebuild
    import sitewrite

try:
    from config import Config
except ImportError:                                     # pragma: no cover
    Config = None

BY = "site_route_page.py"


def menu(model):
    return [f"{p['position']}: {p['slug']} ({p['title']}) -> {p.get('route') or 'file'} [{p['status']}]"
            for p in sorted(model["pages"], key=lambda x: x["position"])]


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("slug")
    ap.add_argument("title")
    ap.add_argument("route", help="the app route NAME (app/routes/web.php)")
    ap.add_argument("--after", help="the page it follows in the menu (last when omitted)")
    ap.add_argument("--apply", action="store_true", help="write the rows and publish (default: dry run)")
    args = ap.parse_args()
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        # --apply: the project's site lock FIRST, then read the rows, so no Workspace save
        # can land between this read and the publish and be overwritten (sitebuild.lock).
        async with (conn.transaction() if args.apply else contextlib.nullcontext()):
            if args.apply:
                await sitebuild.lock(conn, args.project)
            model = await sitebuild.sc.load(conn, args.project)
            if model is None:
                print(f"{args.project}: no content rows")
                return 1
            print("menu now:\n  " + "\n  ".join(menu(model)))
            try:
                p = sitewrite.put_route_page(model, args.slug, args.title, args.route, after=args.after)
            except sitewrite.Refused as e:
                print(f"REFUSED: {e}")
                return 1
            print("menu after:\n  " + "\n  ".join(menu(model)))
            if not args.apply:
                try:
                    out = await sitebuild.build(conn, args.project, model=model)
                except sitebuild.BuildError as e:
                    print(f"BUILD REFUSED: {'; '.join(e.errors)}")
                    return 1
                arts = [a.get("slug") for a in (out["manifest"].get("project") or {}).get("artifacts") or []]
                print(f"dry run: the build would list {arts}; nothing written. Re-run with --apply.")
                return 0
            async with conn.transaction():
                reason = f"menu: add {args.slug} ({args.route})"
                await sitewrite.write_page_row(conn, args.project, p, BY, reason)
                # Every later page moved down one: their positions, in the Workspace's writer.
                await sitewrite.write_pages(conn, args.project, model["pages"], BY, reason, p)
                r = await sitebuild.publish(conn, args.project)
            print(f"{args.project}: published version {r['id']} sha256 {r['sha256'][:12]}"
                  + (" (unchanged)" if r["unchanged"] else ""))
            return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
