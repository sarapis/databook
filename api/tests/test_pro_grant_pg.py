"""The `pro` grant against a REAL Postgres: what the source scans in test_pro_grant.py
cannot prove. The api's GRANTS_SQL returns a live pro grant and drops an expired or
revoked one; the migration's constraints refuse a pro grant without its term and any
other role that carries one.

Runs only when ASK_TEST_PG_DSN names a throwaway database (it creates and drops its
own `grants` table), as test_ask_sql_pg.py:
    docker run -d --rm --name askpg -e POSTGRES_PASSWORD=x -p 127.0.0.1:55432:5432 postgres:17-alpine
    ASK_TEST_PG_DSN=postgresql://postgres:x@127.0.0.1:55432/postgres python3 -m pytest tests/test_pro_grant_pg.py
"""
import asyncio
import importlib.util
import os
import re
import sys

import pytest

asyncpg = pytest.importorskip("asyncpg")
DSN = os.environ.get("ASK_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
MIGRATION = os.path.join(ROOT, "app", "database", "migrations", "2026_10_20_000000_pro_grant.php")


def _uid():
    spec = importlib.util.spec_from_file_location(
        "useridentity_pro_pg", os.path.join(ROOT, "api", "modules", "useridentity.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


uid = _uid()

# The grants table as the accounts migrations of 2026-10-01..08 left it.
BEFORE = """
CREATE TABLE grants (id BIGSERIAL PRIMARY KEY, person_id BIGINT NOT NULL, role VARCHAR(20) NOT NULL,
    scope VARCHAR(100), granted_by BIGINT, granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at TIMESTAMPTZ, note TEXT,
    CONSTRAINT grants_role_check CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review', 'trusted')));
INSERT INTO grants (person_id, role) VALUES (1, 'admin'), (2, 'volunteer');
"""


def _up_statements():
    src = open(MIGRATION).read()
    up = src[src.index("function up"):src.index("function down")]
    return [re.sub(r"\s+", " ", body) for _, body in re.findall(r"statement\(\s*(['\"])(.*?)\1\)", up, re.S)]


def run(body):
    async def go():
        conn = await asyncpg.connect(DSN)
        try:
            await conn.execute("DROP TABLE IF EXISTS grants")
            await conn.execute(BEFORE)
            for stmt in _up_statements():
                await conn.execute(stmt)
            return await body(conn)
        finally:
            await conn.execute("DROP TABLE IF EXISTS grants")
            await conn.close()
    return asyncio.run(go())


async def _grants(conn, person_id):
    return [dict(r) for r in await conn.fetch(uid.GRANTS_SQL, person_id)]


def test_the_migration_applies_over_existing_rows():
    async def body(conn):
        assert len(_up_statements()) == 6
        assert [g["role"] for g in await _grants(conn, 1)] == ["admin"]
        assert (await _grants(conn, 1))[0]["expires_at"] is None
    run(body)


def test_an_expired_pro_grant_is_never_loaded_and_a_live_one_is():
    async def body(conn):
        await conn.execute("INSERT INTO grants (person_id, role, expires_at, source) VALUES "
                           "(3, 'pro', now() - interval '1 second', 'gift'), "
                           "(4, 'pro', now() + interval '1 year', 'complimentary'), "
                           "(5, 'pro', now() + interval '1 year', 'gift')")
        await conn.execute("UPDATE grants SET revoked_at = now() WHERE person_id = 5")
        assert await _grants(conn, 3) == []
        live = await _grants(conn, 4)
        assert [g["role"] for g in live] == ["pro"]
        assert await _grants(conn, 5) == []
        # And through Person: the expired one holds nothing, the live one holds pro.
        assert not uid.Person(3, "", "", await _grants(conn, 3)).may("pro")
        assert uid.Person(4, "", "", live).may("pro")
        assert not uid.Person(4, "", "", live).may("ai") and not uid.Person(4, "", "", live).may("reviewer", "program-names"), "Pro opens nothing else (D4)"
    run(body)


@pytest.mark.parametrize("values", [
    "(6, 'pro', NULL, 'gift')",                                    # no term
    "(6, 'pro', now() + interval '1 year', NULL)",                 # no source
    "(6, 'pro', now() + interval '1 year', 'stripe')",             # unknown source
    "(6, 'admin', now() + interval '1 year', NULL)",               # another role expiring
    "(6, 'volunteer', NULL, 'gift')",                              # another role with a source
    "(6, 'superuser', NULL, NULL)",                                # unknown role
])
def test_the_database_refuses_a_grant_of_the_wrong_shape(values):
    async def body(conn):
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(f"INSERT INTO grants (person_id, role, expires_at, source) VALUES {values}")
    run(body)
