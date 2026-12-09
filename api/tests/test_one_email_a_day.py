"""One email a day (docs/FOLLOWING-EXPANSION-PLAN.md §3b; owner, 2026-12-01).

Pinned, each a class of mistake:
  - "right away" is gone: an old form's "immediate" becomes "in my email", never an error;
  - the account chooses Daily (the default), Weekly or No email; No email sends nothing;
  - today's weekly readers stay weekly: the default flips to daily only after each existing reader
    has an explicit weekly row, and only once;
  - the right-away readers move to daily and are told once (the notice rides in one email, then /sent
    clears it); the move is a dry run unless --apply.
"""
import asyncio
import datetime as dt
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")


def _load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


fl = _load("_follows_daily", "modules", "follows.py")
import routers.follows as rf  # noqa: E402

KEY = fl.hash_key("f" * 40)
NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc)
TUESDAY = dt.date(2026, 12, 1)


def test_right_away_is_gone_and_an_old_form_still_follows():
    assert fl.DELIVERIES == ("digest", "none")
    assert fl.clean("title", "70210", delivery="immediate")["delivery"] == "digest"
    assert fl.DEFAULT_CADENCE == "daily" and fl.CADENCES == ("daily", "weekly", "none")
    assert not fl.is_digest_day("none", dt.date(2026, 11, 30)), "No email: never, Monday included"
    assert fl.is_digest_day("weekly", dt.date(2026, 11, 30)) and not fl.is_digest_day("weekly", TUESDAY)


def _f(**kw):
    return {"id": 1, "kind": "contract", "target": "CT1", "label": "x", "delivery": "digest", "options": {}, "params": {},
            "email": "r@example.org", "email_hash": "h" * 64, "confirmed_at": NOW - dt.timedelta(days=3),
            "cadence": "daily", "last_digest_at": None, "notice": None, **kw}


EV = [{"id": 9, "event": "amount_changed", "scope": ["contract:CT1"], "facts": {}, "sentence": "s", "record_url": None,
       "source_url": None, "occurred_on": None, "created_at": NOW}]


def test_no_email_sends_nothing_and_the_notice_rides_once(monkeypatch):
    monkeypatch.setattr(rf, "fl", fl)
    assert rf.due_items([_f(cadence="none")], EV, set(), "digest", TUESDAY, KEY) == []
    [r] = rf.due_items([_f(notice="daily-switch")], EV, set(), "digest", TUESDAY, KEY)
    assert r["notice"] == "daily-switch" and r["follows"][0]["group"] == "more"
    src = open(os.path.join(API, "routers", "follows.py"), encoding="utf-8").read()
    sent = src[src.index("async def sent("):src.index("class AttachIn")]
    assert "UPDATE follow_reader SET notice = NULL" in sent, "told once: the digest that carried it clears it"
    assert "coalesce(r.cadence, 'daily')" in src


class _Conn:
    def __init__(self, default):
        self.default, self.ran = default, []

    async def fetchval(self, q, *a):
        return self.default

    async def execute(self, q, *a):
        self.ran.append(q)


def test_weekly_readers_stay_weekly_when_the_default_becomes_daily():
    first = _Conn("'weekly'::text")
    assert asyncio.run(fl.ensure_cadences(first)) is True
    assert first.ran[0] == fl.KEEP_WEEKLY_SQL, "every existing reader gets an explicit weekly row FIRST"
    assert "'weekly'" in fl.KEEP_WEEKLY_SQL and "ON CONFLICT (email_hash) DO NOTHING" in fl.KEEP_WEEKLY_SQL, \
        "a reader who chose daily keeps it"
    assert "confirmed_at" not in fl.KEEP_WEEKLY_SQL, "someone mid-confirmation who was told weekly stays weekly"
    assert any("SET DEFAULT 'daily'" in q for q in first.ran) and any("'none'" in q for q in first.ran)
    again = _Conn("'daily'::text")
    assert asyncio.run(fl.ensure_cadences(again)) is False and again.ran == [], "once"


class _MConn:
    def __init__(self):
        self.calls = []

    def transaction(self):
        c = self

        class T:
            async def __aenter__(s):
                return c

            async def __aexit__(s, *exc):
                return False
        return T()

    async def fetch(self, q, *a):
        self.calls.append(q)
        if q == fl.IMMEDIATE_READERS_SQL:
            return [{"email_hash": "a"}, {"email_hash": "b"}]
        if q == fl.MAKE_DAILY_SQL:
            return [{"email_hash": h} for h in a[0]]
        if q == fl.IMMEDIATE_TO_DIGEST_SQL:
            return [{"kind": "list_position"}] * 64 + [{"kind": "title"}]
        return []

    async def fetchval(self, q, *a):
        return 0


def test_the_move_is_a_dry_run_unless_applied_and_counts_what_it_moves(monkeypatch):
    mig = _load("_mig", "migrate_one_email_a_day.py")

    async def ensure(conn):
        return True
    monkeypatch.setattr(fl, "ensure", ensure)
    mig.fl = fl
    res = asyncio.run(mig.migrate(_MConn(), apply=False))
    assert res["status"] == "dry-run" and res["readers_made_daily"] == 2 and res["follows_moved"] == 65
    assert res["by_kind"] == {"list_position": 64, "title": 1}
    assert asyncio.run(mig.migrate(_MConn(), apply=True))["status"] == "ok"
    assert fl.MAKE_DAILY_SQL.count("'daily'") == 2 and "notice = $2" in fl.MAKE_DAILY_SQL
