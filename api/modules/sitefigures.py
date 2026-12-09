"""The figures gate for project sites (PROJECT-SITES-PLAN decision 50; parity item 5):
"never type a count". A number in prose marked `<i data-figure="key">689</i>` (the compiler
lists them in manifest.figures) must equal the project's MEASUREMENT of that key, or the
build is refused: a save, a preview and a publish all build.

The measurements, per project, are the collab sites' format (`figures.export.json`:
{generated_from, generated_at, figures: {key: value}}), stored as a row and replaced whole
by an editor (or a job's export); plus the site's own counts, always available
(`counts.documents`, `counts.questions`, `counts.visible`, `counts.open`, `counts.resolved`,
as collab-template's scripts/export-figures.mjs computes them).

The comparison is collab-template's test/detectors.js `driftedFigures`, so a site that
moves keeps the rule it had: thousands separators and spaces are ignored (6,025 is 6025),
nothing else is, and a key nothing measures is an ERROR, never a quiet pass (a typo in a
key must not switch the guarantee off for that number).
"""
from __future__ import annotations

import json
import re

KEY = re.compile(r"^[A-Za-z0-9_.\-]{1,120}$")
MAX_FIGURES = 2000

DDL = """
CREATE TABLE IF NOT EXISTS project_site_figures (
    project        text PRIMARY KEY,
    figures        json NOT NULL,            -- {key: value}
    generated_from text,
    generated_at   text,
    updated_at     timestamptz NOT NULL DEFAULT now(),
    updated_by     text
);
"""


def builtin(manifest: dict) -> dict:
    c = manifest.get("counts") or {}
    return {f"counts.{k}": c[k] for k in ("documents", "questions", "visible", "open", "resolved") if k in c}


def _norm(v) -> str:
    return re.sub(r"[,\s _]", "", str(v))


def drifted(marked: list, known: dict) -> list:
    """Every marked figure that does not equal its measurement, in words for the editor."""
    out = []
    for f in marked or []:
        key, text, doc = f.get("key"), f.get("text"), f.get("doc")
        if key not in known:
            out.append(f'{doc} states a figure "{key}", which nothing measures: add it to the '
                       "project's figures, or the number is unguarded")
        elif _norm(text) != _norm(known[key]):
            out.append(f'{doc} says {json.dumps(text)} for "{key}" and the measurement is {json.dumps(str(known[key]))}')
    return out


def clean_export(data) -> dict:
    """A figures export (the collab format) -> what is stored, or ValueError saying why not."""
    if not isinstance(data, dict) or not isinstance(data.get("figures"), dict):
        raise ValueError('a figures export is {"figures": {"key": value, ...}}, optionally with generated_from and generated_at')
    figs = data["figures"]
    if not figs:
        # An empty export would make every marked figure fail at once, or, worse, be read as
        # "nothing to check": refuse it, as the template refuses to write one.
        raise ValueError("the export has no figures: check where the measurements are read from")
    if len(figs) > MAX_FIGURES:
        raise ValueError(f"at most {MAX_FIGURES} figures")
    for k, v in figs.items():
        if not KEY.match(str(k)):
            raise ValueError(f"{k!r} is not a figure key (letters, digits, . _ -)")
        if not isinstance(v, (int, float, str)) or isinstance(v, bool):
            raise ValueError(f'"{k}" must be a number or a string')
    return {"figures": figs, "generated_from": str(data.get("generated_from") or "")[:300] or None,
            "generated_at": str(data.get("generated_at") or "")[:40] or None}


async def ensure_tables(conn) -> None:
    await conn.execute(DDL)


async def load(conn, project: str) -> dict | None:
    r = await conn.fetchrow("SELECT figures, generated_from, generated_at, updated_at::text AS updated_at, updated_by "
                            "FROM project_site_figures WHERE project = $1", project)
    if r is None:
        return None
    figs = r["figures"]
    return {"figures": json.loads(figs) if isinstance(figs, str) else figs, "generated_from": r["generated_from"],
            "generated_at": r["generated_at"], "updated_at": r["updated_at"], "updated_by": r["updated_by"]}


async def save(conn, project: str, export: dict, by: str) -> None:
    await conn.execute(
        "INSERT INTO project_site_figures (project, figures, generated_from, generated_at, updated_by) "
        "VALUES ($1, $2::json, $3, $4, $5) ON CONFLICT (project) DO UPDATE SET figures = EXCLUDED.figures, "
        "generated_from = EXCLUDED.generated_from, generated_at = EXCLUDED.generated_at, updated_at = now(), "
        "updated_by = EXCLUDED.updated_by",
        project, json.dumps(export["figures"]), export.get("generated_from"), export.get("generated_at"), by)


async def known(conn, project: str, manifest: dict) -> dict:
    """Every measurement a build of this project is checked against."""
    try:
        stored = await load(conn, project)
    except Exception as e:                      # noqa: BLE001 - the table before its first DDL
        if type(e).__name__ != "UndefinedTableError":
            raise
        stored = None
    return {**builtin(manifest), **((stored or {}).get("figures") or {})}
