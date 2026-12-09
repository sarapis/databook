#!/usr/bin/env python3
"""Set a project site's whole MENU (the pages across the top of its frame) from a file, in
ONE transaction, through the site's own content writer (sitewrite.set_menu, the rules
put_route_page applies to one page), then sitebuild.publish, as the Workspace's page edits
do. A build the compiler refuses rolls everything back.

The Workspace edits one page at a time (title, status, place) and cannot take a page out
of the menu; a reorganisation is a whole new menu, so it is set whole. The file is JSON:
{"why": "...", "menu": [{"slug", "title", "route"}, ...]}, in order. A page the menu no
longer lists is taken out (its revision keeps it). A `route` of "project-site.document"
lists one of the site's own documents, its slug the document's.

Dry run by default: it builds the site WITH the new menu, from the rows plus this change
in memory, prints the menu before and after, and writes nothing.

    docker compose run --rm --no-deps -T api python3 site_menu.py \\
        civil-service-reform seed/site_menus/civil-service-reform.json [--apply]

First use: Civil Service Reform's menu by the reader's question (owner, 2026-10-23).

TOPICS: the file may also carry `"sections": [{"slug", "title", "pages": [slug, ...]}, ...]`,
written to the config as `project.sections` in the same transaction. The frame then shows
the menu as those topics, each topic's pages as a row under it (ProjectSite::frame). A
topic names pages of this menu or the site's tools (sitewrite.SECTION_TOOLS, a reserved address no
page can take). `"sections": []` takes the topics away; no key leaves them as they are.
Civil Service Reform's topics: owner, 2026-10-27.
"""
import argparse
import asyncio
import contextlib
import json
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

BY = "site_menu.py"


def menu(model):
    return [f"{p['position']}: {p['slug']} ({p['title']}) -> {p.get('route') or 'file'} [{p['status']}]"
            for p in sorted(model["pages"], key=lambda x: x["position"])]


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("menu_file", help='JSON: {"why": ..., "menu": [{"slug", "title", "route"}, ...]}')
    ap.add_argument("--apply", action="store_true", help="write the rows and publish (default: dry run)")
    args = ap.parse_args()
    with open(args.menu_file, encoding="utf-8") as fh:
        spec = json.load(fh)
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
            before = {p["slug"]: dict(p) for p in model["pages"]}
            print("menu now:\n  " + "\n  ".join(menu(model)))
            try:
                removed = sitewrite.set_menu(model, spec.get("menu"))
            except sitewrite.Refused as e:
                print(f"REFUSED: {e}")
                return 1
            print("menu after:\n  " + "\n  ".join(menu(model)))
            print("taken out: " + (", ".join(removed) or "nothing"))
            sections = None
            if "sections" in spec:
                try:
                    sections = sitewrite.check_sections(spec["sections"], model)
                except sitewrite.Refused as e:
                    print(f"REFUSED: {e}")
                    return 1
                proj = dict(model["config"].get("project") or {})
                if sections:
                    proj["sections"] = sections
                else:
                    proj.pop("sections", None)
                model["config"] = {**model["config"], "project": proj}
                print("topics:\n  " + "\n  ".join(f"{s['title']}: {', '.join(s['pages'])}" for s in sections) if sections
                      else "topics: none")
            if not args.apply:
                try:
                    out = await sitebuild.build(conn, args.project, model=model)
                except sitebuild.BuildError as e:
                    print(f"BUILD REFUSED: {'; '.join(e.errors)}")
                    return 1
                arts = [a.get("slug") for a in (out["manifest"].get("project") or {}).get("artifacts") or []]
                print(f"dry run: the build would list {arts}; nothing written. Re-run with --apply.")
                return 0
            reason = "menu: " + (spec.get("why") or "set whole")[:300]
            async with conn.transaction():
                for slug in removed:
                    await sitewrite.delete_page_row(conn, args.project, before[slug], BY, reason)
                for p in model["pages"]:
                    await sitewrite.write_page_row(conn, args.project, p, BY, reason)
                if sections is not None:
                    await sitewrite.write_config(conn, args.project, model["config"], BY, reason)
                r = await sitebuild.publish(conn, args.project)
            print(f"{args.project}: published version {r['id']} sha256 {r['sha256'][:12]}"
                  + (" (unchanged)" if r["unchanged"] else ""))
            return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
