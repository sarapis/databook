"""Reports of a problem with a page: the ONE private store of what readers tell us
(owner, 2026-10-30; docs/REPORT-A-PROBLEM-PLAN.md).

Two doors write here, and nothing in this table is ever shown on a public page:
  - "Report a problem" on EVERY public page: a SIGNED-IN person says what is wrong and,
    if they like, points at the row, figure or chart they mean (`target_*`);
  - "Share more information about this contract" on every contract page (owner,
    2026-10-21): ANYONE, signed out, with an email address and a Turnstile token. Its
    rows are `target_kind = 'contract'`. This table WAS `contract_message`: ensure()
    renames it once and adds the new columns, so no message is lost.

Triage is the Workspace review queue `page-reports` (reviewqueue.PageReportsQueue), one
unit per project (`page-reports#<project>`, workspace_projects.json `by_project`): a
report goes to the reviewers of the project its PAGE belongs to (project_for, decided
here from the path, never taken from the request), and a page no project owns goes to
Ops. A reviewer marks it Fixed, Not a problem, or Spam; a report that is real but not
fixed yet simply stays waiting. A report never edits anything: the fix is made the
usual way and the note says where.

PRIVATE, like modules/peoplefinding: the one reader is routers/page_reports.py. Never in
the MCP (ensure() REVOKEs the table from the MCP's role and asserts it), never in git or
the nightly export, never in a log line (only the row id). A contract sender's EMAIL is
read only by `/restricted/page-reports/{id}/reply-to`, admins only; the queue shows a
link to it, never the address. A signed-in reporter is a `person_id` (the accounts
database's): reviewers see their display name, and they see their own reports at
/my/contributions#reports.

The client's IP is never stored: `ip_hash` is an HMAC of it under a key derived from
the Turnstile secret, so the box's database alone cannot be reversed to addresses.

Pure: the vocabulary, the table, the checks. The router does the I/O.
"""
from __future__ import annotations

import hashlib
import hmac
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLE = "page_report"
LEGACY_TABLE = "contract_message"

QUEUE = "page-reports"
DEFAULT_PROJECT = "ops"

MIN_MESSAGE = 20         # the contract box's (anonymous: a real message, not "hi")
MIN_REPORT = 10          # a signed-in report: "12704 is missing" is a report
MAX_MESSAGE = 4000
MAX_EMAIL = 254          # RFC 5321's path limit
MAX_PATH = 512
MAX_TARGET_ID = 200
MAX_TARGET_TEXT = 300
MAX_LOCATOR = 300

# What a reader is telling us: one tap in the dialog, so a reviewer can sort. A suggestion
# (owner, 2026-11-09: the control asks "How can we improve this page?") is first and the default.
CATEGORIES = {
    "suggestion": "Suggestion",
    "wrong-figure": "Wrong figure",
    "wrong-name": "Wrong name or link",
    "missing": "Something is missing",
    "broken": "Broken or confusing",
    "other": "Other",
}

# What a picked target may be. `data-db-item="kind:id"` on the page names one of these
# kinds; the picker's fallback (a row, a stat, a heading with no such attribute) sends
# `element`, and the text the reader saw is what identifies it.
TARGET_KINDS = ("page", "element", "title", "org", "contract", "vendor", "solicitation",
                "exam", "figure", "chart", "row", "project", "host", "building", "district",
                # A shared artifact (C2): its address is a key, so a report names the artifact
                # ("artifact/<id>") and the path "/artifact", never the link.
                "artifact")
_TARGET_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._:#/\-]{0,199}$")

# The rate limits. Counted over ACCEPTED rows only, so a refused attempt costs nothing.
#   per network (IP)  5 an hour, 20 a day  (the contract box, signed out)
#   per email         3 an hour, 10 a day  (the contract box, signed out)
#   per person        5 per 10 minutes, 20 a day (a signed-in report; sitecomments' day)
#   site-wide         300 a day, BOTH doors: a flood cannot bury the reviewers' queue;
#                     past it the forms say they are unavailable.
LIMITS = (
    ("ip", 3600, 5), ("ip", 86400, 20),
    ("email", 3600, 3), ("email", 86400, 10),
    ("site", 86400, 300),
)
PERSON_LIMITS = (
    ("person", 600, 5), ("person", 86400, 20),
    ("site", 86400, 300),
)

# Turnstile's widget `action` on the contract page; siteverify echoes it back.
ACTION = "contract-share"

# What a reviewer may decide, and the status each sets. `kept` and `not-useful` are the
# contract box's old decisions, kept readable.
STATUSES = ("pending", "fixed", "not-a-problem", "spam", "kept", "not-useful")
STATUS_LABELS = {
    "pending": "Waiting for a reviewer",
    "fixed": "Fixed",
    "not-a-problem": "Looked at: not a problem",
    "spam": "Closed",
    "kept": "Looked at: useful",
    "not-useful": "Looked at",
}

# The contract reference as the page's URL carries it: a CTR-ID (digits) or a Contract
# ID (CT1-856-20238800377). Anything else is refused before any query.
CONTRACT_REF = r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$"

_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
_CONTROL = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")

# ── which project a page belongs to ─────────────────────────────────────────
# ONE table, read top to bottom; the first match wins. A project-site page belongs to
# its project when that is a Workspace project; every other page to DEFAULT_PROJECT.
# test_page_reports.py pins it against the app's routes.
PAGE_PROJECTS = (
    (re.compile(r"^/research/digital-reform(/|$)"), "digital-services"),
    (re.compile(r"^/o/[^/]+/digital(/|$)"), "digital-services"),
    (re.compile(r"^/(titles|titles-overview|title-stats|t|jobs|jobs-exams|jobs-dashboard)(/|$)"),
     "civil-service-reform"),
    (re.compile(r"^/procurement/review-priority(/|$)"), "procurement-integrity"),
)
_SITE = re.compile(r"^/sites/([a-z0-9][a-z0-9\-]*)(/|$)")


def site_of(path: str) -> str | None:
    """The project site a path is on (`/sites/<slug>/…`), or None."""
    m = _SITE.match(path or "")
    return m.group(1) if m else None


def project_for(path: str, projects) -> str:
    """The Workspace project whose reviewers triage a report about `path`. `projects`:
    the Workspace's project slugs (modules/workspaceprojects)."""
    site = site_of(path)
    if site is not None:
        return site if site in projects else DEFAULT_PROJECT
    for pattern, project in PAGE_PROJECTS:
        if pattern.match(path) and project in projects:
            return project
    return DEFAULT_PROJECT


# ⚠ No ';' inside a statement: ensure() runs each one in turn.
DDL = [
    # The contract box's table becomes this one, ONCE (its rows, ids and decisions kept).
    f"""DO $$ BEGIN
      IF to_regclass('public.{LEGACY_TABLE}') IS NOT NULL AND to_regclass('public.{TABLE}') IS NULL THEN
        ALTER TABLE {LEGACY_TABLE} RENAME TO {TABLE};
        ALTER SEQUENCE IF EXISTS {LEGACY_TABLE}_id_seq RENAME TO {TABLE}_id_seq;
      END IF;
    END $$""",
    f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        id             BIGSERIAL PRIMARY KEY,
        contract_ref   TEXT,
        contract_id    TEXT,
        message        TEXT NOT NULL,
        email          TEXT,
        email_hash     TEXT,
        ip_hash        TEXT,
        submitted_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        status         TEXT NOT NULL DEFAULT 'pending',
        decided_by     TEXT,
        decided_at     TIMESTAMPTZ,
        decision_note  TEXT NOT NULL DEFAULT ''
    )""",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS person_id BIGINT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS page_path TEXT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS project TEXT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS category TEXT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS target_kind TEXT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS target_id TEXT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS target_text TEXT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS target_locator TEXT",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS members_only BOOLEAN NOT NULL DEFAULT false",
    # A signed-in report has no email (the person's account has one) and no IP hash.
    f"ALTER TABLE {TABLE} ALTER COLUMN contract_ref DROP NOT NULL",
    f"ALTER TABLE {TABLE} ALTER COLUMN email DROP NOT NULL",
    f"ALTER TABLE {TABLE} ALTER COLUMN email_hash DROP NOT NULL",
    f"ALTER TABLE {TABLE} ALTER COLUMN ip_hash DROP NOT NULL",
    # The contract box's rows, described the way a report is.
    f"""UPDATE {TABLE} SET page_path = '/procurement/contract/' || contract_ref,
            target_kind = 'contract', target_id = coalesce(contract_id, contract_ref),
            project = '{DEFAULT_PROJECT}'
      WHERE page_path IS NULL AND contract_ref IS NOT NULL""",
    # The status vocabulary grew: the old check (under either name) gives way to this one.
    f"""DO $$ BEGIN
      ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {LEGACY_TABLE}_status_check;
      IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{TABLE}_status_check') THEN
        ALTER TABLE {TABLE} ADD CONSTRAINT {TABLE}_status_check
          CHECK (status IN ('pending', 'fixed', 'not-a-problem', 'spam', 'kept', 'not-useful'));
      END IF;
    END $$""",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_pending ON {TABLE} (submitted_at) WHERE status = 'pending'",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_ip ON {TABLE} (ip_hash, submitted_at)",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_email ON {TABLE} (email_hash, submitted_at)",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_person ON {TABLE} (person_id, submitted_at DESC)",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_when ON {TABLE} (submitted_at)",
    f"REVOKE ALL ON {TABLE} FROM PUBLIC",
]


class Invalid(ValueError):
    """Shown to the sender: says what to fix."""


def _text(value) -> str:
    return _CONTROL.sub("", str(value or "")).strip()


def clean(message, email) -> dict:
    """The contract box's message and email as stored, or Invalid. Control characters
    go, whitespace at the ends goes; the message keeps its line breaks."""
    msg = _text(message)
    if len(msg) < MIN_MESSAGE:
        raise Invalid(f"Please write at least {MIN_MESSAGE} characters.")
    if len(msg) > MAX_MESSAGE:
        raise Invalid(f"Please keep it under {MAX_MESSAGE:,} characters.")
    addr = str(email or "").strip()
    if not addr or len(addr) > MAX_EMAIL or not _EMAIL.match(addr):
        raise Invalid("Please give a valid email address.")
    return {"message": msg, "email": addr}


def clean_path(raw) -> str:
    """The page's path and query as stored: this site's own, `utm_*` dropped (a filter
    in the query is part of what the reader saw, a campaign tag is not). Refused when it
    is not a path on this site."""
    raw = str(raw or "").strip()
    # A browser's location.pathname + search never holds whitespace or a backslash.
    if not raw.startswith("/") or raw.startswith("//") or len(raw) > MAX_PATH * 2 or _CONTROL.search(raw) \
            or re.search(r"\s", raw) or "\\" in raw:
        raise Invalid("That page could not be read. Please reload it and try again.")
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        raise Invalid("That page could not be read. Please reload it and try again.")
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_")])
    path = parts.path + (f"?{query}" if query else "")
    if len(path) > MAX_PATH:
        path = parts.path[:MAX_PATH]
    return path


def clean_report(payload: dict) -> dict:
    """A signed-in report as stored, or Invalid."""
    msg = _text(payload.get("message"))
    if len(msg) < MIN_REPORT:
        raise Invalid(f"Say what should change, in at least {MIN_REPORT} characters.")
    if len(msg) > MAX_MESSAGE:
        raise Invalid(f"Please keep it under {MAX_MESSAGE:,} characters.")
    category = str(payload.get("category") or "").strip()
    if category not in CATEGORIES:
        raise Invalid("Choose what kind of note it is.")
    kind = str(payload.get("target_kind") or "page").strip() or "page"
    if kind not in TARGET_KINDS:
        raise Invalid("What you pointed to could not be read. Point to it again, or clear it.")
    tid = _text(payload.get("target_id"))
    if tid and not _TARGET_ID.match(tid):
        raise Invalid("What you pointed to could not be read. Point to it again, or clear it.")
    text = " ".join(_text(payload.get("target_text")).split())[:MAX_TARGET_TEXT]
    locator = _text(payload.get("target_locator"))[:MAX_LOCATOR]
    if kind == "page":
        tid, text, locator = "", "", ""
    return {"message": msg, "category": category, "page_path": clean_path(payload.get("page_path")),
            "target_kind": kind, "target_id": tid, "target_text": text, "target_locator": locator}


def describe(row: dict) -> str:
    """What a report is about, in words, for a reviewer and for the reporter."""
    kind = row.get("target_kind") or "page"
    text = (row.get("target_text") or "").strip()
    tid = (row.get("target_id") or "").strip()
    if kind == "page":
        return "The whole page"
    if kind == "contract" and not text:
        return f"Contract {tid}"
    return text or f"{kind} {tid}".strip()


def hash_key(secret: str) -> bytes:
    """The HMAC key for ip_hash and email_hash, derived from the Turnstile secret (the
    one secret the contract box needs). Rotating that secret starts the windows afresh.
    ⚠ The derivation string predates the rename: changing it would reset every window."""
    return hashlib.sha256(b"databook contract-message v1|" + (secret or "").encode()).digest()


def ip_hash(key: bytes, ip: str) -> str:
    return hmac.new(key, b"ip|" + (ip or "").strip().encode(), hashlib.sha256).hexdigest()


def email_hash(key: bytes, email: str) -> str:
    return hmac.new(key, b"email|" + (email or "").strip().lower().encode(), hashlib.sha256).hexdigest()


def over_limit(counts: dict, limits=LIMITS) -> str | None:
    """The first limit `counts` reach, or None. `counts` maps (kind, window_s) to the
    number of accepted submissions in that window."""
    for kind, window, cap in limits:
        if counts.get((kind, window), 0) >= cap:
            return kind
    return None


# One query: every window's count, for this IP and this email, plus the site's day.
COUNT_SQL = f"""
SELECT
  count(*) FILTER (WHERE ip_hash = $1 AND submitted_at > now() - interval '1 hour')    AS ip_hour,
  count(*) FILTER (WHERE ip_hash = $1)                                                 AS ip_day,
  count(*) FILTER (WHERE email_hash = $2 AND submitted_at > now() - interval '1 hour') AS email_hour,
  count(*) FILTER (WHERE email_hash = $2)                                              AS email_day,
  count(*)                                                                             AS site_day
FROM {TABLE}
WHERE submitted_at > now() - interval '1 day'
"""

# The same for a signed-in person, plus whether they reported THIS target on THIS page
# in the last day ($2 page path, $3 target kind, $4 target id, $5 target text).
# ⚠ The text is part of the target: the picker's fallback picks (a row, a stat, a chart, a
# block) all send kind `element` with NO id, so without it every second pick on a page read
# as a repeat of the first and was refused for the rest of the day (an agency user, 11-14).
PERSON_COUNT_SQL = f"""
SELECT
  count(*) FILTER (WHERE person_id = $1 AND submitted_at > now() - interval '10 minutes') AS person_10m,
  count(*) FILTER (WHERE person_id = $1)                                                 AS person_day,
  count(*)                                                                               AS site_day,
  count(*) FILTER (WHERE person_id = $1 AND page_path = $2 AND target_kind = $3
                     AND coalesce(target_id, '') = $4
                     AND coalesce(target_text, '') = $5)                                 AS same
FROM {TABLE}
WHERE submitted_at > now() - interval '1 day'
"""


# The Workspace queue's SQL (reviewqueue.PageReportsQueue), here so this module and its
# router stay the only files that name the table. ⚠ The queue never selects `email`: an
# item says only whether there is one (`has_email`), and links an admin to it.
QUEUE_SQL = f"""
SELECT id, page_path, project, category, target_kind, target_id, target_text, target_locator,
       message, person_id, (email IS NOT NULL) AS has_email, members_only, status,
       submitted_at, decided_at, decided_by, decision_note
  FROM {TABLE}
 WHERE status = 'pending' OR decided_at > now() - interval '14 days'
 ORDER BY (status = 'pending') DESC, submitted_at, id
 LIMIT $1
"""
# Decided before the queue existed (the contract box's own admin page), still listed.
DECIDED_SQL = f"SELECT id FROM {TABLE} WHERE status <> 'pending' AND decided_at > now() - interval '14 days'"
ROW_SQL = f"SELECT project, person_id, members_only FROM {TABLE} WHERE id = $1"
DECIDE_SQL = f"""
UPDATE {TABLE} SET status = $2, decided_by = $3, decided_at = now(), decision_note = $4
 WHERE id = $1
RETURNING id, person_id, page_path, target_kind, target_id, target_text
"""


def counts_of(row) -> dict:
    row = row or {}
    return {("ip", 3600): int(row.get("ip_hour") or 0), ("ip", 86400): int(row.get("ip_day") or 0),
            ("email", 3600): int(row.get("email_hour") or 0), ("email", 86400): int(row.get("email_day") or 0),
            ("site", 86400): int(row.get("site_day") or 0)}


def person_counts_of(row) -> dict:
    row = row or {}
    return {("person", 600): int(row.get("person_10m") or 0),
            ("person", 86400): int(row.get("person_day") or 0),
            ("site", 86400): int(row.get("site_day") or 0)}


async def site_weekly(conn, weeks: int, today) -> dict | None:
    """Reports and suggestions on pages (a signed-out report has no person), site-wide, for /admin/usage (routers/usage.py): how many a week (Monday, UTC), from how many
    people, the last `weeks` weeks, and all time. Counts only, never a row. None while the table does not exist."""
    try:
        import usagestats as us
    except ImportError:                                 # pragma: no cover
        from modules import usagestats as us
    if not await conn.fetchval("SELECT to_regclass('page_report') IS NOT NULL"):
        return None
    weeks_sql, totals_sql = us.weekly_sql("page_report", "submitted_at")
    return us.weekly(await conn.fetch(weeks_sql, weeks), await conn.fetchrow(totals_sql), weeks, today)


async def status_counts(conn, person_id: int) -> list:
    """A person's own reports on pages, counted by nothing but their number (a report is private, whatever its status), all time (the totals /my and
    /my/contributions print: modules/mydashboard.contribution_totals). Reads no row
    of anyone else's; a table not created yet holds none of theirs."""
    if not await conn.fetchval("SELECT to_regclass('page_report') IS NOT NULL"):
        return []
    return [{"status": r["status"], "check_result": r["check_result"], "n": r["n"]} for r in await conn.fetch(
        "SELECT NULL::text AS status, NULL::text AS check_result, count(*) AS n FROM page_report WHERE person_id = $1", person_id)]


async def mine(conn, person_id: int, limit: int = 200) -> list:
    """A person's own reports, newest first, as THEY may read them (/my/contributions and the
    account's download): never the sender email, the hashes or who decided; a spam verdict's note
    is the reviewers' business, so the reporter reads it as empty. A table not created yet
    holds none of theirs."""
    if not await conn.fetchval(f"SELECT to_regclass('{TABLE}') IS NOT NULL"):
        return []
    rows = await conn.fetch(
        f"""SELECT id, page_path, project, category, target_kind, target_id, target_text, message,
                   submitted_at, status, decided_at, decision_note
              FROM {TABLE} WHERE person_id = $1
             ORDER BY submitted_at DESC, id DESC LIMIT $2""", person_id, limit)
    out = []
    for r in rows:
        d = dict(r)
        d["decision_note"] = "" if d["status"] == "spam" else (d["decision_note"] or "")
        out.append(d)
    return out


async def ensure(conn) -> bool:
    """Create (or take over) the table and take it from the MCP's role, then CHECK it:
    a REVOKE that silently did nothing would leave every sender's email one MCP query
    away. Returns whether the role exists (it does on prod; a local or CI database may
    not)."""
    for stmt in DDL:
        await conn.execute(stmt)
    return await mcpprivate.revoke(conn, (TABLE,))


async def unlink_person(conn, person_id: int) -> int:
    """A deleted account's reports stay in the triage queue, no longer anyone's: the sender
    link goes (a signed-in report carries no address of its own)."""
    if not await conn.fetchval(f"SELECT to_regclass('{TABLE}') IS NOT NULL"):
        return 0
    rows = await conn.fetch(f"UPDATE {TABLE} SET person_id = NULL WHERE person_id = $1 RETURNING id", person_id)
    return len(rows)
