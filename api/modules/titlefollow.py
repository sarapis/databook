"""Follow a civil-service title: an email when its exam or list changes (owner, 2026-10-27; item 10).

Email only, no account (owner's choice): a reader gives an address on a title page, confirms
it from a link, and gets an email when something they would act on changes: an application
window opens or is scheduled, a new eligible list is established, names are certified from
a list, or job postings open. One click unsubscribes (RFC 8058).

⚠⚠ The email is PRIVATE, like a contract message's (modules/pagereports): never on a
page, never in the MCP (ensure() REVOKEs the table from its role and checks), never in a
log line (only row ids). The confirm token is stored HASHED; the unsubscribe link carries
an HMAC of the row id, so no working link is stored at all. The client's IP is never
stored, only its HMAC for the rate limits. Anti-abuse is the contract form's: Cloudflare
Turnstile (fail closed), then per-network, per-address and site-wide caps.

What changed is computed from the title's own rollup (build_title_rollups' title_summary and
title_list), the figures the title page prints, so an email never says what the page does not.

Dependency-free on purpose, so tests load it by path.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import secrets

TABLE = "title_follow"
try:
    import datetext                                     # every date a reader sees: "March 31, 2030" (owner, 2026-12-04)
except ImportError:                                     # pragma: no cover - the api imports modules as a package
    from modules import datetext
try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

MCP_ROLE = mcpprivate.MCP_ROLE
MAX_EMAIL = 254
ACTION = "title-follow"            # the Turnstile widget's action on the title page
CODE = r"^[0-9A-Za-z]{1,5}$"

LIMITS = (
    ("ip", 3600, 5), ("ip", 86400, 20),
    ("email", 3600, 3), ("email", 86400, 10),
    ("site", 86400, 500),
)

_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")

DDL = [
    f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        id              bigserial PRIMARY KEY,
        title_code      text NOT NULL,
        email           text NOT NULL,
        email_hash      text NOT NULL,
        ip_hash         text NOT NULL,
        confirm_hash    char(64) NOT NULL UNIQUE,
        created_at      timestamptz NOT NULL DEFAULT now(),
        confirmed_at    timestamptz,
        unsubscribed_at timestamptz,
        last_state      jsonb,
        notified_at     timestamptz
    )""",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_ip ON {TABLE} (ip_hash, created_at)",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_email ON {TABLE} (email_hash, created_at)",
    f"CREATE INDEX IF NOT EXISTS {TABLE}_active ON {TABLE} (title_code) WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL",
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS reissued_at timestamptz",
]

COUNT_SQL = f"""SELECT
    count(*) FILTER (WHERE ip_hash = $1 AND created_at > now() - interval '1 hour')    AS ip_3600,
    count(*) FILTER (WHERE ip_hash = $1 AND created_at > now() - interval '1 day')     AS ip_86400,
    count(*) FILTER (WHERE email_hash = $2 AND created_at > now() - interval '1 hour') AS email_3600,
    count(*) FILTER (WHERE email_hash = $2 AND created_at > now() - interval '1 day')  AS email_86400,
    count(*) FILTER (WHERE created_at > now() - interval '1 day')                      AS site_86400
FROM {TABLE}"""

# A second request for the same title from the same address while the first link is still
# fresh sends nothing (2026-11-08: of 19 requests, three pairs came the same second, the form
# sent twice). The reader is told the link is on its way; no new token exists to email.
RESEND_MINUTES = 15
RECENT_SQL = (f"SELECT 1 FROM {TABLE} WHERE email_hash = $1 AND title_code = $2 AND confirmed_at IS NULL "
              f"AND unsubscribed_at IS NULL AND created_at > now() - interval '{RESEND_MINUTES} minutes' LIMIT 1")

# How following is going, counted from the table itself (FOLLOWING-PLAN §4): Analytics cannot
# see a one-click unsubscribe (a POST from the mail client) or anything under /my. Counts only.
STATS_SQL = f"""SELECT
    count(*) FILTER (WHERE created_at > now() - interval '7 days')                                  AS requested_7d,
    count(*) FILTER (WHERE confirmed_at > now() - interval '7 days')                                AS confirmed_7d,
    count(*) FILTER (WHERE unsubscribed_at > now() - interval '7 days')                             AS stopped_7d,
    count(*) FILTER (WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL)                    AS active,
    count(DISTINCT title_code) FILTER (WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL)  AS titles
FROM {TABLE}"""

# What is kept (the privacy note, app/resources/legal/privacy.md, says this): an address that is
# never confirmed is deleted after UNCONFIRMED_DAYS; one click on "stop" blanks the address and
# both hashes at once, keeping only the row id, the title and the dates.
UNCONFIRMED_DAYS = 7
UNSUB_SQL = (f"UPDATE {TABLE} SET unsubscribed_at = coalesce(unsubscribed_at, now()), "
             "email = '', email_hash = '', ip_hash = '' WHERE id = $1 RETURNING title_code")
# The same stop for the rows a stop through the follow store left behind (routers/follows:
# each follow keeps its old row's id in legacy_title_follow_id; review 2026-11-14 L6).
UNSUB_IDS_SQL = (f"UPDATE {TABLE} SET unsubscribed_at = coalesce(unsubscribed_at, now()), "
                 "email = '', email_hash = '', ip_hash = '' WHERE id = ANY($1::bigint[])")
PURGE_SQL = (f"DELETE FROM {TABLE} WHERE confirmed_at IS NULL "
             f"AND coalesce(reissued_at, created_at) < now() - interval '{UNCONFIRMED_DAYS} days'")

# ONE fresh confirmation link per waiting request (owner, 2026-11-08): from 10-27 to 11-08 every
# confirm link 422'd (#1194), so the people who asked never could confirm. The newest unconfirmed,
# unstopped request per address and title, never one already reissued (so a second run sends
# nothing), and never one younger than RESEND_MINUTES (its own link has just gone out). Reissuing
# replaces the stored hash, so the old link stops working, and restarts the purge clock.
REISSUE_SQL = f"""SELECT DISTINCT ON (email_hash, title_code) id, title_code, email
FROM {TABLE}
WHERE confirmed_at IS NULL AND unsubscribed_at IS NULL AND email <> ''
  AND created_at < now() - interval '{RESEND_MINUTES} minutes'
  AND NOT EXISTS (SELECT 1 FROM {TABLE} r WHERE r.email_hash = {TABLE}.email_hash
                  AND r.title_code = {TABLE}.title_code AND (r.reissued_at IS NOT NULL OR r.confirmed_at IS NOT NULL))
ORDER BY email_hash, title_code, created_at DESC"""
REISSUE_SET_SQL = f"UPDATE {TABLE} SET confirm_hash = $2, reissued_at = now() WHERE id = $1 AND confirmed_at IS NULL"

# What a follower is told about: the title's own rollup. `last_certified` is title_list's
# newest certification (build_title_rollups, #1057); STATE_SQL_NO_CERTS before that column exists.
STATE_SQL = """SELECT s.title_code, s.title, s.next_exam_open, s.next_exam_close, s.lists,
       s.list_newest_established, s.open_postings,
       (SELECT max(l.last_certified) FROM title_list l WHERE l.title_code = s.title_code) AS last_certified
FROM title_summary s WHERE s.title_code = ANY($1::text[])"""
STATE_SQL_NO_CERTS = STATE_SQL.replace(
    "(SELECT max(l.last_certified) FROM title_list l WHERE l.title_code = s.title_code)", "NULL::date")


class Invalid(ValueError):
    pass


def clean_email(email) -> str:
    e = (email or "").strip()
    if not e or len(e) > MAX_EMAIL or not _EMAIL.match(e):
        raise Invalid("Please give a valid email address.")
    return e.lower()


def hash_key(secret: str) -> bytes:
    """The HMAC key for every hash here, derived from the Turnstile secret (never stored)."""
    return hashlib.sha256(b"databook title-follow v1|" + (secret or "").encode()).digest()


def ip_hash(key: bytes, ip: str) -> str:
    return hmac.new(key, b"ip|" + (ip or "").strip().encode(), hashlib.sha256).hexdigest()


def email_hash(key: bytes, email: str) -> str:
    return hmac.new(key, b"email|" + (email or "").strip().lower().encode(), hashlib.sha256).hexdigest()


def new_token() -> tuple[str, str]:
    """(the token for the confirm link, the hash stored)."""
    t = secrets.token_urlsafe(32)
    return t, hashlib.sha256(t.encode()).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


def unsub_sig(key: bytes, follow_id: int) -> str:
    return hmac.new(key, f"unsub|{int(follow_id)}".encode(), hashlib.sha256).hexdigest()[:32]


def unsub_ok(key: bytes, follow_id: int, sig: str) -> bool:
    # Bytes, not str: compare_digest raises TypeError on a non-ASCII str (a 500 on a caller's
    # link; review 2026-11-14 L14).
    return isinstance(sig, str) and hmac.compare_digest(unsub_sig(key, follow_id).encode(),
                                                        sig[:32].encode("utf-8", "replace"))


def counts_of(row) -> dict:
    return {f"{w}_{s}": int((row or {}).get(f"{w}_{s}") or 0) for w, s, _ in LIMITS}


def over_limit(counts: dict) -> str | None:
    for who, secs, cap in LIMITS:
        if counts.get(f"{who}_{secs}", 0) >= cap:
            return who
    return None


def _iso(v):
    return v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else (str(v) if v is not None else None)


def state_of(row: dict) -> dict:
    """The facts a follower hears about, as JSON-safe values."""
    return {"next_exam_open": _iso(row.get("next_exam_open")), "next_exam_close": _iso(row.get("next_exam_close")),
            "lists": int(row.get("lists") or 0), "list_newest_established": _iso(row.get("list_newest_established")),
            "open_postings": int(row.get("open_postings") or 0), "last_certified": _iso(row.get("last_certified"))}


def _day(iso):
    try:
        return datetext.date(dt.date.fromisoformat(iso[:10]))
    except (TypeError, ValueError):
        return None


def changes(prev: dict | None, cur: dict) -> list[str]:
    """What is new since `prev`, in sentences, each a fact from the title's own rollup.
    No `prev` (just confirmed) is never a change: the baseline is what the reader saw."""
    if not prev:
        return []
    out = []
    if cur.get("next_exam_open") and cur.get("next_exam_open") != prev.get("next_exam_open"):
        close = _day(cur.get("next_exam_close"))
        out.append(f"An application window opens {_day(cur['next_exam_open'])}"
                   + (f" and closes {close}." if close else "."))
    if cur.get("list_newest_established") and cur.get("list_newest_established") != prev.get("list_newest_established"):
        out.append(f"A new eligible list was established on {_day(cur['list_newest_established'])}.")
    if cur.get("last_certified") and cur.get("last_certified") != prev.get("last_certified"):
        out.append(f"Names were certified from an eligible list on {_day(cur['last_certified'])}.")
    if cur.get("open_postings", 0) > 0 and prev.get("open_postings", 0) == 0:
        n = cur["open_postings"]
        out.append(f"{n} City job {'posting is' if n == 1 else 'postings are'} open in this title.")
    return out


def as_json(state: dict) -> str:
    return json.dumps(state, sort_keys=True)


async def ensure(conn) -> bool:
    """Create the table and take it from the MCP's role, then CHECK it (pagereports' rule)."""
    for stmt in DDL:
        await conn.execute(stmt)
    return await mcpprivate.revoke(conn, (TABLE,))
