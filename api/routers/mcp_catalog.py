"""The MCP tools and the chat's sections, public (the Databook Maintenance site's MCP
tools and Chat sections pages; docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P3).

Read-only, no credential, edge-cacheable (/oce/). The tools are the server's own
registry, the sections a reviewed seed file: modules/chattools owns both. Nothing here
reads the database, and no defect list is served (owner, 2026-10-13).
"""
from __future__ import annotations

import functools
import os
import sys

from fastapi import APIRouter

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import chattools as ct
except ImportError:                                     # pragma: no cover
    from modules import chattools as ct

router = APIRouter(prefix="/oce/mcp", tags=["MCP tools and chat sections (public)"])


@functools.lru_cache(maxsize=1)
def _registry() -> tuple:
    # mcp_server.py is baked into the image: it changes only with a deploy.
    return tuple(ct.registry())


@router.get("/tools", summary="Every tool the Databook MCP server serves, and the chat sections offering it")
async def mcp_tools():
    out = ct.tools_payload(list(_registry()), ct.sections())
    out["tools"] = [{k: t[k] for k in ct.TOOL_FIELDS} for t in out["tools"]]
    return out


@router.get("/sections", summary="The chat's sections: live, proposed and out, each live one with its tools")
async def chat_sections():
    return {"sections": ct.sections_payload(list(_registry()), ct.sections())}
