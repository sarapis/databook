"""Ask Databook's gate, quota and private answers (routers/ask.py), against a fake
database. The SQL's own atomicity (one ticket, one debit, never past the cap) is
proved against a real Postgres in test_ask_sql_pg.py."""
import asyncio
import importlib.util
import json
import os
import sys

import pytest
from fastapi import BackgroundTasks, HTTPException

import routers.answers as answers
import routers.ask as ask

_API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("useridentity_for_ask", os.path.join(_API, "modules/useridentity.py"))
uid = importlib.util.module_from_spec(_spec)
sys.modules["useridentity_for_ask"] = uid
_spec.loader.exec_module(uid)

KEY = "k" * 40


def person(pid, *roles):
    return uid.Person(id=pid, email=f"p{pid}@example.org", name="P",
                      grants=[{"role": r, "scope": None} for r in roles])


class DB:
    """Holds what the router reads; records what it writes."""
    def __init__(self, used=0, spent=0.0, redeem=None, settle=None, ticket=None, grants=()):
        self.used, self.spent, self.redeem, self.settle = used, spent, redeem, settle
        # The live ticket's row (LIVE_TICKET_SQL): a volunteer's, by default; False = none.
        self.ticket = {"daily_cap": 200, "unlimited": False, "models": ["default"]} if ticket is None else ticket
        self.grants = list(grants)                    # this person's ask_model_grant models
        self.executed, self.selected = [], []

    async def select_safe(self, sql, dd=[]):
        self.selected.append((sql, list(dd)))
        if sql == ask.LIVE_TICKET_SQL:
            return [self.ticket] if self.ticket else []
        if "FROM ask_model_grant WHERE person_id" in sql:
            return [{"model": m} for m in self.grants]
        if "sum(cost_usd)" in sql:
            return [{"spent": self.spent}]
        if "SELECT questions FROM ask_usage" in sql:
            return [{"questions": self.used}] if self.used else []
        if "UPDATE ask_ticket SET redeemed_at" in sql:
            return self.redeem or []
        if sql == ask.CLAIM_FILING_SQL:          # the filing is claimed right before it (C2)
            return [{"id": dd[0]}] if self.settle else []
        if "UPDATE ask_ticket SET settled_at" in sql:
            return self.settle or []
        if "FROM answer_record" in sql and "person_id = $2" in sql:
            return []
        if "UPDATE answer_record SET visibility" in sql:
            return []
        return []

    async def execute(self, sql, params=[]):
        self.executed.append((sql, list(params)))


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.delenv("ASK_ROLE", raising=False)
    monkeypatch.setattr(ask, "_ensured", True)
    monkeypatch.setattr(answers, "_ensured", True)
    ask._ceiling_logged.clear()


def _as(monkeypatch, who):
    async def gate(request, role, scope=None):
        return {"email": "service"}, who
    monkeypatch.setattr(ask, "gate", gate)


def _db(monkeypatch, **kw):
    d = DB(**kw)
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)
    return d


def _body(resp):
    return json.loads(resp.body)


# ── who may ask ─────────────────────────────────────────────────────────────

def test_only_the_ai_grant_or_admin_may_ask(env, monkeypatch):
    """docs/ACCESS-MODEL-PLAN.md D3: the `ai` grant (or admin) opens /ask; ASK_ROLE is gone, so
    no environment value can open it to everyone. A legacy volunteer grant counts as `ai` until
    the migration rewrites it (modules/access), so nobody loses the chat on deploy day."""
    _db(monkeypatch)
    for who in (person(1), person(2, "pro"), person(3, "moderator")):
        _as(monkeypatch, who)
        with pytest.raises(HTTPException) as e:
            asyncio.run(ask.ticket(None))
        assert e.value.status_code == 403, who.grants
    monkeypatch.setenv("ASK_ROLE", "everyone")          # retired: changes nothing
    _as(monkeypatch, person(1))
    with pytest.raises(HTTPException):
        asyncio.run(ask.ticket(None))
    for who in (person(4, "ai"), person(5, "volunteer"), person(6, "admin")):
        _as(monkeypatch, who)
        assert "ticket" in _body(asyncio.run(ask.ticket(None))), who.grants


def test_no_person_no_ticket(env, monkeypatch):
    _db(monkeypatch)
    _as(monkeypatch, None)                               # the legacy, person-less path
    for fn in (ask.ticket, ask.quota):
        with pytest.raises(HTTPException) as e:
            asyncio.run(fn(None))
        assert e.value.status_code == 403


def test_a_ticket_is_stored_only_as_its_hash_and_never_cached(env, monkeypatch):
    d = _db(monkeypatch)
    _as(monkeypatch, person(7, "admin"))
    r = asyncio.run(ask.ticket(None))
    token = _body(r)["ticket"]
    assert r.headers["cache-control"] == "no-store" and len(token) >= 40
    sql, params = d.executed[-1]
    assert sql.startswith("INSERT INTO ask_ticket") and params[:2] == [ask.ticket_hash(token), 7]
    assert token not in json.dumps(d.executed)


def test_the_cap_and_the_ceiling_refuse_before_a_ticket_and_the_ceiling_alerts_once(env, monkeypatch, caplog):
    _as(monkeypatch, person(7, "ai"))
    _db(monkeypatch, used=200)
    r = asyncio.run(ask.ticket(None))
    assert r.status_code == 429 and _body(r)["code"] == "quota_exhausted"
    assert "200 questions" in _body(r)["detail"], "the refusal names the person's own limit"
    _as(monkeypatch, person(7, "admin"))                 # the ceiling binds admins too
    _db(monkeypatch, spent=10.0)
    with caplog.at_level("ERROR"):
        for _ in range(3):
            r = asyncio.run(ask.ticket(None))
            assert r.status_code == 429 and _body(r)["code"] == "ceiling_reached"
    assert [r.levelname for r in caplog.records if "ceiling" in r.getMessage()] == ["ERROR"]


DEEPSEEK = {"key": "default", "label": "DeepSeek V4 Flash", "default": True}
GEMINI = {"key": "gemini", "label": "Gemini 3.8 Flash", "default": False}


def test_quota_reports_what_is_left(env, monkeypatch):
    _db(monkeypatch, used=5, spent=1.2)
    _as(monkeypatch, person(7, "ai"))
    q = asyncio.run(ask.quota(None))
    assert q == {"allowed": True, "questions_left": 195, "daily_questions": 200, "unlimited": False,
                 "tier": "ai", "ceiling_reached": False, "models": [DEEPSEEK],
                 "projects": [], "web": False}, "project chats and web search reach admins first"
    _as(monkeypatch, person(7))
    q = asyncio.run(ask.quota(None))
    assert q["allowed"] is False and q["models"] == [DEEPSEEK]


def test_two_tiers_ai_200_and_admin_unlimited(env, monkeypatch):
    """D3 (2026-11-23): ai 200 a day, admin no daily cap; each env-overridable; a bad value
    fails closed to the ai cap. The old trusted/reviewer 500 tier is gone."""
    for k in ask.TIER_ENV.values():
        monkeypatch.delenv(k, raising=False)
    manager = uid.Person(id=3, email="x@example.org", name="P",
                         grants=[{"role": "ai", "scope": None}, {"role": "manager", "scope": "project:digital-services"}])
    cases = [(person(1, "ai"), "ai", 200), (manager, "ai", 200), (person(2, "admin"), "admin", None),
             (person(5, "ai", "admin"), "admin", None)]
    for who, t, cap in cases:
        assert ask.tier(who) == t and ask.daily_questions(t) == cap, (who.grants, t, cap)
    monkeypatch.setenv("ASK_DAILY_QUESTIONS_AI", "50")
    monkeypatch.setenv("ASK_DAILY_QUESTIONS_ADMIN", "1000")
    assert (ask.daily_questions("ai"), ask.daily_questions("admin")) == (50, 1000)
    monkeypatch.setenv("ASK_DAILY_QUESTIONS_AI", "lots")         # a typo is not an open door
    assert ask.daily_questions("ai") == 200
    assert ask.daily_questions("trusted") == 200, "an unknown tier gets the ai cap, never more"


def test_an_admin_has_no_daily_cap_but_the_sites_ceiling_still_applies(env, monkeypatch):
    d = _db(monkeypatch, used=10_000, spent=1.0)
    _as(monkeypatch, person(7, "admin"))
    q = asyncio.run(ask.quota(None))
    assert q["questions_left"] is None and q["daily_questions"] is None and q["unlimited"] is True
    assert q["models"] == [DEEPSEEK, GEMINI], "an admin may always choose Gemini"
    b = _body(asyncio.run(ask.ticket(None)))
    assert b["questions_left"] is None and b["models"] == ["default", "gemini"]
    sql, params = d.executed[-1]
    assert params[3:] == [None, True, ["default", "gemini"], None, None, None, True], \
        "the ticket carries no cap, both models, no project, web search (admins first), and no topic mode"
    # redeem passes no cap for an unlimited ticket, and reports nothing left to count
    d = _db(monkeypatch, ticket={"daily_cap": None, "unlimited": True, "models": ["default", "gemini"]},
            redeem=[{"id": 9, "person_id": 7, "questions": 10_001}])
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert out["questions_left"] is None
    assert next(p for s, p in d.selected if s == ask.REDEEM_SQL)[2] is None
    _db(monkeypatch, spent=10.0, ticket={"daily_cap": None, "unlimited": True, "models": ["default"]})
    assert _body(asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY)))["code"] == "ceiling_reached"


def test_a_ticket_from_before_tiers_gets_the_ai_cap_and_the_default_model_only(env, monkeypatch):
    assert ask.ticket_limits({"daily_cap": None, "unlimited": False, "models": None}) == (200, ["default"])
    assert ask.ticket_limits({"daily_cap": 500, "unlimited": False, "models": ["default", "gpt"]}) == \
        (500, ["default"]), "an unknown model in a ticket is dropped"


# ── models: granted person by person, enforced on the server ────────────────

def test_a_granted_person_is_offered_gemini_and_others_only_the_default(env, monkeypatch):
    _db(monkeypatch, grants=["gemini"])
    _as(monkeypatch, person(7, "ai"))
    assert asyncio.run(ask.quota(None))["models"] == [DEEPSEEK, GEMINI]
    d = _db(monkeypatch)
    assert asyncio.run(ask.quota(None))["models"] == [DEEPSEEK]
    assert _body(asyncio.run(ask.ticket(None)))["models"] == ["default"]
    assert d.executed[-1][1][5] == ["default"], "the ticket carries only the default"


def test_redeem_refuses_a_model_the_ticket_does_not_carry_before_the_ticket_burns(env, monkeypatch):
    d = _db(monkeypatch, redeem=[{"id": 9, "person_id": 7, "questions": 1}])     # ticket: default only
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, model="gemini"), KEY))
    assert r.status_code == 409 and _body(r)["code"] == "model_not_allowed"
    assert not any(s == ask.REDEEM_SQL for s, _ in d.selected), "the ticket must not burn"
    _db(monkeypatch, redeem=[{"id": 9, "person_id": 7, "questions": 1}],
        ticket={"daily_cap": 200, "unlimited": False, "models": ["default", "gemini"]})
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, model="gemini"), KEY))
    assert out["model"] == "gemini" and out["models"] == ["default", "gemini"]
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert out["model"] == "default", "no choice: the default"
    with pytest.raises(Exception):
        ask.RedeemIn(ticket="t" * 40, model="../gemini")


def test_only_an_admin_grants_a_model_and_only_a_grantable_one(env, monkeypatch):
    d = _db(monkeypatch)

    async def gate(request, role, scope=None):
        if role == "admin":
            raise HTTPException(status_code=403, detail="needs admin")
        return {"email": "service"}, person(8, "volunteer")
    monkeypatch.setattr(ask, "gate", gate)
    for call in (lambda: ask.set_model_grant(None, 7, "gemini", "grant"), lambda: ask.model_grants(None)):
        with pytest.raises(HTTPException) as e:
            asyncio.run(call())
        assert e.value.status_code == 403
    assert d.executed == []
    _as(monkeypatch, person(1, "admin"))
    assert asyncio.run(ask.set_model_grant(None, 7, "gemini", "grant"))["granted"] is True
    sql, params = d.executed[-1]
    assert sql.startswith("INSERT INTO ask_model_grant") and params == [7, "gemini", 1], "granted_by is the admin"
    assert asyncio.run(ask.set_model_grant(None, 7, "gemini", "revoke"))["granted"] is False
    assert d.executed[-1][0].startswith("DELETE FROM ask_model_grant")
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.set_model_grant(None, 7, "default", "grant"))
    assert e.value.status_code == 404


# ── the chat service ────────────────────────────────────────────────────────

def test_redeem_and_settle_take_only_the_agent_key(env, monkeypatch):
    _db(monkeypatch)
    for key in (None, "", "wrong", "k" * 39):
        for call in (lambda: ask.redeem(ask.RedeemIn(ticket="t" * 40), key),
                     lambda: ask.settle(ask.SettleIn(charge_id=1, outcome="failed"), BackgroundTasks(), key)):
            with pytest.raises(HTTPException) as e:
                asyncio.run(call())
            assert e.value.status_code == 401
    monkeypatch.setenv("ASK_AGENT_KEY", "")              # unset: everything refused, never open
    with pytest.raises(HTTPException):
        asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), ""))


def test_redeem_debits_once_and_says_why_it_refuses(env, monkeypatch):
    d = _db(monkeypatch, redeem=[{"id": 9, "person_id": 7, "questions": 3}])
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert out == {"charge_id": 9, "person_id": 7, "questions_left": 197, "conversation": None,
                   "model": "default", "models": ["default"],
                   "project": None, "project_name": None, "project_lookups": None, "web_lookups": None}
    sql, params = d.selected[-1]
    assert sql == ask.REDEEM_SQL and params[0] == ask.ticket_hash("t" * 40) and params[2] == 200, \
        "the cap is the ticket's (its person's tier)"
    _db(monkeypatch, redeem=[])                          # raced: burned between the two statements
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert r.status_code == 409 and _body(r)["code"] == "ticket_invalid"
    d = _db(monkeypatch, ticket=False)                   # used, expired or unknown: all read the same
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert r.status_code == 409 and _body(r)["code"] == "ticket_invalid"
    assert not any(s == ask.REDEEM_SQL for s, _ in d.selected)
    _db(monkeypatch, redeem=[{"id": 9, "person_id": 7, "questions": None}])
    assert _body(asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY)))["code"] == "quota_exhausted"
    _db(monkeypatch, spent=10.5, redeem=[{"id": 9, "person_id": 7, "questions": 1}])
    assert _body(asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY)))["code"] == "ceiling_reached"


def _record(**kw):
    return ask.RecordIn(**{"question": "q?", "answer": "a.", "model": "gemini-3.8-flash",
                           "tools": ["get_renewal_queue"], "conversation_id": "c1", "turn": 1, **kw})


def test_an_answer_is_filed_private_to_the_ticket_holder_and_its_cost_counted(env, monkeypatch):
    d = _db(monkeypatch, settle=[{"person_id": 7, "day": "2026-10-05"}])
    filed = []

    async def file_answer(*a, **k):
        filed.append((a, k))
        return {"id": 31}
    monkeypatch.setattr(answers, "file_answer", file_answer)
    out = asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="answered", cost_usd=0.012, record=_record()),
                                 BackgroundTasks(), KEY))
    assert out == {"record_id": 31, "refunded": False, "saved": False}
    (args, kw), = filed
    assert args[4] == "ask" and kw["person_id"] == 7 and kw["visibility"] == "private" and kw["cost_usd"] == 0.012
    (sql, params), = [(q, p) for q, p in d.executed if q == ask.COUNT_SQL]
    assert "cost_usd = cost_usd + $3" in sql and params == [7, "2026-10-05", 0.012, 0, False, 9]
    assert d.executed[-1] == (ask.SETTLE_DONE_SQL, [9]) and (ask.FILED_SQL, [9, 31]) in d.executed


def test_a_failed_question_is_refunded_and_out_of_scope_is_charged_but_not_filed(env, monkeypatch):
    async def never(*a, **k):
        raise AssertionError("nothing to file")
    monkeypatch.setattr(answers, "file_answer", never)
    d = _db(monkeypatch, settle=[{"person_id": 7, "day": "2026-10-05"}])
    out = asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="failed", cost_usd=0.004), BackgroundTasks(), KEY))
    assert out == {"record_id": None, "refunded": True, "saved": False}
    assert [p for q, p in d.executed if q == ask.COUNT_SQL] == [[7, "2026-10-05", 0.004, 1, True, 9]]
    d = _db(monkeypatch, settle=[{"person_id": 7, "day": "2026-10-05"}])
    out = asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="out_of_scope", cost_usd=0.003),
                                 BackgroundTasks(), KEY))
    assert out == {"record_id": None, "refunded": False, "saved": False}
    assert [p for q, p in d.executed if q == ask.COUNT_SQL] == [[7, "2026-10-05", 0.003, 0, False, 9]]


@pytest.mark.parametrize("mode,who", [("workspace", 7), ("public", "device:a")])
def test_the_refund_cap_keeps_the_question_past_n_failed_turns_a_day(env, monkeypatch, mode, who):
    """Review 2026-11-14 M20: a failed turn was ALWAYS refunded. With the cap set, the
    first N failed turns of a day are given back and later ones are costed and kept."""
    async def never(*a, **k):
        raise AssertionError("nothing to file")
    monkeypatch.setattr(answers, "file_answer", never)
    row = {"person_id": 7 if mode == "workspace" else None, "day": "2026-10-05", "mode": mode,
           "subject": None if mode == "workspace" else "device:a", "ip_subject": None}

    def settle_with(failed_today):
        d = _db(monkeypatch, settle=[row])
        real = d.select_safe

        async def select_safe(sql, dd=[]):
            if sql in (ask.FAILED_TODAY_SQL, ask.FAILED_TODAY_PUBLIC_SQL):
                d.selected.append((sql, list(dd)))
                return [{"n": failed_today}]
            return await real(sql, dd)
        d.select_safe = select_safe
        out = asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="failed", cost_usd=0.004),
                                     BackgroundTasks(), KEY))
        return out, d

    monkeypatch.setenv(ask.REFUND_CAP_ENV, "off")               # "off" lifts the cap: never counted
    out, d = settle_with(99)
    assert out["refunded"] is True and not any(s.startswith("SELECT count") for s, _ in d.selected)
    monkeypatch.delenv(ask.REFUND_CAP_ENV, raising=False)       # owner 2026-11-14: unset = 5 a day
    assert ask.refund_cap() == 5
    out, d = settle_with(6)
    assert out["refunded"] is False
    monkeypatch.setenv(ask.REFUND_CAP_ENV, "5")
    out, d = settle_with(5)                                     # the 5th failed turn today: given back
    assert out["refunded"] is True
    sql, params = next(x for x in d.selected if x[0].startswith("SELECT count"))
    assert params == [who, "2026-10-05"]
    assert sql == (ask.FAILED_TODAY_SQL if mode == "workspace" else ask.FAILED_TODAY_PUBLIC_SQL)
    out, d = settle_with(6)                                     # the 6th: costed, question kept
    assert out["refunded"] is False
    upd = [p for s, p in d.executed if "cost_usd = cost_usd + $3" in s]
    assert upd and upd[0][2] == 0.004 and upd[0][3] == 0
    for bad in ("lots", "-"):                                   # a typo is the default, never no cap or zero
        monkeypatch.setenv(ask.REFUND_CAP_ENV, bad)
        assert ask.refund_cap() == ask.REFUND_CAP_DEFAULT == 5
    monkeypatch.setenv(ask.REFUND_CAP_ENV, "off")
    assert ask.refund_cap() is None


def test_a_charge_settles_once_and_an_answer_needs_its_record(env, monkeypatch):
    _db(monkeypatch, settle=[])
    r = asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="failed"), BackgroundTasks(), KEY))
    assert r.status_code == 409
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="answered"), BackgroundTasks(), KEY))
    assert e.value.status_code == 422


# ── a person's own answers ──────────────────────────────────────────────────

def test_someone_elses_private_answer_reads_like_a_missing_one(env, monkeypatch):
    d = _db(monkeypatch)
    _as(monkeypatch, person(8, "admin"))
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.own_answer(None, 31))
    assert e.value.status_code == 404
    sql, params = d.selected[-1]
    assert "visibility = 'public' OR person_id = $2" in sql and params == [31, 8]
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.publish(None, 31))
    assert e.value.status_code == 404
    sql, params = d.selected[-1]
    assert "WHERE id = $1 AND person_id = $2" in sql and params == [31, 8]


def test_the_owner_reads_their_private_answer_uncached(env, monkeypatch):
    row = {"id": 31, "created_at": "2026-10-05", "question": "q", "answer": "a", "model": "m",
           "tools": '["get_renewal_queue"]', "evidence": "[]", "person_id": 7, "visibility": "private",
           "conversation_id": "c1", "turn": 1, "removed": "[]"}

    class Own(DB):
        async def select_safe(self, sql, dd=[]):
            if "FROM answer_record" in sql:
                return [row]
            return await super().select_safe(sql, dd)

    d = Own()
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)
    _as(monkeypatch, person(7, "admin"))
    r = asyncio.run(ask.own_answer(None, 31))
    b = _body(r)
    assert b["visibility"] == "private" and b["mine"] is True and b["removed"] == []
    assert r.headers["cache-control"] == "private, no-store"


def test_the_day_is_new_yorks():
    assert str(ask.NY) == "America/New_York"


# ── forgetting ──────────────────────────────────────────────────────────────

class ForgetDB(DB):
    async def select_safe(self, sql, dd=[]):
        self.selected.append((sql, list(dd)))
        if sql.startswith("DELETE FROM answer_record"):
            return [{"id": 1}, {"id": 2}]
        if sql.startswith("UPDATE answer_record SET person_id = NULL"):
            return [{"id": 3}]
        if sql.startswith("DELETE FROM ask_ticket"):
            return [{"id": 9}]
        if sql.startswith("DELETE FROM ask_usage"):
            return [{"day": "2026-10-01"}]
        if sql.startswith("DELETE FROM ask_conversation"):
            return [{"id": "c" * 22}]
        return []


def _forget_db(monkeypatch):
    d = ForgetDB()
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)
    import routers.mcp_keys as mcp_keys      # an account's deletion takes its MCP keys too
    monkeypatch.setattr(mcp_keys, "PostgresModelAsync", d)
    monkeypatch.setattr(mcp_keys, "_ensured", True)
    import routers.solicitation_briefs as sbr  # solicitation research's evidence is kept alike
    monkeypatch.setattr(sbr, "_ensured", True)
    import routers.contract_review as crv     # its schema (and one-live-review index) is not this test's
    monkeypatch.setattr(crv, "_ensured", True)
    import routers.ask_artifacts as art       # saved artifacts: tested in test_ask_artifacts*.py
    d.artifacts_forgotten = []

    async def forget_artifacts(person_id, account):
        d.artifacts_forgotten.append((person_id, account))
        return 2 if account else 0
    monkeypatch.setattr(art, "forget_person", forget_artifacts)
    import routers.ask_feedback as fb         # ratings: tested in test_ask_feedback*.py
    d.feedback_forgotten = []

    async def forget_feedback(person_id, account):
        d.feedback_forgotten.append((person_id, account))
        return 3 if account else 0
    monkeypatch.setattr(fb, "forget_person", forget_feedback)
    import routers.helpers as hr              # AI helper runs: tested in test_helpers.py
    d.helper_runs_forgotten = []

    async def forget_runs(person_id):
        d.helper_runs_forgotten.append(person_id)
        return 4
    monkeypatch.setattr(hr, "forget_person", forget_runs)
    return d


def test_a_person_deletes_their_own_history_and_keeps_todays_quota(env, monkeypatch):
    d = _forget_db(monkeypatch)
    _as(monkeypatch, person(7, "volunteer"))
    out = asyncio.run(ask.forget_mine(None))
    assert out == {"deleted": 2, "unlinked": 1, "tickets": 1, "usage_days": 0, "conversations": 1,
                   "kept_as_evidence": 0, "artifacts_deleted": 0, "feedback_deleted": 0, "helper_runs_deleted": 4}
    assert d.helper_runs_forgotten == [7], "clearing history deletes the person's job finder runs"
    assert d.artifacts_forgotten == [(7, False)], "clearing history keeps (and unties) the person's artifacts"
    assert d.feedback_forgotten == [(7, False)], "clearing history keeps the person's ratings (decision 7)"
    sqls = [s for s, _ in d.selected]
    # answers saved as evidence for a contract review are looked up first, and kept (PR 2)
    assert "FROM review_evidence" in sqls[0] and "FROM solicitation_evidence" in sqls[1]
    assert "visibility = 'private'" in sqls[2]
    assert all(p[0] == 7 for _, p in d.selected)
    assert not any("ask_usage" in s for s in sqls), "deleting history must not reset the quota"


def test_only_an_admin_deletes_someone_elses_records_and_todays_spend_stays_counted(env, monkeypatch):
    d = _forget_db(monkeypatch)

    async def gate(request, role, scope=None):
        if role == "admin":
            raise HTTPException(status_code=403, detail="needs admin")
        return {"email": "service"}, person(8, "volunteer")
    monkeypatch.setattr(ask, "gate", gate)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.forget_someone(None, 7))
    assert e.value.status_code == 403 and d.selected == []
    _as(monkeypatch, person(1, "admin"))
    out = asyncio.run(ask.forget_someone(None, 7))
    assert out["usage_days"] == 1 and out["mcp_keys"] == 0
    assert out["artifacts_deleted"] == 2 and d.artifacts_forgotten == [(7, True)], "an account's artifacts go with it"
    assert out["feedback_deleted"] == 3 and d.feedback_forgotten == [(7, True)], "and its ratings"
    assert out["helper_runs_deleted"] == 4 and d.helper_runs_forgotten == [7], "and its helper runs"
    assert any(s.startswith("DELETE FROM mcp_key") and p == [7] for s, p in d.selected), "the account's keys"
    sql, params = d.selected[-1]
    assert sql.startswith("DELETE FROM ask_usage") and "day < $2" in sql and params[0] == 7


# ── saved conversations (phase B) ───────────────────────────────────────────

class ConvDB(DB):
    def __init__(self, conv=None, live=True, **kw):
        if not live:
            kw["ticket"] = False
        super().__init__(**kw)
        self.conv = conv

    async def select_safe(self, sql, dd=[]):
        if sql == ask.CONVERSATION_FOR_TICKET_SQL:
            self.selected.append((sql, list(dd)))
            return self.conv or []
        if sql in (ask.SAVE_TURN_SQL, ask.UPDATE_TURN_SQL):
            self.selected.append((sql, list(dd)))
            return [{"turns": 1}]
        return await super().select_safe(sql, dd)


def test_a_follow_up_gets_its_conversation_back_and_a_missing_one_costs_no_question(env, monkeypatch):
    hist = [{"role": "user", "parts": [{"text": "q"}]}]
    d = ConvDB(conv=[{"history": json.dumps(hist), "turns": 2, "model": "default"}],
               redeem=[{"id": 9, "person_id": 7, "questions": 3}])
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY))
    assert out["conversation"] == {"id": "c" * 22, "turns": 2, "history": hist, "model": "default"}
    # the conversation is looked up THROUGH the ticket: the service never names a person
    sql, params = next((s, p) for s, p in d.selected if s == ask.CONVERSATION_FOR_TICKET_SQL)
    assert params == [ask.ticket_hash("t" * 40), "c" * 22]
    assert "t.person_id = c.person_id" in sql
    # gone (or someone else's): refused BEFORE the ticket burns
    d = ConvDB(conv=[], redeem=[{"id": 9, "person_id": 7, "questions": 3}])
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY))
    assert r.status_code == 409 and _body(r)["code"] == "conversation_expired"
    assert not any(s == ask.REDEEM_SQL for s, _ in d.selected), "the ticket must not burn"
    d = ConvDB(conv=[], live=False)
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    assert _body(asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY)))["code"] \
        == "ticket_invalid"
    with pytest.raises(Exception):
        ask.RedeemIn(ticket="t" * 40, conversation_id="../../etc")         # ids are plain tokens


def test_an_answer_and_an_out_of_scope_reply_are_saved_to_the_conversation_and_a_failure_is_not(env, monkeypatch):
    async def file_answer(*a, **k):
        return {"id": 31}
    monkeypatch.setattr(answers, "file_answer", file_answer)
    conv = ask.ConversationIn(id="c" * 22, turn=1, history=[{"role": "user"}],
                              entry=ask.TurnIn(question="  Which  contracts?\n", answer="a.", tools=["x", "x", "y"]))
    for outcome, record, saved in (("answered", _record(), True), ("out_of_scope", None, True), ("failed", None, False)):
        d = ConvDB(settle=[{"person_id": 7, "day": "2026-10-05"}])
        monkeypatch.setattr(ask, "PostgresModelAsync", d)
        monkeypatch.setattr(answers, "PostgresModelAsync", d)
        out = asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome=outcome, record=record, conversation=conv),
                                     BackgroundTasks(), KEY))
        assert out["saved"] is saved, outcome
        writes = [(s, p) for s, p in d.selected if s == ask.SAVE_TURN_SQL]
        assert len(writes) == (1 if saved else 0), outcome
        if saved:
            _, (cid, pid, title, entry, history, model, project, artifact) = writes[0]
            entry = json.loads(entry)
            assert cid == "c" * 22 and pid == 7, "the PERSON comes from the charge, never the body"
            assert model == "default", "a conversation saved without a choice runs on the default"
            assert title == "Which contracts?" and json.loads(history) == [{"role": "user"}]
            assert entry["tools"] == ["x", "y"] and entry["turn"] == 1 and entry["artifacts"] == []
            assert entry["record_id"] == (31 if outcome == "answered" else None)


def test_a_turns_tables_are_saved_with_it_and_bounded(env, monkeypatch):
    table = {"kind": "table", "tool": "get_product_family", "title": "Microsoft: paid by agency",
             "columns": [{"key": "paid", "label": "Paid", "format": "money"}], "rows": [{"paid": 1, "paid__text": "$1"}]}
    d = ConvDB(settle=[{"person_id": 7, "day": "2026-10-05"}])
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)
    conv = ask.ConversationIn(id="c" * 22, turn=1, history=[],
                              entry=ask.TurnIn(question="q", answer="a", artifacts=[table]))
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="out_of_scope", conversation=conv), BackgroundTasks(), KEY))
    _, params = next((s, p) for s, p in d.selected if s == ask.SAVE_TURN_SQL)
    assert json.loads(params[3])["artifacts"] == [table]
    with pytest.raises(Exception):
        ask.TurnIn(question="q", answer="a", artifacts=[table] * 7)


def test_a_follow_up_keeps_its_conversations_model_whatever_the_request_says(env, monkeypatch):
    both = {"daily_cap": 200, "unlimited": False, "models": ["default", "gemini"]}
    for stored, ticket, asked, want in (
            ("gemini", both, "default", "gemini"),        # fixed per conversation
            ("default", both, "gemini", "default"),
            (None, both, None, "gemini"),                  # saved before models: Gemini wrote it
            (None, None, None, "default")):                # ...but this person may not use Gemini
        d = ConvDB(conv=[{"history": "[]", "turns": 1, "model": stored}], ticket=ticket,
                   redeem=[{"id": 9, "person_id": 7, "questions": 3}])
        monkeypatch.setattr(ask, "PostgresModelAsync", d)
        out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22, model=asked), KEY))
        assert out["model"] == want and out["conversation"]["model"] == want, (stored, asked)
    # A Gemini conversation whose grant was revoked is refused, and costs no question.
    d = ConvDB(conv=[{"history": "[]", "turns": 1, "model": "gemini"}], redeem=[{"id": 9, "person_id": 7, "questions": 3}])
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY))
    assert _body(r)["code"] == "model_not_allowed" and not any(s == ask.REDEEM_SQL for s, _ in d.selected)


def test_the_conversation_keeps_the_model_it_started_on(env, monkeypatch):
    d = ConvDB(settle=[{"person_id": 7, "day": "2026-10-05"}])
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)
    conv = ask.ConversationIn(id="c" * 22, turn=1, history=[], model="gemini",
                              entry=ask.TurnIn(question="q", answer="a"))
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="out_of_scope", conversation=conv), BackgroundTasks(), KEY))
    assert next(p for s, p in d.selected if s == ask.SAVE_TURN_SQL)[5] == "gemini"
    with pytest.raises(Exception):
        ask.ConversationIn(id="c" * 22, turn=1, history=[], model="gpt-5", entry=ask.TurnIn(question="q", answer="a"))


# ── the chat list: rename, archive (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D) ──

class ListDB(DB):
    """Answers the list, rename and archive statements as one person's two conversations."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.rows = {"c" * 12: {"person_id": 7, "title": "Old title", "archived_at": None},
                     "d" * 12: {"person_id": 8, "title": "Theirs", "archived_at": None}}

    async def select_safe(self, sql, dd=[]):
        self.selected.append((sql, list(dd)))
        if sql == ask.RENAME_SQL:
            r = self.rows.get(dd[0])
            if not r or r["person_id"] != dd[1]:
                return []
            r["title"] = dd[2]
            return [{"id": dd[0], "title": dd[2]}]
        if sql == ask.ARCHIVE_SQL:
            r = self.rows.get(dd[0])
            if not r or r["person_id"] != dd[1]:
                return []
            r["archived_at"] = "2026-10-21" if dd[2] else None
            return [{"id": dd[0], "archived_at": r["archived_at"]}]
        if sql == ask.LIST_SQL:
            return [{"id": k, "title": r["title"], "turns": 1, "created_at": "t", "updated_at": "t",
                     "archived_at": r["archived_at"]} for k, r in self.rows.items()
                    if r["person_id"] == dd[0] and (r["archived_at"] is not None) == dd[2]]
        return await super().select_safe(sql, dd)


def _list_db(monkeypatch):
    # The list reads the person's projects (ask.project_chat_scope): the real rule, by path.
    import modules
    spec = importlib.util.spec_from_file_location("projectsites_for_ask_list", os.path.join(_API, "modules/projectsites.py"))
    ps = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ps)
    monkeypatch.setattr(modules, "projectsites", ps, raising=False)
    monkeypatch.setitem(sys.modules, "modules.projectsites", ps)
    d = ListDB()
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)
    return d


def test_a_person_renames_their_own_conversation_to_one_clean_line(env, monkeypatch):
    d = _list_db(monkeypatch)
    _as(monkeypatch, person(7, "volunteer"))
    out = asyncio.run(ask.rename_conversation(None, ask.RenameIn(title="  New\n  name   " + "x" * 200), "c" * 12))
    assert out["title"].startswith("New name x") and len(out["title"]) == ask.TITLE_CHARS
    with pytest.raises(HTTPException) as e:          # someone else's reads like a missing one
        asyncio.run(ask.rename_conversation(None, ask.RenameIn(title="mine now"), "d" * 12))
    assert e.value.status_code == 404 and d.rows["d" * 12]["title"] == "Theirs"
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.rename_conversation(None, ask.RenameIn(title=" \n "), "c" * 12))
    assert e.value.status_code == 422


def test_an_archived_conversation_leaves_the_list_is_kept_and_comes_back(env, monkeypatch):
    d = _list_db(monkeypatch)
    _as(monkeypatch, person(7, "volunteer"))
    listed = lambda **k: [c["id"] for c in _body(asyncio.run(ask.conversations(None, **k)))["conversations"]]
    assert listed() == ["c" * 12]
    assert asyncio.run(ask.archive_conversation(None, "c" * 12)) == {"id": "c" * 12, "archived": True}
    assert listed() == [] and listed(archived=True) == ["c" * 12], "kept, in the archived list"
    assert asyncio.run(ask.unarchive_conversation(None, "c" * 12))["archived"] is False
    assert listed() == ["c" * 12]
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.archive_conversation(None, "d" * 12))
    assert e.value.status_code == 404 and d.rows["d" * 12]["archived_at"] is None


def test_a_new_question_in_an_archived_conversation_brings_it_back_to_the_list():
    assert "archived_at = NULL" in ask.UPDATE_TURN_SQL


def test_an_answers_lookups_are_kept_on_its_ticket_names_only(env, monkeypatch):
    d = _db(monkeypatch, settle=[{"person_id": 7, "day": ask.today(), "mode": "workspace", "subject": None, "ip_subject": None}])
    filed = []

    async def file_answer(*a, **k):
        filed.append(k)
        return {"id": 5}
    monkeypatch.setattr(answers, "file_answer", file_answer)
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="answered", record={
        "question": "a private question", "answer": "a", "model": "m",
        "tools": ["get_spending", "search_contracts", "get_spending"]}), BackgroundTasks(), KEY))
    assert (ask.TOOLS_SQL, [9, ["get_spending", "search_contracts"]]) in d.executed
    assert "private question" not in json.dumps(d.executed, default=str), "no text on the ticket"


# ── a ticket's timings (design study 2026-11-20, step 1) ────────────────────
# Where an Ask Databook turn's time went, stored on its ticket as numbers and names only.
# The api keeps ONLY the keys it knows, each in its own shape (ask.clean_timings), so no
# question, argument or reply can ever land there.

MEASURED = {"connect_ms": {"databook": 15, "govoss": 1020}, "skipped": [],
            "model_ms": [2100, 3300], "tool_ms": [["get_renewal_queue", 640], ["search_contracts", 1100]],
            "ground_ms": 48, "evidence_chars": 145000, "turn_ms": 7400,
            "input_tokens": 9100, "output_tokens": 420}


def _timings_db(monkeypatch):
    d = DB(settle=[{"person_id": 7, "day": ask.today(), "mode": "workspace", "subject": None, "ip_subject": None}])
    monkeypatch.setattr(ask, "PostgresModelAsync", d)
    monkeypatch.setattr(answers, "PostgresModelAsync", d)

    async def file_answer(*a, **k):
        return {"id": 5}
    monkeypatch.setattr(answers, "file_answer", file_answer)
    return d


def _stored(d):
    return [json.loads(p[1]) for sql, p in d.executed if sql == ask.TIMINGS_SQL]


def test_a_settle_stores_the_turns_timings_on_its_ticket(env, monkeypatch):
    d = _timings_db(monkeypatch)
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="answered", timings=MEASURED, record={
        "question": "q", "answer": "a", "model": "m", "tools": ["get_renewal_queue"]}), BackgroundTasks(), KEY))
    assert _stored(d) == [MEASURED]


def test_a_failed_turn_keeps_what_it_measured_and_no_timings_stores_nothing(env, monkeypatch):
    d = _timings_db(monkeypatch)
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="failed", timings={"model_ms": [55000], "turn_ms": 60000}),
                           BackgroundTasks(), KEY))
    assert _stored(d) == [{"model_ms": [55000], "turn_ms": 60000}]
    d = _timings_db(monkeypatch)
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="failed"), BackgroundTasks(), KEY))
    assert _stored(d) == []


def test_no_text_can_ever_be_stored_in_a_tickets_timings(env, monkeypatch):
    """Every key outside the allowlist is dropped, and every allowlisted key only in its shape:
    a question smuggled in as a key, a tool name, a server name or a number is never kept."""
    q = "Which vendor did my agency pick and why"
    sent = {**MEASURED, "question": q, "args": {"agency": q}, "answer": q,
            "tool_ms": MEASURED["tool_ms"] + [[q, 10], ["search_contracts", q], ["x"]],
            "connect_ms": {**MEASURED["connect_ms"], q: 5},
            "skipped": [q, "govoss"], "model_ms": [q, 900, True], "ground_ms": q}
    d = _timings_db(monkeypatch)
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="failed", timings=sent), BackgroundTasks(), KEY))
    (kept,) = _stored(d)
    assert q not in json.dumps(kept)
    assert set(kept) <= {"connect_ms", "skipped", "model_ms", "tool_ms", *ask.TIMING_NUMBERS}
    assert kept["tool_ms"] == MEASURED["tool_ms"] and kept["model_ms"] == [900]
    assert kept["skipped"] == ["govoss"] and "ground_ms" not in kept


def test_timings_are_bounded():
    big = ask.clean_timings({"model_ms": list(range(500)), "tool_ms": [["t", 1]] * 500, "turn_ms": 10**15})
    assert len(big["model_ms"]) == ask.TIMING_LIST_MAX and len(big["tool_ms"]) == ask.TIMING_LIST_MAX
    assert big["turn_ms"] == ask.TIMING_NUMBER_MAX
    assert ask.clean_timings({"question": "q"}) is None and ask.clean_timings("q") is None


def test_the_column_is_added_by_the_api_itself():
    assert "ALTER TABLE ask_ticket ADD COLUMN IF NOT EXISTS timings JSONB;" in ask.DDL
