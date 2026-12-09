"""The artifact chat (design study 2026-11-21, B2a): one stop tool, set_view, checked by the
same rules as the page's controls; the reply composed from the change, never the model's
figures; chosen by the charge, never the request. Fictional data only."""
import json
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from fastapi.testclient import TestClient  # noqa: E402

import artifact_chat  # noqa: E402
import artview  # noqa: E402
import gate  # noqa: E402
import service  # noqa: E402

ART = {"id": "Ab3dEf6hIj9kLm2n", "kind": "table", "title": "Sample: paid by vendor", "head_version": 3,
       "thread_id": None, "view": {"sort": {"key": "paid", "dir": "desc"}},
       "table": {"title": "Sample: paid by vendor", "rows": 4, "total_rows": 40, "has_chart": True,
                 "columns": [{"key": "vendor", "label": "Vendor", "format": "text"},
                             {"key": "agency", "label": "Agency", "format": "text"},
                             {"key": "paid", "label": "Paid", "format": "money"}],
                 "values": {"vendor": ["Sample Carting", "Sample Salt"], "agency": ["Dept A", "Dept B"]}}}


class Charge:
    def __init__(self, artifact=ART, conversation=None):
        self.artifact, self.conversation = artifact, conversation


class StubAgent:
    """Answers each model call with the next canned message; records what it was sent."""
    def __init__(self, *messages):
        self.messages, self.sent, self.deadline = list(messages), [], None

    def _body(self, msgs, tools, limited):
        return {"messages": msgs, "tools": tools}

    async def _model_call(self, aw):
        return await aw

    async def _complete(self, body):
        self.sent.append(body)
        return {"choices": [{"message": self.messages.pop(0)}], "usage": {"prompt_tokens": 100, "completion_tokens": 20, "cost": 0.0001}}


def view_call(args, cid="c1"):
    return {"content": "", "tool_calls": [{"id": cid, "type": "function",
                                           "function": {"name": "set_view", "arguments": json.dumps(args)}}]}


def run(coro):
    import asyncio
    return asyncio.run(coro)


def test_a_change_is_one_call_and_the_reply_is_composed_from_it():
    agent = StubAgent(view_call({"sort": {"key": "paid", "dir": "desc"},
                                 "filters": [{"key": "agency", "op": "eq", "value": "Dept A"}],
                                 "chart": {"kind": "column", "label": "vendor", "value": "paid"}}))
    events = []

    async def emit(ev):
        events.append(ev)
    final = run(artifact_chat.turn("only Dept A, as columns", Charge(), "m", emit=emit, agent=agent))
    assert len(agent.sent) == 1 and [t["function"]["name"] for t in agent.sent[0]["tools"]] == ["set_view"]
    assert final["type"] == "answer" and final["tools"] == ["set_view"]
    assert final["answer"] == "Showing only rows where Agency is Dept A; Made it a column chart of Paid."
    assert final["_artifact_edit"] == {"id": ART["id"], "base_version": 3, "view": {
        "filters": [{"key": "agency", "op": "eq", "value": "Dept A"}], "sort": {"key": "paid", "dir": "desc"},
        "chart": {"kind": "column", "label": "vendor", "value": "paid"}}}
    assert [e["type"] for e in events] == ["start", "step", "step"]
    assert final["_history"][-2:] == [{"role": "user", "content": "only Dept A, as columns"},
                                      {"role": "assistant", "content": final["answer"]}]
    system = agent.sent[0]["messages"][0]["content"]
    assert "agency: Agency, text" in system and "Dept A; Dept B" in system and '"sort"' in system


def test_a_refused_view_goes_back_once_then_is_said_in_words():
    bad = view_call({"columns": ["amount"]})
    agent = StubAgent(bad, view_call({"columns": ["vendor", "paid"], "sort": {"key": "paid", "dir": "desc"}}, "c2"))
    final = run(artifact_chat.turn("hide agency", Charge(), "m", agent=agent))
    assert len(agent.sent) == 2
    tool_msg = agent.sent[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and "Its columns: Vendor, Agency, Paid" in tool_msg["content"]
    assert final["answer"] == "Hid Agency." and final["_artifact_edit"]["view"]["columns"] == ["vendor", "paid"]

    agent = StubAgent(bad, bad)
    final = run(artifact_chat.turn("hide agency", Charge(), "m", agent=agent))
    assert final["_artifact_edit"] is None and final["answer"].startswith("I couldn't make that change:")


def test_words_with_a_figure_never_reach_the_reader_and_no_change_is_no_edit():
    agent = StubAgent({"content": "Sample Salt was paid $412M in 2026, the most."})
    final = run(artifact_chat.turn("who got the most?", Charge(), "m", agent=agent))
    assert "412" not in final["answer"] and final["_artifact_edit"] is None and final["tools"] == []
    agent = StubAgent({"content": "I can sort or filter the saved rows, but not add new data."})
    assert run(artifact_chat.turn("add 2027", Charge(), "m", agent=agent))["answer"].startswith("I can sort")
    agent = StubAgent(view_call({"sort": {"key": "paid", "dir": "desc"}}))
    final = run(artifact_chat.turn("sort by paid", Charge(), "m", agent=agent))
    assert final["_artifact_edit"] is None and final["answer"] == artifact_chat.NO_CHANGE
    assert "already looks" not in final["answer"] and "Nothing changed" in final["answer"]


def test_a_follow_up_continues_its_thread_with_its_history():
    stored = {"id": "thread-0001", "turns": 2, "history": [
        {"role": "user", "content": "sort by paid"}, {"role": "assistant", "content": "Sorted by Paid, highest first."},
        {"role": "tool", "content": "never replayed"}]}
    agent = StubAgent({"content": "Done nothing."})
    final = run(artifact_chat.turn("thanks", Charge(conversation=stored), "m", agent=agent))
    assert final["conversation_id"] == "thread-0001" and final["turn"] == 3
    roles = [m["role"] for m in agent.sent[0]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


def test_the_agent_and_api_view_rules_are_one_file():
    here = os.path.dirname(os.path.abspath(__file__))
    a = open(os.path.join(here, "..", "artview.py"), encoding="utf-8").read()
    b = open(os.path.join(here, "..", "..", "api", "modules", "artview.py"), encoding="utf-8").read()
    assert a == b
    assert artview.MAX_ROWS == 50


# ── the service: the charge picks the engine ─────────────────────────────────

class FakeEngine:
    conversations = {}
    model = "m"

    def __init__(self):
        self.ran = 0

    async def turn(self, question, conversation_id=None, owner=None, emit=None, **k):
        self.ran += 1
        final = {"type": "answer", "answer": "chat", "model": "m", "tools": [], "removed": [], "out_of_scope": False,
                 "conversation_id": "c1", "turn": 1, "cost_usd": 0.0, "_history": []}
        await emit(final)
        return final


class FakeApi:
    def __init__(self, redeem, settle):
        self.redeem, self.settle, self.calls = redeem, settle, []

    def __call__(self, request):
        body = json.loads(request.content or b"{}")
        self.calls.append((request.url.path, body))
        return httpx.Response(200, json=self.redeem if request.url.path == "/ask/redeem" else self.settle)


def _app(monkeypatch, engine, api):
    monkeypatch.setenv("ASK_GATE", "api")
    monkeypatch.setenv("ASK_API_URL", "http://api:8000")
    monkeypatch.setenv("ASK_AGENT_KEY", "k" * 40)
    monkeypatch.setattr(service, "PROVIDER", "openrouter")
    return service.create_app(lambda: engine, http_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(api)))


def _events(resp):
    return [json.loads(x) for x in resp.text.splitlines() if x.strip()]


def _fake_turn(edit):
    async def turn(question, charge, model, emit=None, **k):
        final = {"type": "answer", "answer": "Hid Agency.", "model": model, "tools": ["set_view"], "removed": [],
                 "out_of_scope": False, "conversation_id": "thread-0001", "turn": 1, "cost_usd": 0.0001,
                 "_history": [], "_artifact_edit": edit}
        await emit({"type": "start", "conversation_id": "thread-0001", "turn": 1})
        return final
    return turn


def test_the_artifact_engine_is_chosen_by_the_charge_never_the_request(monkeypatch):
    edit = {"id": ART["id"], "base_version": 3, "view": {"columns": ["vendor", "paid"]}}
    monkeypatch.setattr(artifact_chat, "turn", _fake_turn(edit))
    engine = FakeEngine()
    api = FakeApi({"charge_id": 9, "person_id": 7, "questions_left": 5, "artifact": ART},
                  {"record_id": 31, "artifact": {"version": 4, "note": "Hid Agency"}})
    with TestClient(_app(monkeypatch, engine, api)) as c:
        evs = _events(c.post("/ask/run", json={"question": "hide agency"}, headers={"X-Ask-Ticket": "t" * 40}))
    assert engine.ran == 0, "the chat engine never runs an artifact's turn"
    final = evs[-1]
    assert final["answer"] == "Hid Agency." and final["artifact_version"] == 4
    assert "_artifact_edit" not in final and "_history" not in final
    settle = [b for p, b in api.calls if p == "/ask/settle"][0]
    assert settle["artifact"] == edit and settle["conversation"]["id"] == "thread-0001"

    # A charge with no artifact runs the chat, whatever the request carried.
    engine = FakeEngine()
    api = FakeApi({"charge_id": 9, "person_id": 7, "questions_left": 5}, {"record_id": 31})
    with TestClient(_app(monkeypatch, engine, api)) as c:
        evs = _events(c.post("/ask/run", json={"question": "q", "artifact": ART["id"]}, headers={"X-Ask-Ticket": "t" * 40}))
    assert engine.ran == 1 and evs[-1]["answer"] == "chat"
    assert "artifact" not in [b for p, b in api.calls if p == "/ask/settle"][0]


def test_a_change_the_api_did_not_write_says_so(monkeypatch):
    edit = {"id": ART["id"], "base_version": 3, "view": {"columns": ["vendor", "paid"]}}
    monkeypatch.setattr(artifact_chat, "turn", _fake_turn(edit))
    api = FakeApi({"charge_id": 9, "person_id": 7, "questions_left": 5, "artifact": ART},
                  {"record_id": 31, "artifact": {"version": None, "refused": "changed"}})
    with TestClient(_app(monkeypatch, FakeEngine(), api)) as c:
        final = _events(c.post("/ask/run", json={"question": "hide agency"}, headers={"X-Ask-Ticket": "t" * 40}))[-1]
    assert final["artifact_version"] is None and "changed in another tab" in final["answer"]


def test_a_change_for_another_artifact_is_never_sent(monkeypatch):
    for k, v in {"ASK_API_URL": "http://api", "ASK_AGENT_KEY": "k" * 40, "ASK_GATE": "api"}.items():
        monkeypatch.setenv(k, v)
    charge = gate.Charge(9, 7, 5, artifact={"id": ART["id"]})
    sent = []

    def api(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"record_id": 1})
    final = {"type": "answer", "answer": "x", "model": "m", "conversation_id": "t", "turn": 1, "_history": [],
             "_artifact_edit": {"id": "Zz3dEf6hIj9kLm2n", "base_version": 1, "view": {}}}

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(api)) as c:
            await gate.settle(charge, final, "q", c)
    run(go())
    assert "artifact" not in sent[0]


# ── run again (B3) ────────────────────────────────────────────────────────────

ART_CALL = {**ART, "call": {"tool": "get_spending", "args": {"agency": "Dept A", "fiscal_year": 2026}}}


def test_rerun_lookup_is_offered_only_for_a_recorded_open_lookup_and_sends_only_the_changes():
    assert [t["function"]["name"] for t in artifact_chat.tools_for(ART)] == ["set_view"]
    agent = StubAgent({"content": "", "tool_calls": [{"id": "r1", "type": "function", "function": {
        "name": "rerun_lookup", "arguments": json.dumps({"changes": {"fiscal_year": 2027}})}}]})
    final = run(artifact_chat.turn("same for 2027", Charge(artifact=ART_CALL), "m", agent=agent))
    assert [t["function"]["name"] for t in agent.sent[0]["tools"]] == ["set_view", "rerun_lookup"]
    assert '"fiscal_year": 2026' in agent.sent[0]["messages"][0]["content"]
    assert final["_artifact_edit"] == {"id": ART["id"], "base_version": 3, "rerun": {"args": {"fiscal_year": 2027}}}
    assert final["tools"] == ["rerun_lookup"]


def test_a_rerun_is_worded_by_the_api(monkeypatch):
    edit = {"id": ART["id"], "base_version": 3, "rerun": {"args": {"fiscal_year": 2027}}}
    monkeypatch.setattr(artifact_chat, "turn", _fake_turn(edit))
    api = FakeApi({"charge_id": 9, "person_id": 7, "questions_left": 5, "artifact": ART_CALL},
                  {"record_id": 31, "artifact": {"version": 4, "note": "Ran the lookup again with fiscal_year: 2027"}})
    with TestClient(_app(monkeypatch, FakeEngine(), api)) as c:
        final = _events(c.post("/ask/run", json={"question": "2027"}, headers={"X-Ask-Ticket": "t" * 40}))[-1]
    assert final["answer"] == "Ran the lookup again with fiscal_year: 2027." and final["artifact_version"] == 4
    settle = [b for p, b in api.calls if p == "/ask/settle"][0]
    assert settle["artifact"] == edit and "view" not in settle["artifact"]


def test_set_view_carries_only_the_change_and_remove_takes_a_setting_away():
    """Live check 2026-11-23: asked for the whole view, the model re-applied an earlier request
    from the thread ("Remove the caption." also hid a column and sorted). It now sends only the
    change; a removal is named, so a model that fills every field with null removes nothing."""
    cur = {"caption": "Sample caption", "sort": {"key": "paid", "dir": "desc"}, "chart": {"kind": "bar"}}
    rest = {"sort": {"key": "paid", "dir": "desc"}, "chart": {"kind": "bar"}}
    assert artifact_chat.merge_view(cur, {"remove": ["caption"]}) == rest
    assert artifact_chat.merge_view(cur, {"caption": None, "sort": None, "limit": None}) == cur, "a stray null removes nothing"
    assert artifact_chat.merge_view(cur, {"remove": ["chart"]})["chart"] is None, "no chart is kept as chart null"
    assert artifact_chat.merge_view(cur, {"chart": None})["chart"] is None
    assert artifact_chat.merge_view(cur, {"limit": 5}) == {**cur, "limit": 5}
    assert artifact_chat.merge_view(cur, {"sort": {"key": "n"}, "remove": ["sort"]})["sort"] == {"key": "n"}, "a setting given wins"
    assert artifact_chat.merge_view({}, None) is None
    assert "ONLY the settings" in artifact_chat.SET_VIEW["function"]["description"]
    system = artifact_chat.system_prompt(ART)
    assert "hide Agency" not in system and "COMPLETE" not in system, "no example a real table could match"
