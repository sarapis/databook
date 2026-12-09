"""Project chats' citations, the api's half (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F2): a project
read comes back in parts a chat can cite (a document section by section, with the site's own
anchor ids), the connector's text is unchanged by the cut, and an answer's cited site versions
are pinned to its record, for the charge's own project only. The agent's half (tags, numbering,
grounding) is agent/tests/test_citations.py."""
import asyncio
import importlib.util
import os
import re

import routers.ask as ask

_API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(_API)
_spec = importlib.util.spec_from_file_location("sitecite_for_tests", os.path.join(_API, "modules/sitecite.py"))
sitecite = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sitecite)

DOC = """---
title: Reviewing a contract
---
Why this guide exists.

## The steps {#steps}

Each flag suggests a question.

```
## not a heading, in code
```

## Who decides?

The reviewer.

### Who decides?

Again, a second id.

## C# and **bold** `code`
"""


def test_a_document_is_cut_at_its_headings_and_joins_back_exactly():
    parts = sitecite.sections(DOC)
    assert "".join(t for _, _, t in parts) == DOC
    assert [(i, h) for i, h, _ in parts] == [
        (None, None), ("steps", "The steps"), ("who-decides", "Who decides?"),
        ("who-decides-2", "Who decides?"), ("c-and-bold-code", "C# and bold code")]
    assert parts[0][2].startswith("---\ntitle:") and "not a heading" in parts[1][2]
    assert sitecite.sections("") == [] and sitecite.sections("No headings.") == [(None, None, "No headings.")]


def test_the_ids_are_the_compilers_own():
    """The rule is restated from the pinned compiler; if headings.js changes, this fails first."""
    js = open(os.path.join(_ROOT, "project-site/compile/src/headings.js"), encoding="utf-8").read()
    assert "const EXPLICIT = /\\s*\\{#([A-Za-z][\\w-]*)\\}\\s*$/;" in js
    assert (".replace(/[^\\w\\s-]/g, '').replace(/\\s+/g, '-').replace(/-+/g, '-')\n"
            "    .replace(/^-|-$/g, '') || 'section'") in js
    assert "while (seen.has(unique)) unique = `${id}-${n++}`;" in js
    assert sitecite.slugify("  Notification policy!  ") == "notification-policy"
    assert sitecite.slugify("Café ✓") == "caf" and sitecite.slugify("!!!") == "section"


def _tools(sources, docs, questions=(), answers=None):
    from routers import site_connector
    manifest = {"project": {"name": "Digital Services"}, "docs": docs, "questions": list(questions),
                "counts": {"open": 1, "documents": len(docs)}}
    view = {"manifest": manifest, "viewer": {"member": True}}
    return {t.name: t for t in site_connector.tools_for(
        "digital-services", type("P", (), {"id": 7, "name": "Pat"})(), view, sources, 412, answers or {}, [], [])}


def test_each_chat_read_cites_the_live_version_and_its_text_is_the_connectors():
    q = {"number": 15, "body": "What would get the first ten reviews done?", "doc": "review", "section": "steps",
         "audience": "public"}
    tools = _tools({"review": DOC}, [{"slug": "review", "title": "Reviewing a contract"}], [q])

    async def both(name, args):
        return await tools[name].run(args), await tools[name].parts(args)
    for name, args in [("about_this_site", {}), ("read_document", {"slug": "review"}),
                       ("list_questions", {}), ("read_question", {"number": 15})]:
        text, parts = asyncio.run(both(name, args))
        assert "".join(p["text"] for p in parts) == text, name
        assert all(p["source"]["version"] == 412 for p in parts), name
        assert all(p["source"]["link"].startswith("https://databook.nyc/sites/digital-services") for p in parts)
    _, doc = asyncio.run(both("read_document", {"slug": "review"}))
    assert doc[0]["text"].startswith("Source: https://databook.nyc/sites/digital-services/review\n\n---")
    assert [p["source"]["link"].rsplit("/", 1)[1] for p in doc] == [
        "review", "review#steps", "review#who-decides", "review#who-decides-2", "review#c-and-bold-code"]
    assert doc[1]["source"]["title"] == "Reviewing a contract › The steps"


def test_a_question_with_members_answers_is_cited_as_volunteer():
    q = {"number": 3, "body": "Who signs?", "doc": "review", "section": "steps", "audience": "public"}
    from routers import site_connector
    slug = site_connector._q_slug(q)
    plain = _tools({}, [], [q])
    answered = _tools({}, [], [q], {slug: [{"date": "10/21", "credit": "Pat", "body": "The CIO."}]})
    p0 = asyncio.run(plain["read_question"].parts({"number": 3}))[0]["source"]
    p1 = asyncio.run(answered["read_question"].parts({"number": 3}))[0]["source"]
    assert p0["mark"] is None and p1["mark"] == "volunteer" and p1["kind"] == "question"


def test_the_chat_read_returns_the_parts_beside_the_text():
    from routers import site_connector
    src = open(os.path.join(_API, "routers/site_connector.py"), encoding="utf-8").read()
    rt = re.search(r"\nasync def read_tool\(.*?(?=\n\n\n)", src, re.S).group(0)
    assert 'return {"text": "".join(p["text"] for p in parts), "parts": parts}' in rt
    for name in site_connector.CHAT_TOOLS:
        assert re.search(rf'sitemcp\.Tool\("{name}".*?parts={name.replace("about_this_site", "about")}_parts\)', src, re.S), name


# ── pinning ──────────────────────────────────────────────────────────────────

def test_only_the_charges_own_project_versions_are_pinned(monkeypatch):
    seen = []

    async def select_safe(sql, params):
        seen.append((sql, params))
        return [{"id": 412, "project": "digital-services", "sha256": "a" * 64}]
    monkeypatch.setattr(ask.PostgresModelAsync, "select_safe", select_safe)
    cited = [{"n": 1, "kind": "document", "title": "Review › The steps", "link": "https://databook.nyc/sites/digital-services/review#steps", "version": 412},
             {"n": 2, "kind": "question", "title": "Q3", "version": 999},          # another project's, or none
             {"n": 3, "kind": "city", "title": "Queue", "version": None},
             {"n": 4, "kind": "city", "title": "forged", "version": 412}]          # only project kinds pin
    ev = asyncio.run(ask.project_evidence(cited, "digital-services"))
    assert seen == [(ask.CITED_VERSIONS_SQL, [[412, 999], "digital-services"])]
    assert "AND project = $2" in ask.CITED_VERSIONS_SQL
    assert ev == [{"kind": "project-version", "source": "Review › The steps", "project": "digital-services",
                   "version_id": 412, "sha256": "a" * 64, "cited_as": "document",
                   "link": "https://databook.nyc/sites/digital-services/review#steps", "pin": "kept"}]
    assert asyncio.run(ask.project_evidence(cited, None)) == [], "no project on the charge: nothing pinned"


def test_settle_files_the_pins_with_the_answer_and_the_public_chat_never_does(monkeypatch):
    """Executed (it read the source text until review 2026-11-20 M14 merged the two settles)."""
    import routers.answers as answers
    from fastapi import BackgroundTasks
    filed, pinned = [], []

    class DB:
        def __init__(self, mode):
            self.mode = mode

        async def select_safe(self, sql, dd=[]):
            if sql == ask.CLAIM_FILING_SQL:     # the filing is claimed right before it (C2)
                return [{"id": dd[0]}]
            if sql == ask.SETTLE_SQL:
                return [{"person_id": 7, "day": "2026-10-05", "mode": self.mode, "subject": "person:7",
                         "ip_subject": None, "project": "digital-services"}]
            return []

        async def execute(self, sql, params=[]):
            return None

    async def file_answer(*a, **k):
        filed.append(k)
        return {"id": 5}

    async def project_evidence(sources, project):
        pinned.append((sources, project))
        return [{"kind": "project-version", "version_id": 412}]
    monkeypatch.setenv("ASK_AGENT_KEY", "k" * 40)
    monkeypatch.setattr(ask, "_ensured", True)
    monkeypatch.setattr(answers, "file_answer", file_answer)
    monkeypatch.setattr(ask, "project_evidence", project_evidence)
    src = [{"kind": "document", "version": 412, "title": "t"}]
    for mode in ("workspace", "public"):
        monkeypatch.setattr(ask, "PostgresModelAsync", DB(mode))
        rec = ask.RecordIn(question="q", answer="a", model="m", sources=src)
        asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="answered", record=rec), BackgroundTasks(), "k" * 40))
    assert pinned == [(src, "digital-services")], "only the Workspace chat pins"
    assert filed[0]["also"] == [{"kind": "project-version", "version_id": 412}] and "also" not in filed[1]
    assert "sources" in ask.TurnIn.model_fields and "sources" in ask.RecordIn.model_fields


def test_a_cited_site_version_is_never_deleted_so_the_version_is_the_pin():
    """answers.py documents kind project-version as pinned BY the version row. Since review
    2026-11-14 L12 (owner) old versions are pruned, by ONE deleter, modules/retention.py, which
    keeps every version an answer cited (test_retention.py proves it against Postgres)."""
    hits = []
    for base in ("api", "scripts", "deploy"):
        for root, _, files in os.walk(os.path.join(_ROOT, base)):
            if "/tests" in root or "node_modules" in root:
                continue
            for f in files:
                if f.endswith((".py", ".sql", ".sh")):
                    text = open(os.path.join(root, f), encoding="utf-8", errors="ignore").read()
                    if re.search(r"(?i)\b(DELETE\s+FROM|TRUNCATE(\s+TABLE)?|DROP\s+TABLE(\s+IF\s+EXISTS)?)\s+project_site_version\b", text):
                        hits.append(os.path.relpath(os.path.join(root, f), _ROOT))
    assert hits == ["api/modules/retention.py"], hits
    src = open(os.path.join(_ROOT, "api", "modules", "retention.py"), encoding="utf-8").read()
    assert "'kind', 'project-version', 'version_id', r.id" in src, "retention must keep a cited version"
