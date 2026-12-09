"""A saved artifact as others will see it (design study 2026-11-21, Hub f20b70c9, phase C).

    GET  /ask/artifacts/{id}/preview?version=n     its owner's Preview: the shared page's data,
                                                   from the newest version (or n); nothing shared (C1)
    POST /ask/artifacts/{id}/share {level, new_link?}   share it (C2): link (signed-in Databook users
                                                   with the link) or public (anyone with the link).
                                                   A new link's key is returned ONCE; only its hash
                                                   is stored. Pins the newest version.
    POST /ask/artifacts/{id}/share/update          viewers see the newest version (checked again)
    POST /ask/artifacts/{id}/share/stop            the link is dead for good
    POST /ask/shared/artifact {token}              the app's read of a shared page (machine key; the
                                                   viewer's token too for a `link` share)
    POST /ask/artifacts/{id}/previews {days, label?}  a preview link (C3): a frozen copy of the newest
                                                   version, expiring in 1, 7 or 30 days; key returned ONCE
    GET  /ask/artifacts/{id}/previews              its preview links (never their keys)
    POST /ask/artifacts/{id}/previews/{pid}/revoke dead at once
    POST /ask/shared/preview {token}               the app's read of a preview link (machine key; a
                                                   restricted artifact's needs a signed-in member)
    GET  /ask/shared/admin                         admins: every shared or taken-down artifact
    GET  /ask/shared/admin/{id}                    admins: one, as its viewers see it
    POST /ask/shared/admin/{id}/takedown {reason}  admins: dead for its viewers AND its owner

⚠ The check (askartifacts.share_refusal) runs at share and at every Update, and the read
refuses a restricted artifact again: a project's members-only material never gets a link.
⚠ One 404 for every miss on the read (stopped, taken down, unknown, restricted, malformed):
a token's existence is never told. The token travels in a POST body, never an address.

ONE function, `public_page`, builds what a page outside the owner's workspace may show of
one version: its title, a byline, the version and its date, and the table (drawn through its
view, checked again by arttable) or the document (its text, the tables under it, its
numbered sources, whether its author typed into it). The owner's Preview (C1), the shared
page (C2) and preview links (C3) all draw from it, so a Preview is exactly what a viewer
would get.

⚠ What never leaves here: the artifact's own chat thread, its other versions, the evidence
texts behind a document's figures, the sentences the figure check removed (each carried a
figure no source returned), the chat it came from, the recorded lookup's arguments, and the
owner's email. `public_page` reads only the row and the one version it is given;
test_artifact_share.py pins the keys it returns.
"""
from __future__ import annotations

import logging
from typing import Optional

import datetime
import json
import re

from fastapi import APIRouter, Path, Query, Request
from pydantic import BaseModel, Field

from routers import ask
from routers import ask_artifacts as art

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ask/artifacts", tags=["Ask Databook"])
shared_router = APIRouter(prefix="/ask/shared", tags=["Ask Databook"])

# Who made it, when its owner has not asked for public credit (docs/CHAT-SHARE-PLAN.md).
ANONYMOUS = "A Databook reader"
SOURCE_KINDS = ("city", "catalogue", "web")        # a document's source a public page may name


async def byline(person_id: int) -> str:
    """The owner's name if they turned public credit on (/my/account), else ANONYMOUS.
    A failed lookup names nobody."""
    try:
        from modules import useridentity
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            r = await acc.fetchrow("SELECT display_name, public_attribution FROM person WHERE id = $1", person_id)
        if r and r["public_attribution"] and (r["display_name"] or "").strip():
            return r["display_name"].strip()[:120]
    except Exception as e:  # noqa: BLE001 - a byline is never worth a failed page
        logger.warning("artifact share: byline unavailable: %s", type(e).__name__)
    return ANONYMOUS


def _table_part(entry) -> Optional[dict]:
    """One stored table ({data, view, as_of, ...}) as a page draws it, or None."""
    shown = art._shown(entry)
    if shown is None:
        return None
    return {"table": shown["table"], "caption": shown.get("caption"), "rows_saved": shown["rows_saved"],
            "rows_matching": shown["rows_matching"], "filtered": bool(shown["view"].get("filters")),
            # C1: its title, caption or column names are words written in Ask Databook, not the City's.
            "words_edited": any(shown["view"].get(k) for k in ("title", "caption", "labels")),
            "as_of": entry.get("as_of") if isinstance(entry.get("as_of"), str) else None}


def _sources(raw, kinds=SOURCE_KINDS) -> list:
    out = []
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, dict) or not isinstance(s.get("n"), int) or s.get("kind") not in kinds:
            continue
        link = s.get("link") if isinstance(s.get("link"), str) and s["link"].startswith("https://") else None
        out.append({"n": s["n"], "title": str(s.get("title") or f"Source {s['n']}")[:200], "link": link})
    return out


def public_page(row, version, by: str, members: bool = False) -> Optional[dict]:
    """What a page outside the owner's workspace shows of this version, or None when it
    cannot be drawn. `row` is the ask_artifact row, `version` one ask_artifact_version row.
    `members`: the viewers are its project's members (a restricted artifact's preview link,
    C3), so the project's own sources may be named too."""
    content = art._json(version["content"])
    if not isinstance(content, dict):
        return None
    page = {"kind": row["kind"], "title": row["title"], "byline": by, "version": version["n"],
            "version_date": version["created_at"].isoformat()}
    if row["kind"] == "table":
        part = _table_part(content)
        if part is None:
            return None
        return {**page, **part}
    if not isinstance(content.get("body_md"), str):
        return None
    tables = [p for p in (_table_part(t) for t in content.get("tables") or [] if isinstance(t, dict)) if p]
    sources = _sources(content.get("sources"), SOURCE_KINDS + (art.aa.PROJECT_SOURCE_KINDS if members else ()))
    return {**page, "body_md": art.aa.known_marks_only(content["body_md"], sources), "tables": tables,
            "sources": sources, "human_edited": content.get("human_edited") is True}


def content_from_page(page: dict) -> Optional[dict]:
    """A page's body (public_page's shape, as a project site keeps it: D2) back into an
    artifact's content, for "Make a copy to edit" (D3). The table is the one the page showed
    (its view already applied), so the copy starts with no view of its own; a document keeps
    its text, tables, sources and whether its author typed into it. None when it is not a body."""
    if not isinstance(page, dict):
        return None
    def table(part):
        t = part.get("table") if isinstance(part, dict) else None
        return {"data": t, "view": {}, "call": None, "as_of": part.get("as_of")} if isinstance(t, dict) else None
    if page.get("kind") == "table":
        return table(page)
    if page.get("kind") == "doc" and isinstance(page.get("body_md"), str):
        return {"body_md": page["body_md"], "tables": [t for t in (table(x) for x in page.get("tables") or []) if t],
                "sources": [s for s in page.get("sources") or [] if isinstance(s, dict)], "removed": [],
                "human_edited": page.get("human_edited") is True}
    return None


@router.get("/{artifact_id}/preview", summary="Its owner's Preview: the artifact as a shared page would show it")
async def owner_preview(request: Request, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID),
                        version: Optional[int] = Query(None, ge=1, le=100_000)):
    person = await ask._person(request)
    conn = await art._conn()
    try:
        row = await art._own(conn, person.id, artifact_id)
        v = await conn.fetchrow("SELECT n, content, created_at FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                artifact_id, version or row["head_version"])
    finally:
        await conn.close()
    if v is None:
        raise art._fail(404, "no such version")
    page = public_page(row, v, await byline(person.id))
    if page is None:
        raise art._fail(422, "This version can't be shown as a page.")
    # U14: which version the link's viewers see, so the Preview can say so (None: not shared).
    return art._ok({"page": page, "restricted": row["restricted_to"] is not None, "head_version": row["head_version"],
                    "viewers_see": _shown_version(row) if row["share"] != "private" else None})


# ── share (C2) ────────────────────────────────────────────────────────────────

class ShareIn(BaseModel):
    level: str = Field(..., pattern=r"^(link|public)$")
    new_link: bool = False         # already shared: replace the link (the old one dies)
    latest: Optional[bool] = None  # E5: viewers see the newest version, not a pinned one


def _shown_version(row) -> int:
    """The version a link shows: the pinned one, or (E5, "always share the latest") the newest.
    Either way the read checks it again (share_refusal), so an edit that made the newest
    version unshareable shows nothing rather than it."""
    return row["head_version"] if row.get("share_latest") else row["shared_version"]


class TokenIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=100)


class TakedownIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


SHARE_REFUSALS = {
    "restricted": "This holds a project's members-only material or a lookup that is not open, "
                  "so it can never get a link.",
    "invalid": "This version can't be shown as a page.",
    # askartifacts.SHARES_PER_DAY, spelled here because tests replace `modules` (pinned by a test).
    "limit": "You have made 5 new links today, the most a day. Try again tomorrow.",
}


def _share_state(row) -> dict:
    return {"share": row["share"], "share_latest": bool(row.get("share_latest")),
            "shared_version": row["shared_version"] if row["share"] != "private" else None,
            "shared_at": row["shared_at"].isoformat() if row["share"] != "private" and row["shared_at"] else None,
            "head_version": row["head_version"]}


async def _head_checked(conn, row) -> None:
    """Refuse (422) unless the newest version may be shared."""
    v = await conn.fetchrow("SELECT content FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                            row["id"], row["head_version"])
    why = art.aa.share_refusal(row, art._json(v["content"]) if v else None)
    if why is None and public_page(row, {"n": row["head_version"], "content": v["content"],
                                         "created_at": row["updated_at"]}, "") is None:
        why = "invalid"
    if why:
        raise art._fail(422, SHARE_REFUSALS[why])


@router.post("/{artifact_id}/share", summary="Share an artifact by link: signed-in users with it, or anyone with it")
async def share(request: Request, body: ShareIn, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    person = await ask._person(request)
    by = await byline(person.id)
    conn = await art._conn()
    try:
        async with conn.transaction():
            await art._own(conn, person.id, artifact_id)
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if not await art.readable(person, row):        # taken down (or gone) since _own: review L5
                raise art._fail(404, "no such artifact")
            await _head_checked(conn, row)
            token = None
            if row["share"] == "private" or body.new_link:
                today = datetime.datetime.now(ask.NY).date()
                if await conn.fetchval(art.aa.SHARE_COUNT_SQL, person.id, today, art.aa.SHARES_PER_DAY) is None:
                    raise art._fail(429, SHARE_REFUSALS["limit"])
                token = art.aa.new_token()
                # A first link shows the newest version; a NEW link for a shared artifact keeps the
                # version viewers already see (review 2026-11-23 C2: "lost it?" published drafts).
                row = await conn.fetchrow(
                    "UPDATE ask_artifact SET share = $2, share_token_hash = $3, link_stopped_at = NULL, "
                    "shared_version = CASE WHEN share = 'private' OR shared_version IS NULL THEN head_version ELSE shared_version END, "
                    "shared_at = now(), shared_as = $4 WHERE id = $1 RETURNING *",
                    artifact_id, body.level, art.aa.token_hash(token), by)
            else:                          # already shared: only the level changes, the link stays
                # (signed-in only can never be embedded: its sites are dropped, E2)
                row = await conn.fetchrow("UPDATE ask_artifact SET share = $2, embed_origins = "
                                          "CASE WHEN $2 = 'public' THEN embed_origins END WHERE id = $1 RETURNING *",
                                          artifact_id, body.level)
            if body.latest is not None and bool(row["share_latest"]) != body.latest:
                # Only a CHANGE of the setting moves the pinned version (review 2026-11-22 U1:
                # re-sending the same "off" with a level change published the owner's private
                # drafts). Turning it off pins what viewers were just shown, the newest.
                row = await conn.fetchrow("UPDATE ask_artifact SET share_latest = $2, shared_version = head_version "
                                          "WHERE id = $1 RETURNING *", artifact_id, body.latest)
    finally:
        await conn.close()
    logger.info("[artifacts] %s shared (%s)%s", artifact_id, body.level, " with a new link" if token else "")
    return art._ok({**_share_state(row), "token": token})


class EmbedIn(BaseModel):
    origins: list = Field(default_factory=list)


@router.post("/{artifact_id}/share/embed", summary="The sites that may embed a public share (E2); [] stops it")
async def share_embed(request: Request, body: EmbedIn, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    """Embedding (design study 2026-11-21, E2; Claude's "Get embed code"): only a share for
    ANYONE with the link can be embedded (an embed cannot sign a reader in), and only on the
    sites listed here, which become its frame-ancestors. Stop sharing clears it."""
    person = await ask._person(request)
    try:
        origins = art.aa.clean_origins(body.origins)
    except ValueError as e:
        raise art._fail(422, f"Not saved: {e}.")
    conn = await art._conn()
    try:
        async with conn.transaction():
            await art._own(conn, person.id, artifact_id)
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if not await art.readable(person, row):
                raise art._fail(404, "no such artifact")
            if origins and row["share"] != "public":
                raise art._fail(409, "Only a page shared with anyone who has the link can be embedded.")
            row = await conn.fetchrow("UPDATE ask_artifact SET embed_origins = $2 WHERE id = $1 RETURNING *",
                                      artifact_id, origins or None)
    finally:
        await conn.close()
    return art._ok({**_share_state(row), "embed_origins": list(row["embed_origins"] or [])})


@router.post("/{artifact_id}/share/update", summary="Viewers of the link see the newest version")
async def share_update(request: Request, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    person = await ask._person(request)
    by = await byline(person.id)
    conn = await art._conn()
    try:
        async with conn.transaction():
            await art._own(conn, person.id, artifact_id)
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if not await art.readable(person, row):        # taken down (or gone) since _own: review L5
                raise art._fail(404, "no such artifact")
            if row["share"] == "private":
                raise art._fail(409, "This artifact is not shared.")
            await _head_checked(conn, row)
            row = await conn.fetchrow("UPDATE ask_artifact SET shared_version = head_version, shared_as = $2 "
                                      "WHERE id = $1 RETURNING *", artifact_id, by)
    finally:
        await conn.close()
    return art._ok(_share_state(row))


@router.post("/{artifact_id}/share/stop", summary="Stop sharing: the link is dead for good")
async def share_stop(request: Request, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    person = await ask._person(request)
    conn = await art._conn()
    try:
        await art._own(conn, person.id, artifact_id)
        row = await conn.fetchrow(STOP_SQL, artifact_id)
    finally:
        await conn.close()
    return art._ok(_share_state(row))


STOP_SQL = ("UPDATE ask_artifact SET share = 'private', share_token_hash = NULL, shared_version = NULL, "
            "shared_at = NULL, shared_as = NULL, share_latest = false, embed_origins = NULL WHERE id = $1 RETURNING *")
# The ONE read of a shared artifact: by its link's hash, live, never restricted.
SHARED_SQL = ("SELECT * FROM ask_artifact WHERE share_token_hash = $1 AND share IN ('link', 'public') "
              "AND taken_down_at IS NULL AND restricted_to IS NULL AND shared_version IS NOT NULL")


async def _app_key(request: Request) -> None:
    from routers.org_admin import require_editor
    await require_editor(request)


async def _viewer(request: Request):
    """The signed-in viewer, or None. A stale or bad token is a signed-out viewer here (a
    `link` share then asks them to sign in); it never fails a public page."""
    from fastapi import HTTPException
    from routers.org_admin import USER_TOKEN_HEADER
    if not (request.headers.get(USER_TOKEN_HEADER) or "").strip():
        return None
    try:
        _, person = await ask.gate(request, "person")
    except HTTPException:
        return None
    return person


def _gone():
    return art._fail(404, "not found")


@shared_router.post("/artifact", summary="The app's read of a shared artifact's page, by its link's key")
async def read_shared(request: Request, body: TokenIn):
    await _app_key(request)                                 # the app's key, never a person's alone
    if not re.fullmatch(art.aa.TOKEN_PATTERN, body.token):
        raise _gone()
    conn = await art._conn()
    try:
        row = await conn.fetchrow(SHARED_SQL, art.aa.token_hash(body.token))
        v = await conn.fetchrow("SELECT n, content, created_at FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                row["id"], _shown_version(row)) if row else None
    finally:
        await conn.close()
    if row is None or v is None or art.aa.share_refusal(row, art._json(v["content"])) is not None:
        raise _gone()
    if row["share"] == "link" and await _viewer(request) is None:
        raise art._fail(401, "signin")
    page = public_page(row, v, await byline(row["owner_person_id"]))
    if page is None:
        raise _gone()
    # E2: where it may be embedded: only a public share's, and the app checks both again.
    embed = list(row.get("embed_origins") or []) if row["share"] == "public" else []
    return art._ok({"page": page, "artifact_id": row["id"], "level": row["share"], "embed_origins": embed})


@shared_router.post("/artifact/copy", summary="A signed-in viewer copies a shared artifact into their own (E4)")
async def copy_shared(request: Request, body: TokenIn):
    """Claude's "Customize" (design study 2026-11-21, E4): the version the link shows becomes a
    new artifact of the signed-in viewer's own. Made from the PAGE (content_from_page), never
    the stored version, so the copy carries nothing a viewer could not already see: no evidence,
    no removed sentences, no recorded lookup. The same 404 as the read for every miss."""
    await _app_key(request)
    viewer = await _viewer(request)
    if viewer is None:
        raise art._fail(401, "signin")
    if not re.fullmatch(art.aa.TOKEN_PATTERN, body.token):
        raise _gone()
    conn = await art._conn()
    try:
        row = await conn.fetchrow(SHARED_SQL, art.aa.token_hash(body.token))
        v = await conn.fetchrow("SELECT n, content, created_at FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                row["id"], _shown_version(row)) if row else None
        if row is None or v is None or art.aa.share_refusal(row, art._json(v["content"])) is not None:
            raise _gone()
        content = content_from_page(public_page(row, v, ANONYMOUS))
        if content is None:
            raise _gone()
        async with conn.transaction():
            await art._room(conn, viewer.id, "copy")
            new = await conn.fetchrow(art.INSERT_SQL, art.aa.new_id(), viewer.id, row["kind"],
                                      art.aa.clean_title("Copy of " + row["title"], row["title"]), None,
                                      None, None, None, None, None)
            await conn.execute(art.VERSION_SQL, new["id"], 1, json.dumps(content), None, "copy", None,
                               art.aa.content_sha(content))
    finally:
        await conn.close()
    return art._ok({"artifact": {"id": new["id"], "title": new["title"]}}, 201)


async def _admin(request: Request):
    from routers.org_admin import person_gate
    _, person = await person_gate(request, "admin")
    return person


@shared_router.get("/admin", summary="Admins: every shared or taken-down artifact, newest first")
async def admin_list(request: Request):
    await _admin(request)
    conn = await art._conn()
    try:
        rows = await conn.fetch("SELECT id, kind, title, share, shared_version, shared_at, head_version, owner_person_id, "
                                "taken_down_at, taken_down_reason FROM ask_artifact "
                                "WHERE share <> 'private' OR taken_down_at IS NOT NULL "
                                "ORDER BY coalesce(taken_down_at, shared_at) DESC NULLS LAST LIMIT 500")
    finally:
        await conn.close()
    return art._ok({"artifacts": [{
        "id": r["id"], "kind": r["kind"], "title": r["title"], "share": r["share"], "shared_version": r["shared_version"],
        "shared_at": r["shared_at"].isoformat() if r["shared_at"] else None, "head_version": r["head_version"],
        "owner_person_id": r["owner_person_id"],
        "taken_down_at": r["taken_down_at"].isoformat() if r["taken_down_at"] else None,
        "taken_down_reason": r["taken_down_reason"]} for r in rows]})


@shared_router.get("/admin/{artifact_id}", summary="Admins: one shared artifact as its viewers see it")
async def admin_read(request: Request, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    await _admin(request)
    conn = await art._conn()
    try:
        row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", artifact_id)
        n = (row["shared_version"] or row["head_version"]) if row else None
        v = await conn.fetchrow("SELECT n, content, created_at FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                artifact_id, n) if row else None
    finally:
        await conn.close()
    if row is None or v is None or (row["share"] == "private" and row["taken_down_at"] is None):
        raise _gone()
    return art._ok({"page": public_page(row, v, await byline(row["owner_person_id"])), "share": row["share"],
                    "owner_person_id": row["owner_person_id"],
                    "taken_down_at": row["taken_down_at"].isoformat() if row["taken_down_at"] else None,
                    "taken_down_reason": row["taken_down_reason"]})


@shared_router.post("/admin/{artifact_id}/takedown", summary="Admins: take a shared artifact down, for good")
async def takedown(request: Request, body: TakedownIn, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    person = await _admin(request)
    conn = await art._conn()
    try:
        row = await conn.fetchrow(
            "UPDATE ask_artifact SET taken_down_at = now(), taken_down_by = $2, taken_down_reason = $3, "
            "share = 'private', share_token_hash = NULL WHERE id = $1 AND taken_down_at IS NULL RETURNING id",
            artifact_id, person.id, " ".join(body.reason.split())[:500])
    finally:
        await conn.close()
    if row is None:
        raise _gone()
    logger.info("[artifacts] %s taken down by %s", artifact_id, person.id)
    return art._ok({"taken_down": True})


@shared_router.post("/admin/{artifact_id}/stop", summary="Admins: stop a shared artifact's link (its owner keeps it)")
async def admin_stop(request: Request, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    """Review 2026-11-22 U13: the gentler tool beside takedown. The link and its embeds stop at
    once (STOP_SQL, the owner's own Stop sharing), and the artifact stays its owner's, who
    sees it as private and may share it again."""
    person = await _admin(request)
    conn = await art._conn()
    try:
        row = await conn.fetchrow(STOP_SQL.replace("WHERE id = $1 RETURNING *",
                                                   ", link_stopped_at = now() WHERE id = $1 AND share <> 'private' RETURNING *"),
                                  artifact_id)
    finally:
        await conn.close()
    if row is None:
        raise _gone()
    logger.info("[artifacts] %s link stopped by admin %s", artifact_id, person.id)
    return art._ok({"stopped": True})


# ── preview links (C3) ─────────────────────────────────────────────────────────

class PreviewIn(BaseModel):
    days: int = Field(7, ge=1, le=30)
    label: Optional[str] = Field(None, max_length=120)


PREVIEW_REFUSALS = {
    "no_project": "This holds members-only material that belongs to no project, so no one else can preview it.",
    "days": "A preview link lasts 1, 7 or 30 days.",
    # askartifacts.PREVIEWS_PER_ARTIFACT, spelled here because tests replace `modules` (pinned by a test).
    "many": "This artifact has 20 live preview links, the most. Revoke one first.",
}
LIVE_PREVIEWS_SQL = ("SELECT count(*) FROM preview_link WHERE artifact_id = $1 AND revoked_at IS NULL "
                     "AND expires_at > now()")
# The ONE read of a preview link: by its hash, live, of an artifact that is still there.
PREVIEW_SQL = """
SELECT p.id AS preview_id, p.artifact_version, p.audience, p.expires_at, a.*
  FROM preview_link p JOIN ask_artifact a ON a.id = p.artifact_id
 WHERE p.token_hash = $1 AND p.revoked_at IS NULL AND p.expires_at > now() AND a.taken_down_at IS NULL
"""


def _preview_row(r) -> dict:
    return {"id": r["id"], "label": r["label"], "version": r["artifact_version"], "audience": r["audience"],
            "created_at": r["created_at"].isoformat(), "expires_at": r["expires_at"].isoformat(),
            "revoked": r["revoked_at"] is not None, "expired": r["expires_at"] <= datetime.datetime.now(datetime.timezone.utc),
            "last_opened_at": r["last_opened_at"].isoformat() if r["last_opened_at"] else None, "opens": r["opens"]}


@router.post("/{artifact_id}/previews", summary="A preview link: a frozen copy of the newest version, for a reviewer")
async def create_preview(request: Request, body: PreviewIn, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    person = await ask._person(request)
    if body.days not in (1, 7, 30):
        raise art._fail(422, PREVIEW_REFUSALS["days"])
    conn = await art._conn()
    try:
        async with conn.transaction():
            await art._own(conn, person.id, artifact_id)
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if not await art.readable(person, row):        # taken down (or gone) since _own: review L5
                raise art._fail(404, "no such artifact")
            audience = art.aa.preview_audience(row)
            if audience is None:
                raise art._fail(422, PREVIEW_REFUSALS["no_project"])
            if await conn.fetchval(LIVE_PREVIEWS_SQL, artifact_id) >= 20:
                raise art._fail(429, PREVIEW_REFUSALS["many"])
            token = art.aa.new_token()
            label = " ".join((body.label or "").split())[:120] or None
            r = await conn.fetchrow(
                "INSERT INTO preview_link (token_hash, artifact_id, artifact_version, project, audience, label, "
                "created_by, expires_at) VALUES ($1, $2, $3, $4, $5, $6, $7, now() + make_interval(days => $8)) RETURNING *",
                art.aa.token_hash(token), artifact_id, row["head_version"],
                row["restricted_to"] if audience == "members" else None, audience, label, person.id, body.days)
    finally:
        await conn.close()
    return art._ok({"preview": _preview_row(r), "token": token})


@router.get("/{artifact_id}/previews", summary="An artifact's preview links, newest first (never their keys)")
async def list_previews(request: Request, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID)):
    person = await ask._person(request)
    conn = await art._conn()
    try:
        await art._own(conn, person.id, artifact_id)
        rows = await conn.fetch("SELECT * FROM preview_link WHERE artifact_id = $1 ORDER BY created_at DESC LIMIT 50",
                                artifact_id)
    finally:
        await conn.close()
    return art._ok({"previews": [_preview_row(r) for r in rows]})


@router.post("/{artifact_id}/previews/{preview_id}/revoke", summary="Revoke a preview link: dead at once")
async def revoke_preview(request: Request, artifact_id: str = Path(..., pattern=art.ARTIFACT_ID),
                         preview_id: int = Path(..., ge=1, le=9_223_372_036_854_775_807)):
    person = await ask._person(request)
    conn = await art._conn()
    try:
        await art._own(conn, person.id, artifact_id)
        r = await conn.fetchrow("UPDATE preview_link SET revoked_at = coalesce(revoked_at, now()) "
                                "WHERE id = $1 AND artifact_id = $2 RETURNING *", preview_id, artifact_id)
    finally:
        await conn.close()
    if r is None:
        raise art._fail(404, "no such preview link")
    return art._ok({"preview": _preview_row(r)})


def _project_access(person, project: str) -> dict:
    """projectsites.project_access, THE one membership rule (tests swap in the real module)."""
    try:
        from modules import projectsites as ps
    except ImportError:  # pragma: no cover - the api image's flat layout
        import projectsites as ps
    return ps.project_access(person, project)


def _member(person, project: Optional[str]) -> bool:
    if person is None or not project:
        return False
    return _project_access(person, project).get("member") is True


@shared_router.post("/preview", summary="The app's read of a preview link's page, by its key")
async def read_preview(request: Request, body: TokenIn):
    await _app_key(request)
    if not re.fullmatch(art.aa.TOKEN_PATTERN, body.token):
        raise _gone()
    conn = await art._conn()
    try:
        row = await conn.fetchrow(PREVIEW_SQL, art.aa.token_hash(body.token))
        if row is None:
            raise _gone()
        members = row["audience"] == "members"
        if members:
            # A restricted artifact's preview: the key alone shows nothing (a leaked link is inert).
            viewer = await _viewer(request)
            if viewer is None:
                raise art._fail(401, "signin")
            if not _member(viewer, row["restricted_to"]):
                raise _gone()
        elif row["restricted_to"] is not None:
            raise _gone()                       # restricted after the link was made: never public
        v = await conn.fetchrow("SELECT n, content, created_at FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                row["id"], row["artifact_version"])
        if v is None:
            raise _gone()
        # A public preview shows only what could be shared anyway: the same content check as a
        # share link, in case restricted_to was ever missed on a write (review 2026-11-23 L2).
        if not members and art.aa.share_refusal(row, art._json(v["content"])) is not None:
            raise _gone()
        await conn.execute("UPDATE preview_link SET last_opened_at = now(), opens = opens + 1 WHERE id = $1",
                           row["preview_id"])
    finally:
        await conn.close()
    page = public_page(row, v, await byline(row["owner_person_id"]), members=members)
    if page is None:
        raise _gone()
    return art._ok({"page": page, "expires_at": row["expires_at"].isoformat(), "audience": row["audience"]})
