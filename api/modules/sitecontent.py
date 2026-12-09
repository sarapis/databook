"""Project-site CONTENT in Postgres: the source of truth for a site's documents,
questions and pages (owner, 2026-10-13; docs/PROJECT-SITES-PLAN.md decisions 37-40).

Until then the truth was markdown in git (`projects/<slug>/`), compiled by
project-site/compile on a merge to main. The compiler stays the one renderer: this
module holds the content as rows and writes the SAME file tree back out, so a site
compiled from the database is byte-for-byte the site compiled from git. That
equivalence is the import's measure (scripts/site-content-roundtrip.sh), and it is
what lets the nightly git export be an audit trail rather than a second source.

The model, one dict per project:

  config     site.config.yml as parsed, minus `project.artifacts` (those are PAGES)
  pages      the analysis pages ("artifacts" in code): slug, title, status, and EXACTLY ONE
             of `route` (a Databook page), `file` ({sha256, name, size}: a standalone page,
             decision 49, whose bytes are in `files`, stored by hash) or `artifact`
             ({sha256, kind, artifact_id, version, restricted}: a saved chat artifact's copy,
             design study 2026-11-21 D2, whose body is in `artifact_bodies`)
  files      sha256 -> the standalone pages' HTML (text), when loaded (load_files)
  artifact_bodies  sha256 -> an artifact page's body, canonical JSON text, when loaded
  documents  every markdown file: README.md is kind `about`, a `partial` get-involved
             is kind `get-involved`, `type: decision` is kind `decision`, the rest
             `document`. A question's block is replaced in the body by a PLACEHOLDER
             line, {{question:<slug>}}, so a question is edited as a row and still
             renders beside the passage that raised it.
  questions  one row per question, retired ones included (status `retired`, no
             text), so a number is never reused: questions.lock is generated from them.

Pure functions (parse_tree, render_tree) have no database; load/save do.
"""
import hashlib
import json
import os
import re
from datetime import date

import yaml

PAGE_STATUSES = ("public", "members", "draft", "archived")
DOC_STATUSES = ("published", "members", "draft", "archived")
QUESTION_STATUSES = ("draft", "open", "resolved", "hidden", "retired")
DOC_KINDS = ("about", "get-involved", "document", "decision", "update")

FRONT = re.compile(r"^---\r?\n([\s\S]*?)\r?\n---\r?\n?")
# The compiler's container rule (project-site/compile/src/questions.js): an opening
# line of three or more colons then `question`, closed by a line of at least as many
# colons and nothing else. Indented four or more spaces is code, not a container.
OPEN = re.compile(r"^( {0,3})(:{3,})question(\s|\{|$)(.*)$")
ATTR = re.compile(r"""([A-Za-z_][\w-]*)\s*=\s*("([^"]*)"|'([^']*)'|[^\s}]+)""")
PLACEHOLDER = "{{question:%s}}"
PLACEHOLDER_RE = re.compile(r"^\{\{question:([a-z0-9][a-z0-9\-]*)\}\}$")
# Drafts the site does not carry, beside the tree in the export (outside content/).
DRAFTS = "drafts.json"
# Standalone pages' HTML in the export, named by hash (decision 49).
FILES_DIR = "files"
# Artifact pages' bodies in the export, named by the hash of their canonical JSON (D2).
ARTIFACTS_DIR = "artifacts"
WHY = "**Why asked:** "
# Front-matter keys in the order the files write them; anything else is kept, after.
FRONT_ORDER = ("title", "type", "date", "nav", "partial", "status")


class ContentError(ValueError):
    """A tree the model cannot represent without losing something."""


# --- parsing ---------------------------------------------------------------------

def _quotes(raw):
    """attribute -> the quote it was written with ('"', "'" or '')."""
    return {m.group(1): (m.group(2)[0] if m.group(2)[:1] in ('"', "'") else "") for m in ATTR.finditer(raw or "")}


def _attrs(raw):
    out = {}
    for m in ATTR.finditer(raw or ""):
        out[m.group(1)] = m.group(3) if m.group(3) is not None else (
            m.group(4) if m.group(4) is not None else m.group(2))
    return out


def _split_front(text):
    m = FRONT.match(text)
    if not m:
        return {}, None, text
    return yaml.safe_load(m.group(1)) or {}, m.group(1), text[m.end():]


def _kind(rel, front):
    if rel == "README.md":
        return "about"
    if front.get("partial") is True and rel == "get-involved.md":
        return "get-involved"
    if front.get("type") == "decision":
        return "decision"
    # A project's post (docs/PROJECT-UPDATES-PLAN.md §7): dated like a decision, under updates/.
    if front.get("type") == "update":
        return "update"
    return "document"


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _extract_questions(body, doc_slug, where):
    """Replace each question block with its placeholder; return (body, questions).

    ⚠ A `:::question{...}` inside a fenced code block is an EXAMPLE, not a question (the
    compiler's markdown-it never sees a container there): it stays text. Without this, a
    README showing how to write a question was refused as "never closed" (the
    undatacommons move dry run, 2026-10-16)."""
    lines = body.split("\n")
    out, found, i = [], [], 0
    code = None                                      # the open code fence's marker, if inside one
    while i < len(lines):
        f = FENCE.match(lines[i])
        if code is not None:
            if f and f.group(1)[0] == code[0] and len(f.group(1)) >= len(code) and not lines[i].strip()[len(f.group(1)):].strip():
                code = None
            out.append(lines[i])
            i += 1
            continue
        if f:
            code = f.group(1)
            out.append(lines[i])
            i += 1
            continue
        m = OPEN.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        fence, rest = m.group(2), (m.group(3) + m.group(4))
        j = i + 1
        while j < len(lines) and not re.fullmatch(r" {0,3}:{%d,}\s*" % len(fence), lines[j]):
            j += 1
        if j >= len(lines):
            raise ContentError(f"{where}: question block at line {i + 1} is never closed")
        a = _attrs(rest)
        inner = "\n".join(lines[i + 1:j])
        why = None
        k = inner.rfind("\n\n" + WHY)
        if k >= 0:
            inner, why = inner[:k], inner[k + 2 + len(WHY):]
        elif inner.startswith(WHY):
            inner, why = "", inner[len(WHY):]
        known = {"slug", "audience", "to", "group", "asked", "see", "resolved", "hidden", "margin"}
        if set(a) - known:
            raise ContentError(f"{where}: question {a.get('slug')} has attributes the model "
                               f"does not hold: {sorted(set(a) - known)}")
        found.append({
            "slug": a.get("slug"),
            "audience": a.get("audience"),
            "to": a.get("to"),
            "group": a.get("group"),
            "asked": a.get("asked"),
            "see": a.get("see"),
            "resolved": a.get("resolved"),
            "hidden": a.get("hidden") == "true",
            "margin": a.get("margin") != "false",
            "body_md": inner,
            "why_md": why,
            "doc_slug": doc_slug,
            "fence": len(fence),
            "attr_order": list(a),
            # The quote each attribute was written with, so the block writes back as it was.
            "quoted": {k: q for k, q in _quotes(rest).items() if q},
        })
        out.append(PLACEHOLDER % a.get("slug"))
        i = j + 1
    return "\n".join(out), found


def parse_tree(root):
    """projects/<slug>/ on disk -> the model. Raises ContentError on anything lossy."""
    with open(os.path.join(root, "site.config.yml"), encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}
    project = (config.get("project") or {}).get("id") or os.path.basename(os.path.normpath(root))
    proj = dict(config.get("project") or {})
    pages = [
        {"slug": p["slug"], "title": p["title"], "route": p.get("route"),
         **({"file": dict(p["file"])} if isinstance(p.get("file"), dict) else {}),
         **({"artifact": dict(p["artifact"])} if isinstance(p.get("artifact"), dict) else {}),
         "status": p.get("status") if p.get("status") in PAGE_STATUSES else "public", "position": n}
        for n, p in enumerate(proj.pop("artifacts", None) or [])
    ]
    config = {**config, "project": proj}
    # Standalone pages' bytes (decision 49): files/<sha256>.html, named by their hash.
    site_files = {}
    for p in pages:
        f = p.get("file")
        if not f:
            continue
        path = os.path.join(root, FILES_DIR, f["sha256"] + ".html")
        if not os.path.exists(path):
            raise ContentError(f"{project}: page {p['slug']} names {FILES_DIR}/{f['sha256']}.html, which is not there")
        with open(path, "rb") as fh:
            data = fh.read()
        if hashlib.sha256(data).hexdigest() != f["sha256"]:
            raise ContentError(f"{project}: {FILES_DIR}/{f['sha256']}.html does not hash to its name")
        site_files[f["sha256"]] = data.decode("utf-8")
    # Artifact pages' bodies (D2): artifacts/<sha256>.json, canonical JSON named by its hash.
    site_artifacts = {}
    for p in pages:
        a = p.get("artifact")
        if not a:
            continue
        path = os.path.join(root, ARTIFACTS_DIR, str(a.get("sha256")) + ".json")
        if not os.path.exists(path):
            raise ContentError(f"{project}: page {p['slug']} names {ARTIFACTS_DIR}/{a.get('sha256')}.json, which is not there")
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
        if artifact_sha(text) != a.get("sha256"):
            raise ContentError(f"{project}: {ARTIFACTS_DIR}/{a.get('sha256')}.json does not hash to its name")
        site_artifacts[a["sha256"]] = text

    files = []
    if os.path.exists(os.path.join(root, "README.md")):
        files.append(("README.md", os.path.join(root, "README.md")))
    content = os.path.join(root, "content")
    for dirpath, _dirs, names in os.walk(content):
        for n in names:
            if n.endswith(".md"):
                full = os.path.join(dirpath, n)
                files.append((os.path.relpath(full, content), full))
    files = files[:1] + sorted(files[1:]) if files and files[0][0] == "README.md" else sorted(files)

    documents, questions = [], []
    for position, (rel, full) in enumerate(files):
        with open(full, encoding="utf-8", newline="") as f:
            text = f.read()
        front, front_raw, body = _split_front(text)
        slug = "start" if rel == "README.md" else re.sub(r"(/index)?\.md$", "", rel)
        body, qs = _extract_questions(body, slug, f"{project}/{rel}")
        extra = {k: v for k, v in front.items() if k not in FRONT_ORDER}
        d = front.get("date")
        documents.append({
            "slug": slug,
            "path": rel,
            "kind": _kind(rel, front),
            "title": front.get("title"),
            "type": front.get("type"),
            "date": d.isoformat() if isinstance(d, date) else (str(d) if d is not None else None),
            "date_quoted": front_raw is not None and bool(re.search(r'^date:\s*"', front_raw, re.M)),
            "nav": front.get("nav"),
            "partial": front.get("partial") is True,
            "front_keys": list(front),
            "extra_front": extra,
            "has_front": front_raw is not None,
            # As written, so a document nobody has edited writes back byte for byte
            # whatever its quoting style (_front); an edit writes the normal style.
            "front_raw": front_raw,
            "status": front.get("status") if front.get("status") in DOC_STATUSES else "published",
            "position": position,
            "body_md": body,
        })
        questions.extend(qs)

    lock_path = os.path.join(root, "content", "questions.lock")
    lock = {"numbers": {}, "retired": {}}
    if os.path.exists(lock_path):
        with open(lock_path, encoding="utf-8") as f:
            lock = json.load(f)
    by_slug = {q["slug"]: q for q in questions}
    for q in questions:
        n = lock.get("numbers", {}).get(q["slug"])
        if n is None:
            raise ContentError(f"{project}: question {q['slug']} has no number in questions.lock "
                               "(compile the tree first)")
        q["number"] = n
        q["status"] = "hidden" if q["hidden"] else ("resolved" if q["resolved"] else "open")
    for slug, n in (lock.get("retired") or {}).items():
        if slug in by_slug:
            raise ContentError(f"{project}: {slug} is both live and retired in questions.lock")
        questions.append({"slug": slug, "number": n, "status": "retired", "doc_slug": None})
    stray = set(lock.get("numbers", {})) - set(by_slug)
    if stray:
        raise ContentError(f"{project}: questions.lock numbers questions no document holds: {sorted(stray)}")
    _read_drafts(root, project, documents, questions)
    return {"project": project, "config": config, "pages": pages, "files": site_files,
            "artifact_bodies": site_artifacts, "documents": documents, "questions": sorted(questions, key=lambda q: q["number"])}


# --- sections and question lines --------------------------------------------------

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*(\{#([A-Za-z0-9_-]+)\})?\s*$")


def _slugify(text):
    """The compiler's heading id for a heading without an explicit {#id}."""
    s = re.sub(r"[^\w\s-]", "", (text or "").lower()).strip()
    return re.sub(r"[\s_]+", "-", s)


def sections(body):
    """[(anchor, text, level, line index)] for every heading in a body."""
    out = []
    fence = False
    for i, line in enumerate(body.split("\n")):
        if line.startswith("```"):
            fence = not fence
        if fence:
            continue
        m = HEADING.match(line)
        if m:
            out.append((m.group(4) or _slugify(m.group(2)), m.group(2), len(m.group(1)), i))
    return out


def placeholders(body):
    return [m.group(1) for line in body.split("\n") if (m := PLACEHOLDER_RE.match(line))]


def remove_placeholder(body, slug):
    lines = body.split("\n")
    out, i = [], 0
    while i < len(lines):
        if lines[i] == PLACEHOLDER % slug:
            # Take one blank line with it, so removing a question leaves no gap.
            if out and out[-1] == "" and i + 1 < len(lines) and lines[i + 1] == "":
                i += 1
            i += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def insert_placeholder(body, slug, anchor):
    """Put a question's line at the END of the section `anchor` names."""
    heads = sections(body)
    at = next((h for h in heads if h[0] == anchor), None)
    if at is None:
        raise ValueError(f"the document has no section #{anchor}")
    lines = body.split("\n")
    end = next((h[3] for h in heads if h[3] > at[3] and h[2] <= at[2]), len(lines))
    while end > at[3] + 1 and lines[end - 1] == "":
        end -= 1
    rest = lines[end:]
    while rest and rest[0] == "":
        rest = rest[1:]
    # A blank line either side, as the files write a question block (and never two).
    return "\n".join(lines[:end] + ["", PLACEHOLDER % slug, ""] + rest)


def section_of(body, slug):
    """The anchor of the section a question's line sits in, or None."""
    current = None
    for line in body.split("\n"):
        m = HEADING.match(line)
        if m:
            current = m.group(4) or _slugify(m.group(2))
        elif line == PLACEHOLDER % slug:
            return current
    return None



def _read_drafts(root, project, documents, questions):
    """drafts.json (the nightly export, step 4): draft documents and draft questions,
    which are not on the site and so not in the compiler's tree. A draft question goes
    back into its document's section; the compiler never reads this file."""
    path = os.path.join(root, DRAFTS)
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        drafts = json.load(f)
    taken = {q["slug"] for q in questions} | {q["number"] for q in questions}
    for d in drafts.get("documents") or []:
        if any(x["slug"] == d["slug"] for x in documents):
            raise ContentError(f"{project}: draft document {d['slug']} is also in content/")
        documents.append({**d, "status": "draft"})
    for q in drafts.get("questions") or []:
        q = dict(q)
        section = q.pop("section", None)
        if q["slug"] in taken or q["number"] in taken:
            raise ContentError(f"{project}: draft question {q['slug']} reuses a key or number")
        doc = next((x for x in documents if x["slug"] == q.get("doc_slug")), None)
        if doc is not None and q["slug"] not in placeholders(doc["body_md"]):
            if not section:
                raise ContentError(f"{project}: draft question {q['slug']} names no section of {doc['slug']}")
            doc["body_md"] = insert_placeholder(doc["body_md"], q["slug"], section)
        questions.append({**q, "status": "draft"})


# --- rendering -------------------------------------------------------------------

def _yaml_scalar(v):
    """One front-matter value, written the way the files write it."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    s = str(v)
    dumped = yaml.safe_dump(s, default_flow_style=True, allow_unicode=True, width=10**6).strip()
    if dumped.endswith("\n..."):
        dumped = dumped[:-4].strip()
    return s if dumped == s else dumped


def _front_values(front):
    """Front matter as the model holds it, for comparing two spellings of it."""
    d = front.get("date")
    return {"title": front.get("title"), "type": front.get("type"),
            "date": d.isoformat() if isinstance(d, date) else (str(d) if d is not None else None),
            "nav": front.get("nav"), "partial": front.get("partial") is True,
            "status": front.get("status") if front.get("status") in DOC_STATUSES else "published",
            "extra": {k: v for k, v in front.items() if k not in FRONT_ORDER}}


def _front(doc):
    if not doc.get("has_front", True):
        return ""
    raw = doc.get("front_raw")
    if isinstance(raw, str):
        try:
            same = _front_values(yaml.safe_load(raw) or {}) == _front_values({
                **(doc.get("extra_front") or {}), "title": doc.get("title"), "type": doc.get("type"),
                "date": doc.get("date"), "nav": doc.get("nav"), "partial": True if doc.get("partial") else None,
                "status": doc.get("status")})
        except yaml.YAMLError:
            same = False
        if same:
            return "---\n" + raw + "\n---\n"
    vals = {"title": doc.get("title"), "type": doc.get("type"), "date": doc.get("date"),
            "nav": doc.get("nav"), "partial": True if doc.get("partial") else None,
            # Only when it is not the default, so a published document's bytes never change.
            "status": doc.get("status") if doc.get("status") not in (None, "published") else None}
    vals.update(doc.get("extra_front") or {})
    keys = [k for k in (doc.get("front_keys") or FRONT_ORDER) if vals.get(k) is not None]
    keys += [k for k in list(FRONT_ORDER) + list(doc.get("extra_front") or {})
             if vals.get(k) is not None and k not in keys]
    lines = []
    for k in keys:
        v = vals[k]
        if k == "date":
            lines.append(f'date: "{v}"' if doc.get("date_quoted", True) else f"date: {v}")
        else:
            lines.append(f"{k}: {_yaml_scalar(v)}")
    return "---\n" + "\n".join(lines) + "\n---\n"


def _question_block(q):
    order = q.get("attr_order") or ["slug", "audience", "to", "group", "asked", "see", "resolved", "hidden", "margin"]
    if q.get("to") and "to" not in order:          # addressed since it was written: beside its audience
        order = list(order)
        order.insert(order.index("audience") + 1 if "audience" in order else len(order), "to")
    vals = {"slug": q["slug"], "audience": q.get("audience"), "to": q.get("to"), "group": q.get("group"),
            "asked": q.get("asked"), "see": q.get("see"), "resolved": q.get("resolved"),
            "hidden": "true" if q.get("status") == "hidden" or q.get("hidden") else None,
            "margin": None if q.get("margin", True) else "false"}
    keys = [k for k in order if vals.get(k)] + [k for k in vals if vals.get(k) and k not in order]
    parts = []
    quoted = q.get("quoted") or {}
    for k in keys:
        v = str(vals[k])
        mark = quoted.get(k) if quoted.get(k) and quoted[k] not in v else ('"' if (k == "see" or re.search(r"[\s}]", v)) else "")
        parts.append(f"{k}={mark}{v}{mark}")
    fence = ":" * q.get("fence", 3)
    inner = q.get("body_md") or ""
    if q.get("why_md") is not None:
        inner = (inner + "\n\n" if inner else "") + WHY + q["why_md"]
    return f"{fence}question{{{' '.join(parts)}}}\n{inner}\n{fence}"


def document_text(doc, questions_by_slug):
    """A document row back to its markdown file, questions in their places."""
    out = []
    lines = doc["body_md"].split("\n")
    skip_blank = False
    for line in lines:
        if skip_blank:
            skip_blank = False
            if line == "":
                continue
        m = PLACEHOLDER_RE.match(line)
        if not m:
            out.append(line)
            continue
        q = questions_by_slug.get(m.group(1))
        if q is None or q.get("status") in ("draft", "retired"):
            # Leave no gap: take one blank line with it, as remove_placeholder does.
            skip_blank = bool(out) and out[-1] == ""
            continue
        out.append(_question_block(q))
    return _front(doc) + "\n".join(out)


def lock_text(questions):
    """questions.lock as the compiler serializes it (lock.js serializeLock)."""
    live = {q["slug"]: q["number"] for q in questions if q["status"] not in ("retired", "draft")}
    retired = {q["slug"]: q["number"] for q in questions if q["status"] == "retired"}
    bynum = lambda o: dict(sorted(o.items(), key=lambda kv: kv[1]))
    return json.dumps({"version": 1, "numbers": bynum(live), "retired": bynum(retired)},
                      indent=2, ensure_ascii=False) + "\n"


def config_text(model):
    cfg = json.loads(json.dumps(model["config"], default=str))
    proj = dict(cfg.get("project") or {})
    # EVERY page, with its status when it is not public (decision 38): who may open a
    # members-only or draft page is decided per viewer (projectsites.for_viewer), and
    # an archived one still opens, with a banner. Public pages carry no status key, so
    # a site whose pages are all public compiles to the bytes it always did.
    pages = sorted(model["pages"], key=lambda p: p["position"])
    if pages:
        proj["artifacts"] = [{"slug": p["slug"], "title": p["title"],
                              **({"file": p["file"]} if p.get("file") else
                                 {"artifact": p["artifact"]} if p.get("artifact") else {"route": p["route"]}),
                              **({"status": p["status"]} if p.get("status", "public") != "public" else {})}
                             for p in pages]
    cfg["project"] = proj
    head = (f"# The {proj.get('name', model['project'])} project site. GENERATED from Databook's database\n"
            "# (api/modules/sitecontent.py): edit the site in the Workspace, not here.\n\n")
    return head + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True, width=100)


def render_files(model):
    """The model -> {relative path: text}, the tree git held. Drafts are left out (decision 38)."""
    qs = {q["slug"]: q for q in model["questions"]}
    files = {"site.config.yml": config_text(model)}
    for doc in model["documents"]:
        if doc.get("status") == "draft":
            continue
        rel = doc["path"] if doc["path"] == "README.md" else "content/" + doc["path"]
        files[rel] = document_text(doc, qs)
    files["content/questions.lock"] = lock_text(model["questions"])
    return files


_DRAFT_DOC_KEYS = ("slug", "path", "kind", "title", "type", "date", "date_quoted", "nav", "partial",
                   "front_keys", "extra_front", "has_front", "front_raw", "position", "body_md")
_DRAFT_Q_KEYS = ("slug", "number", "doc_slug", "audience", "to", "group", "asked", "see", "resolved",
                 "hidden", "margin", "body_md", "why_md", "fence", "attr_order", "quoted")


def export_files(model):
    """The nightly export (step 4): the tree the compiler builds the site from, plus
    drafts.json with what the site does not carry (draft documents, draft questions
    and each one's section), so git holds everything and parse_tree reads it back."""
    files = render_files(model)
    docs = {d["slug"]: d for d in model["documents"]}
    drafts = {
        "documents": [{k: d.get(k) for k in _DRAFT_DOC_KEYS}
                      for d in model["documents"] if d.get("status") == "draft"],
        "questions": [],
    }
    for q in model["questions"]:
        if q.get("status") != "draft":
            continue
        out = {k: q.get(k) for k in _DRAFT_Q_KEYS if q.get(k) is not None}
        doc = docs.get(q.get("doc_slug"))
        if doc is not None and doc.get("status") != "draft":
            out["section"] = section_of(doc["body_md"], q["slug"])
        drafts["questions"].append(out)
    if drafts["documents"] or drafts["questions"]:
        files[DRAFTS] = json.dumps(drafts, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n"
    # Standalone pages (decision 49): the bytes every page names, by hash.
    for p in model["pages"]:
        f = p.get("file")
        if f and f["sha256"] in (model.get("files") or {}):
            files[f"{FILES_DIR}/{f['sha256']}.html"] = model["files"][f["sha256"]]
    # Artifact pages (D2): each body, by hash.
    for p in model["pages"]:
        a = p.get("artifact")
        if a and a.get("sha256") in (model.get("artifact_bodies") or {}):
            files[f"{ARTIFACTS_DIR}/{a['sha256']}.json"] = model["artifact_bodies"][a["sha256"]]
    return files


def render_tree(model, root):
    """render_files, written to disk under root."""
    for rel, text in render_files(model).items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)


# --- database --------------------------------------------------------------------

DDL = """
CREATE TABLE IF NOT EXISTS project_site_content (
    project     text PRIMARY KEY,
    config      json NOT NULL,            -- json, not jsonb: jsonb reorders keys
    updated_at  timestamptz NOT NULL DEFAULT now(),
    updated_by  text
);
CREATE TABLE IF NOT EXISTS project_site_page (
    project   text NOT NULL REFERENCES project_site_content(project),
    slug      text NOT NULL,
    title     text NOT NULL,
    route     text NOT NULL,
    status    text NOT NULL DEFAULT 'public'
              CHECK (status IN ('public','members','draft','archived')),
    position  int  NOT NULL DEFAULT 0,
    PRIMARY KEY (project, slug)
);
CREATE TABLE IF NOT EXISTS project_site_document (
    project   text NOT NULL REFERENCES project_site_content(project),
    slug      text NOT NULL,
    path      text NOT NULL,
    kind      text NOT NULL CHECK (kind IN ('about','get-involved','document','decision','update')),
    status    text NOT NULL DEFAULT 'published'
              CHECK (status IN ('published','members','draft','archived')),
    title     text,
    front     json NOT NULL,              -- type, date, nav, partial, key order, extras
    body_md   text NOT NULL,
    position  int  NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by text,
    PRIMARY KEY (project, slug)
);
CREATE TABLE IF NOT EXISTS project_site_question (
    project   text NOT NULL REFERENCES project_site_content(project),
    slug      text NOT NULL,
    number    int  NOT NULL,
    status    text NOT NULL
              CHECK (status IN ('draft','open','resolved','hidden','retired')),
    doc_slug  text,
    audience  text,
    grp       text,
    asked     text,
    see       text,
    resolved  text,
    margin    boolean NOT NULL DEFAULT true,
    body_md   text,
    why_md    text,
    form      json NOT NULL DEFAULT '{}',  -- how the block was written (fence, attr order)
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by text,
    PRIMARY KEY (project, slug),
    UNIQUE (project, number)
);
CREATE TABLE IF NOT EXISTS project_site_revision (
    id        bigserial PRIMARY KEY,
    project   text NOT NULL,
    kind      text NOT NULL CHECK (kind IN ('content','page','document','question')),
    key       text NOT NULL,
    snapshot  json NOT NULL,
    reason    text,
    at        timestamptz NOT NULL DEFAULT now(),
    by        text
);
CREATE INDEX IF NOT EXISTS project_site_revision_key ON project_site_revision (project, kind, key, at DESC);
-- Decision 49: a page is a Databook route OR a standalone file (its {sha256, name, size}).
ALTER TABLE project_site_page ALTER COLUMN route DROP NOT NULL;
ALTER TABLE project_site_page ADD COLUMN IF NOT EXISTS file json;
-- The files, by hash: a published version names a hash, so every version keeps its own bytes.
CREATE TABLE IF NOT EXISTS project_site_file (
    project      text NOT NULL REFERENCES project_site_content(project),
    sha256       char(64) NOT NULL,
    name         text NOT NULL,
    content_type text NOT NULL DEFAULT 'text/html',
    body         bytea NOT NULL,
    size         int NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project, sha256)
);
-- D2 (design study 2026-11-21): a page may be a saved chat artifact's copy, its body kept by
-- the hash of its canonical JSON (text, so the export reads back byte for byte).
ALTER TABLE project_site_page ADD COLUMN IF NOT EXISTS artifact json;
CREATE TABLE IF NOT EXISTS project_site_artifact (
    project     text NOT NULL REFERENCES project_site_content(project),
    sha256      char(64) NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('table', 'doc')),
    body        text NOT NULL,
    restricted  boolean NOT NULL,
    artifact_id text,
    version_n   int,
    added_by    text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project, sha256)
);
-- Step 3 (the Workspace edits pages): a page's last change, for the editors' conflict check.
ALTER TABLE project_site_page ADD COLUMN IF NOT EXISTS updated_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE project_site_page ADD COLUMN IF NOT EXISTS updated_by text;
-- Addressing (compiler v1.10.0, `to=`): who a question is waiting on, as written
-- ("platform-team, ana"). Visibility stays `audience`, exactly public or members.
ALTER TABLE project_site_question ADD COLUMN IF NOT EXISTS addressed_to text;
-- Posts (docs/PROJECT-UPDATES-PLAN.md): kind 'update'. A table made before it has the old
-- check; replace it only while it lacks the new kind, so a restart scans nothing.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'project_site_document_kind_check'
                 AND pg_get_constraintdef(oid) LIKE '%update%') THEN
    ALTER TABLE project_site_document DROP CONSTRAINT IF EXISTS project_site_document_kind_check;
    ALTER TABLE project_site_document ADD CONSTRAINT project_site_document_kind_check
      CHECK (kind IN ('about','get-involved','document','decision','update'));
  END IF;
END $$;
-- Who each addressee IS (an addressee is declared in the config's `addressees`):
-- email addresses, matched to a signed-in person's verified email. Personal data, so
-- never in the config, the compiled site or the git export.
CREATE TABLE IF NOT EXISTS project_site_addressee_person (
    project    text NOT NULL REFERENCES project_site_content(project),
    addressee  text NOT NULL,
    email      text NOT NULL CHECK (email = lower(email)),
    added_at   timestamptz NOT NULL DEFAULT now(),
    added_by   text,
    PRIMARY KEY (project, addressee, email)
);
CREATE INDEX IF NOT EXISTS project_site_addressee_person_email ON project_site_addressee_person (email);
"""

_DOC_FRONT = ("type", "date", "date_quoted", "nav", "partial", "front_keys", "extra_front", "has_front", "front_raw")
_Q_FORM = ("fence", "attr_order", "quoted")


# Every project-site table holds members-only material or the drafts behind it, and the open
# MCP reads none of them (review 2026-11-22 S9: default privileges granted each new table to
# its role). ensure_tables takes them from it and CHECKS it took, as every private store does.
MCP_ROLE = "databook_mcp"
# EVERY project_site_* and site_connector_* table the api creates (re-review 2026-11-23 S2: the
# first list stopped at this module's own): comments (hidden and members-only), reminders (email
# addresses), suspensions, figures, OAuth code and token hashes. Some have a module of their own
# that revokes them too; twice is harmless. test_every_site_table_is_taken_from_the_mcp finds
# every such CREATE TABLE in api/ and requires it here.
PRIVATE_TABLES = ("project_site_content", "project_site_page", "project_site_document", "project_site_question",
                  "project_site_revision", "project_site_file", "project_site_artifact",
                  "project_site_addressee_person", "project_site_version", "project_site_live",
                  "project_site_publication", "project_site_comment", "project_site_figures",
                  "project_site_question_resolution", "project_site_question_resolution_event",
                  "project_site_recommendation", "project_site_reminder", "project_site_reminder_stop",
                  "project_site_reply", "project_site_suspension", "project_site_task", "project_site_task_event",
                  "project_site_task_seen", "project_site_task_source",
                  "site_connector_client", "site_connector_code", "site_connector_grant")


async def ensure_tables(conn):
    await conn.execute(DDL)
    await revoke_from_mcp(conn)


async def revoke_from_mcp(conn) -> bool:
    """Take every site table that exists from the open MCP's role, then prove it. Returns
    whether the role exists (it does on prod; a local or CI database may not)."""
    # Imported here: the nightly export (scripts/site-content-export.py) loads this file alone.
    try:
        import mcpprivate
    except ImportError:                                 # pragma: no cover
        from modules import mcpprivate
    return await mcpprivate.revoke(conn, PRIVATE_TABLES, role=MCP_ROLE, skip_missing=True)


async def load(conn, project):
    """The model as stored, or None when the project has no content rows."""
    c = await conn.fetchrow("SELECT config FROM project_site_content WHERE project = $1", project)
    if c is None:
        return None
    pages = [dict(r) for r in await conn.fetch(
        "SELECT slug, title, route, file, artifact, status, position, updated_at::text AS updated_at, updated_by FROM project_site_page "
        "WHERE project = $1 ORDER BY position, slug", project)]
    for pg in pages:
        f = pg.pop("file")
        if f:
            pg["file"] = json.loads(f) if isinstance(f, str) else f
        a = pg.pop("artifact")
        if a:
            pg["artifact"] = json.loads(a) if isinstance(a, str) else a
    documents = []
    for r in await conn.fetch(
            "SELECT slug, path, kind, status, title, front, body_md, position, updated_at::text AS updated_at, "
            "updated_by FROM project_site_document "
            "WHERE project = $1 ORDER BY position, slug", project):
        d = dict(r)
        d.update(json.loads(d.pop("front")))
        documents.append(d)
    questions = []
    for r in await conn.fetch(
            "SELECT slug, number, status, doc_slug, audience, addressed_to, grp, asked, see, resolved, margin, "
            "body_md, why_md, form, updated_at::text AS updated_at, updated_by FROM project_site_question "
            "WHERE project = $1 ORDER BY number", project):
        q = dict(r)
        q["group"] = q.pop("grp")
        q["to"] = q.pop("addressed_to")
        q.update(json.loads(q.pop("form")))
        questions.append(q)
    return {"project": project, "config": json.loads(c["config"]), "pages": pages,
            "documents": documents, "questions": questions}


async def save(conn, model, by, reason):
    """Replace a project's content with the model, one revision row per item.

    The import's write. Per-item edits (the Workspace, step 3) write one row and its
    revision; this replaces the whole project inside one transaction.
    """
    p = model["project"]
    j = lambda v: json.dumps(v, default=str, ensure_ascii=False)
    async with conn.transaction():
        await conn.execute(
            "INSERT INTO project_site_content (project, config, updated_by) VALUES ($1, $2::json, $3) "
            "ON CONFLICT (project) DO UPDATE SET config = EXCLUDED.config, updated_at = now(), "
            "updated_by = EXCLUDED.updated_by", p, j(model["config"]), by)
        for t in ("project_site_page", "project_site_document", "project_site_question"):
            await conn.execute(f"DELETE FROM {t} WHERE project = $1", p)
        revs = [(p, "content", p, j(model["config"]), reason, by)]
        for pg in model["pages"]:
            await conn.execute(
                "INSERT INTO project_site_page (project, slug, title, route, status, position, file, artifact) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7::json,$8::json)", p, pg["slug"], pg["title"], pg.get("route"), pg["status"],
                pg["position"], j(pg["file"]) if pg.get("file") else None, j(pg["artifact"]) if pg.get("artifact") else None)
            revs.append((p, "page", pg["slug"], j(pg), reason, by))
        for sha, text in (model.get("files") or {}).items():
            await store_file(conn, p, sha, next((pg["file"]["name"] for pg in model["pages"]
                                                 if (pg.get("file") or {}).get("sha256") == sha), sha + ".html"),
                             text.encode("utf-8"))
        for sha, text in (model.get("artifact_bodies") or {}).items():
            meta = next((pg["artifact"] for pg in model["pages"] if (pg.get("artifact") or {}).get("sha256") == sha), None)
            if meta:
                await store_artifact(conn, p, sha, meta, text, by)
        for d in model["documents"]:
            front = {k: d.get(k) for k in _DOC_FRONT}
            await conn.execute(
                "INSERT INTO project_site_document (project, slug, path, kind, status, title, front, body_md, "
                "position, updated_by) VALUES ($1,$2,$3,$4,$5,$6,$7::json,$8,$9,$10)",
                p, d["slug"], d["path"], d["kind"], d["status"], d.get("title"), j(front), d["body_md"],
                d["position"], by)
            revs.append((p, "document", d["slug"], j(d), reason, by))
        for q in model["questions"]:
            form = {k: q.get(k) for k in _Q_FORM if q.get(k) is not None}
            await conn.execute(
                "INSERT INTO project_site_question (project, slug, number, status, doc_slug, audience, grp, asked, "
                "see, resolved, margin, body_md, why_md, form, updated_by, addressed_to) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14::json,$15,$16)",
                p, q["slug"], q["number"], q["status"], q.get("doc_slug"), q.get("audience"), q.get("group"),
                q.get("asked"), q.get("see"), q.get("resolved"), q.get("margin", True), q.get("body_md"),
                q.get("why_md"), j(form), by, q.get("to"))
            revs.append((p, "question", q["slug"], j(q), reason, by))
        await conn.executemany(
            "INSERT INTO project_site_revision (project, kind, key, snapshot, reason, by) "
            "VALUES ($1,$2,$3,$4::json,$5,$6)", revs)


# --- standalone pages' files (decision 49) -----------------------------------------

MAX_FILE = 2 * 1024 * 1024


def check_html(data: bytes) -> str:
    """A standalone page's bytes -> its sha256, or ValueError saying why not."""
    if len(data) > MAX_FILE:
        raise ValueError(f"a standalone page is at most {MAX_FILE // (1024 * 1024)} MB")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("a standalone page must be UTF-8 HTML")
    if not re.search(r"<(!doctype html|html)\b", text[:2048], re.I):
        raise ValueError("a standalone page must be an HTML document (<!doctype html> or <html>)")
    return hashlib.sha256(data).hexdigest()


async def store_file(conn, project, sha, name, data: bytes):
    await conn.execute(
        "INSERT INTO project_site_file (project, sha256, name, body, size) VALUES ($1, $2, $3, $4, $5) "
        "ON CONFLICT (project, sha256) DO NOTHING", project, sha, name, data, len(data))


async def load_files(conn, project) -> dict:
    """sha256 -> text, for every file a page of this project names now."""
    rows = await conn.fetch(
        "SELECT f.sha256, f.body FROM project_site_file f JOIN project_site_page p ON p.project = f.project "
        "AND (p.file ->> 'sha256') = f.sha256 WHERE f.project = $1", project)
    return {r["sha256"]: bytes(r["body"]).decode("utf-8") for r in rows}


async def file_body(conn, project, sha):
    r = await conn.fetchval("SELECT body FROM project_site_file WHERE project = $1 AND sha256 = $2", project, sha)
    return bytes(r) if r is not None else None


# --- artifact pages (design study 2026-11-21, D2) ----------------------------------

MAX_ARTIFACT = 2 * 1024 * 1024


def artifact_text(body: dict) -> str:
    """An artifact page's body as the ONE text it is stored, exported and hashed as."""
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def artifact_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def store_artifact(conn, project, sha, meta, text: str, by):
    await conn.execute(
        "INSERT INTO project_site_artifact (project, sha256, kind, body, restricted, artifact_id, version_n, added_by) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8) ON CONFLICT (project, sha256) DO NOTHING",
        project, sha, meta.get("kind"), text, bool(meta.get("restricted")), meta.get("artifact_id"),
        meta.get("version"), by)


async def load_artifacts(conn, project) -> dict:
    """sha256 -> body text, for every artifact a page of this project names now."""
    rows = await conn.fetch(
        "SELECT a.sha256, a.body FROM project_site_artifact a JOIN project_site_page p ON p.project = a.project "
        "AND (p.artifact ->> 'sha256') = a.sha256 WHERE a.project = $1", project)
    return {r["sha256"]: r["body"] for r in rows}


async def artifact_body(conn, project, sha):
    return await conn.fetchval("SELECT body FROM project_site_artifact WHERE project = $1 AND sha256 = $2", project, sha)
