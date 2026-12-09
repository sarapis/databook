"""The one-chat view (docs/ONE-CHAT-PLAN.md S0): a person's Databook chats shown as ONE
conversation, a line where each topic starts.

- GET  /ask/stream               the person's Databook topics, oldest first (the view draws them)
- POST /ask/stream/{id}/join     "Same topic as before": fold a topic into the one before it
- GET  /ask/view, POST /ask/view Basic or Advanced AI view (owner, decision 2), chosen in Account

Underneath, a topic is an ordinary `ask_conversation` (routers/ask.py): cost, privacy,
deletion and ratings keep working, and the Advanced view lists the same rows as chats. The
stream is Databook's own: no project chat (S3 brings project streams), no artifact thread,
nothing archived. Which topic a question joins is decided by the api's redeem (ask.py
LATEST_TOPIC_SQL) and the chat service (agent/topic.py), never by the page.

⚠ Every route is the signed-in person's own (ask._person); someone else's topic reads as
missing, as everywhere in Ask.
"""
from __future__ import annotations

import datetime
import json
import logging
from typing import Literal

from fastapi import APIRouter, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from postgrex import PostgresModelAsync
from routers import ask
from routers import project_sites as psr

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ask", tags=["Ask Databook"])

STREAM_TOPICS = 30          # the newest topics drawn; older ones stay in the Advanced view's list
# Decision 2's open default, as the plan assumed it: someone who had chats before the one-chat
# view existed keeps the list they know (Advanced); everyone else starts on Basic. Either
# changes it in Account.
VIEW_CUTOVER = datetime.datetime(2026, 11, 25, tzinfo=datetime.timezone.utc)
VIEWS = ("basic", "advanced")

# The person's Databook topics, by last use: the latest is the one the next question continues.
STREAM_SQL = """
SELECT id, title, turns, model, transcript, created_at, updated_at FROM ask_conversation
WHERE person_id = $1 AND project IS NULL AND artifact_id IS NULL AND archived_at IS NULL
ORDER BY updated_at DESC, id DESC LIMIT $2
"""
VIEW_SQL = """
SELECT (SELECT view FROM ask_view WHERE person_id = $1) AS chosen,
       EXISTS (SELECT 1 FROM ask_conversation WHERE person_id = $1 AND created_at < $2) AS chatted_before
"""
SET_VIEW_SQL = """
INSERT INTO ask_view (person_id, view) VALUES ($1, $2)
ON CONFLICT (person_id) DO UPDATE SET view = EXCLUDED.view, updated_at = now()
RETURNING view
"""


def _ok(body: dict) -> JSONResponse:
    return JSONResponse(body, headers={"Cache-Control": "private, no-store"})


def default_view(chatted_before: bool) -> str:
    return "advanced" if chatted_before else "basic"


async def view_of(person_id: int) -> dict:
    rows = await PostgresModelAsync.select_safe(VIEW_SQL, [person_id, VIEW_CUTOVER])
    r = rows[0] if rows else {}
    chosen = r.get("chosen")
    if chosen in VIEWS:
        return {"view": chosen, "chosen": True}
    return {"view": default_view(bool(r.get("chatted_before"))), "chosen": False}


@router.get("/view", summary="The signed-in person's AI view: Basic (one conversation) or Advanced (chats)")
async def get_view(request: Request):
    person = await ask._person(request)
    await ask._ensure()
    return _ok(await view_of(person.id))


class ViewIn(BaseModel):
    view: Literal["basic", "advanced"]


@router.post("/view", summary="Choose Basic or Advanced AI view (Account)")
async def set_view(request: Request, body: ViewIn):
    person = await ask._person(request)
    await ask._ensure()
    rows = await PostgresModelAsync.select_safe(SET_VIEW_SQL, [person.id, body.view])
    return _ok({"view": rows[0]["view"] if rows else body.view, "chosen": True})


def _topic(r) -> dict:
    return {"id": r["id"], "title": r["title"], "turns": r["turns"],
            "created_at": str(r["created_at"]), "updated_at": str(r["updated_at"]),
            "transcript": ask._json(r["transcript"]) or []}


@router.get("/stream", summary="The signed-in person's Databook topics as one conversation, oldest first")
async def stream(request: Request):
    person = await ask._person(request)
    await ask._ensure()
    rows = await PostgresModelAsync.select_safe(STREAM_SQL, [person.id, STREAM_TOPICS + 1])
    more = len(rows) > STREAM_TOPICS
    topics = [_topic(r) for r in rows[:STREAM_TOPICS]]
    topics.reverse()
    return _ok({"topics": topics, "more": more})


# ── "Same topic as before" (§7.3): repair a wrong split ──────────────────────
# The topic and the one before it (by last use, as the stream draws them), both the person's
# own Databook topics, locked for the fold.
JOIN_PAIR_SQL = """
SELECT id, turns, transcript, history, model, updated_at FROM ask_conversation
WHERE person_id = $2 AND project IS NULL AND artifact_id IS NULL AND archived_at IS NULL
  AND (id = $1 OR (updated_at, id) < (SELECT updated_at, id FROM ask_conversation WHERE id = $1 AND person_id = $2))
ORDER BY (id = $1) DESC, updated_at DESC, id DESC LIMIT 2
FOR UPDATE
"""
JOIN_UPDATE_SQL = """
UPDATE ask_conversation SET turns = $2, transcript = $3::jsonb, history = $4::jsonb,
    updated_at = greatest(updated_at, $5)
WHERE id = $1
"""
# Rows that name a topic's turn, moved with it (each only where its table exists).
JOIN_MOVES = (
    ("answer_record", "UPDATE answer_record SET conversation_id = $1, turn = turn + $3 "
                      "WHERE conversation_id = $2 AND person_id = $4"),
    ("ask_feedback", "UPDATE ask_feedback SET conversation_id = $1, turn = turn + $3 "
                     "WHERE conversation_id = $2 AND person_id = $4"),
    ("ask_artifact", "UPDATE ask_artifact SET origin_conversation = $1, origin_turn = origin_turn + $3 "
                     "WHERE origin_conversation = $2 AND owner_person_id = $4"),
)


def _openai_shaped(history) -> bool:
    """agent/chat.py load_history's test: an OpenRouter history has a message with content,
    tool_calls or tool_call_id; a Gemini one has only role and parts."""
    return any(isinstance(d, dict) and {"content", "tool_calls", "tool_call_id"} & set(d) for d in history or [])


def joined_history(earlier, later) -> list:
    """Both histories, in order, when they are the same provider's; else the later topic's
    alone (agent/chat.py would drop a mixed one whole)."""
    earlier, later = list(earlier or []), list(later or [])
    if earlier and later and _openai_shaped(earlier) != _openai_shaped(later):
        return later
    return earlier + later


def joined_transcript(earlier, later, offset: int) -> list:
    """The later topic's entries after the earlier one's, each turn renumbered by `offset`."""
    out = list(earlier or [])
    for e in later or []:
        if isinstance(e, dict) and isinstance(e.get("turn"), int):
            e = {**e, "turn": e["turn"] + offset}
        out.append(e)
    return out


@router.post("/stream/{conversation_id}/join", summary="Same topic as before: fold this topic into the one before it")
async def join(request: Request, conversation_id: str = Path(..., pattern=ask.CONVERSATION_ID)):
    person = await ask._person(request)
    await ask._ensure()
    conn = await psr._conn()
    try:
        async with conn.transaction():
            rows = [dict(r) for r in await conn.fetch(JOIN_PAIR_SQL, conversation_id, person.id)]
            if not rows or rows[0]["id"] != conversation_id:
                raise HTTPException(status_code=404, detail="no such topic")
            if len(rows) < 2:
                raise HTTPException(status_code=409, detail="There is no earlier topic to join.")
            later, earlier = rows
            if (earlier.get("model") or ask.LEGACY_CONVERSATION_MODEL) != (later.get("model") or ask.LEGACY_CONVERSATION_MODEL):
                raise HTTPException(status_code=409, detail="These two topics were answered by different models.")
            offset = int(earlier["turns"])
            await conn.execute(JOIN_UPDATE_SQL, earlier["id"], offset + int(later["turns"]),
                               json.dumps(joined_transcript(ask._json(earlier["transcript"]),
                                                            ask._json(later["transcript"]), offset)),
                               json.dumps(joined_history(ask._json(earlier["history"]), ask._json(later["history"]))),
                               later["updated_at"])
            for table, sql in JOIN_MOVES:
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table):
                    await conn.execute(sql, earlier["id"], later["id"], offset, person.id)
            await conn.execute("DELETE FROM ask_conversation WHERE id = $1 AND person_id = $2", later["id"], person.id)
    finally:
        await conn.close()
    logger.info("[ask] person %s joined a topic into the one before it", person.id)
    return _ok({"joined_into": earlier["id"], "turns": offset + int(later["turns"])})
