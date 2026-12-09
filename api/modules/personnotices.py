"""What happened with a person's contributions (docs/CONTRIBUTION-LOOP-PLAN.md §5): the ONE
store every contribution loop writes when an outcome changes, and every reader reads (the
in-site notices, the /my ledger, and, once the Notifications page is live, the digest).

A notice is one row per person, kind and subject (and occurrence: a task closed twice is
two). Kinds so far, each about a site task:
  - `task_made`: a task now comes from your answer, or from a question you answered;
  - `task_closed`: such a task is Done or Dropped (occurrence: its status event's id);
  - `waiting_question_moved` (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.6): a question a task you
    manage or are assigned waits on was first answered, or resolved (occurrence
    `answered:<slug>` / `resolved:<slug>`). A PERSON then moves the task, never a rule;
  - `question_resolved` (§4.3, §4.6): a question you answered was resolved. It is about a
    QUESTION, not a task: `task_id` is NULL and `question` holds its slug; the occurrence is
    the resolution's event id, so a question reopened and resolved again is told again. Its
    recommenders hear it too (`reason` recommended);
  - `recommendation_answered` (§4.6, R3): someone you suggested for a question answered it
    (about the question; occurrence: the answer's id).
Who is told: the authors of the published answers a task comes from (`reason` answer), and
the authors of published answers on a question it comes from (`reason` question): only its
`from` sources, never a question it waits on. For a waiting task, its assignee and the
project's managers (`reason` waiting), whom the caller names. Never the person who made the
change.

⚠ Nothing here is shown as stored. A notice holds no text: its title, note and status are
read from the task when it is read, and a reader shows it only if the person may read that
task NOW (sitetasks' one rule, applied by the caller), so a task made members-only later
drops out of their notices.

⚠ Writes go through `task_made()` / `task_closed()`, called inside sitetasks' own write
transaction, so a task and its notices are written together or not at all. `backfill()`
gives the tasks made before this store existed their notices (2026-11-02), once each: the
UNIQUE key makes a second run a no-op.

DELIVERY (owner, 2026-11-02; §5.5): each person chooses, per kind and per project, how they
hear: Immediately · Daily digest (the default) · Off, in `person_notice_pref`, from the
/my/notifications page. `delivery_for()` is the ONE resolution of a choice. The app sends
(it holds the addresses and the mailer): it asks `due()` for what is waiting, re-checks
each against the read rule, mails it and marks it with `mark_emailed()`. Only notices
from the last SEND_WINDOW_DAYS are ever sent, at most PER_PROJECT_CAP per person and project
in one run; a notice made while its kind was Off is marked when the person turns it back on
(`set_prefs`), so turning email on never sends their history (review 2026-11-20 L9).

⚠ Not for the open MCP: ensure_schema REVOKEs both tables from `databook_mcp` and checks.
"""
from __future__ import annotations

import re

try:
    import readertext as rt
    import sitecomments as sc
except ImportError:                                     # pragma: no cover
    from modules import readertext as rt
    from modules import sitecomments as sc

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("person_notice", "person_notice_pref")
KINDS = ("task_made", "task_closed", "waiting_question_moved", "question_resolved", "recommendation_answered")
KIND_LABELS = {"task_made": "A task was made from your answer, or from a question you answered",
               "task_closed": "A task made from your answer is Done or Dropped",
               "waiting_question_moved": "A question a task of yours waits on was answered or resolved",
               "question_resolved": "A question you answered, or suggested someone for, was resolved",
               "recommendation_answered": "Someone you suggested answered the question"}
REASONS = ("answer", "question", "waiting", "recommended")
# What moved a waiting question: its first answer, or its resolution (§4.3).
MOVES = ("answered", "resolved")
DELIVERIES = ("immediate", "digest", "off")
DELIVERY_LABELS = {"immediate": "Immediately", "digest": "Daily digest", "off": "Off"}
DEFAULT_DELIVERY = "digest"
SEND_WINDOW_DAYS = 14
# The most notices of one person in one project that one run hands the app (review 2026-11-20 L9):
# the newest; the rest wait for the next run, still inside SEND_WINDOW_DAYS.
PER_PROJECT_CAP = 25
ALL = "*"                                   # a preference row for every kind (kind) or every project ('' project)
_LOCK = 7_310_415

DDL = """
CREATE TABLE IF NOT EXISTS person_notice (
    id          bigserial PRIMARY KEY,
    person_id   bigint NOT NULL,
    project     text NOT NULL,
    kind        text NOT NULL,
    task_id     bigint NOT NULL,
    occurrence  text NOT NULL DEFAULT '',
    reason      text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    seen_at     timestamptz,
    emailed_at  timestamptz,
    UNIQUE (person_id, kind, task_id, occurrence)
);
CREATE INDEX IF NOT EXISTS idx_person_notice_person ON person_notice (person_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_person_notice_unemailed ON person_notice (created_at) WHERE emailed_at IS NULL;
CREATE TABLE IF NOT EXISTS person_notice_pref (
    person_id   bigint NOT NULL,
    project     text NOT NULL DEFAULT '',
    kind        text NOT NULL,
    delivery    text NOT NULL CHECK (delivery IN ('immediate', 'digest', 'off')),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (person_id, project, kind)
);
ALTER TABLE person_notice ALTER COLUMN task_id DROP NOT NULL;
ALTER TABLE person_notice ADD COLUMN IF NOT EXISTS question text;
CREATE UNIQUE INDEX IF NOT EXISTS uq_person_notice_question ON person_notice (person_id, kind, project, question, occurrence)
    WHERE task_id IS NULL;
ALTER TABLE person_notice DROP CONSTRAINT IF EXISTS person_notice_subject_check;
ALTER TABLE person_notice ADD CONSTRAINT person_notice_subject_check
    CHECK ((task_id IS NOT NULL) <> (question IS NOT NULL));
ALTER TABLE person_notice DROP CONSTRAINT IF EXISTS person_notice_kind_check;
ALTER TABLE person_notice ADD CONSTRAINT person_notice_kind_check
    CHECK (kind IN ('task_made', 'task_closed', 'waiting_question_moved', 'question_resolved', 'recommendation_answered'));
ALTER TABLE person_notice DROP CONSTRAINT IF EXISTS person_notice_reason_check;
ALTER TABLE person_notice ADD CONSTRAINT person_notice_reason_check CHECK (reason IN ('answer', 'question', 'waiting', 'recommended'));
ALTER TABLE person_notice_pref DROP CONSTRAINT IF EXISTS person_notice_pref_kind_check;
ALTER TABLE person_notice_pref ADD CONSTRAINT person_notice_pref_kind_check
    CHECK (kind IN ('task_made', 'task_closed', 'waiting_question_moved', 'question_resolved', 'recommendation_answered', '*'))
"""
# A pref row's `project` '' means every project; its `kind` '*' every kind.
_ready = False
_role = False

# The people a task's sources reach, and why: an answer it comes from (its author), or a
# question it comes from (everyone with a published answer on it). An answer wins.
_RECIPIENTS = """
SELECT c.person_id, min(CASE WHEN s.kind = 'answer' THEN 'answer' ELSE 'question' END) AS reason
FROM project_site_task_source s
JOIN project_site_comment c ON c.project = s.project AND c.status = 'published' AND (
       (s.kind = 'answer' AND c.id = s.comment_id)
    OR (s.kind = 'question' AND c.target_kind = 'question' AND c.target_id = s.target_id))
WHERE s.task_id = $1 AND s.role = 'from'
GROUP BY c.person_id
"""


async def ensure_schema(conn) -> bool:
    """Create the table and REVOKE it from the open MCP's role, ONCE per process, then prove
    the REVOKE took. Returns whether that role exists."""
    global _ready, _role
    if _ready:
        return _role
    await sc.ensure_schema(conn)
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK)
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            await conn.execute(stmt)
        role = await mcpprivate.revoke(conn, TABLES)
    _ready, _role = True, role
    return role


async def recipients(conn, task_id: int) -> dict:
    """{person_id: 'answer' | 'question'}: who a task's sources reach."""
    return {r["person_id"]: r["reason"] for r in await conn.fetch(_RECIPIENTS, task_id)}


async def _record(conn, kind: str, task_id: int, project: str, actor, occurrence: str = "", at=None) -> int:
    await ensure_schema(conn)
    n = 0
    for pid, reason in (await recipients(conn, task_id)).items():
        if actor is not None and int(pid) == int(actor):
            continue
        done = await conn.fetchval(
            "INSERT INTO person_notice (person_id, project, kind, task_id, occurrence, reason, created_at) "
            "VALUES ($1, $2, $3, $4, $5, $6, coalesce($7, now())) "
            "ON CONFLICT (person_id, kind, task_id, occurrence) DO NOTHING RETURNING id",
            pid, project, kind, task_id, occurrence, reason, at)
        n += done is not None
    return n


async def task_made(conn, task_id: int, project: str, actor) -> int:
    """A task came from these people's answers or questions (made, or a source added).
    Someone already told about it is not told again. Returns how many were told."""
    return await _record(conn, "task_made", task_id, project, actor)


async def task_closed(conn, task_id: int, project: str, actor, event_id: int) -> int:
    """The task is Done or Dropped: its status event `event_id` is the occurrence."""
    return await _record(conn, "task_closed", task_id, project, actor, str(int(event_id)))


async def question_moved(conn, project: str, slug: str, move: str, people_by_task: dict, actor) -> int:
    """A question was first answered, or resolved (`move`): tell each person the caller names
    for each task that waits on it (`people_by_task` {task_id: {person_id, ...}}: the task's
    assignee and the project's managers, read from accounts by the caller). Once per task,
    person and move: a second first answer cannot happen, and a reopened then re-resolved
    question is not announced twice. Never the actor. Returns how many were told."""
    if move not in MOVES:
        raise ValueError(f"a move is one of {MOVES}")
    await ensure_schema(conn)
    n = 0
    for task_id, people in people_by_task.items():
        for pid in sorted({int(p) for p in people if p is not None}):
            if actor is not None and pid == int(actor):
                continue
            done = await conn.fetchval(
                "INSERT INTO person_notice (person_id, project, kind, task_id, occurrence, reason) "
                "VALUES ($1, $2, 'waiting_question_moved', $3, $4, 'waiting') "
                "ON CONFLICT (person_id, kind, task_id, occurrence) DO NOTHING RETURNING id",
                pid, project, int(task_id), f"{move}:{slug}")
            n += done is not None
    return n


async def _question_notice(conn, kind: str, person_id: int, project: str, slug: str, occurrence: str, reason: str) -> bool:
    return await conn.fetchval(
        "INSERT INTO person_notice (person_id, project, kind, task_id, question, occurrence, reason) "
        "VALUES ($1, $2, $3, NULL, $4, $5, $6) ON CONFLICT DO NOTHING RETURNING id",
        int(person_id), project, kind, slug, occurrence, reason) is not None


async def question_resolved(conn, project: str, slug: str, event_id: int, actor, recommenders=()) -> int:
    """A question was resolved (its resolution event `event_id`): tell everyone with a published
    answer on it (`reason` answer) and everyone who recommended someone for it (`reason`
    recommended; the caller names them, siterecommend.recommenders_of), never the actor. Once
    per person and resolution: an answerer who also recommended is told once, as an answerer."""
    await ensure_schema(conn)
    n = 0
    answerers = [r["person_id"] for r in await conn.fetch(
        "SELECT DISTINCT person_id FROM project_site_comment WHERE project = $1 "
        "AND target_kind = 'question' AND target_id = $2 AND status = 'published'", project, slug)]
    told = set()
    for pid, reason in [(p, "answer") for p in answerers] + [(p, "recommended") for p in recommenders]:
        if pid is None or int(pid) in told or (actor is not None and int(pid) == int(actor)):
            continue
        told.add(int(pid))
        n += await _question_notice(conn, "question_resolved", pid, project, slug, str(int(event_id)), reason)
    return n


async def recommendation_answered(conn, project: str, slug: str, comment_id: int, recommenders, actor) -> int:
    """Someone answered a question they were recommended for (R3): tell each recommender, once
    per answer, never the person who answered."""
    await ensure_schema(conn)
    n = 0
    for pid in sorted({int(p) for p in recommenders if p is not None}):
        if actor is not None and pid == int(actor):
            continue
        n += await _question_notice(conn, "recommendation_answered", pid, project, slug, str(int(comment_id)), "recommended")
    return n


async def seen_question(conn, person_id: int, project: str, slug: str) -> None:
    """The person opened the question: its notices are read."""
    await ensure_schema(conn)
    await conn.execute("UPDATE person_notice SET seen_at = now() WHERE person_id = $1 AND project = $2 "
                       "AND question = $3 AND seen_at IS NULL", person_id, project, slug)


async def backfill(conn) -> dict:
    """The notices of tasks made before this store existed (2026-11-02): each task's
    `task_made` dated when it was made, and each Done/Dropped event's `task_closed` dated
    when it happened. Safe to run again: nothing is written twice."""
    await ensure_schema(conn)
    out = {"task_made": 0, "task_closed": 0}
    for t in await conn.fetch("SELECT id, project, created_by, created_at FROM project_site_task ORDER BY id"):
        out["task_made"] += await _record(conn, "task_made", t["id"], t["project"], t["created_by"], at=t["created_at"])
        for e in await conn.fetch(
                "SELECT id, person_id, at FROM project_site_task_event WHERE task_id = $1 AND kind = 'status' "
                "AND to_value IN ('done', 'dropped') ORDER BY at, id", t["id"]):
            out["task_closed"] += await _record(conn, "task_closed", t["id"], t["project"], e["person_id"],
                                                str(e["id"]), at=e["at"])
    return out


async def of_person(conn, person_id: int, project: str | None = None, unseen: bool = False, limit: int = 200) -> list:
    """A person's notices, newest first, with what the caller needs to apply the read rule
    (`task_id`, `project`) and to say it (`note` of a closing event). UNFILTERED: the
    caller keeps only those whose task the person may read now."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT n.id, n.project, n.kind, n.task_id, n.question, n.occurrence, n.reason, n.created_at, n.seen_at, n.emailed_at, "
        "       e.to_value AS closed_as, e.note "
        "FROM person_notice n "
        "LEFT JOIN project_site_task_event e ON n.kind = 'task_closed' AND e.id::text = n.occurrence "
        "WHERE n.person_id = $1 AND ($2::text IS NULL OR n.project = $2) AND (NOT $3 OR n.seen_at IS NULL) "
        "ORDER BY n.created_at DESC, n.id DESC LIMIT $4", person_id, project, unseen, limit)
    return [{"id": r["id"], "project": r["project"], "kind": r["kind"], "task_id": r["task_id"], "question": r["question"],
             "reason": r["reason"], "created_at": r["created_at"].isoformat(), "occurrence": r["occurrence"],
             "seen": r["seen_at"] is not None, "emailed": r["emailed_at"] is not None,
             "closed_as": r["closed_as"], "note": r["note"]} for r in rows]


async def seen_task(conn, person_id: int, task_id: int) -> None:
    """The person opened the task: its notices are read."""
    await ensure_schema(conn)
    await conn.execute("UPDATE person_notice SET seen_at = now() WHERE person_id = $1 AND task_id = $2 "
                       "AND seen_at IS NULL", person_id, task_id)


# ── delivery (§5.5) ──────────────────────────────────────────────────────────

def delivery_for(prefs: dict, project: str, kind: str) -> str:
    """THE resolution of a person's choice for one notice. `prefs` is {(project, kind):
    delivery}. The most specific row wins: this project and kind, this project, this kind
    everywhere, everything; else the default, a daily digest."""
    for key in ((project, kind), (project, ALL), ("", kind), ("", ALL)):
        if key in prefs:
            return prefs[key]
    return DEFAULT_DELIVERY


async def prefs_of(conn, person_id: int) -> dict:
    """{(project, kind): delivery} as the person chose."""
    await ensure_schema(conn)
    return {(r["project"], r["kind"]): r["delivery"] for r in await conn.fetch(
        "SELECT project, kind, delivery FROM person_notice_pref WHERE person_id = $1", person_id)}


class Invalid(ValueError):
    """A choice that is not one. The message is shown to the person."""


def check_pref(row) -> tuple:
    """(project, kind, delivery or None) from one row the person sent; None removes the row
    (back to what the wider choice says)."""
    if not isinstance(row, dict):
        raise Invalid("a choice names a kind, a project and how to hear")
    project = str(row.get("project") or "").strip()
    kind = str(row.get("kind") or ALL).strip()
    delivery = row.get("delivery")
    delivery = None if delivery in (None, "", "default") else str(delivery).strip()
    if kind not in KINDS + (ALL,):
        raise Invalid(f"a kind is one of: {', '.join(KINDS)}")
    if delivery is not None and delivery not in DELIVERIES:
        raise Invalid(f"how to hear is one of: {', '.join(DELIVERIES)}")
    if project and (len(project) > 100 or not project.replace("-", "").isalnum()):
        raise Invalid("no such project")
    return project, kind, delivery


async def set_prefs(conn, person_id: int, rows: list) -> dict:
    """Save a person's choices (each row checked first: one bad row saves nothing).

    A notice made while its kind was Off is never emailed later: turning email back on sends
    what happens from then on, not the last SEND_WINDOW_DAYS of history (review 2026-11-20 L9,
    a judgement call). Such notices are marked as emailed here, in the same transaction; they
    stay on the person's notices list (`seen_at` is untouched)."""
    checked = [check_pref(r) for r in rows or []]
    await ensure_schema(conn)
    read = ("SELECT project, kind, delivery FROM person_notice_pref WHERE person_id = $1")
    async with conn.transaction():
        before = {(r["project"], r["kind"]): r["delivery"] for r in await conn.fetch(read, person_id)}
        for project, kind, delivery in checked:
            if delivery is None:
                await conn.execute("DELETE FROM person_notice_pref WHERE person_id = $1 AND project = $2 AND kind = $3",
                                   person_id, project, kind)
            else:
                await conn.execute(
                    "INSERT INTO person_notice_pref (person_id, project, kind, delivery) VALUES ($1, $2, $3, $4) "
                    "ON CONFLICT (person_id, project, kind) DO UPDATE SET delivery = EXCLUDED.delivery, updated_at = now()",
                    person_id, project, kind, delivery)
        after = {(r["project"], r["kind"]): r["delivery"] for r in await conn.fetch(read, person_id)}
        held = [r["id"] for r in await conn.fetch(
                    "SELECT id, project, kind FROM person_notice WHERE person_id = $1 AND emailed_at IS NULL", person_id)
                if delivery_for(before, r["project"], r["kind"]) == "off"
                and delivery_for(after, r["project"], r["kind"]) != "off"]
        if held:
            await conn.execute("UPDATE person_notice SET emailed_at = now() WHERE id = ANY($1::bigint[]) AND emailed_at IS NULL",
                               held)
    return await prefs_of(conn, person_id)


async def stop_all(conn, person_id: int) -> None:
    """The email's "stop all of these" link: every kind Off, everywhere, project choices too."""
    await ensure_schema(conn)
    async with conn.transaction():
        await conn.execute("DELETE FROM person_notice_pref WHERE person_id = $1", person_id)
        await conn.execute("INSERT INTO person_notice_pref (person_id, project, kind, delivery) VALUES ($1, '', '*', 'off')",
                           person_id)


async def due(conn, mode: str) -> dict:
    """{person_id: [notice, ...]}: the notices not yet emailed, from the last
    SEND_WINDOW_DAYS, whose person chose `mode` ('immediate' or 'digest') for them.
    UNFILTERED by the read rule: the caller re-checks each, as that person, before sending."""
    if mode not in ("immediate", "digest"):
        raise Invalid("mode is immediate or digest")
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT n.id, n.person_id, n.project, n.kind, n.task_id, n.question, n.reason, n.occurrence, n.created_at, "
        "       e.to_value AS closed_as, e.note "
        "FROM person_notice n LEFT JOIN project_site_task_event e ON n.kind = 'task_closed' AND e.id::text = n.occurrence "
        f"WHERE n.emailed_at IS NULL AND n.created_at > now() - interval '{int(SEND_WINDOW_DAYS)} days' "
        "ORDER BY n.person_id, n.created_at DESC, n.id DESC")
    out: dict = {}
    prefs: dict = {}
    per_project: dict = {}
    for r in rows:
        pid = r["person_id"]
        if pid not in prefs:
            prefs[pid] = await prefs_of(conn, pid)
        if delivery_for(prefs[pid], r["project"], r["kind"]) != mode:
            continue
        # Newest first (the ORDER BY), so a backlog sends its newest PER_PROJECT_CAP now and the
        # rest on later runs (review 2026-11-20 L9).
        n = per_project.get((pid, r["project"]), 0)
        if n >= PER_PROJECT_CAP:
            continue
        per_project[(pid, r["project"])] = n + 1
        out.setdefault(pid, []).append({"id": r["id"], "project": r["project"], "kind": r["kind"], "task_id": r["task_id"],
                                        "question": r["question"],
                                        "reason": r["reason"], "created_at": r["created_at"].isoformat(),
                                        "occurrence": r["occurrence"],
                                        "seen": False, "emailed": False, "closed_as": r["closed_as"], "note": r["note"]})
    return out


async def mark_emailed(conn, ids) -> int:
    """These notices were sent (or withheld because the person may no longer read their task):
    never considered again."""
    ids = sorted({int(i) for i in ids or []})
    if not ids:
        return 0
    await ensure_schema(conn)
    r = await conn.execute("UPDATE person_notice SET emailed_at = now() WHERE id = ANY($1::bigint[]) AND emailed_at IS NULL", ids)
    return int(r.split()[-1])


# ── what the email says of each task (owner, 2026-11-03) ─────────────────────
# A closing note is the evidence, written for the project: PR numbers, shorthand, the
# contributor in the third person. The email says instead what the contributor will SEE:
# the task's `outcome` sentence and `outcome_url` page, set when it closed (sitetasks);
# for a task closed without them, a line and a page read from the note, cut at a sentence.

# Where a task stands, as the person whose answer led to it reads it.
OPEN_LABELS = {"idea": "Planned, not started yet", "open": "Planned", "in_progress": "In progress",
               "review": "Being checked", "done": "Done", "dropped": "Not taken forward"}
_LIVE = re.compile(r"^\s*Live \d{4}-\d{2}-\d{2}(?:\s*\(#\d+(?:,\s*#\d+)*\))?[.:]\s*", re.I)
_PRS = re.compile(r"\s*\((?:PRs?\s*)?#\d+(?:,\s*#\d+)*\)")
_MERGED = re.compile(r"^\s*(?:Merged|Combined) (?:into|with) T(\d+)\b", re.I)
_KEPT = re.compile(r"^\s*No change needed[:.]\s*", re.I)
# A Databook path in prose: "/t/56058/overview", "/glossary#pay-class", "/finances/…?tab=funding".
_PATH = re.compile(r"(?<![\w/.:])(/[a-z0-9][\w\-.~%]*(?:/[\w\-.~%]+)*/?(?:\?[\w\-.~%=&+]*)?(?:#[\w\-]+)?)")
_URL = re.compile(r"https://[^\s)<>\"']+")


def landing(note: str | None) -> str | None:
    """The first page a closing note names (a Databook path or an https address), or None."""
    note = note or ""
    m_path, m_url = _PATH.search(note), _URL.search(note)
    m = min((x for x in (m_path, m_url) if x), key=lambda x: x.start(), default=None)
    return m.group(1 if m is m_path else 0).rstrip(".,;:") if m else None


def _absolute(url: str | None, base: str) -> str | None:
    if not url:
        return None
    return url if url.startswith("https://") else base + url


def reader_item(i: dict, base: str, root: str) -> dict:
    """One task as the email shows it. `i` is a notice item (site_tasks._notice_items), `base`
    the public origin, `root` the site's path. Every URL it returns is absolute."""
    closed = "note" in i
    note = i.get("note") or ""
    status = i.get("status")
    kind, label, combined = "made", OPEN_LABELS.get(status, i.get("status_label")), None
    if closed:
        closed_as = "dropped" if i.get("status_label") == "Dropped" else "done"
        m = _MERGED.match(note)
        if closed_as == "dropped" and m:
            kind, label = "combined", f"Combined with T{m.group(1)}"
            combined = {"ref": f"T{m.group(1)}", "url": f"{base}{root}/tasks/{m.group(1)}"}
        elif closed_as == "dropped":
            kind, label = "dropped", OPEN_LABELS["dropped"]
        elif _KEPT.match(note):
            kind, label = "kept", "Kept as you said"
        else:
            kind, label = "live", "Done"
    line = (i.get("outcome") or "").strip()
    if not line and closed and kind != "combined":
        text = _PRS.sub("", _LIVE.sub("", _KEPT.sub("", note)))
        if i.get("reason") == "answer":
            text = re.sub(r"\bthe answer\b", "your answer", text)
        line = rt.first_sentence(text, 220)
        line = line[:1].upper() + line[1:]
    src = i.get("source") or {}
    q = src.get("question")
    more = max(0, int(i.get("sources") or 1) - 1)
    if q is not None and src.get("kind") == "answer":
        whose = "your answer" if i.get("reason") == "answer" else "an answer"
        frm = {"label": f"{whose} to Q{q}", "url": f"{base}{root}/questions#" + (f"c{int(src['comment_id'])}" if src.get("comment_id") else f"q{q}")}
    elif q is not None:
        frm = {"label": f"Q{q}, a question you answered", "url": f"{base}{root}/questions#q{q}"}
    else:
        frm = {"label": src.get("label") or "your answer", "url": None}
    if more:
        frm["label"] += f" and {more} more"
    see = i.get("outcome_url") or (landing(note) if closed and kind in ("live", "kept") else None)
    return {"ref": i["ref"], "number": i["number"], "title": i["title"], "kind": kind, "label": label,
            "line": line or None, "see_url": _absolute(see, base), "from": frm, "combined_with": combined,
            "url": f"{base}{root}/tasks/{i['number']}"}


async def forget_person(conn, person_id: int) -> int:
    """A deleted account's notices and notice settings go (nothing else names them)."""
    if not await conn.fetchval("SELECT to_regclass('person_notice') IS NOT NULL"):
        return 0
    rows = await conn.fetch("DELETE FROM person_notice WHERE person_id = $1 RETURNING id", person_id)
    if await conn.fetchval("SELECT to_regclass('person_notice_pref') IS NOT NULL"):
        await conn.execute("DELETE FROM person_notice_pref WHERE person_id = $1", person_id)
    return len(rows)
