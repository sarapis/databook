#!/usr/bin/env python3
"""The civic-AI agent on models served through OpenRouter (https://openrouter.ai):
a third arm beside civic_agent.py (Claude) and gemini_agent.py (Gemini).

Same MCP servers, same allowlist, stop tools, lookup budget, data tables and
grounding check as GeminiAgent (it reuses GeminiAgent's MCP setup), so a score
difference on the eval is the model. Only the model call differs: OpenRouter's
OpenAI-compatible /api/v1/chat/completions over plain httpx (already a pinned
dependency of the service), with tools in OpenAI function format.

    OPENROUTER_API_KEY=... python3 openrouter_agent.py deepseek/deepseek-v4-flash "Which ... ?"

The history (`Answer.history`) is a list of OpenAI message dicts, NOT google-genai
Contents: a conversation started on one provider is never continued on the other
(chat.load_history drops a foreign history rather than convert it).

Credentials: OPENROUTER_API_KEY, else the repo's .env (as gemini_api_key()). The
key travels only in the Authorization header to openrouter.ai; it is never put
in a log line, an exception or an Answer.
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import random
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import artifacts  # noqa: E402
from common import CITY_SPENT, REPEATED, SIDE_SPENT, Answer, call_key, ms_since, side_group, side_left  # noqa: E402
from gemini_agent import MAX_OUTPUT_TOKENS, GeminiAgent, charged_usd as gemini_charged_usd  # noqa: E402
from grounding import evidence_text  # noqa: E402

log = logging.getLogger("ask")

URL = "https://openrouter.ai/api/v1/chat/completions"
# OpenRouter's app attribution headers (https://openrouter.ai/docs/app-attribution).
APP_HEADERS = {"HTTP-Referer": "https://databook.nyc", "X-Title": "Databook"}
REQUEST_TIMEOUT_S = 55     # under the chat's 60 s turn timeout (chat.TURN_TIMEOUT_S)

# Retries (2026-10-11): one 429 or 502 from OpenRouter used to fail the reader's
# question. A call is retried at most MAX_RETRIES times, on RETRY_STATUSES or on a
# connection that failed or timed out before any response came back. Never on another
# 4xx: 400/401/402/403 are our request, key or credit, and a retry cannot fix them.
# Backoff: RETRY_BASE_S * 2**n times a jitter in [1, 1.5); a Retry-After header (in
# seconds) is honoured instead, capped at RETRY_AFTER_CAP_S. A retry starts only if
# its wait plus RETRY_MIN_ATTEMPT_S still fits before `deadline` (the turn's end, set
# by chat.ChatEngine): a retry never pushes a turn past chat.TURN_TIMEOUT_S.
MAX_RETRIES = 2
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RETRY_BASE_S = 1.0
RETRY_AFTER_CAP_S = 10.0
RETRY_MIN_ATTEMPT_S = 5.0
RETRY_EXCEPTIONS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.PoolTimeout)
# A connection dropped mid-response (the CSR eval's one error, 2026-10-28): retried ONCE, not
# MAX_RETRIES times, since OpenRouter may already have run (and billed) that call.
RETRY_ONCE_EXCEPTIONS = (httpx.ReadError, httpx.RemoteProtocolError)

# ⚠ PRIVACY, not a tunable. People's Ask Databook questions are private
# (answer_record visibility, docs/ASK-DATABOOK-PLAN.md). OpenRouter routes a request
# to one of several providers per model, some of which store prompts or train on
# them. `data_collection: "deny"` restricts routing to providers whose policy is
# that they do neither. It is set in `_body()` AFTER any caller-supplied provider
# preferences, so no model choice, eval flag or future BYOK setting can turn it off;
# a model no such provider serves fails (404 "no endpoints") rather than leaking.
# The :free variants are refused for the same reason (they typically retain prompts).
PROVIDER_PRIVACY = {"data_collection": "deny"}

# USD per million tokens (input, output): OpenRouter's list prices, read off the
# model pages on 2026-10-08. Used only when a response carries no `usage.cost` (it
# does when `usage: {include: true}` is requested, which every call here does) and
# for run_eval's dry-run estimate. Re-check before trusting a cost after that date.
PRICES = {
    "google/gemini-3.8-flash":      (0.75, 3.75),
    "google/gemini-3.1-flash-lite": (0.25, 1.50),
    "anthropic/claude-haiku-5.5":   (0.10, 0.50),
    "deepseek/deepseek-v4-flash":   (0.013, 1.28),
    "openai/gpt-5-nano":            (0.05, 0.40),
    "qwen/qwen3.7-flash":           (0.03, 0.13),
}

BUDGET_SPENT = ("not run: this question has used its lookups. Answer now from what the earlier "
                "lookups returned, and say plainly what you could not check.")


# One HTTP client to openrouter.ai for the life of the service (design study 2026-11-20,
# step 3): every turn used to open its own and close it, so every question paid a new TLS
# handshake before its first model call. Keyed by event loop, since a client's connections
# belong to the loop that opened them (the service has one; the tests open many).
_shared: tuple | None = None     # (loop, httpx.AsyncClient)


def shared_client() -> httpx.AsyncClient:
    """The service's one OpenRouter client (its keep-alive connections are reused by every
    turn). Never closed by an agent: aclose_shared() closes it when the service stops."""
    global _shared
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:        # built outside a turn (a test): the client binds on first use
        loop = None
    if _shared is None or _shared[0] is not loop or _shared[1].is_closed:
        _shared = (loop, httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S))
    return _shared[1]


async def aclose_shared() -> None:
    global _shared
    held, _shared = _shared, None
    if held is not None and not held[1].is_closed:
        await held[1].aclose()


class OpenRouterError(RuntimeError):
    """A failed OpenRouter call. Its text carries the status and OpenRouter's own
    error message, never a request header (the key). `status`: the HTTP status (or
    the transport error's type name); `retryable`: a retry may succeed; `retry_after`:
    the seconds a retryable failure's Retry-After header asked for."""

    def __init__(self, text: str, status=None, retryable: bool = False, retry_after: float | None = None,
                 max_retries: int = MAX_RETRIES):
        super().__init__(text)
        self.status, self.retryable, self.retry_after = status, retryable, retry_after
        self.max_retries = max_retries      # this failure's own cap (RETRY_ONCE_EXCEPTIONS: 1)


def retry_after_s(value) -> float | None:
    """A Retry-After header in seconds; the HTTP-date form is ignored (backoff applies)."""
    try:
        v = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return v if v >= 0 else None


def openrouter_api_key():
    key = os.environ.get("OPENROUTER_API_KEY")
    if key:
        return key.strip()
    here = os.path.dirname(os.path.abspath(__file__))
    for env in (os.path.join(here, "..", ".env"),
                os.path.expanduser("~/src/Databook2/.env")):
        if os.path.exists(env):
            for line in open(env, encoding="utf-8"):
                if line.startswith("OPENROUTER_API_KEY="):
                    v = line.split("=", 1)[1].strip().strip("'\"")
                    if v:
                        return v
    return None


def cost_usd(model: str, usage: dict) -> float | None:
    """List-price USD from PRICES (cached input at the full rate: an upper bound,
    as gemini_agent.cost_usd), or None for an unpriced model."""
    price = PRICES.get(model)
    if price is None:
        return None
    tokens_in = usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    return (tokens_in * price[0] + usage.get("output_tokens", 0) * price[1]) / 1e6


def charged_usd(model: str, usage: dict) -> float:
    """What a turn is CHARGED when OpenRouter reported no cost: list price, or for an
    unpriced model the highest rates on file, logged (gemini_agent.charged_usd;
    review 2026-11-10 L11). Never None, so never settled as $0."""
    return gemini_charged_usd(model, usage, PRICES)


def _zero_usage() -> dict:
    return {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}


def function_tool(decl) -> dict:
    """A google-genai FunctionDeclaration (what GeminiAgent builds from an MCP tool's
    JSON schema, and what scope.OUT_OF_SCOPE is) as an OpenAI function tool."""
    schema = dict(decl.parameters_json_schema or {"type": "object", "properties": {}})
    schema.setdefault("type", "object")
    return {"type": "function", "function": {"name": decl.name, "description": decl.description or "",
                                             "parameters": schema}}


def scrub(messages) -> list:
    """The conversation as it may be kept: an assistant message's reasoning TEXT is
    dropped (the model's inner monologue is never stored, as it is never shown:
    chat.dump_history's rule for Gemini). Encrypted reasoning blocks, which carry
    no readable text and which some models need back, stay."""
    out = []
    for m in messages:
        if m.get("role") == "assistant" and ("reasoning" in m or "reasoning_details" in m):
            m = {k: v for k, v in m.items() if k != "reasoning"}
            kept = [d for d in m.get("reasoning_details") or []
                    if isinstance(d, dict) and d.get("type") == "reasoning.encrypted"]
            if kept:
                m["reasoning_details"] = kept
            else:
                m.pop("reasoning_details", None)
        out.append(m)
    return out


def _args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


class OpenRouterAgent(GeminiAgent):
    """GeminiAgent's contract (constructor, `async with`, `ask()` -> common.Answer)
    on an OpenRouter model. `client`: an httpx.AsyncClient (tests pass one on a
    MockTransport); `api_key`: the key (None = OPENROUTER_API_KEY / .env)."""

    def __init__(self, model: str, max_iterations: int = 12, client=None, allow=None,
                 system: str | None = None, stop_tools=(), max_tool_calls: int | None = None,
                 tool_budget_s: float | None = None, clock=time.monotonic, api_key: str | None = None,
                 provider: dict | None = None, sleep=None, rng=None, servers: dict | None = None,
                 reasoning: dict | None = None):
        if not model or model.endswith(":free"):
            raise ValueError("an OpenRouter model id is required, and :free models are refused "
                             "(they typically retain prompts)")
        # GeminiAgent's attributes, without its google-genai client: the MCP setup
        # (__aenter__/__aexit__) is inherited unchanged.
        super().__init__(model=model, max_iterations=max_iterations, client=object(), allow=allow,
                         system=system, stop_tools=stop_tools, max_tool_calls=max_tool_calls,
                         tool_budget_s=tool_budget_s, clock=clock, servers=servers)
        self.client = client
        # OpenRouter's `reasoning` setting for every call (None = the model's default). The site
        # assistant turns it off: DeepSeek's reasoning was most of a 27 s lookup answer (2026-10-28).
        self._reasoning = dict(reasoning) if reasoning is not None else None
        self._own_client = client is None
        self._key = api_key
        self._provider = dict(provider or {})
        self._sleep = sleep or asyncio.sleep
        self._rng = rng or random.random
        # The turn's end on `clock` (chat.ChatEngine sets it): no retry starts past it.
        self.deadline: float | None = None
        # What the CURRENT turn's completed model calls cost so far, readable after a
        # timeout has cancelled ask(): see incurred_usd().
        self._spent_reported = 0.0
        self._spent_unreported = _zero_usage()

    async def __aexit__(self, *exc):
        if self._own_client and self.client is not None:
            await self.client.aclose()
            self.client = None
        await super().__aexit__(*exc)

    def __repr__(self):     # never the key
        return f"OpenRouterAgent(model={self.model!r})"

    def _body(self, messages, tools, limited) -> dict:
        body = {"model": self.model, "messages": messages, "max_tokens": MAX_OUTPUT_TOKENS,
                "usage": {"include": True}}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "none" if limited else "auto"
        if self._reasoning is not None:
            body["reasoning"] = dict(self._reasoning)
        # Last, so nothing above can override it: see PROVIDER_PRIVACY.
        body["provider"] = {**self._provider, **PROVIDER_PRIVACY}
        return body

    def _charge(self, usage: dict) -> float:
        return charged_usd(self.model, usage)

    def incurred_usd(self) -> float:
        """What the current turn's COMPLETED model calls cost: OpenRouter's reported
        `usage.cost`, plus charged_usd for any call that reported none (an unpriced
        model at the highest rates on file, never None). A call cut off mid-flight
        reported nothing and is not counted. chat.ChatEngine reads it when a turn
        times out or fails, so the spend still counts toward the daily ceiling."""
        if not any(self._spent_unreported.values()):
            return self._spent_reported
        return self._spent_reported + charged_usd(self.model, self._spent_unreported)

    async def _complete(self, body) -> dict:
        """One model call, retried on a transient failure (MAX_RETRIES, above)."""
        attempt = 0
        while True:
            try:
                return await self._complete_once(body)
            except OpenRouterError as e:
                if not e.retryable or attempt >= e.max_retries:
                    raise
                if e.retry_after is not None:
                    delay = min(e.retry_after, RETRY_AFTER_CAP_S)
                else:
                    delay = RETRY_BASE_S * (2 ** attempt) * (1 + 0.5 * self._rng())
                if self.deadline is not None and self.clock() + delay + RETRY_MIN_ATTEMPT_S > self.deadline:
                    log.warning("openrouter: %s, not retried: the turn's time is nearly up", e.status)
                    raise
                attempt += 1
                # The status and the attempt only: never content, never the key.
                log.warning("openrouter: %s, retry %d of %d in %.1fs", e.status, attempt, MAX_RETRIES, delay)
                await self._sleep(delay)

    async def _complete_once(self, body) -> dict:
        key = self._key or openrouter_api_key()
        if not key:
            raise OpenRouterError("no OpenRouter key (OPENROUTER_API_KEY)")
        if self.client is None:
            self.client = httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S)
        try:
            resp = await self.client.post(URL, json=body, headers={**APP_HEADERS, "Authorization": f"Bearer {key}"})
        except httpx.HTTPError as e:
            # The type only: an httpx error's text can carry the request. Retried only
            # when no response came back (could not connect, or timed out waiting).
            raise OpenRouterError(f"OpenRouter request failed: {type(e).__name__}", status=type(e).__name__,
                                  retryable=isinstance(e, RETRY_EXCEPTIONS + RETRY_ONCE_EXCEPTIONS),
                                  max_retries=1 if isinstance(e, RETRY_ONCE_EXCEPTIONS) else MAX_RETRIES) from None
        try:
            data = resp.json()
        except ValueError:
            data = None
        err = data.get("error") if isinstance(data, dict) else None
        if resp.status_code >= 400 or err:
            msg = err.get("message") if isinstance(err, dict) else None
            text = f"OpenRouter {resp.status_code}" + (f": {str(msg)[:300]}" if msg else "")
            # A 200 carrying an error (an upstream provider failed) is judged by its code.
            status = resp.status_code
            if status < 400 and isinstance(err, dict) and isinstance(err.get("code"), int):
                status = err["code"]
            retryable = status in RETRY_STATUSES
            raise OpenRouterError(text.replace(key, "[key]"), status=status, retryable=retryable,
                                  retry_after=retry_after_s(resp.headers.get("Retry-After")) if retryable else None)
        if not isinstance(data, dict):
            raise OpenRouterError(f"OpenRouter {resp.status_code}: not JSON", status=resp.status_code)
        return data

    async def ask(self, question: str, history=None, prior_results=(), on_event=None) -> Answer:
        """As GeminiAgent.ask. `history`: the previous turns' `Answer.history`
        (OpenAI message dicts, system message excluded)."""
        async def emit(ev):
            if on_event is not None:
                await on_event(ev)

        tools = [function_tool(d) for d in self.declarations + list(self.stop_tools.values())]
        convo = list(copy.deepcopy(history or [])) + [{"role": "user", "content": question}]
        calls, results, tables = [], [], []
        evidence = []     # what backs the answer's figures: each reply less its echoes (evidence_text)
        t0, run_count, limited = self.clock(), 0, False
        side_used = {}
        done = set(getattr(self, "done_calls", ()) or ())
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        reported, cost_known = 0.0, True
        self._spent_reported, self._spent_unreported = 0.0, _zero_usage()
        self.call_in_flight = False
        timings = self._start_timings()
        raw, stop = "", None
        for _ in range(self.max_iterations):
            final_call = limited and not side_left(self, side_used)
            if calls:
                # After a round of lookups the reader sees the model at work (design study step 7).
                await emit({"type": "model", "phase": "start", "final": final_call})
            m0 = self.clock()
            data = await self._model_call(self._complete(self._body(
                [{"role": "system", "content": self.system}] + convo, tools, final_call)))
            timings["model_ms"].append(ms_since(self.clock, m0))   # retries included
            if calls:
                await emit({"type": "model", "phase": "end"})
            u = data.get("usage") or {}
            cached = ((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
            usage["input_tokens"] += (u.get("prompt_tokens") or 0) - cached
            usage["cache_read_input_tokens"] += cached
            usage["output_tokens"] += u.get("completion_tokens") or 0   # reasoning included
            if isinstance(u.get("cost"), (int, float)):
                reported += u["cost"]
                self._spent_reported += u["cost"]
            else:
                cost_known = False
                self._spent_unreported["input_tokens"] += (u.get("prompt_tokens") or 0) - cached
                self._spent_unreported["cache_read_input_tokens"] += cached
                self._spent_unreported["output_tokens"] += u.get("completion_tokens") or 0
            choice = (data.get("choices") or [None])[0]
            msg = (choice or {}).get("message")
            if not msg:
                stop = str((choice or {}).get("finish_reason") or "no_choice")
                break
            stop = choice.get("finish_reason")
            # The assistant message goes back whole (reasoning_details included: some
            # models need them with their tool calls); scrub() drops the text later.
            msg = {k: v for k, v in msg.items() if v is not None and k != "refusal"}
            msg["role"] = "assistant"
            convo.append(msg)
            tcalls = msg.get("tool_calls") or []
            if not tcalls:
                raw = msg.get("content") or ""
                if isinstance(raw, list):
                    raw = "".join(p.get("text", "") for p in raw if isinstance(p, dict))
                stop = "end_turn"
                break
            named = [(tc.get("id"), (tc.get("function") or {}).get("name"),
                      _args((tc.get("function") or {}).get("arguments"))) for tc in tcalls]
            halt = next((n for n in named if n[1] in self.stop_tools), None)
            if halt is not None:
                calls.append((halt[1], halt[2]))
                # Every call answered, so the kept conversation stays valid for a follow-up.
                convo += [{"role": "tool", "tool_call_id": cid,
                           "content": "noted" if (cid, name) == halt[:2] else "not run: the turn ended"}
                          for cid, name, _ in named]
                stop = f"stop:{halt[1]}"
                break
            # The budget is counted for the whole round BEFORE any lookup starts; the ones that
            # run then run together (_run_lookups) and are answered in the model's order.
            replies, todo, planned = [None] * len(named), [], set()
            for i, (cid, name, args) in enumerate(named):
                key = call_key(name, args)
                if key in done or key in planned:
                    # A repeat: answered, never run, never shown, and free (common.REPEATED).
                    replies[i] = REPEATED
                    continue
                side = side_group(self, name)
                if side is not None and side_used.get(side[0], 0) >= side[1]:
                    # Past its own budget (web search): answered, never run; the City lookups go on.
                    replies[i] = SIDE_SPENT
                    continue
                spent = ((side is None and self.max_tool_calls is not None and run_count >= self.max_tool_calls) or
                         (self.tool_budget_s is not None and self.clock() - t0 >= self.tool_budget_s))
                if spent:
                    limited = True
                    replies[i] = CITY_SPENT if side_left(self, side_used) else BUDGET_SPENT
                    continue
                if side is None:
                    run_count += 1
                else:
                    side_used[side[0]] = side_used.get(side[0], 0) + 1
                planned.add(key)
                calls.append((name, args))
                todo.append((i, name, args))
            shown = len(tables)
            for (i, name, args), (text, ok, result) in zip(todo, await self._run_lookups(todo, emit)):
                if ok:
                    done.add(call_key(name, args))
                if result is not None and name in self.data_tools and len(tables) < artifacts.MAX_PER_TURN:
                    tables += artifacts.from_result(result, name, args)[:artifacts.MAX_PER_TURN - len(tables)]
                results.append(text)
                # Review 2026-11-20 M13: never the call's own arguments quoted back, nor a
                # failed call's text (grounding.evidence_text).
                evidence.append(evidence_text(text, args, ok))
                replies[i] = text
            if len(tables) > shown:
                # The round's tables, in call order, before the answer is written (design study step 7).
                await emit({"type": "artifacts", "tables": tables[shown:]})
            convo += [{"role": "tool", "tool_call_id": cid, "content": reply}
                      for (cid, _, _), reply in zip(named, replies)]
        else:
            stop = "max_iterations"
        g = await self._ground(raw, list(prior_results) + evidence)
        a = Answer(question=question, raw=raw, grounded=g.answer, removed=g.removed,
                   tool_calls=calls, tool_results=results, stop_reason=stop, usage=usage,
                   history=scrub(convo), artifacts=tables, limited=limited,
                   cost_usd=reported if cost_known else charged_usd(self.model, usage), timings=timings)
        return a


async def _main(model, q):
    async with OpenRouterAgent(model=model) as agent:
        a = await agent.ask(q)
    print(a.grounded)
    print(f"\n-- {agent.model}, {len(a.tool_calls)} tool call(s): " + ", ".join(n for n, _ in a.tool_calls))
    if a.removed:
        print("-- removed by the grounding check:")
        for s, bad in a.removed:
            print(f"   {bad}: {s}")
    print("-- usage: " + json.dumps(a.usage) + f"; cost_usd {a.cost_usd}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("usage: openrouter_agent.py <openrouter model id> \"question\"")
    asyncio.run(_main(sys.argv[1], " ".join(sys.argv[2:])))
