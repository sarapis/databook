"""Personal MCP keys (owner, 2026-10-06): a signed-in person's key for Databook's
public MCP server, so their own AI tool (Claude Code, a script) gets a higher rate
limit than an anonymous caller, is attributable, and can be revoked in one click.

The MCP stays OPEN without a key (a claude.ai connector cannot send one); a key
only lifts the limit. nginx keys the MCP rate limit on it (nginx/conf.d, `mcp_key`
zone) and the MCP server checks it on every request (serve_mcp.py): an unknown or
revoked key is refused (401), never silently treated as anonymous.

As the signed-in PERSON (Laravel's adminReq):
  GET  /account/mcp-keys               their keys (never the secret: only its start)
  POST /account/mcp-keys               a new key, returned ONCE
  POST /account/mcp-keys/{id}/revoke   revoke one of their own
  GET  /account/mcp-keys/answers       the answers they filed from their own AI tool

⚠ A key is only ever stored as its SHA-256 (like Ask tickets). The table is
readable by the MCP's read-only role (databook_mcp), which checks keys and nothing else.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
from typing import Optional

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from postgrex import PostgresModelAsync
from routers.org_admin import gate

logger = logging.getLogger(__name__)
# ⚠ NOT under /mcp…: nginx's `location /mcp` is a PREFIX match on the api host and
# would send /mcp-keys to the MCP server.
router = APIRouter(prefix="/account/mcp-keys", tags=["MCP keys"])

PREFIX = "dbk_"
MAX_ACTIVE = 5
MCP_ROLE = "databook_mcp"

DDL = f"""
CREATE TABLE IF NOT EXISTS mcp_key (
    id          BIGSERIAL PRIMARY KEY,
    person_id   BIGINT NOT NULL,
    key_hash    CHAR(64) NOT NULL UNIQUE,
    shown       TEXT NOT NULL,              -- the first characters, to recognise it by
    label       TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS mcp_key_person ON mcp_key (person_id);
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{MCP_ROLE}') THEN
    GRANT SELECT ON mcp_key TO {MCP_ROLE};
  END IF;
END $$;
"""
_ensured = False


async def _ensure():
    global _ensured
    if not _ensured:
        await PostgresModelAsync.execute(DDL)
        _ensured = True


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def _person(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(status_code=403, detail="this needs a signed-in person")
    # Any approved person (the Workspace's volunteers and up): the same people who may ask.
    if not person.may("volunteer"):
        raise HTTPException(status_code=403, detail="MCP keys are for approved accounts")
    return person


def _row(r) -> dict:
    return {"id": r["id"], "label": r["label"], "shown": r["shown"], "created_at": str(r["created_at"]),
            "revoked_at": str(r["revoked_at"]) if r["revoked_at"] else None}


@router.get("", summary="The signed-in person's MCP keys (never the secret)")
async def my_keys(request: Request):
    person = await _person(request)
    await _ensure()
    rows = await PostgresModelAsync.select_safe(
        "SELECT id, label, shown, created_at, revoked_at FROM mcp_key WHERE person_id = $1 "
        "ORDER BY revoked_at IS NOT NULL, created_at DESC", [person.id])
    return JSONResponse({"keys": [_row(r) for r in rows], "max_active": MAX_ACTIVE},
                        headers={"Cache-Control": "private, no-store"})


class NewKeyIn(BaseModel):
    label: Optional[str] = Field(None, max_length=80)


@router.post("", summary="A new MCP key for the signed-in person, returned once")
async def new_key(request: Request, body: NewKeyIn):
    person = await _person(request)
    await _ensure()
    active = await PostgresModelAsync.select_safe(
        "SELECT count(*)::int AS n FROM mcp_key WHERE person_id = $1 AND revoked_at IS NULL", [person.id])
    if active and active[0]["n"] >= MAX_ACTIVE:
        return JSONResponse({"code": "too_many", "detail": f"You can hold {MAX_ACTIVE} keys. Revoke one first."},
                            status_code=409)
    key = PREFIX + secrets.token_urlsafe(32)
    label = " ".join((body.label or "").split())[:80] or "My AI tool"
    rows = await PostgresModelAsync.select_safe(
        "INSERT INTO mcp_key (person_id, key_hash, shown, label) VALUES ($1, $2, $3, $4) "
        "RETURNING id, label, shown, created_at, revoked_at", [person.id, key_hash(key), key[:12], label])
    logger.info("mcp key %s created for person %s", rows[0]["id"], person.id)
    return JSONResponse({"key": key, **_row(rows[0])}, headers={"Cache-Control": "no-store"})


@router.get("/answers", summary="The answers the signed-in person filed from their own AI tool")
async def my_filed_answers(request: Request, limit: int = Query(20, ge=1, le=100)):
    """Newest first: what file_answer filed with their keys (routers/answers.py,
    client 'mcp:<key start>'), private or published, and how many filed today."""
    person = await _person(request)
    from routers import answers, ask
    await answers._ensure()
    rows = await PostgresModelAsync.select_safe(
        "SELECT id, created_at, question, visibility, client, "
        "coalesce(jsonb_array_length(removed), 0) AS removed FROM answer_record "
        "WHERE person_id = $1 AND client LIKE 'mcp:%' ORDER BY created_at DESC LIMIT $2", [person.id, limit])
    today = await PostgresModelAsync.select_safe(
        "SELECT count(*)::int AS n FROM answer_record WHERE person_id = $1 AND client LIKE 'mcp:%' "
        "AND created_at >= ($2::date)::timestamp AT TIME ZONE 'America/New_York'", [person.id, ask.today()])
    return JSONResponse({
        "answers": [{"id": r["id"], "created_at": str(r["created_at"]), "question": r["question"],
                     "visibility": r["visibility"], "key": r["client"][len("mcp:"):], "removed": r["removed"]}
                    for r in rows],
        "today": today[0]["n"] if today else 0, "daily_limit": answers.mcp_daily_answers()},
        headers={"Cache-Control": "private, no-store"})


@router.post("/{key_id}/revoke", summary="Revoke one of the signed-in person's MCP keys")
async def revoke(request: Request, key_id: int = Path(..., ge=1, le=2_147_483_647)):
    person = await _person(request)
    await _ensure()
    rows = await PostgresModelAsync.select_safe(
        "UPDATE mcp_key SET revoked_at = now() WHERE id = $1 AND person_id = $2 AND revoked_at IS NULL "
        "RETURNING id", [key_id, person.id])
    # Someone else's key, or one already revoked, reads like a missing one.
    if not rows:
        raise HTTPException(status_code=404, detail="no such active key")
    return {"id": key_id, "revoked": True}


async def forget_person(person_id: int) -> int:
    """An account deleted on request: its keys go too (ask.forget_person calls this)."""
    await _ensure()
    rows = await PostgresModelAsync.select_safe("DELETE FROM mcp_key WHERE person_id = $1 RETURNING id", [person_id])
    return len(rows)
