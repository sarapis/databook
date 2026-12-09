"""Answers and comments on project sites (docs/PROJECT-SITES-PLAN.md, phase 2).

A signed-in person (any verified, active one: the `person` tier, called a
commenter on the sites) may ANSWER a public question or COMMENT on a document of
a project's live version. Both show at once (decision 16); a project's reviewers
moderate after the fact, in the `site-comments` review queue
(reviewqueue.SiteCommentsQueue): Keep, Hide, or Hide as spam. A reviewer can also
SUSPEND one person's commenting on a project without touching their account
(decision 11).

⚠ Its OWN table, not `annotation_submission` (decision 14 said "reuse the
volunteer-annotation system"; what is reused is its review queue, its public
credit rule and Contributions). Every reader of annotation_submission (the trust
record in taskanswers.track_record, the contract-annotations queue, the
dashboards) counts it as contract contributions with no target filter, and an
answer on a project site is none of those. A separate table cannot be
miscounted by a reader that forgot a filter.

⚠ What a target may be is read from the LIVE version's manifest, never from
the request: a question that is hidden, members-only or gone, or a document that
is a partial or gone, takes nothing. Members-only questions open with private
projects (phase 5): until then nobody answers one, so no answer to one can reach
a non-member.

⚠ `person_id` is the `accounts` database's (another database, so no foreign
key). Public credit is annotate.credits: the display name only for a person who
opted in, else "a Databook User".
"""
from __future__ import annotations

import re

try:                                                    # where a site lives (site_root)
    import projectsites as ps
except ImportError:                                     # pragma: no cover
    from modules import projectsites as ps

QUEUE = "site-comments"
# An answer is on a question; a comment is on a document or, since 2026-10-12, on an
# ARTIFACT (decision 22): one of the analysis pages the project lists, or its Home.
KINDS = ("question", "document", "artifact")
STATUSES = ("published", "hidden")
# A PRIVATE answer (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §9 R2): "Send privately to the project team".
# ⚠ Fail closed: its status is 'team', so every reader that shows answers (they all read
# status = 'published') leaves it out without a change; only for_team() reads it, for the project's
# managers and its author. Its `private` flag remembers it, so a moderator's Keep (even on a hidden
# one) restores it to the team and NEVER publishes it (set_status). A task made from it is a
# managers-only task by the existing rule (sitetasks.hidden_comments: any answer not published).
TEAM = "team"
MAX_BODY = 2000
MIN_BODY = 2
# Per person, over every project (plan, "Who can do what": about 20 a day,
# suggested). Enough for a real session of answering; a script hits it at once.
DAILY_LIMIT = 20
ANONYMOUS_CREDIT = "a Databook User"

DDL = """
CREATE TABLE IF NOT EXISTS project_site_comment (
    id           bigserial PRIMARY KEY,
    project      text NOT NULL,
    target_kind  text NOT NULL CHECK (target_kind IN ('question', 'document', 'artifact')),
    target_id    text NOT NULL,
    person_id    bigint NOT NULL,
    body         text NOT NULL,
    status       text NOT NULL DEFAULT 'published' CHECK (status IN ('published', 'hidden', 'team')),
    version_id   bigint,
    created_at   timestamptz NOT NULL DEFAULT now(),
    moderated_at timestamptz,
    moderated_by text
);
CREATE INDEX IF NOT EXISTS idx_project_site_comment_target
    ON project_site_comment (project, target_kind, target_id) WHERE status = 'published';
CREATE INDEX IF NOT EXISTS idx_project_site_comment_person
    ON project_site_comment (person_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_project_site_comment_recent
    ON project_site_comment (created_at DESC);
CREATE TABLE IF NOT EXISTS project_site_suspension (
    id           bigserial PRIMARY KEY,
    person_id    bigint NOT NULL,
    project      text NOT NULL,
    reason       text NOT NULL,
    suspended_by text NOT NULL,
    suspended_at timestamptz NOT NULL DEFAULT now(),
    lifted_by    text,
    lifted_at    timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_site_suspension_current
    ON project_site_suspension (person_id, project) WHERE lifted_at IS NULL
"""
# ⚠ No ';' inside DDL except between statements: ensure_schema splits on it.
_ready = False


# Changes to a table that already exists (CREATE ... IF NOT EXISTS leaves it as it
# was). Each is ONE statement, run after DDL, and does nothing once applied: the
# constraint is altered only while its definition still lacks the new kind, so a
# restart never takes the table's lock again.
MIGRATIONS = [
    # How an answer arrived (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10.2): NULL, the page's form or the
    # connector; 'email', a reply to a suggestion email (modules/sitereplies). Managers see it.
    "ALTER TABLE project_site_comment ADD COLUMN IF NOT EXISTS via text",
    # A private answer (R2): see TEAM. The flag is what set_status reads; status is what every reader reads.
    "ALTER TABLE project_site_comment ADD COLUMN IF NOT EXISTS private boolean NOT NULL DEFAULT false",
    """DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM pg_constraint
                 WHERE conrelid = 'project_site_comment'::regclass
                   AND conname = 'project_site_comment_status_check'
                   AND pg_get_constraintdef(oid) NOT LIKE '%team%') THEN
        ALTER TABLE project_site_comment DROP CONSTRAINT project_site_comment_status_check;
        ALTER TABLE project_site_comment ADD CONSTRAINT project_site_comment_status_check
          CHECK (status IN ('published', 'hidden', 'team'));
      END IF;
    END $$""",
    """DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM pg_constraint
                 WHERE conrelid = 'project_site_comment'::regclass
                   AND conname = 'project_site_comment_target_kind_check'
                   AND pg_get_constraintdef(oid) NOT LIKE '%artifact%') THEN
        ALTER TABLE project_site_comment DROP CONSTRAINT project_site_comment_target_kind_check;
        ALTER TABLE project_site_comment ADD CONSTRAINT project_site_comment_target_kind_check
          CHECK (target_kind IN ('question', 'document', 'artifact'));
      END IF;
    END $$""",
]


async def ensure_schema(conn) -> None:
    global _ready
    if _ready:
        return
    for stmt in [s.strip() for s in DDL.split(";") if s.strip()] + MIGRATIONS:
        await conn.execute(stmt)
    _ready = True


class Invalid(ValueError):
    """Refused before anything is stored. The message is shown to the person."""


class RateLimited(Exception):
    pass


class Suspended(Exception):
    pass


# ── rules (pure) ─────────────────────────────────────────────────────────────

def clean_body(text) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or "")).strip()
    return text[:MAX_BODY]


def question_slug(question: dict) -> str:
    """A question's key: its `slug`, the part of its id after `<project>:`. Frozen
    by the project's questions.lock, as its number is."""
    return question.get("slug") or str(question.get("id") or "").split(":", 1)[-1]


def target_error(manifest: dict, kind: str, target_id: str) -> str | None:
    """Why this target takes no answer or comment, or None when it does."""
    if kind == "question":
        q = next((q for q in manifest.get("questions") or [] if question_slug(q) == target_id), None)
        if q is None or q.get("hidden"):
            return "no such question"
        # ⚠ PHASE 5 (2026-10-18): a members-only question is answered by members. `manifest`
        # is the VIEWER's (projectsites.for_viewer), which holds a members-only question
        # only for a member, so for anyone else it is "no such question" above; its answers
        # reach members only (comments_for_viewer, and the review queue's _members_may_see).
        return None
    if kind == "document":
        d = next((d for d in manifest.get("docs") or [] if d.get("slug") == target_id), None)
        if d is None or d.get("partial"):
            return "no such document"
        return None
    if kind == "artifact":
        return None if target_id in artifact_titles(manifest) else "no such page"
    return f"unknown target {kind!r}"


def artifact_titles(manifest: dict) -> dict:
    """The artifacts a comment may be on, {slug: title}: each the project lists, and
    Home when a Databook page serves it (`project.home`, Digital Services' Overview)."""
    proj = manifest.get("project") or {}
    out = {"home": "Home"} if proj.get("home") else {}
    for a in proj.get("artifacts") or []:
        if isinstance(a, dict) and isinstance(a.get("slug"), str):
            out[a["slug"]] = a.get("title") or a["slug"]
    return out


def check(manifest: dict, kind: str, target_id: str, body) -> dict:
    """The row to store, or Invalid."""
    why = target_error(manifest, kind, (target_id or "").strip())
    if why:
        raise Invalid(why)
    text = clean_body(body)
    if len(text) < MIN_BODY:
        raise Invalid("write something first")
    return {"target_kind": kind, "target_id": target_id.strip(), "body": text}


def anchor(manifest: dict, kind: str, target_id: str) -> str:
    """Where on the site this target is: the question's place on Questions, or the
    document. Relative to the project's root (`/sites/<project>`)."""
    if kind == "question":
        q = next((q for q in manifest.get("questions") or [] if question_slug(q) == target_id), None)
        return f"/questions#q{q['number']}" if q and q.get("number") is not None else "/questions"
    if kind == "artifact" and target_id == "home":
        return "#comments"
    return f"/{target_id}#comments"     # a document, or an artifact: its slug is its path


def label(manifest: dict, kind: str, target_id: str) -> str:
    """What a reviewer or the contributor reads as the target: `Q5` or the title."""
    if kind == "question":
        q = next((q for q in manifest.get("questions") or [] if question_slug(q) == target_id), None)
        return f"Q{q['number']}" if q and q.get("number") is not None else target_id
    if kind == "artifact":
        return artifact_titles(manifest).get(target_id) or target_id
    d = next((d for d in manifest.get("docs") or [] if d.get("slug") == target_id), None)
    return (d or {}).get("title") or target_id


_SLOT = re.compile(r'<div class="q-answers" data-answers-for="([^"]*)"></div>')


def fill_answer_slots(html: str, project: str, counts: dict, numbers: dict) -> str:
    """The compiler leaves an empty answers slot in each question's aside
    (`data-answers-for="<project>:<slug>"`). Fill it with how many answers the
    question has and where to read and give them, on Questions. `counts` and
    `numbers` are keyed by question slug. An unknown slot stays empty."""
    def fill(m):
        qid = m.group(1)
        slug = qid.split(":", 1)[-1]
        if slug not in numbers:
            return m.group(0)
        n = int(counts.get(slug, 0))
        words = "No answers yet" if n == 0 else ("1 answer" if n == 1 else f"{n} answers")
        href = f"{ps.site_root(project)}/questions#q{numbers[slug]}"
        return (f'<div class="q-answers" data-answers-for="{qid}">'
                f'<a href="{href}">{words} · answer on Questions</a></div>')
    return _SLOT.sub(fill, html or "")


# ── storing ──────────────────────────────────────────────────────────────────

async def is_suspended(conn, person_id: int, project: str) -> bool:
    return bool(await conn.fetchval(
        "SELECT 1 FROM project_site_suspension WHERE person_id = $1 AND project = $2 "
        "AND lifted_at IS NULL", person_id, project))


async def submit(conn, person_id: int, project: str, manifest: dict, version_id,
                 kind: str, target_id: str, body, via: str | None = None, private: bool = False) -> dict:
    """Store one answer or comment, published at once, or, `private`, an answer only the project's
    managers read (TEAM; the caller decides who may send one). Refused when the target takes none
    (Invalid), the person is suspended on this project (Suspended), or they reached DAILY_LIMIT
    (RateLimited)."""
    await ensure_schema(conn)
    row = check(manifest, kind, target_id, body)
    if private and row["target_kind"] != "question":
        raise Invalid("only an answer to a question can be sent privately")
    if await is_suspended(conn, person_id, project):
        raise Suspended("a reviewer has suspended your commenting on this project")
    recent = await conn.fetchval(
        "SELECT count(*) FROM project_site_comment WHERE person_id = $1 "
        "AND created_at > now() - interval '1 day'", person_id)
    if recent >= DAILY_LIMIT:
        raise RateLimited(f"{DAILY_LIMIT} answers and comments a day is the limit; try again tomorrow")
    status = TEAM if private else "published"
    new = await conn.fetchrow(
        "INSERT INTO project_site_comment (project, target_kind, target_id, person_id, body, version_id, via, status, private) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING id, created_at",
        project, row["target_kind"], row["target_id"], person_id, row["body"], version_id, via, status, bool(private))
    return {"id": new["id"], "status": status, "private": bool(private), "project": project,
            "created_at": new["created_at"].isoformat(), **row}


# ── reading ──────────────────────────────────────────────────────────────────

async def for_site(conn, project: str, accounts_conn=None, credits=None) -> dict:
    """Every PUBLISHED answer and comment on a project, oldest first:
    {"questions": {slug: [..]}, "documents": {slug: [..]}}. Never a hidden one.
    `credits` is annotate.credits (passed in: this module imports nothing)."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT id, target_kind, target_id, person_id, body, created_at FROM project_site_comment "
        "WHERE project = $1 AND status = 'published' ORDER BY created_at, id", project)
    names = await credits(accounts_conn, [r["person_id"] for r in rows]) if credits else {}
    out: dict = {"questions": {}, "documents": {}, "artifacts": {}}
    bucket = {"question": "questions", "document": "documents", "artifact": "artifacts"}
    for r in rows:
        out[bucket.get(r["target_kind"], "documents")].setdefault(
            r["target_id"], []).append({
                "id": r["id"], "body": r["body"],
                "credit": names.get(r["person_id"], ANONYMOUS_CREDIT),
                "date": r["created_at"].date().isoformat()})
    return out


async def for_team(conn, project: str, slug: str, person_id: int, manager: bool, names=None) -> list:
    """The PRIVATE answers to one question (R2): every one for the project's managers, only the
    reader's own for anyone else. Oldest first; [{id, body, credit, date, mine}]. Never a hidden one.
    The ONE reader of status 'team'; the caller has checked who is asking."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT id, person_id, body, created_at FROM project_site_comment WHERE project = $1 "
        "AND target_kind = 'question' AND target_id = $2 AND status = 'team' "
        + ("" if manager else "AND person_id = $3 ") + "ORDER BY created_at, id",
        *((project, slug) if manager else (project, slug, int(person_id))))
    # `names` (async, ids -> {id: name}): what a manager reads of who sent each, as in a moderation queue.
    names = (await names([r["person_id"] for r in rows])) if names and manager and rows else {}
    return [{"id": r["id"], "body": r["body"], "mine": r["person_id"] == person_id,
             "credit": "You" if r["person_id"] == person_id else names.get(r["person_id"], ANONYMOUS_CREDIT),
             "date": r["created_at"].date().isoformat()} for r in rows]


async def site_weekly(conn, weeks: int, today) -> dict | None:
    """Answers and comments on project sites, site-wide, for /admin/usage (routers/usage.py): how many a week (Monday, UTC), from how many
    people, the last `weeks` weeks, and all time. Counts only, never a row. None while the table does not exist."""
    try:
        import usagestats as us
    except ImportError:                                 # pragma: no cover
        from modules import usagestats as us
    if not await conn.fetchval("SELECT to_regclass('project_site_comment') IS NOT NULL"):
        return None
    weeks_sql, totals_sql = us.weekly_sql("project_site_comment", "created_at")
    return us.weekly(await conn.fetch(weeks_sql, weeks), await conn.fetchrow(totals_sql), weeks, today)


async def status_counts(conn, person_id: int) -> list:
    """A person's own answers and comments on project sites, counted by status, all time (the totals /my and
    /my/contributions print: modules/mydashboard.contribution_totals). Reads no row
    of anyone else's; a table not created yet holds none of theirs."""
    if not await conn.fetchval("SELECT to_regclass('project_site_comment') IS NOT NULL"):
        return []
    return [{"status": r["status"], "check_result": r["check_result"], "n": r["n"]} for r in await conn.fetch(
        "SELECT status, NULL::text AS check_result, count(*) AS n FROM project_site_comment WHERE person_id = $1 GROUP BY 1", person_id)]


async def mine(conn, person_id: int, limit: int = 200) -> list:
    """A person's own answers and comments, newest first, hidden ones included
    (they are told it was hidden)."""
    await ensure_schema(conn)
    # An answer's question by number, so /my/contributions links to the question's own page
    # (an answer stores the question's slug; a retired question keeps its number).
    # The question table belongs to sitecontent: a database without it (a throwaway test one)
    # still lists the answers, with no number, and the page links the project's Questions list.
    has_q = await conn.fetchval("SELECT to_regclass('public.project_site_question') IS NOT NULL")
    rows = await conn.fetch(
        "SELECT c.id, c.project, c.target_kind, c.target_id, c.body, c.status, c.created_at, c.moderated_at, "
        + ("q.number AS question_number FROM project_site_comment c LEFT JOIN project_site_question q "
           "ON c.target_kind = 'question' AND q.project = c.project AND q.slug = c.target_id "
           if has_q else "NULL::int AS question_number FROM project_site_comment c ")
        + "WHERE c.person_id = $1 ORDER BY c.created_at DESC, c.id DESC LIMIT $2",
        person_id, limit)
    return [{"id": r["id"], "project": r["project"], "target_kind": r["target_kind"],
             "target_id": r["target_id"], "question_number": r["question_number"],
             "body": r["body"], "status": r["status"],
             "created_at": r["created_at"].isoformat(),
             "moderated_at": r["moderated_at"].isoformat() if r["moderated_at"] else None}
            for r in rows]


# ── moderating ───────────────────────────────────────────────────────────────

async def set_status(conn, comment_id: int, status: str, actor: str) -> dict:
    """Hide one (`hidden`) or show it again (`published`). Runs inside the review
    router's transaction, with the decision it carries out."""
    if status not in STATUSES:
        raise Invalid(f"unknown status {status!r}")
    if not (actor or "").strip():
        raise Invalid("a moderation must carry who made it")
    await ensure_schema(conn)
    # ⚠ A private answer is never published: showing it again restores it to the team (R2).
    row = await conn.fetchrow(
        "UPDATE project_site_comment SET status = CASE WHEN $2 = 'published' AND private THEN 'team' ELSE $2 END, "
        "moderated_at = now(), moderated_by = $3 WHERE id = $1 RETURNING id, project, status", comment_id, status, actor.strip())
    if row is None:
        raise Invalid(f"no answer or comment {comment_id}")
    return {"id": row["id"], "project": row["project"], "status": row["status"]}


async def suspend(conn, person_id: int, project: str, reason: str, actor: str) -> dict:
    reason = clean_body(reason)[:500]
    if not reason:
        raise Invalid("say why: the person is not told who suspended them, but reviewers read it")
    if not (actor or "").strip():
        raise Invalid("a suspension must carry who made it")
    await ensure_schema(conn)
    row = await conn.fetchrow(
        "INSERT INTO project_site_suspension (person_id, project, reason, suspended_by) "
        "VALUES ($1, $2, $3, $4) ON CONFLICT (person_id, project) WHERE lifted_at IS NULL DO NOTHING "
        "RETURNING id", person_id, project, reason, actor.strip())
    return {"person_id": person_id, "project": project, "suspended": True,
            "already": row is None}


async def lift(conn, person_id: int, project: str, actor: str) -> dict:
    if not (actor or "").strip():
        raise Invalid("lifting a suspension must carry who did it")
    await ensure_schema(conn)
    result = await conn.execute(
        "UPDATE project_site_suspension SET lifted_at = now(), lifted_by = $3 "
        "WHERE person_id = $1 AND project = $2 AND lifted_at IS NULL",
        person_id, project, actor.strip())
    return {"person_id": person_id, "project": project, "lifted": int(result.split()[-1]) > 0}


async def suspensions(conn, project: str, limit: int = 200) -> list:
    """Current suspensions first, then lifted ones, newest first."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT id, person_id, project, reason, suspended_by, suspended_at, lifted_by, lifted_at "
        "FROM project_site_suspension WHERE project = $1 "
        "ORDER BY (lifted_at IS NULL) DESC, suspended_at DESC LIMIT $2", project, limit)
    return [{"id": r["id"], "person_id": r["person_id"], "reason": r["reason"],
             "suspended_by": r["suspended_by"], "suspended_at": r["suspended_at"].isoformat(),
             "lifted_by": r["lifted_by"],
             "lifted_at": r["lifted_at"].isoformat() if r["lifted_at"] else None}
            for r in rows]


# ── an account deleted (owner, 2026-12-04) ──────────────────────────────────

async def forget_person(conn, person_id: int) -> dict:
    """A deleted account's published answers and comments stay, credited by id ("a former
    contributor"); its members-only (team) and hidden ones go. A task made from one that is
    gone reads it as hidden (sitetasks.hidden_comments: "or that are gone")."""
    if not await conn.fetchval("SELECT to_regclass('project_site_comment') IS NOT NULL"):
        return {"deleted": 0}
    rows = await conn.fetch("DELETE FROM project_site_comment WHERE person_id = $1 AND status <> 'published' RETURNING id",
                            person_id)
    return {"deleted": len(rows)}
