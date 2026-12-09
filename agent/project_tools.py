"""A project chat's reads of its project site (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F).

The four read-only tools of the project's connector (api routers/site_connector.py
CHAT_TOOLS), offered to the model beside the MCP tools for ONE turn. Each call goes to
the api's /ask/project-tool with the turn's charge: the api runs it as the charge's own
person on the charge's own project, so the chat service never names either, and a site
the person cannot read answers as missing.

attach(agent, ctx) adds them to an entered GeminiAgent / OpenRouterAgent (both dispatch
by `sessions[name].call_tool`), widens the prompt with scope.project_rules and sets the
project chat's lookup budget.

Citations (§8 F2, citations.py): in a project chat EVERY lookup is a source. A project read
comes back from the api in parts (a document by section), each tagged with its own key; a
Databook or govoss.cat lookup is wrapped (CitedSession) and tagged as one source. The keys
continue the conversation's own numbering (ctx.keys, from its earlier lookups).
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from types import SimpleNamespace

import httpx
from google.genai import types

import artifacts
import citations
from common import call_key
import scope
import steps

log = logging.getLogger("ask")

# ⚠ The names are the connector's (CHAT_TOOLS): api/tests/test_project_chats.py pins both lists.
DECLARATIONS = [
    types.FunctionDeclaration(
        name="about_this_site",
        description="This chat's project site: what it is, its documents (with their slugs) and how many "
                    "questions are open. Read it first.",
        parameters_json_schema={"type": "object", "properties": {}}),
    types.FunctionDeclaration(
        name="read_document",
        description="One of the project's documents in full (markdown), with its questions in place.",
        parameters_json_schema={"type": "object", "properties": {
            "slug": {"type": "string", "description": "From about_this_site"}}, "required": ["slug"]}),
    types.FunctionDeclaration(
        name="list_questions",
        description="The project's questions: number, open or resolved, who each waits on, how many answers.",
        parameters_json_schema={"type": "object", "properties": {
            "open_only": {"type": "boolean", "default": True}}}),
    types.FunctionDeclaration(
        name="read_question",
        description="One of the project's questions in full, with its answers (members' answers are "
                    "volunteer contributions: say so when you use one).",
        parameters_json_schema={"type": "object", "properties": {"number": {"type": "integer"}},
                                "required": ["number"]}),
]
NAMES = tuple(d.name for d in DECLARATIONS)


@dataclass
class ProjectContext:
    slug: str
    name: str
    charge_id: int
    http: httpx.AsyncClient
    lookups: int | None = None
    keys: citations.Keys = field(default_factory=citations.Keys)


class ProjectSession:
    """Looks like an MCP ClientSession to the agents: call_tool(name, args) -> a result
    with .content [text] and .isError."""

    def __init__(self, ctx: ProjectContext):
        self.ctx = ctx

    async def call_tool(self, name: str, args: dict):
        url = os.environ["ASK_API_URL"].rstrip("/") + "/ask/project-tool"
        try:
            r = await self.ctx.http.post(url, json={"charge_id": self.ctx.charge_id, "name": name, "args": args or {}},
                                         headers={"X-Ask-Agent-Key": os.environ["ASK_AGENT_KEY"]}, timeout=20)
            body = r.json() if r.status_code == 200 else {"error": f"the project site did not answer ({r.status_code})"}
        except (httpx.HTTPError, ValueError) as e:
            log.error("ask: project-tool unreachable: %s", type(e).__name__)
            body = {"error": "the project site could not be read just now"}
        if "text" not in body:
            return _text_result(str(body.get("error", "no answer")), error=True)
        parts = [p for p in body.get("parts") or [] if isinstance(p, dict) and isinstance(p.get("source"), dict)
                 and p["source"].get("kind") in citations.KINDS and isinstance(p.get("text"), str)]
        if not parts:
            return _text_result(str(body["text"]))
        # One key per read; a read in several parts (a document's sections) numbers each.
        key = self.ctx.keys.next()
        keyed = [(key if len(parts) == 1 else f"{key}.{i}", p) for i, p in enumerate(parts, 1)]
        return _text_result("\n".join(citations.tagged(k, p["source"], p["text"]) for k, p in keyed))


def _text_result(text: str, error: bool = False, structured=None):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], isError=error,
                           structuredContent=structured)


class CitedSession:
    """A Databook (or govoss.cat) MCP session in a project chat: each answered call is one
    source, its tag naming what was looked up (steps.label) and the Databook page it came
    from: its data table's, else the one its text names (citations.page_link). The call
    itself, its error and its tables are passed through untouched. A project site's public
    assistant wraps its lookups the same way (site_answer.py); `ctx` needs only `.keys`."""

    def __init__(self, inner, ctx: ProjectContext, kind: str):
        self.inner, self.ctx, self.kind = inner, ctx, kind

    async def call_tool(self, name: str, args: dict):
        result = await self.inner.call_tool(name, args)
        if getattr(result, "isError", False):
            return result
        text = "".join(c.text for c in (result.content or []) if getattr(c, "type", None) == "text")
        tables = artifacts.from_result(result, name) if self.kind == "city" else []
        link = next((t["source_url"] for t in tables if t.get("source_url")), None) or citations.page_link(text)
        source = {"kind": self.kind, "title": steps.label(name, args).rstrip("…"), "link": link}
        return _text_result(citations.tagged(self.ctx.keys.next(), source, text),
                            structured=getattr(result, "structuredContent", None))


def attach(agent, ctx: ProjectContext, prior_results=()) -> None:
    """Offer the project's tools to an entered agent for this turn, tell it the reading
    order, give it the project chat's budget, and make every lookup a citable source
    (keys after those in `prior_results`, the conversation's earlier lookups)."""
    clash = set(NAMES) & set(agent.sessions)
    if clash:
        raise RuntimeError(f"project tool name(s) also offered by a server: {', '.join(sorted(clash))}")
    ctx.keys = citations.Keys(prior_results)
    # The site's overview is read once per chat (W0): a later turn that asks for it again is
    # answered "already read" by the agent (common.REPEATED), free, and the prompt says so.
    site_read = any(re.search(r"(?m)^\[S\d{1,4}\] \(site[,)]", r) for r in prior_results if isinstance(r, str))
    if site_read:
        agent.done_calls = set(getattr(agent, "done_calls", ()) or ()) | {call_key("about_this_site", {})}
    data_tools = getattr(agent, "data_tools", set())
    for name, inner in list(agent.sessions.items()):
        agent.sessions[name] = CitedSession(inner, ctx, "city" if name in data_tools else "catalogue")
    session = ProjectSession(ctx)
    for d in DECLARATIONS:
        agent.sessions[d.name] = session
        agent.declarations.append(d)
    agent.system = agent.system + scope.project_rules(ctx.name, ctx.slug, site_read=site_read)
    if ctx.lookups:
        agent.max_tool_calls = ctx.lookups
