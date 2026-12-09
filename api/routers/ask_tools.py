"""Which Databook MCP tools Ask Databook may use (owner, 2026-12-05, #1617): "the ability to control
which MCPs are available to the Chat, but default to all of them being available".

    GET  /restricted/ask-tools               admins: every tool by group, with its routing line,
                                             whether it is switched off (who, when, why), whether
                                             it is held off for good, and its eval check
    POST /restricted/ask-tools/{tool}/off    admins: switch one off, with a reason
    POST /restricted/ask-tools/{tool}/on     admins: switch it back on
    GET  /ask/tools-off                      the chat service (X-Ask-Agent-Key): the names off now

EVERY tool is on unless an admin switched it off here (one row in `chat_tool_off`), except the
FLOOR, which no switch reaches: the tools that write (their annotations do not say readOnlyHint)
and those that name City employees beside their pay (mcp_server.NAMES_EMPLOYEES). The chat reads
the off list with the server's tool map every 5 minutes (agent/scope.py), so a switch needs no
deploy. A tool the MCP server adds is on the day it ships.

Beside it, OUTSIDE USE: each tool's calls from callers other than Databook itself over the last 30
complete days (routers/mcp_usage.py, the nightly rollup of the MCP log), so a tool nobody calls and
no eval measures stands out. Read against the window's coverage, which the response carries.

The eval check is a CHECK, not a gate: the newest eval run's questions that called each tool, and
how many of them it got right (modules/evalruns' verdict rules), or "unmeasured". Nothing waits
on it; a tool that does badly is switched off here.

The tool map (groups, floor) is read from mcp_server.py's source (the api image carries the whole
api/ directory; prod deploys api and mcp from one checkout), the routing lines from
modules/toolguide.py.

⚠ Private: the reasons are admins' notes. The table is REVOKEd from the open MCP's role
(modules/mcpprivate) and every response is no-store, off the edge-cached /oce/ prefix.
"""
from __future__ import annotations

import ast
import asyncio
import functools
import logging
import os
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from modules import mcpprivate
from modules.errfmt import exc_str
from routers import ask

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/restricted/ask-tools", tags=["Ask Databook (admin)"])
agent_router = APIRouter(prefix="/ask", tags=["Ask Databook"])

NO_STORE = {"Cache-Control": "no-store, private"}
API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MCP_SERVER = os.path.join(API_DIR, "mcp_server.py")
TOOL_GUIDE = os.path.join(API_DIR, "modules", "toolguide.py")
TOOL_NAME = r"^[a-z][a-z0-9_]{1,63}$"
WHY_CHARS = 500

DDL = """
CREATE TABLE IF NOT EXISTS chat_tool_off (
    tool    TEXT PRIMARY KEY,
    off_by  BIGINT NOT NULL,
    off_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    why     TEXT NOT NULL
);
"""
PRIVATE_TABLES = ("chat_tool_off",)
_ensured = False
_lock = asyncio.Lock()

# The newest eval run, and per tool its questions and verdicts in that run. A question counts for
# every tool it called (eval_results.tools: the names, in call order).
LATEST_RUN_SQL = """
SELECT id, label, run_on::text AS run_on, agent_model FROM eval_runs
 WHERE EXISTS (SELECT 1 FROM eval_results WHERE run_id = eval_runs.id)
 ORDER BY run_on DESC NULLS LAST, uploaded_at DESC, id DESC LIMIT 1
"""
PER_TOOL_SQL = """
SELECT t.tool, count(*) AS questions,
       count(*) FILTER (WHERE r.verdict = ANY($2::text[])) AS right_n,
       count(*) FILTER (WHERE r.verdict = ANY($3::text[])) AS failed_n
  FROM eval_results r
 CROSS JOIN LATERAL (SELECT DISTINCT jsonb_array_elements_text(r.tools) AS tool) t
 WHERE r.run_id = $1 AND jsonb_typeof(r.tools) = 'array'
 GROUP BY t.tool
"""
# modules/evalruns' one definition of what a verdict counts as (kept in step: test_ask_tools.py).
RIGHT = ("correct", "declined_correctly")
FAILED = ("wrong", "partial", "declined_wrongly")


@functools.lru_cache(maxsize=1)
def tool_map() -> dict:
    """{"groups": {group: [tool]}, "titles": {tool: title}, "floor": {tool: why}, "summaries",
    "use_when"} from the MCP server's source and modules/toolguide.py. Read once per process: both
    files change only with a deploy, which restarts the api."""
    with open(MCP_SERVER, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    consts = {}
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if getattr(t, "id", None) in ("TOOL_GROUPS", "TOOL_TITLES", "NAMES_EMPLOYEES",
                                              "READ_ONLY_ANNOTATIONS"):
                    consts[t.id] = ast.literal_eval(n.value)
    floor = {}
    for n in tree.body:
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for d in n.decorator_list:
            if not ast.unparse(d).startswith("mcp.tool"):
                continue
            ann = {}
            for kw in getattr(d, "keywords", []):
                if kw.arg == "annotations":
                    ann = (consts["READ_ONLY_ANNOTATIONS"] if ast.unparse(kw.value) == "READ_ONLY_ANNOTATIONS"
                           else ast.literal_eval(kw.value))
            if ann.get("readOnlyHint") is not True:
                floor[n.name] = "writes"
    for name in consts["NAMES_EMPLOYEES"]:
        floor.setdefault(name, "names City employees beside their pay")
    with open(TOOL_GUIDE, encoding="utf-8") as fh:
        guide = {t.id: ast.literal_eval(n.value) for n in ast.parse(fh.read()).body
                 if isinstance(n, ast.Assign) for t in n.targets}
    return {"groups": consts["TOOL_GROUPS"], "titles": consts["TOOL_TITLES"], "floor": floor,
            "summaries": guide["GROUP_SUMMARIES"], "use_when": guide["USE_WHEN"]}


def _known(tool: str) -> bool:
    return any(tool in ts for ts in tool_map()["groups"].values())


async def _conn():
    """A pooled connection (routers/project_sites' pool; close() returns it), with the table made
    sure of ONCE per process, serialized as ask_feedback's is: two first requests' DDL together
    could otherwise deadlock."""
    global _ensured
    from routers import project_sites as psr
    conn = await psr._conn()
    if not _ensured:
        try:
            async with _lock:
                if not _ensured:
                    async with conn.transaction():
                        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('chat_tool_off'))")
                        await conn.execute(DDL)
                        await mcpprivate.revoke(conn, PRIVATE_TABLES)
                    _ensured = True
        except BaseException:
            await conn.close()
            raise
    return conn


async def _admin(request: Request):
    from routers.org_admin import person_gate
    _, person = await person_gate(request, "admin")
    return person


async def _eval_check(conn) -> tuple[Optional[dict], dict]:
    """(the newest eval run, {tool: {questions, right, failed}}); (None, {}) with no run or tables."""
    if await conn.fetchval("SELECT to_regclass('eval_results')") is None:
        return None, {}
    run = await conn.fetchrow(LATEST_RUN_SQL)
    if run is None:
        return None, {}
    rows = await conn.fetch(PER_TOOL_SQL, run["id"], list(RIGHT), list(FAILED))
    per = {r["tool"]: {"questions": r["questions"], "right": r["right_n"], "failed": r["failed_n"]} for r in rows}
    return {"label": run["label"], "run_on": run["run_on"], "agent_model": run["agent_model"]}, per


@router.get("", summary="Admins: every MCP tool the chat may use, switched off or not, with its eval check")
async def tools(request: Request):
    await _admin(request)
    m = tool_map()
    conn = await _conn()
    try:
        off = {r["tool"]: r for r in await conn.fetch("SELECT tool, off_by, off_at, why FROM chat_tool_off")}
        try:
            run, per = await _eval_check(conn)
        except Exception as e:  # noqa: BLE001 - the switches stand without the check; the page says so
            logger.warning("ask tools: eval check unavailable: %s", exc_str(e))
            run, per = None, None
        try:
            from routers import mcp_usage
            outside = await mcp_usage.outside_by_tool(conn)
        except Exception as e:  # noqa: BLE001 - a usage column, never the switches; the page says so
            logger.warning("ask tools: MCP usage unavailable: %s", exc_str(e))
            outside = False
    finally:
        await conn.close()
    from routers.ask_usage import names
    who = await names([r["off_by"] for r in off.values()]) or {}
    groups = []
    for g, ts in m["groups"].items():
        rows = []
        for t in ts:
            o = off.get(t)
            rows.append({
                "name": t, "title": m["titles"].get(t, t), "use_when": m["use_when"].get(t),
                "floor": m["floor"].get(t),
                "off": None if o is None else {"by": o["off_by"], "by_name": who.get(o["off_by"]),
                                               "at": o["off_at"].isoformat(), "why": o["why"]},
                "eval": None if per is None else per.get(t),
                "outside": (outside["tools"].get(t) or {"calls": 0}) if outside else None,
            })
        groups.append({"name": g, "summary": m["summaries"].get(g), "tools": rows})
    # A row for a tool the server no longer has: listed so it can be switched back on (removed).
    gone = sorted(t for t in off if not _known(t))
    # Outside use (routers/mcp_usage.py): None before the nightly rollup has ever run, False when it
    # could not be read; else the window and its coverage, read against every count.
    usage = (outside if outside in (None, False)
             else {"window_days": outside["window_days"], "coverage": outside["coverage"]})
    return JSONResponse({"groups": groups, "eval_run": run, "eval_available": per is not None, "usage": usage,
                         "gone": [{"name": t, "why": off[t]["why"]} for t in gone]}, headers=NO_STORE)


class OffIn(BaseModel):
    why: str = Field(..., min_length=3, max_length=WHY_CHARS)


@router.post("/{tool}/off", summary="Admins: switch one tool off for the chat, with a reason")
async def switch_off(request: Request, body: OffIn, tool: str = Path(..., pattern=TOOL_NAME)):
    person = await _admin(request)
    m = tool_map()
    if not _known(tool):
        raise HTTPException(404, "no such tool on the MCP server")
    if tool in m["floor"]:
        raise HTTPException(409, f"{tool} is never offered to the chat ({m['floor'][tool]}): it has no switch")
    conn = await _conn()
    try:
        await conn.execute(
            "INSERT INTO chat_tool_off (tool, off_by, why) VALUES ($1, $2, $3) "
            "ON CONFLICT (tool) DO UPDATE SET off_by = EXCLUDED.off_by, off_at = now(), why = EXCLUDED.why",
            tool, person.id, body.why.strip())
    finally:
        await conn.close()
    logger.info("ask tools: %s switched OFF by person %s", tool, person.id)
    return JSONResponse({"tool": tool, "off": True}, headers=NO_STORE)


@router.post("/{tool}/on", summary="Admins: switch one tool back on for the chat")
async def switch_on(request: Request, tool: str = Path(..., pattern=TOOL_NAME)):
    person = await _admin(request)
    conn = await _conn()
    try:
        done = await conn.execute("DELETE FROM chat_tool_off WHERE tool = $1", tool)
    finally:
        await conn.close()
    logger.info("ask tools: %s switched ON by person %s (%s)", tool, person.id, done)
    return JSONResponse({"tool": tool, "off": False}, headers=NO_STORE)


@agent_router.get("/tools-off", summary="The tools an admin switched off (chat service only)")
async def tools_off(x_ask_agent_key: Optional[str] = Header(None)):
    ask._agent(x_ask_agent_key)
    conn = await _conn()
    try:
        rows = await conn.fetch("SELECT tool FROM chat_tool_off ORDER BY tool")
    finally:
        await conn.close()
    return JSONResponse({"off": [r["tool"] for r in rows]}, headers=NO_STORE)
