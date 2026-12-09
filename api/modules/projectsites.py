"""Project sites (docs/PROJECT-SITES-PLAN.md): the rules for a compiled project.

CI compiles a project under projects/<slug>/ with project-site/compile and stores
the result here as a VERSION; one version per project is LIVE. Databook renders
the live version at databook.nyc/sites/<slug> (not /p/: capital projects own it). This module owns every rule the router
and the app would otherwise each re-derive, as pure functions tested without a
database (tests/test_project_sites.py):

  - what a stored version must contain (`validate`), and its identity (`digest`);
  - what a viewer may see: a `members` question never reaches anyone who is not
    a member, in the fragments, the manifest or the markdown (`for_viewer`,
    `strip_members_markdown`);
  - which documents are SAMPLE content and whether the project stays out of
    search engines (`sample_slugs`, `noindex`; decision 19);
  - links: the compiler writes site-root links (`/questions/#q6`), which under
    /sites/<slug>/ must point inside the project (`rewrite_links`);
  - HTML: an editor's raw HTML survives the compiler (markdown-it `html: true`) and
    the app prints fragments unescaped on databook.nyc, so every fragment and
    question body leaves `for_viewer` through an allow-list (`sanitize_html`).

⚠ VISIBILITY IS THE COMPILER'S `audience` FIELD, exactly `public` or `members`
(decision 4; project-site/test refuses any other). An unknown audience is treated
as members: the safe reading of a visibility we do not understand is "not you".
"""
from __future__ import annotations

import hashlib
import html as _html
import json
import os
import re
from html.parser import HTMLParser

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
VISIBILITIES = ("members", "public")
PUBLIC = "public"

# Where sites are served (app/routes/web.php). NOT /p/: that is capital projects.
SITE_PREFIX = "/sites"
# Every project's site, Databook Ops included, lives at SITE_PREFIX/<slug> (Ops ran About, at
# /about, from 2026-10-29 until the owner separated them on 10-30: docs/ONE-MENU-PLAN.md §4).
# ONE owner of that rule here (site_root); the app's is App\Custom\ProjectSites.
OPS = "ops"


def site_root(project: str) -> str:
    """Where a project's site lives: '/sites/<project>'."""
    return f"{SITE_PREFIX}/{project}"

# A stored version is compiled text, not a site archive: keep it small enough that
# one row is never the problem. The Digital Services sample is ~30 KB.
MAX_BYTES = 5_000_000

DDL = """
CREATE TABLE IF NOT EXISTS project_site_version (
    id          bigserial PRIMARY KEY,
    project     text NOT NULL,
    git_commit  text NOT NULL,
    sha256      char(64) NOT NULL,
    manifest    jsonb NOT NULL,
    fragments   jsonb NOT NULL,
    sources     jsonb NOT NULL,
    stored_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project, sha256)
);
CREATE TABLE IF NOT EXISTS project_site_live (
    project      text PRIMARY KEY,
    version_id   bigint NOT NULL REFERENCES project_site_version (id),
    published_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS project_site_publication (
    id           bigserial PRIMARY KEY,
    project      text NOT NULL,
    version_id   bigint NOT NULL REFERENCES project_site_version (id),
    published_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS project_site_publication_project ON project_site_publication (project, published_at DESC);
-- When a version was last BUILT (re-review 2026-11-23 U3): identical bytes reuse the stored row, so
-- the newest row by id is not always what the rows build to now; the newest built_at is. Checked
-- first: ADD COLUMN IF NOT EXISTS takes an exclusive lock even when the column is there.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_name = 'project_site_version' AND column_name = 'built_at') THEN
    ALTER TABLE project_site_version ADD COLUMN built_at timestamptz;
  END IF;
END $$;
""" + """
-- One-time back-fill for a project with no publication rows yet: every version up to
-- the live one was published from main at the moment it was stored (production,
-- 2026-10-13: versions 1-4, each a push run of project-site.yml). A project's later
-- publishes append in store_version, so this never runs for it again.
INSERT INTO project_site_publication (project, version_id, published_at)
SELECT v.project, v.id, v.stored_at
FROM project_site_version v JOIN project_site_live l ON l.project = v.project
WHERE v.id <= l.version_id
  AND NOT EXISTS (SELECT 1 FROM project_site_publication p WHERE p.project = v.project);
"""

# How many publishes Activity lists (newest first): the history, not an archive.
MAX_PUBLICATIONS = 100


def publication_summary(row) -> dict:
    """One publish, as Activity lists it: when, and which version. No content."""
    return {"version_id": row["version_id"], "sha256": row["sha256"], "git_commit": row["git_commit"],
            "published_at": str(row["published_at"]) if row["published_at"] is not None else None}


def canonical(manifest: dict, fragments: dict, sources: dict) -> bytes:
    """The bytes a version is identified by: key order and spacing cannot change it."""
    return json.dumps({"manifest": manifest, "fragments": fragments, "sources": sources},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


# ONE per-project lock scheme, pg_advisory_xact_lock(scope, hashtext(project)), for every
# write that must not interleave with another on the same project. Each scope is its own
# key, so a task being numbered never waits on a site build. (The two-key form shares no
# key space with the one-key locks other modules take.)
LOCK_TASK_NUMBERS = 7_310_414     # sitetasks.create: max(number)+1
LOCK_SITE_CONTENT = 7_310_417     # load rows -> change -> build -> publish (sitebuild.publish)


async def lock_project(conn, project: str, scope: int) -> None:
    """Hold `scope` on `project` until the transaction ends. Take it as the FIRST statement
    of the transaction: rows read before it are a snapshot another writer may be replacing."""
    await conn.execute("SELECT pg_advisory_xact_lock($1, hashtext($2))", scope, project)


def digest(manifest: dict, fragments: dict, sources: dict) -> str:
    return hashlib.sha256(canonical(manifest, fragments, sources)).hexdigest()


async def store_version(conn, project: str, git_commit: str, manifest: dict, fragments: dict,
                        sources: dict, publish: bool):
    """Store a compiled version (the same bytes reuse the stored row) and, with
    `publish`, make it live. CI's publish and a build from the database's rows
    (modules/sitebuild) both come through here. Returns (version id, sha256)."""
    sha = digest(manifest, fragments, sources)
    async with conn.transaction():
        vid = await conn.fetchval(
            "INSERT INTO project_site_version (project, git_commit, sha256, manifest, fragments, sources, built_at) "
            "VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, now()) "
            "ON CONFLICT (project, sha256) DO UPDATE SET project = EXCLUDED.project, built_at = now() RETURNING id",
            project, git_commit, sha, json.dumps(manifest), json.dumps(fragments), json.dumps(sources))
        if publish:
            # The history Activity lists. Re-publishing the version already live
            # (the same bytes) is not a new publish, so it adds no row.
            live_id = await conn.fetchval(
                "SELECT version_id FROM project_site_live WHERE project = $1 FOR UPDATE", project)
            if live_id != vid:
                await conn.execute(
                    "INSERT INTO project_site_publication (project, version_id) VALUES ($1, $2)", project, vid)
            await conn.execute(
                "INSERT INTO project_site_live (project, version_id) VALUES ($1, $2) "
                "ON CONFLICT (project) DO UPDATE SET version_id = EXCLUDED.version_id, published_at = now()",
                project, vid)
    return vid, sha


# ⚠⚠ PRIVATE PROJECTS (phase 5, owner 2026-10-18). `project.read` in site.config.yml is
# exactly public or private; a private site is read by the project's members (and
# admins) only, at every door, through project_access. Fail closed: anything but "public"
# is private, so a typo hides a site rather than publishing it.
READS = (PUBLIC, "private")


def is_private(manifest: dict) -> bool:
    return (manifest.get("project") or {}).get("read", PUBLIC) != PUBLIC


def members_only_target(manifest: dict, kind: str, target_id: str) -> bool:
    """Whether an answer or comment on this target is members' text: everything on a
    private site; on a public one, a members-only question, a members-only document,
    a question inside a members-only document, or a members-only or draft page. Fail
    closed: an unknown target is."""
    if is_private(manifest):
        return True
    hidden = _hidden_docs(manifest, member=False)
    if kind == "question":
        q = next((q for q in manifest.get("questions") or []
                  if (q.get("slug") or str(q.get("id") or "").split(":", 1)[-1]) == target_id), None)
        return q is None or q.get("audience") != PUBLIC or q.get("doc") in hidden
    if kind == "document":
        return target_id in hidden or not any(d.get("slug") == target_id for d in manifest.get("docs") or [])
    if kind == "artifact":
        proj = manifest.get("project") or {}
        if target_id == "home" and proj.get("home"):
            return False
        a = next((a for a in proj.get("artifacts") or []
                  if isinstance(a, dict) and a.get("slug") == target_id), None)
        # A members-only or draft page is hidden from non-members (_hidden_artifacts).
        return a is None or a.get("status") in (MEMBERS, DRAFT)
    return True


def private_errors(manifest: dict) -> list:
    """What a private project may not publish (decided in PROJECT-SITES-PLAN "Who can do
    what"): a PUBLIC question, which any signed-in person could answer and which an
    invitation would mail to outsiders; and an artifact that is an APP route, which is a
    public Databook page whatever the site says."""
    read = (manifest.get("project") or {}).get("read", PUBLIC)
    if read not in READS:
        return [f"project.read must be {' or '.join(READS)}, not {read!r}"]
    if read == PUBLIC:
        return []
    errors = []
    public_qs = sorted(str(q.get("id") or q.get("slug") or "?") for q in manifest.get("questions") or []
                       if q.get("audience") == PUBLIC)
    if public_qs:
        errors.append("a private project's questions must be members-only; public: " + ", ".join(public_qs))
    routes = sorted(a.get("slug") or "?" for a in (manifest.get("project") or {}).get("artifacts") or []
                    if isinstance(a, dict) and a.get("route"))
    if (manifest.get("project") or {}).get("home"):
        routes.append("home")
    if routes:
        errors.append("a private project cannot frame Databook pages, which are public: " + ", ".join(routes))
    return errors


def validate(project: str, manifest: dict, fragments: dict, sources: dict) -> list:
    """Why this payload must not be stored; empty when it may be."""
    errors = []
    if not SLUG_RE.match(project or ""):
        return [f"project {project!r} is not a valid slug"]
    if not isinstance(manifest, dict) or not isinstance(manifest.get("docs"), list):
        return ["manifest has no docs list"]
    if (manifest.get("project") or {}).get("id") != project:
        errors.append(f"manifest is for project {(manifest.get('project') or {}).get('id')!r}, not {project!r}")
    audiences = sorted((manifest.get("audiences") or {}).keys())
    if audiences != list(VISIBILITIES):
        errors.append(f"audiences must be exactly {' and '.join(VISIBILITIES)}, found {', '.join(audiences) or 'none'}")
    docs = {d.get("slug") for d in manifest["docs"]}
    for name, part in (("fragments", fragments), ("sources", sources)):
        if not isinstance(part, dict):
            errors.append(f"{name} must be an object keyed by document slug")
            continue
        extra = sorted(set(part) - docs)
        if extra:
            errors.append(f"{name} name documents the manifest does not have: {', '.join(extra)}")
    for d in manifest["docs"]:
        if not d.get("partial") and d.get("slug") not in (fragments or {}):
            errors.append(f"document {d.get('slug')!r} has no fragment")
    # Only an EXACT name is shadowed: the site pages are single segments, so
    # `decisions/2026-10-12-x` still reaches its document. A PARTIAL has no page of its
    # own, so a site page may use it (Get involved includes `get-involved`).
    shadowed = sorted(d.get("slug") for d in manifest["docs"]
                      if not d.get("partial") and d.get("slug") in RESERVED)
    if shadowed:
        errors.append(f"documents named like a site page would never be reached: {', '.join(shadowed)}")
    errors += artifact_errors(manifest, docs)
    errors += inline_artifact_errors(manifest, fragments if isinstance(fragments, dict) else {})
    errors += private_errors(manifest)
    sample = (manifest.get("project") or {}).get("sample")
    if sample is not None and (not isinstance(sample, list) or set(sample) - docs):
        errors.append("project.sample must list document slugs the manifest has")
    if not errors and len(canonical(manifest, fragments, sources)) > MAX_BYTES:
        errors.append(f"version is larger than {MAX_BYTES} bytes")
    return errors


# The site's own pages (app/routes/web.php, ProjectSite::NAV and its fixed routes): an
# artifact or a document by one of these names would be shadowed or would shadow it.
RESERVED = ("questions", "activity", "decisions", "artifacts", "get-involved", "summary", "about",
            "comments", "preview", "home", "manifest.json", "llms.txt", "tasks", "updates", "news")
# As sitewrite.ROUTE_NAME: Laravel route names, camelCase included (titlesCompare).
_ROUTE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
# A menu page that IS one of the site's own documents (its slug names the document): the
# app links it as /sites/<project>/<slug>. Several may be listed, so this route name may
# repeat, and the slug equals the document's on purpose (ProjectSite::frame).
DOCUMENT_ROUTE = "project-site.document"
# Whether the site's Tools drawer starts open or closed (the viewer's own choice wins).
TOOLS_STATES = ("open", "closed")


def artifact_errors(manifest: dict, docs: set) -> list:
    """`project.artifacts` (decision 21): the Databook pages a project made, each
    {slug, title, route}, where `route` is an app route NAME (the app skips one it
    does not have). `project.home`, a route name too, serves the site's Home
    (decision 25). A slug is unique, a valid slug, and neither a document nor one of
    the site's own pages: each is a path segment under /sites/<project>/."""
    proj = manifest.get("project") or {}
    errors = []
    tools = proj.get("tools")
    if tools is not None and tools not in TOOLS_STATES:
        errors.append(f"project.tools must be {' or '.join(TOOLS_STATES)}, found {tools!r}")
    home = proj.get("home")
    if home is not None and not (isinstance(home, str) and _ROUTE_NAME.match(home)):
        errors.append("project.home must be a route name")
    arts = proj.get("artifacts")
    if arts is None:
        return errors
    if not isinstance(arts, list):
        return errors + ["project.artifacts must be a list"]
    seen = set()
    read_public = proj.get("read", PUBLIC) == PUBLIC
    for i, a in enumerate(arts):
        if not isinstance(a, dict):
            errors.append(f"project.artifacts[{i}] must be an object with slug, title and route")
            continue
        slug, title, route = a.get("slug"), a.get("title"), a.get("route")
        if not (isinstance(slug, str) and SLUG_RE.match(slug)):
            errors.append(f"project.artifacts[{i}]: slug {slug!r} is not a valid slug")
            continue
        if not (isinstance(title, str) and title.strip()):
            errors.append(f"artifact {slug!r} has no title")
        f = a.get("file")
        art = a.get("artifact")
        if art is not None:
            # D2 (design study 2026-11-21): a saved chat artifact's copy, by the hash of its body.
            if route is not None or f is not None:
                errors.append(f"artifact {slug!r} is more than one of a route, a file and an artifact")
            errors += _artifact_page_errors(slug, art, a.get("status", PUBLIC), read_public)
        elif f is not None:
            # Decision 49: a standalone page, named by the hash of its bytes.
            if route is not None:
                errors.append(f"artifact {slug!r} has both a route and a file")
            if not (isinstance(f, dict) and isinstance(f.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", f["sha256"])
                    and isinstance(f.get("name"), str) and isinstance(f.get("size"), int)):
                errors.append(f"artifact {slug!r}: file must be {{sha256, name, size}}")
        elif not (isinstance(route, str) and _ROUTE_NAME.match(route)):
            errors.append(f"artifact {slug!r}: route must be a route name")
        if slug in seen:
            errors.append(f"artifact {slug!r} is listed twice")
        if slug in RESERVED:
            errors.append(f"artifact {slug!r} would shadow the site page of that name")
        if route == DOCUMENT_ROUTE and f is None:
            if slug not in docs:
                errors.append(f"artifact {slug!r} is a document page but names no document")
        elif slug in docs or any(str(d).split("/", 1)[0] == slug for d in docs):
            errors.append(f"artifact {slug!r} has the same name as a document")
        seen.add(slug)
    return errors


ARTIFACT_KINDS = ("table", "doc")
# On a public site, a page copying an artifact that holds this project's members-only
# material may only be members-only or a draft (sitewrite.RESTRICTED_PAGE_STATUSES).
RESTRICTED_ARTIFACT_STATUSES = ("members", "draft")


def _artifact_page_errors(slug: str, art, status, read_public: bool) -> list:
    """An artifact page's {sha256, kind, artifact_id, version, restricted}, and THE rule that a
    restricted one is never readable by the public: checked at every build, so no status
    change, import or hand edit can slip past it."""
    if not (isinstance(art, dict) and isinstance(art.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", art["sha256"])
            and art.get("kind") in ARTIFACT_KINDS and isinstance(art.get("restricted"), bool)):
        return [f"artifact {slug!r}: artifact must be {{sha256, kind, artifact_id, version, restricted}}"]
    if art["restricted"] and read_public and status not in RESTRICTED_ARTIFACT_STATUSES:
        return [f"artifact {slug!r} holds this project's members-only material: on a public site it can "
                "only be members-only or a draft"]
    return []


def sample_slugs(manifest: dict) -> set:
    return set((manifest.get("project") or {}).get("sample") or [])


def noindex(manifest: dict) -> bool:
    """Decision 19: the project stays out of search engines while any sample remains."""
    return bool(sample_slugs(manifest))


def _visible(question: dict, member: bool) -> bool:
    return member or question.get("audience") == PUBLIC


# The compiler's aside opens with a fixed attribute order (renderAside in
# project-site/compile/src/index.js) and contains no nested aside.
_ASIDE = re.compile(r'<aside\b[^>]*\bdata-audience="([^"]*)"[^>]*>.*?</aside>', re.S)


def strip_members_html(html: str) -> str:
    """Remove every aside whose audience is not public."""
    return _ASIDE.sub(lambda m: m.group(0) if m.group(1) == PUBLIC else "", html or "")


_MD_QUESTION = re.compile(r"^:::question\{([^}]*)\}[ \t]*\n.*?^:::[ \t]*$\n?", re.S | re.M)


def strip_members_markdown(text: str) -> str:
    """Remove every `:::question{...}` block whose audience is not public."""
    def keep(m):
        aud = re.search(r"\baudience=(\"[^\"]*\"|\S+)", m.group(1))
        value = aud.group(1).strip('"') if aud else ""
        return m.group(0) if value == PUBLIC else ""
    return _MD_QUESTION.sub(keep, text or "")


SAMPLE_NOTICE = "> **Sample content.** Written to build this site, not a finding.\n\n"


def mark_sample_markdown(text: str) -> str:
    """The sample notice at the top of a sample document's markdown, AFTER its front
    matter: above it, the `---` block stops being front matter to anything parsing it."""
    m = re.match(r"---\n.*?\n---\n", text or "", re.S)
    return text[:m.end()] + "\n" + SAMPLE_NOTICE + text[m.end():].lstrip("\n") if m else SAMPLE_NOTICE + (text or "")


def _counts(questions: list, docs: list) -> dict:
    return {
        "documents": len(docs),
        "questions": len(questions),
        "visible": sum(1 for q in questions if not q.get("hidden")),
        "resolved": sum(1 for q in questions if q.get("resolved")),
        "open": sum(1 for q in questions if not q.get("resolved") and not q.get("hidden")),
    }


_ROOT_LINK = re.compile(r'(href)="/(?!/)([^"]*)"')


def rewrite_links(html: str, project: str, base: str | None = None) -> str:
    """`href="/x/#y"` -> `href="/sites/<project>/x#y"`: the compiler writes links from
    a site root; here the root is site_root(project). External and
    protocol-relative links are untouched."""
    def fix(m):
        path = m.group(2)
        path = re.sub(r"/(?=#|$)", "", path)            # "questions/#q6" -> "questions#q6"
        root = base or site_root(project)
        return f'{m.group(1)}="{root}/{path}"' if path else f'{m.group(1)}="{root}"'
    return _ROOT_LINK.sub(fix, html or "")


# What a compiled fragment may hold: markdown-it's output, the compiler's question
# asides (core.js renderAside) and the `<i data-answer|data-figure>` marks editors write.
# Anything else is dropped; the element's text is kept. Never `style` or an `on*`.
_SAFE_TAGS = frozenset(
    "a abbr aside b blockquote br caption code col colgroup dd del details div dl dt em "
    "figcaption figure h1 h2 h3 h4 h5 h6 header hr i img ins kbd li mark ol p pre q s "
    "section small span strong sub summary sup table tbody td tfoot th thead tr u ul".split())
_VOID_TAGS = frozenset(("br", "col", "hr", "img"))
# Dropped WITH their content: their text is code, or a frame, or not text at all.
_DROP_TAGS = frozenset(
    "script style iframe frame frameset object embed template noscript noembed noframes "
    "textarea select title svg math xmp plaintext".split())
_SAFE_ATTRS = frozenset(
    "class id title alt width height colspan rowspan align start reversed rel target open "
    "href src".split())
_DATA_ATTR = re.compile(r"^data-(?!bs-)[a-z0-9][a-z0-9-]*$")
_SCHEME = re.compile(r"^([a-z][a-z0-9+.\-]*):")


def _safe_url(value: str, img: bool = False) -> bool:
    """A link may be relative, a fragment, http(s) or mailto; an image http(s) or
    relative. Browsers ignore whitespace and control characters inside a scheme."""
    probe = re.sub(r"[\x00-\x20\x7f]", "", value or "").lower()
    m = _SCHEME.match(probe)
    if not m:
        return True
    return m.group(1) in (("http", "https") if img else ("http", "https", "mailto"))


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.open, self.drop = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_TAGS:
            self.drop += 1
            return
        if self.drop or tag not in _SAFE_TAGS:
            return
        kept = []
        for name, value in attrs:
            value = "" if value is None else value
            if name not in _SAFE_ATTRS and not _DATA_ATTR.match(name):
                continue
            if name in ("href", "src") and not _safe_url(value, img=name == "src"):
                continue
            kept.append(f' {name}="{_html.escape(value, quote=True)}"')
        self.out.append(f"<{tag}{''.join(kept)}>")
        if tag not in _VOID_TAGS:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in _DROP_TAGS:
            self.drop = max(0, self.drop - 1)
            return
        # Only a tag this fragment opened is closed, so no fragment closes the page's own.
        if self.drop or tag not in self.open:
            return
        while self.open:
            t = self.open.pop()
            self.out.append(f"</{t}>")
            if t == tag:
                break

    def handle_data(self, data):
        if not self.drop:
            self.out.append(_html.escape(data, quote=False))

    def result(self) -> str:
        self.close()
        return "".join(self.out) + "".join(f"</{t}>" for t in reversed(self.open))


def sanitize_html(html: str) -> str:
    """The fragment with only allow-listed tags and attributes, safe link schemes and
    escaped text: an editor's `<script>`, `on*=` or `javascript:` never reaches a page."""
    p = _Sanitizer()
    p.feed(html or "")
    return p.result()


def preview_base(project: str, version_id: int) -> str:
    """Where a preview of one stored version lives, so its links stay inside it."""
    return f"{SITE_PREFIX}/{project}/preview/{int(version_id)}"


# Statuses (decisions 38-39). A document or page carries `status` in the compiled
# manifest only when it is not the default (sitebuild annotates it from the rows), so
# a site whose items are all public compiles to the bytes it always did.
MEMBERS, ARCHIVED, DRAFT = "members", "archived", "draft"


def project_access(person, project: str) -> dict:
    """What a person is on one project: Member, Manager, Project admin (the ladder of
    docs/ACCESS-MODEL-PLAN.md §4.2; a Databook admin is all three everywhere). Decided by
    modules/access, THE owner: a MEMBER works tasks and reads members-only content; a
    MANAGER reviews task work, edits and publishes the site and moderates it; a PROJECT
    ADMIN also manages its people and settings. No person (signed out) = none.
    Every door asks this: the site pages, the connector, Ask, reminders, comment
    moderation. The app's twin (WorkspaceProjects::member/manager/projectAdmin) answers
    the same cases: api/seed/project_access_cases.json, test_project_access.py,
    ProjectAccessTest."""
    if person is None:
        return {"member": False, "manager": False, "project_admin": False}
    a = _access().resolve(getattr(person, "grants", None) or [])
    return {"member": a.member(project), "manager": a.manager(project),
            "project_admin": a.project_admin(project)}


def member_projects(person) -> tuple:
    """project_access's `member` as a LIST, for a query that filters many rows at once:
    (every, slugs). every=True for a Databook admin (a member everywhere); otherwise the
    projects this person's grants make them a member of. No person = (False, []). The same
    modules/access answer: test_project_chats.py checks the two agree on every case of
    api/seed/project_access_cases.json."""
    if person is None:
        return (False, [])
    a = _access().resolve(getattr(person, "grants", None) or [])
    return (bool(a.admin), sorted(a.projects_at(1)))


def _access():
    """modules/access, by path (tests load this module on its own; conftest mocks `modules`)."""
    import importlib.util
    import sys
    mod = sys.modules.get("access_model")
    if mod is None or not hasattr(mod, "resolve"):
        path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "access.py")
        spec = importlib.util.spec_from_file_location("access_model", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["access_model"] = mod      # before exec: @dataclass looks its module up
        spec.loader.exec_module(mod)
    return mod


def publishes_on_save(model_or_config) -> bool:
    """Whether a save of this site goes live at once (D5): anything but `project.publishing:
    manual` does, so a site that never chose keeps working as it always has. One owner:
    sitewrite.publishes_on_save and sitebuild.publish read it here."""
    cfg = model_or_config.get("config", model_or_config) if isinstance(model_or_config, dict) else {}
    return ((cfg or {}).get("project") or {}).get("publishing") != "manual"


# Who may see an item, from most to fewest (D5: a change that lowers one HIDES content). An
# archived document or page still opens to everyone, with a banner.
_DOC_REACH = {"published": 2, "archived": 2, "members": 1, "draft": 0}
_PAGE_REACH = {"public": 2, "archived": 2, "members": 1, "draft": 0}


def _question_reach(q) -> int:
    if not isinstance(q, dict) or q.get("status") in ("draft", "hidden", "retired"):
        return 0
    return 2 if q.get("audience") == PUBLIC else 1


def narrows(before: dict, after: dict) -> bool:
    """Whether a change to a site's rows takes anything away from anyone who could see it: the
    site made private, an item removed, or an item's status or audience lowered (D5, review
    2026-11-23 finding 1). On a site that reviews before publishing such a change still goes
    live AT ONCE: hiding content must never wait for a Publish."""
    def read(m):
        return ((m.get("config") or {}).get("project") or {}).get("read", PUBLIC)
    if read(before) == PUBLIC and read(after) != PUBLIC:
        return True
    for key, reach in (("documents", lambda d: _DOC_REACH.get(d.get("status"), 0)),
                       ("pages", lambda p: _PAGE_REACH.get(p.get("status"), 0)),
                       ("questions", _question_reach)):
        now = {x.get("slug"): reach(x) for x in after.get(key) or [] if isinstance(x, dict)}
        for x in before.get(key) or []:
            if isinstance(x, dict) and reach(x) > now.get(x.get("slug"), 0):
                return True
    return False


VIEW_AS = ("member", "public")


def narrow_access(access: dict, as_) -> dict:
    """A manager's "View as" (design study 2026-11-21, D1): the same access with less in it.
    `member` drops the manager and project-admin powers; `public` drops everything. Any other
    value, or none, leaves it as it is. It can only ever turn a True into False."""
    if as_ == "public":
        return {"member": False, "manager": False, "project_admin": False}
    if as_ == "member":
        return {"member": bool(access.get("member")), "manager": False, "project_admin": False}
    return {"member": bool(access.get("member")), "manager": bool(access.get("manager")),
            "project_admin": bool(access.get("project_admin"))}


def _hidden_docs(manifest: dict, member: bool) -> set:
    return {d.get("slug") for d in manifest.get("docs") or []
            if d.get("status") == MEMBERS and not member}


# E1 (design study 2026-11-21): a line `{{artifact:<slug>}}` in a document, naming one of the
# site's artifact pages, shows that artifact there. The pinned compiler passes the line through
# as a paragraph of its own (traced on prod 2026-11-23: `<p>{{artifact:x}}</p>`), so nothing in
# it changes; the app draws the artifact in its place (ProjectSite::inlineArtifacts).
ARTIFACT_INLINE = re.compile(r"<p>\{\{artifact:([a-z0-9][a-z0-9\-]*)\}\}</p>\n?")


def inline_artifacts_for_viewer(html: str, visible: set) -> str:
    """Take out every inline artifact whose page this viewer may not open."""
    return ARTIFACT_INLINE.sub(lambda m: m.group(0) if m.group(1) in visible else "", html or "")


def inline_artifact_errors(manifest: dict, fragments: dict) -> list:
    """A document may place only one of the site's own ARTIFACT pages (a typo, a route page or
    a standalone page is refused at build time)."""
    arts = {a.get("slug") for a in (manifest.get("project") or {}).get("artifacts") or []
            if isinstance(a, dict) and isinstance(a.get("artifact"), dict)}
    errors = []
    for doc, html in sorted((fragments or {}).items()):
        for slug in ARTIFACT_INLINE.findall(html or ""):
            if slug not in arts:
                errors.append(f"document {doc!r} places {{{{artifact:{slug}}}}}, which is not one of the site's artifact pages")
    return errors


def _hidden_artifacts(manifest: dict, member: bool, manager: bool) -> list:
    out = []
    for a in (manifest.get("project") or {}).get("artifacts") or []:
        st = a.get("status") if isinstance(a, dict) else None
        if (st == MEMBERS and not member) or (st == DRAFT and not manager):
            out.append(a)
    return out


def lead_figure(manifest: dict, served: set) -> dict | None:
    """A project card's figure (/sites, 2026-11-04): the FIRST of the project's Home figures
    (`project.home_plan.figures`, ProjectSite::homePlan) that a document this reader is served
    marks (`<i data-figure>`, which the figures gate checked against the measurement when it
    was published). Never typed, never a figure from a members-only or draft document; None
    when the project plans no Home figures, so its card simply has none."""
    plan = ((manifest.get("project") or {}).get("home_plan") or {})
    planned = plan.get("figures") if isinstance(plan, dict) else None
    if not isinstance(planned, list):
        return None
    marked = {}
    for f in manifest.get("figures") or []:
        if isinstance(f, dict) and isinstance(f.get("key"), str) and f.get("doc") in served \
                and f.get("text") not in (None, "") and f["key"] not in marked:
            marked[f["key"]] = f
    for c in planned:
        m = marked.get(c.get("key")) if isinstance(c, dict) else None
        if m:
            return {"value": str(m["text"]), "suffix": str(c.get("suffix") or ""),
                    "label": str(c.get("label") or "")}
    return None


# The compiler's own marks (project-site/compile/src/core.js, "quotes" and "figures"): the
# manifest copies each one's verbatim text out of its document's fragment.
_QUOTE_MARK = re.compile(r'<i data-answer="([^"]+)"(?:\s+data-answer-excerpt)?[^>]*>([\s\S]*?)</i>')
_FIGURE_MARK = re.compile(r'<i data-figure="([^"]+)"[^>]*>([\s\S]*?)</i>')


def _marks_served(marks, served: dict, loaded: set, gone_docs: set, pattern, id_key: str) -> list:
    """Only the quotes/figures this viewer is served. Each carries verbatim text, so one in a
    members-only document, or in a members-only aside of a public one, is as members-only as
    the prose around it (Alix's review 2026-11-10, H2). A document whose fragment was loaded
    keeps a mark only if the mark is still in the HTML served; a caller that loads no
    fragments (the manifest-only views) gets the document-level rule alone."""
    present = {slug: {(m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip())
                      for m in pattern.finditer(html or "")} for slug, html in served.items()}
    out = []
    for m in marks or []:
        if not isinstance(m, dict) or m.get("doc") in gone_docs:
            continue
        if m.get("doc") in loaded and (m.get(id_key), m.get("text")) not in present.get(m.get("doc"), ()):
            continue
        out.append(dict(m))
    return out


def for_viewer(project: str, manifest: dict, fragments: dict, member: bool = False,
               base: str | None = None, manager: bool = False) -> dict:
    """What this viewer may see of a version: members-only questions removed from the
    fragments, the question list and the counts; members-only documents and pages
    removed whole (and draft pages, for anyone but a manager); links pointed inside the
    project; sample documents flagged. `restricted_routes` names the pages this viewer
    may not open, so the app can refuse a page it would otherwise render unframed."""
    # Copies: the stored manifest is never mutated (a cached row serves the next viewer).
    gone_docs = _hidden_docs(manifest, member)
    gone_arts = _hidden_artifacts(manifest, member, manager)
    questions = [dict(q) for q in manifest.get("questions") or []
                 if _visible(q, member) and q.get("doc") not in gone_docs]
    docs = [d for d in manifest.get("docs") or [] if d.get("slug") not in gone_docs]
    sample = sample_slugs(manifest)
    proj = dict(manifest.get("project") or {})
    if gone_arts:
        proj["artifacts"] = [a for a in proj.get("artifacts") or [] if a not in gone_arts]
    if not manager and proj.get("artifacts"):
        # D2: an artifact page names the saved artifact it copies only for the site's managers
        # (Update page, Make a copy); readers, manifest.json and llms.txt never learn whose
        # artifact it was (review 2026-11-23, finding 8).
        proj["artifacts"] = [{**a, "artifact": {k: v for k, v in a["artifact"].items() if k != "artifact_id"}}
                             if isinstance(a, dict) and isinstance(a.get("artifact"), dict) else a
                             for a in proj.get("artifacts") or []]
    served = {}
    for slug, html in (fragments or {}).items():
        if slug in gone_docs:
            continue
        served[slug] = html if member else strip_members_html(html)
    out_manifest = {**manifest, "project": proj, "questions": questions, "counts": _counts(questions, docs),
                    "docs": [{**d, "sample": d.get("slug") in sample} for d in docs],
                    "quotes": _marks_served(manifest.get("quotes"), served, set(fragments or {}), gone_docs,
                                             _QUOTE_MARK, "slug"),
                    "figures": _marks_served(manifest.get("figures"), served, set(fragments or {}), gone_docs,
                                              _FIGURE_MARK, "key")}
    # E1: an artifact placed inside a document shows only where its page would: a viewer who may
    # not open the page (members-only, draft) gets the document without it.
    visible_arts = {a.get("slug") for a in proj.get("artifacts") or []
                    if isinstance(a, dict) and isinstance(a.get("artifact"), dict)}
    out_fragments = {slug: sanitize_html(rewrite_links(inline_artifacts_for_viewer(html, visible_arts), project, base))
                     for slug, html in served.items()}
    for q in questions:
        for k in ("body", "why"):
            if q.get(k):
                q[k] = sanitize_html(rewrite_links(q[k], project, base))
    return {"manifest": out_manifest, "fragments": out_fragments,
            "noindex": noindex(manifest), "sample": sorted(sample),
            "viewer": {"member": member, "manager": manager},
            "restricted_routes": sorted(a.get("route") for a in gone_arts if a.get("route"))}


def comments_for_viewer(comments: dict, viewer_manifest: dict) -> dict:
    """Only the comments on things this viewer can see: an answer to a question in a
    members-only document is as members-only as the document."""
    qs = {q.get("slug") or str(q.get("id") or "").split(":", 1)[-1] for q in viewer_manifest.get("questions") or []}
    docs = {d.get("slug") for d in viewer_manifest.get("docs") or []}
    arts = {a.get("slug") for a in (viewer_manifest.get("project") or {}).get("artifacts") or [] if isinstance(a, dict)}
    c = comments or {}
    return {"questions": {k: v for k, v in (c.get("questions") or {}).items() if k in qs},
            "documents": {k: v for k, v in (c.get("documents") or {}).items() if k in docs},
            "artifacts": {k: v for k, v in (c.get("artifacts") or {}).items() if k in arts}}


def version_summary(row) -> dict | None:
    """One stored version, as the Workspace's project page shows it."""
    if row is None:
        return None
    out = {"id": row["id"], "sha256": row["sha256"], "git_commit": row["git_commit"],
           "stored_at": str(row["stored_at"]) if row["stored_at"] is not None else None}
    if "published_at" in row.keys():
        out["published_at"] = str(row["published_at"]) if row["published_at"] is not None else None
    return out
