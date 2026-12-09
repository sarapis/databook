"""Ask Databook turns: what a reader is sent, in what order, and what never leaves the loop.
Stub models and stub MCP sessions throughout: no network, no spend."""
import asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from google.genai import types  # noqa: E402

import chat  # noqa: E402
import gemini_agent  # noqa: E402
import scope  # noqa: E402
import steps  # noqa: E402

TOOL_TEXT = "- DEPARTMENT OF SOCIAL SERVICES: 125 contracts, $167.7M committed"
SECRET = "PRIVATE-CHAIN-OF-THOUGHT"


def _resp(parts):
    return SimpleNamespace(
        candidates=[SimpleNamespace(content=types.Content(role="model", parts=parts), finish_reason="STOP")],
        usage_metadata=SimpleNamespace(prompt_token_count=1000, cached_content_token_count=0,
                                       candidates_token_count=100, thoughts_token_count=50))


def _call(name, **args):
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


class StubModels:
    """Plays model turns in order and records what each call was sent."""
    def __init__(self, turns):
        self.turns, self.seen = list(turns), []

    async def generate_content(self, model, contents, config):
        self.seen.append(list(contents))
        return self.turns.pop(0)


class StubSession:
    async def call_tool(self, name, args):
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=TOOL_TEXT)], isError=False)


class Entered:
    """A real GeminiAgent with its MCP sessions stubbed, usable as `async with`."""
    def __init__(self, models):
        client = SimpleNamespace(aio=SimpleNamespace(models=models))
        self.agent = gemini_agent.GeminiAgent(model="gemini-3.8-flash", client=client,
                                              allow=None, system=scope.SYSTEM_DS,
                                              stop_tools=[scope.OUT_OF_SCOPE])
        self.agent.sessions = {"get_renewal_queue": StubSession(), "get_agency_digital_profile": StubSession()}

    async def __aenter__(self):
        return self.agent

    async def __aexit__(self, *exc):
        return False


def _engine(*turn_lists, **kw):
    """An engine whose successive turns each get a fresh agent playing `turn_lists[i]`."""
    models = [StubModels(t) for t in turn_lists]
    it = iter(models)
    return chat.ChatEngine(lambda: Entered(next(it)), model="gemini-3.8-flash", **kw), models


def _run(engine, question, cid=None, owner=None):
    events = []

    async def emit(ev):
        events.append(ev)
    final = asyncio.run(engine.turn(question, cid, owner=owner, emit=emit))
    assert events[-1] == final
    return events


def test_a_turn_streams_steps_then_one_grounded_answer_and_never_the_models_thoughts():
    eng, _ = _engine([
        _resp([types.Part(text=SECRET, thought=True),
               _call("get_agency_digital_profile", agency="Social Services")]),
        _resp([types.Part(text=SECRET, thought=True),
               types.Part(text="Social Services holds 125 contracts. It spends $999.9M on them.")]),
    ])
    events = _run(eng, "How many technology contracts does DSS hold?")
    kinds = [e["type"] for e in events]
    # The lookup's two steps, then the model's own step while it reads them (design study step 7).
    assert kinds == ["start", "step", "step", "step", "step", "answer"]
    assert [events[3]["tool"], events[3]["label"], events[4]["ok"]] == [chat.MODEL_STEP, chat.READING_LABEL, True]
    assert events[1]["label"] == "Opening Social Services's Digital tab…" and events[1]["phase"] == "start"
    assert events[2]["phase"] == "end" and events[2]["ok"] is True
    ans = events[-1]
    # Grounded before it is sent: the invented figure is in no event at all. (`_`
    # keys are the api's, stripped by service.py before a reader; the thoughts are
    # not even in those.)
    assert json.dumps(ans["_history"]).count(SECRET) == 0
    blob = json.dumps([{k: v for k, v in e.items() if not k.startswith("_")} for e in events])
    assert "125 contracts" in ans["answer"] and "$999.9M" not in ans["answer"]
    assert ans["removed"] == [{"sentence": "It spends $999.9M on them.", "figures": ["$999.9M"]}]
    assert SECRET not in blob
    assert ans["tools"] == ["get_agency_digital_profile"] and not ans["out_of_scope"]
    assert ans["cost_usd"] == gemini_agent.cost_usd("gemini-3.8-flash", ans["usage"]) > 0


def test_out_of_scope_ends_the_turn_with_the_fixed_reply_and_a_working_link():
    eng, models = _engine([
        _resp([_call("out_of_scope", topic="nycha"), _call("get_renewal_queue")]),
    ])
    # Every area is in scope since #1617; NYCHA's own procurement is still not (owner, 2026-10-07).
    events = _run(eng, "What did NYCHA's boiler contracts cost?")
    ans = events[-1]
    assert ans["out_of_scope"] is True
    assert ans["answer"] == scope.out_of_scope_reply("nycha")
    assert "https://databook.nyc/o/170020034-new-york-city-housing-authority" in ans["answer"]
    # The tool asked for alongside out_of_scope never ran, and there are no steps.
    assert [e["type"] for e in events] == ["start", "answer"] and ans["tools"] == []
    assert len(models[0].seen) == 1


def test_an_unknown_topic_falls_back_to_search():
    assert scope.out_of_scope_reply("weather").endswith("https://databook.nyc/search")
    assert scope.out_of_scope_reply(None).endswith("https://databook.nyc/search")


def test_a_follow_up_continues_the_conversation_and_earlier_results_back_its_figures():
    eng, models = _engine(
        [_resp([_call("get_renewal_queue")]), _resp([types.Part(text="DSS has 125 contracts.")])],
        [_resp([types.Part(text="Those 125 contracts carry $167.7M.")])],   # no tool call this turn
    )
    first = _run(eng, "Which agency has the most?")[-1]
    second = _run(eng, "How much do they carry?", cid=first["conversation_id"])[-1]
    assert second["type"] == "answer" and second["turn"] == 2
    assert second["answer"] == "Those 125 contracts carry $167.7M." and second["removed"] == []
    # The model saw turn 1 (question, tool call, tool result, answer) before the follow-up.
    sent = models[1].seen[0]
    assert sent[0].parts[0].text == "Which agency has the most?"
    assert sent[-1].parts[0].text == "How much do they carry?" and len(sent) == 5


def test_a_conversation_is_never_capped_and_someone_elses_reads_as_expired():
    """Owner, 2026-10-06: no cap on questions per conversation (it was 6)."""
    eng, _ = _engine(*[[_resp([types.Part(text="ok")])] for _ in range(26)])
    cid = _run(eng, "q", owner="alice")[-1]["conversation_id"]
    stranger = _run(eng, "q", cid=cid, owner="bob")[-1]
    assert stranger["code"] == "conversation_expired"
    assert _run(eng, "q", cid="no-such-id", owner="alice")[-1]["code"] == "conversation_expired"
    for n in range(2, 26):
        ev = _run(eng, f"q{n}", cid=cid, owner="alice")[-1]
        assert ev["type"] == "answer" and ev["turn"] == n and "turns_left" not in ev


def test_a_conversation_expires_after_its_ttl():
    now = [0.0]
    eng, _ = _engine([_resp([types.Part(text="ok")])], clock=lambda: now[0])
    cid = _run(eng, "q")[-1]["conversation_id"]
    now[0] += chat.CONVERSATION_TTL_S + 1
    assert _run(eng, "q", cid=cid)[-1]["code"] == "conversation_expired"


def test_a_slow_turn_times_out_with_a_plain_error():
    class Slow:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def ask(self, *a, **k):
            await asyncio.sleep(5)

    eng = chat.ChatEngine(lambda: Slow(), model="gemini-3.8-flash", timeout_s=0.05)
    assert [e.get("code") for e in _run(eng, "q")] == [None, "timeout"]


def test_an_mcp_cancel_scope_leak_is_a_failed_turn_with_its_cost_and_a_real_cancel_propagates():
    # A deploy recreating mcp mid-turn leaked the MCP client's CancelledError (2026-10-28):
    # uncaught, the stream ended with no answer and the ticket was never settled.
    class Leaks:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def incurred_usd(self):
            return 0.0005

        async def ask(self, *a, **k):
            raise asyncio.CancelledError()

    eng = chat.ChatEngine(lambda: Leaks(), model="gemini-3.8-flash")
    ev = _run(eng, "q")[-1]
    assert ev["code"] == "failed" and ev["cost_usd"] == 0.0005

    class Hangs(Leaks):
        async def ask(self, *a, **k):
            await asyncio.sleep(5)

    async def cancelled():
        t = asyncio.create_task(chat.ChatEngine(lambda: Hangs(), model="gemini-3.8-flash").turn("q", None))
        await asyncio.sleep(0.01)
        t.cancel()
        with pytest.raises(asyncio.CancelledError) as e:
            await t
        # Review 2026-11-14 M20: the real cancel carries what the turn had spent, so the
        # service settles it with that, never with nothing.
        assert e.value.cost_usd == 0.0005
    asyncio.run(cancelled())


class HangsAfter(StubModels):
    """Plays its model turns, then never answers (the turn times out waiting)."""
    async def generate_content(self, model, contents, config):
        if not self.turns:
            await asyncio.sleep(30)
        return await super().generate_content(model, contents, config)


def test_a_gemini_turn_that_times_out_after_two_model_calls_settles_their_cost():
    # Was settled at $0 (2026-10-11): spend that escaped the daily ceiling.
    models = HangsAfter([_resp([_call("get_renewal_queue")]), _resp([_call("get_agency_digital_profile", agency="DSS")])])
    eng = chat.ChatEngine(lambda: Entered(models), model="gemini-3.8-flash", timeout_s=0.3)
    ev = _run(eng, "q")[-1]
    two_calls = {"input_tokens": 2000, "output_tokens": 300, "cache_read_input_tokens": 0}
    assert ev["code"] == "timeout"
    # ...plus the worst case for the third call, cut off mid-flight (review 2026-11-14 M20).
    assert ev["cost_usd"] == pytest.approx(gemini_agent.cost_usd("gemini-3.8-flash", two_calls) + GEMINI_CUT_OFF)


GEMINI_CUT_OFF = gemini_agent.charged_usd("gemini-3.8-flash", gemini_agent.CUT_OFF_USAGE)


def test_a_gemini_turn_cut_off_before_any_call_completes_is_charged_the_worst_case():
    # Was settled at $0 (owner ruling 2026-11-14: a cut-off call is charged a worst-case estimate).
    eng = chat.ChatEngine(lambda: Entered(HangsAfter([])), model="gemini-3.8-flash", timeout_s=0.1)
    ev = _run(eng, "q")[-1]
    assert ev["code"] == "timeout" and ev["cost_usd"] == pytest.approx(GEMINI_CUT_OFF) and GEMINI_CUT_OFF > 0.05


def test_a_real_cancel_mid_call_carries_the_worst_case_to_the_settle():
    # A shutdown cancelling the turn while the model call runs: the cancel carries the
    # completed calls' cost (none here) plus the cut-off call's worst case.
    async def cancelled():
        eng = chat.ChatEngine(lambda: Entered(HangsAfter([])), model="gemini-3.8-flash")
        t = asyncio.create_task(eng.turn("q", None))
        await asyncio.sleep(0.05)
        t.cancel()
        with pytest.raises(asyncio.CancelledError) as e:
            await t
        assert e.value.cost_usd == pytest.approx(GEMINI_CUT_OFF)
    asyncio.run(cancelled())


def test_bad_questions_are_refused_before_any_model_call():
    eng = chat.ChatEngine(lambda: (_ for _ in ()).throw(AssertionError("no agent")), model="m")
    assert _run(eng, "   ")[-1]["code"] == "empty_question"
    assert _run(eng, "x" * (chat.MAX_QUESTION_CHARS + 1))[-1]["code"] == "question_too_long"


def test_every_allowlisted_tool_has_a_plain_label_and_none_shows_a_function_name():
    # The whole set the chat can call is pinned in test_steps.py (W0 widened it to procurement
    # and the project tools); here every label reads as words.
    assert scope.chat_tools(scope.ALL_AREAS) <= set(steps.LABELS)
    for name in steps.LABELS:
        text = steps.label(name, {})
        assert text.endswith("…") and "_" not in text and "{" not in text, (name, text)
    assert steps.label("get_agency_digital_profile", {"agency": "x" * 200}) == "Opening the agency's Digital tab…"
    assert steps.label("get_web_estate_host", {"host": "a866-dcwpbp.nyc.gov"}) == \
        "Looking at the public web host a866-dcwpbp.nyc.gov…"
    assert steps.label("get_web_estate_host", {}) == "Looking at the public web host…"


def test_the_scoped_prompt_asks_for_the_tool_and_forbids_derived_figures():
    assert "call out_of_scope" in scope.SYSTEM_DS
    assert "Never compute a figure yourself" in scope.SYSTEM_DS
    # The owner's first chat (2026-10-06): "how much" answered with a list, ended
    # contracts read as current, "ceilings", and an internal `licence` code.
    for rule in ("lead with the total a tool prints", "still running or has ended",
                 'never a "ceiling"', "never an internal code", "link that page"):
        assert rule in scope.SYSTEM_DS, rule
    assert scope.OUT_OF_SCOPE.name not in scope.TOOLS
    assert set(scope.OUT_OF_SCOPE.parameters_json_schema["properties"]["topic"]["enum"]) == set(scope.REDIRECTS)


# ── saved conversations (phase B) ───────────────────────────────────────────

def test_a_follow_up_continues_from_the_stored_copy_on_an_engine_that_never_saw_it():
    """As after a restart, or days later: the api hands back the history, and the
    earlier tool results inside it still back the follow-up's figures."""
    first_eng, _ = _engine([_resp([_call("get_renewal_queue")]), _resp([types.Part(text="DSS has 125 contracts.")])])
    first = _run(first_eng, "Which agency has the most?", owner="person:7")[-1]
    stored = json.loads(json.dumps({"history": first["_history"], "turns": first["turn"]}))   # through Postgres
    fresh, models = _engine([_resp([types.Part(text="Those 125 contracts carry $167.7M.")])])
    events = []

    async def emit(ev):
        events.append(ev)
    second = asyncio.run(fresh.turn("How much do they carry?", first["conversation_id"], owner="person:7",
                                    emit=emit, stored=stored))
    assert second["type"] == "answer" and second["turn"] == 2
    assert second["removed"] == [], "the stored tool result backs $167.7M"
    sent = models[0].seen[0]
    assert sent[0].parts[0].text == "Which agency has the most?" and len(sent) == 5
    assert len(second["_history"]) == 6 and second["conversation_id"] == first["conversation_id"]


def test_the_history_survives_json_with_its_thought_signatures():
    sig = os.urandom(32)
    contents = [types.Content(role="user", parts=[types.Part(text="q")]),
                types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(
                    name="get_renewal_queue", args={"limit": 5}), thought_signature=sig)]),
                types.Content(role="user", parts=[types.Part.from_function_response(
                    name="get_renewal_queue", response={"result": TOOL_TEXT})])]
    back = chat.load_history(json.loads(json.dumps(chat.dump_history(contents))))
    assert back == contents and back[1].parts[0].thought_signature == sig
    assert chat.results_from_history(back) == [TOOL_TEXT]


def test_the_model_is_sent_only_the_last_20_turns_and_the_stored_history_is_trimmed_to_them(monkeypatch):
    """However long the conversation, the model is sent its last HISTORY_TURNS turns
    (whole turns: a turn's tool call and reply stay together) plus the new question;
    a follow-up's figures are checked against the lookups inside that window. (S0c's
    result trimming is off here: test_old_lookup_results_are_trimmed_and_stop_being_evidence.)"""
    monkeypatch.setenv("ASK_KEEP_RESULT_TURNS", "off")
    turns = []
    for n in range(1, 24):      # 23 earlier turns, each with one lookup
        turns += [types.Content(role="user", parts=[types.Part(text=f"question {n}")]),
                  types.Content(role="model", parts=[_call("get_renewal_queue")]),
                  types.Content(role="user", parts=[types.Part.from_function_response(
                      name="get_renewal_queue", response={"result": f"queue {n}: {n * 100:,} contracts"})]),
                  types.Content(role="model", parts=[types.Part(text=f"answer {n}")])]
    stored = {"history": chat.dump_history(turns), "turns": 23}
    eng, models = _engine([_resp([types.Part(text="Turn 4 had 400 contracts; turn 3 had 300 contracts.")])])
    ev = asyncio.run(eng.turn("And earlier?", "c" * 22, owner="person:7", stored=stored))
    sent = models[0].seen[0]
    questions = [c.parts[0].text for c in sent if c.role == "user" and c.parts[0].text]
    assert questions[0] == "question 4" and questions[-1] == "And earlier?" and len(questions) == chat.HISTORY_TURNS + 1
    assert ev["type"] == "answer" and ev["turn"] == 24
    # 400 is in the window (turn 4); 300 (turn 3) is not: the model cannot have seen it
    assert [r["figures"] for r in ev["removed"]] == [["300"]], ev["removed"]
    kept = chat.load_history(ev["_history"])
    kept_q = [c.parts[0].text for c in kept if c.role == "user" and c.parts[0].text]
    assert len(kept_q) == chat.HISTORY_TURNS and kept_q[0] == "question 5" and kept_q[-1] == "And earlier?"


def _turns_with_lookups(n):
    out = []
    for k in range(1, n + 1):
        out += [types.Content(role="user", parts=[types.Part(text=f"question {k}")]),
                types.Content(role="model", parts=[_call("get_renewal_queue", limit=k)]),
                types.Content(role="user", parts=[types.Part.from_function_response(
                    name="get_renewal_queue", response={"result": f"queue {k}: {k * 100:,} contracts"})]),
                types.Content(role="model", parts=[types.Part(text=f"answer {k}")])]
    return out


def test_old_lookup_results_are_trimmed_and_stop_being_evidence(monkeypatch):
    """S0c (docs/ONE-CHAT-PLAN.md §7.2): only the last KEEP_RESULT_TURNS earlier turns keep
    their lookup results. An older figure is removed unless looked up again; the call itself
    stays, so the model can run it again; and the trimmed history is what is stored."""
    monkeypatch.delenv("ASK_KEEP_RESULT_TURNS", raising=False)
    stored = {"history": chat.dump_history(_turns_with_lookups(6)), "turns": 6}
    eng, models = _engine([_resp([types.Part(text="Turn 6 had 600 contracts; turn 2 had 200 contracts.")])])
    ev = asyncio.run(eng.turn("Compare them", "c" * 22, owner="person:7", stored=stored))
    sent = models[0].seen[0]
    results = [p.function_response.response["result"] for c in sent for p in c.parts or [] if p.function_response]
    assert [r.startswith(chat.TRIM_MARK) for r in results] == [True, True, True, False, False, False]
    assert "200" not in " ".join(results[:3]) and "get_renewal_queue" in results[0], "the stub names the tool to re-run"
    calls = [p.function_call for c in sent for p in c.parts or [] if p.function_call]
    assert [dict(f.args) for f in calls] == [{"limit": k} for k in range(1, 7)], "every call kept, with its arguments"
    assert [r["figures"] for r in ev["removed"]] == [["200"]], "turn 2's figure is gone; turn 6's still backs the answer"
    assert ev["_timings"]["sent_trimmed"] == 3 and ev["_timings"]["sent_history_turns"] == 6
    kept = chat.load_history(ev["_history"])
    assert sum(1 for c in kept for p in c.parts or [] if p.function_response
               and p.function_response.response["result"].startswith(chat.TRIM_MARK)) == 3, \
        "stored as sent: the next question trims what has since fallen out of the last turns"


def test_trimming_keeps_a_valid_history_never_edits_in_place_and_is_idempotent():
    hist = _turns_with_lookups(5)
    before = chat.dump_history(hist)
    out, n = chat.trim_results(hist, 2)
    assert n == 3 and chat.dump_history(hist) == before, "the input is never changed"
    assert len(out) == len(hist) and [c.role for c in out] == [c.role for c in hist]
    again, n2 = chat.trim_results(out, 2)
    assert n2 == 0 and chat.dump_history(again) == chat.dump_history(out)
    assert chat.trim_results(hist, None) == (hist, 0) and chat.trim_results(hist, 9) == (hist, 0)
    assert chat.trim_results(hist, 0)[1] == 5
    # A stub carries no figure a later answer could be grounded on.
    assert not any(ch.isdigit() for ch in chat._trimmed("get_renewal_queue"))


def test_an_openrouter_history_is_trimmed_by_its_own_shape():
    hist = []
    for k in range(1, 5):
        hist += [{"role": "user", "content": f"question {k}"},
                 {"role": "assistant", "content": None, "tool_calls": [
                     {"id": f"t{k}", "type": "function", "function": {"name": "get_renewal_queue", "arguments": "{}"}}]},
                 {"role": "tool", "tool_call_id": f"t{k}", "content": f"queue {k}: {k * 100} contracts"},
                 {"role": "assistant", "content": f"answer {k}"}]
    out, n = chat.trim_results(hist, 1)
    tools = [m["content"] for m in out if m["role"] == "tool"]
    assert n == 3 and tools[-1] == "queue 4: 400 contracts" and all(t.startswith(chat.TRIM_MARK) for t in tools[:3])
    assert "get_renewal_queue" in tools[0] and hist[2]["content"] == "queue 1: 100 contracts"


def test_the_setting_reads_off_a_number_or_falls_back(monkeypatch):
    for raw, want in (("off", None), ("all", None), ("0", 0), ("5", 5), ("-2", 0), ("lots", chat.KEEP_RESULT_TURNS)):
        monkeypatch.setenv("ASK_KEEP_RESULT_TURNS", raw)
        assert chat.keep_result_turns() == want, raw
    monkeypatch.delenv("ASK_KEEP_RESULT_TURNS")
    assert chat.keep_result_turns() == chat.KEEP_RESULT_TURNS


def test_a_window_cuts_only_at_a_question():
    c = [types.Content(role="user", parts=[types.Part(text="q1")]),
         types.Content(role="model", parts=[_call("get_renewal_queue")]),
         types.Content(role="user", parts=[types.Part.from_function_response(name="get_renewal_queue", response={"result": "x"})]),
         types.Content(role="model", parts=[types.Part(text="a1")]),
         types.Content(role="user", parts=[types.Part(text="q2")]),
         types.Content(role="model", parts=[types.Part(text="a2")])]
    assert chat.window(c, 1) == c[4:] and chat.window(c, 2) == c and chat.window(c, 5) == c and chat.window(c, 0) == []


def _run_stored(eng, stored):
    return asyncio.run(eng.turn("q", "c" * 22, owner="person:7", stored=stored))


# ── where a turn's time goes (design study 2026-11-20, step 1) ─────────────

class TickClock:
    """A clock that moves 0.25 s each time it is read: every span is a whole number of ticks."""
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.25
        return self.t


def test_an_answer_carries_its_timings_for_the_api_and_none_of_its_content():
    clock = TickClock()
    models = StubModels([
        _resp([_call("get_agency_digital_profile", agency="Social Services")]),
        _resp([types.Part(text="Social Services holds 125 contracts.")]),
    ])
    entered = Entered(models)
    entered.agent.clock = clock
    entered.agent.timings["connect_ms"] = {"databook": 15, "govoss": 900}
    eng = chat.ChatEngine(lambda: entered, model="gemini-3.8-flash", clock=clock)
    ans = _run(eng, "How many technology contracts does DSS hold?")[-1]
    t = ans["_timings"]
    assert set(t) == {"connect_ms", "model_ms", "tool_ms", "ground_ms", "evidence_chars",
                      "turn_ms", "input_tokens", "output_tokens",
                      # S0b: what the turn sent, piece by piece, as sizes
                      "sent_question_chars", "sent_trimmed", "sent_history_chars", "sent_history_turns",
                      "sent_system_chars", "sent_tools", "sent_tools_chars", "sent_lookups", "sent_lookup_chars"}
    assert t["sent_question_chars"] == len("How many technology contracts does DSS hold?")
    assert t["sent_lookups"] == 1 and t["sent_lookup_chars"] == len(TOOL_TEXT)
    assert t["sent_system_chars"] == len(scope.SYSTEM_DS) and t["sent_tools"] >= 1 and t["sent_tools_chars"] > 0
    assert t["sent_history_turns"] == 0 and t["sent_trimmed"] == 0
    assert t["connect_ms"] == {"databook": 15, "govoss": 900}, "the handshakes __aenter__ measured are kept"
    assert t["model_ms"] == [250, 250] and t["tool_ms"] == [["get_agency_digital_profile", 250]]
    assert t["ground_ms"] == 250 and t["evidence_chars"] == len(TOOL_TEXT)
    assert t["input_tokens"] == 2000 and t["output_tokens"] == 300 and t["turn_ms"] > 0
    blob = json.dumps(t)
    assert "Social Services" not in blob and "125" not in blob and "DSS" not in blob, "numbers and names only"


def test_a_timed_out_turn_still_carries_what_was_measured():
    class Slow:
        timings = {"connect_ms": {"databook": 12}, "model_ms": [400], "tool_ms": []}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def ask(self, *a, **k):
            await asyncio.sleep(5)

    eng = chat.ChatEngine(lambda: Slow(), model="gemini-3.8-flash", timeout_s=0.05)
    err = _run(eng, "q")[-1]
    assert err["code"] == "timeout"
    assert err["_timings"]["connect_ms"] == {"databook": 12} and err["_timings"]["model_ms"] == [400]
    assert err["_timings"]["turn_ms"] >= 50
