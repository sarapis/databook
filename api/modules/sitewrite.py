"""Editing a project site's content (PROJECT-SITES-PLAN decisions 37-40, step 3).

The Workspace's management pages call the api, which calls this. Every change is
one item: a document, a question or a page. It is written with a revision row,
and the site is rebuilt from the rows in the same transaction (sitebuild.publish).
A change the compiler refuses is rolled back with the compiler's own message, so a
save can never leave the live site and the rows disagreeing.

The rules that are not the compiler's, decided here:
  - a question is numbered once, at creation: the highest number the project ever
    used, plus one (retired numbers included, so none is reused);
  - only a DRAFT question may be unplaced: the compiler renders a question only
    beside the passage it sits in, so an open, resolved or hidden one needs a place;
  - a question is placed by its document and section: its {{question:<slug>}} line
    goes at the end of that section;
  - only a document that was never published may be deleted (it is still a draft
    and none of its revisions was published); anything else is archived, so its
    address keeps working;
  - About (`start`) and Get involved are edited, never created, renamed or deleted.

Pure functions take and return the model (sitecontent); the async ones touch the
database.
"""
import copy
import json
import re
from datetime import date

try:
    from modules import projectsites as ps
    from modules import sitecontent as sc
except ImportError:                                     # pragma: no cover
    import projectsites as ps
    import sitecontent as sc

DOC_SLUG = re.compile(r"^((decisions|updates)/\d{4}-\d{2}-\d{2}-)?[a-z0-9][a-z0-9-]{0,62}$")
# The dated kinds: each lives in its own folder, named by its date (a post is an `update`).
DATED = {"decision": "decisions", "update": "updates"}
FIXED = {"start": "about", "get-involved": "get-involved"}
QUESTION_EDITABLE = ("body_md", "why_md", "audience", "to", "group", "asked", "see", "resolved", "status")
DOC_EDITABLE = ("title", "status", "body_md", "nav", "date")
# What a RESTORE brings back: the content, never the status. Publishing, archiving or
# hiding is its own deliberate change, so restoring an early draft's text must not
# quietly take a published document back to draft.
DOC_RESTORED = ("title", "body_md", "nav", "date")
QUESTION_RESTORED = ("body_md", "why_md", "audience", "to", "group", "asked", "see")
ADDRESSEE_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


class Refused(ValueError):
    """A change this module will not make; the message is for the editor."""


def addressed_to(model, value):
    """Who a question waits on, as the row stores it ("a, b") or None for no one in
    particular. Takes a list or the written form; every name must be one of the
    project's declared addressees (the compiler refuses any other, v1.10.0)."""
    if value is None:
        return None
    names = value if isinstance(value, list) else re.split(r"[\s,]+", str(value))
    names = [n for n in (str(x).strip() for x in names) if n]
    if not names:
        return None
    declared = (model["config"].get("addressees") or {})
    unknown = [n for n in names if n not in declared]
    if unknown:
        raise Refused(f"no addressee {', '.join(unknown)}: the project's are "
                      f"{', '.join(sorted(declared)) or 'none yet'}")
    if len(set(names)) != len(names):
        raise Refused("an addressee is named twice")
    return ", ".join(names)


def set_addressees(model, addressees):
    """Replace the project's declared addressees: [{key, name, describes?}], in order.
    One still named by a live or draft question cannot be removed."""
    out = {}
    for a in addressees or []:
        key = str(a.get("key") or "").strip()
        name = str(a.get("name") or "").strip()
        if not ADDRESSEE_KEY.match(key):
            raise Refused("an addressee's key is lowercase letters, digits and hyphens")
        if key in out:
            raise Refused(f"the addressee {key} is listed twice")
        if not name:
            raise Refused(f"the addressee {key} needs a name")
        out[key] = {"name": name, **({"describes": d} if (d := str(a.get("describes") or "").strip()) else {})}
    used = {n for q in model["questions"] if q.get("status") != "retired"
            for n in re.split(r"[\s,]+", q.get("to") or "") if n}
    gone = sorted(used - set(out))
    if gone:
        raise Refused(f"questions still wait on {', '.join(gone)}: change those questions first")
    if out:
        model["config"]["addressees"] = out
    else:
        model["config"].pop("addressees", None)
    return out


class Conflict(Refused):
    """Someone else saved the item since the editor opened it."""


# --- pure rules -------------------------------------------------------------------

# The section helpers live in sitecontent (the export's reader needs them too).
# Thin wrappers, resolved at call time (tests swap in the real sitecontent after import).
def sections(body):
    return sc.sections(body)


def placeholders(body):
    return sc.placeholders(body)


def remove_placeholder(body, slug):
    return sc.remove_placeholder(body, slug)


def section_of(body, slug):
    return sc.section_of(body, slug)


def insert_placeholder(body, slug, anchor):
    try:
        return sc.insert_placeholder(body, slug, anchor)
    except ValueError as e:
        raise Refused(str(e))


def keep_placements(old_body, current_body):
    """An earlier revision's text, with the questions placed in the document NOW kept:
    each goes back in its current section, or at the end when the old text lacks that
    section. Restoring wording must not unplace a question added since."""
    body = old_body
    have = set(placeholders(body))
    anchors = {h[0] for h in sections(body)}
    for slug in placeholders(current_body):
        if slug in have:
            continue
        sec = section_of(current_body, slug)
        if sec and sec in anchors:
            body = insert_placeholder(body, slug, sec)
        else:
            body = body.rstrip("\n") + "\n\n" + sc.PLACEHOLDER % slug + "\n"
    return body


def _doc(model, slug):
    return next((d for d in model["documents"] if d["slug"] == slug), None)


def _question(model, slug):
    return next((q for q in model["questions"] if q["slug"] == slug), None)


def _check_bodies(model):
    """Every placeholder names a known, non-retired question, and each appears once."""
    seen = {}
    known = {q["slug"]: q for q in model["questions"] if q["status"] != "retired"}
    for d in model["documents"]:
        for slug in placeholders(d["body_md"]):
            if slug not in known:
                raise Refused(f"{d['slug']} places a question that does not exist: {slug}")
            if slug in seen:
                raise Refused(f"question {slug} is placed twice ({seen[slug]} and {d['slug']})")
            seen[slug] = d["slug"]
    for q in known.values():
        if q["status"] != "draft" and q["slug"] not in seen:
            raise Refused(f"question {q['slug']} is {q['status']} but not placed in any document: "
                          "only a draft may be unplaced")
        if q["status"] != "draft" and q["slug"] in seen and \
                next(d for d in model["documents"] if d["slug"] == seen[q["slug"]])["status"] == "draft":
            raise Refused(f"question {q['slug']} is {q['status']} but sits in a draft document, which is not "
                          "on the site: publish the document first, or keep the question a draft")


def _reserved(model):
    """The names a document or page may not take: the site's own pages."""
    return ps.RESERVED


def new_document(model, slug, title, kind="document", body_md="", status="draft", today=None):
    if kind not in ("document", "decision", "update"):
        raise Refused("a new document is a page, a decision or a post")
    today = today or date.today().isoformat()
    folder = DATED.get(kind)
    if folder and not slug.startswith(folder + "/"):
        slug = f"{folder}/{today}-{slug}"
    if not DOC_SLUG.match(slug or ""):
        raise Refused("a document's address is lowercase letters, digits and hyphens")
    if (slug.split("/", 1)[0] if "/" in slug else None) not in (None, folder):
        raise Refused(f"the address {slug} is taken")
    # A dated document lives in its folder (decisions/ is the compiler's own); any other
    # document's first segment must not shadow a site page or one of the project's pages.
    top = slug.split("/", 1)[0]
    shadows = not folder and (top in _reserved(model) or any(p["slug"] == top for p in model["pages"]))
    if shadows or slug in FIXED or _doc(model, slug):
        raise Refused(f"the address {slug} is taken")
    if status not in sc.DOC_STATUSES:
        raise Refused(f"unknown status {status}")
    if not (title or "").strip():
        raise Refused("a document needs a title")
    same = [d.get("nav") or 0 for d in model["documents"] if d["kind"] == kind]
    doc = {"slug": slug, "path": slug + ".md", "kind": kind, "title": title.strip(), "status": status,
           "type": kind if folder else None,
           "date": today if folder else None, "date_quoted": True,
           "nav": (max(same) + 10) if same else ({"decision": 2000, "update": 3000}.get(kind, 10)),
           "partial": False, "front_keys": None, "extra_front": {}, "has_front": True,
           "position": max([d["position"] for d in model["documents"]] or [0]) + 1,
           "body_md": body_md if body_md.endswith("\n") or not body_md else body_md + "\n"}
    model["documents"].append(doc)
    _check_bodies(model)
    return doc


def update_document(model, slug, changes):
    doc = _doc(model, slug)
    if doc is None:
        raise Refused(f"no document {slug}")
    bad = set(changes) - set(DOC_EDITABLE)
    if bad:
        raise Refused(f"these cannot be changed here: {sorted(bad)}")
    if slug in FIXED and changes.get("status") not in (None, "published"):
        raise Refused(f"{FIXED[slug]} is always published")
    if "status" in changes and changes["status"] not in sc.DOC_STATUSES:
        raise Refused(f"unknown status {changes['status']}")
    if "title" in changes and not (changes["title"] or "").strip():
        raise Refused("a document needs a title")
    for k, v in changes.items():
        doc[k] = v.strip() if k == "title" else v
    if doc["status"] == "draft":
        # A draft is not compiled, so its questions must not be live either.
        for q in model["questions"]:
            if q.get("doc_slug") == slug and q["status"] not in ("draft", "retired") \
                    and q["slug"] in placeholders(doc["body_md"]):
                raise Refused(f"question {q['slug']} is live in this document: make it a draft "
                              "or move it before making the document a draft")
    for qs in placeholders(doc["body_md"]):
        q = _question(model, qs)
        if q is not None:
            q["doc_slug"] = slug
    _check_bodies(model)
    return doc


def new_question(model, fields):
    slug = fields.get("slug") or ""
    if not ps.SLUG_RE.match(slug):
        raise Refused("a question's key is lowercase letters, digits and hyphens")
    if _question(model, slug):
        raise Refused(f"the key {slug} is taken (a retired question keeps its key)")
    status = fields.get("status") or "draft"
    if status not in ("draft", "open"):
        raise Refused("a new question is a draft or open")
    audiences = set((model["config"].get("audiences") or {}).keys())
    if fields.get("audience") not in audiences:
        raise Refused(f"audience must be one of {sorted(audiences)}")
    rounds = set((model["config"].get("asked_rounds") or {}).keys())
    asked = fields.get("asked") or (sorted(rounds)[-1] if rounds else None)
    if asked not in rounds:
        raise Refused(f"asked round must be one of {sorted(rounds)}")
    if not (fields.get("body_md") or "").strip():
        raise Refused("a question needs its text")
    q = {"slug": slug, "number": max([x["number"] for x in model["questions"]] or [0]) + 1,
         "status": status, "doc_slug": None, "audience": fields["audience"],
         "to": addressed_to(model, fields.get("to")),
         "group": fields.get("group") or "general", "asked": asked, "see": fields.get("see") or None,
         "resolved": None, "hidden": False, "margin": True,
         "body_md": fields["body_md"].strip(), "why_md": (fields.get("why_md") or "").strip() or None}
    model["questions"].append(q)
    if fields.get("doc_slug"):
        place_question(model, slug, fields["doc_slug"], fields.get("section"))
    _check_bodies(model)
    return q


def place_question(model, slug, doc_slug, section):
    """Move a question's line to the end of `section` in `doc_slug`; None unplaces it."""
    q = _question(model, slug)
    if q is None or q["status"] == "retired":
        raise Refused(f"no question {slug}")
    for d in model["documents"]:
        if slug in placeholders(d["body_md"]):
            d["body_md"] = remove_placeholder(d["body_md"], slug)
    if doc_slug is None:
        q["doc_slug"] = None
        return q
    doc = _doc(model, doc_slug)
    if doc is None:
        raise Refused(f"no document {doc_slug}")
    if not section:
        raise Refused("choose the section the question sits in")
    doc["body_md"] = insert_placeholder(doc["body_md"], slug, section)
    q["doc_slug"] = doc_slug
    return q


def update_question(model, slug, changes):
    q = _question(model, slug)
    if q is None or q["status"] == "retired":
        raise Refused(f"no question {slug}")
    place = changes.pop("place", None)
    bad = set(changes) - set(QUESTION_EDITABLE)
    if bad:
        raise Refused(f"these cannot be changed here: {sorted(bad)}")
    if "status" in changes and changes["status"] not in ("draft", "open", "resolved", "hidden"):
        raise Refused("a question is draft, open, resolved or hidden (retire it to remove it)")
    if "audience" in changes and changes["audience"] not in (model["config"].get("audiences") or {}):
        raise Refused("unknown audience")
    if "to" in changes:
        changes["to"] = addressed_to(model, changes["to"])
    for k, v in changes.items():
        q[k] = v
    if place is not None:
        place_question(model, slug, place.get("doc_slug"), place.get("section"))
    q["hidden"] = q["status"] == "hidden"
    if q["status"] == "resolved" and not q.get("resolved"):
        doc = _doc(model, q.get("doc_slug")) if q.get("doc_slug") else None
        sec = section_of(doc["body_md"], slug) if doc else None
        if not sec:
            raise Refused("a resolved question names the passage that answers it")
        q["resolved"] = "#" + sec
    if q["status"] in ("open", "hidden"):
        q["resolved"] = changes.get("resolved") if q["status"] == "hidden" else None
    _check_bodies(model)
    return q


def retire_question(model, slug):
    """Remove a question for good; its number stays taken."""
    q = _question(model, slug)
    if q is None or q["status"] == "retired":
        raise Refused(f"no question {slug}")
    place_question(model, slug, None, None)
    for k in ("doc_slug", "audience", "to", "group", "asked", "see", "resolved", "body_md", "why_md"):
        q[k] = None
    q["status"] = "retired"
    return q


def put_file_page(model, slug, title, sha, name, size, status=None):
    """Add a standalone page (decision 49), or give an existing one a new file. A page
    that is a Databook route cannot become a file page."""
    if not ps.SLUG_RE.match(slug or ""):
        raise Refused("a page's address is lowercase letters, digits and hyphens")
    p = next((x for x in model["pages"] if x["slug"] == slug), None)
    meta = {"sha256": sha, "name": str(name or "page.html")[:120], "size": int(size)}
    if p is not None:
        if not p.get("file"):
            raise Refused(f"/{slug} is {'an artifact page' if p.get('artifact') else 'a Databook page'}, not a standalone one")
        p["file"] = meta
        if title and title.strip():
            p["title"] = title.strip()
        if status is not None:
            if status not in sc.PAGE_STATUSES:
                raise Refused(f"unknown status {status}")
            p["status"] = status
        return p
    if not (title or "").strip():
        raise Refused("a page needs a title")
    if any(d["slug"] == slug or d["slug"].split("/", 1)[0] == slug for d in model["documents"]) or slug in _reserved(model):
        raise Refused(f"/{slug} is already taken by a document or one of the site's own pages")
    p = {"slug": slug, "title": title.strip(), "route": None, "file": meta,
         "status": status if status in sc.PAGE_STATUSES else "draft",
         "position": max([x["position"] for x in model["pages"]] or [-1]) + 1}
    model["pages"].append(p)
    return p


# Which statuses an artifact page may have (design study 2026-11-21, D2): a copy of an
# artifact that holds this project's members-only material is never public on a public
# site. projectsites.artifact_errors refuses the same at build time, whatever the path.
RESTRICTED_PAGE_STATUSES = ("members", "draft")


def put_artifact_page(model, slug, title, meta, status=None, private_site=False):
    """Add a saved chat artifact's copy as a page, or point an existing artifact page at a
    newer copy (D2, D3). It starts as a DRAFT. `meta`: {sha256, kind, artifact_id, version,
    restricted}. A page that is a route or a file cannot become an artifact page."""
    if not ps.SLUG_RE.match(slug or ""):
        raise Refused("a page's address is lowercase letters, digits and hyphens")
    if status is not None and status not in sc.PAGE_STATUSES:
        raise Refused(f"unknown status {status}")
    allowed = sc.PAGE_STATUSES if (private_site or not meta.get("restricted")) else RESTRICTED_PAGE_STATUSES
    p = next((x for x in model["pages"] if x["slug"] == slug), None)
    if p is not None:
        if not p.get("artifact"):
            raise Refused(f"/{slug} is {'a standalone page' if p.get('file') else 'a Databook page'}, not an artifact page")
        p["artifact"] = dict(meta)
        if title and title.strip():
            p["title"] = title.strip()
        if status is not None:
            p["status"] = status
        if p["status"] not in allowed:
            raise Refused("this artifact holds the project's members-only material: its page can only be "
                          "members-only or a draft on a public site")
        return p
    if not (title or "").strip():
        raise Refused("a page needs a title")
    if any(d["slug"] == slug or d["slug"].split("/", 1)[0] == slug for d in model["documents"]) or slug in _reserved(model):
        raise Refused(f"/{slug} is already taken by a document or one of the site's own pages")
    p = {"slug": slug, "title": title.strip()[:200], "route": None, "artifact": dict(meta),
         "status": status if status in allowed else "draft",
         "position": max([x["position"] for x in model["pages"]] or [-1]) + 1}
    model["pages"].append(p)
    return p


# An app route NAME as Laravel spells it: the app names some routes in camelCase
# (titlesCompare, jobsExams), so case is allowed; the app skips a name it lacks.
ROUTE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.\-]{1,120}$")


def put_route_page(model, slug, title, route, after=None, status="public"):
    """Add a Databook page (an app ROUTE NAME) to a site's menu, placed after the page
    `after` (last when None), every later page moved down one. Refuses a slug that is
    taken and a route another page already lists; the compiler and projectsites.validate
    judge the rest at build time. Returns the new page."""
    if not ps.SLUG_RE.match(slug or ""):
        raise Refused("a page's address is lowercase letters, digits and hyphens")
    if not ROUTE_NAME.match(route or ""):
        raise Refused("a Databook page is named by its route name")
    if not (title or "").strip():
        raise Refused("a page needs a title")
    # One of the site's own documents in the menu (projectsites.DOCUMENT_ROUTE): the slug
    # IS the document's, and the route repeats for each document listed.
    doc_page = route == ps.DOCUMENT_ROUTE
    if doc_page and not any(d["slug"] == slug and d.get("kind") == "document" for d in model["documents"]):
        raise Refused(f"there is no document /{slug} to put in the menu")
    if any(x["slug"] == slug for x in model["pages"]) or slug in _reserved(model) or (not doc_page and
            any(d["slug"] == slug or d["slug"].split("/", 1)[0] == slug for d in model["documents"])):
        raise Refused(f"/{slug} is already taken")
    if not doc_page and any(x.get("route") == route for x in model["pages"]):
        raise Refused(f"{route} is already in the menu")
    pages = sorted(model["pages"], key=lambda x: x["position"])
    at = len(pages)
    if after is not None:
        i = next((n for n, x in enumerate(pages) if x["slug"] == after), None)
        if i is None:
            raise Refused(f"no page {after}")
        at = i + 1
    p = {"slug": slug, "title": title.strip(), "route": route, "status": status if status in sc.PAGE_STATUSES
         else "public", "position": at}
    pages.insert(at, p)
    for n, x in enumerate(pages):
        x["position"] = n
    model["pages"] = pages
    return p


def update_page(model, slug, changes):
    p = next((x for x in model["pages"] if x["slug"] == slug), None)
    if p is None:
        raise Refused(f"no page {slug}")
    bad = set(changes) - {"status", "title", "position"}
    if bad:
        raise Refused(f"these cannot be changed here: {sorted(bad)}")
    if "status" in changes and changes["status"] not in sc.PAGE_STATUSES:
        raise Refused(f"unknown status {changes['status']}")
    if "title" in changes and not (changes["title"] or "").strip():
        raise Refused("a page needs a title")
    if "position" in changes:
        others = [x for x in sorted(model["pages"], key=lambda x: x["position"]) if x is not p]
        others.insert(max(0, min(int(changes.pop("position")), len(others))), p)
        for i, x in enumerate(others):
            x["position"] = i
    for k, v in changes.items():
        p[k] = v.strip() if k == "title" else v
    return p


# --- the database -----------------------------------------------------------------

def _j(v):
    return json.dumps(v, default=str, ensure_ascii=False)


async def check_unchanged(conn, table, project, slug, if_updated_at):
    """Optimistic concurrency: refuse a save made against a copy someone else changed."""
    if not if_updated_at:
        return
    at = await conn.fetchval(f"SELECT updated_at::text FROM {table} WHERE project = $1 AND slug = $2",
                             project, slug)
    if at is not None and at != str(if_updated_at):
        raise Conflict("someone else saved this since you opened it; reload to see their change")


async def write_document(conn, project, d, by, reason):
    front = {k: d.get(k) for k in sc._DOC_FRONT}
    await conn.execute(
        "INSERT INTO project_site_document (project, slug, path, kind, status, title, front, body_md, position, updated_by) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7::json,$8,$9,$10) ON CONFLICT (project, slug) DO UPDATE SET "
        "path = EXCLUDED.path, kind = EXCLUDED.kind, status = EXCLUDED.status, title = EXCLUDED.title, "
        "front = EXCLUDED.front, body_md = EXCLUDED.body_md, position = EXCLUDED.position, "
        "updated_at = now(), updated_by = EXCLUDED.updated_by",
        project, d["slug"], d["path"], d["kind"], d["status"], d.get("title"), _j(front), d["body_md"],
        d["position"], by)
    await _revision(conn, project, "document", d["slug"], d, by, reason)


async def delete_document(conn, project, slug, by):
    published = await conn.fetchval(
        "SELECT count(*) FROM project_site_revision WHERE project = $1 AND kind = 'document' AND key = $2 "
        "AND (snapshot ->> 'status') <> 'draft'", project, slug)
    if published:
        raise Refused("this document has been published; archive it instead, so its address keeps working")
    await conn.execute("DELETE FROM project_site_document WHERE project = $1 AND slug = $2", project, slug)
    await _revision(conn, project, "document", slug, {"slug": slug, "deleted": True}, by, "deleted (a draft)")


async def write_question(conn, project, q, by, reason):
    form = {k: q.get(k) for k in sc._Q_FORM if q.get(k) is not None}
    await conn.execute(
        "INSERT INTO project_site_question (project, slug, number, status, doc_slug, audience, grp, asked, see, "
        "resolved, margin, body_md, why_md, form, updated_by, addressed_to) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14::json,$15,$16) ON CONFLICT (project, slug) DO UPDATE SET "
        "status = EXCLUDED.status, doc_slug = EXCLUDED.doc_slug, audience = EXCLUDED.audience, "
        "addressed_to = EXCLUDED.addressed_to, grp = EXCLUDED.grp, "
        "asked = EXCLUDED.asked, see = EXCLUDED.see, resolved = EXCLUDED.resolved, margin = EXCLUDED.margin, "
        "body_md = EXCLUDED.body_md, why_md = EXCLUDED.why_md, form = EXCLUDED.form, "
        "updated_at = now(), updated_by = EXCLUDED.updated_by",
        project, q["slug"], q["number"], q["status"], q.get("doc_slug"), q.get("audience"), q.get("group"),
        q.get("asked"), q.get("see"), q.get("resolved"), q.get("margin", True), q.get("body_md"),
        q.get("why_md"), _j(form), by, q.get("to"))
    await _revision(conn, project, "question", q["slug"], q, by, reason)


async def write_config(conn, project, config, by, reason):
    """The project's config (site.config.yml as rows hold it), with a revision."""
    await conn.execute(
        "UPDATE project_site_content SET config = $2::json, updated_at = now(), updated_by = $3 "
        "WHERE project = $1", project, _j(config), by)
    await _revision(conn, project, "content", project, config, by, reason)


def set_menu(model, wanted):
    """Set a site's whole menu at once (site_menu.py): `wanted` is the new menu in order,
    each {slug, title, route}, or {slug, title} for a standalone page it already has
    (decision 49: its file is kept). A page already in the menu keeps its status; a new one
    is public. Every entry passes put_route_page's rules (a document page names a real
    document; a route is listed once; no reserved or taken address). Returns the slugs it
    removes. The model's pages are replaced only if every entry passes."""
    if not isinstance(wanted, list) or not wanted:
        raise Refused("a menu is a non-empty list")
    old = {p["slug"]: p for p in model["pages"]}
    trial = {**model, "pages": []}
    for n, w in enumerate(wanted):
        if not isinstance(w, dict) or not isinstance(w.get("slug"), str):
            raise Refused(f"menu entry {n} needs a slug")
        slug, title = w["slug"], (w.get("title") or (old.get(w["slug"]) or {}).get("title") or "")
        prev = old.get(slug)
        if w.get("route") is None:
            if not (prev and prev.get("file")):
                raise Refused(f"{slug}: a page without a route must be a standalone page the site already has")
            if not title.strip():
                raise Refused(f"{slug}: a page needs a title")
            trial["pages"].append({**prev, "title": title.strip(), "position": n})
            continue
        p = put_route_page(trial, slug, title, w["route"])
        if prev:
            p["status"] = prev["status"]
    removed = [s for s in old if s not in {p["slug"] for p in trial["pages"]}]
    model["pages"] = trial["pages"]
    return removed


# A question's text an edits file may change (its other fields go through the Workspace).
QUESTION_TEXT = ("body_md", "why_md")


def _replace_once(text, pairs, where):
    for n, pair in enumerate(pairs):
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair) and pair[0]):
            raise Refused(f"{where}: edit {n} is [\"old\", \"new\"]")
        hits = text.count(pair[0])
        if hits != 1:
            raise Refused(f"{where}: edit {n} matches {hits} times (it must match once): {pair[0][:80]!r}")
        text = text.replace(pair[0], pair[1])
    return text


def edited_questions(spec):
    """The slugs of the questions an edits file changes or adds."""
    if not isinstance(spec, dict):
        return []
    added = [q.get("slug") for q in (spec.get("new_questions") or []) if isinstance(q, dict)]
    return sorted(set(spec.get("questions") or {}) | {s for s in added if isinstance(s, str)})


# What an edits file's new document may set (the rest is new_document's): Help's pages, 2026-11-24.
NEW_DOC_KEYS = {"slug", "title", "status", "body_md", "nav"}
# A new question: new_question's fields, placed by document and section.
NEW_QUESTION_KEYS = {"slug", "status", "audience", "to", "group", "asked", "see", "body_md", "why_md",
                     "doc_slug", "section"}


def apply_edits(model, spec):
    """site_edits.py's file ({"documents": {slug: [[old, new], ...]}, "questions": {slug: {"body_md" |
    "why_md": [[old, new], ...]}}, "project": {key: value}, "new_documents": [{slug, title, status,
    body_md, nav?}], "new_questions": [{slug, audience, body_md, doc_slug, section, ...}]}) applied to
    the model. The edits applied to `model` in place; returns the slugs of the documents changed or
    added (edited_questions(spec) names the questions). Raises Refused (nothing applied) when any edit
    does not match exactly once, or a new document or question breaks new_document's or new_question's
    rules. New documents are added first, so the same file may place a new question in one."""
    if not isinstance(spec, dict):
        raise Refused("the edits file is a JSON object")
    trial = copy.deepcopy(model)
    changed = _apply_edits(trial, spec)
    model.clear()
    model.update(trial)
    return changed


def _new_documents(model, spec):
    added = []
    for n, d in enumerate(spec.get("new_documents") or []):
        if not isinstance(d, dict) or set(d) - NEW_DOC_KEYS or not d.get("status"):
            raise Refused(f"new document {n}: {{slug, title, status, body_md, nav?}} (status is required)")
        doc = new_document(model, str(d.get("slug") or ""), str(d.get("title") or ""),
                           body_md=str(d.get("body_md") or ""), status=d["status"])
        if d.get("nav") is not None:
            if not isinstance(d["nav"], int):
                raise Refused(f"new document {doc['slug']}: nav is a whole number")
            doc["nav"] = d["nav"]
        added.append(doc["slug"])
    return added


def _new_questions(model, spec):
    for n, q in enumerate(spec.get("new_questions") or []):
        if not isinstance(q, dict) or set(q) - NEW_QUESTION_KEYS:
            raise Refused(f"new question {n}: only {', '.join(sorted(NEW_QUESTION_KEYS))}")
        if not q.get("doc_slug") or not q.get("section"):
            raise Refused(f"new question {n}: name its document and section (doc_slug, section)")
        try:
            new_question(model, q)
        except ValueError as e:                     # insert_placeholder: no such section
            raise Refused(f"new question {q.get('slug')}: {e}")


def _apply_edits(model, spec):
    if not isinstance(spec.get("new_documents") or [], list) or not isinstance(spec.get("new_questions") or [], list):
        raise Refused("new_documents and new_questions are lists")
    added = _new_documents(model, spec)
    q_changes = {}
    q_spec = spec.get("questions") or {}
    if not isinstance(q_spec, dict):
        raise Refused("questions is an object of slugs to text edits")
    for slug, fields in q_spec.items():
        q = _question(model, slug)
        if q is None or q.get("status") == "retired":
            raise Refused(f"no question {slug}")
        if not isinstance(fields, dict) or not fields or set(fields) - set(QUESTION_TEXT):
            raise Refused(f"question {slug}: edits name only {', '.join(QUESTION_TEXT)}")
        q_changes[slug] = {f: _replace_once(q.get(f) or "", pairs, f"question {slug} {f}")
                           for f, pairs in fields.items()}
    bodies = {}
    for slug, pairs in (spec.get("documents") or {}).items():
        doc = next((d for d in model["documents"] if d["slug"] == slug), None)
        if doc is None:
            raise Refused(f"no document {slug}")
        bodies[slug] = _replace_once(doc["body_md"], pairs, slug)
    proj_changes = spec.get("project") or {}
    if not isinstance(proj_changes, dict):
        raise Refused("project is an object of keys to set")
    for slug, body in bodies.items():
        update_document(model, slug, {"body_md": body})
    for slug, changes in q_changes.items():
        update_question(model, slug, changes)
    if proj_changes:
        proj = dict(model["config"].get("project") or {})
        for k, v in proj_changes.items():
            if v is None:
                proj.pop(k, None)
            else:
                proj[k] = v
        model["config"] = {**model["config"], "project": proj}
    _new_questions(model, spec)
    return sorted(set(bodies) | set(added) | {q["doc_slug"] for q in spec.get("new_questions") or []})


# The site's tools a topic may list (app ProjectSite::TOOLS; test_site_standalone_pages pins the two).
SECTION_TOOLS = ("about", "news", "activity", "questions", "tasks", "get-involved", "updates")


def check_sections(sections, model):
    """The topics as written, or Refused: each has a slug, a title and pages this menu lists
    (or a tool); a topic's slug is unique. The frame skips what it can't place, never a 500,
    but a file that names a page the menu lacks is a mistake to stop here."""
    if not isinstance(sections, list):
        raise Refused("sections is a list")
    slugs = {p["slug"] for p in model["pages"]}
    out, seen = [], set()
    for n, sec in enumerate(sections):
        if not isinstance(sec, dict) or not str(sec.get("title") or "").strip() or not str(sec.get("slug") or "").strip():
            raise Refused(f"section {n} needs a slug and a title")
        if sec["slug"] in seen:
            raise Refused(f"section {sec['slug']} is listed twice")
        seen.add(sec["slug"])
        pages = sec.get("pages")
        if not isinstance(pages, list) or not pages:
            raise Refused(f"section {sec['slug']} lists no pages")
        bad = [x for x in pages if x not in slugs and x not in SECTION_TOOLS]
        if bad:
            raise Refused(f"section {sec['slug']} names pages the menu doesn't list: {', '.join(map(str, bad))}")
        out.append({"slug": sec["slug"].strip(), "title": sec["title"].strip(), "pages": list(pages)})
    return out


SETTINGS = ("name", "tagline", "home", "tools", "updates", "publishing")
# How saves reach the site (design study 2026-11-21, D5; owner decision 4): "on-save" (the
# default: every save is live at once) or "manual" (a save is stored and built, the figures
# gate included, but not live until a manager publishes: "review before publishing").
PUBLISHING = ("on-save", "manual")


def publishes_on_save(model_or_config) -> bool:
    """projectsites.publishes_on_save (its one owner)."""
    return ps.publishes_on_save(model_or_config)
UPDATES = ("subscribe", "posts", "email")
NAME_MAX, TAGLINE_MAX = 80, 300


def apply_settings(model, changes):
    """Manage site's Settings › General (docs/MANAGE-SITE-REDESIGN-PLAN.md §5 step 1): the
    site's name, tagline, Home and whether Tools starts open, written to `project` in the
    config, keys the pinned compiler passes through as they are (J4). Only the keys given
    change; Refused (nothing changed) when one is wrong. `home` is "" for the site's own Home,
    or the route of one of its pages (the frame falls back to the site's Home for any other).
    Returns what was changed, {key: new value}."""
    if not isinstance(changes, dict):
        raise Refused("settings are an object")
    unknown = sorted(k for k in changes if k not in SETTINGS)
    if unknown:
        raise Refused(f"not a setting: {', '.join(unknown)}")
    proj = dict(model["config"].get("project") or {})
    done = {}
    if "name" in changes:
        name = " ".join(str(changes["name"] or "").split())
        if not name:
            raise Refused("the site needs a name")
        if len(name) > NAME_MAX:
            raise Refused(f"a name is at most {NAME_MAX} characters")
        proj["name"] = done["name"] = name
    if "tagline" in changes:
        tagline = " ".join(str(changes["tagline"] or "").split())
        if len(tagline) > TAGLINE_MAX:
            raise Refused(f"a tagline is at most {TAGLINE_MAX} characters")
        if tagline:
            proj["tagline"] = tagline
        else:
            proj.pop("tagline", None)
        done["tagline"] = tagline
    if "home" in changes:
        home = str(changes["home"] or "").strip()
        routes = {p.get("route") for p in model["pages"] if p.get("route")}
        if home and home not in routes:
            raise Refused("Home is the site's own page or one of the pages in its menu")
        if home:
            proj["home"] = home
        else:
            proj.pop("home", None)
        done["home"] = home
    if "tools" in changes:
        tools = str(changes["tools"] or "")
        if tools not in ("open", "closed"):
            raise Refused("Tools starts open or closed")
        proj["tools"] = done["tools"] = tools
    if "updates" in changes:
        # Settings › Updates (docs/PROJECT-UPDATES-PLAN.md §7): three switches, all off by
        # default; emailing posts needs both of the others. Only the ones on are written.
        u = changes["updates"]
        if not isinstance(u, dict) or set(u) - set(UPDATES):
            raise Refused(f"updates are {', '.join(UPDATES)}")
        on = {k for k in UPDATES if u.get(k) in (True, "on", "1", 1)}
        if "email" in on and not {"subscribe", "posts"} <= on:
            raise Refused("emailing posts needs collecting subscribers and posting updates both on")
        if on:
            proj["updates"] = {k: "on" for k in UPDATES if k in on}
        else:
            proj.pop("updates", None)
        done["updates"] = sorted(on)
    if "publishing" in changes:
        mode = str(changes["publishing"] or "")
        if mode not in PUBLISHING:
            raise Refused("a site publishes on every save, or when a manager publishes it")
        if mode == "manual":
            proj["publishing"] = "manual"
        else:
            proj.pop("publishing", None)          # the default writes nothing: digests unchanged
        done["publishing"] = mode
    model["config"] = {**model["config"], "project": proj}
    return done


async def delete_page_row(conn, project, p, by, reason):
    """Take one page out of the menu (its revision keeps what it was)."""
    await conn.execute("DELETE FROM project_site_page WHERE project = $1 AND slug = $2", project, p["slug"])
    await _revision(conn, project, "page", p["slug"], {**p, "deleted": True}, by, reason)


async def write_page_row(conn, project, p, by, reason):
    """Insert or replace one page row (a new or changed standalone page, decision 49)."""
    await conn.execute(
        "INSERT INTO project_site_page (project, slug, title, route, file, artifact, status, position, updated_by) "
        "VALUES ($1,$2,$3,$4,$5::json,$6::json,$7,$8,$9) ON CONFLICT (project, slug) DO UPDATE SET title = EXCLUDED.title, "
        "route = EXCLUDED.route, file = EXCLUDED.file, artifact = EXCLUDED.artifact, status = EXCLUDED.status, "
        "position = EXCLUDED.position, updated_at = now(), updated_by = EXCLUDED.updated_by",
        project, p["slug"], p["title"], p.get("route"), _j(p["file"]) if p.get("file") else None,
        _j(p["artifact"]) if p.get("artifact") else None, p["status"], p["position"], by)
    await _revision(conn, project, "page", p["slug"], p, by, reason)


async def write_pages(conn, project, pages, by, reason, changed):
    for p in pages:
        await conn.execute(
            "UPDATE project_site_page SET title = $3, status = $4, position = $5, updated_at = now(), "
            "updated_by = $6 WHERE project = $1 AND slug = $2",
            project, p["slug"], p["title"], p["status"], p["position"], by)
    await _revision(conn, project, "page", changed["slug"], changed, by, reason)


async def _revision(conn, project, kind, key, snapshot, by, reason):
    await conn.execute(
        "INSERT INTO project_site_revision (project, kind, key, snapshot, reason, by) "
        "VALUES ($1,$2,$3,$4::json,$5,$6)", project, kind, key, _j(snapshot), reason, by)


async def revisions(conn, project, kind=None, key=None, limit=50, before=None):
    rows = await conn.fetch(
        "SELECT id, kind, key, reason, at, by FROM project_site_revision WHERE project = $1 "
        "AND ($2::text IS NULL OR kind = $2) AND ($3::text IS NULL OR key = $3) "
        "AND ($5::bigint IS NULL OR id < $5) "
        "ORDER BY at DESC, id DESC LIMIT $4", project, kind, key, limit, before)
    return [{**dict(r), "at": str(r["at"])} for r in rows]


async def revision(conn, project, rev_id):
    r = await conn.fetchrow("SELECT id, kind, key, snapshot FROM project_site_revision "
                            "WHERE project = $1 AND id = $2", project, rev_id)
    if r is None:
        raise Refused("no such revision")
    return r["kind"], r["key"], json.loads(r["snapshot"])
