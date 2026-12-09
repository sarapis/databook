"""Research on one Renewal Review contract, for the signed-in person
(docs/RENEWAL-REVIEW-RESEARCH-PLAN.md, PR 2). modules/reviewresearch.py holds the
tables and rules.

- `POST /contract-review/{id}/ai-questions`: the contract's AI-suggested questions,
  made once per version of its facts and then read from `review_question_ai`.
- `GET  /contract-review/{id}/evidence`: the person's saved evidence for it.
- `POST /contract-review/{id}/evidence`: save one of their own Ask answers as evidence.
- `POST /contract-review/{id}/evidence/{evidence_id}/remove`.
- `POST /contract-review/{id}/feedback`: "Not useful" about a question.
- `GET  /contract-review/{id}/review`: the person's own review, and (only once they
  have submitted one: owner decision 3) the totals and the reviews others published.
- `POST /contract-review/{id}/review`: submit or replace their review (PR 3).

⚠ Every endpoint needs a verified person holding the volunteer grant (owner,
2026-10-07, decision 8: all approved volunteers review), through `gate`. The AI call
costs money, so it too sits behind a person, never under the edge-cached `/oce/`.
⚠ Not `/review/…`: routers/review.py owns that prefix for the review queues.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re

from fastapi import APIRouter, Body, Header, HTTPException, Path, Request
from pydantic import BaseModel, Field

from modules import contractreviews as cv
from modules import reviewresearch as rr
from modules import typedrecords
from modules.errfmt import exc_str
from postgrex import PostgresModelAsync
from routers.org_admin import gate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/contract-review", tags=["Contract review research"])

CONTRACT_ID = r"^[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}$"
AI_TIMEOUT_S = 20
_ensured = False


async def _ensure():
    global _ensured
    if not _ensured:
        from routers import answers
        await answers._ensure()          # evidence joins answer_record
        for stmt in [s.strip() for s in (rr.DDL + ";" + cv.DDL).split(";") if s.strip()]:
            await PostgresModelAsync.execute(stmt)
        dupes = await cv.ensure_one_live(PostgresModelAsync.select_safe, PostgresModelAsync.execute)
        if dupes:
            logger.error("contract-review: %d person/contract pair(s) hold two live reviews, so the "
                         "one-live-review index is not created; supersede the older of each: %s",
                         len(dupes), dupes[:20])
        _ensured = True


# Renewal reviews are Digital Services' Opportunities task: its MEMBERS do them
# (docs/ACCESS-MODEL-PLAN.md §4.2), not everyone signed in (D10 opens contributing only).
PROJECT = "digital-services"


async def _reviewer(request: Request):
    _, person = await gate(request, "person")
    if person is None or not person.may("member", project=PROJECT):
        raise HTTPException(status_code=403, detail="this is Digital Services' work: its members do it")
    return person


async def _contract(contract_id: str) -> dict:
    """The queue's own row and questions (routers/oce.get_review_contract), or 404."""
    from routers import oce
    data = await oce.get_review_contract(contract_id)
    if not data.get("contract"):
        raise HTTPException(status_code=404, detail="not in the Renewal Review Queue")
    return data


# ── AI-suggested questions ──────────────────────────────────────────────────

async def _generate(row: dict, existing: list[str]) -> list[dict]:
    """One model call. Raises on any failure; the caller decides what the page shows."""
    from google import genai
    from google.genai import types
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    client = genai.Client(api_key=key)
    resp = await asyncio.wait_for(client.aio.models.generate_content(
        model=rr.MODEL, contents=rr.prompt(row, existing),
        config=types.GenerateContentConfig(system_instruction=rr.INSTRUCTION,
                                           response_mime_type="application/json",
                                           response_schema=rr.SCHEMA, temperature=0.2)),
        timeout=AI_TIMEOUT_S)
    return rr.clean(resp.text or "", existing, master=(row.get("amount_kind") == "ceiling"))


async def _ai_questions_for(data: dict) -> dict:
    """The contract's AI-suggested questions: cached per version of its facts, made
    by the model on the first ask (owner decision 5). Shared by the page and MCP."""
    row = data["contract"]
    sha = typedrecords.sha256_hex(typedrecords.snapshot_bytes(row))
    cached = await PostgresModelAsync.select_safe(
        "SELECT questions FROM review_question_ai WHERE contract_id = $1 AND content_sha256 = $2",
        [row["contract_id"], sha])
    if cached:
        qs = cached[0]["questions"]
        return {"questions": json.loads(qs) if isinstance(qs, str) else qs, "generated": False}
    existing = [q["text"] for q in data.get("questions") or []]
    try:
        questions = await _generate(row, existing)
    except Exception as e:
        # The page renders the flag questions without these and says so; nothing is
        # cached, so the next open tries again.
        logger.warning("contract-review: AI questions for %s failed: %s", row["contract_id"], exc_str(e))
        return {"questions": [], "generated": False, "unavailable": True}
    await PostgresModelAsync.execute(
        """INSERT INTO review_question_ai (contract_id, content_sha256, questions, model, prompt_version)
           VALUES ($1, $2, $3::jsonb, $4, $5) ON CONFLICT (contract_id, content_sha256) DO NOTHING""",
        [row["contract_id"], sha, json.dumps(questions), rr.MODEL, rr.PROMPT_VERSION])
    logger.info("contract-review: %d AI questions made for %s", len(questions), row["contract_id"])
    return {"questions": questions, "generated": True}


@router.post("/{contract_id}/ai-questions", summary="The contract's AI-suggested questions (made once per version of its facts)")
async def ai_questions(request: Request, contract_id: str = Path(..., pattern=CONTRACT_ID)):
    await _reviewer(request)
    await _ensure()
    return await _ai_questions_for(await _contract(contract_id))


# ── evidence ────────────────────────────────────────────────────────────────

class EvidenceIn(BaseModel):
    record_id: int = Field(..., ge=1, le=2_147_483_647)
    question_id: str = Field(..., min_length=1, max_length=60, pattern=r"^[a-z0-9_-]+$")


async def _evidence(person_id: int, contract_id: str) -> list[dict]:
    rows = await PostgresModelAsync.select_safe(
        """SELECT e.id, e.question_id, e.question_text, e.answer_record_id, e.saved_at,
                  a.question AS answer_question
             FROM review_evidence e
             LEFT JOIN answer_record a ON a.id = e.answer_record_id
            WHERE e.person_id = $1 AND e.contract_id = $2 AND e.removed_at IS NULL
            ORDER BY e.saved_at""", [person_id, contract_id])
    return [{"id": r["id"], "question_id": r["question_id"], "question_text": r["question_text"],
             "record_id": r["answer_record_id"], "answer_question": r["answer_question"],
             "saved_at": r["saved_at"].isoformat()} for r in rows]


@router.get("/{contract_id}/evidence", summary="The person's saved evidence for this contract")
async def list_evidence(request: Request, contract_id: str = Path(..., pattern=CONTRACT_ID)):
    person = await _reviewer(request)
    await _ensure()
    return {"evidence": await _evidence(person.id, contract_id)}


async def _save_evidence(person_id: int, contract_id: str, record_id: int, question_id: str) -> list:
    """Save one of the person's OWN answers as evidence for one of the contract's
    questions (flag, every-contract, or AI). Shared by the page and MCP."""
    own = await PostgresModelAsync.select_safe(
        "SELECT id FROM answer_record WHERE id = $1 AND person_id = $2", [record_id, person_id])
    if not own:
        # Someone else's answer reads exactly like a missing one.
        raise HTTPException(status_code=404, detail="no such answer")
    data = await _contract(contract_id)
    q = next((q for q in data.get("questions") or [] if q["id"] == question_id), None)
    if q is None and question_id.startswith("ai-"):
        ai = await PostgresModelAsync.select_safe(
            "SELECT questions FROM review_question_ai WHERE contract_id = $1 ORDER BY created_at DESC LIMIT 1",
            [data["contract"]["contract_id"]])
        if ai:
            qs = ai[0]["questions"]
            q = next((x for x in (json.loads(qs) if isinstance(qs, str) else qs) if x["id"] == question_id), None)
    if q is None:
        raise HTTPException(status_code=404, detail="no such question for this contract")
    await PostgresModelAsync.execute(
        """INSERT INTO review_evidence (person_id, contract_id, question_id, question_text, answer_record_id)
           VALUES ($1, $2, $3, $4, $5) ON CONFLICT DO NOTHING""",
        [person_id, data["contract"]["contract_id"], q["id"], q["text"], record_id])
    return await _evidence(person_id, data["contract"]["contract_id"])


@router.post("/{contract_id}/evidence", summary="Save one of your own Ask answers as evidence")
async def save_evidence(body: EvidenceIn, request: Request, contract_id: str = Path(..., pattern=CONTRACT_ID)):
    person = await _reviewer(request)
    await _ensure()
    return {"evidence": await _save_evidence(person.id, contract_id, body.record_id, body.question_id)}


@router.post("/{contract_id}/evidence/{evidence_id}/remove", summary="Remove a piece of your evidence")
async def remove_evidence(request: Request, contract_id: str = Path(..., pattern=CONTRACT_ID),
                          evidence_id: int = Path(..., ge=1, le=2_147_483_647)):
    person = await _reviewer(request)
    await _ensure()
    rows = await PostgresModelAsync.select_safe(
        """UPDATE review_evidence SET removed_at = now()
            WHERE id = $1 AND person_id = $2 AND contract_id = $3 AND removed_at IS NULL RETURNING id""",
        [evidence_id, person.id, contract_id])
    if not rows:
        raise HTTPException(status_code=404, detail="no such evidence")
    return {"evidence": await _evidence(person.id, contract_id)}


class FeedbackIn(BaseModel):
    question_id: str = Field(..., min_length=1, max_length=60, pattern=r"^[a-z0-9_-]+$")
    record_id: int | None = Field(None, ge=1, le=2_147_483_647)
    useful: bool = False


@router.post("/{contract_id}/feedback", summary="Say a question (or the answer it led to) was not useful")
async def feedback(body: FeedbackIn, request: Request, contract_id: str = Path(..., pattern=CONTRACT_ID)):
    person = await _reviewer(request)
    await _ensure()
    await PostgresModelAsync.execute(
        """INSERT INTO review_question_feedback (person_id, contract_id, question_id, answer_record_id, useful)
           VALUES ($1, $2, $3, $4, $5)""",
        [person.id, contract_id, body.question_id, body.record_id, body.useful])
    return {"ok": True}


# ── the review (PR 3) ───────────────────────────────────────────────────────

def _counts_directly(person) -> bool:
    """A reviewer of the queue, an admin, or a volunteer trusted for it: their review
    counts at once. Everyone else's waits for a moderator (owner decision 8)."""
    return person.may("trusted", cv.QUEUE) or person.may("reviewer", cv.QUEUE)


def _review_out(r: dict) -> dict:
    return {k: (r[k].isoformat() if hasattr(r[k], "isoformat") else r[k])
            for k in ("id", "recommendation", "value_for_money", "oss_opportunity", "oss_alternative",
                      "oss_link", "proprietary_alt", "confidence", "rationale", "evidence_ids",
                      "publish", "status", "created_at")}


async def _credits(person_ids) -> dict:
    """Display names for people who opted in to public credit; everyone else is
    "a Databook User" (decision 10). A failed lookup credits nobody by name."""
    out = {}
    try:
        from modules import useridentity
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            for r in await acc.fetch("SELECT id, display_name, public_attribution FROM person "
                                     "WHERE id = ANY($1::bigint[])", sorted(set(person_ids))):
                if r["public_attribution"]:
                    out[r["id"]] = r["display_name"]
    except Exception as e:
        logger.warning("contract-review: credit names unavailable: %s", exc_str(e))
    return out


async def reviews_of(conn, person_id: int, limit: int) -> list:
    """The person's own reviews, newest first: what the /my dashboard lists as their activity
    (routers/review.py). ⚠ The one reader of `contract_review` outside this router's own
    endpoints and the moderation queue (test_opportunities_workspace.py): the Workspace
    reads a superseded store through its owner, never around it."""
    if not await conn.fetchval("SELECT to_regclass('contract_review') IS NOT NULL"):
        return []
    return [dict(r) for r in await conn.fetch(
        """SELECT contract_id, recommendation, status, created_at FROM contract_review
            WHERE person_id = $1 AND status <> 'superseded'
            ORDER BY created_at DESC LIMIT $2""", person_id, limit)]


@router.get("/{contract_id}/review", summary="Your review of this contract, and others' once you have submitted yours")
async def my_review(request: Request, contract_id: str = Path(..., pattern=CONTRACT_ID)):
    person = await _reviewer(request)
    await _ensure()
    mine = await PostgresModelAsync.select_safe(
        """SELECT * FROM contract_review WHERE person_id = $1 AND contract_id = $2
            AND status <> 'superseded' ORDER BY created_at DESC LIMIT 1""", [person.id, contract_id])
    others = None
    # ⚠ Owner decision 3: nobody sees another person's review of a contract until
    # they have submitted their own. A dismissed or voided review does not open it.
    if mine and mine[0]["status"] in ("pending", "accepted", "rejected"):
        rows = await PostgresModelAsync.select_safe(
            """SELECT * FROM contract_review WHERE contract_id = $1 AND status = 'accepted'
                ORDER BY created_at""", [contract_id])
        published = [r for r in rows if r["publish"] and r["person_id"] != person.id]
        names = await _credits([r["person_id"] for r in published])
        others = {"summary": cv.summarize(rows),
                  "published": [{**_review_out(r), "credit": names.get(r["person_id"], "a Databook User")}
                                for r in published]}
    return {"mine": _review_out(mine[0]) if mine else None, "others": others,
            "recommendations": cv.RECOMMENDATIONS, "confidence": cv.CONFIDENCE,
            "counts_directly": _counts_directly(person), "min_raters": cv.MIN_RATERS}


async def _submit(person, contract_id: str, body: dict, via: str) -> dict:
    """Submit or replace the person's review. Shared by the page (via 'page') and MCP
    (via 'mcp': the review was written with the person's own AI tool)."""
    data = await _contract(contract_id)
    row = data["contract"]
    own = {e["id"] for e in await _evidence(person.id, row["contract_id"])}
    try:
        review = cv.validate(body, own)
    except cv.Invalid as e:
        raise HTTPException(status_code=422, detail=str(e))
    status = "accepted" if _counts_directly(person) else "pending"
    sha = typedrecords.sha256_hex(typedrecords.snapshot_bytes(row))
    # One statement: the person's earlier review is superseded exactly when the new
    # one lands (a second review replaces the first; it never stacks).
    try:
        rows = await PostgresModelAsync.select_safe(
            """WITH old AS (
                   UPDATE contract_review SET status = 'superseded'
                    WHERE person_id = $1 AND contract_id = $2 AND status IN ('pending', 'accepted')
                    RETURNING id)
               INSERT INTO contract_review (person_id, contract_id, content_sha256, recommendation,
                       value_for_money, oss_opportunity, oss_alternative, oss_link, proprietary_alt,
                       confidence, rationale, evidence_ids, publish, status, via)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12::bigint[], $13, $14, $15)
               RETURNING id""",
            [person.id, row["contract_id"], sha, review["recommendation"], review["value_for_money"],
             review["oss_opportunity"], review["oss_alternative"], review["oss_link"], review["proprietary_alt"],
             review["confidence"], review["rationale"], review["evidence_ids"], review["publish"], status, via])
    except Exception as exc:                            # noqa: BLE001 - only the one below; others re-raise
        if type(exc).__name__ != "UniqueViolationError":
            raise
        # Two submits at once: the one-live-review index refused the second (L24).
        raise HTTPException(409, "another review of this contract by you landed at the same "
                                 "moment; reload to see it, then submit again to replace it")
    logger.info("contract-review: review %s of %s by person %s (%s, via %s)", rows[0]["id"], row["contract_id"],
                person.id, status, via)
    return {"id": rows[0]["id"], "status": status}


@router.post("/{contract_id}/review", summary="Submit (or replace) your review of this contract")
async def submit_review(request: Request, body: dict = Body(...), contract_id: str = Path(..., pattern=CONTRACT_ID)):
    person = await _reviewer(request)
    await _ensure()
    return await _submit(person, contract_id, body, "page")




# ── the MCP route (PR 7): research with your own AI tool ─────────────────────
#
# Owner, 2026-10-07: the whole review can be done from Claude Code, Claude Desktop or
# any MCP client, with the person's own model and no Databook chat quota. The MCP
# server proves the person by their personal key (mcp_key) and calls these with its
# own key (X-MCP-Record-Key, as /provenance/mcp-answers does). Each re-checks that the
# key is still that person's and in force, and that the person may review.

class McpCall(BaseModel):
    person_id: int = Field(..., ge=1, le=9_223_372_036_854_775_807)
    key_id: int = Field(..., ge=1, le=9_223_372_036_854_775_807)


async def _mcp_person(key_header, call: McpCall):
    from modules import apikey, useridentity
    if not apikey.ok(key_header, None, os.environ.get("MCP_RECORD_KEY", "")):
        raise HTTPException(status_code=401, detail="MCP record key required")
    from routers import mcp_keys
    await mcp_keys._ensure()
    key = await PostgresModelAsync.select_safe(
        "SELECT 1 FROM mcp_key WHERE id = $1 AND person_id = $2 AND revoked_at IS NULL", [call.key_id, call.person_id])
    if not key:
        raise HTTPException(status_code=403, detail="no such active key for that person")
    person = await useridentity.person_by_id(call.person_id)
    if person is None or not person.may("member", project=PROJECT):
        raise HTTPException(status_code=403, detail=(
            "reviewing contracts is Digital Services' work: join it at https://databook.nyc/sites/digital-services"))
    return person


@router.post("/mcp/{contract_id}/brief", summary="Everything a reviewer needs, for the MCP server")
async def mcp_brief(call: McpCall, contract_id: str = Path(..., pattern=CONTRACT_ID),
                    x_mcp_record_key: str = Header(None, alias="X-MCP-Record-Key")):
    person = await _mcp_person(x_mcp_record_key, call)
    await _ensure()
    data = await _contract(contract_id)
    ai = await _ai_questions_for(data)
    cid = data["contract"]["contract_id"]
    mine = await PostgresModelAsync.select_safe(
        """SELECT * FROM contract_review WHERE person_id = $1 AND contract_id = $2
            AND status <> 'superseded' ORDER BY created_at DESC LIMIT 1""", [person.id, cid])
    return {"contract": data["contract"], "snapshot": data.get("snapshot"),
            "questions": (data.get("questions") or []) + ai["questions"],
            "ai_unavailable": bool(ai.get("unavailable")),
            "evidence": await _evidence(person.id, cid),
            "review": _review_out(mine[0]) if mine else None,
            "recommendations": cv.RECOMMENDATIONS, "confidence": cv.CONFIDENCE}


class McpEvidence(McpCall):
    record_id: int = Field(..., ge=1, le=2_147_483_647)
    question_id: str = Field(..., min_length=1, max_length=60, pattern=r"^[a-z0-9_-]+$")


@router.post("/mcp/{contract_id}/evidence", summary="Save an answer the person filed as evidence, for the MCP server")
async def mcp_evidence(call: McpEvidence, contract_id: str = Path(..., pattern=CONTRACT_ID),
                       x_mcp_record_key: str = Header(None, alias="X-MCP-Record-Key")):
    person = await _mcp_person(x_mcp_record_key, call)
    await _ensure()
    return {"evidence": await _save_evidence(person.id, contract_id, call.record_id, call.question_id)}


class McpReview(McpCall):
    review: dict


@router.post("/mcp/{contract_id}/review", summary="Submit the person's review, for the MCP server")
async def mcp_review(call: McpReview, contract_id: str = Path(..., pattern=CONTRACT_ID),
                     x_mcp_record_key: str = Header(None, alias="X-MCP-Record-Key")):
    person = await _mcp_person(x_mcp_record_key, call)
    await _ensure()
    return await _submit(person, contract_id, call.review, "mcp")


# ── the public community view (PR 5) ────────────────────────────────────────

async def community(contract_id: str) -> dict:
    """What the PUBLIC contract page shows (owner, 2026-10-07: on the public page,
    accepting that a volunteer could read it before reviewing). Accepted reviews only:
    the totals once cv.MIN_RATERS people's count, the reviews their authors chose to
    publish (credited by choice), and the latest signed summary record. ⚠ Not an
    endpoint of this router (every one of those needs a volunteer): routers/oce.py
    serves it, edge-cached like the rest of /oce/."""
    await _ensure()
    rows = await PostgresModelAsync.select_safe(
        "SELECT * FROM contract_review WHERE contract_id = $1 AND status = 'accepted' ORDER BY created_at",
        [contract_id])
    published = [r for r in rows if r["publish"]]
    names = await _credits([r["person_id"] for r in published]) if published else {}
    record = None
    ok = await PostgresModelAsync.select_safe("SELECT to_regclass('typed_record') IS NOT NULL AS ok")
    if ok and ok[0]["ok"]:
        from modules import typedrecords
        prefix = typedrecords.summary_prefix(contract_id) + "%"
        rec = await PostgresModelAsync.select_safe(
            """SELECT subject, envelope_hash, created_at FROM typed_record
                WHERE kind = 'summary' AND subject LIKE $1 ORDER BY created_at DESC LIMIT 1""", [prefix])
        if rec:
            record = {"name": rec[0]["subject"], "hash": rec[0]["envelope_hash"],
                      "signed_at": rec[0]["created_at"].date().isoformat()}
    return {"summary": cv.summarize(rows),
            "published": [{k: v for k, v in {**_review_out(r), "credit": names.get(r["person_id"], "a Databook User")}.items()
                           if k not in ("evidence_ids", "status", "id")} for r in published],
            "recommendations": cv.RECOMMENDATIONS, "min_raters": cv.MIN_RATERS, "record": record}
