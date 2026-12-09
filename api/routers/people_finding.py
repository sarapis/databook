"""Candidates to answer a project site's questions. Restricted: ADMINS ONLY.

⚠⚠ THE ONE READER of `people_finding_candidate` and `people_finding_event`
(modules/peoplefinding; docs/CIVIL-SERVICE-PEOPLE-FINDING.md, owner 2026-10-20). They
name people in their public roles, with the record that makes each a candidate, so
they are never on a public page, never in the MCP (peoplefinding.ensure REVOKEs them
from its role and checks), never in git.

Gated like a restricted admin panel: the app's credential AND a signed-in
admin's own grant; NOT under `/oce/` (edge-cached on the URL alone);
`Cache-Control: private, no-store` on every response.

  GET  /restricted/people-finding/{project}              the candidates, by addressee
  POST /restricted/people-finding/{project}              record a candidate
  POST /restricted/people-finding/{project}/{id}/status  move one (approve, invite, …)

Moving a candidate to `invited` sends nothing: it records that the owner invited them,
and only an approved candidate can be.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from modules import peoplefinding as pf
from routers import project_sites as psr
from routers.org_admin import gate, require_editor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/restricted/people-finding", tags=["People finding (restricted)"])

NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}
_ready = False
_lock = asyncio.Lock()


async def _admin(request: Request):
    """A signed-in admin, verified from their own token; anything else is a 403."""
    await require_editor(request)
    _, person = await gate(request, "admin")
    if person is None:
        raise HTTPException(status_code=403, detail="this page is for a signed-in admin")
    return person


async def _conn():
    global _ready
    conn = await psr._conn()
    if not _ready:
        try:
            async with _lock:
                if not _ready:
                    async with conn.transaction():
                        await pf.ensure(conn)
                    _ready = True
        except BaseException:
            await conn.close()   # a pooled connection: never strand it (performance #1434)
            raise
    return conn


async def _addressees(conn, project: str) -> dict:
    """The site's addressees as its config declares them: key -> name. A project with
    no site content is a 404."""
    row = await conn.fetchrow("SELECT config FROM project_site_content WHERE project = $1", project)
    if row is None:
        raise HTTPException(status_code=404, detail="no such project site")
    cfg = row["config"]
    cfg = json.loads(cfg) if isinstance(cfg, str) else (cfg or {})
    return {k: (v or {}).get("name") or k for k, v in (cfg.get("addressees") or {}).items()}


def _row(r) -> dict:
    d = dict(r)
    for k in ("found_at", "approved_at", "updated_at"):
        d[k] = str(d[k]) if d.get(k) else None
    d["history"] = json.loads(d["history"]) if isinstance(d.get("history"), str) else (d.get("history") or [])
    return d


_SELECT = """
    SELECT c.*, coalesce((SELECT json_agg(json_build_object(
               'from', e.from_status, 'to', e.to_status, 'by', e.by_who, 'note', e.note, 'at', e.at::text)
               ORDER BY e.at) FROM people_finding_event e WHERE e.candidate_id = c.id), '[]') AS history
    FROM people_finding_candidate c
"""


@router.get("/{project}", summary="The candidates for a project site's addressees")
async def candidates(request: Request, project: str = Path(..., pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")):
    await _admin(request)
    conn = await _conn()
    try:
        addressees = await _addressees(conn, project)
        rows = await conn.fetch(_SELECT + " WHERE c.project = $1 ORDER BY c.addressee, c.status, c.name", project)
    finally:
        await conn.close()
    out = [_row(r) for r in rows]
    counts: dict = {}
    for c in out:
        counts.setdefault(c["addressee"], {}).setdefault(c["status"], 0)
        counts[c["addressee"]][c["status"]] += 1
    return JSONResponse({"project": project, "addressees": addressees, "statuses": list(pf.STATUSES),
                         "transitions": pf.TRANSITIONS, "kinds": list(pf.KINDS),
                         "candidates": out, "counts": counts}, headers=NO_STORE)


class CandidateIn(BaseModel):
    addressee: str = Field(..., max_length=40)
    kind: str = Field(..., max_length=20)
    name: str = Field(..., max_length=200)
    role: Optional[str] = Field("", max_length=300)
    source_url: str = Field(..., max_length=1000)
    questions: Optional[str] = Field("", max_length=1000)
    contact: Optional[str] = Field("", max_length=500)
    note: Optional[str] = Field("", max_length=2000)


@router.post("/{project}", summary="Record a candidate, with the public record that makes them one")
async def add(request: Request, body: CandidateIn,
              project: str = Path(..., pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")):
    person = await _admin(request)
    conn = await _conn()
    try:
        try:
            rec = pf.clean(body.model_dump(), await _addressees(conn, project))
        except pf.Refused as exc:
            return JSONResponse({"code": "refused", "detail": str(exc)}, status_code=422, headers=NO_STORE)
        dup = await conn.fetchval(
            "SELECT id FROM people_finding_candidate WHERE project = $1 AND addressee = $2 "
            "AND lower(name) = lower($3) AND source_url = $4", project, rec["addressee"], rec["name"], rec["source_url"])
        if dup:
            return JSONResponse({"code": "duplicate", "detail": "already recorded from this source", "id": dup},
                                status_code=409, headers=NO_STORE)
        async with conn.transaction():
            cid = await conn.fetchval(
                "INSERT INTO people_finding_candidate (project, addressee, kind, name, role, source_url, questions, "
                "contact, note, found_by) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING id",
                project, rec["addressee"], rec["kind"], rec["name"], rec["role"], rec["source_url"],
                rec["questions"], rec["contact"], rec["note"], person.actor)
            await conn.execute(
                "INSERT INTO people_finding_event (candidate_id, from_status, to_status, by_who) "
                "VALUES ($1, NULL, 'candidate', $2)", cid, person.actor)
    finally:
        await conn.close()
    logger.info("[people-finding] candidate %s recorded on %s by %s", cid, project, person.actor)
    return JSONResponse({"id": cid, "status": "candidate"}, headers=NO_STORE)


class StatusIn(BaseModel):
    to: str = Field(..., max_length=20)
    note: Optional[str] = Field("", max_length=2000)


@router.post("/{project}/{cid}/status", summary="Move a candidate: approve, invite, record the answer")
async def move(request: Request, body: StatusIn,
               project: str = Path(..., pattern=r"^[a-z0-9][a-z0-9-]{0,63}$"),
               cid: int = Path(..., ge=1, le=2**62)):
    person = await _admin(request)
    note = " ".join((body.note or "").split())
    conn = await _conn()
    try:
        async with conn.transaction():
            cur = await conn.fetchrow(
                "SELECT status, approved_by FROM people_finding_candidate WHERE id = $1 AND project = $2 FOR UPDATE",
                cid, project)
            if cur is None:
                raise HTTPException(status_code=404, detail="no such candidate")
            try:
                pf.check_move(cur["status"], body.to, cur["approved_by"])
            except pf.Refused as exc:
                return JSONResponse({"code": "refused", "detail": str(exc)}, status_code=409, headers=NO_STORE)
            if body.to == "approved":
                await conn.execute(
                    "UPDATE people_finding_candidate SET status = 'approved', approved_by = $2, approved_at = now(), "
                    "updated_at = now() WHERE id = $1", cid, person.actor)
            elif body.to == "candidate":
                # Back to the start: the approval no longer stands.
                await conn.execute(
                    "UPDATE people_finding_candidate SET status = 'candidate', approved_by = NULL, approved_at = NULL, "
                    "updated_at = now() WHERE id = $1", cid)
            else:
                await conn.execute(
                    "UPDATE people_finding_candidate SET status = $2, updated_at = now() WHERE id = $1", cid, body.to)
            await conn.execute(
                "INSERT INTO people_finding_event (candidate_id, from_status, to_status, by_who, note) "
                "VALUES ($1, $2, $3, $4, $5)", cid, cur["status"], body.to, person.actor, note)
    finally:
        await conn.close()
    logger.info("[people-finding] candidate %s %s -> %s by %s", cid, cur["status"], body.to, person.actor)
    return JSONResponse({"id": cid, "status": body.to}, headers=NO_STORE)
