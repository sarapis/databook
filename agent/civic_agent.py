#!/usr/bin/env python3
"""The civic-AI agent: answers questions about how NYC buys technology.

Claude Sonnet 5.5, through the Anthropic SDK's tool runner, over two MCP servers:
  - Databook (https://api.databook.nyc/mcp): NYC procurement and the Digital
    Services analysis (technology contracts, renewal queue, product families,
    master agreements, the public web estate)
  - govoss.cat (https://mcp.govoss.cat): the government open-source catalogue,
    the source of truth for alternatives, licences and adopters

The loop runs HERE, not on a hosted service, so every tool result is in hand
for the grounding check (grounding.py): a sentence whose figures no tool
returned is removed before the answer is shown.

    python3 civic_agent.py "Which technology contracts at DCWP expire before 2030?"

Credentials: the SDK's usual resolution (ANTHROPIC_API_KEY, or a profile from
`ant auth login`); ~/.config/anthropic/api_key is read when neither is set.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack

import anthropic
from anthropic.lib.tools.mcp import async_mcp_tool
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from grounding import evidence_text, ground  # noqa: E402

# Owner, 2026-10-02: Sonnet for the agent. Effort `medium` is the recommended
# start for multi-step tool use on Sonnet 5.5 (its levels are recalibrated);
# raise it only if the eval shows headroom.
MODEL = "claude-sonnet-5-5"

from common import SERVERS, SYSTEM, UA, Answer, headers_for  # noqa: E402,F401  (re-exported)


def _api_key_fallback():
    """Use ~/.config/anthropic/api_key only when the SDK would find nothing else."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return None
    path = os.path.expanduser("~/.config/anthropic/api_key")
    if os.path.exists(path):
        key = open(path, encoding="utf-8").read().strip()
        return key or None
    return None


def _text(content) -> str:
    out = []
    for b in content or []:
        if getattr(b, "type", None) == "text":
            out.append(b.text)
        elif isinstance(b, dict) and b.get("type") == "text":
            out.append(b.get("text", ""))
    return "".join(out)


def _tool_results(tool_response) -> list:
    """(tool_use_id, text, ok) for every tool_result block in the runner's tool-response
    message; ok is False for a block the runner marked is_error."""
    out = []
    content = tool_response.get("content") if isinstance(tool_response, dict) else None
    for block in content or []:
        if isinstance(block, dict) and block.get("type") == "tool_result":
            inner = block.get("content")
            text = inner if isinstance(inner, str) else _text(inner)
            out.append((block.get("tool_use_id"), text, not block.get("is_error")))
    return out


def _tool_result_texts(tool_response) -> list:
    """The text of every tool_result block in the runner's tool-response message."""
    return [text for _, text, _ in _tool_results(tool_response)]


class CivicAgent:
    """Holds the two MCP sessions open; `ask()` runs one question."""

    def __init__(self, effort: str = "medium", max_iterations: int = 12):
        key = _api_key_fallback()
        self.client = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
        self.effort = effort
        self.max_iterations = max_iterations
        self._stack = AsyncExitStack()
        self.tools = []

    async def __aenter__(self):
        names = set()
        for server, url in SERVERS.items():
            read, write, _ = await self._stack.enter_async_context(
                streamablehttp_client(url, headers=headers_for(server), timeout=60))
            session = await self._stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            listed = await session.list_tools()
            for t in listed.tools:
                if t.name in names:
                    raise RuntimeError(f"tool name {t.name!r} is offered by two servers")
                names.add(t.name)
                self.tools.append(async_mcp_tool(t, session))
        return self

    async def __aexit__(self, *exc):
        await self._stack.aclose()

    async def ask(self, question: str) -> Answer:
        runner = self.client.beta.messages.tool_runner(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            tools=self.tools,
            messages=[{"role": "user", "content": question}],
            output_config={"effort": self.effort},
            # Server-side refusal fallback, routed by refusal category (the only
            # form Sonnet 5.5 accepts on the Claude API).
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            # The ~56 tool definitions are the stable prefix: cache them.
            cache_control={"type": "ephemeral"},
            max_iterations=self.max_iterations,
        )
        calls, results, last = [], [], None
        args_by_id, evidence = {}, []
        usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        async for message in runner:
            last = message
            for b in message.content:
                if getattr(b, "type", None) == "tool_use":
                    calls.append((b.name, b.input))
                    args_by_id[getattr(b, "id", None)] = b.input
            u = message.usage
            for k in usage:
                usage[k] += getattr(u, k, 0) or 0
            response = await runner.generate_tool_call_response()   # cached: tools run once
            if response is not None:
                for use_id, text, ok in _tool_results(response):
                    results.append(text)
                    # Each reply less its quoted echoes of the call's own arguments, paired
                    # by tool_use_id (review 2026-11-22: this path passed no arguments, so a
                    # quoted echo in a reply that did not open with "No " backed itself).
                    evidence.append(evidence_text(text, args_by_id.get(use_id), ok))
        raw = _text(last.content) if last else ""
        if last is not None and last.stop_reason == "refusal":
            raw = raw or "The model declined to answer this question."
        # A found-nothing reply, a failed call and a quoted echo of the arguments are not
        # evidence (evidence_text, review 2026-11-20 M13).
        g = ground(raw, evidence)
        return Answer(question=question, raw=raw, grounded=g.answer, removed=g.removed,
                      tool_calls=calls, tool_results=results,
                      stop_reason=last.stop_reason if last else None, usage=usage)


async def _main(q):
    async with CivicAgent() as agent:
        a = await agent.ask(q)
    print(a.grounded)
    print(f"\n-- {len(a.tool_calls)} tool call(s): " + ", ".join(n for n, _ in a.tool_calls))
    if a.removed:
        print("-- removed by the grounding check:")
        for s, bad in a.removed:
            print(f"   {bad}: {s}")
    print("-- usage: " + json.dumps(a.usage))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: civic_agent.py \"question\"")
    asyncio.run(_main(" ".join(sys.argv[1:])))
