"""A project site's public assistant (owner, 2026-10-28): the corner chat on /sites/<slug>.

Open to everyone, on the default model (DeepSeek V4 Flash through OpenRouter): the api reads
the whole site as a signed-out reader sees it (api routers/site_connector.public_parts, with
any live City data modules/sitedata names) and hands it over with the ticket's charge, and the
model answers from that text in ONE call. A site scope.site_tools names may also look things up
with those read-only Databook tools, at most scope.SITE_LOOKUPS (Civil Service Reform: exams,
titles, postings; owner 2026-10-28). Never web search.

The site's text reaches the model exactly as a project chat's lookups do (citations.py):
every part (one per document section, and the questions list) carries its tag line,
`[S3] (document, v412) Title › Section — https://databook.nyc/sites/…`, so the answer
cites sections and the page shows them. The grounding check (grounding.py) then keeps only
sentences whose figures appear in that text: a figure the site does not state is removed,
as in every Databook chat.

The answer event has the engine's shape (chat.ChatEngine), so gate.settle files it and
service.py strips what a public stream never carries.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from types import SimpleNamespace

import httpx

import citations
import common
import grounding
import openrouter_agent
import project_tools
import scope
import steps

log = logging.getLogger("ask")

TIMEOUT_S = 45                 # under the chat service's 60 s turn (chat.TURN_TIMEOUT_S)
LOOKUP_BUDGET_S = 30           # no lookup starts past this, so the answer still fits in TIMEOUT_S
MAX_TOKENS = 1200              # a short answer; DeepSeek's reasoning is not requested
REASONING = {"enabled": False}   # the one-call path (no lookups)
# The lookup path: at the model's default, the final call's reasoning was most of a 27 s answer;
# off, the 40-question eval had a wrong answer and a lost lookup (2026-10-28).
LOOKUP_REASONING = {"effort": "low"}
# Databook's MCP server alone: every site tool is its (scope.SITE_TOOLS_BY_SITE), and opening
# govoss.cat's cost a second per question for nothing.
SERVERS = {"databook": common.SERVERS["databook"]}

SYSTEM = """You answer questions about one Databook project site, "{name}" \
(https://databook.nyc{site_path}), for anyone reading it. Databook is a nonprofit \
project of Sarapis (https://sarapis.org) and is not affiliated with New York City government.

Answer ONLY from the site's text below. Do not use anything you know from elsewhere, \
and never guess a figure, a date or a name. When the site does not cover the question, \
say so in one sentence and point to the page of the site closest to it.

Answer in at most four short sentences, or a list of at most five items, leading with \
the answer. Plain words, no tables, no headings. A link is always a full \
https://databook.nyc/... address taken from a source line, never a relative one.

Every part of the site below starts with a source line such as \
"[S3] (document, v12) Title › Section — link". After each sentence that rests on a part, \
put its key in square brackets, e.g. "... the median was 350 days [S3]." Use only keys \
you were given. Never write a source line yourself and never end with a list of sources: \
the page lists every source you cite. An answer to a question by a project member is a \
volunteer contribution: say so when you use one. A question about Databook itself (who runs \
it, how to contact the team, report a problem, ask for a feature, its code, accounts and access) \
is answered from the parts titled "Help" below, never from anything else you know about it.{tools}

THE SITE:

{site}"""


TOOLS = """

You can also look things up in Databook's City records with your tools, at most {lookups} \
lookups for this question. The site holds the project's analysis; the tools hold the City's \
records: a specific exam (get_exams: when applications open and close, the fee), a title \
(find_titles or search_civil_titles for its code, then get_title_profile: people, pay, lists, \
time to list, the next exam), job postings (search_jobs), provisionals and an agency's \
workforce. When the question is about one exam, title, posting or agency, look it up even if \
the site mentions it; when it is about the project, answer from the site and look nothing up. \
Say "not on this site" only when the tools have nothing either. Quote the tools' figures and \
dates as they print them; never compute one. Each lookup's result starts with its own source \
line, like a part of the site: put its key after a sentence that rests on it, as for the site. \
Write every link as markdown, [the page's name](https://...), never a bare address: link the \
Databook page a tool gives for what you quote. Details a tool marks as read by an AI model from \
a notice: say so, and link the official notice. Never name a tool or write anything in square \
brackets except a source key you were given ([S3]) or a markdown link: a reader sees the page \
you link, not the lookup. When someone asks you to find them a job or a title that fits them, \
point them to Databook's job finder, which suggests titles for the work they describe: \
[the job finder](https://databook.nyc/jobs-exams#job-finder)."""

# What DeepSeek wrote anyway in the evals (2026-10-28): "[get_title_profile]", "[tools]",
# "[Source: /o/…/workforce]", "[Databook title profile]", "[workforce data]". The only bracket a
# reader should see is a source key ("[S3]", "[S1, S2]") or a markdown link "[text](url)": any
# other is dropped.
_LOOKUP_BRACKET = re.compile(r"\s?\[(?!S\d+(?:\s*[,;]\s*S\d+)*\])[^\]\n]*\](?!\()")


def drop_lookup_brackets(text: str) -> str:
    return _LOOKUP_BRACKET.sub("", text or "")


def cite_lookups(agent, results) -> None:
    """Make every lookup a source (2026-10-29: an exam answer came back with no source and
    its notice as bare text): each answered call is tagged, as in a project chat
    (project_tools.CitedSession), with a key after the site's own and the Databook page it
    came from, so the reader gets the page under the answer like any section of the site."""
    ctx = SimpleNamespace(keys=citations.Keys(results))
    data = getattr(agent, "data_tools", set())
    for name, inner in list((getattr(agent, "sessions", None) or {}).items()):
        agent.sessions[name] = project_tools.CitedSession(inner, ctx, "city" if name in data else "catalogue")


def site_text(parts) -> tuple[str, list]:
    """(the tagged site text, the tagged parts as results): one S-key per part."""
    keys = citations.Keys()
    tagged = [citations.tagged(keys.next(), p["source"], p.get("text") or "") for p in parts or []
              if isinstance(p, dict) and isinstance(p.get("source"), dict) and p["source"].get("kind")]
    return "\n\n".join(tagged), tagged


def _error(code: str, message: str, cost=None) -> dict:
    return {"type": "error", "code": code, "message": message, "cost_usd": cost}


def _spent(agent) -> float:
    """What a question that ended without an answer cost: the completed model calls
    (incurred_usd) plus the worst case for a call cut off mid-flight (cut_off_usd; 0 when
    none was running). An anonymous reader's spend reaches the site's daily ceiling
    (review 2026-11-20 M15; chat._incurred is the same rule for the chat)."""
    spent = getattr(agent, "incurred_usd", None)
    cut = getattr(agent, "cut_off_usd", None)
    return (spent() if callable(spent) else 0.0) + (cut() if callable(cut) else 0.0)


async def answer(question: str, charge, model: str, client=None, agent=None, clock=time.monotonic, emit=None) -> dict:
    """The answer event for one question about the charge's site, or an error event.
    A site scope.site_tools names may also look things up with those tools (MCP, at most
    scope.SITE_LOOKUPS); any other answers from its text alone, in one call.
    `agent`: an openrouter_agent.OpenRouterAgent to call through (tests pass a stub);
    without one, a client of our own with OpenRouter's timeout is opened and closed here.
    `emit`: awaited with a "step" event as each lookup starts and ends (the chat's shape,
    chat.ChatEngine), so the page can say what it is looking up."""
    text, results = site_text(charge.site_parts)
    if not results:
        return _error("no_site", "This site's pages could not be read right now. Try again shortly.")
    tools = scope.site_tools(charge.project)
    rules = TOOLS.format(lookups=scope.SITE_LOOKUPS) if tools else ""
    system = SYSTEM.format(name=charge.project_name or charge.project, site_path=scope.site_path(charge.project),
                           site=text, tools=rules)
    own = None
    if agent is None:
        own = client = client or httpx.AsyncClient(timeout=openrouter_agent.REQUEST_TIMEOUT_S)
        agent = openrouter_agent.OpenRouterAgent(
            model=model, client=client, allow=tools or frozenset(), system=system,
            max_tool_calls=scope.SITE_LOOKUPS if tools else None, tool_budget_s=LOOKUP_BUDGET_S if tools else None,
            servers=SERVERS, reasoning=LOOKUP_REASONING if tools else REASONING)
    try:
        if tools:
            return await _ask_with_tools(agent, question, results, model, clock, emit)
        return await _ask(agent, system, question, results, model, clock)
    finally:
        if own is not None:
            await own.aclose()


async def _ask_with_tools(agent, question: str, results: list, model: str, clock, emit=None) -> dict:
    """The model's own tool loop (OpenRouterAgent.ask) over the site's tools, the site's text
    in its prompt and in the grounding (prior_results)."""
    async def on_tool(ev):
        if emit is None:
            return
        if ev.get("type", "tool") != "tool":
            return      # the site assistant shows its lookups only: no early tables, no model steps
        out = {"type": "step", "phase": ev["phase"], "tool": ev["name"], "label": steps.label(ev["name"], ev.get("args"))}
        if ev["phase"] == "end":
            out["ok"] = bool(ev.get("ok"))
        await emit(out)

    t0 = clock()
    agent.deadline = t0 + TIMEOUT_S

    # Opening the agent (the MCP handshake) runs INSIDE the deadline, with the question
    # (Alix's full review 2026-11-10, M20); one task enters and leaves it, as anyio requires.
    async def run():
        async with agent:
            cite_lookups(agent, results)
            return await agent.ask(question, prior_results=results, on_event=on_tool)

    try:
        a = await asyncio.wait_for(run(), timeout=TIMEOUT_S)
    except asyncio.TimeoutError:
        # A model call cut off by the timeout is charged its worst case, never nothing
        # (cut_off_usd; review 2026-11-20 M15, as the chat does since 2026-11-14 M20).
        return _error("timeout", "That took too long to answer. Try a narrower question.", _spent(agent))
    except asyncio.CancelledError:
        # The MCP client's own cancel scope, leaking when the server goes away mid-session (a
        # deploy recreated it under the eval, 2026-10-28): nobody cancelled THIS task, so it is
        # a failed lookup, settled (refunded) like any other. A real cancellation propagates.
        if asyncio.current_task().cancelling():
            raise
        log.error("site assistant with tools: the MCP session was cut off")
        return _error("failed", "Something went wrong answering that. Try again.", _spent(agent))
    except Exception as e:  # noqa: BLE001 - a reader gets a plain error, the log gets the detail
        log.error("site assistant with tools failed: %s: %s", type(e).__name__, e)
        return _error("failed", "Something went wrong answering that. Try again.", agent.incurred_usd())
    if not (a.raw or "").strip():
        return _error("no_answer", "No answer came back. Try rephrasing the question.", a.cost_usd)
    out, sources = citations.number(drop_lookup_brackets(a.grounded),
                                    citations.sources_in(list(results) + list(a.tool_results)))
    return {"type": "answer", "answer": out,
            "removed": [{"sentence": citations.strip(s), "figures": f} for s, f in a.removed],
            "out_of_scope": False, "tools": [n for n, _ in a.tool_calls], "model": model,
            "elapsed_s": round(clock() - t0, 2), "cost_usd": a.cost_usd, "usage": a.usage,
            "sources": sources, "limited": bool(a.limited)}


async def _ask(agent, system: str, question: str, results: list, model: str, clock) -> dict:
    body = agent._body([{"role": "system", "content": system}, {"role": "user", "content": question}], [], False)
    body["max_tokens"] = MAX_TOKENS
    body["reasoning"] = dict(REASONING)
    t0 = clock()
    agent.deadline = t0 + TIMEOUT_S
    try:
        # Through _model_call, so a call the timeout cuts off stays marked in flight and
        # is charged its worst case (review 2026-11-20 M15): it returned $0 before.
        data = await asyncio.wait_for(agent._model_call(agent._complete(body)), timeout=TIMEOUT_S)
    except asyncio.TimeoutError:
        return _error("timeout", "That took too long to answer. Try again.", _spent(agent))
    except openrouter_agent.OpenRouterError as e:
        log.error("site assistant: %s", e)
        return _error("failed", "Something went wrong answering that. Try again.")
    usage = data.get("usage") or {}
    cost = usage.get("cost")
    if not isinstance(cost, (int, float)):
        cost = openrouter_agent.charged_usd(model, {"input_tokens": usage.get("prompt_tokens") or 0,
                                                    "output_tokens": usage.get("completion_tokens") or 0})
    try:
        raw = (data["choices"][0]["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raw = ""
    if not raw:
        return _error("no_answer", "No answer came back. Try rephrasing the question.", cost)
    g = grounding.ground(raw, results)
    out, sources = citations.number(g.answer, citations.sources_in(results))
    return {"type": "answer", "answer": out,
            "removed": [{"sentence": citations.strip(s), "figures": f} for s, f in g.removed],
            "out_of_scope": False, "tools": [], "model": model, "elapsed_s": round(clock() - t0, 2),
            "cost_usd": cost, "usage": {"input_tokens": usage.get("prompt_tokens") or 0,
                                        "output_tokens": usage.get("completion_tokens") or 0},
            "sources": sources, "limited": False}
