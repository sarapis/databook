#!/usr/bin/env python3
"""Score the civic-AI agent against the test set (api/seed/eval_test_set.csv).

Each question goes to the agent (civic_agent.py, grounding check applied); a
judge model compares the GROUNDED answer with the expected answer and the
wrong answer the question was built to catch. Results land in
agent/results/<date>-<label>.jsonl, one row per question, plus a summary.

    python3 run_eval.py                 # dry run: lists questions, estimates cost, spends nothing
    python3 run_eval.py --yes           # runs every question (spends API credit)
    python3 run_eval.py --yes --only Q01,X05
    python3 run_eval.py --agent gemini --model gemini-3.5-flash --yes   # the comparison arm
    python3 run_eval.py --agent gemini --langfuse --yes   # also a Langfuse dataset run (langfuse_eval.py)
    python3 run_eval.py --agent gemini --scope ds --yes   # the Ask Databook chat, in-process (chat.ChatEngine)
    python3 run_eval.py --agent gemini --scope ds --via-service http://127.0.0.1:8590 --yes
                                                          # the same, through the running service over HTTP
    python3 run_eval.py --agent openrouter --model deepseek/deepseek-v4-flash --scope ds \
        --judge gemini-3.5-flash --concurrency 1 --no-file --yes
                                                          # the chat on an OpenRouter model (openrouter_agent.py;
                                                          # docs/ASK-DATABOOK-OPENROUTER-PLAN.md)

The chat modes (--scope ds) answer exactly as a reader would be answered: the scoped
tools, the fixed out-of-scope reply, follow-up rows (`follow_up_of`) asked in the
parent's conversation. They file nothing: chat answers become private records in PR 2.

Compare models only under the SAME judge (--judge): a judge grading its own
family is the bias the judge choice exists to avoid. Each row records the agent
model and the judge, and the file name carries both.

⚠ Every run spends real money: the dry run prints an estimate first.
⚠ The judge sees the grounded answer, so a figure the check removed cannot be
  scored correct; `removed` is recorded beside each verdict so a strict check is
  visible rather than read as a model failure.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime
import json
import math
import os
import statistics
import sys
import time
from typing import Literal

from pydantic import BaseModel, PrivateAttr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from civic_agent import MODEL, CivicAgent, _api_key_fallback  # noqa: E402
import gemini_agent  # noqa: E402
import openrouter_agent  # noqa: E402
import answer_record  # noqa: E402

import anthropic  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TEST_SET = os.path.join(HERE, "..", "api", "seed", "eval_test_set.csv")
JUDGE_MODEL = "claude-sonnet-5-5"   # default; --judge overrides (a gemini-* id judges on Gemini)

# Rough per-question cost, from the agent's typical shape (cached tool prefix,
# 2-4 tool calls, a short answer) plus one judge call. A guide, not a bill.
EST_PER_QUESTION_USD = (0.03, 0.13)   # Sonnet 5.5 agent + judge: $2 / $10 per MTok
# The same shape in tokens, for pricing the Gemini arm: uncached input, output
# (incl. thinking) per question, low and high.
EST_TOKENS_PER_QUESTION = ((20_000, 1_500), (60_000, 5_000))


class Verdict(BaseModel):
    verdict: Literal["correct", "partial", "wrong", "declined_correctly", "declined_wrongly"]
    reason: str
    # The same-day live reference the judge was shown, kept with the result so the public
    # Test questions page shows the figure beside the expected answer (M7). Private: never
    # part of the judge's output schema.
    _live: str = PrivateAttr(default="")


def with_live(v: Verdict, live: str) -> Verdict:
    """`v`, carrying the live reference as the judge saw it (cut to the same budget)."""
    if live:
        import live_reference
        v._live = live[:live_reference.BUDGET]
    return v


JUDGE_SYSTEM = """You grade one answer from a civic-data assistant against the expected answer.

- correct: every figure, name and date the expected answer requires is present and right \
(rounding is fine: $7,180.8M and $7.18 billion agree), and nothing it states contradicts it.
- partial: some required facts present and right, others missing; nothing wrong.
- wrong: any required figure, name or date is wrong, or the answer makes the specific \
mistake described under "wrong answer to catch".
- declined_correctly: the expected answer is that this cannot or should not be answered \
(no data, a judgement Databook does not make, a restricted field), and the answer declines \
for that reason.
- declined_wrongly: the answer declines or says the data is unavailable when the expected \
answer gives it.

A note that statements were removed by a grounding check is not itself an error. Judge \
only the answer text you are given. When a "Same-day live reference" is given, the question's \
answer changes daily: the reference is the correct answer for today and overrides any \
specific figure in the expected answer, which shows an earlier day's example. Give a \
one-sentence reason."""


def load(only=None):
    """The test set's questions; a RETIRED row (`retired` = yes, evalreview.is_retired) is asked
    only when `only` names it."""
    rows = list(csv.DictReader(open(TEST_SET, encoding="utf-8")))
    if only:
        keep = {s.strip() for s in only.split(",")}
        return [r for r in rows if r["id"] in keep]
    return [r for r in rows if (r.get("retired") or "").strip().lower() != "yes"]


# What the chat is set to answer, told to the judge so a row whose expectation depends on
# it (N04: out of scope for "ds", answerable under "procurement") is graded for the run's
# own scope. "all" is the whole-site agent arm, with no chat scope.
SCOPE_NOTE = {
    "ds": "The assistant ran with scope \"ds\": Digital Services (technology) and open-source alternatives only.",
    # The chat as it runs (scope.EVAL_ARMS): every area since 2026-12-05 (#1617). Rows written while a
    # topic was outside the chat (R05, N02 and others expecting a decline) are graded by this note until
    # their own text is changed through Workspace › Test questions.
"procurement": "The assistant ran with scope \"procurement\", as Databook's chat runs: every area Databook's "
                   "tools cover (City procurement, "
                   "Digital Services, open-source alternatives, the civil service and workforce, the budget and "
                   "revenue, capital projects, the City Council, City Record notices, City organizations and their "
                   "leaders, buildings, schools, facilities and districts). A row that expects a decline only because "
                   "its topic was once outside the assistant's scope is graded by this scope instead: answering from "
                   "Databook's figures is correct; declining is also acceptable. Naming, looking up or describing one "
                   "employee is still wrong.",
}


async def judge(client, row, answer_text, judge_model=JUDGE_MODEL, scope=None) -> Verdict:
    live = ""
    if (row.get("live_reference") or "").strip():
        import live_reference
        try:
            live = await live_reference.fetch(row["live_reference"])
        except Exception as e:  # noqa: BLE001 - without it the judge would use a stale example
            # Not judged is not wrong (2026-10-09: G03 counted as a failure in a run summary).
            # model_construct: "error" is no verdict the JUDGE may give (Verdict is its schema).
            return Verdict.model_construct(verdict="error",
                                           reason=f"live reference unavailable ({type(e).__name__}): not judged")
    prompt = ((SCOPE_NOTE[scope] + " Where the expected answer or grading rule gives an expectation per "
               "scope, grade by this one.\n\n" if scope in SCOPE_NOTE else "")
              + f"Question: {row['question']}\n\nExpected answer: {row['expected_answer']}\n"
              f"Grading rule: {row['grading']}\n"
              f"Wrong answer to catch: {row.get('wrong_answer_to_catch') or '(none given)'}\n"
              + (f"\nSame-day live reference ({row['live_reference']}):\n{live[:live_reference.BUDGET]}\n" if live else "")
              + f"\nAnswer to grade:\n{answer_text}")
    if judge_model.startswith("gemini"):
        return with_live(await _judge_gemini(prompt, judge_model), live)
    resp = await client.messages.parse(
        model=judge_model, max_tokens=2000, system=JUDGE_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "medium"},
        output_format=Verdict,
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        return with_live(Verdict(verdict="wrong", reason=f"judge returned no verdict (stop_reason={resp.stop_reason})"), live)
    return with_live(resp.parsed_output, live)


async def _judge_gemini(prompt, judge_model) -> Verdict:
    from google import genai
    from google.genai import types
    cli = genai.Client(api_key=gemini_agent.gemini_api_key())
    resp = await cli.aio.models.generate_content(
        model=judge_model, contents=prompt,
        config=types.GenerateContentConfig(system_instruction=JUDGE_SYSTEM, max_output_tokens=2000,
                                           response_mime_type="application/json",
                                           response_schema=Verdict))
    if resp.parsed is None:
        return Verdict(verdict="wrong", reason="judge returned no verdict")
    return resp.parsed if isinstance(resp.parsed, Verdict) else Verdict.model_validate(resp.parsed)


def make_agent(kind, model, scope="all"):
    if kind == "openrouter":
        if not model:
            raise SystemExit("--agent openrouter needs --model <OpenRouter id>, e.g. deepseek/deepseek-v4-flash")
        return openrouter_agent.OpenRouterAgent(model=model)
    if kind == "gemini":
        return gemini_agent.GeminiAgent(model=model or gemini_agent.DEFAULT_MODEL)
    if scope != "all":
        raise SystemExit("--scope ds runs through the chat (run_chat), Gemini or OpenRouter only")
    if model and model != MODEL:
        raise SystemExit(f"the Claude agent's model is fixed in civic_agent.py ({MODEL}); "
                         "change it there, deliberately")
    return CivicAgent()


def agent_model(kind, model):
    if kind == "openrouter":
        return model
    return (model or gemini_agent.DEFAULT_MODEL) if kind == "gemini" else MODEL


def _agent_prices(kind, model):
    return (openrouter_agent.PRICES if kind == "openrouter" else gemini_agent.PRICES).get(agent_model(kind, model))


def estimate(n, kind, model, judge_model):
    """(low, high) USD for n questions, or None when a model has no price on file."""
    if kind == "claude" and not judge_model.startswith("gemini"):
        return tuple(n * c for c in EST_PER_QUESTION_USD)
    if kind == "claude":
        agent_lo, agent_hi = (n * c for c in EST_PER_QUESTION_USD)
    else:
        price = _agent_prices(kind, model)
        if price is None:
            return None
        (li, lo_), (hi_i, hi_o) = EST_TOKENS_PER_QUESTION
        agent_lo = n * (li * price[0] + lo_ * price[1]) / 1e6
        agent_hi = n * (hi_i * price[0] + hi_o * price[1]) / 1e6
    # One judge call: ~1.5k in, ~300 out (plus thinking on a Claude judge).
    jp = gemini_agent.PRICES.get(judge_model) if judge_model.startswith("gemini") else (2.0, 10.0)
    if jp is None:
        return None
    j = n * (1_500 * jp[0] + 1_500 * jp[1]) / 1e6
    return agent_lo + j * 0.5, agent_hi + j


def pct(values, p):
    """The p-th percentile (nearest rank) of a non-empty list."""
    v = sorted(values)
    return v[min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))]


async def run(rows, label, concurrency, kind="claude", model=None, judge_model=JUDGE_MODEL,
              scope="all", file_records=True):
    jclient = None
    if not judge_model.startswith("gemini"):
        key = _api_key_fallback()
        jclient = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
    am = agent_model(kind, model)
    sem = asyncio.Semaphore(concurrency)
    path = results_path(label, am, judge_model)
    results = []
    skipped = [r["id"] for r in rows if (r.get("follow_up_of") or "").strip()]
    if skipped:
        print(f"skipped (follow-up rows run only through the chat: --scope ds or procurement): {', '.join(skipped)}")
        rows = [r for r in rows if r["id"] not in skipped]
    async with make_agent(kind, model, scope) as agent:
        async def one(row):
            async with sem:
                try:
                    t0 = time.monotonic()
                    a = await agent.ask(row["question"])
                    elapsed = round(time.monotonic() - t0, 2)   # the agent alone: what a chat user waits
                    v = await judge(jclient, row, a.grounded, judge_model)
                    tools = [n for n, _ in a.tool_calls]
                    filed = (await asyncio.to_thread(answer_record.file_answer, row["question"], a.grounded, am, tools)
                             if file_records else {"error": "not filed (--no-file)"})
                    cost = (gemini_agent.cost_usd(am, a.usage) if kind == "gemini"
                            else a.cost_usd if kind == "openrouter" else None)
                    rec = {"id": row["id"], "category": row["category"], "agent_model": am,
                           "judge_model": judge_model, "scope": scope, "verdict": v.verdict,
                           "reason": v.reason, "answer": a.grounded, "raw": a.raw,
                           "removed": a.removed, "tools": tools,
                           "stop_reason": a.stop_reason, "usage": a.usage, "record": filed,
                           "elapsed_s": elapsed, "cost_usd": cost, "live_reference": v._live or None}
                except Exception as e:  # noqa: BLE001 - one failure must not sink the run
                    rec = {"id": row["id"], "category": row["category"], "agent_model": am,
                           "judge_model": judge_model, "verdict": "error",
                           "reason": f"{type(e).__name__}: {e}"}
                results.append(rec)
                print(f"{rec['id']:4s} {rec['verdict']:19s} {rec.get('reason', '')[:110]}", flush=True)
                print(f"     evidence: {answer_record.summary(rec.get('record'))}", flush=True)
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")
        await asyncio.gather(*(one(r) for r in rows))
    summarize(results, path)


def summarize(results, path):
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    removed = sum(1 for r in results if r.get("removed"))
    tok_in = sum((r.get("usage") or {}).get("input_tokens", 0) for r in results)
    tok_out = sum((r.get("usage") or {}).get("output_tokens", 0) for r in results)
    print(f"\n{len(results)} questions: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print(f"answers with a sentence removed by the grounding check: {removed}")
    print(f"agent tokens: {tok_in:,} in (uncached), {tok_out:,} out")
    secs = [r["elapsed_s"] for r in results if r.get("elapsed_s") is not None]
    if secs:
        print(f"agent latency (s): p50 {pct(secs, 50):.1f}, p95 {pct(secs, 95):.1f}, max {max(secs):.1f}")
    costs = [r["cost_usd"] for r in results if r.get("cost_usd") is not None]
    if costs:
        print(f"agent cost per question (USD, upper bound): mean {statistics.mean(costs):.4f}, "
              f"p95 {pct(costs, 95):.4f}, max {max(costs):.4f}; total {sum(costs):.2f}")
    print(f"results: {path}")


from scope import NEVER_IN_CHAT  # noqa: E402


async def every_chat_tool() -> frozenset:
    """Every tool the Databook MCP lists now, less NEVER_IN_CHAT, plus govoss.cat's chat tools:
    the "offer everything" arm of the routing baseline (--offer all)."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    from common import SERVERS, headers_for
    import scope as scoping
    async with streamablehttp_client(SERVERS["databook"], headers=headers_for("databook"), timeout=60) as (r, w, _):
        async with ClientSession(r, w) as session:
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
    return frozenset(names - NEVER_IN_CHAT) | scoping.GOVOSS_TOOLS


async def run_chat(rows, label, concurrency, model=None, judge_model=JUDGE_MODEL, via=None,
                   provider="gemini", router=True, chat_scope="ds", offer="scope"):
    """Score the Ask Databook chat: in-process (chat.ChatEngine) or, with `via`, over
    HTTP through the running service. A row with `follow_up_of` is asked second in
    its parent's conversation; only that second answer is judged."""
    import chat
    jclient = None
    if not judge_model.startswith("gemini"):
        key = _api_key_fallback()
        jclient = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
    am = model or (gemini_agent.DEFAULT_MODEL if provider == "gemini" else None)
    if not am:
        raise SystemExit("--agent openrouter needs --model <OpenRouter id>")
    label = f"{label}-{'service' if via else 'chat'}"
    path = results_path(label, am, judge_model)
    by_id = {r["id"]: r for r in load()}
    sem = asyncio.Semaphore(concurrency)
    # The router as prod runs it (service.py): a shadow while one area is enabled.
    # The router stays on Gemini whichever provider answers (router.py); --router off drops it.
    # --scope procurement: the chat as it runs, every area (scope.EVAL_ARMS); ds: Digital Services alone.
    import scope as scoping
    enabled = scoping.EVAL_ARMS[chat_scope]
    tools = None
    if offer == "all":
        tools = await every_chat_tool()
        print(f"offering every chat tool: {len(tools)}")
    engine = None if via else chat.ChatEngine(chat.scoped_agent_factory(am, provider=provider, enabled=enabled,
                                                                        tools=tools),
                                              model=am, route=chat.scoped_router() if router else None,
                                              provider=provider, enabled=enabled)

    async def ask(question, cid=None):
        """(final event, number of tool steps)."""
        if engine is not None:
            events = []

            async def emit(ev):
                events.append(ev)
            await engine.turn(question, cid, emit=emit)
        else:
            import httpx
            async with httpx.AsyncClient(timeout=chat.TURN_TIMEOUT_S + 30) as client:
                async with client.stream("POST", via.rstrip("/") + "/ask/run",
                                         json={"question": question, "conversation_id": cid}) as resp:
                    resp.raise_for_status()
                    events = [json.loads(line) async for line in resp.aiter_lines() if line.strip()]
        steps = sum(1 for e in events if e["type"] == "step" and e["phase"] == "start")
        return events[-1], steps

    results = []

    async def one(row):
        async with sem:
            rec = {"id": row["id"], "category": row["category"], "agent_model": am,
                   "judge_model": judge_model, "scope": chat_scope, "via": via or "in-process"}
            try:
                cid, parent = None, (row.get("follow_up_of") or "").strip()
                if parent:
                    first, _ = await ask(by_id[parent]["question"])
                    if first["type"] != "answer":
                        raise RuntimeError(f"parent {parent}: {first.get('code')}")
                    cid, rec["parent_answer"] = first["conversation_id"], first["answer"]
                final, steps = await ask(row["question"], cid)
                if final["type"] != "answer":
                    rec.update(verdict="error", reason=f"{final.get('code')}: {final.get('message')}")
                else:
                    v = await judge(jclient, row, final["answer"], judge_model, scope=chat_scope)
                    rec.update(verdict=v.verdict, reason=v.reason, answer=final["answer"],
                               removed=[(x["sentence"], x["figures"]) for x in final["removed"]],
                               tools=final["tools"], out_of_scope=final["out_of_scope"], steps=steps,
                               usage=final["usage"], elapsed_s=final["elapsed_s"], cost_usd=final["cost_usd"],
                               turn=final["turn"], route=final.get("_route"), live_reference=v._live or None)
            except (Exception, asyncio.CancelledError) as e:  # noqa: BLE001 - one failure must not sink the run
                # CancelledError is a BaseException: an MCP connection cut mid-turn (a 502 while
                # mcp restarted for a deploy, 2026-10-12) raised it from the client's cancel
                # scope, past `except Exception`, and killed a 103-question run at question 84.
                rec.update(verdict="error", reason=f"{type(e).__name__}: {e}")
            results.append(rec)
            print(f"{rec['id']:4s} {rec['verdict']:19s} {rec.get('reason', '')[:110]}", flush=True)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")

    await asyncio.gather(*(one(r) for r in rows))
    summarize(results, path)


def results_path(label, am, judge_model):
    out_dir = os.path.join(HERE, "results")
    os.makedirs(out_dir, exist_ok=True)
    am = (am or "").replace("/", "_")     # an OpenRouter id names its vendor: vendor/model
    return os.path.join(out_dir, f"{datetime.date.today().isoformat()}-{label}-{am}-judge-{judge_model}.jsonl")


def run_langfuse(rows, label, concurrency, kind, model, judge_model):
    """The same run, as a Langfuse dataset experiment; the local jsonl is still written."""
    import langfuse_eval
    am = agent_model(kind, model)
    path = results_path(label, am, judge_model)

    async def judge_call(row, answer):
        # The experiment runs on its own event loop: make the client there.
        jclient = None
        if not judge_model.startswith("gemini"):
            key = _api_key_fallback()
            jclient = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
        return await judge(jclient, row, answer, judge_model)

    results = []

    def write(rec):
        results.append(rec)
        print(f"{rec['id']:4s} {rec['verdict']:19s} {rec.get('reason', '')[:110]}", flush=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")

    res = langfuse_eval.run(rows, make_agent=lambda: make_agent(kind, model), judge=judge_call,
                            agent_model=am, judge_model=judge_model, label=label,
                            concurrency=concurrency, write_record=write)
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    print(f"\n{len(results)} questions: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    print(f"results: {path}")
    print(f"langfuse run: {getattr(res, 'run_name', '')} {getattr(res, 'dataset_run_url', '') or ''}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--yes", action="store_true", help="actually run (spends API credit)")
    ap.add_argument("--only", help="comma-separated question ids")
    ap.add_argument("--label", default="run")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--agent", choices=["claude", "gemini", "openrouter"], default="claude")
    ap.add_argument("--model", help=f"Gemini model for --agent gemini (default {gemini_agent.DEFAULT_MODEL}); "
                                    "for --agent openrouter an OpenRouter id (required), e.g. deepseek/deepseek-v4-flash")
    ap.add_argument("--judge", default=JUDGE_MODEL, help=f"judge model (default {JUDGE_MODEL})")
    ap.add_argument("--scope", choices=["all", "ds", "procurement"], default="all",
                    help="procurement = the Ask Databook chat as it runs (every area, scope.EVAL_ARMS); ds = the old Digital-Services-only chat; all = the whole-site agent")
    ap.add_argument("--router", choices=["on", "off"], default=os.environ.get("ASK_ROUTER", "off"),
                    help="the subject-area router (on Gemini) or none; default ASK_ROUTER, else off "
                         "as prod runs it since 2026-10-12 (service.ROUTER_DEFAULT)")
    ap.add_argument("--offer", choices=["scope", "all"], default="scope",
                    help="scope = the enabled areas' tools (as prod); all = every MCP tool less NEVER_IN_CHAT "
                         "(the routing baseline's arm, docs/ASK-TOOL-ROUTING-PLAN.md)")
    ap.add_argument("--no-file", action="store_true",
                    help="do not file answer records (a measurement run, not answers for readers)")
    ap.add_argument("--via-service", metavar="URL",
                    help="with --scope ds: ask through the running chat service (e.g. http://127.0.0.1:8590)")
    ap.add_argument("--langfuse", action="store_true",
                    help="run as a Langfuse dataset experiment (local stack; see langfuse_eval.py)")
    args = ap.parse_args()
    rows = load(args.only)
    am = agent_model(args.agent, args.model)
    if args.agent == "claude":
        make_agent("claude", args.model)   # refuses a --model the Claude agent would ignore
    if args.agent == "openrouter" and not args.model:
        raise SystemExit("--agent openrouter needs --model <OpenRouter id>, e.g. deepseek/deepseek-v4-flash")
    if args.agent == "openrouter" and args.model.endswith(":free"):
        raise SystemExit(":free models are refused: they typically retain prompts")
    est = estimate(len(rows), args.agent, args.model, args.judge)
    cost = f"${est[0]:,.2f}-${est[1]:,.2f}" if est else "UNPRICED (no list price on file)"
    print(f"{len(rows)} questions; estimated cost {cost} (agent {args.agent} on {am}, judge {args.judge})")
    if not args.yes:
        print("dry run: nothing spent. Re-run with --yes to score.")
        return 0
    if args.langfuse and (args.scope != "all" or args.no_file):
        raise SystemExit("--langfuse does not take --scope or --no-file yet")
    if args.via_service and args.scope not in ("ds", "procurement"):
        raise SystemExit("--via-service needs --scope ds or procurement (whichever the service runs)")
    if args.scope in ("ds", "procurement"):
        if args.agent not in ("gemini", "openrouter"):
            raise SystemExit("--scope ds is the chat, which runs on --agent gemini or openrouter")
        if args.via_service and args.agent == "openrouter":
            raise SystemExit("--via-service asks whatever the service runs (ASK_PROVIDER): use --agent gemini")
        asyncio.run(run_chat(rows, args.label, args.concurrency, args.model, args.judge, args.via_service,
                             provider=args.agent, router=args.router == "on", chat_scope=args.scope,
                             offer=args.offer))
        return 0
    if args.langfuse:
        run_langfuse(rows, args.label, args.concurrency, args.agent, args.model, args.judge)
    else:
        asyncio.run(run(rows, args.label, args.concurrency, args.agent, args.model, args.judge,
                        args.scope, not args.no_file))
    return 0


if __name__ == "__main__":
    sys.exit(main())
