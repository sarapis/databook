#!/usr/bin/env python3
"""Rename a project site's SLUG in the databook database, in ONE transaction, then publish
the site once under its new name (docs/ONE-MENU-PLAN.md §5: databook-maintenance -> ops,
"Databook Ops", which runs About).

The slug is the key of the site's content rows and of every table that names a project:
  - project_site_content (the parent; its config's project.id and name are rewritten too),
    and its children, whose foreign keys have no ON UPDATE CASCADE: the parent's NEW row is
    written first, the children moved to it, then the old parent row deleted;
  - every other table with a `project` column (versions, live, publications, revisions,
    comments, suspensions, reminders, figures, connector codes and grants, people finding,
    the chat's tickets and conversations). A table this database does not have is skipped.
Stored versions keep their manifest as it was published: they record what was cited then,
and the next publish (here, with --apply) stores one under the new id and makes it live.
The accounts database's grants are the app's migration
(app/database/migrations/2026_10_29_000000_rename_ops_project.php), run in the same deploy.

Dry run by default: it counts what each table would move and writes nothing.

    docker compose run --rm --no-deps -T api python3 rename_site_project.py \\
        databook-maintenance ops --name "Databook Ops" [--apply]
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

PARENT = "project_site_content"
# The parent's children (sitecontent.DDL): project REFERENCES project_site_content(project).
CHILDREN = ("project_site_page", "project_site_document", "project_site_question",
            "project_site_file", "project_site_artifact", "project_site_addressee_person")
# Every other table that names a project, no foreign key to the parent.
OTHERS = ("project_site_revision", "project_site_version", "project_site_live", "project_site_publication",
          "project_site_comment", "project_site_suspension", "project_site_reminder",
          "project_site_reminder_stop", "project_site_figures", "site_connector_code",
          "site_connector_grant", "people_finding_candidate", "ask_ticket", "ask_conversation",
          "project_site_task", "project_site_task_event", "project_site_task_source", "person_notice", "person_notice_pref",
          "project_site_question_resolution", "project_site_question_resolution_event",
          "project_site_recommendation", "project_site_reply")

# Routes the move renamed (a config names its Home by route; an artifact by route too, but
# the artifacts kept their names: maintenance.evals and the rest).
RENAMED_ROUTES = {"maintenance.home": "about"}


async def exists(conn, table):
    return await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", "public." + table)


async def rename(conn, old, new, name, apply):
    # Both slugs' site locks first (sitebuild.lock), in a fixed order so two renames cannot
    # deadlock: no Workspace save to the old project can land mid-move and be lost.
    for slug in sorted({old, new}):
        await sitebuild.lock(conn, slug)
    if await conn.fetchval(f"SELECT count(*) FROM {PARENT} WHERE project = $1", new):
        raise SystemExit(f"{new}: content rows already exist; refusing to merge two projects")
    row = await conn.fetchrow(f"SELECT config::text AS config, updated_by FROM {PARENT} WHERE project = $1", old)
    if row is None:
        raise SystemExit(f"{old}: no content rows")
    config = json.loads(row["config"])                 # dict keeps the key order (json, not jsonb)
    project = config.setdefault("project", {})
    print(f"{PARENT}: project.id {project.get('id')!r} -> {new!r}"
          + (f", name {project.get('name')!r} -> {name!r}" if name else ""))
    project["id"] = new
    if name:
        project["name"] = name
    # Ops' Home route is About's own now (app/routes/web.php: `about`, which was `maintenance.home`).
    if project.get("home") in RENAMED_ROUTES:
        print(f"{PARENT}: project.home {project['home']!r} -> {RENAMED_ROUTES[project['home']]!r}")
        project["home"] = RENAMED_ROUTES[project["home"]]
    counts = {}
    for t in (*CHILDREN, *OTHERS):
        if await exists(conn, t):
            counts[t] = await conn.fetchval(f"SELECT count(*) FROM {t} WHERE project = $1", old)
    for t, n in counts.items():
        print(f"{t}: {n} row(s)")
    if not apply:
        print("dry run: nothing written (pass --apply)")
        return
    await conn.execute(
        f"INSERT INTO {PARENT} (project, config, updated_by) VALUES ($1, $2::json, $3)",
        new, json.dumps(config, default=str, ensure_ascii=False), "rename_site_project.py")
    for t in counts:
        await conn.execute(f"UPDATE {t} SET project = $1 WHERE project = $2", new, old)
    await conn.execute(f"DELETE FROM {PARENT} WHERE project = $1", old)
    left = [t for t in (PARENT, *counts) if await conn.fetchval(f"SELECT count(*) FROM {t} WHERE project = $1", old)]
    if left:
        raise RuntimeError(f"rows still name {old}: {', '.join(left)}")      # rolls the transaction back


async def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old")
    ap.add_argument("new")
    ap.add_argument("--name", help="the site's new display name (config project.name)")
    ap.add_argument("--apply", action="store_true", help="write the rows and publish (default: dry run)")
    args = ap.parse_args()
    if not sitebuild.ps.SLUG_RE.match(args.new):
        print(f"{args.new!r} is not a valid slug")
        return 1
    cfg = getattr(Config, "db", {}) if Config else {}
    conn = await asyncpg.connect(**dbcreds.settings(cfg))
    try:
        async with conn.transaction():
            await rename(conn, args.old, args.new, args.name, args.apply)
        if args.apply:
            r = await sitebuild.publish(conn, args.new)
            print(f"{args.new}: published version {r['id']} sha256 {r['sha256'][:12]}")
    finally:
        await conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
