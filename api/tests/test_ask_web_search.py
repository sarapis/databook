"""Web search in the chat (docs/CHAT-WEB-SEARCH-PLAN.md W1), against a fake database: who may
search (ASK_WEB_SEARCH: admins first, then everyone who may ask; a typo is off), the flag on the ticket, the
budget on the charge (from the ticket, and gone the moment the rollout is off), and each web
page an answer cited kept as evidence with the hash of what was read."""
import asyncio

from fastapi import BackgroundTasks

import routers.answers as answers
import routers.ask as ask
from tests.test_project_chats import ADMIN, KEY, _as, _db, env, person  # noqa: F401  (env is a fixture)

PRO = ("pro", None)
VOLUNTEER = ("volunteer", None)
SHA = "a" * 64


def test_web_search_reaches_admins_first_then_pro_and_a_typo_is_off(env, monkeypatch):
    monkeypatch.delenv("ASK_WEB_SEARCH", raising=False)
    assert ask.web_rollout() == "admin"
    assert ask.may_search_web(person(1, ADMIN)) and not ask.may_search_web(person(2, PRO))
    for rollout in ("ai", "pro"):            # "pro" is the old name of "ai" (D4: Pro is parked)
        monkeypatch.setenv("ASK_WEB_SEARCH", rollout)
        assert ask.may_search_web(person(4, ("ai", None))) and ask.may_search_web(person(1, ADMIN))
        assert not ask.may_search_web(person(2, PRO)), "Pro is parked: it opens nothing"
        assert not ask.may_search_web(person(3)), "no grant, no search"
    monkeypatch.setenv("ASK_WEB_SEARCH", "everyone")
    assert ask.web_rollout() == "off" and not ask.may_search_web(person(1, ADMIN))


def test_the_ticket_carries_whether_its_person_may_search_and_quota_says_so(env, monkeypatch):
    monkeypatch.delenv("ASK_WEB_SEARCH", raising=False)
    d = _db(monkeypatch)
    for who, expect in ((person(1, ADMIN), True), (person(2, VOLUNTEER), False)):
        _as(monkeypatch, who)
        asyncio.run(ask.ticket(None, None))
        sql, params = d.executed[-1]
        assert "INSERT INTO ask_ticket" in sql and "web)" in sql and params[-1] is expect
        assert asyncio.run(ask.quota(None))["web"] is expect


def test_the_charge_has_a_web_budget_only_from_a_web_ticket_and_while_the_rollout_is_on(env, monkeypatch):
    monkeypatch.delenv("ASK_WEB_SEARCH", raising=False)
    ticket = {"daily_cap": None, "unlimited": True, "models": ["default"], "mode": "workspace", "project": None}
    for web, expect in ((True, ask.WEB_LOOKUPS), (False, None), (None, None)):
        _db(monkeypatch, ticket={**ticket, "web": web}, redeem=[{"id": 9, "person_id": 7, "questions": 1}])
        assert asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))["web_lookups"] == expect
    monkeypatch.setenv("ASK_WEB_SEARCH", "off")
    _db(monkeypatch, ticket={**ticket, "web": True}, redeem=[{"id": 9, "person_id": 7, "questions": 1}])
    assert asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))["web_lookups"] is None, \
        "switching the rollout off stops a ticket issued before"


def test_a_cited_web_page_is_evidence_with_the_hash_of_what_was_read():
    sources = [{"n": 1, "kind": "web", "title": "Forbes", "link": "https://forbes.com/a", "sha256": SHA},
               {"n": 2, "kind": "web", "title": "No hash", "link": "https://forbes.com/b"},
               {"n": 3, "kind": "web", "title": "Not https", "link": "http://forbes.com/c", "sha256": SHA},
               {"n": 4, "kind": "web", "title": "Bad hash", "link": "https://forbes.com/d", "sha256": "x" * 64},
               {"n": 5, "kind": "city", "title": "Queue", "link": "https://databook.nyc/x"}]
    assert ask.web_evidence(sources) == [{"kind": "web", "source": "Forbes", "link": "https://forbes.com/a",
                                          "sha256": SHA, "pin": "not kept"}]


def test_settle_files_the_web_evidence_with_the_answer(env, monkeypatch):
    _db(monkeypatch, settle=[{"person_id": 7, "day": ask.today(), "mode": "workspace", "subject": None,
                              "ip_subject": None, "project": None}])
    filed = {}

    async def file_answer(*a, **k):
        filed.update(k)
        return {"id": 5}
    monkeypatch.setattr(answers, "file_answer", file_answer)
    record = {"question": "q", "answer": "a[^1]", "model": "m",
              "sources": [{"n": 1, "kind": "web", "title": "Forbes", "link": "https://forbes.com/a", "sha256": SHA}]}
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="answered", record=record), BackgroundTasks(), KEY))
    assert [e["kind"] for e in filed["also"]] == ["web"] and filed["also"][0]["sha256"] == SHA
