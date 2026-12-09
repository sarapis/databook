"""Help: Databook's own documentation, read first by every chat (docs/HELP-PLAN.md, owner 2026-11-24).

Asked "how can I request a tool?", the chat searched the web and sent the reader to WeGov.NYC's old
address, an archived repository and a dead Airtable form. Help is a group of documents on the Ops
site headed by `help`; the MCP tool about_databook reads it through /help/parts, a project site's
assistant gets its index with the site, and the chats' rules send every question about Databook
itself there, never to the web."""
import asyncio
import json
import os
import re
import sys

import routers.ask as ask
import routers.site_connector as sconn

HERE = os.path.dirname(__file__)
API = os.path.realpath(os.path.join(HERE, ".."))
ROOT = os.path.dirname(API)
MCP = open(os.path.join(API, "mcp_server.py"), encoding="utf-8").read()

HELP_PART = {"source": {"kind": "document", "title": "Help › Quick answers",
                        "link": "https://databook.nyc/sites/ops/help#quick-answers"}, "text": "Sarapis."}
SITE_PART = {"source": {"kind": "document", "title": "Home", "link": "https://databook.nyc/sites/csr"},
             "text": "The site."}


def test_help_is_the_help_document_and_its_help_pages():
    assert sconn.is_help("help") and sconn.is_help("help-contact")
    assert not sconn.is_help("helpful") and not sconn.is_help("get-involved") and not sconn.is_help("")


def test_help_parts_reads_the_ops_site_as_a_signed_out_reader_keeping_help_alone(monkeypatch):
    seen = []

    async def public_parts(project, only=None):
        seen.append((project, only))
        return [HELP_PART]
    monkeypatch.setattr(sconn, "public_parts", public_parts)
    assert asyncio.run(sconn.help_parts()) == [HELP_PART]
    assert asyncio.run(sconn.help_parts(index_only=True)) == [HELP_PART]
    (p1, all_help), (p2, index) = seen
    assert p1 == p2 == "ops"
    assert all_help("help-contact") and not all_help("testing-the-answers")
    assert index("help") and not index("help-contact")
    body = open(os.path.join(API, "routers", "site_connector.py"), encoding="utf-8").read()
    body = body.split("async def public_parts(", 1)[1].split("\n\n\n", 1)[0]
    # `only` keeps the documents alone: no questions list, no live City data.
    assert "if only is None:" in body and body.index("if only is None:") < body.index('"list_questions"')


def test_a_failed_read_is_a_503_no_store_never_an_empty_answer(monkeypatch):
    async def broken(index_only=False):
        raise RuntimeError("db down")
    monkeypatch.setattr(sconn, "help_parts", broken)
    r = asyncio.run(sconn.help_parts_route())
    assert r.status_code == 503 and r.headers["cache-control"] == "no-store"

    async def ok(index_only=False):
        return [HELP_PART]
    monkeypatch.setattr(sconn, "help_parts", ok)
    r = asyncio.run(sconn.help_parts_route())
    assert r.status_code == 200 and json.loads(r.body)["parts"] == [HELP_PART]


def _site(monkeypatch, help_index):
    async def public_parts(project, only=None):
        return [SITE_PART]

    async def name(slug):
        return "A site"
    monkeypatch.setattr(sconn, "public_parts", public_parts)
    monkeypatch.setattr(sconn, "help_parts", help_index)
    monkeypatch.setattr(ask, "_project_name", name)


def test_every_sites_assistant_reads_helps_index_with_the_site(monkeypatch):
    async def index(index_only=False):
        assert index_only, "the assistant gets Help's index, not every page"
        return [HELP_PART]
    _site(monkeypatch, index)
    assert asyncio.run(ask._site_for_answer("civil-service-reform")) == ("A site", [SITE_PART, HELP_PART])
    # The Ops site already holds Help: never twice.
    assert asyncio.run(ask._site_for_answer("ops")) == ("A site", [SITE_PART])


def test_a_failed_help_read_never_breaks_a_sites_assistant(monkeypatch):
    async def broken(index_only=False):
        raise RuntimeError("db down")
    _site(monkeypatch, broken)
    assert asyncio.run(ask._site_for_answer("civil-service-reform")) == ("A site", [SITE_PART])


def _tool(name):
    m = re.search(r'@mcp\.tool\([^)]*\)\s*\n@log_tool_call\s*\nasync def ' + name + r'\(', MCP)
    assert m, f"{name} is not a registered tool"
    nxt = MCP.find("\n@mcp.tool(", m.end())
    return MCP[m.start():nxt if nxt > 0 else len(MCP)]


def test_about_databook_reads_help_through_the_api_and_says_where_help_is_when_it_cannot():
    src = _tool("about_databook")
    assert '_ds_get("/help/parts")' in src
    assert "https://databook.nyc/help" in src and "support@databook.nyc" in src
    assert "wegov" not in src.lower().replace("wegov.nyc's addresses", "")


def test_the_chats_send_questions_about_databook_to_help_and_never_to_the_web():
    sys.path.insert(0, os.path.join(ROOT, "agent"))
    try:
        import scope
        import site_answer
    finally:
        sys.path.pop(0)
    # The chat's areas are the MCP server's groups (agent/scope.py), read at run time: load the
    # map the server publishes, built from its source (agent/tests/server_map.py).
    import importlib.util
    spec = importlib.util.spec_from_file_location("server_map_h", os.path.join(ROOT, "agent", "tests", "server_map.py"))
    server_map = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server_map)
    if not scope.groups_loaded():
        scope.load_groups(server_map.payload())
    for prompt in (scope.SYSTEM_DS, scope.SYSTEM_PROCUREMENT, scope.system_public()):
        assert scope.ABOUT_DATABOOK in prompt
        # Before the scope's out_of_scope rule could refuse it, after the scope paragraph.
        assert prompt.index("Scope: ") < prompt.index(scope.ABOUT_DATABOOK)
    for tools in scope.AREA_TOOLS.values():
        assert "about_databook" in tools
    assert "Never search the web about Databook" in scope.web_rules(2)
    assert "WeGov" not in site_answer.SYSTEM and "Sarapis" in site_answer.SYSTEM
    assert '"Help"' in site_answer.SYSTEM


def test_nothing_databook_publishes_about_itself_names_the_old_operator_as_its_own():
    """The API's own metadata and llms.txt are what a web search finds first."""
    main = open(os.path.join(API, "main.py"), encoding="utf-8").read()
    head = main.split("app = FastAPI(", 1)[1].split("\n)\n", 1)[0]
    assert "WeGov" not in head and "support@databook.nyc" in head
    llms = open(os.path.join(ROOT, "app", "public", "llms.txt"), encoding="utf-8").read()
    assert "Built by WeGov" not in llms and "https://databook.nyc/sites/ops/help" in llms
