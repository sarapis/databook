"""A project site's public assistant (owner, 2026-10-28; site_answer.py): open to everyone,
the default model. A public charge carrying the site's text is answered in one call with no
tools offered, from that text alone (a site scope.site_tools names may also look things up, below); a figure the site does not state is
removed; the answer cites the site's sections; and no engine (no Databook tool) runs."""
import asyncio
import os
import sys

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import gate  # noqa: E402
import gemini_agent  # noqa: E402
import openrouter_agent  # noqa: E402
import service  # noqa: E402
import site_answer  # noqa: E402
from test_public_chat import PUBLIC_REDEEM, TICKET, _app, _engines  # noqa: E402
from test_service import FakeApi, _events  # noqa: E402

PARTS = [
    {"source": {"kind": "document", "title": "Time to hire › The wait", "version": 7,
                "link": "https://databook.nyc/sites/csr/time-to-hire#the-wait"},
     "text": "Source: https://databook.nyc/sites/csr/time-to-hire\n\nThe median wait from an exam's close to its list is 350 days."},
    {"source": {"kind": "questions", "title": "Civil Service Reform: its questions", "version": 7,
                "link": "https://databook.nyc/sites/csr/questions"},
     "text": "Q1 [open; public; 0 answers] Which agencies wait longest?"},
]
SITE_REDEEM = (200, {**PUBLIC_REDEEM[1], "project": "csr", "project_name": "Civil Service Reform", "site_parts": PARTS})


class Stub:
    """An OpenRouterAgent stand-in: records the request body, answers with `reply`."""
    def __init__(self, reply, cost=0.0012):
        self.reply, self.cost, self.bodies, self.deadline = reply, cost, [], None

    def _body(self, messages, tools, limited):
        return openrouter_agent.OpenRouterAgent._body(self, messages, tools, limited)

    _provider, _reasoning = {}, None
    model = "deepseek/deepseek-v4-flash"
    call_in_flight = False
    _model_call = openrouter_agent.OpenRouterAgent._model_call     # the real in-flight marking

    async def _complete(self, body):
        self.bodies.append(body)
        return {"choices": [{"message": {"content": self.reply}}],
                "usage": {"prompt_tokens": 9000, "completion_tokens": 80, "cost": self.cost}}


def _charge():
    return gate.Charge(9, None, 4, mode="public", project="csr", project_name="Civil Service Reform", site_parts=PARTS)


def test_one_call_no_tools_the_whole_site_in_the_prompt_and_privacy_routing():
    stub = Stub("The median wait is 350 days [S1].")
    out = asyncio.run(site_answer.answer("How long is the wait?", _charge(), "deepseek/deepseek-v4-flash", agent=stub))
    assert len(stub.bodies) == 1, "one model call"
    body = stub.bodies[0]
    assert "tools" not in body and "tool_choice" not in body, "no lookups are offered"
    assert body["provider"]["data_collection"] == "deny"
    system = body["messages"][0]["content"]
    assert "[S1] (document, v7) Time to hire › The wait — https://databook.nyc/sites/csr/time-to-hire#the-wait" in system
    assert "[S2] (questions, v7)" in system and "350 days" in system
    assert "ONLY from the site's text" in system
    assert body["messages"][1] == {"role": "user", "content": "How long is the wait?"}
    assert out["type"] == "answer" and out["tools"] == [] and out["cost_usd"] == 0.0012
    assert out["answer"] == "The median wait is 350 days[^1]."
    assert out["sources"][0]["link"] == "https://databook.nyc/sites/csr/time-to-hire#the-wait"


def test_a_figure_the_site_does_not_state_is_removed_and_an_invented_key_is_dropped():
    stub = Stub("The median wait is 350 days [S1]. Hiring costs $4.2 million a year [S1]. See also [S9].")
    out = asyncio.run(site_answer.answer("q", _charge(), "m", agent=stub))
    assert "350 days[^1]" in out["answer"] and "$4.2 million" not in out["answer"]
    assert [r["figures"] for r in out["removed"]] and "S9" not in out["answer"]
    assert len(out["sources"]) == 1


def test_an_empty_site_or_an_empty_reply_is_an_error_with_its_cost():
    c = _charge()
    c.site_parts = []
    assert asyncio.run(site_answer.answer("q", c, "m", agent=Stub("x")))["code"] == "no_site"
    out = asyncio.run(site_answer.answer("q", _charge(), "m", agent=Stub("  ", cost=0.002)))
    assert out["type"] == "error" and out["code"] == "no_answer" and out["cost_usd"] == 0.002


def test_a_site_charge_never_reaches_an_engine_and_is_settled_private(monkeypatch):
    calls = []

    async def fake_answer(question, charge, model, **kw):
        calls.append((question, charge.project, len(charge.site_parts), model))
        return {"type": "answer", "answer": "From the site.", "model": model, "tools": [], "removed": [],
                "out_of_scope": False, "cost_usd": 0.001, "sources": []}
    monkeypatch.setattr(site_answer, "answer", fake_answer)
    monkeypatch.setattr(service, "PROVIDER", "openrouter")
    engines, api = _engines(), FakeApi(redeem=SITE_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert evs[0] == {"type": "start"} and evs[-1]["answer"] == "From the site."
    assert calls == [("q", "csr", 2, service.MODEL)]
    assert all(not e.owners for e in engines.values()), "no engine, so no Databook tool, runs"
    body = api.calls[-1][2]
    assert body["outcome"] == "answered" and body["record"]["conversation_id"] is None


def test_the_gemini_rollback_has_no_site_assistant(monkeypatch):
    monkeypatch.setattr(service, "PROVIDER", "gemini")
    engines, api = _engines(), FakeApi(redeem=SITE_REDEEM)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "q"}, headers=TICKET))
    assert evs[-1]["code"] == "model_unavailable" and all(not e.owners for e in engines.values())
    assert api.calls[-1][2]["outcome"] == "failed", "refunded"


def test_redeem_carries_the_site_only_for_a_public_charge():
    async def go(payload):
        def handler(req):
            return httpx.Response(200, json=payload)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            os.environ.setdefault("ASK_API_URL", "http://api:8000")
            os.environ.setdefault("ASK_AGENT_KEY", "k" * 40)
            return await gate.redeem("t" * 40, c)
    assert asyncio.run(go(SITE_REDEEM[1])).site_parts == PARTS
    workspace = {**SITE_REDEEM[1], "mode": "workspace"}
    assert asyncio.run(go(workspace)).site_parts is None


# ── a site with tools (scope.site_tools: Civil Service Reform, owner 2026-10-28) ──
import common  # noqa: E402
import pytest  # noqa: E402
import scope  # noqa: E402

EXAMS = ("**Exam 7315: POLICE OFFICER** (OC): opens later; applications November 2, 2026 to "
         "November 16, 2026\n  Title page: https://databook.nyc/t/70210")


class ToolStub:
    """An OpenRouterAgent stand-in for the tool loop: `async with`, then ask()."""
    def __init__(self, raw, grounded=None, calls=(("get_exams", {"query_text": "police officer"}),)):
        self.raw, self.grounded, self.calls, self.deadline = raw, grounded or raw, list(calls), None
        self.entered = self.asked = None

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, *exc):
        return False

    def incurred_usd(self):
        return 0.0007

    async def ask(self, question, prior_results=(), on_event=None, **_):
        self.asked = (question, list(prior_results))
        for name, args in self.calls:
            if on_event is not None:
                await on_event({"type": "tool", "phase": "start", "name": name, "args": args})
                await on_event({"type": "tool", "phase": "end", "name": name, "args": args, "ok": True})
        return common.Answer(question=question, raw=self.raw, grounded=self.grounded, removed=[],
                             tool_calls=self.calls, tool_results=[EXAMS], usage={"input_tokens": 1},
                             cost_usd=0.002)


@pytest.fixture(autouse=True)
def _site_tools_on(monkeypatch):
    monkeypatch.setenv("ASK_SITE_TOOLS", "on")


def _csr():
    return gate.Charge(9, None, 4, mode="public", project="civil-service-reform",
                       project_name="Civil Service Reform", site_parts=PARTS)


def test_a_tool_site_looks_up_the_exam_and_grounds_on_the_site_and_the_lookup():
    stub = ToolStub("Applications for the Police Officer exam (7315) open November 2, 2026 and close November 16, 2026.")
    out = asyncio.run(site_answer.answer("When is the next police officer exam?", _csr(), "m", agent=stub))
    assert stub.entered, "the MCP sessions open for the turn"
    q, prior = stub.asked
    assert q == "When is the next police officer exam?"
    assert prior and prior[0].startswith("[S1] (document, v7)"), "the site's text is in the grounding"
    assert out["type"] == "answer" and out["tools"] == ["get_exams"] and out["cost_usd"] == 0.002
    assert "November 2, 2026" in out["answer"]


def test_the_tool_site_gets_the_civil_service_tools_and_the_lookup_rules(monkeypatch):
    made = {}

    class Made(ToolStub):
        def __init__(self, **kw):
            made.update(kw)
            super().__init__("The site covers this [S1].", calls=())
    monkeypatch.setattr(openrouter_agent, "OpenRouterAgent", Made)
    asyncio.run(site_answer.answer("q", _csr(), "m", client=httpx.AsyncClient()))
    assert made["allow"] == scope.CIVIL_SERVICE_TOOLS and made["max_tool_calls"] == scope.SITE_LOOKUPS
    assert "at most 4 lookups" in made["system"] and "get_exams" in made["system"]
    # Speed (2026-10-28: a lookup answer took 27 s): no reasoning, and Databook's MCP server alone.
    assert made["reasoning"] == site_answer.LOOKUP_REASONING == {"effort": "low"}
    assert list(made["servers"]) == ["databook"]
    # Any other site: no lookup rules (test_one_call_no_tools_... proves no tools are offered).
    assert scope.site_tools("csr") is None
    assert scope.site_tools("civil-service-reform", on=False) is None, "off: no site looks anything up"


def test_a_failed_tool_turn_is_an_error_with_what_it_spent():
    class Boom(ToolStub):
        async def ask(self, *a, **k):
            raise RuntimeError("mcp down")
    out = asyncio.run(site_answer.answer("q", _csr(), "m", agent=Boom("x")))
    assert out["type"] == "error" and out["code"] == "failed" and out["cost_usd"] == 0.0007


def test_the_civil_service_tools_exist_read_only_and_never_name_a_person():
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "api", "mcp_server.py"),
               encoding="utf-8").read()
    for name in scope.CIVIL_SERVICE_TOOLS:
        i = src.index(f"async def {name}(")
        assert "READ_ONLY_ANNOTATIONS" in src[src.rindex("@mcp.tool", 0, i):i], name
    assert not scope.CIVIL_SERVICE_TOOLS & {"search_people", "get_top_salaries", "file_answer",
                                            "submit_contract_review", "get_salary_stats"}


def test_an_mcp_cancel_scope_leak_is_a_failed_lookup_but_a_real_cancel_propagates():
    class Leak(ToolStub):
        async def __aenter__(self):
            raise asyncio.CancelledError("Cancelled via cancel scope")
    out = asyncio.run(site_answer.answer("q", _csr(), "m", agent=Leak("x")))
    assert out["type"] == "error" and out["code"] == "failed"

    class Slow(ToolStub):
        async def ask(self, *a, **k):
            await asyncio.sleep(10)

    async def cancelled():
        t = asyncio.create_task(site_answer.answer("q", _csr(), "m", agent=Slow("x")))
        await asyncio.sleep(0.01)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
    asyncio.run(cancelled())


def test_a_bracket_naming_a_lookup_never_reaches_the_reader():
    raw = ("23,234 people held the title [get_title_profile]. Pay is set by level [tools]. "
           "It does budgets [tool: get_title_profile(12627)]. See [the title page](https://databook.nyc/t/70210) "
           "and the wait [S1] [S1, S2]. Staff: 11,144 [Source: /o/170010827-department-of-sanitation/workforce]"
           " Police: 23,234 [Databook title profile]. Paid 11,144 [workforce data].")
    out = site_answer.drop_lookup_brackets(raw)
    assert "get_title_profile" not in out and "[tools]" not in out and "Source:" not in out
    assert "[the title page](https://databook.nyc/t/70210)" in out and "[S1] [S1, S2]" in out
    assert "Databook title profile" not in out and "workforce data" not in out
    assert out.endswith("Police: 23,234. Paid 11,144.")
    assert out.startswith("23,234 people held the title. Pay is set by level. It does budgets.")
    # And the prompt says so.
    assert "Never name a tool" in site_answer.TOOLS


# ── 2026-10-29: an exam answer came back with no source under it and its notice as bare text ──

def test_a_lookup_is_a_source_with_the_databook_page_it_came_from():
    """cite_lookups wraps each MCP session as a project chat does (project_tools.CitedSession):
    the result carries a key AFTER the site's own and the page its text names, so the answer
    can cite it and the page lists it like any section of the site."""
    from types import SimpleNamespace

    class Inner:
        async def call_tool(self, name, args):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=EXAMS)], isError=False,
                                   structuredContent=None)

    agent = SimpleNamespace(sessions={"get_exams": Inner()}, data_tools={"get_exams"})
    _, results = site_answer.site_text(PARTS)
    site_answer.cite_lookups(agent, results)
    r = asyncio.run(agent.sessions["get_exams"].call_tool("get_exams", {"query_text": "police"}))
    text = r.content[0].text
    assert text.startswith("[S3] (city) Looking up the exam schedule — https://databook.nyc/t/70210\n")
    out, sources = site_answer.citations.number("It opens November 2, 2026 [S3].",
                                                site_answer.citations.sources_in(results + [text]))
    assert out == "It opens November 2, 2026[^1]."
    assert sources[0]["link"] == "https://databook.nyc/t/70210" and sources[0]["kind"] == "city"


def test_the_lookup_rules_ask_for_keys_and_markdown_links_never_a_bare_address():
    rules = site_answer.TOOLS
    assert "its own source line" in rules and "never a bare address" in rules
    # A markdown link survives the bracket clean-up; a tool's name in brackets does not.
    assert site_answer.drop_lookup_brackets("See [the notice](https://a856-exams.nyc.gov/n.pdf) [get_exams].") \
        == "See [the notice](https://a856-exams.nyc.gov/n.pdf)."


def test_the_tool_turn_wraps_its_lookups_once_its_sessions_are_open(monkeypatch):
    seen = []
    monkeypatch.setattr(site_answer, "cite_lookups", lambda agent, results: seen.append((agent.entered, results[0][:4])))
    asyncio.run(site_answer.answer("q", _csr(), "m", agent=ToolStub("x [S1].")))
    assert seen == [(True, "[S1]")], "wrapped inside `async with`, keys after the site's"


def test_each_lookup_is_streamed_as_a_plain_step_so_a_slow_answer_reads_as_work():
    seen = []

    async def emit(ev):
        seen.append(ev)
    out = asyncio.run(site_answer.answer("When is the next police exam?", _csr(), "m",
                                         agent=ToolStub("Exam 7315 [S1]."), emit=emit))
    assert out["type"] == "answer"
    assert [(e["type"], e["phase"], e["tool"]) for e in seen] == [("step", "start", "get_exams"), ("step", "end", "get_exams")]
    assert seen[0]["label"] == "Looking up the exam schedule…" and seen[1]["ok"] is True
    # Without `emit` (the eval), nothing is sent and the answer is the same.
    assert asyncio.run(site_answer.answer("q", _csr(), "m", agent=ToolStub("Exam 7315 [S1].")))["type"] == "answer"


# ── a question cut off by the timeout is charged, never $0 (review 2026-11-20 M15) ──
MODEL = "deepseek/deepseek-v4-flash"
CUT_OFF = openrouter_agent.charged_usd(MODEL, gemini_agent.CUT_OFF_USAGE)


def test_a_site_question_cut_off_by_the_timeout_is_charged_the_worst_case(monkeypatch):
    """The site assistant settled a timed-out question at $0, so an anonymous reader's
    spend never reached the site's daily ceiling (the chat's M20 fix did not reach it)."""
    async def hang(request):
        await asyncio.sleep(30)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    monkeypatch.setattr(site_answer, "TIMEOUT_S", 0.2)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(hang)) as c:
            return await site_answer.answer("q", _charge(), MODEL, client=c)
    out = asyncio.run(go())
    assert out["code"] == "timeout" and out["cost_usd"] == pytest.approx(CUT_OFF) and CUT_OFF > 0.01


def test_a_tool_site_question_cut_off_adds_the_cut_off_call_to_what_it_spent(monkeypatch):
    class Hangs(ToolStub):
        def cut_off_usd(self):
            return 0.05

        async def ask(self, *a, **k):
            await asyncio.sleep(30)
    monkeypatch.setattr(site_answer, "TIMEOUT_S", 0.2)
    out = asyncio.run(site_answer.answer("q", _csr(), "m", agent=Hangs("x")))
    assert out["code"] == "timeout" and out["cost_usd"] == pytest.approx(0.0007 + 0.05)
