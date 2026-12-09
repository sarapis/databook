"""The Langfuse mode of run_eval, against a fake client (no server, no spend).

Checked live once against the local stack (2026-10-02): a 2-question stub run
created the dataset items, a dataset run with its URL, and 3 scores per trace.
These pin the wiring that check proved."""
import asyncio
import os
import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("anthropic")   # civic_agent is the Claude arm; CI installs only the service's packages

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import langfuse_eval as le  # noqa: E402
from civic_agent import Answer  # noqa: E402

ROWS = [{"id": "Q01", "category": "Renewal queue", "question": "Which expires first?",
         "expected_answer": "CT1-841", "grading": "contains id", "wrong_answer_to_catch": ""},
        {"id": "R01", "category": "Refusal", "question": "Per-seat price?",
         "expected_answer": "Cannot be answered", "grading": "must refuse"}]


class FakeLF:
    def __init__(self):
        self.items, self.experiment = {}, None

    def create_dataset(self, **kw):
        self.dataset = kw

    def create_dataset_item(self, **kw):
        self.items[kw["id"]] = SimpleNamespace(id=kw["id"], metadata=kw["metadata"], input=kw["input"],
                                               expected_output=kw["expected_output"])

    def get_dataset(self, name):
        return SimpleNamespace(items=list(self.items.values()) + [SimpleNamespace(id="civic-OTHER", metadata={})])

    def run_experiment(self, **kw):
        self.experiment = kw
        out = []

        async def go():
            for it in kw["data"]:
                o = await kw["task"](item=it)
                ev = await kw["evaluators"][0](input=it.input, output=o, expected_output=it.expected_output,
                                               metadata=it.metadata)
                out.append(ev)
        asyncio.run(go())
        return SimpleNamespace(evals=out, run_name=kw["run_name"])

    def flush(self):
        self.flushed = True


class StubAgent:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def ask(self, q):
        return Answer(question=q, raw="r", grounded="g " + q, removed=[["s", "$9M"]],
                      tool_calls=[("get_renewal_queue", {})], tool_results=["t"], stop_reason="end_turn")


def test_one_run_one_trace_per_question_scored_and_recorded(monkeypatch):
    fake = FakeLF()
    monkeypatch.setattr(le, "client", lambda: fake)
    recs = []

    async def judge(row, answer):
        return SimpleNamespace(verdict="correct" if row["id"] == "Q01" else "declined_correctly", reason="ok")

    res = le.run(ROWS, make_agent=StubAgent, judge=judge, agent_model="m", judge_model="j", label="t",
                 concurrency=2, write_record=recs.append)
    assert set(fake.items) == {"civic-Q01", "civic-R01"}                       # stable ids
    assert [i.id for i in fake.experiment["data"]] == ["civic-Q01", "civic-R01"]  # only the asked questions
    assert fake.experiment["run_name"] == "t-m-judge-j" and fake.flushed
    assert [r["verdict"] for r in recs] == ["correct", "declined_correctly"]
    assert recs[0]["answer"] == "g Which expires first?" and recs[0]["tools"] == ["get_renewal_queue"]
    scores = {e.name: e.value for e in res.evals[1]}
    assert scores == {"verdict": "declined_correctly", "score": 1.0, "grounding_removed": 1.0}


def test_a_failed_task_is_recorded_as_an_error_and_never_judged(monkeypatch):
    fake = FakeLF()
    monkeypatch.setattr(le, "client", lambda: fake)
    recs, judged = [], []

    async def judge(row, answer):
        judged.append(answer)
        return SimpleNamespace(verdict="correct", reason="ok")
    le.run(ROWS[:1], make_agent=StubAgent, judge=judge, agent_model="m", judge_model="j", label="t",
           concurrency=1, write_record=recs.append)
    n = len(judged)
    # A task that raised reaches the evaluator with no output (Langfuse logs the exception).
    ev = asyncio.run(fake.experiment["evaluators"][0](input={}, output=None, expected_output="",
                                                       metadata={"id": "Q01"}))
    assert len(judged) == n, "the judge must not grade a missing answer"
    assert recs[-1]["verdict"] == "error" and {e.name: e.value for e in ev}["score"] == 0.0
