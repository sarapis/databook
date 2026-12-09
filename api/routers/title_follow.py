"""Follow a civil-service title by email (modules/titlefollow; owner 2026-10-27, item 10).

⚠⚠ THE ONE READER of `title_follow`: a follower's email is private (see the module).

  POST /title-follow/{code}                 the title page's form (the app forwards it; anyone)
  POST /title-follow/confirm                the link in the confirmation email
  POST /title-follow/unsubscribe            the link in every update email (one click)
  GET  /restricted/title-follow/due         the daily command: who to tell what (machine key)
  POST /restricted/title-follow/sent        the daily command: what it sent (machine key)

Every route needs the app's machine key (require_editor); the reader is anonymous, so the
public form also needs a Turnstile token, verified here, failing CLOSED with no secret. The
cheap refusals (input, rate limits) run first. Neither prefix is `/oce/`; all no-store.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from typing import Optional

from fastapi import APIRouter, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# The real module in both worlds (conftest replaces `modules` with a MagicMock): review.py's idiom.
sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
try:
    import titlefollow as tf
except ImportError:                                     # pragma: no cover
    from modules import titlefollow as tf
from routers import page_reports as cmr
from routers import project_sites as psr
from routers.org_admin import require_editor

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Title follows"])

NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}
_ready = False
_lock = asyncio.Lock()


async def _conn():
    global _ready
    conn = await psr._conn()
    if not _ready:
        try:
            async with _lock:
                if not _ready:
                    async with conn.transaction():
                        await tf.ensure(conn)
                    _ready = True
        except BaseException:
            await conn.close()   # a pooled connection: never strand it (performance #1434)
            raise
    return conn


def _refuse(code: str, detail: str, status: int) -> JSONResponse:
    return JSONResponse({"code": code, "detail": detail}, status_code=status, headers=NO_STORE)


_LIMIT_MESSAGE = {
    "ip": "Several requests have come from this network recently. Please try again later.",
    "email": "Several requests have come for this email address recently. Please try again later.",
    "site": "Following titles is temporarily unavailable. Please try again tomorrow.",
}


async def _state(conn, codes: list) -> dict:
    has_certs = await conn.fetchval(
        "SELECT count(*) > 0 FROM information_schema.columns WHERE table_name = 'title_list' AND column_name = 'last_certified'")
    rows = await conn.fetch(tf.STATE_SQL if has_certs else tf.STATE_SQL_NO_CERTS, codes)
    return {r["title_code"]: dict(r) for r in rows}


class TokenIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)


@router.post("/title-follow/confirm", summary="Confirm a follow from the emailed link")
async def confirm(request: Request, body: TokenIn):
    await require_editor(request)
    conn = await _conn()
    try:
        row = await conn.fetchrow(f"SELECT id, title_code, confirmed_at, unsubscribed_at FROM {tf.TABLE} "
                                  "WHERE confirm_hash = $1", tf.token_hash(body.token))
        if not row or row["unsubscribed_at"]:
            return _refuse("no_follow", "This link is not valid any more.", 404)
        st = (await _state(conn, [row["title_code"]])).get(row["title_code"]) or {}
        if not row["confirmed_at"]:
            # The baseline is what the reader saw today: only later changes are news.
            await conn.execute(f"UPDATE {tf.TABLE} SET confirmed_at = now(), last_state = $2::jsonb WHERE id = $1",
                               row["id"], tf.as_json(tf.state_of(st)))
    finally:
        await conn.close()
    logger.info("[title-follow] follow %s confirmed", row["id"])
    return JSONResponse({"ok": True, "title_code": row["title_code"], "title": st.get("title")}, headers=NO_STORE)


class UnsubIn(BaseModel):
    id: int = Field(..., ge=1, le=2**62)
    sig: str = Field(..., min_length=8, max_length=64)


@router.post("/title-follow/unsubscribe", summary="Stop a follow from the emailed link (one click)")
async def unsubscribe(request: Request, body: UnsubIn):
    await require_editor(request)
    secret = cmr._secret()
    if not secret or not tf.unsub_ok(tf.hash_key(secret), body.id, body.sig):
        return _refuse("no_follow", "This link is not valid.", 404)
    conn = await _conn()
    try:
        code = await conn.fetchval(tf.UNSUB_SQL, body.id)
    finally:
        await conn.close()
    logger.info("[title-follow] follow %s stopped", body.id)
    return JSONResponse({"ok": bool(code), "title_code": code}, headers=NO_STORE)


# ⚠⚠ DECLARED AFTER /title-follow/confirm and /title-follow/unsubscribe, and that order is the
# fix (2026-11-08): FastAPI matches routes in declaration order and `{code}` matches ANY segment
# (its `pattern` is validation, not routing). Declared first, it took both literal routes and
# answered 422, so from 10-27 every confirmation link said "not valid any more" and every
# stop link failed. test_confirm_and_unsubscribe_reach_their_own_handlers posts through the router.
class FollowIn(BaseModel):
    email: str = Field(..., max_length=tf.MAX_EMAIL * 2)
    ip: str = Field(..., min_length=2, max_length=64)
    turnstile: Optional[str] = Field(None, max_length=4096)


@router.post("/title-follow/{code}", summary="Follow a title by email, from anyone (Turnstile + rate limits)")
async def follow(request: Request, body: FollowIn, code: str = Path(..., pattern=tf.CODE)):
    await require_editor(request)
    secret = cmr._secret()
    if not secret:
        return _refuse("not_configured", "Following titles is temporarily unavailable.", 503)
    try:
        email = tf.clean_email(body.email)
    except tf.Invalid as exc:
        return _refuse("invalid", str(exc), 422)
    if not body.turnstile:
        return _refuse("turnstile_required", "Please confirm you are a person, then try again.", 400)
    code = code.strip().upper().rjust(5, "0")
    conn = await _conn()
    try:
        title = await conn.fetchrow("SELECT title_code, title FROM title_summary WHERE title_code = $1", code)
        if not title:
            return _refuse("no_title", "That title was not found.", 404)
        key = tf.hash_key(secret)
        iph, emh = tf.ip_hash(key, body.ip), tf.email_hash(key, email)
        hit = tf.over_limit(tf.counts_of(await conn.fetchrow(tf.COUNT_SQL, iph, emh)))
        if hit:
            return _refuse("rate_limited", _LIMIT_MESSAGE[hit], 429)
        if await conn.fetchval(tf.RECENT_SQL, emh, code):
            # Already sent minutes ago (a double click, or an impatient second try): say so, send nothing.
            return JSONResponse({"ok": True, "already_sent": True, "title_code": code, "title": title["title"]},
                                headers=NO_STORE)
        if not await cmr.verify_turnstile(body.turnstile, body.ip, action=tf.ACTION):
            return _refuse("turnstile_failed", "We could not confirm you are a person. Please try again.", 403)
        token, th = tf.new_token()
        async with conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(hashtext('title_follow'))")
            hit = tf.over_limit(tf.counts_of(await conn.fetchrow(tf.COUNT_SQL, iph, emh)))
            if hit:
                return _refuse("rate_limited", _LIMIT_MESSAGE[hit], 429)
            fid = await conn.fetchval(
                f"INSERT INTO {tf.TABLE} (title_code, email, email_hash, ip_hash, confirm_hash) "
                "VALUES ($1, $2, $3, $4, $5) RETURNING id", code, email, emh, iph, th)
    finally:
        await conn.close()
    logger.info("[title-follow] follow %s requested for %s", fid, code)
    # The token travels only app <-> api (machine key); the app emails it in the confirm link.
    return JSONResponse({"ok": True, "token": token, "title_code": code, "title": title["title"]}, headers=NO_STORE)


async def follows_of(conn, email: str) -> list:
    """The titles an address follows (confirmed, not stopped), each with its signed stop link's
    signature: the /my/notifications page lists them (routers/person_notices). This router stays
    the one reader of the table."""
    secret = cmr._secret()
    key = tf.hash_key(secret) if secret else None
    rows = await conn.fetch(f"SELECT id, title_code FROM {tf.TABLE} WHERE lower(email) = $1 "
                            "AND confirmed_at IS NOT NULL AND unsubscribed_at IS NULL ORDER BY title_code",
                            (email or "").strip().lower())
    return [{"id": r["id"], "title_code": r["title_code"], "unsub_sig": tf.unsub_sig(key, r["id"]) if key else None}
            for r in rows]


class ReissueIn(BaseModel):
    apply: bool = False


@router.post("/restricted/title-follow/reissue", summary="One fresh confirmation link per waiting request (machine key)")
async def reissue(request: Request, body: ReissueIn):
    """The one-time re-send after #1194 (owner, 2026-11-08). A dry run counts and touches
    nothing; `apply` replaces each request's stored hash and returns the new token, which
    travels only app <-> api like the follow endpoint's."""
    await require_editor(request)
    conn = await _conn()
    try:
        rows = await conn.fetch(tf.REISSUE_SQL)
        if not body.apply:
            return JSONResponse({"ok": True, "count": len(rows), "items": []}, headers=NO_STORE)
        codes = sorted({r["title_code"] for r in rows})
        titles = {r["title_code"]: r["title"] for r in await conn.fetch(
            "SELECT title_code, title FROM title_summary WHERE title_code = ANY($1::text[])", codes)}
        items = []
        async with conn.transaction():
            for r in rows:
                token, th = tf.new_token()
                if await conn.fetchval(tf.REISSUE_SET_SQL + " RETURNING id", r["id"], th):
                    items.append({"id": r["id"], "email": r["email"], "token": token,
                                  "title_code": r["title_code"], "title": titles.get(r["title_code"]) or r["title_code"]})
    finally:
        await conn.close()
    logger.info("[title-follow] %d confirmation link(s) reissued", len(items))
    return JSONResponse({"ok": True, "count": len(items), "items": items}, headers=NO_STORE)


@router.get("/restricted/title-follow/due", summary="Who to tell what (the daily command; machine key)")
async def due(request: Request):
    await require_editor(request)
    secret = cmr._secret()
    if not secret:
        return _refuse("not_configured", "Not configured.", 503)
    key = tf.hash_key(secret)
    conn = await _conn()
    try:
        await conn.execute(tf.PURGE_SQL)                 # the daily run also forgets unconfirmed addresses
        rows = [dict(r) for r in await conn.fetch(
            f"SELECT id, title_code, email, last_state FROM {tf.TABLE} "
            "WHERE confirmed_at IS NOT NULL AND unsubscribed_at IS NULL")]
        states = await _state(conn, sorted({r["title_code"] for r in rows}))
    finally:
        await conn.close()
    out = []
    for r in rows:
        st = states.get(r["title_code"])
        if not st:
            continue
        cur = tf.state_of(st)
        prev = r["last_state"] if isinstance(r["last_state"], dict) else json.loads(r["last_state"] or "null")
        news = tf.changes(prev, cur)
        if news:
            out.append({"id": r["id"], "email": r["email"], "title_code": r["title_code"], "title": st.get("title"),
                        "changes": news, "state": cur, "unsub_sig": tf.unsub_sig(key, r["id"])})
    return JSONResponse({"due": out}, headers=NO_STORE)


@router.get("/restricted/title-follow/stats", summary="How following is going: counts only (machine key)")
async def stats(request: Request):
    await require_editor(request)
    conn = await _conn()
    try:
        row = await conn.fetchrow(tf.STATS_SQL)
    finally:
        await conn.close()
    return JSONResponse({k: int((row or {}).get(k) or 0) for k in
                         ("requested_7d", "confirmed_7d", "stopped_7d", "active", "titles")}, headers=NO_STORE)


class SentIn(BaseModel):
    items: list[dict] = Field(..., max_length=5000)


@router.post("/restricted/title-follow/sent", summary="Record what the daily command sent (machine key)")
async def sent(request: Request, body: SentIn):
    await require_editor(request)
    conn = await _conn()
    try:
        n = 0
        for it in body.items:
            if isinstance(it.get("id"), int) and isinstance(it.get("state"), dict):
                await conn.execute(f"UPDATE {tf.TABLE} SET last_state = $2::jsonb, notified_at = now() WHERE id = $1",
                                   it["id"], tf.as_json(it["state"]))
                n += 1
    finally:
        await conn.close()
    logger.info("[title-follow] %s update(s) recorded as sent", n)
    return JSONResponse({"ok": True, "recorded": n}, headers=NO_STORE)
