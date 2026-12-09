"""Ask Databook's gate, quota and private answers (docs/ASK-DATABOOK-PLAN.md, PR 2).

The chat service (agent/, container `agent`) holds no DB credential and no
sign-in: the api does both, through two kinds of caller.

As the signed-in PERSON (Laravel's adminReq: machine key + X-Databook-User):
  GET  /ask/quota                    what this person may ask today
  POST /ask/ticket                   a one-time ticket for ONE question (2 minutes)
  GET  /ask/answers/{id}             one of their own answers (or a public one)
  POST /ask/answers/{id}/publish     make one of their own answers public
  POST /ask/forget                   delete their own Ask history (private answers)
  GET  /ask/conversations            their saved conversations, newest first (?archived=1: the archived ones)
  GET  /ask/conversations/{id}       one of them: what they saw, turn by turn
  POST /ask/conversations/{id}/rename   rename one (its title)
  POST /ask/conversations/{id}/archive|unarchive   take one out of the list, or back
  POST /ask/conversations/{id}/move  file one under a project, or none (a "moved" line in it)
  POST /ask/conversations/{id}/delete   delete one (and its private answers)

As an ADMIN (the same gate, grant `admin`):
  POST /ask/people/{id}/forget       that person's Ask records, before the account goes
  GET  /ask/model-grants             who may choose Gemini in the chat (/admin/people)
  POST /ask/people/{id}/models/{model}/grant|revoke

As ANYONE, through Laravel (the machine key; a person's token only when signed in),
the FRONT-END chat (docs/SITE-SHELL-AND-CHAT-PLAN.md §3 A1; ASK_PUBLIC, off by default):
  POST /ask/public/quota             what this device (or signed-in person) may ask today
  POST /ask/public/ticket            a one-time PUBLIC ticket: one question, no conversation,
                                     the default model; Turnstile + a device and an IP cap when
                                     signed out, the person's own public cap when signed in

As the chat service (X-Ask-Agent-Key, ASK_AGENT_KEY, accepted here and nowhere else):
  POST /ask/redeem                   ticket → person; debits today's quota atomically;
                                     for a follow-up, hands back that person's conversation
  POST /ask/settle                   files the answer (PRIVATE) and its cost, or refunds;
                                     saves the turn to the conversation
  POST /ask/project-tool             a project chat's read of its project site, as the
                                     charge's person (site_connector.read_tool)

Conversations (phase B, owner 2026-10-06: kept until the person deletes them).
The chat service holds no DB, so the api keeps each conversation: what the
reader saw (`transcript`) and the model's own history (`history`, so a
follow-up can continue it after a restart or days later). ⚠ A conversation
is only ever handed to the person whose TICKET asks for it: redeem joins the
ticket's person, so the service can never be told whose conversation to load.

Owner decisions (2026-10-05): $10/day for the whole site; answers private by
default. 2026-10-11: questions per day by tier, and the model chosen per conversation
(DeepSeek V4 Flash by default; Gemini 3.8 Flash for granted people). 2026-11-23
(docs/ACCESS-MODEL-PLAN.md D3): who may ask is the `ai` grant an admin makes (or admin);
two tiers, ai 200 a day and admin no daily cap. ASK_ROLE is retired.

⚠ A ticket is only ever stored as its SHA-256: the token itself lives for one
request in the browser and one header to the service.
⚠ The day is New York's (America/New_York): the cap resets at local midnight.
⚠ The ceiling is checked before the debit, so concurrent questions can overshoot
it by at most a few answers' cost (Phase 0: max $0.05 each). That is the cost of
not serialising every question on one row; each provider key's own console cap
(Gemini's, OpenRouter's: set by the owner) is the hard stop behind it.
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from typing import List, Literal, Optional
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from modules import apikey
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync
from routers import answers
from routers.org_admin import gate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ask", tags=["Ask Databook"])

KEY_ENV = "ASK_AGENT_KEY"
NY = ZoneInfo("America/New_York")
TICKET_TTL_S = 120


# Questions a day by TIER (owner, 2026-10-11: ten times the old flat 20). The tier
# comes from the person's grants (tier()); each value is env-overridable, and
# "unlimited" means no daily cap. The site's daily ceiling (ASK_DAILY_CEILING_USD)
# still applies to everyone, admins included.
TIERS = ("ai", "admin")
TIER_DEFAULTS = {"ai": "200", "admin": "unlimited"}
TIER_ENV = {t: f"ASK_DAILY_QUESTIONS_{t.upper()}" for t in TIERS}


def tier(person) -> str:
    """admin (a site admin), else ai (modules/access)."""
    return "admin" if person.may("admin") else "ai"


def may_ask(person) -> bool:
    """The `ai` level (D3): an `ai` grant, or admin. modules/access decides."""
    return person is not None and person.may("ai")


def daily_questions(tier_name: str = "ai") -> Optional[int]:
    """Questions a day for a tier; None = no daily cap. A value that is neither a
    whole number nor "unlimited" fails closed to the volunteer default, never open."""
    name = tier_name if tier_name in TIERS else "ai"
    raw = os.environ.get(TIER_ENV[name], TIER_DEFAULTS[name]).strip().lower()
    if raw == "unlimited":
        return None
    try:
        return max(0, int(raw))
    except ValueError:
        logger.error("ask: %s=%r is not a number or 'unlimited'; using the ai default", TIER_ENV[name], raw)
        return int(TIER_DEFAULTS["ai"])


def _quota_message(cap: Optional[int]) -> str:
    return f"You have asked {cap} questions today. You can ask more tomorrow."


# ── models (owner, 2026-10-11) ──────────────────────────────────────────────
# "default" is what the chat service runs for everyone (its ASK_PROVIDER/ASK_MODEL:
# DeepSeek V4 Flash through OpenRouter since 2026-10-11). "gemini" is Gemini 3.8
# Flash: granted person by person on /admin/people (ask_model_grant), always open to
# admins. The choice is fixed per conversation (ask_conversation.model). The api
# decides who may use which; the chat service refuses anything else.
DEFAULT_MODEL = "default"
GRANTABLE = ("gemini",)
MODELS = (DEFAULT_MODEL,) + GRANTABLE
MODEL_LABELS = {"default": "DeepSeek V4 Flash", "gemini": "Gemini 3.8 Flash"}
# A conversation saved before models were chosen (model NULL) was written by Gemini.
# It continues on Gemini if the person may use it (its history is kept), else on the
# default model (the chat service starts the model afresh; the transcript stays).
LEGACY_CONVERSATION_MODEL = "gemini"


def model_label(key: str) -> str:
    if key == DEFAULT_MODEL:
        return os.environ.get("ASK_DEFAULT_MODEL_LABEL", MODEL_LABELS[DEFAULT_MODEL])
    return MODEL_LABELS.get(key, key)


def models_payload(keys) -> list:
    return [{"key": k, "label": model_label(k), "default": k == DEFAULT_MODEL} for k in keys]


async def granted_models(person) -> list:
    """The models this person may choose, the default first."""
    if tier(person) == "admin":
        return list(MODELS)
    rows = await PostgresModelAsync.select_safe(
        "SELECT model FROM ask_model_grant WHERE person_id = $1", [person.id])
    granted = {r["model"] for r in rows}
    return [DEFAULT_MODEL] + [m for m in GRANTABLE if m in granted]


def daily_ceiling_usd() -> float:
    return float(os.environ.get("ASK_DAILY_CEILING_USD", "10"))



def today() -> datetime.date:
    return datetime.datetime.now(NY).date()


def ticket_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


DDL = """
CREATE TABLE IF NOT EXISTS ask_ticket (
    id          BIGSERIAL PRIMARY KEY,
    token_hash  CHAR(64) NOT NULL UNIQUE,
    person_id   BIGINT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL,
    redeemed_at TIMESTAMPTZ,
    day         DATE,
    settled_at  TIMESTAMPTZ,
    outcome     TEXT,
    cost_usd    NUMERIC(10, 6)
);
CREATE TABLE IF NOT EXISTS ask_usage (
    person_id  BIGINT NOT NULL,
    day        DATE NOT NULL,
    questions  INT NOT NULL DEFAULT 0,
    cost_usd   NUMERIC(12, 6) NOT NULL DEFAULT 0,
    PRIMARY KEY (person_id, day)
);
CREATE INDEX IF NOT EXISTS ask_usage_day ON ask_usage (day);
CREATE TABLE IF NOT EXISTS ask_conversation (
    id          TEXT PRIMARY KEY,          -- the chat service's conversation id
    person_id   BIGINT NOT NULL,
    title       TEXT NOT NULL,             -- the first question
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    turns       INT NOT NULL DEFAULT 0,
    transcript  JSONB NOT NULL DEFAULT '[]'::jsonb,   -- what the reader saw, one entry per turn
    history     JSONB                                -- the model's contents (follow-ups)
);
CREATE INDEX IF NOT EXISTS ask_conversation_person ON ask_conversation (person_id, updated_at DESC);
-- Per-tier quotas and chosen models (2026-10-11). A ticket carries what was true of
-- its person when it was issued (two minutes before redeem): their daily cap
-- (`unlimited` = none) and the models they may use. A ticket issued before these
-- columns existed reads as the volunteer cap and the default model only.
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS daily_cap INT;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS unlimited BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS models TEXT[];
ALTER TABLE ask_conversation ADD COLUMN IF NOT EXISTS model TEXT;   -- NULL: saved before models were chosen
-- The front-end chat (2026-10-20, plan §3 A1). A ticket has a MODE: `workspace` (/ask,
-- a signed-in person's conversation) or `public` (one question, no conversation).
-- A public ticket's `subject` is what it is counted against (`person:<id>` signed in,
-- `device:<hmac>` signed out) and `ip_subject` the signed-out reader's IP (`ip:<hmac>`).
-- person_id is NULL for a signed-out reader.
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'workspace';
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS subject TEXT;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS ip_subject TEXT;
ALTER TABLE ask_ticket ALTER COLUMN person_id DROP NOT NULL;
CREATE TABLE IF NOT EXISTS ask_public_usage (
    subject    TEXT NOT NULL,
    day        DATE NOT NULL,
    questions  INT NOT NULL DEFAULT 0,
    cost_usd   NUMERIC(12, 6) NOT NULL DEFAULT 0,
    PRIMARY KEY (subject, day)
);
CREATE INDEX IF NOT EXISTS ask_public_usage_day ON ask_public_usage (day);
-- The chat list (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D, owner 2026-10-21): an ARCHIVED
-- conversation leaves the list but is kept (archived_at), unlike a deleted one. A
-- ticket keeps the lookups its answer used (tools): content-free, so it says how the
-- chat is used without keeping what anyone asked; deleting a conversation leaves it.
ALTER TABLE ask_conversation ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS tools TEXT[];
-- Project chats (plan §8 F): the project a chat is about (a project site's slug), on the
-- conversation and on each of its tickets; NULL = No project, a normal chat.
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS project TEXT;
ALTER TABLE ask_conversation ADD COLUMN IF NOT EXISTS project TEXT;
-- Web search (docs/CHAT-WEB-SEARCH-PLAN.md W1): whether the ticket's person may search the
-- web (ask.may_search_web, when the ticket was issued).
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS web BOOLEAN NOT NULL DEFAULT false;
-- Where a turn's time went (design study 2026-11-20, step 1): content-free numbers and
-- tool names only, kept by clean_timings; never a question, an argument or a reply.
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS timings JSONB;
CREATE TABLE IF NOT EXISTS ask_model_grant (
    person_id   BIGINT NOT NULL,
    model       TEXT NOT NULL,
    granted_by  BIGINT NOT NULL,
    granted_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (person_id, model)
);
-- Failed turns a day, counted for the refund cap (FAILED_TODAY_SQL).
CREATE INDEX IF NOT EXISTS ask_ticket_failed_day ON ask_ticket (day) WHERE outcome = 'failed';
-- A settle that fails part-way is finished by its retry (review 2026-11-20 M14): SETTLE_SQL
-- marks it open, each step records itself (the cost counted, the answer filed), and the
-- last closes it. Rows settled before these columns existed read as finished.
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS settle_open BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS uncounted BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS refunded BOOLEAN;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS record_id BIGINT;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS filing_at TIMESTAMPTZ;
-- The artifact chat (design study 2026-11-21, B2a): a ticket for a change to one of the
-- person's saved artifacts names it, and the artifact's own thread is a conversation that
-- names it back. Such a thread is never listed among Chats and never continued by them.
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS artifact TEXT;
ALTER TABLE ask_conversation ADD COLUMN IF NOT EXISTS artifact_id TEXT;
-- The one-chat view (docs/ONE-CHAT-PLAN.md S0): a ticket from it names no chat. "stream":
-- redeem picks the person's latest Databook topic (TOPIC_HOUR_S); "fresh": a new topic.
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS topic_mode TEXT;
-- Basic or Advanced AI view, chosen in Account (owner, decision 2). No row: VIEW_DEFAULT.
CREATE TABLE IF NOT EXISTS ask_view (
    person_id  BIGINT PRIMARY KEY,
    view       TEXT NOT NULL CHECK (view IN ('basic', 'advanced')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- AI helpers (docs/AI-HELPERS-PLAN.md §3): a ticket of mode 'helper' names its helper, the
-- reader's optional fields and the run it refines (routers/helpers.py; its runs are helper_run).
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS helper TEXT;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS helper_input JSONB;
ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS helper_refine BIGINT;
"""
CONVERSATION_ID = r"^[A-Za-z0-9_-]{8,64}$"
TITLE_CHARS = 120
_ensured = False

# ⚠ Private: people's chats, tickets, spending and model grants. Prod's default privileges
# give the open MCP's read-only role SELECT on every new table, so _ensure REVOKEs these
# from it and CHECKS it took, as every private store does (modules/pagereports.py). The
# MCP reads none of them (test_ask_private_tables).
MCP_ROLE = "databook_mcp"
PRIVATE_TABLES = ("ask_ticket", "ask_usage", "ask_conversation", "ask_public_usage", "ask_model_grant", "ask_view")
REVOKE_SQL = (f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{MCP_ROLE}') THEN "
              f"REVOKE ALL ON {', '.join(PRIVATE_TABLES)} FROM {MCP_ROLE}; END IF; END $$")
STILL_READABLE_SQL = ("SELECT t FROM unnest($1::text[]) AS t WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $2) "
                      "AND has_table_privilege($2, t, 'SELECT')")


async def _ensure():
    global _ensured
    if not _ensured:
        await PostgresModelAsync.execute(DDL)
        await PostgresModelAsync.execute(REVOKE_SQL)
        left = await PostgresModelAsync.select_safe(STILL_READABLE_SQL, [list(PRIVATE_TABLES), MCP_ROLE])
        if left:
            raise RuntimeError(f"{MCP_ROLE} can still read {[r['t'] for r in left]}")
        # Re-review 2026-11-23 C4: the api is ONE process, so a filing claim held when it starts
        # belongs to a settle that died with the last one; release it for the chat service's retry.
        await PostgresModelAsync.execute(RELEASE_DEAD_CLAIMS_SQL)
        _ensured = True


# ── who is asking ───────────────────────────────────────────────────────────

async def _person(request: Request, role: str = "person"):
    """The verified person, or a 403: this router has no legacy, person-less path."""
    _, person = await gate(request, role)
    if person is None:
        raise HTTPException(status_code=403, detail="this needs a signed-in person")
    return person


def _agent(key: Optional[str]):
    if not apikey.ok(key, None, os.environ.get(KEY_ENV, "")):
        raise HTTPException(status_code=401, detail="ask agent key required")


# ── quota ───────────────────────────────────────────────────────────────────

# The site's ONE daily ceiling counts the Workspace chat and the front-end chat together.
SPENT_TODAY_SQL = """
SELECT (coalesce((SELECT sum(cost_usd) FROM ask_usage WHERE day = $1), 0)
      + coalesce((SELECT sum(cost_usd) FROM ask_public_usage WHERE day = $1), 0))::float8 AS spent
"""


async def _spent_today(day) -> float:
    rows = await PostgresModelAsync.select_safe(SPENT_TODAY_SQL, [day])
    return float(rows[0]["spent"]) if rows else 0.0


async def _used(person_id: int, day) -> int:
    rows = await PostgresModelAsync.select_safe(
        "SELECT questions FROM ask_usage WHERE person_id = $1 AND day = $2", [person_id, day])
    return int(rows[0]["questions"]) if rows else 0


_ceiling_logged: set = set()


def _ceiling_hit(day, spent):
    """An ERROR (a Sentry event) once per day, then quiet: the plan's alert."""
    if day not in _ceiling_logged:
        _ceiling_logged.add(day)
        logger.error("ask: daily ceiling reached: $%.2f spent of $%.2f on %s", spent, daily_ceiling_usd(), day)


async def _status(person) -> dict:
    """Today's quota for this person's tier. `questions_left` and `daily_questions`
    are None when the tier has no daily cap (`unlimited`)."""
    day = today()
    spent = await _spent_today(day)
    t = tier(person)
    cap = daily_questions(t)
    left = None if cap is None else max(0, cap - await _used(person.id, day))
    return {"questions_left": left, "daily_questions": cap, "unlimited": cap is None, "tier": t,
            "ceiling_reached": spent >= daily_ceiling_usd()}


# ── project chats (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F) ───────────────────
# A chat can be about one project site the person belongs to: it reads that site first
# (the connector's read-only tools, as the person). Rolled out by ASK_PROJECT_CHATS:
# off | admin (the owner first; the default until the project eval questions exist) | on.
PROJECT_ROLLOUTS = ("off", "admin", "on")
PROJECT_LOOKUPS = 10      # a project chat's lookup budget (plan §9 Q8, proposed)
LIVE_SITES_SQL = """
SELECT l.project, v.manifest -> 'project' AS project_block
FROM project_site_live l JOIN project_site_version v ON v.id = l.version_id ORDER BY l.project
"""


def project_rollout() -> str:
    r = os.environ.get("ASK_PROJECT_CHATS", "admin").strip().lower()
    return r if r in PROJECT_ROLLOUTS else "off"


async def _live_sites() -> list:
    """[(slug, name)] of every project with a live site, private ones included."""
    from routers import project_sites as psr
    conn = await psr._conn()
    try:
        rows = await conn.fetch(LIVE_SITES_SQL)
    finally:
        await conn.close()
    out = []
    for r in rows:
        block = _json(r["project_block"]) or {}
        out.append((r["project"], block.get("name") or r["project"]))
    return out


async def chat_projects(person) -> list:
    """The projects this person may start a chat about: a live site they are a MEMBER of
    (projectsites.project_access: admins, or a grant scoped project:<slug>). [] when the
    rollout does not reach them. ⚠ The one owner of this list: the picker (quota), the
    ticket and Move all check against it."""
    rollout = project_rollout()
    if rollout == "off" or (rollout == "admin" and tier(person) != "admin"):
        return []
    try:
        from modules import projectsites as ps
    except ImportError:                                  # pragma: no cover
        import projectsites as ps
    try:
        sites = await _live_sites()
    except Exception as e:  # noqa: BLE001 - the chat still works without projects
        logger.warning("ask: project sites unreadable: %s", type(e).__name__)
        return []
    return [{"slug": slug, "name": name} for slug, name in sites if ps.project_access(person, slug)["member"]]


def project_chat_readable(person, project: Optional[str]) -> bool:
    """Whether this person may still read and continue a chat filed under `project`
    (docs/ONE-CHAT-PLAN.md S0a): only while they are a MEMBER of it. A project chat holds
    what its lookups read, members-only documents and questions included (on a public site
    too), so leaving the project closes the chat: its list entry, its page, a follow-up
    (which would hand its stored history to the model again), its answers and Move. A chat
    with no project is always its person's. Membership only, never the rollout switch:
    turning ASK_PROJECT_CHATS down stops NEW project chats and hides nothing."""
    if not project:
        return True
    if person is None:
        return False
    try:
        from modules import projectsites as ps
    except ImportError:                                  # pragma: no cover
        import projectsites as ps
    return bool(ps.project_access(person, project)["member"])


def project_chat_scope(person) -> tuple:
    """project_chat_readable for a LIST query: (every, slugs), so the SQL keeps exactly the
    rows it would (`project IS NULL OR every OR project = ANY(slugs)`) and a LIMIT counts
    only readable rows. every: an admin (a member everywhere). The slugs come from
    projectsites.member_projects and each is checked again with project_access, the same
    rule as project_chat_readable (test_project_chats.py runs both over the access cases)."""
    if person is None:
        return (False, [])
    try:
        from modules import projectsites as ps
    except ImportError:                                  # pragma: no cover
        import projectsites as ps
    every, slugs = ps.member_projects(person)
    return (bool(every), [s for s in slugs if ps.project_access(person, s)["member"]])


CONVERSATION_PROJECT_SQL = "SELECT project FROM ask_conversation WHERE id = $1 AND person_id = $2"


async def _conversation_project(conversation_id: Optional[str], person_id: int) -> Optional[str]:
    """The project one of this person's conversations is filed under (None: none, or no
    such conversation, which the caller's own query then reports as missing)."""
    if not conversation_id:
        return None
    rows = await PostgresModelAsync.select_safe(CONVERSATION_PROJECT_SQL, [conversation_id, person_id])
    return rows[0].get("project") if rows else None


async def _person_by_id(person_id: int):
    try:
        from modules import useridentity
    except ImportError:                                  # pragma: no cover
        import useridentity
    return await useridentity.person_by_id(person_id)


# ── web search (docs/CHAT-WEB-SEARCH-PLAN.md W1) ────────────────────────────
# The chat may search the web through Exa (agent/web_tools.py). Rolled out by ASK_WEB_SEARCH:
# off | admin (the default: admins first, owner 2026-10-27) | pro (everyone holding Pro).
# An unknown value fails closed to off. Its own budget, beside the City lookups.
WEB_ROLLOUTS = ("off", "admin", "ai", "pro")
WEB_LOOKUPS = 5           # web searches and page reads a question may make (plan §2)


def web_rollout() -> str:
    r = os.environ.get("ASK_WEB_SEARCH", "admin").strip().lower()
    return r if r in WEB_ROLLOUTS else "off"


def may_search_web(person) -> bool:
    rollout = web_rollout()
    if rollout == "admin":
        return tier(person) == "admin"
    # "ai" (D4: Pro is parked): everyone who may ask. "pro" is its old name, which meant
    # every approved person through the retired implied-Pro rule.
    if rollout in ("ai", "pro"):
        return may_ask(person)
    return False


async def _project_name(slug: Optional[str]) -> Optional[str]:
    if not slug:
        return None
    try:
        return dict(await _live_sites()).get(slug, slug)
    except Exception:  # noqa: BLE001
        return slug


@router.get("/quota", summary="What the signed-in person may ask today, and with which models")
async def quota(request: Request):
    person = await _person(request)
    await _ensure()
    allowed = may_ask(person)
    if not allowed:
        return {"allowed": False, "questions_left": 0, "daily_questions": daily_questions(tier(person)),
                "unlimited": False, "tier": tier(person), "ceiling_reached": False,
                "models": models_payload([DEFAULT_MODEL])}
    return {"allowed": True, **(await _status(person)), "models": models_payload(await granted_models(person)),
            "projects": await chat_projects(person), "web": may_search_web(person)}


def _refuse(code: str, message: str, status: int = 429):
    return JSONResponse({"code": code, "detail": message}, status_code=status)


class TicketIn(BaseModel):
    # A NEW chat's project (a follow-up continues on its conversation's own, whatever this says).
    project: Optional[str] = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    # A change to one of the person's own saved artifacts (B2a): its turn runs on the
    # artifact engine, chosen by the charge, never by the request to the chat service.
    artifact: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{16}$")
    # The one-chat view (S0): the question names no chat; redeem picks the topic (TOPIC_MODES).
    # `fresh`: the person pressed "Start fresh", so a new topic whatever the clock says.
    stream: bool = False
    fresh: bool = False


# S0's topic rule (owner, decision 4): within TOPIC_HOUR_S of the latest topic's last question,
# the same topic; after it, the chat service's one cheap check decides (agent/topic.py).
TOPIC_MODES = ("stream", "fresh")
TOPIC_HOUR_S = 3600
# The latest Databook topic: no project, not an artifact's thread, not archived. Its last
# exchange is what the check reads (a "moved" line is not an exchange).
LATEST_TOPIC_SQL = """
SELECT c.id, c.title, c.model, extract(epoch FROM now() - c.updated_at)::float8 AS idle_s,
       (SELECT e FROM jsonb_array_elements(c.transcript) WITH ORDINALITY AS x(e, n)
        WHERE e ? 'question' ORDER BY n DESC LIMIT 1) AS last
FROM ask_conversation c
WHERE c.person_id = $1 AND c.project IS NULL AND c.artifact_id IS NULL AND c.archived_at IS NULL
ORDER BY c.updated_at DESC LIMIT 1
"""
TOPIC_CHECK_ANSWER_CHARS = 600


def topic_check(row) -> dict:
    """What the chat service's check is sent: the topic's title and its last exchange, cut."""
    last = _json(row.get("last")) or {}
    return {"title": str(row.get("title") or "")[:TITLE_CHARS],
            "question": str(last.get("question") or "")[:1000],
            "answer": str(last.get("answer") or "")[:TOPIC_CHECK_ANSWER_CHARS]}


@router.post("/ticket", summary="A one-time ticket for one question (signed-in person)")
async def ticket(request: Request, body: Optional[TicketIn] = None):
    person = await _person(request)
    if not may_ask(person):
        raise HTTPException(status_code=403, detail="Ask Databook is not open to this account yet")
    await _ensure()
    st = await _status(person)
    if st["ceiling_reached"]:
        _ceiling_hit(today(), await _spent_today(today()))
        return _refuse("ceiling_reached", "Ask Databook has reached today's limit. It opens again tomorrow.")
    if st["questions_left"] is not None and st["questions_left"] <= 0:
        return _refuse("quota_exhausted", _quota_message(st["daily_questions"]))
    models = await granted_models(person)
    project = body.project if body else None
    artifact = body.artifact if body else None
    if artifact:
        from routers import ask_artifacts
        if project:
            return _refuse("artifact_not_allowed", "An artifact's chat belongs to no project.", 422)
        if not await ask_artifacts.editable_by_chat(person.id, artifact):
            # Someone else's, gone, or not a table (documents come with step B4): one answer.
            return _refuse("artifact_not_allowed", "That artifact can't be changed here.", 404)
    if project and project not in {p["slug"] for p in await chat_projects(person)}:
        return _refuse("project_not_allowed", "That project is not one of yours. Start the chat with No project.", 403)
    topic_mode = None
    if body and (body.stream or body.fresh):
        if project or artifact:
            # S0 is Databook's own stream; project streams come with S3 (docs/ONE-CHAT-PLAN.md).
            return _refuse("stream_not_allowed", "The one-chat view has no project or artifact chats yet.", 422)
        topic_mode = "fresh" if body.fresh else "stream"
    token = secrets.token_urlsafe(32)
    # The ticket carries this person's cap, models and project: redeem (the chat
    # service's call) knows only the ticket, and enforces them from it.
    await PostgresModelAsync.execute(
        "INSERT INTO ask_ticket (token_hash, person_id, expires_at, daily_cap, unlimited, models, project, artifact, "
        "topic_mode, web) VALUES ($1, $2, now() + make_interval(secs => $3), $4, $5, $6::text[], $7, $8, $9, $10)",
        [ticket_hash(token), person.id, TICKET_TTL_S, st["daily_questions"], st["unlimited"], models, project,
         artifact, topic_mode, may_search_web(person) and not artifact])
    out = {"ticket": token, "expires_in": TICKET_TTL_S, "questions_left": st["questions_left"], "models": models}
    if artifact:
        # E3: the artifact's own thread, so a turn sent from the chat it came from continues it.
        from routers import ask_artifacts
        out["thread"] = await ask_artifacts.artifact_thread(person.id, artifact)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


# ── the chat service ────────────────────────────────────────────────────────

class RedeemIn(BaseModel):
    ticket: str = Field(..., min_length=20, max_length=200)
    conversation_id: Optional[str] = Field(None, pattern=CONVERSATION_ID)
    # The model the reader chose for a NEW conversation (a follow-up continues on its
    # conversation's own model, whatever this says). None = the default.
    model: Optional[str] = Field(None, pattern=r"^[a-z][a-z0-9-]{0,31}$")


# A follow-up: the conversation, ONLY if the ticket's own person holds it.
CONVERSATION_FOR_TICKET_SQL = """
SELECT c.history, c.turns, c.model, c.project FROM ask_conversation c
JOIN ask_ticket t ON t.person_id = c.person_id
WHERE t.token_hash = $1 AND t.redeemed_at IS NULL AND t.expires_at > now() AND c.id = $2
  AND c.artifact_id IS NOT DISTINCT FROM t.artifact      -- a thread only on its artifact's ticket
"""
# The live ticket's cap and models (what was true of its person when it was issued).
LIVE_TICKET_SQL = """
SELECT daily_cap, unlimited, models, mode, subject, ip_subject, project, web, artifact, person_id, topic_mode,
       helper, helper_input, helper_refine FROM ask_ticket
WHERE token_hash = $1 AND redeemed_at IS NULL AND expires_at > now()
"""


def ticket_limits(row) -> tuple:
    """(cap, models) from a live ticket row. A ticket issued before tickets carried
    them (deploy day) gets the ai cap and the default model: never more."""
    cap = None if row.get("unlimited") else row.get("daily_cap")
    if cap is None and not row.get("unlimited"):
        cap = daily_questions("ai")
    models = [m for m in (row.get("models") or []) if m in MODELS] or [DEFAULT_MODEL]
    return cap, models


def conversation_model(stored, models) -> str:
    """The model a follow-up continues on: its conversation's own. A conversation
    saved before models were chosen (NULL) continues on Gemini if this person may
    use it, else on the default."""
    if stored:
        return stored
    return LEGACY_CONVERSATION_MODEL if LEGACY_CONVERSATION_MODEL in models else DEFAULT_MODEL


def _json(v):
    return json.loads(v) if isinstance(v, str) else v


# One statement: burn the ticket and debit the quota, or neither shows a debit.
# A ticket redeems once (used, expired and unknown all read the same); the debit
# only lands while the person is under the cap. A PUBLIC ticket never redeems here
# (REDEEM_PUBLIC_SQL), even if a caller skipped redeem()'s routing by mode.
REDEEM_SQL = """
WITH t AS (
    UPDATE ask_ticket SET redeemed_at = now(), day = $2
    WHERE token_hash = $1 AND redeemed_at IS NULL AND expires_at > now() AND mode = 'workspace'
    RETURNING id, person_id
), u AS (
    INSERT INTO ask_usage (person_id, day, questions)
    SELECT person_id, $2, 1 FROM t
    ON CONFLICT (person_id, day) DO UPDATE SET questions = ask_usage.questions + 1
    WHERE $3::int IS NULL OR ask_usage.questions < $3::int
    RETURNING questions
)
SELECT t.id, t.person_id, u.questions FROM t LEFT JOIN u ON true
"""


@router.post("/redeem", summary="Ticket → person, debiting today's quota (chat service only)")
async def redeem(body: RedeemIn, x_ask_agent_key: str = Header(None, alias="X-Ask-Agent-Key")):
    _agent(x_ask_agent_key)
    await _ensure()
    day = today()
    spent = await _spent_today(day)
    if spent >= daily_ceiling_usd():
        _ceiling_hit(day, spent)
        return _refuse("ceiling_reached", "Ask Databook has reached today's limit. It opens again tomorrow.", 409)
    # Every refusal below comes BEFORE the ticket burns, so it costs no question.
    live = await PostgresModelAsync.select_safe(LIVE_TICKET_SQL, [ticket_hash(body.ticket)])
    if not live:
        return _refuse("ticket_invalid", "This question's ticket has expired. Ask again.", 409)
    if live[0].get("mode") == "public":
        return await _redeem_public(body, day, live[0])
    if live[0].get("mode") == "helper":
        # An AI helper's run (docs/AI-HELPERS-PLAN.md): its own caps, never this person's questions.
        from routers import helpers as _helpers
        return await _helpers.redeem(body, day, live[0])
    cap, models = ticket_limits(live[0])
    artifact = None
    if live[0].get("artifact"):
        # The artifact as it stands, read again now, and only while it is still the ticket's
        # person's (a deleted one costs no question). Its chat runs on the default model.
        from routers import ask_artifacts
        artifact = await ask_artifacts.for_chat(live[0]["person_id"], live[0]["artifact"])
        if artifact is None:
            return _refuse("artifact_gone", "This artifact is no longer here.", 409)
        if body.conversation_id and body.conversation_id != artifact["thread_id"]:
            return _refuse("conversation_expired", "This conversation is no longer here. Start a new one.", 409)
        body = body.model_copy(update={"model": None})
    topic, check = None, None
    if live[0].get("topic_mode") in TOPIC_MODES and not artifact:
        # The one-chat view (S0): the page names no chat and no model; whatever it sent is
        # dropped, and the topic is chosen HERE from the ticket's own person's chats.
        body = body.model_copy(update={"conversation_id": None, "model": None})
        topic = "fresh" if live[0]["topic_mode"] == "fresh" else "first"
        if topic == "first":
            latest = await PostgresModelAsync.select_safe(LATEST_TOPIC_SQL, [live[0]["person_id"]])
            # A topic on a model this person may no longer use starts a new one, never a refusal.
            if latest and conversation_model(latest[0].get("model"), models) in models:
                body = body.model_copy(update={"conversation_id": latest[0]["id"]})
                topic = "hour" if float(latest[0]["idle_s"] or 0) < TOPIC_HOUR_S else "check"
                if topic == "check":
                    check = topic_check(latest[0])
    conversation = None
    if body.conversation_id:
        # A conversation that is gone (deleted, or never this person's: the two
        # read the same) costs no question.
        found = await PostgresModelAsync.select_safe(
            CONVERSATION_FOR_TICKET_SQL, [ticket_hash(body.ticket), body.conversation_id])
        if not found:
            return _refuse("conversation_expired", "This conversation is no longer here. Start a new one.", 409)
        if found[0].get("project") and not project_chat_readable(
                await _person_by_id(live[0]["person_id"]), found[0]["project"]):
            # S0a: a project chat whose person has left the project reads as gone, and its
            # stored history never reaches the model again. Before the burn: no question spent.
            return _refuse("conversation_expired", "This conversation is no longer here. Start a new one.", 409)
        model = conversation_model(found[0].get("model"), models)
        conversation = {"id": body.conversation_id, "turns": int(found[0]["turns"]),
                        "history": _json(found[0]["history"]) or [], "model": model}
        project = found[0].get("project")     # a follow-up reads its conversation's project (after a Move, the new one)
    else:
        model = body.model or DEFAULT_MODEL
        project = live[0].get("project")
    # ⚠ Enforced here, from the ticket: the browser's choice is a request, never a grant.
    # (A follow-up on a model since revoked is refused too: the person starts a new chat.)
    if model not in models:
        return _refuse("model_not_allowed", "That model is not available to your account. "
                                            "Start a new conversation to use the default.", 409)
    rows = await PostgresModelAsync.select_safe(REDEEM_SQL, [ticket_hash(body.ticket), day, cap])
    if not rows:
        return _refuse("ticket_invalid", "This question's ticket has expired. Ask again.", 409)
    r = rows[0]
    if r["questions"] is None:
        return _refuse("quota_exhausted", _quota_message(cap), 409)
    if project:
        # The charge's project, for its project-tool calls and for saving the turn.
        await PostgresModelAsync.execute(CHARGE_PROJECT_SQL, [r["id"], project])
    return {"charge_id": r["id"], "person_id": r["person_id"],
            "questions_left": None if cap is None else max(0, cap - int(r["questions"])),
            "conversation": conversation, "model": model, "models": models,
            "project": project, "project_name": await _project_name(project),
            "project_lookups": PROJECT_LOOKUPS if project else None,
            # ⚠ From the ticket (who its person was when it was issued), and only while the
            # rollout still reaches anyone: switching ASK_WEB_SEARCH off stops it at once.
            "web_lookups": WEB_LOOKUPS if live[0].get("web") and web_rollout() != "off" else None,
            # The artifact chat (B2a): what it may change, as it stands now (only on its tickets).
            **({"artifact": artifact} if artifact else {}),
            # The one-chat view (S0): how the topic was chosen, and what the check reads.
            **({"topic": topic} if topic else {}), **({"topic_check": check} if check else {})}


MAX_SOURCES = 40            # agent/citations.py MAX_SOURCES


class RecordIn(BaseModel):
    question: str = Field(..., max_length=4000)
    answer: str = Field(..., max_length=100_000)
    model: str = Field(..., max_length=200)
    tools: List[str] = Field(default_factory=list, max_length=200)
    removed: list = Field(default_factory=list, max_length=200)
    conversation_id: Optional[str] = Field(None, max_length=64)
    turn: Optional[int] = Field(None, ge=1, le=1_000_000)   # no cap on questions per conversation
    # What a project chat's answer cited, numbered (agent/citations.py): each project source's
    # site version is pinned to the record (project_evidence), checked against the charge's project.
    sources: list = Field(default_factory=list, max_length=MAX_SOURCES)


class TurnIn(BaseModel):
    """What the reader saw for one turn: the transcript entry."""
    question: str = Field(..., max_length=4000)
    answer: str = Field(..., max_length=100_000)
    removed: list = Field(default_factory=list, max_length=200)
    out_of_scope: bool = False
    tools: List[str] = Field(default_factory=list, max_length=200)
    # The data tables the tools returned beside their text (phase C; agent/artifacts.py
    # checks them): kept with the turn, so a saved conversation shows the data its
    # answer was given, not a later re-read.
    artifacts: list = Field(default_factory=list, max_length=6)
    limited: bool = False      # the lookup budget cut the search short (agent/chat.py MAX_LOOKUPS)
    sources: list = Field(default_factory=list, max_length=MAX_SOURCES)   # the numbered citations (§8 F2)
    # An artifact thread's turn (B2a): the version its change made. Set here at settle, never
    # taken from the chat service.
    artifact_version: Optional[int] = None


class ConversationIn(BaseModel):
    id: str = Field(..., pattern=CONVERSATION_ID)
    turn: int = Field(..., ge=1, le=1_000_000)
    history: list = Field(..., max_length=2000)          # the model's contents, as JSON
    entry: TurnIn
    # The model this conversation runs on (redeem's choice), kept from its first turn.
    model: Optional[Literal["default", "gemini"]] = None


class ArtifactEditIn(BaseModel):
    """A change the artifact chat made: a whole new view (B2a), or its lookup run again with
    changed arguments (B3, `rerun: {"args": {...}}`). Checked again here; exactly one."""
    id: str = Field(..., pattern=r"^[A-Za-z0-9_-]{16}$")
    base_version: int = Field(..., ge=1, le=100_000)
    view: Optional[dict] = None
    rerun: Optional[dict] = None
    doc: Optional[dict] = None         # a document's new text (B4): {body_md, removed, tables_add, ...}

    @model_validator(mode="after")
    def _one(self):
        if sum(x is not None for x in (self.view, self.rerun, self.doc)) != 1:
            raise ValueError("a view, a re-run or a document's text, exactly one")
        return self


class SettleIn(BaseModel):
    charge_id: int = Field(..., ge=1)
    outcome: Literal["answered", "out_of_scope", "failed"]
    cost_usd: Optional[float] = Field(None, ge=0, le=100)
    record: Optional[RecordIn] = None
    conversation: Optional[ConversationIn] = None
    # Where the turn's time went (agent/chat.py _timings). Read only through clean_timings.
    timings: Optional[dict] = None
    artifact: Optional[ArtifactEditIn] = None
    # An AI helper's run (routers/helpers.py HelperOutIn checks it): its request, suggestions, note.
    helper: Optional[dict] = None


# A ticket's timings (design study 2026-11-20, step 1): ONLY these keys, each only in its
# shape, so no question text, argument or reply can ever be stored there. Anything else
# the agent sends is dropped, never refused: a settle must not fail over a timing.
TIMING_NUMBERS = ("ground_ms", "evidence_chars", "turn_ms", "input_tokens", "output_tokens",
                  # S0b (docs/ONE-CHAT-PLAN.md §7.2): what the turn sent, piece by piece, as sizes
                  "sent_system_chars", "sent_tools", "sent_tools_chars", "sent_history_chars", "sent_history_turns",
                  "sent_trimmed", "sent_lookups", "sent_lookup_chars", "sent_question_chars")
# S0's topic verdict (agent/service.py with_topic): one of these words, never anything else.
TIMING_TOPICS = ("first", "fresh", "hour", "check", "check_same", "check_new", "check_failed")
TIMING_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
TIMING_LIST_MAX = 50
TIMING_NUMBER_MAX = 10**9


def _timing_number(v) -> Optional[int]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    return int(min(max(v, 0), TIMING_NUMBER_MAX))


def clean_timings(raw) -> Optional[dict]:
    """The allowlisted, content-free part of what the agent measured, or None."""
    if not isinstance(raw, dict):
        return None
    out: dict = {}
    for k in TIMING_NUMBERS:
        n = _timing_number(raw.get(k))
        if n is not None:
            out[k] = n
    connect = raw.get("connect_ms")
    if isinstance(connect, dict):
        kept = {str(srv): _timing_number(v) for srv, v in list(connect.items())[:8]
                if isinstance(srv, str) and TIMING_NAME.match(srv)}
        out["connect_ms"] = {srv: v for srv, v in kept.items() if v is not None}
    if raw.get("topic") in TIMING_TOPICS:
        out["topic"] = raw["topic"]
    skipped = raw.get("skipped")
    if isinstance(skipped, list):
        out["skipped"] = [x for x in skipped[:8] if isinstance(x, str) and TIMING_NAME.match(x)]
    model = raw.get("model_ms")
    if isinstance(model, list):
        out["model_ms"] = [n for n in map(_timing_number, model[:TIMING_LIST_MAX]) if n is not None]
    tools = raw.get("tool_ms")
    if isinstance(tools, list):
        out["tool_ms"] = [[t[0], _timing_number(t[1])] for t in tools[:TIMING_LIST_MAX]
                          if isinstance(t, (list, tuple)) and len(t) == 2 and isinstance(t[0], str)
                          and TIMING_NAME.match(t[0]) and _timing_number(t[1]) is not None]
    return out or None


# One turn saved: a new conversation (turn 1; an id already taken changes
# nothing), or the NEXT turn of this person's own (UPDATE_TURN_SQL). Someone
# else's id, or a turn that is not the next one (two tabs raced), changes
# nothing: the answer is filed either way.
SAVE_TURN_SQL = """
INSERT INTO ask_conversation (id, person_id, title, turns, transcript, history, model, project, artifact_id)
VALUES ($1, $2, $3, 1, jsonb_build_array($4::jsonb), $5::jsonb, $6, $7, $8)
ON CONFLICT (id) DO NOTHING
RETURNING turns
"""
UPDATE_TURN_SQL = """
UPDATE ask_conversation SET
    turns = turns + 1, transcript = transcript || jsonb_build_array($3::jsonb),
    history = $4::jsonb, updated_at = now(), archived_at = NULL
WHERE id = $1 AND person_id = $2 AND turns = $5 - 1
RETURNING turns
"""


async def _save_turn(pid: int, conv: ConversationIn, record_id, project: Optional[str] = None,
                     artifact: Optional[str] = None) -> bool:
    entry = {**conv.entry.model_dump(), "turn": conv.turn, "record_id": record_id,
             "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    entry["tools"] = list(dict.fromkeys(entry["tools"]))
    title = " ".join(conv.entry.question.split())[:TITLE_CHARS]
    if conv.turn == 1:
        rows = await PostgresModelAsync.select_safe(
            SAVE_TURN_SQL, [conv.id, pid, title, json.dumps(entry), json.dumps(conv.history),
                            conv.model or DEFAULT_MODEL, project, artifact])
        if rows and artifact:
            from routers import ask_artifacts       # the artifact's thread, from its first turn
            await ask_artifacts.link_thread(pid, artifact, conv.id)
    else:
        rows = await PostgresModelAsync.select_safe(
            UPDATE_TURN_SQL, [conv.id, pid, json.dumps(entry), json.dumps(conv.history), conv.turn])
    if not rows:
        logger.warning("ask: turn %s of conversation %s not saved (not the next turn, or not this person's)",
                       conv.turn, conv.id)
    return bool(rows)


TOOLS_SQL = "UPDATE ask_ticket SET tools = $2::text[] WHERE id = $1"
TIMINGS_SQL = "UPDATE ask_ticket SET timings = $2::jsonb WHERE id = $1"
CHARGE_PROJECT_SQL = "UPDATE ask_ticket SET project = $2 WHERE id = $1"

# Settles once: a second settle of the same charge changes nothing. It marks the settle
# OPEN (settle_open) and the cost not yet counted (uncounted); the steps after it are separate
# statements, so one that fails leaves the charge open for the retry to finish (RESUME_SQL;
# review 2026-11-20 M14). The filing of an answer is claimed only right before it is filed
# (CLAIM_FILING_SQL): a claim taken here, before the steps that can fail, kept the retry from
# filing for two minutes, and the retry saved the turn with no record (review 2026-11-22 C2).
SETTLE_SQL = """
UPDATE ask_ticket SET settled_at = now(), outcome = $2, cost_usd = $3, settle_open = true, uncounted = true
WHERE id = $1 AND redeemed_at IS NOT NULL AND settled_at IS NULL
RETURNING person_id, day, mode, subject, ip_subject, project, artifact
"""
# A settled charge whose settle did not finish: what is left of it.
RESUME_SQL = """
SELECT person_id, day, mode, subject, ip_subject, project, outcome, cost_usd::float8 AS cost_usd,
       uncounted, refunded, record_id, artifact
FROM ask_ticket WHERE id = $1 AND settle_open
"""
# The cost counted and the question given back ONCE, in one statement with the mark that
# says so: a retry, or two settles racing, find `uncounted` false and add nothing.
# $1 person, $2 day, $3 cost, $4 refund (0/1), $5 refunded, $6 the charge.
COUNT_SQL = """
WITH c AS (UPDATE ask_ticket SET uncounted = false, refunded = $5 WHERE id = $6 AND uncounted RETURNING id)
UPDATE ask_usage SET cost_usd = cost_usd + $3, questions = greatest(0, questions - $4)
WHERE person_id = $1 AND day = $2 AND EXISTS (SELECT 1 FROM c)
"""
# The same for a public charge: the subject's row, and a refund to the IP's ($7) as well.
COUNT_PUBLIC_SQL = """
WITH c AS (UPDATE ask_ticket SET uncounted = false, refunded = $5 WHERE id = $6 AND uncounted RETURNING id),
s AS (UPDATE ask_public_usage SET cost_usd = cost_usd + $3, questions = greatest(0, questions - $4)
      WHERE subject = $1 AND day = $2 AND EXISTS (SELECT 1 FROM c) RETURNING 1)
UPDATE ask_public_usage SET questions = greatest(0, questions - 1)
WHERE subject = $7 AND day = $2 AND $4 = 1 AND EXISTS (SELECT 1 FROM c)
"""
# A retry files the answer only if no settle filed it and none is filing it now (a settle
# still running when the chat service gave up on it holds the claim for two minutes).
CLAIM_FILING_SQL = """
UPDATE ask_ticket SET filing_at = now()
WHERE id = $1 AND settle_open AND record_id IS NULL
  AND (filing_at IS NULL OR filing_at < now() - interval '2 minutes')
RETURNING id
"""
FILED_SQL = "UPDATE ask_ticket SET record_id = $2 WHERE id = $1"
UNCLAIM_FILING_SQL = "UPDATE ask_ticket SET filing_at = NULL WHERE id = $1 AND record_id IS NULL"
RELEASE_DEAD_CLAIMS_SQL = ("UPDATE ask_ticket SET filing_at = NULL "
                           "WHERE settle_open AND record_id IS NULL AND filing_at IS NOT NULL")
SETTLE_DONE_SQL = "UPDATE ask_ticket SET settle_open = false WHERE id = $1"


# The refund cap (review 2026-11-14 M20). A failed turn gives its question back, so a
# person who keeps asking for something that times out never runs out of questions
# (their spend still counts toward the site's daily $ ceiling). With
# ASK_FAILED_REFUNDS_PER_DAY = N, only the first N failed turns of a New York day are
# given back, per person (a public charge: per subject, its device or person); a later
# failure is costed and kept. Owner ruling 2026-11-14: 5 by default (REFUND_CAP_DEFAULT);
# "off" lifts the cap. A value that is not a whole number reads as the default.
REFUND_CAP_ENV = "ASK_FAILED_REFUNDS_PER_DAY"
REFUND_CAP_DEFAULT = 5
# The charge being settled is already marked failed (SETTLE_SQL), so it is counted here.
FAILED_TODAY_SQL = ("SELECT count(*)::int AS n FROM ask_ticket "
                    "WHERE day = $2 AND outcome = 'failed' AND mode = 'workspace' AND person_id = $1")
FAILED_TODAY_PUBLIC_SQL = ("SELECT count(*)::int AS n FROM ask_ticket "
                           "WHERE day = $2 AND outcome = 'failed' AND mode = 'public' AND subject = $1")


def refund_cap() -> Optional[int]:
    """Failed turns given back a day, or None for no cap ("off"). Unset is the owner's
    default (5); a value that is not a whole number is logged and read as the default,
    never as no cap and never as zero."""
    raw = os.environ.get(REFUND_CAP_ENV, "").strip().lower()
    if raw == "":
        return REFUND_CAP_DEFAULT
    if raw == "off":
        return None
    try:
        return max(0, int(raw))
    except ValueError:
        logger.error("ask: %s=%r is not a whole number or 'off'; the default cap (%d) applies",
                     REFUND_CAP_ENV, raw, REFUND_CAP_DEFAULT)
        return REFUND_CAP_DEFAULT


async def _may_refund(row: dict) -> bool:
    """Whether a failed charge (already settled as failed) gives its question back."""
    cap = refund_cap()
    if cap is None:
        return True
    public = row.get("mode") == "public"
    who = row.get("subject") if public else row.get("person_id")
    if who is None:
        return True
    n = await PostgresModelAsync.select_safe(FAILED_TODAY_PUBLIC_SQL if public else FAILED_TODAY_SQL,
                                             [who, row["day"]])
    failed = n[0]["n"] if n else 0
    if failed > cap:
        logger.warning("ask: refund cap reached (%d failed turns today, cap %d); question kept", failed, cap)
        return False
    return True


# The site versions an answer cited, for the charge's own project only.
CITED_VERSIONS_SQL = "SELECT id, project, sha256 FROM project_site_version WHERE id = ANY($1::bigint[]) AND project = $2"


async def project_evidence(sources: list, project: Optional[str]) -> list:
    """Evidence for each project source an answer cited (§8 F2 pinning): the site version it
    read, as stored. A version of another project, or one that does not exist, is not
    evidence: it is dropped and logged (the chat service built it, but the api checks)."""
    cited = [s for s in sources or [] if isinstance(s, dict) and isinstance(s.get("version"), int)
             and s.get("kind") in PROJECT_SOURCE_KINDS]
    if not cited or not project:
        return []
    rows = await PostgresModelAsync.select_safe(CITED_VERSIONS_SQL, [sorted({s["version"] for s in cited}), project])
    found = {r["id"]: r for r in rows}
    out = []
    for s in cited:
        v = found.get(s["version"])
        if v is None:
            logger.warning("ask: a cited site version (%s) is not %s's; not pinned", s["version"], project)
            continue
        out.append({"kind": "project-version", "source": str(s.get("title") or "")[:300], "project": project,
                    "version_id": v["id"], "sha256": v["sha256"], "cited_as": s.get("kind"),
                    "link": str(s.get("link") or "")[:1000], "pin": "kept"})
    return out


PROJECT_SOURCE_KINDS = ("site", "document", "questions", "question")


def web_evidence(sources: list) -> list:
    """Evidence for each web page an answer cited (W1): its address and the SHA-256 of the
    text the chat read from it (agent/citations.py). The page itself is not kept yet (W3
    archives it to R2), so `pin` says so."""
    out = []
    for s in sources or []:
        if not isinstance(s, dict) or s.get("kind") != "web":
            continue
        link, sha = s.get("link"), s.get("sha256")
        if not (isinstance(link, str) and link.startswith("https://") and len(link) <= 2000):
            continue
        if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)):
            continue
        out.append({"kind": "web", "source": str(s.get("title") or "")[:300], "link": link, "sha256": sha,
                    "pin": "not kept"})
    return out


@router.post("/settle", summary="File the answer privately and its cost, or refund (chat service only)")
async def settle(body: SettleIn, background: BackgroundTasks,
                 x_ask_agent_key: str = Header(None, alias="X-Ask-Agent-Key")):
    """Settle one charge: the lookups it used, its cost counted and a failed question given
    back, the answer filed, the turn saved.
    ⚠ Each step is its own statement, so one can fail after an earlier one committed. The
    charge stays OPEN until the last step, and the chat service's retry (gate.settle, on a
    5xx) finishes it, skipping what is recorded as done; before, the retry got 409
    already_settled and the cost, the refund, the record and the turn were lost (review
    2026-11-20 M14)."""
    _agent(x_ask_agent_key)
    await _ensure()
    if body.outcome == "answered" and body.record is None:
        raise HTTPException(status_code=422, detail="an answered question needs its record")
    rows = await PostgresModelAsync.select_safe(SETTLE_SQL, [body.charge_id, body.outcome, body.cost_usd])
    if rows:
        row = dict(rows[0])
        cost, uncounted, refunded, record_id = body.cost_usd, True, None, None
    else:
        rows = await PostgresModelAsync.select_safe(RESUME_SQL, [body.charge_id])
        if not rows or rows[0].get("outcome") != body.outcome:
            return _refuse("already_settled", "no open charge with that id", 409)
        row = dict(rows[0])
        logger.warning("ask: finishing charge %s, whose settle stopped part-way", body.charge_id)
        cost, uncounted, refunded, record_id = row.get("cost_usd"), bool(row.get("uncounted")), \
            row.get("refunded"), row.get("record_id")
    if row.get("mode") == "helper":
        # An AI helper's run: its own usage rows, its run record and cards (routers/helpers.py).
        from routers import helpers as _helpers
        return await _helpers.settle(body, row, cost, uncounted, refunded, record_id, background)
    if body.record is not None and body.record.tools:
        # Which lookups answered it: names only, never the question (TOOLS_SQL).
        await PostgresModelAsync.execute(TOOLS_SQL, [body.charge_id, sorted(set(body.record.tools))[:50]])
    public = row.get("mode") == "public"
    timings = clean_timings(body.timings)
    if timings is not None:
        # Where its time went: numbers and tool names only (clean_timings).
        await PostgresModelAsync.execute(TIMINGS_SQL, [body.charge_id, json.dumps(timings)])
    # Money spent is counted whatever the outcome (a timed-out run still cost it);
    # the QUESTION is given back when the person got no answer, up to the refund cap.
    if uncounted:
        refunded = body.outcome == "failed" and await _may_refund(row)
        refund = 1 if refunded else 0
        if public:
            await PostgresModelAsync.execute(
                COUNT_PUBLIC_SQL, [row["subject"], row["day"], cost or 0, refund, refunded, body.charge_id,
                                   row.get("ip_subject")])
        else:
            await PostgresModelAsync.execute(
                COUNT_SQL, [row["person_id"], row["day"], cost or 0, refund, refunded, body.charge_id])
    if body.outcome == "answered" and record_id is None:
        # Claimed HERE, right before filing (C2). Held by another settle still running: the
        # record is owed, so this is not a success: 503, and nothing below (the turn) is saved
        # without it; that settle, or a later retry, finishes the charge.
        if not await PostgresModelAsync.select_safe(CLAIM_FILING_SQL, [body.charge_id]):
            raise HTTPException(status_code=503, detail="the answer is still being filed")
        rec = body.record
        try:
            if public:
                filed = await answers.file_answer(
                    rec.question, rec.answer, rec.model, rec.tools, "ask-public", background,
                    person_id=row["person_id"], visibility="private", conversation_id=None, turn=None,
                    removed=rec.removed, cost_usd=body.cost_usd)
            else:
                filed = await answers.file_answer(
                    rec.question, rec.answer, rec.model, rec.tools, "ask", background,
                    person_id=row["person_id"], visibility="private", conversation_id=rec.conversation_id,
                    turn=rec.turn, removed=rec.removed, cost_usd=body.cost_usd,
                    also=await project_evidence(rec.sources, row.get("project")) + web_evidence(rec.sources))
        except BaseException:
            # Let the retry file it (CLAIM_FILING_SQL), now rather than in two minutes.
            await PostgresModelAsync.execute(UNCLAIM_FILING_SQL, [body.charge_id])
            raise
        record_id = filed["id"]
        await PostgresModelAsync.execute(FILED_SQL, [body.charge_id, record_id])
    edit = None
    if (body.artifact is not None and body.outcome == "answered" and not public
            and row.get("artifact") == body.artifact.id):
        # The artifact chat's change (B2a): checked again and written as a version only while
        # the artifact is still at the version the turn started from. A change on a ticket that
        # did not name this artifact is never written.
        from routers import ask_artifacts
        edit = await ask_artifacts.write_chat_version(row["person_id"], body.artifact.id,
                                                      body.artifact.base_version, body.artifact.view,
                                                      rerun=body.artifact.rerun, doc=body.artifact.doc)
    if body.conversation is not None and row.get("artifact"):
        # What the thread keeps is what happened: the version made, or why none was.
        from routers import ask_artifacts
        entry = body.conversation.entry
        entry.artifact_version = edit.get("version") if edit else None
        if edit is not None and edit.get("version") is None:
            entry.answer = ask_artifacts.refusal_words(edit)
        elif edit is not None and edit.get("note"):
            entry.answer = edit["note"] + "."           # the api's own words for what it wrote
    saved = False
    if (not public and body.conversation is not None and body.outcome in ("answered", "out_of_scope")):
        saved = await _save_turn(row["person_id"], body.conversation, record_id, row.get("project"),
                                 artifact=row.get("artifact"))
    if body.outcome != "answered" or record_id is not None:
        # Closed only when nothing is left: a filing another settle still holds stays open.
        await PostgresModelAsync.execute(SETTLE_DONE_SQL, [body.charge_id])
    out = {"record_id": record_id, "refunded": bool(refunded), "saved": saved}
    if edit is not None:
        out["artifact"] = edit
    return out


# ── the front-end chat (docs/SITE-SHELL-AND-CHAT-PLAN.md §3 A1) ─────────────
# Open to everyone, signed in or not: one question at a time (no conversation), the
# default model only, a short answer, nothing saved but the private answer record.
# Off unless ASK_PUBLIC=on: when off, every public route answers 404.
#
# Who is counted (ask_public_usage, one row per subject per New York day):
#   signed in   `person:<id>`, ASK_PUBLIC_QUESTIONS_PERSON a day (proposed 20)
#   signed out  `device:<hmac>`, ASK_PUBLIC_QUESTIONS_DEVICE a day (proposed 5), AND
#               `ip:<hmac>`, ASK_PUBLIC_QUESTIONS_IP a day (proposed 30), so a reader
#               who clears the device cookie does not get five more; and a Cloudflare
#               Turnstile token, verified here with TURNSTILE_SECRET.
# ⚠ Fails closed: with no TURNSTILE_SECRET a signed-out reader gets no ticket.
# ⚠ A device id and an IP are never stored: each is an HMAC (ASK_AGENT_KEY) over the
#   day and the value, so one day's rows cannot be joined to the next day's.
# ⚠ The site's ceiling (ASK_DAILY_CEILING_USD) counts both chats (SPENT_TODAY_SQL).

PUBLIC_DEFAULTS = {"device": "5", "person": "20", "ip": "30"}
PUBLIC_ENV = {k: f"ASK_PUBLIC_QUESTIONS_{k.upper()}" for k in PUBLIC_DEFAULTS}
PUBLIC_MODELS = [DEFAULT_MODEL]
TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
DEVICE_ID = r"^[A-Za-z0-9_-]{16,128}$"


def public_on() -> bool:
    return os.environ.get("ASK_PUBLIC", "off").strip().lower() == "on"


def public_cap(kind: str) -> int:
    """Questions a day for one kind of public subject. There is no "unlimited" here:
    a value that is not a whole number fails closed to the default."""
    raw = os.environ.get(PUBLIC_ENV[kind], PUBLIC_DEFAULTS[kind]).strip()
    try:
        return max(0, int(raw))
    except ValueError:
        logger.error("ask: %s=%r is not a whole number; using %s", PUBLIC_ENV[kind], raw, PUBLIC_DEFAULTS[kind])
        return int(PUBLIC_DEFAULTS[kind])


def subject_hash(kind: str, value: str, day) -> str:
    """`<kind>:<hmac>`: a device or an IP as the usage table keeps it (never the value)."""
    key = os.environ.get(KEY_ENV, "").encode()
    mac = hmac.new(key, f"{kind}|{day.isoformat()}|{value}".encode(), hashlib.sha256).hexdigest()
    return f"{kind}:{mac}"


async def verify_turnstile(token: str, ip: Optional[str]) -> bool:
    """Cloudflare's siteverify. Anything but a plain success (a refusal, a network
    error, a timeout) is a no: the anonymous path fails closed."""
    data = {"secret": os.environ.get("TURNSTILE_SECRET", ""), "response": token}
    if ip:
        data["remoteip"] = ip
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.post(TURNSTILE_URL, data=data)
        return r.status_code == 200 and r.json().get("success") is True
    except (httpx.HTTPError, ValueError) as e:
        logger.error("ask: turnstile siteverify failed: %s", type(e).__name__)
        return False


class PublicIn(BaseModel):
    """What Laravel forwards for a reader. `device`: the device cookie's id (A2 signs
    the cookie and sends its id hashed); `ip`: the reader's address; `turnstile`: the
    widget's token. Signed in, only the person's token (the header) counts."""
    device: Optional[str] = Field(None, pattern=DEVICE_ID)
    ip: Optional[str] = Field(None, min_length=2, max_length=64)
    turnstile: Optional[str] = Field(None, min_length=1, max_length=4096)
    # A project site's assistant (owner, 2026-10-28): the question is about this site, answered
    # from its published pages alone, with no lookups. None = the Databook-wide public chat.
    project: Optional[str] = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")


def _public_off():
    if not public_on():
        raise HTTPException(status_code=404, detail="Not Found")


async def _public_reader(request: Request):
    """The verified person, or None for a signed-out reader. The machine key is
    required either way (gate); a token that IS sent must verify."""
    _, person = await gate(request, "person")
    return person


async def _public_used(subject: str, day) -> int:
    rows = await PostgresModelAsync.select_safe(
        "SELECT questions FROM ask_public_usage WHERE subject = $1 AND day = $2", [subject, day])
    return int(rows[0]["questions"]) if rows else 0


async def _public_status(person, body: PublicIn) -> dict:
    """Today's public quota for this reader: the smaller of the device's and the IP's
    when signed out. Raises 400 when a signed-out reader sent no device or IP."""
    day = today()
    if person is not None:
        subject, ip_subject, cap = f"person:{person.id}", None, public_cap("person")
        left = max(0, cap - await _public_used(subject, day))
        ip_left = None
    else:
        if not body.device or not body.ip:
            raise HTTPException(status_code=400, detail="a signed-out reader needs a device and an ip")
        subject, cap = subject_hash("device", body.device, day), public_cap("device")
        ip_subject = subject_hash("ip", body.ip, day)
        left = max(0, cap - await _public_used(subject, day))
        ip_left = max(0, public_cap("ip") - await _public_used(ip_subject, day))
    spent = await _spent_today(day)
    return {"subject": subject, "ip_subject": ip_subject, "daily_questions": cap,
            "questions_left": left if ip_left is None else min(left, ip_left),
            "ip_exhausted": ip_left is not None and ip_left <= 0 < left,
            "ceiling_reached": spent >= daily_ceiling_usd(), "spent": spent,
            "signed_in": person is not None}


def _public_view(st: dict) -> dict:
    """What a page may see of the status (never the subjects)."""
    return {k: st[k] for k in ("questions_left", "daily_questions", "ceiling_reached", "signed_in")} | {
        "turnstile": not st["signed_in"]}


_IP_MESSAGE = ("Many questions have come from this network today. "
               "Sign in to ask more, or ask again tomorrow.")


def _public_quota_message(signed_in: bool, cap: int) -> str:
    if signed_in:
        return f"You have asked {cap} questions here today. You can ask more tomorrow."
    return (f"This device has asked its {cap} questions for today. "
            "Sign in to ask more, or ask again tomorrow.")


@router.post("/public/quota", summary="What this reader may ask the front-end chat today")
async def public_quota(request: Request, body: PublicIn):
    _public_off()
    person = await _public_reader(request)
    await _ensure()
    return JSONResponse(_public_view(await _public_status(person, body)),
                        headers={"Cache-Control": "private, no-store"})


@router.post("/public/ticket", summary="A one-time ticket for one front-end chat question")
async def public_ticket(request: Request, body: PublicIn):
    _public_off()
    person = await _public_reader(request)
    if person is None and not os.environ.get("TURNSTILE_SECRET", "").strip():
        # Fail closed: no secret, no anonymous path to a paid model.
        return _refuse("not_configured", "The chat is open to signed-in readers only right now.", 503)
    if not os.environ.get(KEY_ENV, "").strip():
        return _refuse("not_configured", "The chat is not switched on yet.", 503)
    await _ensure()
    if body.project and not await _public_site(body.project):
        return _refuse("no_site", "This site has no assistant.", 404)
    st = await _public_status(person, body)
    # The cheap refusals first: none of them spends the reader's Turnstile token.
    if st["ceiling_reached"]:
        _ceiling_hit(today(), st["spent"])
        return _refuse("ceiling_reached", "Ask Databook has reached today's limit. It opens again tomorrow.")
    if st["ip_exhausted"]:
        return _refuse("ip_exhausted", _IP_MESSAGE)
    if st["questions_left"] <= 0:
        return _refuse("quota_exhausted", _public_quota_message(st["signed_in"], st["daily_questions"]))
    if person is None:
        if not body.turnstile:
            return _refuse("turnstile_required", "Confirm you are a person to ask.", 400)
        if not await verify_turnstile(body.turnstile, body.ip):
            return _refuse("turnstile_failed", "We could not confirm you are a person. Try again.", 403)
    token = secrets.token_urlsafe(32)
    await PostgresModelAsync.execute(
        "INSERT INTO ask_ticket (token_hash, person_id, expires_at, daily_cap, unlimited, models, "
        "mode, subject, ip_subject, project) "
        "VALUES ($1, $2, now() + make_interval(secs => $3), $4, false, $5::text[], 'public', $6, $7, $8)",
        [ticket_hash(token), None if person is None else person.id, TICKET_TTL_S, st["daily_questions"],
         PUBLIC_MODELS, st["subject"], st["ip_subject"], body.project])
    return JSONResponse({"ticket": token, "expires_in": TICKET_TTL_S, **_public_view(st)},
                        headers={"Cache-Control": "no-store"})


# One statement, as REDEEM_SQL: burn the PUBLIC ticket, debit the reader's IP (when
# signed out) under its cap, then the subject under its cap, only if the IP's landed.
# ⚠ When two questions race at the subject's cap, the IP can be debited for a question
# that is then refused: the error is one question against the IP, never a free one.
REDEEM_PUBLIC_SQL = """
WITH t AS (
    UPDATE ask_ticket SET redeemed_at = now(), day = $2
    WHERE token_hash = $1 AND redeemed_at IS NULL AND expires_at > now() AND mode = 'public'
    RETURNING id, person_id, subject, ip_subject
), i AS (
    INSERT INTO ask_public_usage (subject, day, questions)
    SELECT ip_subject, $2, 1 FROM t WHERE ip_subject IS NOT NULL
    ON CONFLICT (subject, day) DO UPDATE SET questions = ask_public_usage.questions + 1
    WHERE ask_public_usage.questions < $4::int
    RETURNING questions
), u AS (
    INSERT INTO ask_public_usage (subject, day, questions)
    SELECT subject, $2, 1 FROM t WHERE t.ip_subject IS NULL OR EXISTS (SELECT 1 FROM i)
    ON CONFLICT (subject, day) DO UPDATE SET questions = ask_public_usage.questions + 1
    WHERE ask_public_usage.questions < $3::int
    RETURNING questions
)
SELECT t.id, t.person_id, t.ip_subject, u.questions, (SELECT questions FROM i) AS ip_questions
FROM t LEFT JOIN u ON true
"""


async def _public_site(project: str) -> bool:
    """A live site a signed-out reader may see (a private one reads as none)."""
    from routers import project_sites
    try:
        await project_sites._live(project, False)
    except HTTPException as e:
        if e.status_code == 404:
            return False
        raise
    return True


async def _site_for_answer(project: str):
    """(name, parts) of a site's public assistant: the whole live site as a signed-out reader
    sees it (site_connector.public_parts). None when it has gone since the ticket."""
    from routers import site_connector
    try:
        parts = await site_connector.public_parts(project)
    except HTTPException as e:
        if e.status_code == 404:
            return None
        raise
    if project != site_connector.HELP_PROJECT:
        parts = parts + await _help_index()
    return await _project_name(project), parts


async def _help_index() -> list:
    """Help's index (docs/HELP-PLAN.md §5c): every site's assistant answers "who runs this?", "how do
    I reach you?" from it in its one call. A failed read leaves it out: the site still answers."""
    from routers import site_connector
    try:
        return await site_connector.help_parts(index_only=True)
    except Exception as e:
        logger.warning("site assistant: Help's index could not be read: %s", exc_str(e))
        return []


async def _redeem_public(body: "RedeemIn", day, live: dict):
    """Redeem a PUBLIC ticket: one question, no conversation, the default model.
    Every refusal before REDEEM_PUBLIC_SQL costs the reader nothing."""
    if body.conversation_id:
        return _refuse("public_one_question", "This chat answers one question at a time. Ask a new question.", 409)
    if (body.model or DEFAULT_MODEL) != DEFAULT_MODEL:
        return _refuse("model_not_allowed", "That model is not available here.", 409)
    cap = live.get("daily_cap")
    cap = public_cap("person" if live.get("ip_subject") is None else "device") if cap is None else int(cap)
    # A reader who reached a cap since the ticket was issued keeps the ticket unburnt.
    if live.get("subject") and await _public_used(live["subject"], day) >= cap:
        return _refuse("quota_exhausted", _public_quota_message(live.get("ip_subject") is None, cap), 409)
    if live.get("ip_subject") and await _public_used(live["ip_subject"], day) >= public_cap("ip"):
        return _refuse("ip_exhausted", _IP_MESSAGE, 409)
    site = None
    if live.get("project"):
        # Read before the ticket burns: a site that went private or away costs no question.
        site = await _site_for_answer(live["project"])
        if site is None:
            return _refuse("no_site", "This site has no assistant now.", 409)
    rows = await PostgresModelAsync.select_safe(
        REDEEM_PUBLIC_SQL, [ticket_hash(body.ticket), day, cap, public_cap("ip")])
    if not rows:
        return _refuse("ticket_invalid", "This question's ticket has expired. Ask again.", 409)
    r = rows[0]
    if r["ip_subject"] is not None and r["ip_questions"] is None:
        return _refuse("ip_exhausted", _IP_MESSAGE, 409)
    if r["questions"] is None:
        return _refuse("quota_exhausted", _public_quota_message(r["ip_subject"] is None, cap), 409)
    out = {"charge_id": r["id"], "person_id": r["person_id"], "mode": "public",
           "questions_left": max(0, cap - int(r["questions"])),
           "conversation": None, "model": DEFAULT_MODEL, "models": list(PUBLIC_MODELS)}
    if site is not None:
        out |= {"project": live["project"], "project_name": site[0], "site_parts": site[1]}
    return out


# ── a person's own answers ──────────────────────────────────────────────────

async def _own_or_public(record_id: int, person_id: int):
    await answers._ensure()
    rows = await PostgresModelAsync.select_safe(
        "SELECT id, created_at, question, answer, model, tools, evidence, person_id, visibility, "
        "conversation_id, turn, removed, client FROM answer_record "
        "WHERE id = $1 AND (visibility = 'public' OR person_id = $2)", [record_id, person_id])
    # Someone else's private answer reads exactly like a missing one.
    if not rows:
        raise HTTPException(status_code=404, detail="no such answer")
    return rows[0]


@router.get("/answers/{record_id}", summary="One answer the signed-in person asked (or a public one)")
async def own_answer(request: Request, record_id: int = Path(..., ge=1, le=2_147_483_647)):
    person = await _person(request)
    r = await _own_or_public(record_id, person.id)
    # S0a: a private answer from a chat under a project its person has left goes with the
    # chat. A public answer stays public (it was published while they were a member).
    if r["visibility"] != "public" and not project_chat_readable(
            person, await _conversation_project(r.get("conversation_id"), person.id)):
        raise HTTPException(status_code=404, detail="no such answer")
    out = await answers.render(r)
    removed = r.get("removed")
    out.update({"visibility": r["visibility"], "mine": r["person_id"] == person.id,
                "conversation_id": r["conversation_id"], "turn": r["turn"],
                "removed": json.loads(removed) if isinstance(removed, str) else (removed or [])})
    return JSONResponse(out, headers={"Cache-Control": "private, no-store"})


ANSWER_CONVERSATION_SQL = "SELECT conversation_id FROM answer_record WHERE id = $1 AND person_id = $2"


@router.post("/answers/{record_id}/publish", summary="Make one of your own answers public")
async def publish(request: Request, record_id: int = Path(..., ge=1, le=2_147_483_647)):
    person = await _person(request)
    await answers._ensure()
    mine = await PostgresModelAsync.select_safe(ANSWER_CONVERSATION_SQL, [record_id, person.id])
    if mine and not project_chat_readable(person, await _conversation_project(mine[0].get("conversation_id"), person.id)):
        # S0a: an answer from a left project's chat is gone; it can't be published either.
        raise HTTPException(status_code=404, detail="no such answer")
    rows = await PostgresModelAsync.select_safe(
        "UPDATE answer_record SET visibility = 'public' WHERE id = $1 AND person_id = $2 RETURNING id",
        [record_id, person.id])
    if not rows:
        raise HTTPException(status_code=404, detail="no such answer")
    return {"id": rows[0]["id"], "visibility": "public"}


# ── forgetting a person ─────────────────────────────────────────────────────

async def forget_person(person_id: int, account: bool) -> dict:
    """Delete a person's PRIVATE Ask answers, conversations and tickets; keep their published
    answers but unlink them (published answers never name anyone, and a reader
    may hold the link). The privacy page promises exactly this.

    Usage counts carry no content. Deleting one's own history keeps them (or
    deleting would reset today's quota); deleting an ACCOUNT drops every earlier
    day and keeps only today's row, so the site's ceiling still counts what
    today already cost."""
    await answers._ensure()
    await _ensure()
    # Answers saved as evidence for a contract review are part of that review, and
    # survive clearing one's Ask history (owner, 2026-10-07; routers/contract_review.py).
    # Deleting the ACCOUNT deletes the evidence, and then the answers, like the rest.
    from routers import contract_review, solicitation_briefs
    await contract_review._ensure()
    await solicitation_briefs._ensure()
    kept = []
    # Two kinds of evidence, kept alike: contract reviews', and solicitation research's
    # (2026-10-08, routers/solicitation_briefs.py).
    if account:
        await PostgresModelAsync.execute("DELETE FROM review_evidence WHERE person_id = $1", [person_id])
        await PostgresModelAsync.execute("DELETE FROM solicitation_evidence WHERE person_id = $1", [person_id])
    else:
        kept = [r["answer_record_id"] for r in await PostgresModelAsync.select_safe(
            "SELECT DISTINCT answer_record_id FROM review_evidence WHERE person_id = $1 AND removed_at IS NULL",
            [person_id])]
        kept = sorted(set(kept) | {r["answer_record_id"] for r in await PostgresModelAsync.select_safe(
            "SELECT DISTINCT answer_record_id FROM solicitation_evidence WHERE person_id = $1 AND removed_at IS NULL",
            [person_id])})
    deleted = await PostgresModelAsync.select_safe(
        "DELETE FROM answer_record WHERE person_id = $1 AND visibility = 'private' "
        "AND NOT (id = ANY($2::bigint[])) RETURNING id", [person_id, kept])
    unlinked = await PostgresModelAsync.select_safe(
        "UPDATE answer_record SET person_id = NULL, conversation_id = NULL "
        "WHERE person_id = $1 AND NOT (id = ANY($2::bigint[])) RETURNING id",
        [person_id, kept])
    tickets = await PostgresModelAsync.select_safe(
        "DELETE FROM ask_ticket WHERE person_id = $1 RETURNING id", [person_id])
    conversations = await PostgresModelAsync.select_safe(
        "DELETE FROM ask_conversation WHERE person_id = $1 RETURNING id", [person_id])
    usage, keys = [], 0
    if account:
        # A deleted account's personal MCP keys go with it (routers/mcp_keys.py).
        from routers import mcp_keys
        keys = await mcp_keys.forget_person(person_id)
        # Saved job postings go with the account (docs/FOLLOWING-EXPANSION-PLAN.md §3a J4).
        # The SQL is the follow store's own (modules/follows), so no other file writes that table.
        from modules import follows as _follows
        forget_saved = getattr(_follows, "FORGET_SAVED_SQL", None)
        # Only real SQL text: under the tests' mocked `modules` package this is a mock, which the driver
        # hung on (CI, 2026-12-02). On prod the module is real and the saves go with the account.
        if isinstance(forget_saved, str):
            await PostgresModelAsync.execute(forget_saved, [person_id])
        # ...and their model grants (an account made again later starts on the default).
        await PostgresModelAsync.execute("DELETE FROM ask_model_grant WHERE person_id = $1", [person_id])
        usage = await PostgresModelAsync.select_safe(
            "DELETE FROM ask_usage WHERE person_id = $1 AND day < $2 RETURNING day", [person_id, today()])
        await PostgresModelAsync.execute(
            "DELETE FROM ask_public_usage WHERE subject = $1 AND day < $2", [f"person:{person_id}", today()])
    logger.info("ask: forgot person %s (%s): %d private answers and %d conversations deleted, %d published unlinked",
                person_id, "account" if account else "self", len(deleted), len(conversations), len(unlinked))
    # Saved artifacts (design study 2026-11-21, A3): clearing one's history keeps them,
    # untied from their chats; deleting the account deletes them.
    from routers import ask_artifacts
    artifacts_deleted = await ask_artifacts.forget_person(person_id, account)
    # Ratings (docs/ASK-FEEDBACK-PLAN.md decision 7): clearing history keeps them; the account takes them.
    from routers import ask_feedback
    feedback_deleted = await ask_feedback.forget_person(person_id, account)
    # AI helper runs (docs/AI-HELPERS-PLAN.md §5): kept like a chat, so they go with one's history.
    from routers import helpers as _helpers
    helper_runs = await _helpers.forget_person(person_id)
    out = {"deleted": len(deleted), "unlinked": len(unlinked), "tickets": len(tickets), "usage_days": len(usage),
           "conversations": len(conversations), "kept_as_evidence": len(kept), "artifacts_deleted": artifacts_deleted,
           "feedback_deleted": feedback_deleted, "helper_runs_deleted": helper_runs}
    if account:
        out["mcp_keys"] = keys
    return out


@router.post("/forget", summary="Delete the signed-in person's Ask history (private answers)")
async def forget_mine(request: Request):
    person = await _person(request)
    return await forget_person(person.id, account=False)


@router.post("/people/{person_id}/forget", summary="Delete a person's Ask records (admin, account deletion)")
async def forget_someone(request: Request, person_id: int = Path(..., ge=1, le=2_147_483_647)):
    await _person(request, "admin")
    return await forget_person(person_id, account=True)


# ── model grants (admin, /admin/people) ─────────────────────────────────────
# A small store of its own, not an identity grant: identity's privileged grants are
# tied to the Authentik group sync (a reviewer/admin grant moves the person into a
# strong-sign-in group first), and choosing a model is not a privilege over anyone
# else's data. It lives beside the quota it is read with, in this database.

@router.get("/model-grants", summary="Who may choose which chat model (admin)")
async def model_grants(request: Request):
    await _person(request, "admin")
    await _ensure()
    rows = await PostgresModelAsync.select_safe(
        "SELECT person_id, model, granted_by, granted_at FROM ask_model_grant ORDER BY person_id, model")
    out: dict = {}
    for r in rows:
        out.setdefault(str(r["person_id"]), []).append(
            {"model": r["model"], "label": model_label(r["model"]),
             "granted_by": r["granted_by"], "granted_at": str(r["granted_at"])})
    return JSONResponse({"grants": out, "models": models_payload(GRANTABLE)},
                        headers={"Cache-Control": "private, no-store"})


@router.post("/people/{person_id}/models/{model}/{action}", summary="Grant or revoke a chat model (admin)")
async def set_model_grant(request: Request, person_id: int = Path(..., ge=1, le=2_147_483_647),
                          model: str = Path(..., pattern=r"^[a-z][a-z0-9-]{0,31}$"),
                          action: Literal["grant", "revoke"] = Path(...)):
    admin = await _person(request, "admin")
    if model not in GRANTABLE:
        raise HTTPException(status_code=404, detail="no such grantable model")
    await _ensure()
    if action == "grant":
        await PostgresModelAsync.execute(
            "INSERT INTO ask_model_grant (person_id, model, granted_by) VALUES ($1, $2, $3) "
            "ON CONFLICT (person_id, model) DO NOTHING", [person_id, model, admin.id])
    else:
        await PostgresModelAsync.execute(
            "DELETE FROM ask_model_grant WHERE person_id = $1 AND model = $2", [person_id, model])
    logger.info("ask: model %s %s for person %s by person %s", model,
                "granted" if action == "grant" else "revoked", person_id, admin.id)
    return {"person_id": person_id, "model": model, "granted": action == "grant"}


# ── a person's saved conversations ──────────────────────────────────────────

LIST_SQL = """
SELECT id, title, turns, created_at, updated_at, archived_at, project FROM ask_conversation
WHERE person_id = $1 AND (archived_at IS NOT NULL) = $3
  AND artifact_id IS NULL                -- an artifact's own thread is not a chat (B2a)
  AND (project IS NULL OR $4 OR project = ANY($5::text[]))   -- S0a: project_chat_scope, BEFORE the LIMIT
ORDER BY updated_at DESC LIMIT $2
"""


# The account's download (routers/my_data.py): every conversation this person may still read,
# archived ones too, oldest first, with what they saw. The same project rule as LIST_SQL (S0a): a
# project chat they have left holds members-only reads and stays closed.
EXPORT_SQL = """
SELECT id, title, turns, transcript, created_at, updated_at, archived_at, project FROM ask_conversation
WHERE person_id = $1 AND artifact_id IS NULL
  AND (project IS NULL OR $2 OR project = ANY($3::text[]))
ORDER BY created_at, id
"""


async def conversations_of(person) -> list:
    """This person's own Ask Databook conversations, as their download carries them."""
    await _ensure()
    every, slugs = project_chat_scope(person)
    rows = await PostgresModelAsync.select_safe(EXPORT_SQL, [person.id, every, slugs])
    return [{"id": r["id"], "title": r["title"], "turns": r["turns"], "project": r.get("project"),
             "archived": r.get("archived_at") is not None,
             "created_at": str(r["created_at"]), "updated_at": str(r["updated_at"]),
             "transcript": _json(r["transcript"]) or []}
            for r in rows if project_chat_readable(person, r.get("project"))]


@router.get("/conversations", summary="The signed-in person's saved conversations, newest first")
async def conversations(request: Request, limit: int = 100, archived: bool = False):
    """The list beside the chat leaves archived conversations out; ?archived=1 lists only them."""
    person = await _person(request)
    await _ensure()
    every, slugs = project_chat_scope(person)
    rows = await PostgresModelAsync.select_safe(
        LIST_SQL, [person.id, max(1, min(int(limit), 500)), bool(archived), every, slugs])
    out = [{"id": r["id"], "title": r["title"], "turns": r["turns"],
            "created_at": str(r["created_at"]), "updated_at": str(r["updated_at"]),
            "archived": r.get("archived_at") is not None, "project": r.get("project")} for r in rows
           if project_chat_readable(person, r.get("project"))]       # S0a: the SQL filters; this is a belt
    return JSONResponse({"conversations": out}, headers={"Cache-Control": "private, no-store"})


@router.get("/conversations/{conversation_id}", summary="One of the signed-in person's conversations")
async def conversation(request: Request, conversation_id: str = Path(..., pattern=CONVERSATION_ID)):
    person = await _person(request)
    await _ensure()
    rows = await PostgresModelAsync.select_safe(
        "SELECT id, title, turns, transcript, created_at, updated_at, model, archived_at, project FROM ask_conversation "
        "WHERE id = $1 AND person_id = $2 AND artifact_id IS NULL", [conversation_id, person.id])
    # Someone else's conversation reads exactly like a missing one; so does one filed under
    # a project its person has left (S0a).
    if not rows or not project_chat_readable(person, rows[0].get("project")):
        raise HTTPException(status_code=404, detail="no such conversation")
    r = rows[0]
    # The model a follow-up will run on (redeem decides the same way).
    model = conversation_model(r.get("model"), await granted_models(person))
    return JSONResponse({"id": r["id"], "title": r["title"], "turns": r["turns"],
                         "model": model, "model_label": model_label(model),
                         "transcript": _json(r["transcript"]) or [],
                         "archived": r.get("archived_at") is not None,
                         "project": r.get("project"), "project_name": await _project_name(r.get("project")),
                         "created_at": str(r["created_at"]), "updated_at": str(r["updated_at"])},
                        headers={"Cache-Control": "private, no-store"})


class MoveIn(BaseModel):
    project: Optional[str] = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")   # None = No project


# Re-file a chat and say so in it (owner, 2026-10-21): a transcript entry of kind "moved",
# drawn as one line where the move happened. updated_at is kept: a move is not a reply.
MOVE_SQL = """
UPDATE ask_conversation SET project = $3, transcript = transcript || jsonb_build_array($4::jsonb)
WHERE id = $1 AND person_id = $2 AND project IS DISTINCT FROM $3 AND artifact_id IS NULL
RETURNING id, project
"""


@router.post("/conversations/{conversation_id}/move", summary="File a chat under one of your projects, or none")
async def move_conversation(request: Request, body: MoveIn, conversation_id: str = Path(..., pattern=CONVERSATION_ID)):
    """Its next answers read the new project first; answers already given stay as they were."""
    person = await _person(request)
    await _ensure()
    projects = {p["slug"]: p["name"] for p in await chat_projects(person)}
    if body.project and body.project not in projects:
        return _refuse("project_not_allowed", "That project is not one of yours.", 403)
    # S0a: a chat under a project its person has left is gone, so it cannot be moved out
    # (to No project) and read again there.
    if not project_chat_readable(person, await _conversation_project(conversation_id, person.id)):
        raise HTTPException(status_code=404, detail="no such conversation")
    entry = {"kind": "moved", "project": body.project, "name": projects.get(body.project) if body.project else None,
             "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    rows = await PostgresModelAsync.select_safe(MOVE_SQL, [conversation_id, person.id, body.project, json.dumps(entry)])
    if rows:
        return {"id": rows[0]["id"], "project": rows[0]["project"], "moved": True}
    # Not moved: already there (a no-op), or not this person's (the same 404 as missing).
    found = await PostgresModelAsync.select_safe(
        "SELECT id, project FROM ask_conversation WHERE id = $1 AND person_id = $2", [conversation_id, person.id])
    if not found:
        raise HTTPException(status_code=404, detail="no such conversation")
    return {"id": found[0]["id"], "project": found[0]["project"], "moved": False}


class ProjectToolIn(BaseModel):
    charge_id: int = Field(..., ge=1)
    name: Literal["about_this_site", "read_document", "list_questions", "read_question"]
    args: dict = Field(default_factory=dict)


# A charge in flight (redeemed, not yet settled, recent) and its person and project: a
# project chat reads its site only while its question is being answered.
PROJECT_CHARGE_SQL = """
SELECT person_id, project FROM ask_ticket
WHERE id = $1 AND mode = 'workspace' AND redeemed_at IS NOT NULL AND settled_at IS NULL
  AND project IS NOT NULL AND redeemed_at > now() - interval '15 minutes'
"""


@router.post("/project-tool", summary="A project chat reads its project site (chat service only)")
async def project_tool(body: ProjectToolIn, x_ask_agent_key: str = Header(None, alias="X-Ask-Agent-Key")):
    """The connector's read-only tools (site_connector.CHAT_TOOLS), as the charge's own
    person, on the charge's own project: the chat service never names either. A private
    site its person no longer belongs to reads as missing."""
    _agent(x_ask_agent_key)
    await _ensure()
    rows = await PostgresModelAsync.select_safe(PROJECT_CHARGE_SQL, [body.charge_id])
    if not rows:
        return _refuse("no_project_charge", "no question about a project is being answered with that charge", 409)
    pid, project = rows[0]["person_id"], rows[0]["project"]
    try:
        from modules import useridentity
    except ImportError:                                  # pragma: no cover
        import useridentity
    from routers import site_connector
    person = await useridentity.person_by_id(pid)
    if person is None:
        return {"error": "This account can no longer read the project."}
    try:
        return await site_connector.read_tool(project, person, body.name, body.args)
    except site_connector.sitemcp.ToolError as e:     # the very class read_tool raises
        return {"error": str(e)}
    except HTTPException as e:
        if e.status_code == 404:
            return {"error": "This project's site is not available to you."}
        raise


class RenameIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=1000)


def clean_title(title: str) -> str:
    """One line, at most TITLE_CHARS: what the list and the page show."""
    return " ".join(title.split())[:TITLE_CHARS]


RENAME_SQL = "UPDATE ask_conversation SET title = $3 WHERE id = $1 AND person_id = $2 RETURNING id, title"
ARCHIVE_SQL = """
UPDATE ask_conversation SET archived_at = CASE WHEN $3 THEN coalesce(archived_at, now()) ELSE NULL END
WHERE id = $1 AND person_id = $2 RETURNING id, archived_at
"""


@router.post("/conversations/{conversation_id}/rename", summary="Rename one of the signed-in person's conversations")
async def rename_conversation(request: Request, body: RenameIn,
                              conversation_id: str = Path(..., pattern=CONVERSATION_ID)):
    person = await _person(request)
    await _ensure()
    title = clean_title(body.title)
    if not title:
        raise HTTPException(status_code=422, detail="a title needs words")
    rows = await PostgresModelAsync.select_safe(RENAME_SQL, [conversation_id, person.id, title])
    # Someone else's conversation reads exactly like a missing one.
    if not rows:
        raise HTTPException(status_code=404, detail="no such conversation")
    return {"id": rows[0]["id"], "title": rows[0]["title"]}


async def _archive(request: Request, conversation_id: str, archived: bool) -> dict:
    person = await _person(request)
    await _ensure()
    rows = await PostgresModelAsync.select_safe(ARCHIVE_SQL, [conversation_id, person.id, archived])
    if not rows:
        raise HTTPException(status_code=404, detail="no such conversation")
    return {"id": rows[0]["id"], "archived": rows[0]["archived_at"] is not None}


@router.post("/conversations/{conversation_id}/archive", summary="Archive one of the signed-in person's conversations")
async def archive_conversation(request: Request, conversation_id: str = Path(..., pattern=CONVERSATION_ID)):
    """Out of the list, kept: an archived conversation still opens by its link, and a
    new question in it brings it back to the list (UPDATE_TURN_SQL)."""
    return await _archive(request, conversation_id, True)


@router.post("/conversations/{conversation_id}/unarchive", summary="Bring an archived conversation back to the list")
async def unarchive_conversation(request: Request, conversation_id: str = Path(..., pattern=CONVERSATION_ID)):
    return await _archive(request, conversation_id, False)


@router.post("/conversations/{conversation_id}/delete", summary="Delete one of the signed-in person's conversations")
async def delete_conversation(request: Request, conversation_id: str = Path(..., pattern=CONVERSATION_ID)):
    """The conversation and its PRIVATE answers go; an answer the person
    published stays (a reader may hold its link) but is no longer tied to it."""
    person = await _person(request)
    await _ensure()
    await answers._ensure()
    gone = await PostgresModelAsync.select_safe(
        "DELETE FROM ask_conversation WHERE id = $1 AND person_id = $2 RETURNING id", [conversation_id, person.id])
    if not gone:
        raise HTTPException(status_code=404, detail="no such conversation")
    deleted = await PostgresModelAsync.select_safe(
        "DELETE FROM answer_record WHERE conversation_id = $1 AND person_id = $2 AND visibility = 'private' "
        "RETURNING id", [conversation_id, person.id])
    await PostgresModelAsync.execute(
        "UPDATE answer_record SET conversation_id = NULL WHERE conversation_id = $1 AND person_id = $2",
        [conversation_id, person.id])
    # Its saved artifacts stay, untied from it (owner 2026-11-21; design study A3).
    from routers import ask_artifacts
    kept = await ask_artifacts.unlink_conversation(person.id, conversation_id)
    return {"deleted": True, "answers_deleted": len(deleted), "artifacts_kept": kept}
