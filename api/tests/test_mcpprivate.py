"""The one REVOKE-from-the-open-MCP step (modules/mcpprivate.py, review 2026-11-23 Q1).
Fictional table names only."""
import asyncio
import glob
import importlib.util
import os

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("mcpprivate_t", os.path.join(API, "modules", "mcpprivate.py"))
mp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mp)


class Conn:
    def __init__(self, role=True, readable=(), missing=()):
        self.role, self.readable, self.missing, self.sql = role, set(readable), set(missing), []

    async def fetchval(self, sql, *args):
        if "pg_roles" in sql:
            return 1 if self.role else None
        if "to_regclass" in sql:
            return None if args[0] in self.missing else args[0]
        if "has_table_privilege" in sql:
            return args[1] in self.readable
        raise AssertionError(sql)

    async def execute(self, sql, *args):
        self.sql.append(sql)


def test_each_table_is_revoked_then_proved_and_a_revoke_that_did_nothing_fails_loudly():
    c = Conn()
    assert asyncio.run(mp.revoke(c, ("sample_a", "sample_b"))) is True
    assert c.sql == ['REVOKE ALL ON sample_a FROM "databook_mcp"', 'REVOKE ALL ON sample_b FROM "databook_mcp"']
    with pytest.raises(RuntimeError, match="can still read sample_b"):
        asyncio.run(mp.revoke(Conn(readable={"sample_b"}), ("sample_a", "sample_b")))


def test_no_role_touches_nothing_and_skip_missing_passes_over_a_table_not_made_yet():
    c = Conn(role=False)
    assert asyncio.run(mp.revoke(c, ("sample_a",))) is False and c.sql == []
    c = Conn(missing={"sample_b"})
    assert asyncio.run(mp.revoke(c, ("sample_a", "sample_b"), skip_missing=True)) is True
    assert c.sql == ['REVOKE ALL ON sample_a FROM "databook_mcp"']


def test_a_public_store_is_granted_then_proved_and_a_grant_that_did_nothing_fails_loudly():
    c = Conn(readable={"sample_a", "sample_b"})
    assert asyncio.run(mp.grant(c, ("sample_a", "sample_b"))) is True
    assert c.sql == ['GRANT SELECT ON sample_a TO "databook_mcp"', 'GRANT SELECT ON sample_b TO "databook_mcp"']
    with pytest.raises(RuntimeError, match="still cannot read sample_b"):
        asyncio.run(mp.grant(Conn(readable={"sample_a"}), ("sample_a", "sample_b")))
    c = Conn(role=False)
    assert asyncio.run(mp.grant(c, ("sample_a",))) is False and c.sql == []


def test_no_module_carries_its_own_copy_of_the_revoke_and_check():
    """A store that writes its own loop drifts (one forgot the check, one checked before the
    lock released); every module under modules/ and routers/ goes through mcpprivate.revoke.
    routers/ask.py is the exception: it runs on the sync PostgresModelAsync driver at startup,
    with one DO block and its own proof (STILL_READABLE_SQL)."""
    allowed = {os.path.join("modules", "mcpprivate.py"), os.path.join("routers", "ask.py")}
    offenders = []
    for path in glob.glob(os.path.join(API, "modules", "*.py")) + glob.glob(os.path.join(API, "routers", "*.py")):
        rel = os.path.relpath(path, API)
        if rel in allowed:
            continue
        src = open(path, encoding="utf-8").read()
        if "has_table_privilege" in src or "FROM \"{MCP_ROLE}\"" in src:
            offenders.append(rel)
    assert offenders == [], offenders
