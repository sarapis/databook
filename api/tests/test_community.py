"""The dashboard's site-wide band (/review/community, owner 2026-10-05):
totals with no names, queue progress, recently settled items and the 30-day
leaderboard. The property under test is NAMING: a person appears by name only
through their public credit, the leaderboard lists only those who opted in, and
a legacy actor (a forwarded name, maybe an email address) is never shown."""
import asyncio
import datetime
import importlib.util
import os
import sys
from types import SimpleNamespace

from fastapi import HTTPException

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ta = _load("taskanswers_for_community", "modules/taskanswers.py")
ANON = "a Databook User"


class _Conn:
    def __init__(self, recent=()):
        self.recent, self.sql = list(recent), []

    async def fetch(self, sql, *args):
        self.sql.append(sql)
        return self.recent if "FROM review_decision" in sql else []

    async def fetchrow(self, sql, *args):
        self.sql.append(sql)
        return {"answers": 0, "stood": 0, "notes": 0, "opinions": 0}

    async def fetchval(self, sql, *args):
        return True

    async def execute(self, sql, *args):
        pass

    async def close(self):
        pass


class _Item:
    def __init__(self, item_id, subject):
        self.item_id, self.subject = item_id, subject


class _Q:
    def __init__(self, name, kind="data"):
        self.name, self.kind, self.question = name, kind, f"{name}?"
        self.verb_labels = {"accept": "Same entity"}

    async def fetch(self, conn, limit=200):
        return [_Item("1", "ACME Corp"), _Item("2", "Beta LLC"), _Item("3", "Gamma Inc")]

    async def already_decided(self, conn):
        return {"3"}

    def seed_key(self, i):
        return i.item_id


def _router(monkeypatch, recent, board, credits):
    review = _load("review_under_test_community", "routers/review.py")
    seen = {}

    async def gate(request, role, scope=None):
        seen["role"] = role
        return {"email": "service"}, SimpleNamespace(id=1)

    async def conn():
        return _Conn(recent)

    async def decisions_for(conn, name):
        return {"1": {}}

    async def community_totals(conn):
        return {"all": {"answers": 9}, "month": {"answers": 4}}

    async def leaderboard(conn):
        return board

    async def fake_credits(ids):
        seen["asked"] = set(ids)
        return {i: credits.get(i, ANON) for i in ids}

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "_credits", fake_credits)
    monkeypatch.setattr(review, "rq", SimpleNamespace(
        REGISTRY={"org-vendors": _Q("org-vendors"), "contract-annotations": _Q("contract-annotations", "moderation")},
        decisions_for=decisions_for))
    monkeypatch.setattr(review, "ta", SimpleNamespace(
        community_totals=community_totals, leaderboard=leaderboard, LEADERBOARD_DAYS=30))
    monkeypatch.setattr(review, "annotate", SimpleNamespace(ANONYMOUS_CREDIT=ANON))
    return review, seen


NOW = datetime.datetime(2026, 10, 5, tzinfo=datetime.timezone.utc)
REQ = SimpleNamespace(headers={})


def test_names_come_only_from_public_credit_and_legacy_actors_stay_anonymous(monkeypatch):
    recent = [{"queue": "org-vendors", "item_id": "1", "verb": "accept", "actor": "person:5", "decided_at": NOW},
              {"queue": "org-vendors", "item_id": "2", "verb": "accept", "actor": "person:6", "decided_at": NOW},
              {"queue": "org-vendors", "item_id": "9", "verb": "reject", "actor": "devin@example.org", "decided_at": NOW}]
    review, seen = _router(monkeypatch, recent, board=[], credits={5: "Vera V."})
    out = asyncio.run(review.community(REQ))
    assert seen["role"] == "person", "for any signed-in person"
    assert [f["by"] for f in out["feed"]] == ["Vera V.", ANON, ANON]
    assert "devin@example.org" not in repr(out), "a legacy actor must never be shown"
    assert out["feed"][0]["subject"] == "ACME Corp" and out["feed"][0]["verb"] == "Same entity"
    assert out["feed"][2]["subject"] == "9", "an item no longer listed falls back to its id"


def test_the_leaderboard_lists_only_people_who_opted_in(monkeypatch):
    board = [(7, 12), (5, 9), (8, 4)]
    review, seen = _router(monkeypatch, [], board=board, credits={5: "Vera V.", 8: "Omar O."})
    out = asyncio.run(review.community(REQ))
    assert out["leaderboard"] == [{"name": "Vera V.", "stood": 9}, {"name": "Omar O.", "stood": 4}], \
        "person 7 did not opt in, so is left off, not shown anonymously"


def test_progress_counts_data_queues_and_seeds_as_done(monkeypatch):
    review, _ = _router(monkeypatch, [], board=[], credits={})
    out = asyncio.run(review.community(REQ))
    assert out["progress"] == [{"queue": "org-vendors", "question": "org-vendors?", "total": 3, "done": 2}], \
        "item 1 decided, item 3 in the seed; moderation queues are not progress"


def test_totals_skip_superseded_answers_and_window_the_month():
    conn = _Conn()
    asyncio.run(ta.community_totals(conn))
    joined = "\n".join(conn.sql)
    assert joined.count("status <> 'superseded'") >= 4
    assert "interval '30 days'" in joined


def test_the_credit_rule_itself():
    review = _load("review_under_test_credit", "routers/review.py")
    review.annotate = SimpleNamespace(ANONYMOUS_CREDIT=ANON)
    assert review._credit_of("person:5", {5: "Vera V."}) == "Vera V."
    assert review._credit_of("person:6", {}) == ANON
    for legacy in ("devin@example.org", "person:", "person:x", None, "generator"):
        assert review._credit_of(legacy, {5: "Vera V."}) == ANON, legacy
