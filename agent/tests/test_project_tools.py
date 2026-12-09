"""Project chats on the agent's side (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F): a project
charge gets the site's four read-only tools for its turn, each read through the api with
the charge (never a person or a project named here), the reading-order prompt and the
project chat's budget; a chat with no project gets none of it."""
import asyncio
import json
import os
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import project_tools  # noqa: E402
import scope  # noqa: E402
import service  # noqa: E402
from test_service import KEY, FakeApi, FakeEngine, _events  # noqa: E402


class Agent:
    def __init__(self):
        self.sessions = {"search_contracts": object()}
        self.declarations = []
        self.system = "BASE"
        self.max_tool_calls = 8


def _ctx(http=None, lookups=10):
    return project_tools.ProjectContext("digital-services", "Digital Services", 9, http, lookups)


def test_a_project_turn_offers_the_sites_four_tools_its_reading_order_and_budget():
    a = Agent()
    project_tools.attach(a, _ctx())
    assert [d.name for d in a.declarations] == ["about_this_site", "read_document", "list_questions", "read_question"]
    assert all(isinstance(a.sessions[n], project_tools.ProjectSession) for n in project_tools.NAMES)
    assert a.system.startswith("BASE") and 'about the project "Digital Services"' in a.system
    assert "about_this_site first" in a.system and "volunteer contribution" in a.system
    assert a.max_tool_calls == 10
    clash = Agent()
    clash.sessions["read_document"] = object()
    with pytest.raises(RuntimeError):
        project_tools.attach(clash, _ctx())


def test_a_read_goes_to_the_api_with_the_charge_only(monkeypatch):
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    seen = []

    def api(request):
        seen.append((request.url.path, request.headers.get("x-ask-agent-key"), json.loads(request.content)))
        body = json.loads(request.content)
        if body["name"] == "read_question":
            return httpx.Response(200, json={"error": "There is no question 99 on this site."})
        return httpx.Response(200, json={"text": "Digital Services: 6 documents"})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as http:
            s = project_tools.ProjectSession(_ctx(http))
            ok = await s.call_tool("about_this_site", {})
            bad = await s.call_tool("read_question", {"number": 99})
            return ok, bad
    ok, bad = asyncio.run(go())
    assert ok.content[0].text == "Digital Services: 6 documents" and ok.isError is False
    assert bad.isError is True and "no question 99" in bad.content[0].text
    assert seen[0] == ("/ask/project-tool", KEY, {"charge_id": 9, "name": "about_this_site", "args": {}})
    assert "digital-services" not in json.dumps(seen), "the api takes the project from the charge"


def test_an_unreachable_api_is_an_error_result_never_a_crash(monkeypatch):
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)

    def down(request):
        raise httpx.ConnectError("down")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(down)) as http:
            return await project_tools.ProjectSession(_ctx(http)).call_tool("about_this_site", {})
    r = asyncio.run(go())
    assert r.isError is True and "could not be read" in r.content[0].text


def _app(monkeypatch, engine, api):
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    return service.create_app(lambda: engine,
                              http_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(api)))


def test_the_service_gives_a_project_charge_its_project_and_a_plain_one_none(monkeypatch):
    eng = FakeEngine()
    api = FakeApi(redeem=(200, {"charge_id": 9, "person_id": 7, "questions_left": 12, "model": "default",
                                "models": ["default"], "project": "digital-services",
                                "project_name": "Digital Services", "project_lookups": 10}))
    with TestClient(_app(monkeypatch, eng, api)) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    p = eng.project
    assert (p.slug, p.name, p.charge_id, p.lookups) == ("digital-services", "Digital Services", 9, 10)
    eng = FakeEngine()
    with TestClient(_app(monkeypatch, eng, FakeApi())) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert eng.project is None


def test_the_service_offers_the_web_only_when_the_charge_allows_it_and_a_key_is_set(monkeypatch):
    """Web search (W1): the api decides who (redeem's web_lookups); the service only builds the
    context, and without EXA_API_KEY it offers nothing rather than failing the question."""
    web_charge = {"charge_id": 9, "person_id": 7, "questions_left": 12, "model": "default",
                  "models": ["default"], "web_lookups": 5}
    monkeypatch.setenv("EXA_API_KEY", "exa-test")
    for redeem, expect in ((web_charge, 5), ({**web_charge, "web_lookups": None}, None),
                           ({**web_charge, "web_lookups": "5"}, None)):
        eng = FakeEngine()
        with TestClient(_app(monkeypatch, eng, FakeApi(redeem=(200, redeem)))) as client:
            _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
        assert (eng.web.lookups if eng.web else None) == expect
    monkeypatch.delenv("EXA_API_KEY")
    eng = FakeEngine()
    with TestClient(_app(monkeypatch, eng, FakeApi(redeem=(200, web_charge)))) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert eng.web is None


def test_the_project_paragraph_names_only_tools_a_project_turn_offers():
    import re
    named = set(re.findall(r"\b(?:get|search|list|read|about)_[a-z_]+\b", scope.project_rules("X", "x")))
    assert named <= set(project_tools.NAMES), named - set(project_tools.NAMES)


# ── W0 (2026-10-26): the site is read when it helps, and once per chat ─────

def test_the_site_overview_is_read_once_per_chat():
    import citations
    import common
    first = Agent()
    project_tools.attach(first, _ctx())
    assert not getattr(first, "done_calls", None)
    assert "Read about_this_site first when the question is about the project" in first.system
    earlier = citations.tagged("S1", {"kind": "site", "title": "Digital Services: about this site",
                                      "link": "https://databook.nyc/sites/digital-services", "version": 3}, "About")
    later = Agent()
    project_tools.attach(later, _ctx(), prior_results=[earlier])
    assert later.done_calls == {common.call_key("about_this_site", {})}
    assert "You read about_this_site earlier in this chat" in later.system
    # A document read earlier does not count as the overview.
    doc = citations.tagged("S1.1", {"kind": "document", "title": "Review", "version": 3}, "x")
    other = Agent()
    project_tools.attach(other, _ctx(), prior_results=[doc])
    assert not getattr(other, "done_calls", None)


def test_a_question_about_city_records_goes_straight_to_databooks_tools():
    rules = scope.project_rules("Digital Services", "digital-services")
    assert "When the question is about City records alone" in rules and "go \\\nstraight" not in rules
    assert "straight to Databook's tools" in rules
    assert "Never end with a list of sources or links" in rules


def test_both_scopes_read_the_contract_first_and_use_what_they_read():
    for system in (scope.SYSTEM_DS, scope.SYSTEM_PROCUREMENT):
        assert "read it with get_contract_details before searching further" in system
        assert "performance evaluations, Doing Business" in system
