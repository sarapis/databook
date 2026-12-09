"""One call to Databook's own MCP server from the api (design study 2026-11-21, step B3:
"Run again" re-runs a saved table's recorded lookup).

The api image carries no MCP client library (only the mcp image does), so this speaks the
Streamable HTTP transport's three steps itself, over httpx: `initialize` (the server answers
with an Mcp-Session-Id), `notifications/initialized`, then `tools/call`. A reply may come as
JSON or as one Server-Sent Event; both are read. The session is closed (DELETE) after.

⚠ Inside the Docker network only (http://mcp:8082/mcp): the tool is one the caller has
already checked (askartifacts.PUBLIC_DATA_TOOLS), and its result is checked again by
arttable before anything is kept. A failure raises McpCallError; it is never data.

Dependency-free apart from httpx, so tests load it by path with a fake transport.
"""
from __future__ import annotations

import json
import os

import httpx

URL = os.environ.get("DATABOOK_MCP_INTERNAL_URL", "http://mcp:8082/mcp")
TIMEOUT_S = 30.0
PROTOCOL = "2025-06-18"
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
           "User-Agent": "databook-api-rerun/1 (+https://databook.nyc)"}
MAX_BYTES = 2_000_000


class McpCallError(RuntimeError):
    """The call failed: unreachable, refused, malformed or an error result."""


def _message(resp: httpx.Response, want_id: int) -> dict:
    """The JSON-RPC response with id `want_id`, from a JSON body or an SSE stream."""
    if len(resp.content) > MAX_BYTES:
        raise McpCallError("reply too large")
    kind = resp.headers.get("content-type", "")
    bodies = []
    if "text/event-stream" in kind:
        data = []
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line.strip() and data:
                bodies.append("\n".join(data))
                data = []
        if data:
            bodies.append("\n".join(data))
    else:
        bodies.append(resp.text)
    for b in bodies:
        try:
            m = json.loads(b)
        except ValueError:
            continue
        for one in m if isinstance(m, list) else [m]:
            if isinstance(one, dict) and one.get("id") == want_id:
                if "error" in one:
                    raise McpCallError(f"error {str((one['error'] or {}).get('code'))[:20]}")
                return one.get("result") or {}
    raise McpCallError("no reply")


async def call_tool(tool: str, args: dict, client: httpx.AsyncClient | None = None, url: str = URL) -> dict:
    """The tool's result ({"content": [...], "structuredContent": {...}, "isError": bool}).
    Raises McpCallError on any failure, an error result included."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=TIMEOUT_S)
    session = None
    try:
        r = await client.post(url, headers=HEADERS, json={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL, "capabilities": {},
                       "clientInfo": {"name": "databook-api-rerun", "version": "1"}}})
        if r.status_code != 200:
            raise McpCallError(f"initialize {r.status_code}")
        _message(r, 1)
        session = r.headers.get("mcp-session-id")
        h = {**HEADERS, **({"Mcp-Session-Id": session} if session else {}), "Mcp-Protocol-Version": PROTOCOL}
        await client.post(url, headers=h, json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        r = await client.post(url, headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                    "params": {"name": tool, "arguments": args}})
        if r.status_code != 200:
            raise McpCallError(f"tools/call {r.status_code}")
        result = _message(r, 2)
        if result.get("isError"):
            raise McpCallError("the tool reported an error")
        return result
    except httpx.HTTPError as e:
        raise McpCallError(type(e).__name__) from None
    finally:
        if session:
            try:
                await client.delete(url, headers={**HEADERS, "Mcp-Session-Id": session})
            except httpx.HTTPError:
                pass
        if own:
            await client.aclose()
