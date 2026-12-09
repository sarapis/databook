"""CI runs the tests that need a real Postgres, against Postgres 17.

WHY IT EXISTS (Alix's full review 2026-11-10, M22). test_ask_sql_pg.py (single-use
redeem, the cap under a race, settle-once), test_pro_grant_pg.py, test_site_tasks.py,
test_person_notices.py, test_assessment_units.py and test_project_sites.py each skip
unless a DSN names a throwaway database, and no workflow set one: 43 tests ran nowhere
but a laptop. The api job now starts a postgres:17-alpine service and sets the DSNs
with REQUIRE_PG=1, and under REQUIRE_PG this file FAILS when the database is missing
or unreachable, so the tests cannot fall back to skipping unnoticed.
"""
import asyncio
import os

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
CI = os.path.join(ROOT, ".github", "workflows", "ci.yml")
DSN_VARS = ("ASK_TEST_PG_DSN", "PROJECT_SITES_TEST_PG_DSN")
REQUIRED = os.environ.get("REQUIRE_PG") == "1"


def _api_job():
    with open(CI, encoding="utf-8") as fh:
        src = fh.read()
    start = src.index("\n  api-tests:")
    return src[start:src.index("\n  integration-smoke:", start)]


def test_the_api_job_starts_postgres_17_and_sets_the_dsns_with_require_pg():
    job = _api_job()
    assert "image: postgres:17" in job, "the api job must start a Postgres 17 service (prod's major)"
    for var in DSN_VARS + ("REQUIRE_PG",):
        assert f"{var}:" in job, f"the api job's pytest must set {var}, or the Postgres tests skip"


@pytest.mark.skipif(not REQUIRED, reason="REQUIRE_PG not set (CI sets it; locally the DSN tests may skip)")
@pytest.mark.parametrize("var", DSN_VARS)
def test_under_require_pg_the_database_is_there_and_is_postgres_17(var):
    asyncpg = pytest.importorskip("asyncpg")
    dsn = os.environ.get(var)
    assert dsn, f"REQUIRE_PG=1 but {var} is not set: the Postgres tests would skip"

    async def version():
        conn = await asyncpg.connect(dsn, timeout=10)
        try:
            return conn.get_server_version().major
        finally:
            await conn.close()

    assert asyncio.run(version()) == 17
