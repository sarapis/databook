"""Saved chat artifacts, the person's routes (design study 2026-11-21, Hub f20b70c9, A3).

    POST /ask/artifacts                            save {conversation_id, turn, item: a table id | "answer", title?}
    GET  /ask/artifacts                            the person's artifacts, newest first
    GET  /ask/artifacts/{id}?version=n             one, at its newest version or version n
    POST /ask/artifacts/{id}/rename                {title}
    POST /ask/artifacts/{id}/delete                the artifact and every version
    POST /ask/artifacts/{id}/copy                  a new artifact from its newest version
    POST /ask/artifacts/{id}/versions/{n}/restore  version n becomes the newest
    POST /ask/artifacts/{id}/view                  {base_version, view, table_id?}: a new version
                                                   showing the same data another way (B1)
    POST /ask/artifacts/{id}/rerun                 {base_version, args?}: its recorded lookup run
                                                   again, with changed arguments if given (B3)
    POST /ask/artifacts/{id}/text                  {base_version, body_md}: a document's text as its
                                                   owner typed it, marked human_edited (B5)

⚠ Save copies from the CALLER'S OWN stored transcript (routers/ask.py ask_conversation),
never from the request: the request names a conversation, a turn and an item, nothing
more. A table is checked again by modules/arttable.py (a byte-identical copy of
agent/artifacts.py) before it is stored.
⚠ Every route is the signed-in person's (routers/ask.py _person) and reads through
askartifacts.readable: someone else's artifact is the same 404 as a missing one.
⚠ Private and uncached: every response is no-store, and the tables are revoked from the
MCP's role (askartifacts.ensure).

⚠ A view never changes what a table holds (artview.apply_view only picks, orders,
filters, sorts and cuts the saved rows); what it derives is checked again by arttable
before it is returned, under `shown`, beside the stored `data`.

Preview, sharing and preview links are routers/artifact_share.py (phase C); project sites
are a later step (D).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from modules import arttable
from modules import artview
from modules import mcpcall
from modules import askartifacts as aa
from routers import ask
from routers import project_sites as psr

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ask/artifacts", tags=["Ask Databook"])
NO_STORE = {"Cache-Control": "no-store, private"}
# An artifact id (askartifacts.new_id, ID_PATTERN): spelled here because tests replace `modules`.
ARTIFACT_ID = r"^[A-Za-z0-9_-]{16}$"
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
                        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('ask_artifact'))")
                        await aa.ensure(conn)
                    _ready = True
        except BaseException:
            await conn.close()                   # callers' finally starts after this returns
            raise
    return conn


def _ok(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=NO_STORE)


def _fail(status_code: int, detail: str) -> HTTPException:
    """An error, private and uncached like every answer here."""
    return HTTPException(status_code=status_code, detail=detail, headers=NO_STORE)


def _json(v):
    if isinstance(v, str):
        try:
            return json.loads(v)
        except ValueError:
            return None
    return v


def _summary(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "title": r["title"], "head_version": r["head_version"],
            "share": r["share"], "restricted": r["restricted_to"] is not None,
            # What viewers of its link see (C2): one pinned version, set at share and Update.
            "shared_version": r["shared_version"] if r["share"] != "private" else None,
            "share_latest": bool(r.get("share_latest")) if r["share"] != "private" else False,
            "embed_origins": list(r.get("embed_origins") or []) if r["share"] == "public" else [],
            "shared_at": r["shared_at"].isoformat() if r["share"] != "private" and r["shared_at"] else None,
            "restricted_to": r["restricted_to"] if r["restricted_to"] != aa.NO_PROJECT else None,
            "origin_conversation": r["origin_conversation"], "origin_turn": r["origin_turn"],
            # What was saved from that turn (a table's id, or "answer"): the chat marks it "Saved".
            "origin_item": r["origin_item"],
            # Taken down by an admin (review 2026-11-22 C4): its owner is told why and may delete it.
            "taken_down": bool(r.get("taken_down_at")),
            "taken_down_reason": r.get("taken_down_reason") if r.get("taken_down_at") else None,
            # U8 (re-review 2026-11-23): Databook stopped its link; it is private, and its owner may share it again.
            "link_stopped_at": r["link_stopped_at"].isoformat() if r.get("link_stopped_at") else None,
            "created_at": r["created_at"].isoformat(), "updated_at": r["updated_at"].isoformat()}


class SaveIn(BaseModel):
    conversation_id: str = Field(..., pattern=ask.CONVERSATION_ID)
    turn: int = Field(..., ge=1, le=1_000_000)
    item: str = Field(..., min_length=1, max_length=80)      # a table's id, or "answer"
    title: Optional[str] = Field(None, max_length=400)


class ViewIn(BaseModel):
    base_version: int = Field(..., ge=1, le=100_000)
    view: dict
    table_id: Optional[str] = Field(None, min_length=1, max_length=80)   # a document's table


class RerunIn(BaseModel):
    base_version: int = Field(..., ge=1, le=100_000)
    args: Optional[dict] = None          # changes over the recorded arguments (None drops one)


class TextIn(BaseModel):
    base_version: int = Field(..., ge=1, le=100_000)
    body_md: str = Field(..., min_length=1, max_length=60_000)


class TitleIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=400)


EXISTING_SQL = ("SELECT * FROM ask_artifact WHERE owner_person_id = $1 AND origin_conversation = $2 "
                "AND origin_turn = $3 AND origin_item = $4 ORDER BY created_at LIMIT 1")
INSERT_SQL = """
INSERT INTO ask_artifact (id, owner_person_id, kind, title, restricted_to, origin_conversation,
                          origin_turn, origin_item, origin_record_id, origin_project)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING *
"""
VERSION_SQL = ("INSERT INTO ask_artifact_version (artifact_id, n, content, evidence, made_by, note, sha256) "
               "VALUES ($1, $2, $3::jsonb, $4::jsonb, $5, $6, $7)")
COUNT_SQL = "SELECT count(*) FROM ask_artifact WHERE owner_person_id = $1"
# C6: the oldest versions past MAX_VERSIONS go, never the one a link shows or a live preview pins.
PRUNE_SQL = """
DELETE FROM ask_artifact_version v
WHERE v.artifact_id = $1
  AND v.n <= (SELECT max(n) FROM ask_artifact_version WHERE artifact_id = $1) - $2
  AND v.n <> (SELECT coalesce(shared_version, 0) FROM ask_artifact WHERE id = $1)
  AND NOT EXISTS (SELECT 1 FROM preview_link p WHERE p.artifact_id = $1 AND p.artifact_version = v.n
                  AND p.revoked_at IS NULL AND p.expires_at > now())
"""
VERSIONS_TODAY_SQL = ("SELECT count(*) FROM ask_artifact_version v JOIN ask_artifact a ON a.id = v.artifact_id "
                      "WHERE a.owner_person_id = (SELECT owner_person_id FROM ask_artifact WHERE id = $1) "
                      "AND v.created_at > now() - interval '1 day'")


async def _add_version(conn, artifact_id: str, n: int, *rest):
    """A new version of an existing artifact (every change but the first save): counted against
    the owner's day, then the oldest past the cap are pruned (C6)."""
    if await conn.fetchval(VERSIONS_TODAY_SQL, artifact_id) >= aa.VERSIONS_PER_DAY:
        raise _fail(429, f"You have made {aa.VERSIONS_PER_DAY} changes today, the most in a day. Try again tomorrow.")
    await conn.execute(VERSION_SQL, artifact_id, n, *rest)
    await conn.execute(PRUNE_SQL, artifact_id, aa.MAX_VERSIONS)
PERSON_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('ask_artifact:' || $1::text))"


async def readable(who, row) -> bool:
    """THE read rule every route asks (`who` is a Person or a person id): aa.readable (its
    owner, not taken down) AND, for an artifact restricted to a project, that the owner is
    still a MEMBER of it, read now (docs/ONE-CHAT-PLAN.md S0a). It may hold that project's
    members-only material, so leaving the project closes it, as ask.project_chat_readable
    closes the chat it came from. NO_PROJECT and unrestricted artifacts are the owner's.
    No route calls aa.readable directly (test_project_chats.py)."""
    pid = getattr(who, "id", who)
    if not aa.readable(pid, row):
        return False
    return await still_a_member(who, row)


async def still_a_member(who, row) -> bool:
    """The membership half of `readable` alone, for the owner's own LIST: its SQL already
    keeps it to the owner, and a taken-down artifact stays listed, with the reason (C4)."""
    project = row["restricted_to"]
    if project is None or project == aa.NO_PROJECT:
        return True
    pid = getattr(who, "id", who)
    person = who if hasattr(who, "grants") else await ask._person_by_id(pid)
    return ask.project_chat_readable(person, project)


async def _own(conn, person_id: int, artifact_id: str):
    row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", artifact_id)
    if not await readable(person_id, row):
        raise _fail(404, "no such artifact")
    return row


def _check(raw) -> Optional[dict]:
    """A stored table checked again exactly as the chat checks it, keeping its call (A1)."""
    if not isinstance(raw, dict):
        return None
    table = arttable.clean_table(raw, str(raw.get("tool") or ""))
    if table is None:
        return None
    call = raw.get("call")
    if isinstance(call, dict) and isinstance(call.get("tool"), str):
        table = arttable.with_call(table, call["tool"], call.get("args"))
    return table


def _checked_tables(entry: dict) -> list:
    return [t for t in (_check(raw) for raw in (entry.get("artifacts") or [])[:arttable.MAX_PER_TURN]) if t]


def _shown(entry) -> Optional[dict]:
    """A stored table version ({data, view, ...}) as the page draws it: the data through
    its view, checked again. A view that no longer validates is dropped (the data shows)."""
    if not isinstance(entry, dict) or not isinstance(entry.get("data"), dict):
        return None
    data = entry["data"]
    try:
        view = artview.validate_view(data, entry.get("view") or {})
    except ValueError:
        view = {}
    try:
        d = artview.apply_view(data, view)
    except (KeyError, TypeError, ValueError):
        return None
    table = arttable.clean_table(d["table"], str(data.get("tool") or ""))
    if table is None:
        return None
    return {"table": table, "caption": view.get("caption"), "rows_saved": d["rows_saved"],
            "rows_matching": d["rows_matching"], "view": view}


def _with_shown(kind: str, content):
    """The content a read returns: every table also carries `shown`."""
    if not isinstance(content, dict):
        return content
    if kind == "table":
        return {**content, "shown": _shown(content), "rerunnable": aa.rerunnable(content.get("call"))}
    tables = [{**t, "shown": _shown(t)} if isinstance(t, dict) else t for t in content.get("tables") or []]
    return {**content, "tables": tables}


async def _room(conn, person_id: int, what: str):
    await conn.execute(PERSON_LOCK_SQL, str(person_id))
    if await conn.fetchval(COUNT_SQL, person_id) >= aa.MAX_PER_PERSON:
        raise _fail(429, f"You have {aa.MAX_PER_PERSON} saved artifacts, the most one "
                                                    f"person can keep. Delete some to {what} more.")


@router.post("", summary="Save a table or an answer from the signed-in person's own conversation")
async def save(request: Request, body: SaveIn):
    person = await ask._person(request)
    conn = await _conn()
    try:
        conv = await conn.fetchrow("SELECT transcript, project FROM ask_conversation WHERE id = $1 AND person_id = $2",
                                   body.conversation_id, person.id)
        if conv is None or not ask.project_chat_readable(person, conv["project"]):
            # (S0a: a chat under a project its person has left is gone; nothing is copied out of it.)
            raise _fail(404, "That conversation is gone; ask again to save from it.")
        entry = aa.find_turn(_json(conv["transcript"]), body.turn)
        if entry is None:
            raise _fail(404, "That answer is not in this conversation.")
        project = conv["project"]
        if body.item == aa.ANSWER:
            if entry.get("out_of_scope") or not str(entry.get("answer") or "").strip():
                raise _fail(422, "That turn has no answer to save.")
            tables = [aa.table_content(t, entry.get("at")) for t in _checked_tables(entry)]
            kind, content = "doc", aa.doc_content(entry, tables)
            restricted = aa.restricted_for_doc(entry, project)
            fallback = entry.get("question")
        else:
            raw = next((t for t in entry.get("artifacts") or [] if isinstance(t, dict) and t.get("id") == body.item), None)
            table = _check(raw)
            if table is None:
                raise _fail(404, "That table is not in this answer.")
            kind, content = "table", aa.table_content(table, entry.get("at"))
            restricted = aa.restricted_for_table(table, project)
            fallback = table.get("title")
        record_id = entry.get("record_id") if isinstance(entry.get("record_id"), int) else None
        async with conn.transaction():
            # Under the person's lock, so a double click finds the first save.
            await conn.execute(PERSON_LOCK_SQL, str(person.id))
            existing = await conn.fetchrow(EXISTING_SQL, person.id, body.conversation_id, body.turn, body.item)
            if existing is not None:             # saving the same thing twice opens the first
                return _ok({"artifact": _summary(existing), "created": False})
            await _room(conn, person.id, "save")
            row = await conn.fetchrow(INSERT_SQL, aa.new_id(), person.id, kind, aa.clean_title(body.title, fallback),
                                      restricted, body.conversation_id, body.turn, body.item, record_id, project)
            await conn.execute(VERSION_SQL, row["id"], 1, json.dumps(content), None, "save", None, aa.content_sha(content))
        return _ok({"artifact": _summary(row), "created": True}, 201)
    finally:
        await conn.close()


# The owner's list. Taken-down artifacts stay in it, with the reason (C4); one restricted to a
# project its owner has left does not (S0a: still_a_member, as ask.project_chat_scope in SQL,
# so the LIMIT counts only what is listed). Open ($4 = NO_PROJECT or NULL) is always the owner's.
LIST_SQL = """
SELECT a.*, EXISTS (SELECT 1 FROM ask_conversation c WHERE c.id = a.origin_conversation
                    AND c.person_id = a.owner_person_id) AS chat_exists
FROM ask_artifact a
WHERE a.owner_person_id = $1 AND ($2::text IS NULL OR a.kind = $2)
  AND (a.restricted_to IS NULL OR a.restricted_to = $4 OR $5 OR a.restricted_to = ANY($6::text[]))
ORDER BY a.updated_at DESC LIMIT $3
"""


@router.get("", summary="The signed-in person's saved artifacts, newest first")
async def list_artifacts(request: Request, kind: Optional[str] = Query(None, pattern=r"^(table|doc)$")):
    person = await ask._person(request)
    conn = await _conn()
    try:
        every, slugs = ask.project_chat_scope(person)
        rows = await conn.fetch(LIST_SQL, person.id, kind, aa.MAX_PER_PERSON, aa.NO_PROJECT, every, slugs)
        return _ok({"artifacts": [{**_summary(r), "chat_exists": r["chat_exists"]} for r in rows
                                  if await still_a_member(person, r)],  # S0a: the SQL filters; this is a belt
                    "limit": aa.MAX_PER_PERSON})
    finally:
        await conn.close()


@router.get("/{artifact_id}", summary="One of the signed-in person's artifacts, at a version")
async def read(request: Request, artifact_id: str = Path(..., pattern=ARTIFACT_ID),
               version: Optional[int] = Query(None, ge=1, le=100_000)):
    person = await ask._person(request)
    conn = await _conn()
    try:
        row = await _own(conn, person.id, artifact_id)
        v = await conn.fetchrow("SELECT n, content, made_by, note, created_at FROM ask_artifact_version "
                                "WHERE artifact_id = $1 AND n = $2", artifact_id, version or row["head_version"])
        if v is None:
            raise _fail(404, "no such version")
        versions = await conn.fetch("SELECT n, made_by, note, created_at FROM ask_artifact_version "
                                    "WHERE artifact_id = $1 ORDER BY n DESC", artifact_id)
        chat = (await conn.fetchval("SELECT title FROM ask_conversation WHERE id = $1 AND person_id = $2",
                                    row["origin_conversation"], person.id)) if row["origin_conversation"] else None
        # Its own chat (B2a/B2b): what was asked and what changed, turn by turn.
        thread = await conn.fetchval("SELECT transcript FROM ask_conversation WHERE id = $1 AND person_id = $2 "
                                     "AND artifact_id = $3", row["thread_id"], person.id, artifact_id) \
            if row["thread_id"] else None
        return _ok({"artifact": _summary(row), "chat_title": chat,
                    "thread": {"id": row["thread_id"], "turns": _json(thread) or []} if thread is not None else None,
                    "version": {"n": v["n"], "content": _with_shown(row["kind"], _json(v["content"])),
                                "made_by": v["made_by"],
                                "note": v["note"], "created_at": v["created_at"].isoformat()},
                    "versions": [{"n": x["n"], "made_by": x["made_by"], "note": x["note"],
                                  "created_at": x["created_at"].isoformat()} for x in versions]})
    finally:
        await conn.close()


@router.post("/{artifact_id}/rename", summary="Rename one of the signed-in person's artifacts")
async def rename(request: Request, body: TitleIn, artifact_id: str = Path(..., pattern=ARTIFACT_ID)):
    person = await ask._person(request)
    conn = await _conn()
    try:
        row = await _own(conn, person.id, artifact_id)
        row = await conn.fetchrow("UPDATE ask_artifact SET title = $2, updated_at = now() WHERE id = $1 RETURNING *",
                                  artifact_id, aa.clean_title(body.title, row["title"]))
        if row is None:                          # deleted meanwhile
            raise _fail(404, "no such artifact")
        return _ok({"artifact": _summary(row)})
    finally:
        await conn.close()


@router.post("/{artifact_id}/delete", summary="Delete one of the signed-in person's artifacts and every version")
async def delete(request: Request, artifact_id: str = Path(..., pattern=ARTIFACT_ID)):
    person = await ask._person(request)
    conn = await _conn()
    try:
        # The owner's, taken down or not (C4): deleting publishes nothing, and an artifact an
        # admin took down must not sit in its owner's list and count against their limit for good.
        row = await conn.fetchrow("SELECT owner_person_id FROM ask_artifact WHERE id = $1", artifact_id)
        if row is None or row["owner_person_id"] != person.id:
            raise _fail(404, "no such artifact")
        async with conn.transaction():
            await conn.execute("DELETE FROM ask_artifact WHERE id = $1 AND owner_person_id = $2", artifact_id, person.id)
            # Its own chat goes with it (B2a): a thread is about this artifact and nothing else.
            await conn.execute("DELETE FROM ask_conversation WHERE artifact_id = $1 AND person_id = $2",
                               artifact_id, person.id)
        return _ok({"deleted": True})
    finally:
        await conn.close()


@router.post("/{artifact_id}/copy", summary="A new artifact from the newest version of one of the person's own")
async def copy(request: Request, artifact_id: str = Path(..., pattern=ARTIFACT_ID)):
    person = await ask._person(request)
    conn = await _conn()
    try:
        row = await _own(conn, person.id, artifact_id)
        v = await conn.fetchrow("SELECT content, evidence FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                artifact_id, row["head_version"])
        content = _json(v["content"])
        evidence = json.dumps(_json(v["evidence"])) if v["evidence"] is not None else None
        async with conn.transaction():
            await _room(conn, person.id, "copy")
            # The copy keeps the original's restriction (never cleared) and no tie to its chat.
            new = await conn.fetchrow(INSERT_SQL, aa.new_id(), person.id, row["kind"],
                                      aa.clean_title("Copy of " + row["title"], row["title"]), row["restricted_to"],
                                      None, None, None, None, row["origin_project"])
            await conn.execute(VERSION_SQL, new["id"], 1, json.dumps(content), evidence, "copy", None,
                               aa.content_sha(content))
        return _ok({"artifact": _summary(new)}, 201)
    finally:
        await conn.close()


@router.post("/{artifact_id}/versions/{n}/restore", summary="Make an earlier version the newest")
async def restore(request: Request, artifact_id: str = Path(..., pattern=ARTIFACT_ID),
                  n: int = Path(..., ge=1, le=100_000)):
    person = await ask._person(request)
    conn = await _conn()
    try:
        await _own(conn, person.id, artifact_id)
        async with conn.transaction():
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if row is None:                      # deleted meanwhile
                raise _fail(404, "no such artifact")
            v = await conn.fetchrow("SELECT content, evidence FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                    artifact_id, n)
            if v is None:
                raise _fail(404, "no such version")
            content, head = _json(v["content"]), row["head_version"] + 1
            await _add_version(conn, artifact_id, head, json.dumps(content),
                               json.dumps(_json(v["evidence"])) if v["evidence"] is not None else None,
                               "restore", f"from version {n}", aa.content_sha(content))
            row = await conn.fetchrow("UPDATE ask_artifact SET head_version = $2, updated_at = now() "
                                      "WHERE id = $1 RETURNING *", artifact_id, head)
        return _ok({"artifact": _summary(row)})
    finally:
        await conn.close()


@router.post("/{artifact_id}/view", summary="Show an artifact's table another way: a new version, same data")
async def set_view(request: Request, body: ViewIn, artifact_id: str = Path(..., pattern=ARTIFACT_ID)):
    person = await ask._person(request)
    conn = await _conn()
    try:
        await _own(conn, person.id, artifact_id)
        async with conn.transaction():
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if row is None:                      # deleted meanwhile
                raise _fail(404, "no such artifact")
            if row["head_version"] != body.base_version:
                raise _fail(409, "This artifact changed in another tab. Reload to see its newest version.")
            v = await conn.fetchrow("SELECT content, evidence FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                    artifact_id, row["head_version"])
            content = _json(v["content"])
            entry, where = _view_target(row["kind"], content, body.table_id)
            data = entry["data"]
            try:
                old = artview.validate_view(data, entry.get("view") or {})
                new = artview.validate_view(data, body.view)
            except ValueError as e:
                raise _fail(422, str(e)) from None
            if new == old:
                return _ok({"artifact": _summary(row), "changed": False, "note": "No change"})
            shown = _shown({**entry, "view": new})
            if shown is None:
                raise _fail(422, "That view leaves nothing to show.")
            note = artview.describe_view(data, old, new)
            new_content = _put_view(content, where, new)
            head = row["head_version"] + 1
            await _add_version(conn, artifact_id, head, json.dumps(new_content),
                               json.dumps(_json(v["evidence"])) if v["evidence"] is not None else None,
                               "view", note[:500], aa.content_sha(new_content))
            row = await conn.fetchrow("UPDATE ask_artifact SET head_version = $2, updated_at = now() "
                                      "WHERE id = $1 RETURNING *", artifact_id, head)
        return _ok({"artifact": _summary(row), "changed": True, "note": note, "shown": shown})
    finally:
        await conn.close()


@router.post("/{artifact_id}/rerun", summary="Run a saved table's lookup again: a new version with today's data")
async def rerun(request: Request, body: RerunIn, artifact_id: str = Path(..., pattern=ARTIFACT_ID)):
    person = await ask._person(request)
    out = await run_again(person.id, artifact_id, body.base_version, body.args, "rerun")
    if out.get("version") is None:
        raise _fail(*rerun_failure(out))
    return _ok(out)


def rerun_failure(out: dict) -> tuple:
    """Why a re-run wrote nothing, as (status, words)."""
    known = {
        "gone": (404, "no such artifact"),
        "changed": (409, "This artifact changed in another tab. Reload to see its newest version."),
        "not_rerunnable": (422, "This table's lookup can't be run again."),
        "invalid": (422, out.get("detail") or "Those arguments can't be used."),
        "limit": (429, limit_words()),
    }
    return known.get(out.get("refused"), (502, out.get("detail") or "The lookup failed; nothing was changed."))


def limit_words() -> str:
    return f"You have run {aa.RERUNS_PER_DAY} lookups again today, the most for one day. Try again tomorrow."


async def run_again(person_id: int, artifact_id: str, base_version: int, changes, made_by: str) -> dict:
    """Run a saved table's recorded lookup again (changes over its arguments), check what
    comes back exactly as the chat checks it, and write it as a version: the same table id
    from the same open tool, with today's date, keeping the view where it still fits.
    A failure writes nothing and is never data. Returns {"version", "note", "shown"} or
    {"version": None, "refused": reason[, "detail"]}. B3: the page's "Run again" and the
    artifact chat's rerun_lookup both come here."""
    conn = await _conn()
    try:
        row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", artifact_id)
        if not await readable(person_id, row) or row["kind"] != "table":
            return {"version": None, "refused": "gone"}
        v = await conn.fetchrow("SELECT content FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                artifact_id, row["head_version"])
        content = _json(v["content"]) if v else None
        if row["head_version"] != base_version:
            return {"version": None, "refused": "changed"}
        call = content.get("call") if isinstance(content, dict) else None
        if not aa.rerunnable(call) or not isinstance(content.get("data"), dict):
            return {"version": None, "refused": "not_rerunnable"}
        try:
            args = aa.merged_args(call, changes)
        except ValueError as e:
            return {"version": None, "refused": "invalid", "detail": str(e)}
        if not await conn.fetchval(aa.RERUN_COUNT_SQL, person_id, ask.today(), aa.RERUNS_PER_DAY):
            return {"version": None, "refused": "limit"}
    finally:
        await conn.close()
    # The lookup, outside any transaction (it can take seconds).
    try:
        result = await mcpcall.call_tool(call["tool"], args)
    except mcpcall.McpCallError as e:
        logger.warning("ask_artifacts: re-run of %s failed: %s", call["tool"], e)
        return {"version": None, "refused": "failed", "detail": "The lookup failed; nothing was changed. Try again later."}
    from types import SimpleNamespace
    tables = arttable.from_result(SimpleNamespace(isError=bool(result.get("isError")),
                                                  structuredContent=result.get("structuredContent")), call["tool"], args)
    old_id = content["data"].get("id")
    table = next((t for t in tables if t.get("id") == old_id), None)
    if table is None:
        return {"version": None, "refused": "failed",
                "detail": "The lookup no longer returns this table; nothing was changed."}
    try:
        view = artview.validate_view(table, content.get("view") or {})
    except ValueError:
        view = {}                                # the old view no longer fits the new columns
    new_content = {**aa.table_content(table, aa.now_iso()), "view": view}
    note = aa.describe_rerun(call.get("args") or {}, args)
    conn = await _conn()
    try:
        async with conn.transaction():
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if not await readable(person_id, row):
                return {"version": None, "refused": "gone"}
            if row["head_version"] != base_version:
                return {"version": None, "refused": "changed"}
            head = base_version + 1
            await _add_version(conn, artifact_id, head, json.dumps(new_content), None, made_by,
                               note, aa.content_sha(new_content))
            await conn.execute("UPDATE ask_artifact SET head_version = $2, updated_at = now() WHERE id = $1",
                               artifact_id, head)
        return {"version": head, "note": note, "shown": _shown(new_content), "artifact": _summary(
            {**dict(row), "head_version": head})}
    finally:
        await conn.close()


@router.post("/{artifact_id}/text", summary="A document's text as its owner typed it: a new version, marked")
async def set_text(request: Request, body: TextIn, artifact_id: str = Path(..., pattern=ARTIFACT_ID)):
    """The owner's own words (B5, owner decision 5): no model and no figure check, so the
    version is marked human_edited and every page that shows it says "Edited by its author".
    The text is stored as Markdown and always rendered with its HTML escaped."""
    person = await ask._person(request)
    if not body.body_md.strip():
        raise _fail(422, "The text is empty.")
    conn = await _conn()
    try:
        await _own(conn, person.id, artifact_id)
        async with conn.transaction():
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if row is None:
                raise _fail(404, "no such artifact")
            if row["kind"] != "doc":
                raise _fail(422, "Only a document's text can be typed into.")
            if row["head_version"] != body.base_version:
                raise _fail(409, "This artifact changed in another tab. Reload to see its newest version.")
            v = await conn.fetchrow("SELECT content, evidence FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                    artifact_id, row["head_version"])
            content = _json(v["content"]) or {}
            text = aa.known_marks_only(body.body_md.replace("\r\n", "\n"), content.get("sources"))
            if text == content.get("body_md"):
                return _ok({"artifact": _summary(row), "changed": False})
            new_content = {**content, "body_md": text, "human_edited": True}
            head = row["head_version"] + 1
            await _add_version(conn, artifact_id, head, json.dumps(new_content),
                               json.dumps(_json(v["evidence"])) if v["evidence"] is not None else None,
                               "manual", None, aa.content_sha(new_content))
            row = await conn.fetchrow("UPDATE ask_artifact SET head_version = $2, updated_at = now() "
                                      "WHERE id = $1 RETURNING *", artifact_id, head)
        return _ok({"artifact": _summary(row), "changed": True})
    finally:
        await conn.close()


def _view_target(kind: str, content, table_id: Optional[str]):
    """The table a view applies to: the artifact's own, or a document's table by its id."""
    if not isinstance(content, dict):
        raise _fail(422, "This version can't be changed.")
    if kind == "table":
        if table_id is not None or not isinstance(content.get("data"), dict):
            raise _fail(422, "This artifact is one table; name no other.")
        return content, None
    for i, t in enumerate(content.get("tables") or []):
        if isinstance(t, dict) and isinstance(t.get("data"), dict) and t["data"].get("id") == table_id:
            return t, i
    raise _fail(404, "That table is not in this document.")


def _put_view(content: dict, where: Optional[int], view: dict) -> dict:
    if where is None:
        return {**content, "view": view}
    tables = list(content["tables"])
    tables[where] = {**tables[where], "view": view}
    return {**content, "tables": tables}


# ── called by routers/ask.py ────────────────────────────────────────────────

# What the artifact chat can change: tables (B2a) and documents (B4).
CHAT_KINDS = ("table", "doc")
DOC_CHARS = 60_000                  # a document's text (agent/artifact_doc.MAX_TEXT_CHARS)
EVIDENCE_BYTES = 200_000            # what may back its figures, oldest lookups dropped first
MAX_DOC_TABLES = 12
# The column values the model is shown per text column, so "only Dept A" can match a value.
SAMPLE_VALUES = 12


async def artifact_thread(person_id: int, artifact_id: str) -> Optional[str]:
    """The artifact's own chat thread, for its owner (E3: editing from the original chat
    continues it rather than starting a new one), or None."""
    conn = await _conn()
    try:
        row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", artifact_id)
        return row["thread_id"] if await readable(person_id, row) else None
    finally:
        await conn.close()


async def editable_by_chat(person_id: int, artifact_id: str) -> bool:
    """May this person open a chat turn on this artifact? Their own, live, and a kind the
    chat can change."""
    conn = await _conn()
    try:
        row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", artifact_id)
        return await readable(person_id, row) and row["kind"] in CHAT_KINDS
    finally:
        await conn.close()


def _samples(data: dict) -> dict:
    """{column key: up to SAMPLE_VALUES distinct values as the page prints them}, text and
    link columns only: what a filter on that column can name."""
    out = {}
    for c in data.get("columns") or []:
        if c.get("format") not in ("text", "link"):
            continue
        seen = []
        for r in data.get("rows") or []:
            v = r.get(c["key"] + "__text") or r.get(c["key"])
            if isinstance(v, str) and v and v not in seen:
                seen.append(v[:80])
            if len(seen) >= SAMPLE_VALUES:
                break
        out[c["key"]] = seen
    return out


async def for_chat(person_id: int, artifact_id: str) -> Optional[dict]:
    """What the artifact engine is handed at redeem: the artifact as it stands now (its
    newest version's columns and view, never another person's), or None."""
    conn = await _conn()
    try:
        row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", artifact_id)
        if not await readable(person_id, row) or row["kind"] not in CHAT_KINDS:
            return None
        v = await conn.fetchrow("SELECT content, evidence FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                artifact_id, row["head_version"])
        content = _json(v["content"]) if v else None
        if row["kind"] == "doc":
            if not isinstance(content, dict):
                return None
            evidence = _json(v["evidence"]) if v.get("evidence") is not None else None
            return {"id": row["id"], "kind": "doc", "title": row["title"], "head_version": row["head_version"],
                    "thread_id": row["thread_id"],
                    "doc": {"body_md": content.get("body_md") or "",
                            "tables": [t["data"] for t in content.get("tables") or []
                                       if isinstance(t, dict) and isinstance(t.get("data"), dict)],
                            "evidence": [e for e in (evidence or []) if isinstance(e, str)],
                            # New sources are numbered after these (agent/artifact_doc).
                            "sources_max": aa.sources_max(content)},
                    # Its lookups: the open Databook MCP's read-only tools, nothing else (B4).
                    "lookup_tools": sorted(aa.PUBLIC_DATA_TOOLS)}
        if not isinstance(content, dict) or not isinstance(content.get("data"), dict):
            return None
        data = content["data"]
        try:
            view = artview.validate_view(data, content.get("view") or {})
        except ValueError:
            view = {}
        call = content.get("call")
        return {"id": row["id"], "kind": row["kind"], "title": row["title"], "head_version": row["head_version"],
                "thread_id": row["thread_id"],
                # Its recorded lookup, when it may be run again (B3): the tool and its arguments.
                "call": {"tool": call["tool"], "args": call["args"]} if aa.rerunnable(call) else None,
                "table": {"title": data.get("title"), "columns": data.get("columns") or [],
                          "rows": len(data.get("rows") or []), "total_rows": data.get("total_rows"),
                          "has_chart": isinstance(data.get("chart"), dict),
                          "chart": data.get("chart") if isinstance(data.get("chart"), dict) else None,
                          "values": _samples(data)},
                "view": view}
    finally:
        await conn.close()


async def write_chat_version(person_id: int, artifact_id: str, base_version: int, view, rerun=None, doc=None) -> dict:
    """_write_chat_version, with the day's version limit (C6) said as a refusal: the settle
    that calls it must finish, never fail on a person's limit."""
    try:
        return await _write_chat_version(person_id, artifact_id, base_version, view, rerun=rerun, doc=doc)
    except HTTPException as e:
        if e.status_code != 429:
            raise
        return {"version": None, "refused": "invalid", "detail": str(e.detail)}


async def _write_chat_version(person_id: int, artifact_id: str, base_version: int, view, rerun=None, doc=None) -> dict:
    """The artifact chat's change, written as a version made_by "chat" if the artifact is
    still at base_version and the view passes the same rules as the page's controls.
    Returns {"version": n, "note": ...} or {"version": None, "refused": reason}. A retried
    settle finds the version it already wrote. `rerun` ({"args": changes}): run the lookup
    again instead (B3, run_again), counted against the person's daily re-runs."""
    if doc is not None:
        return await write_doc_version(person_id, artifact_id, base_version, doc)
    if rerun is not None:
        conn = await _conn()
        try:                                   # a retried settle finds the re-run it already wrote
            row = await conn.fetchrow("SELECT head_version FROM ask_artifact WHERE id = $1 AND owner_person_id = $2",
                                      artifact_id, person_id)
            if row and row["head_version"] == base_version + 1:
                done = await conn.fetchrow("SELECT made_by, note FROM ask_artifact_version WHERE artifact_id = $1 "
                                           "AND n = $2 AND created_at > now() - interval '5 minutes'",
                                           artifact_id, row["head_version"])
                if done and done["made_by"] == "rerun":
                    return {"version": row["head_version"], "note": done["note"]}
        finally:
            await conn.close()
        out = await run_again(person_id, artifact_id, base_version,
                              rerun.get("args") if isinstance(rerun, dict) else None, "rerun")
        return {k: out[k] for k in ("version", "note", "refused", "detail") if k in out}
    conn = await _conn()
    try:
        async with conn.transaction():
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if not await readable(person_id, row) or row["kind"] not in CHAT_KINDS:
                return {"version": None, "refused": "gone"}
            v = await conn.fetchrow("SELECT content, evidence, made_by, note FROM ask_artifact_version "
                                    "WHERE artifact_id = $1 AND n = $2", artifact_id, row["head_version"])
            content = _json(v["content"])
            if row["head_version"] != base_version:
                if (row["head_version"] == base_version + 1 and v["made_by"] == "chat"
                        and isinstance(content, dict) and content.get("view") == view):
                    return {"version": row["head_version"], "note": v["note"]}      # this settle, retried
                return {"version": None, "refused": "changed"}
            data = content["data"]
            try:
                old = artview.validate_view(data, content.get("view") or {})
                new = artview.validate_view(data, view)
            except ValueError as e:
                return {"version": None, "refused": "invalid", "detail": str(e)}
            if new == old:
                return {"version": None, "refused": "unchanged"}
            if _shown({**content, "view": new}) is None:
                return {"version": None, "refused": "invalid", "detail": "That view leaves nothing to show."}
            note = artview.describe_view(data, old, new)
            new_content = {**content, "view": new}
            head = row["head_version"] + 1
            await _add_version(conn, artifact_id, head, json.dumps(new_content),
                               json.dumps(_json(v["evidence"])) if v["evidence"] is not None else None,
                               "chat", note[:500], aa.content_sha(new_content))
            await conn.execute("UPDATE ask_artifact SET head_version = $2, updated_at = now() WHERE id = $1",
                               artifact_id, head)
            return {"version": head, "note": note}
    finally:
        await conn.close()


def _clean_removed(raw) -> list:
    out = []
    for r in (raw or [])[:200] if isinstance(raw, list) else []:
        if isinstance(r, dict) and isinstance(r.get("sentence"), str):
            out.append({"sentence": r["sentence"][:2000],
                        "figures": [str(f)[:80] for f in (r.get("figures") or [])[:20]] if isinstance(r.get("figures"), list) else []})
    return out


async def write_doc_version(person_id: int, artifact_id: str, base_version: int, doc) -> dict:
    """The document chat's change (B4), written as a version made_by "chat": its new text
    (figure-checked by the chat service, as every chat answer is), tables added from this
    turn's lookups (checked again by arttable) or removed, and the lookups' text added to
    what backs its figures (EVIDENCE_BYTES, oldest first out). A table from a tool that is
    not open makes the document restricted; restricted_to only ever grows."""
    if not isinstance(doc, dict) or not isinstance(doc.get("body_md"), str) or not doc["body_md"].strip():
        return {"version": None, "refused": "invalid", "detail": "The new text is empty."}
    if len(doc["body_md"]) > DOC_CHARS:
        return {"version": None, "refused": "invalid", "detail": "The new text is too long."}
    added = [t for t in (_check(raw) for raw in (doc.get("tables_add") or [])[:6]) if t]
    drop = {i for i in (doc.get("tables_remove") or []) if isinstance(i, str)}
    new_ev = [e for e in (doc.get("evidence_add") or []) if isinstance(e, str)][:20]
    conn = await _conn()
    try:
        async with conn.transaction():
            row = await conn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1 FOR UPDATE", artifact_id)
            if not await readable(person_id, row) or row["kind"] != "doc":
                return {"version": None, "refused": "gone"}
            v = await conn.fetchrow("SELECT content, evidence, made_by FROM ask_artifact_version "
                                    "WHERE artifact_id = $1 AND n = $2", artifact_id, row["head_version"])
            content = _json(v["content"]) or {}
            if row["head_version"] != base_version:
                if (row["head_version"] == base_version + 1 and v["made_by"] == "chat"
                        and content.get("body_md") == aa.known_marks_only(doc["body_md"], content.get("sources"))):
                    return {"version": row["head_version"], "note": None}        # this settle, retried
                return {"version": None, "refused": "changed"}
            tables = [t for t in content.get("tables") or []
                      if not (isinstance(t, dict) and (t.get("data") or {}).get("id") in drop)]
            have = {(t.get("data") or {}).get("id") for t in tables if isinstance(t, dict)}
            for t in added:
                if t.get("id") not in have and len(tables) < MAX_DOC_TABLES:
                    tables.append(aa.table_content(t, aa.now_iso()))
                    have.add(t.get("id"))
            evidence = [e for e in (_json(v["evidence"]) or []) if isinstance(e, str)] + new_ev
            while evidence and len(json.dumps(evidence)) > EVIDENCE_BYTES:
                evidence.pop(0)
            listed = [s for s in content.get("sources") or [] if isinstance(s, dict)]
            sources = listed + aa.clean_sources_add(doc.get("sources_add"), aa.sources_max(content),
                                                  aa.MAX_DOC_SOURCES - len(listed))
            new_content = {**content, "body_md": aa.known_marks_only(doc["body_md"], sources), "tables": tables,
                           "sources": sources,
                           "removed": _clean_removed(doc.get("removed"))}
            restricted = row["restricted_to"]
            if restricted is None and any(aa.restricted_for_table(t, None) is not None for t in added):
                restricted = aa.NO_PROJECT
            head = row["head_version"] + 1
            await _add_version(conn, artifact_id, head, json.dumps(new_content),
                               json.dumps(evidence) if evidence else None, "chat", None, aa.content_sha(new_content))
            await conn.execute("UPDATE ask_artifact SET head_version = $2, updated_at = now(), "
                               "restricted_to = coalesce(restricted_to, $3) WHERE id = $1", artifact_id, head, restricted)
            return {"version": head, "note": None}
    finally:
        await conn.close()


# Why the artifact chat's change was not written, in the words the reader sees (the chat
# service says the same: agent/service.py ARTIFACT_REFUSALS).
CHAT_REFUSALS = {
    "changed": "This artifact changed in another tab, so nothing was changed. Reload to see its newest version.",
    "gone": "This artifact is no longer here.",
    "not_rerunnable": "This table's lookup can't be run again.",
}


def refusal_words(edit: dict) -> str:
    if edit.get("refused") == "limit":
        return limit_words()
    if edit.get("refused") in CHAT_REFUSALS:
        return CHAT_REFUSALS[edit["refused"]]
    if edit.get("detail"):
        return f"That change wasn't saved: {edit['detail']}"
    return "That change couldn't be saved just now. Try again."


async def link_thread(person_id: int, artifact_id: str, conversation_id: str) -> None:
    """The artifact's own thread, set from its first turn and never moved."""
    conn = await _conn()
    try:
        await conn.execute("UPDATE ask_artifact SET thread_id = $3 WHERE id = $1 AND owner_person_id = $2 "
                           "AND thread_id IS NULL", artifact_id, person_id, conversation_id)
    finally:
        await conn.close()


async def unlink_conversation(person_id: int, conversation_id: str) -> int:
    """A deleted chat's artifacts stay (owner 2026-11-21, decision 3), untied from it.
    Returns how many stay."""
    conn = await _conn()
    try:
        rows = await conn.fetch("UPDATE ask_artifact SET origin_conversation = NULL, origin_turn = NULL "
                                "WHERE owner_person_id = $1 AND origin_conversation = $2 RETURNING id",
                                person_id, conversation_id)
        return len(rows)
    finally:
        await conn.close()


async def forget_person(person_id: int, account: bool) -> int:
    """Clearing one's Ask history keeps the artifacts, untied from their chats; deleting the
    ACCOUNT deletes them and every version (decision 8). Returns how many were deleted."""
    conn = await _conn()
    try:
        if account:
            return len(await conn.fetch("DELETE FROM ask_artifact WHERE owner_person_id = $1 RETURNING id", person_id))
        await conn.execute("UPDATE ask_artifact SET origin_conversation = NULL, origin_turn = NULL "
                           "WHERE owner_person_id = $1", person_id)
        return 0
    finally:
        await conn.close()
