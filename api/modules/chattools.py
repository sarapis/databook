"""The MCP tools and the chat's sections, as the Databook Maintenance site shows them
(docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P3). Pure rules; the router
(routers/mcp_catalog.py) serves them.

Two sources, neither typed twice:
- the TOOLS are the MCP server's own registry: every function in mcp_server.py
  decorated `@mcp.tool` (parsed, as modules/answersources does), so the list cannot
  drift from what the server serves; each tool's purpose is its docstring's first paragraph;
- the SECTIONS are api/seed/chat_sections.json; a live section's tools equal
  agent/scope.py's AREA_TOOLS (test_chat_tools.py), since the api image has no agent/.

⚠ No defect list is published (owner, 2026-10-13: fix the tools' defects, do not
publish the list). Nothing here reads or serves one; test_chat_tools.py holds that.
"""
from __future__ import annotations

import ast
import json
import os

try:
    from answersources import _is_tool
except ImportError:                                     # pragma: no cover
    from modules.answersources import _is_tool

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MCP_SOURCE = os.path.join(API, "mcp_server.py")
SECTIONS = os.path.join(API, "seed", "chat_sections.json")

STATES = ("live", "proposed", "out")
# Tools the chat offers that another server serves: the govoss.cat catalogue's.
EXTERNAL = "govoss.cat catalogue"

TOOL_FIELDS = ("name", "purpose", "sections")
SECTION_FIELDS = ("key", "name", "state", "order", "doc", "note", "tools")


def registry(source: str | None = None) -> list:
    """[{name, purpose}] for every `@mcp.tool` in mcp_server.py, in the file's order."""
    if source is None:
        with open(MCP_SOURCE, encoding="utf-8") as fh:
            source = fh.read()
    out = []
    for n in ast.parse(source).body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_tool(n):
            out.append({"name": n.name, "purpose": purpose(ast.get_docstring(n) or "")})
    return out


def purpose(doc: str) -> str:
    """A docstring's first paragraph on one line: many first sentences wrap across lines,
    and the first LINE alone cut them mid-phrase ("...on the latest Civil List, the title's")."""
    para = []
    for line in doc.strip().splitlines():
        if not line.strip():
            break
        para.append(line.strip())
    return " ".join(para)


def sections(path: str = SECTIONS) -> list:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["sections"]


def errors(secs: list) -> list:
    """What makes the sections file break its own rules (a test runs this)."""
    errs = []
    for s in secs:
        if s.get("state") not in STATES:
            errs.append(f"section {s.get('key')}: state {s.get('state')!r}")
        if s.get("state") != "live" and s.get("tools"):
            errs.append(f"section {s.get('key')}: only a live section lists tools")
    return errs


def tools_payload(tools: list, secs: list) -> dict:
    """Every tool the server serves, with the live sections that offer it to the chat."""
    offered = {}
    for s in secs:
        if s.get("state") == "live":
            for t in s.get("tools") or []:
                offered.setdefault(t, []).append(s["name"])
    rows = [{"name": t["name"], "purpose": t["purpose"], "sections": offered.get(t["name"], [])} for t in tools]
    return {"tools": rows, "offered": sum(1 for r in rows if r["sections"])}


def sections_payload(tools: list, secs: list) -> list:
    """The chat's sections in order (live, then proposed by order, then out); a live
    section lists its tools, each marked as the Databook server's or the catalogue's."""
    names = {t["name"] for t in tools}
    order = sorted(secs, key=lambda s: (STATES.index(s.get("state")) if s.get("state") in STATES else 9,
                                        s.get("order") or 0))
    out = []
    for s in order:
        row = {k: s.get(k) for k in SECTION_FIELDS}
        row["tools"] = [{"name": t, "server": "databook" if t in names else EXTERNAL}
                        for t in sorted(s.get("tools") or [])]
        out.append(row)
    return out
