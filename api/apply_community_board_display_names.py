"""Show every community board as "<Borough> Community Board <N>" (owner, 2026-12-04).

    python apply_community_board_display_names.py                            # dry run
    python apply_community_board_display_names.py --apply --actor owner@example.org

The register names its 59 boards as the City publishes them, "Manhattan Community
Board # 8". That `name` is a JOIN KEY (routers/org_admin.py, invariant 2: contracts
match on it), so it never changes. The shown name lives in `display_name`, which
every surface prints through modules/orgname (App\\Custom\\OrgName in the app). This
job sets it, for each LIVE org of type 'Community Board' whose display_name is empty
or still holds the "#" form, to the form derived from `name`.

  * Each write goes through org_admin.apply_update, the code behind the audited
    PATCH /admin/orgs/{id}: one `wegov_orgs_audit` row per board (field
    display_name, old -> new, the actor), revertable from the register's page.
  * A name that does not parse as a board of a real borough and number, or a new
    name another org already holds (as its name, display name or a register alias),
    is REFUSED and reported, never guessed; the run then exits 1.
  * A display name someone already set without the "#" is a person's choice: kept.
  * The stored labels of follows of a changed board (an org follow, a job search
    narrowed to it) still hold the old name, and the digest prints them: they are
    rewritten too (old shown name -> new), the way modules/follows.relabel did for titles.

Dry run (the default) prints every candidate as `before -> after` and touches
nothing (no DDL either). `--apply` writes; a run with candidates that wrote none
exits 1. Idempotent: a second run finds nothing to do.

Run it in its own container on the box (CLAUDE.md: batch jobs never `exec` into the api):
    docker compose run --rm --no-deps api python apply_community_board_display_names.py
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules"))
os.environ.setdefault("PG_POOL_MAX_SIZE", "2")     # a batch job, not the api's 20-connection pool
os.environ.setdefault("PG_POOL_MIN_SIZE", "1")

import follows as fl  # noqa: E402
import orgname        # noqa: E402

BOARDS_SQL = ("SELECT id, name, display_name FROM wegov_orgs "
              "WHERE type = 'Community Board' AND retired_at IS NULL ORDER BY id")
# Every name another org can be matched by: its name, its display name, its register aliases.
TAKEN_SQL = ("SELECT id, name AS n FROM wegov_orgs WHERE retired_at IS NULL "
             "UNION ALL SELECT id, display_name FROM wegov_orgs WHERE retired_at IS NULL "
             "AND coalesce(btrim(display_name), '') <> '' "
             "UNION ALL SELECT org_id, name FROM org_core_aliases "
             "WHERE to_regclass('public.org_core_aliases') IS NOT NULL")
NOTE = "community board shown as \"<Borough> Community Board <N>\" (owner, 2026-12-04): apply_community_board_display_names.py"


def plan(boards: list, taken: list) -> tuple:
    """(todo, kept, refused) from the live boards and every [id, name] another org holds.
    todo: [(id, name, old display_name, new display_name)]; kept/refused: [(id, name, why)]."""
    holders = {}
    for oid, n in taken:
        if n:
            # A register alias may carry NO org id: a deliberate id-less stub the matching
            # feed still emits (seed_org_core_aliases). It holds the name all the same.
            holders.setdefault(orgname._fold(n), set()).add(None if oid is None else int(oid))
    todo, kept, refused = [], [], []
    for b in boards:
        oid, name, cur = int(b["id"]), b.get("name") or "", str(b["display_name"] or "").strip()
        new = orgname.community_board_display(name)
        if new is None:
            refused.append((oid, name, "the name does not parse as '<Borough> Community Board # <N>'"))
            continue
        if cur == new:
            continue
        if cur and "#" not in cur:
            kept.append((oid, name, f"display name {cur!r} was set by a person: kept"))
            continue
        # The fold ignores "#", so the board's OWN "# 8" name is not a clash with its new "8".
        others = {o for o in holders.get(orgname._fold(new), set()) if o != oid}
        if others:
            held = [str(o) for o in sorted(o for o in others if o is not None)]
            if None in others:
                held.append("an id-less register alias")
            refused.append((oid, name, f"{new!r} is already a name of org(s) {', '.join(held)}"))
            continue
        todo.append((oid, name, cur or None, new))
    return todo, kept, refused


async def run(apply: bool, actor: str) -> int:
    from modules import autoload  # noqa: F401 - loads env.yaml into Config, as the api does
    from postgrex import PostgresModelAsync as pg
    boards = await pg.select_safe(BOARDS_SQL, [])
    if not boards:
        print("[cb-names] FAIL: read NO live community boards: nothing was read, which is not nothing to do")
        return 1
    taken = [(r["id"], r["n"]) for r in await pg.select_safe(TAKEN_SQL, [])]
    todo, kept, refused = plan(boards, taken)
    has_follow = bool((await pg.select_safe(fl.FOLLOW_TABLE_SQL, []))[0]["ok"])

    print(f"[cb-names] {len(boards)} live community boards; {len(todo)} to set; {len(kept)} kept; {len(refused)} refused")
    relabels = []
    for oid, name, old, new in todo:
        follows = []
        if has_follow:
            for f in await pg.select_safe(fl.ORG_LABELS_SQL, [str(oid)]):
                lbl = fl.org_relabelled(f["label"], old or name, new)
                if lbl is not None:
                    follows.append((f["id"], f["label"], lbl))
        relabels.append(follows)
        print(f"[cb-names]   {oid}  {old or name!r} -> {new!r}"
              + (f"  ({len(follows)} follow label(s))" if follows else ""))
    for oid, name, why in kept:
        print(f"[cb-names]   kept {oid} {name!r}: {why}")
    for oid, name, why in refused:
        print(f"[cb-names]   REFUSED {oid} {name!r}: {why}")

    if not apply:
        print("[cb-names] dry run: nothing was written. Re-run with --apply --actor <you>.")
        return 1 if refused else 0

    from fastapi import HTTPException
    from routers import org_admin
    written, labels, failed = 0, 0, []
    for (oid, name, old, new), follows in zip(todo, relabels):
        try:
            out = await org_admin.apply_update(oid, {"display_name": new, "note": NOTE}, {"email": actor})
        except HTTPException as exc:
            failed.append(f"{oid} {name!r}: the register refused it ({exc.status_code}: {exc.detail})")
            continue
        if out.get("changed", {}).get("display_name") == new:
            written += 1
        for fid, _, lbl in follows:
            await pg.execute(fl.SET_LABEL_SQL, [fid, lbl])
            labels += 1
    print(f"[cb-names] wrote {written} display name(s) (each audited in wegov_orgs_audit); "
          f"relabelled {labels} follow(s)")
    for line in failed:
        print(f"[cb-names]   FAILED {line}")
    if todo and not written:
        print("[cb-names] FAIL: there were candidates and none was written")
        return 1
    return 1 if (refused or failed) else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--actor", default="", help="who decides, for the register's history (required with --apply)")
    args = ap.parse_args()
    if args.apply and not args.actor.strip():
        ap.error("--apply needs --actor: the register's history names who made each edit")
    sys.exit(asyncio.run(run(args.apply, args.actor.strip() or "dry-run")))


if __name__ == "__main__":
    main()
