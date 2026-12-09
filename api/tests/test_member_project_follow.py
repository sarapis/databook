"""A Member follows their project (owner, 2026-12-04: "always in your feed while you're a member").

The app makes the follow at every project grant (App\\Identity\\ProjectFollows → /restricted/follows/project-grant,
via=member) and ends it at the revocation of the person's last grant on the project (/restricted/follows/project-leave).
Pinned against a real Postgres (ASK_TEST_PG_DSN, as test_follow_journey.py; CI sets it), with the REAL handlers:
  - a grant makes one confirmed follow marked `via = 'member'`; a second grant makes none;
  - leaving stops ONLY the membership follow (its address goes); a follow the person made themselves stays;
  - a private project is never followed: a 404 and no row (the follow store is PUBLIC ONLY);
  - a membership follow its person stopped while a Member stays stopped; after leaving, a new grant follows again;
  - /follows/mine names the membership follow (`via`), which the app's card reads.
"""
import asyncio
import importlib.util
import json
import os

import pytest

import routers.follows as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SECRET = "f" * 40
DSN = os.environ.get("ASK_TEST_PG_DSN")
DB = "member_project_follow_test"
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "api", *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_member", "modules", "follows.py")


class _Keep:
    def __init__(self, conn):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    async def close(self):
        pass


async def _db():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        await admin.execute(f"CREATE DATABASE {DB}")
    finally:
        await admin.close()
    conn = await asyncpg.connect(f"{DSN.rsplit('/', 1)[0]}/{DB}")
    await conn.execute("CREATE TABLE project_site_version (id int PRIMARY KEY, manifest jsonb)")
    await conn.execute("CREATE TABLE project_site_live (project text PRIMARY KEY, version_id int)")
    for i, (slug, read) in enumerate((("open-proj", "public"), ("closed-proj", "members")), start=1):
        await conn.execute("INSERT INTO project_site_version VALUES ($1, $2::jsonb)", i,
                           json.dumps({"project": {"name": slug.title(), "read": read}}))
        await conn.execute("INSERT INTO project_site_live VALUES ($1, $2)", slug, i)
    await fl.ensure(conn)
    return conn


async def _drop():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    finally:
        await admin.close()


def _body(resp):
    return resp.status_code, json.loads(resp.body)


def _setup(monkeypatch, conn):
    monkeypatch.setenv("FOLLOW_SECRET", SECRET)
    monkeypatch.setattr(r, "fl", fl)

    async def editor(request):
        return None

    async def keep():
        return _Keep(conn)
    monkeypatch.setattr(r, "require_editor", editor)
    monkeypatch.setattr(r, "_conn", keep)


def _grant(project, person_id=7, email="m@example.org", via="member"):
    return r.project_grant(None, r.GrantIn(project=project, email=email, person_id=person_id, via=via))


def _leave(project, person_id=7):
    return r.project_leave(None, r.ProjectLeaveIn(project=project, person_id=person_id))


@pg
def test_a_grant_follows_the_project_and_leaving_ends_only_that_follow(monkeypatch):
    async def go():
        conn = await _db()
        try:
            _setup(monkeypatch, conn)
            key = fl.hash_key(SECRET)
            st, b = _body(await _grant("open-proj"))
            assert st == 200 and b["made"] is True, b
            row = await conn.fetchrow("SELECT * FROM follow WHERE id = $1", b["id"])
            assert row["via"] == "member" and row["person_id"] == 7 and row["confirmed_at"] is not None
            assert row["kind"] == "project" and row["target"] == "open-proj" and row["delivery"] == "digest"
            st, b2 = _body(await _grant("open-proj"))
            assert b2 == {"ok": True, "made": False}, "a second grant (a Manager made Project admin) makes none"
            mine = await r._of_reader(conn, fl.email_hash(key, "m@example.org"), 7)
            assert [(f["kind"], f["target"], f["via"]) for f in mine["follows"]] == [("project", "open-proj", "member")]

            st, b = _body(await _leave("open-proj"))
            assert b == {"ok": True, "stopped": 1}
            row = await conn.fetchrow("SELECT * FROM follow WHERE id = $1", row["id"])
            assert row["unsubscribed_at"] is not None and row["via"] == "left"
            assert row["email"] == "" and row["email_hash"] == "", "a stop forgets the address"
            assert (await r._of_reader(conn, fl.email_hash(key, "m@example.org"), 7))["follows"] == []
            st, b = _body(await _leave("open-proj"))
            assert b == {"ok": True, "stopped": 0}, "re-runnable"

            # Their own follow (or a subscription's: no via) is theirs: leaving never ends it.
            st, b = _body(await _grant("open-proj", via=None))
            assert b["made"] is True
            st, b = _body(await _leave("open-proj"))
            assert b["stopped"] == 0
            assert await conn.fetchval("SELECT count(*) FROM follow WHERE unsubscribed_at IS NULL AND via IS NULL") == 1
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())


@pg
def test_a_private_project_is_never_followed_and_a_members_own_stop_holds_until_they_leave(monkeypatch):
    async def go():
        conn = await _db()
        try:
            _setup(monkeypatch, conn)
            st, b = _body(await _grant("closed-proj"))
            assert st == 404 and b["code"] == "no_target", "private: never followed, never said to exist"
            assert await conn.fetchval("SELECT count(*) FROM follow") == 0

            st, b = _body(await _grant("open-proj"))
            await conn.execute(fl.UNSUB_SQL, b["id"])                  # they stopped it themselves
            st, b = _body(await _grant("open-proj"))
            assert b == {"ok": True, "made": False, "kept_stop": "project"}, "a backfill never undoes their stop"
            st, b = _body(await _leave("open-proj"))
            assert b["stopped"] == 0
            st, b = _body(await _grant("open-proj"))
            assert b["made"] is True, "a new membership follows again"
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())


@pg
def test_a_stop_from_before_membership_follows_holds_a_stopped_subscription_and_stop_all(monkeypatch):
    """Review 2026-12-04 H1: every follow made before this change has via NULL. A project subscription the person
    stopped, or the digest's Stop all, must never come back as a fresh digest follow from a grant or the backfill
    (their follow_reader row was purged, so they would land on the daily default too)."""
    async def go():
        conn = await _db()
        try:
            _setup(monkeypatch, conn)
            key = fl.hash_key(SECRET)
            # 1. A subscription's follow (no via), stopped through the old stop link.
            st, b = _body(await _grant("open-proj", person_id=7, email="sub@example.org", via=None))
            await conn.execute(fl.UNSUB_SQL, b["id"])
            st, b = _body(await _grant("open-proj", person_id=7, email="sub@example.org"))
            assert b == {"ok": True, "made": False, "kept_stop": "project"}, b

            # 2. Stop all: a title follow and nothing else, stopped by the digest's header link.
            emh = fl.email_hash(key, "all@example.org")
            await conn.execute("INSERT INTO follow (kind, target, label, email, email_hash, person_id, confirmed_at) "
                               "VALUES ('title', '70467', 'Captain', 'all@example.org', $1, 8, now())", emh)
            await conn.fetch(fl.STOP_ALL_SQL, emh)
            await conn.execute(fl.PURGE_READER_SQL)
            st, b = _body(await _grant("open-proj", person_id=8, email="all@example.org"))
            assert b == {"ok": True, "made": False, "kept_stop": "all"}, b
            # Following something again lifts Stop all; a stop of one other follow never blocks this project.
            await conn.execute("INSERT INTO follow (kind, target, label, email, email_hash, person_id, confirmed_at) "
                               "VALUES ('title', '20215', 'Civil Engineer', 'all@example.org', $1, 8, now())", emh)
            st, b = _body(await _grant("open-proj", person_id=8, email="all@example.org"))
            assert b["made"] is True, b
            assert await conn.fetchval("SELECT count(*) FROM follow WHERE kind = 'project' AND unsubscribed_at IS NULL") == 1

            # 3. The backfill's read: live membership follows, no address; which projects can be followed.
            st, b = _body(await r.member_follows(None, projects="open-proj,closed-proj,gone-proj"))
            assert b == {"follows": [{"project": "open-proj", "person_id": 8}],
                         "followable": {"open-proj": True, "closed-proj": False, "gone-proj": False}}, b
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())


def test_a_membership_follow_names_its_person_and_a_known_via(monkeypatch):
    monkeypatch.setenv("FOLLOW_SECRET", SECRET)
    monkeypatch.setattr(r, "fl", fl)

    async def editor(request):
        return None
    monkeypatch.setattr(r, "require_editor", editor)

    async def go():
        st, _ = _body(await r.project_grant(None, r.GrantIn(project="open-proj", email="m@example.org", via="member")))
        assert st == 422, "a membership follow is a person's"
        st, _ = _body(await r.project_grant(None, r.GrantIn(project="open-proj", email="m@example.org", person_id=7, via="x")))
        assert st == 422
    asyncio.run(go())


def test_leaving_touches_only_membership_follows_of_that_person_and_project():
    sql = fl.PROJECT_LEAVE_SQL
    for must in ("person_id = $1", "kind = 'project'", "target = $2", "via = 'member'", "via = 'left'", "email_hash = ''"):
        assert must in sql, must
    assert "ALTER TABLE follow ADD COLUMN IF NOT EXISTS via text" in fl.DDL
