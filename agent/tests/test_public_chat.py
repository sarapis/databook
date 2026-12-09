"""The FRONT-END chat on the agent's side (docs/SITE-SHELL-AND-CHAT-PLAN.md §3 A1): a
public charge runs on its own engine, whatever the request asks; its answer carries
no conversation and no tables; settle never saves a conversation; the public scope
offers only its own tools, with the short-answer prompt and a lookup budget of 4."""
import asyncio
import json
import os
import re
import sys

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import chat  # noqa: E402
import scope  # noqa: E402
import service  # noqa: E402
from test_service import KEY, FakeApi, FakeEngine, _events  # noqa: E402

TICKET = {"X-Ask-Ticket": "t" * 40}
PUBLIC_REDEEM = (200, {"charge_id": 9, "person_id": None, "questions_left": 4, "mode": "public",
                       "conversation": None, "model": "default", "models": ["default"]})


class Tabled(FakeEngine):
    """An engine whose answer carries a table, as the Workspace chat's does."""
    def __init__(self, model):
        super().__init__({"type": "answer", "answer": "Short answer.", "model": model, "tools": ["get_renewal_queue"],
                          "removed": [], "out_of_scope": False, "conversation_id": "c1", "turn": 1,
                          "cost_usd": 0.004, "artifacts": [{"title": "a table", "rows": [[1]]}],
                          "_history": [{"role": "user", "parts": [{"text": "history"}]}]})
        self.model = model


def _engines():
    return {"default": Tabled("deepseek/deepseek-v4-flash"), "gemini": Tabled("gemini-3.8-flash"),
            "public": Tabled("deepseek/deepseek-v4-flash")}


def _app(monkeypatch, engines, api):
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    return service.create_app(lambda: engines,
                              http_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(api)))


def test_a_public_charge_runs_on_the_public_engine_whatever_the_request_asks(monkeypatch):
    engines, api = _engines(), FakeApi(redeem=PUBLIC_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert evs[-1]["type"] == "answer" and evs[-1]["model_key"] == "default"
    assert engines["public"].owners == [None], "a public turn is bound to nobody"
    assert engines["default"].owners == [] and engines["gemini"].owners == []
    assert evs[-1]["questions_left"] == 4


def test_a_public_answer_carries_no_conversation_and_no_tables(monkeypatch):
    engines, api = _engines(), FakeApi(redeem=PUBLIC_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    final = evs[-1]
    assert not {"conversation_id", "turn", "artifacts", "_history"} & set(final), sorted(final)
    assert evs[0] == {"type": "start"}, "the stream never names the conversation the engine opened"
    assert "history" not in json.dumps(evs)


def test_settling_a_public_charge_never_saves_a_conversation(monkeypatch):
    engines, api = _engines(), FakeApi(redeem=PUBLIC_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    path, _, body = api.calls[-1]
    assert path == "/ask/settle" and body["outcome"] == "answered"
    assert "conversation" not in body
    assert body["record"]["conversation_id"] is None and body["record"]["turn"] is None


def test_a_public_charge_never_continues_a_conversation(monkeypatch):
    # The api refuses a public ticket with a conversation id before it burns; if one
    # ever came back here anyway, the public engine is still given no conversation.
    engines, api = _engines(), FakeApi(redeem=PUBLIC_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        _events(client.post("/ask/run", json={"question": "q", "conversation_id": "c" * 20}, headers=TICKET))
    assert engines["public"].stored is None and engines["default"].owners == []


def test_a_public_charge_on_any_model_but_the_default_is_refused_and_refunded(monkeypatch):
    redeem = (200, {**PUBLIC_REDEEM[1], "model": "gemini"})
    engines, api = _engines(), FakeApi(redeem=redeem)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert evs[-1]["code"] == "model_not_allowed"
    assert all(not e.owners for e in engines.values())
    assert api.calls[-1][2]["outcome"] == "failed", "refunded"


def test_without_a_public_engine_a_public_charge_is_refunded_not_run_elsewhere(monkeypatch):
    engines = _engines()
    del engines["public"]
    api = FakeApi(redeem=PUBLIC_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert evs[-1]["code"] == "model_unavailable" and engines["default"].owners == []
    assert api.calls[-1][2]["outcome"] == "failed"


def test_a_workspace_charge_never_reaches_the_public_engine(monkeypatch):
    engines = _engines()
    api = FakeApi(redeem=(200, {"charge_id": 9, "person_id": 7, "questions_left": 190,
                                "model": "default", "models": ["default"]}))
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert engines["default"].owners == ["person:7"] and engines["public"].owners == []
    assert evs[-1]["conversation_id"] == "c1" and evs[-1]["artifacts"], "the Workspace chat is unchanged"


def test_the_public_engine_is_built_beside_a_working_default_and_only_then(monkeypatch):
    import openrouter_agent
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setattr(service, "PROVIDER", "openrouter")
    monkeypatch.setattr(service, "MODEL", "deepseek/deepseek-v4-flash")
    monkeypatch.setattr(service.gemini_agent, "gemini_api_key", lambda: None)
    monkeypatch.setattr(openrouter_agent, "openrouter_api_key", lambda: "sk-or-v1-x")
    eng = service.build_engines()["public"]
    assert eng.model == "deepseek/deepseek-v4-flash" and eng.route is None and eng.remember is False
    agent = eng.make_agent()
    assert agent.max_tool_calls == scope.PUBLIC_LOOKUPS == 4
    assert set(agent.allow) == scope.public_tools()
    monkeypatch.setattr(openrouter_agent, "openrouter_api_key", lambda: None)
    assert "public" not in service.build_engines(), "no default engine, no public one"


# ── the public scope ────────────────────────────────────────────────────────

def test_the_public_scope_offers_only_its_own_tools_whatever_allow_is_passed():
    for areas in scope.EVAL_ARMS.values():
        offered = scope.public_tools(areas)
        every = scope.chat_tools(areas)
        assert offered < every and not offered & scope.PUBLIC_EXCLUDED
        make = chat.scoped_agent_factory("deepseek/deepseek-v4-flash", provider="openrouter",
                                         enabled=areas, public=True)
        assert set(make().allow) == offered
        assert set(make(allow=every | {"file_answer", "submit_contract_review"}).allow) == offered


def test_the_public_scope_follows_the_chats_areas():
    assert not scope.public_tools(scope.EVAL_ARMS["ds"]) & (scope.PROCUREMENT_TOOLS - scope.TOOLS)
    assert "get_spending" in scope.public_tools(scope.EVAL_ARMS["procurement"])


def test_no_allowlist_offers_a_tool_that_writes():
    writers = {"file_answer", "submit_contract_review"}
    assert not writers & (scope.TOOLS | scope.PROCUREMENT_TOOLS)


def test_the_public_prompt_names_no_tool_it_does_not_offer_and_asks_for_short_answers():
    for areas in scope.EVAL_ARMS.values():
        prompt = scope.system_public(areas)
        named = set(re.findall(r"\b(?:get|search|find|list)_[a-z_]+\b", prompt))
        assert named and named <= scope.public_tools(areas), sorted(named - scope.public_tools(areas))
        assert "never use more than 4" in prompt and "never use more than six" not in prompt
        assert "at most four short sentences" in prompt and "Never show a table" in prompt


def test_an_engine_that_remembers_nothing_keeps_no_conversation_after_a_turn():
    class Agent:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def ask(self, *a, **k):
            raise RuntimeError("no model here")

    for remember, kept in ((True, 1), (False, 0)):
        eng = chat.ChatEngine(lambda **k: Agent(), model="m", remember=remember)
        final = asyncio.run(eng.turn("q"))
        assert final["type"] == "error" and len(eng.conversations) == kept


class EarlyTables(Tabled):
    """An engine that also sends its table early (design study 2026-11-20, step 7)."""
    async def turn(self, question, conversation_id=None, owner=None, emit=None, **kw):
        await emit({"type": "artifact", "tables": [{"title": "an early table", "rows": [[1]]}]})
        return await super().turn(question, conversation_id, owner=owner, emit=emit, **kw)


def test_a_public_stream_never_carries_an_early_table_and_a_workspace_one_does(monkeypatch):
    engines, api = {"default": EarlyTables("deepseek/deepseek-v4-flash"),
                    "public": EarlyTables("deepseek/deepseek-v4-flash")}, FakeApi(redeem=PUBLIC_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert "artifact" not in [e["type"] for e in evs] and "an early table" not in json.dumps(evs)
    api = FakeApi()
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert [e["type"] for e in evs].count("artifact") == 1
