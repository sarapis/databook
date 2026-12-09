"""The Ask chat's private tables (routers/ask.py PRIVATE_TABLES) are every table its DDL makes,
and the open MCP reads none of them, so _ensure can revoke them all from its role."""
import os
import re

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _src(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_every_table_the_chat_makes_is_revoked_from_the_mcp():
    ask = _src("routers", "ask.py")
    ddl = ask[ask.index('DDL = """'):ask.index('CONVERSATION_ID =')]
    made = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", ddl))
    listed = set(re.findall(r'"(\w+)"', re.search(r"PRIVATE_TABLES = \(([^)]*)\)", ask).group(1)))
    assert made and made == listed, (made, listed)
    assert "await PostgresModelAsync.execute(REVOKE_SQL)" in ask and "can still read" in ask


def test_the_mcp_reads_none_of_them():
    names = re.findall(r'"(\w+)"', re.search(r"PRIVATE_TABLES = \(([^)]*)\)", _src("routers", "ask.py")).group(1))
    for f in ("mcp_server.py",):
        src = _src(f)
        assert not [n for n in names if n in src], f
