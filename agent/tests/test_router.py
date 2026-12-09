"""The Ask Databook router (docs/ASK-DATABOOK-PROCUREMENT-PLAN.md P0.2): a typed
decision that never refuses and never guesses, and, while only Digital Services
is enabled, a shadow that changes nothing a reader sees. Stub models throughout."""
import asyncio
import json
import os
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from google.genai import types  # noqa: E402

import chat  # noqa: E402
import router  # noqa: E402
import scope  # noqa: E402
from test_chat import Entered, StubModels, _resp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
MCP_SERVER = os.path.join(HERE, "..", "..", "api", "mcp_server.py")


class RouterModels:
    """Answers each routing call with `text` (or raises `exc`), recording what it was sent."""
    def __init__(self, text=None, exc=None, delay=0.0):
        self.text, self.exc, self.delay, self.seen = text, exc, delay, []

    async def generate_content(self, model, contents, config):
        self.seen.append((model, contents, config))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        return SimpleNamespace(text=self.text, usage_metadata=SimpleNamespace(
            prompt_token_count=400, candidates_token_count=12, thoughts_token_count=None))


def _client(**kw):
    m = RouterModels(**kw)
    return SimpleNamespace(aio=SimpleNamespace(models=m)), m


def _route(text=None, **kw):
    client, m = _client(text=text, **{k: v for k, v in kw.items() if k in ("exc", "delay")})
    r = asyncio.run(router.route(client, "q", **{k: v for k, v in kw.items() if k in ("earlier", "timeout_s")}))
    return r, m


# --- the decision ------------------------------------------------------------------

def _d(group, confidence, second="none", second_confidence=0.0):
    return json.dumps({"group": group, "confidence": confidence, "second_group": second,
                       "second_confidence": second_confidence})


def test_the_router_is_a_typed_decision_at_temperature_zero():
    r, m = _route(_d("procurement", 0.93))
    assert (r.area, r.confidence, r.second, r.error) == ("procurement", 0.93, None, None)
    _, _, config = m.seen[0]
    assert config.temperature == 0 and config.response_mime_type == "application/json"
    labels = list(router.groups_of(scope.group_summaries())) + [router.OUT]
    assert config.response_schema["properties"]["group"]["enum"] == labels
    assert config.response_schema["properties"]["second_group"]["enum"] == labels + [router.NONE]
    assert r.cost_usd > 0


def test_a_failed_route_never_raises_and_decides_nothing():
    for kw in ({"text": "not json"}, {"text": _d("weather", 1)},
               {"text": json.dumps({"group": "procurement"})}, {"exc": RuntimeError("quota")},
               {"text": _d("procurement", 1, "weather", 1)},
               {"text": "{}", "delay": 0.2, "timeout_s": 0.01}):
        r, _ = _route(**kw)
        assert r.area is None and r.error, kw


def test_confidence_is_clamped_to_a_probability():
    assert _route(_d("procurement", 7))[0].confidence == 1.0
    assert _route(_d("procurement", -1))[0].confidence == 0.0
    assert _route(_d("budget", 1, "procurement", 3))[0].second_confidence == 1.0


def test_a_second_group_is_kept_only_when_it_is_another_group():
    assert _route(_d("budget", 0.95, "procurement", 0.92))[0].second == "procurement"
    for second in ("none", "budget", "out_of_scope"):
        r = _route(_d("budget", 0.95, second, 0.99))[0]
        assert r.second is None and r.second_confidence == 0.0, second
    assert _route(_d("out_of_scope", 0.99, "budget", 0.99))[0].second is None


def test_a_follow_up_is_routed_with_the_questions_before_it():
    _, m = _route(_d("technology", 1), earlier=["a", "b", "c"])
    sent = m.seen[0][1]
    assert "- b\n- c" in sent and "- a" not in sent and sent.endswith("Question: q")


def test_earlier_questions_skip_tool_replies():
    hist = [types.Content(role="user", parts=[types.Part(text="first")]),
            types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name="t", args={}))]),
            types.Content(role="user", parts=[types.Part.from_function_response(name="t", response={"r": 1})]),
            types.Content(role="model", parts=[types.Part(text="answer")])]
    assert router.earlier_questions(hist) == ["first"]
    assert chat.called_tools(hist) == {"t"}


# --- which tools a route gives -----------------------------------------------------

BOTH = ("digital_services", "procurement")
UNION = scope.TOOLS | scope.PROCUREMENT_TOOLS


def test_a_confident_route_gives_only_its_areas_tools():
    assert scope.tools_for("procurement", 0.95, BOTH) == scope.PROCUREMENT_TOOLS
    assert scope.tools_for("digital_services", 0.95, BOTH) == scope.TOOLS


def test_low_confidence_out_of_scope_and_a_failed_route_never_guess():
    t = scope.CONFIDENCE_THRESHOLD
    assert scope.tools_for("procurement", t - 0.01, BOTH) == UNION
    assert scope.tools_for("out_of_scope", 1.0, BOTH) == UNION      # the turn's model refuses, not the router
    assert scope.tools_for(None, 0.0, BOTH) == UNION


def test_an_area_not_enabled_is_never_offered():
    assert scope.tools_for("procurement", 1.0, ("digital_services",)) == scope.TOOLS


def test_a_follow_up_keeps_the_tools_its_conversation_already_used():
    got = scope.tools_for("procurement", 1.0, BOTH, earlier_tools={"get_renewal_queue", "made_up"})
    assert got == scope.PROCUREMENT_TOOLS | {"get_renewal_queue"}


def test_every_enabled_area_offers_the_out_of_scope_stop():
    # The stop tool is the agent's own, added to every turn whatever the area.
    agent = chat.scoped_agent_factory("m", client=object())(allow=scope.PROCUREMENT_TOOLS)
    assert scope.OUT_OF_SCOPE.name in agent.stop_tools and agent.allow == scope.PROCUREMENT_TOOLS


def test_every_procurement_tool_exists_on_the_mcp_server():
    src = open(MCP_SERVER, encoding="utf-8").read()
    defined = set(re.findall(r"^(?:async )?def (\w+)\(", src, re.M))
    missing = sorted(scope.PROCUREMENT_TOOLS - defined)
    assert not missing, f"not defined in api/mcp_server.py: {missing}"


def test_procurement_is_not_enabled_while_the_prompt_refuses_it():
    # Plan P3 enables procurement WITH its prompt and eval rows; until then the
    # scoped prompt refuses non-technology contracts and the router is a shadow.
    if "procurement" in scope.ENABLED_AREAS:
        assert "contracts that are not technology" not in scope.system_for(scope.ENABLED_AREAS)
    else:
        assert scope.ENABLED_AREAS == ("digital_services",)
        assert "contracts that are not technology" in scope.system_for(scope.ENABLED_AREAS)


# --- the engine: shadow changes nothing; routing offers the area's tools -------------

def _route_fn(area, confidence, seen=None, exc=None):
    async def route(question, earlier=()):
        if seen is not None:
            seen.append((question, list(earlier)))
        if exc:
            raise exc
        return router.Route(area=area, confidence=confidence, usage={"input_tokens": 400, "output_tokens": 12})
    return route


def _turn(engine, question="How much did DSS commit?"):
    return asyncio.run(engine.turn(question))


def test_in_shadow_the_agent_is_made_exactly_as_without_a_router():
    calls = []

    def make_agent(**kw):
        calls.append(kw)
        return Entered(StubModels([_resp([types.Part(text="Done.")])]))
    seen = []
    eng = chat.ChatEngine(make_agent, model="gemini-3.8-flash", route=_route_fn("procurement", 0.99, seen), enabled=("digital_services",))
    final = _turn(eng)
    assert calls == [{}]                         # no allow: today's tools, untouched
    assert final["answer"] == "Done." and seen == [("How much did DSS commit?", [])]
    assert final["_route"]["area"] == "procurement" and final["_route"]["shadow"] is True


def test_the_router_cost_counts_toward_the_answer():
    def make_agent(**kw):
        return Entered(StubModels([_resp([types.Part(text="Done.")])]))
    without = _turn(chat.ChatEngine(make_agent, model="gemini-3.8-flash"))
    withr = _turn(chat.ChatEngine(make_agent, model="gemini-3.8-flash", route=_route_fn("procurement", 0.99)))
    assert withr["cost_usd"] > without["cost_usd"] and "_route" in withr and without["_route"] is None


def test_a_crashing_shadow_never_fails_the_turn():
    def make_agent(**kw):
        return Entered(StubModels([_resp([types.Part(text="Done.")])]))
    eng = chat.ChatEngine(make_agent, model="gemini-3.8-flash", route=_route_fn(None, 0, exc=RuntimeError("x")), enabled=("digital_services",))
    final = _turn(eng)
    assert final["type"] == "answer" and final["_route"] is None


def test_with_two_areas_enabled_the_turn_offers_the_routes_tools():
    calls = []

    def make_agent(**kw):
        calls.append(kw)
        return Entered(StubModels([_resp([types.Part(text="Done.")])]))
    eng = chat.ChatEngine(make_agent, model="gemini-3.8-flash", route=_route_fn("procurement", 0.97), enabled=BOTH)
    final = _turn(eng)
    assert calls == [{"allow": scope.PROCUREMENT_TOOLS}]
    assert final["_route"]["shadow"] is False and final["_route"]["tools_offered"] == len(scope.PROCUREMENT_TOOLS)




# --- router v2: the MCP's groups, from the server's own summaries ------------------

def test_the_instruction_is_built_from_the_servers_group_summaries():
    summaries = scope.group_summaries()
    text = router.instruction()
    assert set(summaries) == set(router.GROUPS), "a group the router does not know: add it to GROUPS' order"
    for g, line in summaries.items():
        assert f"\n{g}: " in text, g
        assert line.removeprefix("Use this group for ").rstrip(".") in text, g
    assert set(router.HINTS) <= set(router.GROUPS) and "\nout_of_scope: " in text
    # A group the server adds tomorrow is routable with no change here.
    more = router.instruction({**summaries, "transit": "Use this group for buses."})
    assert "\ntransit: buses." in more and router.groups_of({**summaries, "transit": "x"})[-1] == "transit"
    assert router.INSTRUCTION == text


def test_a_confident_group_route_offers_that_group_and_about_never_every_tool():
    every = scope.chat_tools(scope.ENABLED_AREAS)
    budget = scope.tools_for("budget", 0.95)
    assert budget == scope.group_tools("budget") and len(budget) < len(every) / 3
    assert {"get_agency_budget", "about_databook"} <= budget and "search_contracts" not in budget
    # technology carries govoss.cat and what Digital Services borrowed
    tech = scope.group_tools("technology")
    assert scope.GOVOSS_TOOLS <= tech and "get_vendor_profile" in tech
    # never the floor or a switched-off tool
    assert not (scope.group_tools("jobs") | scope.group_tools("organizations")) & scope.NEVER_IN_CHAT


def test_a_confident_second_group_adds_its_tools_and_an_unsure_one_adds_nothing():
    t = scope.CONFIDENCE_THRESHOLD
    both = scope.tools_for("budget", 0.95, second="procurement", second_confidence=t)
    assert both == scope.group_tools("budget") | scope.group_tools("procurement")
    assert scope.tools_for("budget", 0.95, second="procurement", second_confidence=t - 0.01) == scope.group_tools("budget")
    every = scope.chat_tools(scope.ENABLED_AREAS)
    assert scope.tools_for("budget", t - 0.01, second="procurement", second_confidence=1.0) == every
    assert scope.tools_for("out_of_scope", 1.0) == every and scope.tools_for(None, 0.0) == every
    r = router.Route(area="capital", confidence=0.97, second="places", second_confidence=0.95)
    assert scope.route_tools(r) == scope.group_tools("capital") | scope.group_tools("places")


def test_a_group_narrows_only_the_full_chat():
    # An eval arm of one area (the old ds chat) never gains a group it does not run.
    assert scope.tools_for("budget", 1.0, ("digital_services",)) == scope.TOOLS


def test_the_engine_offers_both_groups_of_a_confident_two_group_route():
    calls = []

    def make_agent(**kw):
        calls.append(kw)
        return Entered(StubModels([_resp([types.Part(text="Done.")])]))

    async def route(question, earlier=()):
        return router.Route(area="budget", confidence=0.97, second="procurement", second_confidence=0.93,
                            usage={"input_tokens": 400, "output_tokens": 12})
    _turn(chat.ChatEngine(make_agent, model="gemini-3.8-flash", route=route))
    assert calls == [{"allow": scope.group_tools("budget") | scope.group_tools("procurement")}]


def test_every_router_set_label_is_a_group_or_a_v1_area_and_v2_maps_each_to_a_group():
    import pytest
    import run_router_eval as ev
    if not os.path.exists(ev.SET):   # docs/eval is not in the public snapshot
        pytest.skip("the router eval set is not in this checkout")
    rows = ev.load()
    labels = set(router.AREAS)
    for r in rows:
        assert r["allowed"] <= labels, r["id"]
    assert set(ev.AREA_TO_GROUP.values()) <= set(router.GROUPS)
