"""Recommending someone to answer a question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §2 J3, §4.4–4.5,
§5, §6, §8; PR 4). A signed-in reader names someone who could answer a PUBLIC question: Databook
emails them, once, with the question, what answering it moves, and one button. The person owes
nobody anything and can say no in one click; the recommender is never told which.

⚠ THE ONE OWNER of `project_site_recommendation` and `recommendation_optout`: every rule here.
`recommend()` decides a new one's state, `due()` and `mark_sent()` are the sender's (the app
holds the mailer and the accounts), `decline()` / `opt_out()` are the email's no-sign-in links,
`arrived()` and `answered()` follow the person to their answer.

States: `queued` (a City address, waiting on a manager's OK, C4) → `ready` (to be sent) → `sent`
→ `joined` (they opened the question signed in) → `answered`; or `held` (a cap, an opt-out, a
stop, a bounce, a duplicate: the recommender is not told which; `held_reason` says), `declined`
("Not the right person?"), or `revoked` (a manager).

PRIVACY. The recommender sees ONE confirmation whatever happens (RECOMMENDED), so the form never
reveals whether an address has an account or has opted out; only their own caps are said. The
plaintext address is cleared 90 days after sending when the person never joined (C6), keeping
its hash for the caps. A note is plain text, links removed, 500 characters. Nothing here is
public: ensure_schema REVOKEs both tables from the open MCP's role and checks.

CAPS (C7): per recommender 3 a day and 10 a week, over every project; per address one email per
question ever and at most one recommendation email a week (later ones wait and go together);
per project 30 sends a day, then all held and an error raised to Sentry (a circuit breaker).
Never the recommender's own address. An address on the opt-out list, the project's stop list,
or that bounced is never sent to: asked again at SEND time (stops(), which the notices sender
asks too). If a list cannot be read, nothing is sent (the caller's transaction fails).
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import logging
import re
import secrets

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("project_site_recommendation", "recommendation_optout")
STATES = ("queued", "ready", "sent", "joined", "answered", "held", "declined", "revoked")
HELD_REASONS = ("cap_address_question", "weekly", "project_cap", "self", "optout", "stopped", "send_failed", "not_public")
# Held for a reason that may lift (the week ends; and, if one is ever added, a release): an opt-out
# must reach these too, or a stop made while a row waits is overtaken by its send (review 2026-11-20 M4).
RELEASABLE = ("weekly", "project_cap", "send_failed", "not_public")
# What Resend said about an address (the webhook's bounce, suppression or complaint): it is mailed
# for NO purpose, suggestions or notices (review 2026-11-20 M6). A link opt-out stops suggestions only.
UNDELIVERABLE = ("bounce", "complaint")
PURPOSES = ("suggestion", "notice")
MAX_NOTE = 500
MAX_NAME = 80
PER_DAY = 3
PER_WEEK = 10
PROJECT_PER_DAY = 30
ADDRESS_EVERY_DAYS = 7
CLEAR_AFTER_DAYS = 90
LINK_DAYS = 14
REPLY_DAYS = 30
SEND_ATTEMPTS = 3
# Timed retries of held rows (owner, 2026-11-20, review M7): a failed send is tried again at most
# SEND_ATTEMPTS times in all, at least RETRY_FAILED_AFTER apart; a suggestion held because its
# question stopped being public is looked at again every RECHECK_NOT_PUBLIC_AFTER; one held by the
# project's daily cap goes in a later day's batch. All three only while the suggestion is younger
# than RETRY_WITHIN_DAYS (from created_at): an older one stays held and nobody is emailed.
RETRY_FAILED_AFTER = "1 day"
RECHECK_NOT_PUBLIC_AFTER = "1 hour"
RETRY_WITHIN_DAYS = 30
# The one thing the recommender is told, whatever happened (§2 J3).
RECOMMENDED = "Thanks. We'll email them, unless they have asked us not to."
# City addresses wait for a manager's OK (C4): the City's own domains, any subdomain.
CITY_DOMAINS = ("nyc.gov", "cityofnewyork.us", "nychhc.org", "nycedc.com", "schools.nyc.gov")
_LOCK = 7_310_417

logger = logging.getLogger(__name__)

DDL = """
CREATE TABLE IF NOT EXISTS project_site_recommendation (
    id                 bigserial PRIMARY KEY,
    project            text NOT NULL,
    slug               text NOT NULL,
    number             integer NOT NULL,
    recommender_id     bigint,
    recommender_hash   text,
    parent_id          bigint REFERENCES project_site_recommendation(id),
    email              text,
    email_hash         text NOT NULL,
    name               text CHECK (name IS NULL OR length(name) <= 80),
    note               text CHECK (note IS NULL OR length(note) <= 500),
    state              text NOT NULL CHECK (state IN ('queued', 'ready', 'sent', 'joined', 'answered', 'held', 'declined', 'revoked')),
    held_reason        text,
    token_hash         text NOT NULL UNIQUE,
    invitation_id      bigint,
    joined_person_id   bigint,
    answer_comment_id  bigint,
    attempts           integer NOT NULL DEFAULT 0,
    approved_by        bigint,
    created_at         timestamptz NOT NULL DEFAULT now(),
    sent_at            timestamptz,
    state_at           timestamptz NOT NULL DEFAULT now(),
    CHECK (recommender_id IS NOT NULL OR recommender_hash IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_project_site_recommendation_q ON project_site_recommendation (project, slug, state);
CREATE INDEX IF NOT EXISTS idx_project_site_recommendation_addr ON project_site_recommendation (email_hash, created_at);
CREATE INDEX IF NOT EXISTS idx_project_site_recommendation_by ON project_site_recommendation (recommender_id, created_at);
CREATE INDEX IF NOT EXISTS idx_project_site_recommendation_due ON project_site_recommendation (state) WHERE state IN ('ready', 'held');
ALTER TABLE project_site_recommendation ADD COLUMN IF NOT EXISTS attempts integer NOT NULL DEFAULT 0;
ALTER TABLE project_site_recommendation ADD COLUMN IF NOT EXISTS link_hash text;
ALTER TABLE project_site_recommendation ADD COLUMN IF NOT EXISTS link_expires_at timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_site_recommendation_link ON project_site_recommendation (link_hash)
    WHERE link_hash IS NOT NULL;
ALTER TABLE project_site_recommendation ADD COLUMN IF NOT EXISTS reply_hash text;
ALTER TABLE project_site_recommendation ADD COLUMN IF NOT EXISTS reply_expires_at timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_site_recommendation_reply ON project_site_recommendation (reply_hash)
    WHERE reply_hash IS NOT NULL;
CREATE TABLE IF NOT EXISTS recommendation_optout (
    email_hash  text PRIMARY KEY,
    source      text NOT NULL CHECK (source IN ('link', 'complaint', 'bounce')),
    created_at  timestamptz NOT NULL DEFAULT now()
)
"""
_ready = False
_role = False


class Invalid(ValueError):
    """Refused before anything is stored. The message is shown to the person."""


class OverCap(Exception):
    """The recommender reached their own limit (the one thing the form says; HTTP 429)."""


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

_EMAIL = re.compile(r"[^@\s<>\"',;]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)


def clean_email(raw) -> str:
    e = str(raw or "").strip().lower()
    if len(e) > 254 or not _EMAIL.fullmatch(e):
        raise Invalid("enter their email address")
    return e


def email_hash(email: str) -> str:
    """The key every cap and the opt-out list use; the address itself is cleared later (C6)."""
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    """The email's own key (its "Not the right person?" and stop links): 32 random bytes."""
    return secrets.token_urlsafe(32)


def clean_note(raw) -> str | None:
    """Plain text, links removed, 500 characters, or None."""
    note = _URL.sub("", str(raw or ""))
    note = re.sub(r"[<>]", "", note)
    note = re.sub(r"[ \t]+", " ", note).strip()
    if len(note) > MAX_NOTE:
        raise Invalid(f"a note is at most {MAX_NOTE} characters")
    return note or None


def clean_name(raw) -> str | None:
    name = re.sub(r"[<>\r\n\t]", "", str(raw or "")).strip()
    name = _URL.sub("", name).strip()
    if len(name) > MAX_NAME:
        raise Invalid(f"a name is at most {MAX_NAME} characters")
    return name or None


def is_city(email: str) -> bool:
    domain = email.rsplit("@", 1)[-1].lower()
    return any(domain == d or domain.endswith("." + d) for d in CITY_DOMAINS)


def same_token(a: str | None, b: str | None) -> bool:
    return bool(a and b) and hmac.compare_digest(a, b)


# ── may this address be mailed? ──────────────────────────────────────────────

async def stops(conn, email: str | None, purpose: str, project: str | None = None) -> str | None:
    """Whether an address may be mailed for a purpose NOW (review 2026-11-20 Theme 1: M4, M6): the
    one question each api-side sender asks at send time, never only when a row was made, since a
    stop can come between the two. None when it may; else why not:
      - 'bounce' / 'complaint': Resend said so (the webhook, via opt_out): no purpose;
      - 'optout': "Don't email me suggestions" from an email's link: suggestions only;
      - 'stopped': the project's stop list (decision 48): suggestions about that project only.
    A store that cannot be read raises: the caller then sends nothing."""
    if purpose not in PURPOSES:
        raise ValueError(f"purpose is one of {PURPOSES}")
    try:
        email = clean_email(email)
    except Invalid:
        return "bounce"                                 # no address that can be mailed
    await ensure_schema(conn)
    source = await conn.fetchval("SELECT source FROM recommendation_optout WHERE email_hash = $1", email_hash(email))
    if source in UNDELIVERABLE:
        return source
    if purpose == "notice":
        return None
    if source is not None:
        return "optout"
    if project is not None and await _stopped(conn, project, email):
        return "stopped"
    return None


# ── recommending ─────────────────────────────────────────────────────────────

async def _stopped(conn, project: str, email: str) -> bool:
    """The project's own stop list (decision 48): "stop emails about this project"."""
    if not await conn.fetchval("SELECT to_regclass('public.project_site_reminder_stop') IS NOT NULL"):
        return False
    return bool(await conn.fetchval("SELECT 1 FROM project_site_reminder_stop WHERE project = $1 AND email = $2",
                                    project, email))


async def recommend(conn, project: str, q: dict, email, name, note, recommender_id: int | None,
                    recommender_email: str | None, parent_id: int | None = None) -> dict:
    """Record one recommendation for a PUBLIC question `q` ({slug, number}) the caller checked.
    `recommender_id` is the signed-in person, or None for "Suggest someone instead" from the
    email (E6), counted then by `recommender_email`'s hash. Returns {id, state}: the
    caller says RECOMMENDED whatever the state; the email's key is minted when it is sent
    (due()). Raises OverCap (the recommender's own limit) or
    Invalid."""
    await ensure_schema(conn)
    email = clean_email(email)
    note, name = clean_note(note), clean_name(name)
    rhash = email_hash(recommender_email) if recommender_email else None
    if recommender_id is None and rhash is None:
        raise Invalid("a recommendation names who made it")
    h = email_hash(email)
    token = new_token()
    who = "recommender_id = $1" if recommender_id is not None else "recommender_hash = $1"
    whom = recommender_id if recommender_id is not None else rhash
    async with conn.transaction():
        # The recommender's caps are counted under a lock on the RECOMMENDER, so parallel posts
        # naming different addresses cannot each see a count under the cap (review 2026-11-20 M7);
        # then the address's (one per question). Always in this order, so two never deadlock.
        await conn.execute("SELECT pg_advisory_xact_lock($1, hashtext($2))", _LOCK, f"by:{whom}")
        await conn.execute("SELECT pg_advisory_xact_lock($1, hashtext($2))", _LOCK, h)
        day = await conn.fetchval(f"SELECT count(*) FROM project_site_recommendation WHERE {who} "
                                  "AND created_at > now() - interval '1 day'", whom)
        week = await conn.fetchval(f"SELECT count(*) FROM project_site_recommendation WHERE {who} "
                                   "AND created_at > now() - interval '7 days'", whom)
        if day >= PER_DAY or week >= PER_WEEK:
            raise OverCap(f"You can suggest {PER_DAY} people a day and {PER_WEEK} a week. Try again later.")
        reason = None
        if rhash == h or (recommender_email and email == recommender_email.strip().lower()):
            reason = "self"
        elif await conn.fetchval("SELECT 1 FROM recommendation_optout WHERE email_hash = $1", h):
            reason = "optout"
        elif await _stopped(conn, project, email):
            reason = "stopped"
        elif await conn.fetchval("SELECT 1 FROM project_site_recommendation WHERE project = $1 AND slug = $2 "
                                 "AND email_hash = $3 AND state <> 'revoked'", project, q["slug"], h):
            reason = "cap_address_question"
        state = "held" if reason else ("queued" if is_city(email) else "ready")
        rid = await conn.fetchval(
            "INSERT INTO project_site_recommendation (project, slug, number, recommender_id, recommender_hash, parent_id, "
            "email, email_hash, name, note, state, held_reason, token_hash) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13) RETURNING id",
            project, q["slug"], int(q["number"]), recommender_id, rhash if recommender_id is None else None,
            parent_id, email, h, name, note, state, reason, token_hash(token))
    return {"id": rid, "state": state}


# ── sending (the app's command) ──────────────────────────────────────────────

async def due(conn, limit: int = 50) -> list:
    """The recommendations to email now, one entry per ADDRESS: [{email, ids, items: [row]}].
    Each item carries its `token`, minted here (the email's links).
    `ready` ones, plus the ones held only by the weekly limit once the address's week is up,
    folded into one email. An address mailed in the last ADDRESS_EVERY_DAYS days waits (its
    `ready` rows become held 'weekly'); a project over PROJECT_PER_DAY today holds the rest
    and raises an error. UNFILTERED by accounts: the app decides the link."""
    await ensure_schema(conn)
    out: dict = {}
    async with conn.transaction():
        # Held rows come back by themselves (owner, 2026-11-20, review M7), oldest first so a held
        # row goes before newer ones, each asked every rule below again: `weekly` and `project_cap`
        # whenever due; `send_failed` a day after its last try while tries are left; `not_public`
        # hourly (the router re-checks the question is public). The three timed retries only while
        # the suggestion is younger than RETRY_WITHIN_DAYS: an older one stays held, unsent.
        rows = await conn.fetch(
            "SELECT * FROM project_site_recommendation WHERE (state = 'ready' "
            "OR (state = 'held' AND held_reason = 'weekly') "
            f"OR (state = 'held' AND created_at > now() - interval '{int(RETRY_WITHIN_DAYS)} days' AND ("
            "     held_reason = 'project_cap' "
            f"    OR (held_reason = 'send_failed' AND attempts < {int(SEND_ATTEMPTS)} "
            f"        AND state_at <= now() - interval '{RETRY_FAILED_AFTER}') "
            f"    OR (held_reason = 'not_public' AND state_at <= now() - interval '{RECHECK_NOT_PUBLIC_AFTER}')))) "
            "AND email IS NOT NULL ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT $1", limit * 3)
        sent_today: dict = {}
        why_not: dict = {}
        for r in rows:
            # Asked again NOW: an opt-out, a bounce, a complaint or the project's stop list may have
            # come since the row was made or held (review 2026-11-20 M4).
            key = (r["email_hash"], r["project"])
            if key not in why_not:
                why_not[key] = await stops(conn, r["email"], "suggestion", r["project"])
            if why_not[key] is not None:
                await conn.execute("UPDATE project_site_recommendation SET state = 'held', held_reason = $2, "
                                   "state_at = now() WHERE id = $1", r["id"],
                                   "stopped" if why_not[key] == "stopped" else "optout")
                continue
            # One email per question per address, ever (C7): asked again for a row coming back.
            if r["state"] == "held" and await conn.fetchval(
                    "SELECT 1 FROM project_site_recommendation WHERE project = $1 AND slug = $2 AND email_hash = $3 "
                    "AND id <> $4 AND sent_at IS NOT NULL", r["project"], r["slug"], r["email_hash"], r["id"]):
                await conn.execute("UPDATE project_site_recommendation SET held_reason = 'cap_address_question', "
                                   "state_at = now() WHERE id = $1", r["id"])
                continue
            last = await conn.fetchval("SELECT max(sent_at) FROM project_site_recommendation WHERE email_hash = $1",
                                       r["email_hash"])
            if last is not None and last > datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=ADDRESS_EVERY_DAYS) \
                    and r["email_hash"] not in out:
                if r["state"] == "ready":
                    await conn.execute("UPDATE project_site_recommendation SET state = 'held', held_reason = 'weekly', "
                                       "state_at = now() WHERE id = $1", r["id"])
                continue
            p = r["project"]
            if p not in sent_today:
                sent_today[p] = await conn.fetchval(
                    "SELECT count(*) FROM project_site_recommendation WHERE project = $1 AND sent_at > now() - interval '1 day'", p)
            if sent_today[p] >= PROJECT_PER_DAY:
                # A row already held keeps its reason and place (oldest first) and raises nothing new.
                if not (r["state"] == "held" and r["held_reason"] == "project_cap"):
                    await conn.execute("UPDATE project_site_recommendation SET state = 'held', held_reason = 'project_cap', "
                                       "state_at = now() WHERE id = $1", r["id"])
                    logger.error("[recommend] %s reached %s recommendation emails today: the rest are held", p, PROJECT_PER_DAY)
                continue
            sent_today[p] += 1
            # The email's own key, minted now: only the hash is kept, so this send's links are the
            # only working ones (a send that is tried again gets new ones).
            token = new_token()
            # ...and the one-click sign-in link's (§8.1): 14 days, clickable again in that time. The
            # app uses it only for an account holder who may sign in by an emailed link.
            link = new_token()
            # ...and its reply address's (§10.2): 16 random bytes, 30 days (E3), email-safe.
            reply = secrets.token_hex(16)
            await conn.execute("UPDATE project_site_recommendation SET token_hash = $2, link_hash = $3, "
                               f"link_expires_at = now() + interval '{int(LINK_DAYS)} days', reply_hash = $4, "
                               f"reply_expires_at = now() + interval '{int(REPLY_DAYS)} days' WHERE id = $1",
                               r["id"], token_hash(token), token_hash(link), token_hash(reply))
            entry = out.setdefault(r["email_hash"], {"email": r["email"], "ids": [], "items": []})
            entry["ids"].append(r["id"])
            entry["items"].append({**{k: r[k] for k in ("id", "project", "slug", "number", "recommender_id", "parent_id",
                                                         "name", "note")}, "token": token, "link_token": link,
                                  "reply_token": reply})
            if len(out) >= limit:
                break
    return list(out.values())


async def mark_sent(conn, ids, ok: bool, invitation_id: int | None = None) -> int:
    """The app sent (or failed to send) these. A failure is held `send_failed` and due() tries it
    again a day later, SEND_ATTEMPTS tries in all; after the last it stays held."""
    ids = sorted({int(i) for i in ids or []})
    if not ids:
        return 0
    await ensure_schema(conn)
    if ok:
        r = await conn.execute(
            "UPDATE project_site_recommendation SET state = 'sent', held_reason = NULL, sent_at = now(), state_at = now(), "
            "invitation_id = coalesce($2, invitation_id) WHERE id = ANY($1::bigint[]) AND state IN ('ready', 'held')",
            ids, invitation_id)
    else:
        r = await conn.execute(
            "UPDATE project_site_recommendation SET attempts = attempts + 1, "
            "state = 'held', held_reason = 'send_failed', "
            "state_at = now() WHERE id = ANY($1::bigint[])", ids)
    return int(r.split()[-1])


async def clear_old_addresses(conn) -> int:
    """C6: an address sent to more than CLEAR_AFTER_DAYS ago whose person never joined is
    cleared; its hash stays for the caps."""
    await ensure_schema(conn)
    r = await conn.execute(
        "UPDATE project_site_recommendation SET email = NULL WHERE email IS NOT NULL AND joined_person_id IS NULL "
        f"AND coalesce(sent_at, created_at) < now() - interval '{int(CLEAR_AFTER_DAYS)} days'")
    return int(r.split()[-1])


# ── the email's links (no sign-in) ───────────────────────────────────────────

async def by_token(conn, token: str) -> dict | None:
    if not token or len(token) > 100:
        return None
    await ensure_schema(conn)
    # The email's "Not the right person?" key, or, while it still works, the SAME email's sign-in
    # link (§8.1): the question page's "Not you?" (§10.4) signs out and opens this page with it,
    # since only the link's key reached that browser. Both were sent to one address in one email.
    r = await conn.fetchrow("SELECT * FROM project_site_recommendation WHERE token_hash = $1 "
                            "OR (link_hash = $1 AND link_expires_at > now()) LIMIT 1", token_hash(token))
    return dict(r) if r else None


async def answer_link(conn, token: str) -> dict | None:
    """The suggestion a one-click sign-in link (§8.1) is for, while it may sign them in: within its
    14 days, sent to them and not declined or revoked, its address still kept. None otherwise
    (the app then offers the ordinary sign-in). `sign_in` is False once they answered: the
    link then only opens the page."""
    if not token or len(token) > 100:
        return None
    await ensure_schema(conn)
    r = await conn.fetchrow(
        "SELECT id, project, slug, number, email, state FROM project_site_recommendation WHERE link_hash = $1 "
        "AND link_expires_at > now() AND state IN ('sent', 'joined', 'answered') AND email IS NOT NULL",
        token_hash(token))
    if r is None:
        return None
    return {**dict(r), "sign_in": r["state"] != "answered"}


async def active_links(conn, email: str | None) -> list:
    """The one-click sign-in links (§8.1) that still sign this address in, newest first, for the
    account page's list with a Revoke each (§8, "the email is forwarded"): emailed, unexpired, and
    the question not yet answered by them (answered, a link only opens the page). [{id, project,
    number, sent_at, expires_at}]; never the token."""
    email = clean_email(email or "")
    if not email:
        return []
    return [dict(r) for r in await conn.fetch(
        "SELECT id, project, number, sent_at, link_expires_at AS expires_at FROM project_site_recommendation "
        "WHERE email_hash = $1 AND link_hash IS NOT NULL AND link_expires_at > now() AND state IN ('sent', 'joined') "
        "ORDER BY sent_at DESC NULLS LAST, id DESC LIMIT 50", email_hash(email))]


async def sent_to(conn, email: str | None) -> list:
    """Every question emailed to this address (sent, joined, answered, or turned down), newest
    first, for its person's "My Questions" page (owner, 2026-11-16). Matched by the address's
    hash, which outlives the cleared address (C6). [{id, project, slug, number, recommender_id,
    parent_id, note, state, sent_at}]; never a token."""
    try:
        email = clean_email(email or "")
    except Invalid:
        return []
    await ensure_schema(conn)
    return [dict(r) for r in await conn.fetch(
        "SELECT id, project, slug, number, recommender_id, parent_id, note, state, sent_at FROM project_site_recommendation "
        "WHERE email_hash = $1 AND sent_at IS NOT NULL AND state IN ('sent', 'joined', 'answered', 'declined') "
        "ORDER BY sent_at DESC, id DESC LIMIT 200", email_hash(email))]


async def sent_by(conn, recommender_id: int, limit: int = 200) -> list:
    """Everyone this signed-in person suggested, newest first, for their "My Questions" page (owner,
    2026-11-16). PRIVACY, as the form's one confirmation: never the state, so nobody learns whether
    an address was emailed, held, opted out or declined. Only `answered_publicly`: the answer it led
    to is published (they were told, R3; a private or hidden one stays unsaid). The address is the
    one they typed, until C6 clears it. [{id, project, slug, number, name, email, note, created_at,
    answer_comment_id (only when public), answered_publicly}]"""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT r.id, r.project, r.slug, r.number, r.name, r.email, r.note, r.created_at, "
        "CASE WHEN c.id IS NOT NULL THEN r.answer_comment_id END AS answer_comment_id "
        "FROM project_site_recommendation r LEFT JOIN project_site_comment c ON c.id = r.answer_comment_id "
        "AND c.status = 'published' AND r.state = 'answered' "
        "WHERE r.recommender_id = $1 ORDER BY r.created_at DESC, r.id DESC LIMIT $2", int(recommender_id), int(limit))
    return [{**dict(r), "answered_publicly": r["answer_comment_id"] is not None} for r in rows]


async def revoke_link(conn, email: str | None, rid: int) -> bool:
    """Stop one sign-in link sent to this address: its key is dropped, so /a/{token} refuses it from
    now on. Only that address's own link (a person revokes nothing of anyone else's); the
    suggestion itself, its "Not the right person?" link and any answer are untouched."""
    email = clean_email(email or "")
    if not email:
        return False
    r = await conn.execute("UPDATE project_site_recommendation SET link_hash = NULL, link_expires_at = NULL "
                           "WHERE id = $1 AND email_hash = $2 AND link_hash IS NOT NULL", int(rid), email_hash(email))
    return r.endswith(" 1")


async def decline(conn, token: str) -> dict | None:
    """"Not the right person?": this question is never sent to them again (one per question
    already holds; this records that they said so). The recommender is not told.

    ⚠ The sign-in link stops WHATEVER the state (review 2026-11-20 M1): the question page's "Not
    you?" opens this page with the sign-in link's own key, and by then the row is usually `joined`
    (they opened the question signed in), so a state-gated clear left that key signing anyone in
    as the addressee until day 14. Only the state change is gated."""
    r = await by_token(conn, token)
    if r is None:
        return None
    await conn.execute("UPDATE project_site_recommendation SET link_hash = NULL, link_expires_at = NULL, "
                       "state = CASE WHEN state IN ('sent', 'ready', 'queued', 'held') THEN 'declined' ELSE state END, "
                       "state_at = CASE WHEN state IN ('sent', 'ready', 'queued', 'held') THEN now() ELSE state_at END "
                       "WHERE id = $1", r["id"])
    return r


async def opt_out(conn, email: str | None, source: str = "link", h: str | None = None) -> None:
    """"Don't email me suggestions again", across every project (or a complaint or bounce):
    every recommendation to the address not yet sent is held too, those waiting on the weekly
    limit included (review 2026-11-20 M4). By address, or by its hash `h` once C6 cleared it.
    A bounce or complaint replaces an earlier link opt-out's source: it also stops notices
    (stops(), M6); a later link opt-out never weakens one."""
    await ensure_schema(conn)
    h = h or email_hash(email or "")
    async with conn.transaction():
        await conn.execute("INSERT INTO recommendation_optout (email_hash, source) VALUES ($1, $2) "
                           "ON CONFLICT (email_hash) DO UPDATE SET source = EXCLUDED.source "
                           "WHERE recommendation_optout.source = 'link' AND EXCLUDED.source <> 'link'", h, source)
        await conn.execute("UPDATE project_site_recommendation SET state = 'held', held_reason = 'optout', state_at = now() "
                           "WHERE email_hash = $1 AND (state IN ('ready', 'queued') "
                           "OR (state = 'held' AND held_reason = ANY($2::text[])))", h, list(RELEASABLE))


# ── following the person to their answer ─────────────────────────────────────

async def for_viewer(conn, project: str, slug: str, email: str | None) -> list:
    """The recommendations that brought this signed-in person to this question (sent, joined or
    answered), oldest first, for the question page's welcome line: [{id, recommender_id,
    recommender_hash, note, state}]."""
    if not email:
        return []
    await ensure_schema(conn)
    return [dict(r) for r in await conn.fetch(
        "SELECT id, recommender_id, recommender_hash, parent_id, note, state FROM project_site_recommendation "
        "WHERE project = $1 AND slug = $2 AND email_hash = $3 AND state IN ('sent', 'joined', 'answered') "
        "ORDER BY created_at, id", project, slug, email_hash(email))]


async def arrived(conn, project: str, slug: str, person_id: int, email: str | None) -> int:
    """They opened the question signed in: each sent recommendation of it to them is `joined`."""
    if not email:
        return 0
    await ensure_schema(conn)
    r = await conn.execute(
        "UPDATE project_site_recommendation SET state = 'joined', joined_person_id = $4, state_at = now() "
        "WHERE project = $1 AND slug = $2 AND email_hash = $3 AND state = 'sent'", project, slug, email_hash(email), person_id)
    return int(r.split()[-1])


async def answered(conn, project: str, slug: str, person_id: int, email: str | None, comment_id: int) -> list:
    """They answered: each recommendation of this question to them is `answered`. Returns the
    recommenders to tell (R3): [{id, recommender_id}] for those with an account."""
    if not email:
        return []
    await ensure_schema(conn)
    rows = await conn.fetch(
        "UPDATE project_site_recommendation SET state = 'answered', joined_person_id = coalesce(joined_person_id, $4), "
        "answer_comment_id = $5, state_at = now() WHERE project = $1 AND slug = $2 AND email_hash = $3 "
        "AND state IN ('sent', 'joined') RETURNING id, recommender_id",
        project, slug, email_hash(email), person_id, comment_id)
    return [dict(r) for r in rows if r["recommender_id"] is not None]


async def recommenders_of(conn, project: str, slug: str) -> list:
    """Everyone with an account who recommended someone for this question (J6: they hear its
    resolution), held and declined ones included: they were told "we'll email them"."""
    await ensure_schema(conn)
    return [r["recommender_id"] for r in await conn.fetch(
        "SELECT DISTINCT recommender_id FROM project_site_recommendation WHERE project = $1 AND slug = $2 "
        "AND recommender_id IS NOT NULL AND state <> 'revoked'", project, slug)]


# ── managers (the City queue, C4; the workspace view, PR 6) ──────────────────

async def overview(conn, project: str) -> dict:
    """For the project's managers (the workspace Questions tab, J5): per question, how many
    suggestions are in each state, and every one waiting on a decision (`queued`, a City
    address) or `held`, with its address while it is kept, its note and who made it. The
    held reason is shown to managers only."""
    await ensure_schema(conn)
    counts: dict = {}
    for r in await conn.fetch("SELECT slug, state, count(*) AS n FROM project_site_recommendation WHERE project = $1 "
                              "GROUP BY slug, state", project):
        counts.setdefault(r["slug"], {})[r["state"]] = r["n"]
    waiting = [dict(r) for r in await conn.fetch(
        "SELECT id, slug, number, email, name, note, state, held_reason, recommender_id, recommender_hash IS NOT NULL AS passed_on, "
        "created_at FROM project_site_recommendation WHERE project = $1 AND state IN ('queued', 'held') "
        "ORDER BY state DESC, created_at DESC LIMIT 200", project)]
    for w in waiting:
        w["created_at"] = w["created_at"].isoformat()
    return {"counts": counts, "waiting": waiting}


async def waiting_counts(conn) -> dict:
    """{project: {"queued": n, "held": n}}: every project's suggestions waiting on a manager (`queued`, a City
    address) or `held`, counts only. Tasks (docs/TASKS-PLAN.md §2; owner, 2026-12-03: its Managers) filters it to the
    projects the person manages; the rows themselves stay on Manage site › Questions."""
    await ensure_schema(conn)
    out: dict = {}
    for r in await conn.fetch("SELECT project, state, count(*) AS n FROM project_site_recommendation "
                              "WHERE state IN ('queued', 'held') GROUP BY project, state"):
        out.setdefault(r["project"], {"queued": 0, "held": 0})[r["state"]] = int(r["n"])
    return out


# ── managers (the City queue, C4) ────────────────────────────────────────────

async def approve(conn, project: str, rid: int, manager_id: int) -> bool:
    await ensure_schema(conn)
    r = await conn.execute("UPDATE project_site_recommendation SET state = 'ready', approved_by = $3, state_at = now() "
                           "WHERE id = $1 AND project = $2 AND state = 'queued'", rid, project, manager_id)
    return r.endswith(" 1")


async def revoke(conn, project: str, rid: int) -> bool:
    await ensure_schema(conn)
    r = await conn.execute("UPDATE project_site_recommendation SET state = 'revoked', state_at = now() "
                           "WHERE id = $1 AND project = $2 AND state IN ('queued', 'held', 'ready')", rid, project)
    return r.endswith(" 1")


# ── an account deleted (owner, 2026-12-04) ──────────────────────────────────

FORGET_LEAF_SQL = """
DELETE FROM project_site_recommendation r
 WHERE r.recommender_id = $1
   AND NOT EXISTS (SELECT 1 FROM project_site_recommendation c WHERE c.parent_id = r.id)
RETURNING r.id
"""
# A suggestion someone passed on from (a parent of another row) stays as the chain's link,
# with nothing of the person who was suggested: no name, no address, no note; one not yet
# acted on is revoked, so nobody is emailed from it.
FORGET_PARENT_SQL = """
UPDATE project_site_recommendation
   SET name = NULL, email = NULL, note = NULL,
       state = CASE WHEN state IN ('queued', 'ready', 'held') THEN 'revoked' ELSE state END,
       state_at = CASE WHEN state IN ('queued', 'ready', 'held') THEN now() ELSE state_at END
 WHERE recommender_id = $1
RETURNING id
"""


async def forget_recommender(conn, person_id: int) -> dict:
    """The suggestions a deleted account made: the name and address they typed are another
    person's, so each goes, whole where nothing hangs from it."""
    if not await conn.fetchval("SELECT to_regclass('project_site_recommendation') IS NOT NULL"):
        return {"deleted": 0, "scrubbed": 0}
    async with conn.transaction():
        deleted = await conn.fetch(FORGET_LEAF_SQL, int(person_id))
        scrubbed = await conn.fetch(FORGET_PARENT_SQL, int(person_id))
    return {"deleted": len(deleted), "scrubbed": len(scrubbed)}
