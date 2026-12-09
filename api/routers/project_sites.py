"""Project sites over HTTP (modules/projectsites.py; docs/PROJECT-SITES-PLAN.md).

- `POST /project-sites/{project}/versions`: CI stores a compiled version, and with
  `publish: true` makes it live. Authenticated by the PUBLISH key only
  (`X-Publish-Key` = PROJECT_SITE_PUBLISH_KEY), never the machine key: CI runs on
  GitHub, and the machine key can replace any table through /import-csv. Unset =
  refuse every store. Storing the same bytes twice reuses the stored version.
- `POST /project-sites/{project}/rebuild`: build the site from its ROWS (decision 37,
  modules/sitebuild) and make it live. Admins only, by the person's token. CI's
  publish from git retired with it; `POST /versions` stays for previews and tests.
- `/project-sites/{project}/content/...`: the Workspace's management pages (step 3):
  read the rows, create and edit documents and questions, set pages' statuses, preview
  an unsaved document, list and restore revisions. The site's EDITORS only (admin, or a
  reviewer scoped `project:<slug>`). Every change is one transaction: the item, its
  revision, and the site rebuilt and published from the rows; a build the compiler
  refuses rolls the change back (modules/sitewrite.py).
- `GET /project-sites`: every project with a live, public version (name, tagline,
  published date), for the public Projects page (/sites).
- `GET /project-sites/{project}`: the live version as a viewer may see it (public).
- `GET /project-sites/{project}/source/{slug}`: one document's markdown, the same.
- `GET /project-sites/{project}/versions/{id}`: any stored version, for a preview,
  its links pointing inside the preview. Admins only, by the person's token.
- `GET /project-sites/{project}/status`: the live version and the newest stored
  one, for the Workspace's project page. Admins only.
- `POST /project-sites/{project}/comments`: a signed-in person answers a public
  question or comments on a document of the live version; it shows at once
  (phase 2, decision 16; modules/sitecomments.py). The live payload carries every
  published one (`comments`), and each question's answers slot says how many.
- `GET /project-sites/comments/mine`: that person's own, hidden ones included.
- `GET|POST /project-sites/{project}/suspensions` (+ `/lift`): the project's
  reviewers suspend one person's commenting on it, and lift it (decision 11).
  Hiding one answer is the `site-comments` review queue's job.

⚠ Whole sites are PUBLIC: a manifest whose project says `read: private` is stored but
never served here. Within a site, documents and pages may be MEMBERS-ONLY (decisions
38-39): `GET /{project}` and `/source` read the person's token (X-Databook-User) when
the app sends one, and remove what that viewer may not see (projectsites.for_viewer).

⚠ Not under `/oce/`, so nothing here is edge-cached: a publish shows on the next
page load.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import os
import sys
from typing import Optional

from fastapi import APIRouter, Body, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import apikey
    import dbcreds
    import annotate
    import projectsites as ps
    import sitebuild
    import sitefigures
    import siteaddress
    import sitewrite
    import sitecomments as sc
    import siteresolve
    import useridentity
    import workspaceprojects
    import projectfeed as pf
    import citynews as cn
    import errfmt
except ImportError:                                     # pragma: no cover
    from modules import siteresolve
    from modules import annotate
    from modules import apikey
    from modules import dbcreds
    from modules import projectsites as ps
    from modules import sitebuild
    from modules import sitefigures
    from modules import siteaddress
    from modules import sitewrite
    from modules import sitecomments as sc
    from modules import useridentity
    from modules import workspaceprojects
    from modules import projectfeed as pf
    from modules import citynews as cn
    from modules import errfmt

from routers.org_admin import gate

import asyncpg

from config import Config
from modules.pgint import Int8Id

router = APIRouter(prefix="/project-sites", tags=["Project sites"])
logger = logging.getLogger(__name__)

KEY_ENV = "PROJECT_SITE_PUBLISH_KEY"
_ready = False
_ddl_lock = asyncio.Lock()
# Any fixed key, shared with nothing else: serializes this router's schema setup across
# processes (api workers, the publish and import tools).
_DDL_ADVISORY_KEY = 7_310_413_2026


# ⚠⚠ ONE POOL for every router that connects through _conn() (performance #1434). Each
# call used to open its own connection: 34ms at p50 on prod (48ms p90; SCRAM each time)
# against 0.46ms from a pool, and GET /project-sites/{p} opened THREE, ~100 of its 127ms,
# on every /sites page (2026-12-01). It also bounds a burst: unpooled, every concurrent
# call was one more of Postgres's 100 connections (prod hit 101/100 once, #535).
# Callers are unchanged: conn = await _conn(); try: ... finally: await conn.close(). close()
# hands the connection back (_Lease), and the pool resets its session state on release.
# ⚠ A caller that never closes holds a slot for good; test_project_sites_pool.py checks
# every call site closes in a `finally`, and acquire times out rather than hang.
_POOL_MAX = 8
_ACQUIRE_TIMEOUT = 10.0
_pool = None
_pool_lock = asyncio.Lock()


class _Lease:
    """A pooled connection used exactly like the asyncpg.Connection callers had: every
    attribute passes through, and close() returns it to the pool (once)."""
    __slots__ = ("_lease_pool", "_lease_conn", "_lease_done")

    def __init__(self, pool, conn):
        self._lease_pool, self._lease_conn, self._lease_done = pool, conn, False

    def __getattr__(self, name):
        return getattr(self._lease_conn, name)

    async def close(self):
        if not self._lease_done:
            self._lease_done = True
            await self._lease_pool.release(self._lease_conn)


async def _get_pool():
    global _pool
    if _pool is None:
        async with _pool_lock:
            if _pool is None:
                _pool = await asyncpg.create_pool(**dbcreds.settings(Config.db), min_size=1,
                                                  max_size=_POOL_MAX, max_inactive_connection_lifetime=300)
    return _pool


async def _conn():
    """A pooled connection, with the schema made sure of ONCE per process.

    ⚠ Serialized. Two first requests together each ran this DDL on its own connection,
    and with ALTER TABLE in it (an ACCESS EXCLUSIVE lock) they deadlocked: two 500s on
    GET /project-sites/digital-services at the api restart of 2026-10-14 02:12 UTC. The
    asyncio lock keeps one request per process here; the advisory lock, one process."""
    global _ready
    pool = await _get_pool()
    conn = _Lease(pool, await pool.acquire(timeout=_ACQUIRE_TIMEOUT))
    if not _ready:
        try:
            async with _ddl_lock:
                if not _ready:
                    async with conn.transaction():
                        await conn.execute("SELECT pg_advisory_xact_lock($1)", _DDL_ADVISORY_KEY)
                        await conn.execute(ps.DDL)
                        await sitebuild.sc.ensure_tables(conn)      # the content rows (decision 37)
                        await sitefigures.ensure_tables(conn)       # the figures gate (decision 50)
                    _ready = True
        except BaseException:
            await conn.close()          # callers' finally starts only after this returns
            raise
    return conn


def _slug(project: str) -> str:
    if not ps.SLUG_RE.match(project or ""):
        raise HTTPException(404, "no such project")
    return project


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def _served(manifest: dict, member: bool = False) -> bool:
    """Whether this viewer may read the site at all: anyone for a public site, the
    project's members (project_access; admins are members) for a private one."""
    return member or not ps.is_private(manifest)


class VersionIn(BaseModel):
    git_commit: str = Field(..., min_length=7, max_length=64)
    manifest: dict
    fragments: dict
    sources: dict = Field(default_factory=dict)
    publish: bool = False


@router.post("/{project}/versions", summary="Store a compiled version (CI); optionally make it live")
async def store_version(project: str, body: VersionIn,
                        x_publish_key: Optional[str] = Header(None, alias="X-Publish-Key")):
    if not apikey.ok(x_publish_key, None, os.environ.get(KEY_ENV, "")):
        raise HTTPException(401, "project-site publish key required")
    project = _slug(project)
    errors = ps.validate(project, body.manifest, body.fragments, body.sources)
    # A private site is read by its members, and membership is a grant scoped to a
    # project in the Workspace registry: off the registry, no one but admins could read it.
    if ps.is_private(body.manifest) and not workspaceprojects.is_project(project):
        errors.append(f"a private project must be in the Workspace registry (api/seed/workspace_projects.json): "
                      f"{project!r} is not, so no one could be made its member")
    if errors:
        raise HTTPException(422, {"errors": errors})
    conn = await _conn()
    try:
        async with conn.transaction():
            await ps.lock_project(conn, project, ps.LOCK_SITE_CONTENT)    # not between a Workspace save's build and store
            vid, sha = await ps.store_version(conn, project, body.git_commit, body.manifest, body.fragments,
                                              body.sources, body.publish)
        return {"id": vid, "sha256": sha, "published": body.publish}
    finally:
        await conn.close()


LIVE_SQL = (
    "SELECT v.id, v.git_commit, v.sha256, v.manifest, v.fragments, v.sources, v.stored_at, l.published_at "
    "FROM project_site_live l JOIN project_site_version v ON v.id = l.version_id WHERE l.project = $1")


async def _live(project: str, member: bool = False):
    """The live version, or 404. ⚠ A private site answers a non-member EXACTLY as a
    project with no site does, so its existence is not disclosed."""
    conn = await _conn()
    try:
        row = await conn.fetchrow(LIVE_SQL, project)
        resolutions = await siteresolve.rows_of(conn, project) if row is not None else []
    finally:
        await conn.close()
    if row is None:
        raise HTTPException(404, "this project has no published version")
    # Each question's resolution (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.3), folded in for every reader.
    manifest = siteresolve.apply(_json(row["manifest"]), resolutions)
    if not _served(manifest, member):
        raise HTTPException(404, "this project has no published version")
    return row, manifest


def _payload(project: str, row, manifest: dict, member: bool = False, base: Optional[str] = None,
             manager: bool = False) -> dict:
    out = ps.for_viewer(project, manifest, _json(row["fragments"]), member=member, base=base, manager=manager)
    out["version"] = {"id": row["id"], "git_commit": row["git_commit"], "sha256": row["sha256"],
                      "published_at": str(row["published_at"]) if row.get("published_at") else None}
    return out


@router.get("", summary="Every project with a live, public site (public)")
async def projects():
    conn = await _conn()
    try:
        rows = await conn.fetch(
            "SELECT l.project, l.published_at, v.manifest -> 'project' AS project_block, "
            "v.manifest "
            "FROM project_site_live l JOIN project_site_version v ON v.id = l.version_id ORDER BY l.project")
        resolutions = await siteresolve.rows_for(conn, [r["project"] for r in rows])
    finally:
        await conn.close()
    out = []
    for r in rows:
        proj = _json(r["project_block"]) or {}
        # A private project's site is stored but never served (phase 5): never listed either.
        if proj.get("read", "public") != "public":
            continue
        # The Projects page's cards (/sites, 2026-10-23): the open questions as each site's
        # Home counts them FOR A PUBLIC READER (for_viewer drops members-only questions; the
        # stored manifest's counts include them), and the documents list's fields, so the app
        # counts documents by the one rule its Home card uses (ProjectSite::documents).
        manifest = siteresolve.apply(_json(r["manifest"]) or {}, resolutions.get(r["project"]))
        view = ps.for_viewer(r["project"], manifest, {}, member=False)["manifest"]
        counts = view.get("counts") or {}
        docs = [{k: d.get(k) for k in ("slug", "type", "partial", "status")}
                for d in view.get("docs") or [] if isinstance(d, dict)
                and d.get("status") not in ("members", "draft")]      # what a public reader is served
        out.append({"project": r["project"], "name": proj.get("name") or r["project"],
                    "tagline": proj.get("tagline") or "",
                    "published_at": str(r["published_at"]) if r["published_at"] else None,
                    "open_questions": counts.get("open"), "docs": docs,
                    # The card's one figure: its Home's first, from a document this reader is served.
                    "figure": ps.lead_figure(view, {d["slug"] for d in docs})})
    return {"projects": out}


async def _access(request: Request, project: str) -> dict:
    """The viewer's access to this site (decision 39): from the person's token when the
    app sends one, else a public viewer. A token that is sent and fails is 401, never a
    quiet fall back to public (useridentity.acting_person).

    `?as=member|public` on a READ (design study 2026-11-21, D1: a manager's "View as") only
    ever NARROWS what the person may see (ps.narrow_access): it can take access away, never
    give it. `real` keeps what the person may really see, for the app's bar."""
    person = await useridentity.acting_person(request)
    real = ps.project_access(person, project)
    as_ = request.query_params.get("as") if request.method in ("GET", "HEAD") else None
    narrowed = ps.narrow_access(real, as_)
    return {**narrowed, "person": None if as_ == "public" else person, "real": real,
            "as": as_ if as_ in ps.VIEW_AS else None}


async def _waiting(project: str, person, manifest: dict) -> dict:
    """What waits on this viewer (decision 45): the addressees they are, by their email,
    and the open public questions addressed to those that they have not answered since
    the question's round opened. Signed out = nothing. Never anyone else's list."""
    if person is None or not getattr(person, "email", None):
        return {"addressees": [], "questions": []}
    conn = await _conn()
    try:
        mine = await siteaddress.addressees_of(conn, project, person.email)
        answered = await siteaddress.answered_by(conn, project, person.id) if mine else {}
    finally:
        await conn.close()
    return {"addressees": mine, "questions": siteaddress.waiting(manifest, mine, answered)}


def _require_export_key(request: Request) -> None:
    """X-API-Key: the api's machine key, or SEED_SYNC_KEY, the narrow key the daily
    GitHub workflows hold (routers/review.py's seed PR uses the same). Header only,
    constant time (modules/apikey); never a person's token, never ?api_key=."""
    try:
        configured = (Config.fastapi or {}).get("key") or ""
    except Exception:                                   # pragma: no cover
        configured = ""
    sent = request.headers.get("X-API-Key")
    if apikey.ok(sent, None, configured) or apikey.ok(sent, None, os.environ.get("SEED_SYNC_KEY", "")):
        return
    raise HTTPException(401, "X-API-Key required")


# ── preview links for a site's drafts (design study 2026-11-21, D4) ─────────────────────────
#
# A manager builds the site with chosen drafts at their intended status, stored as a version
# that is NOT live, and hands out a link to it: /preview/{token}, the same address as an
# artifact's preview link (C3, one table: preview_link). The key is returned ONCE; only its
# hash is stored. A public-audience preview is drawn as the public sees the site, so a leaked
# link shows only what the managers were about to make public; a members-audience one, or
# any preview of a private site, also needs a signed-in member. Expires (1, 7 or 30 days),
# revocable, at most SITE_PREVIEWS live per site; retention keeps a version a live link names.

SITE_PREVIEWS = 10
PREVIEW_DOC_STATUSES = {"published", "members"}
PREVIEW_PAGE_STATUSES = {"public", "members"}
SITE_PREVIEW_SQL = """
SELECT p.id AS preview_id, p.project, p.site_version_id, p.audience, p.expires_at,
       v.id, v.git_commit, v.sha256, v.manifest, v.fragments, v.sources, NULL::timestamptz AS published_at
  FROM preview_link p JOIN project_site_version v ON v.id = p.site_version_id AND v.project = p.project
 WHERE p.token_hash = $1 AND p.project IS NOT NULL AND p.revoked_at IS NULL AND p.expires_at > now()
"""


def _preview_draft_model(model: dict, include, statuses: dict, edit) -> dict:
    """A COPY of the rows with the chosen drafts at their intended status and, optionally,
    one document's unsaved text. The rows themselves are never touched."""
    import copy
    m = copy.deepcopy(model)
    wanted = None if include == "all" else set(include if isinstance(include, list) else [])
    for d in m["documents"]:
        if d.get("status") == "draft" and (wanted is None or d["slug"] in wanted):
            st = statuses.get(d["slug"], "published")
            d["status"] = st if st in PREVIEW_DOC_STATUSES else "published"
    for pg in m["pages"]:
        if pg.get("status") == "draft" and (wanted is None or pg["slug"] in wanted):
            st = statuses.get(pg["slug"], "public")
            pg["status"] = st if st in PREVIEW_PAGE_STATUSES else "public"
    if isinstance(edit, dict) and isinstance(edit.get("doc"), str) and isinstance(edit.get("body_md"), str):
        d = next((x for x in m["documents"] if x["slug"] == edit["doc"]), None)
        if d is None:
            raise HTTPException(422, {"errors": [f"no document {edit['doc']!r}"]})
        d["body_md"] = edit["body_md"][:400_000]
    return m


def _site_preview_row(r) -> dict:
    import datetime as _dt
    return {"id": r["id"], "label": r["label"], "audience": r["audience"], "version_id": r["site_version_id"],
            "created_at": r["created_at"].isoformat(), "expires_at": r["expires_at"].isoformat(),
            "revoked": r["revoked_at"] is not None, "expired": r["expires_at"] <= _dt.datetime.now(_dt.timezone.utc),
            "last_opened_at": r["last_opened_at"].isoformat() if r["last_opened_at"] else None, "opens": r["opens"]}


async def _ensure_preview_table():
    """preview_link is askartifacts' table (C3): made sure of through its own connection."""
    from routers import ask_artifacts as art
    c = await art._conn()
    await c.close()


@router.post("/_preview", summary="The app's read of a site preview link (machine key; D4)")
async def open_site_preview(request: Request, payload: dict = Body(...), count: bool = True):
    """{token}: the previewed version as its audience sees it, links kept inside
    /preview/{token}. A members-audience preview, or one of a private site, needs a signed-in
    member (401 asks the app to send them to sign in; a non-member gets the same 404 as a
    dead link). Every miss is one 404."""
    from routers import artifact_share
    # The app's key, as for a shared link's read (artifact_share._app_key). This router never
    # takes the machine key itself: storing a version needs the publish key.
    await artifact_share._app_key(request)
    token = str(payload.get("token") or "")
    from routers import ask_artifacts as art          # preview_link's keys have ONE owner (review 2026-11-22 Q2)
    if not re.fullmatch(art.aa.TOKEN_PATTERN, token):
        raise HTTPException(404, "not found")
    await _ensure_preview_table()
    conn = await _conn()
    try:
        row = await conn.fetchrow(SITE_PREVIEW_SQL, art.aa.token_hash(token))
        if row is None:
            raise HTTPException(404, "not found")
        manifest = _json(row["manifest"])
        # Private THEN (the previewed version) or private NOW (the site's rows): a link made while
        # the site was public never shows it to outsiders once it is private (review finding 3).
        read_now = _json(await conn.fetchval("SELECT config FROM project_site_content WHERE project = $1", row["project"]))
        members = (row["audience"] == "members" or ps.is_private(manifest)
                   or ps.is_private({"project": ((read_now or {}).get("project") or {})}))
        if members:
            viewer = await artifact_share._viewer(request)
            if viewer is None:
                raise HTTPException(401, "signin")
            if not ps.project_access(viewer, row["project"])["member"]:
                raise HTTPException(404, "not found")
        if count:
            await conn.execute("UPDATE preview_link SET last_opened_at = now(), opens = opens + 1 WHERE id = $1",
                               row["preview_id"])
    finally:
        await conn.close()
    out = _payload(row["project"], row, manifest, member=members, manager=False, base=f"/preview/{token}")
    out["preview"] = {**out["version"], "token": True, "audience": row["audience"],
                      "expires_at": row["expires_at"].isoformat(), "project": row["project"]}
    return out


@router.post("/_preview/artifact", summary="An artifact page's body inside a site preview (machine key; D4)")
async def open_site_preview_artifact(request: Request, payload: dict = Body(...)):
    """{token, sha}: only a body a page of the PREVIEWED version names and its audience may see."""
    out = await open_site_preview(request, {"token": payload.get("token")}, count=False)   # its page counted the open
    sha = str(payload.get("sha") or "")
    page = next((a for a in (out["manifest"].get("project") or {}).get("artifacts") or []
                 if isinstance(a, dict) and (a.get("artifact") or {}).get("sha256") == sha), None)
    if page is None or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise HTTPException(404, "not found")
    conn = await _conn()
    try:
        text = await sitebuild.sc.artifact_body(conn, out["preview"]["project"], sha)
    finally:
        await conn.close()
    if text is None:
        raise HTTPException(404, "not found")
    body = json.loads(text)
    body["byline"] = await _byline_now(await _artifact_owner((page.get("artifact") or {}).get("artifact_id")))
    return {"sha256": sha, "slug": page.get("slug"), "title": page.get("title"), "page": body}


# ⚠ Declared BEFORE `/{project}`, which would otherwise take "_export" as a project.
@router.get("/_export", summary="Every site's content as files, for the nightly git export (key)")
async def export_all(request: Request):
    """The nightly export (decision 37, step 4; scripts/site-content-export.py): each
    project's content rows as the tree the compiler builds from, plus drafts.json.
    Members-only and draft content included: git is private, and the public snapshot
    excludes projects/ (scripts/sync-public.sh)."""
    _require_export_key(request)
    conn = await _conn()
    try:
        out = {}
        for r in await conn.fetch("SELECT project FROM project_site_content ORDER BY project"):
            model = await sitebuild.sc.load(conn, r["project"])
            model["files"] = await sitebuild.sc.load_files(conn, r["project"])     # standalone pages (decision 49)
            model["artifact_bodies"] = await sitebuild.sc.load_artifacts(conn, r["project"])   # artifact pages (D2)
            out[r["project"]] = {"files": sitebuild.sc.export_files(model)}
        return {"projects": out}
    finally:
        await conn.close()


@router.get("/{project}", summary="The live version of a project site, as a viewer may see it (public)")
async def live(project: str, request: Request):
    project = _slug(project)
    access = await _access(request, project)
    row, manifest = await _live(project, access["member"])
    out = _payload(project, row, manifest, member=access["member"], manager=access["manager"])
    out["publications"] = await _publications(project)
    out["comments"] = comments = ps.comments_for_viewer(await _published(project), out["manifest"])
    counts = {slug: len(v) for slug, v in comments["questions"].items()}
    # Every question THIS viewer sees takes answers: members-only ones only reach members.
    numbers = {sc.question_slug(q): q["number"] for q in out["manifest"]["questions"]
               if q.get("number") is not None}
    out["fragments"] = {slug: sc.fill_answer_slots(html, project, counts, numbers)
                        for slug, html in out["fragments"].items()}
    out["waiting"] = await _waiting(project, access["person"], out["manifest"])
    # D1: what the viewer is shown as, and what they really are (the bar shows to managers).
    out["viewer"] = {**out.get("viewer", {}), "as": access["as"],
                     "real_member": access["real"]["member"], "real_manager": access["real"]["manager"]}
    return out


def _news_unavailable(project: str, e: BaseException) -> JSONResponse:
    """A failed news read: an ERROR (a Sentry event) and a 503 no-store, never a cacheable empty feed (owner, 11-15)."""
    logger.error("[project-news] %s: %s", project, errfmt.exc_str(e))
    return JSONResponse({"error": "unavailable"}, status_code=503, headers={"Cache-Control": "no-store"})


_NEWS_SOURCES: dict | None = None


def _news_sources() -> dict:
    """The newsroom seed (api/seed/feed_sources.json), read once per process: a file read in a request's
    `async def` blocks the loop (review of #1647). It changes only with a deploy, which restarts the api."""
    global _NEWS_SOURCES
    if _NEWS_SOURCES is None:
        _NEWS_SOURCES = cn.load_sources()
    return _NEWS_SOURCES


@router.get("/{project}/news", summary="A project site's news: its own events and Databook data on its subjects (as a viewer may see the site)")
async def news(project: str, request: Request, page: int = Query(1, ge=1, le=20)):
    """docs/PROJECT-NEWS-PLAN.md, modules/projectfeed. The SAME gate as the site itself: a private site answers a
    non-member exactly as a project with no site does (404). Items are fl.feed_item, the /my Feed's shape, newest first
    by when Databook saw them, PAGE a page. A failed read is a 503 no-store, never a cacheable empty feed (owner, 11-15).
    `subjects` names what the project follows (labels and kinds, for the page's "What this feed follows"), `problems`
    the subjects its config names that did not check."""
    project = _slug(project)
    access = await _access(request, project)
    _, manifest = await _live(project, access["member"])
    subjects, problems = pf.subjects_of(manifest)
    sources = _news_sources()
    links, link_problems = cn.links_of(manifest, sources)
    name = str((manifest.get("project") or {}).get("name") or project)
    try:
        conn = await _conn()
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _news_unavailable(project, e)
    try:
        rows = await conn.fetch(pf.NEWS_SQL, pf.read_keys(project, subjects), pf.wildcard_events(subjects), pf.DAYS)
        city = []
        if links and await conn.fetchval(cn.EXISTS_SQL):
            city = await conn.fetch(cn.RECENT_SQL, [l["source"] for l in links], cn.DAYS)
    except (asyncpg.PostgresError, OSError, asyncio.TimeoutError) as e:
        return _news_unavailable(project, e)
    finally:
        await conn.close()
    items = pf.merge(pf.items(project, name, subjects, [dict(r) for r in rows]),
                     cn.items(links, subjects, [dict(r) for r in city], sources))
    start = (page - 1) * pf.PAGE
    return JSONResponse({"project": project, "days": pf.DAYS, "total": len(items), "page": page,
                         "pages": max(1, -(-len(items) // pf.PAGE)), "counts": pf.counts(items),
                         "items": items[start:start + pf.PAGE],
                         "subjects": [{"kind": s["kind"], "label": s["label"]} for s in subjects],
                         "sources": [{"name": sources[l["source"]]["name"], "home": sources[l["source"]].get("home"),
                                      "assigned": l["assigned"]} for l in links],
                         "problems": (problems + link_problems) if access.get("manager") else [],
                         "capped": len(rows) >= pf.READ_CAP},
                        headers={"Cache-Control": "private, no-store"})


PUBLICATIONS_SQL = (
    "SELECT p.version_id, p.published_at, v.sha256, v.git_commit "
    "FROM project_site_publication p JOIN project_site_version v ON v.id = p.version_id "
    "WHERE p.project = $1 ORDER BY p.published_at DESC, p.id DESC LIMIT $2")


async def _publications(project: str) -> list:
    """Every publish of this project's site, newest first (Activity's Site updates)."""
    conn = await _conn()
    try:
        rows = await conn.fetch(PUBLICATIONS_SQL, project, ps.MAX_PUBLICATIONS)
    finally:
        await conn.close()
    return [ps.publication_summary(r) for r in rows]


async def _published(project: str) -> dict:
    """Every published answer and comment, credited by the person's own choice
    (annotate.credits). No accounts database = everyone is credited anonymously."""
    conn = await _conn()
    try:
        try:
            pool = await useridentity._accounts()
            async with pool.acquire() as acc:
                return await sc.for_site(conn, project, acc, annotate.credits)
        except (OSError, asyncpg.PostgresError):
            return await sc.for_site(conn, project, None, annotate.credits)
    finally:
        await conn.close()


# ── answers and comments (phase 2) ──────────────────────────────────────────

@router.get("/comments/mine", summary="The signed-in person's own answers and comments")
async def my_comments(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    conn = await _conn()
    try:
        comments = await sc.mine(conn, person.id)
    finally:
        await conn.close()
    from routers import site_tasks as sts            # late: that router imports this one
    led = await sts.led_to(person, comments)
    for c in comments:
        c["led_to"] = led.get(str(c["id"]), [])
    return {"comments": comments}


@router.post("/{project}/comments", summary="Answer a public question or comment on a document (signed in)")
async def comment(project: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    # ⚠ Any verified, active person (decision 7: a commenter is the lowest tier).
    # The legacy path has no person to credit or suspend, so it is refused.
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "answering needs a signed-in account")
    # Only what this person can see may be answered or commented on: a public question
    # inside a members-only document is not a target for a non-member.
    access = ps.project_access(person, project)
    row, manifest = await _live(project, access["member"])
    manifest = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    private = payload.get("private") is True
    conn = await _conn()
    try:
        if private:
            from routers import site_questions as sq    # late: these routers import this one
            if not await sq.may_answer_privately(conn, project, access, person, str(payload.get("target_id") or "")):
                raise HTTPException(403, "only the project's members, and people suggested for this question, "
                                         "can send an answer privately")
        saved = await sc.submit(conn, person.id, project, manifest, row["id"],
                                str(payload.get("target_kind") or ""),
                                str(payload.get("target_id") or ""), payload.get("body"), private=private)
        if saved["target_kind"] == "question":
            from routers import site_questions as sq    # late: these routers import this one
            from routers import site_tasks as sts
            await sts.first_answer(conn, project, saved["target_id"], saved["id"], person.id)
            await sq.after_answer(conn, project, saved["target_id"], person, saved["id"], private=private)
    except sc.Invalid as exc:
        raise HTTPException(422, str(exc))
    except sc.Suspended as exc:
        raise HTTPException(403, str(exc))
    except sc.RateLimited as exc:
        raise HTTPException(429, str(exc))
    finally:
        await conn.close()
    return {"ok": True, "comment": saved,
            "href": ps.site_root(project) + sc.anchor(manifest, saved["target_kind"], saved["target_id"])}


async def _moderator(request: Request, project: str):
    """This project's MANAGER (projectsites.project_access: an admin, or a reviewer scoped
    `project:<slug>`; owner, 2026-10-30). A scope-less reviewer, or one for the
    site-comments queue, no longer moderates a site it is not a member of."""
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(403, "this needs a signed-in manager of this project")
    if not ps.project_access(person, project)["manager"]:
        raise HTTPException(403, "only this project's managers (and Databook admins) moderate its site")
    return person


@router.get("/{project}/suspensions", summary="Who may not comment on this project (its reviewers)")
async def suspensions(project: str, request: Request):
    project = _slug(project)
    await _moderator(request, project)
    conn = await _conn()
    try:
        rows = await sc.suspensions(conn, project)
    finally:
        await conn.close()
    names = {}
    try:
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            for p in await acc.fetch("SELECT id, display_name FROM person WHERE id = ANY($1::bigint[])",
                                     sorted({r["person_id"] for r in rows})):
                names[p["id"]] = p["display_name"]
    except (OSError, asyncpg.PostgresError):
        pass                                            # ids still identify them
    for r in rows:
        r["name"] = names.get(r["person_id"]) or f"person {r['person_id']}"
    return {"project": project, "suspensions": rows}


def _person_id(payload: dict) -> int:
    try:
        return int(payload.get("person_id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "person_id is required")


@router.post("/{project}/suspensions", summary="Suspend one person's commenting on this project (its reviewers)")
async def suspend(project: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    person = await _moderator(request, project)
    target = _person_id(payload)
    if target == person.id:
        raise HTTPException(400, "you cannot suspend yourself")
    conn = await _conn()
    try:
        return await sc.suspend(conn, target, project, str(payload.get("reason") or ""), person.actor)
    except sc.Invalid as exc:
        raise HTTPException(400, str(exc))
    finally:
        await conn.close()


@router.post("/{project}/suspensions/lift", summary="Lift a suspension (its reviewers)")
async def lift(project: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    person = await _moderator(request, project)
    conn = await _conn()
    try:
        return await sc.lift(conn, _person_id(payload), project, person.actor)
    except sc.Invalid as exc:
        raise HTTPException(400, str(exc))
    finally:
        await conn.close()


@router.get("/{project}/source/{slug:path}", summary="One document's markdown (public)", response_class=PlainTextResponse)
async def source(project: str, slug: str, request: Request):
    project = _slug(project)
    access = await _access(request, project)
    row, manifest = await _live(project, access["member"])
    text = _json(row["sources"]).get(slug)
    if text is None or any(d.get("slug") == slug and d.get("status") == ps.MEMBERS and not access["member"]
                           for d in manifest.get("docs") or []):
        raise HTTPException(404, "no such document")
    if not access["member"]:
        text = ps.strip_members_markdown(text)
    if slug in ps.sample_slugs(manifest):
        text = ps.mark_sample_markdown(text)
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


@router.get("/{project}/versions/{version_id}", summary="A stored version of this site, for a preview (its managers)")
async def preview(project: str, version_id: Int8Id, request: Request, as_: Optional[str] = Query(None, alias="as")):
    """Review 2026-11-22 U11: a site's managers (and admins) see any stored version of THEIR site
    privately, with no link key, so "Preview the waiting changes" needs no public link. `as`
    (member|public, View as) narrows it, never widens it."""
    project = _slug(project)
    out, _ = await _version_view(request, project, version_id, as_)
    return out


async def _version_view(request: Request, project: str, version_id: int, as_):
    """A stored version as this MANAGER may see it (View as narrows it): (payload, raw manifest).
    The one gate for the private preview and its artifact pages (re-review 2026-11-23 C1)."""
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "a preview needs a signed-in manager")
    access = ps.project_access(person, project)
    if not access["manager"]:
        raise HTTPException(403, "only this site's managers can preview it")
    access = ps.narrow_access(access, as_)
    conn = await _conn()
    try:
        row = await conn.fetchrow(
            "SELECT id, git_commit, sha256, manifest, fragments, sources, stored_at, NULL::timestamptz AS published_at "
            "FROM project_site_version WHERE project = $1 AND id = $2", project, version_id)
    finally:
        await conn.close()
    if row is None:
        raise HTTPException(404, "no such version")
    manifest = _json(row["manifest"])
    out = _payload(project, row, manifest, member=access["member"], manager=access["manager"],
                   base=ps.preview_base(project, row["id"]))
    out["viewer"] = {"as": as_ if as_ in ps.VIEW_AS else None}
    return out, manifest


@router.get("/{project}/versions/{version_id}/artifacts/{sha}", summary="An artifact page's body in a manager's private preview")
async def version_artifact_body(project: str, version_id: Int8Id, sha: str, request: Request,
                                as_: Optional[str] = Query(None, alias="as")):
    """Re-review 2026-11-23 C1: the private preview had no artifact read, so a new or changed
    artifact was missing from "Preview the waiting changes" and published unreviewed. Only a body
    a page of THIS version names, and only if that page is visible as the manager views it."""
    project = _slug(project)
    if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
        raise HTTPException(404, "no such artifact page")
    out, manifest = await _version_view(request, project, version_id, as_)
    page = next((a for a in (out["manifest"].get("project") or {}).get("artifacts") or []
                 if isinstance(a, dict) and (a.get("artifact") or {}).get("sha256") == sha), None)
    if page is None:
        raise HTTPException(404, "no such artifact page")
    conn = await _conn()
    try:
        text = await sitebuild.sc.artifact_body(conn, project, sha)
    finally:
        await conn.close()
    if text is None:
        raise HTTPException(404, "no such artifact page")
    body = json.loads(text)
    raw = next((a for a in (manifest.get("project") or {}).get("artifacts") or []
                if isinstance(a, dict) and (a.get("artifact") or {}).get("sha256") == sha), {})
    body["byline"] = await _byline_now(await _artifact_owner((raw.get("artifact") or {}).get("artifact_id")))
    return {"sha256": sha, "slug": page.get("slug"), "title": page.get("title"), "page": body}


async def _admin(request: Request):
    _, person = await gate(request, "admin")
    if person is None:
        raise HTTPException(403, "this needs a signed-in admin")
    return person


@router.post("/{project}/rebuild", summary="Build the site from its rows and make it live (admin)")
async def rebuild(project: str, request: Request):
    project = _slug(project)
    await _admin(request)
    conn = await _conn()
    try:
        return await sitebuild.publish(conn, project, live=True)       # the admin's explicit publish
    except sitebuild.BuildError as e:
        raise HTTPException(422, {"errors": e.errors})
    finally:
        await conn.close()


@router.get("/{project}/status", summary="The live version and the newest stored one (admins)")
async def status(project: str, request: Request):
    project = _slug(project)
    await _admin(request)
    conn = await _conn()
    try:
        live = await conn.fetchrow(
            "SELECT v.id, v.sha256, v.git_commit, v.stored_at, l.published_at FROM project_site_live l "
            "JOIN project_site_version v ON v.id = l.version_id WHERE l.project = $1", project)
        latest = await conn.fetchrow(
            "SELECT id, sha256, git_commit, stored_at FROM project_site_version WHERE project = $1 "
            "ORDER BY id DESC LIMIT 1", project)
        count = await conn.fetchval("SELECT count(*) FROM project_site_version WHERE project = $1", project)
    finally:
        await conn.close()
    return {"project": project, "live": ps.version_summary(live), "latest": ps.version_summary(latest),
            "latest_is_live": bool(live and latest and live["id"] == latest["id"]), "versions": count}


# ── editing the content (the Workspace's management pages; decisions 37-40) ──────

async def _editor(request: Request, project: str):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "editing a site needs a signed-in editor")
    if not ps.project_access(person, project)["manager"]:
        raise HTTPException(403, "only this site's editors (its reviewers and admins) can change it")
    return person


async def _project_admin(request: Request, project: str):
    """A Project admin of this project, or a Databook admin (project_access): Settings and
    Members (docs/MANAGE-SITE-REDESIGN-PLAN.md §4)."""
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "changing a site's settings needs a signed-in Project admin")
    if not ps.project_access(person, project)["project_admin"]:
        raise HTTPException(403, "only this project's Project admins (and Databook admins) can change its settings")
    return person


async def _change(project: str, apply):
    """Load the rows, apply one change, rebuild and publish, all in one transaction, under
    the project's site lock taken FIRST: two saves that each loaded the rows before the
    other's write would publish a build missing one edit (both told "published"), and two
    new questions would take the same max+1 number (sitewrite.add_question)."""
    conn = await _conn()
    try:
        async with conn.transaction():
            await sitebuild.lock(conn, project)
            model = await sitebuild.sc.load(conn, project)
            if model is None:
                raise HTTPException(404, "this site has no content rows")
            import copy
            before = copy.deepcopy(model)
            result = await apply(model, conn)
            # D5: a site that reviews before publishing stores the build (the figures gate and
            # every check still run) without making it live. Read from the rows AFTER the change,
            # so turning the review off publishes what was waiting. A change that HIDES content
            # (made private, removed, a status or audience lowered) goes live at once, whatever
            # the setting: hiding must never wait for a Publish (review 2026-11-23, finding 1).
            hides = ps.narrows(before, model)
            live = ps.publishes_on_save(model) or hides
            try:
                published = await sitebuild.publish(conn, project, live=live)
            except sitebuild.BuildError as e:
                raise HTTPException(422, {"errors": e.errors})
        return {"ok": True, "item": result, "published": published,
                "published_because": "hides" if hides and not ps.publishes_on_save(model) else None}
    except sitewrite.Conflict as e:
        raise HTTPException(409, str(e))
    except sitewrite.Refused as e:
        raise HTTPException(422, {"errors": [str(e)]})
    finally:
        await conn.close()


@router.get("/{project}/content", summary="A site's content rows, drafts included (editors)")
async def content(project: str, request: Request):
    project = _slug(project)
    await _editor(request, project)
    conn = await _conn()
    try:
        model = await sitebuild.sc.load(conn, project)
        if model is None:
            raise HTTPException(404, "this site has no content rows")
        row = await conn.fetchrow(
            "SELECT v.id, v.manifest -> 'docs' AS docs FROM project_site_live l "
            "JOIN project_site_version v ON v.id = l.version_id WHERE l.project = $1", project)
    finally:
        await conn.close()
    # The measurements the figures gate checks against (decision 50), and which documents use each.
    conn = await _conn()
    try:
        model["figures"] = await sitefigures.load(conn, project)
        live_m = await conn.fetchval("SELECT v.manifest -> 'figures' FROM project_site_live l "
                                     "JOIN project_site_version v ON v.id = l.version_id WHERE l.project = $1", project)
    finally:
        await conn.close()
    model["figures_used"] = _json(live_m) or []
    # Who each addressee is (decision 45): editors only, never on a page.
    conn = await _conn()
    try:
        model["addressee_people"] = await siteaddress.people(conn, project)
    finally:
        await conn.close()
    # Each live document's sections, so a question can be placed by choosing one.
    model["sections"] = {d["slug"]: [{"id": h.get("id"), "text": h.get("text"), "level": h.get("level")}
                                     for h in d.get("headings") or [] if h.get("id")]
                         for d in (_json(row["docs"]) if row else []) or []}
    # D5: how saves reach the site, and what is waiting to be published.
    model["publishing"] = "on-save" if sitewrite.publishes_on_save(model) else "manual"
    conn = await _conn()
    try:
        model["unpublished"] = await _unpublished(conn, project)
    finally:
        await conn.close()
    return model


# The newest version built from the rows (a preview's build is labelled "… preview": D4).
# The newest BUILD (U3): the row the rows last built to, reused rows included (built_at); a row
# from before the column existed sorts last, then by id.
NEWEST_BUILD_SQL = ("SELECT id, sha256 FROM project_site_version WHERE project = $1 AND git_commit NOT LIKE '% preview' "
                    "ORDER BY built_at DESC NULLS LAST, id DESC LIMIT 1")


async def _unpublished(conn, project: str) -> dict:
    """{pending, changes, since}: whether the newest build from the rows differs from the live
    version, how many edits were saved since it went live, and when that was (D5)."""
    live = await conn.fetchrow("SELECT l.published_at, v.sha256 FROM project_site_live l "
                               "JOIN project_site_version v ON v.id = l.version_id WHERE l.project = $1", project)
    newest = await conn.fetchrow(NEWEST_BUILD_SQL, project)
    version_id = newest["id"] if newest is not None else None
    if live is None:
        return {"pending": newest is not None, "changes": 0, "since": None, "version_id": version_id, "edits": []}
    changes = await conn.fetchval("SELECT count(*) FROM project_site_revision WHERE project = $1 AND at > $2",
                                  project, live["published_at"])
    # U11: what is waiting, by page, for the managers deciding to publish (newest first, 30 at most).
    edits = [{"kind": r["kind"], "key": r["key"], "at": r["at"].isoformat(), "by": r["by"]} for r in await conn.fetch(
        "SELECT DISTINCT ON (kind, key) kind, key, at, by FROM project_site_revision WHERE project = $1 AND at > $2 "
        "ORDER BY kind, key, at DESC", project, live["published_at"])]
    edits = sorted(edits, key=lambda e: e["at"], reverse=True)[:30]
    # Edits saved since it last went live. Never "the newest build differs from the live one":
    # versions are stored by their bytes, so going back to earlier content REUSES an older row,
    # and the newest row by id then differs from live with nothing waiting (live check
    # 2026-11-23, after a change that hid content went live at once).
    return {"pending": int(changes or 0) > 0, "changes": int(changes or 0), "since": live["published_at"].isoformat(),
            "version_id": version_id, "edits": edits}


@router.post("/{project}/content/publish", summary="Publish what is waiting (managers; a site that reviews first: D5)")
async def publish_site(project: str, request: Request):
    """Build the rows and make them live: Publish for a site that reviews before publishing.
    The same build every save runs, opened to the site's managers (the admin rebuild is the
    same with the admin gate). Returns what went live."""
    project = _slug(project)
    await _editor(request, project)
    conn = await _conn()
    try:
        async with conn.transaction():
            await sitebuild.lock(conn, project)
            published = await sitebuild.publish(conn, project, live=True)
    except sitebuild.BuildError as e:
        raise HTTPException(422, {"errors": e.errors})
    finally:
        await conn.close()
    return {"ok": True, "published": published}


@router.post("/{project}/content/documents", summary="Create a document (editors)")
async def create_document(project: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    person = await _editor(request, project)

    async def apply(model, conn):
        d = sitewrite.new_document(model, str(payload.get("slug") or ""), str(payload.get("title") or ""),
                                   str(payload.get("kind") or "document"), str(payload.get("body_md") or ""),
                                   str(payload.get("status") or "draft"))
        await sitewrite.write_document(conn, project, d, person.actor, "created")
        return d
    return await _change(project, apply)


@router.patch("/{project}/content/documents/{slug:path}", summary="Edit a document (editors)")
async def edit_document(project: str, slug: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    person = await _editor(request, project)
    changes = {k: v for k, v in payload.items() if k in sitewrite.DOC_EDITABLE}

    async def apply(model, conn):
        await sitewrite.check_unchanged(conn, "project_site_document", project, slug, payload.get("if_updated_at"))
        d = sitewrite.update_document(model, slug, changes)
        await sitewrite.write_document(conn, project, d, person.actor, str(payload.get("reason") or "edited"))
        # Questions whose line moved into or out of this document follow it.
        for q in model["questions"]:
            if q.get("doc_slug") == slug or q["slug"] in sitewrite.placeholders(d["body_md"]):
                await sitewrite.write_question(conn, project, q, person.actor, "placement follows its document")
        return d
    return await _change(project, apply)


@router.delete("/{project}/content/documents/{slug:path}", summary="Delete a never-published draft (editors)")
async def delete_document(project: str, slug: str, request: Request):
    project = _slug(project)
    person = await _editor(request, project)

    async def apply(model, conn):
        d = next((x for x in model["documents"] if x["slug"] == slug), None)
        if d is None:
            raise sitewrite.Refused(f"no document {slug}")
        if d["status"] != "draft" or slug in sitewrite.FIXED:
            raise sitewrite.Refused("only a draft that was never published can be deleted; archive it instead")
        if sitewrite.placeholders(d["body_md"]):
            raise sitewrite.Refused("move or retire this document's questions first")
        await sitewrite.delete_document(conn, project, slug, person.actor)
        return {"slug": slug, "deleted": True}
    return await _change(project, apply)


@router.put("/{project}/content/addressees", summary="Who questions can wait on, and who each one is (its Project admins)")
async def edit_addressees(project: str, request: Request, payload: dict = Body(...)):
    """[{key, name, describes?, people: [email] or "a@x, b@y"}], in order (decision 45).
    The names go into the config (public: they label the questions); the people stay in
    their own table. Removing one a question still waits on is refused. In Settings ›
    Questions, so its Project admins (docs/MANAGE-SITE-REDESIGN-PLAN.md §4)."""
    project = _slug(project)
    person = await _project_admin(request, project)
    given = payload.get("addressees")
    if not isinstance(given, list):
        raise HTTPException(422, {"errors": ["addressees is a list"]})
    try:
        roster = {str(a.get("key") or "").strip(): siteaddress.clean_emails(a.get("people"))
                  for a in given if isinstance(a, dict)}
    except ValueError as e:
        raise HTTPException(422, {"errors": [str(e)]})

    async def apply(model, conn):
        declared = sitewrite.set_addressees(model, [a for a in given if isinstance(a, dict)])
        await sitewrite.write_config(conn, project, model["config"], person.actor, "addressees changed")
        await siteaddress.set_people(conn, project, {k: roster.get(k, []) for k in declared}, person.actor)
        return {"addressees": declared, "people": {k: len(roster.get(k, [])) for k in declared}}
    return await _change(project, apply)


@router.put("/{project}/content/settings", summary="The site's name, tagline, Home and Tools (its Project admins)")
async def put_settings(project: str, request: Request, payload: dict = Body(...)):
    """{name?, tagline?, home?, tools?}: Manage site's Settings › General
    (docs/MANAGE-SITE-REDESIGN-PLAN.md §5 step 1). Saved like every edit (a `content`
    revision, a rebuild), so it is in History and live at once."""
    project = _slug(project)
    person = await _project_admin(request, project)

    async def apply(model, conn):
        done = sitewrite.apply_settings(model, payload)
        if done:
            await sitewrite.write_config(conn, project, model["config"], person.actor,
                                         "settings: " + ", ".join(sorted(done)))
        return {"settings": done}
    return await _change(project, apply)


@router.put("/{project}/content/sections", summary="The menu's topics (editors)")
async def put_sections(project: str, request: Request, payload: dict = Body(...)):
    """{"sections": [{slug, title, pages: [slug | tool]}, ...]} in order: Manage site's Menu ›
    Topics (docs/MANAGE-SITE-REDESIGN-PLAN.md step 2), the same rule site_menu.py writes
    through (sitewrite.check_sections: a topic lists pages the menu has, or the site's tools).
    An empty list takes the topics away, and the menu lists its pages one by one again."""
    project = _slug(project)
    person = await _editor(request, project)

    async def apply(model, conn):
        sections = sitewrite.check_sections(payload.get("sections"), model)
        proj = dict(model["config"].get("project") or {})
        if sections:
            proj["sections"] = sections
        else:
            proj.pop("sections", None)
        model["config"] = {**model["config"], "project": proj}
        await sitewrite.write_config(conn, project, model["config"], person.actor, "menu topics")
        return {"sections": sections}
    return await _change(project, apply)


@router.put("/{project}/content/tasks", summary="Turn the site's Tasks on or off (its Project admins)")
async def set_tasks(project: str, request: Request, payload: dict = Body(...)):
    """{"tasks": "on" | "off"} (docs/SITE-TASKS-PLAN.md; off by default). A PROJECT ADMIN's
    switch since the Manage site redesign (owner, 2026-11-02, J2: it moved from managers into
    Settings), saved like every edit, so it rides the published version (`project.tasks`)
    and is live at once."""
    project = _slug(project)
    person = await _project_admin(request, project)
    tasks = str(payload.get("tasks") or "")
    if tasks not in ("on", "off"):
        raise HTTPException(422, {"errors": ["tasks must be on or off"]})

    async def apply(model, conn):
        proj = model["config"].setdefault("project", {})
        if tasks == "on":
            proj["tasks"] = "on"
        else:
            proj.pop("tasks", None)
        await sitewrite.write_config(conn, project, model["config"], person.actor, f"tasks {tasks}")
        return {"tasks": tasks}
    return await _change(project, apply)


@router.put("/{project}/content/read", summary="Make the site public or private (its Project admins)")
async def set_read(project: str, request: Request, payload: dict = Body(...)):
    """{"read": "public" | "private"} (phase 5). The project's PROJECT ADMINS and Databook
    admins (owner, 2026-11-02, J1: a Project admin switches it either way); a manager cannot,
    or a manager could publish members' text to everyone. Saved like every edit, so the
    private rules (no public question, no framed Databook page) refuse the change with the
    reason, and it is live at once."""
    project = _slug(project)
    person = await _project_admin(request, project)
    read = str(payload.get("read") or "")
    if read not in ps.READS:
        raise HTTPException(422, {"errors": [f"read must be {' or '.join(ps.READS)}"]})
    if read != ps.PUBLIC and not workspaceprojects.is_project(project):
        raise HTTPException(422, {"errors": [f"{project!r} is not in the Workspace registry, so no one could be "
                                             "made its member: add it there first"]})

    async def apply(model, conn):
        model["config"].setdefault("project", {})["read"] = read
        await sitewrite.write_config(conn, project, model["config"], person.actor, f"made {read}")
        return {"read": read}
    return await _change(project, apply)


@router.post("/{project}/content/questions", summary="Create a question (editors)")
async def create_question(project: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    person = await _editor(request, project)

    async def apply(model, conn):
        q = sitewrite.new_question(model, dict(payload))
        await sitewrite.write_question(conn, project, q, person.actor, "created")
        if q.get("doc_slug"):
            d = next(x for x in model["documents"] if x["slug"] == q["doc_slug"])
            await sitewrite.write_document(conn, project, d, person.actor, f"placed question {q['slug']}")
        return q
    return await _change(project, apply)


@router.patch("/{project}/content/questions/{slug}", summary="Edit, place, resolve or hide a question (editors)")
async def edit_question(project: str, slug: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    person = await _editor(request, project)
    changes = {k: v for k, v in payload.items() if k in sitewrite.QUESTION_EDITABLE or k == "place"}

    async def apply(model, conn):
        await sitewrite.check_unchanged(conn, "project_site_question", project, slug, payload.get("if_updated_at"))
        before = {d["slug"]: d["body_md"] for d in model["documents"]}
        q = sitewrite.update_question(model, slug, changes)
        await sitewrite.write_question(conn, project, q, person.actor, str(payload.get("reason") or "edited"))
        for d in model["documents"]:
            if d["body_md"] != before.get(d["slug"]):
                await sitewrite.write_document(conn, project, d, person.actor, f"moved question {slug}")
        return q
    return await _change(project, apply)


@router.post("/{project}/content/questions/{slug}/retire", summary="Retire a question; its number stays taken (editors)")
async def retire_question(project: str, slug: str, request: Request):
    project = _slug(project)
    person = await _editor(request, project)

    async def apply(model, conn):
        before = {d["slug"]: d["body_md"] for d in model["documents"]}
        q = sitewrite.retire_question(model, slug)
        await sitewrite.write_question(conn, project, q, person.actor, "retired")
        for d in model["documents"]:
            if d["body_md"] != before.get(d["slug"]):
                await sitewrite.write_document(conn, project, d, person.actor, f"retired question {slug}")
        return q
    return await _change(project, apply)


@router.put("/{project}/content/figures", summary="Replace the project's measurements, the figures gate's source (its Project admins)")
async def put_figures(project: str, request: Request, payload: dict = Body(...)):
    """A figures export, the collab sites' format (decision 50). Stored even when the prose
    now disagrees with it (the measurement is the truth); the site is then rebuilt, and when a
    document states an old number the rebuild is refused and the answer names each one, so the
    editor corrects the prose and saves it. In Settings › Data figures, so its Project admins
    (docs/MANAGE-SITE-REDESIGN-PLAN.md §4)."""
    project = _slug(project)
    person = await _project_admin(request, project)
    try:
        export = sitefigures.clean_export(payload)
    except ValueError as e:
        raise HTTPException(422, {"errors": [str(e)]})
    conn = await _conn()
    try:
        await sitefigures.save(conn, project, export, person.actor)
        try:
            async with conn.transaction():
                published = await sitebuild.publish(conn, project)     # the site's own setting (D5)
            return {"ok": True, "figures": len(export["figures"]), "published": published, "drift": []}
        except sitebuild.BuildError as e:
            return {"ok": True, "figures": len(export["figures"]), "published": None, "drift": e.errors}
    finally:
        await conn.close()


@router.post("/{project}/content/files", summary="Add a standalone page, or replace its file (editors; decision 49)")
async def put_file_page(project: str, request: Request, payload: dict = Body(...)):
    """{slug, title, name, content_base64, status?}: a self-contained HTML page, shown in the
    site frame and served sandboxed (decision 49). Stored by its SHA-256."""
    project = _slug(project)
    person = await _editor(request, project)
    import base64
    import binascii
    try:
        data = base64.b64decode(str(payload.get("content_base64") or ""), validate=True)
        sha = sitebuild.sc.check_html(data)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(422, {"errors": [str(e) or "the file could not be read"]})

    async def apply(model, conn):
        p = sitewrite.put_file_page(model, str(payload.get("slug") or ""), str(payload.get("title") or ""),
                                    sha, payload.get("name"), len(data), payload.get("status"))
        await sitebuild.sc.store_file(conn, project, sha, p["file"]["name"], data)
        await sitewrite.write_page_row(conn, project, p, person.actor, f"file {sha[:12]}")
        return p
    return await _change(project, apply)


@router.post("/{project}/content/previews", summary="A preview link of the site's drafts (editors; D4)")
async def create_site_preview(project: str, request: Request, payload: dict = Body(...)):
    """{include: "all" | [slugs], statuses?: {slug: published|members (documents) or
    public|members (pages)}, audience: public|members, days: 1|7|30, label?, edit?: {doc,
    body_md}}. Builds a copy of the rows (the rows and the live site are never changed),
    stores it as a version that is NOT live, and returns the link's key ONCE."""
    project = _slug(project)
    person = await _editor(request, project)
    audience = payload.get("audience")
    days = payload.get("days")
    if audience not in ("public", "members") or days not in (1, 7, 30):
        raise HTTPException(422, {"errors": ["a preview is for the public or for members, and lasts 1, 7 or 30 days"]})
    statuses = payload.get("statuses") if isinstance(payload.get("statuses"), dict) else {}
    label = " ".join(str(payload.get("label") or "").split())[:120] or None
    await _ensure_preview_table()
    from routers import ask_artifacts as art
    conn = await _conn()
    try:
        async with conn.transaction():
            await sitebuild.lock(conn, project)
            if await conn.fetchval("SELECT count(*) FROM preview_link WHERE project = $1 AND site_version_id IS NOT NULL "
                                   "AND revoked_at IS NULL AND expires_at > now()", project) >= SITE_PREVIEWS:
                raise HTTPException(429, f"This site has {SITE_PREVIEWS} live preview links, the most. Revoke one first.")
            model = await sitebuild.sc.load(conn, project)
            if model is None:
                raise HTTPException(404, "this site has no content rows")
            draft = _preview_draft_model(model, payload.get("include", "all"), statuses, payload.get("edit"))
            try:
                built = await sitebuild.build(conn, project, model=draft)
            except sitebuild.BuildError as e:
                raise HTTPException(422, {"errors": e.errors})
            vid, _ = await ps.store_version(conn, project, (await sitebuild.label(conn, project)) + " preview",
                                            built["manifest"], built["fragments"], built["sources"], False)
            token = art.aa.new_token()                    # preview_link's keys: one owner (Q2)
            r = await conn.fetchrow(
                "INSERT INTO preview_link (token_hash, project, site_version_id, audience, label, created_by, expires_at) "
                "VALUES ($1, $2, $3, $4, $5, $6, now() + make_interval(days => $7)) RETURNING *",
                art.aa.token_hash(token), project, vid, audience, label, person.id, days)
    finally:
        await conn.close()
    return {"preview": _site_preview_row(r), "token": token}


@router.get("/{project}/content/previews", summary="The site's preview links, newest first (editors; never their keys)")
async def list_site_previews(project: str, request: Request):
    project = _slug(project)
    await _editor(request, project)
    await _ensure_preview_table()
    conn = await _conn()
    try:
        # A SITE's links only: an artifact's preview link also names its project (C3), and is its owner's.
        rows = await conn.fetch("SELECT * FROM preview_link WHERE project = $1 AND site_version_id IS NOT NULL "
                                "ORDER BY created_at DESC LIMIT 50", project)
    finally:
        await conn.close()
    return {"previews": [_site_preview_row(r) for r in rows]}


@router.post("/{project}/content/previews/{preview_id}/revoke", summary="Revoke a site preview link (editors)")
async def revoke_site_preview(project: str, preview_id: Int8Id, request: Request):
    project = _slug(project)
    await _editor(request, project)
    await _ensure_preview_table()
    conn = await _conn()
    try:
        r = await conn.fetchrow("UPDATE preview_link SET revoked_at = coalesce(revoked_at, now()) "
                                "WHERE id = $1 AND project = $2 AND site_version_id IS NOT NULL RETURNING *", preview_id, project)
    finally:
        await conn.close()
    if r is None:
        raise HTTPException(404, "no such preview link")
    return {"preview": _site_preview_row(r)}


@router.post("/{project}/content/artifacts", summary="Add one of the editor's own saved artifacts as a page (editors; D2)")
async def put_artifact_page(project: str, request: Request, payload: dict = Body(...)):
    """{artifact_id, slug, title, status?} (design study 2026-11-21, D2). The site takes its own
    COPY of the artifact's newest version, as a page shows it (artifact_share.public_page: the
    view applied, checked again, nothing of the owner's chat or evidence), stored by the hash
    of its canonical JSON. Only the artifact's OWNER, who must be this site's manager, may add
    it. An artifact holding another project's members-only material is refused; one holding
    this project's may only be members-only or a draft on a public site. It starts as a draft.
    `slug` naming an existing artifact page points that page at the newer copy (D3)."""
    project = _slug(project)
    person = await _editor(request, project)
    from routers import artifact_share
    from routers import ask_artifacts as art
    aid = str(payload.get("artifact_id") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{16}", aid):
        raise HTTPException(422, {"errors": ["choose one of your saved artifacts"]})
    aconn = await art._conn()
    try:
        row = await aconn.fetchrow("SELECT * FROM ask_artifact WHERE id = $1", aid)
        if not await art.readable(person, row):
            raise HTTPException(404, "no such artifact")             # someone else's reads as missing
        v = await aconn.fetchrow("SELECT n, content, created_at FROM ask_artifact_version WHERE artifact_id = $1 AND n = $2",
                                 aid, row["head_version"])
    finally:
        await aconn.close()
    restricted_to = row["restricted_to"]
    if restricted_to is not None and restricted_to != project:
        raise HTTPException(422, {"errors": ["this artifact holds another project's members-only material, "
                                             "so it cannot go on this site"]})
    restricted = restricted_to is not None
    # No name is stored (review 2026-11-23, finding 8): the byline is resolved when the page is
    # read, from the maker's choice THEN, so turning public credit off takes their name away.
    body = artifact_share.public_page(row, v, artifact_share.ANONYMOUS, members=restricted) if v else None
    if body is None:
        raise HTTPException(422, {"errors": ["this artifact's newest version can't be shown as a page"]})
    text = sitebuild.sc.artifact_text(body)
    if len(text.encode("utf-8")) > sitebuild.sc.MAX_ARTIFACT:
        raise HTTPException(422, {"errors": ["this artifact is too large for a page"]})
    sha = sitebuild.sc.artifact_sha(text)
    meta = {"sha256": sha, "kind": row["kind"], "artifact_id": aid, "version": row["head_version"], "restricted": restricted}

    async def apply(model, conn):
        private = ((model.get("config") or {}).get("project") or {}).get("read", ps.PUBLIC) != ps.PUBLIC
        p = sitewrite.put_artifact_page(model, str(payload.get("slug") or ""), str(payload.get("title") or ""),
                                        meta, payload.get("status"), private_site=private)
        await sitebuild.sc.store_artifact(conn, project, sha, meta, text, person.actor)
        await sitewrite.write_page_row(conn, project, p, person.actor, f"artifact {aid} v{row['head_version']}")
        return p
    return await _change(project, apply)


@router.get("/{project}/artifacts/{sha}", summary="An artifact page's body, if this viewer may see it (D2)")
async def artifact_page_body(project: str, sha: str, request: Request):
    """Gated exactly as a standalone page's file: only a body a page of the LIVE version
    names, and only if that page is visible to this viewer (members-only and draft pages are
    not). The app draws it with its own component (the shared page's), never as HTML."""
    project = _slug(project)
    if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
        raise HTTPException(404, "no such artifact page")
    access = await _access(request, project)
    row, manifest = await _live(project, access["member"])
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    page = next((a for a in (view.get("project") or {}).get("artifacts") or []
                 if isinstance(a, dict) and (a.get("artifact") or {}).get("sha256") == sha), None)
    if page is None:
        raise HTTPException(404, "no such artifact page")
    conn = await _conn()
    try:
        text = await sitebuild.sc.artifact_body(conn, project, sha)
    finally:
        await conn.close()
    if text is None:
        raise HTTPException(404, "no such artifact page")
    body = json.loads(text)
    raw = next((a for a in (manifest.get("project") or {}).get("artifacts") or []
                if isinstance(a, dict) and (a.get("artifact") or {}).get("sha256") == sha), {})
    aid = (raw.get("artifact") or {}).get("artifact_id")
    owner = await _artifact_owner(aid)
    body["byline"] = await _byline_now(owner)
    # D3: whether this viewer made the artifact (they edit it in Ask Databook; any other
    # manager makes a copy). Never who did: only yes or no, and only for a signed-in viewer.
    mine = access["person"] is not None and owner is not None and owner == access["person"].id
    return {"sha256": sha, "slug": page.get("slug"), "title": page.get("title"), "status": page.get("status", ps.PUBLIC),
            "private": ps.is_private(manifest), "page": body, "mine": mine,
            "artifact_id": aid if mine else None}


async def _artifact_owner(aid) -> Optional[int]:
    """Who made the saved artifact an artifact page copies, or None (deleted, or unknown)."""
    if not isinstance(aid, str):
        return None
    conn = await _conn()
    try:
        return await conn.fetchval("SELECT owner_person_id FROM ask_artifact WHERE id = $1", aid)
    except asyncpg.UndefinedTableError:
        return None
    finally:
        await conn.close()


async def _byline_now(owner: Optional[int]) -> str:
    """The maker's name if they have public credit on NOW, else "A Databook reader"."""
    from routers import artifact_share
    return await artifact_share.byline(owner) if owner is not None else artifact_share.ANONYMOUS


@router.post("/{project}/artifacts/{sha}/copy", summary="Make a copy of a site's artifact page to edit (managers; D3)")
async def copy_artifact_page(project: str, sha: str, request: Request):
    """Another manager's way to change an artifact page (owner decision 3: the creator alone
    uses its artifact chat): the SITE's copy of it becomes a new artifact of their own, which
    they edit and then point the page at (D2's add, same address). It keeps the project's
    restriction when the page held members-only material, and no tie to anyone's chat."""
    project = _slug(project)
    person = await _editor(request, project)
    if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
        raise HTTPException(404, "no such artifact page")
    row, manifest = await _live(project, True)
    page = next((a for a in (manifest.get("project") or {}).get("artifacts") or []
                 if isinstance(a, dict) and (a.get("artifact") or {}).get("sha256") == sha), None)
    if page is None:
        raise HTTPException(404, "no such artifact page")
    conn = await _conn()
    try:
        text = await sitebuild.sc.artifact_body(conn, project, sha)
    finally:
        await conn.close()
    from routers import artifact_share
    from routers import ask_artifacts as art
    content = artifact_share.content_from_page(json.loads(text)) if text else None
    if content is None:
        raise HTTPException(422, {"errors": ["this page can't be copied"]})
    meta = page["artifact"]
    kind = "doc" if meta.get("kind") == "doc" else "table"
    aconn = await art._conn()
    try:
        async with aconn.transaction():
            await art._room(aconn, person.id, "copy")
            new = await aconn.fetchrow(art.INSERT_SQL, art.aa.new_id(), person.id, kind,
                                       art.aa.clean_title("Copy of " + str(page.get("title") or ""), "Copy"),
                                       project if meta.get("restricted") else None, None, None, None, None, project)
            await aconn.execute(art.VERSION_SQL, new["id"], 1, json.dumps(content), None, "copy", None,
                                art.aa.content_sha(content))
    finally:
        await aconn.close()
    return {"artifact": {"id": new["id"], "title": new["title"]}}


@router.get("/{project}/files/{sha}", summary="A standalone page's HTML, if this viewer may see it (decision 49)")
async def standalone_file(project: str, sha: str, request: Request):
    """Only a file a page of the LIVE version names, and only if that page is visible to
    this viewer (members-only and draft pages are not). The app serves it sandboxed."""
    project = _slug(project)
    if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
        raise HTTPException(404, "no such file")
    access = await _access(request, project)
    row, manifest = await _live(project, access["member"])
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    page = next((a for a in (view.get("project") or {}).get("artifacts") or []
                 if isinstance(a, dict) and (a.get("file") or {}).get("sha256") == sha), None)
    if page is None:
        raise HTTPException(404, "no such file")
    conn = await _conn()
    try:
        body = await sitebuild.sc.file_body(conn, project, sha)
    finally:
        await conn.close()
    if body is None:
        raise HTTPException(404, "no such file")
    import base64
    return {"sha256": sha, "name": page["file"].get("name"), "slug": page.get("slug"),
            "private": ps.is_private(manifest),
            "content_base64": base64.b64encode(body).decode()}


@router.patch("/{project}/content/pages/{slug}", summary="A page's status, title or place in the menu (editors)")
async def edit_page(project: str, slug: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    person = await _editor(request, project)
    changes = {k: v for k, v in payload.items() if k in ("status", "title", "position")}

    async def apply(model, conn):
        await sitewrite.check_unchanged(conn, "project_site_page", project, slug, payload.get("if_updated_at"))
        p = sitewrite.update_page(model, slug, changes)
        await sitewrite.write_pages(conn, project, model["pages"], person.actor,
                                    str(payload.get("reason") or "edited"), p)
        return p
    return await _change(project, apply)


@router.post("/{project}/content/preview", summary="A document as it would render, unsaved (editors)")
async def preview_document(project: str, request: Request, payload: dict = Body(...)):
    project = _slug(project)
    await _editor(request, project)
    slug = str(payload.get("slug") or "")
    conn = await _conn()
    try:
        model = await sitebuild.sc.load(conn, project)
        if model is None:
            raise HTTPException(404, "this site has no content rows")
        d = next((x for x in model["documents"] if x["slug"] == slug), None)
        if d is None:
            raise HTTPException(404, "no such document")
        d["body_md"] = str(payload.get("body_md") if payload.get("body_md") is not None else d["body_md"])
        if payload.get("title"):
            d["title"] = str(payload["title"])
        d["status"] = "published"           # a draft is not compiled; its preview must be
        try:
            out = await sitebuild.build(conn, project, model=model)
        except sitebuild.BuildError as e:
            return {"ok": False, "errors": e.errors}
    finally:
        await conn.close()
    view = ps.for_viewer(project, out["manifest"], out["fragments"], member=True, manager=True)
    return {"ok": True, "html": view["fragments"].get(slug, "")}


@router.get("/{project}/content/revisions", summary="The site's or one item's revisions, newest first (editors)")
async def list_revisions(project: str, request: Request, kind: Optional[str] = None, key: Optional[str] = None,
                         limit: int = Query(50, ge=1, le=200), before: Optional[Int8Id] = None):
    """Every save on the site (Manage site's History and Dashboard), or one item's. `before`
    pages back: the revisions older than that id."""
    project = _slug(project)
    await _editor(request, project)
    conn = await _conn()
    try:
        return {"revisions": await sitewrite.revisions(conn, project, kind, key, limit, before)}
    finally:
        await conn.close()


@router.post("/{project}/content/revisions/{rev_id}/restore", summary="Put an item back as a revision had it (editors)")
async def restore_revision(project: str, rev_id: Int8Id, request: Request):
    project = _slug(project)
    person = await _editor(request, project)

    async def apply(model, conn):
        kind, key, snap = await sitewrite.revision(conn, project, int(rev_id))
        reason = f"restored revision {int(rev_id)}"
        if kind == "document" and not snap.get("deleted"):
            current = next((d for d in model["documents"] if d["slug"] == key), None)
            if current is not None:
                fields = {k: snap.get(k) for k in sitewrite.DOC_RESTORED if k in snap}
                if "body_md" in fields:
                    fields["body_md"] = sitewrite.keep_placements(fields["body_md"] or "", current["body_md"])
                d = sitewrite.update_document(model, key, fields)
            else:
                model["documents"].append(snap)
                sitewrite._check_bodies(model)
                d = snap
            await sitewrite.write_document(conn, project, d, person.actor, reason)
            return d
        if kind == "question" and snap.get("status") != "retired":
            q = sitewrite.update_question(model, key, {k: snap.get(k) for k in sitewrite.QUESTION_RESTORED
                                                       if k in snap})
            await sitewrite.write_question(conn, project, q, person.actor, reason)
            return q
        if kind == "page":
            p = sitewrite.update_page(model, key, {k: snap[k] for k in ("title",) if k in snap})
            await sitewrite.write_pages(conn, project, model["pages"], person.actor, reason, p)
            return p
        raise sitewrite.Refused("this revision cannot be restored here")
    return await _change(project, apply)
