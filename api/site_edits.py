#!/usr/bin/env python3
"""Apply a set of EDITS to a project site's content and publish, in ONE transaction, through the
site's own content writer (sitewrite.update_document / write_document / write_config, then
sitebuild.publish, as the Workspace's edits do). A build the compiler or the figures gate
refuses rolls everything back.

The file is JSON:

    {"why": "...",
     "documents": {"<slug>": [["exact old text", "new text"], ...]},
     "questions": {"<slug>": {"body_md": [["old", "new"], ...], "why_md": [...]}},
     "project": {"<key>": <value>, ...}}

- Each document or question edit replaces text that must appear EXACTLY ONCE in the document's current
  body: an edit written against an older body fails whole, never lands half-way.
- `project` keys are set on the config's `project` (a key with null is removed).
- `new_documents` ([{slug, title, status, body_md | body_file, nav?}]) adds documents; `body_file` is a
  markdown file beside the edits file. `new_questions` ([{slug, audience, body_md, why_md?, group?,
  doc_slug, section, ...}]) adds questions placed in a section (sitewrite.new_question's rules).
  Help (Ops site, 2026-11-24) was the first use.

Dry run by default: applies the edits in memory, builds the site from them (the figures gate
included), prints what changed, and writes nothing.

    docker compose run --rm --no-deps -T api python3 site_edits.py \\
        civil-service-reform seed/site_edits/civil-service-reform-home.json [--apply]

First use: Civil Service Reform's Home (owner, 2026-10-27): the figure band, who-it's-for and
the recommendations preview (project.home_plan), and the About page's findings with their figures
marked.
"""
import argparse
import asyncio
import contextlib
import json
import os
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

BY = "site_edits.py"


def read_body_files(spec, base):
    """A new document's text may sit in a markdown file beside the edits file ("body_file", a path
    relative to it, never outside it): Help's eight pages read better as files than as JSON strings."""
    if not isinstance(spec, dict):
        return spec
    docs = []
    for d in spec.get("new_documents") or []:
        if isinstance(d, dict) and "body_file" in d:
            d = dict(d)
            path = os.path.realpath(os.path.join(base, str(d.pop("body_file"))))
            if not path.startswith(os.path.realpath(base) + os.sep):
                raise SystemExit(f"body_file {path} is outside {base}")
            with open(path, encoding="utf-8") as fh:
                d["body_md"] = fh.read()
        docs.append(d)
    return {**spec, "new_documents": docs} if "new_documents" in spec else spec


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("edits_file")
    ap.add_argument("--apply", action="store_true", help="write the rows and publish (default: dry run)")
    args = ap.parse_args()
    with open(args.edits_file, encoding="utf-8") as fh:
        spec = json.load(fh)
    spec = read_body_files(spec, os.path.dirname(os.path.abspath(args.edits_file)))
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
            try:
                changed = sitewrite.apply_edits(model, spec)
            except sitewrite.Refused as e:
                print(f"REFUSED: {e}")
                return 1
            questions = sitewrite.edited_questions(spec)
            print("documents changed: " + (", ".join(changed) or "none"))
            print("questions changed: " + (", ".join(questions) or "none"))
            print("project keys set: " + (", ".join(sorted((spec.get("project") or {}))) or "none"))
            try:
                await sitebuild.build(conn, args.project, model=model)
            except sitebuild.BuildError as e:
                print(f"BUILD REFUSED: {'; '.join(e.errors)}")
                return 1
            if not args.apply:
                print("dry run: the site builds with these edits; nothing written. Re-run with --apply.")
                return 0
            reason = "edits: " + (spec.get("why") or "set by file")[:300]
            async with conn.transaction():
                for slug in changed:
                    d = next(d for d in model["documents"] if d["slug"] == slug)
                    await sitewrite.write_document(conn, args.project, d, BY, reason)
                for slug in questions:
                    q = next(q for q in model["questions"] if q["slug"] == slug)
                    await sitewrite.write_question(conn, args.project, q, BY, reason)
                if spec.get("project"):
                    await sitewrite.write_config(conn, args.project, model["config"], BY, reason)
                r = await sitebuild.publish(conn, args.project)
            print(f"{args.project}: published version {r['id']} sha256 {r['sha256'][:12]}"
                  + (" (unchanged)" if r["unchanged"] else ""))
            return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
