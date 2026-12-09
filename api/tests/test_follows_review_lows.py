"""Following: Alix's review lows (2026-11-10 report, still open 2026-11-14), L6 and L14.

L6: a stop through the follow store left the `title_follow` row it was moved from with the
reader's address in plain text, and that table's own purge ran only from a route nothing
calls. These run the REAL handlers against a real Postgres: every way to stop (the emailed
link, a signed-in stop, "stop all", a newer follow replacing an older one) now blanks the
legacy row too, and the daily `/restricted/follows/due` run purges unconfirmed legacy rows.

L14: caller input that was a 500: a follow id past bigint, params or options that are not an
object, a signature with a non-ASCII character (hmac.compare_digest raises TypeError on one).

The Postgres tests need ASK_TEST_PG_DSN (a throwaway server: they create and drop their own
database), as test_pro_grant_pg.py; CI sets it.
"""
import asyncio
import datetime as dt
import importlib.util
import os

import pytest

import routers.follows as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SECRET = "f" * 40
DSN = os.environ.get("ASK_TEST_PG_DSN")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "api", *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_lows", "modules", "follows.py")
tf = _load("_titlefollow_lows", "modules", "titlefollow.py")


# ── L14: no caller input is a 500 ───────────────────────────────────────────

@pytest.mark.parametrize("sig", ["é" * 32, "☃" * 10 + "a" * 22, "\udcff" * 32, None, 12345])
def test_a_non_ascii_or_odd_signature_is_refused_never_a_type_error(sig):
    key = fl.hash_key(SECRET)
    assert fl.unsub_ok(key, 7, sig) is False
    assert fl.manage_ok(key, "h" * 64, sig) is False
    assert tf.unsub_ok(tf.hash_key(SECRET), 7, sig) is False
    # and a right signature still passes
    assert fl.unsub_ok(key, 7, fl.unsub_sig(key, 7)) and tf.unsub_ok(tf.hash_key(SECRET), 7, tf.unsub_sig(tf.hash_key(SECRET), 7))


@pytest.mark.parametrize("params,options,delivery", [
    ([1, 2], {}, None), ("abc", {}, None), ({}, ["x"], None), ({}, 5, None), ({}, {}, 7), ({}, {}, ["digest"]),
])
def test_params_options_or_delivery_of_the_wrong_shape_are_invalid_never_a_500(params, options, delivery):
    with pytest.raises(fl.Invalid):
        fl.clean("title", "70467", params, options, delivery)


class _Person:
    id, email = 5, "reader@example.org"


def _signed_in(monkeypatch):
    monkeypatch.setenv("FOLLOW_SECRET", SECRET)

    async def person(request):
        return _Person()
    monkeypatch.setattr(r, "_person", person)


@pytest.mark.parametrize("fid", [2**63, 2**64 + 5, 0, -1])
def test_a_follow_id_past_bigint_is_404_before_the_database(monkeypatch, fid):
    _signed_in(monkeypatch)

    async def no_db():
        raise AssertionError("an id that cannot be a follow never reaches the database")
    monkeypatch.setattr(r, "_conn", no_db)
    resp = asyncio.run(r.change_mine(None, fid, {"stop": True}))
    assert resp.status_code == 404


class _ChangeConn:
    """A follow that is the reader's: _change reads it, then must refuse the bad shape."""
    async def fetchrow(self, sql, *a):
        return {"id": 9, "kind": "list_position", "target": "8518|70467|72", "options": "{}",
                "params": '{"list_no": 5, "margin": 25}'}

    async def execute(self, *a):
        raise AssertionError("a refused change writes nothing")

    async def close(self):
        pass


@pytest.mark.parametrize("change", [{"params": [1]}, {"options": "x"}, {"delivery": 3}, {"params": "list_no"}])
def test_a_change_of_the_wrong_shape_is_422_never_a_500(monkeypatch, change):
    _signed_in(monkeypatch)

    async def conn():
        return _ChangeConn()
    monkeypatch.setattr(r, "_conn", conn)
    resp = asyncio.run(r.change_mine(None, 9, change))
    assert resp.status_code == 422, resp.body


def test_manage_skips_an_id_past_bigint(monkeypatch):
    monkeypatch.setenv("FOLLOW_SECRET", SECRET)
    seen = []

    async def change(conn, h, pid, fid, c):
        seen.append(fid)
        return True

    async def of_reader(conn, h, person_id=None):
        return {}

    class C:
        def transaction(self):
            class T:
                async def __aenter__(self):
                    return self

                async def __aexit__(self, *a):
                    return False
            return T()

        async def close(self):
            pass

    async def conn():
        return C()

    async def editor(request):
        return None
    monkeypatch.setattr(r, "_conn", conn)
    monkeypatch.setattr(r, "_change", change)
    monkeypatch.setattr(r, "_of_reader", of_reader)
    monkeypatch.setattr(r, "require_editor", editor)
    key = fl.hash_key(SECRET)
    h = "h" * 64
    body = r.ManageIn(h=h, sig=fl.manage_sig(key, h), changes=[{"id": 2**63, "stop": True}, {"id": 4, "stop": True}])
    assert asyncio.run(r.manage(None, body)).status_code == 200
    assert seen == [4]


# ── L6: every stop also blanks the legacy row (real Postgres) ───────────────

pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")
DB = "follows_review_lows_test"


class _Keep:
    """The real connection, with close() a no-op so one test can call several handlers."""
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
        await admin.execute(f"DROP DATABASE IF EXISTS {DB}")
        await admin.execute(f"CREATE DATABASE {DB}")
    finally:
        await admin.close()
    base = DSN.rsplit("/", 1)[0]
    conn = await asyncpg.connect(f"{base}/{DB}")
    await conn.execute("CREATE TABLE title_summary (title_code text PRIMARY KEY, title text)")
    await conn.execute("INSERT INTO title_summary VALUES ('70467', 'CAPTAIN'), ('70210', 'POLICE OFFICER')")
    await tf.ensure(conn)
    await fl.ensure(conn)
    return conn


async def _drop():
    import asyncpg
    admin = await asyncpg.connect(DSN)
    try:
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    finally:
        await admin.close()


async def _legacy(conn, email, code="70467", confirmed=True, age_days=0):
    key = tf.hash_key(SECRET)
    return await conn.fetchval(
        f"INSERT INTO {tf.TABLE} (title_code, email, email_hash, ip_hash, confirm_hash, created_at, confirmed_at) "
        "VALUES ($1, $2, $3, 'iph', $4, now() - make_interval(days => $5), CASE WHEN $6 THEN now() END) RETURNING id",
        code, email, tf.email_hash(key, email), tf.new_token()[1], age_days, confirmed)


async def _legacy_row(conn, lid):
    return await conn.fetchrow(f"SELECT email, email_hash, ip_hash, unsubscribed_at FROM {tf.TABLE} WHERE id = $1", lid)


def _run_pg(monkeypatch, body):
    monkeypatch.setenv("FOLLOW_SECRET", SECRET)

    async def editor(request):
        return None
    monkeypatch.setattr(r, "require_editor", editor)

    async def go():
        conn = await _db()
        try:
            async def keep():
                return _Keep(conn)
            monkeypatch.setattr(r, "_conn", keep)
            await body(conn)
        finally:
            await conn.close()
            await _drop()
    asyncio.run(go())


def _assert_blanked(row):
    assert row["unsubscribed_at"] is not None
    assert (row["email"], row["email_hash"], row["ip_hash"]) == ("", "", ""), dict(row)


@pg
def test_the_emailed_stop_link_blanks_the_legacy_row(monkeypatch):
    async def body(conn):
        lid = await _legacy(conn, "a@example.org")
        other = await _legacy(conn, "b@example.org")
        assert await r.migrate_title_follows(conn) == 2
        fid = await conn.fetchval("SELECT id FROM follow WHERE legacy_title_follow_id = $1", lid)
        key = fl.hash_key(SECRET)
        resp = await r.unsubscribe(None, r.UnsubIn(id=fid, sig=fl.unsub_sig(key, fid)))
        assert resp.status_code == 200
        _assert_blanked(await _legacy_row(conn, lid))
        assert (await _legacy_row(conn, other))["email"] == "b@example.org", "only the stopped row"
    _run_pg(monkeypatch, body)


@pg
def test_a_signed_in_stop_and_stop_all_blank_the_legacy_rows(monkeypatch):
    async def body(conn):
        mine = await _legacy(conn, "reader@example.org")
        mine2 = await _legacy(conn, "reader@example.org", code="70210")
        await r.migrate_title_follows(conn)
        key = fl.hash_key(SECRET)
        emh = fl.email_hash(key, "reader@example.org")
        fid = await conn.fetchval("SELECT id FROM follow WHERE legacy_title_follow_id = $1", mine)
        assert await r._change(conn, emh, None, fid, {"stop": True})
        _assert_blanked(await _legacy_row(conn, mine))
        assert (await _legacy_row(conn, mine2))["email"] == "reader@example.org"
        resp = await r.stop_all(None, r.StopAllIn(h=emh, sig=fl.manage_sig(key, emh)))
        assert resp.status_code == 200
        _assert_blanked(await _legacy_row(conn, mine2))
    _run_pg(monkeypatch, body)


@pg
def test_a_newer_follow_replacing_a_moved_one_blanks_its_legacy_row(monkeypatch):
    async def body(conn):
        lid = await _legacy(conn, "reader@example.org")
        await r.migrate_title_follows(conn)
        key = fl.hash_key(SECRET)
        row = await conn.fetchrow(
            "INSERT INTO follow (kind, target, label, delivery, email, email_hash, confirm_hash, confirmed_at) "
            "VALUES ('title', '70467', 'Captain', 'digest', 'reader@example.org', $1, $2, now()) "
            "RETURNING id, kind, target, email_hash", fl.email_hash(key, "reader@example.org"), fl.new_token()[1])
        await r._replace_older(conn, row)
        _assert_blanked(await _legacy_row(conn, lid))
    _run_pg(monkeypatch, body)


@pg
def test_the_daily_due_run_purges_unconfirmed_legacy_rows(monkeypatch):
    async def body(conn):
        old = await _legacy(conn, "old@example.org", confirmed=False, age_days=30)
        fresh = await _legacy(conn, "fresh@example.org", confirmed=False, age_days=1)
        kept = await _legacy(conn, "kept@example.org", confirmed=True, age_days=30)
        resp = await r.due(None, mode="digest")
        assert resp.status_code == 200
        left = {x["id"] for x in await conn.fetch(f"SELECT id FROM {tf.TABLE}")}
        assert old not in left and {fresh, kept} <= left
    _run_pg(monkeypatch, body)
