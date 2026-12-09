#!/usr/bin/env python3
"""Import project sites from git into Postgres (docs/PROJECT-SITES-PLAN.md decision 37).

Reads projects/<slug>/ trees, writes them as rows (api/modules/sitecontent.py), then
reads the rows BACK and renders them: the import passes only if every file it renders
from the database is byte-identical to the file in git (the config compared as
parsed YAML). A dry run, the default, parses and reports and touches nothing.

On the box, the projects directory is not in the api image; mount it:

    docker compose run --rm --no-deps -T -v "$PWD/projects:/projects:ro" api \\
        python3 site_content_import.py --from /projects [--apply] [--replace] [slug ...]

`--replace` overwrites a project already imported. Without it a project with rows is
skipped: once the Workspace edits a site, git is the export, and re-importing it would
silently undo those edits.
"""
import argparse
import asyncio
import glob
import json
import os
import sys
import tempfile

import asyncpg
import yaml

try:
    from modules import dbcreds, sitecontent as sc
except ImportError:
    import dbcreds
    import sitecontent as sc

try:
    from config import Config
except ImportError:
    Config = None


def _same_tree(a, b):
    """Every rendered file equal to git's: markdown and lock by bytes, config parsed."""
    diffs = []
    for f in glob.glob(os.path.join(a, "**", "*.md"), recursive=True) + [os.path.join(a, "content", "questions.lock")]:
        rel = os.path.relpath(f, a)
        g = os.path.join(b, rel)
        if not os.path.exists(g) or open(f, "rb").read() != open(g, "rb").read():
            diffs.append(rel)
    norm = lambda p: json.loads(json.dumps(yaml.safe_load(open(p, encoding="utf-8")), default=str))
    if norm(os.path.join(a, "site.config.yml")) != norm(os.path.join(b, "site.config.yml")):
        diffs.append("site.config.yml")
    return diffs


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("slugs", nargs="*")
    ap.add_argument("--from", dest="src", default="/projects")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--replace", action="store_true")
    args = ap.parse_args()

    roots = sorted(os.path.dirname(p) for p in glob.glob(os.path.join(args.src, "*", "site.config.yml")))
    if args.slugs:
        roots = [r for r in roots if os.path.basename(r) in args.slugs]
    if not roots:
        print(f"no projects under {args.src}")
        sys.exit(1)

    models = [sc.parse_tree(r) for r in roots]
    for m in models:
        live = sum(q["status"] != "retired" for q in m["questions"])
        print(f"{m['project']}: {len(m['documents'])} documents, {live} questions "
              f"({len(m['questions']) - live} retired numbers), {len(m['pages'])} pages")
    if not args.apply:
        print("dry run: nothing written (--apply to import)")
        return

    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    failed = False
    try:
        await sc.ensure_tables(conn)
        for root, m in zip(roots, models):
            p = m["project"]
            exists = await conn.fetchval("SELECT 1 FROM project_site_content WHERE project = $1", p)
            if exists and not args.replace:
                print(f"{p}: already imported; skipped (--replace to overwrite)")
                continue
            await sc.save(conn, json.loads(json.dumps(m, default=str)), "import", "imported from git")
            back = await sc.load(conn, p)
            with tempfile.TemporaryDirectory() as tmp:
                sc.render_tree(back, tmp)
                diffs = _same_tree(root, tmp)
            if diffs:
                failed = True
                print(f"{p}: IMPORTED BUT DIFFERS from git after reading back: {diffs}")
            else:
                print(f"{p}: imported; read back identical to git")
    finally:
        await conn.close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())
