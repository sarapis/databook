"""One call to Databook's own MCP server from the api (B3, modules/mcpcall.py): the three
Streamable HTTP steps, a JSON or an SSE reply, the session closed, and every failure an
error, never data. A fake server on httpx's MockTransport; fictional data."""
import asyncio
import importlib.util
import json
import os

import httpx
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("mcpcall_t", os.path.join(ROOT, "modules", "mcpcall.py"))
mc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mc)

RESULT = {"content": [{"type": "text", "text": "Sample"}], "structuredContent": {"artifacts": []}, "isError": False}


def server(sse=False, result=RESULT, status=200):
    seen = []

    def handle(req: httpx.Request):
        body = json.loads(req.content) if req.content else None
        seen.append((req.method, req.headers.get("mcp-session-id"), body))
        if req.method == "DELETE":
            return httpx.Response(200)
        if body.get("method") == "initialize":
            return httpx.Response(200, headers={"mcp-session-id": "sess-1"},
                                  json={"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": mc.PROTOCOL}})
        if body.get("method") == "notifications/initialized":
            return httpx.Response(202)
        msg = {"jsonrpc": "2.0", "id": body["id"], "result": result}
        if sse:
            return httpx.Response(status, headers={"content-type": "text/event-stream"},
                                  text="event: message\ndata: " + json.dumps(msg) + "\n\n")
        return httpx.Response(status, json=msg)
    return handle, seen


def call(handler, **kw):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await mc.call_tool("get_spending", {"agency": "Dept A"}, client=c, url="http://mcp/mcp")
    return asyncio.run(go())


@pytest.mark.parametrize("sse", [False, True])
def test_a_tool_call_initializes_calls_and_closes_its_session(sse):
    handler, seen = server(sse=sse)
    assert call(handler) == RESULT
    assert [s[2]["method"] if s[2] else s[0] for s in seen] == ["initialize", "notifications/initialized", "tools/call", "DELETE"]
    assert all(s[1] == "sess-1" for s in seen[1:]), "every step after initialize carries the session"
    assert seen[2][2]["params"] == {"name": "get_spending", "arguments": {"agency": "Dept A"}}


def test_an_error_result_a_bad_status_or_no_server_is_an_error_never_data():
    with pytest.raises(mc.McpCallError):
        call(server(result={**RESULT, "isError": True})[0])
    with pytest.raises(mc.McpCallError):
        call(server(status=500)[0])

    def down(req):
        raise httpx.ConnectError("refused")
    with pytest.raises(mc.McpCallError):
        call(down)

    def rpc_error(req):
        body = json.loads(req.content) if req.content else {}
        if body.get("method") == "tools/call":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 2, "error": {"code": -32602, "message": "bad"}})
        return server()[0](req)
    with pytest.raises(mc.McpCallError):
        call(rpc_error)
