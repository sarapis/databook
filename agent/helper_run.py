"""One AI helper run (docs/AI-HELPERS-PLAN.md §3): the helper's prompt, its tools only, its lookup
cap, the default model. Chosen by the CHARGE (the api's redeem says mode `helper` and names it),
never by the request.

The model returns keys and one "why" line each, never a card: {"suggestions": [{"key", "why"}],
"note"}. Each why line and the note go through grounding.ground with the run's lookups (a figure no
lookup printed is removed, as in every Databook chat); the api then drops any key that is not a
real record and builds the cards (api/routers/helpers.py). A request outside the helper's purpose
gets the helper's fixed refusal, settled as out_of_scope.

The answer event has the chat's shape (gate.settle files it) plus `_helper`, which gate.settle
sends to the api and service.py never shows a reader.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time

import httpx

import common
import grounding
import helpers
import openrouter_agent
import steps

log = logging.getLogger("ask")

TIMEOUT_S = 45
LOOKUP_BUDGET_S = 30
REASONING = {"effort": "low"}
SERVERS = {"databook": common.SERVERS["databook"]}
EDUCATION = {
    "none": "No high school diploma", "high_school": "High school diploma or equivalent",
    "associate": "Associate degree or some college", "bachelor": "Bachelor's degree", "graduate": "Graduate degree",
}


def _error(code: str, message: str, cost=None) -> dict:
    return {"type": "error", "code": code, "message": message, "cost_usd": cost}


def system_prompt(h: helpers.Helper) -> str:
    return (h.prompt_text().replace("{lookups}", str(h.max_lookups))
            .replace("{max}", str(h.max_suggestions)))


def user_message(request: str, inputs: dict | None, prior: dict | None) -> str:
    """The request and the reader's details, as data the prompt names (never as instructions)."""
    lines = ["THE PERSON'S REQUEST:", request.strip()]
    inputs = inputs or {}
    details = []
    if isinstance(inputs.get("min_pay"), int):
        details.append(f"lowest yearly pay they would take: ${inputs['min_pay']:,}")
    if inputs.get("education") in EDUCATION:
        details.append(f"highest education: {EDUCATION[inputs['education']]}")
    if isinstance(inputs.get("exam_ok"), bool):
        details.append("open to taking a civil service exam: " + ("yes" if inputs["exam_ok"] else "no"))
    if details:
        lines += ["", "THEIR DETAILS:"] + [f"- {d}" for d in details]
    if prior:
        lines += ["", "THIS REFINES AN EARLIER SEARCH. Earlier requests, oldest first:"]
        lines += [f"- {r}" for r in prior.get("requests") or []]
        if prior.get("keys"):
            lines += ["Earlier suggestions (title codes): " + ", ".join(prior["keys"])]
    return "\n".join(lines)


_JSON = re.compile(r"\{.*\}", re.S)


def parse(raw: str) -> dict | None:
    """The model's JSON object, or None: the first {...} span that parses (models wrap it in a
    code fence or a sentence despite the prompt)."""
    text = (raw or "").strip()
    for candidate in (text, *(m.group(0) for m in _JSON.finditer(text))):
        try:
            v = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(v, dict):
            return v
    return None


def _spent(agent) -> float:
    spent = getattr(agent, "incurred_usd", None)
    cut = getattr(agent, "cut_off_usd", None)
    return (spent() if callable(spent) else 0.0) + (cut() if callable(cut) else 0.0)


def shape(h: helpers.Helper, data: dict | None, tool_results: list) -> tuple[list, str, list, bool]:
    """(suggestions, note, removed, off_purpose): at most max_suggestions, each key a short code
    string, each why line and the note grounded in the run's lookups."""
    if not isinstance(data, dict):
        return [], "", [], False
    if data.get("off_purpose") is True:
        return [], "", [], True
    out, removed, seen = [], [], set()
    for s in data.get("suggestions") or []:
        if not isinstance(s, dict):
            continue
        key = re.sub(r"[^0-9A-Za-z]", "", str(s.get("key") or ""))[:8].upper()
        if not key or key in seen:
            continue
        seen.add(key)
        why = " ".join(str(s.get("why") or "").split())[:400]
        if why:
            g = grounding.ground(why, tool_results)
            removed += [{"sentence": sent, "figures": f} for sent, f in g.removed]
            why = g.answer.strip()
        out.append({"key": key, "why": why})
        if len(out) >= h.max_suggestions:
            break
    note = " ".join(str(data.get("note") or "").split())[:1000]
    if note:
        g = grounding.ground(note, tool_results)
        removed += [{"sentence": sent, "figures": f} for sent, f in g.removed]
        note = g.answer.strip()
    return out, note, removed, False


async def run(request: str, charge, model: str, client=None, agent=None, clock=time.monotonic, emit=None) -> dict:
    """The answer event for one helper run, or an error event."""
    h = helpers.get(getattr(charge, "helper", None))
    if h is None:
        return _error("helper_off", "This is not available right now.")
    request = " ".join((request or "").split())
    if not request:
        return _error("empty", "Describe the work you are looking for.")
    if len(request) > helpers.REQUEST_CHARS:
        return _error("too_long", f"Keep it under {helpers.REQUEST_CHARS} characters.")
    own = None
    if agent is None:
        own = client = client or httpx.AsyncClient(timeout=openrouter_agent.REQUEST_TIMEOUT_S)
        agent = openrouter_agent.OpenRouterAgent(
            model=model, client=client, allow=frozenset(h.tools), system=system_prompt(h),
            max_tool_calls=h.max_lookups, tool_budget_s=LOOKUP_BUDGET_S, servers=SERVERS, reasoning=REASONING)

    async def on_tool(ev):
        if emit is None or ev.get("type", "tool") != "tool":
            return
        out = {"type": "step", "phase": ev["phase"], "tool": ev["name"], "label": steps.label(ev["name"], ev.get("args"))}
        if ev["phase"] == "end":
            out["ok"] = bool(ev.get("ok"))
        await emit(out)

    t0 = clock()
    agent.deadline = t0 + TIMEOUT_S

    async def go():
        async with agent:
            return await agent.ask(user_message(request, getattr(charge, "helper_input", None),
                                                getattr(charge, "helper_prior", None)), on_event=on_tool)

    try:
        a = await asyncio.wait_for(go(), timeout=TIMEOUT_S)
    except asyncio.TimeoutError:
        return _error("timeout", "That took too long. Try fewer words.", _spent(agent))
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
        log.error("helper %s: the MCP session was cut off", h.key)
        return _error("failed", "Something went wrong. Try again.", _spent(agent))
    except Exception as e:  # noqa: BLE001 - a reader gets a plain error, the log gets the detail
        log.error("helper %s failed: %s: %s", h.key, type(e).__name__, e)
        return _error("failed", "Something went wrong. Try again.", _spent(agent))
    finally:
        if own is not None:
            await own.aclose()
    data = parse(a.raw)
    suggestions, note, removed, off = shape(h, data, list(a.tool_results))
    base = {"type": "answer", "model": model, "elapsed_s": round(clock() - t0, 2), "cost_usd": a.cost_usd,
            "usage": a.usage, "tools": [n for n, _ in a.tool_calls], "sources": [], "limited": bool(a.limited)}
    if off:
        return {**base, "answer": h.refusal, "removed": [], "out_of_scope": True,
                "_helper": {"request": request, "suggestions": [], "note": h.refusal, "removed": [],
                            "prompt_sha": h.prompt_sha()}}
    if data is None:
        log.warning("helper %s: the model's reply was not JSON", h.key)
        note = "No suggestions came back. Try describing the work in other words."
    text = "\n".join([note] + [f"- {s['key']}: {s['why']}" for s in suggestions]).strip()
    return {**base, "answer": text or "(no suggestions)", "removed": removed, "out_of_scope": False,
            "_helper": {"request": request, "suggestions": suggestions, "note": note, "removed": removed,
                        "prompt_sha": h.prompt_sha()}}
