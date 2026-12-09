"""Reports of a problem with a page, and messages about a contract page: THE ONE READER
of `page_report` (modules/pagereports; docs/REPORT-A-PROBLEM-PLAN.md).

  POST /page-reports                               "Report a problem" on any public page
                                                   (a signed-in person; the app forwards it)
  GET  /page-reports/mine                          that person's own reports and where each stands
  POST /contract-messages/{ref}                    the contract page's box (anyone, signed out;
                                                   Turnstile + rate limits; owner, 2026-10-21)
  GET  /restricted/page-reports/{id}/reply-to      a contract sender's email, ADMINS ONLY

Triage is the Workspace queue `page-reports` (reviewqueue.PageReportsQueue, decided
through routers/review.py), split by project; nothing here lists the queue.

⚠⚠ A contract sender's EMAIL is PRIVATE: never on a public page, never in the MCP
(pagereports.ensure REVOKEs the table from its role and checks), never in a log line
(only the row id is logged), never in git or the nightly export, never in the queue's
items (they link to the reply-to endpoint, which only an admin passes).

The contract box needs the app's machine key (require_editor) and, from the sender, a
Cloudflare Turnstile token verified here with TURNSTILE_SECRET. ⚠ Fails CLOSED: with no
secret nothing is accepted and the page says the form is unavailable. The cheap
refusals (input, rate limits) run first, so a refused sender's token is not spent.

No prefix here is `/oce/` (edge-cached on the URL alone); every response is no-store.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from typing import Optional

import httpx
from fastapi import APIRouter, Body, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# ⚠ The real modules in both worlds (conftest.py replaces the `modules` package with a
# MagicMock, and this file reads module constants at import time): routers/review.py's idiom.
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
try:
    import pagereports as pr
    import projectsites as ps
    import workspaceprojects as wp
except ImportError:                                     # pragma: no cover
    from modules import pagereports as pr
    from modules import projectsites as ps
    from modules import workspaceprojects as wp
from routers import project_sites as psr
from routers.org_admin import gate, require_editor

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Page reports"])

NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}
TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
_ready = False
_lock = asyncio.Lock()


def _secret() -> str:
    return os.environ.get("TURNSTILE_SECRET", "").strip()


async def verify_turnstile(token: str, ip: Optional[str], action: str = pr.ACTION) -> bool:
    """Cloudflare's siteverify. Anything but a plain success for THIS form's action (a
    refusal, a network error, a timeout, another form's token) is a no. `action`: the
    widget's (the follow-a-title form shares this check)."""
    data = {"secret": _secret(), "response": token}
    if ip:
        data["remoteip"] = ip
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.post(TURNSTILE_URL, data=data)
        body = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError) as e:
        logger.error("page-reports: turnstile siteverify failed: %s", type(e).__name__)
        return False
    if body.get("success") is not True:
        return False
    # Turnstile's test keys answer with no action; a real widget echoes the page's.
    return body.get("action") in (None, "", action)


async def _conn():
    global _ready
    conn = await psr._conn()
    if not _ready:
        try:
            async with _lock:
                if not _ready:
                    async with conn.transaction():
                        await pr.ensure(conn)
                    _ready = True
        except BaseException:
            await conn.close()   # a pooled connection: never strand it (performance #1434)
            raise
    return conn


def _refuse(code: str, detail: str, status: int) -> JSONResponse:
    return JSONResponse({"code": code, "detail": detail}, status_code=status, headers=NO_STORE)


_LIMIT_MESSAGE = {
    "ip": "Several messages have come from this network recently. Please try again later.",
    "email": "Several messages have come from this email address recently. Please try again later.",
    "person": "You have sent several reports recently. Please try again a little later.",
    "site": "This form is temporarily unavailable. Please try again tomorrow.",
}


def _site_limit_hit():
    # The site-wide cap is a flood, not a sender: it must reach a person (Sentry event).
    logger.error("page-reports: the site-wide daily cap (%s) was reached", pr.LIMITS[-1][2])


# ── "Report a problem" (signed in) ──────────────────────────────────────────

async def _members_only(conn, path: str) -> bool:
    """Is this page on a PRIVATE project site? Its report then holds members' text and
    is listed only to the project's members (review._members_may_see). Fails closed: a
    site whose live version cannot be read counts as private."""
    site = pr.site_of(path)
    if site is None:
        return False
    try:
        m = await conn.fetchval("""SELECT v.manifest FROM project_site_live l
                                     JOIN project_site_version v ON v.id = l.version_id
                                    WHERE l.project = $1""", site)
    except Exception:                                   # noqa: BLE001
        return True
    if m is None:
        return False                                    # no such site: a public 404 page
    manifest = json.loads(m) if isinstance(m, str) else m
    return ps.is_private(manifest or {})


@router.post("/page-reports", summary="Report a problem with a page (signed in)")
async def report(request: Request, payload: dict = Body(...)):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "reporting a problem needs a signed-in account")
    try:
        rec = pr.clean_report(payload if isinstance(payload, dict) else {})
    except pr.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    project = pr.project_for(rec["page_path"].split("?", 1)[0], set(wp.projects()))
    conn = await _conn()
    try:
        async with conn.transaction():
            # Counted under a lock, so two sends at once cannot both slip under a cap.
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('page_report'))")
            row = await conn.fetchrow(pr.PERSON_COUNT_SQL, person.id, rec["page_path"],
                                      rec["target_kind"], rec["target_id"], rec["target_text"])
            if int((row or {}).get("same") or 0):
                return _refuse("duplicate", "You reported this already today. You can follow it under Your reports.", 409)
            hit = pr.over_limit(pr.person_counts_of(row), pr.PERSON_LIMITS)
            if hit:
                if hit == "site":
                    _site_limit_hit()
                return _refuse("rate_limited", _LIMIT_MESSAGE[hit], 429)
            members_only = await _members_only(conn, rec["page_path"])
            rid = await conn.fetchval(
                "INSERT INTO page_report (person_id, page_path, project, category, target_kind, target_id, "
                "target_text, target_locator, message, members_only) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING id",
                person.id, rec["page_path"], project, rec["category"], rec["target_kind"],
                rec["target_id"] or None, rec["target_text"] or None, rec["target_locator"] or None,
                rec["message"], members_only)
    finally:
        await conn.close()
    # ⚠ The id and the project only: never the message.
    logger.info("[page-reports] report %s received for %s", rid, project)
    return JSONResponse({"ok": True, "id": rid, "project": project,
                         "project_label": wp.labels().get(project, project)}, headers=NO_STORE)


@router.get("/page-reports/mine", summary="The signed-in person's own reports and where each stands")
async def mine(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    conn = await _conn()
    try:
        rows = await pr.mine(conn, person.id, 200)
    finally:
        await conn.close()
    labels = wp.labels()
    out = []
    for d in rows:
        d["about"] = pr.describe(d)
        d["category_label"] = pr.CATEGORIES.get(d["category"] or "", "")
        d["status_label"] = pr.STATUS_LABELS.get(d["status"], d["status"])
        d["project_label"] = labels.get(d["project"] or "", d["project"])
        # A spam verdict's note is blanked by pr.mine; the reporter sees "Closed".
        for k in ("submitted_at", "decided_at"):
            d[k] = d[k].isoformat() if d.get(k) else None
        out.append(d)
    return JSONResponse({"reports": out}, headers=NO_STORE)


# ── the contract page's box (anyone, signed out) ────────────────────────────

class MessageIn(BaseModel):
    """What the app forwards. `ip`: the sender's address (nginx's real client IP),
    hashed here and never stored; `turnstile`: the widget's token."""
    message: str = Field(..., max_length=pr.MAX_MESSAGE * 2)
    email: str = Field(..., max_length=pr.MAX_EMAIL * 2)
    ip: str = Field(..., min_length=2, max_length=64)
    turnstile: Optional[str] = Field(None, max_length=4096)


@router.post("/contract-messages/{ref}", summary="A message about a contract, from anyone (Turnstile + rate limits)")
async def submit(request: Request, body: MessageIn, ref: str = Path(..., pattern=pr.CONTRACT_REF)):
    await require_editor(request)                   # the app's machine key; the sender is anonymous
    secret = _secret()
    if not secret:
        # Fail closed: no secret, no way to tell a person from a script.
        return _refuse("not_configured", "This form is temporarily unavailable.", 503)
    try:
        rec = pr.clean(body.message, body.email)
    except pr.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    if not body.turnstile:
        return _refuse("turnstile_required", "Please confirm you are a person, then send again.", 400)
    from routers import oce
    contract = await oce._contract_row(ref)
    if not contract:
        return _refuse("no_contract", "That contract was not found.", 404)
    key = pr.hash_key(secret)
    iph, emh = pr.ip_hash(key, body.ip), pr.email_hash(key, rec["email"])
    conn = await _conn()
    try:
        # The cheap refusal first: a limited sender's Turnstile token is not spent.
        hit = pr.over_limit(pr.counts_of(await conn.fetchrow(pr.COUNT_SQL, iph, emh)))
        if hit:
            return _refuse("rate_limited", _LIMIT_MESSAGE[hit], 429)
        if not await verify_turnstile(body.turnstile, body.ip):
            return _refuse("turnstile_failed", "We could not confirm you are a person. Please try again.", 403)
        async with conn.transaction():
            # Counted again under a lock, so two sends at once cannot both slip under a cap.
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('page_report'))")
            hit = pr.over_limit(pr.counts_of(await conn.fetchrow(pr.COUNT_SQL, iph, emh)))
            if hit:
                if hit == "site":
                    _site_limit_hit()
                return _refuse("rate_limited", _LIMIT_MESSAGE[hit], 429)
            cid = contract.get("contract_id") or None
            mid = await conn.fetchval(
                "INSERT INTO page_report (contract_ref, contract_id, message, email, email_hash, ip_hash, "
                "page_path, project, category, target_kind, target_id) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'other', 'contract', $9) RETURNING id",
                ref, cid, rec["message"], rec["email"], emh, iph,
                "/procurement/contract/" + ref, pr.DEFAULT_PROJECT, cid or ref)
    finally:
        await conn.close()
    # ⚠ The id and the contract only: never the email, never the message.
    logger.info("[page-reports] contract message %s received about %s", mid, ref)
    return JSONResponse({"ok": True}, headers=NO_STORE)


# ── a contract sender's email, for an admin ─────────────────────────────────

async def _admin(request: Request):
    """A signed-in admin, verified from their own token; anything else is a 403."""
    await require_editor(request)
    _, person = await gate(request, "admin")
    if person is None:
        raise HTTPException(status_code=403, detail="this page is for a signed-in admin")
    return person


@router.get("/restricted/page-reports/{rid}/reply-to", summary="A contract sender's email, for admins (restricted)")
async def reply_to(request: Request, rid: int = Path(..., ge=1, le=2**62)):
    person = await _admin(request)
    conn = await _conn()
    try:
        row = await conn.fetchrow(
            "SELECT id, page_path, email, submitted_at FROM page_report WHERE id = $1", rid)
    finally:
        await conn.close()
    if row is None:
        raise HTTPException(status_code=404, detail="no such report")
    logger.info("[page-reports] reply-to of %s read by %s", rid, person.actor)
    return JSONResponse({"id": row["id"], "page_path": row["page_path"], "email": row["email"],
                         "submitted_at": row["submitted_at"].isoformat() if row["submitted_at"] else None},
                        headers=NO_STORE)
