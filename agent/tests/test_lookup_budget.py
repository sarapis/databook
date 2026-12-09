"""The chat's lookup budget (2026-10-06: a 12-lookup question took 57.9 s of its
60): past the cap, or the time budget, a lookup is not run, the model must answer
(function calling off), and the reader is told the search was cut short."""
import asyncio
import itertools
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from google.genai import types  # noqa: E402

import chat  # noqa: E402
import common  # noqa: E402
import gemini_agent  # noqa: E402
import scope  # noqa: E402

TEXT = "- DEPARTMENT OF SANITATION: 2 contracts"


def _resp(parts):
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=types.Content(role="model", parts=parts), finish_reason="STOP")],
        usage_metadata=SimpleNamespace(prompt_token_count=10, cached_content_token_count=0,
                                       candidates_token_count=10, thoughts_token_count=0))


_SEQ = itertools.count()


def _calls(n):
    # Distinct arguments every time: an identical lookup is answered free (common.REPEATED),
    # and these tests count the budget, not repeats.
    return _resp([types.Part(function_call=types.FunctionCall(name="get_renewal_queue", args={"limit": next(_SEQ)}))
                  for _ in range(n)])


class Models:
    def __init__(self, turns):
        self.turns, self.configs = list(turns), []

    async def generate_content(self, model, contents, config):
        self.configs.append(config)
        return self.turns.pop(0)


class Session:
    def __init__(self, clock=None, step=0.0):
        self.ran, self.clock, self.step = 0, clock, step

    async def call_tool(self, name, args):
        self.ran += 1
        if self.clock:
            self.clock[0] += self.step
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=TEXT)], isError=False)


def _agent(models, session, **kw):
    a = gemini_agent.GeminiAgent(model="gemini-3.8-flash", client=SimpleNamespace(aio=SimpleNamespace(models=models)),
                                 allow=None, system=scope.SYSTEM_DS, stop_tools=[scope.OUT_OF_SCOPE], **kw)
    a.sessions, a.data_tools = {"get_renewal_queue": session}, set()
    return a


def _mode(config):
    tc = config.tool_config
    return None if tc is None else tc.function_calling_config.mode


def test_past_the_cap_no_lookup_runs_and_the_model_must_answer():
    models = Models([_calls(3), _calls(2), _resp([types.Part(text="DSNY has 2 contracts; I did not check the rest.")])])
    s, events = Session(), []

    async def on(ev):
        events.append(ev)
    a = asyncio.run(_agent(models, s, max_tool_calls=4).ask("q", on_event=on))
    assert s.ran == 4, "the fifth lookup is answered, never run"
    assert a.limited and a.stop_reason == "end_turn" and "did not check" in a.grounded
    assert [c[0] for c in a.tool_calls] == ["get_renewal_queue"] * 4
    assert len([e for e in events if e["type"] == "tool" and e["phase"] == "start"]) == 4, "a refused lookup is never shown as a step"
    assert [_mode(c) for c in models.configs][:2] == [None, None]
    assert str(_mode(models.configs[2])).endswith("NONE"), "the last call has function calling switched off"
    # every call the model made is answered, so the stored conversation stays valid for a follow-up
    replies = [p.function_response for c in a.history for p in (c.parts or []) if p.function_response]
    assert len(replies) == 5 and "not run" in replies[-1].response["result"]


def test_the_time_budget_stops_lookups_too():
    clock = [0.0]
    models = Models([_calls(1), _calls(1), _calls(1), _resp([types.Part(text="Answer.")])])
    s = Session(clock, step=25.0)                       # each lookup takes 25 s
    a = asyncio.run(_agent(models, s, max_tool_calls=None, tool_budget_s=40, clock=lambda: clock[0]).ask("q"))
    assert s.ran == 2 and a.limited, "40 s in, the third lookup does not run"


def test_without_a_budget_nothing_changes():
    models = Models([_calls(3), _calls(3), _resp([types.Part(text="Answer.")])])
    s = Session()
    a = asyncio.run(_agent(models, s).ask("q"))
    assert s.ran == 6 and not a.limited and all(_mode(c) is None for c in models.configs)


def test_the_chat_carries_its_budget_and_tells_the_reader():
    assert (chat.MAX_LOOKUPS, chat.LOOKUP_BUDGET_S) == (8, 40) and chat.LOOKUP_BUDGET_S < chat.TURN_TIMEOUT_S - 15
    agent = chat.scoped_agent_factory("gemini-3.8-flash", client=SimpleNamespace())()
    assert (agent.max_tool_calls, agent.tool_budget_s) == (chat.MAX_LOOKUPS, chat.LOOKUP_BUDGET_S)
    assert "never use more than six" in scope.SYSTEM_DS

    class Entered:
        def __init__(self, a):
            self.a = a

        async def __aenter__(self):
            return self.a

        async def __aexit__(self, *e):
            return False
    models = Models([_calls(9), _resp([types.Part(text="DSNY has 2 contracts.")])])
    eng = chat.ChatEngine(lambda: Entered(_agent(models, Session(), max_tool_calls=8)), model="gemini-3.8-flash")
    ev = asyncio.run(eng.turn("q"))
    assert ev["type"] == "answer" and ev["limited"] is True


# ── a repeated lookup (W0, 2026-10-26) ──────────────────────────────────────

def _same(n, args):
    return _resp([types.Part(function_call=types.FunctionCall(name="get_renewal_queue", args=dict(args)))
                  for _ in range(n)])


def test_a_repeated_lookup_is_answered_from_the_first_never_run_and_costs_nothing():
    """The Cognyte answer (record #341) searched contracts, solicitations and notices twice each
    and ran out of lookups before it read the contract the question was about."""
    models = Models([_same(1, {"q": "Cognyte"}), _same(2, {"q": "Cognyte"}), _calls(2),
                     _resp([types.Part(text="Answer.")])])
    s = Session()
    events = []

    async def on(ev):
        events.append(ev)
    a = asyncio.run(_agent(models, s, max_tool_calls=3).ask("q", on_event=on))
    assert s.ran == 3 and not a.limited, "the two repeats ran nothing and spent nothing: both new lookups still ran"
    assert a.tool_calls[0] == ("get_renewal_queue", {"q": "Cognyte"})
    assert len(a.tool_calls) == 3 and len([e for e in events if e["type"] == "tool" and e["phase"] == "start"]) == 3, "a repeat is never a step"
    assert _mode(models.configs[2]) is None, "the turn after the repeats could still look things up"


def test_a_conversation_can_mark_a_lookup_done_before_the_turn():
    models = Models([_same(1, {}), _resp([types.Part(text="Answer.")])])
    s = Session()
    ag = _agent(models, s, max_tool_calls=3)
    ag.done_calls = {common.call_key("get_renewal_queue", {})}
    asyncio.run(ag.ask("q"))
    assert s.ran == 0


# ── one round's lookups run together (design study 2026-11-20, step 4) ──────

class SlowSession:
    """Each lookup sleeps `delay(args)` and answers with its own argument, so order is visible;
    records the most lookups running at once."""
    def __init__(self, delay):
        self.delay, self.running, self.most, self.ran = delay, 0, 0, []

    async def call_tool(self, name, args):
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            await asyncio.sleep(self.delay(args))
        finally:
            self.running -= 1
        self.ran.append(args["limit"])
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=f"- lookup {args['limit']}: 2 contracts")],
                               isError=False)


def _round(*limits):
    return _resp([types.Part(function_call=types.FunctionCall(name="get_renewal_queue", args={"limit": n}))
                  for n in limits])


def _replies(a):
    return [p.function_response.response["result"] for c in a.history for p in (c.parts or []) if p.function_response]


def test_a_rounds_lookups_run_together_at_most_three_at_once():
    import time
    models = Models([_round(1, 2, 3, 4, 5), _resp([types.Part(text="Answer.")])])
    s = SlowSession(lambda args: 0.2)
    t0 = time.monotonic()
    a = asyncio.run(_agent(models, s).ask("q"))
    took = time.monotonic() - t0
    assert sorted(s.ran) == [1, 2, 3, 4, 5] and s.most == gemini_agent.PARALLEL_LOOKUPS == 3
    assert took < 0.6, f"five 0.2 s lookups, three at a time, took {took:.2f}s (one at a time: 1.0 s)"
    assert len(a.timings["tool_ms"]) == 5


def test_the_results_keep_the_models_order_when_a_later_lookup_ends_first():
    models = Models([_round(1, 2, 3), _resp([types.Part(text="Answer.")])])
    s, events = SlowSession(lambda args: {1: 0.3, 2: 0.1, 3: 0.0}[args["limit"]]), []

    async def on(ev):
        events.append(ev)
    a = asyncio.run(_agent(models, s).ask("q", on_event=on))
    assert s.ran == [3, 2, 1], "they really ended in reverse"
    assert _replies(a) == [f"- lookup {n}: 2 contracts" for n in (1, 2, 3)], "answered in the model's order"
    assert a.tool_results == _replies(a) and [c[1]["limit"] for c in a.tool_calls] == [1, 2, 3]
    assert [n for n, _ in a.timings["tool_ms"]] == ["get_renewal_queue"] * 3
    # The page closes the first open row of a tool: ends of one tool arrive in the order they started.
    ends = [e["args"]["limit"] for e in events if e["type"] == "tool" and e["phase"] == "end"]
    assert ends == [1, 2, 3]


def test_the_budget_is_counted_before_a_round_starts():
    models = Models([_round(1, 2, 3, 4), _resp([types.Part(text="Answer.")])])
    s, events = SlowSession(lambda args: 0.0), []

    async def on(ev):
        events.append(ev)
    a = asyncio.run(_agent(models, s, max_tool_calls=2).ask("q", on_event=on))
    assert sorted(s.ran) == [1, 2] and a.limited, "only the first two of the round run"
    assert len([e for e in events if e["type"] == "tool" and e["phase"] == "start"]) == 2
    replies = _replies(a)
    assert replies[:2] == ["- lookup 1: 2 contracts", "- lookup 2: 2 contracts"]
    assert all("not run" in r for r in replies[2:]), "every call is answered, in the model's order"


def test_the_same_lookup_twice_in_one_round_runs_once():
    models = Models([_round(7, 7), _resp([types.Part(text="Answer.")])])
    s = SlowSession(lambda args: 0.0)
    a = asyncio.run(_agent(models, s, max_tool_calls=3).ask("q"))
    assert s.ran == [7] and _replies(a)[1] == common.REPEATED and len(a.tool_calls) == 1


def test_the_reader_sees_reading_then_writing_the_answer_once_the_lookups_are_spent():
    """Design study 2026-11-20, step 7: after a round of lookups the model's own step shows; the call
    that can look nothing else up (the budget is spent) is the one writing the answer."""
    models = Models([_calls(1), _calls(2), _resp([types.Part(text="DSNY has 2 contracts.")])])

    class Entered:
        async def __aenter__(self):
            return _agent(models, Session(), max_tool_calls=2)

        async def __aexit__(self, *e):
            return False
    events = []

    async def emit(ev):
        events.append(ev)
    asyncio.run(chat.ChatEngine(lambda: Entered(), model="gemini-3.8-flash").turn("q", emit=emit))
    labels = [e["label"] for e in events if e["type"] == "step" and e["tool"] == chat.MODEL_STEP and e["phase"] == "start"]
    assert labels == [chat.READING_LABEL, chat.WRITING_LABEL]
    assert events[-1]["type"] == "answer" and events[-1]["limited"] is True
