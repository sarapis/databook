"""The Ask Databook chat service (container `databook-agent`, docs/ASK-DATABOOK-PLAN.md).

    POST /ask/run   {"question": "...", "conversation_id": null, "model": null}
                    → application/x-ndjson, one event per line (chat.py documents them)
    GET  /health    → {"ok": bool, ...}

Every question carries a one-time ticket in X-Ask-Ticket (gate.py): redeemed
with the api BEFORE any model call (person + today's quota), settled AFTER (the
answer filed as a private record whose id rides on the answer event, or the
question refunded). The container still publishes no port on prod, and nginx
has no route to it until PR 3 (api/tests/test_ask_agent_deploy.py).

TWO ENGINES side by side (owner, 2026-10-11; docs/ASK-DATABOOK-OPENROUTER-PLAN.md):
  "default"  ASK_PROVIDER/ASK_MODEL: DeepSeek V4 Flash through OpenRouter, for everyone;
  "gemini"   Gemini 3.8 Flash (ASK_GEMINI_MODEL), for people an admin granted it to.
The reader picks one when starting a conversation; it is fixed for the conversation.
⚠ The browser's choice is only a request: the api's redeem says which model the
turn runs on and which models the person may use, and a model outside that list is
refused here too (the question refunded), never run.

A PROJECT SITE'S ASSISTANT (owner, 2026-10-28): a public charge that carries `site_parts`
(the ticket named a site) is answered by site_answer.py from that site's text, on the default
model, with no engine: in one call, or, for a site in scope.site_tools, with those tools.

THE FRONT-END CHAT (docs/SITE-SHELL-AND-CHAT-PLAN.md §3 A1): a ticket the api issued
in PUBLIC mode (redeem says `"mode": "public"`) runs on a third engine, "public": the
default model with scope.public_tools, the short-answer prompt and PUBLIC_LOOKUPS, keeping
no conversation (remember=False). Its answer carries no conversation id and no tables.
The route is the same /ask/run: the chat keeps exactly one public route.

Fails closed: with no key for an engine's provider, or no api URL and agent key, the
service starts (so its health is visible) but refuses that engine's questions with
`not_configured` (none configured) or `model_unavailable` (that one not).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chat  # noqa: E402
import gate  # noqa: E402
import gemini_agent  # noqa: E402

import httpx  # noqa: E402
from fastapi import Header  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("ask")

# The DEFAULT engine: "openrouter" (openrouter_agent.py; ASK_MODEL an OpenRouter id) or
# "gemini" (ASK_MODEL a Gemini id: the rollback, one compose change).
DEFAULT_PROVIDER = "openrouter"
DEFAULT_OPENROUTER_MODEL = "deepseek/deepseek-v4-flash"
PROVIDER = os.environ.get("ASK_PROVIDER", DEFAULT_PROVIDER).strip().lower()
MODEL = os.environ.get("ASK_MODEL") or (DEFAULT_OPENROUTER_MODEL if PROVIDER == "openrouter"
                                        else gemini_agent.DEFAULT_MODEL)
# The GRANTED engine: Gemini, direct (google-genai), for people an admin granted it to.
GEMINI_MODEL = os.environ.get("ASK_GEMINI_MODEL", gemini_agent.DEFAULT_MODEL)
MAX_CONCURRENT = int(os.environ.get("ASK_MAX_CONCURRENT", "4"))   # 0.5 CPU; the models do the heavy work
# ⚠ A TURN IN FLIGHT AT SHUTDOWN IS STILL SETTLED (review 2026-11-20 L25). A turn runs in its
# own task, so a reader who closed the page leaves it running where uvicorn's shutdown does not
# wait for it, and the lifespan then closed the http client its settle posts through: the
# ticket stayed redeemed and unsettled (its question spent, its cost never counted). Shutdown
# now waits for every turn up to SHUTDOWN_DRAIN_S (a turn is capped at chat.TURN_TIMEOUT_S),
# then cancels what is left, whose cancel path settles it as failed with what it spent, for
# up to SHUTDOWN_SETTLE_S more, and only then closes the client. docker-compose.yml's
# stop_grace_period for `agent` must exceed the two together, or SIGKILL cuts them off.
SHUTDOWN_DRAIN_S = 70.0
SHUTDOWN_SETTLE_S = 10.0

# The model keys the api and the page use (api/routers/ask.py MODELS).
DEFAULT_KEY = "default"
GEMINI_KEY = "gemini"
MODEL_KEYS = (DEFAULT_KEY, GEMINI_KEY)
# The front-end chat's engine: chosen by the CHARGE's mode, never by the request.
PUBLIC_KEY = "public"
# What a public answer never carries: no follow-up, no tables (the api keeps nothing either).
PUBLIC_DROPPED = ("conversation_id", "turn", "artifacts")


class RunIn(BaseModel):
    question: str = Field(..., max_length=chat.MAX_QUESTION_CHARS)
    conversation_id: str | None = Field(None, max_length=64)
    # A NEW conversation's model; a follow-up continues on its conversation's own.
    model: Literal["default", "gemini"] | None = None


def _gemini_client():
    return gemini_agent.genai.Client(api_key=gemini_agent.gemini_api_key())


# The router (router.py) is OFF by default since 2026-10-12 (owner): measured on all 103
# questions with DeepSeek and ASK_SCOPE=procurement, offering every enabled tool (31) and
# letting the answering model choose was as good (100 right vs 99, 0 wrong both), 2.7 s
# faster at the median, 23% cheaper, and Google no longer reads every question.
# ⚠ It may come back: re-measure on vs off (run_eval.py --router on|off) whenever a new
# subject area adds tools; offering ALL 52 at once is what made it necessary (plan P0.2).
ROUTER_DEFAULT = "off"


def _router(client=None):
    """The router (router.py), when ASK_ROUTER=on: always on Gemini, and only with a Gemini
    key; without one the turn simply has no router (it changes nothing a reader sees)."""
    if os.environ.get("ASK_ROUTER", ROUTER_DEFAULT) != "on" or not gemini_agent.gemini_api_key():
        return None
    return chat.scoped_router(client or _gemini_client())


async def _topic_check(question: str, check):
    """topic.decide on the chat's own provider. On the Gemini rollback there is no check:
    a new topic (the cheaper mistake, topic.py)."""
    import topic
    if PROVIDER != "openrouter" or not isinstance(check, dict):
        return topic.Verdict(same=False, error="unavailable")
    return await topic.decide(question, check, MODEL)


def with_topic(final: dict, label: str, cost: float) -> dict:
    """The verdict into the ticket's timings (content-free), and the check's cost into the turn's."""
    out = {**final, "_timings": {**(final.get("_timings") or {}), "topic": label}}
    if cost and isinstance(out.get("cost_usd"), (int, float)):
        out["cost_usd"] = out["cost_usd"] + cost
    elif cost and out.get("cost_usd") is None and final.get("type") == "error":
        out["cost_usd"] = cost
    return out


def _gate_ok() -> bool:
    if not gate.configured():
        log.warning("no ASK_API_URL/ASK_AGENT_KEY: every question will be refused (not_configured)")
        return False
    if gate.gate_off():
        log.warning("ASK_GATE=off: no sign-in, no quota, nothing filed (laptop measurement only)")
    return True


def build_engine(client=None):
    """The DEFAULT engine, or None when its provider's key (or the gate) is not configured."""
    if PROVIDER not in chat.PROVIDERS:
        log.warning("unknown ASK_PROVIDER: the default model will be refused")
        return None
    if PROVIDER == "openrouter":
        return _openrouter_engine(client)
    if not gemini_agent.gemini_api_key():
        log.warning("no GEMINI_API_KEY: the default model will be refused")
        return None
    if not _gate_ok():
        return None
    client = client or _gemini_client()
    return chat.ChatEngine(chat.scoped_agent_factory(MODEL, client), model=MODEL, route=_router(client))


def _openrouter_engine(client=None):
    import openrouter_agent
    if not openrouter_agent.openrouter_api_key():
        log.warning("no OPENROUTER_API_KEY: the default model will be refused")
        return None
    if "/" not in MODEL or MODEL.endswith(":free"):
        log.warning("ASK_MODEL is not a paid OpenRouter model id: the default model will be refused")
        return None
    if not _gate_ok():
        return None
    return chat.ChatEngine(chat.scoped_agent_factory(MODEL, provider="openrouter"), model=MODEL,
                           route=_router(client), provider="openrouter")


def build_gemini_engine(client=None):
    """The GRANTED engine (Gemini 3.8 Flash, direct), or None without a Gemini key."""
    if not gemini_agent.gemini_api_key():
        log.warning("no GEMINI_API_KEY: Gemini will be refused to the people granted it")
        return None
    if not gate.configured():
        return None
    client = client or _gemini_client()
    return chat.ChatEngine(chat.scoped_agent_factory(GEMINI_MODEL, client), model=GEMINI_MODEL,
                           route=_router(client))


def build_public_engine(client=None):
    """The FRONT-END chat's engine: the default provider and model, the public scope,
    no router, nothing remembered. Built only beside a working default (build_engines)."""
    if PROVIDER == "openrouter":
        return chat.ChatEngine(chat.scoped_agent_factory(MODEL, provider="openrouter", public=True), model=MODEL,
                               provider="openrouter", remember=False)
    client = client or _gemini_client()
    return chat.ChatEngine(chat.scoped_agent_factory(MODEL, client, public=True), model=MODEL, remember=False)


def build_engines() -> dict:
    """{model key: engine} for every engine that is configured (possibly none)."""
    client = _gemini_client() if gemini_agent.gemini_api_key() else None
    default = build_engine(client)
    engines = {DEFAULT_KEY: default, GEMINI_KEY: build_gemini_engine(client),
               PUBLIC_KEY: None if default is None else build_public_engine(client)}
    return {k: e for k, e in engines.items() if e is not None}


def _as_engines(made) -> dict:
    """An engine factory may return the dict, one engine (the default) or None."""
    if made is None:
        return {}
    if isinstance(made, dict):
        return {k: e for k, e in made.items() if e is not None}
    return {DEFAULT_KEY: made}


MODEL_NOT_ALLOWED = "That model is not available to your account. Start a new conversation to use the default."
MODEL_UNAVAILABLE = "That model is not available right now. Start a new conversation to use the default."


async def _drain(turns: set) -> None:
    """At shutdown, before the http client closes: let every turn in flight finish and settle,
    then cancel the ones still running (their cancel path settles them), so no redeemed ticket
    is left unsettled by a restart (review 2026-11-20 L25)."""
    pending = {t for t in turns if not t.done()}
    if not pending:
        return
    log.warning("ask: shutting down with %d turn(s) in flight; waiting up to %.0fs", len(pending), SHUTDOWN_DRAIN_S)
    _, pending = await asyncio.wait(pending, timeout=SHUTDOWN_DRAIN_S)
    if not pending:
        return
    log.error("ask: %d turn(s) still running at shutdown; cancelling them (each is settled as failed)", len(pending))
    for t in pending:
        t.cancel()
    _, pending = await asyncio.wait(pending, timeout=SHUTDOWN_SETTLE_S)
    if pending:
        log.error("ask: %d turn(s) did not settle before shutdown: their tickets stay unsettled", len(pending))


ARTIFACT_REFUSALS = {
    "changed": "This artifact changed in another tab, so nothing was changed. Reload to see its newest version.",
    "gone": "This artifact is no longer here.",
    "not_rerunnable": "This table's lookup can't be run again.",
    "limit": "You have run 20 lookups again today, the most for one day. Try again tomorrow.",
}


def artifact_outcome(final: dict, settled: dict) -> dict:
    """The artifact chat's answer, after the api wrote (or refused) its version: the page
    is told which version to draw, and a refused change says so instead of claiming it."""
    if not final.get("_artifact_edit"):
        return final
    got = settled.get("artifact") if isinstance(settled.get("artifact"), dict) else {}
    if isinstance(got.get("version"), int):
        # The api's own words for what it wrote (a re-run's are only known there).
        words = f"{got['note']}." if isinstance(got.get("note"), str) and got["note"] else final["answer"]
        return {**final, "answer": words, "artifact_version": got["version"]}
    reason = got.get("refused")
    text = ARTIFACT_REFUSALS.get(reason) or (f"That change wasn't saved: {got['detail']}" if got.get("detail")
                                              else "That change couldn't be saved just now. Try again.")
    return {**final, "answer": text, "artifact_version": None}


def helper_outcome(final: dict, settled: dict, record_id, charge) -> dict:
    """A helper's last event: the cards the api built from real records (never the model's text),
    the run's id (to refine or rate it) and its note. Nothing a public stream does not carry."""
    cards = settled.get("cards") if isinstance(settled.get("cards"), list) else []
    helper = final.get("_helper") or {}
    note = settled.get("refusal") or helper.get("note") or ""
    if not cards and not settled.get("refusal") and not note:
        note = "Nothing fitted. Try describing the work in other words."
    return {"type": "cards", "helper": charge.helper, "run_id": settled.get("run_id"), "record_id": record_id,
            "cards": cards, "note": note, "out_of_scope": bool(final.get("out_of_scope")),
            "removed": len(final.get("removed") or []), "runs_left": charge.questions_left,
            "model": final.get("model"), "elapsed_s": final.get("elapsed_s")}


def _log_timings(charge, final: dict, settle_s: float) -> None:
    """One content-free line a turn: where its time went (chat._timings) and the settle's own
    wait, which cannot ride in the settle it measures. Numbers and tool names only."""
    t = final.get("_timings")
    if not isinstance(t, dict):
        return
    line = {**t, "settle_wait_ms": max(0, int(round(settle_s * 1000)))}
    log.info("ask timings charge=%s outcome=%s %s", charge.charge_id, final.get("type"),
             json.dumps(line, separators=(",", ":"), sort_keys=True))


def create_app(engine_factory=build_engines, http_factory=httpx.AsyncClient) -> FastAPI:
    state = {"engines": {}, "slots": asyncio.Semaphore(MAX_CONCURRENT), "http": None, "turns": set()}

    @asynccontextmanager
    async def lifespan(app):
        state["engines"] = _as_engines(engine_factory())
        try:
            # The MCP server's tool groups (scope.py), read now so the first question does not wait
            # for them. Never fatal: a turn reads them itself while none are loaded.
            await chat.scope.ensure_groups()
        except Exception as e:  # noqa: BLE001 - logged; the first turn tries again
            log.warning("MCP tool groups not read at start: %s: %s", type(e).__name__, e)
        try:
            async with http_factory() as http:
                state["http"] = http
                try:
                    yield
                finally:
                    # Turns in flight finish and settle while both clients are still open (review 2026-11-20 L25).
                    await _drain(state["turns"])
        finally:
            if "openrouter_agent" in sys.modules:
                # The one OpenRouter client every turn shared (openrouter_agent.shared_client).
                await sys.modules["openrouter_agent"].aclose_shared()

    app = FastAPI(title="Ask Databook", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health():
        engines = state["engines"]
        default = engines.get(DEFAULT_KEY)
        ok = default is not None
        return JSONResponse({"ok": ok, "model": default.model if ok else None,
                             "models": {k: e.model for k, e in engines.items()},
                             "conversations": sum(len(e.conversations) for e in engines.values())},
                            status_code=200 if ok else 503)

    @app.post("/ask/run")
    async def run(body: RunIn, x_ask_ticket: str | None = Header(None, alias="X-Ask-Ticket")):
        engines = state["engines"]
        queue: asyncio.Queue = asyncio.Queue()

        async def produce():
            try:
                # Refusals that cost nothing come BEFORE the ticket is redeemed, so
                # they never debit the person's quota.
                if not engines:
                    await queue.put(chat._error("not_configured", "Ask Databook is not switched on yet."))
                    return
                if body.model and body.conversation_id is None and body.model not in engines:
                    await queue.put(chat._error("model_unavailable", MODEL_UNAVAILABLE))
                    return
                if state["slots"].locked():
                    await queue.put(chat._error("busy", "Ask Databook is busy. Try again in a minute."))
                    return
                async with state["slots"]:
                    try:
                        charge = await gate.redeem(x_ask_ticket, state["http"], body.conversation_id,
                                                   model=body.model)
                    except gate.Refused as r:
                        await queue.put(chat._error(r.code, r.message))
                        return

                    # The api's choice, checked against the api's own list for this
                    # person: a model they may not use is never run, whatever was asked.
                    key = charge.model or body.model or DEFAULT_KEY
                    public = charge.mode == "public"
                    refusal = None
                    if public:
                        # The charge's mode picks the engine; the request cannot.
                        if key != DEFAULT_KEY:
                            refusal = chat._error("model_not_allowed", MODEL_NOT_ALLOWED)
                        elif PUBLIC_KEY not in engines:
                            refusal = chat._error("model_unavailable", MODEL_UNAVAILABLE)
                        key = PUBLIC_KEY
                    elif charge.models is not None and key not in charge.models:
                        refusal = chat._error("model_not_allowed", MODEL_NOT_ALLOWED)
                    elif key not in engines:
                        refusal = chat._error("model_unavailable", MODEL_UNAVAILABLE)
                    if refusal is not None:
                        log.warning("ask: refused model %s (charge %s)", key, charge.charge_id)
                        await gate.settle(charge, refusal, body.question, state["http"])   # refunded
                        await queue.put(refusal)
                        return
                    eng = engines[key]

                    async def emit(ev):
                        # The final event waits for the settle: it carries the record id.
                        if ev["type"] in ("answer", "error"):
                            return
                        await queue.put(ev)

                    owner = None if charge.person_id is None else f"person:{charge.person_id}"

                    async def emit_public(ev):
                        # A public stream never names the conversation the engine opened, and
                        # carries no tables (PUBLIC_DROPPED), early ones included.
                        if ev["type"] == "start":
                            ev = {"type": "start"}
                        if ev["type"] == "artifact":
                            return
                        await emit(ev)

                    try:
                        if charge.mode == "helper":
                            # An AI helper (docs/AI-HELPERS-PLAN.md): chosen by the CHARGE, its own
                            # prompt and tools; the api builds the cards at settle.
                            import helper_run
                            await emit_public({"type": "start"})
                            if PROVIDER != "openrouter":
                                final = chat._error("model_unavailable", MODEL_UNAVAILABLE)
                            else:
                                final = await helper_run.run(body.question, charge, MODEL, emit=emit_public)
                        elif public and charge.site_parts:
                            # A project site's assistant: the site's own text (and its tools, if scope.site_tools names it).
                            import site_answer
                            await emit_public({"type": "start"})
                            if PROVIDER != "openrouter":       # the Gemini rollback has no site assistant
                                final = chat._error("model_unavailable", MODEL_UNAVAILABLE)
                            else:
                                final = await site_answer.answer(body.question, charge, MODEL, emit=emit_public)
                        elif public:
                            final = await eng.turn(body.question, None, owner=None, emit=emit_public)
                        elif charge.artifact:
                            # The artifact chat (B2a): chosen by the CHARGE (the api's redeem named the
                            # person's own artifact), never by the request. Default model, no lookups.
                            if PROVIDER != "openrouter":
                                final = chat._error("model_unavailable", MODEL_UNAVAILABLE)
                            else:
                                import artifact_chat
                                final = await artifact_chat.turn(body.question, charge, MODEL, emit=emit)
                        else:
                            # A project chat reads its site through the api, as the charge's person.
                            project = None
                            if charge.project and charge.charge_id is not None:
                                import project_tools
                                project = project_tools.ProjectContext(
                                    charge.project, charge.project_name or charge.project, charge.charge_id,
                                    state["http"], charge.project_lookups)
                            # Web search, only when the api's charge says so (ask.py: admins, then Pro).
                            web = None
                            if charge.web_lookups:
                                import web_tools
                                if web_tools.available():
                                    web = web_tools.WebContext(state["http"], charge.web_lookups)
                                else:
                                    log.error("ask: a charge allows web search, but EXA_API_KEY is not set")
                            # The one-chat view (S0): the api picked the topic, never the browser; a
                            # topic idle over an hour is continued only if the cheap check says SAME.
                            cid, stored, topic_label, topic_cost = body.conversation_id, charge.conversation, None, 0.0
                            if charge.topic is not None:
                                cid = (charge.conversation or {}).get("id")
                                topic_label = charge.topic
                                if charge.topic == "check":
                                    verdict = await _topic_check(body.question, charge.topic_check)
                                    topic_label, topic_cost = verdict.label, verdict.cost_usd
                                    if not verdict.same:
                                        cid, stored = None, None
                                if cid is None:
                                    stored = None
                            final = await eng.turn(body.question, cid, owner=owner, emit=emit,
                                                   stored=stored, project=project, web=web)
                            if topic_label is not None:
                                final = with_topic(final, topic_label, topic_cost)
                    except asyncio.CancelledError as e:
                        # This request was cancelled (a shutdown): the ticket is still settled,
                        # costed with what the turn had spent (chat.py puts it on the error),
                        # then the cancel goes on. Shielded, so a second cancel cannot cut the
                        # settle off. It used to end unsettled (review 2026-11-14 M20).
                        final = {**chat._error("failed", "Something went wrong answering that. Try again."),
                                 "cost_usd": getattr(e, "cost_usd", None), "_timings": getattr(e, "timings", None)}
                        await asyncio.shield(gate.settle(charge, final, body.question, state["http"]))
                        raise
                    except Exception as e:  # noqa: BLE001 - a redeemed ticket is always settled (refunded here)
                        log.error("ask turn crashed: %s: %s", type(e).__name__, e)
                        final = chat._error("failed", "Something went wrong answering that. Try again.")
                    s0 = time.monotonic()
                    settled: dict = {}
                    record_id = await gate.settle(charge, final, body.question, state["http"], reply=settled)
                    if final.get("type") == "answer" and charge.artifact:
                        final = artifact_outcome(final, settled)
                    _log_timings(charge, final, time.monotonic() - s0)
                    if final["type"] == "answer" and charge.mode == "helper":
                        final = helper_outcome(final, settled, record_id, charge)
                    elif final["type"] == "answer":
                        final = {**final, "record_id": record_id, "questions_left": charge.questions_left,
                                 "model_key": DEFAULT_KEY if public else key}
                        if public:
                            final = {k: v for k, v in final.items() if k not in PUBLIC_DROPPED}
                    # `_` keys are for the api (the model's history): never sent to a reader.
                    await queue.put({k: v for k, v in final.items() if not k.startswith("_")})
            except Exception as e:  # noqa: BLE001 - the stream must always end with an event
                log.error("ask stream failed: %s: %s", type(e).__name__, e)
                await queue.put(chat._error("failed", "Something went wrong answering that. Try again."))
            finally:
                await queue.put(None)

        task = asyncio.create_task(produce())
        state["turns"].add(task)                    # shutdown waits for it (_drain)
        task.add_done_callback(state["turns"].discard)

        async def lines():
            while True:
                ev = await queue.get()
                if ev is None:
                    break
                yield json.dumps(ev, ensure_ascii=False) + "\n"
            await task

        return StreamingResponse(lines(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    return app


app = create_app()
