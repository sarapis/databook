#!/usr/bin/env python3
"""
Databook MCP Remote Server - ASGI wrapper for Claude Online compatibility.

This script wraps the FastMCP instance in a Starlette application with
OAuth 2.1 discovery endpoints required by Claude Online (Web).

Usage:
    # Run with uvicorn
    uvicorn serve_mcp:app --host 0.0.0.0 --port 8082
    
    # Run directly
    python serve_mcp.py
"""

import secrets
import csv
import html
from urllib.parse import urlencode, urlsplit
import hashlib
import io
import os
import time
from contextlib import asynccontextmanager
from typing import Dict

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, HTMLResponse, Response
from starlette.routing import Mount, Route

from mcp_server import mcp, get_logs, clear_logs, set_session_id, query_one


# ============================================================================
# Personal MCP keys (owner, 2026-10-06; api/routers/mcp_keys.py)
# ============================================================================
# The MCP is OPEN: no key is needed, and a claude.ai connector cannot send one.
# A personal key (`Bearer dbk_...`, created in the Workspace) lifts the rate limit
# nginx applies per address. Here it is CHECKED: an unknown or revoked key is
# refused, never quietly served as anonymous (that would let anyone dodge the
# per-address limit with a made-up key). Any other bearer token (the stub OAuth
# below hands claude.ai one) is anonymous, as before.
KEY_PREFIX = "dbk_"
KEY_TTL_S, KEY_MISS_TTL_S = 60, 15
_key_cache: Dict[str, tuple] = {}     # sha256 -> (shown or None, expires)

KEY_REFUSED = ("This Databook key is not valid or was revoked. Create one in the Workspace "
               "(https://databook.nyc/my/ai-tools), or connect without a key.")


async def check_key(token: str):
    """(ok, shown): ok is None when the key could not be checked (database down)."""
    h = hashlib.sha256(token.encode()).hexdigest()
    hit = _key_cache.get(h)
    if hit and hit[1] > time.monotonic():
        return hit[0] is not None, hit[0]
    try:
        row = await query_one("SELECT shown FROM mcp_key WHERE key_hash = $1 AND revoked_at IS NULL", h)
    except Exception:    # noqa: BLE001 - a missing table or a down database: cannot vouch for the key
        return None, None
    shown = row["shown"] if row else None
    _key_cache[h] = (shown, time.monotonic() + (KEY_TTL_S if shown else KEY_MISS_TTL_S))
    if len(_key_cache) > 5000:
        _key_cache.clear()
    return shown is not None, shown


def _admin_ok(request: Request) -> bool:
    """The log endpoints need MCP_ADMIN_TOKEN (X-Admin-Token); unset = closed.
    They were open to anyone reaching the MCP port (2026-10-06: the api host's
    port-80 server block forwards /admin to this server)."""
    want = os.environ.get("MCP_ADMIN_TOKEN", "")
    got = request.headers.get("x-admin-token", "")
    return bool(want) and secrets.compare_digest(want, got)

# ============================================================================
# OAuth 2.1 Discovery Endpoints (Required for Claude Online)
# ============================================================================

# In-memory client registry for OAuth
registered_clients: Dict[str, dict] = {}


async def oauth_protected_resource(request: Request) -> JSONResponse:
    """RFC 9728: OAuth Protected Resource Metadata."""
    return JSONResponse({
        "resource": f"https://{request.headers.get('host', 'localhost')}/",
        "authorization_servers": [f"https://{request.headers.get('host', 'localhost')}/"],
        "bearer_methods_supported": ["header"]
    })


async def oauth_authorization_server(request: Request) -> JSONResponse:
    """RFC 8414: OAuth Authorization Server Metadata."""
    base_url = f"https://{request.headers.get('host', 'localhost')}"
    return JSONResponse({
        "issuer": base_url,
        "authorization_endpoint": f"{base_url}/authorize",
        "token_endpoint": f"{base_url}/token",
        "registration_endpoint": f"{base_url}/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "token_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"]
    })


async def oauth_register(request: Request) -> JSONResponse:
    """RFC 7591: Dynamic Client Registration."""
    try:
        data = await request.json()
    except:
        data = {}
    
    client_id = secrets.token_urlsafe(16)
    registered_clients[client_id] = {
        "client_name": data.get("client_name", "Unknown"),
        "redirect_uris": data.get("redirect_uris", [])
    }
    
    return JSONResponse({
        "client_id": client_id,
        "client_name": data.get("client_name", "Unknown"),
        "redirect_uris": data.get("redirect_uris", []),
        "grant_types": ["authorization_code"],
        "token_endpoint_auth_method": "none"
    })


async def oauth_authorize(request: Request) -> HTMLResponse:
    """Authorization endpoint - auto-approves for MCP servers."""
    redirect_uri = request.query_params.get("redirect_uri", "")
    state = request.query_params.get("state", "")
    code = secrets.token_urlsafe(32)

    # ⚠ Both values are the caller's: the redirect must be https (or http to this
    # machine's loopback, which native MCP clients listen on), the query is encoded, and
    # the page escapes it, never reflecting markup (review 2026-11-14 L9).
    if not _redirect_uri_ok(redirect_uri):
        return HTMLResponse("redirect_uri must be an https URL (or http on localhost).", status_code=400)
    target = redirect_uri + ("&" if "?" in redirect_uri else "?") + urlencode({"code": code, "state": state})
    return HTMLResponse(
        f'<html><head><meta http-equiv="refresh" content="0;url={html.escape(target, quote=True)}"></head></html>'
    )


def _redirect_uri_ok(uri: str) -> bool:
    try:
        u = urlsplit(uri)
    except ValueError:
        return False
    if not u.hostname or any(c in uri for c in "\r\n\t <>\"'`"):
        return False
    if u.scheme == "https":
        return True
    return u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")


async def oauth_token(request: Request) -> JSONResponse:
    """Token endpoint - returns a simple bearer token."""
    token = secrets.token_urlsafe(32)
    return JSONResponse({
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": 3600
    })


# ============================================================================
# Log Export Endpoints
# ============================================================================

async def get_logs_json(request: Request) -> JSONResponse:
    """Return all stored logs as JSON."""
    logs = get_logs()
    return JSONResponse({
        "count": len(logs),
        "logs": logs
    })


async def get_logs_csv(request: Request) -> Response:
    """Return all stored logs as CSV for Google Sheets import."""
    logs = get_logs()
    
    output = io.StringIO()
    if logs:
        fieldnames = ["timestamp", "session_id", "request_num", "tool_name", "args", "elapsed_ms", "row_count", "error", "result_preview"]
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for log in logs:
            writer.writerow(log)
    
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=mcp_logs.csv"}
    )


async def clear_logs_endpoint(request: Request) -> JSONResponse:
    """Clear all stored logs."""
    clear_logs()
    return JSONResponse({"status": "cleared"})


# ============================================================================
# Starlette Application
# ============================================================================

# Create admin routes handler
admin_routes = {
    "/admin/logs": ("GET", get_logs_json),
    "/admin/logs/csv": ("GET", get_logs_csv),
    "/admin/logs/clear": ("POST", clear_logs_endpoint),
}

oauth_routes = {
    "/.well-known/oauth-protected-resource": oauth_protected_resource,
    "/.well-known/oauth-authorization-server": oauth_authorization_server,
    "/register": oauth_register,
    "/authorize": oauth_authorize,
    "/token": oauth_token,
}


@asynccontextmanager
async def lifespan(app):
    """Manage MCP session lifecycle for Streamable HTTP."""
    async with mcp.session_manager.run():
        yield


# Get the MCP's streamable HTTP app
mcp_app = mcp.streamable_http_app()


async def combined_app(scope, receive, send):
    """Combined ASGI app that routes admin requests before MCP."""
    if scope["type"] == "lifespan":
        # Delegate lifespan to MCP app
        await mcp_app(scope, receive, send)
        return
    
    path = scope.get("path", "")
    method = scope.get("method", "GET")
    
    # The container healthcheck (docker-compose.yml): alive, and says nothing else.
    if path == "/health" and method == "GET":
        await JSONResponse({"ok": True})(scope, receive, send)
        return

    # Handle admin routes (token-gated; a 404, not a 401, so nothing is advertised)
    for route_path, (route_method, handler) in admin_routes.items():
        if path == route_path and method == route_method:
            request = Request(scope, receive, send)
            response = await handler(request) if _admin_ok(request) else JSONResponse({"detail": "Not Found"}, status_code=404)
            await response(scope, receive, send)
            return
    
    # Handle OAuth routes
    for route_path, handler in oauth_routes.items():
        if path == route_path:
            request = Request(scope, receive, send)
            response = await handler(request)
            await response(scope, receive, send)
            return
    
    # For MCP requests, extract session ID from headers
    if path.startswith("/mcp"):
        headers = dict(scope.get("headers", []))
        # MCP session ID is sent in the mcp-session-id header
        session_id = headers.get(b"mcp-session-id", b"").decode("utf-8")
        # ⚠ The User-Agent is carried so usage analytics can exclude our own
        # daily tool audit, which is otherwise indistinguishable from a real
        # session (sessions are opaque ids). Headers only — deliberately NOT
        # `initialize`'s clientInfo, which would mean buffering and replaying
        # this streaming transport's receive channel.
        user_agent = headers.get(b"user-agent", b"").decode("utf-8", "replace")
        auth = headers.get(b"authorization", b"").decode("utf-8", "replace")
        if auth[:7].lower() == "bearer " and auth[7:].startswith(KEY_PREFIX):
            ok, shown = await check_key(auth[7:].strip())
            if not ok:
                # No WWW-Authenticate: a client must not start an OAuth flow over this.
                msg = KEY_REFUSED if ok is False else "Databook keys cannot be checked right now. Try again shortly, or connect without a key."
                response = JSONResponse({"error": "invalid_key" if ok is False else "key_check_unavailable",
                                         "error_description": msg}, status_code=401 if ok is False else 503)
                await response(scope, receive, send)
                return
            user_agent = f"{user_agent} [key:{shown}]"
        if session_id:
            set_session_id(session_id, user_agent)
    
    # Fall through to MCP app for all other requests
    await mcp_app(scope, receive, send)


# Wrap with lifespan handler
app = Starlette(
    routes=[Mount("/", app=combined_app)],
    lifespan=lifespan
)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8082)
