#!/usr/bin/env python3
"""The civic-AI agent on Google Gemini: the comparison arm for civic_agent.py.

Same two MCP servers, same system prompt, same grounding check, same Answer
record: only the model and the loop differ, so a score difference is the model.
The loop is written out by hand (not the SDK's automatic function calling) so
every tool result is in hand for the grounding check.

    python3 gemini_agent.py "Which technology contracts at DCWP expire before 2030?"
    GEMINI_MODEL=gemini-3.1-pro-preview python3 gemini_agent.py "..."

Credentials: GEMINI_API_KEY (or GOOGLE_API_KEY); the repo's .env is read when
neither is set, as the classifiers do.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from contextlib import AsyncExitStack

from google import genai
from google.genai import types
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import artifacts  # noqa: E402
from common import CITY_SPENT, REPEATED, SERVERS, SIDE_SPENT, SYSTEM, UA, Answer, call_key, headers_for, ms_since, side_group, side_left  # noqa: E402
from grounding import evidence_text, ground  # noqa: E402

# Owner, 2026-10-02: the latest Flash (3.8) is the default; the latest Flash-Lite
# with text output (3.5; "3.8-flash-lite" exists only as a TTS model) is the second arm.
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")

log = logging.getLogger("ask")

# One MCP server's handshake (connect, initialize, list tools) never takes longer:
# it runs inside the turn's deadline (chat.TURN_TIMEOUT_S), so a hung third party
# gives up well before the turn does.
CONNECT_TIMEOUT_S = 10
# The servers a turn cannot do without; any other is skipped while it is down.
REQUIRED_SERVERS = frozenset({"databook"})
# How long __aexit__ waits for the MCP sessions to close before cancelling their tasks.
CLOSE_WAIT_S = 5
# One round's lookups run together, this many at once (design study 2026-11-20, step 4;
# decision 9: the mcp container has half a CPU, so step 1's tool_ms is watched for a week).
PARALLEL_LOOKUPS = 3

# The most output one model call may write (every call's max_output_tokens / max_tokens).
MAX_OUTPUT_TOKENS = 16000
# A model call cut off mid-flight is charged as if it had read this much and written the most
# it may (cut_off_usd; review 2026-11-14 M20). 128k input: past what a turn's context reaches
# (a system prompt, the history and its lookups' results), so an upper bound, not a guess.
CUT_OFF_USAGE = {"input_tokens": 128_000, "output_tokens": MAX_OUTPUT_TOKENS, "cache_read_input_tokens": 0}

# USD per million tokens (input, output), list price, from
# api/classify_digital_contracts.py. A model not listed is reported as unpriced.
# 3.8 Flash: introductory rate (third-party listings, 2026-10-02), doubling to
# (1.50, 7.50) on 2027-01-01; re-check before trusting a cost after that.
PRICES = {
    "gemini-3.8-flash":      (0.75, 3.75),
    "gemini-3.5-flash":      (1.50, 9.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
}


def cost_usd(model: str, usage: dict) -> float | None:
    """List-price USD for one answer's usage, or None for an unpriced model.

    ⚠ An UPPER bound: cached input is charged at the full input rate. Gemini bills
    implicit-cache hits at a discount, but the rate for 3.8 is not on file; the
    chat's daily ceiling is set from this figure, so it errs high, never low.
    """
    price = PRICES.get(model)
    if price is None:
        return None
    tokens_in = usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    return (tokens_in * price[0] + usage.get("output_tokens", 0) * price[1]) / 1e6


_unpriced_logged: set = set()


def charged_usd(model: str, usage: dict, prices: dict | None = None) -> float:
    """What a turn's usage is CHARGED at (the cost settled and counted toward the
    daily ceiling): its list price, never None.

    A model with no price on file used to record $0, so its spend escaped the
    ceiling (review 2026-11-10 L11). It is now charged at the HIGHEST input and
    output rates on file (this table and Gemini's), and logged as an error once per
    model per process, so somebody adds its price. cost_usd() still answers None
    for an unpriced model: an eval's estimate needs to know there is no price.
    """
    table = PRICES if prices is None else prices
    price = table.get(model)
    if price is None:
        rates = list(PRICES.values()) + list(table.values())
        price = (max(r[0] for r in rates), max(r[1] for r in rates))
        if model not in _unpriced_logged:
            _unpriced_logged.add(model)
            log.error("ask: model %r has no price on file; charged at the highest rates on file "
                      "($%s in, $%s out per million tokens) until it is priced", model, price[0], price[1])
    tokens_in = usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    return (tokens_in * price[0] + usage.get("output_tokens", 0) * price[1]) / 1e6


def gemini_api_key():
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if key:
        return key
    here = os.path.dirname(os.path.abspath(__file__))
    for env in (os.path.join(here, "..", ".env"),
                os.path.expanduser("~/src/Databook2/.env")):
        if os.path.exists(env):
            for line in open(env, encoding="utf-8"):
                if line.startswith("GEMINI_API_KEY="):
                    v = line.split("=", 1)[1].strip().strip("'\"")
                    if v:
                        return v
    return None


def declaration(tool) -> types.FunctionDeclaration:
    """An MCP tool as a Gemini function declaration (JSON Schema passed through)."""
    schema = dict(tool.inputSchema or {"type": "object", "properties": {}})
    schema.setdefault("type", "object")
    return types.FunctionDeclaration(name=tool.name, description=tool.description or "",
                                     parameters_json_schema=schema)


def _result_text(result) -> str:
    parts = [c.text for c in (result.content or []) if getattr(c, "type", None) == "text"]
    text = "".join(parts)
    if getattr(result, "isError", False):
        text = text or "tool error"
    return text


class _OwnedSession:
    """An MCP session held open by its own task (GeminiAgent._open). A lookup races that
    task: if the server goes away mid-turn (a deploy recreating mcp), the owner task ends
    and the lookup fails at once as a tool error, instead of waiting out the turn."""

    def __init__(self, session, owner: asyncio.Task, server: str):
        self._session, self._owner, self.server = session, owner, server

    async def call_tool(self, name, args):
        call = asyncio.ensure_future(self._session.call_tool(name, args))
        try:
            await asyncio.wait({call, self._owner}, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            call.cancel()
            raise
        if call.done():
            return call.result()
        call.cancel()
        raise ConnectionError(f"the MCP server {self.server} went away")

    def __getattr__(self, name):
        return getattr(self._session, name)


class GeminiAgent:
    """Holds the two MCP sessions open; `ask()` runs one question."""

    def __init__(self, model: str = DEFAULT_MODEL, max_iterations: int = 12, client=None,
                 allow=None, system: str | None = None, stop_tools=(), max_tool_calls: int | None = None,
                 tool_budget_s: float | None = None, clock=time.monotonic, servers: dict | None = None):
        """`allow`: the tool names to offer (None = every tool both servers list);
        `servers`: the MCP servers to open (None = common.SERVERS; a site's assistant opens
        Databook's alone, since none of its tools is govoss.cat's);
        `system`: the system prompt (None = common.SYSTEM); `stop_tools`: function
        declarations handled here, not by a server, that end the turn. See scope.py.

        The lookup budget (the chat, 2026-10-06: a 12-lookup question took 57.9 s of
        its 60): past `max_tool_calls` lookups, or `tool_budget_s` seconds into the
        turn, a further lookup is NOT run. The model is told so, and its next call
        has function calling switched off, so it must answer from what it has and
        say what it could not check. None = no budget (the CLI and the whole-site eval)."""
        self.model = model
        self.servers = dict(servers) if servers is not None else dict(SERVERS)
        self.allow = frozenset(allow) if allow is not None else None
        self.system = system or SYSTEM
        # Local declarations the model may call to END the turn (scope.OUT_OF_SCOPE):
        # never sent to an MCP server.
        self.stop_tools = {d.name: d for d in stop_tools}
        self.max_iterations = max_iterations
        self.max_tool_calls, self.tool_budget_s, self.clock = max_tool_calls, tool_budget_s, clock
        self.client = client or genai.Client(api_key=gemini_api_key())
        self._stack = AsyncExitStack()
        self._owners = []       # (server, task, close event): each open MCP session's own task (_open)
        self.sessions = {}      # tool name -> ClientSession
        self.data_tools = set()  # tools of a server whose data tables are kept (artifacts.DATA_SERVERS)
        self.declarations = []
        # The current turn's usage so far, one model call at a time: still readable
        # after a timeout has cancelled ask() (incurred_usd).
        self._turn_usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        # Whether a model call is running now (_model_call): a turn cut off while one is
        # is charged the worst case for it (cut_off_usd), never nothing.
        self.call_in_flight = False
        # Where this turn's time goes (common.ms_since): the handshakes here, the model
        # calls, lookups and figure check in ask(). Read after a timeout too (chat._timings).
        self.timings = {"connect_ms": {}}

    def incurred_usd(self) -> float:
        """What the current turn's COMPLETED model calls are charged (charged_usd:
        an unpriced model at the highest rates on file, never None). A call cut off
        mid-flight reported no usage and is not counted. chat.ChatEngine reads it
        when a turn times out or fails, so the spend still counts toward the daily
        ceiling. Priced on the summed tokens, which is the sum of each call's price
        (the price is linear in tokens)."""
        if not any(self._turn_usage.values()):
            return 0.0
        return charged_usd(self.model, self._turn_usage)

    async def _connect(self, server: str, url: str, stack: AsyncExitStack):
        """Open one MCP server's session on `stack`; return it and its tool list."""
        read, write, _ = await stack.enter_async_context(
            streamablehttp_client(url, headers=headers_for(server), timeout=CONNECT_TIMEOUT_S))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        return session, (await session.list_tools()).tools

    async def _open(self, server: str, url: str):
        """Open one MCP server in a task of its own, which holds the session until __aexit__.

        The MCP client's anyio scopes must be entered and left in ONE task, so the two
        servers cannot share the turn's task and still open at the same time (design study
        2026-11-20, step 3: govoss.cat's handshake, about a second, was paid after Databook's).
        Each owner task enters its session, bounded by CONNECT_TIMEOUT_S as before
        (asyncio.timeout, inside that task), hands back (session, tools), waits to be told
        to close, and leaves its scopes itself. Returns (session, tools) or raises."""
        loop = asyncio.get_running_loop()
        ready, close = loop.create_future(), asyncio.Event()

        async def owner():
            c0 = self.clock()
            try:
                async with AsyncExitStack() as stack:
                    try:
                        async with asyncio.timeout(CONNECT_TIMEOUT_S):
                            opened = await self._connect(server, url, stack)
                    finally:
                        self.timings["connect_ms"][server] = ms_since(self.clock, c0)
                    if ready.done():        # the turn was cancelled while this one opened
                        return
                    ready.set_result(opened)
                    await close.wait()
            except BaseException as e:  # noqa: BLE001 - handed to the turn, never lost
                if not ready.done():
                    ready.set_exception(e if isinstance(e, Exception) else RuntimeError(f"{server}: cancelled"))
                if not isinstance(e, Exception):
                    raise

        task = asyncio.create_task(owner(), name=f"mcp:{server}")
        self._owners.append((server, task, close))
        session, tools = await ready
        return _OwnedSession(session, task, server), tools

    async def _close_owners(self, cancel: bool = False):
        """Tell every owner task to leave its session, and wait for them (CLOSE_WAIT_S at most;
        a task that hangs in its teardown is cancelled). `cancel`: stop them at once."""
        owners, self._owners = self._owners, []
        for _, task, close in owners:
            close.set()
            if cancel:
                task.cancel()
        tasks = [t for _, t, _ in owners]
        if not tasks:
            return
        done, pending = await asyncio.wait(tasks, timeout=CLOSE_WAIT_S)
        for t in pending:
            t.cancel()
        for t in tasks:
            try:
                await t
            except BaseException:  # noqa: BLE001 - a session's teardown never fails the turn
                pass

    async def __aenter__(self):
        """Open every server, all at once (_open). Each handshake is bounded (CONNECT_TIMEOUT_S).
        A server outside REQUIRED_SERVERS that fails (govoss.cat, a third party) is logged and
        skipped, and the allowlisted tools nobody offers are dropped from this turn instead of
        failing it. Databook's own server failing still fails the turn: nothing can be answered
        without it. (Alix's full review 2026-11-10, M20.)"""
        failed = []
        names = list(self.servers)
        try:
            opened = await asyncio.gather(*(self._open(s, self.servers[s]) for s in names),
                                          return_exceptions=True)
        except asyncio.CancelledError:
            # The TURN's deadline (or a real cancel): __aexit__ will not run, so close here.
            await asyncio.shield(self._close_owners(cancel=True))
            raise
        for server, got in zip(names, opened):      # in the servers' order, as before
            if isinstance(got, BaseException):
                why = f"{type(got).__name__}: {got}"
                if server in REQUIRED_SERVERS:
                    log.error("MCP server %s could not be reached: %s", server, why)
                    await self._close_owners(cancel=True)
                    raise RuntimeError(f"MCP server {server!r} could not be reached: {why}") from got
                log.warning("MCP server %s skipped, could not be reached: %s", server, why)
                self.timings.setdefault("skipped", []).append(server)
                failed.append(server)
                continue
            session, tools = got
            for t in tools:
                if self.allow is not None and t.name not in self.allow:
                    continue
                if t.name in self.sessions:
                    await self._close_owners(cancel=True)
                    raise RuntimeError(f"tool name {t.name!r} is offered by two servers")
                self.sessions[t.name] = session
                if server in artifacts.DATA_SERVERS:
                    self.data_tools.add(t.name)
                self.declarations.append(declaration(t))
        clash = sorted(set(self.stop_tools) & set(self.sessions))
        if clash:
            await self._close_owners(cancel=True)
            raise RuntimeError(f"stop tool name(s) also offered by a server: {', '.join(clash)}")
        missing = sorted(self.allow - set(self.sessions)) if self.allow is not None else []
        if missing and failed:
            # Which server owns a tool is unknown once it is down: with a server skipped,
            # the missing tools are taken to be its, and dropped from this turn.
            log.warning("tool(s) dropped with skipped MCP server(s) %s: %s", ", ".join(failed), ", ".join(missing))
            self.allow = self.allow - set(missing)
        elif missing:
            await self._close_owners(cancel=True)
            raise RuntimeError(f"allowlisted tool(s) not offered by any server: {', '.join(missing)}")
        return self

    async def __aexit__(self, *exc):
        await self._close_owners()
        await self._stack.aclose()

    def _charge(self, usage: dict) -> float:
        """What `usage` is charged on this agent's price table (charged_usd)."""
        return charged_usd(self.model, usage)

    def cut_off_usd(self) -> float:
        """The worst-case charge for a model call cut off mid-flight (review 2026-11-14 M20,
        owner: charged a worst-case estimate rather than nothing). A cut-off call reports no
        usage, yet the provider bills what it ran: it is charged a full context in
        (CUT_OFF_USAGE) and the most output a call may write. 0 when no call was running."""
        return self._charge(CUT_OFF_USAGE) if self.call_in_flight else 0.0

    async def _model_call(self, aw):
        """Await one model call, marked in flight while it runs. A call cut off by a cancel
        (the turn's timeout, a shutdown) stays marked, so cut_off_usd charges it; one that
        returned or failed (an error is not billed as a full call) is not."""
        self.call_in_flight = True
        try:
            out = await aw
        except asyncio.CancelledError:
            raise
        except BaseException:
            self.call_in_flight = False
            raise
        self.call_in_flight = False
        return out

    async def ask(self, question: str, history=None, prior_results=(), on_event=None) -> Answer:
        """Answer one question.

        `history`: the previous turns' `Answer.history` (a follow-up continues that
        conversation); `prior_results`: the earlier turns' tool results, which also
        back this turn's figures. `on_event(dict)` is awaited around each tool call (below), and also
        with {"type": "artifacts", "tables"} after a round of lookups that returned data tables and
        {"type": "model", "phase", "final"} around each model call after the first round:
        {"type": "tool", "phase": "start"|"end", "name", "args"[, "ok"]}. Only tool
        calls are reported; the model's text and thought parts never are.
        A call to a `stop_tools` name ends the turn at once (stop_reason "stop:<name>").
        """
        async def emit(ev):
            if on_event is not None:
                await on_event(ev)

        config = types.GenerateContentConfig(
            system_instruction=self.system,
            tools=[types.Tool(function_declarations=self.declarations + list(self.stop_tools.values()))],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        contents = list(history or []) + [types.Content(role="user", parts=[types.Part(text=question)])]
        calls, results, tables = [], [], []
        evidence = []     # what backs the answer's figures: each reply less its echoes (evidence_text)
        t0, run_count, limited = self.clock(), 0, False
        side_used = {}
        done = set(getattr(self, "done_calls", ()) or ())
        answer_now = config.model_copy(update={"tool_config": types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(mode="NONE"))})
        usage = self._turn_usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        self.call_in_flight = False
        timings = self._start_timings()
        raw, stop = "", None
        for _ in range(self.max_iterations):
            final_call = limited and not side_left(self, side_used)
            if calls:
                # After a round of lookups the reader sees the model at work (design study step 7).
                await emit({"type": "model", "phase": "start", "final": final_call})
            m0 = self.clock()
            resp = await self._model_call(self.client.aio.models.generate_content(
                model=self.model, contents=contents,
                config=answer_now if final_call else config))
            timings["model_ms"].append(ms_since(self.clock, m0))
            if calls:
                await emit({"type": "model", "phase": "end"})
            um = resp.usage_metadata
            if um is not None:
                cached = um.cached_content_token_count or 0
                usage["input_tokens"] += (um.prompt_token_count or 0) - cached
                usage["cache_read_input_tokens"] += cached
                usage["output_tokens"] += (um.candidates_token_count or 0) + (um.thoughts_token_count or 0)
            cand = (resp.candidates or [None])[0]
            if cand is None or cand.content is None:
                stop = str(getattr(cand, "finish_reason", None) or "no_candidate")
                break
            stop = str(cand.finish_reason) if cand.finish_reason else None
            # Append the model turn whole: Gemini 3 needs its thought signatures back.
            contents.append(cand.content)
            fcalls = [p.function_call for p in cand.content.parts or [] if p.function_call]
            if not fcalls:
                raw = "".join(p.text for p in cand.content.parts or [] if p.text and not p.thought)
                stop = "end_turn"
                break
            halt = next((fc for fc in fcalls if fc.name in self.stop_tools), None)
            if halt is not None:
                calls.append((halt.name, dict(halt.args or {})))
                # Answer every call in the turn (Gemini requires it) so the stored
                # conversation stays valid for a follow-up; none of the others runs.
                contents.append(types.Content(role="user", parts=[types.Part.from_function_response(
                    name=fc.name, response={"result": "noted" if fc is halt else "not run: the turn ended"})
                    for fc in fcalls]))
                stop = f"stop:{halt.name}"
                break
            # The budget is counted for the whole round BEFORE any lookup starts; the ones that
            # run then run together (_run_lookups) and are answered in the model's order.
            replies, todo, planned = [None] * len(fcalls), [], set()
            for i, fc in enumerate(fcalls):
                args = dict(fc.args or {})
                key = call_key(fc.name, args)
                if key in done or key in planned:
                    # A repeat: answered, never run, never shown, and free (common.REPEATED).
                    replies[i] = types.Part.from_function_response(name=fc.name, response={"result": REPEATED})
                    continue
                side = side_group(self, fc.name)
                if side is not None and side_used.get(side[0], 0) >= side[1]:
                    # Past its own budget (web search): answered, never run; the City lookups go on.
                    replies[i] = types.Part.from_function_response(name=fc.name, response={"result": SIDE_SPENT})
                    continue
                spent = ((side is None and self.max_tool_calls is not None and run_count >= self.max_tool_calls) or
                         (self.tool_budget_s is not None and self.clock() - t0 >= self.tool_budget_s))
                if spent:
                    # Answered (Gemini needs every call answered), never run, never shown as a step.
                    limited = True
                    replies[i] = types.Part.from_function_response(name=fc.name, response={"result": (
                        CITY_SPENT if side_left(self, side_used) else
                        "not run: this question has used its lookups. Answer now from what the earlier "
                        "lookups returned, and say plainly what you could not check.")})
                    continue
                if side is None:
                    run_count += 1
                else:
                    side_used[side[0]] = side_used.get(side[0], 0) + 1
                planned.add(key)
                calls.append((fc.name, args))
                todo.append((i, fc.name, args))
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
                replies[i] = types.Part.from_function_response(name=name, response={"result": text})
            if len(tables) > shown:
                # The round's tables, in call order, before the answer is written (design study step 7).
                await emit({"type": "artifacts", "tables": tables[shown:]})
            contents.append(types.Content(role="user", parts=replies))
        else:
            stop = "max_iterations"
        g = await self._ground(raw, list(prior_results) + evidence)
        return Answer(question=question, raw=raw, grounded=g.answer, removed=g.removed,
                      tool_calls=calls, tool_results=results, stop_reason=stop, usage=usage,
                      history=contents, artifacts=tables, limited=limited, timings=timings)

    async def _run_lookups(self, todo, emit) -> list:
        """Run one round's lookups together, PARALLEL_LOOKUPS at once; return (text, ok, result)
        for each, in `todo`'s order (the model's). A step's start is sent when it starts; its end
        when it and every earlier-started lookup of the SAME tool have ended, so the page (which
        closes the first open row of that tool, ask.js stepEvent) always closes the right row.
        tool_ms is recorded in the model's order too."""
        if not todo:
            return []
        gate = asyncio.Semaphore(PARALLEL_LOOKUPS)
        out, ms = [None] * len(todo), [None] * len(todo)
        started, ended = {}, {}

        async def one(k, name, args):
            async with gate:
                started.setdefault(name, []).append(k)
                await emit({"type": "tool", "phase": "start", "name": name, "args": args})
                session = self.sessions.get(name)
                ok, result = False, None
                if session is None:
                    text = f"unknown tool {name}"
                else:
                    l0 = self.clock()
                    try:
                        result = await session.call_tool(name, args)
                        text = _result_text(result)
                        ok = not getattr(result, "isError", False)
                    except Exception as e:  # noqa: BLE001 - the model sees the error, as before
                        text = f"tool error: {type(e).__name__}: {e}"
                    ms[k] = [name, ms_since(self.clock, l0)]
                out[k] = (text, ok, result)
                ended[k] = ok
                queue = started[name]
                while queue and queue[0] in ended:
                    j = queue.pop(0)
                    await emit({"type": "tool", "phase": "end", "name": name, "args": todo[j][2], "ok": ended[j]})

        async with asyncio.TaskGroup() as tg:
            for k, (_, name, args) in enumerate(todo):
                tg.create_task(one(k, name, args))
        self.timings["tool_ms"] += [m for m in ms if m is not None]
        return out

    def _start_timings(self) -> dict:
        """A turn's timings, keeping the handshakes __aenter__ measured."""
        self.timings = {**self.timings, "model_ms": [], "tool_ms": []}
        return self.timings

    async def _ground(self, raw: str, evidence: list):
        """The figure check, timed (ground_ms) with the size of what it read (evidence_chars).
        In a thread: the service has one event loop, and a long conversation's evidence must
        not stop every other reader's stream while it is read (design study 2026-11-20, step 2)."""
        g0 = self.clock()
        g = await asyncio.to_thread(ground, raw, evidence)
        self.timings["ground_ms"] = ms_since(self.clock, g0)
        self.timings["evidence_chars"] = sum(len(r) for r in evidence if isinstance(r, str))
        return g

async def _main(q):
    async with GeminiAgent() as agent:
        a = await agent.ask(q)
    print(a.grounded)
    print(f"\n-- {agent.model}, {len(a.tool_calls)} tool call(s): " + ", ".join(n for n, _ in a.tool_calls))
    if a.removed:
        print("-- removed by the grounding check:")
        for s, bad in a.removed:
            print(f"   {bad}: {s}")
    print("-- usage: " + json.dumps(a.usage))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: gemini_agent.py \"question\"")
    asyncio.run(_main(" ".join(sys.argv[1:])))
