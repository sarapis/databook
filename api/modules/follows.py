"""Following (docs/FOLLOWING-PLAN.md §5): ONE store every follow writes and every delivery reads.

- `follow`: what a reader follows. `kind` + `target` say what (a title code; a list position's
  exam|title|agency), `params` the follower's private details (a list number and margin),
  `options` which changes they want, `delivery` how they hear (right away, in their digest, no
  email). An email address always; a person id when they followed signed in.
- `follow_event`: one row per thing that happened, PUBLIC facts only, written by the detectors
  (build_follow_events.py). `scope` lists the follow keys it concerns. ⚠ Events are per LIST,
  never per follower: a list number lives only on `follow` and is matched at delivery, so no
  event row pairs a list number with an address (the Candidates tab prints every name beside its
  number, so exam + number + email says who someone is).
- `follow_delivery`: what was sent to whom, so a retry never repeats one.
- `follow_reader`: a reader's digest cadence (weekly by default, owner 2026-11-08), by address.
- `follow_state`: the detectors' last-seen state per target (and whether a detector has ever run:
  its first run is a BASELINE, written with `news = false`, never delivered).

⚠ Private: ensure() REVOKEs every table from the open MCP's role and CHECKS it took. The router
(routers/follows.py) and the detector job are the only readers. No log line names an address.

Keys: every hash and signature comes from FOLLOW_SECRET (its own key, §5.1: titlefollow derives
everything from the Turnstile secret, so rotating Turnstile would break every stop link).

Pure where it can be: the SQL is here, the callers pass rows in.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
from decimal import Decimal

try:
    import mcpprivate
except ImportError:                                     # pragma: no cover
    from modules import mcpprivate

def _load_sibling(name):
    """modules/<name> by its path: the tests replace the `modules` package with a mock, and this module's
    output (the Feed's sentences) must be the real rule's in a test too."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_" + name, os.path.join(os.path.dirname(os.path.abspath(__file__)), name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


displaycase = _load_sibling("displaycase")
datetext = _load_sibling("datetext")          # every date a reader sees: "March 31, 2030" (owner, 2026-12-04)
MCP_ROLE = mcpprivate.MCP_ROLE
TABLES = ("follow", "follow_event", "follow_delivery", "follow_reader", "follow_state")
# What can be followed is DATA (docs/FOLLOWING-EXPANSION-PLAN.md §3, G1): api/seed/follow_kinds.json,
# one entry per kind, byte-copied to the app for the Follow button and panel (test_follow_kinds.py).
# A kind also needs its target rule and its match rule below (TARGETS, MATCH).
KINDS_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "seed", "follow_kinds.json")
_KIND_NAME = re.compile(r"^[a-z][a-z_]{1,29}$")


def load_kinds(path: str = KINDS_FILE) -> dict:
    """The kinds file, checked: every kind named plainly (its name goes into a CHECK constraint),
    once, with at least one option."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    seen = set()
    for k in data["kinds"]:
        if not _KIND_NAME.match(k["kind"]) or k["kind"] in seen or not k.get("options"):
            raise ValueError(f"follow_kinds.json: bad kind {k.get('kind')!r}")
        seen.add(k["kind"])
    return data


_DATA = load_kinds()
KIND_SPECS = {k["kind"]: k for k in _DATA["kinds"]}
KINDS = tuple(KIND_SPECS)
GROUPS = tuple(g["key"] for g in _DATA["groups"])
MAX_LINES = int(_DATA["max_lines"])               # the most lines one follow gets in one email (G3)
ROLLUP_ABOVE = int(_DATA["rollup_above"])         # more single items than this in a week: one rolled-up line (G2)
# One email a day at most (docs/FOLLOWING-EXPANSION-PLAN.md §3b; owner, 2026-12-01): a follow is in
# the person's email or in their feed only; "right away" is gone. An old form or link that still
# sends "immediate" is read as "digest" (in my email).
DELIVERIES = ("digest", "none")
DELIVERY_LABELS = {"digest": "In my email", "none": "Feed only"}
LEGACY_DELIVERIES = {"immediate": "digest"}
DEFAULT_DELIVERY = "digest"
# The account's email, once (§3b): Daily (the default), Weekly, or No email. A reader who was weekly
# before 2026-12-01 stays weekly (ensure_cadences gives them an explicit row before the default flips).
CADENCES = ("daily", "weekly", "none")
CADENCE_LABELS = {"daily": "Daily: one email a day at most, none on a day with nothing new",
                  "weekly": "Weekly, on Monday", "none": "No email: see it in your feed"}
DEFAULT_CADENCE = "daily"
MAX_EMAIL = 254
UNCONFIRMED_DAYS = 7
RESEND_MINUTES = 15
SEND_WINDOW_DAYS = 21             # an event older than this is never emailed (a new follower is not sent history)
MAX_ACTIVE_PER_ADDRESS = 200
ACTION = "follow"                 # the Turnstile widget's action
TITLE_CODE = re.compile(r"^[0-9A-Z]{5}$")
EXAM_KEY = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]{0,11}$")
AGENCY = re.compile(r"^(\*|[0-9]{1,4})$")

LIMITS = (("ip", 3600, 8), ("ip", 86400, 30), ("email", 3600, 5), ("email", 86400, 20), ("site", 86400, 800))

# What each kind lets a reader choose to hear about (the follow panel's checkboxes), in order, and
# whether each is ticked unless the reader says otherwise (an option a follow never saved reads as this).
OPTIONS = {k: tuple((o["key"], o["label"]) for o in s["options"]) for k, s in KIND_SPECS.items()}
OPTION_ON = {k: {o["key"]: bool(o.get("on", True)) for o in s["options"]} for k, s in KIND_SPECS.items()}


# An option renamed keeps what a follow saved under its old name (title: "postings_open", which fired
# when a title went from no open postings to some, became "posting_new", each posting; 2026-12-01).
RENAMED_OPTIONS = {("title", "posting_new"): "postings_open"}


def opted(kind: str, options: dict | None, key: str) -> bool:
    """Whether a follow hears option `key`: what it saved (or saved under the option's old name),
    else the option's default."""
    opts = options or {}
    if key not in opts and RENAMED_OPTIONS.get((kind, key)) in opts:
        return bool(opts[RENAMED_OPTIONS[(kind, key)]])
    return bool(opts.get(key, OPTION_ON.get(kind, {}).get(key, True)))


def detects_all(kind: str) -> bool:
    """Whether the kind's detector reads every target (so its feed has history before anyone
    follows) or only followed ones (G5: the feed then says "Follow it to start its history")."""
    return KIND_SPECS[kind].get("detect") == "all"


COUNTED_PUBLICLY = tuple(k for k, s in KIND_SPECS.items() if s.get("counted_publicly"))   # G6: titles only
SIGNED_IN_ONLY = tuple(k for k, s in KIND_SPECS.items() if s.get("signed_in_only"))
CONTRACT_ID = re.compile(r"^[A-Z0-9][A-Z0-9-]{4,39}$")
ENDING_NOTICE_DAYS = 183
SEARCH_FIELDS = ("q", "method", "industry")
MAX_SEARCH = 120
MARGINS = (10, 25, 50, 100)
DEFAULT_MARGIN = 25
EXPIRY_NOTICE_DAYS = 90

_LOCK = 7_310_416
DDL = """
CREATE TABLE IF NOT EXISTS follow (
    id               bigserial PRIMARY KEY,
    kind             text NOT NULL,
    target           text NOT NULL,
    params           jsonb NOT NULL DEFAULT '{}'::jsonb,
    options          jsonb NOT NULL DEFAULT '{}'::jsonb,
    label            text NOT NULL DEFAULT '',
    delivery         text NOT NULL DEFAULT 'digest' CHECK (delivery IN ('immediate', 'digest', 'none')),
    person_id        bigint,
    email            text NOT NULL,
    email_hash       text NOT NULL,
    ip_hash          text NOT NULL DEFAULT '',
    confirm_hash     char(64) UNIQUE,
    created_at       timestamptz NOT NULL DEFAULT now(),
    confirmed_at     timestamptz,
    unsubscribed_at  timestamptz,
    legacy_title_follow_id bigint UNIQUE
);
CREATE INDEX IF NOT EXISTS follow_active ON follow (kind, target) WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL;
CREATE INDEX IF NOT EXISTS follow_email ON follow (email_hash, created_at);
CREATE INDEX IF NOT EXISTS follow_ip ON follow (ip_hash, created_at);
CREATE INDEX IF NOT EXISTS follow_person ON follow (person_id) WHERE person_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS follow_event (
    id           bigserial PRIMARY KEY,
    event        text NOT NULL,
    scope        text[] NOT NULL,
    facts        jsonb NOT NULL DEFAULT '{}'::jsonb,
    sentence     text NOT NULL,
    record_url   text,
    source_url   text,
    occurred_on  date,
    news         boolean NOT NULL DEFAULT true,
    dedupe       text NOT NULL UNIQUE,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS follow_event_scope ON follow_event USING gin (scope);
CREATE INDEX IF NOT EXISTS follow_event_created ON follow_event (created_at);
CREATE TABLE IF NOT EXISTS follow_delivery (
    follow_id  bigint NOT NULL,
    event_id   bigint NOT NULL,
    mode       text NOT NULL CHECK (mode IN ('immediate', 'digest', 'withheld')),
    sent_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (follow_id, event_id)
);
CREATE TABLE IF NOT EXISTS follow_reader (
    email_hash  text PRIMARY KEY,
    cadence     text NOT NULL DEFAULT 'weekly' CHECK (cadence IN ('weekly', 'daily')),
    last_digest_at timestamptz,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE follow_reader ADD COLUMN IF NOT EXISTS last_seen_at timestamptz;
ALTER TABLE follow_reader ADD COLUMN IF NOT EXISTS notice text;
ALTER TABLE follow ADD COLUMN IF NOT EXISTS via text;
CREATE TABLE IF NOT EXISTS follow_state (
    kind        text NOT NULL,
    target      text NOT NULL,
    state       jsonb NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, target)
)
"""


class Invalid(ValueError):
    """Something a reader sent that is not a follow. The message is shown to them."""


# ── keys ─────────────────────────────────────────────────────────────────────

def secret() -> str:
    return os.environ.get("FOLLOW_SECRET", "").strip()


def hash_key(sec: str | None = None) -> bytes | None:
    sec = secret() if sec is None else sec
    return hashlib.sha256(b"databook follow v1|" + sec.encode()).digest() if sec else None


def _mac(key: bytes, msg: str) -> str:
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def email_hash(key: bytes, email: str) -> str:
    return _mac(key, "email|" + (email or "").strip().lower())


def ip_hash(key: bytes, ip: str) -> str:
    return _mac(key, "ip|" + (ip or "").strip())


def unsub_sig(key: bytes, follow_id: int) -> str:
    return _mac(key, f"unsub|{int(follow_id)}")[:32]


def _same(want: str, got) -> bool:
    """A constant-time compare that never raises: hmac.compare_digest refuses a str with a
    non-ASCII character (TypeError, a 500 on a caller's link), so both sides go as bytes
    (review 2026-11-14 L14)."""
    return isinstance(got, str) and hmac.compare_digest(want.encode(), got[:32].encode("utf-8", "replace"))


def unsub_ok(key: bytes, follow_id: int, sig: str) -> bool:
    return bool(key) and _same(unsub_sig(key, follow_id), sig)


def manage_sig(key: bytes, ehash: str) -> str:
    """The signature on a reader's "change what you follow" link: it names their address's hash
    (never the address) and lets that link list and change only that address's follows."""
    return _mac(key, f"manage|{ehash}")[:32]


def manage_ok(key: bytes, ehash: str, sig: str) -> bool:
    return bool(key) and bool(ehash) and _same(manage_sig(key, ehash), sig)


def new_token() -> tuple[str, str]:
    t = secrets.token_urlsafe(32)
    return t, hashlib.sha256(t.encode()).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256((token or "").encode()).hexdigest()


_EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def clean_email(email) -> str:
    e = (email or "").strip()
    if not e or len(e) > MAX_EMAIL or not _EMAIL.match(e):
        raise Invalid("Please give a valid email address.")
    return e.lower()


def counts_of(row) -> dict:
    return {f"{w}_{s}": int((row or {}).get(f"{w}_{s}") or 0) for w, s, _ in LIMITS}


def over_limit(counts: dict) -> str | None:
    for who, secs, cap in LIMITS:
        if counts.get(f"{who}_{secs}", 0) >= cap:
            return who
    return None


COUNT_SQL = """SELECT
    count(*) FILTER (WHERE ip_hash = $1 AND created_at > now() - interval '1 hour')    AS ip_3600,
    count(*) FILTER (WHERE ip_hash = $1 AND created_at > now() - interval '1 day')     AS ip_86400,
    count(*) FILTER (WHERE email_hash = $2 AND created_at > now() - interval '1 hour') AS email_3600,
    count(*) FILTER (WHERE email_hash = $2 AND created_at > now() - interval '1 day')  AS email_86400,
    count(*) FILTER (WHERE created_at > now() - interval '1 day')                     AS site_86400
FROM follow WHERE confirm_hash IS NOT NULL"""
# ⚠ A follow BY EMAIL is one with a confirm_hash (a signed-in follow has none), never "person_id IS
# NULL": since 2026-11-25 a confirmed email follow carries the account its confirm made
# (docs/FOLLOW-ACCOUNTS-PLAN.md), so person_id no longer says how a follow was made.

RECENT_SQL = (f"SELECT 1 FROM follow WHERE email_hash = $1 AND kind = $2 AND target = $3 AND confirmed_at IS NULL "
              f"AND unsubscribed_at IS NULL AND created_at > now() - interval '{RESEND_MINUTES} minutes' LIMIT 1")

# A stop blanks the address and both hashes at once, keeping only the row, what it followed and
# the dates (the privacy note says this). A list number goes with it.
UNSUB_SQL = ("UPDATE follow SET unsubscribed_at = coalesce(unsubscribed_at, now()), email = '', email_hash = '', "
             "ip_hash = '', params = '{}'::jsonb WHERE id = $1 RETURNING kind, target, label, legacy_title_follow_id")
PURGE_SQL = (f"DELETE FROM follow WHERE confirmed_at IS NULL "
             f"AND created_at < now() - interval '{UNCONFIRMED_DAYS} days'")
# A stopped follow keeps no delivery history either.
PURGE_DELIVERY_SQL = ("DELETE FROM follow_delivery d USING follow f WHERE f.id = d.follow_id "
                      "AND f.unsubscribed_at IS NOT NULL")
# A reader who follows nothing any more keeps no row either (review): their address's hash and
# digest cadence go with their last follow.
PURGE_READER_SQL = ("DELETE FROM follow_reader r WHERE NOT EXISTS (SELECT 1 FROM follow f WHERE f.email_hash = r.email_hash "
                    "AND f.unsubscribed_at IS NULL)")
# "Stop all of these" in a digest's one-click header (RFC 8058): every follow of one address.
STOP_ALL_SQL = ("UPDATE follow SET unsubscribed_at = coalesce(unsubscribed_at, now()), email = '', email_hash = '', "
                "ip_hash = '', params = '{}'::jsonb WHERE email_hash = $1 AND email_hash <> '' AND unsubscribed_at IS NULL "
                "RETURNING legacy_title_follow_id")

# Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md): an address's follows take the person
# the app made or found for it. Never one that already has a person, never a stopped one.
ATTACH_SQL = ("WITH a AS (UPDATE follow SET person_id = $2 WHERE email_hash = $1 AND email_hash <> '' "
              "AND person_id IS NULL AND unsubscribed_at IS NULL RETURNING 1) SELECT count(*) FROM a")
# The followers from before accounts (owner, 2026-11-25: they get one too): one newest spelling per
# address with a confirmed follow that is not stopped and has no person yet.
WITHOUT_ACCOUNT_SQL = ("SELECT DISTINCT ON (email_hash) email FROM follow WHERE person_id IS NULL AND email_hash <> '' "
                       "AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL ORDER BY email_hash, created_at DESC")

STATS_SQL = """SELECT
    count(*) FILTER (WHERE created_at > now() - interval '7 days' AND confirm_hash IS NOT NULL) AS requested_7d,
    count(*) FILTER (WHERE confirmed_at > now() - interval '7 days')                       AS confirmed_7d,
    count(*) FILTER (WHERE unsubscribed_at > now() - interval '7 days')                    AS stopped_7d,
    count(*) FILTER (WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL)           AS active,
    count(*) FILTER (WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL AND kind = 'list_position') AS list_positions,
    count(*) FILTER (WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL AND confirm_hash IS NULL) AS signed_in
FROM follow"""

# /admin/emails (routers/follows.stats `emails`): each follow email, counted per window, from the
# store alone (counts, never an address). What each count can and cannot see:
# - a confirmation email goes for each follow asked for by email (it has a confirm_hash; never "person_id NULL", since a confirm now puts the follow on an account; a legacy
#   title_follow row was confirmed before this store and sent nothing from it). ⚠ A request never
#   confirmed is deleted after UNCONFIRMED_DAYS (PURGE_SQL), so a window longer than that counts
#   only the requests confirmed or still waiting.
# - a welcome goes on the confirm that started an emailed follow (routers/follows.confirm `first`),
#   so welcomes are counted as those confirmations: one that failed to send is in Sentry, not here.
# - a digest or right-away email is one POST to /restricted/follows/sent, ONE transaction, so its
#   rows share one sent_at (now() is the transaction's start): distinct sent_at per mode = emails.
#   ⚠ A stopped follow's deliveries are purged (PURGE_DELIVERY_SQL): an email whose every follow
#   has since stopped is no longer counted.
# - a stop is any follow stopped in the window, by link, one-click header, manage page or signed in.
EMAIL_WINDOWS = (7, 30)


def _email_counts_sql() -> str:
    f, d = [], []
    for n in EMAIL_WINDOWS:
        w = f"now() - interval '{int(n)} days'"
        f += [f"count(*) FILTER (WHERE created_at > {w} AND confirm_hash IS NOT NULL AND legacy_title_follow_id IS NULL) AS confirm_requested_{n}",
              f"count(*) FILTER (WHERE confirmed_at > {w} AND confirm_hash IS NOT NULL AND legacy_title_follow_id IS NULL) AS confirmed_{n}",
              f"count(*) FILTER (WHERE unsubscribed_at > {w}) AS stopped_{n}"]
        d += [f"count(DISTINCT sent_at) FILTER (WHERE mode = 'digest' AND sent_at > {w}) AS digest_{n}",
              f"count(DISTINCT sent_at) FILTER (WHERE mode = 'immediate' AND sent_at > {w}) AS immediate_{n}"]
    return (f"SELECT {', '.join(f)}, (SELECT row_to_json(x) FROM (SELECT {', '.join(d)} FROM follow_delivery) x) AS sent "
            "FROM follow")


EMAIL_COUNTS_SQL = _email_counts_sql()
# The counts, in the page's order (its labels and caveats: App\Http\Controllers\FollowEmailsAdmin::ROWS).
# Welcomes are the emailed confirmations (above).
EMAIL_ROWS = ("confirm_requested", "confirmed", "welcome", "digest", "immediate", "stopped")


def email_counts(row) -> dict:
    """{"7": {key: n}, "30": {...}} from one EMAIL_COUNTS_SQL row (its `sent` a json object)."""
    sent = row["sent"]
    sent = json.loads(sent) if isinstance(sent, str) else (sent or {})
    out = {}
    for n in EMAIL_WINDOWS:
        c = {k: int(row[f"{k}_{n}"] or 0) for k in ("confirm_requested", "confirmed", "stopped")}
        c["welcome"] = c["confirmed"]
        c |= {k: int(sent.get(f"{k}_{n}") or 0) for k in ("digest", "immediate")}
        out[str(n)] = {k: c[k] for k in EMAIL_ROWS}
    return out


# /admin/people's followers (admin only, routers/follows.admin_followers): one row per follow,
# newest first; followers() groups them by address. ⚠ The one admin reader of `email`.
FOLLOWERS_SQL = """SELECT email_hash, email, person_id, kind, target, label, created_at, confirmed_at,
    unsubscribed_at FROM follow ORDER BY created_at DESC LIMIT 20000"""
MAX_FOLLOWS_SHOWN = 20


def follow_status(confirmed_at, unsubscribed_at) -> str:
    """active (confirmed, not stopped) · waiting (never confirmed; deleted after UNCONFIRMED_DAYS) · stopped."""
    if unsubscribed_at is not None:
        return "stopped"
    return "active" if confirmed_at is not None else "waiting"


def followers(rows) -> list[dict]:
    """Group follow rows (newest first) into one entry per address: its newest spelling, the
    person it is linked to if any, counts by status, first and last request, and its newest
    MAX_FOLLOWS_SHOWN follows (what, and their status), and its active follows by kind (`kinds`,
    most first). Newest address first."""
    out: dict[str, dict] = {}
    for r in rows:
        h = r["email_hash"]
        e = out.get(h)
        if e is None:
            e = out[h] = {"email": r["email"], "person_id": None, "active": 0, "waiting": 0, "stopped": 0,
                          "first_at": r["created_at"], "last_at": r["created_at"], "follows": [], "kinds": {}}
        if r["person_id"] is not None and e["person_id"] is None:
            e["person_id"] = int(r["person_id"])
        status = follow_status(r["confirmed_at"], r["unsubscribed_at"])
        e[status] += 1
        e["first_at"] = min(e["first_at"], r["created_at"])
        e["last_at"] = max(e["last_at"], r["created_at"])
        if len(e["follows"]) < MAX_FOLLOWS_SHOWN:
            e["follows"].append({"kind": r["kind"], "label": (r["label"] or "").strip() or f"{r['kind']} {r['target']}",
                                 "status": status})
        if status == "active":
            e["kinds"][r["kind"]] = e["kinds"].get(r["kind"], 0) + 1
    entries = sorted(out.values(), key=lambda e: e["last_at"], reverse=True)
    for e in entries:
        e["first_at"], e["last_at"] = e["first_at"].isoformat(), e["last_at"].isoformat()
        e["kinds"] = dict(sorted(e["kinds"].items(), key=lambda kv: (-kv[1], kv[0])))
    return entries


# ── /admin/people's following stats (admin only, routers/follows.admin_overview) ──
# Who follows what, counted from the store: by kind, by reader (address), week by week, and the
# most-followed targets. Counts and the follows' own labels only: never an address, a hash or a
# person id. What the store cannot see, and the page says so:
# - an unconfirmed request is deleted after UNCONFIRMED_DAYS (PURGE_SQL), so "waiting" is only the last week's;
# - a stop blanks the address (UNSUB_SQL), so a stopped follow counts as a follow, never as a reader,
#   and a reader who stopped everything is gone from "new readers" in the week they started;
# - a forgotten person's follows are deleted (FORGET_PERSON_SQL): gone from every count.
OVERVIEW_TOP = 10                 # the most-followed targets shown per kind
OVERVIEW_WEEKS = 12               # the growth table's weeks, this one included
# Counted, never ranked: a `near` follow's target is one person's own place (its point and name sit
# in private params), so its "most followed" would rank people's homes.
UNRANKED_KINDS = ("near",)
# The admin page's name for each kind: the kinds file's noun is the reader's word, and four kinds
# share "search".
ADMIN_KIND_NAMES = {"list_position": "List position", "job_search": "Job search", "near": "Near a place",
                    "place_district": "District", "place_building": "Building", "council_topic": "Council topic",
                    "notices": "City Record notices search", "search": "Solicitation search",
                    "saved_posting": "Saved job posting", "council_member": "Council member"}
_ACTIVE = "confirmed_at IS NOT NULL AND unsubscribed_at IS NULL"
_WAITING = "confirmed_at IS NULL AND unsubscribed_at IS NULL"

OVERVIEW_KINDS_SQL = f"""SELECT kind,
    count(*) FILTER (WHERE {_ACTIVE})                                    AS active,
    count(*) FILTER (WHERE {_WAITING})                                   AS waiting,
    count(*) FILTER (WHERE unsubscribed_at IS NOT NULL)                  AS stopped,
    count(*) FILTER (WHERE {_ACTIVE} AND confirm_hash IS NOT NULL)       AS by_email,
    count(*) FILTER (WHERE {_ACTIVE} AND confirm_hash IS NULL)           AS signed_in,
    count(*) FILTER (WHERE {_ACTIVE} AND delivery = 'none')              AS feed_only,
    count(DISTINCT email_hash) FILTER (WHERE {_ACTIVE} AND email_hash <> '') AS readers,
    count(DISTINCT target) FILTER (WHERE {_ACTIVE})                      AS targets,
    count(*) FILTER (WHERE confirmed_at > now() - interval '7 days')     AS started_7d,
    count(*) FILTER (WHERE unsubscribed_at > now() - interval '7 days')  AS stopped_7d
FROM follow GROUP BY kind"""

# One row: the readers (addresses with an active follow), by account, email cadence and how many they follow.
# A reader with no follow_reader row has the default cadence; one whose every follow is feed-only gets no email.
OVERVIEW_READERS_SQL = f"""WITH a AS (
    SELECT email_hash, bool_or(person_id IS NOT NULL) AS has_person, bool_or(delivery <> 'none') AS emailed,
           count(*) AS n, count(DISTINCT kind) AS kinds
    FROM follow WHERE {_ACTIVE} AND email_hash <> '' GROUP BY email_hash)
SELECT count(*)                                                       AS readers,
    count(*) FILTER (WHERE has_person)                                AS with_account,
    count(*) FILTER (WHERE NOT has_person)                            AS without_account,
    count(*) FILTER (WHERE emailed AND coalesce(r.cadence, '{DEFAULT_CADENCE}') = 'daily')  AS daily,
    count(*) FILTER (WHERE emailed AND coalesce(r.cadence, '{DEFAULT_CADENCE}') = 'weekly') AS weekly,
    count(*) FILTER (WHERE NOT emailed OR coalesce(r.cadence, '{DEFAULT_CADENCE}') = 'none') AS no_email,
    count(*) FILTER (WHERE n = 1)                                     AS one_follow,
    count(*) FILTER (WHERE n BETWEEN 2 AND 5)                         AS two_to_five,
    count(*) FILTER (WHERE n > 5)                                     AS over_five,
    count(*) FILTER (WHERE kinds > 1)                                 AS several_kinds,
    coalesce(max(n), 0)                                               AS most_follows,
    (SELECT count(DISTINCT w.email_hash) FROM follow w WHERE w.confirmed_at IS NULL AND w.unsubscribed_at IS NULL
        AND w.email_hash <> '' AND NOT EXISTS (SELECT 1 FROM a WHERE a.email_hash = w.email_hash)) AS waiting_only
FROM a LEFT JOIN follow_reader r USING (email_hash)"""

# Week by week (Monday, UTC), the last OVERVIEW_WEEKS: follows started (confirmed) and stopped in the
# week, follows active at its end, and readers whose first confirmed follow still on file is in it.
OVERVIEW_GROWTH_SQL = f"""SELECT w::date AS week,
    (SELECT count(*) FROM follow WHERE confirmed_at >= w AND confirmed_at < w + interval '1 week')       AS started,
    (SELECT count(*) FROM follow WHERE unsubscribed_at >= w AND unsubscribed_at < w + interval '1 week') AS stopped,
    (SELECT count(*) FROM follow WHERE confirmed_at < w + interval '1 week'
        AND (unsubscribed_at IS NULL OR unsubscribed_at >= w + interval '1 week'))                        AS active,
    (SELECT count(*) FROM (SELECT 1 FROM follow WHERE email_hash <> '' AND confirmed_at IS NOT NULL GROUP BY email_hash
        HAVING min(confirmed_at) >= w AND min(confirmed_at) < w + interval '1 week') x)                    AS new_readers
FROM generate_series(date_trunc('week', now()) - interval '{OVERVIEW_WEEKS - 1} weeks', date_trunc('week', now()),
                     interval '1 week') AS w
ORDER BY w"""

# The most-followed targets of each kind (never an UNRANKED_KINDS one): its newest label, and how many
# readers follow it (a follow with no address left counts once).
OVERVIEW_TOP_SQL = f"""SELECT kind, target, label, followers FROM (
    SELECT kind, target, (array_agg(label ORDER BY created_at DESC) FILTER (WHERE label <> ''))[1] AS label,
           count(DISTINCT coalesce(nullif(email_hash, ''), id::text)) AS followers,
           row_number() OVER (PARTITION BY kind ORDER BY count(DISTINCT coalesce(nullif(email_hash, ''), id::text)) DESC,
                              target) AS rk
    FROM follow WHERE {_ACTIVE} AND kind <> ALL($1::text[]) GROUP BY kind, target) t
WHERE rk <= $2 ORDER BY kind, rk"""


def kind_name(kind: str) -> str:
    """A kind as the admin page names it."""
    if kind in ADMIN_KIND_NAMES:
        return ADMIN_KIND_NAMES[kind]
    noun = (KIND_SPECS.get(kind) or {}).get("noun") or kind.replace("_", " ")
    return noun[:1].upper() + noun[1:]


def overview(kind_rows, readers_row, growth_rows, top_rows) -> dict:
    """The four queries' rows as /admin/people/following shows them: kinds in the kinds file's order
    (a kind the file no longer lists, last), each with its top targets; totals; readers; weeks."""
    order = {k: i for i, k in enumerate(KINDS)}
    nums = ("active", "waiting", "stopped", "by_email", "signed_in", "feed_only", "readers", "targets",
            "started_7d", "stopped_7d")
    top: dict[str, list] = {}
    for r in top_rows:
        top.setdefault(r["kind"], []).append({"target": r["target"], "followers": int(r["followers"]),
                                              "label": (r["label"] or "").strip() or f"{r['kind']} {r['target']}"})
    kinds = []
    for r in sorted(kind_rows, key=lambda r: (order.get(r["kind"], len(order)), r["kind"])):
        k = {"kind": r["kind"], "name": kind_name(r["kind"]), **{n: int(r[n] or 0) for n in nums},
             "ranked": r["kind"] not in UNRANKED_KINDS, "top": top.get(r["kind"], [])}
        kinds.append(k)
    totals = {n: sum(k[n] for k in kinds) for n in nums if n not in ("readers", "targets")}
    readers = {k: int(readers_row[k] or 0) for k in readers_row.keys()} if readers_row else {}
    weeks = [{"week": r["week"].isoformat(), **{n: int(r[n] or 0) for n in ("started", "stopped", "active", "new_readers")}}
             for r in growth_rows]
    return {"kinds": kinds, "totals": totals, "readers": readers, "weeks": weeks,
            "top_n": OVERVIEW_TOP, "unranked": list(UNRANKED_KINDS), "unconfirmed_days": UNCONFIRMED_DAYS}


async def ensure(conn) -> bool:
    """Create the tables and take them from the MCP's role, then CHECK it (pagereports' rule).
    Returns whether that role exists."""
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _LOCK)
        for stmt in [s.strip() for s in DDL.split(";") if s.strip()]:
            await conn.execute(stmt)
        await ensure_kind_check(conn)
        await ensure_cadences(conn)
        role = await mcpprivate.revoke(conn, TABLES)
    return role


KIND_CHECK = "follow_kind_check"
KIND_CHECK_SQL = ("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'follow'::regclass "
                  f"AND conname = '{KIND_CHECK}'")


CADENCE_DEFAULT_SQL = ("SELECT column_default FROM information_schema.columns WHERE table_name = 'follow_reader' "
                       "AND column_name = 'cadence'")
# Before the default becomes daily: every address that follows something and has no reader row is
# weekly today (the old default), so it gets that explicitly (§3b: "weekly readers stay weekly").
# Unconfirmed follows too (review 12-02): someone mid-confirmation was told "weekly" and stays weekly.
KEEP_WEEKLY_SQL = ("INSERT INTO follow_reader (email_hash, cadence) SELECT DISTINCT email_hash, 'weekly' FROM follow "
                   "WHERE email_hash <> '' AND unsubscribed_at IS NULL ON CONFLICT (email_hash) DO NOTHING")


async def ensure_cadences(conn) -> bool:
    """Once (while follow_reader.cadence still defaults to weekly): keep today's weekly readers weekly,
    then make daily the default and allow 'none'. Returns whether it ran. Caller holds the lock."""
    default = await conn.fetchval(CADENCE_DEFAULT_SQL) or ""
    if "daily" in default:
        return False
    await conn.execute(KEEP_WEEKLY_SQL)
    await conn.execute("ALTER TABLE follow_reader DROP CONSTRAINT IF EXISTS follow_reader_cadence_check")
    await conn.execute("ALTER TABLE follow_reader ADD CONSTRAINT follow_reader_cadence_check "
                       "CHECK (cadence IN ('daily', 'weekly', 'none'))")
    await conn.execute("ALTER TABLE follow_reader ALTER COLUMN cadence SET DEFAULT 'daily'")
    return True


# The one-time move of right-away follows (migrate_one_email_a_day.py; §3b): their readers get the
# daily email and are told once (`notice`, printed by the sender and cleared by /sent).
DAILY_NOTICE = "daily-switch"
IMMEDIATE_READERS_SQL = ("SELECT DISTINCT email_hash FROM follow WHERE delivery = 'immediate' AND email_hash <> '' "
                         "AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL")
MAKE_DAILY_SQL = ("INSERT INTO follow_reader (email_hash, cadence, notice) SELECT h, 'daily', $2 FROM unnest($1::text[]) AS h "
                  "ON CONFLICT (email_hash) DO UPDATE SET cadence = 'daily', notice = $2, updated_at = now() RETURNING email_hash")
IMMEDIATE_TO_DIGEST_SQL = "UPDATE follow SET delivery = 'digest' WHERE delivery = 'immediate' AND unsubscribed_at IS NULL RETURNING kind"
IMMEDIATE_LEFT_SQL = "SELECT count(*) FROM follow WHERE delivery = 'immediate' AND unsubscribed_at IS NULL"


def kind_check_sql(kinds=None) -> str:
    """The follow.kind CHECK for the kinds file. Names are plain words (load_kinds), so they are
    safe to spell into the DDL."""
    kinds = tuple(kinds if kinds is not None else KINDS)
    if not kinds or any(not _KIND_NAME.match(k) for k in kinds):
        raise ValueError("follow kinds must be plain names")
    return (f"ALTER TABLE follow ADD CONSTRAINT {KIND_CHECK} CHECK (kind IN ("
            + ", ".join(f"'{k}'" for k in kinds) + "))")


def kinds_in_check(definition: str | None) -> set:
    """The kinds a stored CHECK allows, from pg_get_constraintdef's text."""
    return set(re.findall(r"'([a-z_]+)'", definition or ""))


async def ensure_kind_check(conn) -> bool:
    """Make the follow.kind CHECK say exactly the kinds file's kinds (G1: adding a kind is an entry
    in the file, never a hand-run migration). Replaced only when it differs; returns whether it was.
    The caller holds the transaction and the advisory lock."""
    have = kinds_in_check(await conn.fetchval(KIND_CHECK_SQL))
    if have == set(KINDS):
        return False
    await conn.execute(f"ALTER TABLE follow DROP CONSTRAINT IF EXISTS {KIND_CHECK}")
    await conn.execute(kind_check_sql())
    return True


# ── what a follow is ─────────────────────────────────────────────────────────

def title_code(v) -> str:
    c = re.sub(r"[^0-9A-Za-z]", "", str(v or "")).upper().rjust(5, "0")
    if not TITLE_CODE.match(c):
        raise Invalid("That is not a title code.")
    return c


def exam_key(v) -> str:
    """The exam number as examschedule.exam_key spells it (digits padded to 4, anything else
    as given), so a follow's key and its events' keys are always the same spelling (review)."""
    n = str(v or "").strip()
    n = n.zfill(4) if n.isdigit() else n
    if not EXAM_KEY.match(n):
        raise Invalid("That is not an exam number.")
    return n


def agency(v) -> str:
    a = str(v if v not in (None, "") else "*").strip()
    a = a if a == "*" else (a.lstrip("0") or "0")
    if not AGENCY.match(a):
        raise Invalid("That is not an agency.")
    return a


def contract_id(v) -> str:
    c = str(v or "").strip().upper()
    if not CONTRACT_ID.match(c):
        raise Invalid("That is not a contract id.")
    return c


def search_params(params) -> dict:
    """A solicitations search as the list page filters it: words in the name, a procurement
    method, an industry. At least one; each trimmed and bounded."""
    out = {}
    for k in SEARCH_FIELDS:
        v = re.sub(r"\s+", " ", str((params or {}).get(k) or "")).strip()[:MAX_SEARCH]
        if v:
            out[k] = v
    if not out:
        raise Invalid("Choose some words, a method or an industry to follow.")
    return out


def search_target(params: dict) -> str:
    """One spelling per search, so the same search followed twice is one follow."""
    canon = json.dumps({k: str(params[k]).lower() for k in sorted(params)}, sort_keys=True)
    return hashlib.sha256(canon.encode()).hexdigest()[:24]


def search_label(params: dict) -> str:
    bits = [f'"{params["q"]}"'] if params.get("q") else []
    bits += [params[k] for k in ("method", "industry") if params.get(k)]
    return "Solicitations: " + " · ".join(bits)


def _words(text) -> list:
    return [w for w in re.split(r"[^a-z0-9]+", str(text or "").lower()) if w]


def search_matches(params: dict, facts: dict) -> bool:
    """Whether a solicitation (an event's facts) matches a followed search: every word starts a
    word of its name; method and industry equal, case aside. The list page's own filters."""
    name = _words(facts.get("name"))
    if any(not any(n.startswith(w) for n in name) for w in _words(params.get("q"))):
        return False
    for k in ("method", "industry"):
        if params.get(k) and str(facts.get(k) or "").strip().lower() != params[k].strip().lower():
            return False
    return True


def list_target(exam, title, agency_code="*") -> str:
    return f"{exam_key(exam)}|{title_code(title)}|{agency(agency_code)}"


def _num(v) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise Invalid("Please give your list number, as it appears on the list.")
    if not (0 < n < 1_000_000):
        raise Invalid("Please give your list number, as it appears on the list.")
    return round(n, 3)


# How a title follow hears about job postings (§3a J2, J-migrate): each one in the daily email, or one
# weekly summary. A title follow saved before 2026-12-01 has no choice stored and reads as the weekly
# summary (owner, 2026-12-01: today's title followers get the weekly email); a new one says "each".
POSTINGS_MODES = ("each", "weekly")
DEFAULT_POSTINGS = "each"
LEGACY_POSTINGS = "weekly"


def _t_title(target, params):
    """A title's postings choice is KEPT as given: a follow saved before 2026-12-01 has none, which
    means the weekly summary (LEGACY_POSTINGS), and editing it must not turn it into "each" (review
    12-02). A new follow gets DEFAULT_POSTINGS from creation_defaults, at create only."""
    mode = str((params or {}).get("postings") or "").strip()
    return title_code(target), ({"postings": mode} if mode in POSTINGS_MODES else {})


def creation_defaults(f: dict, given_params) -> dict:
    """A NEW follow's defaults the reader did not choose: a title follow hears each posting
    (DEFAULT_POSTINGS). Never applied when a follow is edited."""
    if f["kind"] == "title" and not (given_params or {}).get("postings"):
        f = {**f, "params": {**f["params"], "postings": DEFAULT_POSTINGS}}
    return f


def postings_mode(follow: dict) -> str:
    """A title follow's postings choice; every other kind hears each posting it matches."""
    if follow.get("kind", "title") != "title":
        return "each"
    mode = (follow.get("params") or {}).get("postings")
    return mode if mode in POSTINGS_MODES else LEGACY_POSTINGS


def _t_list(target, params):
    parts = str(target or "").split("|")
    if len(parts) != 3:
        raise Invalid("Choose a list.")
    try:
        margin = int(params.get("margin") or DEFAULT_MARGIN)
    except (TypeError, ValueError):
        margin = DEFAULT_MARGIN
    return list_target(*parts), {"list_no": _num(params.get("list_no")),
                                 "margin": margin if margin in MARGINS else DEFAULT_MARGIN}


def _t_contract(target, params):
    return contract_id(target), {}


def _t_search(target, params):
    params = search_params(params)
    return search_target(params), params


# A job search (§3a J3): what the jobs page filters, so the follow hears what its list showed.
JOB_SEARCH_FIELDS = ("q", "org", "min_salary", "ft", "borough")
JOB_BOROUGHS = ("Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island")   # modules/workborough.BOROUGHS
ALL_BOROUGHS = "All boroughs"
_ORG_ID = re.compile(r"^[0-9]{1,12}$")


def job_boroughs(params) -> list:
    """The boroughs a job search follows, any number of the five (owner, 2026-12-02: several at once),
    always as a list in JOB_BOROUGHS order, so the same choice is one spelling (search_target). A
    follow made before then holds one borough as a string; it reads as a list of one. None: any."""
    v = (params or {}).get("borough")
    raw = [v] if isinstance(v, str) else (v if isinstance(v, (list, tuple)) else [])
    picked = {str(b).strip() for b in raw if str(b or "").strip()}
    if picked - set(JOB_BOROUGHS):
        raise Invalid("Choose a borough.")
    return [b for b in JOB_BOROUGHS if b in picked]


def job_search_params(params) -> dict:
    """Words (in the business title, the civil service title or the agency; a title code matches its
    title), an agency by its org id (an identity, never a name), a minimum salary (the top of the
    posting's range, as the jobs page reads it), full or part time, any of the boroughs. At least one."""
    p = params or {}
    out = {}
    q = re.sub(r"\s+", " ", str(p.get("q") or "")).strip()[:80]
    if q:
        out["q"] = q
    org = str(p.get("org") or "").strip()
    if org:
        if not _ORG_ID.match(org):
            raise Invalid("That is not an agency.")
        out["org"] = org
    try:
        ms = int(float(str(p.get("min_salary") or 0).replace(",", "").replace("$", "")))
    except (ValueError, OverflowError):                  # "inf" is a float that no int can hold (review 12-02)
        raise Invalid("Give a minimum salary as a number.")
    if ms < 0 or ms > 1_000_000:
        raise Invalid("Give a minimum salary as a number.")
    if ms:
        out["min_salary"] = ms
    ft = str(p.get("ft") or "").strip().upper()[:1]
    if ft in ("F", "P"):
        out["ft"] = ft
    boros = job_boroughs(p)
    if boros:
        out["borough"] = boros
    if not out:
        raise Invalid("Choose some words, an agency, a minimum salary, full or part time, or a borough to follow.")
    return out


def job_search_label(params: dict, agency_name: str | None = None) -> str:
    bits = [f'"{params["q"]}"'] if params.get("q") else []
    if params.get("org"):
        bits.append(agency_name or f"agency {params['org']}")
    if params.get("min_salary"):
        bits.append(f"${int(params['min_salary']):,}+")
    if params.get("ft"):
        bits.append("full time" if params["ft"] == "F" else "part time")
    boros = job_boroughs(params)
    if boros:
        bits.append(" or ".join(boros))
    return "Jobs: " + " · ".join(bits)


def job_matches(params: dict, facts: dict) -> bool:
    """Whether a posting (a posting_new event's facts) matches a followed job search: the jobs page's
    own filters (jobs.blade.php matchesFilter), with the agency by org id."""
    q = (params.get("q") or "").strip().lower()
    if q:
        code = q.upper().rjust(5, "0")
        hay = " ".join(str(facts.get(k) or "") for k in ("business_title", "title", "agency")).lower()
        if q not in hay and not (TITLE_CODE.match(code) and code == facts.get("title_code")):
            return False
    if params.get("org") and str(facts.get("org_id") or "") != params["org"]:
        return False
    if params.get("min_salary"):
        top = facts.get("salary_to") if facts.get("salary_to") is not None else facts.get("salary_from")
        if top is None or float(top) < float(params["min_salary"]):
            return False
    if params.get("ft") and (facts.get("full_time") or "") != params["ft"]:
        return False
    # Boroughs: only a posting whose borough is known (modules/workborough: certain, never guessed) and
    # one of those chosen; a job in every borough matches any choice. No known borough: left out.
    boros = job_boroughs(params)
    if boros and facts.get("borough") not in (*boros, ALL_BOROUGHS):
        return False
    return True


def _t_job_search(target, params):
    params = job_search_params(params)
    return search_target(params), params


JOB_ID = re.compile(r"^[0-9]{3,10}$")


def job_id(v) -> str:
    j = str(v or "").strip()
    if not JOB_ID.match(j):
        raise Invalid("That is not a City job posting.")
    return j


SUPPLIER_ID = re.compile(r"^[0-9]{1,12}$")


def supplier_id(v) -> str:
    """A vendor is its PASSPort supplier id (the vendor page's id), never a name (§5b)."""
    sid = str(v or "").strip()
    if not SUPPLIER_ID.match(sid):
        raise Invalid("That is not a vendor.")
    return sid


def org_slug(name) -> str:
    """The organization page's slug, as the app makes it (Str::slug of wegov_orgs.name)."""
    return re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")


# The org profile's tab for each stream (app/app/Custom/OrgsDatasets.php section keys).
ORG_TABS = {"contracts": "procurement-contracts", "budget": "budget", "workforce": "workforce", "headcount": "headcount",
            "payroll": "payroll", "performance": "resources-mmr", "jobs": "jobs", "datasets": "local-law-251",
            "projects": "projects"}


def org_url(org: str, slug: str | None, tab: str | None = None) -> str:
    """/o/{id}-{slug}[/{section}]: the only form the org routes answer (review 12-02: /o/{id} 404'd).
    The app reads the id and sets the canonical slug, so a missing slug falls back to a placeholder."""
    base = f"{SITE}/o/{org}-{slug or 'organization'}"
    return f"{base}/{ORG_TABS[tab]}" if tab else base


def _t_org(target, params):
    o = str(target or "").strip()
    if not _ORG_ID.match(o):
        raise Invalid("That is not an organization.")
    slug = org_slug((params or {}).get("slug"))
    return o, ({"slug": slug} if slug else {})


def _t_vendor(target, params):
    return supplier_id(target), {}


def _t_saved(target, params):
    return job_id(target), {}


def _m_list(target: str) -> set:
    e, t, a = target.split("|")
    return {f"list:{e}|{t}"} if a == "*" else {f"list:{e}|{t}|{a}", f"listwide:{e}|{t}"}


# Each kind's target rule: (target, params) as the reader sent them -> the one spelling stored, or
# Invalid with a sentence for the reader. And its match rule: the event scopes a follow of that
# target hears. A kind in the kinds file with no entry in BOTH cannot be followed (test_follow_kinds.py).
TARGETS = {"title": _t_title, "list_position": _t_list, "contract": _t_contract, "search": _t_search,
           "job_search": _t_job_search, "saved_posting": _t_saved, "vendor": _t_vendor, "org": _t_org,
           "capital_project": lambda t, p: _t_capital(t, p), "place_district": lambda t, p: _t_place_district(t, p),
           "place_building": lambda t, p: _t_place_building(t, p), "near": lambda t, p: _t_near(t, p)}
MATCH = {"title": lambda t: {f"title:{t}"}, "list_position": _m_list, "contract": lambda t: {f"contract:{t}"},
         "search": lambda t: {"solicitations"}, "job_search": lambda t: {"jobs"},
         "saved_posting": lambda t: {f"posting:{t}"}, "vendor": lambda t: {f"vendor:{t}"}, "org": lambda t: {f"org:{t}"},
         "capital_project": lambda t: {f"capital:{t}"}, "place_district": lambda t: {f"district:{t}"},
         "place_building": lambda t: {f"building:{t}"},
         "near": lambda t: set()}                   # its cells come from its params: match_keys


def clean(kind: str, target, params=None, options=None, delivery=None) -> dict:
    """(kind, target, params, options, delivery) checked and in their one spelling. Raises
    Invalid with a sentence for the reader."""
    # A caller's JSON can be any shape: anything but an object (or a string for delivery) is
    # refused here with a sentence, never a TypeError (a 500; review 2026-11-14 L14).
    if not isinstance(params or {}, dict) or not isinstance(options or {}, dict):
        raise Invalid("Those choices could not be read.")
    if delivery is not None and not isinstance(delivery, str):
        raise Invalid("Choose how to hear: in your email, or in your feed only.")
    params, options = dict(params or {}), dict(options or {})
    delivery = (delivery or DEFAULT_DELIVERY).strip()
    delivery = LEGACY_DELIVERIES.get(delivery, delivery)
    if delivery not in DELIVERIES:
        raise Invalid("Choose how to hear: in your email, or in your feed only.")
    rule = TARGETS.get(kind)
    if rule is None or kind not in KIND_SPECS:
        raise Invalid("That cannot be followed yet.")
    target, params = rule(target, params)
    names = [k for k, _ in OPTIONS.get(kind, ())]
    chosen = {k: opted(kind, options, k) for k in names}
    if names and not any(chosen.values()):
        raise Invalid("Choose at least one change to hear about.")
    return {"kind": kind, "target": target, "params": params, "options": chosen, "delivery": delivery}


def match_keys(kind: str, target: str, params: dict | None = None) -> set:
    """The event scopes a follow hears: an event concerns a follow when they share a key. A `near`
    follow hears the grid cells its radius touches (its point is in its private params); `wants`
    then checks the distance. Without its point it hears nothing."""
    if kind == "near":
        try:
            return near_cells(params or {}) | {f"nearweek:{target}"}
        except (KeyError, TypeError, ValueError):
            return set()
    if kind == "facility":
        return facility_keys(target, params or {})
    rule = MATCH.get(kind)
    return set(rule(target)) if rule else {f"{kind}:{target}"}


def feed_key(key: str) -> str:
    """A public feed's key, checked: `title:70467` or `list:8518|70467` (a whole list)."""
    kind, _, rest = (key or "").partition(":")
    if kind == "title":
        return f"title:{title_code(rest)}"
    if kind == "list":
        e, _, t = rest.partition("|")
        return f"list:{exam_key(e)}|{title_code(t)}"
    if kind == "contract":
        return f"contract:{contract_id(rest)}"
    if kind == "capital":
        return f"capital:{capital_key(rest)}"
    if kind == "district":
        return f"district:{place_district(rest)}"
    raise Invalid("No such feed.")


# ── what a follower is told ──────────────────────────────────────────────────

def _f(v):
    if isinstance(v, Decimal):
        v = float(v)
    return v


def fmt_no(v) -> str:
    """A list number as the list prints it: 142, or 142.5 (ties are split with fractions)."""
    n = float(_f(v))
    return f"{int(n):,}" if n == int(n) else f"{n:,.3f}".rstrip("0").rstrip(".")


def wants(follow: dict, event: dict) -> bool:
    """Whether this follower asked to hear about this event (its options; for a list position,
    how close the certification came). `follow` and `event` are dict rows; pure."""
    opts = follow.get("options") or {}
    kind, ev = follow["kind"], event["event"]
    if kind == "title":
        if ev == "posting_new":
            # The weekly summary holds them for its own email (J-migrate); each = one line per posting.
            return opted(kind, opts, ev) and postings_mode(follow) == "each"
        return opted(kind, opts, ev) if ev in OPTION_ON["title"] else False
    if kind == "list_position":
        if ev == "list_expiring":
            return opted(kind, opts, "expiring")
        if ev == "list_established":
            return True
        if ev != "certified":
            return False
        params = follow.get("params") or {}
        mine, margin = float(params.get("list_no") or 0), float(params.get("margin") or DEFAULT_MARGIN)
        reached = float(_f((event.get("facts") or {}).get("reached")) or 0)
        if not mine or not reached:
            return False
        if reached >= mine:
            return opted(kind, opts, "past")
        return reached >= mine - margin and opted(kind, opts, "near")
    if kind == "search":
        return ev in OPTION_ON["search"] and opted(kind, opts, ev) and \
            search_matches(follow.get("params") or {}, event.get("facts") or {})
    if kind == "contract":
        return ev in OPTION_ON["contract"] and opted(kind, opts, ev)
    if kind == "org":
        facts = event.get("facts") or {}
        if ev == "org_changed":
            return True                                  # the organization itself: always (§5a row 17)
        key = ORG_EVENT_OPTION.get(ev, ev)
        if ev == "posting_new" and facts.get("rollup"):
            return False                                 # a title's roll-up; the postings come singly
        return key in OPTION_ON["org"] and opted(kind, opts, key)
    if kind == "near":
        return near_wants(follow, event)
    if kind == "facility":
        return facility_wants(follow, event)
    if kind == "council_topic":
        return topic_wants(follow, event)
    if kind == "council_member":
        return member_wants(follow, event)
    if kind == "notices":
        return notices_wants(follow, event)
    if kind == "capital_project" and ev == "capital_new":
        return True                                      # it now appears in the Dashboard: always (§4)
    if kind == "project":
        # The site's own events by their option; any other event reached this follow because the project's news
        # tagged it (build_follow_events.project_feed: Databook data on the project's subjects): one option for all.
        if ev in PROJECT_EVENTS:
            key = "project_document" if ev == "project_revised" else ev
            return key in OPTION_ON["project"] and opted(kind, opts, key)
        return opted(kind, opts, "project_data")
    if kind == "job_search":
        facts = event.get("facts") or {}
        return ev == "posting_new" and opted(kind, opts, ev) and not facts.get("rollup") and \
            job_matches(follow.get("params") or {}, facts)
    # Every other kind: an event named for one of its options, heard unless that option is off.
    return ev in OPTION_ON.get(kind, {}) and opted(kind, opts, ev)


def wants_in_feed(follow: dict, event: dict) -> bool:
    """The Feed lists what the follow asked for, whatever its email: a title follow that gets job
    postings as a weekly email summary still sees each posting in its Feed (the choice is the email's)."""
    if follow.get("kind") == "title" and event.get("event") == "posting_new":
        return opted("title", follow.get("options") or {}, "posting_new")
    return wants(follow, event)


def personal_line(follow: dict, event: dict) -> str | None:
    """The one sentence only this follower sees, computed when it is sent and never stored with
    the event. ⚠ Worded as what happened, never "you were reached" (§5.3): a certification's
    highest number is not everyone above it (people are skipped, decline, or were appointed)."""
    if follow["kind"] != "list_position" or event["event"] != "certified":
        return None
    mine = float((follow.get("params") or {}).get("list_no") or 0)
    reached = float(_f((event.get("facts") or {}).get("reached")) or 0)
    if not mine or not reached:
        return None
    # Both numbers, said plainly (owner, 2026-12-03: "you're number x and the list is at number y"). Still what
    # happened, never a promise: this one certification's highest number, to one agency.
    # And the list's highest number in the 12 months to this certification (any agency), where it says more.
    high = float(_f((event.get("facts") or {}).get("high_12m")) or 0)
    year = f" The highest number certified from this list in the last 12 months is {fmt_no(high)}." if high > reached else ""
    if reached >= mine:
        return f"Your list number is {fmt_no(mine)}; this certification reached {fmt_no(reached)}, past it.{year}"
    return f"Your list number is {fmt_no(mine)}; this certification reached {fmt_no(reached)}, {fmt_no(mine - reached)} short of it.{year}"


def chosen(kind: str, options: dict) -> list[str]:
    """The changes a follow asked to hear about, in the panel's own words and order (the
    confirmation and welcome emails list these, never every option)."""
    opts = options or {}
    return [label for k, label in OPTIONS.get(kind, ()) if opted(kind, opts, k)]


LATELY_DAYS = 365
LATELY_MAX = 3
# What has happened on a follow lately, for its welcome email: every event in its scope, the first
# run's baseline (`news = false`) included, since it is context and never sent as news. Newest by the
# day it happened (an exam window's day can be ahead), else the day Databook saw it.
LATELY_SQL = f"""SELECT id, event, scope, facts, sentence, record_url, source_url, occurred_on, created_at, news
FROM follow_event WHERE scope && $1::text[]
  AND coalesce(occurred_on, created_at::date) > current_date - {LATELY_DAYS}
ORDER BY coalesce(occurred_on, created_at::date) DESC, id DESC LIMIT 500"""


def lately(kind: str, params: dict, rows: list, limit: int = LATELY_MAX) -> list[dict]:
    """The newest few events on a follow, each with its day (`on`): public facts only, for the
    welcome email. A search hears only the solicitations that match its words. Pure."""
    out = []
    for e in rows:
        facts = e["facts"] if isinstance(e["facts"], dict) else json.loads(e["facts"] or "{}")
        if kind == "search" and not search_matches(params or {}, facts):
            continue
        if kind == "job_search" and (facts.get("rollup") or not job_matches(params or {}, facts)):
            continue
        if kind == "near" and not near_wants({"kind": "near", "params": params or {}, "options": {}}, {**dict(e), "facts": facts}):
            continue
        if kind == "facility" and not facility_wants({"kind": "facility", "params": params or {}, "options": {}}, {**dict(e), "facts": facts}):
            continue
        if kind in ("council_topic", "notices") and not words_match((params or {}).get("q"), facts.get("text")):
            continue
        day = e["occurred_on"] or (e["created_at"].date() if isinstance(e["created_at"], dt.datetime) else e["created_at"])
        out.append({"event": e["event"], "sentence": shown(e["sentence"]), "record_url": e["record_url"],
                    "source_url": e["source_url"], "on": _iso(day), "news": bool(e["news"])})
        if len(out) >= limit:
            break
    return out


POPULAR_MIN = 3        # a title shows as "most followed" only with at least this many followers (never who)


def shown(text):
    """A label or sentence as the api hands it out: its runs of City capitals in normal case (displaycase.sentence)
    and every date in it as "March 31, 2030" (datetext.sentence; owner, 2026-12-04), so a row stored before the
    one date format ("(11/30/2026; job …)") reads like a new one. The stored text keeps what it was written with."""
    return datetext.sentence(displaycase.sentence(text))


HISTORY_DAYS = 30


def updates_for(follows: list, events: list) -> list:
    """Every event on a reader's own follows since each was confirmed, newest first, with the
    follow it came from and its personal line (the Feed, /my). Pure: rows in, items out. A
    list position hears only what it asked for (wants), like the emails. The HISTORY_DAYS before a
    follow began come too, marked `before` (owner, 2026-12-03: a new follow shows its recent history at
    once): never new, never emailed. Only a kind whose detector reads every target has any."""
    out, seen = [], set()
    for f in follows:
        keys = match_keys(f["kind"], f["target"], f.get("params"))
        start = f["confirmed_at"] - dt.timedelta(days=HISTORY_DAYS)
        for e in events:
            since = is_since(f, e)
            if not (since or e["created_at"] > start) or not keys & set(e["scope"]) or not wants_in_feed(f, e):
                continue
            if (f["id"], e["id"]) in seen:
                continue
            seen.add((f["id"], e["id"]))
            out.append(feed_item(e, f["kind"], f["label"], personal=personal_line(f, e), follow_id=f["id"], before=not since))
    out.sort(key=lambda u: (u["created_at"], u["id"]), reverse=True)
    return out


def feed_item(e: dict, kind: str, label, personal=None, follow_id=None, before: bool = False) -> dict:
    """ONE follow_event as every feed draws it: the /my Feed (updates_for) and a project site's news
    (modules/projectfeed) hand out this shape, so App\\Custom\\Feed::tidy draws both. City names in normal case,
    for display only (displaycase; design review 2026-12-03, M6). `provenance`: where the sentence's fact came from
    (event_provenance), for the page's mark."""
    return {"id": e["id"], "follow_id": follow_id, "kind": kind, "label": shown(label), "event": e["event"],
            "sentence": shown(e["sentence"]), "personal": shown(personal), "record_url": e["record_url"],
            "source_url": e["source_url"], "occurred_on": _iso(e["occurred_on"]),
            "created_at": e["created_at"].isoformat(), "point": event_point(e), "before": before,
            "provenance": event_provenance(e)}


# The events a project's own team makes (its site), and the events that ADD UP City records (a count, a week's
# roll-up): every other event states one City record as the City published it (/sites/ops/styleguide/provenance:
# City-published data takes no mark; a figure Databook added up is Calculated).
PROJECT_EVENTS = ("project_post", "project_decision", "project_question", "project_document", "project_revised")
COUNTED_EVENTS = ("district_counts", "near_counts", "org_contracts", "capital_update", "postings_summary", "search_rollup")


def event_provenance(e: dict) -> str:
    """'project' (the project's own site), 'derived' (Databook counted City records) or 'city' (one City record)."""
    ev = e.get("event")
    if ev in PROJECT_EVENTS:
        return "project"
    facts = e.get("facts")
    if isinstance(facts, str):
        try:
            facts = json.loads(facts or "{}")
        except ValueError:
            facts = {}
    if ev in COUNTED_EVENTS or (isinstance(facts, dict) and facts.get("rollup")):
        return "derived"
    return "city"


def event_point(e: dict):
    """An event's place on the Feed's map (WORKSPACE-PLAN §2), {lat, lng}, or None: only a point the
    detector stored in its facts (capital projects, DOB permits) and only inside the city's box, as
    `near` reads it. A contract, a list or project news has no place, and the map says so."""
    f = e.get("facts") or {}
    try:
        lat, lng = float(f["lat"]), float(f["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (40.47 <= lat <= 40.93 and -74.27 <= lng <= -73.68):
        return None
    return {"lat": round(lat, 5), "lng": round(lng, 5)}


def is_digest_day(cadence: str, today: dt.date) -> bool:
    """No email never; weekly on Mondays; daily every day."""
    return cadence != "none" and (cadence == "daily" or today.weekday() == 0)


# ── detectors' pure halves ───────────────────────────────────────────────────

SITE = "https://databook.nyc"


def _iso(v):
    return v.isoformat() if isinstance(v, (dt.date, dt.datetime)) else (str(v) if v is not None else None)


def _day(v) -> str | None:
    try:
        d = v if isinstance(v, dt.date) else dt.date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None
    return datetext.date(d)


# Words the City's upper-case titles spell as acronyms or numerals, kept upper case when a title is
# made readable (measured 2026-11-25 on every positionschedule/nyccivilservicetitles title: agencies,
# unions, units, roman numerals). An abbreviation that is a word cut short ("ASST", "BLDGS") reads
# as a word ("Asst"), so it is not here.
ACRONYMS = frozenset("""ACS ALS BIC BOA BOE BXDA CCHR CCRB CDA CFB CJCC CUNY CWA DA DANY DCA DCAS DDC DEP DGS DHS
DEI DJJ DOB DOC DOE DOF DOH DOHMH DOI DOP DOS DOT DSNY DSS DVS DYCD EEO EEPC EMS EMT EOC FDNY FLSA HDA HHC HMH HPD
HR HRA HUD IBO IT KCDA LPC MA MOPD NM NY NYC NYCHA NYPD OATH OCB OCME OEM OLR OMB OMLR OTI PVB TLC UFT
I II III IIIA IIIB IV V VI VII VIII IX X XI XII""".split())
_SMALL = frozenset("a an and as at by for in of on or the to with".split())
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9']*")


def _readable(name: str) -> str:
    """An UPPER-CASE City title as words: "SUPERVISOR'S HELPER (EMS)" -> "Supervisor's Helper (EMS)".
    An apostrophe stays inside its word (str.title() made it "Supervisor'S"), an acronym or a code
    with a digit stays upper ("EMS", "DC37", "M1"), and a short joining word after the first is lower
    case. A title already in mixed case is the source's own spelling and is left alone."""
    n = (name or "").strip()
    if not n.isupper():
        return n
    first = True

    def word(m):
        nonlocal first
        w, was_first, first = m.group(0), first, False
        if w in ACRONYMS or any(c.isdigit() for c in w):
            return w
        low = w.lower()
        if not was_first and low in _SMALL:
            return low
        return low[0].upper() + low[1:]
    return _WORD.sub(word, n)


# ── relabelling what the old title-casing wrote (2026-11-25, once) ────────────

def _old_readable(name: str) -> str:
    """How titles were made readable before 2026-11-25 (str.title(): "Plumber'S Helper",
    "Specialist-Emt"): what a stored label or sentence starts with, to be replaced."""
    n = (name or "").strip()
    return n.title() if n.isupper() else n


def relabelled(text: str | None, pair) -> str | None:
    """`text` with its leading old-cased title replaced by the new spelling, or None when it does
    not start with it (already relabelled, or never written from that title). `pair`: (old, new)."""
    if not text or not pair or pair[0] == pair[1] or not text.startswith(pair[0]):
        return None
    return pair[1] + text[len(pair[0]):]


RELABEL_TITLES_SQL = "SELECT title_code, title FROM title_summary WHERE coalesce(title, '') <> ''"
RELABEL_FOLLOWS_SQL = "SELECT id, kind, target, label FROM follow WHERE kind IN ('title', 'list_position')"
RELABEL_EVENTS_SQL = ("SELECT id, sentence, facts->>'title_code' AS title_code, facts->>'title' AS title FROM follow_event "
                      "WHERE facts ? 'title_code'")


async def relabel(conn, apply: bool = False) -> dict:
    """Rewrite the stored labels of title and list follows, and the sentences of title and list
    events, from the old casing to `_readable`'s: one read of each table, then one update per row
    that changes. Idempotent (a relabelled row no longer starts with the old spelling). Without
    `apply`, counts only. The caller owns the transaction."""
    titles = await conn.fetch(RELABEL_TITLES_SQL)
    if not titles:
        return {"status": "fail", "error": "relabel: read 0 titles from title_summary"}
    names = {r["title_code"]: (_old_readable(r["title"]), _readable(r["title"])) for r in titles}
    names = {c: p for c, p in names.items() if p[0] != p[1]}
    follows = []
    for r in await conn.fetch(RELABEL_FOLLOWS_SQL):
        parts = (r["target"] or "").split("|")
        code = parts[0] if r["kind"] == "title" else (parts[1] if len(parts) == 3 else "")
        new = relabelled(r["label"], names.get(code))
        if new:
            follows.append((r["id"], new))
    events = []
    for r in await conn.fetch(RELABEL_EVENTS_SQL):
        pair = names.get(r["title_code"])
        new = relabelled(r["sentence"], pair)
        if new:
            events.append((r["id"], new, pair[1] if r["title"] == pair[0] else None))
    if apply:
        await conn.executemany("UPDATE follow SET label = $2 WHERE id = $1", follows)
        await conn.executemany("UPDATE follow_event SET sentence = $2, facts = CASE WHEN $3::text IS NULL THEN facts "
                               "ELSE jsonb_set(facts, '{title}', to_jsonb($3::text)) END WHERE id = $1", events)
    return {"status": "ok" if apply else "dry-run", "titles_respelled": len(names), "follow_labels": len(follows),
            "event_sentences": len(events), "examples": sorted({n for _, n in follows})[:8]}


# ── recasing the addresses str.title() wrote (2026-12-04, once; #1622) ─────────────────────────────────────
#
# Before #1622 a building follow's label (routers/follows._building_label) and a DOB permit line's address were
# str.title()'d: "W 72Nd St, Manhattan", "433 Mcguinness Boulevard". Every building event's sentence starts with
# its follow's label. The City's capitals are recoverable (only the letters' case changed), so each stored
# address is recased as displaycase.address(upper(it)): exactly what #1622 writes for a new one, and a no-op on a
# label already right. Only DERIVED text is touched: a place_building label (always the api's own, from PLUTO),
# the address at the head of a building event, the address in a DOB permit line. Never a label a person typed
# (a `near` follow's place name, "Within ½ mile of Home"), never another kind's label or another event.

RECASE_BUILDING_EVENTS = ("hpd_violation", "hpd_violation_c", "vacate_order", "hpd_litigation")
RECASE_FOLLOWS_SQL = "SELECT id, label FROM follow WHERE kind = 'place_building'"
RECASE_EVENTS_SQL = ("SELECT id, event, sentence, facts::text AS facts FROM follow_event "
                     "WHERE event = ANY($1::text[])")
_PERMIT_LINE = re.compile(r"^(DOB issued the first permit for (?:a new building|an alteration|a full demolition) at )"
                          r"(.+?)((?:, (?:adding|removing) [\d,]+ homes?)? \((?:\d{2}/\d{2}/\d{4}|[A-Z][a-z]+ \d{1,2}, \d{4}); "
                          r"job [^)]*\)\.)$")    # the day as written before 2026-12-04 (11/30/2026) or since (November 30, 2026)
RECASE_SAMPLES = 20


def recased_address(text: str | None) -> str | None:
    """A stored derived address in #1622's casing, or None when it already reads so (or is empty)."""
    if not text or not text.strip():
        return None
    new = displaycase.address(text.upper())
    return new if new != text else None


def recased_sentence(event: str, sentence: str | None) -> str | None:
    """An event's sentence with its derived address recased, or None when nothing changes: a building event's
    leading "<label>: ", a DOB permit line's "at <address>"."""
    if not sentence:
        return None
    if event in RECASE_BUILDING_EVENTS:
        head, sep, rest = sentence.partition(": ")
        new = recased_address(head) if sep else None
        return new + sep + rest if new else None
    if event == "dob_permit":
        m = _PERMIT_LINE.match(sentence)
        if not m or m.group(2) == "a lot":
            return None
        new = recased_address(m.group(2))
        return m.group(1) + new + m.group(3) if new else None
    return None


def recase_plan(follows: list, events: list) -> tuple[list, list]:
    """(follow changes [(id, old, new)], event changes [(id, old sentence, new sentence, new facts json or None)]).
    Pure: rows in, changes out. A roll-up's `facts.records` sentences are recased too."""
    fch = [(r["id"], r["label"], n) for r in follows if (n := recased_address(r["label"]))]
    ech = []
    for r in events:
        new = recased_sentence(r["event"], r["sentence"])
        facts = json.loads(r["facts"]) if isinstance(r["facts"], str) else (r["facts"] or {})
        changed = False
        for rec in facts.get("records") or []:
            if isinstance(rec, dict) and (n := recased_sentence(r["event"], rec.get("sentence"))):
                rec["sentence"], changed = n, True
        if new or changed:
            ech.append((r["id"], r["sentence"], new or r["sentence"], as_json(facts) if changed else None))
    return fch, ech


async def recase_addresses(conn, apply: bool = False) -> dict:
    """Recase the stored derived addresses (above): one read of each table, one update per row that changes.
    Idempotent. Without `apply`, counts and samples only. The caller owns the transaction. On `apply`, a run
    that found candidates and changed none is a failure."""
    follows = await conn.fetch(RECASE_FOLLOWS_SQL)
    events = await conn.fetch(RECASE_EVENTS_SQL, list(RECASE_BUILDING_EVENTS) + ["dob_permit"])
    fch, ech = recase_plan(follows, events)
    samples = [f"follow {i}: {o!r} -> {n!r}" for i, o, n in fch[:RECASE_SAMPLES]]
    samples += [f"event {i}: {o!r} -> {n!r}" for i, o, n, _ in ech[:RECASE_SAMPLES - len(samples)]]
    res = {"status": "dry-run", "follows_read": len(follows), "events_read": len(events),
           "follow_labels": len(fch), "event_sentences": len(ech), "samples": samples}
    if not apply:
        return res
    written = 0
    for i, _o, n in fch:
        written += int((await conn.execute("UPDATE follow SET label = $2 WHERE id = $1 AND kind = 'place_building'", i, n)).split()[-1])
    for i, _o, n, facts in ech:
        written += int((await conn.execute("UPDATE follow_event SET sentence = $2, facts = coalesce($3::jsonb, facts) "
                                           "WHERE id = $1", i, n, facts)).split()[-1])
    res |= {"status": "ok", "rows_written": written}
    if (fch or ech) and written == 0:
        res |= {"status": "fail", "error": "recase: found candidates but changed none"}
    return res


# ── an org's shown name changed (apply_community_board_display_names.py, 2026-12-04) ──
# A follow's label is written once, when it is made, and the digest prints it: a board that
# became "Manhattan Community Board 8" keeps its followers' "# 8" label until it is rewritten.
ORG_LABELS_SQL = ("SELECT id, kind, label FROM follow WHERE (kind = 'org' AND target = $1) "
                  "OR (kind = 'job_search' AND params->>'org' = $1)")
SET_LABEL_SQL = "UPDATE follow SET label = $2 WHERE id = $1"
FOLLOW_TABLE_SQL = "SELECT to_regclass('public.follow') IS NOT NULL AS ok"


def org_relabelled(label: str | None, old: str, new: str) -> str | None:
    """A follow's stored label with an org's old shown name replaced by its new one, or None when
    the label does not hold the old name (already rewritten, or never written from it)."""
    if not label or not old or old == new or old not in label:
        return None
    return label.replace(old, new)


def title_state(row: dict) -> dict:
    return {"next_exam_open": _iso(row.get("next_exam_open")), "next_exam_close": _iso(row.get("next_exam_close")),
            "open_postings": int(row.get("open_postings") or 0)}


def title_events(prev: dict | None, cur: dict, code: str, title: str) -> list[dict]:
    """A title's own news since `prev` (exam windows; its lists' news comes from the list detector,
    and its postings from the postings detector, both scoped to the title too). No `prev` is a
    baseline: nothing."""
    if not prev:
        return []
    out, name, url = [], _readable(title), f"{SITE}/t/{code}"
    if cur.get("next_exam_open") and cur["next_exam_open"] != prev.get("next_exam_open"):
        close = _day(cur.get("next_exam_close"))
        out.append({"event": "exam_window", "scope": [f"title:{code}"],
                    "facts": {"title_code": code, "opens": cur["next_exam_open"], "closes": cur.get("next_exam_close")},
                    "sentence": f"{name}: an application window opens {_day(cur['next_exam_open'])}"
                                + (f" and closes {close}." if close else "."),
                    "record_url": f"{url}/exams", "source_url": "https://data.cityofnewyork.us/d/4ptz-hmtc",
                    "occurred_on": cur["next_exam_open"][:10], "dedupe": f"exam_window|{code}|{cur['next_exam_open'][:10]}"})
    # Job postings are no longer a title-state event (it fired only when a title went from none to
    # some): each posting is its own event, from the postings history (posting_events, J2).
    return out


# ── job postings (§3a J2) ─────────────────────────────────────────────────────

JOBS_SOURCE = "https://data.cityofnewyork.us/d/kpav-sd4t"
# A posting first seen by Databook more than this long after the City's posting date is history that
# arrived late (a first load, a load that was down), never news: it is written as a baseline.
POSTING_NEWS_DAYS = 14
_PER = {"annual": "a year", "hourly": "an hour", "daily": "a day"}


def _usd(v) -> str:
    v = float(_f(v))
    return f"${v:,.2f}" if v != int(v) and v < 1000 else f"${v:,.0f}"


def salary_text(lo, hi, freq) -> str | None:
    """"$65,000–$80,000 a year"; one figure when both ends are the same; None with none."""
    if lo is None and hi is None:
        return None
    per = _PER.get(str(freq or "").strip().lower(), "")
    lo, hi = (lo if lo is not None else hi), (hi if hi is not None else lo)
    span = _usd(lo) if float(_f(lo)) == float(_f(hi)) else f"{_usd(lo)}–{_usd(hi)}"
    return f"{span} {per}".strip()


def posting_event(r: dict) -> dict | None:
    """One new posting in a title: `r` is a job_posting_seen row joined to its title's and agency's
    names (title, agency_name). Public facts only: the City's own posting."""
    jid, code = (r.get("job_id") or "").strip(), r.get("title_code")
    if not jid or not code:
        return None
    title = _readable(r.get("title") or code)
    who = (r.get("agency_name") or r.get("agency") or "").strip()
    bits = []
    n = r.get("positions")
    if n:
        bits.append(f"{int(n)} position{'s' if int(n) != 1 else ''}")
    pay = salary_text(r.get("salary_from"), r.get("salary_to"), r.get("salary_frequency"))
    if pay:
        bits.append(pay)
    ft = (r.get("full_time") or "").upper()
    if ft in ("F", "P"):
        bits.append("full time" if ft == "F" else "part time")
    closes = _day(r.get("post_until"))
    if closes:
        bits.append(f"listed to close {closes}")
    name = (r.get("business_title") or title).strip()
    sentence = f"{title}: {name}" + (f" at {who}" if who else "") + (f" ({', '.join(bits)})." if bits else ".")
    return {"event": "posting_new", "scope": [f"title:{code}", "jobs"] + ([f"org:{r['org_id']}"] if r.get("org_id") else []),
            "facts": {"job_id": jid, "title_code": code, "title": title, "business_title": r.get("business_title"),
                      "agency": who, "org_id": r.get("org_id"), "positions": n,
                      "salary_from": _f(r.get("salary_from")), "salary_to": _f(r.get("salary_to")),
                      "salary_frequency": r.get("salary_frequency"), "full_time": ft or None,
                      "borough": r.get("borough"),
                      "posted": _iso(r.get("posted")), "post_until": _iso(r.get("post_until")),
                      "first_seen": _iso(r.get("first_seen"))},
            "sentence": sentence, "record_url": f"{SITE}/t/{code}/positions",
            "source_url": f"https://cityjobs.nyc.gov/jobs?q={jid}",
            "occurred_on": _iso(r.get("posted") or r.get("first_seen")), "dedupe": f"posting_new|{jid}"}


def is_posting_news(r: dict) -> bool:
    """A posting Databook saw soon after the City posted it. One first seen much later (the backlog a
    repaired load brings in, J1) is a baseline: in the feed, never emailed."""
    first, posted = r.get("first_seen"), r.get("posted")
    if not isinstance(first, dt.date) or not isinstance(posted, dt.date):
        return False
    return (first - posted).days <= POSTING_NEWS_DAYS


def posting_events(rows: list, written=frozenset()) -> list[tuple[dict, bool]]:
    """New postings, per title and day Databook first saw them: each a single event, or ONE rolled-up
    line when a title has more than ROLLUP_ABOVE (G2). Returns (event, is news) pairs. A roll-up is
    news when any of its postings is. `written`: dedupe keys already in follow_event; those postings
    are left out, so the groups hold only what is new (roll_up's contract)."""
    groups: dict = {}
    for r in rows:
        e = posting_event(r)
        if e and e["dedupe"] not in written:
            groups.setdefault((r["title_code"], _iso(r.get("first_seen"))), []).append((e, is_posting_news(r)))
    out = []
    for (code, first), pairs in sorted(groups.items(), key=lambda kv: (kv[0][1] or "", kv[0][0])):
        singles = [e for e, _ in pairs]
        news = any(n for _, n in pairs)
        if len(singles) <= ROLLUP_ABOVE:
            out += pairs
            continue
        title = singles[0]["facts"]["title"]
        rolled = roll_up(singles, event="posting_new", scope=[f"title:{code}"], key=f"{code}|{first}", week=first,
                         sentence=f"{title}: {len(singles)} new City job postings this week.",
                         record_url=f"{SITE}/t/{code}/positions", source_url=JOBS_SOURCE,
                         facts={"title_code": code, "title": title, "first_seen": first})
        out += [(e, news) for e in rolled]
        # A title's roll-up stands for its postings to that title's followers; a job search still
        # matches each posting on its own facts, so each is written too, scoped to job searches only.
        out += [({**e, "scope": [s for s in e["scope"] if not s.startswith("title:")]}, n) for e, n in pairs]
    return out


# ── the weekly postings summary (§3a J-migrate; canvas board 0d) ───────────────

# The weekday the summary goes, in that day's email: Wednesday (owner, 2026-12-01), the first email
# after the City's NYC Jobs file, which is published on Tuesdays (J0). A weekly reader whose digest
# is on Monday gets the summary as its own email on Wednesday.
WEEKLY_POSTINGS_WEEKDAY = 2
POSTINGS_ACTIONS = ("stop", "daily")
SUMMARY_INTRO = ("New: Databook now lists each new City job posting in the titles you follow, once a week "
                 "in this email. You can stop them, or get them daily, with the links below.")


def postings_sig(key: bytes, follow_id: int, action: str) -> str:
    """The signature on a summary's one-click links: one follow, one action (stop postings, or get
    them daily), never anything else."""
    return _mac(key, f"postings|{int(follow_id)}|{action}")[:32]


def postings_ok(key: bytes, follow_id: int, action: str, sig: str) -> bool:
    return bool(key) and action in POSTINGS_ACTIONS and _same(postings_sig(key, follow_id, action), sig)


def is_summary_day(today: dt.date) -> bool:
    return today.weekday() == WEEKLY_POSTINGS_WEEKDAY


def postings_summary(follow: dict, events: list, first: bool, key) -> dict | None:
    """A weekly-summary title follow's new postings as ONE item: "This week's new postings in
    Sanitation Worker: 7", every posting listed (a roll-up's postings expanded), the ids of every
    event it covers (each is recorded as sent), and its one-click links. `events` are the follow's
    undelivered posting_new events (dict rows, newest first). None when there is nothing, or the
    follow unticked postings. Pure."""
    if follow.get("kind") != "title" or postings_mode(follow) != "weekly" or \
            not opted("title", follow.get("options") or {}, "posting_new"):
        return None
    evs = [e for e in events if e["event"] == "posting_new"]
    if not evs:
        return None
    records = []
    for e in evs:
        facts = e["facts"] if isinstance(e["facts"], dict) else json.loads(e["facts"] or "{}")
        if facts.get("rollup"):
            records += [{"sentence": r.get("sentence"), "source_url": None, "record_url": r.get("record_url")}
                        for r in facts.get("records") or []]
        else:
            records.append({"sentence": e["sentence"], "source_url": e.get("source_url"), "record_url": e.get("record_url")})
    label = (follow.get("label") or follow.get("target") or "").strip()
    fid = int(follow["id"])
    return {"id": evs[0]["id"], "event": "postings_summary", "event_ids": [e["id"] for e in evs],
            "sentence": f"This week's new postings in {label}: {len(records)}",
            "records": records, "intro": SUMMARY_INTRO if first else None, "personal": None,
            "record_url": f"{SITE}/t/{follow['target']}/positions", "source_url": None, "occurred_on": None,
            "actions": {a: postings_sig(key, fid, a) for a in POSTINGS_ACTIONS} if key else {}}


# ── a saved posting closing soon (§3a J4) ────────────────────────────────────────

CLOSING_NOTICE_DAYS = 3
# Notices about what is AHEAD, written once per posting and date: a follower who saves the posting
# after one was written still gets it (review 12-02), so it is exempt from "only what happened since
# you followed".
AHEAD_EVENTS = frozenset({"posting_closing"})


def is_since(follow: dict, event: dict) -> bool:
    """Whether a follow hears this event in time: written after it was confirmed, or a notice about
    what is ahead (a saved posting closing in a few days)."""
    return event["created_at"] > follow["confirmed_at"] or event.get("event") in AHEAD_EVENTS
FORGET_SAVED_SQL = "DELETE FROM follow WHERE kind = 'saved_posting' AND person_id = $1 RETURNING id"
# An account deleted (owner, 2026-12-04): every follow of the person, by id or by their address
# (address and hash go with the row), what was sent for them, and their reader settings.
FORGET_PERSON_SQL = ("DELETE FROM follow WHERE person_id = $1 OR ($2 <> '' AND email_hash = $2) "
                     "RETURNING id, legacy_title_follow_id")
FORGET_DELIVERIES_SQL = "DELETE FROM follow_delivery WHERE follow_id = ANY($1::bigint[])"
FORGET_READER_SQL = "DELETE FROM follow_reader WHERE email_hash = $1"


def closing_events(r: dict, today: dt.date, newest_seen: dt.date) -> list[dict]:
    """A SAVED posting's news (`r`: its job_posting_seen row with names): three days before its
    closing date, while it is still listed; and, once, that it left the City's list before that date
    (filled or withdrawn: J0 measured 4%). Worded from the City's file, never as certain: 12% of
    postings get their date extended (J0), and an extension makes a new notice."""
    jid = (r.get("job_id") or "").strip()
    until, last = r.get("post_until"), r.get("last_seen")
    if not jid or not isinstance(until, dt.date):
        return []
    name = (r.get("business_title") or _readable(r.get("title") or "") or f"Job {jid}").strip()
    who = (r.get("agency_name") or r.get("agency") or "").strip()
    what = name + (f" at {who}" if who else "")
    base = {"scope": [f"posting:{jid}"], "record_url": f"https://cityjobs.nyc.gov/jobs?q={jid}", "source_url": JOBS_SOURCE}
    listed = isinstance(last, dt.date) and last >= newest_seen
    left = (until - today).days
    out = []
    if listed and 0 <= left <= CLOSING_NOTICE_DAYS:
        when = "today" if left == 0 else ("tomorrow" if left == 1 else f"in {left} days")
        out.append({**base, "event": "posting_closing",
                    "facts": {"job_id": jid, "post_until": until.isoformat(), "days_left": left},
                    "sentence": f"{what} is listed to close {_day(until)} ({when}).",
                    "occurred_on": today.isoformat(), "dedupe": f"posting_closing|{jid}|{until.isoformat()}"})
    if not listed and isinstance(last, dt.date) and last < until:
        out.append({**base, "event": "posting_unlisted",
                    "facts": {"job_id": jid, "post_until": until.isoformat(), "last_listed": last.isoformat()},
                    "sentence": f"{what} is no longer on the City's list (last listed {_day(last)}; it was listed to close {_day(until)}).",
                    "occurred_on": today.isoformat(), "dedupe": f"posting_unlisted|{jid}|{last.isoformat()}"})
    return out


# ── an organization (§5a option A) ──────────────────────────────────────────

# Events other detectors write that an organization follow hears, and the option that decides them.
ORG_EVENT_OPTION = {"solicitation_new": "org_solicitations", "solicitation_released": "org_solicitations",
                    "posting_new": "org_postings", "capital_update": "org_capital"}
# City Record sections (crol."SectionName") and the option each belongs to. Court notices and changes
# in personnel name private people: never followable (§5a row 8, §7).
CROL_SECTIONS = {"Public Hearings and Meetings": "org_hearings", "Agency Rules": "org_rules",
                 "Procurement": "org_notices_other", "Public Comment on Contract Awards": "org_notices_other",
                 "Contract Award Hearings": "org_notices_other", "Special Materials": "org_notices_other"}
NEVER_SECTIONS = ("Court Notices", "Changes in Personnel")


def org_week_contracts(org: str, name: str, week: dt.date, new: list, amended: int, slug: str = "") -> dict | None:
    """One line for an organization's contracts in a week (§5a row 1: "on, one weekly roll-up line"):
    `new` its newly registered contracts' current rows (with `master`), `amended` how many contracts
    were amended. Committed money and masters' registered amounts are said APART, never summed
    together (CLAUDE.md money rules); an amendment is counted, never summed."""
    if not new and not amended:
        return None
    plain = [c for c in new if not c.get("master")]
    masters = [c for c in new if c.get("master")]
    bits = []
    if plain:
        tot = sum(float(c["value"]) for c in plain if c.get("value") is not None)
        bits.append(f"{len(plain)} contract{'s' if len(plain) != 1 else ''} registered ({_money(tot)} committed)")
    if masters:
        tot = sum(float(c["value"]) for c in masters if c.get("value") is not None)
        bits.append(f"{len(masters)} master agreement{'s' if len(masters) != 1 else ''} "
                    f"({_money(tot)} registered amount, not spend)")
    if amended:
        bits.append(f"{amended} amended")
    wk = week_of(week)
    top = sorted(new, key=lambda c: -(float(c["value"]) if c.get("value") is not None else 0))
    return {"event": "org_contracts", "scope": [f"org:{org}"],
            "facts": {"org_id": org, "week": wk.isoformat(), "new": len(new), "amended": amended,
                      "records": [{"sentence": f"{c.get('title') or c['contract_id']} ({c.get('vendor') or 'vendor not given'}): "
                                               f"{_money(c.get('value'))}" + (" registered amount" if c.get("master") else ""),
                                   "record_url": f"{SITE}/procurement/contract/{c['contract_id']}"} for c in top]},
            "sentence": f"Week of {_day(wk)} at {name}: " + ", ".join(bits) + ".",
            "record_url": org_url(org, slug, "contracts"), "source_url": "https://passport.cityofnewyork.us/",
            "occurred_on": wk.isoformat(), "dedupe": f"org_contracts|{org}|{wk.isoformat()}"}


def org_notice_event(r: dict) -> dict | None:
    """A City Record notice of an organization, in a followable section."""
    org, rid, sec = (r.get("wegov-org-id") or "").strip(), (r.get("RequestID") or "").strip(), (r.get("SectionName") or "").strip()
    ev = CROL_SECTIONS.get(sec)
    if not rid or not ev or sec in NEVER_SECTIONS:
        return None
    title = re.sub(r"\s+", " ", (r.get("ShortTitle") or r.get("TypeOfNoticeDescription") or "").strip())[:200] or "a notice"
    agency = re.sub(r"\s+", " ", (r.get("wegov-org-name") or r.get("AgencyName") or "").strip())[:120]
    when = _day(r.get("event_date_parsed")) if r.get("event_date_parsed") else None
    # Scoped to its organization (when it has one) and to every City Record search (`notices`, matched on `text`).
    return {"event": ev, "scope": ([f"org:{org}"] if org else []) + ["notices"],
            "facts": {"org_id": org or None, "request_id": rid, "section": sec, "event_date": _iso(r.get("event_date_parsed")),
                      "text": f"{title} {agency}".strip()},
            "sentence": f"City Record, {sec}: {title}" + (f" ({when})" if when else "") + ".",
            "record_url": None, "source_url": f"https://a856-cityrecord.nyc.gov/RequestDetail/{rid}",
            "occurred_on": _iso(r.get("start_date_parsed")), "dedupe": f"org_notice|{rid}"}


def org_state_events(prev: dict | None, cur: dict, org: str, name: str, today: dt.date, slug: str = "") -> list[dict]:
    """An organization's slower streams since `prev` (its budget publications, OMB headcount, payroll
    years, MMR years, datasets made public, and the organization itself). No `prev` is a baseline."""
    if prev is None:
        return []
    out, scope, url = [], [f"org:{org}"], org_url(org, slug)
    t = today.isoformat()

    def ev(event, sentence, key, record, source, facts=None):
        out.append({"event": event, "scope": scope, "facts": {"org_id": org, **(facts or {})}, "sentence": sentence,
                    "record_url": record, "source_url": source, "occurred_on": t, "dedupe": f"{event}|{org}|{key}"})

    for b in cur.get("budget") or []:
        if b["key"] not in {x["key"] for x in prev.get("budget") or []}:
            ev("org_budget", f"The FY{b['fy']} {b['stage']} Budget ({_day(b['published']) or b['published']}) gives {name} "
               f"{_money(b['total'])} (personal services {_money(b['ps'])}, other {_money(b['otps'])}).",
               b["key"], org_url(org, slug, "budget"), "https://www.nyc.gov/site/omb/publications/publications.page", {"stage": b["stage"]})
    if cur.get("headcount") and cur["headcount"] != prev.get("headcount"):
        ev("org_headcount", f"OMB published a new budgeted headcount for {name} ({_day(cur['headcount'])}).",
           cur["headcount"], org_url(org, slug, "headcount"), "https://data.cityofnewyork.us/d/84ax-hg3y")
    if cur.get("payroll") and cur["payroll"] != prev.get("payroll"):
        p = cur["payroll"]
        ev("org_payroll", f"Payroll for FY{p['fy']} is published for {name}: {int(p['people'] or 0):,} people paid.",
           str(p["fy"]), org_url(org, slug, "payroll"), "https://data.cityofnewyork.us/d/k397-673e")
    if cur.get("mmr") and cur["mmr"] != prev.get("mmr"):
        ev("org_mmr", f"Mayor's Management Report: FY{cur['mmr']} indicators for {name} are published.",
           str(cur["mmr"]), org_url(org, slug, "performance"), "https://data.cityofnewyork.us/d/rbed-zzin")
    seen = set(prev.get("datasets") or [])
    for d in cur.get("dataset_rows") or []:
        if d["uid"] not in seen:
            ev("org_datasets", f"New on NYC Open Data from {name}: {d['name']}.", d["uid"],
               f"https://data.cityofnewyork.us/d/{d['uid']}", "https://data.cityofnewyork.us/d/5tqd-u88y")
    me, was = cur.get("self") or {}, prev.get("self") or {}
    if was and me != was:
        if me.get("name") != was.get("name"):
            ev("org_changed", f"{was.get('name')} is now named {me.get('name')}.", f"name|{me.get('name')}", url, None)
        if me.get("retired") and not was.get("retired"):
            succ = f" Its successor: {me['successor']}." if me.get("successor") else ""
            ev("org_changed", f"{me.get('name')} is retired from Databook's register of organizations.{succ}",
               f"retired|{me['retired']}", url, None)
    return out


def search_rollup(label: str, items: list, record_url: str, sentence: str | None = None) -> dict:
    """A busy job search's lines in one email as ONE item (§3a J3: "matches roll up when busy"): the
    count, each posting listed, every event recorded as sent."""
    return {"id": items[0]["id"], "event": "search_rollup", "event_ids": [i["id"] for i in items],
            "sentence": sentence or f"{len(items)} new City job postings match {label}",
            "records": [{"sentence": i["sentence"], "source_url": i.get("source_url"), "record_url": i.get("record_url")}
                        for i in items],
            "intro": None, "personal": None, "record_url": record_url, "source_url": None, "occurred_on": None}


def certified_event(r: dict, title: str, agency_name: str | None) -> dict | None:
    """One certification from one list to one agency: `r` is a list_certification row."""
    e, t, a = r.get("exam_key"), r.get("title_code"), r.get("agency_code")
    reached = _f(r.get("reached"))
    if not (e and t and a and r.get("cert_issue_no")):
        return None
    to = agency_name or f"agency {a}"
    when = _day(r.get("certified"))
    how_far = f", up to list number {fmt_no(reached)}" if reached else ""
    return {"event": "certified", "scope": [f"title:{t}", f"list:{e}|{t}", f"list:{e}|{t}|{a}"],
            "facts": {"exam_key": e, "title_code": t, "agency_code": a, "agency": to,
                      "cert_issue_no": r["cert_issue_no"], "certified": _iso(r.get("certified")),
                      "reached": reached, "high_12m": _f(r.get("high_12m")), "title": _readable(title)},
            "sentence": f"{_readable(title)}, exam {e.lstrip('0') or e}: names were certified to {to}"
                        + (f" on {when}" if when else "") + f"{how_far}.",
            "record_url": f"{SITE}/t/{t}/candidates", "source_url": "https://data.cityofnewyork.us/d/a9md-ynri",
            "occurred_on": _iso(r.get("certified")), "dedupe": f"certified|{r['cert_issue_no']}|{e}|{t}|{a}"}


def established_event(r: dict) -> dict | None:
    """A list on the active-lists rollup (title_list) with its establishment date."""
    e, t = r.get("exam_key"), r.get("title_code")
    if not (e and t and r.get("established")):
        return None
    name = _readable(r.get("title") or t)
    return {"event": "list_established", "scope": [f"title:{t}", f"list:{e}|{t}", f"listwide:{e}|{t}"],
            "facts": {"exam_key": e, "title_code": t, "established": _iso(r["established"]), "names": r.get("names"),
                      "title": name},
            "sentence": f"{name}: the eligible list from exam {e.lstrip('0') or e} was established on "
                        f"{_day(r['established'])}" + (f", with {int(r['names']):,} names." if r.get("names") else "."),
            "record_url": f"{SITE}/t/{t}/candidates", "source_url": "https://data.cityofnewyork.us/d/vx8i-nprf",
            "occurred_on": _iso(r["established"]), "dedupe": f"list_established|{e}|{t}|{_iso(r['established'])}"}


def expiring_event(r: dict, today: dt.date) -> dict | None:
    """A list within EXPIRY_NOTICE_DAYS of its latest expiry date (an extension moves the date,
    so it is news again)."""
    e, t, end = r.get("exam_key"), r.get("title_code"), r.get("latest_expiry")
    if not (e and t and end):
        return None
    end = end if isinstance(end, dt.date) else dt.date.fromisoformat(str(end)[:10])
    if not within(end, today, EXPIRY_NOTICE_DAYS):
        return None
    name = _readable(r.get("title") or t)
    return {"event": "list_expiring", "scope": [f"list:{e}|{t}", f"listwide:{e}|{t}"],
            "facts": {"exam_key": e, "title_code": t, "expires": end.isoformat(), "title": name},
            "sentence": f"{name}: the eligible list from exam {e.lstrip('0') or e} is in use until {_day(end)}, "
                        f"unless it is extended.",
            "record_url": f"{SITE}/t/{t}/candidates", "source_url": "https://data.cityofnewyork.us/d/vx8i-nprf",
            "occurred_on": today.isoformat(), "dedupe": f"list_expiring|{e}|{t}|{end.isoformat()}"}


def within(end: dt.date, today: dt.date, days: int) -> bool:
    """A FUTURE window: `end` is today or within the next `days` (a notice ahead of it). Not an
    "has it ended" test; that has one owner, licensewindow."""
    return today <= end <= today + dt.timedelta(days=days)


def _money(v) -> str:
    return f"${float(v):,.0f}" if v is not None else "no amount"


def _mdy(v) -> dt.date | None:
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", str(v or "").strip())
    try:
        return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else None
    except ValueError:
        return None


def _iso_day(v) -> str | None:
    """A date, or `YYYY-MM-DD…` / `MM/DD/YYYY` text, as YYYY-MM-DD; anything else None."""
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()[:10]
    t = str(v or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}", t):
        return t[:10]
    d = _mdy(t)
    return d.isoformat() if d else None


def norm_contract_key(contract_id) -> str:
    """The key `contract_spend` and `checkbook_master_spent` use (masterfigures.norm_id): uppercase
    alphanumerics, as the lake's un-dashed ids are matched."""
    return re.sub(r"[^A-Z0-9]", "", str(contract_id or "").upper())


def contract_state(row: dict, paid: float | None = None, last_payment=None, master: bool = False) -> dict:
    """What a contract follower hears about, from its current row (contractgrain.current_sql):
    the registered amount (current-else-award), the end date (MM/DD/YYYY text at source), and what
    has been paid on it. `paid` is the contract page's own figure: City payments only
    (`contract_spend`, spendgrain.CITY_PAYMENT: a sub-vendor row is never City paid); for a master
    agreement, Checkbook's spent to date (`checkbook_master_spent`, masterfigures). None is unknown
    (the figure could not be read), never $0."""
    v = row.get("current_amount") if row.get("current_amount") is not None else row.get("award_amount")
    end = _mdy(row.get("end_date"))
    out = {"value": round(float(v), 2) if v is not None else None, "end": end.isoformat() if end else None}
    if paid is not None:
        out["paid"] = round(float(paid), 2)
        out["last_payment"] = _iso_day(last_payment)
        out["master"] = bool(master)
    return out


def contract_events(prev: dict | None, cur: dict, cid: str, title: str, today: dt.date) -> list[dict]:
    """A followed contract's news since `prev`. No `prev` (just followed) is a baseline, except
    the six-month notice, which is about what is ahead whenever it is first seen."""
    out, name, url = [], (title or cid).strip(), f"{SITE}/procurement/contract/{cid}"
    src = "https://passport.cityofnewyork.us/"
    if prev:
        if cur.get("value") is not None and cur["value"] != prev.get("value"):
            out.append({"event": "amount_changed", "scope": [f"contract:{cid}"],
                        "facts": {"contract_id": cid, "value": cur["value"], "was": prev.get("value")},
                        "sentence": f"{name}: the registered amount is now {_money(cur['value'])} "
                                    f"(it was {_money(prev.get('value'))}).",
                        "record_url": url, "source_url": src, "occurred_on": today.isoformat(),
                        "dedupe": f"amount_changed|{cid}|{cur['value']}|{today.isoformat()}"})
        if cur.get("end") and prev.get("end") and cur["end"] != prev["end"]:
            out.append({"event": "end_changed", "scope": [f"contract:{cid}"],
                        "facts": {"contract_id": cid, "end": cur["end"], "was": prev["end"]},
                        "sentence": f"{name}: it now ends {_day(cur['end'])} (it was {_day(prev['end'])}).",
                        "record_url": url, "source_url": src, "occurred_on": today.isoformat(),
                        "dedupe": f"end_changed|{cid}|{cur['end']}|{today.isoformat()}"})
        # Paid only ever news when it RISES past a figure already seen: the first figure (a new
        # follower, or a contract followed before payments were) is a baseline, and a fall (a
        # Checkbook correction) is not a payment.
        if cur.get("paid") is not None and prev.get("paid") is not None and cur["paid"] > prev["paid"]:
            up = round(cur["paid"] - prev["paid"], 2)
            when = f" The latest payment is dated {_day(cur['last_payment'])}." if cur.get("last_payment") else ""
            sentence = (f"{name}: Checkbook NYC now reports {_money(cur['paid'])} spent to date on this master "
                        f"agreement, up {_money(up)}." if cur.get("master") else
                        f"{name}: the City has now paid {_money(cur['paid'])} on it, up {_money(up)}.{when}")
            out.append({"event": "paid", "scope": [f"contract:{cid}"],
                        "facts": {"contract_id": cid, "paid": cur["paid"], "was": prev["paid"],
                                  "last_payment": cur.get("last_payment"), "master": bool(cur.get("master"))},
                        "sentence": sentence, "record_url": url, "source_url": "https://www.checkbooknyc.com/",
                        "occurred_on": today.isoformat(), "dedupe": f"paid|{cid}|{cur['paid']}"})
    if cur.get("end") and within(dt.date.fromisoformat(cur["end"]), today, ENDING_NOTICE_DAYS):
        out.append({"event": "ending_soon", "scope": [f"contract:{cid}"], "facts": {"contract_id": cid, "end": cur["end"]},
                    "sentence": f"{name}: its term ends {_day(cur['end'])}, unless it is renewed or extended.",
                    "record_url": url, "source_url": src, "occurred_on": today.isoformat(),
                    "dedupe": f"ending_soon|{cid}|{cur['end']}"})
    return out


# ── a vendor (§5b) ───────────────────────────────────────────────────────────

VENDOR_SHARED_NAME = ("This vendor's contracts are listed under a name another supplier shares, so Databook cannot "
                      "tell which are its own; it cannot be followed yet.")
NEW_CONTRACT_DAYS = 45      # "new contract" only for one registered this recently (review 12-02)


def vendor_state(rows: list, paid: dict | None, is_master=lambda cid: False) -> dict:
    """What a vendor follower hears about, from its contracts' CURRENT rows (contractgrain, one per
    contract; only names that resolve to this supplier alone, vendorids): each contract's registered
    amount, end date and title, and the City's payments on its non-master contracts (`paid`:
    {normalised id: (paid, last payment)} from contract_spend; None = unknown, never $0). A master's
    figure is its registered amount, never spend, so masters are not in the paid total."""
    contracts = {}
    total, n_paid, last = 0.0, 0, None
    for r in rows:
        cid = (r.get("contract_id") or "").strip()
        if not cid:
            continue
        st = contract_state(r)
        reg = _mdy(r.get("registration_date"))
        contracts[cid] = {**st, "title": (r.get("contract_title") or "").strip(), "agency": (r.get("agency") or "").strip(),
                          "registered": reg.isoformat() if reg else None}
        if paid is not None and not is_master(cid):
            p = paid.get(norm_contract_key(cid))
            if p:
                total += float(p[0] or 0)
                n_paid += 1
                d = _iso_day(p[1])
                last = max(last, d) if (last and d) else (d or last)
    out = {"contracts": contracts}
    if paid is not None:
        out |= {"paid": round(total, 2), "paid_contracts": n_paid, "last_payment": last}
    return out


def vendor_events(prev: dict | None, cur: dict, vid: str, name: str, today: dt.date) -> list[dict]:
    """A followed vendor's news since `prev`. No `prev` (just followed) is a baseline, except the
    six-month notice, which is about what is ahead. An amendment gives the new registered amount,
    never a sum of amendments (CLAUDE.md money rules)."""
    out, scope = [], [f"vendor:{vid}"]
    url = f"{SITE}/procurement/vendor/{vid}"
    src = "https://passport.cityofnewyork.us/"
    was = (prev or {}).get("contracts") or {}
    for cid, c in sorted((cur.get("contracts") or {}).items()):
        curl = f"{SITE}/procurement/contract/{cid}"
        what = c.get("title") or cid
        at = f" for {c['agency']}" if c.get("agency") else ""
        # New to this vendor's list AND registered recently: a contract that reappears (its name
        # resolved again after a gap) or an old row the source fills in late is never "new".
        recent = bool(c.get("registered")) and (today - dt.date.fromisoformat(c["registered"])).days <= NEW_CONTRACT_DAYS
        if prev is not None and cid not in was and recent:
            amt = f", {_money(c['value'])} registered amount" if c.get("value") is not None else ""
            out.append({"event": "vendor_contract_new", "scope": scope,
                        "facts": {"vendor": vid, "contract_id": cid, "value": c.get("value"), "agency": c.get("agency")},
                        "sentence": f"New contract registered with {name}: {what}{at}{amt}.",
                        "record_url": curl, "source_url": src, "occurred_on": today.isoformat(),
                        "dedupe": f"vendor|{vid}|new|{cid}"})
        elif prev is not None and cid in was and c.get("value") is not None and was[cid].get("value") not in (None, c["value"]):
            out.append({"event": "amount_changed", "scope": scope,
                        "facts": {"vendor": vid, "contract_id": cid, "value": c["value"], "was": was[cid]["value"]},
                        "sentence": f"{name}: {what}{at} now has a registered amount of {_money(c['value'])} "
                                    f"(it was {_money(was[cid]['value'])}).",
                        "record_url": curl, "source_url": src, "occurred_on": today.isoformat(),
                        "dedupe": f"vendor|{vid}|amount|{cid}|{c['value']}"})
        if c.get("end") and within(dt.date.fromisoformat(c["end"]), today, ENDING_NOTICE_DAYS):
            out.append({"event": "ending_soon", "scope": scope, "facts": {"vendor": vid, "contract_id": cid, "end": c["end"]},
                        "sentence": f"{name}: {what}{at} ends {_day(c['end'])}, unless it is renewed or extended.",
                        "record_url": curl, "source_url": src, "occurred_on": today.isoformat(),
                        "dedupe": f"vendor|{vid}|ending|{cid}|{c['end']}"})
    if prev is not None and cur.get("paid") is not None and prev.get("paid") is not None and cur["paid"] > prev["paid"]:
        up = round(cur["paid"] - prev["paid"], 2)
        through = f" (Checkbook NYC, payments through {_day(cur['last_payment'])})" if cur.get("last_payment") else " (Checkbook NYC)"
        out.append({"event": "paid", "scope": scope,
                    "facts": {"vendor": vid, "paid": cur["paid"], "was": prev["paid"], "up": up},
                    "sentence": f"The City paid {name} {_money(up)} more on its contracts{through}; "
                                f"{_money(cur['paid'])} paid to date on {cur.get('paid_contracts', 0)} of them.",
                    "record_url": url, "source_url": "https://www.checkbooknyc.com/", "occurred_on": today.isoformat(),
                    "dedupe": f"vendor|{vid}|paid|{cur['paid']}"})
    return out


def solicitation_facts(r: dict) -> dict:
    return {"epin": (r.get("EPIN") or "").strip(), "name": (r.get("Procurement Name") or "").strip(),
            "agency": (r.get("wegov-org-name") or r.get("Agency") or "").strip(),
            "method": (r.get("Procurement Method") or "").strip(), "industry": (r.get("Industry") or "").strip(),
            "status": (r.get("RFx Status") or "").strip(), "due": (r.get("Due Date") or "").strip().split(" ")[0] or None,
            "org_id": (r.get("wegov-org-id") or "").strip() or None}


def solicitation_events(r: dict) -> list[dict]:
    """A solicitation's news: it appeared, and (once) that it is released for responses. Scoped
    to every search; matched at delivery against each follower's words (search_matches)."""
    f = solicitation_facts(r)
    if not f["epin"]:
        return []
    url = f"{SITE}/procurement/solicitation/{f['epin']}"
    who = f"{f['agency']}: " if f["agency"] else ""
    how = f" ({f['method']})" if f["method"] else ""
    base = {"scope": ["solicitations"] + ([f"org:{f['org_id']}"] if f["org_id"] else []), "facts": f, "record_url": url,
            "source_url": "https://passport.cityofnewyork.us/"}
    out = [{**base, "event": "solicitation_new", "sentence": f"{who}{f['name'] or f['epin']}{how}, status {f['status'] or 'not given'}.",
            "occurred_on": None, "dedupe": f"solicitation_new|{f['epin']}"}]
    if f["status"].lower() == "released":
        due = f", responses due {datetext.date(f['due'])}" if f["due"] else ""
        out.append({**base, "event": "solicitation_released", "sentence": f"{who}{f['name'] or f['epin']}{how} is open for responses{due}.",
                    "occurred_on": None, "dedupe": f"solicitation_released|{f['epin']}"})
    return out


# ── capital projects (§4) ────────────────────────────────────────────────────

CAPITAL_SOURCE = "https://data.cityofnewyork.us/d/fb86-vt7u"       # the City's Capital Projects Dashboard
_CAP_AGENCY = re.compile(r"^[0-9A-Z]{1,4}$")
_CAP_FMS = re.compile(r"^[0-9A-Z][0-9A-Z &./-]{0,19}$")
# The district types the capital spine places projects in and a follow may name (capital_project_districts).
# NTAs are left out: the spine names them by their published name, not a code a page can link (Phase 3 note).
CAPITAL_DISTRICTS = {"cc": "Council District", "cd": "Community District", "sd": "School District"}
_CAP_DIST = re.compile(r"^(cc|cd|sd):([0-9]{1,3})$")
# Service districts (§6a) a district follow may also name: they get the weekly count line only (no capital spine).
_COUNT_DIST = re.compile(r"^(?:(bb):([1-5])|(pp):([0-9]{1,3})|(zipcode):([0-9]{5}))$")
COUNT_ONLY_DISTRICTS = {"bb": "Borough", "pp": "Police Precinct", "zipcode": "ZIP code"}
BOROUGHS_BY_DIGIT = {"1": "Manhattan", "2": "Bronx", "3": "Brooklyn", "4": "Queens", "5": "Staten Island"}
DISTRICT_SLUGS = {"cc": "city-council-district", "cd": "community-district", "sd": "community-school-district",
                  "bb": "borough", "pp": "police-precinct", "zipcode": "zip-code"}
LATER_DAYS = 90                      # a district hears "finishes later" only for a move of 90 days or more (§4)
BUDGET_SHARE = 0.05                  # a budget change is news at 5% or more (§4)


CAPITAL_RETIRED = ("This project appears only in the City's capital series that was retired in October 2023, so its "
                   "figures will not change again; it cannot be followed.")


def capital_key(target) -> str:
    """A capital project's follow target: `agency_key|fms_id`, the spine's composite key (fms_id
    alone is not unique: 24 ids are shared by two agencies)."""
    a, _, f = str(target or "").strip().upper().partition("|")
    if not _CAP_AGENCY.match(a) or not _CAP_FMS.match(f):
        raise Invalid("That is not a capital project.")
    return f"{a}|{f}"


def place_district(target) -> str:
    """`cc:22`, `cd:302`, `sd:15`: a district the spine places projects in; or `bb:3`, `pp:61`, `zipcode:11385`, a
    service district whose follow hears the weekly count line only (§6a)."""
    raw = str(target or "").strip().lower()
    c = _COUNT_DIST.match(raw)
    if c:
        t, n = [g for g in c.groups() if g is not None]
        if t == "pp" and not 1 <= int(n) <= 123:
            raise Invalid("That is not a police precinct.")
        return f"{t}:{int(n) if t == 'pp' else n}"
    m = _CAP_DIST.match(raw)
    if not m:
        raise Invalid("That is not a district Databook follows.")
    t, n = m.group(1), str(int(m.group(2)))
    if t == "cd" and (len(n) != 3 or n[0] not in BOROUGHS_BY_DIGIT):
        raise Invalid("That is not a community district.")
    return f"{t}:{n}"


def district_label(key: str) -> str:
    """`cc:22` -> "Council District 22"; `cd:302` -> "Brooklyn Community District 2"."""
    t, _, n = key.partition(":")
    if t == "cd" and len(n) == 3:   # a real one with its borough, else its code (districtgeo.cd_name's rule; owner, 2026-12-03)
        top = {"1": 12, "2": 12, "3": 18, "4": 14, "5": 3}.get(n[0], 0)
        return (f"{BOROUGHS_BY_DIGIT[n[0]]} Community District {int(n[1:])}" if n.isdigit() and 1 <= int(n[1:]) <= top
                else f"Community District {n}")
    if t == "bb":
        return BOROUGHS_BY_DIGIT.get(n, f"Borough {n}")
    return f"{CAPITAL_DISTRICTS.get(t) or COUNT_ONLY_DISTRICTS.get(t, t)} {n}"


def district_url(key: str) -> str:
    """The district's page (`/d/{type}-{id}_{slug}`, the app's route('district'))."""
    t, _, n = key.partition(":")
    return f"{SITE}/d/{t}-{n}_{DISTRICT_SLUGS.get(t, t)}-{n}"


def capital_url(agency_key: str, fms_id: str) -> str:
    """The project's page: /p/{agency_key}{fms_id}, the page's own canonical id."""
    from urllib.parse import quote
    return f"{SITE}/p/{quote(agency_key + fms_id, safe='')}"


def _t_capital(target, params):
    return capital_key(target), {}


def _t_place_district(target, params):
    return place_district(target), {}


# ── a district's week in counts (§6, §6a; Phase 6) ───────────────────────────────────────────────────────────
# Busy streams (a council district: median 368 HPD violations and 51 DOB permits a week) are ONE line a week, never
# single events. Read from the district tabs' own Parquet copies (modules/opendata, `store: copy`) with the tabs' own
# filters (`where_duck`), so the line and the district page count the same rows. A stream whose copy is missing, not
# yet rebuilt with the type's filter columns, or unreadable is LEFT OUT of the line (never "0"); a week with no
# stream read writes no event. The week is the last full Monday-Sunday week that ended COUNT_LAG_DAYS or more ago:
# the City publishes a few days behind (HPD's newest inspection was 2 days old on 11-30).
COUNT_LAG_DAYS = 3
# (copy key, the count's words, its order column's range, the sub-count: (words, SQL over the copy's TEXT columns))
COUNT_STREAMS = (
    ("hpd-violations", ("HPD violation", "HPD violations"), "inspectiondate", ("class C, immediately hazardous", "\"class\" = 'C'")),
    ("dob-permits", ("DOB permit issued", "DOB permits issued"), "issued_date", None),
    ("nypd-complaints", ("NYPD complaint reported", "NYPD complaints reported"), "rpt_dt", None),
    ("311-requests", ("request to 311", "requests to 311"), "created_date", None),
    # owner, 2026-12-04: rodent inspections, evictions and restaurant inspections join the district and near lines
    ("rodent-inspections", ("rodent inspection", "rodent inspections"), "inspection_date",
     ("found rat activity", "\"result\" LIKE 'Failed for Rat Activity%'")),
    ("evictions", ("eviction carried out", "evictions carried out"), "executed_date", None),
    ("restaurant-inspections", ("restaurant inspection", "restaurant inspections"), "inspection_date", None),
)
# What one counted row of a copy is, where not every row is the thing counted: DOHMH's rodent rows include baiting,
# clean-ups and stoppages; an inspection is an Initial or Compliance visit (week of 2026-11-23: 1,018 of 1,273 rows).
# A live stream's unit is its SoQL (`opendata` `count_unit`: a restaurant inspection, not its violation rows).
COUNT_UNIT = {"rodent-inspections": "\"inspection_type\" IN ('Initial', 'Compliance')"}
# The streams a `near` follow counts within its radius (§6b: busy streams as counts): a copy that keeps each row's
# point (`opendata.DATASETS[key]["points"]`); 311, counted live by Socrata (`within_circle`); or a live stream whose
# week of points is fetched once and counted per place (evictions, restaurant inspections). NYPD's copy has no point.
# 311 is never copied (owner, 2026-12-03): a week's count is one Socrata query (modules/districtweek).
NEAR_COUNT_STREAMS = ("hpd-violations", "dob-permits", "311-requests", "rodent-inspections", "evictions",
                      "restaurant-inspections")
# A week is counted near a place only when at least this share of its copied rows carry a point: a copy written
# before it kept points (or a source that stopped geocoding) is left out, never undercounted.
NEAR_POINT_SHARE = 0.9


def count_week(today: dt.date) -> dt.date:
    """The Monday of the last full week that ended at least COUNT_LAG_DAYS before `today`."""
    end = today - dt.timedelta(days=COUNT_LAG_DAYS)
    sunday = end - dt.timedelta(days=(end.weekday() + 1) % 7)
    return sunday - dt.timedelta(days=6)


def count_bits(counts: list) -> str:
    """'312 HPD violations (48 class C, immediately hazardous), 61 DOB permits issued': [(copy key, n, sub-count)]."""
    words = {k: (w, sub) for k, w, _, sub in COUNT_STREAMS}
    bits = []
    for k, n, sub_n in counts:
        (one, many), sub = words[k]
        bits.append(f"{n:,} {one if n == 1 else many}" + (f" ({sub_n:,} {sub[0]})" if sub and sub_n is not None and n else ""))
    return ", ".join(bits)


def near_counts_event(place: str, radius: str, week: dt.date, counts: list) -> dict | None:
    """One line for the week within a `near` follow's radius (§6b): busy streams as counts. Scoped to the PLACE
    (`nearweek:<place id>`), never to a point: the point stays in the follow's params. None when nothing was read."""
    if not counts:
        return None
    return {"event": "near_counts", "scope": [f"nearweek:{place}"],
            "facts": {"week": week.isoformat(), "radius": radius,
                      "counts": {k: {"n": n, "sub": sub_n} for k, n, sub_n in counts}},
            "sentence": f"Week of {_day(week)} within {RADII.get(radius, '½ mile')}: " + count_bits(counts) + ".",
            "record_url": f"{SITE}/my/places", "source_url": "https://opendata.cityofnewyork.us/",
            "occurred_on": (week + dt.timedelta(days=6)).isoformat(),
            "dedupe": f"near_counts|{place}|{radius}|{week.isoformat()}"}


def district_counts_event(key: str, week: dt.date, counts: list) -> dict | None:
    """One line for a district's week: `counts` is [(copy key, n, sub-count or None)] for the streams that were read,
    in COUNT_STREAMS order. None when nothing was read."""
    if not counts:
        return None
    label = district_label(key)
    return {"event": "district_counts", "scope": [f"district:{key}"],
            "facts": {"district": key, "week": week.isoformat(),
                      "counts": {k: {"n": n, "sub": sub_n} for k, n, sub_n in counts}},
            "sentence": f"Week of {_day(week)} in {label}: " + count_bits(counts) + ".",
            "record_url": district_url(key), "source_url": "https://opendata.cityofnewyork.us/",
            "occurred_on": (week + dt.timedelta(days=6)).isoformat(), "dedupe": f"district_counts|{key}|{week.isoformat()}"}


# A quarterly stream's line (NYPD publishes its complaints once a quarter; the weekly line leaves out a week the copy
# has not reached): (the count's words, the sub-count's words).
QUARTER_WORDS = {"nypd-complaints": (("NYPD complaint reported", "NYPD complaints reported"), ("felony", "felonies"))}


def quarter_label(q: dt.date) -> str:
    """'July–September 2026'."""
    end = dt.date(q.year, q.month + 2, 1)
    return f"{datetext.MONTHS[q.month - 1]}–{datetext.month(end)}"


def district_quarter_event(key: str, stream: str, q: dt.date, n: int, sub_n: int | None) -> dict:
    """One line when a quarterly stream publishes a new quarter, for a district it maps: "NYPD's figures for
    July–September 2026 in Police Precinct 61: 1,204 NYPD complaints reported (310 felonies)." The event is a
    `district_counts` event (the same option: the counts), written once per district, stream and quarter."""
    (one, many), (s1, sm) = QUARTER_WORDS[stream]
    sub = f" ({sub_n:,} {s1 if sub_n == 1 else sm})" if sub_n is not None and n else ""
    nq = dt.date(q.year + (q.month == 10), (q.month + 2) % 12 + 1, 1)
    return {"event": "district_counts", "scope": [f"district:{key}"],
            "facts": {"district": key, "quarter": q.isoformat(), "counts": {stream: {"n": n, "sub": sub_n}}},
            "sentence": f"NYPD's figures for {quarter_label(q)} in {district_label(key)}: {n:,} {one if n == 1 else many}{sub}.",
            "record_url": district_url(key), "source_url": "https://opendata.cityofnewyork.us/",
            "occurred_on": (nq - dt.timedelta(days=1)).isoformat(),
            "dedupe": f"district_quarter|{key}|{stream}|{q.isoformat()}"}


def period_label(period) -> str:
    """A Dashboard reporting period, `202605`, as the reader says it: "May 2026"."""
    s = str(period or "")
    try:
        return datetext.month(dt.date(int(s[:4]), int(s[4:6]), 1))
    except ValueError:
        return s


def _short(v) -> str:
    """$41.2M, $850K: a budget line's figure in an email (each figure is one project's)."""
    v = float(v)
    if abs(v) >= 1e9:
        return f"${v / 1e9:,.2f}B"
    if abs(v) >= 1e6:
        return f"${v / 1e6:,.1f}M"
    if abs(v) >= 1e3:
        return f"${v / 1e3:,.0f}K"
    return f"${v:,.0f}"


def _phase_norm(p) -> str:
    """Phases compared without the Dashboard's parentheses or case ("(Pre-Design)" and "Pre-Design",
    "Construction procurement" and "Construction Procurement" are one phase: measured 12-02, 15 of
    the 352 phase changes between two periods were spelling only)."""
    return re.sub(r"\s+", " ", re.sub(r"[()]", "", str(p or ""))).strip().lower()


def _phase_show(p) -> str:
    return re.sub(r"[()]", "", str(p or "")).strip() or "no phase"


def _months(days: int) -> str:
    m = round(abs(days) / 30.44)
    if m >= 1:
        return f"{m} month{'s' if m != 1 else ''}"
    return f"{abs(days)} day{'s' if abs(days) != 1 else ''}"


def capital_changes(prev: dict | None, cur: dict) -> list[dict]:
    """What changed for one project between two Dashboard periods (rows of capital_project_history,
    source 'dashboard': phase, forecast_completion MM/DD/YYYY, budget_usd, spend_usd). Pure. Each
    change: {"event", "was", "now", ...}. `prev` None: new in the Dashboard."""
    if prev is None:
        return [{"event": "capital_new"}]
    out = []
    if _phase_norm(cur.get("phase")) != _phase_norm(prev.get("phase")) and _phase_norm(cur.get("phase")):
        out.append({"event": "capital_phase", "was": _phase_show(prev.get("phase")), "now": _phase_show(cur.get("phase"))})
    a, b = _mdy(prev.get("forecast_completion")), _mdy(cur.get("forecast_completion"))
    if a and b and a != b:
        out.append({"event": "capital_forecast", "was": a.isoformat(), "now": b.isoformat(), "days": (b - a).days})
    pb, cb = prev.get("budget_usd"), cur.get("budget_usd")
    if pb is not None and cb is not None and float(pb) > 0 and abs(float(cb) - float(pb)) >= BUDGET_SHARE * float(pb):
        out.append({"event": "capital_budget", "was": float(pb), "now": float(cb),
                    "pct": round((float(cb) - float(pb)) / float(pb) * 100)})
    ps, cs = prev.get("spend_usd"), cur.get("spend_usd")
    if ps is not None and cs is not None and float(cs) > float(ps):
        out.append({"event": "capital_spend", "was": float(ps), "now": float(cs)})
    return out


def capital_sentence(name: str, agency: str | None, c: dict, period: str) -> str:
    who = f" ({agency}, the City's Capital Projects Dashboard for {period_label(period)})" if agency else \
        f" (the City's Capital Projects Dashboard for {period_label(period)})"
    ev = c["event"]
    if ev == "capital_new":
        return f"{name} is new in the City's Capital Projects Dashboard for {period_label(period)}" + \
            (f" ({agency})." if agency else ".")
    if ev == "capital_phase":
        return f"{name} moved from {c['was']} to {c['now']}{who}."
    if ev == "capital_forecast":
        way = "later" if c["days"] > 0 else "earlier"
        return (f"{name}: forecast completion moved from {_day(c['was'])} to {_day(c['now'])} "
                f"({_months(c['days'])} {way}){who}.")
    if ev == "capital_budget":
        return f"{name}: budget changed from {_short(c['was'])} to {_short(c['now'])} ({c['pct']:+d}%){who}."
    if ev == "capital_spend":
        return f"{name}: spending to date rose from {_short(c['was'])} to {_short(c['now'])}{who}."
    return f"{name} changed{who}."


GRID = 0.01                          # a point's cell for `near` matching (~0.7 mi north-south, ~0.5 mi east-west)


def cell_of(lat, lng) -> str:
    """The grid cell of a point: an event with a point carries its cell in `scope` (`cell:4071|-7400`),
    so a radius follow finds candidates through the scope index and then checks the distance."""
    import math
    return f"cell:{math.floor(float(lat) / GRID)}|{math.floor(float(lng) / GRID)}"


def capital_events(projects: list, period: str) -> list[dict]:
    """One event per change per project for one Dashboard period. Each project dict: agency_key,
    fms_id, name, agency, org_id, lat, lng, districts (["cc:22", ...]), prev, cur. Scoped to the
    project (and its grid cell when it has a point); the districts and the organization hear their
    own roll-ups (capital_rollups), not these. Dedupe on project + period + change: a rerun, or the
    same period read again, writes nothing new."""
    out = []
    for p in projects:
        key = f"{p['agency_key']}|{p['fms_id']}"
        scope = [f"capital:{key}"]
        facts = {"project": key, "period": period, "districts": p.get("districts") or []}
        if p.get("lat") is not None and p.get("lng") is not None:
            scope.append(cell_of(p["lat"], p["lng"]))
            facts |= {"lat": round(float(p["lat"]), 5), "lng": round(float(p["lng"]), 5)}
        for c in capital_changes(p.get("prev"), p["cur"]):
            out.append({"event": c["event"], "scope": scope, "facts": {**facts, **{k: v for k, v in c.items() if k != "event"}},
                        "sentence": capital_sentence(p["name"], p.get("agency"), c, period),
                        "record_url": capital_url(p["agency_key"], p["fms_id"]), "source_url": CAPITAL_SOURCE,
                        "occurred_on": None, "dedupe": f"capital|{key}|{period}|{c['event']}"})
    return out


# What a district follow's options count (§4: new, phase, finishes 90+ days later, budget).
DISTRICT_LINES = (("capital_new", "new in the Dashboard", "new"),
                  ("capital_phase", "moved to a new phase", "phase"),
                  ("capital_later", "now finish 90 days or more later", "later"),
                  ("capital_budget", "had their budget change by 5% or more", "budget"))


def _district_bucket(e: dict) -> str | None:
    if e["event"] == "capital_forecast":
        return "capital_later" if e["facts"].get("days", 0) >= LATER_DAYS else None
    return e["event"] if e["event"] in ("capital_new", "capital_phase", "capital_budget") else None


def capital_rollups(events: list, period: str, orgs: dict) -> list[dict]:
    """The district and organization lines for one period, from the project events (capital_events):
    a district gets ONE line per kind of change (its options decide which it hears, so each line's
    count is exactly what it says); an organization gets one line for all of its projects
    (§5a row 13: "one roll-up per publication"). `orgs`: {project key: (org_id, org name, slug)}.
    Each line names its projects in `facts.records`. Spending is never in a roll-up."""
    label = period_label(period)
    by_dist: dict = {}
    by_org: dict = {}
    for e in events:
        if e["event"] == "capital_spend":
            continue
        rec = {"sentence": e["sentence"], "record_url": e["record_url"]}
        b = _district_bucket(e)
        if b:
            for d in e["facts"].get("districts") or []:
                if _CAP_DIST.match(d):
                    by_dist.setdefault((d, b), {})[e["facts"]["project"]] = rec
        o = orgs.get(e["facts"]["project"])
        if o and o[0]:
            by_org.setdefault(o[0], {"name": o[1], "slug": o[2], "projects": {}, "kinds": {}})
            by_org[o[0]]["projects"].setdefault(e["facts"]["project"], rec)
            if e["event"] in ("capital_new", "capital_phase", "capital_budget") or b == "capital_later" or \
                    e["event"] == "capital_forecast":
                by_org[o[0]]["kinds"].setdefault(e["event"], set()).add(e["facts"]["project"])
    out = []
    words = {k: w for k, w, _ in DISTRICT_LINES}
    for (d, b), recs in sorted(by_dist.items()):
        n = len(recs)
        what = words[b]
        noun = "project" if n == 1 else "projects"
        verb = {"capital_new": "is" if n == 1 else "are", "capital_later": "", "capital_phase": "", "capital_budget": ""}[b]
        if b == "capital_new":
            sentence = f"{district_label(d)}: {n} capital {noun} {verb} new in the City's Capital Projects Dashboard for {label}."
        elif b == "capital_later":
            sentence = f"{district_label(d)}: {n} capital {noun} now {'finishes' if n == 1 else 'finish'} 90 days or more later, in the City's {label} update."
        elif b == "capital_phase":
            sentence = f"{district_label(d)}: {n} capital {noun} moved to a new phase in the City's {label} update."
        else:
            sentence = f"{district_label(d)}: {n} capital {noun} had {'its' if n == 1 else 'their'} budget change by 5% or more in the City's {label} update."
        out.append({"event": b, "scope": [f"district:{d}"],
                    "facts": {"district": d, "period": period, "rollup": True, "count": n,
                              "records": [recs[k] for k in sorted(recs)]},
                    "sentence": sentence, "record_url": district_url(d), "source_url": CAPITAL_SOURCE,
                    "occurred_on": None, "dedupe": f"district|{d}|{period}|{b}"})
    names = {"capital_new": "new", "capital_phase": "changed phase", "capital_forecast": "moved their forecast completion",
             "capital_budget": "changed budget by 5% or more"}
    for org, o in sorted(by_org.items()):
        n = len(o["projects"])
        parts = [f"{len(o['kinds'][k])} {names[k]}" for k in ("capital_new", "capital_phase", "capital_forecast", "capital_budget")
                 if o["kinds"].get(k)]
        sentence = (f"{o['name']}: {n} of its capital project{'s' if n != 1 else ''} changed in the City's {label} update"
                    + (f" ({', '.join(parts)})." if parts else "."))
        out.append({"event": "capital_update", "scope": [f"org:{org}"],
                    "facts": {"org": org, "period": period, "rollup": True, "count": n,
                              "records": [o["projects"][k] for k in sorted(o["projects"])]},
                    "sentence": sentence, "record_url": org_url(org, o["slug"], "projects"), "source_url": CAPITAL_SOURCE,
                    "occurred_on": None, "dedupe": f"capital_update|{org}|{period}"})
    return out


# ── a building, by its lot, and near a place (§6, §6b) ───────────────────────

_BBL = re.compile(r"^[1-5][0-9]{9}$")
_BIN7 = re.compile(r"^[1-5][0-9]{6}$")
HPD_SOURCE = "https://data.cityofnewyork.us/d/wvxf-dwi5"
VACATE_SOURCE = "https://data.cityofnewyork.us/d/tb8q-a3ar"
LITIGATION_SOURCE = "https://data.cityofnewyork.us/d/59kj-x8nc"
PERMITS_SOURCE = "https://data.cityofnewyork.us/d/w9ak-ipjd"
BUILDING_NEWS_DAYS = 60     # a record first seen with a date older than this is history, never news
PERMIT_NEWS_DAYS = 45       # the DOB copy is refreshed monthly: a first permit in the last 45 days is news once
# api2's tables a building follow reads: (table, id column, date column, event). api2's DOB and ECB tables
# hold no rows (measured 2026-12-02: 0 for every lot tried, one with 457 HPD violations), so DOB comes from
# Databook's own DOB NOW copy (modules/dobpermits) instead.
BUILDING_TABLES = (("hpd_violations", "ViolationID", "InspectionDate", "hpd_violation"),
                   ("hpd_vacate_orders", "VACATE ORDER NUMBER", "VACATE EFFECTIVE DATE", "vacate_order"),
                   ("housing_litigations", "LitigationID", "CaseOpenDate", "hpd_litigation"))
HPD_CLASS = {"A": "class A (non-hazardous)", "B": "class B (hazardous)", "C": "class C (immediately hazardous)",
             "I": "class I (an order)"}
RADII = {"0.25": "¼ mile", "0.5": "½ mile", "1": "1 mile"}
DEFAULT_RADIUS = "0.5"
_PLACE_ID = re.compile(r"^[0-9]{1,12}$")
MILE_DEG_LAT = 1 / 69.0                # a mile in degrees of latitude
NEAR_PERMIT_KINDS = {"nb": "near_new_buildings", "dm": "near_demolitions"}
NEAR_CAPITAL = ("capital_new", "capital_phase", "capital_forecast", "capital_budget")


def bbl(v) -> str:
    s = re.sub(r"\.0+$", "", str(v or "").strip())
    if not _BBL.match(s):
        raise Invalid("That is not a New York City lot (BBL).")
    return s


def _t_place_building(target, params):
    """A building, by its lot's BBL (the match key: records spell an address many ways). Its BIN is
    kept only to link the building's page."""
    p = params or {}
    b = str(p.get("bin") or "").strip()
    return bbl(target), ({"bin": b} if _BIN7.match(b) and b[1:] != "000000" else {})


def _t_near(target, params):
    """Near one of the person's places: the target is the place's id; the point, radius and the
    place's name sit in `params`, private (never on a page, an event, a URL or a log; blanked on stop)."""
    t = str(target or "").strip()
    if not _PLACE_ID.match(t):
        raise Invalid("Choose one of your places.")
    p = params or {}
    try:
        lat, lng = float(p.get("lat")), float(p.get("lng"))
    except (TypeError, ValueError):
        raise Invalid("That place has no point on the map.") from None
    if not (40.47 <= lat <= 40.93 and -74.27 <= lng <= -73.68):
        raise Invalid("That place is not in New York City.")
    r = str(p.get("radius") or DEFAULT_RADIUS)
    r = {"0.50": "0.5", "1.0": "1", ".5": "0.5", ".25": "0.25"}.get(r, r)
    if r not in RADII:
        raise Invalid("Choose ¼, ½ or 1 mile.")
    name = re.sub(r"\s+", " ", str(p.get("name") or "")).strip()[:40] or "your place"
    return t, {"lat": round(lat, 5), "lng": round(lng, 5), "radius": r, "name": name}


def near_label(params: dict) -> str:
    return f"Within {RADII.get(str(params.get('radius')), '½ mile')} of {params.get('name') or 'your place'}"


def near_cells(params: dict) -> set:
    """The grid cells a radius touches (its bounding box): the follow's match keys."""
    import math
    lat, lng, r = float(params["lat"]), float(params["lng"]), float(params.get("radius") or DEFAULT_RADIUS)
    dlat = r * MILE_DEG_LAT
    dlng = dlat / math.cos(math.radians(lat))
    out = set()
    for i in range(math.floor((lat - dlat) / GRID), math.floor((lat + dlat) / GRID) + 1):
        for j in range(math.floor((lng - dlng) / GRID), math.floor((lng + dlng) / GRID) + 1):
            out.add(f"cell:{i}|{j}")
    return out


def miles_between(lat1, lng1, lat2, lng2) -> float:
    import math
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(float(lng2) - float(lng1)) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(a))


def near_option(event: dict) -> str | None:
    """The `near` option an event belongs to, or None: only QUIET streams come singly (§6b)."""
    ev, facts = event["event"], event.get("facts") or {}
    if ev in NEAR_CAPITAL and not facts.get("rollup"):
        if ev == "capital_forecast" and int(facts.get("days") or 0) < LATER_DAYS:
            return None
        return "near_capital"
    if ev == "dob_permit":
        return NEAR_PERMIT_KINDS.get(facts.get("kind"))
    return None


def near_wants(follow: dict, event: dict) -> bool:
    facts = event.get("facts") or {}
    opt, p = near_option(event), follow.get("params") or {}
    if event["event"] == "near_counts":                 # the week's counts for this place, at this radius
        return opted("near", follow.get("options") or {}, "near_counts") and \
            str(facts.get("radius")) == str(p.get("radius") or DEFAULT_RADIUS)
    if not opt or facts.get("lat") is None or facts.get("lng") is None or p.get("lat") is None:
        return False
    if not opted("near", follow.get("options") or {}, opt):
        return False
    return miles_between(p["lat"], p["lng"], facts["lat"], facts["lng"]) <= float(p.get("radius") or DEFAULT_RADIUS)


def building_url(bbl_: str, bin_: str | None) -> str:
    return f"{SITE}/building/{bin_}" if bin_ else f"{SITE}/owner/{bbl_}"


def _day_of(v) -> dt.date | None:
    s = str(v or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y%m%d"):
        try:
            return dt.datetime.strptime(s if fmt != "%Y%m%d" else s[:8], fmt).date()
        except ValueError:
            continue
    return None


def _clip(text, n: int = 160) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def building_record_event(table: str, r: dict, bbl_: str, address: str, bin_: str | None) -> dict | None:
    """One api2 record as a public event about the lot. Only the columns the building page prints;
    never an owner's or respondent's name, a phone or a contact."""
    spec = next((s for s in BUILDING_TABLES if s[0] == table), None)
    if not spec:
        return None
    _t, id_col, date_col, ev = spec
    rid = str(r.get(id_col) or "").strip()
    day = _day_of(r.get(date_col))
    if not rid or not day:
        return None
    on = datetext.date(day)
    facts = {"bbl": bbl_, "record": rid}
    if table == "hpd_violations":
        cls = str(r.get("Class") or "").strip().upper()
        ev = "hpd_violation_c" if cls == "C" else "hpd_violation"
        what = _clip(r.get("NOVDescription"))
        sentence = (f"{address}: an HPD violation, {HPD_CLASS.get(cls, 'class ' + cls if cls else 'no class given')}"
                    + (f": {what}" if what else "") + f" (inspected {on}).")
        facts |= {"class": cls}
        src = HPD_SOURCE
    elif table == "hpd_vacate_orders":
        kind = _clip(r.get("VACATE TYPE"), 40)
        why = _clip(r.get("PRIMARY VACATE REASON"), 80)
        units = r.get("NUMBER OF VACATED UNITS")
        sentence = (f"{address}: HPD issued a {kind.lower() + ' ' if kind else ''}vacate order"
                    + (f" ({why.lower()})" if why else "")
                    + (f", {units} home{'s' if str(units) != '1' else ''} vacated" if units not in (None, "", 0, "0") else "")
                    + f", effective {on}.")
        src = VACATE_SOURCE
    else:
        kind = _clip(r.get("CaseType"), 60)
        sentence = f"{address}: HPD opened a housing court case" + (f" ({kind})" if kind else "") + f" on {on}."
        src = LITIGATION_SOURCE
    return {"event": ev, "scope": [f"building:{bbl_}"], "facts": facts, "sentence": sentence,
            "record_url": building_url(bbl_, bin_), "source_url": src, "occurred_on": day.isoformat(),
            "dedupe": f"building|{bbl_}|{table}|{rid}"}


def building_events(prev: dict | None, rows: dict, bbl_: str, address: str, bin_: str | None,
                    today: dt.date) -> tuple[list, dict]:
    """(events, state) for one followed lot. `rows`: {table: api2 rows}. The state is every record id
    seen; the first look is the baseline (state only). Afterwards a record is news when its id is new
    AND its date is within BUILDING_NEWS_DAYS (api2 backfills old records). More than ROLLUP_ABOVE new
    records of one kind in one run is one line (G2)."""
    state = {t: sorted({str(r.get(c) or "").strip() for r in rows.get(t) or [] if str(r.get(c) or "").strip()})
             for t, c, _d, _e in BUILDING_TABLES if rows.get(t) is not None}
    if prev is None:
        return [], state
    out: dict = {}
    for t, c, d, _e in BUILDING_TABLES:
        if t not in state:
            state[t] = (prev or {}).get(t, [])          # a table not read this time keeps what was seen
            continue
        seen = set((prev or {}).get(t, []))
        for r in rows.get(t) or []:
            rid = str(r.get(c) or "").strip()
            day = _day_of(r.get(d))
            if not rid or rid in seen or not day or (today - day).days > BUILDING_NEWS_DAYS:
                continue
            e = building_record_event(t, r, bbl_, address, bin_)
            if e:
                out.setdefault(e["event"], []).append(e)
    events = []
    words = {"hpd_violation_c": "new class C (immediately hazardous) HPD violations",
             "hpd_violation": "new HPD violations (class A, B or I)",
             "vacate_order": "new HPD vacate orders", "hpd_litigation": "new HPD housing court cases"}
    for ev, singles in out.items():
        singles.sort(key=lambda e: (e["occurred_on"], e["dedupe"]))
        events += roll_up(singles, event=ev, scope=[f"building:{bbl_}"], key=f"{bbl_}|{today.isoformat()}", week=today,
                          sentence=f"{address}: {len(singles)} {words[ev]}.", record_url=building_url(bbl_, bin_),
                          source_url=singles[0]["source_url"], facts={"bbl": bbl_})
    return events, state


PERMIT_KIND_WORDS = {"nb": "a new building", "alt": "an alteration", "dm": "a full demolition"}


def permit_event(r: dict) -> dict | None:
    """One DOB NOW job's first permit (modules/dobpermits.jobs_sql row: job, kind, job_type, first_day,
    house_no, street_name, bbl, bin, latitude, longitude, net). Scoped to its lot and its grid cell.
    New buildings and demolitions are quiet enough for `near` (§6b); an alteration reaches only the
    lot's own followers."""
    job = str(r.get("job") or "").strip()
    kind = r.get("kind")
    day = _day_of(r.get("first_day"))
    if not job or kind not in PERMIT_KIND_WORDS or not day:
        return None
    b = re.sub(r"\.0+$", "", str(r.get("bbl") or "").strip())
    bn = re.sub(r"\.0+$", "", str(r.get("bin") or "").strip())
    bn = bn if _BIN7.match(bn) and bn[1:] != "000000" else None
    # the address as every page and map shows it (displaycase.address; owner, 2026-12-04), never str.title()'s "72Nd"
    addr = displaycase.address(" ".join(x for x in (str(r.get("house_no") or "").strip(), str(r.get("street_name") or "").strip()) if x))
    scope, facts = [], {"job": job, "kind": kind, "job_type": r.get("job_type")}
    if _BBL.match(b):
        scope.append(f"building:{b}")
        facts["bbl"] = b
    try:
        lat, lng = float(r.get("latitude")), float(r.get("longitude"))
        scope.append(cell_of(lat, lng))
        facts |= {"lat": round(lat, 5), "lng": round(lng, 5)}
    except (TypeError, ValueError):
        pass
    if not scope:
        return None
    net = r.get("net")
    homes = ""
    if kind in ("nb", "dm") and isinstance(net, (int, float)) and net:
        homes = f", {'adding' if net > 0 else 'removing'} {abs(int(net)):,} home{'s' if abs(int(net)) != 1 else ''}"
    sentence = f"DOB issued the first permit for {PERMIT_KIND_WORDS[kind]} at {addr or 'a lot'}{homes} ({datetext.date(day)}; job {job})."
    return {"event": "dob_permit", "scope": scope, "facts": facts, "sentence": sentence,
            "record_url": building_url(b, bn) if _BBL.match(b) else None, "source_url": PERMITS_SOURCE,
            "occurred_on": day.isoformat(), "dedupe": f"dob_permit|{job}"}


# ── busy streams: one line a week, not one per record (G2) ───────────────────

def week_of(day) -> dt.date:
    """The Monday of a day's week: a roll-up's period and part of its dedupe key."""
    d = day if isinstance(day, dt.date) else dt.date.fromisoformat(str(day)[:10])
    return d - dt.timedelta(days=d.weekday())


def roll_up(singles: list, *, event: str, scope: list, key: str, week, sentence: str, record_url: str,
            source_url: str | None = None, facts: dict | None = None, above: int | None = None) -> list:
    """One target's NEW single events, or ONE rolled-up event when there are more than `above`
    (ROLLUP_ABOVE: the plan's "a stream above 5 items a week per target is rolled up").
    ⚠ `singles` are only the items NOT YET WRITTEN (the caller drops those already in follow_event):
    never the whole week again, or items already sent as singles would be rolled up and sent twice.
    The roll-up keeps the same `event` name (so the follower's option decides it, like a single),
    names the records in `facts.records` (each single's sentence and record), links the page that
    lists them, and dedupes on `key` + the week: the caller makes `key` unique per batch of new
    items (e.g. target + the day they were first seen), so a later batch that week is its own line,
    never swallowed by the first one's dedupe. `sentence` is the caller's, with the count in it."""
    above = ROLLUP_ABOVE if above is None else above
    if len(singles) <= above:
        return list(singles)
    wk = week_of(week)
    return [{"event": event, "scope": list(scope),
             "facts": {**(facts or {}), "rollup": True, "count": len(singles), "week": wk.isoformat(),
                       "records": [{"sentence": e["sentence"], "record_url": e.get("record_url")} for e in singles]},
             "sentence": sentence, "record_url": record_url, "source_url": source_url,
             "occurred_on": wk.isoformat(), "dedupe": f"{event}|rollup|{key}|{wk.isoformat()}"}]


def capped(events: list, limit: int | None = None) -> tuple[list, int]:
    """The noise budget (G3): the first `limit` (MAX_LINES) of one follow's lines for one email, and
    how many more there are ("and 23 more on the page"). Every line still counts as sent."""
    limit = MAX_LINES if limit is None else limit
    return list(events[:limit]), max(0, len(events) - limit)


def as_json(v) -> str:
    return json.dumps(v, sort_keys=True, default=_iso)


INSERT_EVENT_SQL = """INSERT INTO follow_event (event, scope, facts, sentence, record_url, source_url, occurred_on, news, dedupe)
VALUES ($1, $2::text[], $3::jsonb, $4, $5, $6, $7::date, $8, $9) ON CONFLICT (dedupe) DO NOTHING RETURNING id"""


def event_args(e: dict, news: bool) -> tuple:
    return (e["event"], e["scope"], as_json(e["facts"]), e["sentence"], e.get("record_url"), e.get("source_url"),
            dt.date.fromisoformat(e["occurred_on"][:10]) if e.get("occurred_on") else None, news, e["dedupe"])


# ── a school (§6c; Phase 5) ─────────────────────────────────────────────────────────────────────────────────
#
# A `school` follow's target is its DBN (the school register's key, `school_register.dbn`). It hears its
# building's SCA work (Capital Project Schedules and Budgets, `scacapitalprojectschedules`, one row per project
# PHASE, keyed on SCA's building code) and its building's cafeteria inspections (DOHMH `dohmhinspections`,
# keyed on the lot). A campus building holds several schools: every school there hears the same event, and the
# event names them all. ⚠ SCA REPLACES its table on each load, so news is a diff against the last look
# (follow_state 'sca_building'), and a building's first look is its baseline. SCA marks an unknown value with a
# code (PNS, FTK, IEH, DOER…): only a real date or amount is compared, never a code.
# ⚠ No current source names a principal, and grades and test results are not in Databook: there are no such
# events (§6c).

_DBN = re.compile(r"^[0-9]{2}[A-Z][0-9]{3}$")
SCA_SOURCE = "https://data.cityofnewyork.us/Education/School-Construction-Authority-Capital-Project-Sche/2xh6-psuq"
CAFETERIA_SOURCE = "https://data.cityofnewyork.us/Health/School-Cafeteria-Inspections-2005-Present/5ery-qagt"
SCA_LATER_DAYS = 90                  # a planned end moving 90 days or more is news, as a district's (§4)
SCA_BUDGET_SHARE = 0.05              # a phase budget moving 5% or more
CAFETERIA_NEWS_DAYS = 60             # an inspection first seen within 60 days of its date


def dbn(target) -> str:
    t = re.sub(r"\s+", "", str(target or "")).upper()
    if not _DBN.match(t):
        raise Invalid("That is not a school's DBN (for example 02M475).")
    return t


def _t_school(target, params):
    """The DBN; params keep only the school page's address (its location code and slug), public."""
    p = params or {}
    code = str(p.get("code") or "").strip().upper()
    slug = re.sub(r"[^a-z0-9-]+", "", str(p.get("slug") or "").lower())[:80]
    return dbn(target), ({"code": code, "slug": slug} if re.match(r"^[KMXQR][0-9]{3}$", code) else {})


def sca_phase_key(r: dict) -> str:
    """One SCA phase: its building, project description, DSF number and phase name (modules/schoolfigures'
    project key plus the phase)."""
    return "|".join(str(r.get(k) or "").strip() for k in ("bldg", "description", "dsf", "phase"))


def _sca_project_key(r: dict) -> str:
    return "|".join(str(r.get(k) or "").strip() for k in ("bldg", "description", "dsf"))


def _amount(v) -> float | None:
    try:
        return float(str(v).replace(",", "").replace("$", "")) if re.match(r"^\$?[0-9][0-9,]*(\.[0-9]+)?$", str(v or "").strip()) else None
    except ValueError:
        return None


def _sca_state(r: dict) -> list:
    end = _day_of(r.get("planned_end"))
    return [str(r.get("status") or "").strip(), end.isoformat() if end else None, _amount(r.get("budget"))]


def _schools_named(schools: list) -> str:
    names = [s["name"] for s in schools if s.get("name")]
    if len(names) <= 2:
        return " and ".join(names)
    return f"{names[0]}, {names[1]} and {len(names) - 2} more {'school' if len(names) == 3 else 'schools'}"


def _school_scope(schools: list) -> tuple[list, dict]:
    scope = sorted({f"school:{s['dbn']}" for s in schools})
    facts = {}
    pt = next((s for s in schools if s.get("lat") is not None and s.get("lng") is not None), None)
    if pt:
        scope.append(cell_of(pt["lat"], pt["lng"]))
        facts = {"lat": round(float(pt["lat"]), 5), "lng": round(float(pt["lng"]), 5)}
    return scope, facts


def school_url(code: str, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-") or "school"
    return f"{SITE}/s/{code}-{slug}"


def sca_events(prev: dict | None, rows: list, bldg: str, schools: list) -> tuple[list, dict]:
    """(events, state) for one building's SCA phases. `rows` are {bldg, description, dsf, phase, status,
    planned_end, budget}; `schools` the register's schools there ({dbn, name, code, lat, lng}). The first look
    (prev None) is the baseline: no events. News: a new project; a phase started (now In-Progress) or completed
    (now Complete); a planned end moving SCA_LATER_DAYS or more; a phase budget moving SCA_BUDGET_SHARE or more."""
    state = {"phases": {sca_phase_key(r): _sca_state(r) for r in rows}}
    state["projects"] = sorted({_sca_project_key(r) for r in rows})
    if prev is None or not schools:
        return [], state
    was, known = prev.get("phases") or {}, set(prev.get("projects") or [])
    scope, facts0 = _school_scope(schools)
    who = _schools_named(schools)
    url = school_url(schools[0].get("code") or "", schools[0].get("name") or "")
    out, new_projects = [], {}
    for r in rows:
        pk = _sca_project_key(r)
        if pk not in known:
            new_projects.setdefault(pk, r)
            continue
        k = sca_phase_key(r)
        if k not in was:
            continue
        old, cur = was[k], _sca_state(r)
        what = _clip(r.get("description"), 120)
        base = {"bldg": bldg, "project": what, "phase": r.get("phase"), "dsf": r.get("dsf")} | facts0
        if old[0] != cur[0] and cur[0] in ("In-Progress", "Complete"):
            verb = "started" if cur[0] == "In-Progress" else "was completed"
            out.append({"event": "sca_phase", "scope": scope, "facts": base | {"status": cur[0]},
                        "sentence": f"{who}: the {str(r.get('phase') or 'project').lower()} phase of the SCA project "
                                    f"“{what}” {verb}.",
                        "record_url": url, "source_url": SCA_SOURCE, "occurred_on": None,
                        "dedupe": f"sca|{k}|status|{cur[0]}"})
        if old[1] and cur[1] and old[1] != cur[1]:
            days = (dt.date.fromisoformat(cur[1]) - dt.date.fromisoformat(old[1])).days
            if abs(days) >= SCA_LATER_DAYS:
                way = "later" if days > 0 else "earlier"
                out.append({"event": "sca_later", "scope": scope, "facts": base | {"days": days, "was": old[1], "now": cur[1]},
                            "sentence": f"{who}: the SCA project “{what}” ({str(r.get('phase') or '').lower()}) is now "
                                        f"planned to finish {datetext.date(cur[1])}, {abs(days)} days {way}.",
                            "record_url": url, "source_url": SCA_SOURCE, "occurred_on": None,
                            "dedupe": f"sca|{k}|end|{cur[1]}"})
        if old[2] and cur[2] and abs(cur[2] - old[2]) >= SCA_BUDGET_SHARE * old[2]:
            out.append({"event": "sca_budget", "scope": scope, "facts": base | {"was": old[2], "now": cur[2]},
                        "sentence": f"{who}: the budget of the SCA project “{what}” ({str(r.get('phase') or '').lower()}) "
                                    f"went from ${old[2]:,.0f} to ${cur[2]:,.0f}.",
                        "record_url": url, "source_url": SCA_SOURCE, "occurred_on": None,
                        "dedupe": f"sca|{k}|budget|{cur[2]:.0f}"})
    for pk, r in new_projects.items():
        what = _clip(r.get("description"), 120)
        out.append({"event": "sca_project", "scope": scope, "facts": {"bldg": bldg, "project": what, "dsf": r.get("dsf")} | facts0,
                    "sentence": f"{who}: the School Construction Authority lists a new project at the building, “{what}”.",
                    "record_url": url, "source_url": SCA_SOURCE, "occurred_on": None, "dedupe": f"sca|{pk}|new"})
    return out, state


def cafeteria_events(prev: dict | None, rows: list, bbl_: str, schools: list, today: dt.date) -> tuple[list, dict]:
    """(events, state) for one lot's cafeteria inspections: rows {date, level, code, description}, one per
    violation (a clean inspection is one row with no code). One event per inspection DAY first seen within
    CAFETERIA_NEWS_DAYS of it; the first look is the baseline. The sentence states what DOHMH recorded and
    never grades it."""
    by_day: dict = {}
    for r in rows:
        d = _day_of(r.get("date"))
        if d:
            by_day.setdefault(d, []).append(r)
    state = {"days": sorted(d.isoformat() for d in by_day)}
    if prev is None or not schools:
        return [], state
    seen = set(prev.get("days") or [])
    scope, facts0 = _school_scope(schools)
    who = _schools_named(schools)
    url = school_url(schools[0].get("code") or "", schools[0].get("name") or "")
    out = []
    for d, rs in sorted(by_day.items()):
        if d.isoformat() in seen or (today - d).days > CAFETERIA_NEWS_DAYS:
            continue
        codes = sorted({str(r.get("code") or "").strip() for r in rs if str(r.get("code") or "").strip()})
        if codes:
            first = _clip(next((r.get("description") for r in rs if str(r.get("code") or "").strip()), ""), 120)
            found = f"{len(codes)} {'violation' if len(codes) == 1 else 'violations'} recorded" + (f", including “{first}”" if first else "")
        else:
            found = "no violations recorded"
        out.append({"event": "cafeteria", "scope": scope, "facts": {"bbl": bbl_, "codes": codes} | facts0,
                    "sentence": f"{who}: the Health Department inspected the school cafeteria on {datetext.date(d)}; {found}.",
                    "record_url": url, "source_url": CAFETERIA_SOURCE, "occurred_on": d,
                    "dedupe": f"cafeteria|{bbl_}|{d.isoformat()}"})
    return out, state


TARGETS["school"] = lambda t, p: _t_school(t, p)
MATCH["school"] = lambda t: {f"school:{t}"}


# ── a facility (§6d; Phase 5) ───────────────────────────────────────────────────────────────────────────────
#
# A `facility` follow's target is its Facilities Database uid; its params, from its page, are its point and lot
# (public). It hears three things, each an option: its own record changing in FacDB (yearly; a row that leaves
# is "no longer listed", NEVER "closed"); its lot's building records (the building follow's events, except HPD's
# non-hazardous violations; a DOB permit only at its own lot); and capital work mapped within FACILITY_MILES of it
# (the near streams' capital events, by distance). Quiet by nature: a few events a year.
# Round 2 (owner 2026-12-04, item 6): and the contracts of WHO RUNS IT. A facility's FacDB `opname` resolves to a
# PASSPort supplier id only through `vendorids.SQL` (a name of exactly one supplier, never a fuzzy fold; City-run,
# optype 'Public', never: an agency is no vendor). The vendor detector watches those ids beside followed vendors and
# gives their events the scope `facility:<uid>` (build_follow_events.vendors), so the operator is resolved on every
# run, never frozen into a follow: a facility whose operator changes hears the new one. Measured 12-05: 7,104 of
# 26,374 non-public facilities resolve (26.9%), 6,175 of them with a registered contract.
FACILITY_OPERATOR_EVENTS = ("vendor_contract_new", "amount_changed")

FACILITY_MILES = 0.075               # about 120 m: the facility page's "capital projects at it"
FACDB_SOURCE = "https://data.cityofnewyork.us/City-Government/Facilities-Database/ji82-xba5"
FACILITY_FIELDS = (("facname", "its name"), ("factype", "its type"), ("opname", "who runs it"),
                   ("overagency", "the agency overseeing it"), ("capacity", "its capacity"))
_UID = re.compile(r"^[0-9A-Za-z_-]{6,64}$")


def _t_facility(target, params):
    t = str(target or "").strip()
    if not _UID.match(t):
        raise Invalid("That is not a facility.")
    p, out = params or {}, {}
    try:
        lat, lng = float(p.get("lat")), float(p.get("lng"))
        if 40.47 <= lat <= 40.93 and -74.27 <= lng <= -73.68:
            out |= {"lat": round(lat, 5), "lng": round(lng, 5)}
    except (TypeError, ValueError):
        pass
    b = re.sub(r"[^0-9]", "", str(p.get("bbl") or "").split(".")[0])
    if re.match(r"^[1-5][0-9]{9}$", b):
        out["bbl"] = b
    return t, out


def facility_keys(target: str, params: dict) -> set:
    keys = {f"facility:{target}"}
    if params.get("bbl"):
        keys.add(f"building:{params['bbl']}")
    if params.get("lat") is not None and params.get("lng") is not None:
        keys |= near_cells({"lat": params["lat"], "lng": params["lng"], "radius": FACILITY_MILES})
    return keys


def facility_wants(follow: dict, event: dict) -> bool:
    ev, facts, p = event["event"], event.get("facts") or {}, follow.get("params") or {}
    opts = follow.get("options") or {}
    if ev in ("facility_changed", "facility_unlisted"):
        return opted("facility", opts, "facility_record")
    if facts.get("vendor"):
        # the operator's contracts (scope `facility:<uid>`, from the vendor detector): new or re-amounted, never paid
        # or ending (a vendor follow's news, not the facility's)
        return ev in FACILITY_OPERATOR_EVENTS and opted("facility", opts, "facility_operator")
    if ev in OPTION_ON.get("place_building", {}) and ev != "hpd_violation":
        lot = facts.get("bbl")
        if ev == "dob_permit" and str(lot or "") != str(p.get("bbl") or "-"):
            return False                                   # a permit next door is not the facility's building
        return opted("facility", opts, "facility_building")
    if near_option(event) == "near_capital":
        if facts.get("lat") is None or p.get("lat") is None:
            return False
        return opted("facility", opts, "facility_capital") and \
            miles_between(p["lat"], p["lng"], facts["lat"], facts["lng"]) <= FACILITY_MILES
    return False


def facility_url(uid: str) -> str:
    return f"{SITE}/facility/{uid}"


def _facility_value(row: dict, k: str):
    v = row.get(k)
    if k == "capacity":
        try:
            return int(float(v)) if v not in (None, "") and float(v) > 0 else None
        except (TypeError, ValueError):
            return None
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s or None


def facility_events(prev: dict | None, row: dict | None, uid: str, label: str, today: dt.date) -> tuple[list, dict]:
    """(events, state) for one followed facility's FacDB row (None: not in the database now). The first look is
    the baseline; then each field that changed is one event, and leaving the database is one event, once."""
    if row is None:
        state = (prev or {}) | {"unlisted": True}
        if prev is None or prev.get("unlisted"):
            return [], state
        return [{"event": "facility_unlisted", "scope": [f"facility:{uid}"], "facts": {"uid": uid},
                 "sentence": f"{label}: City Planning's Facilities Database no longer lists this facility. "
                             f"That can mean it moved, closed or was dropped by one of the database's sources.",
                 "record_url": facility_url(uid), "source_url": FACDB_SOURCE, "occurred_on": None,
                 "dedupe": f"facility|{uid}|unlisted|{today.isoformat()}"}], state
    state = {k: _facility_value(row, k) for k, _ in FACILITY_FIELDS}
    if prev is None:
        return [], state
    out = []
    if prev.get("unlisted"):
        out.append({"event": "facility_changed", "scope": [f"facility:{uid}"], "facts": {"uid": uid, "field": "listed"},
                    "sentence": f"{label}: City Planning's Facilities Database lists this facility again.",
                    "record_url": facility_url(uid), "source_url": FACDB_SOURCE, "occurred_on": None,
                    "dedupe": f"facility|{uid}|listed|{today.isoformat()}"})
    for k, words in FACILITY_FIELDS:
        was, now = prev.get(k), state[k]
        if prev.get("unlisted") or was == now or now is None:
            continue
        shown = lambda v: f"{v:,}" if isinstance(v, int) else str(v).title() if str(v).isupper() else str(v)
        out.append({"event": "facility_changed", "scope": [f"facility:{uid}"], "facts": {"uid": uid, "field": k, "was": was, "now": now},
                    "sentence": f"{label}: City Planning's Facilities Database now gives {words} as {shown(now)}"
                                + (f" (it was {shown(was)})." if was is not None else "."),
                    "record_url": facility_url(uid), "source_url": FACDB_SOURCE, "occurred_on": None,
                    "dedupe": f"facility|{uid}|{k}|{now}"})
    return out, state


TARGETS["facility"] = lambda t, p: _t_facility(t, p)
MATCH["facility"] = lambda t: {f"facility:{t}"}


def facility_label(name) -> str:
    """FacDB's capitals read in title case, short all-capital words kept (PS, NYPL, DSNY); the app's twin is
    App\\Http\\Controllers\\Facility::title."""
    s = re.sub(r"\s+", " ", str(name or "")).strip()
    if not s or s != s.upper():
        return s or "Facility"
    return " ".join(w if _acronym(w) else w.capitalize() for w in s.split(" "))


FACILITY_ACRONYMS = frozenset("NYC NYPL BPL QPL NYPD FDNY DSNY NYCHA CUNY SUNY YMCA YWCA HHC DOE ACS DHS HRA DFTA PAL "
                              "PS IS MS HS JHS CBO SCA DOT DEP DCP".split())


def _acronym(w: str) -> bool:
    """A word FacDB's capitals should keep: a known acronym, two letters or fewer, or a word with no vowel (DSNY)."""
    core = re.sub(r"[^A-Z]", "", w)
    return bool(core) and (core in FACILITY_ACRONYMS or len(core) <= 2 or not re.search(r"[AEIOU]", core))


# ── the Council: a bill and a committee (§7; Phase 6) ──────────────────────────────────────────────────────
#
# Read from `council_bills` (the jehiah/nyc_legislation mirror, copied 4 times a day; modules/councilbills): each
# bill's Legistar history, one row per action. An action becomes one event (`council_*`, named for the option it
# answers), scoped to its bill and to the committee it concerns; Legistar's own action names map to the options
# below, and an action not mapped (Sent to Mayor, Received from Mayor…) is no event. Only actions dated within
# COUNCIL_NEWS_DAYS are written, so the first run never sends a bill's whole past. "Laid Over by Committee" (125 of
# ~700 actions) is offered off (§7). ⚠ The dates are Legistar's: a Council vote and the Mayor's action are their
# own lines, and a local law is named with its number (councilbills.enactment, defect 2 and 23).

COUNCIL_NEWS_DAYS = 14
COUNCIL_SOURCE = "https://legistar.council.nyc.gov/Legislation.aspx"
COUNCIL_ACTIONS = {
    "Introduced by Council": ("council_introduced", "was introduced"),
    "Referred to Comm by Council": ("council_referred", "was referred to the {committee}"),
    "Re-referred to Committee by Council": ("council_referred", "was referred again to the {committee}"),
    "Hearing Held by Committee": ("council_hearing", "had a hearing at the {body}"),
    "Hearing on P-C Item by Comm": ("council_hearing", "had a hearing at the {body}"),
    "Amendment Proposed by Comm": ("council_amended", "had an amendment proposed by the {body}"),
    "Amended by Committee": ("council_amended", "was amended by the {body}"),
    "Approved by Committee": ("council_committee_vote", "was approved by the {body}"),
    "Approved by Subcommittee": ("council_committee_vote", "was approved by the {body}"),
    "P-C Item Approved by Comm": ("council_committee_vote", "was approved by the {body}"),
    "Defeated by Committee": ("council_committee_vote", "was defeated in the {body}"),
    "Laid Over by Committee": ("council_laid_over", "was laid over by the {body}"),
    "Laid Over by Subcommittee": ("council_laid_over", "was laid over by the {body}"),
    "P-C Item Laid Over by Comm": ("council_laid_over", "was laid over by the {body}"),
    "Approved by Council": ("council_passed", "was passed by the Council"),
    "Overridden by Council": ("council_passed", "had the Mayor's veto overridden by the Council"),
    "Signed Into Law by Mayor": ("council_mayor", "was signed into law by the Mayor"),
    "Returned Unsigned by Mayor": ("council_mayor", "was returned unsigned by the Mayor"),
    "Vetoed by Mayor": ("council_mayor", "was vetoed by the Mayor"),
    "City Charter Rule Adopted": ("council_law", "became law under the City Charter rule"),
    "Filed (End of Session)": ("council_filed", "was filed at the end of the session without a vote"),
    "Withdrawn": ("council_filed", "was withdrawn"),
}
_COUNCIL_FILE = re.compile(r"^\s*int\.?\s*(?:no\.?\s*)?(\d{1,4})\s*-\s*(\d{4})(?:-[a-z])?\s*$", re.I)
_COMMITTEE = re.compile(r"^(Committee on|Subcommittee on) [A-Za-z ,'&()/.-]{2,120}$")


def council_file(target) -> str:
    """"Int 0994-2024" from "int 994-2024", "Int. No. 994-2024-A"; the year is required (a number alone names a
    bill in every session)."""
    m = _COUNCIL_FILE.match(str(target or ""))
    if not m or int(m.group(1)) <= 0:
        raise Invalid("That is not a Council bill number (for example Int 0994-2024).")
    return f"Int {int(m.group(1)):04d}-{m.group(2)}"


def _t_council_bill(target, params):
    return council_file(target), {}


def _t_council_committee(target, params):
    t = re.sub(r"\s+", " ", str(target or "")).strip()
    if not _COMMITTEE.match(t):
        raise Invalid("That is not a Council committee (for example Committee on Housing and Buildings).")
    return t, {}


def council_bill_url(file: str) -> str:
    m = re.match(r"^Int (\d{4})-(\d{4})$", file or "")
    return f"https://intro.nyc/{m.group(1)}-{m.group(2)}" if m else "https://intro.nyc"


def _ll_text(ll) -> str:
    m = re.match(r"^\s*(\d{4})/(\d{1,4})\s*$", str(ll or ""))
    return f"Local Law {int(m.group(2))} of {m.group(1)}" if m else ""


def member_key(name) -> str:
    """How a Legistar name is matched: case and runs of whitespace folded. Legistar spells some sponsors with two
    spaces ("Althea V.  Stevens", review 2026-12-05) where the person file has one: her follow heard no bills."""
    return re.sub(r"\s+", " ", str(name or "")).strip().lower()


def sponsor_slugs(sponsors, members: dict | None) -> tuple[str | None, list]:
    """(the lead sponsor's member slug, the co-sponsors' slugs) from a bill's Legistar sponsors, through `members`
    ({member_key(Legistar name): slug}, the `council_members` copy). Legistar lists the lead sponsor FIRST; a
    parenthesised "(by request of …)" / "(in conjunction with …)" is a note, never a sponsor (modules/councilbills).
    A name that is not a member's (no person file) is skipped, never guessed."""
    if not members:
        return None, []
    names = [member_key(n) for n in (sponsors or []) if str(n or "").strip() and not str(n).strip().startswith("(")]
    slugs = [members.get(n) for n in names]
    lead = slugs[0] if slugs else None
    return lead, [x for x in dict.fromkeys(slugs[1:]) if x and x != lead]


def council_events(bill: dict, today: dt.date, members: dict | None = None) -> list:
    """The events for one `council_bills` row's history actions dated within COUNCIL_NEWS_DAYS of today. With
    `members` ({lower-case Legistar name: slug}), each also carries its sponsors (`member:<slug>`, facts lead and
    cosponsors) for the `council_member` follow."""
    out, file = [], bill["file"]
    lead, co = sponsor_slugs(bill.get("sponsors"), members)
    who = ([f"member:{lead}"] if lead else []) + [f"member:{c}" for c in co]
    title = _clip(bill.get("name") or bill.get("title") or "", 110)
    # What a Council topic follow's words are matched against (topic_matches): the bill's name and its title.
    text = _clip(" ".join(x for x in (bill.get("name"), bill.get("title")) if x), TOPIC_TEXT_MAX)
    for h in bill.get("history") or []:
        d = _day_of(h.get("Date"))
        mapped = COUNCIL_ACTIONS.get(str(h.get("Action") or "").strip())
        if not d or not mapped or not (0 <= (today - d).days <= COUNCIL_NEWS_DAYS):
            continue
        ev, verb = mapped
        body = str(h.get("BodyName") or "").strip()
        committee = body if _COMMITTEE.match(body) else str(bill.get("committee") or "").strip()
        words = verb.format(body=body or "committee", committee=committee or "a committee")
        if ev == "council_law" or (ev == "council_mayor" and "signed" in verb):
            ll = _ll_text(bill.get("local_law"))
            words += f", as {ll}" if ll else ""
        scope = [f"bill:{file}"] + ([f"committee:{committee}"] if _COMMITTEE.match(committee) else []) + ["council_topics"] + who
        facts = {"file": file, "action": h.get("Action"), "body": body, "committee": committee, "text": text}
        if lead or co:
            facts |= {"lead": lead, "cosponsors": co}
        out.append({"event": ev, "scope": scope, "facts": facts,
                    "sentence": f"{file}" + (f" ({title})" if title else "") + f" {words} on {datetext.date(d)}.",
                    "record_url": council_bill_url(file), "source_url": COUNCIL_SOURCE, "occurred_on": d.isoformat(),
                    "dedupe": f"council|{file}|{d.isoformat()}|{h.get('Action')}|{body}"})
    return out


TARGETS["council_bill"] = lambda t, p: _t_council_bill(t, p)
TARGETS["council_committee"] = lambda t, p: _t_council_committee(t, p)
MATCH["council_bill"] = lambda t: {f"bill:{t}"}
MATCH["council_committee"] = lambda t: {f"committee:{t}"}


# ── a Council member (§7; owner 2026-12-04: "build the Council member follow only; hold agency heads") ─────────────
# Public records about the ROLE only: the bills a member leads (and, off by default, co-sponsors) and the hearings of the
# committees they sit on today. Target: the member's slug, the mirror's person file (`council_members`, loaded with the
# bills). A hearing names its committee's members in `facts.members` and scope `member:<slug>` (the council detector).
_MEMBER_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+){1,6}$")


def _t_council_member(target, params):
    t = str(target or "").strip().lower()
    if not _MEMBER_SLUG.match(t):
        raise Invalid("That is not a Council member (for example lincoln-restler).")
    return t, {}


def member_label(name: str) -> str:
    """A member's follow label. The Public Advocate sits in Legistar's "City Council" body and sponsors bills, and the
    mirror names them "Public Advocate Jumaane Williams": never "Council Member Public Advocate …"."""
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    return name if name.lower().startswith("public advocate") else f"Council Member {name}"


def member_wants(follow: dict, event: dict) -> bool:
    t, facts, opts, ev = follow["target"], event.get("facts") or {}, follow.get("options") or {}, event["event"]
    if ev == "council_hearing_scheduled":
        return t in (facts.get("members") or []) and opted("council_member", opts, "member_hearings")
    if ev == "council_laid_over":
        return False                       # 125 of ~700 actions; a committee follow can ask for them
    if facts.get("lead") == t:
        return opted("council_member", opts, "member_led")
    if t in (facts.get("cosponsors") or []):
        return opted("council_member", opts, "member_cosponsored")
    return False


def hearing_with_members(event: dict, by_committee: dict) -> dict:
    """A scheduled hearing event with its committee's sitting members (`facts.members`, scope `member:<slug>`)."""
    members = sorted(by_committee.get((event.get("facts") or {}).get("committee") or "", []))
    if not members:
        return event
    return {**event, "scope": list(event["scope"]) + [f"member:{m}" for m in members],
            "facts": {**event["facts"], "members": members}}


TARGETS["council_member"] = lambda t, p: _t_council_member(t, p)
MATCH["council_member"] = lambda t: {f"member:{t}"}


# ── a Council topic and a City Record search (§7; Phase 6): saved searches, the solicitations pattern ─────────────
# A `council_topic` is words matched against each bill's name and title: a new bill that matches (introduced), and
# a matching bill's later steps. Every council event carries the scope `council_topics` and the text it is matched
# on; delivery matches each follower's words (topic_matches), as a solicitations search does. A `notices` follow is
# words matched against a City Record notice's title and agency, in the followable sections only (CROL_SECTIONS;
# court notices and changes in personnel name private people and are never an event). Both follows' words are
# their identity: changing them is a new follow (routers/follows.py, WORD_SEARCH_KINDS).
TOPIC_TEXT_MAX = 600
WORD_SEARCH_KINDS = ("search", "council_topic", "notices")
# A Council topic's options: one for a new bill, one for a matching bill's later steps (laid over and referred are
# not offered: 125 of ~700 actions are "laid over", and a referral comes with the introduction).
TOPIC_EVENT_OPTION = {"council_introduced": "council_introduced", "council_hearing": "council_progress",
                      "council_amended": "council_progress", "council_committee_vote": "council_progress",
                      "council_passed": "council_progress", "council_mayor": "council_progress",
                      "council_law": "council_progress", "council_filed": "council_progress"}


def words_params(params, what: str) -> dict:
    q = re.sub(r"\s+", " ", str((params or {}).get("q") or "")).strip()[:MAX_SEARCH]
    if not _words(q):
        raise Invalid(f"Choose some words to follow in {what}.")
    return {"q": q}


def words_match(q, text) -> bool:
    """Every word of `q` starts a word of `text` (search_matches' rule), case aside."""
    have = _words(text)
    want = _words(q)
    return bool(want) and all(any(h.startswith(w) for h in have) for w in want)


def topic_label(params: dict) -> str:
    return f'Council bills: "{params.get("q", "")}"'


def notices_label(params: dict) -> str:
    return f'City Record: "{params.get("q", "")}"'


def _t_words(kind):
    def rule(target, params):
        p = words_params(params, "Council bills" if kind == "council_topic" else "City Record notices")
        return search_target({"kind": kind, **p}), p
    return rule


def topic_wants(follow: dict, event: dict) -> bool:
    key = TOPIC_EVENT_OPTION.get(event.get("event"))
    return bool(key) and opted("council_topic", follow.get("options") or {}, key) and \
        words_match((follow.get("params") or {}).get("q"), (event.get("facts") or {}).get("text"))


def notices_wants(follow: dict, event: dict) -> bool:
    ev = event.get("event")
    return ev in OPTION_ON.get("notices", {}) and opted("notices", follow.get("options") or {}, ev) and \
        words_match((follow.get("params") or {}).get("q"), (event.get("facts") or {}).get("text"))


TARGETS["council_topic"] = _t_words("council_topic")
TARGETS["notices"] = _t_words("notices")
MATCH["council_topic"] = lambda t: {"council_topics"}
MATCH["notices"] = lambda t: {"notices"}


# ── a project (docs/TASKS-PLAN.md §4; Following plan §9, Phase 4) ─────────────────────────────────────────────
# A project's updates are a follow since Phase 4: the `project` kind replaces the project "Subscribe" store.
# A post is an event the moment its admin publishes it (the app asks /restricted/follows/project-post); the
# site's decisions and questions come from the `projects` detector over the LIVE site, as the public reads it.
# ⚠ PUBLIC ONLY, FAIL CLOSED: a private project cannot be followed and writes no event; a decision or question
# is news only when the public may read it (a document whose status is anything but published, a question whose
# audience is anything but public, or one inside such a document, is not). Tasks are never events here: a task
# is as visible as its source (sitetasks.readable), which no email to a list can honour.
_PROJECT = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _t_project(target, params):
    slug = str(target or "").strip().lower()
    if not _PROJECT.match(slug):
        raise Invalid("That is not a project.")
    return slug, {}


def project_url(slug: str) -> str:
    return f"{SITE}/sites/{slug}"


def project_private(manifest: dict) -> bool:
    """Anything but read: public is private (projectsites.is_private, the same rule)."""
    return ((manifest or {}).get("project") or {}).get("read", "public") != "public"


def project_name(manifest: dict, slug: str) -> str:
    return str(((manifest or {}).get("project") or {}).get("name") or slug)


def _public_doc(d: dict) -> bool:
    return d.get("status") in (None, "", "published")


def project_public(manifest: dict) -> dict:
    """{decisions: {slug: title}, questions: {number: text}}: what the public may read, nothing else."""
    if project_private(manifest):
        return {"decisions": {}, "questions": {}}
    docs = [d for d in (manifest or {}).get("docs") or [] if isinstance(d, dict)]
    hidden = {d.get("slug") for d in docs if not _public_doc(d)}
    decisions = {str(d["slug"]): str(d.get("title") or d["slug"]) for d in docs
                 if d.get("type") == "decision" and d.get("slug") and _public_doc(d)}
    questions = {}
    for q in (manifest or {}).get("questions") or []:
        if not isinstance(q, dict) or q.get("audience") != "public" or q.get("hidden") or q.get("doc") in hidden:
            continue
        if q.get("number") is None or q.get("resolved"):
            continue
        text = re.sub(r"<[^>]+>", "", str(q.get("body") or "")).strip()
        questions[str(int(q["number"]))] = _clip(text, 140)
    return {"decisions": decisions, "questions": questions}


def project_post_event(project: str, name: str, slug: str, title: str, url: str, today: dt.date) -> dict:
    return {"event": "project_post", "scope": [f"project:{project}"],
            "facts": {"project": project, "post": slug},
            "sentence": f"{name}: new post, “{_clip(title, 140)}”.", "record_url": url, "source_url": None,
            "occurred_on": today.isoformat(), "dedupe": f"project_post|{project}|{slug}"}


# A document's text, as the "revised" check reads it: its measured figures (`<i data-figure>`, refreshed when the
# figures are) and its tags taken out, so a figure's daily refresh or a markup change is not a revision.
_FIGURE_SPAN = re.compile(r"<i data-figure=\"[^\"]*\"[^>]*>[\s\S]*?</i>")
_TAG = re.compile(r"<[^>]+>")
REVISED_EVERY_DAYS = 7           # at most one "revised" line per document a week, however often it is edited


def project_doc_hash(fragment) -> str:
    text = _TAG.sub(" ", _FIGURE_SPAN.sub("", str(fragment or "")))
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()[:16]


def project_documents(manifest: dict, fragments: dict | None) -> dict:
    """{slug: (title, text hash)} for the project's own PUBLISHED documents a public reader is served: not its About
    page, a partial, a decision or a post (each has its own event), nor anything whose status is not published."""
    if project_private(manifest):
        return {}
    out = {}
    for d in (manifest or {}).get("docs") or []:
        if not isinstance(d, dict) or not d.get("slug") or not _public_doc(d) or d.get("partial"):
            continue
        if d.get("type") in ("decision", "update") or d.get("slug") in ("start", "README") or d.get("menu") == "project":
            continue
        out[str(d["slug"])] = (str(d.get("title") or d["slug"]), project_doc_hash((fragments or {}).get(d["slug"])))
    return out


def project_site_events(prev: dict | None, manifest: dict, project: str, today: dt.date,
                        fragments: dict | None = None) -> tuple[list, dict]:
    """New public decisions, new public open questions, and new or revised public documents since the last look; the
    first look is a baseline (and so is a state written before documents were tracked: no burst of "new" for every
    document a site already had). A revised document is news at most once in REVISED_EVERY_DAYS (its dedupe)."""
    pub = project_public(manifest)
    docs = project_documents(manifest, fragments) if fragments is not None else None
    state = {"decisions": sorted(pub["decisions"]), "questions": sorted(pub["questions"], key=int)}
    if docs is not None:
        state["documents"] = {slug: h for slug, (_, h) in sorted(docs.items())}
    elif prev and "documents" in prev:
        state["documents"] = prev["documents"]
    if prev is None:
        return [], state
    name, out = project_name(manifest, project), []
    if docs is not None and "documents" in prev:
        was = prev.get("documents") or {}
        week = (today - dt.timedelta(days=today.toordinal() % REVISED_EVERY_DAYS)).isoformat()
        for slug, (title, h) in sorted(docs.items()):
            if slug not in was:
                out.append({"event": "project_document", "scope": [f"project:{project}"], "facts": {"project": project, "document": slug},
                            "sentence": f"{name}: new page, “{_clip(title, 140)}”.",
                            "record_url": f"{project_url(project)}/{slug}", "source_url": None,
                            "occurred_on": today.isoformat(), "dedupe": f"project_document|{project}|{slug}"})
            elif was[slug] != h:
                out.append({"event": "project_revised", "scope": [f"project:{project}"], "facts": {"project": project, "document": slug},
                            "sentence": f"{name}: “{_clip(title, 140)}” was revised.",
                            "record_url": f"{project_url(project)}/{slug}", "source_url": None,
                            "occurred_on": today.isoformat(), "dedupe": f"project_revised|{project}|{slug}|{week}"})
    for slug in state["decisions"]:
        if slug not in (prev.get("decisions") or []):
            out.append({"event": "project_decision", "scope": [f"project:{project}"], "facts": {"project": project, "decision": slug},
                        "sentence": f"{name}: decision published, “{_clip(pub['decisions'][slug], 140)}”.",
                        "record_url": f"{project_url(project)}/{slug}", "source_url": None,
                        "occurred_on": today.isoformat(), "dedupe": f"project_decision|{project}|{slug}"})
    for n in state["questions"]:
        if n not in (prev.get("questions") or []):
            out.append({"event": "project_question", "scope": [f"project:{project}"], "facts": {"project": project, "question": int(n)},
                        "sentence": f"{name}: new question, “{pub['questions'][n]}”.",
                        "record_url": f"{project_url(project)}/questions/{n}", "source_url": None,
                        "occurred_on": today.isoformat(), "dedupe": f"project_question|{project}|{n}"})
    return out, state


# A Member follows their project (owner, 2026-12-04: "always in your feed while you're a member"). The app makes
# that follow at every project grant (App\Identity\ProjectFollows, through /restricted/follows/project-grant with
# via=member) and asks /restricted/follows/project-leave when the person holds no grant on the project any more.
# `follow.via`: NULL, the person's own follow (or a subscription's), never ended by a grant; VIA_MEMBER, made by
# membership and stopped when it ends; VIA_LEFT, a membership follow whose membership ended (kept stopped, so the
# person's own stop of it while a Member is honoured until then, and a later grant makes a new one).
# A private project is still never followed (PUBLIC ONLY above): its Members get no follow and no error.
VIA_MEMBER = "member"
VIA_LEFT = "left"
VIAS = (VIA_MEMBER,)
# Ends a person's membership follows of one project: the live ones are stopped (their address goes, as every
# stop's does) and every membership row of theirs for it becomes `left`. Returns how many were live.
PROJECT_LEAVE_SQL = (
    "WITH m AS (SELECT id, unsubscribed_at IS NULL AS live FROM follow WHERE person_id = $1 AND kind = 'project' "
    "AND target = $2 AND via = 'member' FOR UPDATE), "
    "u AS (UPDATE follow f SET via = 'left', unsubscribed_at = coalesce(f.unsubscribed_at, now()), email = '', "
    "email_hash = '', ip_hash = '', params = '{}'::jsonb FROM m WHERE f.id = m.id RETURNING m.live) "
    "SELECT count(*) FILTER (WHERE live) FROM u")
# A membership follow is never made over the person's own stop (review 2026-12-04, H1). A stop forgets the address
# (email_hash ''), so a stopped row is known only by its person_id; a stop by address alone before the person had an
# account is the app's to see (its `email_subscription` row, App\Identity\ProjectFollows). Two answers:
#   'project': any stopped follow of THIS project by them (a subscription they stopped, a membership follow they
#              stopped, an old Stop all), except a membership follow whose membership ended (`left`);
#   'all':     Stop all, which the store records only as every follow of theirs stopped (STOP_ALL_SQL, then
#              PURGE_READER_SQL): they have a stopped follow and no live one. Following anything again lifts it.
KEPT_STOP_SQL = (
    "SELECT CASE WHEN EXISTS (SELECT 1 FROM follow WHERE person_id = $1 AND kind = 'project' AND target = $2 "
    "AND unsubscribed_at IS NOT NULL AND via IS DISTINCT FROM 'left') THEN 'project' "
    "WHEN EXISTS (SELECT 1 FROM follow WHERE person_id = $1 AND unsubscribed_at IS NOT NULL AND via IS DISTINCT FROM 'left') "
    "AND NOT EXISTS (SELECT 1 FROM follow WHERE (person_id = $1 OR (email_hash = $3 AND email_hash <> '')) "
    "AND unsubscribed_at IS NULL) THEN 'all' END")
# The live membership follows (the backfill's leave side): person and project only, never an address.
MEMBER_FOLLOWS_SQL = ("SELECT DISTINCT target AS project, person_id FROM follow WHERE kind = 'project' AND via = 'member' "
                      "AND unsubscribed_at IS NULL AND person_id IS NOT NULL ORDER BY target, person_id")
TARGETS["project"] = lambda t, p: _t_project(t, p)
MATCH["project"] = lambda t: {f"project:{t}"}

# A project site's news (modules/projectfeed, docs/PROJECT-NEWS-PLAN.md): its read and the digest's tags. The read:
# the window by when Databook saw an event, news only (a detector's first-run baseline is the state it found, never
# news), by its scope keys (the GIN index) or, for a wildcard subject, its event names (the created_at index): two
# reads, not one OR, so neither defeats the other's index. Newest first; projectfeed fills in its cap.
_NEWS_COLS = "id, event, scope, facts, sentence, record_url, source_url, occurred_on, created_at"
PROJECT_NEWS_SQL = (f"SELECT {_NEWS_COLS} FROM (\n"
                    f"  SELECT {_NEWS_COLS} FROM follow_event WHERE news AND created_at > now() - make_interval(days => $3) "
                    f"AND scope && $1::text[]\n  UNION\n"
                    f"  SELECT {_NEWS_COLS} FROM follow_event WHERE news AND created_at > now() - make_interval(days => $3) "
                    f"AND event = ANY($2::text[])\n) e ORDER BY created_at DESC, id DESC LIMIT {{READ_CAP}}")
PROJECT_TAGGED_SQL = ("SELECT id FROM follow_event WHERE scope && ARRAY[$1]::text[] "
                      "AND created_at > now() - make_interval(days => $2) AND NOT (event = ANY($3::text[]))")
PROJECT_TAG_SQL = "UPDATE follow_event SET scope = array_append(scope, $1) WHERE id = ANY($2::bigint[]) AND NOT (scope && ARRAY[$1]::text[])"
PROJECT_UNTAG_SQL = "UPDATE follow_event SET scope = array_remove(scope, $1) WHERE id = ANY($2::bigint[]) AND NOT (event = ANY($3::text[]))"

