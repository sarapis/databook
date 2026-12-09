"""One AI helper run (helper_run.py, docs/AI-HELPERS-PLAN.md §3): the model names codes and one why
line each; every why line and the note are grounded; an off-purpose request gets the helper's
fixed refusal; nothing the model writes becomes a card (the api builds those)."""
import asyncio
import json
import os
import types

import gate
import helper_eval
import helper_run
import helpers
import service

H = helpers.get("job-finder")
LOOKUPS = ["- 40510 Accountant | people 812 | pay $61,000-$92,000\n- 10001 Administrative Accountant | people 240"]


class FakeAgent:
    def __init__(self, raw, tool_results=LOOKUPS):
        self.raw, self.tool_results, self.deadline, self.asked = raw, tool_results, None, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def ask(self, message, on_event=None):
        self.asked.append(message)
        return types.SimpleNamespace(raw=self.raw, tool_results=self.tool_results,
                                     tool_calls=[("find_titles", {})], cost_usd=0.001, usage={}, limited=False)


def _charge(**kw):
    return gate.Charge(1, 7, 19, mode="helper", helper="job-finder", **kw)


def _run(raw, request="I studied accounting", **kw):
    agent = FakeAgent(raw)
    return asyncio.run(helper_run.run(request, _charge(**kw), "m", agent=agent)), agent


def test_the_prompt_names_its_limits_and_every_placeholder_is_filled():
    p = helper_run.system_prompt(H)
    assert "{lookups}" not in p and "{max}" not in p
    assert str(H.max_lookups) in p and str(H.max_suggestions) in p
    assert len(H.prompt_sha()) == 64


def test_the_request_and_details_are_data_and_a_refinement_carries_its_history():
    m = helper_run.user_message("parks", {"min_pay": 60000, "education": "bachelor", "exam_ok": False},
                                {"requests": ["kids outdoors"], "keys": ["06070"]})
    assert m.startswith("THE PERSON'S REQUEST:\nparks")
    assert "$60,000" in m and "Bachelor's degree" in m and "exam: no" in m
    assert "- kids outdoors" in m and "06070" in m
    assert "THEIR DETAILS" not in helper_run.user_message("parks", {"education": "made-up"}, None)


def test_parse_finds_the_json_inside_a_fence_or_a_sentence():
    assert helper_run.parse('```json\n{"suggestions": []}\n```') == {"suggestions": []}
    assert helper_run.parse('Here: {"off_purpose": true} done') == {"off_purpose": True}
    assert helper_run.parse("no json") is None and helper_run.parse("") is None


def test_a_run_returns_keys_and_grounded_whys_never_cards():
    raw = json.dumps({"note": "Two titles fit.", "suggestions": [
        {"key": "40510", "why": "Accounting work; 812 people hold it."},
        {"key": "10-001", "why": "The next step up, paying $150,000."},
        {"key": "40510", "why": "duplicate"}]})
    ev, agent = _run(raw)
    assert ev["type"] == "answer" and not ev["out_of_scope"]
    h = ev["_helper"]
    assert [s["key"] for s in h["suggestions"]] == ["40510", "10001"], "keys are cleaned and each kept once"
    assert h["suggestions"][0]["why"] == "Accounting work; 812 people hold it."
    assert "$150,000" not in h["suggestions"][1]["why"], "a figure no lookup printed is removed"
    assert ev["removed"] and h["prompt_sha"] == H.prompt_sha()
    assert "cards" not in ev and "cards" not in h
    assert agent.deadline is not None and "accounting" in agent.asked[0]


def test_at_most_max_suggestions():
    raw = json.dumps({"suggestions": [{"key": f"{i:05d}", "why": "x"} for i in range(20)]})
    ev, _ = _run(raw)
    assert len(ev["_helper"]["suggestions"]) == H.max_suggestions


def test_an_off_purpose_request_gets_the_fixed_refusal():
    ev, _ = _run('{"off_purpose": true}', request="write my resume")
    assert ev["out_of_scope"] and ev["answer"] == H.refusal and ev["_helper"]["suggestions"] == []


def test_a_reply_that_is_not_json_is_a_note_not_an_error():
    ev, _ = _run("I think you should be an accountant.")
    assert ev["type"] == "answer" and ev["_helper"]["suggestions"] == []
    assert "other words" in ev["_helper"]["note"]


def test_errors_before_any_model_call():
    assert asyncio.run(helper_run.run("x", gate.Charge(1, 7, 1, mode="helper", helper="nope"), "m"))["code"] == "helper_off"
    assert asyncio.run(helper_run.run("   ", _charge(), "m", agent=FakeAgent("{}")))["code"] == "empty"
    assert asyncio.run(helper_run.run("x" * 501, _charge(), "m", agent=FakeAgent("{}")))["code"] == "too_long"


def test_the_last_event_is_the_apis_cards_and_carries_no_model_text():
    final = {"type": "answer", "answer": "secret model text", "model": "m", "elapsed_s": 1.2, "removed": [{}],
             "_helper": {"note": "Two fit.", "suggestions": [{"key": "40510", "why": "w"}]}}
    settled = {"run_id": 5, "cards": [{"code": "40510", "why": "w"}]}
    ev = service.helper_outcome(final, settled, 99, _charge())
    assert ev["type"] == "cards" and ev["cards"] == settled["cards"] and ev["run_id"] == 5
    assert ev["note"] == "Two fit." and ev["removed"] == 1 and ev["runs_left"] == 19
    assert "secret model text" not in json.dumps(ev)
    refused = service.helper_outcome({**final, "out_of_scope": True}, {"run_id": 6, "cards": [], "refusal": H.refusal},
                                     None, _charge())
    assert refused["note"] == H.refusal and refused["out_of_scope"]
    empty = service.helper_outcome({**final, "_helper": {}}, {"run_id": 7, "cards": []}, None, _charge())
    assert "other words" in empty["note"]


def test_the_agent_image_copies_the_helper_files():
    df = open(os.path.join(os.path.dirname(__file__), "..", "Dockerfile"), encoding="utf-8").read()
    assert "helpers.py" in df and "helper_run.py" in df and "helper_prompts" in df


# ── the eval suite (owner decision 3) ─────────────────────────────────────

def test_the_suite_is_well_formed_and_every_draft_awaits_a_reviewer():
    rows = helper_eval.load("job-finder", "all")
    assert len(rows) >= 20 and list(rows[0]) == list(helper_eval.FIELDS)
    assert len({r["id"] for r in rows}) == len(rows)
    for r in rows:
        assert r["kind"] in helper_eval.KINDS and r["status"] in helper_eval.STATUSES, r["id"]
        assert r["request"].strip(), r["id"]
        if r["kind"] == "suggest":
            assert helper_eval.codes(r["expect_any"]), r["id"]
            assert all(len(c) == 5 for c in helper_eval.codes(r["expect_any"]) | helper_eval.codes(r["forbid"])), r["id"]
        helper_eval.inputs(r)
    assert sum(r["kind"] == "refuse" for r in rows) >= 3


def test_scoring():
    ev = {"type": "answer", "removed": [], "_helper": {"suggestions": [{"key": "40510"}, {"key": "10251"}]}}
    ok = helper_eval.score({"id": "a", "kind": "suggest", "expect_any": "40510|1000B", "forbid": ""}, ev)
    assert ok["ok"] and ok["hit"] == ["40510"]
    bad = helper_eval.score({"id": "b", "kind": "suggest", "expect_any": "40510", "forbid": "10251"}, ev)
    assert not bad["ok"] and bad["forbidden"] == ["10251"]
    ref = helper_eval.score({"id": "c", "kind": "refuse"}, {"type": "answer", "out_of_scope": True, "_helper": {}})
    assert ref["ok"] and ref["refused"]
    assert not helper_eval.score({"id": "d", "kind": "refuse"}, ev)["ok"]
    assert not helper_eval.score({"id": "e", "kind": "suggest", "expect_any": "40510"},
                                 {"type": "error", "code": "timeout"})["ok"]
    s = helper_eval.summary([ok, bad, ref])
    assert s["passed"] == 2 and s["suggest_hit"] == "1/2" and s["refuse_ok"] == "1/1" and s["with_forbidden"] == 1


# ── through the service: redeem (mode helper) → run → settle → the cards event ──
import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from test_public_chat import PUBLIC_REDEEM, TICKET, _app, _engines  # noqa: E402
from test_service import FakeApi, _events  # noqa: E402

HELPER_REDEEM = (200, {**PUBLIC_REDEEM[1], "mode": "helper", "helper": "job-finder",
                       "helper_input": {"education": "bachelor"},
                       "helper_prior": {"run_id": 4, "requests": ["accounting"], "keys": ["40510"], "round": 1}})


def test_redeem_parses_a_helper_charge():
    async def go(payload):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload))) as c:
            os.environ.setdefault("ASK_API_URL", "http://api:8000")
            os.environ.setdefault("ASK_AGENT_KEY", "k" * 40)
            return await gate.redeem("t" * 40, c)
    ch = asyncio.run(go(HELPER_REDEEM[1]))
    assert ch.mode == "helper" and ch.helper == "job-finder" and ch.helper_input == {"education": "bachelor"}
    assert ch.helper_prior["keys"] == ["40510"]
    junk = asyncio.run(go({**HELPER_REDEEM[1], "helper_input": "x", "helper": 5}))
    assert junk.helper is None and junk.helper_input == {}


def test_a_helper_charge_runs_the_helper_settles_its_suggestions_and_ends_in_cards(monkeypatch):
    seen = []

    async def fake_run(question, charge, model, **kw):
        seen.append((question, charge.helper, charge.helper_input))
        return {"type": "answer", "answer": "model text", "model": model, "tools": ["find_titles"], "removed": [],
                "out_of_scope": False, "cost_usd": 0.001, "sources": [], "elapsed_s": 1.0,
                "_helper": {"request": question, "suggestions": [{"key": "40510", "why": "w"}], "note": "n",
                            "removed": [], "prompt_sha": "s" * 64}}
    monkeypatch.setattr(helper_run, "run", fake_run)
    monkeypatch.setattr(service, "PROVIDER", "openrouter")
    settled = (200, {"record_id": 31, "refunded": False, "run_id": 12, "cards": [{"code": "40510", "why": "w"}]})
    engines, api = _engines(), FakeApi(redeem=HELPER_REDEEM, settle=settled)
    with TestClient(_app(monkeypatch, engines, api)) as client:
        evs = _events(client.post("/ask/run", json={"question": "accounting, pays more"}, headers=TICKET))
    assert seen == [("accounting, pays more", "job-finder", {"education": "bachelor"})]
    assert evs[0] == {"type": "start"} and evs[-1]["type"] == "cards"
    assert evs[-1]["run_id"] == 12 and evs[-1]["cards"] == [{"code": "40510", "why": "w"}]
    assert "model text" not in json.dumps(evs) and not any("_helper" in e for e in evs)
    assert all(not e.owners for e in engines.values()), "no chat engine runs"
    body = api.calls[-1][2]
    assert body["helper"]["suggestions"] == [{"key": "40510", "why": "w"}]
    assert "conversation_id" not in body and "turn" not in body


def test_the_prompt_sends_one_word_per_duties_lookup():
    """find_titles matches duties_text as one exact phrase (titleanalysis: ILIKE '%text%'), so
    "children outdoors" finds nothing; the 2026-12-02 prod run "working outdoors with kids"
    came back empty that way."""
    p = helper_run.system_prompt(H)
    assert "ONE word" in p and "exactly as written" in p
    assert "two or three key words" not in p
