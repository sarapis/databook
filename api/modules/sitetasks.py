"""Tasks on project sites (docs/SITE-TASKS-PLAN.md; owner, 2026-10-30): the work a
question, answer, decision or comment creates, recorded on the site. A Postgres port of
collab-template v1.13's Tasks (its worker/src/tasks.js), behind Databook's read gate.

A task has a T-number (per project, given out once, never reused: a task is never
deleted, Dropped is a status), a title and body, a status, an assignee (a person, or a
group: one of the site's addressees), one or more SOURCES, links (`pr`, `session`) and an
append-only history (`project_site_task_event`), comments included.

SOURCES are many-to-many (owner, 2026-11-02; docs/CONTRIBUTION-LOOP-PLAN.md §2): a task can
come from several questions and answers, and a question or answer can lead to several
tasks. They live in `project_site_task_source`, one row each, exactly one of them
`made_from` (the source the task was made from, which stays).

A source has a ROLE (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.1): `from` (the task came from
it: every source until 2026-11-15) or `waits_on` (the task WAITS on a question's answer:
"T18 waits on Q24"; a question only). Both are sources for the read rule: a task waiting on
a members-only question is members-only. Only `from` sources tell their answerers
(personnotices.task_made); a question a task waits on tells the task's managers and
assignee when it is first answered or resolved (personnotices.question_moved).

AFFECTS (§4.2): a task's `outcome_url` may be set while it is open, read as "the page this
will change" until it closes. `affects()` is the ONE rule for which of those a question may
show any reader: a public Databook page on the allowlist, never a private path. The task row's own
`source_*` / `target_*` / `comment_id` columns still hold the made-from source, written on
create and never read for a rule, so an older api can be rolled back to.

⚠ THE ONE READ RULE is `visible()`, and every door calls it through `readable()`: the site
pages, the connector, Activity, the Dashboard and its counts. Reading needs a signed-in
person (signed out sees nothing); a private site, a member (the router's `_live` already
answers anyone else "no site"). A task is as private as its MOST private source (owner,
2026-11-02): it is hidden from a viewer who cannot see EVERY source's target (its
question, the question its answer is on, its decision's document, or its comment's
target, as the viewer's own view of the live version holds them, projectsites.for_viewer),
and from all but managers when any of its answers or comments was hidden by a moderator.
Request and external sources are site-wide.

⚠ THE ONE WRITE PATH is `create()` / `update()`: managers only (projectsites.project_access;
the router checks, and these take the access to check it again). Done and Dropped need a
note; an update names the `updated_at` it was based on, and a stale one is refused
(Stale); every source must exist and be visible to the writer, and a source that would
hide the task from people who can read it now is refused unless the writer confirms
(Narrows). A number is taken under a
per-project advisory lock, with UNIQUE (project, number) behind it, and the row and its
event are written in one transaction.

Comments are members' (owner): `comment()` writes a `comment` event, under the same
suspension and daily limit as the site's answers and comments (sitecomments); a manager
can hide one. They are task EVENTS, not `project_site_comment` rows, so no reader of that
table (Activity, the site-comments queue, Contributions, the connector) has to learn the
task rule: a task's comments are exactly as visible as the task.

⚠ Not for the open MCP: ensure_schema REVOKEs both tables from `databook_mcp` and checks.
Never in the nightly git export, `llms.txt`, sitemaps or the edge cache.
"""
from __future__ import annotations

import datetime
import json
import re

try:
    import personnotices as pn
    import projectsites as ps
    import sitecomments as sc
except ImportError:                                     # pragma: no cover
    from modules import personnotices as pn
    from modules import projectsites as ps
    from modules import sitecomments as sc

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("project_site_task", "project_site_task_event", "project_site_task_seen", "project_site_task_source")

STATUSES = ("idea", "open", "in_progress", "review", "done", "dropped")
STATUS_LABELS = {"idea": "Idea", "open": "Open", "in_progress": "In Progress",
                 "review": "Review", "done": "Done", "dropped": "Dropped"}
CLOSED = ("done", "dropped")
SOURCES = ("question", "answer", "decision", "comment", "request", "external")
SOURCE_LABELS = {"question": "a question", "answer": "an answer", "decision": "a decision",
                 "comment": "a comment", "request": "a request", "external": "outside the site"}
EVENT_KINDS = ("created", "status", "assignee", "edit", "link", "comment", "source")
# What a source is to its task (§4.1): the task came FROM it, or WAITS ON it (a question only).
ROLES = ("from", "waits_on")
ROLE_LABELS = {"from": "From", "waits_on": "Waits on"}

# The public Databook pages a question's "Affects" may name (§4.2), longest prefix first, each
# with the name a reader knows it by. A task's outcome_url outside these (an https address, a
# Workspace page, a private project's site) is never shown as Affects: it may name something
# private. `{site}` is the question's own site, which its reader already sees.
AFFECTS_PAGES = (
    ("/finances/budget", "the Budget explorer"),
    ("/finances", "Finances"),
    ("/t/", "the Titles explorer"),
    ("/glossary", "the Glossary"),
    ("/o/", "an organization's page"),
    ("/organizations", "Organizations"),
    ("/procurement", "Procurement"),
    ("/districts", "Districts"),
    ("{site}", "this project's site"),
)
MAX_TITLE = 200
MAX_BODY = 8000
MAX_NOTE = 2000
# What a contributor will see, for the email that tells them (personnotices; owner, 2026-11-03):
# one reader-facing sentence and the live page the change landed on, set when a task closes.
MAX_OUTCOME = 240
MAX_OUTCOME_URL = 500

# HOW A TASK IS WRITTEN (owner, 2026-11-03; docs/SITE-TASKS-PLAN.md "Writing a task"). Each
# part has a different reader, so each has its own rule. The ONE wording: the connector's
# tool descriptions read it, the task forms paraphrase it, and only the objective parts are
# enforced (check_writing): a PR number or "Live <date>" in a reader's text is refused.
WRITING = {
    "title": ("Read by everyone who can see the task, on Tasks, beside its question, and as the heading in the "
              "email to the people it came from. Name the change a reader gets, verb first, sentence case, "
              "no full stop, at most 80 characters, one change per task: \"Show the published pay band beside "
              "the range actually paid\". Plain words: no PR or task numbers, no internal shorthand "
              "(PS/OTPS, FRED, 2x), no \"Budget explorer:\" prefix (say \"in the budget explorer\"). A research "
              "task names what it will find: \"Find a source for agency vacancies more often than yearly\". "
              "Never about the person (\"as Sam asked\")."),
    "body": ("The task page, read by signed-in readers including the people it came from. First what was asked, "
             "in role terms (\"An agency HR answer to Q23 asks…\"); then what done looks like, the check that "
             "closes it; open questions last. Define any shorthand the first time it appears."),
    "note": ("The closing note is the EVIDENCE, for the project, kept in the task's history: what changed, where "
             "(paths), how it was checked. Shorthand and figures are fine; put PR links in `add_links`. Two "
             "openings are read by the email: \"Merged into T8: why\" (shown as Combined with T8) and "
             "\"No change needed: why\" (shown as Kept as you said)."),
    "outcome": ("When closing as Done: ONE sentence, at most 240 characters, telling the people it came from what "
                "they will now see, in the present tense: \"Title pages show the published pay band beside the "
                "range actually paid.\" No PR numbers, dates, row counts or shorthand; never about them in the "
                "third person (\"the agency user\"). Research with nothing to see: what was found. Leave it out "
                "for Merged and Dropped."),
    "outcome_url": ("The live page that shows the change best: a Databook path (/t/56058/overview) or an https "
                    "address. The email's \"See it\" opens it; without one, the email says less."),
}
_PR_IN_PROSE = re.compile(r"(?:^|[\s(])#\d{3,}\b")
MAX_LINKS = 20
MAX_SOURCES = 20

DDL = """
CREATE TABLE IF NOT EXISTS project_site_task (
    id             bigserial PRIMARY KEY,
    project        text NOT NULL,
    number         integer NOT NULL,
    title          text NOT NULL,
    body           text NOT NULL DEFAULT '',
    status         text NOT NULL CHECK (status IN ('idea', 'open', 'in_progress', 'review', 'done', 'dropped')),
    assignee_kind  text CHECK (assignee_kind IN ('person', 'group')),
    assignee       text,
    source_kind    text NOT NULL CHECK (source_kind IN ('question', 'answer', 'decision', 'comment', 'request', 'external')),
    source_ref     text,
    source_anchor  text,
    target_kind    text CHECK (target_kind IN ('question', 'document', 'artifact')),
    target_id      text,
    comment_id     bigint,
    links          jsonb NOT NULL DEFAULT '[]',
    created_by     bigint NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    closed_at      timestamptz,
    UNIQUE (project, number),
    CHECK ((assignee_kind IS NULL) = (assignee IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_project_site_task_status ON project_site_task (project, status, updated_at DESC);
ALTER TABLE project_site_task ADD COLUMN IF NOT EXISTS outcome text;
ALTER TABLE project_site_task ADD COLUMN IF NOT EXISTS outcome_url text;
CREATE INDEX IF NOT EXISTS idx_project_site_task_assignee ON project_site_task (assignee_kind, assignee)
    WHERE status NOT IN ('done', 'dropped');
CREATE TABLE IF NOT EXISTS project_site_task_event (
    id          bigserial PRIMARY KEY,
    task_id     bigint NOT NULL REFERENCES project_site_task(id),
    project     text NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    person_id   bigint NOT NULL,
    kind        text NOT NULL,
    from_value  text,
    to_value    text,
    note        text,
    hidden_at   timestamptz,
    hidden_by   text
);
CREATE INDEX IF NOT EXISTS idx_project_site_task_event_task ON project_site_task_event (task_id, at, id);
CREATE INDEX IF NOT EXISTS idx_project_site_task_event_recent ON project_site_task_event (project, at DESC);
CREATE TABLE IF NOT EXISTS project_site_task_seen (
    person_id  bigint NOT NULL,
    task_id    bigint NOT NULL REFERENCES project_site_task(id),
    seen_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (person_id, task_id)
);
ALTER TABLE project_site_task_event DROP CONSTRAINT IF EXISTS project_site_task_event_kind_check;
ALTER TABLE project_site_task_event ADD CONSTRAINT project_site_task_event_kind_check
    CHECK (kind IN ('created', 'status', 'assignee', 'edit', 'link', 'comment', 'source'));
CREATE TABLE IF NOT EXISTS project_site_task_source (
    id           bigserial PRIMARY KEY,
    task_id      bigint NOT NULL REFERENCES project_site_task(id),
    project      text NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('question', 'answer', 'decision', 'comment', 'request', 'external')),
    ref          text,
    anchor       text,
    target_kind  text CHECK (target_kind IN ('question', 'document', 'artifact')),
    target_id    text,
    comment_id   bigint,
    made_from    boolean NOT NULL DEFAULT false,
    added_by     bigint NOT NULL,
    added_at     timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE project_site_task_source ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'from';
ALTER TABLE project_site_task_source DROP CONSTRAINT IF EXISTS project_site_task_source_role_check;
ALTER TABLE project_site_task_source ADD CONSTRAINT project_site_task_source_role_check
    CHECK (role IN ('from', 'waits_on') AND (role = 'from' OR (kind = 'question' AND NOT made_from)));
DROP INDEX IF EXISTS uq_project_site_task_source;
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_site_task_source_role
    ON project_site_task_source (task_id, kind, coalesce(ref, ''), role);
CREATE INDEX IF NOT EXISTS idx_project_site_task_source_waits ON project_site_task_source (project, target_id)
    WHERE role = 'waits_on';
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_site_task_source_made_from ON project_site_task_source (task_id) WHERE made_from;
CREATE INDEX IF NOT EXISTS idx_project_site_task_source_target ON project_site_task_source (project, target_kind, target_id);
CREATE INDEX IF NOT EXISTS idx_project_site_task_source_comment ON project_site_task_source (comment_id) WHERE comment_id IS NOT NULL;
INSERT INTO project_site_task_source (task_id, project, kind, ref, anchor, target_kind, target_id, comment_id,
                                      made_from, added_by, added_at)
    SELECT t.id, t.project, t.source_kind, t.source_ref, t.source_anchor, t.target_kind, t.target_id, t.comment_id,
           true, t.created_by, t.created_at
    FROM project_site_task t
    WHERE NOT EXISTS (SELECT 1 FROM project_site_task_source s WHERE s.task_id = t.id)
"""
# The INSERT is the one-time move of each task's single source into the sources table
# (2026-11-02): it copies only a task that has no source row yet, so it runs on every
# start and does nothing after the first.
# ⚠ No ';' inside DDL except between statements: ensure_schema splits on it.
_ready = False
_mcp_role = False
# Serializes number-giving per project: projectsites.lock_project, scope LOCK_TASK_NUMBERS
# (also the one-key lock ensure_schema takes, a separate key space).
_NUMBER_LOCK = ps.LOCK_TASK_NUMBERS


class Invalid(ValueError):
    """Refused before anything is stored. The message is shown to the person."""


class Stale(Exception):
    """The task changed since the version this update was based on (HTTP 409)."""


class NotFound(LookupError):
    pass


class Narrows(Exception):
    """The change would hide the task from people who can read it now (a source they
    cannot see). Refused unless the writer confirms (`confirm_narrow`); HTTP 409."""


async def ensure_schema(conn) -> bool:
    """Create the tables and REVOKE them from the open MCP's role, ONCE per process, then
    prove the REVOKE took (pagereports' rule: one that silently did nothing would put
    members' working notes one MCP query away). Serialized across processes by an advisory
    lock: concurrent REVOKEs fail with "tuple concurrently updated". Returns whether that
    role exists."""
    global _ready, _mcp_role
    if _ready:
        return _mcp_role
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _NUMBER_LOCK)
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            await conn.execute(stmt)
        _mcp_role = await mcpprivate.revoke(conn, TABLES)
    _ready = True
    return _mcp_role


# ── the switch ───────────────────────────────────────────────────────────────

def enabled(manifest: dict) -> bool:
    """Tasks are on for a site only when its config says so (`project.tasks: on`, set in
    Manage site), off by default: a site that has not opted in has no task route."""
    return str(((manifest or {}).get("project") or {}).get("tasks") or "").lower() in ("on", "true", "1", "yes")


# ── pure rules ───────────────────────────────────────────────────────────────

def _clean(text, limit: int) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text or "")).strip()
    return text[:limit]


def parse_number(raw) -> int:
    """`7`, `"7"`, `"T7"` or `"t7"` -> 7."""
    m = re.fullmatch(r"[Tt]?(\d{1,7})", str(raw or "").strip())
    if not m or int(m.group(1)) < 1:
        raise Invalid("a task number looks like T7")
    return int(m.group(1))


_PR_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/(\d+)/?")
_PR_REF = re.compile(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)#(\d+)")
_SESSION_ID = re.compile(r"local_[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_SESSION_URL = re.compile(r"claude://claude\.ai/epitaxy/(" + _SESSION_ID.pattern + r")")


def parse_link(raw) -> dict:
    """One link, as the template stores it (v1.13.0 + v1.13.4):
      - `pr`: `owner/repo#12` or a pasted GitHub PR URL, both stored as `owner/repo#12`;
      - `session`: `local_<uuid>`, or the Claude desktop app's own link
        `claude://claude.ai/epitaxy/local_<uuid>`, matched whole (the ONE non-http address).
    Anything else is refused: no `javascript:`, no `data:`, no other `claude://`, no other
    kind. Accepts `{kind, ref}` or a bare string."""
    if isinstance(raw, dict):
        kind, ref = str(raw.get("kind") or "").strip(), str(raw.get("ref") or "").strip()
    else:
        kind, ref = "", str(raw or "").strip()
    m = _PR_URL.fullmatch(ref) or _PR_REF.fullmatch(ref)
    if m and kind in ("", "pr"):
        return {"kind": "pr", "ref": f"{m.group(1)}/{m.group(2)}#{m.group(3)}"}
    m = _SESSION_URL.fullmatch(ref)
    sid = m.group(1) if m else (ref if _SESSION_ID.fullmatch(ref) else None)
    if sid and kind in ("", "session"):
        return {"kind": "session", "ref": sid}
    raise Invalid("a link is a GitHub pull request (owner/repo#12, or its URL) or a Claude session (local_<id>)")


def link_href(link: dict) -> str | None:
    if link.get("kind") == "pr":
        m = _PR_REF.fullmatch(link.get("ref") or "")
        return f"https://github.com/{m.group(1)}/{m.group(2)}/pull/{m.group(3)}" if m else None
    if link.get("kind") == "session" and _SESSION_ID.fullmatch(link.get("ref") or ""):
        return f"claude://claude.ai/epitaxy/{link['ref']}"
    return None


def _question(manifest: dict, ref: str) -> dict | None:
    """A question by its slug, `Q4` or `4`."""
    ref = (ref or "").strip()
    m = re.fullmatch(r"[Qq]?(\d+)", ref)
    for q in manifest.get("questions") or []:
        if (m and q.get("number") is not None and int(q["number"]) == int(m.group(1))) \
                or sc.question_slug(q) == ref:
            return q
    return None


def resolve_source(manifest: dict, kind: str, ref, comment: dict | None = None) -> dict:
    """What a new task's source points at, checked against the WRITER's view of the live
    version: {source_kind, source_ref, source_anchor, target_kind, target_id, comment_id}.
    `comment` is the stored answer or comment an `answer`/`comment` source names
    ({id, target_kind, target_id, status, project}), looked up by the caller. Invalid when
    the source does not exist or the writer cannot see it."""
    kind = (kind or "").strip()
    ref = _clean(ref, 500)
    out = {"source_kind": kind, "source_ref": ref or None, "source_anchor": None,
           "target_kind": None, "target_id": None, "comment_id": None}
    if kind not in SOURCES:
        raise Invalid(f"a task's source is one of: {', '.join(SOURCES)}")
    if kind == "question":
        q = _question(manifest, ref)
        if q is None or q.get("hidden"):
            raise Invalid("no such question")
        out.update(source_ref=sc.question_slug(q), target_kind="question", target_id=sc.question_slug(q))
        return out
    if kind == "decision":
        slug, _, anchor = ref.partition("#")
        d = next((d for d in manifest.get("docs") or [] if d.get("slug") == slug), None)
        if d is None or d.get("type") != "decision":
            raise Invalid("no such decision")
        out.update(source_ref=slug, source_anchor=anchor or None, target_kind="document", target_id=slug)
        return out
    if kind in ("answer", "comment"):
        if not comment or str(comment.get("id")) != re.sub(r"\D", "", ref or "x"):
            raise Invalid(f"no such {kind}")
        tk, tid = comment.get("target_kind"), comment.get("target_id")
        if (kind == "answer") != (tk == "question"):
            raise Invalid("an answer is on a question; a comment is on a document or page")
        if comment.get("status") != "published":
            raise Invalid(f"that {kind} is hidden")
        if not _target_visible(manifest, tk, tid):
            raise Invalid(f"no such {kind}")
        out.update(source_ref=str(comment["id"]), target_kind=tk, target_id=tid, comment_id=int(comment["id"]))
        return out
    # request (who asked, or nothing) and external (a URL or a few words): site-wide.
    return out


def _target_visible(view: dict, kind: str | None, tid: str | None) -> bool:
    if kind is None:
        return True
    if kind == "question":
        return any(sc.question_slug(q) == tid and not q.get("hidden") for q in view.get("questions") or [])
    if kind == "document":
        return any(d.get("slug") == tid for d in view.get("docs") or [])
    if kind == "artifact":
        return tid in sc.artifact_titles(view)
    return False


def sources_of(task: dict) -> list:
    """A task's sources, made-from first. A task read from the database carries them
    (`_with_sources`); one built without them (a caller's own dict) has its single source
    from the task's own columns."""
    if task.get("sources"):
        return task["sources"]
    return [{"kind": task.get("source_kind"), "ref": task.get("source_ref"), "anchor": task.get("source_anchor"),
             "target_kind": task.get("target_kind"), "target_id": task.get("target_id"),
             "comment_id": task.get("comment_id"), "made_from": True, "role": "from"}]


def visible(task: dict, view: dict, manager: bool = False, hidden_comments=frozenset()) -> bool:
    """THE READ RULE for one task, given this viewer's view of the live version
    (projectsites.for_viewer's manifest, which already drops what they may not see) and
    whether they manage the project. Signed-out viewers never reach here (readable()).
    ALL OF its sources must pass: a task is as private as its most private source."""
    for s in sources_of(task):
        if not _target_visible(view, s.get("target_kind"), s.get("target_id")):
            return False
        cid = s.get("comment_id")
        if cid is not None and int(cid) in hidden_comments and not manager:
            return False
    return True


def role_of(s: dict) -> str:
    return s.get("role") or "from"


def question_slugs(task: dict, role: str = "from") -> list:
    """The questions a task comes from (a question source, or an answer's question), made-from
    first; with role="waits_on", the questions it waits on."""
    out = []
    for s in sources_of(task):
        if role_of(s) != role:
            continue
        if s.get("target_kind") == "question" and s.get("target_id") and s["target_id"] not in out:
            out.append(s["target_id"])
    return out


def waiting_slugs(task: dict) -> list:
    """The questions a task waits on (§4.1)."""
    return question_slugs(task, "waits_on")


def affects(url: str | None, project: str) -> dict | None:
    """{url, label} when a task's outcome_url is a page any reader of the question may be
    shown as "Affects" (AFFECTS_PAGES), else None. The ONE rule: never an https address,
    never a path outside the allowlist, never `//host`, never a page with a credential in it."""
    url = (url or "").strip()
    if not url.startswith("/") or url.startswith("//") or len(url) > MAX_OUTCOME_URL:
        return None
    if re.search(r"[\s<>\"']|token|key=|secret", url, re.I):
        return None
    path = url.split("?", 1)[0].split("#", 1)[0]
    for prefix, label in AFFECTS_PAGES:
        prefix = ps.site_root(project) + "/" if prefix == "{site}" else prefix
        bare = prefix.rstrip("/")
        if path == bare or path.startswith(bare + "/"):
            return {"url": url, "label": label}
    return None


def readable(tasks, person, view: dict, manager: bool, hidden_comments=frozenset()) -> list:
    """The tasks this viewer may read: none signed out, else those `visible()` passes.
    Every door filters through this one function."""
    if person is None:
        return []
    return [t for t in tasks if visible(t, view, manager, hidden_comments)]


def check_writing(part: str, text: str | None) -> None:
    """The objective part of WRITING: a reader's text (a title, an outcome) carries no PR number,
    and an outcome is not a closing note ("Live 2026-11-02 …")."""
    if not text:
        return
    if _PR_IN_PROSE.search(text):
        raise Invalid(f"a task's {part} is read by the people it came from: no PR numbers (put the PR in its links)")
    if part == "outcome" and re.match(r"\s*Live\b", text):
        raise Invalid("the outcome says what they will see; \"Live <date>\" belongs in the closing note")


def check_change(task: dict, changes: dict) -> dict:
    """What an update would change, validated: {field: new}. Done and Dropped need a note."""
    out = {}
    if "title" in changes:
        title = _clean(changes["title"], MAX_TITLE)
        if not title:
            raise Invalid("a task needs a title")
        if title != task.get("title"):
            check_writing("title", title)
        if title != task.get("title"):
            out["title"] = title
    if "body" in changes:
        body = _clean(changes["body"], MAX_BODY)
        if body != (task.get("body") or ""):
            out["body"] = body
    if "outcome" in changes:
        outcome = _clean(changes["outcome"], MAX_OUTCOME) or None
        check_writing("outcome", outcome)
        if outcome != task.get("outcome"):
            out["outcome"] = outcome
    if "outcome_url" in changes:
        url = _clean(changes["outcome_url"], MAX_OUTCOME_URL) or None
        if url is not None and not (url.startswith("/") and not url.startswith("//") or url.startswith("https://")):
            raise Invalid("the page it landed on is a Databook path (/…) or an https:// address")
        if url != task.get("outcome_url"):
            out["outcome_url"] = url
    if "status" in changes and changes["status"] not in (None, ""):
        st = str(changes["status"]).strip().lower().replace(" ", "_")
        if st not in STATUSES:
            raise Invalid(f"a status is one of: {', '.join(STATUS_LABELS.values())}")
        if st != task.get("status"):
            if st in CLOSED and not _clean(changes.get("note"), MAX_NOTE):
                raise Invalid(f"say what was done: {STATUS_LABELS[st]} needs a closing note")
            out["status"] = st
    return out


# ── reading ──────────────────────────────────────────────────────────────────

_COLS = ("id, project, number, title, body, status, assignee_kind, assignee, source_kind, source_ref, "
         "source_anchor, target_kind, target_id, comment_id, links, created_by, created_at, updated_at, closed_at, "
         "outcome, outcome_url")


def _row(r) -> dict:
    d = dict(r)
    d["links"] = json.loads(d["links"]) if isinstance(d.get("links"), str) else list(d.get("links") or [])
    for k in ("created_at", "updated_at", "closed_at"):
        if d.get(k) is not None:
            d[k] = d[k].isoformat()
    return d


_SOURCE_COLS = "id, task_id, kind, ref, anchor, target_kind, target_id, comment_id, made_from, added_at, role"


async def _with_sources(conn, tasks: list) -> list:
    """Each task's `sources` (made-from first, then in the order they were added)."""
    ids = [t["id"] for t in tasks]
    if not ids:
        return tasks
    rows = await conn.fetch(f"SELECT {_SOURCE_COLS} FROM project_site_task_source WHERE task_id = ANY($1::bigint[]) "
                            "ORDER BY task_id, made_from DESC, added_at, id", ids)
    by: dict = {}
    for r in rows:
        by.setdefault(r["task_id"], []).append(
            {"id": r["id"], "kind": r["kind"], "ref": r["ref"], "anchor": r["anchor"], "target_kind": r["target_kind"],
             "target_id": r["target_id"], "comment_id": r["comment_id"], "made_from": r["made_from"],
             "added_at": r["added_at"].isoformat(), "role": r["role"]})
    for t in tasks:
        t["sources"] = by.get(t["id"]) or []
    return tasks


async def tasks_of(conn, project: str) -> list:
    """Every task of a project, newest change first. UNFILTERED: pass it through readable()."""
    await ensure_schema(conn)
    rows = await conn.fetch(f"SELECT {_COLS} FROM project_site_task WHERE project = $1 "
                            "ORDER BY updated_at DESC, number DESC", project)
    return await _with_sources(conn, [_row(r) for r in rows])


async def task(conn, project: str, number: int) -> dict:
    await ensure_schema(conn)
    r = await conn.fetchrow(f"SELECT {_COLS} FROM project_site_task WHERE project = $1 AND number = $2",
                            project, number)
    if r is None:
        raise NotFound(f"no task T{number}")
    return (await _with_sources(conn, [_row(r)]))[0]


async def events(conn, task_id: int, manager: bool = False) -> list:
    """A task's history, oldest first. A hidden comment shows only to managers."""
    rows = await conn.fetch(
        "SELECT id, at, person_id, kind, from_value, to_value, note, hidden_at FROM project_site_task_event "
        "WHERE task_id = $1 ORDER BY at, id", task_id)
    out = []
    for r in rows:
        if r["hidden_at"] is not None and not manager:
            continue
        out.append({"id": r["id"], "at": r["at"].isoformat(), "person_id": r["person_id"], "kind": r["kind"],
                    "from": r["from_value"], "to": r["to_value"], "note": r["note"],
                    "hidden": r["hidden_at"] is not None})
    return out


async def hidden_comments(conn, project: str, tasks) -> frozenset:
    """The answers and comments the given tasks come from (any of their sources) that a
    moderator hid (or that are gone): visible() hides those tasks from everyone but managers."""
    ids = sorted({int(s["comment_id"]) for t in tasks for s in sources_of(t) if s.get("comment_id") is not None})
    if not ids:
        return frozenset()
    await sc.ensure_schema(conn)
    live = {r["id"] for r in await conn.fetch(
        "SELECT id FROM project_site_comment WHERE project = $1 AND id = ANY($2::bigint[]) "
        "AND status = 'published'", project, ids)}
    return frozenset(i for i in ids if i not in live)


async def source_comment(conn, project: str, ref) -> dict | None:
    """The stored answer or comment a new task names as its source, or None."""
    digits = re.sub(r"\D", "", str(ref or ""))
    if not digits:
        return None
    await sc.ensure_schema(conn)
    r = await conn.fetchrow("SELECT id, project, target_kind, target_id, status FROM project_site_comment "
                            "WHERE id = $1 AND project = $2", int(digits), project)
    return dict(r) if r else None


async def recent_events(conn, project: str, kinds=("created", "status"), limit: int = 200) -> list:
    """For Activity: the newest made / closed events with their task, newest first.
    UNFILTERED: the caller keeps only those whose task readable() passes."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT e.id, e.at, e.kind, e.to_value, e.note, t.number FROM project_site_task_event e "
        "JOIN project_site_task t ON t.id = e.task_id WHERE e.project = $1 AND e.kind = ANY($2::text[]) "
        "AND e.hidden_at IS NULL ORDER BY e.at DESC, e.id DESC LIMIT $3", project, list(kinds), limit)
    return [{"id": r["id"], "at": r["at"].isoformat(), "kind": r["kind"], "to": r["to_value"],
             "note": r["note"], "number": r["number"]} for r in rows]


async def assigned(conn, person_id: int, groups_by_project: dict, closed_days: int = 0) -> list:
    """Open tasks (not Done or Dropped) assigned to this person, or to an addressee group
    they are in ({project: [keys]}), across every project. With `closed_days`, instead the
    tasks closed as DONE in that many days (Tasks' Done list; owner, 2026-12-04): a dropped
    task is not work done, so it is not listed. UNFILTERED by the read rule: the caller
    applies it per project."""
    await ensure_schema(conn)
    pairs = [(p, k) for p, ks in (groups_by_project or {}).items() for k in ks]
    which = ("status = 'done' AND closed_at > now() - make_interval(days => $4::int)" if closed_days
             else "status NOT IN ('done', 'dropped')")
    args = [str(person_id), [p for p, _ in pairs], [k for _, k in pairs]] + ([int(closed_days)] if closed_days else [])
    rows = await conn.fetch(
        f"SELECT {_COLS} FROM project_site_task WHERE {which} AND ("
        "(assignee_kind = 'person' AND assignee = $1) OR "
        "(assignee_kind = 'group' AND (project, assignee) IN "
        "(SELECT * FROM unnest($2::text[], $3::text[])))) ORDER BY updated_at DESC", *args)
    return await _with_sources(conn, [_row(r) for r in rows])


async def groups_of(conn, email: str | None) -> dict:
    """{project: [addressee keys]} this person IS, by their verified email, on every site."""
    if not email:
        return {}
    rows = await conn.fetch("SELECT project, addressee FROM project_site_addressee_person WHERE email = $1 "
                            "ORDER BY project, addressee", email.strip().lower())
    out: dict = {}
    for r in rows:
        out.setdefault(r["project"], []).append(r["addressee"])
    return out


async def mark_seen(conn, person_id: int, task_id: int) -> None:
    """The person opened this task: a "done" notice about it stops showing (until it closes again)."""
    await conn.execute(
        "INSERT INTO project_site_task_seen (person_id, task_id) VALUES ($1, $2) "
        "ON CONFLICT (person_id, task_id) DO UPDATE SET seen_at = now()", person_id, task_id)


async def closing_notes(conn, task_ids) -> dict:
    """{task_id: the note of its newest status event}: what a done notice quotes."""
    ids = [int(i) for i in task_ids]
    if not ids:
        return {}
    rows = await conn.fetch(
        "SELECT DISTINCT ON (task_id) task_id, note FROM project_site_task_event WHERE task_id = ANY($1::bigint[]) "
        "AND kind = 'status' ORDER BY task_id, at DESC, id DESC", ids)
    return {r["task_id"]: r["note"] for r in rows}


# ── writing (managers only) ──────────────────────────────────────────────────

def _require_manager(access: dict) -> None:
    if not (access or {}).get("manager"):
        raise PermissionError("only this project's managers (and Databook admins) change its tasks")


def _assignee(raw, groups) -> tuple:
    """(kind, value) or (None, None). `person:<id>`, `group:<key>`, or `{kind, id}`."""
    if raw in (None, "", {}):
        return None, None
    if isinstance(raw, dict):
        kind, val = str(raw.get("kind") or ""), str(raw.get("id") or raw.get("key") or "")
    else:
        kind, _, val = str(raw).partition(":")
    kind, val = kind.strip(), val.strip()
    if kind == "person" and val.isdigit():
        return "person", val
    if kind == "group" and val in set(groups or ()):
        return "group", val
    raise Invalid("assign a task to a person or to one of the site's groups")


async def _event(conn, task_id, project, person_id, kind, frm=None, to=None, note=None) -> int:
    return await conn.fetchval(
        "INSERT INTO project_site_task_event (task_id, project, person_id, kind, from_value, to_value, note) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id", task_id, project, person_id, kind, frm, to, note)


# ── sources (many per task; owner, 2026-11-02) ───────────────────────────────

async def _resolve(conn, project: str, view: dict, raw) -> dict:
    """One `{kind, ref}` the writer names, as a source row (not yet stored), checked
    against the writer's view of the live version."""
    if not isinstance(raw, dict):
        raise Invalid("a source is a kind and a ref, e.g. {kind: answer, ref: 12}")
    kind = str(raw.get("kind") or "").strip()
    role = str(raw.get("role") or "from").strip()
    if role not in ROLES:
        raise Invalid(f"a source's role is one of: {', '.join(ROLES)}")
    if role == "waits_on" and kind != "question":
        raise Invalid("a task waits on a question, never on an answer, decision or comment")
    comment = await source_comment(conn, project, raw.get("ref")) if kind in ("answer", "comment") else None
    r = resolve_source(view, kind, raw.get("ref"), comment)
    return {"kind": r["source_kind"], "ref": r["source_ref"], "anchor": r["source_anchor"],
            "target_kind": r["target_kind"], "target_id": r["target_id"], "comment_id": r["comment_id"],
            "made_from": False, "role": role}


def _key(s: dict) -> tuple:
    return (s.get("kind"), s.get("ref") or "", role_of(s))


def source_label_key(s: dict) -> str:
    """How a source reads in a task's history: `answer:12`, `question:open`, and a question it
    waits on `waits_on:question:open`."""
    key = f"{s.get('kind')}:{s.get('ref') or ''}".rstrip(":")
    return key if role_of(s) == "from" else f"{role_of(s)}:{key}"


def _match_source(srcs: list, raw, view: dict | None) -> dict | None:
    """The stored source a removal names: `{id}`, or `{kind, ref}` (`Q4` or a question's
    slug; an answer's or comment's number)."""
    if not isinstance(raw, dict):
        return None
    if raw.get("id") is not None:
        return next((s for s in srcs if str(s.get("id")) == str(raw["id"])), None)
    kind, ref = str(raw.get("kind") or "").strip(), _clean(raw.get("ref"), 500)
    role = str(raw.get("role") or "from").strip()
    refs = {ref}
    if kind == "question" and view:
        q = _question(view, ref)
        if q:
            refs.add(sc.question_slug(q))
    if kind in ("answer", "comment"):
        refs.add(re.sub(r"\D", "", ref))
    return next((s for s in srcs if s.get("kind") == kind and (s.get("ref") or "") in refs and role_of(s) == role), None)


def check_narrow(before: list, after: list, outsider_view: dict | None, confirmed) -> None:
    """Refuse (Narrows) a change of sources that would hide the task from a signed-in reader
    who is not a member and can read it now, unless the writer confirmed. `outsider_view` is
    that reader's view of the live version; None skips the check (a private site, where
    every reader is a member)."""
    if outsider_view is None or confirmed in (True, "1", "true", "on", "yes"):
        return
    if visible({"sources": before}, outsider_view) and not visible({"sources": after}, outsider_view):
        raise Narrows("that source is for the project's members only, so the task would be hidden from "
                      "everyone else who can read it now: confirm to make it members-only")


async def _store_source(conn, task_id: int, project: str, s: dict, person_id: int) -> None:
    await conn.execute(
        "INSERT INTO project_site_task_source (task_id, project, kind, ref, anchor, target_kind, target_id, "
        "comment_id, made_from, added_by, role) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)",
        task_id, project, s["kind"], s.get("ref"), s.get("anchor"), s.get("target_kind"), s.get("target_id"),
        s.get("comment_id"), bool(s.get("made_from")), person_id, role_of(s))


async def create(conn, project: str, person_id: int, access: dict, view: dict, fields: dict,
                 groups=(), people=(), outsider_view: dict | None = None) -> dict:
    """Make a task. `view` is the writer's view of the live version; `groups` the site's
    addressee keys; `people` the person ids a task may be assigned to (members).
    `fields["source"]` is the source it is made from; `fields["sources"]`, any more."""
    _require_manager(access)
    await ensure_schema(conn)
    title = _clean(fields.get("title"), MAX_TITLE)
    if not title:
        raise Invalid("a task needs a title")
    check_writing("title", title)
    body = _clean(fields.get("body"), MAX_BODY)
    status = str(fields.get("status") or "open").strip().lower().replace(" ", "_")
    if status not in STATUSES or status in CLOSED:
        raise Invalid("a new task is Idea, Open, In Progress or Review")
    first = {**await _resolve(conn, project, view, fields.get("source") or {}), "made_from": True}
    if first["role"] != "from":
        raise Invalid("a task is made FROM something: add the question it waits on as another source")
    source = {"source_kind": first["kind"], "source_ref": first["ref"], "source_anchor": first["anchor"],
              "target_kind": first["target_kind"], "target_id": first["target_id"], "comment_id": first["comment_id"]}
    more: list = []
    for raw in fields.get("sources") or []:
        s = await _resolve(conn, project, view, raw)
        if _key(s) != _key(first) and _key(s) not in {_key(x) for x in more}:
            more.append(s)
    if 1 + len(more) > MAX_SOURCES:
        raise Invalid(f"a task comes from at most {MAX_SOURCES} sources")
    check_narrow([first], [first] + more, outsider_view, fields.get("confirm_narrow"))
    akind, aval = _assignee(fields.get("assignee"), groups)
    if akind == "person" and int(aval) not in {int(p) for p in people}:
        raise Invalid("a task is assigned to a member of this project")
    links = [parse_link(x) for x in (fields.get("links") or [])][:MAX_LINKS]
    async with conn.transaction():
        await ps.lock_project(conn, project, ps.LOCK_TASK_NUMBERS)
        number = await conn.fetchval(
            "SELECT COALESCE(MAX(number), 0) + 1 FROM project_site_task WHERE project = $1", project)
        r = await conn.fetchrow(
            "INSERT INTO project_site_task (project, number, title, body, status, assignee_kind, assignee, "
            "source_kind, source_ref, source_anchor, target_kind, target_id, comment_id, links, created_by) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14::jsonb, $15) "
            f"RETURNING {_COLS}",
            project, number, title, body, status, akind, aval, source["source_kind"], source["source_ref"],
            source["source_anchor"], source["target_kind"], source["target_id"], source["comment_id"],
            json.dumps(links), person_id)
        await _event(conn, r["id"], project, person_id, "created", None, status,
                     f"from {SOURCE_LABELS[source['source_kind']]}")
        await _store_source(conn, r["id"], project, first, person_id)
        for s in more:
            await _store_source(conn, r["id"], project, s, person_id)
            await _event(conn, r["id"], project, person_id, "source", None, source_label_key(s))
        if akind:
            await _event(conn, r["id"], project, person_id, "assignee", None, f"{akind}:{aval}")
        # The people whose answers (or questions) it comes from are told, in the same transaction.
        await pn.task_made(conn, r["id"], project, person_id)
    return (await _with_sources(conn, [_row(r)]))[0]


def _ts(value) -> datetime.datetime:
    try:
        out = datetime.datetime.fromisoformat(str(value or ""))
    except ValueError:
        raise Invalid("an update names the updated_at it was based on")
    return out if out.tzinfo else out.replace(tzinfo=datetime.timezone.utc)


async def update(conn, project: str, number: int, person_id: int, access: dict, changes: dict,
                 groups=(), people=(), view: dict | None = None, outsider_view: dict | None = None) -> dict:
    """Change a task: title, body, status (+ note), assignee, add_links / remove_links,
    add_sources / remove_sources (`view`, the writer's view, resolves an added one; the
    made-from source stays). `changes["base_updated_at"]` must be the task's current
    `updated_at` (else Stale)."""
    _require_manager(access)
    await ensure_schema(conn)
    base = _ts(changes.get("base_updated_at"))
    async with conn.transaction():
        r = await conn.fetchrow(f"SELECT {_COLS} FROM project_site_task WHERE project = $1 AND number = $2 "
                                "FOR UPDATE", project, number)
        if r is None:
            raise NotFound(f"no task T{number}")
        if r["updated_at"] != base:
            raise Stale(f"T{number} changed since you opened it: reload it and make your change again")
        cur = (await _with_sources(conn, [_row(r)]))[0]
        diff = check_change(cur, changes)
        note = _clean(changes.get("note"), MAX_NOTE) or None
        events = []
        if "status" in diff:
            events.append(("status", cur["status"], diff["status"], note))
        if any(k in diff for k in ("title", "body", "outcome", "outcome_url")):
            events.append(("edit", None, ",".join(k for k in ("title", "body", "outcome", "outcome_url") if k in diff), None))
        if "assignee" in changes:
            akind, aval = _assignee(changes.get("assignee"), groups)
            if akind == "person" and int(aval) not in {int(p) for p in people} \
                    and not (cur["assignee_kind"] == "person" and cur["assignee"] == aval):
                raise Invalid("a task is assigned to a member of this project")
            new = f"{akind}:{aval}" if akind else None
            old = f"{cur['assignee_kind']}:{cur['assignee']}" if cur["assignee_kind"] else None
            if new != old:
                diff["assignee_kind"], diff["assignee"] = akind, aval
                events.append(("assignee", old, new, None))
        links = list(cur["links"])
        for raw in changes.get("add_links") or []:
            ln = parse_link(raw)
            if ln not in links:
                links.append(ln)
                events.append(("link", None, f"{ln['kind']}:{ln['ref']}", None))
        for raw in changes.get("remove_links") or []:
            ln = parse_link(raw)
            if ln in links:
                links.remove(ln)
                events.append(("link", f"{ln['kind']}:{ln['ref']}", None, None))
        if len(links) > MAX_LINKS:
            raise Invalid(f"a task carries at most {MAX_LINKS} links")
        if links != cur["links"]:
            diff["links"] = links
        srcs = [dict(s) for s in sources_of(cur)]
        added, removed = [], []
        for raw in changes.get("add_sources") or []:
            if view is None:
                raise Invalid("adding a source needs the writer's view of the site")
            s = await _resolve(conn, project, view, raw)
            if _key(s) not in {_key(x) for x in srcs}:
                srcs.append(s)
                added.append(s)
                events.append(("source", None, source_label_key(s), None))
        for raw in changes.get("remove_sources") or []:
            s = _match_source(srcs, raw, view)
            if s is None:
                raise Invalid("that is not one of this task's sources")
            if s.get("made_from"):
                raise Invalid("the source a task was made from stays: add the right one instead")
            srcs.remove(s)
            removed.append(s)
            events.append(("source", source_label_key(s), None, None))
        if len(srcs) > MAX_SOURCES:
            raise Invalid(f"a task comes from at most {MAX_SOURCES} sources")
        if added:
            check_narrow(sources_of(cur), srcs, outsider_view, changes.get("confirm_narrow"))
        if not events and note and "status" not in diff:
            raise Invalid("nothing to change: a note goes with a status, or is a comment")
        if not events:
            return cur
        sets, args = [], [project, number]
        for k, v in diff.items():
            args.append(json.dumps(v) if k == "links" else v)
            sets.append(f"{k} = ${len(args)}" + ("::jsonb" if k == "links" else ""))
        if "status" in diff:
            sets.append("closed_at = now()" if diff["status"] in CLOSED else "closed_at = NULL")
        sets.append("updated_at = clock_timestamp()")
        r = await conn.fetchrow(
            f"UPDATE project_site_task SET {', '.join(sets)} "
            f"WHERE project = $1 AND number = $2 RETURNING {_COLS}", *args)
        for s in added:
            await _store_source(conn, r["id"], project, s, person_id)
        for s in removed:
            await conn.execute("DELETE FROM project_site_task_source WHERE id = $1 AND task_id = $2", s["id"], r["id"])
        closed_event = None
        for kind, frm, to, n in events:
            eid = await _event(conn, r["id"], project, person_id, kind, frm, to, n)
            if kind == "status" and to in CLOSED:
                closed_event = eid
        # Told in the same transaction: whoever a new source reaches, and on Done or Dropped,
        # everyone the task's sources reach (personnotices).
        if added:
            await pn.task_made(conn, r["id"], project, person_id)
        if closed_event is not None:
            await pn.task_closed(conn, r["id"], project, person_id, closed_event)
    return (await _with_sources(conn, [_row(r)]))[0]


# ── comments (members) ───────────────────────────────────────────────────────

async def comment(conn, project: str, number: int, person_id: int, access: dict, body) -> dict:
    """A member's comment on a task they can read (the router checks that first). The
    site's suspension and daily limit apply: answers, comments and task comments count
    together."""
    if not (access or {}).get("member"):
        raise PermissionError("only this project's members comment on its tasks")
    await ensure_schema(conn)
    await sc.ensure_schema(conn)
    text = sc.clean_body(body)
    if len(text) < sc.MIN_BODY:
        raise Invalid("write something first")
    if await sc.is_suspended(conn, person_id, project):
        raise sc.Suspended("a reviewer has suspended your commenting on this project")
    recent = await conn.fetchval(
        "SELECT (SELECT count(*) FROM project_site_comment WHERE person_id = $1 AND created_at > now() - interval '1 day')"
        " + (SELECT count(*) FROM project_site_task_event WHERE person_id = $1 AND kind = 'comment' "
        "AND at > now() - interval '1 day')", person_id)
    if recent >= sc.DAILY_LIMIT:
        raise sc.RateLimited(f"{sc.DAILY_LIMIT} answers and comments a day is the limit; try again tomorrow")
    tid = await conn.fetchval("SELECT id FROM project_site_task WHERE project = $1 AND number = $2", project, number)
    if tid is None:
        raise NotFound(f"no task T{number}")
    eid = await conn.fetchval(
        "INSERT INTO project_site_task_event (task_id, project, person_id, kind, note) "
        "VALUES ($1, $2, $3, 'comment', $4) RETURNING id", tid, project, person_id, text)
    return {"id": eid, "number": number, "body": text}


async def hide_comment(conn, project: str, number: int, event_id: int, access: dict, actor: str) -> dict:
    """A manager hides one comment on a task (it stays in the history, shown to managers)."""
    _require_manager(access)
    await ensure_schema(conn)
    r = await conn.fetchrow(
        "UPDATE project_site_task_event e SET hidden_at = now(), hidden_by = $4 FROM project_site_task t "
        "WHERE e.id = $3 AND e.task_id = t.id AND t.project = $1 AND t.number = $2 AND e.kind = 'comment' "
        "AND e.hidden_at IS NULL RETURNING e.id", project, number, event_id, actor)
    if r is None:
        raise NotFound("no such comment on this task")
    return {"id": r["id"], "hidden": True}
