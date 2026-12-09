"""The FRONT-END chat's api (routers/ask.py, docs/SITE-SHELL-AND-CHAT-PLAN.md §3 A1),
against a fake database: off by default, Turnstile and caps for a signed-out reader,
fail closed with no secret, one question at a time, the ceiling shared with /ask, a
refund on failure and the answer filed private. The redeem SQL's atomicity (one
ticket, the device and IP caps holding under a race) is proved against a real
Postgres in test_ask_sql_pg.py."""
import asyncio
import datetime
import importlib.util
import json
import os
import sys

import pytest
from fastapi import BackgroundTasks, HTTPException

import routers.answers as answers
import routers.ask as ask

_API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("useridentity_for_ask_public",
                                               os.path.join(_API, "modules/useridentity.py"))
uid = importlib.util.module_from_spec(_spec)
sys.modules["useridentity_for_ask_public"] = uid
_spec.loader.exec_module(uid)

KEY = "k" * 40


def person(pid, *roles):
    return uid.Person(id=pid, email=f"p{pid}@example.org", name="P",
                      grants=[{"role": r, "scope": None} for r in roles])


DEVICE = "d" * 32
IP = "203.0.113.9"


class DB:
    def __init__(self, used=None, spent=0.0, ticket=None, redeem=None, settle=None):
        self.used = dict(used or {})          # subject -> questions today
        self.spent, self.redeem, self.settle = spent, redeem, settle
        self.ticket = ticket
        self.executed, self.selected = [], []

    async def select_safe(self, sql, dd=[]):
        self.selected.append((sql, list(dd)))
        if sql == ask.SPENT_TODAY_SQL:
            return [{"spent": self.spent}]
        if "FROM ask_public_usage WHERE subject" in sql:
            n = self.used.get(dd[0], 0)
            return [{"questions": n}] if n else []
        if sql == ask.LIVE_TICKET_SQL:
            return [self.ticket] if self.ticket else []
        if sql == ask.REDEEM_PUBLIC_SQL:
            return self.redeem or []
        if sql == ask.CLAIM_FILING_SQL:     # the filing is claimed right before it (C2)
            return [{"id": dd[0]}]
        if sql == ask.SETTLE_SQL:
            return self.settle or []
        if sql == ask.REDEEM_SQL:
            raise AssertionError("a public ticket never reaches the Workspace debit")
        return []

    async def execute(self, sql, params=[]):
        self.executed.append((sql, list(params)))


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setenv("ASK_PUBLIC", "on")
    monkeypatch.setenv("TURNSTILE_SECRET", "0x" + "s" * 30)
    for k in ask.PUBLIC_ENV.values():
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(ask, "_ensured", True)
    monkeypatch.setattr(answers, "_ensured", True)
    ask._ceiling_logged.clear()
    checked = []

    async def turnstile(token, ip):
        checked.append((token, ip))
        return token == "good"
    monkeypatch.setattr(ask, "verify_turnstile", turnstile)
    return checked


def _as(monkeypatch, who):
    async def gate(request, role, scope=None):
        assert role == "person"
        return {"email": "service"}, who
    monkeypatch.setattr(ask, "gate", gate)


def _db(monkeypatch, **kw):
    d = DB(**kw)
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)
    return d


def _anon(**kw):
    return ask.PublicIn(**{"device": DEVICE, "ip": IP, "turnstile": "good", **kw})


def _body(resp):
    return json.loads(resp.body)


def _subjects(day=None):
    day = day or ask.today()
    return ask.subject_hash("device", DEVICE, day), ask.subject_hash("ip", IP, day)


# ── the switch ──────────────────────────────────────────────────────────────

def test_the_front_end_chat_is_off_by_default_and_every_public_route_is_a_404(env, monkeypatch):
    monkeypatch.delenv("ASK_PUBLIC")
    _db(monkeypatch)
    _as(monkeypatch, None)
    for fn in (ask.public_ticket, ask.public_quota):
        with pytest.raises(HTTPException) as e:
            asyncio.run(fn(None, _anon()))
        assert e.value.status_code == 404
    monkeypatch.setenv("ASK_PUBLIC", "yes")              # only "on" opens it
    assert ask.public_on() is False


def test_a_missing_turnstile_secret_refuses_every_signed_out_reader(env, monkeypatch):
    monkeypatch.delenv("TURNSTILE_SECRET")
    d = _db(monkeypatch)
    _as(monkeypatch, None)
    r = asyncio.run(ask.public_ticket(None, _anon()))
    assert r.status_code == 503 and _body(r)["code"] == "not_configured"
    assert env == [] and not d.executed, "nothing verified, no ticket"
    _as(monkeypatch, person(7))                         # a signed-in reader needs no Turnstile
    assert "ticket" in _body(asyncio.run(ask.public_ticket(None, ask.PublicIn())))


def test_a_signed_out_reader_needs_a_device_an_ip_and_a_verified_turnstile_token(env, monkeypatch):
    d = _db(monkeypatch)
    _as(monkeypatch, None)
    for missing in ({"device": None}, {"ip": None}):
        with pytest.raises(HTTPException) as e:
            asyncio.run(ask.public_ticket(None, _anon(**missing)))
        assert e.value.status_code == 400
    r = asyncio.run(ask.public_ticket(None, _anon(turnstile=None)))
    assert r.status_code == 400 and _body(r)["code"] == "turnstile_required"
    r = asyncio.run(ask.public_ticket(None, _anon(turnstile="forged")))
    assert r.status_code == 403 and _body(r)["code"] == "turnstile_failed"
    assert env[-1] == ("forged", IP), "verified with the reader's address"
    assert not [s for s, _ in d.executed if "INSERT INTO ask_ticket" in s]


def test_turnstile_fails_closed_on_a_network_error():
    import httpx

    class Broken:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *e):
            return False

        async def post(self, *a, **k):
            raise httpx.ConnectTimeout("down")

    real = ask.httpx.AsyncClient
    ask.httpx.AsyncClient = Broken
    try:
        assert asyncio.run(ask.verify_turnstile("tok", IP)) is False
    finally:
        ask.httpx.AsyncClient = real


# ── the ticket ──────────────────────────────────────────────────────────────

def test_a_public_ticket_is_stored_as_its_hash_against_hashed_subjects_never_cached(env, monkeypatch):
    d = _db(monkeypatch)
    _as(monkeypatch, None)
    r = asyncio.run(ask.public_ticket(None, _anon()))
    b = _body(r)
    assert r.headers["cache-control"] == "no-store" and len(b["ticket"]) >= 40
    assert b["questions_left"] == 5 and b["daily_questions"] == 5 and b["turnstile"] is True
    sql, params = d.executed[-1]
    assert "INSERT INTO ask_ticket" in sql and "'public'" in sql
    device, ip = _subjects()
    assert params[0] == ask.ticket_hash(b["ticket"]) and params[1] is None          # no person
    assert params[4] == ["default"] and params[5:] == [device, ip, None]       # no site named
    stored = json.dumps(d.executed, default=str) + json.dumps(d.selected, default=str)
    assert b["ticket"] not in stored and DEVICE not in stored and IP not in stored, "only hashes are kept"
    assert "subject" not in json.dumps(b), "a page never sees the subjects"


def test_a_device_or_ip_is_counted_under_a_different_hash_each_day():
    today = datetime.date(2026, 10, 20)
    assert ask.subject_hash("device", DEVICE, today) != ask.subject_hash("device", DEVICE, today + datetime.timedelta(1))
    assert ask.subject_hash("device", DEVICE, today).startswith("device:")


def test_a_signed_in_reader_is_counted_as_themself_with_their_own_cap(env, monkeypatch):
    d = _db(monkeypatch)
    _as(monkeypatch, person(7, "volunteer"))
    b = _body(asyncio.run(ask.public_ticket(None, ask.PublicIn())))
    assert b["questions_left"] == 20 and b["turnstile"] is False and b["signed_in"] is True
    params = d.executed[-1][1]
    assert params[1] == 7 and params[5:7] == ["person:7", None], "no IP cap for a signed-in reader"


def test_the_caps_refuse_before_turnstile_is_spent(env, monkeypatch):
    device, ip = _subjects()
    _as(monkeypatch, None)
    _db(monkeypatch, used={device: 5})
    r = asyncio.run(ask.public_ticket(None, _anon()))
    assert r.status_code == 429 and _body(r)["code"] == "quota_exhausted"
    assert "5 questions" in _body(r)["detail"] and "Sign in" in _body(r)["detail"]
    _db(monkeypatch, used={ip: 30})                     # a new cookie on the same network
    r = asyncio.run(ask.public_ticket(None, _anon()))
    assert r.status_code == 429 and _body(r)["code"] == "ip_exhausted"
    assert env == [], "a refused reader's Turnstile token is not spent"
    _as(monkeypatch, person(7))
    _db(monkeypatch, used={"person:7": 20})
    r = asyncio.run(ask.public_ticket(None, ask.PublicIn()))
    assert _body(r)["code"] == "quota_exhausted" and "20 questions" in _body(r)["detail"]


def test_the_caps_are_env_set_and_a_bad_value_fails_closed_to_the_default(env, monkeypatch):
    monkeypatch.setenv("ASK_PUBLIC_QUESTIONS_DEVICE", "3")
    assert ask.public_cap("device") == 3
    monkeypatch.setenv("ASK_PUBLIC_QUESTIONS_DEVICE", "unlimited")      # no unlimited here
    assert ask.public_cap("device") == 5
    assert (ask.public_cap("person"), ask.public_cap("ip")) == (20, 30)


def test_the_ceiling_counts_both_chats_and_refuses_a_public_ticket(env, monkeypatch, caplog):
    assert "ask_usage" in ask.SPENT_TODAY_SQL and "ask_public_usage" in ask.SPENT_TODAY_SQL
    _as(monkeypatch, None)
    _db(monkeypatch, spent=10.0)
    with caplog.at_level("ERROR"):
        r = asyncio.run(ask.public_ticket(None, _anon()))
    assert r.status_code == 429 and _body(r)["code"] == "ceiling_reached" and env == []
    _as(monkeypatch, person(7, "admin"))                 # and the Workspace chat's ticket too
    monkeypatch.setenv("ASK_ROLE", "admin")
    r = asyncio.run(ask.ticket(None))
    assert _body(r)["code"] == "ceiling_reached"


def test_the_quota_says_what_is_left_on_this_device(env, monkeypatch):
    device, ip = _subjects()
    _as(monkeypatch, None)
    _db(monkeypatch, used={device: 2, ip: 29})
    r = asyncio.run(ask.public_quota(None, _anon()))
    assert _body(r) == {"questions_left": 1, "daily_questions": 5, "ceiling_reached": False,
                        "signed_in": False, "turnstile": True}, "the smaller of the device's and the IP's"
    assert r.headers["cache-control"] == "private, no-store"


# ── redeem and settle ───────────────────────────────────────────────────────

LIVE = {"daily_cap": 5, "unlimited": False, "models": ["default"], "mode": "public",
        "subject": "device:x", "ip_subject": "ip:y"}


def test_a_public_ticket_cannot_open_or_continue_a_conversation(env, monkeypatch):
    d = _db(monkeypatch, ticket=LIVE)
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 20), KEY))
    assert r.status_code == 409 and _body(r)["code"] == "public_one_question"
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, model="gemini"), KEY))
    assert _body(r)["code"] == "model_not_allowed"
    assert not [s for s, _ in d.selected if s == ask.REDEEM_PUBLIC_SQL], "refused before the ticket burns"


def test_a_public_redeem_debits_its_own_table_and_says_why_it_refuses(env, monkeypatch):
    d = _db(monkeypatch, ticket=LIVE, redeem=[{"id": 4, "person_id": None, "ip_subject": "ip:y",
                                               "questions": 2, "ip_questions": 9}])
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert out == {"charge_id": 4, "person_id": None, "mode": "public", "questions_left": 3,
                   "conversation": None, "model": "default", "models": ["default"]}
    sql, params = [s for s in d.selected if s[0] == ask.REDEEM_PUBLIC_SQL][0]
    assert params[2:] == [5, 30], "the device cap, then the IP cap"
    # Over the cap since the ticket was issued: refused before it burns.
    d = _db(monkeypatch, ticket=LIVE, used={"device:x": 5})
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert _body(r)["code"] == "quota_exhausted"
    assert not [s for s, _ in d.selected if s == ask.REDEEM_PUBLIC_SQL]
    # Lost a race at the IP's cap, or the device's, inside the statement.
    _db(monkeypatch, ticket=LIVE, redeem=[{"id": 4, "person_id": None, "ip_subject": "ip:y",
                                           "questions": None, "ip_questions": None}])
    assert _body(asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY)))["code"] == "ip_exhausted"
    _db(monkeypatch, ticket=LIVE, redeem=[{"id": 4, "person_id": None, "ip_subject": "ip:y",
                                           "questions": None, "ip_questions": 9}])
    assert _body(asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY)))["code"] == "quota_exhausted"
    _db(monkeypatch, ticket=LIVE, redeem=[])
    assert _body(asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY)))["code"] == "ticket_invalid"


def test_redeem_and_settle_still_take_only_the_agent_key_for_a_public_ticket(env, monkeypatch):
    _db(monkeypatch, ticket=LIVE)
    for call in (lambda: ask.redeem(ask.RedeemIn(ticket="t" * 40), "wrong"),
                 lambda: ask.settle(ask.SettleIn(charge_id=4, outcome="failed"), BackgroundTasks(), None)):
        with pytest.raises(HTTPException) as e:
            asyncio.run(call())
        assert e.value.status_code == 401


SETTLED = [{"person_id": None, "day": datetime.date(2026, 10, 20), "mode": "public",
            "subject": "device:x", "ip_subject": "ip:y"}]


def _filed(monkeypatch):
    got = []

    async def file_answer(*a, **k):
        got.append((a, k))
        return {"id": 77}
    monkeypatch.setattr(answers, "file_answer", file_answer)
    return got


def test_a_public_answer_is_filed_private_to_nobody_and_never_saved_as_a_conversation(env, monkeypatch):
    d = _db(monkeypatch, settle=SETTLED)
    filed = _filed(monkeypatch)
    conv = {"id": "c" * 20, "turn": 1, "history": [], "entry": {"question": "q", "answer": "a"}}
    body = ask.SettleIn(charge_id=4, outcome="answered", cost_usd=0.004, conversation=conv,
                        record={"question": "q", "answer": "a", "model": "m", "tools": ["get_spending"],
                                "conversation_id": "c" * 20, "turn": 1})
    out = asyncio.run(ask.settle(body, BackgroundTasks(), KEY))
    assert out == {"record_id": 77, "refunded": False, "saved": False}
    (args, kw), = filed
    assert args[4] == "ask-public" and kw["visibility"] == "private" and kw["person_id"] is None
    assert kw["conversation_id"] is None and kw["turn"] is None
    assert not [s for s, _ in d.executed + d.selected if "ask_conversation" in s]
    (sql, params), = [(q, p) for q, p in d.executed if "ask_public_usage" in q]
    assert sql == ask.COUNT_PUBLIC_SQL and params == ["device:x", SETTLED[0]["day"], 0.004, 0, False, 4,
                                                      SETTLED[0]["ip_subject"]]
    assert (ask.TOOLS_SQL, [4, ["get_spending"]]) in d.executed, "the lookups it used, names only"
    assert not [s for s, _ in d.executed if "UPDATE ask_usage" in s]


def test_a_failed_public_question_is_refunded_to_the_device_and_the_ip(env, monkeypatch):
    d = _db(monkeypatch, settle=SETTLED)
    filed = _filed(monkeypatch)
    out = asyncio.run(ask.settle(ask.SettleIn(charge_id=4, outcome="failed", cost_usd=0.002),
                                 BackgroundTasks(), KEY))
    assert out["refunded"] is True and filed == []
    (s1, p1), = [(q, p) for q, p in d.executed if "ask_public_usage" in q]
    # One statement: the cost stays on the ceiling, the question goes back to the device AND the IP.
    assert s1 == ask.COUNT_PUBLIC_SQL and p1 == ["device:x", SETTLED[0]["day"], 0.002, 1, True, 4, "ip:y"]
    assert "WHERE subject = $7 AND day = $2 AND $4 = 1" in s1      # proved on Postgres in test_ask_sql_pg.py


def test_a_signed_in_readers_public_answer_is_filed_private_to_them(env, monkeypatch):
    _db(monkeypatch, settle=[{**SETTLED[0], "person_id": 7, "subject": "person:7", "ip_subject": None}])
    filed = _filed(monkeypatch)
    asyncio.run(ask.settle(ask.SettleIn(charge_id=4, outcome="answered",
                                        record={"question": "q", "answer": "a", "model": "m"}),
                           BackgroundTasks(), KEY))
    assert filed[0][1]["person_id"] == 7 and filed[0][1]["visibility"] == "private"


def test_deleting_an_account_drops_its_earlier_public_usage(env, monkeypatch):
    d = _db(monkeypatch)
    import routers.contract_review as cr
    import routers.solicitation_briefs as sb
    for m in (cr, sb):
        monkeypatch.setattr(m, "_ensure", lambda: asyncio.sleep(0))
    import routers.mcp_keys as mk

    async def no_keys(pid):
        return 0
    monkeypatch.setattr(mk, "forget_person", no_keys)
    import routers.ask_artifacts as art
    monkeypatch.setattr(art, "forget_person", lambda pid, account: asyncio.sleep(0, 0))
    import routers.ask_feedback as fb
    monkeypatch.setattr(fb, "forget_person", lambda pid, account: asyncio.sleep(0, 0))
    import routers.helpers as hr
    monkeypatch.setattr(hr, "forget_person", lambda pid: asyncio.sleep(0, 0))
    asyncio.run(ask.forget_person(7, account=True))
    assert any("DELETE FROM ask_public_usage" in s and p[0] == "person:7" for s, p in d.executed)



# ── a project site's assistant (owner, 2026-10-28: open to everyone, no lookups) ─────

SITE_PARTS = [{"source": {"kind": "document", "title": "Time to hire › The wait", "version": 7,
                          "link": "https://databook.nyc/sites/csr/time-to-hire#the-wait"},
               "text": "Source: https://databook.nyc/sites/csr/time-to-hire\n\nThe median wait is 350 days."}]


def _sites(monkeypatch, live=("csr",), parts=SITE_PARTS):
    import routers.project_sites as psr
    import routers.site_connector as sconn

    async def _live(project, member=False):
        assert member is False, "the assistant reads the site as a signed-out reader"
        if project not in live:
            raise HTTPException(404, "this project has no published version")
        return {}, {}

    async def public_parts(project):
        if project not in live:
            raise HTTPException(404, "gone")
        return parts

    async def name(slug):
        return "Civil Service Reform" if slug else None
    monkeypatch.setattr(psr, "_live", _live)
    monkeypatch.setattr(sconn, "public_parts", public_parts)
    monkeypatch.setattr(ask, "_project_name", name)


def test_a_site_ticket_names_a_live_public_site_and_stores_it(env, monkeypatch):
    d = _db(monkeypatch)
    _as(monkeypatch, None)
    _sites(monkeypatch)
    b = _body(asyncio.run(ask.public_ticket(None, _anon(project="csr"))))
    assert b["ticket"]
    assert d.executed[-1][1][-1] == "csr"
    # A private site, or none, reads the same: no ticket, nothing spent, Turnstile untouched.
    checked = env
    checked.clear()
    r = asyncio.run(ask.public_ticket(None, _anon(project="private-one")))
    assert r.status_code == 404 and _body(r)["code"] == "no_site" and not checked


def test_redeeming_a_site_ticket_hands_the_agent_the_whole_site_read_before_it_burns(env, monkeypatch):
    _sites(monkeypatch)
    live = {**LIVE, "project": "csr"}
    _db(monkeypatch, ticket=live, redeem=[{"id": 4, "person_id": None, "ip_subject": "ip:y",
                                           "questions": 2, "ip_questions": 9}])
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert out["mode"] == "public" and out["project"] == "csr" and out["project_name"] == "Civil Service Reform"
    assert out["site_parts"] == SITE_PARTS and out["model"] == "default"
    # The site went private since the ticket: refused before the ticket burns, no question spent.
    _sites(monkeypatch, live=())
    d = _db(monkeypatch, ticket=live)
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert _body(r)["code"] == "no_site"
    assert not [s for s, _ in d.selected if s == ask.REDEEM_PUBLIC_SQL]


def test_the_site_assistant_reads_the_site_as_a_signed_out_reader_and_caps_its_size():
    src = open(os.path.join(_API, "routers", "site_connector.py"), encoding="utf-8").read()
    body = src.split("async def public_parts(", 1)[1].split("\n\n\n", 1)[0]
    assert "psr._live(project, False)" in body and "member=False" in body
    assert "PUBLIC_SITE_CHARS" in body and '"read_document"' in body and '"list_questions"' in body
    assert "post_answer" not in body, "the assistant never writes"
