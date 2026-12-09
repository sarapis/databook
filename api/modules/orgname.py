"""The name an organization is SHOWN by: the one owner, in SQL and in Python.

`wegov_orgs.name` is a JOIN KEY (routers/org_admin.py, invariant 2: oce._resolve_org_id
matches contracts.agency on UPPER(TRIM(name))), so it keeps the City's published
spelling. `display_name` is the freely editable name a reader sees (NYC's official
name from the OTI registry, and since 2026-12-04 the community boards' "Manhattan
Community Board 8" for the published "Manhattan Community Board # 8": owner decision).
Every surface that prints an org's name prints `shown`; slugs, canonical URLs,
procurement lookups and cache keys stay on `name`.

    orgname.sql("w")    -> coalesce(nullif(btrim(w.display_name), ''), w.name)
    orgname.shown(row)  -> the same rule over a row dict
    orgname.annotate(p) -> each org row of a payload gains `shown_name` (the JS lists read it)

The app's twin is App\\Custom\\OrgName (same rule; test_org_shown_name.py holds both to it
and refuses an inline copy of the rule anywhere else).

Dependency-free so tests load it by path (conftest mocks `modules`).
"""
from __future__ import annotations

import re


def sql(alias: str = "", fallback: str | None = None) -> str:
    """The shown name as a SQL expression over `alias`'s wegov_orgs columns. `fallback`
    (a SQL expression) is used when the org row itself is missing (a LEFT JOIN that
    found none): e.g. the published agency text the row carries."""
    p = f"{alias}." if alias else ""
    tail = f", {fallback}" if fallback else ""
    return f"coalesce(nullif(btrim({p}display_name), ''), {p}name{tail})"


def shown(row) -> str:
    """The shown name of an org row (a dict with `display_name` and/or `name`)."""
    if not isinstance(row, dict):
        return ""
    return (str(row.get("display_name") or "").strip()) or str(row.get("name") or "").strip()


def annotate(out):
    """`out` with `shown_name` on every org row: a `{"rows": [...]}` payload, a bare
    list of rows, or one row (the shapes orgprivate.strip takes). Anything else passes."""
    rows = out.get("rows") if isinstance(out, dict) and isinstance(out.get("rows"), list) else \
        out if isinstance(out, list) else [out] if isinstance(out, dict) else []
    for r in rows:
        if isinstance(r, dict) and ("name" in r or "display_name" in r):
            r["shown_name"] = shown(r)
    return out


def _fold(s) -> str:
    return " ".join(re.sub(r"#", " ", str(s or "")).split()).lower()


def filed_as(row):
    """The register's `name` when it says something the shown name does not, else None.
    "Manhattan Community Board # 8" under "Manhattan Community Board 8" differs only by
    the City's "#", so it is not named again (the owner's ruling: never the "#" form)."""
    if not isinstance(row, dict):
        return None
    name = str(row.get("name") or "").strip()
    return name if name and _fold(name) != _fold(shown(row)) else None


# ── Community boards ────────────────────────────────────────────────────────
# The published register spells them "<Borough> Community Board # <N>"; the owner's
# form is "<Borough> Community Board <N>" (2026-12-04). Boards per borough, from the
# City Charter's 59 community districts.
BOARDS_PER_BOROUGH = {"Manhattan": 12, "Bronx": 12, "Brooklyn": 18, "Queens": 14, "Staten Island": 3}
_CB = re.compile(r"^\s*(manhattan|bronx|brooklyn|queens|staten\s+island)\s+community\s+board\s*"
                 r"(?:#|no\.?|number)?\s*0*(\d{1,2})\s*$", re.I)


def community_board_display(name):
    """"Bronx Community Board # 1" -> "Bronx Community Board 1"; None when `name` is not
    a community board of a real borough and number (the job refuses and reports it)."""
    m = _CB.match(str(name or ""))
    if not m:
        return None
    borough = " ".join(w.capitalize() for w in m.group(1).split())
    n = int(m.group(2))
    if not 1 <= n <= BOARDS_PER_BOROUGH[borough]:
        return None
    return f"{borough} Community Board {n}"
