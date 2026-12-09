"""Same-day reference answers for test questions whose answer changes daily.

A row's `live_reference` names one Databook MCP tool call (`tool {json args}`), or
several separated by ` ; ` when one call cannot carry the answer (Q05: one queue count
per year, 2026 to 2029);
run_eval calls it at judging time and gives the judge its output as the same-day
reference, which overrides any figure recorded in `expected_answer` (Q01's
soonest-expiring contract went stale the day after it was written, 2026-10-04).
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import SERVERS, headers_for  # noqa: E402


def parse(spec: str):
    """'get_renewal_queue {"limit": 1}' -> ('get_renewal_queue', {'limit': 1})."""
    name, _, args = (spec or "").strip().partition(" ")
    if not name:
        raise ValueError("empty live_reference")
    return name, (json.loads(args) if args.strip() else {})


SEP = " ; "
BUDGET = 3000   # what the judge is shown (run_eval.judge): several calls share it equally


def specs(spec: str) -> list:
    """One call, or several separated by ` ; `."""
    return [p.strip() for p in (spec or "").split(SEP) if p.strip()]


async def fetch(spec: str) -> str:
    """The tools' text output, called on the Databook MCP server now. With several calls,
    each is headed by its spec and cut to an equal share of the judge's budget, so the
    last call's figures are never truncated away."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client
    calls = [parse(p) for p in specs(spec)]
    if not calls:
        raise ValueError("empty live_reference")
    async with streamablehttp_client(SERVERS["databook"], headers=headers_for("databook"), timeout=60) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            outs = []
            for name, args in calls:
                res = await session.call_tool(name, args)
                outs.append((name, args, "".join(getattr(c, "text", "") for c in res.content or [])))
    if len(outs) == 1:
        return outs[0][2]
    share = BUDGET // len(outs) - 80
    return "\n".join(f"## {name} {json.dumps(args)}\n{text[:share]}" for name, args, text in outs)
