"""Run the civic-AI eval as a Langfuse dataset experiment (self-hosted, local).

The 66 test questions are a Langfuse DATASET (item id = question id, so a sync
is idempotent); each model run is a dataset RUN; each question is one TRACE
carrying the grounded answer, what the grounding check removed, the tool calls
and token usage; the judge's verdict is a SCORE on it. Runs of different models
then line up question by question in the Langfuse UI.

    python3 run_eval.py --agent gemini --langfuse --yes --only Q01,X05

Langfuse runs locally (~/src/langfuse-local, http://127.0.0.1:3000).
Keys: LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_HOST, or the local
stack's LANGFUSE_INIT_PROJECT_* keys from its .env when those are unset.

⚠ Langfuse's run_experiment runs its own event loop (a separate thread when
called from inside one), and MCP sessions cannot cross loops, so each question
opens its own agent inside the task. A few hundred ms per question; nothing
shared between loops.
"""
from __future__ import annotations

import asyncio
import os

DATASET = "civic-ai-test-set"
LOCAL_ENV = os.path.expanduser("~/src/langfuse-local/.env")
DEFAULT_HOST = "http://127.0.0.1:3000"
# Verdicts as a number, so runs can be averaged; declined_correctly is a correct answer.
VERDICT_VALUE = {"correct": 1.0, "declined_correctly": 1.0, "partial": 0.5,
                 "wrong": 0.0, "declined_wrongly": 0.0, "error": 0.0}


def _local_keys() -> dict:
    out = {}
    if os.path.exists(LOCAL_ENV):
        for line in open(LOCAL_ENV, encoding="utf-8"):
            k, _, v = line.strip().partition("=")
            out[k] = v.strip().strip("'\"")
    return out


def client():
    from langfuse import Langfuse
    env = _local_keys()
    pk = os.environ.get("LANGFUSE_PUBLIC_KEY") or env.get("LANGFUSE_INIT_PROJECT_PUBLIC_KEY")
    sk = os.environ.get("LANGFUSE_SECRET_KEY") or env.get("LANGFUSE_INIT_PROJECT_SECRET_KEY")
    host = os.environ.get("LANGFUSE_HOST") or DEFAULT_HOST
    if not (pk and sk):
        raise SystemExit("Langfuse keys not found (LANGFUSE_PUBLIC_KEY/SECRET_KEY, or the local stack's .env)")
    lf = Langfuse(public_key=pk, secret_key=sk, host=host)
    if not lf.auth_check():
        raise SystemExit(f"Langfuse at {host} rejected the keys (is the local stack up?)")
    return lf


def item_id(qid: str) -> str:
    return f"civic-{qid}"


def sync_dataset(lf, rows) -> int:
    """Upsert the test set as the dataset. Ids are stable, so re-running changes
    only what changed in the CSV."""
    lf.create_dataset(name=DATASET, description="Civic-AI test set (api/seed/eval_test_set.csv), owner-approved")
    for r in rows:
        lf.create_dataset_item(
            dataset_name=DATASET, id=item_id(r["id"]),
            input={"question": r["question"]},
            expected_output=r["expected_answer"],
            metadata={"id": r["id"], "category": r["category"], "grading": r["grading"],
                      "wrong_answer_to_catch": r.get("wrong_answer_to_catch") or "",
                      "source": r.get("source") or ""})
    return len(rows)


def run(rows, *, make_agent, judge, agent_model: str, judge_model: str, label: str,
        concurrency: int, write_record):
    """One dataset run. `make_agent()` returns an async context manager agent;
    `judge(row, answer) -> Verdict`; `write_record(rec)` appends the local jsonl
    row (the same shape as a run without Langfuse)."""
    from langfuse import Evaluation
    lf = client()
    sync_dataset(lf, rows)
    want = {item_id(r["id"]) for r in rows}
    items = [it for it in lf.get_dataset(DATASET).items if it.id in want]
    by_id = {r["id"]: r for r in rows}

    async def task(*, item, **_):
        row = by_id[item.metadata["id"]]
        async with make_agent() as agent:
            a = await agent.ask(row["question"])
        tools = [n for n, _ in a.tool_calls]
        import answer_record
        filed = await asyncio.to_thread(answer_record.file_answer, row["question"], a.grounded, agent_model, tools)
        return {"answer": a.grounded, "raw": a.raw, "removed": a.removed,
                "tools": tools, "stop_reason": a.stop_reason, "usage": a.usage, "record": filed}

    async def verdict(*, input, output, expected_output, metadata, **_):
        row = by_id[metadata["id"]]
        rec = {"id": row["id"], "category": row["category"], "agent_model": agent_model,
               "judge_model": judge_model}
        if not isinstance(output, dict):
            rec.update(verdict="error", reason="the task returned nothing (see the trace)")
        else:
            v = await judge(row, output["answer"])
            rec.update(verdict=v.verdict, reason=v.reason, **output)
        write_record(rec)
        return [Evaluation(name="verdict", value=rec["verdict"], comment=rec["reason"]),
                Evaluation(name="score", value=VERDICT_VALUE.get(rec["verdict"], 0.0)),
                Evaluation(name="grounding_removed", value=float(len(rec.get("removed") or [])))]

    result = lf.run_experiment(
        name=DATASET, run_name=f"{label}-{agent_model}-judge-{judge_model}",
        description=f"agent {agent_model}, judge {judge_model}", data=items, task=task,
        evaluators=[verdict], max_concurrency=concurrency,
        metadata={"agent_model": agent_model, "judge_model": judge_model})
    lf.flush()
    return result
