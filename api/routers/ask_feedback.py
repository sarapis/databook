"""Ask Databook feedback, step F1 (docs/ASK-FEEDBACK-PLAN.md): rate one answer of your own chat,
or one version of your own artifact, 👍 or 👎 with reasons and a comment.

- POST /ask/feedback                 send (or replace) a rating; the api copies the rated turn
                                     from ITS OWN store (owner decision 1: a rating shares the turn
                                     with the reviewers), never from the request
- GET  /ask/feedback/mine            the person's ratings and what became of each
- POST /ask/feedback/{id}/withdraw   delete one, with its copy

Every route is the signed-in person's (ask._person); someone else's chat or artifact is the same
404 as a missing one. Triage (admins only, decision 5) is a later step, in the Workspace queues.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Path
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.requests import Request

from modules import askartifacts as aa
from modules import askfeedback as af
from routers import ask
from routers import project_sites as psr

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ask/feedback", tags=["Ask Databook"])
# The Ops summary (step F5): counts and ACCEPTED theme titles only, public, edge-cached under /oce/.
public_router = APIRouter(prefix="/oce/ask-feedback", tags=["Ask Databook"])
NO_STORE = {"Cache-Control": "no-store, private"}
_ready = False
_lock = asyncio.Lock()
# Spelled here, not read from modules (tests replace that package): askfeedback holds the same.
ARTIFACT_ID = r"^[A-Za-z0-9_-]{16}$"
REASON_COUNT = 7          # len(askfeedback.REASONS)
COMMENT_LIMIT = 2500      # the request's hard cap; askfeedback.clean refuses past COMMENT_CHARS (2000)


async def _conn():
    """A connection, with the table made sure of ONCE per process (serialized, as the
    artifacts' are: two first requests' DDL could otherwise deadlock)."""
    global _ready
    conn = await psr._conn()
    if not _ready:
        try:
            async with _lock:
                if not _ready:
                    async with conn.transaction():
                        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('ask_feedback'))")
                        await af.ensure(conn)
                    _ready = True
        except BaseException:
            await conn.close()
            raise
    return conn


def _ok(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=NO_STORE)


def _fail(status_code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail, headers=NO_STORE)


class FeedbackIn(BaseModel):
    kind: str = Field(..., pattern=r"^(turn|artifact|helper)$")
    conversation_id: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{8,64}$")
    turn: Optional[int] = Field(None, ge=1, le=10_000)
    artifact_id: Optional[str] = Field(None, pattern=ARTIFACT_ID)
    artifact_version: Optional[int] = Field(None, ge=1, le=100_000)
    rating: str = Field(..., pattern=r"^(up|down)$")
    reasons: List[str] = Field(default_factory=list, max_length=REASON_COUNT)
    comment: Optional[str] = Field(None, max_length=COMMENT_LIMIT)
    # An AI helper's run (docs/AI-HELPERS-PLAN.md §5), or one card of it (a title code).
    helper_run_id: Optional[int] = Field(None, ge=1, le=9_000_000_000_000_000)
    target_key: Optional[str] = Field(None, pattern=r"^[0-9A-Za-z]{1,8}$")
    # A signed-out reader's device (Laravel's cookie id): it rates only its own runs of today.
    device: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{16,128}$")


async def _send_helper(request: Request, body: FeedbackIn, rating, reasons, comment):
    """Rate an AI helper's run or one of its cards: signed in, one's own run; signed out, a run
    of the same device today (its HMAC changes daily). The api copies the run from helper_run."""
    from routers import helpers as hr
    person = await ask._public_reader(request)
    if body.helper_run_id is None:
        raise _fail(422, "Say which suggestions you are rating.")
    await hr._ensure()
    conn = await _conn()
    try:
        run = await conn.fetchrow("SELECT * FROM helper_run WHERE id = $1", body.helper_run_id)
        device = None
        if run is not None and person is not None:
            ok = run["person_id"] == person.id
        elif run is not None and body.device:
            device = hr.hm.subject(run["helper"], "device",
                                   ask.subject_hash("device", body.device, ask.today()).split(":", 1)[1])
            ok = run["person_id"] is None and run["device_subject"] == device
        else:
            ok = False
        if not ok:
            raise _fail(404, "Those suggestions are not yours to rate.")
        if person is not None:
            if await conn.fetchval(af.TODAY_SQL, person.id) >= af.PER_DAY:
                raise _fail(429, f"You have sent {af.PER_DAY} ratings today, the most in a day. Thank you; try again tomorrow.")
        elif await conn.fetchval(af.TODAY_DEVICE_SQL, device) >= af.HELPER_PER_DAY_SIGNED_OUT:
            raise _fail(429, "This device has sent many ratings today. Thank you; try again tomorrow.")
        target = (body.target_key or "").upper()
        keys = list(run["card_keys"] or [])
        if target and target not in keys:
            raise _fail(404, "That suggestion is not in this run.")
        cards = [dict(c) for c in await conn.fetch(
            "SELECT title_code AS code, title FROM title_summary WHERE title_code = ANY($1::text[])", keys)] if keys else []
        cards.sort(key=lambda c: keys.index(c["code"]) if c["code"] in keys else 99)
        tools = await conn.fetchval("SELECT tools FROM ask_ticket WHERE id = $1", run["charge_id"]) if run["charge_id"] else None
        row = await conn.fetchrow(af.UPSERT_HELPER_SQL, None if person is None else person.id, device,
                                  run["id"], target, rating, reasons, comment,
                                  json.dumps(af.helper_snapshot(dict(run), cards, target, tools)), run["model"])
    finally:
        await conn.close()
    logger.info("[feedback] %s rated helper run (%s)", "a reader" if person is None else person.id, rating)
    return _ok({"feedback": af.summary(row)}, 201)


@router.post("", summary="Rate an answer of your own chat or a version of your own artifact")
async def send(request: Request, body: FeedbackIn):
    if body.kind == "helper":
        try:
            rating, reasons, comment = af.clean(body.rating, body.reasons, body.comment)
        except ValueError as e:
            raise _fail(422, str(e))
        return await _send_helper(request, body, rating, reasons, comment)
    person = await ask._person(request)
    try:
        rating, reasons, comment = af.clean(body.rating, body.reasons, body.comment)
    except ValueError as e:
        raise _fail(422, str(e))
    conn = await _conn()
    try:
        if await conn.fetchval(af.TODAY_SQL, person.id) >= af.PER_DAY:
            raise _fail(429, f"You have sent {af.PER_DAY} ratings today, the most in a day. Thank you; try again tomorrow.")
        if body.kind == "turn":
            if not body.conversation_id or body.turn is None:
                raise _fail(422, "Say which answer you are rating.")
            conv = await conn.fetchrow("SELECT transcript, model, project FROM ask_conversation "
                                       "WHERE id = $1 AND person_id = $2", body.conversation_id, person.id)
            # A project chat closes when its person leaves the project (docs/ONE-CHAT-PLAN.md S0a):
            # rating it would copy a members-only answer into the rating's snapshot.
            if conv and not ask.project_chat_readable(person, conv["project"]):
                conv = None
            entry = aa.find_turn(_json(conv["transcript"]), body.turn) if conv else None
            if entry is None:
                raise _fail(404, "That answer is not in your chats.")
            row = await conn.fetchrow(af.UPSERT_TURN_SQL, person.id, body.conversation_id, body.turn, rating,
                                      reasons, comment, json.dumps(af.turn_snapshot(entry)), conv["model"])
        else:
            if not body.artifact_id or body.artifact_version is None:
                raise _fail(422, "Say which artifact version you are rating.")
            art = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", body.artifact_id)
            from routers import ask_artifacts as _art
            if not await _art.readable(person, art):
                raise _fail(404, "no such artifact")
            v = await conn.fetchrow("SELECT n, content FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                    body.artifact_id, body.artifact_version)
            if v is None:
                raise _fail(404, "no such version")
            row = await conn.fetchrow(af.UPSERT_ARTIFACT_SQL, person.id, body.artifact_id, body.artifact_version,
                                      rating, reasons, comment, json.dumps(af.artifact_snapshot(art, dict(v))))
    finally:
        await conn.close()
    logger.info("[feedback] %s rated %s (%s)", person.id, body.kind, rating)
    return _ok({"feedback": af.summary(row)}, 201)


@router.get("/mine", summary="The signed-in person's ratings and what became of each")
async def mine(request: Request):
    person = await ask._person(request)
    conn = await _conn()
    try:
        rows = await conn.fetch("SELECT * FROM ask_feedback WHERE person_id = $1 ORDER BY updated_at DESC LIMIT 500",
                                person.id)
    finally:
        await conn.close()
    return _ok({"feedback": [af.summary(r) for r in rows], "reasons": af.REASONS})


@router.post("/{feedback_id}/withdraw", summary="Withdraw one of your ratings: it and its copy are deleted")
async def withdraw(request: Request, feedback_id: int = Path(..., ge=1, le=9_000_000_000_000_000)):
    person = await ask._person(request)
    conn = await _conn()
    try:
        gone = await conn.fetchval("DELETE FROM ask_feedback WHERE id = $1 AND person_id = $2 RETURNING id",
                                   feedback_id, person.id)
    finally:
        await conn.close()
    if gone is None:
        raise _fail(404, "no such rating")
    return _ok({"withdrawn": True})


async def forget_person(person_id: int, account: bool) -> int:
    """Owner decision 7: clearing one's chat history KEEPS one's ratings (each holds its own copy
    of the turn, so the review record stands); deleting the ACCOUNT deletes them."""
    if not account:
        return 0
    conn = await _conn()
    try:
        gone = await conn.fetch("DELETE FROM ask_feedback WHERE person_id = $1 RETURNING id", person_id)
    finally:
        await conn.close()
    return len(gone)


def _json(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


@public_router.get("/summary", summary="What people tell us about Ask Databook: counts and accepted themes (public)")
async def summary():
    """The Ops site's summary (owner decision 3): by week, the ratings and the share 👍 (the count
    always beside the share), the reasons given, and the themes an admin ACCEPTED with the tasks
    they became. Never a comment, a turn, a name, or a theme still an AI draft. An internal
    failure is a 503 no-store, never an empty 200 (CLAUDE.md)."""
    try:
        conn = await _conn()
    except Exception as e:  # noqa: BLE001 - the page says it is unavailable
        logger.error("[feedback] summary unavailable: %s", type(e).__name__)
        return JSONResponse({"detail": "unavailable"}, status_code=503, headers=NO_STORE)
    try:
        weeks = await conn.fetch(af.SUMMARY_WEEKLY_SQL, af.SUMMARY_WEEKS)
        reasons = await conn.fetch(af.SUMMARY_REASONS_SQL, af.SUMMARY_WEEKS)
        themes = await conn.fetch(af.SUMMARY_THEMES_SQL)
    except Exception as e:  # noqa: BLE001
        logger.error("[feedback] summary query failed: %s", type(e).__name__)
        return JSONResponse({"detail": "unavailable"}, status_code=503, headers=NO_STORE)
    finally:
        await conn.close()
    total = sum(int(w["ratings"]) for w in weeks)
    up = sum(int(w["up"]) for w in weeks)
    return {
        "weeks_shown": af.SUMMARY_WEEKS,
        "total": {"ratings": total, "up": up, "share_up": round(up / total, 3) if total else None},
        "weeks": [{"week": w["week"].isoformat(), "ratings": int(w["ratings"]), "up": int(w["up"]),
                   "share_up": round(int(w["up"]) / int(w["ratings"]), 3) if w["ratings"] else None} for w in weeks],
        "reasons": [{"reason": r["reason"], "label": af.REASONS.get(r["reason"], r["reason"]), "n": int(r["n"])}
                    for r in reasons if r["reason"] in af.REASONS],
        "themes": [{"title": t["title"], "tasks": list(t["tasks"] or []),
                    "accepted": t["decided_at"].date().isoformat() if t["decided_at"] else None} for t in themes],
        "as_of": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(timespec="seconds"),
    }
