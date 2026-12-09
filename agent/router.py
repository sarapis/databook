"""The Ask Databook router: one cheap call that decides which of the MCP server's tool
GROUPS a turn needs (up to two), so the turn offers only those groups' tools
(docs/ASK-TOOL-ROUTING-PLAN.md step 3; v1, one of three areas: docs/ASK-DATABOOK-PROCUREMENT-PLAN.md P0.2).

Owner, 2026-10-07: the router is a DECISION, not text. A typed choice of area
(`AREAS`) with a probability, from Gemini flash-lite with an enum schema at
temperature 0: the provider the chat already sends questions to, so it adds no
new processor of people's private questions.

⚠ The probability is the model's OWN estimate. Gemini flash-lite refuses token
log-probabilities ("Logprobs is not enabled for this model", 3.1 and 3.5,
probed 2026-10-07), so nothing here is calibrated by construction: the
threshold in scope.py was measured on `docs/eval/router-set.csv`
(`python3 agent/run_router_eval.py`), and a re-measure is due whenever the
model, the instruction or the areas change.

⚠ The router never refuses and never guesses. A low-confidence decision, an
out_of_scope one, or a failed call (timeout, bad JSON, no key) all give the
turn every tool (scope.tools_for), and the turn's own model still decides: it
answers, or calls out_of_scope. Only a CONFIDENT wrong route narrows a turn to
the wrong tools: what the threshold, measured on router-set.csv, keeps rare.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field

from google.genai import types

log = logging.getLogger("ask")

# Router v2 (docs/ASK-TOOL-ROUTING-PLAN.md step 3, 2026-12-05): the router picks the MCP
# server's TOOL GROUPS, up to two per question, from an instruction BUILT FROM the server's own
# group summaries (api/modules/toolguide.py, read with the map: scope.group_summaries()). A group
# added on the server is routable the day it ships; nothing here lists what a group holds.
# GROUPS is the order the server's map had when this was written; the live map decides
# (instruction()/schema() take the groups actually loaded). agent/tests/test_router.py pins it.
GROUPS = ("about", "organizations", "procurement", "technology", "jobs", "budget", "capital",
          "council", "notices", "places")
OUT = "out_of_scope"
AREAS = GROUPS + (OUT,)           # the labels a route may carry (v1's three areas map onto groups)
NONE = "none"                     # no second group
# Measured 2026-10-07 on docs/eval/router-set.csv: see run_router_eval.py's docstring.
MODEL = "gemini-3.1-flash-lite"
TIMEOUT_S = 6.0
EARLIER_QUESTIONS = 2   # a follow-up ("and before 2030?") is routed with the questions before it

# What the summaries alone leave ambiguous, measured on router-set.csv (v1's instruction carried
# these; each names a GROUP, never a tool list).
HINTS = {
    "technology": "Includes the vocabulary of Databook's Digital Services section: its section totals, the "
                  "Renewal Review queue and its flags (sole source or negotiated, renewal chain, vendor lock-in, "
                  "underused or shelfware, build-your-own), licensed products and publishers, IT vendors "
                  "(Microsoft, Salesforce, Oracle, IBM, Esri, Verizon...), City websites, call centres, data "
                  "purchases, the government open-source catalogue (govoss.cat), and how Databook's AI "
                  "classification works. A technology contract, or one contract named by its id (for example "
                  "CT1-002-20268802000), belongs here.",
    "procurement": "Any agency's contracts and vendors when the question is not specifically about technology, "
                   "Checkbook payments, M/WBE spending, City Record procurement notices and solicitations.",
    "jobs": "Includes what a title or City job pays, payroll and salary statistics, and how many people work at "
            "an agency or hold a title.",
    "organizations": "Who leads an agency, and what an agency is (a merged or renamed one included).",
    "notices": "Hearing and meeting dates, rule notices, and what an agency published lately.",
}

INSTRUCTION_HEAD = """You route questions for Ask Databook, a chat about New York City government data. \
Decide which subject group answers a question, from the groups below. Do not answer it."""

INSTRUCTION_TAIL = """out_of_scope: anything no group covers: NYCHA's own procurement (the New York City \
Housing Authority's contracts and vendors), and questions that are not about New York City government at all.

Give the group the question is MOST about, with your confidence. When it clearly needs a second group too \
(for example an agency's budget AND its biggest contracts), give that as second_group with its own \
confidence; otherwise second_group is "none". When a question could belong to two groups and you cannot \
tell which, choose one and lower your confidence. Earlier questions in the same conversation, when given, \
tell you what a short follow-up refers to.

confidence: your probability, from 0 to 1, that the group you chose is right."""


def instruction(summaries: dict | None = None) -> str:
    """The router's instruction: one line per MCP tool group, from the SERVER's summaries (the map
    scope.py loaded), plus HINTS where routing measured a confusion. `summaries` defaults to the
    loaded map's."""
    if summaries is None:
        import scope
        summaries = scope.group_summaries()
    lines = []
    for g in groups_of(summaries):
        text = summaries[g].removeprefix("Use this group for ").rstrip(".")
        lines.append(f"{g}: {text}." + (f" {HINTS[g]}" if g in HINTS else ""))
    return INSTRUCTION_HEAD + "\n\n" + "\n\n".join(lines) + "\n\n" + INSTRUCTION_TAIL


def groups_of(summaries: dict) -> tuple:
    """The groups a route may name: every group with a summary, in GROUPS order, new ones after."""
    known = [g for g in GROUPS if g in summaries]
    return tuple(known + sorted(g for g in summaries if g not in GROUPS))


def schema(groups=GROUPS) -> dict:
    labels = list(groups) + [OUT]
    return {
        "type": "OBJECT",
        "properties": {
            "group": {"type": "STRING", "enum": labels},
            "confidence": {"type": "NUMBER"},
            "second_group": {"type": "STRING", "enum": labels + [NONE]},
            "second_confidence": {"type": "NUMBER"},
        },
        "required": ["group", "confidence", "second_group", "second_confidence"],
        "propertyOrdering": ["group", "confidence", "second_group", "second_confidence"],
    }


SCHEMA = schema()

# USD per million tokens (input, output): gemini_agent.PRICES' flash-lite rows.
PRICES = {"gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3.5-flash-lite": (0.30, 2.50)}


@dataclass
class Route:
    area: str | None            # the group it is MOST about; None: the router failed (every tool is offered)
    confidence: float = 0.0
    model: str = MODEL
    elapsed_s: float = 0.0
    usage: dict = field(default_factory=lambda: {"input_tokens": 0, "output_tokens": 0})
    error: str | None = None
    second: str | None = None   # a second group the question also needs, or None
    second_confidence: float = 0.0

    @property
    def cost_usd(self) -> float:
        p = PRICES.get(self.model, (0.0, 0.0))
        return (self.usage["input_tokens"] * p[0] + self.usage["output_tokens"] * p[1]) / 1e6

    def as_dict(self) -> dict:
        return {"area": self.area, "confidence": self.confidence, "second": self.second,
                "second_confidence": self.second_confidence, "model": self.model,
                "elapsed_s": self.elapsed_s, "cost_usd": round(self.cost_usd, 8), "error": self.error}


def prompt(question: str, earlier=()) -> str:
    earlier = [q for q in earlier if q][-EARLIER_QUESTIONS:]
    if not earlier:
        return f"Question: {question}"
    lines = "\n".join(f"- {q}" for q in earlier)
    return f"Earlier questions in this conversation:\n{lines}\n\nQuestion: {question}"


def _prob(v) -> float:
    c = float(v)
    if c != c:  # NaN
        raise ValueError("confidence is NaN")
    return min(1.0, max(0.0, c))


def parse(text: str, groups=GROUPS) -> tuple[str, float, str | None, float]:
    """The model's JSON as (group, confidence, second group or None, its confidence); raises
    ValueError on anything else. A second group equal to the first, or out_of_scope, is dropped."""
    d = json.loads(text or "")
    labels = tuple(groups) + (OUT,)
    g = d.get("group")
    if g not in labels:
        raise ValueError(f"group {g!r} is not one of {labels}")
    c = _prob(d.get("confidence"))
    second, sc = d.get("second_group"), 0.0
    if second in (None, NONE, g, OUT) or g == OUT:
        second = None
    elif second not in labels:
        raise ValueError(f"second_group {second!r} is not one of {labels}")
    else:
        sc = _prob(d.get("second_confidence", 0.0))
    return g, c, second, sc


async def route(client, question: str, earlier=(), model: str = MODEL, timeout_s: float = TIMEOUT_S,
                clock=time.monotonic, summaries: dict | None = None) -> Route:
    """Decide the question's group(s). Never raises: a failure is a Route with area None."""
    t0 = clock()
    r = Route(area=None, model=model)
    try:
        if summaries is None:
            import scope
            summaries = scope.group_summaries()
        groups = groups_of(summaries)
        resp = await asyncio.wait_for(client.aio.models.generate_content(
            model=model, contents=prompt(question, earlier),
            config=types.GenerateContentConfig(
                system_instruction=instruction(summaries), response_mime_type="application/json",
                response_schema=schema(groups), temperature=0, max_output_tokens=96)),
            timeout=timeout_s)
        um = resp.usage_metadata
        if um is not None:
            r.usage = {"input_tokens": um.prompt_token_count or 0,
                       "output_tokens": (um.candidates_token_count or 0) + (um.thoughts_token_count or 0)}
        r.area, r.confidence, r.second, r.second_confidence = parse(resp.text, groups)
    except asyncio.TimeoutError:
        r.error = "timeout"
    except Exception as e:  # noqa: BLE001 - a failed route is a wider tool set, never a failed turn
        r.error = f"{type(e).__name__}: {str(e)[:120]}"
    r.elapsed_s = round(clock() - t0, 3)
    if r.error:
        log.warning("ask router failed (%s): the turn gets every tool", r.error)
    return r


def earlier_questions(contents) -> list[str]:
    """The questions asked before this turn, oldest first, from a model history
    (a user content carrying text, not a tool reply: chat.window's rule)."""
    out = []
    for c in contents or []:
        if isinstance(c, dict):     # an OpenRouter history (openrouter_agent): tool replies are role "tool"
            if c.get("role") == "user" and isinstance(c.get("content"), str) and c["content"]:
                out.append(c["content"])
            continue
        if c.role != "user":
            continue
        text = "".join(p.text for p in (c.parts or []) if p.text and not p.function_response)
        if text:
            out.append(text)
    return out


def __getattr__(name):
    if name == "INSTRUCTION":       # the instruction as the loaded map makes it (v1 had a constant)
        return instruction()
    raise AttributeError(f"module 'router' has no attribute {name!r}")
