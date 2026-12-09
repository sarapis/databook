"""Retention (review 2026-11-14 L12, owner): site versions keep the newest 50 per site
(never a live, published, cited or commented one); revisions are kept forever; an open
/oauth/register client never used is deleted 30 days on. Daily, from the follows digest;
the dry run touches nothing (modules/retention.py)."""
import asyncio
import datetime as dt
import importlib.util
import json
import os
import sys

import pytest

API = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PG_DSN = os.environ.get("PROJECT_SITES_TEST_PG_DSN")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ps = _load("projectsites", "modules/projectsites.py")
sx = _load("siteconnect", "modules/siteconnect.py")


@pytest.fixture
def rt(monkeypatch):
    # retention imports projectsites/siteconnect by name: the real ones, not the suite's stub package.
    monkeypatch.setitem(sys.modules, "projectsites", ps)
    monkeypatch.setitem(sys.modules, "siteconnect", sx)
    return _load("retention_t", "modules/retention.py")


def test_the_rulings_are_the_constants():
    r = _load("retention_c", "modules/retention.py")
    assert r.SITE_VERSIONS_KEPT == 50 and r.UNUSED_CLIENT_DAYS == 30


def test_issuing_a_code_records_the_clients_first_use():
    src = open(os.path.join(API, "modules", "siteconnect.py")).read()
    issue = src[src.index("async def issue_code"):src.index("def _tokens")]
    assert "SET used_at = now()" in issue
    assert sx.USED_AT_DDL in sx.DDL


def test_revisions_are_never_touched():
    src = open(os.path.join(API, "modules", "retention.py")).read()
    sql = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith(("#", "-")))
    assert "project_site_revision" not in sql.split('"""', 2)[2], "revisions are kept forever"


def test_the_daily_digest_runs_it_and_a_failure_never_stops_the_digest(monkeypatch):
    src = open(os.path.join(API, "routers", "follows.py")).read()
    due = src[src.index("async def due("):src.index("class SentIn")]
    assert 'if mode == "digest":\n            await _daily_retention(conn)' in due
    from routers import follows

    async def boom(conn, apply=False):
        assert apply is True
        raise RuntimeError("db gone")
    monkeypatch.setattr(follows.retention, "run", boom)
    asyncio.run(follows._daily_retention(object()))          # logged, not raised


@pytest.mark.skipif(not PG_DSN, reason="PROJECT_SITES_TEST_PG_DSN not set (needs a throwaway Postgres)")
def test_retention_against_postgres(rt):
    asyncpg = pytest.importorskip("asyncpg")
    tables = ("preview_link, site_connector_grant, site_connector_code, site_connector_client, project_site_comment, "
              "answer_record, project_site_publication, project_site_live, project_site_version")

    async def run():
        c = await asyncpg.connect(PG_DSN)
        try:
            await c.execute(f"DROP TABLE IF EXISTS {tables}")
            await c.execute(ps.DDL)
            await c.execute("CREATE TABLE answer_record (id bigserial PRIMARY KEY, evidence jsonb NOT NULL)")
            await c.execute("CREATE TABLE project_site_comment (id bigserial PRIMARY KEY, version_id bigint)")
            # The connector's tables as they stood before used_at: a dry run must not add it.
            await c.execute(sx.DDL.replace(sx.USED_AT_DDL, ""))
            for i in range(1, 61):                                  # site a: versions 1..60
                await c.execute("INSERT INTO project_site_version (project, git_commit, sha256, manifest, fragments, sources) "
                                "VALUES ('a', 'c0ffee1', $1, '{}', '{}', '{}')", f"{i:064d}")
            for i in range(61, 64):                                 # site b: three, none old
                await c.execute("INSERT INTO project_site_version (project, git_commit, sha256, manifest, fragments, sources) "
                                "VALUES ('b', 'c0ffee1', $1, '{}', '{}', '{}')", f"{i:064d}")
            # Among a's ten oldest: 5 live, 3 published, 2 cited by an answer, 4 commented on.
            await c.execute("INSERT INTO project_site_live (project, version_id) VALUES ('a', 5)")
            await c.execute("INSERT INTO project_site_publication (project, version_id) VALUES ('a', 3)")
            await c.execute("INSERT INTO answer_record (evidence) VALUES ($1::jsonb)", json.dumps(
                [{"kind": "tables"}, {"kind": "project-version", "version_id": 2, "sha256": "x", "pin": "kept"}]))
            await c.execute("INSERT INTO project_site_comment (version_id) VALUES (4)")
            # D4: a live preview link keeps version 6; an expired (7) or revoked (8) one keeps nothing.
            await c.execute("CREATE TABLE preview_link (id bigserial PRIMARY KEY, site_version_id bigint, "
                            "revoked_at timestamptz, expires_at timestamptz NOT NULL)")
            await c.execute("INSERT INTO preview_link (site_version_id, expires_at) VALUES (6, now() + interval '7 days')")
            await c.execute("INSERT INTO preview_link (site_version_id, expires_at) VALUES (7, now() - interval '1 day')")
            await c.execute("INSERT INTO preview_link (site_version_id, revoked_at, expires_at) VALUES (8, now(), now() + interval '7 days')")
            old = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=31)
            for cid, at in (("dbc_old_unused", old), ("dbc_old_code", old), ("dbc_old_granted", old),
                            ("dbc_new", dt.datetime.now(dt.timezone.utc))):
                await c.execute("INSERT INTO site_connector_client (client_id, client_name, redirect_uris, created_at) "
                                "VALUES ($1, 'x', '[]', $2)", cid, at)
            await c.execute("INSERT INTO site_connector_code (code_hash, client_id, person_id, project, redirect_uri, "
                            "code_challenge, expires_at) VALUES ($1, 'dbc_old_code', 1, 'a', 'u', 'c', now())", "h" * 64)
            await c.execute("INSERT INTO site_connector_grant (client_id, person_id, project) VALUES ('dbc_old_granted', 1, 'a')")

            dry = await rt.run(c, apply=False)
            assert dry == {"site_versions": 5, "connector_clients": 1, "applied": False}
            assert await c.fetchval("SELECT count(*) FROM project_site_version") == 63, "a dry run deletes nothing"
            assert await c.fetchval("SELECT count(*) FROM site_connector_client") == 4
            assert not await c.fetchval(sx.HAS_USED_AT_SQL), "a dry run runs no DDL"

            done = await rt.run(c, apply=True)
            assert done == {"site_versions": 5, "connector_clients": 1, "applied": True}
            left = [r["id"] for r in await c.fetch("SELECT id FROM project_site_version WHERE project = 'a' ORDER BY id")]
            assert left == [2, 3, 4, 5, 6] + list(range(11, 61)), "the newest 50, and every one something points at"
            assert await c.fetchval("SELECT count(*) FROM project_site_version WHERE project = 'b'") == 3
            assert sorted(r["client_id"] for r in await c.fetch("SELECT client_id FROM site_connector_client")) == \
                ["dbc_new", "dbc_old_code", "dbc_old_granted"]

            # A client whose code was issued and has since expired and gone is still a used one.
            await c.execute("INSERT INTO site_connector_client (client_id, client_name, redirect_uris, created_at, used_at) "
                            "VALUES ('dbc_old_used', 'x', '[]', $1, $1)", old)
            again = await rt.run(c, apply=True)
            assert again == {"site_versions": 0, "connector_clients": 0, "applied": True}
        finally:
            await c.execute(f"DROP TABLE IF EXISTS {tables}")
            await c.close()
    asyncio.run(run())
