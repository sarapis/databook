"""Answering a question by REPLYING to the suggestion email (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10; PR 5).

Jordan hits Reply, types, sends: that reply is the answer. Each suggestion email has its own reply
address, `q<number>.<token>@reply.databook.nyc` (the token's hash on the recommendation row, beside
the sign-in link's), which names ONE suggestion, so ONE question and ONE address.

⚠ THE ONE PATH from inbound mail to an answer: the app verifies Resend's signed `email.received`
webhook and fetches the message; `decide()` here says what happens to it; only a reply that passes
EVERY check is posted (through sitecomments.submit, the form's own path, marked as arriving by email);
everything else is HELD in `project_site_reply` for the project's managers (PR 6's view), or
ignored when it is an auto-reply. Nothing else writes an answer from mail (test_question_reply's
guard).

The checks (§10.3), in order: an auto-reply is ignored (no answer, no receipt: two robots never
mail each other); the reply address must name a live suggestion within its 30 days (E3) whose
question is still public; the sender must be the address we wrote to (else it is a FORWARDED
answer, §10.4: held for a manager, at most FORWARD_LIMIT per reply address, kept only while under
it); the sender's domain must pass DMARC, read from the receiving server's Authentication-Results
(else held, and any receipt goes only to the address we wrote to); something must be left once
the quote and signature are cut. The daily limit and suspensions are sitecomments' own.

⚠ Not for the open MCP: ensure_schema REVOKEs the table from `databook_mcp` and checks.
"""
from __future__ import annotations

import hashlib
import html as _html
import os
import re
from email.utils import getaddresses

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("project_site_reply",)
DOMAIN = "reply.databook.nyc"
REPLY_DAYS = 30
FORWARD_LIMIT = 5
# Review 2026-11-20 L5 (figures chosen there, not by the owner: the forward limit's 5, the reply
# address's 30 days). A suggestion's replies held for anything else that sends a receipt (`dmarc`,
# `expired`, `revoked`, `not_public`) are capped like forwarded ones: past HOLD_LIMIT, dropped with no
# receipt, so a reply address in the wrong hands cannot fill the queue or mail its owner without end.
HOLD_LIMIT = 5
CAPPED_REASONS = ("dmarc", "expired", "revoked", "not_public")
# Mail to an address that names no suggestion (`unknown`) is shown to nobody (it has no project): it is
# kept WITHOUT its body, only so a redelivered webhook is held once, and deleted after UNKNOWN_DAYS.
UNKNOWN_DAYS = 30
MAX_ANSWER = 2000
# `no_person`: decide() said post, but the app could make no person for the address (its account
# is disabled, or two people hold it): held for the managers instead of lost (review 2026-11-22 C9).
HELD_REASONS = ("unknown", "expired", "not_public", "forwarded", "dmarc", "limit", "suspended", "revoked",
                "no_person")
_LOCK = 7_310_418

DDL = """
CREATE TABLE IF NOT EXISTS project_site_reply (
    id                 bigserial PRIMARY KEY,
    project            text,
    slug               text,
    number             integer,
    recommendation_id  bigint,
    from_email         text NOT NULL,
    reason             text NOT NULL,
    answer             text,
    body_text          text,
    message_id         text,
    state              text NOT NULL DEFAULT 'held' CHECK (state IN ('held', 'approved', 'declined', 'posted', 'taken_down')),
    comment_id         bigint,
    decided_by         bigint,
    decided_at         timestamptz,
    takedown_hash      text,
    dmarc              boolean,
    created_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_project_site_reply_project ON project_site_reply (project, state, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_project_site_reply_message ON project_site_reply (message_id) WHERE message_id IS NOT NULL
"""
_ready = False
_role = False


async def ensure_schema(conn) -> bool:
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


# ── the address ──────────────────────────────────────────────────────────────

def address(number: int, token: str) -> str:
    return f"q{int(number)}.{token}@{DOMAIN}"


def parse_address(addrs) -> tuple | None:
    """(number, token) from the first of our reply addresses among `addrs` (to, cc), or None."""
    for a in addrs or []:
        # ⚠ The domain must END the address: `…@reply.databook.nyc.evil.example` is not ours.
        m = re.search(r"\bq(\d{1,6})\.([A-Za-z0-9_\-]{16,64})@" + re.escape(DOMAIN) + r"(?![A-Za-z0-9.\-])", str(a), re.I)
        if m:
            return int(m.group(1)), m.group(2)
    return None


_ADDR = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~\-]+@[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?)+")


def bare_email(raw) -> str:
    """`Jordan R <jordan@example.org>` → jordan@example.org (lowercase), or ''.

    ⚠ The MAILBOX, parsed as RFC 5322 (`email.utils.getaddresses`), never the first address-shaped
    text: in `"jordan@agency.gov" <colleague@agency.gov>` the sender is the colleague, and in
    `"Smith, Sam (sam@agency.gov)" <jordan@agency.gov>` it is jordan. A header naming no mailbox,
    or more than one, names nobody (review 2026-11-20 M2)."""
    found = [a for _, a in getaddresses([str(raw or "")]) if "@" in a]
    if len(found) != 1 or not _ADDR.fullmatch(found[0].strip()):
        return ""
    return found[0].strip().lower()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ── what kind of message ─────────────────────────────────────────────────────

def _h(headers: dict, name: str) -> str:
    for k, v in (headers or {}).items():
        if k.lower() == name.lower():
            return " ".join(v) if isinstance(v, list) else str(v)
    return ""


def _first(headers: dict, name: str) -> str:
    """The FIRST header of this name, in the order the message carries them (the app keeps a
    repeated header as a list, top first), or ''."""
    for k, v in (headers or {}).items():
        if k.lower() == name.lower():
            if isinstance(v, list):
                return str(v[0]) if v else ""
            return str(v)
    return ""


def is_auto(headers: dict, sender: str) -> bool:
    """An auto-reply, a bounce or a list: never an answer, never answered."""
    if _h(headers, "Auto-Submitted").strip().lower() not in ("", "no"):
        return True
    if _h(headers, "X-Autoreply") or _h(headers, "X-Autorespond") or _h(headers, "X-Auto-Response-Suppress"):
        return True
    if _h(headers, "Precedence").strip().lower() in ("auto_reply", "bulk", "junk", "list"):
        return True
    local = sender.split("@", 1)[0]
    return local in ("mailer-daemon", "postmaster", "noreply", "no-reply", "donotreply")


def dmarc_pass(headers: dict, sender: str) -> bool:
    """Did the receiving server find the sender's domain passing DMARC? Read from
    Authentication-Results (RFC 8601): `dmarc=pass` with header.from the sender's domain (or a
    parent of it). Anything else, a missing header included, is a fail.

    ⚠ Only the RECEIVING server's own header counts (review 2026-11-20 M2): a server prepends its
    Authentication-Results, so it is the FIRST one; anything below it was written by whoever sent
    the message, and a sender can write `dmarc=pass` into its own headers. Within that one header,
    every `dmarc=` result must pass (a `dmarc=fail` and a planted `dmarc=pass` is a fail). When
    REPLY_AUTHSERV_ID is set, the header must also name that server (its authserv-id)."""
    domain = sender.rsplit("@", 1)[-1].lower() if "@" in sender else ""
    if not domain:
        return False
    header = _first(headers, "Authentication-Results")
    parts = [p.strip() for p in header.split(";")]
    if len(parts) < 2:
        return False
    authserv = parts[0].split()[0].lower() if parts[0].split() else ""
    want = os.environ.get("REPLY_AUTHSERV_ID", "").strip().lower()
    if want and authserv != want:
        return False
    verdicts = []
    for part in parts[1:]:
        m = re.match(r"dmarc\s*=\s*(\w+)", part, re.I)
        if not m:
            continue
        hfrom = re.search(r"\bheader\.from\s*=\s*([A-Za-z0-9.\-]+)", part, re.I)
        verdicts.append((m.group(1).lower(), hfrom.group(1).lower().strip(".") if hfrom else ""))
    if not verdicts or any(v != "pass" for v, _ in verdicts):
        return False
    return any(domain == h or domain.endswith("." + h) for _, h in verdicts if h)


# ── cleaning the reply (§10.2) ───────────────────────────────────────────────

_QUOTE_LEADS = [
    re.compile(r"^\s*On .{3,300}wrote:\s*$", re.M | re.S),                        # Gmail, Apple Mail
    re.compile(r"^\s*Le .{3,300}a écrit\s*:\s*$", re.M | re.S),
    re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}\s*$", re.M | re.I),        # Outlook (old)
    re.compile(r"^\s*_{10,}\s*$", re.M),                                          # Outlook web
    re.compile(r"^\s*From:\s.+$\n^\s*(Sent|Date):\s.+$", re.M | re.I),            # Outlook headers
    re.compile(r"^\s*-{2,}\s*Forwarded message\s*-{2,}\s*$", re.M | re.I),
]
_SIGNATURE = [
    re.compile(r"^--\s*$", re.M),                                                 # the standard delimiter
    re.compile(r"^\s*Sent from my (iPhone|iPad|Android|mobile device|Galaxy).*$", re.M | re.I),
    re.compile(r"^\s*Get Outlook for (iOS|Android).*$", re.M | re.I),
]


def html_to_text(raw_html: str) -> str:
    s = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", raw_html or "")
    s = re.sub(r"(?is)<blockquote\b.*", "", s)                # a quoted reply, and everything after it
    s = re.sub(r'(?is)<div[^>]*class="?gmail_quote.*', "", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(p|div|li|tr|h\d)>", "\n", s)
    s = re.sub(r"(?s)<[^>]+>", "", s)
    return _html.unescape(s)


def clean(text: str | None, html: str | None = None) -> str:
    """The answer in a reply: the text above the quoted email, without the signature, links kept
    as plain text. An HTML-only reply is turned to text first. '' when nothing is left."""
    body = text if (text or "").strip() else html_to_text(html or "")
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    cut = len(body)
    for rx in _QUOTE_LEADS + _SIGNATURE:
        m = rx.search(body)
        if m and m.start() < cut:
            cut = m.start()
    body = body[:cut]
    lines = [l for l in body.split("\n") if not l.lstrip().startswith(">")]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(l.rstrip() for l in lines)).strip()
    return out[:MAX_ANSWER]


# ── deciding ─────────────────────────────────────────────────────────────────

async def find(conn, number: int, token: str) -> dict | None:
    """The suggestion a reply address names, with whether its 30 days are up and how many of its
    replies are already held for a capped reason (`held_so_far`, HOLD_LIMIT)."""
    await ensure_schema(conn)
    r = await conn.fetchrow(
        "SELECT s.id, s.project, s.slug, s.number, s.email, s.state, s.recommender_id, (s.reply_expires_at > now()) AS live, "
        "       (SELECT count(*) FROM project_site_reply r WHERE r.recommendation_id = s.id AND r.reason = ANY($3::text[])) "
        "         AS held_so_far "
        "FROM project_site_recommendation s WHERE s.reply_hash = $1 AND s.number = $2",
        token_hash(token), int(number), list(CAPPED_REASONS))
    return dict(r) if r else None


async def forwarded_count(conn, recommendation_id: int) -> int:
    return await conn.fetchval("SELECT count(*) FROM project_site_reply WHERE recommendation_id = $1 AND reason = 'forwarded'",
                               recommendation_id)


def decide(msg: dict, rec: dict | None, public: bool, forwarded_so_far: int) -> dict:
    """What happens to one inbound message (pure; the caller looked up `rec` by its reply address,
    `public` whether the question is still public, `forwarded_so_far` for that address).

    Returns {action: ignore | post | hold | drop, reason, answer, sender, receipt_to, receipt}:
    `receipt_to` is who may be written back (never a sender whose domain failed DMARC), `receipt`
    which receipt (posted | held | empty | expired | not_public | forwarded | declined), or None."""
    headers = msg.get("headers") or {}
    sender = bare_email(msg.get("from"))
    out = {"sender": sender, "answer": clean(msg.get("text"), msg.get("html")), "receipt_to": None, "receipt": None}
    if not sender or is_auto(headers, sender):
        return {**out, "action": "ignore", "reason": "auto"}
    if rec is None:
        return {**out, "action": "hold", "reason": "unknown"}
    wrote_to = (rec.get("email") or "").lower()
    dmarc = dmarc_pass(headers, sender)
    capped = int(rec.get("held_so_far") or 0) >= HOLD_LIMIT        # L5: no more holds, no more receipts
    if capped and (rec.get("state") in ("revoked", "declined") or not public or not rec.get("live")
                   or (sender == wrote_to and not dmarc)):
        return {**out, "action": "drop", "reason": "hold_limit"}
    if rec.get("state") in ("revoked", "declined"):
        return {**out, "action": "hold", "reason": "revoked", "receipt_to": wrote_to or None, "receipt": "held"}
    if not public:
        return {**out, "action": "hold", "reason": "not_public", "receipt_to": sender if dmarc else (wrote_to or None),
                "receipt": "not_public"}
    if not rec.get("live"):
        return {**out, "action": "hold", "reason": "expired", "receipt_to": wrote_to or None, "receipt": "expired"}
    if sender != wrote_to:
        if forwarded_so_far >= FORWARD_LIMIT:
            return {**out, "action": "drop", "reason": "forwarded"}
        return {**out, "action": "hold", "reason": "forwarded", "receipt_to": sender if dmarc else None,
                "receipt": "forwarded" if dmarc else None}
    if not dmarc:
        return {**out, "action": "hold", "reason": "dmarc", "receipt_to": wrote_to, "receipt": "held"}
    if not out["answer"]:
        return {**out, "action": "ignore", "reason": "empty", "receipt_to": wrote_to, "receipt": "empty"}
    return {**out, "action": "post", "reason": None, "receipt_to": wrote_to, "receipt": "posted"}


async def hold(conn, rec: dict | None, d: dict, msg: dict) -> int | None:
    """Keep a reply for the project's managers. Once per message (a webhook delivered twice holds once).
    `dmarc` is the decision's when it carries one, else read from the message's headers. An `unknown`
    one (no suggestion, so no project and no reader) keeps no body, and those past UNKNOWN_DAYS go (L5)."""
    await ensure_schema(conn)
    unknown = d["reason"] == "unknown"
    if unknown:
        await conn.execute("DELETE FROM project_site_reply WHERE reason = 'unknown' AND project IS NULL "
                           "AND created_at < now() - make_interval(days => $1)", UNKNOWN_DAYS)
    dmarc = d["dmarc"] if "dmarc" in d else dmarc_pass(msg.get("headers") or {}, d["sender"])
    return await conn.fetchval(
        "INSERT INTO project_site_reply (project, slug, number, recommendation_id, from_email, reason, answer, body_text, "
        "message_id, dmarc) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) "
        "ON CONFLICT (message_id) WHERE message_id IS NOT NULL DO NOTHING RETURNING id",
        (rec or {}).get("project"), (rec or {}).get("slug"), (rec or {}).get("number"), (rec or {}).get("id"),
        d["sender"] or "?", d["reason"], None if unknown else (d["answer"] or None),
        None if unknown else (str(msg.get("text") or "")[:20000] or None),
        str(msg.get("message_id") or "")[:300] or None, dmarc)


async def held(conn, project: str, limit: int = 100) -> list:
    """The project's held replies, newest first, for its managers."""
    await ensure_schema(conn)
    rows = await conn.fetch(
        "SELECT r.id, r.number, r.slug, r.recommendation_id, r.from_email, r.reason, r.answer, r.created_at, r.dmarc, "
        "       s.email AS wrote_to, s.recommender_id "
        "FROM project_site_reply r LEFT JOIN project_site_recommendation s ON s.id = r.recommendation_id "
        "WHERE r.project = $1 AND r.state = 'held' ORDER BY r.created_at DESC LIMIT $2", project, limit)
    return [{**dict(r), "created_at": r["created_at"].isoformat()} for r in rows]


async def decided(conn, project: str, reply_id: int, approve: bool, manager_id: int, comment_id: int | None = None) -> dict | None:
    """A manager approved (the caller posted it as `comment_id`) or declined a held reply."""
    await ensure_schema(conn)
    r = await conn.fetchrow(
        "UPDATE project_site_reply SET state = $3, decided_by = $4, decided_at = now(), comment_id = $5 "
        "WHERE id = $1 AND project = $2 AND state = 'held' RETURNING *",
        reply_id, project, "approved" if approve else "declined", manager_id, comment_id)
    return dict(r) if r else None


async def posted(conn, rec: dict, sender: str, answer: str, comment_id: int, message_id: str | None, token: str,
                 state: str = "posted") -> int:
    """Record a reply that became an answer (directly, or approved by a manager), with the hash of
    its receipt's "Take it down" key."""
    await ensure_schema(conn)
    return await conn.fetchval(
        "INSERT INTO project_site_reply (project, slug, number, recommendation_id, from_email, reason, answer, message_id, "
        "state, comment_id, takedown_hash) VALUES ($1, $2, $3, $4, $5, 'direct', $6, $7, $8, $9, $10) "
        "ON CONFLICT (message_id) WHERE message_id IS NOT NULL DO NOTHING RETURNING id",
        rec["project"], rec["slug"], rec["number"], rec["id"], sender, answer, (message_id or None), state, comment_id,
        token_hash(token))


async def by_takedown(conn, token: str) -> dict | None:
    """The answer a receipt's "Take it down" key names, while it is up."""
    if not token or len(token) > 100:
        return None
    await ensure_schema(conn)
    r = await conn.fetchrow("SELECT id, project, comment_id, state FROM project_site_reply WHERE takedown_hash = $1 "
                            "AND state IN ('posted', 'approved')", token_hash(token))
    return dict(r) if r else None


async def taken_down(conn, reply_id: int) -> None:
    await conn.execute("UPDATE project_site_reply SET state = 'taken_down' WHERE id = $1", reply_id)
