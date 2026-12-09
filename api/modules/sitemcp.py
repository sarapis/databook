"""The MCP protocol for a project site's connector (decision 47; siteconnect.py): JSON-RPC
2.0 over Streamable HTTP, STATELESS, answering every POST with one JSON body (the
transport allows JSON instead of an event stream). No session, no server-sent events, no
GET stream: the tools are request and answer, so nothing needs them.

The tools themselves are passed in (`Tool`), so this module knows nothing of sites,
people or databases, and the protocol is tested without any of them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "databook-project-site", "version": "1.0.0"}

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602


class ToolError(Exception):
    """A tool's refusal in words, returned to the model as an error RESULT (isError), not
    a protocol error: the model reads it and can change course."""


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    run: Callable[[dict], Awaitable[str]]
    read_only: bool = True
    annotations: dict = field(default_factory=dict)
    # A read a project chat can cite (SITE-SHELL-AND-CHAT-PLAN §8 F2): args -> [{"source", "text"}],
    # whose texts joined are exactly what `run` returns. The protocol never reads it.
    parts: Callable[[dict], Awaitable[list]] | None = None

    def listing(self) -> dict:
        return {"name": self.name, "description": self.description, "inputSchema": self.input_schema,
                "annotations": {"readOnlyHint": self.read_only, "openWorldHint": False, **self.annotations}}


def _error(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _result(id_, result):
    return {"jsonrpc": "2.0", "id": id_, "result": result}


async def handle(message: Any, tools: list, instructions: str) -> dict | None:
    """One JSON-RPC message -> its response, or None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, INVALID_REQUEST, "not a JSON-RPC 2.0 request")
    method, id_ = message["method"], message.get("id")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if "id" not in message:                     # a notification (notifications/initialized, cancelled, ...)
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        return _result(id_, {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                             "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": SERVER_INFO, "instructions": instructions})
    if method == "ping":
        return _result(id_, {})
    if method == "tools/list":
        return _result(id_, {"tools": [t.listing() for t in tools]})
    if method == "tools/call":
        tool = next((t for t in tools if t.name == params.get("name")), None)
        if tool is None:
            return _error(id_, INVALID_PARAMS, f"no tool {params.get('name')!r}")
        args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            text = await tool.run(args)
        except ToolError as e:
            return _result(id_, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        return _result(id_, {"content": [{"type": "text", "text": text}], "isError": False})
    return _error(id_, METHOD_NOT_FOUND, f"method {method!r} is not supported")


async def handle_body(body: Any, tools: list, instructions: str):
    """A POST body (one message or a batch) -> (status, json or None)."""
    if isinstance(body, list):
        if not body:
            return 200, _error(None, INVALID_REQUEST, "empty batch")
        out = [r for r in [await handle(m, tools, instructions) for m in body] if r is not None]
        return (200, out) if out else (202, None)
    r = await handle(body, tools, instructions)
    return (200, r) if r is not None else (202, None)
