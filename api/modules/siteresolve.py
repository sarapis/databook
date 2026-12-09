"""A question's RESOLUTION (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.3; docs/CONTRIBUTION-LOOP-PLAN.md
§3): what was decided, in a sentence or two, that may cite the answers and tasks it rests on.
It closes the loop: every answerer of the question hears it, and the people of each open task
waiting on it are told it moved.

One row per question in `project_site_question_resolution`, written by the project's MANAGERS
only, through `resolve()` and `reopen()` here (the one write path), each with an event in
`project_site_question_resolution_event`, so a reopened question keeps its history.

⚠ THE ONE READ: `apply()` folds the rows into a live manifest as each question's
`resolution` ({text, cites, resolved_at}) and fills its `resolved` slot when the content left it
empty (with the question's own page, a site-relative link), so every reader that already asks
"is it resolved?" (the list, the waiting counts, the reminders, the connector) agrees without
a content republish. A question resolved in its content (`resolved: "#passage"`) keeps that.

The resolution is the project's public statement about a question as public as the question:
it is read only through a viewer's manifest (projectsites.for_viewer drops a question the viewer
may not see, and its resolution with it). A cited task is shown as the reader may see tasks.

⚠ Not for the open MCP: ensure_schema REVOKEs both tables from `databook_mcp` and checks.
"""
from __future__ import annotations

import json
import re

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("project_site_question_resolution", "project_site_question_resolution_event")
MAX_TEXT = 600
MAX_CITES = 20
CITE_KINDS = ("answer", "task")
_LOCK = 7_310_416

DDL = """
CREATE TABLE IF NOT EXISTS project_site_question_resolution (
    project      text NOT NULL,
    slug         text NOT NULL,
    text         text NOT NULL CHECK (length(text) BETWEEN 1 AND 600),
    cites        jsonb NOT NULL DEFAULT '[]'::jsonb,
    resolved_by  bigint NOT NULL,
    resolved_at  timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project, slug)
);
CREATE TABLE IF NOT EXISTS project_site_question_resolution_event (
    id         bigserial PRIMARY KEY,
    project    text NOT NULL,
    slug       text NOT NULL,
    kind       text NOT NULL CHECK (kind IN ('resolved', 'edited', 'reopened')),
    text       text,
    cites      jsonb,
    person_id  bigint NOT NULL,
    at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_project_site_question_resolution_event ON project_site_question_resolution_event (project, slug, at)
"""
_ready = False
_role = False


class Invalid(ValueError):
    """Refused before anything is stored. The message is shown to the person."""


async def ensure_schema(conn) -> bool:
    """Create the tables and REVOKE them from the open MCP's role, ONCE per process, then prove
    the REVOKE took. Returns whether that role exists."""
    global _ready, _role
    if _ready:
        return _role
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK)
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            await conn.execute(stmt)
        role = await mcpprivate.revoke(conn, TABLES)
    _ready, _role = True, role
    return role


# ── pure rules ───────────────────────────────────────────────────────────────

def _slug_of(q: dict) -> str:
    return q.get("slug") or str(q.get("id") or "").partition(":")[2]


def check(text, cites, answer_ids, task_numbers) -> tuple:
    """(text, cites) validated. `answer_ids`: the published answers on THIS question (a resolution
    cites only those); `task_numbers`: the project's task numbers the writer may read."""
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    if not text:
        raise Invalid("say what was decided: a resolution is a sentence or two")
    if len(text) > MAX_TEXT:
        raise Invalid(f"a resolution is at most {MAX_TEXT} characters")
    out, seen = [], set()
    for c in cites or []:
        if not isinstance(c, dict):
            raise Invalid("a citation is an answer or a task")
        kind = str(c.get("kind") or "").strip()
        ref = re.sub(r"\D", "", str(c.get("ref") or ""))
        if kind not in CITE_KINDS or not ref:
            raise Invalid("a citation is an answer (its number) or a task (T5)")
        n = int(ref)
        if kind == "answer" and n not in {int(a) for a in answer_ids}:
            raise Invalid(f"answer {n} is not a published answer to this question")
        if kind == "task" and n not in {int(t) for t in task_numbers}:
            raise Invalid(f"there is no task T{n} you can see")
        if (kind, n) not in seen:
            seen.add((kind, n))
            out.append({"kind": kind, "ref": n})
    if len(out) > MAX_CITES:
        raise Invalid(f"a resolution cites at most {MAX_CITES} answers and tasks")
    return text, out


def apply(manifest: dict, rows) -> dict:
    """THE ONE READ: the live manifest with each question's resolution folded in (a copy; the
    stored manifest is never changed). `rows`: this project's resolution rows."""
    by = {r["slug"]: r for r in rows or []}
    if not by:
        return manifest
    out = dict(manifest)
    qs = []
    for q in manifest.get("questions") or []:
        r = by.get(_slug_of(q))
        if r is not None:
            q = dict(q)
            cites = r["cites"]
            cites = json.loads(cites) if isinstance(cites, str) else list(cites or [])
            at = r["resolved_at"]
            q["resolution"] = {"text": r["text"], "cites": cites,
                               "resolved_at": at.isoformat() if hasattr(at, "isoformat") else str(at)}
            if not q.get("resolved") and q.get("number") is not None:
                q["resolved"] = f"/questions/{int(q['number'])}"
        qs.append(q)
    out["questions"] = qs
    return out


# ── reading ──────────────────────────────────────────────────────────────────

async def rows_of(conn, project: str) -> list:
    await ensure_schema(conn)
    return [dict(r) for r in await conn.fetch(
        "SELECT slug, text, cites, resolved_by, resolved_at, updated_at FROM project_site_question_resolution "
        "WHERE project = $1", project)]


async def rows_for(conn, projects) -> dict:
    """{project: [rows]} for several projects in one query (the /sites index)."""
    await ensure_schema(conn)
    out: dict = {}
    for r in await conn.fetch(
            "SELECT project, slug, text, cites, resolved_by, resolved_at, updated_at FROM project_site_question_resolution "
            "WHERE project = ANY($1::text[])", sorted(set(projects))):
        out.setdefault(r["project"], []).append(dict(r))
    return out


async def history(conn, project: str, slug: str) -> list:
    await ensure_schema(conn)
    return [{"kind": r["kind"], "text": r["text"], "at": r["at"].isoformat(), "person_id": r["person_id"]}
            for r in await conn.fetch(
                "SELECT kind, text, person_id, at FROM project_site_question_resolution_event "
                "WHERE project = $1 AND slug = $2 ORDER BY at, id", project, slug)]


# ── writing (managers only) ──────────────────────────────────────────────────

def _require_manager(access: dict) -> None:
    if not (access or {}).get("manager"):
        raise PermissionError("only this project's managers resolve its questions")


async def resolve(conn, project: str, slug: str, person_id: int, access: dict, text, cites,
                  answer_ids=(), task_numbers=()) -> dict:
    """Resolve a question, or change its resolution. Returns {row, first}: `first` is True when it
    was open until now (the caller then tells its answerers and its waiting tasks' people)."""
    _require_manager(access)
    text, cites = check(text, cites, answer_ids, task_numbers)
    await ensure_schema(conn)
    async with conn.transaction():
        before = await conn.fetchrow("SELECT text, cites FROM project_site_question_resolution "
                                     "WHERE project = $1 AND slug = $2 FOR UPDATE", project, slug)
        if before is not None and before["text"] == text and json.loads(before["cites"]) == cites:
            r = await conn.fetchrow("SELECT * FROM project_site_question_resolution WHERE project = $1 AND slug = $2",
                                    project, slug)
            return {"row": dict(r), "first": False, "changed": False}
        r = await conn.fetchrow(
            "INSERT INTO project_site_question_resolution (project, slug, text, cites, resolved_by) "
            "VALUES ($1, $2, $3, $4::jsonb, $5) ON CONFLICT (project, slug) DO UPDATE "
            "SET text = EXCLUDED.text, cites = EXCLUDED.cites, updated_at = now() RETURNING *",
            project, slug, text, json.dumps(cites), person_id)
        await conn.execute(
            "INSERT INTO project_site_question_resolution_event (project, slug, kind, text, cites, person_id) "
            "VALUES ($1, $2, $3, $4, $5::jsonb, $6)",
            project, slug, "edited" if before is not None else "resolved", text, json.dumps(cites), person_id)
    return {"row": dict(r), "first": before is None, "changed": True}


async def reopen(conn, project: str, slug: str, person_id: int, access: dict) -> bool:
    """Reopen a resolved question: its row goes, its history stays. False when it was not resolved
    here (a question resolved in its content is reopened by editing the content)."""
    _require_manager(access)
    await ensure_schema(conn)
    async with conn.transaction():
        gone = await conn.fetchrow("DELETE FROM project_site_question_resolution WHERE project = $1 AND slug = $2 "
                                   "RETURNING text", project, slug)
        if gone is None:
            return False
        await conn.execute(
            "INSERT INTO project_site_question_resolution_event (project, slug, kind, text, person_id) "
            "VALUES ($1, $2, 'reopened', $3, $4)", project, slug, gone["text"], person_id)
    return True
