"""The HTTP face of Ask Databook: one JSON event per line, always ending in an
answer or an error; every question redeemed with the api before any model call
and settled after it; and everything refused when the service is not configured."""
import json
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fastapi.testclient import TestClient  # noqa: E402

import service  # noqa: E402


KEY = "k" * 40
HISTORY_MARK = "MODEL-HISTORY-FOR-THE-API-ONLY"


@pytest.fixture(autouse=True)
def _gate_off_unless_a_test_turns_it_on(monkeypatch):
    monkeypatch.setenv("ASK_GATE", "off")
    monkeypatch.delenv("ASK_API_URL", raising=False)
    monkeypatch.delenv("ASK_AGENT_KEY", raising=False)


class FakeEngine:
    conversations = {}
    model = "deepseek/deepseek-v4-flash"

    def __init__(self, final=None):
        self.final, self.owners = final, []

    async def turn(self, question, conversation_id=None, owner=None, emit=None, stored=None, project=None,
                   web=None):
        self.owners.append(owner)
        self.cid = conversation_id
        self.stored = stored
        self.project = project
        self.web = web
        await emit({"type": "start", "conversation_id": "c1", "turn": 1})
        await emit({"type": "step", "phase": "start", "tool": "get_renewal_queue",
                    "label": "Checking the Renewal Review Queue…"})
        final = self.final or {"type": "answer", "answer": f"echo: {question}", "model": "gemini-3.8-flash",
                               "tools": ["get_renewal_queue"], "removed": [], "out_of_scope": False,
                               "conversation_id": "c1", "turn": 1, "cost_usd": 0.012,
                               "_history": [{"role": "user", "parts": [{"text": HISTORY_MARK}]}]}
        await emit(final)
        return final


class FakeApi:
    """The api's /ask/redeem and /ask/settle, as an httpx transport."""
    def __init__(self, redeem=(200, {"charge_id": 9, "person_id": 7, "questions_left": 12}),
                 settle=(200, {"record_id": 31, "refunded": False})):
        self.redeem, self.settle, self.calls = redeem, settle, []

    def __call__(self, request: httpx.Request):
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path, request.headers.get("x-ask-agent-key"), body))
        status, payload = self.redeem if request.url.path == "/ask/redeem" else self.settle
        return httpx.Response(status, json=payload)


def _gated(monkeypatch, engine, api):
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    return service.create_app(lambda: engine,
                              http_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(api)))


def _events(resp):
    return [json.loads(line) for line in resp.text.splitlines() if line.strip()]


def test_a_question_streams_ndjson_events_ending_in_the_answer():
    with TestClient(service.create_app(lambda: FakeEngine())) as client:
        r = client.post("/ask/run", json={"question": "Which contract ends soonest?"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
        assert r.headers["cache-control"] == "no-store"
        evs = _events(r)
        assert [e["type"] for e in evs] == ["start", "step", "answer"]
        assert evs[-1]["answer"] == "echo: Which contract ends soonest?"
        assert client.get("/health").json()["ok"] is True


def test_with_no_gemini_key_every_question_is_refused_and_health_says_so():
    with TestClient(service.create_app(lambda: None)) as client:
        assert _events(client.post("/ask/run", json={"question": "q"})) == [
            {"type": "error", "code": "not_configured", "message": "Ask Databook is not switched on yet."}]
        h = client.get("/health")
        assert h.status_code == 503 and h.json()["ok"] is False


def test_a_crashing_engine_still_ends_the_stream_with_an_error():
    class Broken(FakeEngine):
        async def turn(self, *a, **k):
            raise RuntimeError("boom")

    with TestClient(service.create_app(lambda: Broken())) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}))
        assert evs == [{"type": "error", "code": "failed",
                        "message": "Something went wrong answering that. Try again."}]
        assert "boom" not in json.dumps(evs)


def test_oversized_input_is_rejected_before_the_engine():
    with TestClient(service.create_app(lambda: FakeEngine())) as client:
        assert client.post("/ask/run", json={"question": "x" * 1001}).status_code == 422
        assert client.post("/ask/run", json={"question": "q", "conversation_id": "c" * 65}).status_code == 422


def test_the_service_publishes_no_api_docs():
    with TestClient(service.create_app(lambda: FakeEngine())) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404, path


# ── the gate (PR 2) ─────────────────────────────────────────────────────────

def test_a_question_without_a_ticket_is_refused_before_the_engine(monkeypatch):
    eng, api = FakeEngine(), FakeApi()
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}))
    assert [e.get("code") for e in evs] == ["no_ticket"] and eng.owners == [] and api.calls == []


def test_a_ticket_is_redeemed_first_the_answer_settled_and_the_record_id_rides_on_the_answer(monkeypatch):
    eng, api = FakeEngine(), FakeApi()
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "Which ends soonest?"},
                                  headers={"X-Ask-Ticket": "t" * 40}))
    assert [e["type"] for e in evs] == ["start", "step", "answer"]
    assert evs[-1]["record_id"] == 31 and evs[-1]["questions_left"] == 12
    assert eng.owners == ["person:7"]                       # conversations are bound to the person
    (p1, k1, b1), (p2, k2, b2) = api.calls
    assert (p1, k1, b1) == ("/ask/redeem", KEY, {"ticket": "t" * 40})
    assert p2 == "/ask/settle" and k2 == KEY and b2["outcome"] == "answered" and b2["charge_id"] == 9
    assert b2["record"]["question"] == "Which ends soonest?" and b2["cost_usd"] == 0.012
    assert "t" * 40 not in json.dumps(b2), "the ticket goes to redeem only"


def test_a_refusal_from_the_api_reaches_the_reader_and_nothing_runs(monkeypatch):
    eng = FakeEngine()
    api = FakeApi(redeem=(409, {"code": "quota_exhausted", "detail": "You have asked 20 questions today."}))
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert evs == [{"type": "error", "code": "quota_exhausted", "message": "You have asked 20 questions today."}]
    assert eng.owners == [] and [c[0] for c in api.calls] == ["/ask/redeem"]


def test_a_broken_api_or_wrong_key_is_unavailable_not_open(monkeypatch):
    for status in (401, 500):
        eng = FakeEngine()
        with TestClient(_gated(monkeypatch, eng, FakeApi(redeem=(status, {"detail": "x"})))) as client:
            evs = _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
        assert [e.get("code") for e in evs] == ["unavailable"] and eng.owners == []


def test_a_failed_turn_is_settled_as_failed_so_the_question_is_refunded(monkeypatch):
    eng = FakeEngine(final={"type": "error", "code": "timeout", "message": "That took too long."})
    api = FakeApi()
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert evs[-1]["code"] == "timeout" and "record_id" not in evs[-1]
    assert api.calls[-1][2] == {"charge_id": 9, "outcome": "failed", "cost_usd": None}


def test_a_timed_out_turn_is_refunded_but_what_it_spent_still_counts(monkeypatch):
    # The question goes back to the person; the dollars stay on the daily ceiling.
    eng = FakeEngine(final={"type": "error", "code": "timeout", "message": "That took too long.", "cost_usd": 0.0035})
    api = FakeApi()
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert api.calls[-1][2] == {"charge_id": 9, "outcome": "failed", "cost_usd": 0.0035}


def test_a_crashing_engine_after_redeem_is_still_settled(monkeypatch):
    class Boom(FakeEngine):
        async def turn(self, *a, **k):
            raise RuntimeError("boom")
    api = FakeApi()
    with TestClient(_gated(monkeypatch, Boom(), api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert evs[-1]["code"] == "failed" and api.calls[-1][2]["outcome"] == "failed"


def test_a_cancelled_turn_is_still_settled_with_what_it_spent(monkeypatch):
    """Review 2026-11-14 M20: a cancelled request (chat.py re-raises a real cancel)
    went past every `except Exception`, so its ticket was never settled and what it
    spent never reached the daily ceiling. The engine raises the cancel as chat.py
    does, carrying its cost; the settle must still reach the api."""
    import asyncio

    class Cancelled(FakeEngine):
        async def turn(self, *a, **k):
            e = asyncio.CancelledError()
            e.cost_usd = 0.0071
            raise e
    api = FakeApi()
    app = _gated(monkeypatch, Cancelled(), api)
    with TestClient(app) as client:
        try:
            client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40})
        except BaseException:   # noqa: BLE001 - the cancel may surface through the test client
            pass
    settles = [b for p, _, b in api.calls if p == "/ask/settle"]
    assert settles == [{"charge_id": 9, "outcome": "failed", "cost_usd": 0.0071}]


@pytest.mark.parametrize("first", ["unreachable", "502"])
def test_a_settle_the_api_did_not_take_is_tried_again(monkeypatch, first):
    """Review 2026-11-10 L11: one failed POST lost the turn's cost and its record."""
    import asyncio

    import gate
    waits, calls = [], []

    async def no_sleep(s):
        waits.append(s)
    monkeypatch.setattr(gate, "_sleep", no_sleep)
    late = []
    monkeypatch.setattr(gate, "_schedule_late", late.append)
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)

    def api(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            if first == "unreachable":
                raise httpx.ConnectError("refused")
            return httpx.Response(502, json={})
        return httpx.Response(200, json={"record_id": 44})
    charge = gate.Charge(9, 7, 3)
    final = {"type": "error", "code": "timeout", "cost_usd": 0.002}

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
            return await gate.settle(charge, final, "q", c)
    assert asyncio.run(go()) == 44
    assert len(calls) == 2 and calls[0] == calls[1] and calls[1]["cost_usd"] == 0.002
    assert waits == [gate.SETTLE_RETRY_WAITS_S[0]]

    # a 4xx (409: already settled) is an answer, never retried; a dead api gives up after the last wait
    calls.clear(), waits.clear()

    def conflict(request):
        calls.append(1)
        return httpx.Response(409, json={})

    async def go2(t):
        async with httpx.AsyncClient(transport=httpx.MockTransport(t)) as c:
            return await gate.settle(charge, final, "q", c)
    assert asyncio.run(go2(conflict)) is None and len(calls) == 1 and waits == []

    def dead(request):
        calls.append(1)
        raise httpx.ConnectError("refused")
    calls.clear()
    assert asyncio.run(go2(dead)) is None
    assert len(calls) == 1 + len(gate.SETTLE_RETRY_WAITS_S) and waits == list(gate.SETTLE_RETRY_WAITS_S)
    # Re-review 2026-11-23 C4: then it is kept and tried again later, never dropped.
    assert len(late) == 1 and late[0]["charge_id"] == 9 and late[0]["cost_usd"] == 0.002
    assert sum(gate.LATE_SETTLE_WAITS_S) > 120, "past the 2-minute filing claim"


def test_a_late_settle_tries_until_the_api_takes_it(monkeypatch):
    """Re-review 2026-11-23 C4: the background retry, past the filing claim."""
    import asyncio

    import gate
    waits, seen = [], []

    async def no_sleep(s):
        waits.append(s)
    monkeypatch.setattr(gate, "_sleep", no_sleep)
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)

    def api(request):
        seen.append(json.loads(request.content))
        return httpx.Response(503 if len(seen) == 1 else 200, json={"record_id": 5})
    real = httpx.AsyncClient
    monkeypatch.setattr(gate.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(api)))
    asyncio.run(gate._late_settle({"charge_id": 9, "outcome": "answered"}))
    assert len(seen) == 2 and seen[1]["charge_id"] == 9 and waits == list(gate.LATE_SETTLE_WAITS_S[:2])


def test_out_of_scope_is_settled_as_such_and_not_filed(monkeypatch):
    eng = FakeEngine(final={"type": "answer", "answer": "I can only answer…", "model": "m", "tools": [],
                            "removed": [], "out_of_scope": True, "conversation_id": "c1", "turn": 1,
                            "cost_usd": 0.003})
    api = FakeApi(settle=(200, {"record_id": None, "refunded": False}))
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert api.calls[-1][2] == {"charge_id": 9, "outcome": "out_of_scope", "cost_usd": 0.003}


def test_without_the_api_url_and_key_the_service_is_not_configured(monkeypatch):
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("GEMINI_API_KEY", "g" * 30)
    assert service.build_engine() is None


def test_the_turn_is_saved_through_settle_and_the_history_never_reaches_the_reader(monkeypatch):
    stored = {"id": "c" * 22, "turns": 2, "history": [{"role": "user", "parts": [{"text": "earlier"}]}]}
    eng = FakeEngine()
    api = FakeApi(redeem=(200, {"charge_id": 9, "person_id": 7, "questions_left": 12, "conversation": stored}))
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        resp = client.post("/ask/run", json={"question": "And then?", "conversation_id": "c" * 22},
                           headers={"X-Ask-Ticket": "t" * 40})
    assert HISTORY_MARK not in resp.text and "_history" not in resp.text
    (_, _, redeem), (_, _, settle) = api.calls
    assert redeem == {"ticket": "t" * 40, "conversation_id": "c" * 22}
    assert eng.stored == stored, "the follow-up continues the api's copy"
    conv = settle["conversation"]
    assert conv["id"] == "c1" and conv["turn"] == 1 and HISTORY_MARK in json.dumps(conv["history"])
    assert conv["entry"] == {"question": "And then?", "answer": "echo: And then?", "removed": [],
                             "out_of_scope": False, "tools": ["get_renewal_queue"], "artifacts": [],
                             "limited": False, "sources": []}
    assert "person" not in json.dumps(conv), "the api takes the person from the charge"


def test_a_failed_turn_saves_nothing_to_the_conversation(monkeypatch):
    eng = FakeEngine(final={"type": "error", "code": "timeout", "message": "That took too long."})
    api = FakeApi()
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert "conversation" not in api.calls[-1][2]


def test_the_image_copies_every_module_the_service_imports():
    """The Dockerfile names its files: a new module left out of it builds fine and
    crashes the service at import, on prod (artifacts.py, phase C)."""
    import ast
    import re
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    copied = set(re.search(r"^COPY (common\.py[^\n]*) \./$", open(os.path.join(here, "Dockerfile")).read(), re.M)
                 .group(1).split())
    local = {f[:-3] for f in os.listdir(here) if f.endswith(".py")}
    todo, seen = ["service"], set()
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        for node in ast.walk(ast.parse(open(os.path.join(here, mod + ".py")).read())):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
            todo += [n.split(".")[0] for n in names if n.split(".")[0] in local]
    missing = sorted(m + ".py" for m in seen if m + ".py" not in copied)
    assert not missing, f"the agent image does not copy {missing}"


def test_a_personal_mcp_key_goes_to_databooks_server_only(monkeypatch):
    import common
    monkeypatch.setenv("DATABOOK_MCP_KEY", "dbk_secret123")
    assert common.headers_for("databook")["Authorization"] == "Bearer dbk_secret123"
    assert "Authorization" not in common.headers_for("govoss"), "never to a third party"
    monkeypatch.delenv("DATABOOK_MCP_KEY")
    assert "Authorization" not in common.headers_for("databook")
    import ast
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    for f in ("gemini_agent.py", "civic_agent.py", "live_reference.py"):
        src = open(os.path.join(here, f)).read()
        assert "headers=UA" not in src and "headers_for(" in src, f


# ── two engines, the model chosen per conversation (owner, 2026-10-11) ───────

class Named(FakeEngine):
    def __init__(self, model, final=None):
        super().__init__(final)
        self.model = model


def _two():
    return {"default": Named("deepseek/deepseek-v4-flash"), "gemini": Named("gemini-3.8-flash")}


def _granted(model="default", models=("default",), **extra):
    return FakeApi(redeem=(200, {"charge_id": 9, "person_id": 7, "questions_left": 190,
                                 "model": model, "models": list(models), **extra}))


def test_both_engines_are_built_side_by_side_deepseek_by_default_and_gemini_for_the_granted(monkeypatch):
    import openrouter_agent
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setattr(service, "PROVIDER", "openrouter")
    monkeypatch.setattr(service, "MODEL", "deepseek/deepseek-v4-flash")
    monkeypatch.setattr(openrouter_agent, "openrouter_api_key", lambda: "sk-or-v1-x")
    monkeypatch.setattr(service.gemini_agent, "gemini_api_key", lambda: "g" * 30)
    engines = service.build_engines()
    assert set(engines) == {"default", "gemini", "public"}
    assert engines["default"].provider == "openrouter" and engines["default"].model == "deepseek/deepseek-v4-flash"
    assert engines["gemini"].provider == "gemini" and engines["gemini"].model == service.GEMINI_MODEL
    # Owner, 2026-10-12: the router is OFF by default (every enabled tool, the model picks);
    # ASK_ROUTER=on brings it back, still on Gemini (service.ROUTER_DEFAULT).
    assert engines["default"].route is None, "router off by default"
    # No Gemini key: the default still runs, Gemini is simply not offered.
    monkeypatch.setattr(service.gemini_agent, "gemini_api_key", lambda: None)
    assert set(service.build_engines()) == {"default", "public"}


def test_a_new_conversation_runs_on_the_default_unless_a_granted_person_chose_gemini(monkeypatch):
    engines, api = _two(), _granted()
    with TestClient(_gated(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert evs[-1]["type"] == "answer" and evs[-1]["model_key"] == "default"
    assert engines["default"].owners == ["person:7"] and engines["gemini"].owners == []
    assert "model" not in api.calls[0][2], "no choice made: the api picks the default"

    engines, api = _two(), _granted("gemini", ("default", "gemini"))
    with TestClient(_gated(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q", "model": "gemini"},
                                  headers={"X-Ask-Ticket": "t" * 40}))
    assert evs[-1]["type"] == "answer" and evs[-1]["model_key"] == "gemini"
    assert engines["gemini"].owners == ["person:7"] and engines["default"].owners == []
    (_, _, redeem), (_, _, settle) = api.calls
    assert redeem["model"] == "gemini"
    assert settle["conversation"]["model"] == "gemini", "the choice is kept with the conversation"


def test_an_ungranted_person_is_refused_gemini_by_the_service_even_if_the_api_names_it(monkeypatch):
    """⚠ Defence in depth: the browser asks for Gemini, and even an api that answered
    with Gemini while listing only the default for this person never gets it run."""
    engines, api = _two(), _granted("gemini", ("default",))
    with TestClient(_gated(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q", "model": "gemini"},
                                  headers={"X-Ask-Ticket": "t" * 40}))
    assert evs == [{"type": "error", "code": "model_not_allowed", "message": service.MODEL_NOT_ALLOWED}]
    assert engines["gemini"].owners == [] and engines["default"].owners == []
    assert api.calls[-1][0] == "/ask/settle" and api.calls[-1][2]["outcome"] == "failed", "refunded"
    # An api naming no models (an older api) allows the default only.
    engines = _two()
    api = FakeApi(redeem=(200, {"charge_id": 9, "person_id": 7, "questions_left": 1, "model": "gemini"}))
    with TestClient(_gated(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q", "model": "gemini"},
                                  headers={"X-Ask-Ticket": "t" * 40}))
    assert evs[-1]["code"] == "model_not_allowed" and engines["gemini"].owners == []
    # The api's own refusal reaches the reader, and nothing runs.
    engines = _two()
    api = FakeApi(redeem=(409, {"code": "model_not_allowed", "detail": "That model is not available."}))
    with TestClient(_gated(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q", "model": "gemini"},
                                  headers={"X-Ask-Ticket": "t" * 40}))
    assert evs[-1]["code"] == "model_not_allowed" and not any(e.owners for e in engines.values())


def test_a_follow_up_runs_on_its_conversations_model_not_the_requests(monkeypatch):
    stored = {"id": "c" * 22, "turns": 1, "history": [], "model": "default"}
    engines, api = _two(), _granted("default", ("default", "gemini"), conversation=stored)
    with TestClient(_gated(monkeypatch, engines, api)) as client:
        _events(client.post("/ask/run", json={"question": "and?", "conversation_id": "c" * 22, "model": "gemini"},
                            headers={"X-Ask-Ticket": "t" * 40}))
    assert engines["default"].owners == ["person:7"] and engines["gemini"].owners == []


def test_a_model_this_service_does_not_run_is_refused_before_the_ticket_is_spent(monkeypatch):
    eng, api = FakeEngine(), _granted("gemini", ("default", "gemini"))
    with TestClient(_gated(monkeypatch, {"default": eng}, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q", "model": "gemini"},
                                  headers={"X-Ask-Ticket": "t" * 40}))
        assert client.post("/ask/run", json={"question": "q", "model": "gpt-5"}).status_code == 422
    assert [e["code"] for e in evs] == ["model_unavailable"] and api.calls == [] and eng.owners == []



def test_the_router_is_off_by_default_and_on_comes_back(monkeypatch):
    """Off since 2026-10-12 (100 right vs 99, 2.7 s faster, 23% cheaper, Google no longer
    reads every question); kept switchable because a new subject area adds tools."""
    import service
    monkeypatch.setattr(service.gemini_agent, "gemini_api_key", lambda: "AIza-x")
    monkeypatch.setattr(service, "_gemini_client", lambda: object())
    monkeypatch.delenv("ASK_ROUTER", raising=False)
    assert service.ROUTER_DEFAULT == "off" and service._router() is None
    monkeypatch.setenv("ASK_ROUTER", "on")
    assert service._router() is not None
    monkeypatch.setenv("ASK_ROUTER", "garbage")
    assert service._router() is None, "anything but 'on' is off"


# ── shutdown (review 2026-11-20 L25) ────────────────────────────────────────

class _Slow(FakeEngine):
    """A turn that runs until the test lets it finish (or is cancelled)."""
    release = None

    async def turn(self, *a, **k):
        await self.release.wait()
        return await super().turn(*a, **k)


def _shutdown_with_a_turn_in_flight(monkeypatch, release_after=None):
    """Start a turn whose reader closed the page (its stream is never read), then shut the
    service down. Returns the settles the api received."""
    import asyncio
    api, eng = FakeApi(), _Slow()
    app = _gated(monkeypatch, eng, api)
    run = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/ask/run")

    async def go():
        eng.release = asyncio.Event()
        async with app.router.lifespan_context(app):
            await run(service.RunIn(question="q"), x_ask_ticket="t" * 40)
            await asyncio.sleep(0.05)                       # redeemed; the turn is running
            if release_after is not None:
                asyncio.get_running_loop().call_later(release_after, eng.release.set)
        # the lifespan has exited: the http client is closed
    asyncio.run(go())
    return [b for p, _, b in api.calls if p == "/ask/settle"]


def test_a_turn_in_flight_at_shutdown_finishes_and_is_settled_before_the_client_closes(monkeypatch):
    """The lifespan closed the http client while a turn whose reader had left was still
    running, so its settle could not be sent: the ticket stayed redeemed and unsettled."""
    settles = _shutdown_with_a_turn_in_flight(monkeypatch, release_after=0.2)
    assert [s["outcome"] for s in settles] == ["answered"]


def test_a_turn_still_running_after_the_drain_is_cancelled_and_settled_as_failed(monkeypatch):
    monkeypatch.setattr(service, "SHUTDOWN_DRAIN_S", 0.1)
    settles = _shutdown_with_a_turn_in_flight(monkeypatch, release_after=None)
    assert settles == [{"charge_id": 9, "outcome": "failed", "cost_usd": None}]


def test_the_containers_stop_grace_outlasts_the_drain():
    import re
    src = open(os.path.join(os.path.dirname(__file__), "..", "..", "docker-compose.yml"), encoding="utf-8").read()
    block = src[src.index("\n  agent:"):src.index("\n  site-compiler:")]
    m = re.search(r"stop_grace_period:\s*(\d+)s", block)
    assert m and int(m.group(1)) > service.SHUTDOWN_DRAIN_S + service.SHUTDOWN_SETTLE_S, \
        "docker's SIGKILL must not cut off the drain"


def test_the_turns_timings_ride_on_the_settle_and_never_reach_the_reader(monkeypatch, caplog):
    final = {"type": "answer", "answer": "echo", "model": "m", "tools": ["get_renewal_queue"], "removed": [],
             "out_of_scope": False, "conversation_id": "c1", "turn": 1, "cost_usd": 0.01,
             "_timings": {"model_ms": [900, 1200], "tool_ms": [["get_renewal_queue", 300]], "turn_ms": 2600}}
    eng = FakeEngine(final=final)
    api = FakeApi()
    with caplog.at_level("INFO", logger="ask"):
        with TestClient(_gated(monkeypatch, eng, api)) as client:
            resp = client.post("/ask/run", json={"question": "a private question"}, headers={"X-Ask-Ticket": "t" * 40})
    assert "_timings" not in resp.text and "model_ms" not in resp.text, "the reader is never sent them"
    settle = api.calls[-1][2]
    assert settle["timings"] == final["_timings"]
    line = next(r.getMessage() for r in caplog.records if "ask timings" in r.getMessage())
    assert '"settle_wait_ms":' in line and "private question" not in line


# ── the one-chat view's topic (docs/ONE-CHAT-PLAN.md S0, §7.3) ─────────────

def _stream(monkeypatch, topic, verdict=None, **extra):
    """A run whose charge says how the api chose the topic; `verdict` stands in for topic.decide."""
    seen = []

    async def check(question, chk):
        import topic as t
        seen.append((question, chk))
        return verdict or t.Verdict(same=False, error="unexpected")
    monkeypatch.setattr(service, "_topic_check", check)
    stored = {"id": "L" * 22, "turns": 3, "history": [], "model": "default"}
    eng = FakeEngine()
    api = _granted("default", ("default",), topic=topic,
                   conversation=None if topic in ("first", "fresh") else stored, **extra)
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q", "conversation_id": "X" * 22},
                                  headers={"X-Ask-Ticket": "t" * 40}))
    settle = api.calls[-1][2]
    return eng, evs, settle, seen


def test_within_the_hour_the_latest_topic_continues_whatever_the_page_names(monkeypatch):
    eng, evs, settle, seen = _stream(monkeypatch, "hour")
    assert eng.cid == "L" * 22 and eng.stored["id"] == "L" * 22, "the api's candidate, not the page's X…"
    assert seen == [], "no model call inside the hour"
    assert settle["timings"]["topic"] == "hour" and evs[-1]["type"] == "answer"


def test_a_new_or_fresh_topic_starts_a_conversation(monkeypatch):
    for topic in ("first", "fresh"):
        eng, _, settle, seen = _stream(monkeypatch, topic)
        assert eng.cid is None and eng.stored is None and seen == []
        assert settle["timings"]["topic"] == topic


def test_after_an_hour_the_check_decides_and_its_cost_is_the_turns(monkeypatch):
    import topic as t
    check = {"title": "DCAS contracts", "question": "Which end soonest?", "answer": "Three end in 2026."}
    eng, _, settle, seen = _stream(monkeypatch, "check", t.Verdict(same=True, cost_usd=0.001), topic_check=check)
    assert seen == [("q", check)] and eng.cid == "L" * 22 and eng.stored["id"] == "L" * 22
    assert settle["timings"]["topic"] == "check_same" and abs(settle["cost_usd"] - 0.013) < 1e-9

    eng, _, settle, _ = _stream(monkeypatch, "check", t.Verdict(same=False, cost_usd=0.001), topic_check=check)
    assert eng.cid is None and eng.stored is None, "NEW: the stored topic never reaches the model"
    assert settle["timings"]["topic"] == "check_new"

    eng, _, settle, _ = _stream(monkeypatch, "check", t.Verdict(same=False, error="timeout"), topic_check=check)
    assert eng.cid is None and settle["timings"]["topic"] == "check_failed", "a failed check is a new topic"


def test_without_a_topic_the_list_view_continues_the_chat_it_named(monkeypatch):
    stored = {"id": "c" * 22, "turns": 1, "history": [], "model": "default"}
    eng, api = FakeEngine(), _granted("default", ("default",), conversation=stored)
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        _events(client.post("/ask/run", json={"question": "and?", "conversation_id": "c" * 22},
                            headers={"X-Ask-Ticket": "t" * 40}))
    assert eng.cid == "c" * 22 and "topic" not in (api.calls[-1][2].get("timings") or {})


def test_a_topic_the_gate_does_not_know_is_ignored(monkeypatch):
    import gate
    assert gate.TOPICS == ("first", "fresh", "hour", "check")
    eng, api = FakeEngine(), _granted("default", ("default",), topic="join-c1")
    with TestClient(_gated(monkeypatch, eng, api)) as client:
        _events(client.post("/ask/run", json={"question": "q"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert "topic" not in (api.calls[-1][2].get("timings") or {})
