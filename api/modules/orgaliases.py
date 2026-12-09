"""Other names an organization goes by, in the register: one owner.

The org register is the DEFINITIVE list of organizations and of every name each
one goes by (owner, 2026-10-09). An org's own fields carry three names (`name`,
`alternate_name`, `display_name`); every other name the City's data uses for it
is a row here, in `org_core_aliases`, which `modules/orgcore.py` folds into the
normalizer's matching dictionary (GET /get/orgs/core) with the rest. So a name
added here is matched to its org in EVERY dataset, at every refresh, rather
than by one dataset's match row.

Two callers, one set of rules:
  - /admin/orgs/{id} lists, adds and removes an org's other names
    (routers/org_admin.py, admins);
  - the Databook Maintenance `org-names` queue adds one when a reviewer matches
    a name to an org (reviewqueue.OrgNamesQueue, reviewers of that project).

The rules, each the reason a name could otherwise mean two things:
  1. The org must be live, and of a type the dictionary matches against
     (orgcore.EXCLUDED_TYPES: `District Attorneys` as a target would swallow
     the five real DA offices).
  2. A name the register already gives ANOTHER org is refused, ignoring case
     (the normalizer reads a name case-insensitively when only one key matches;
     two keys differing in case leave it to a person). Changing what such a name
     means is an edit to that other org, not an alias.
  3. A name already giving THIS org is a no-op, never a second row.
  4. A name the register leaves out because several orgs share it
     (orgcore's collisions, e.g. `DC37`, 19 bargaining units) MAY be added:
     that is exactly the deliberate choice of one org the collision policy asks
     for, and the alias row is how it is recorded.
Every change is written to `wegov_orgs_audit`, the register's history.
"""

import os
import sys
import typing

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

try:
    import orgcore
except ImportError:                                     # pragma: no cover
    from modules import orgcore

MAX_LEN = 300

DDL = """
CREATE TABLE IF NOT EXISTS org_core_aliases (
    name       TEXT PRIMARY KEY,
    org_id     INTEGER,
    note       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

# The register's history (routers/org_admin.py reads it; this is its one DDL).
AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS wegov_orgs_audit (
    id         SERIAL PRIMARY KEY,
    org_id     INTEGER     NOT NULL,
    action     TEXT        NOT NULL,
    field      TEXT,
    old_value  TEXT,
    new_value  TEXT,
    actor      TEXT        NOT NULL,
    note       TEXT,
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS wegov_orgs_audit_org_idx ON wegov_orgs_audit (org_id, at DESC);
"""


class Refused(ValueError):
    """The name cannot be this org's: the message says what to do instead."""


async def ensure(conn):
    for stmt in [s.strip() for s in (DDL + ";" + AUDIT_DDL).split(";") if s.strip()]:
        await conn.execute(stmt)


async def _org_rows(conn):
    cols = {r["column_name"] for r in await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'wegov_orgs'")}
    wanted = [c for c in ("id", "name", "alternate_name", "display_name", "type",
                          "retired_at", "merged_into") if c in cols]
    return [dict(r) for r in await conn.fetch(
        "SELECT " + ", ".join(f'"{c}"' for c in wanted) + " FROM wegov_orgs")]


async def dictionary(conn, create: bool = True) -> dict:
    """The normalizer's matching dictionary as the register defines it right now:
    {name: org id string} (the same assembly as GET /get/orgs/core). `create=False`
    reads only (a dry run touches nothing, not even DDL)."""
    if create:
        await ensure(conn)
    aliases = [dict(r) for r in await conn.fetch("SELECT name, org_id FROM org_core_aliases")]
    feed, _ = orgcore.build_core_feed(await _org_rows(conn), aliases)
    return {r["name"]: r["id"] for r in feed}


async def for_org(conn, org_id: int) -> list:
    await ensure(conn)
    return [dict(r) for r in await conn.fetch(
        """SELECT name, note, created_at FROM org_core_aliases
            WHERE org_id = $1 ORDER BY lower(name)""", int(org_id))]


def verdict(name: str, org_id, org, names: dict) -> typing.Optional[str]:
    """The rules, without a database. `org` is the target's register row (or
    None), `names` the dictionary ({name: org id}). Returns None to add the
    name, or why nothing needs adding; raises Refused when a rule forbids it."""
    if org is None:
        raise Refused(f"there is no org {org_id} in the register")
    if org.get("retired_at") is not None:
        raise Refused(f"org {org_id} ({org['name']}) is retired: use the org it was merged into")
    if org.get("type") in orgcore.EXCLUDED_TYPES:
        raise Refused(f"org {org_id} ({org['name']}) is a {org['type']!r} entry, which the "
                      "matching dictionary leaves out on purpose")
    oid = str(org["id"])
    if names.get(name) == oid:
        return f"{name!r} is already a name of {org['name']}"
    clash = sorted({(k, v) for k, v in names.items()
                    if fold(k) == fold(name) and v and v != oid})
    if clash:
        k, other = clash[0]
        raise Refused(f"the register already gives {k!r} to org {other}: change that org "
                      f"(/admin/orgs/{other}) if it is wrong, rather than adding it here")
    return None


def fold(name: str) -> str:
    """A name for comparison: case and runs of spaces ignored (the normalizer's
    Register.key_for reads names the same way)."""
    return " ".join((name or "").split()).lower()


def _clean(name: str) -> str:
    # ⚠ The City's EXACT text, trimmed at the ends only. Collapsing inner spaces
    # stored "Dept. for the Aging" for the City's "Dept.  for the Aging" (two
    # spaces), a different string, so the name never matched (found importing
    # the hand matches, 2026-10-09: 10 names).
    name = (name or "").strip()
    if not name:
        raise ValueError("a name is required")
    if len(name) > MAX_LEN:
        raise ValueError(f"a name is at most {MAX_LEN} characters")
    return name


async def add(conn, name: str, org_id: int, actor: str, note: str = "") -> dict:
    """Make `name` one of org `org_id`'s names. Returns {"added": bool, ...}.
    Raises Refused when rule 1 or 2 forbids it (module docstring)."""
    name = _clean(name)
    if not (actor or "").strip():
        raise ValueError("an alias must carry an actor")
    await ensure(conn)
    row = await conn.fetchrow(
        "SELECT id, name, type, retired_at FROM wegov_orgs WHERE id = $1", int(org_id))
    org = dict(row) if row is not None else None
    why = verdict(name, org_id, org, await dictionary(conn))
    if why:
        return {"added": False, "name": name, "org_id": org["id"], "why": why}
    await conn.execute(
        "INSERT INTO org_core_aliases (name, org_id, note) VALUES ($1, $2, $3)",
        name, org["id"], (note or "").strip() or f"added by {actor.strip()}")
    await conn.execute(
        """INSERT INTO wegov_orgs_audit (org_id, action, field, new_value, actor, note)
           VALUES ($1, 'alias_add', 'alias', $2, $3, $4)""",
        org["id"], name, actor.strip(), (note or "").strip() or None)
    return {"added": True, "name": name, "org_id": org["id"], "org_name": org["name"]}


async def remove(conn, name: str, org_id: int, actor: str, note: str = "") -> dict:
    """Stop `name` being one of org `org_id`'s names.

    ⚠ A match row in the normalizer may still point at it: the weekly dictionary
    refresh is refused until that row is re-matched (seed_org_core_aliases.py
    --check, scripts/org-registry-refresh.sh), loudly, never silently orphaned."""
    name = _clean(name)
    if not (actor or "").strip():
        raise ValueError("removing an alias must carry an actor")
    await ensure(conn)
    gone = await conn.fetchval(
        "DELETE FROM org_core_aliases WHERE name = $1 AND org_id = $2 RETURNING name",
        name, int(org_id))
    if gone is None:
        raise Refused(f"{name!r} is not an alias of org {org_id}")
    await conn.execute(
        """INSERT INTO wegov_orgs_audit (org_id, action, field, old_value, actor, note)
           VALUES ($1, 'alias_remove', 'alias', $2, $3, $4)""",
        int(org_id), name, actor.strip(), (note or "").strip() or None)
    return {"removed": True, "name": name, "org_id": int(org_id)}
