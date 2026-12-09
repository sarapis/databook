"""Who uses Databook's PUBLIC MCP server, and which tools they call (owner, 2026-12-07), for admins:

    GET /restricted/mcp-usage     coverage, calls by week, by client and by tool, and the tools no
                                  outside caller used in the window (/admin/mcp-usage)

Read from the two tables scripts/usage-rollup.sh writes every night from the mcp container's log
(it needs the docker socket, so it is a host script, not an api job):
  - mcp_usage_daily (day, tool, client, calls, sessions): one row per UTC day × tool × CLIENT CLASS
    (a closed vocabulary: self:audit, self:agent, self:api, bot:<name>, script:<name>, browser,
    other, unknown), never a raw User-Agent and never a tool's arguments;
  - usage_rollup_runs (day, …, partial): which days were recorded at all, and which from a
    truncated log. A day with no row is MISSING, not quiet: every figure is read against coverage.

OUTSIDE use is every client but `self:` (OWN): our daily tool audit, and Databook's own AI (the
chat, its evals, the site assistants: agent/common.py's User-Agent) and api. ⚠ Before the rollup
named Databook's own AI (2026-12-07) its calls were counted as "other"; `own_split_from` is the
first day that has them apart, and the page says so.

⚠ `sessions` is distinct sessions per (day, tool, client): summed over days or tools it counts a
session once per tool and per day, so it is shown per tool only, never as a total.

The figures are aggregate counts with no person in them, but they are an admin's view: every
response is no-store, off the edge-cached /oce/ prefix, behind the admin grant (person_gate).
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/restricted/mcp-usage", tags=["MCP usage (admin)"])
NO_STORE = {"Cache-Control": "no-store, private"}

DAYS = 30          # the window for clients and tools: complete days, yesterday back
WEEKS = 12         # weeks listed
OWN = "self:%"     # LIKE pattern for Databook's own callers
OWN_AI = ("self:agent", "self:api")   # named apart from 2026-12-07 (scripts/usage-rollup.sh SELF)

# What each client class means to a reader. A class not listed shows as itself.
CLIENT_LABELS = {
    "self:audit": "Databook's daily tool audit",
    "self:agent": "Databook's own AI: the chat, its evals and the site assistants",
    "self:api": "Databook's api (answer re-runs)",
    "bot:Claude-User": "Claude, fetching for a person",
    "browser": "Browser-shaped client (often a crawler)",
    "unknown": "No client named",
    "other": "Other client",
}

# $1 window days. Every day from yesterday back, with its run's state.
COVERAGE_SQL = """
SELECT s.day::text AS day,
       CASE WHEN r.day IS NULL THEN 'missing' WHEN r.partial THEN 'partial' ELSE 'ok' END AS status
  FROM generate_series(current_date - $1::int, current_date - 1, interval '1 day') AS s(day)
  LEFT JOIN usage_rollup_runs r ON r.day = s.day::date
 ORDER BY s.day
"""

# $1 weeks, $2 the own pattern. Monday-start weeks, newest first.
WEEKS_SQL = """
SELECT date_trunc('week', day)::date::text AS week,
       coalesce(sum(calls) FILTER (WHERE client NOT LIKE $2), 0)::int AS outside,
       coalesce(sum(calls) FILTER (WHERE client LIKE $2), 0)::int AS own,
       count(DISTINCT day)::int AS days
  FROM mcp_usage_daily
 WHERE day >= date_trunc('week', current_date)::date - 7 * ($1::int - 1)
 GROUP BY 1 ORDER BY 1 DESC
"""

# $1 window days.
CLIENTS_SQL = """
SELECT client, sum(calls)::int AS calls, count(DISTINCT tool)::int AS tools,
       count(DISTINCT day)::int AS days
  FROM mcp_usage_daily
 WHERE day >= current_date - $1::int AND day < current_date
 GROUP BY client ORDER BY calls DESC, client
"""

# $1 window days, $2 the own pattern. Outside callers only.
TOOLS_SQL = """
SELECT tool, sum(calls)::int AS calls, sum(sessions)::int AS sessions,
       count(DISTINCT day)::int AS days, max(day)::text AS last_day
  FROM mcp_usage_daily
 WHERE day >= current_date - $1::int AND day < current_date AND client NOT LIKE $2
 GROUP BY tool ORDER BY calls DESC, tool
"""

SPAN_SQL = """
SELECT min(day)::text AS first_day, max(day)::text AS last_day,
       min(day) FILTER (WHERE client = ANY($1::text[]))::text AS own_split_from
  FROM mcp_usage_daily
"""


async def _admin(request: Request):
    from routers.org_admin import person_gate
    _, person = await person_gate(request, "admin")
    return person


async def _conn():
    """A pooled connection (routers/project_sites' pool; close() returns it)."""
    from routers import project_sites as psr
    return await psr._conn()


async def recorded(conn) -> bool:
    """Both rollup tables exist: before the first nightly run there is nothing to read (not zero)."""
    return (await conn.fetchval("SELECT to_regclass('mcp_usage_daily') IS NOT NULL "
                                "AND to_regclass('usage_rollup_runs') IS NOT NULL"))


def coverage_of(rows) -> dict:
    days = [{"day": r["day"], "status": r["status"]} for r in rows]
    return {"days": len(days),
            "ok": sum(d["status"] == "ok" for d in days),
            "partial": [d["day"] for d in days if d["status"] == "partial"],
            "missing": [d["day"] for d in days if d["status"] == "missing"]}


async def outside_by_tool(conn, days: int = DAYS) -> dict | None:
    """{tool: {calls, sessions, days, last_day}} for outside callers over the window, with the
    window's coverage under "_coverage"; None before the rollup has ever run. The tools page
    (routers/ask_tools.py) shows this beside each tool."""
    if not await recorded(conn):
        return None
    per = {r["tool"]: {"calls": r["calls"], "sessions": r["sessions"], "days": r["days"],
                       "last_day": r["last_day"]} for r in await conn.fetch(TOOLS_SQL, days, OWN)}
    return {"tools": per, "coverage": coverage_of(await conn.fetch(COVERAGE_SQL, days)), "window_days": days}


async def summary(conn, tool_map: dict) -> dict:
    """The page's whole payload. `tool_map` is routers/ask_tools.tool_map() (the server's groups and
    titles), so a tool nobody outside called is listed too."""
    if not await recorded(conn):
        return {"recorded": False, "window_days": DAYS}
    span = await conn.fetchrow(SPAN_SQL, list(OWN_AI))
    weeks = [dict(r) for r in await conn.fetch(WEEKS_SQL, WEEKS, OWN)]
    clients = [{"client": r["client"], "label": CLIENT_LABELS.get(r["client"], r["client"]),
                "own": r["client"].startswith("self:"), "calls": r["calls"], "tools": r["tools"],
                "days": r["days"]} for r in await conn.fetch(CLIENTS_SQL, DAYS)]
    used = await outside_by_tool(conn, DAYS)
    group_of = {t: g for g, ts in tool_map["groups"].items() for t in ts}
    tools = [{"name": t, "title": tool_map["titles"].get(t, t), "group": group_of.get(t), **v}
             for t, v in used["tools"].items()]
    unused = [{"name": t, "title": tool_map["titles"].get(t, t), "group": g}
              for g, ts in tool_map["groups"].items() for t in ts if t not in used["tools"]]
    return {
        "recorded": True, "window_days": DAYS,
        "first_day": span["first_day"], "last_day": span["last_day"],
        "own_split_from": span["own_split_from"],
        "coverage": used["coverage"],
        "totals": {"outside": sum(c["calls"] for c in clients if not c["own"]),
                   "own": sum(c["calls"] for c in clients if c["own"])},
        "weeks": weeks, "clients": clients, "tools": tools, "unused": unused,
    }


@router.get("", summary="Admins: who calls the public MCP server, and which tools, by day from its log")
async def usage(request: Request):
    await _admin(request)
    from routers.ask_tools import tool_map
    import asyncpg
    from routers.usage import _no_grant
    conn = await _conn()
    try:
        try:
            body = await summary(conn, tool_map())
        except asyncpg.InsufficientPrivilegeError as exc:    # the GRANT not yet run: a 503, never a 500
            _no_grant(exc, ("mcp_usage_daily", "usage_rollup_runs"))
    finally:
        await conn.close()
    return JSONResponse(body, headers=NO_STORE)
