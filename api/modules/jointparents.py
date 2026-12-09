"""Organizations NYC's registry lists under SEVERAL parents: shown under every one.

⚠⚠ THE DEFECT (measured on prod 2026-10-13). NYC's organization registry (OTI
dataset t3jq-9nkf, which `adopt_nyc_orgs.py` loads weekly into
`nyc_org_enrichment.reports_to`) ships `;`-separated parents for five orgs:

    170010906 Special Narcotics Prosecutor  -> the five District Attorneys
    170100360 Borough Boards                -> the five Borough Presidents
    170010127 FISA, 170010131 OPA,
    170100006 Procurement Policy Board      -> the Mayor and the Comptroller

`wegov_orgs.parent_org_id` holds ONE parent (`adopt_nyc_orgs.first_parent` takes
the first), so the site showed Special Narcotics as part of the Bronx DA alone and
FISA/OPA/PPB as the Mayor's alone.

OWNER DECISION (2026-10-13): "Show under every parent". `parent_org_id` stays the
single stored parent (code that needs one keeps working); every SITE surface that
shows an org's parent or children uses the full set this module derives:
the org chart (the org under EACH parent, marked "jointly with ..."), and the org
profile header ("Jointly overseen by A, B, C").

DATA-DRIVEN: nothing here names the five orgs. A sixth multi-parent row in a
future registry refresh resolves the same way. If the registry table is absent or
unreadable, `load()` returns {} and every surface falls back to `parent_org_id`
exactly as before.

RESOLUTION (a registry parent NAME -> one live org id), the same order
`adopt_nyc_orgs.wire_parents` uses for the first parent:
  1. `ALIASES` -- the registry's free-text spellings that match no registry name
     (`Bronx County District Attorney's Office`). Owned HERE; adopt_nyc_orgs
     imports it, so one alias table serves both the stored parent and the set.
  2. the registry's own name for a linked org (`nyc_org_enrichment.oti_name`), so
     `Office of the Mayor` finds our `Mayor's Office`;
  3. our own `name` / `display_name`, compared through `norm()`.
A name that does not resolve cleanly (no match, or two different live orgs) is
dropped, never guessed. An org whose list resolves to fewer than two distinct
parents is not joint: it keeps its stored parent.

Pure functions (`norm`, `split_parents`, `build_name_index`, `resolve`) are
tested directly; `load()` is the one database entry point and caches for an hour
(the registry refreshes weekly).
"""

import logging
import re
import time

logger = logging.getLogger(__name__)

# ⚠ OTI's `reports_to` is FREE TEXT that does not reliably reference OTI's own
# `name` field (11 of 35 distinct values matched no OTI name when measured).
# Only unambiguous rewrites go here -- each resolves to exactly ONE org.
# Deliberately absent, because guessing a parent is worse than leaving it empty:
#   'Deputy Mayor for Administration and Chief of Staff'  no such org
#   'Deputy Mayor for Communications'                     no such org
#   "Mayor's Community Affairs Unit"                      no such org
#   'Deputy Mayor of Housing Economic and Workforce Development'  a typo'd
#       variant that could mean either of two real Deputy Mayors
# ⚠ NOT aliased: `Deputy Mayor for Public Safety` -> `Deputy Mayor for Community
# Safety`. A human explicitly REJECTED that pair in the crosswalk review (they
# are different offices), and this map must not quietly reinstate it.
ALIASES = {
    "Mayor": "Office of the Mayor",
    "Chief of Staff": "Chief of Staff to the Mayor",
    "City Council": "New York City Council",
    "Bronx County District Attorney's Office": "Bronx District Attorney's Office",
    # Richmond County IS Staten Island -- the same borough/county equivalence
    # build_nyc_org_crosswalk.py encodes for the DAs.
    "Office of the District Attorney Richmond County":
        "Staten Island District Attorney's Office",
    "Deputy Mayor for Strategic Initiatives":
        "Deputy Mayor for Strategic Policy Initiatives",
}

CACHE_SECONDS = 3600
FAILED_CACHE_SECONDS = 60
_cache = {"at": 0.0, "ttl": 0, "value": None}


def norm(s) -> str:
    """Loose comparison key for an org name.

    ⚠ Apostrophes are DROPPED, not spaced: `Mayor's` -> `MAYORS`, never `MAYOR S`
    (the #147 lesson). Shared with adopt_nyc_orgs.py, which imports it."""
    s = (s or "").upper().replace("&", " AND ").replace("’", "'").replace("'", "")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def split_parents(reports_to) -> list:
    """The registry ships several parents in one field, `;`-separated."""
    return [p.strip() for p in str(reports_to or "").split(";") if p.strip()]


def build_name_index(registry_rows, org_rows) -> dict:
    """{norm(name): org_id} for resolving a registry parent name.

    registry_rows: [{"oti_name", "org_id"}] -- the registry's own name for each
                   linked org; these WIN (adopt_nyc_orgs resolves through the
                   crosswalk first for the same reason).
    org_rows:      [{"id", "name", "display_name"}] -- LIVE orgs only.
    A key that two different orgs claim at the same level is ambiguous and is
    left out, so it can never resolve to the wrong body."""
    live = {int(r["id"]) for r in org_rows}

    def _level(pairs):
        out, bad = {}, set()
        for name, oid in pairs:
            k = norm(name)
            if not k or oid is None:
                continue
            oid = int(oid)
            if k in out and out[k] != oid:
                bad.add(k)
            out.setdefault(k, oid)
        return {k: v for k, v in out.items() if k not in bad}

    reg = _level((r.get("oti_name"), r.get("org_id")) for r in registry_rows
                 if r.get("org_id") is not None and int(r["org_id"]) in live)
    ours = _level([(r.get("name"), r["id"]) for r in org_rows]
                  + [(r.get("display_name"), r["id"]) for r in org_rows])
    index = dict(ours)
    index.update(reg)
    return index


def resolve(reports_to_by_org, name_index) -> dict:
    """{org_id: [parent ids, in the registry's order]} for every org whose
    registry entry names two or more parents that resolve to two or more
    DISTINCT live orgs other than itself. Everything else is absent: it keeps
    its stored `parent_org_id`."""
    out = {}
    for org_id, reports_to in (reports_to_by_org or {}).items():
        names = split_parents(reports_to)
        if len(names) < 2:
            continue
        ids = []
        for n in names:
            pid = name_index.get(norm(ALIASES.get(n, n)))
            if pid is not None and int(pid) != int(org_id) and int(pid) not in ids:
                ids.append(int(pid))
        if len(ids) >= 2:
            out[int(org_id)] = ids
    return out


def parent_ids(joint: dict, org_id, stored_parent) -> list:
    """Every parent an org is shown under: the registry's set when it is joint,
    else the stored `parent_org_id` (or none)."""
    try:
        several = (joint or {}).get(int(org_id))
    except (TypeError, ValueError):
        several = None
    if several:
        return list(several)
    return [int(stored_parent)] if stored_parent is not None else []


async def load(pg) -> dict:
    """{org_id: [parent ids]} for the jointly overseen orgs, from the registry.

    `pg` has `select_safe(sql, params)` returning a list of dicts. Cached for an
    hour; a failure (no `nyc_org_enrichment` table, a database blip) returns {}
    -- every surface then shows `parent_org_id` exactly as before -- and is
    retried after a minute rather than an hour."""
    now = time.monotonic()
    if _cache["value"] is not None and now - _cache["at"] < _cache["ttl"]:
        return _cache["value"]
    try:
        multi = await pg.select_safe(
            "SELECT org_id, reports_to FROM nyc_org_enrichment "
            "WHERE reports_to LIKE '%;%' ORDER BY org_id, nyc_record_id", [])
        if multi:
            reg = await pg.select_safe(
                "SELECT org_id, oti_name FROM nyc_org_enrichment "
                "WHERE coalesce(oti_name, '') <> ''", [])
            orgs = await pg.select_safe(
                "SELECT id, name, display_name FROM wegov_orgs WHERE retired_at IS NULL", [])
            by_org = {}
            for r in multi:
                by_org.setdefault(int(r["org_id"]), r.get("reports_to"))
            value = resolve(by_org, build_name_index(reg, orgs))
        else:
            value = {}
        ttl = CACHE_SECONDS
    except Exception as e:  # noqa: BLE001 -- the fallback IS the stored parent
        logger.warning("[jointparents] registry unavailable, showing the stored parent: %s",
                       f"{type(e).__name__}: {e}")
        value, ttl = {}, FAILED_CACHE_SECONDS
    _cache.update(at=now, ttl=ttl, value=value)
    return value


def reset_cache() -> None:
    _cache.update(at=0.0, ttl=0, value=None)
