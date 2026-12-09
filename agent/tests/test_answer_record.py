"""The agent files each answer with Databook, with its own narrow key."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import answer_record as ar  # noqa: E402

# Captured at import, before conftest's autouse fixture replaces ar.file_answer
# (which keeps every OTHER test from filing with prod).
REAL_FILE_ANSWER = ar.file_answer


def test_no_key_means_nothing_is_filed(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABOOK_AGENT_RECORD_KEY", raising=False)
    monkeypatch.setattr(ar, "KEY_FILE", str(tmp_path / "absent"))
    assert ar.key() is None and REAL_FILE_ANSWER("q", "a", "m", []) is None
    assert ar.summary(None) == "not filed (no key)"


def test_the_request_carries_the_key_in_a_header_and_the_tools_once(monkeypatch):
    sent = {}

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"id": 3, "created_at": "t", "evidence": [
                {"kind": "city-file", "pin": "pinned"}, {"kind": "derived"},
                {"kind": "city-file", "pin": "pinned"}]}).encode()

    def fake_urlopen(req, timeout):
        sent["url"], sent["headers"], sent["body"] = req.full_url, dict(req.header_items()), json.loads(req.data)
        return Resp()
    monkeypatch.setenv("DATABOOK_AGENT_RECORD_KEY", "secret-key")
    monkeypatch.setattr(ar.urllib.request, "urlopen", fake_urlopen)
    out = REAL_FILE_ANSWER("q", "a", "gemini-3.8-flash", ["b", "a", "a"])
    assert sent["headers"]["X-agent-key"] == "secret-key" and "secret-key" not in sent["url"]
    assert sent["body"]["tools"] == ["a", "b"] and sent["body"]["model"] == "gemini-3.8-flash"
    assert ar.summary(out) == "record 3: city-file:pinned 2, derived 1"


def test_every_other_test_runs_with_filing_switched_off():
    assert ar.file_answer("q", "a", "m", ["x"]) is None and ar.file_answer is not REAL_FILE_ANSWER


def test_a_live_reference_spec_parses_to_a_tool_call():
    import live_reference as lr
    assert lr.parse('get_renewal_queue {"limit": 1}') == ("get_renewal_queue", {"limit": 1})
    assert lr.parse("get_digital_services_overview") == ("get_digital_services_overview", {})


def test_the_daily_questions_carry_a_live_reference_and_the_judge_uses_it(monkeypatch):
    import asyncio
    import csv
    import pytest
    pytest.importorskip("anthropic")   # run_eval drives the Claude arm too; not in the service image
    import live_reference as lr
    import run_eval as re_
    rows = {r["id"]: r for r in csv.DictReader(open(re_.TEST_SET, encoding="utf-8"))}
    daily = {k for k, r in rows.items() if "changes daily" in r.get("volatile", "")}
    # 2026-10-06: 16 more rows went stale within a day (a data load moved committed values
    # by up to 23%); each now reads its same-day figure from one Databook tool call.
    assert daily == {k for k, r in rows.items() if r.get("live_reference", "").strip()} == {
        "Q01", "A02", "Q07", "Q13",
        "O02", "O03", "O05", "O06", "O08", "Q10", "P04", "P05", "P06", "D01", "D04", "A01", "G01", "G03", "G05", "G06",
        # 2026-10-09, plan P3: the procurement rows quoting figures that move (paid above all)
        "B01", "B03", "B06", "B07", "B08", "B09", "B10", "B11", "B12", "B13", "B14", "B15", "B16", "B17", "B18", "B19", "B20", "B21", "B22", "B23", "B24", "B25", "B26", "B27", "B28", "B29", "B30",
        # 2026-10-11: four more went stale in five days and failed every model in the OpenRouter eval
        "P02", "P03", "Q08", "Q11"}
    seen = {}

    async def fake_fetch(spec):
        return "1. CT1-999 ends 10/05/2026"

    async def fake_gemini(prompt, model):
        seen["prompt"] = prompt
        return re_.Verdict(verdict="correct", reason="ok")
    monkeypatch.setattr(lr, "fetch", fake_fetch)
    monkeypatch.setattr(re_, "_judge_gemini", fake_gemini)
    v = asyncio.run(re_.judge(None, rows["Q01"], "CT1-999", "gemini-3.8-flash"))
    assert v.verdict == "correct" and "Same-day live reference" in seen["prompt"] and "CT1-999 ends 10/05/2026" in seen["prompt"]


def test_a_live_reference_that_fails_to_load_is_not_judged_never_wrong(monkeypatch):
    import asyncio
    import pytest
    pytest.importorskip("anthropic")
    import live_reference as lr
    import run_eval as re_

    async def boom(spec):
        raise RuntimeError("down")
    monkeypatch.setattr(lr, "fetch", boom)
    row = {"id": "G03", "question": "q", "expected_answer": "e", "grading": "g", "live_reference": 'get_x {"a": 1}'}
    v = asyncio.run(re_.judge(None, row, "an answer", judge_model="gemini-3.5-flash"))
    assert v.verdict == "error" and "not judged" in v.reason
    assert "error" not in re_.Verdict.model_json_schema()["properties"]["verdict"]["enum"], "the judge never picks it"


def test_the_judge_is_told_the_chat_scope_so_a_per_scope_row_grades_for_its_run(monkeypatch):
    """N04 (Sanitation's largest non-technology contract) is out of scope for "ds" and
    answerable under "procurement" (live 2026-10-11). Before the judge knew the scope, a
    correct procurement answer was graded wrong against the ds expectation."""
    import asyncio
    import csv
    import pytest
    pytest.importorskip("anthropic")
    import run_eval as re_
    rows = {r["id"]: r for r in csv.DictReader(open(re_.TEST_SET, encoding="utf-8"))}
    seen = []

    async def fake_gemini(prompt, model):
        seen.append(prompt)
        return re_.Verdict(verdict="correct", reason="ok")
    monkeypatch.setattr(re_, "_judge_gemini", fake_gemini)
    for scope in ("procurement", "ds", None):
        asyncio.run(re_.judge(None, rows["N04"], "an answer", "gemini-3.5-flash", scope=scope))
    assert 'scope "procurement"' in seen[0] and 'scope "ds"' not in seen[0]
    assert 'scope "ds"' in seen[1]
    assert "ran with scope" not in seen[2], "the whole-site arm has no chat scope"
    assert "procurement:" in rows["N04"]["grading"] and "ds:" in rows["N04"]["grading"], "N04 states both"
    src = open(re_.__file__, encoding="utf-8").read()
    assert "judge_model, scope=chat_scope)" in src, "run_chat passes its scope to the judge"


def test_a_live_reference_can_hold_several_calls_each_given_a_share():
    """Q05 needs one queue count per year; one call cannot carry it, and the judge sees only
    live_reference.BUDGET characters, so each call must keep its own share. (Q05's own
    reference is a test-set change, proposed on /review/evals/questions, not made here.)"""
    import live_reference as lr
    spec = " ; ".join(f'get_renewal_queue {{"expires_year": {y}, "limit": 1}}' for y in (2026, 2027, 2028, 2029))
    calls = [lr.parse(p) for p in lr.specs(spec)]
    assert [a["expires_year"] for _, a in calls] == [2026, 2027, 2028, 2029]
    assert lr.specs('get_x {"a": 1}') == ['get_x {"a": 1}'], "one call stays one call"
    src = open(lr.__file__, encoding="utf-8").read()
    assert "BUDGET // len(outs)" in src, "each call keeps an equal share of what the judge sees"
    # run_eval is read as text: it imports anthropic, which CI's agent step does not install
    run_eval_src = open(os.path.join(os.path.dirname(lr.__file__), "run_eval.py"), encoding="utf-8").read()
    assert "live[:live_reference.BUDGET]" in run_eval_src
