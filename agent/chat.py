"""One Ask Databook turn: the Gemini loop in the chat's scope, grounded, timed,
priced, with a short server-side conversation for follow-ups.

The HTTP service (service.py) and the eval (run_eval.py --scope ds) both answer
through `ChatEngine.turn`, so what the eval scores is what a reader would see.

Events, in order, each a dict (the service writes one JSON line per event):
  {"type": "start", "conversation_id", "turn"}
  {"type": "step", "phase": "start"|"end", "label", "tool"[, "ok"]}   0..n
  {"type": "answer", ...} | {"type": "error", "code", "message"}       exactly one

⚠ The answer is sent ONCE, after the grounding check: a sentence a reader has
already seen cannot be withdrawn. ⚠ No event carries model text other than the
final, grounded answer: Gemini's thought parts never leave the loop.

Saved conversations (phase B, 2026-10-06): the api keeps each conversation, so
a follow-up arrives with `stored` (its history, as JSON, and how many turns it
has had) and continues it after a restart or days later. The answer event
carries the updated history under `_history` for the api; a key starting with
`_` is the service's, and service.py strips it before anything reaches a reader.
The in-memory conversations remain for the laptop path (ASK_GATE=off).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field

import citations
import gemini_agent
import grounding
import router as routing
import scope
import steps

log = logging.getLogger("ask")

# No cap on questions per conversation (owner, 2026-10-06; it was 6). What the model
# is SENT is capped instead: the last HISTORY_TURNS questions with their answers (and
# the lookups behind them), plus the new question. Earlier turns stay in the reader's
# transcript; the model just no longer sees them, which keeps each answer's cost and
# speed bounded however long a conversation runs.
HISTORY_TURNS = 20
# S0c (docs/ONE-CHAT-PLAN.md §7.2): of those turns, only the last KEEP_RESULT_TURNS keep their
# lookups' RESULTS; older ones keep the question, the answer and each lookup's name and
# arguments, and the result is replaced by TRIMMED_RESULT. A stored turn is ~33 KB, mostly
# results, so a 20-turn window was 150-200k tokens of old data, and with the one-chat view
# an hour of questions is one topic (§7.3). A trimmed result is not evidence: a follow-up
# that needs its figures looks them up again (the model is told how). ASK_KEEP_RESULT_TURNS
# changes the number; "off" sends every result, as before.
KEEP_RESULT_TURNS = 3
TRIM_MARK = "Not kept:"
TRIMMED_RESULT = (TRIM_MARK + " this lookup's result was dropped from an earlier turn to keep the conversation "
                  "fast, so its figures are no longer evidence. To use them, call {name} again with the same "
                  "arguments.")
TURN_TIMEOUT_S = 60      # Phase 0: slowest answer 18.2 s; 60 s is over 3x that
CONVERSATION_TTL_S = 30 * 60
MAX_CONVERSATIONS = 500  # memory bound: the oldest is forgotten first
MAX_QUESTION_CHARS = 1000
# The lookup budget for one turn (gemini_agent.GeminiAgent): the prompt asks for
# at most 6; past 8, or 40 s in, no further lookup runs and the model must answer,
# leaving it TURN_TIMEOUT_S - 40 = 20 s to write.
MAX_LOOKUPS = 8
LOOKUP_BUDGET_S = 40
# Who serves the model (2026-10-08): "gemini" (google-genai, prod) or "openrouter"
# (openrouter_agent.py, for the eval of cheaper models). Each keeps its own history
# format; the two are never converted (load_history).
PROVIDERS = ("gemini", "openrouter")


@dataclass
class Conversation:
    owner: str | None
    history: list = field(default_factory=list)       # Gemini contents, thought signatures included
    results: list = field(default_factory=list)       # every tool result so far (grounds follow-ups)
    turns: int = 0
    used: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ChatError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class ChatEngine:
    """`make_agent()` returns an un-entered GeminiAgent (MCP sessions open per turn:
    a long-lived session dies with the mcp container or an idle govoss timeout);
    `make_agent(allow=...)` one offering only those tools.

    `route(question, earlier)`: router.route bound to a client, or None (no router).
    With one area enabled (scope.ENABLED_AREAS) it runs in SHADOW, alongside the
    turn: the agent is made exactly as without it, and the decision is only logged
    and returned under `_route`. With more than one, the turn waits for it and
    offers scope.tools_for's tools."""

    def __init__(self, make_agent, model: str, timeout_s: float = TURN_TIMEOUT_S,
                 clock=time.monotonic, route=None, enabled=scope.ENABLED_AREAS, provider: str = "gemini",
                 remember: bool = True):
        if provider not in PROVIDERS:
            raise ValueError(f"unknown provider {provider!r}")
        self.make_agent, self.provider = make_agent, provider
        # remember=False (the front-end chat): a turn's conversation is dropped when the
        # turn ends, so the engine keeps nothing a later question could continue.
        self.remember = remember
        self.route, self.enabled = route, tuple(enabled)
        self.model = model
        self.timeout_s = timeout_s
        self.clock = clock
        self.conversations: OrderedDict[str, Conversation] = OrderedDict()

    def _forget_stale(self):
        now = self.clock()
        for cid in [c for c, conv in self.conversations.items() if now - conv.used > CONVERSATION_TTL_S]:
            del self.conversations[cid]
        while len(self.conversations) > MAX_CONVERSATIONS:
            self.conversations.popitem(last=False)

    def _open(self, conversation_id, owner, stored=None) -> tuple[str, Conversation]:
        self._forget_stale()
        if conversation_id is not None and stored is not None:
            # The api found this conversation for this ticket's person: continue it,
            # in memory or not (its state is loaded inside the lock, in turn()).
            conv = self.conversations.get(conversation_id)
            if conv is None or conv.owner != owner:
                conv = self.conversations[conversation_id] = Conversation(owner=owner, used=self.clock())
            self.conversations.move_to_end(conversation_id)
            return conversation_id, conv
        if conversation_id is None:
            cid = secrets.token_urlsafe(16)
            conv = self.conversations[cid] = Conversation(owner=owner, used=self.clock())
            return cid, conv
        conv = self.conversations.get(conversation_id)
        # Someone else's conversation reads exactly like an expired one: no oracle.
        if conv is None or conv.owner != owner:
            raise ChatError("conversation_expired", "This conversation has ended. Start a new question.")
        self.conversations.move_to_end(conversation_id)
        return conversation_id, conv

    async def turn(self, question: str, conversation_id: str | None = None, owner: str | None = None,
                   emit=None, stored: dict | None = None, project=None, web=None) -> dict:
        """`project`: a project_tools.ProjectContext for a project chat (None: No project).
        `web`: a web_tools.WebContext when this turn may search the web (None: it may not)."""
        if self.remember:
            return await self._turn(question, conversation_id, owner, emit, stored, project, web)
        before = set(self.conversations)
        try:
            return await self._turn(question, conversation_id, owner, emit, stored, project, web)
        finally:
            for cid in set(self.conversations) - before:
                self.conversations.pop(cid, None)

    async def _turn(self, question: str, conversation_id: str | None = None, owner: str | None = None,
                    emit=None, stored: dict | None = None, project=None, web=None) -> dict:
        """Run one turn; `emit` is awaited with every event, the final one included.
        Returns the final event (answer or error). `stored`: the api's copy of the
        conversation ({"history", "turns"}) for a follow-up."""
        async def send(ev):
            if emit is not None:
                await emit(ev)
            return ev

        question = (question or "").strip()
        if not question:
            return await send(_error("empty_question", "Ask a question."))
        if len(question) > MAX_QUESTION_CHARS:
            return await send(_error("question_too_long", f"Keep it under {MAX_QUESTION_CHARS} characters."))
        try:
            cid, conv = self._open(conversation_id, owner, stored)
        except ChatError as e:
            return await send(_error(e.code, e.message))
        if conv.lock.locked():
            return await send(_error("busy", "The previous question in this conversation is still running."))
        async with conv.lock:
            if stored is not None:
                conv.history = load_history(stored.get("history"), self.provider)
                conv.turns = int(stored.get("turns") or 0)
            # The model sees the last HISTORY_TURNS turns, the older ones without their lookup
            # results (S0c); a follow-up's figures are checked against the results it can see.
            sent, trimmed = trim_results(window(conv.history, HISTORY_TURNS), keep_result_turns())
            conv.results = results_from_history(sent)
            await send({"type": "start", "conversation_id": cid, "turn": conv.turns + 1})

            async def on_tool(ev):
                kind = ev.get("type", "tool")
                if kind == "artifacts":
                    # A round's data tables, sent as soon as its lookups return (design study
                    # 2026-11-20, step 7). They are data, not model text: the answer still arrives
                    # once, after the figure check, and carries the turn's tables again; the page
                    # drops these early cards when the answer (or an error) comes.
                    await send({"type": "artifact", "tables": ev.get("tables") or []})
                    return
                if kind == "model":
                    out = {"type": "step", "phase": ev["phase"], "tool": MODEL_STEP,
                           "label": WRITING_LABEL if ev.get("final") else READING_LABEL}
                    if ev["phase"] == "end":
                        out["ok"] = True
                    await send(out)
                    return
                out = {"type": "step", "phase": ev["phase"], "tool": ev["name"],
                       "label": steps.label(ev["name"], ev.get("args"))}
                if ev["phase"] == "end":
                    out["ok"] = bool(ev.get("ok"))
                await send(out)

            t0 = self.clock()
            shadow, decided, allow = None, None, None
            try:
                # The chat's areas are the MCP server's tool groups (scope.py): read once, then
                # again every scope.GROUPS_TTL_S. With none read yet and the server down, the turn
                # fails as it would at the server's handshake.
                await scope.ensure_groups()
            except Exception as e:  # noqa: BLE001 - a reader gets a plain error, the log gets the detail
                log.error("ask turn failed: the MCP tool groups could not be read: %s: %s", type(e).__name__, e)
                return await send({**_error("failed", "Something went wrong answering that. Try again."),
                                   "cost_usd": 0.0})
            if self.route is not None:
                earlier = routing.earlier_questions(sent)
                if len(self.enabled) > 1:
                    decided = await self.route(question, earlier)
                    allow = scope.route_tools(decided, self.enabled, earlier_tools=called_tools(sent))
                else:
                    shadow = asyncio.create_task(self.route(question, earlier))
            entered = None

            # Opening the agent (its MCP handshakes) runs INSIDE the turn's deadline, with
            # the question: a hung server ends the turn on time (Alix's full review
            # 2026-11-10, M20). One task enters and leaves the agent, as anyio requires.
            async def run():
                nonlocal entered
                async with (self.make_agent() if allow is None else self.make_agent(allow=allow)) as agent:
                    entered = agent
                    if project is not None:
                        import project_tools
                        project_tools.attach(agent, project, prior_results=conv.results)
                    if web is not None:
                        import web_tools
                        # One numbering with the project's lookups, when there are any.
                        web.question = question
                        web_tools.attach(agent, web, keys=project.keys if project is not None else None,
                                         prior_results=conv.results)
                    if hasattr(agent, "deadline"):
                        # The turn's end on the AGENT's clock: its retries never start past it.
                        agent.deadline = agent.clock() + self.timeout_s - (self.clock() - t0)
                    return await agent.ask(question, history=sent, prior_results=conv.results, on_event=on_tool)

            try:
                a = await asyncio.wait_for(run(), timeout=self.timeout_s)
            # ⚠ A turn that times out or fails still SPENT what its completed model calls
            # cost: the error carries it, gate.settle files it (the question itself is
            # still refunded), and the daily $ ceiling counts it.
            except asyncio.TimeoutError:
                route = await _settle_route(shadow, decided, None)
                return await send({**_error("timeout", "That took too long to answer. Try a narrower question."),
                                   "cost_usd": _incurred(entered, route, web),
                                   "_timings": {**_timings(entered, self.clock() - t0),
                                                **sent_parts(entered, sent, question, trimmed)}})
            except asyncio.CancelledError as e:
                # The MCP client's cancel scope, leaking when the server goes away mid-session (a
                # deploy recreating mcp, 2026-10-28; site_answer has the same guard): nobody
                # cancelled THIS task, so it is a failed turn, settled (refunded) like any other.
                # Uncaught, the stream ended with no answer and the ticket was never settled.
                if asyncio.current_task().cancelling():
                    # A real cancel goes on up, carrying what the turn had spent so the
                    # service still settles it (review 2026-11-14 M20). A shadow route is
                    # not awaited here (that would hold up the cancel): it is stopped and
                    # its cost, a fraction of a cent, is not counted.
                    if shadow is not None:
                        shadow.cancel()
                    e.cost_usd = _incurred(entered, decided, web)
                    e.timings = {**_timings(entered, self.clock() - t0), **sent_parts(entered, sent, question, trimmed)}
                    raise
                log.error("ask turn failed: the MCP session was cut off")
                route = await _settle_route(shadow, decided, None)
                return await send({**_error("failed", "Something went wrong answering that. Try again."),
                                   "cost_usd": _incurred(entered, route, web),
                                   "_timings": {**_timings(entered, self.clock() - t0),
                                                **sent_parts(entered, sent, question, trimmed)}})
            except Exception as e:  # noqa: BLE001 - a reader gets a plain error, the log gets the detail
                log.error("ask turn failed: %s: %s", type(e).__name__, e)
                route = await _settle_route(shadow, decided, None)
                return await send({**_error("failed", "Something went wrong answering that. Try again."),
                                   "cost_usd": _incurred(entered, route, web),
                                   "_timings": {**_timings(entered, self.clock() - t0),
                                                **sent_parts(entered, sent, question, trimmed)}})
            elapsed = round(self.clock() - t0, 2)
            # OpenRouter reports its own cost (Answer.cost_usd); Gemini's is priced here.
            # charged_usd: an unpriced model is charged at the highest rates on file, never $0.
            cost = a.cost_usd if a.cost_usd is not None else gemini_agent.charged_usd(self.model, a.usage)
            if web is not None and cost is not None:
                cost += web.spent_usd     # what Exa charged: the daily ceiling counts it
            route = await _settle_route(shadow, decided, allow)
            if route is not None and cost is not None:
                cost += route.cost_usd    # the daily ceiling counts the router too

            topic = next((args.get("topic") for name, args in a.tool_calls if name == scope.OUT_OF_SCOPE.name), None)
            tables = a.artifacts
            if a.stop_reason == f"stop:{scope.OUT_OF_SCOPE.name}":
                text, removed, out_of_scope, tables = scope.out_of_scope_reply(topic, self.enabled), [], True, []
            elif not a.raw.strip():
                return await send({**_error("no_answer", "No answer came back. Try rephrasing the question."),
                                   "cost_usd": cost, "_timings": {**_timings(a, elapsed, a.usage),
                                                                  **sent_parts(entered, sent, question, trimmed, a)}})
            else:
                text, removed, out_of_scope = a.grounded, a.removed, False
            # A project chat's and the web's citations (citations.py): keys numbered in the order cited,
            # with the sources they name, from this turn's lookups and the earlier ones it
            # can see. A chat without tagged lookups has none, and its text is unchanged.
            text, sources = citations.number(text, citations.sources_in(list(conv.results) + list(a.tool_results)))
            removed = [(citations.strip(s), f) for s, f in removed]

            # Kept (and stored by the api) only as far back as the model will be sent.
            conv.history = window(a.history, HISTORY_TURNS)
            conv.results = results_from_history(conv.history)
            conv.turns += 1
            conv.used = self.clock()
            tools = [n for n, _ in a.tool_calls if n != scope.OUT_OF_SCOPE.name]
            return await send({
                "type": "answer", "conversation_id": cid, "turn": conv.turns,
                "answer": text, "removed": [{"sentence": s, "figures": f} for s, f in removed],
                "out_of_scope": out_of_scope, "tools": tools, "model": self.model,
                "elapsed_s": elapsed, "cost_usd": cost, "usage": a.usage,
                "artifacts": tables,                         # data tables from the tools (artifacts.py)
                "sources": sources,                          # numbered citations ([^n] in the answer)
                "limited": bool(a.limited) and not out_of_scope,   # the lookup budget cut the search short
                "_history": dump_history(conv.history),     # for the api only: service.py strips it
                # for the api only (the ticket's timings), with what the turn sent, piece by piece (S0b)
                "_timings": {**_timings(a, elapsed, a.usage), **sent_parts(entered, sent, question, trimmed, a)},
                "_route": None if route is None else {**route.as_dict(), "shadow": shadow is not None,
                                                      "tools_offered": None if allow is None else len(allow)},
            })


# The model's own step on the page (design study 2026-11-20, step 7): after a round of
# lookups the reader sees the model reading them; the call that cannot look anything else
# up (the lookup budget is spent) is the one writing the answer. The page drops these rows
# from "Looked in:" when the answer arrives.
MODEL_STEP = "_model"
READING_LABEL = "Reading what it found…"
WRITING_LABEL = "Writing the answer…"


def _timings(source, elapsed_s: float, usage: dict | None = None) -> dict:
    """The turn's timings for its ticket: what the agent measured (connect_ms, model_ms,
    tool_ms, ground_ms, evidence_chars; Answer.timings, or the agent's own after a timeout),
    the whole turn (turn_ms) and the tokens read and written. Numbers and tool names only;
    the api keeps only the keys it knows (ask.clean_timings)."""
    out = dict(getattr(source, "timings", None) or {})
    out["turn_ms"] = max(0, int(round(elapsed_s * 1000)))
    if usage:
        out["input_tokens"] = int(usage.get("input_tokens", 0)) + int(usage.get("cache_read_input_tokens", 0))
        out["output_tokens"] = int(usage.get("output_tokens", 0))
    return out


def _decl_chars(d) -> int:
    try:
        body = d.model_dump(mode="json", exclude_none=True) if hasattr(d, "model_dump") else d
        return len(json.dumps(body, default=str))
    except (TypeError, ValueError):
        return 0


def sent_parts(agent, sent, question: str, trimmed: int = 0, answer=None) -> dict:
    """S0b (docs/ONE-CHAT-PLAN.md §7.2): what one model call of this turn carried, piece by
    piece, in CHARACTERS (a token is ~4): the system rules, the tool definitions, the earlier
    turns sent (and how many, and how many of their results S0c dropped), this turn's lookup
    results (and how many) and the question. Sizes only, never content. Every call of the turn
    resends all of it (plus the results so far), so input_tokens is about these times the
    number of model calls (len(model_ms))."""
    out = {"sent_question_chars": len(question or ""), "sent_trimmed": int(trimmed or 0)}
    try:
        out["sent_history_chars"] = len(json.dumps(dump_history(sent), default=str))
    except (TypeError, ValueError, AttributeError):
        pass
    out["sent_history_turns"] = len(_turn_starts(sent))
    if agent is not None:
        out["sent_system_chars"] = len(getattr(agent, "system", "") or "")
        stops = getattr(agent, "stop_tools", None) or {}
        decls = list(getattr(agent, "declarations", None) or []) + list(stops.values() if isinstance(stops, dict) else stops)
        out["sent_tools"] = len(decls)
        out["sent_tools_chars"] = sum(_decl_chars(d) for d in decls)
    if answer is not None:
        results = [r for r in (getattr(answer, "tool_results", None) or []) if isinstance(r, str)]
        out["sent_lookups"] = len(results)
        out["sent_lookup_chars"] = sum(len(r) for r in results)
    return out


def _incurred(agent, route, web=None) -> float | None:
    """What a turn that ended without an answer had already spent: the agent's
    completed model calls (incurred_usd), the worst case for a call it cut off
    (cut_off_usd), plus the router's and the web search's.
    Both agents price an unpriced model at the highest rates on file (charged_usd)."""
    spent = getattr(agent, "incurred_usd", None)
    cost = spent() if callable(spent) else 0.0
    # A model call cut off mid-flight (the timeout, a cancel) is charged its worst case,
    # never nothing (review 2026-11-14 M20; cut_off_usd). 0 when none was running.
    cut = getattr(agent, "cut_off_usd", None)
    if cost is not None and callable(cut):
        cost += cut()
    if cost is not None and route is not None:
        cost += route.cost_usd
    if cost is not None and web is not None:
        cost += web.spent_usd
    return cost


async def _settle_route(shadow, decided, allow):
    """The turn's route, logged once (no question text: questions are private).
    A shadow route is awaited here, after the turn: it has its own timeout."""
    r = decided
    if shadow is not None:
        try:
            r = await shadow
        except Exception as e:  # noqa: BLE001 - route() never raises; a shadow never fails a turn
            log.error("ask shadow route crashed: %s: %s", type(e).__name__, e)
            return None
    if r is not None:
        second = getattr(r, "second", None)
        log.info("ask route area=%s confidence=%.2f%s shadow=%s tools=%s elapsed_s=%.2f%s", r.area, r.confidence,
                 f" second={second}@{r.second_confidence:.2f}" if second else "",
                 shadow is not None, "all" if allow is None else len(allow), r.elapsed_s,
                 f" error={r.error}" if r.error else "")
    return r


def _is_openai(contents) -> bool:
    """An OpenRouter history (OpenAI message dicts), not google-genai Contents."""
    return bool(contents) and isinstance(contents[0], dict)


def called_tools(contents) -> set:
    """Every tool a model history called (a follow-up keeps them offered)."""
    if _is_openai(contents):
        return {(tc.get("function") or {}).get("name") for m in contents
                for tc in m.get("tool_calls") or []} - {None}
    return {p.function_call.name for c in contents or [] for p in c.parts or [] if p.function_call}


def dump_history(contents) -> list:
    """The model's contents as JSON, for the api to keep. Thought SIGNATURES stay
    (Gemini 3 needs them back); thought TEXT is dropped: the model's inner
    monologue is never stored, as it is never shown. (Prod does not ask for
    thought text; this holds if that ever changes.)"""
    if _is_openai(contents):
        return [dict(m) for m in contents]   # already scrubbed of reasoning text (openrouter_agent.scrub)
    out = []
    for c in contents:
        d = c.model_dump(mode="json", exclude_none=True)
        d["parts"] = [p for p in d.get("parts", []) if not (p.get("thought") and not p.get("thought_signature"))]
        out.append(d)
    return out


def load_history(data, provider: str = "gemini") -> list:
    """A stored history for `provider`'s agent. A history written by the OTHER
    provider (the service's ASK_PROVIDER changed between two turns) is dropped,
    never converted: the follow-up starts the model afresh, logged without content.
    The reader's transcript is the api's and is untouched. A google-genai Content
    dumps as {"role", "parts"} only; every OpenRouter turn has a message carrying
    "content" (or "tool_calls" / "tool_call_id"), a key a Content never has."""
    data = list(data or [])
    openai_shaped = any(isinstance(d, dict) and {"content", "tool_calls", "tool_call_id"} & set(d) for d in data)
    if provider == "openrouter":
        if data and not openai_shaped:
            log.warning("ask: stored history is Gemini's; continuing on openrouter without it")
            return []
        return [dict(d) for d in data]
    if openai_shaped:
        log.warning("ask: stored history is not Gemini's; continuing on gemini without it")
        return []
    return [gemini_agent.types.Content.model_validate(d) for d in data]


def _turn_starts(contents) -> list:
    """Where each turn of a model history starts: a user content carrying the question as
    text (tool replies are user contents too, but carry only function responses)."""
    contents = list(contents or [])
    if _is_openai(contents):
        # A tool reply is role "tool", so every user message is a question.
        return [i for i, m in enumerate(contents) if m.get("role") == "user"]
    return [i for i, c in enumerate(contents)
            if c.role == "user" and any(p.text and not p.function_response for p in (c.parts or []))]


def window(contents, turns: int = HISTORY_TURNS) -> list:
    """The last `turns` WHOLE turns of a model history. A turn's tool calls, tool replies and
    thought signatures stay together, so what is sent is always a valid conversation."""
    starts = _turn_starts(contents)
    if turns <= 0:
        return []
    return list(contents[starts[-turns]:]) if len(starts) > turns else list(contents)


def keep_result_turns() -> int | None:
    """S0c's setting: how many of the latest earlier turns keep their lookup results
    (ASK_KEEP_RESULT_TURNS; "off" keeps every one; anything unreadable is the default)."""
    raw = (os.environ.get("ASK_KEEP_RESULT_TURNS") or str(KEEP_RESULT_TURNS)).strip().lower()
    if raw in ("off", "all"):
        return None
    try:
        return max(0, int(raw))
    except ValueError:
        log.warning("ask: ASK_KEEP_RESULT_TURNS is not a number; keeping %d turns' results", KEEP_RESULT_TURNS)
        return KEEP_RESULT_TURNS


def _trimmed(name) -> str:
    return TRIMMED_RESULT.format(name=name or "the same tool")


def trim_results(contents, keep: int | None = KEEP_RESULT_TURNS) -> tuple[list, int]:
    """S0c: (the history with every lookup RESULT before its last `keep` turns replaced by
    TRIMMED_RESULT, how many were replaced). The calls stay (name and arguments), so the model
    can run one again; the questions, answers and thought signatures are untouched, and the
    history stays a valid conversation. Never changes `contents` in place."""
    contents = list(contents or [])
    starts = _turn_starts(contents)
    if keep is None or len(starts) <= keep:
        return contents, 0
    cut = starts[-keep] if keep > 0 else len(contents)
    out, n = [], 0
    if _is_openai(contents):
        names = {}
        for m in contents[:cut]:
            for tc in m.get("tool_calls") or [] if m.get("role") == "assistant" else []:
                names[tc.get("id")] = (tc.get("function") or {}).get("name")
        for i, m in enumerate(contents):
            if (i < cut and m.get("role") == "tool" and isinstance(m.get("content"), str)
                    and not m["content"].startswith(TRIM_MARK)):
                m = {**m, "content": _trimmed(names.get(m.get("tool_call_id")))}
                n += 1
            out.append(m)
        return out, n
    for i, c in enumerate(contents):
        if i < cut and any(p.function_response is not None for p in (c.parts or [])):
            parts = []
            for p in c.parts or []:
                fr = p.function_response
                if (fr is not None and isinstance(fr.response, dict) and isinstance(fr.response.get("result"), str)
                        and not fr.response["result"].startswith(TRIM_MARK)):
                    p = p.model_copy(update={"function_response": fr.model_copy(
                        update={"response": {"result": _trimmed(fr.name)}})})
                    n += 1
                parts.append(p)
            c = c.model_copy(update={"parts": parts})
        out.append(c)
    return out, n


def results_from_history(contents) -> list:
    """Every tool result in a stored conversation as EVIDENCE: what backs a follow-up's
    figures. They ride in the history already, so they are not stored twice.
    ⚠ Each reply less its call's own arguments quoted back, and a found-nothing or failed
    reply not at all (grounding.evidence_text, review 2026-11-20 M13): a follow-up must
    not ground on an echo the turn before could not."""
    if _is_openai(contents):
        args = {}
        for m in contents:
            for tc in m.get("tool_calls") or [] if m.get("role") == "assistant" else []:
                fn = tc.get("function") or {}
                args[tc.get("id")] = _call_args(fn.get("arguments"))
        return [grounding.evidence_text(m["content"], args.get(m.get("tool_call_id")))
                for m in contents if m.get("role") == "tool" and isinstance(m.get("content"), str)]
    out, pending = [], []
    for c in contents:
        for p in c.parts or []:
            if p.function_call is not None:
                pending.append((p.function_call.name, dict(p.function_call.args or {})))
            fr = p.function_response
            if fr is not None and isinstance(fr.response, dict) and isinstance(fr.response.get("result"), str):
                i = next((k for k, (n, _) in enumerate(pending) if n == fr.name), None)
                a = pending.pop(i)[1] if i is not None else None
                out.append(grounding.evidence_text(fr.response["result"], a))
    return out


def _call_args(raw) -> dict:
    """A stored OpenAI-style call's arguments (a JSON string), or {}."""
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def _error(code: str, message: str) -> dict:
    return {"type": "error", "code": code, "message": message}


def scoped_agent_factory(model: str, client=None, provider: str = "gemini", enabled=scope.ENABLED_AREAS,
                         public: bool = False, tools=None):
    """Agents in the chat's scope (scope.py): GeminiAgents sharing one Gemini client,
    or (provider="openrouter") OpenRouterAgents sharing the service's one OpenRouter
    client (openrouter_agent.shared_client; `client` overrides it, as in the tests). `enabled` picks the prompt and
    the out_of_scope tool (scope.system_for / out_of_scope_tool); pass the engine's own.
    public=True: the front-end chat (scope.public_tools / system_public, PUBLIC_LOOKUPS);
    its agents offer only that subset, whatever `allow` a caller passes.
    `tools`: offer exactly these instead of the enabled areas' (a measurement arm, run_eval.py
    --offer all; docs/ASK-TOOL-ROUTING-PLAN.md step 1). Never set by the service."""
    stop = scope.out_of_scope_tool(enabled)
    lookups = scope.PUBLIC_LOOKUPS if public else MAX_LOOKUPS

    def system():
        """The prompt as the turn starts: the full chat's ends with the MCP server's group guide,
        read with the map (scope.system_for), so it is built per turn, not when the service starts."""
        return scope.system_public(enabled) if public else scope.system_for(enabled)

    def every():
        """The enabled areas' tools, from the MCP server's groups as they stand when the turn
        starts (ChatEngine awaits scope.ensure_groups first), not when the service did."""
        if tools is not None:
            return frozenset(tools)
        return scope.public_tools(enabled) if public else scope.chat_tools(enabled)

    def offered(allow):
        if allow is None:
            return every()
        return frozenset(allow) & every() if public else allow

    if provider == "openrouter":
        import openrouter_agent
        # One client for every turn (openrouter_agent.shared_client), taken when the turn starts:
        # its connections stay open between questions, so a question skips the TLS handshake.
        return lambda allow=None: openrouter_agent.OpenRouterAgent(
            model=model, client=client if client is not None else openrouter_agent.shared_client(),
            allow=offered(allow), system=system(), stop_tools=[stop],
            max_tool_calls=lookups, tool_budget_s=LOOKUP_BUDGET_S)
    if provider != "gemini":
        raise ValueError(f"unknown provider {provider!r}")
    client = client or gemini_agent.genai.Client(api_key=gemini_agent.gemini_api_key())
    return lambda allow=None: gemini_agent.GeminiAgent(
        model=model, client=client, allow=offered(allow), system=system(), stop_tools=[stop],
        max_tool_calls=lookups, tool_budget_s=LOOKUP_BUDGET_S)


def scoped_router(client=None, model: str = routing.MODEL):
    """router.route bound to a Gemini client (the chat's own provider)."""
    client = client or gemini_agent.genai.Client(api_key=gemini_agent.gemini_api_key())
    return lambda question, earlier=(): routing.route(client, question, earlier, model=model)
