"""The OpenRouter arm (openrouter_agent.py, 2026-10-08): the same loop contract as
GeminiAgent (tool results, lookup budget, stop tools, data tables, grounding) on
OpenRouter's OpenAI-compatible API. Stub HTTP (httpx.MockTransport) and stub MCP
sessions throughout: no network, no key, no spend."""
import asyncio
import json
import logging
import os
import sys
from types import SimpleNamespace

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from google.genai import types  # noqa: E402

import chat  # noqa: E402
import gemini_agent  # noqa: E402
import openrouter_agent  # noqa: E402
import router  # noqa: E402
import scope  # noqa: E402

KEY = "sk-or-v1-THIS-KEY-MUST-NEVER-BE-LOGGED"
MODEL = "deepseek/deepseek-v4-flash"
TOOL_TEXT = "- DEPARTMENT OF SOCIAL SERVICES: 125 contracts, $167.7M committed"
TABLE = {"kind": "table", "id": "t1", "title": "Contracts",
         "columns": [{"key": "agency", "label": "Agency", "format": "text"}],
         "rows": [{"agency": "Social Services", "agency__text": "Social Services"}],
         "total_rows": 1, "source_url": "https://databook.nyc/research/digital-reform/contracts"}


def completion(content=None, tool_calls=(), usage=None, **msg):
    m = {"role": "assistant", "content": content, **msg}
    if tool_calls:
        m["tool_calls"] = [{"id": f"call_{i}", "type": "function",
                            "function": {"name": n, "arguments": json.dumps(a)}}
                           for i, (n, a) in enumerate(tool_calls)]
    u = {"prompt_tokens": 1000, "completion_tokens": 100,
         "prompt_tokens_details": {"cached_tokens": 200}, "cost": 0.0012}
    return {"id": "gen-1", "model": MODEL, "usage": u if usage is None else usage,
            "choices": [{"finish_reason": "tool_calls" if tool_calls else "stop", "message": m}]}


class Transport:
    """Plays OpenRouter responses in order; records every request."""
    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def __call__(self, request):
        self.requests.append(request)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        status, body, *headers = r if isinstance(r, tuple) else (200, r)
        return httpx.Response(status, json=body, headers=headers[0] if headers else None)

    def bodies(self):
        return [json.loads(r.content) for r in self.requests]


class Session:
    def __init__(self, tables=()):
        self.ran, self.tables = [], list(tables)

    async def call_tool(self, name, args):
        self.ran.append((name, args))
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=TOOL_TEXT)], isError=False,
                               structuredContent={"result": TOOL_TEXT, "artifacts": self.tables})


async def no_sleep(_s):
    return None


def make(transport, session=None, data=True, **kw):
    kw.setdefault("sleep", no_sleep)      # a retry's backoff never slows the suite
    client = httpx.AsyncClient(transport=httpx.MockTransport(transport))
    a = openrouter_agent.OpenRouterAgent(model=kw.pop("model", MODEL), client=client, api_key=KEY,
                                         system=scope.SYSTEM_DS, stop_tools=[scope.OUT_OF_SCOPE], **kw)
    session = session or Session()
    a.sessions = {"get_renewal_queue": session, "get_agency_digital_profile": session}
    a.data_tools = set(a.sessions) if data else set()
    a.declarations = [types.FunctionDeclaration(
        name=n, description="d", parameters_json_schema={"type": "object", "properties": {"agency": {"type": "string"}}})
        for n in a.sessions]
    return a


class Entered:
    def __init__(self, agent):
        self.agent = agent

    async def __aenter__(self):
        return self.agent

    async def __aexit__(self, *e):
        return False


def test_a_tool_call_is_run_answered_by_id_and_the_answer_comes_back():
    t = Transport(completion(tool_calls=[("get_agency_digital_profile", {"agency": "Social Services"})]),
                  completion("Social Services holds 125 contracts."))
    s, events = Session(), []

    async def on(ev):
        events.append(ev)
    a = asyncio.run(make(t, s).ask("How many?", on_event=on))
    assert a.grounded == "Social Services holds 125 contracts." and a.stop_reason == "end_turn"
    assert s.ran == [("get_agency_digital_profile", {"agency": "Social Services"})]
    tool_events = [e for e in events if e["type"] == "tool"]
    assert [e["phase"] for e in tool_events] == ["start", "end"] and tool_events[1]["ok"] is True
    first, second = t.bodies()
    assert first["model"] == MODEL and first["tool_choice"] == "auto" and first["usage"] == {"include": True}
    assert first["messages"][0] == {"role": "system", "content": scope.SYSTEM_DS}
    names = {x["function"]["name"] for x in first["tools"]}
    assert names == {"get_renewal_queue", "get_agency_digital_profile", "out_of_scope"}
    assert all(x["type"] == "function" and x["function"]["parameters"]["type"] == "object" for x in first["tools"])
    assert second["messages"][-1] == {"role": "tool", "tool_call_id": "call_0", "content": TOOL_TEXT}
    req = t.requests[0]
    assert str(req.url) == openrouter_agent.URL
    assert req.headers["HTTP-Referer"] == "https://databook.nyc" and req.headers["X-Title"] == "Databook"
    assert req.headers["Authorization"] == f"Bearer {KEY}"
    # The history excludes the system prompt and is plain JSON, as the api stores it.
    assert a.history[0] == {"role": "user", "content": "How many?"} and json.loads(json.dumps(a.history)) == a.history


def test_past_the_lookup_budget_nothing_runs_the_model_is_told_and_tools_are_switched_off():
    calls = [("get_renewal_queue", {"limit": i}) for i in range(3)]
    t = Transport(completion(tool_calls=calls), completion("DSS has 125 contracts; I did not check the rest."))
    s = Session()
    a = asyncio.run(make(t, s, max_tool_calls=2).ask("q"))
    assert len(s.ran) == 2 and a.limited and len(a.tool_calls) == 2
    first, second = t.bodies()
    assert first["tool_choice"] == "auto" and second["tool_choice"] == "none"
    told = [m for m in second["messages"] if m["role"] == "tool"]
    assert len(told) == 3, "every call is answered by its id"
    assert told[-1]["tool_call_id"] == "call_2" and told[-1]["content"].startswith("not run:")


def test_the_time_budget_also_stops_lookups():
    clock = [0.0]

    class Slow(Session):
        async def call_tool(self, name, args):
            clock[0] += 25
            return await super().call_tool(name, args)
    # Distinct arguments: an identical lookup is answered free (common.REPEATED).
    t = Transport(completion(tool_calls=[("get_renewal_queue", {"limit": 1})]),
                  completion(tool_calls=[("get_renewal_queue", {"limit": 2})]),
                  completion(tool_calls=[("get_renewal_queue", {"limit": 3})]), completion("Answer."))
    s = Slow()
    a = asyncio.run(make(t, s, tool_budget_s=40, clock=lambda: clock[0]).ask("q"))
    assert len(s.ran) == 2 and a.limited and t.bodies()[-1]["tool_choice"] == "none"


def test_a_stop_tool_ends_the_turn_and_nothing_else_runs():
    t = Transport(completion(tool_calls=[("out_of_scope", {"topic": "schools"}), ("get_renewal_queue", {})]))
    s = Session()
    a = asyncio.run(make(t, s).ask("How are the schools?"))
    assert a.stop_reason == "stop:out_of_scope" and s.ran == [] and len(t.requests) == 1
    assert a.tool_calls == [("out_of_scope", {"topic": "schools"})]
    replies = [m for m in a.history if m["role"] == "tool"]
    assert [(m["tool_call_id"], m["content"]) for m in replies] == [("call_0", "noted"),
                                                                    ("call_1", "not run: the turn ended")]


def test_the_grounding_check_removes_an_unbacked_figure_and_the_tables_are_kept():
    t = Transport(completion(tool_calls=[("get_renewal_queue", {})]),
                  completion("Social Services holds 125 contracts. It spends $999.9M on them."))
    a = asyncio.run(make(t, Session(tables=[TABLE])).ask("q"))
    assert "125 contracts" in a.grounded and "$999.9M" not in a.grounded
    assert a.removed == [("It spends $999.9M on them.", ["$999.9M"])]
    assert len(a.artifacts) == 1 and a.artifacts[0]["tool"] == "get_renewal_queue"
    assert a.artifacts[0]["call"] == {"tool": "get_renewal_queue", "args": {}}, "A1: the lookup is recorded"
    # A server not in artifacts.DATA_SERVERS (govoss.cat) never contributes a table.
    t2 = Transport(completion(tool_calls=[("get_renewal_queue", {})]), completion("Done."))
    assert asyncio.run(make(t2, Session(tables=[TABLE]), data=False).ask("q")).artifacts == []


def test_data_collection_deny_is_always_sent_and_cannot_be_overridden():
    t = Transport(completion("Hello."))
    asyncio.run(make(t, provider={"data_collection": "allow", "sort": "price"}).ask("q"))
    assert t.bodies()[0]["provider"] == {"data_collection": "deny", "sort": "price"}
    with pytest.raises(ValueError):
        openrouter_agent.OpenRouterAgent(model="qwen/qwen3.7-flash:free", api_key=KEY)
    agent = chat.scoped_agent_factory(MODEL, provider="openrouter")()
    assert agent._body([], [], False)["provider"] == {"data_collection": "deny"}


def test_reasoning_is_sent_only_when_set_and_the_servers_default_to_both():
    t = Transport(completion("Hello."))
    asyncio.run(make(t, reasoning={"enabled": False}).ask("q"))
    assert t.bodies()[0]["reasoning"] == {"enabled": False}
    t2 = Transport(completion("Hello."))
    asyncio.run(make(t2).ask("q"))
    assert "reasoning" not in t2.bodies()[0], "unset: the model's default, as the chat has always run"
    agent = openrouter_agent.OpenRouterAgent(model=MODEL, api_key=KEY)
    assert set(agent.servers) == {"databook", "govoss"}
    one = openrouter_agent.OpenRouterAgent(model=MODEL, api_key=KEY, servers={"databook": "http://mcp:8082/mcp"})
    assert list(one.servers) == ["databook"]


def test_usage_and_the_reported_cost_are_parsed_and_priced_when_not_reported():
    t = Transport(completion(tool_calls=[("get_renewal_queue", {})]), completion("Done."))
    a = asyncio.run(make(t).ask("q"))
    assert a.usage == {"input_tokens": 1600, "output_tokens": 200, "cache_read_input_tokens": 400}
    assert a.cost_usd == pytest.approx(0.0024)
    bare = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
    t = Transport(completion("Done.", usage=bare))
    assert asyncio.run(make(t).ask("q")).cost_usd == pytest.approx(0.013 + 1.28)
    t = Transport(completion("Done.", usage=bare))
    # Review 2026-11-10 L11: an unpriced model was recorded as None, settled as $0. It is
    # charged at the highest rates on file (gemini-3.5-flash's $1.50 / $9.00 today).
    hi_in = max(p[0] for p in list(openrouter_agent.PRICES.values()) + list(gemini_agent.PRICES.values()))
    hi_out = max(p[1] for p in list(openrouter_agent.PRICES.values()) + list(gemini_agent.PRICES.values()))
    assert asyncio.run(make(t, model="someone/unpriced").ask("q")).cost_usd == pytest.approx(hi_in + hi_out)
    assert hi_in + hi_out > 0


def test_reasoning_text_is_never_kept_but_encrypted_reasoning_is():
    details = [{"type": "reasoning.text", "text": "SECRET-THOUGHT"}, {"type": "reasoning.encrypted", "data": "abc"}]
    t = Transport(completion(tool_calls=[("get_renewal_queue", {})], reasoning="SECRET-THOUGHT",
                             reasoning_details=details), completion("Done."))
    a = asyncio.run(make(t).ask("q"))
    # Sent back whole within the turn (some models need it with their tool calls) ...
    assert t.bodies()[1]["messages"][2]["reasoning_details"] == details
    # ... but never kept.
    assert "SECRET-THOUGHT" not in json.dumps(a.history)
    assert a.history[1]["reasoning_details"] == [{"type": "reasoning.encrypted", "data": "abc"}]



def _reader(ev):
    """An event as a reader gets it: service.py strips the api's `_` keys (_timings)."""
    return {k: v for k, v in ev.items() if not k.startswith("_")}

@pytest.mark.parametrize("failure", [(429, {"error": {"code": 429, "message": f"rate limited for {KEY}"}}),
                                     (502, {"error": {"code": 502, "message": "provider down"}}),
                                     (200, {"error": {"code": 500, "message": "upstream error"}}),
                                     (503, "not json"),
                                     httpx.ConnectError(f"cannot reach openrouter with {KEY}")])
def test_an_openrouter_failure_is_a_clean_failed_event_and_never_shows_the_key(failure, caplog):
    def transport(request):
        if isinstance(failure, Exception):
            raise failure
        status, body = failure
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)
    with pytest.raises(openrouter_agent.OpenRouterError) as e:
        asyncio.run(make(transport).ask("q"))
    assert KEY not in str(e.value) and KEY not in repr(e.value) and e.value.__cause__ is None
    caplog.set_level(logging.DEBUG)
    eng = chat.ChatEngine(lambda: Entered(make(transport)), model=MODEL, provider="openrouter")
    ev = asyncio.run(eng.turn("q"))
    assert _reader(ev) == {"type": "error", "code": "failed", "message": "Something went wrong answering that. Try again.",
                  "cost_usd": 0.0}   # no model call completed, so nothing was spent
    assert "ask turn failed: OpenRouterError" in caplog.text and KEY not in caplog.text
    assert KEY not in repr(make(transport))


def test_no_key_is_a_clean_failure(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(openrouter_agent, "openrouter_api_key", lambda: None)
    a = make(Transport())
    a._key = None
    with pytest.raises(openrouter_agent.OpenRouterError, match="no OpenRouter key"):
        asyncio.run(a.ask("q"))


def test_the_chat_runs_on_openrouter_and_a_follow_up_continues_from_the_stored_copy():
    t1 = Transport(completion(tool_calls=[("get_renewal_queue", {})]), completion("DSS has 125 contracts."))
    t2 = Transport(completion("Those 125 contracts carry $167.7M."))
    agents = iter([make(t1, Session(tables=[TABLE])), make(t2)])
    eng = chat.ChatEngine(lambda: Entered(next(agents)), model=MODEL, provider="openrouter")
    first = asyncio.run(eng.turn("Which agency has the most?"))
    assert first["type"] == "answer" and first["cost_usd"] == pytest.approx(0.0024)
    assert first["artifacts"] and first["tools"] == ["get_renewal_queue"]
    stored = json.loads(json.dumps({"history": first["_history"], "turns": first["turn"]}))   # through Postgres
    eng2 = chat.ChatEngine(lambda: Entered(next(agents)), model=MODEL, provider="openrouter")
    second = asyncio.run(eng2.turn("How much?", first["conversation_id"], owner="person:7", stored=stored))
    assert second["type"] == "answer" and second["turn"] == 2 and second["removed"] == []
    sent = t2.bodies()[0]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "tool", "assistant", "user"]
    assert router.earlier_questions(chat.load_history(stored["history"], "openrouter")) == ["Which agency has the most?"]
    assert chat.called_tools(stored["history"]) == {"get_renewal_queue"}


def test_the_window_and_results_read_an_openrouter_history():
    hist = []
    for i in range(3):
        hist += [{"role": "user", "content": f"q{i}"},
                 {"role": "assistant", "tool_calls": [{"id": "c", "type": "function",
                                                       "function": {"name": "get_renewal_queue", "arguments": "{}"}}]},
                 {"role": "tool", "tool_call_id": "c", "content": f"r{i}"},
                 {"role": "assistant", "content": f"a{i}"}]
    assert chat.window(hist, 2) == hist[4:] and chat.results_from_history(chat.window(hist, 2)) == ["r1", "r2"]


def _old_dump_history(contents):
    """chat.dump_history as it stood before the OpenRouter arm (origin/main 363c89f6)."""
    out = []
    for c in contents:
        d = c.model_dump(mode="json", exclude_none=True)
        d["parts"] = [p for p in d.get("parts", []) if not (p.get("thought") and not p.get("thought_signature"))]
        out.append(d)
    return out


def test_geminis_history_path_is_byte_identical_and_a_foreign_history_is_dropped_not_converted():
    contents = [types.Content(role="user", parts=[types.Part(text="Which agency?")]),
                types.Content(role="model", parts=[types.Part(text="thinking", thought=True),
                                                   types.Part(function_call=types.FunctionCall(name="get_renewal_queue", args={}),
                                                              thought_signature=b"sig")]),
                types.Content(role="user", parts=[types.Part.from_function_response(
                    name="get_renewal_queue", response={"result": TOOL_TEXT})]),
                types.Content(role="model", parts=[types.Part(text="DSS.")]),
                types.Content(role="model")]                          # a content with no parts
    dumped = chat.dump_history(contents)
    assert json.dumps(dumped) == json.dumps(_old_dump_history(contents))
    back = chat.load_history(json.loads(json.dumps(dumped)))
    assert back == [types.Content.model_validate(d) for d in dumped] and len(back) == 5
    assert chat.results_from_history(back) == [TOOL_TEXT] and chat.called_tools(back) == {"get_renewal_queue"}
    assert router.earlier_questions(back) == ["Which agency?"]
    openai = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
    assert chat.load_history(openai, "gemini") == [], "an OpenRouter history never reaches Gemini"
    assert chat.load_history(dumped, "openrouter") == [], "a Gemini history never reaches OpenRouter"
    assert chat.load_history(openai, "openrouter") == openai
    with pytest.raises(ValueError):
        chat.ChatEngine(lambda: None, model="m", provider="openai")


def test_the_eval_takes_the_openrouter_arm_and_prices_its_dry_run():
    pytest.importorskip("anthropic")   # run_eval drives the Claude arm too; not in the service image (CI's agent step)
    import run_eval
    assert run_eval.agent_model("openrouter", MODEL) == MODEL
    lo, hi = run_eval.estimate(10, "openrouter", MODEL, "gemini-3.5-flash")
    assert 0 < lo < hi
    assert run_eval.estimate(10, "openrouter", "someone/unpriced", "gemini-3.5-flash") is None
    path = run_eval.results_path("x", MODEL, "gemini-3.5-flash")
    assert os.path.dirname(path).endswith("results") and "deepseek_deepseek-v4-flash" in os.path.basename(path)
    with pytest.raises(SystemExit):
        run_eval.make_agent("openrouter", None)


def test_the_default_model_is_deepseek_on_openrouter_and_refused_without_a_key_or_a_paid_id(monkeypatch):
    """Owner, 2026-10-11: DeepSeek V4 Flash through OpenRouter is the chat's default."""
    import service
    monkeypatch.setenv("ASK_GATE", "off")
    if not os.environ.get("ASK_PROVIDER") and not os.environ.get("ASK_MODEL"):
        assert service.PROVIDER == "openrouter" and service.MODEL == MODEL, "the default is DeepSeek V4 Flash"
        assert service.GEMINI_MODEL == "gemini-3.8-flash", "the granted model is Gemini 3.8 Flash"
    monkeypatch.setattr(service, "PROVIDER", "openrouter")
    monkeypatch.setattr(service, "MODEL", MODEL)
    monkeypatch.setattr(openrouter_agent, "openrouter_api_key", lambda: None)
    assert service.build_engine() is None, "no key: not_configured"
    monkeypatch.setattr(openrouter_agent, "openrouter_api_key", lambda: KEY)
    for bad in ("gemini-3.8-flash", "qwen/qwen3.7-flash:free"):
        monkeypatch.setattr(service, "MODEL", bad)
        assert service.build_engine() is None, bad
    monkeypatch.setattr(service, "MODEL", MODEL)
    monkeypatch.setattr(service.gemini_agent, "gemini_api_key", lambda: None)
    eng = service.build_engine()
    assert eng is not None and eng.provider == "openrouter" and eng.route is None
    assert isinstance(eng.make_agent(), openrouter_agent.OpenRouterAgent)
    monkeypatch.setattr(service, "PROVIDER", "openai")
    assert service.build_engine() is None


# ── retries (2026-10-11): one 429 or 502 used to fail the reader's question ──────

class Sleeps:
    """Records each backoff and advances a fake clock by it."""
    def __init__(self):
        self.now, self.waits = 0.0, []

    def clock(self):
        return self.now

    async def __call__(self, s):
        self.waits.append(s)
        self.now += s


def _retrying(t, **kw):
    sleeps = Sleeps()
    return make(t, sleep=sleeps, clock=sleeps.clock, rng=lambda: 0.0, **kw), sleeps


def test_a_429_then_200_succeeds_after_one_retry_logged_without_content_or_key(caplog):
    caplog.set_level(logging.DEBUG)
    t = Transport((429, {"error": {"code": 429, "message": f"slow down {KEY}"}}), completion("DSS has 125 contracts."))
    agent, sleeps = _retrying(t)
    a = asyncio.run(agent.ask("PRIVATE QUESTION"))
    assert a.raw == "DSS has 125 contracts." and len(t.requests) == 2
    assert sleeps.waits == [1.0], "backoff starts at ~1 s"
    retry_logs = [r for r in caplog.records if "retry" in r.getMessage()]
    assert [r.levelname for r in retry_logs] == ["WARNING"]
    assert "429" in retry_logs[0].getMessage() and "1 of 2" in retry_logs[0].getMessage()
    assert KEY not in caplog.text and "PRIVATE QUESTION" not in caplog.text and "slow down" not in caplog.text


def test_three_502s_fail_after_two_retries_with_the_clean_failed_event(caplog):
    caplog.set_level(logging.DEBUG)
    bad = (502, {"error": {"code": 502, "message": "provider down"}})
    t = Transport(bad, bad, bad)
    agent, sleeps = _retrying(t)
    eng = chat.ChatEngine(lambda: Entered(agent), model=MODEL, provider="openrouter")
    ev = asyncio.run(eng.turn("q"))
    assert _reader(ev) == {"type": "error", "code": "failed", "message": "Something went wrong answering that. Try again.",
                  "cost_usd": 0.0}
    assert len(t.requests) == 1 + openrouter_agent.MAX_RETRIES == 3
    assert sleeps.waits == [1.0, 2.0], "exponential"
    assert KEY not in caplog.text


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404])
def test_a_4xx_other_than_429_is_never_retried(status):
    t = Transport((status, {"error": {"code": status, "message": "no"}}), completion("never reached"))
    agent, sleeps = _retrying(t)
    with pytest.raises(openrouter_agent.OpenRouterError):
        asyncio.run(agent.ask("q"))
    assert len(t.requests) == 1 and sleeps.waits == []


def test_a_timeout_before_any_response_is_retried():
    t = Transport(httpx.ConnectTimeout("connect"), httpx.ReadTimeout("read"), completion("DSS has 125 contracts."))
    agent, sleeps = _retrying(t)
    assert asyncio.run(agent.ask("q")).raw == "DSS has 125 contracts."
    assert len(t.requests) == 3 and sleeps.waits == [1.0, 2.0]


def test_a_connection_dropped_mid_response_is_retried_once_only():
    # The CSR eval's one error (2026-10-28) was a ReadError: never retried. Once only: the call
    # may already have been run (and billed) when the connection dropped.
    t = Transport(httpx.ReadError("dropped"), completion("DSS has 125 contracts."))
    agent, sleeps = _retrying(t)
    assert asyncio.run(agent.ask("q")).raw == "DSS has 125 contracts."
    assert len(t.requests) == 2 and sleeps.waits == [1.0]
    t2 = Transport(httpx.ReadError("dropped"), httpx.RemoteProtocolError("closed"), completion("never reached"))
    agent2, _ = _retrying(t2)
    with pytest.raises(openrouter_agent.OpenRouterError):
        asyncio.run(agent2.ask("q"))
    assert len(t2.requests) == 2


def test_jitter_stretches_the_backoff_by_at_most_half():
    t = Transport((503, {}), (503, {}), completion("ok"))
    sleeps = Sleeps()
    asyncio.run(make(t, sleep=sleeps, clock=sleeps.clock, rng=lambda: 0.999).ask("q"))
    assert 1.0 <= sleeps.waits[0] < 1.5 and 2.0 <= sleeps.waits[1] < 3.0


@pytest.mark.parametrize("header,wait", [("3", 3.0), ("120", openrouter_agent.RETRY_AFTER_CAP_S),
                                         ("Wed, 21 Oct 2026 07:28:00 GMT", 1.0)])
def test_retry_after_is_honoured_and_capped(header, wait):
    t = Transport((429, {"error": {"code": 429, "message": "x"}}, {"Retry-After": header}), completion("ok"))
    agent, sleeps = _retrying(t)
    asyncio.run(agent.ask("q"))
    assert sleeps.waits == [wait]


def test_retries_stop_when_the_turns_time_would_run_out():
    bad = (502, {"error": {"code": 502, "message": "down"}})
    # deadline 7.5: the first retry (wait 1 + a 5 s attempt = 6) fits; the second
    # (from t=1: wait 2 + 5 = 8) would not, so it is never started.
    t = Transport(bad, bad, completion("never reached"))
    agent, sleeps = _retrying(t)
    agent.deadline = 7.5
    with pytest.raises(openrouter_agent.OpenRouterError):
        asyncio.run(agent.ask("q"))
    assert len(t.requests) == 2 and sleeps.waits == [1.0]
    # A Retry-After that would cross the deadline is not waited out either.
    t = Transport((429, {"error": {"code": 429, "message": "x"}}, {"Retry-After": "10"}), completion("no"))
    agent, sleeps = _retrying(t)
    agent.deadline = 12.0
    with pytest.raises(openrouter_agent.OpenRouterError):
        asyncio.run(agent.ask("q"))
    assert len(t.requests) == 1 and sleeps.waits == []


def test_the_chat_gives_the_agent_its_turns_deadline():
    # A 5 s turn has no room for a 1 s wait plus a 5 s attempt: the 502 fails at once.
    t = Transport((502, {"error": {"code": 502, "message": "down"}}), completion("never reached"))
    agent = make(t, rng=lambda: 0.0)
    eng = chat.ChatEngine(lambda: Entered(agent), model=MODEL, provider="openrouter", timeout_s=5)
    assert asyncio.run(eng.turn("q"))["code"] == "failed"
    assert len(t.requests) == 1
    assert agent.deadline is not None and agent.deadline - agent.clock() <= 5


# ── a turn that times out still counts what it spent (2026-10-11) ───────────────

class Hangs(Transport):
    """Plays its responses, then never answers (the turn times out waiting)."""
    async def __call__(self, request):
        if not self.responses:
            self.requests.append(request)
            await asyncio.sleep(30)
        return super().__call__(request)


def _timed_out(t):
    eng = chat.ChatEngine(lambda: Entered(make(t)), model=MODEL, provider="openrouter", timeout_s=0.3)
    return asyncio.run(eng.turn("q"))


def test_a_turn_that_times_out_after_two_model_calls_settles_their_summed_cost():
    first = completion(tool_calls=[("get_renewal_queue", {})],
                       usage={"prompt_tokens": 900, "completion_tokens": 50, "cost": 0.0012})
    second = completion(tool_calls=[("get_agency_digital_profile", {"agency": "DSS"})],
                        usage={"prompt_tokens": 1900, "completion_tokens": 80, "cost": 0.0023})
    ev = _timed_out(Hangs(first, second))
    # The third call was cut off mid-flight: charged its worst case on top (review 2026-11-14 M20).
    assert ev["code"] == "timeout" and ev["cost_usd"] == pytest.approx(0.0035 + CUT_OFF)


# What a model call cut off mid-flight is charged on this model (review 2026-11-14 M20).
CUT_OFF = openrouter_agent.charged_usd(MODEL, gemini_agent.CUT_OFF_USAGE)


def test_a_turn_cut_off_before_any_call_completes_is_charged_the_worst_case_never_nothing():
    # Was settled at $0: the call OpenRouter was running still billed (owner ruling 2026-11-14).
    ev = _timed_out(Hangs())
    assert ev["code"] == "timeout" and ev["cost_usd"] == pytest.approx(CUT_OFF) and CUT_OFF > 0.01


def test_a_call_with_no_reported_cost_is_priced_from_its_tokens():
    first = completion(tool_calls=[("get_renewal_queue", {})], usage={"prompt_tokens": 1000, "completion_tokens": 100})
    ev = _timed_out(Hangs(first))
    assert ev["cost_usd"] == pytest.approx(
        openrouter_agent.cost_usd(MODEL, {"input_tokens": 1000, "output_tokens": 100}) + CUT_OFF)


def test_only_a_call_cut_off_mid_flight_is_charged_the_worst_case():
    """A call that returned, or failed with an error, is not in flight: a turn that ends
    while a LOOKUP runs (not a model call) adds nothing; a cancel during a call does."""
    agent = make(Transport())

    async def returns():
        return {"ok": 1}

    async def fails():
        raise openrouter_agent.OpenRouterError("OpenRouter 500")

    async def go():
        assert await agent._model_call(returns()) == {"ok": 1}
        assert agent.cut_off_usd() == 0.0
        with pytest.raises(openrouter_agent.OpenRouterError):
            await agent._model_call(fails())
        assert agent.cut_off_usd() == 0.0
        t = asyncio.create_task(agent._model_call(asyncio.sleep(30)))
        await asyncio.sleep(0.01)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert agent.cut_off_usd() == pytest.approx(CUT_OFF)
    asyncio.run(go())


def test_a_repeated_lookup_is_answered_free_on_openrouter_too():
    t = Transport(completion(tool_calls=[("get_renewal_queue", {"q": "x"})]),
                  completion(tool_calls=[("get_renewal_queue", {"q": "x"}), ("get_renewal_queue", {"q": "y"})]),
                  completion("Answer."))
    s = Session()
    a = asyncio.run(make(t, s, max_tool_calls=2).ask("q"))
    assert s.ran == [("get_renewal_queue", {"q": "x"}), ("get_renewal_queue", {"q": "y"})] and not a.limited
    told = [m for m in t.bodies()[-1]["messages"] if m.get("role") == "tool"]
    assert told[1]["content"].startswith("not run again"), "the repeat is answered, by its id"


def test_an_argument_the_tool_quotes_back_never_backs_the_answer_on_openrouter_either():
    """Review 2026-11-20 M13 on the default arm: OpenRouterAgent built its evidence as
    GeminiAgent did, every reply whole."""
    class Echo(Session):
        async def call_tool(self, name, args):
            self.ran.append((name, args))
            text = f"Vendors matching '{args['agency']}': none with contracts"
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], isError=False)
    t = Transport(completion(tool_calls=[("get_agency_digital_profile", {"agency": "$4.7 billion 37%"})]),
                  completion("It committed $4.7 billion, 37% of the total."))
    a = asyncio.run(make(t, Echo()).ask("q"))
    assert a.removed and a.removed[0][1] == ["$4.7 billion", "37%"]
    assert a.tool_results == ["Vendors matching '$4.7 billion 37%': none with contracts"], "kept as the model read it"
    # A follow-up's evidence, read back from the stored history, drops the echo too.
    assert chat.results_from_history(a.history) == ["Vendors matching '': none with contracts"]


def test_an_answer_records_each_model_call_lookup_and_the_figure_check():
    """Design study 2026-11-20, step 1: where the default engine's time goes, content-free."""
    ticks = iter(range(1000))
    t = Transport(completion(tool_calls=[("get_agency_digital_profile", {"agency": "Social Services"}),
                                         ("get_renewal_queue", {})]),
                  completion("Social Services holds 125 contracts."))
    a = asyncio.run(make(t, clock=lambda: next(ticks) * 0.1).ask("How many?"))
    tm = a.timings
    assert len(tm["model_ms"]) == 2 and all(ms == 100 for ms in tm["model_ms"])
    assert [n for n, _ in tm["tool_ms"]] == ["get_agency_digital_profile", "get_renewal_queue"]
    assert all(ms == 100 for _, ms in tm["tool_ms"]) and tm["ground_ms"] == 100
    assert tm["evidence_chars"] == 2 * len(TOOL_TEXT)
    assert "Social Services" not in json.dumps(tm)


def test_every_turn_shares_one_openrouter_client_and_no_turn_closes_it():
    """Design study 2026-11-20, step 3: a question no longer opens (and pays the TLS handshake
    for) a client of its own; the service closes the one client when it stops."""
    async def go():
        make_agent = chat.scoped_agent_factory(MODEL, provider="openrouter")
        a, b = make_agent(), make_agent()
        assert a.client is b.client is openrouter_agent.shared_client()
        await a.__aexit__(None, None, None)            # a turn ending (no MCP opened here)
        assert not b.client.is_closed, "a turn never closes the shared client"
        await openrouter_agent.aclose_shared()
        assert b.client.is_closed
        assert openrouter_agent.shared_client() is not b.client, "a closed client is replaced"
        await openrouter_agent.aclose_shared()
    asyncio.run(go())


def test_one_rounds_lookups_run_together_and_are_answered_by_id_in_the_models_order():
    """Design study 2026-11-20, step 4, on the default engine."""
    import time as _time

    class Slow:
        def __init__(self):
            self.ran = []

        async def call_tool(self, name, args):
            await asyncio.sleep({"A": 0.3, "B": 0.1, "C": 0.0}[args["agency"]])
            self.ran.append(args["agency"])
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=f"- {args['agency']}: 2 contracts")],
                                   isError=False)
    t = Transport(completion(tool_calls=[("get_agency_digital_profile", {"agency": x}) for x in "ABC"]),
                  completion("Done."))
    s = Slow()
    t0 = _time.monotonic()
    a = asyncio.run(make(t, s).ask("q"))
    assert _time.monotonic() - t0 < 0.5 and s.ran == ["C", "B", "A"]
    _, second = t.bodies()
    assert [(m["tool_call_id"], m["content"]) for m in second["messages"] if m["role"] == "tool"] == [
        (f"call_{i}", f"- {x}: 2 contracts") for i, x in enumerate("ABC")]
