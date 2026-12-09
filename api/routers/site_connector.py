"""A project site's connector for AI assistants (PROJECT-SITES-PLAN decision 47; parity
item 3; modules/siteconnect.py for the rules, modules/sitemcp.py for the protocol).

nginx sends these paths on databook.nyc here (nginx/conf.d/ssl.conf):
  GET  /.well-known/oauth-protected-resource/sites/{p}/mcp   RFC 9728
  GET  /.well-known/oauth-authorization-server              RFC 8414
  POST /oauth/register | /oauth/token | /oauth/revoke         RFC 7591, 6749, 7009
  POST /sites/{p}/mcp                                        the connector (MCP, JSON)
The approval page is the APP's (/connect/authorize, where the person's session is); it
calls the person-facing routes below with their token, as every Workspace page does:
  GET  /oauth/clients/{id}             what to show on the approval page
  POST /oauth/codes                    the person approved: a one-time code
  GET  /oauth/connections, POST /oauth/connections/{id}/revoke   /my/ai-tools

⚠ An access token is accepted by `/sites/{p}/mcp` ONLY, for its own project. Nothing
else in the api reads it, so a connection can never act as a signed-in session.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import sys

import asyncpg
from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, Response

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import projectsites as ps
    import siteaddress
    import siteconnect as sx
    import sitemcp
    import sitecite
    import sitecomments as sc
    import sitedata
    import sitetasks as st
    import useridentity
except ImportError:                                     # pragma: no cover
    from modules import sitetasks as st
    from modules import projectsites as ps
    from modules import siteaddress
    from modules import siteconnect as sx
    from modules import sitemcp
    from modules import sitecite
    from modules import sitecomments as sc
    from modules import sitedata
    from modules import useridentity

from modules.errfmt import exc_str
from modules.pgint import Int8Id
from routers import project_sites as psr
from routers import site_tasks as sts
from routers.org_admin import gate

router = APIRouter(tags=["Project site connector"])
logger = logging.getLogger(__name__)
_ready = False


async def _conn():
    """A connection with the connector's tables made sure of once per process (after the
    site tables: project_sites._conn takes the schema lock)."""
    global _ready
    conn = await psr._conn()
    if not _ready:
        try:
            await sx.ensure_tables(conn)
            _ready = True
        except BaseException:
            await conn.close()   # a pooled connection: never strand it (performance #1434)
            raise
    return conn


def _oauth_error(e: sx.OAuthError, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": e.code, "error_description": str(e)}, status_code=status,
                        headers={"Cache-Control": "no-store"})


# ── discovery ───────────────────────────────────────────────────────────────

@router.get("/.well-known/oauth-protected-resource/sites/{project}/mcp", include_in_schema=False)
async def resource_metadata(project: str):
    project = psr._slug(project)
    return JSONResponse(sx.protected_resource_metadata(project))


@router.get("/.well-known/oauth-authorization-server", include_in_schema=False)
@router.get("/.well-known/oauth-authorization-server/sites/{project}/mcp", include_in_schema=False)
async def server_metadata(project: str | None = None):
    return JSONResponse(sx.authorization_server_metadata())


# ── the OAuth endpoints a client calls ──────────────────────────────────────

@router.post("/oauth/register", summary="Register an AI assistant (RFC 7591; public clients only)")
async def register(payload: dict = Body(...)):
    conn = await _conn()
    try:
        return JSONResponse(await sx.register(conn, payload), status_code=201)
    except sx.OAuthError as e:
        return _oauth_error(e)
    finally:
        await conn.close()


@router.post("/oauth/token", summary="Exchange a code, or refresh (RFC 6749; PKCE required)")
async def token(request: Request):
    form = await request.form()
    grant = form.get("grant_type")
    conn = await _conn()
    try:
        if grant == "authorization_code":
            out = await sx.exchange_code(conn, str(form.get("code") or ""), str(form.get("client_id") or ""),
                                         str(form.get("redirect_uri") or ""), str(form.get("code_verifier") or ""))
        elif grant == "refresh_token":
            out = await sx.refresh(conn, str(form.get("refresh_token") or ""), str(form.get("client_id") or ""))
        else:
            raise sx.OAuthError("unsupported_grant_type", "authorization_code or refresh_token")
        return JSONResponse(out, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})
    except sx.OAuthError as e:
        return _oauth_error(e)
    finally:
        await conn.close()


@router.post("/oauth/revoke", summary="Revoke a token and its connection (RFC 7009)")
async def revoke(request: Request):
    form = await request.form()
    conn = await _conn()
    try:
        await sx.revoke_token(conn, str(form.get("token") or ""))
    finally:
        await conn.close()
    return Response(status_code=200)


# ── what the app's approval page and /my/ai-tools call, as the person ─────────

async def _person(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "connecting an assistant needs a signed-in person")
    return person


@router.get("/oauth/clients/{client_id}", summary="An assistant's registered name and redirects (signed in)")
async def client_info(client_id: str, request: Request):
    await _person(request)
    conn = await _conn()
    try:
        c = await sx.client(conn, client_id)
    finally:
        await conn.close()
    if c is None:
        raise HTTPException(404, "no such client")
    return c


@router.post("/oauth/codes", summary="The signed-in person approved an assistant on a project")
async def approve(request: Request, payload: dict = Body(...)):
    person = await _person(request)
    project = sx.project_of_resource(payload.get("resource")) or str(payload.get("project") or "")
    project = psr._slug(project)
    # 404 unless the project has a live site this person may read (a private one: members only).
    await psr._live(project, ps.project_access(person, project)["member"])
    conn = await _conn()
    try:
        code = await sx.issue_code(conn, str(payload.get("client_id") or ""), person.id, project,
                                   str(payload.get("redirect_uri") or ""), str(payload.get("code_challenge") or ""),
                                   str(payload.get("code_challenge_method") or ""))
    except sx.OAuthError as e:
        raise HTTPException(422, {"error": e.code, "error_description": str(e)})
    finally:
        await conn.close()
    return {"code": code, "project": project, "issuer": sx.public_base()}


@router.get("/oauth/connections", summary="The signed-in person's connected assistants")
async def my_connections(request: Request):
    person = await _person(request)
    conn = await _conn()
    try:
        return {"connections": await sx.connections(conn, person.id)}
    finally:
        await conn.close()


@router.post("/oauth/connections/{grant_id}/revoke", summary="Disconnect one assistant")
async def my_disconnect(grant_id: Int8Id, request: Request):
    person = await _person(request)
    conn = await _conn()
    try:
        if not await sx.disconnect(conn, person.id, grant_id):
            raise HTTPException(404, "no such connection")
    finally:
        await conn.close()
    return {"ok": True}


# ── the connector ───────────────────────────────────────────────────────────

def _text(fragment: str | None) -> str:
    """Compiled HTML -> plain text for a model: tags out, entities decoded, blank runs folded."""
    t = re.sub(r"<(br|/p|/li|/h\d)\s*/?>", "\n", fragment or "", flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", t)).strip()


def _q_slug(q: dict) -> str:
    return sc.question_slug(q)


def tools_for(project: str, person, view: dict, sources: dict, version_id, answers: dict,
              mine: list, waiting: list) -> list:
    """The connector's tools for one person on one project, over THEIR view of the live
    version (projectsites.for_viewer): what the site would show them, nothing more."""
    m = view["manifest"]
    member = view["viewer"]["member"]
    addressees = m.get("addressees") or {}
    by_number = {q.get("number"): q for q in m.get("questions") or [] if not q.get("hidden")}
    base = sx.public_base()

    def who(q):
        return ", ".join((addressees.get(k) or {}).get("name", k) for k in siteaddress.names(q))

    def find(number) -> dict:
        try:
            q = by_number.get(int(str(number).lstrip("Qq")))
        except ValueError:
            q = None
        if q is None:
            raise sitemcp.ToolError(f"There is no question {number} on this site. list_questions shows them.")
        return q

    site_name = (m.get("project") or {}).get("name") or project
    doc_titles = {d.get("slug"): d.get("title") or d.get("slug") for d in m.get("docs") or []}

    def source(kind, title, link, mark=None) -> dict:
        """What a project chat cites (SITE-SHELL-AND-CHAT-PLAN §8 F2): the version is the live
        one this person read, which the answer record pins (routers/ask.py settle)."""
        return {"kind": kind, "title": title, "link": link, "version": version_id, "mark": mark}

    async def about_parts(_args):
        docs = [f"- {d['slug']}: {d.get('title') or d['slug']}" + (f" ({d['type']})" if d.get("type") not in (None, "doc") else "")
                for d in m.get("docs") or [] if not d.get("partial")]
        c = m.get("counts") or {}
        lines = [f"# {site_name}",
                 (m.get("project") or {}).get("tagline") or "",
                 f"Site: {base}{ps.site_root(project)}",
                 f"You are connected as {person.name or 'a Databook person'}"
                 + (" (a project member)" if member else "") + ".",
                 f"{c.get('open', 0)} open questions, {c.get('documents', 0)} documents.",
                 f"Waiting on you: {len(waiting)} question(s)" + (f" (as {', '.join((addressees.get(k) or {}).get('name', k) for k in mine)})" if mine else "") + ".",
                 "", "Documents (read_document takes the slug):", *docs]
        if addressees:
            lines += ["", "Questions can wait on: " + ", ".join(f"{a.get('name', k)} ({k})" for k, a in addressees.items())]
        return [{"source": source("site", f"{site_name}: about this site", f"{base}{ps.site_root(project)}"),
                 "text": "\n".join(x for x in lines if x is not None)}]

    async def read_document_parts(args):
        slug = str(args.get("slug") or "").strip()
        text = sources.get(slug)
        if text is None or slug not in {d.get("slug") for d in m.get("docs") or []}:
            raise sitemcp.ToolError(f"There is no document {slug!r} here. about_this_site lists them.")
        if not member:
            text = ps.strip_members_markdown(text)
        link = f"{base}{ps.site_root(project)}/{slug}"
        title = doc_titles.get(slug) or slug
        # One part per section (sitecite: the compiler's anchor ids), so an answer cites the
        # section it rests on; the "Source:" line rides with the first.
        parts = []
        for i, (anchor, heading, body) in enumerate(sitecite.sections(text)):
            parts.append({"source": source("document", f"{title} › {heading}" if heading else title,
                                           f"{link}#{anchor}" if anchor else link),
                          "text": (f"Source: {link}\n\n" if i == 0 else "") + body})
        return parts or [{"source": source("document", title, link), "text": f"Source: {link}\n\n"}]

    async def list_questions_parts(args):
        open_only = args.get("open_only", True) is not False
        to = str(args.get("waiting_on") or "").strip()
        rows = []
        for q in sorted(by_number.values(), key=lambda q: q.get("number") or 0):
            if open_only and q.get("resolved"):
                continue
            if args.get("waiting_on_me") and _q_slug(q) not in waiting:
                continue
            if to and to not in siteaddress.names(q):
                continue
            n = len(answers.get(_q_slug(q)) or [])
            rows.append(f"Q{q['number']} [{'resolved' if q.get('resolved') else 'open'}; "
                        f"{'members only' if q.get('audience') != 'public' else 'public'}"
                        + (f"; waiting on {who(q)}" if who(q) else "") + f"; {n} answer{'s' if n != 1 else ''}] "
                        + _text(q.get("body"))[:300] + f"  ({q.get('doc')}#{q.get('section')})")
        text = ("\n".join(rows) + "\n\nread_question gives one in full, with its answers.") if rows else "No questions match."
        return [{"source": source("questions", f"{site_name}: its questions", f"{base}{ps.site_root(project)}/questions"),
                 "text": text}]

    async def read_question_parts(args):
        q = find(args.get("number"))
        a = answers.get(_q_slug(q)) or []
        out = [f"Q{q['number']} ({'resolved' if q.get('resolved') else 'open'})",
               f"Link: {base}{ps.site_root(project)}/questions#q{q['number']}",
               f"In: {q.get('doc')}, section {q.get('section_title') or q.get('section')}",
               *( [f"Waiting on: {who(q)}"] if who(q) else []),
               "", _text(q.get("body"))]
        if q.get("why"):
            out += ["", "Why asked: " + _text(q.get("why"))]
        if q.get("audience") != "public":
            out += ["", "This question is for project members: its answers are seen by members only."]
        out += ["", f"Answers ({len(a)}):"] + [f"- {x.get('date')} {x.get('credit')}: {x.get('body')}" for x in a]
        # Members' answers are read before review: cited as Volunteer (plan §1 decision 8).
        return [{"source": source("question", f"Q{q['number']}: {_text(q.get('body'))[:120]}",
                                  f"{base}{ps.site_root(project)}/questions#q{q['number']}", "volunteer" if a else None),
                 "text": "\n".join(out)}]

    def joined(parts_fn):
        async def run(args):
            return "".join(p["text"] for p in await parts_fn(args))
        return run

    about, read_document = joined(about_parts), joined(read_document_parts)
    list_questions, read_question = joined(list_questions_parts), joined(read_question_parts)

    async def post_answer(args):
        q = find(args.get("number"))
        body = str(args.get("answer") or "")
        conn = await _conn()
        try:
            saved = await sc.submit(conn, person.id, project, m, version_id, "question", _q_slug(q), body)
            await sts.first_answer(conn, project, saved["target_id"], saved["id"], person.id)
            from routers import site_questions as sq     # its recommenders are told (R3)
            await sq.after_answer(conn, project, saved["target_id"], person, saved["id"])
        except (sc.Invalid, sc.Suspended, sc.RateLimited) as e:
            raise sitemcp.ToolError(f"Not posted: {e}")
        finally:
            await conn.close()
        return (f"Posted your answer to Q{q['number']} as {person.name or 'you'}. It shows on the site now: "
                f"{base}{ps.site_root(project)}/questions#q{q['number']} (answer #{saved['id']}). "
                "Reviewers can hide answers after the fact.")

    return [
        sitemcp.Tool("about_this_site", "What this project site is: its documents, its open questions, and how many "
                     "are waiting on you. Start here.", {"type": "object", "properties": {}}, about, parts=about_parts),
        sitemcp.Tool("read_document", "One document's text (markdown), with its questions in place.",
                     {"type": "object", "properties": {"slug": {"type": "string", "description": "From about_this_site"}},
                      "required": ["slug"]}, read_document, parts=read_document_parts),
        sitemcp.Tool("list_questions", "The site's questions: number, state, who each is waiting on, how many answers.",
                     {"type": "object", "properties": {
                         "open_only": {"type": "boolean", "default": True},
                         "waiting_on_me": {"type": "boolean", "default": False,
                                           "description": "Only the open questions waiting on you that you have not answered"},
                         "waiting_on": {"type": "string", "description": "An addressee key, e.g. platform-team"}}},
                     list_questions, parts=list_questions_parts),
        sitemcp.Tool("read_question", "One question in full: its text, why it is asked, where it sits, and its answers.",
                     {"type": "object", "properties": {"number": {"type": "integer"}}, "required": ["number"]},
                     read_question, parts=read_question_parts),
        sitemcp.Tool("post_answer", "Answer a question as the signed-in person. It shows on the site at once, to "
                     "everyone who can see the question (members only, for a members-only question or a private "
                     "site), credited as they chose in their Databook account. Ask them to confirm the wording first.",
                     {"type": "object", "properties": {"number": {"type": "integer"},
                                                       "answer": {"type": "string", "description": "Plain text"}},
                      "required": ["number", "answer"]}, post_answer, read_only=False,
                     annotations={"destructiveHint": False, "idempotentHint": False}),
    ]


async def person_tools(project: str, person) -> list:
    """The connector's tools for this person on this project, over their view of the live
    version: ONE way to build them, for the connector and for Ask Databook's project
    chats (read_tool). A private site a non-member asks for is the same 404 as no site."""
    access = ps.project_access(person, project)
    row, manifest = await psr._live(project, access["member"])
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])
    comments = ps.comments_for_viewer(await psr._published(project), view["manifest"])
    waiting = await psr._waiting(project, person, view["manifest"])
    sources = psr._json(row["sources"]) or {}
    tools = tools_for(project, person, view, sources, row["id"], comments["questions"],
                      waiting["addressees"], waiting["questions"])
    # Tasks (docs/SITE-TASKS-PLAN.md PR 3): only where the site turned them on. Reads through
    # the one read rule; create_task/update_task only on a manager's token.
    if st.enabled(manifest):
        tools += sts.connector_tools(await sts.site_for(project, person, access, manifest), sx.public_base())
    return tools


# The project sites' PUBLIC assistant (owner, 2026-10-28: open to everyone, the default model, NO
# lookups): the whole site a signed-out reader sees, as the parts the chat cites, read ONCE
# per question by the api and handed to the agent with the ticket. Members-only documents
# and questions are left out exactly as for any signed-out reader (for_viewer, member=False).
PUBLIC_SITE_CHARS = 150_000      # the CSR site is ~34,000 characters (2026-10-28); a larger one is cut


async def public_parts(project: str, only=None) -> list:
    """Every document (one part per section) and the questions list, as a signed-out reader
    sees the live site. A private site or a project with no site raises the 404 _live does.
    Past PUBLIC_SITE_CHARS, the remaining parts are dropped (logged), never half a section.
    `only` (a slug -> bool) keeps those documents alone, without the questions or live data:
    Help's pages (help_parts)."""
    from types import SimpleNamespace
    row, manifest = await psr._live(project, False)
    view = ps.for_viewer(project, manifest, {}, member=False, manager=False)
    comments = ps.comments_for_viewer(await psr._published(project), view["manifest"])
    sources = psr._json(row["sources"]) or {}
    reader = SimpleNamespace(id=None, name=None, grants=[])
    tools = {t.name: t for t in tools_for(project, reader, view, sources, row["id"], comments["questions"], [], [])}
    parts = []
    # Every document, partials included: Get involved is one, and "how can I help?" needs it.
    for d in view["manifest"].get("docs") or []:
        if not d.get("slug") or (only is not None and not only(d["slug"])):
            continue
        try:
            parts += await tools["read_document"].parts({"slug": d["slug"]})
        except sitemcp.ToolError:
            continue
    if only is None:
        parts += await tools["list_questions"].parts({"open_only": False})
        parts += await _live_data(project)
    kept, size = [], 0
    for p in parts:
        size += len(p["text"])
        if size > PUBLIC_SITE_CHARS:
            logger.warning("site assistant: %s is over %d characters; %d part(s) left out",
                           project, PUBLIC_SITE_CHARS, len(parts) - len(kept))
            break
        kept.append(p)
    return kept


# ── Help: Databook's own documentation (docs/HELP-PLAN.md, owner 2026-11-24) ──
# A group of documents on the Ops site, headed by `help`: who runs Databook, how to reach the team,
# reporting a problem, asking for a feature, access levels, using it with AI. Every chat reads it
# before anything else for a question about Databook itself, so it never answers those from the
# web (the chat once sent a reader to WeGov.NYC's old addresses): the MCP tool about_databook reads
# /help/parts, and a project site's assistant gets the `help` index with its site (routers/ask.py).
HELP_PROJECT = "ops"
HELP_INDEX = "help"


def is_help(slug: str) -> bool:
    return slug == HELP_INDEX or (slug or "").startswith(HELP_INDEX + "-")


async def help_parts(index_only: bool = False) -> list:
    """Help's pages as a signed-out reader sees them, one part per section, cited like any site
    page. [] when the Ops site has no Help yet; the 404 of a missing site is raised."""
    return await public_parts(HELP_PROJECT, (lambda s: s == HELP_INDEX) if index_only else is_help)


@router.get("/help/parts", summary="Databook's Help pages, as the chats read them (public)")
async def help_parts_route(index_only: bool = False):
    """Help's pages as parts ({source, text}), for the MCP tool about_databook. A failure is a
    503 no-store, never a cacheable empty answer (CLAUDE.md, owner 2026-11-15)."""
    try:
        parts = await help_parts(index_only)
    except Exception as e:
        logger.error("help: the Ops site's Help pages could not be read: %s", exc_str(e))
        return JSONResponse({"available": False}, status_code=503, headers={"Cache-Control": "no-store"})
    return JSONResponse({"parts": parts}, headers={"Cache-Control": "public, max-age=300"})


# ── A project site's public content, for the open MCP (list_project_sites, read_project_site) ──
# Exactly what a signed-out reader is served: psr._live(project, False) answers a private site
# the same 404 as no site, and for_viewer(member=False) drops members-only documents and
# questions. The per-site connector (OAuth) stays the only door to anything more.
QUESTIONS_DOC = "questions"


async def public_site(project: str, document: str | None = None) -> dict:
    """{project, documents, parts}: the site's name, tagline and link, its documents (slug,
    title, type) and, for `document`, that document's parts (one per section) or, for
    "questions", the questions list. No document = the index alone (no parts)."""
    from types import SimpleNamespace
    row, manifest = await psr._live(project, False)
    view = ps.for_viewer(project, manifest, {}, member=False, manager=False)
    m = view["manifest"]
    proj = m.get("project") or {}
    docs = [{"slug": d["slug"], "title": d.get("title") or d["slug"], "type": d.get("type") or "doc",
             "partial": bool(d.get("partial"))} for d in m.get("docs") or [] if d.get("slug")]
    out = {"project": {"slug": project, "name": proj.get("name") or project, "tagline": proj.get("tagline") or "",
                       "link": f"{sx.public_base()}{ps.site_root(project)}",
                       "open_questions": (m.get("counts") or {}).get("open", 0)},
           "documents": docs, "parts": []}
    if document is None:
        return out
    if document == QUESTIONS_DOC:
        comments = ps.comments_for_viewer(await psr._published(project), m)
        reader = SimpleNamespace(id=None, name=None, grants=[])
        tools = {t.name: t for t in tools_for(project, reader, view, psr._json(row["sources"]) or {}, row["id"],
                                              comments["questions"], [], [])}
        out["parts"] = await tools["list_questions"].parts({"open_only": False})
        return out
    if document not in {d["slug"] for d in docs}:
        raise HTTPException(404, "no such document")
    out["parts"] = await public_parts(project, lambda s: s == document)
    return out


@router.get("/project-sites/{project}/parts", summary="A project site's public documents and questions (public)")
async def public_site_route(project: str, document: str | None = None):
    """What a signed-out reader sees of one project site, for the open MCP. A private site, a
    missing one and a missing document are the same 404; a failure is a 503 no-store."""
    if not ps.SLUG_RE.match(project or ""):
        raise HTTPException(404, "no such project")
    try:
        out = await public_site(project, document)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("site parts: %s could not be read: %s", project, exc_str(e))
        return JSONResponse({"available": False}, status_code=503, headers={"Cache-Control": "no-store"})
    return JSONResponse(out, headers={"Cache-Control": "public, max-age=300"})


async def _live_data(project: str) -> list:
    """The City data this site's assistant reads with its pages (modules/sitedata: the exam
    schedule for Civil Service Reform). A failed read leaves it out: the site still answers."""
    if project not in sitedata.LIVE:
        return []
    conn = None
    try:
        conn = await psr._conn()

        async def fetch(sql):
            return [dict(r) for r in await conn.fetch(sql)]
        return await sitedata.parts(project, fetch)
    except Exception as e:
        logger.error("site assistant: live data for %s unavailable: %s", project, exc_str(e))
        return []
    finally:
        if conn is not None:
            await conn.close()


# What a project CHAT may call (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F): the read-only tools,
# never post_answer (an answer posts only on the person's own go-ahead, in their assistant).
CHAT_TOOLS = ("about_this_site", "read_document", "list_questions", "read_question")


async def read_tool(project: str, person, name: str, args: dict) -> dict:
    """Run one of CHAT_TOOLS as this person on this project: {"text", "parts"}, the parts
    being what the chat can cite (each a source and its slice of the text). A tool's refusal
    in words (sitemcp.ToolError) is raised for the caller to hand back to the model."""
    if name not in CHAT_TOOLS:
        raise sitemcp.ToolError(f"{name} is not offered to the chat")
    tool = next(t for t in await person_tools(project, person) if t.name == name)
    assert tool.read_only, name
    if tool.parts is None:
        return {"text": await tool.run(args or {}), "parts": []}
    parts = await tool.parts(args or {})
    return {"text": "".join(p["text"] for p in parts), "parts": parts}


INSTRUCTIONS = ("A Databook project site: documents with open questions in the margin. Start with "
                "about_this_site. Question numbers never change. Post an answer only with the person's "
                "go-ahead on its wording; it shows at once to everyone who can see the question.")


def _unauthorized(project: str, why: str) -> JSONResponse:
    return JSONResponse({"error": "invalid_token", "error_description": why}, status_code=401,
                        headers={"WWW-Authenticate": sx.www_authenticate(project), "Cache-Control": "no-store"})


@router.api_route("/sites/{project}/mcp", methods=["GET", "DELETE"], include_in_schema=False)
async def mcp_other(project: str):
    # Stateless: no event stream to open (GET) and no session to end (DELETE).
    return Response(status_code=405, headers={"Allow": "POST"})


@router.post("/sites/{project}/mcp", summary="The project site's connector (MCP; signed in by OAuth)")
async def mcp(project: str, request: Request):
    project = psr._slug(project)
    auth = request.headers.get("authorization") or ""
    token = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    if not token:
        return _unauthorized(project, "sign in to connect: this connector needs your Databook account")
    conn = await _conn()
    try:
        person_id = await sx.bearer(conn, token, project)
    finally:
        await conn.close()
    if person_id is None:
        return _unauthorized(project, "the token is not valid for this project, or has expired")
    try:
        person = await useridentity.person_by_id(person_id)
    except (OSError, asyncpg.PostgresError):
        raise HTTPException(503, "accounts are unavailable; try again shortly")
    if person is None:                           # disabled since the connection was made
        return _unauthorized(project, "this account cannot connect")
    try:
        body = json.loads(await request.body() or b"null")
    except ValueError:
        return JSONResponse(sitemcp._error(None, sitemcp.PARSE_ERROR, "not JSON"), status_code=400)

    tools = await person_tools(project, person)
    status, out = await sitemcp.handle_body(body, tools, INSTRUCTIONS)
    if out is None:
        return Response(status_code=status)
    return JSONResponse(out, status_code=status, headers={"Cache-Control": "no-store"})
