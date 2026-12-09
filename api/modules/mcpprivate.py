"""Keep a private table away from the open MCP's read-only role, and prove it; or give it a public one.

Prod's default privileges give `databook_mcp` SELECT on every new table (seen 2026-11-22), so
every store people write to (ratings, replies, tasks, notices, follows, site rows) REVOKEs its
tables from that role when it creates them, then checks the REVOKE took: one that silently did
nothing would put that store one MCP query away. This is the one copy of that step (review
2026-11-23 Q1: twelve modules each carried their own).

    role_exists = await mcpprivate.revoke(conn, ("my_table", ...))

Returns whether the role exists (it does on prod; a local or CI database may not). Raises
RuntimeError if the role can still read a table afterwards. `skip_missing` passes over a table
that does not exist yet (a site table created by a later step). Dependency-free, so tests load
it for real (conftest).

The inverse, for a PUBLIC store an MCP tool reads (the City newsrooms' feed_item, 2026-12-08):
`grant` GRANTs SELECT and proves the role can read each table afterwards, because default privileges
cover only tables made by the role they were set for, and a tool whose table the role cannot read
answers "could not be read" to every question.

    role_exists = await mcpprivate.grant(conn, ("my_public_table", ...))
"""
from __future__ import annotations

MCP_ROLE = "databook_mcp"


async def revoke(conn, tables, *, role: str = MCP_ROLE, skip_missing: bool = False) -> bool:
    if not await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role):
        return False
    for t in tables:
        if skip_missing and await conn.fetchval("SELECT to_regclass($1)", t) is None:
            continue
        await conn.execute(f'REVOKE ALL ON {t} FROM "{role}"')
        if await conn.fetchval("SELECT has_table_privilege($1, $2, 'SELECT')", role, t):
            raise RuntimeError(f"{role} can still read {t}")
    return True


async def grant(conn, tables, *, role: str = MCP_ROLE) -> bool:
    if not await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role):
        return False
    for t in tables:
        await conn.execute(f'GRANT SELECT ON {t} TO "{role}"')
        if not await conn.fetchval("SELECT has_table_privilege($1, $2, 'SELECT')", role, t):
            raise RuntimeError(f"{role} still cannot read {t}")
    return True
