"""/admin/emails' counts (routers/follows.stats `emails`; modules/follows.EMAIL_COUNTS_SQL): each
follow email by type over 7 and 30 days, counted from the follow store, never an address.

Against a real Postgres (ASK_TEST_PG_DSN, as test_follow_journey.py; CI sets it): the counts are
SQL, and a FILTER or a DISTINCT that reads the wrong column passes every mocked test.
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os

import pytest

import routers.follows as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DSN = os.environ.get("ASK_TEST_PG_DSN")
DB = "follow_email_counts_test"
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "api", *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_email_counts", "modules", "follows.py")


class _Keep:
    def __init__(self, conn):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    async def close(self):
        pass


def test_the_page_rows_and_the_windows_are_the_ones_counted():
    assert fl.EMAIL_WINDOWS == (7, 30)
    assert fl.EMAIL_ROWS == ("confirm_requested", "confirmed", "welcome", "digest", "immediate", "stopped")
    page = open(os.path.join(ROOT, "app", "app", "Http", "Controllers", "FollowEmailsAdmin.php"), encoding="utf-8").read()
    rows = page[page.index("public const ROWS"):page.index("];", page.index("public const ROWS"))]
    import re
    assert tuple(re.findall(r"^\s+'(\w+)' => \[", rows, re.M)) == fl.EMAIL_ROWS, "the page labels every count the api sends, in its order"
    sql = fl.EMAIL_COUNTS_SQL
    assert "email" not in sql.replace("email_hash", ""), "counts only: the query never reads an address"
    assert "count(DISTINCT sent_at)" in sql, "one /restricted/follows/sent transaction = one email"


def test_email_counts_reads_a_row_into_both_windows():
    row = {f"{k}_{n}": n + i for n in (7, 30) for i, k in enumerate(("confirm_requested", "confirmed", "stopped"))}
    row["sent"] = json.dumps({"digest_7": 4, "immediate_7": 2, "digest_30": 9, "immediate_30": None})
    out = fl.email_counts(row)
    assert out["7"] == {"confirm_requested": 7, "confirmed": 8, "welcome": 8, "digest": 4, "immediate": 2, "stopped": 9}
    assert out["30"]["immediate"] == 0 and out["30"]["welcome"] == out["30"]["confirmed"] == 31


@pg
def test_stats_counts_each_email_type_by_window(monkeypatch):
    monkeypatch.setattr(r, "fl", fl)

    async def editor(request):
        return None
    monkeypatch.setattr(r, "require_editor", editor)

    async def go():
        import asyncpg
        admin = await asyncpg.connect(DSN)
        try:
            await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
            await admin.execute(f"CREATE DATABASE {DB}")
        finally:
            await admin.close()
        conn = await asyncpg.connect(f"{DSN.rsplit('/', 1)[0]}/{DB}")
        try:
            await fl.ensure(conn)

            async def keep():
                return _Keep(conn)
            monkeypatch.setattr(r, "_conn", keep)
            now = dt.datetime.now(dt.timezone.utc)
            d = lambda n: now - dt.timedelta(days=n)  # noqa: E731

            async def follow(created, confirmed=None, stopped=None, person=None, legacy=None):
                return await conn.fetchval(
                    "INSERT INTO follow (kind, target, email, email_hash, person_id, created_at, confirmed_at, unsubscribed_at, "
                    "legacy_title_follow_id, confirm_hash) VALUES ('title', '53053', 'x@example.org', 'h', $1, $2, $3, $4, $5, "
                    "CASE WHEN $1::bigint IS NULL THEN md5(random()::text) || md5(random()::text) END) RETURNING id",
                    person, created, confirmed, stopped, legacy)
            a = await follow(d(2), d(2))                          # by email, confirmed this week
            b = await follow(d(3))                                # by email, still waiting
            c = await follow(d(20), d(19), stopped=d(1))          # by email, confirmed last month, stopped this week
            s = await follow(d(1), d(1), person=7)                # signed in: no confirmation, no welcome
            await follow(d(10), d(10), legacy=99)                 # moved in from title_follow: sent nothing here
            await follow(d(40), d(40))                            # outside both windows

            ev = iter(range(1, 100))

            async def sent(mode, at, *follows):
                # One /restricted/follows/sent = one transaction = one sent_at, however many rows.
                for f in follows:
                    await conn.execute("INSERT INTO follow_delivery (follow_id, event_id, mode, sent_at) VALUES ($1, $2, $3, $4)",
                                       f, next(ev), mode, at)
            await sent("digest", d(1), a, s)                      # one digest naming two follows
            await sent("digest", d(6), a)
            await sent("digest", d(25), c)
            await sent("immediate", d(0.5), s)
            await sent("withheld", d(2), b)                       # withheld is not an email

            body = json.loads((await r.stats(None)).body)
            assert body["emails"]["7"] == {"confirm_requested": 2, "confirmed": 1, "welcome": 1, "digest": 2,
                                           "immediate": 1, "stopped": 1}, body["emails"]
            assert body["emails"]["30"] == {"confirm_requested": 3, "confirmed": 2, "welcome": 2, "digest": 3,
                                            "immediate": 1, "stopped": 1}, body["emails"]
            assert "x@example.org" not in json.dumps(body), "counts only, never an address"
            assert body["requested_7d"] == 2 and body["active"] == 4, "the cron log's own counts are unchanged"
        finally:
            await conn.close()
            admin = await asyncpg.connect(DSN)
            try:
                await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
            finally:
                await admin.close()
    asyncio.run(go())
