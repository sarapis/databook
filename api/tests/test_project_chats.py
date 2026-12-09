"""Project chats (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F, F1), against a fake database:
who may chat about which project (one list, rolled out admins first), the project on the
ticket, the charge and the saved conversation, Move with its "moved" line, and the chat
service's reads of a project site as the charge's own person. The SQL is proved against
a real Postgres in test_ask_sql_pg.py."""
import asyncio
import importlib.util
import json
import os
import re
import sys

import pytest
from fastapi import BackgroundTasks, HTTPException

import routers.answers as answers
import routers.ask as ask

_API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(_API)
_spec = importlib.util.spec_from_file_location("useridentity_for_projects", os.path.join(_API, "modules/useridentity.py"))
uid = importlib.util.module_from_spec(_spec)
sys.modules["useridentity_for_projects"] = uid
_spec.loader.exec_module(uid)
# THE membership rule, not a restatement: modules/projectsites (and through it modules/access),
# loaded by path because conftest replaces `modules` with a MagicMock.
_ps_spec = importlib.util.spec_from_file_location("projectsites_for_projects", os.path.join(_API, "modules/projectsites.py"))
ps_real = importlib.util.module_from_spec(_ps_spec)
_ps_spec.loader.exec_module(ps_real)
CASES = json.load(open(os.path.join(_API, "seed/project_access_cases.json"), encoding="utf-8"))

KEY = "k" * 40
SITES = [("civil-service-reform", "Civil Service Reform"), ("digital-services", "Digital Services"),
         ("procurement-integrity", "Procurement Integrity")]


def person(pid, *grants):
    return uid.Person(id=pid, email=f"p{pid}@example.org", name="P",
                      grants=[{"role": r, "scope": s} for r, s in grants])


class DB:
    def __init__(self, ticket=None, redeem=None, settle=None, convo=None, move=None, charge=None):
        self.ticket = ticket or {"daily_cap": 200, "unlimited": False, "models": ["default"], "mode": "workspace",
                                 "project": None, "person_id": 7}
        self.redeem, self.settle, self.convo, self.move, self.charge = redeem, settle, convo, move, charge
        self.listed, self.visibility = None, "private"
        self.executed, self.selected = [], []

    async def select_safe(self, sql, dd=[]):
        self.selected.append((sql, list(dd)))
        if sql == ask.LIVE_TICKET_SQL:
            return [self.ticket]
        if sql == ask.CONVERSATION_FOR_TICKET_SQL:
            return [self.convo] if self.convo else []
        if sql == ask.REDEEM_SQL:
            return self.redeem or []
        if sql == ask.CLAIM_FILING_SQL:     # the filing is claimed right before it (C2)
            return [{"id": dd[0]}]
        if sql == ask.SETTLE_SQL:
            return self.settle or []
        if sql == ask.MOVE_SQL:
            return self.move or []
        if sql == ask.PROJECT_CHARGE_SQL:
            return [self.charge] if self.charge else []
        if "sum(cost_usd)" in sql or sql == ask.SPENT_TODAY_SQL:
            return [{"spent": 0.0}]
        if sql == ask.CONVERSATION_PROJECT_SQL:
            return [{"project": self.convo.get("project")}] if self.convo else []
        if sql == ask.ANSWER_CONVERSATION_SQL:
            return [{"conversation_id": "c" * 22}] if self.convo else []
        if sql == ask.LIST_SQL:
            return self.listed or []
        if sql.startswith("SELECT id, title, turns, transcript"):
            return [{**self.convo, "id": dd[0], "title": "t", "transcript": "[]", "created_at": 0, "updated_at": 0,
                     "archived_at": None}] if self.convo else []
        if sql.startswith("SELECT id, created_at, question, answer"):
            return [{"id": dd[0], "person_id": dd[1], "visibility": self.visibility, "conversation_id": "c" * 22,
                     "turn": 1, "removed": None}] if self.convo else []
        if sql.startswith("UPDATE answer_record SET visibility"):
            return [{"id": dd[0]}]
        if sql.startswith("SELECT id, project FROM ask_conversation"):
            return [{"id": dd[0], "project": "digital-services"}] if dd[1] == 7 else []
        return []

    async def execute(self, sql, params=[]):
        self.executed.append((sql, list(params)))


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ASK_AGENT_KEY", KEY)
    monkeypatch.setenv("ASK_ROLE", "volunteer")
    monkeypatch.delenv("ASK_PROJECT_CHATS", raising=False)
    monkeypatch.setattr(ask, "_ensured", True)
    monkeypatch.setattr(answers, "_ensured", True)

    async def live_sites():
        return SITES
    monkeypatch.setattr(ask, "_live_sites", live_sites)
    import modules
    monkeypatch.setattr(modules, "projectsites", ps_real, raising=False)
    monkeypatch.setitem(sys.modules, "modules.projectsites", modules.projectsites)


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


def _person_is(monkeypatch, who):
    """The ticket's person as the api reads them again at redeem (with their grants NOW)."""
    async def by_id(pid):
        return who
    monkeypatch.setattr(ask, "_person_by_id", by_id)


ADMIN = ("admin", None)
MEMBER_DS = ("volunteer", "project:digital-services")


# ── who may chat about which project ────────────────────────────────────────

def test_project_chats_reach_admins_first_then_members_and_a_typo_is_off(env, monkeypatch):
    names = lambda p: [x["slug"] for x in asyncio.run(ask.chat_projects(p))]
    assert ask.project_rollout() == "admin"
    assert names(person(1, ADMIN)) == [s for s, _ in SITES], "an admin: every live site, private ones too"
    assert names(person(2, MEMBER_DS)) == [], "admins first: a member waits for ASK_PROJECT_CHATS=on"
    monkeypatch.setenv("ASK_PROJECT_CHATS", "on")
    assert names(person(2, MEMBER_DS)) == ["digital-services"], "a member: only their own project"
    assert names(person(3, ("volunteer", None))) == [], "no project grant, no project"
    monkeypatch.setenv("ASK_PROJECT_CHATS", "everyone")
    assert ask.project_rollout() == "off" and names(person(1, ADMIN)) == []


def test_quota_lists_the_persons_projects(env, monkeypatch):
    _db(monkeypatch)
    _as(monkeypatch, person(1, ADMIN))
    q = asyncio.run(ask.quota(None))
    assert q["projects"] == [{"slug": s, "name": n} for s, n in SITES]


# ── the ticket, the charge, the saved conversation ──────────────────────────

def test_a_ticket_carries_only_one_of_the_persons_projects(env, monkeypatch):
    d = _db(monkeypatch)
    monkeypatch.setenv("ASK_PROJECT_CHATS", "on")
    _as(monkeypatch, person(2, MEMBER_DS))
    r = asyncio.run(ask.ticket(None, ask.TicketIn(project="procurement-integrity")))
    assert r.status_code == 403 and _body(r)["code"] == "project_not_allowed"
    assert not any("INSERT INTO ask_ticket" in s for s, _ in d.executed), "refused before any ticket"
    asyncio.run(ask.ticket(None, ask.TicketIn(project="digital-services")))
    sql, params = d.executed[-1]
    assert "INSERT INTO ask_ticket" in sql and params[6] == "digital-services"
    asyncio.run(ask.ticket(None, None))
    assert d.executed[-1][1][6] is None, "no body: No project"


def test_a_new_chat_takes_the_tickets_project_and_a_follow_up_its_conversations(env, monkeypatch):
    d = _db(monkeypatch, ticket={"daily_cap": 200, "unlimited": False, "models": ["default"], "mode": "workspace",
                                 "project": "digital-services", "person_id": 7},
            redeem=[{"id": 9, "person_id": 7, "questions": 1}])
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert (out["project"], out["project_name"], out["project_lookups"]) == ("digital-services", "Digital Services",
                                                                            ask.PROJECT_LOOKUPS)
    assert (ask.CHARGE_PROJECT_SQL, [9, "digital-services"]) in d.executed
    # A follow-up after a Move reads its conversation's (new) project, whatever the ticket says.
    _person_is(monkeypatch, person(7, ADMIN))
    d = _db(monkeypatch, convo={"history": [], "turns": 1, "model": "default", "project": "civil-service-reform"},
            redeem=[{"id": 10, "person_id": 7, "questions": 2}])
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY))
    assert out["project"] == "civil-service-reform" and (ask.CHARGE_PROJECT_SQL, [10, "civil-service-reform"]) in d.executed
    # No project: nothing written, no budget.
    d = _db(monkeypatch, redeem=[{"id": 11, "person_id": 7, "questions": 3}])
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40), KEY))
    assert out["project"] is None and out["project_lookups"] is None
    assert not any(s == ask.CHARGE_PROJECT_SQL for s, _ in d.executed)


def test_the_first_turn_is_saved_with_the_charges_project(env, monkeypatch):
    d = _db(monkeypatch, settle=[{"person_id": 7, "day": ask.today(), "mode": "workspace", "subject": None,
                                  "ip_subject": None, "project": "digital-services"}])

    async def file_answer(*a, **k):
        return {"id": 5}
    monkeypatch.setattr(answers, "file_answer", file_answer)
    conv = {"id": "c" * 22, "turn": 1, "history": [], "entry": {"question": "q", "answer": "a"}}
    asyncio.run(ask.settle(ask.SettleIn(charge_id=9, outcome="answered", conversation=conv,
                                        record={"question": "q", "answer": "a", "model": "m"}), BackgroundTasks(), KEY))
    (_, params), = [(s, p) for s, p in d.selected if s == ask.SAVE_TURN_SQL]
    assert params[6] == "digital-services" and params[7] is None, "the project; no artifact"


# ── Move ────────────────────────────────────────────────────────────────────

def test_a_move_files_the_chat_and_says_so_in_it(env, monkeypatch):
    d = _db(monkeypatch, move=[{"id": "c" * 22, "project": "civil-service-reform"}])
    _as(monkeypatch, person(7, ADMIN))
    out = asyncio.run(ask.move_conversation(None, ask.MoveIn(project="civil-service-reform"), "c" * 22))
    assert out == {"id": "c" * 22, "project": "civil-service-reform", "moved": True}
    (_, params), = [(s, p) for s, p in d.selected if s == ask.MOVE_SQL]
    entry = json.loads(params[3])
    assert params[:3] == ["c" * 22, 7, "civil-service-reform"]
    assert entry["kind"] == "moved" and entry["name"] == "Civil Service Reform" and entry["at"]
    # To No project
    asyncio.run(ask.move_conversation(None, ask.MoveIn(project=None), "c" * 22))
    entry = json.loads([p for s, p in d.selected if s == ask.MOVE_SQL][-1][3])
    assert entry["project"] is None and entry["name"] is None


def test_a_move_only_to_ones_own_project_and_only_ones_own_chat(env, monkeypatch):
    monkeypatch.setenv("ASK_PROJECT_CHATS", "on")
    d = _db(monkeypatch)
    _as(monkeypatch, person(7, MEMBER_DS))
    r = asyncio.run(ask.move_conversation(None, ask.MoveIn(project="procurement-integrity"), "c" * 22))
    assert r.status_code == 403 and not any(s == ask.MOVE_SQL for s, _ in d.selected)
    # Already there: no line added, nothing changed.
    assert asyncio.run(ask.move_conversation(None, ask.MoveIn(project="digital-services"), "c" * 22))["moved"] is False
    _as(monkeypatch, person(8, MEMBER_DS))           # someone else's reads like a missing one
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.move_conversation(None, ask.MoveIn(project="digital-services"), "c" * 22))
    assert e.value.status_code == 404


def test_moving_never_reorders_the_list():
    assert "updated_at" not in ask.MOVE_SQL and "IS DISTINCT FROM $3" in ask.MOVE_SQL


# ── the chat service reads the project site ─────────────────────────────────

def test_project_tool_runs_the_connectors_read_as_the_charges_person(env, monkeypatch):
    d = _db(monkeypatch, charge={"person_id": 7, "project": "digital-services"})
    from routers import site_connector
    import modules
    calls = []

    async def read_tool(project, p, name, args):
        calls.append((project, p.id, name, args))
        return {"text": "About Digital Services", "parts": []}
    monkeypatch.setattr(site_connector, "read_tool", read_tool)

    async def person_by_id(pid):
        return person(pid, ADMIN)
    monkeypatch.setattr(modules.useridentity, "person_by_id", person_by_id, raising=False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.project_tool(ask.ProjectToolIn(charge_id=9, name="about_this_site"), "wrong"))
    assert e.value.status_code == 401
    out = asyncio.run(ask.project_tool(ask.ProjectToolIn(charge_id=9, name="read_document", args={"slug": "story"}), KEY))
    assert out == {"text": "About Digital Services", "parts": []} and calls == [("digital-services", 7, "read_document", {"slug": "story"})]
    assert d.selected[-1] == (ask.PROJECT_CHARGE_SQL, [9])
    # No charge in flight (settled, too old, or no project): refused, nothing read.
    _db(monkeypatch, charge=None)
    r = asyncio.run(ask.project_tool(ask.ProjectToolIn(charge_id=9, name="about_this_site"), KEY))
    assert r.status_code == 409 and len(calls) == 1


def test_the_chat_may_never_post_an_answer(monkeypatch):
    with pytest.raises(Exception):
        ask.ProjectToolIn(charge_id=9, name="post_answer")
    from routers import site_connector
    sitemcp = site_connector.sitemcp        # the module read_tool raises from (modules is a mock here)
    assert "post_answer" not in site_connector.CHAT_TOOLS
    ran = []

    async def tools(project, p):
        async def run(args):
            ran.append(args)
            return "posted"
        return [sitemcp.Tool("post_answer", "", {}, run, read_only=False),
                sitemcp.Tool("about_this_site", "", {}, run)]
    monkeypatch.setattr(site_connector, "person_tools", tools)
    with pytest.raises(sitemcp.ToolError):
        asyncio.run(site_connector.read_tool("digital-services", person(1, ADMIN), "post_answer", {"number": 1}))
    assert ran == [], "never run, even when the person's tools offer it"
    assert asyncio.run(site_connector.read_tool("digital-services", person(1, ADMIN), "about_this_site", {}))["text"] == "posted"


def test_the_agent_offers_exactly_the_connectors_chat_tools():
    agent_src = open(os.path.join(_ROOT, "agent", "project_tools.py"), encoding="utf-8").read()
    names = re.findall(r'name="([a-z_]+)"', agent_src)
    from routers import site_connector
    assert tuple(names) == site_connector.CHAT_TOOLS
    assert set(ask.ProjectToolIn.model_fields["name"].annotation.__args__) == set(site_connector.CHAT_TOOLS)


def test_a_charge_reads_its_project_only_while_its_question_is_answered():
    sql = ask.PROJECT_CHARGE_SQL
    assert "redeemed_at IS NOT NULL" in sql and "settled_at IS NULL" in sql and "interval '15 minutes'" in sql
    assert "mode = 'workspace'" in sql and "project IS NOT NULL" in sql


def test_a_refused_read_reaches_the_model_as_words(env, monkeypatch):
    _db(monkeypatch, charge={"person_id": 7, "project": "digital-services"})
    from routers import site_connector
    import modules

    async def read_tool(project, p, name, args):
        raise site_connector.sitemcp.ToolError("There is no document 'nope' here.")
    monkeypatch.setattr(site_connector, "read_tool", read_tool)

    async def person_by_id(pid):
        return person(pid, ADMIN)
    monkeypatch.setattr(modules.useridentity, "person_by_id", person_by_id, raising=False)
    out = asyncio.run(ask.project_tool(ask.ProjectToolIn(charge_id=9, name="read_document", args={"slug": "nope"}), KEY))
    assert out == {"error": "There is no document 'nope' here."}


# ── a project left: its chats go with it (docs/ONE-CHAT-PLAN.md S0a) ─────────
# A project chat holds what its lookups read, members-only material included. Losing the
# membership must close every door to it, not just new lookups (which project_tool already
# refuses): the list, the page, a follow-up's stored history, its answers, Move and Save.

LEFT = {"history": [{"role": "tool", "text": "members-only"}], "turns": 2, "model": "default",
        "project": "procurement-integrity"}
FORMER = person(7, MEMBER_DS)          # once of procurement-integrity, now only of digital-services


def test_the_chat_rule_is_the_access_models_member_on_every_case(env):
    """project_chat_readable and the list's project_chat_scope answer every case of the access
    model's truth table exactly as its `member` column does, so neither can drift from it."""
    project = CASES["project"]
    assert len(CASES["cases"]) >= 10
    for c in CASES["cases"]:
        who = None if c["grants"] is None else uid.Person(id=1, email="p@example.org", name="P", grants=c["grants"])
        assert ask.project_chat_readable(who, project) is c["member"], c["name"]
        every, slugs = ask.project_chat_scope(who)
        assert (every or project in slugs) is c["member"], c["name"]
        assert ask.project_chat_readable(who, None), f"{c['name']}: a chat with no project is always its person's"
        # every=True only for an admin; anyone else's list names only projects the rule opens
        assert every is (c["name"] == "Databook admin"), c["name"]
        assert all(ask.project_chat_readable(who, s) for s in slugs), c["name"]


def test_the_one_rule_is_membership_of_the_chats_project(env):
    assert ask.project_chat_readable(FORMER, None), "a chat with no project is always its person's"
    assert ask.project_chat_readable(FORMER, "digital-services")
    assert not ask.project_chat_readable(FORMER, "procurement-integrity")
    assert ask.project_chat_readable(person(1, ADMIN), "procurement-integrity"), "an admin is a member everywhere"
    assert not ask.project_chat_readable(None, "digital-services")


def test_a_follow_up_on_a_left_projects_chat_never_loads_its_history_and_costs_nothing(env, monkeypatch):
    _person_is(monkeypatch, FORMER)
    d = _db(monkeypatch, convo=LEFT, redeem=[{"id": 9, "person_id": 7, "questions": 1}])
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY))
    assert r.status_code == 409 and _body(r)["code"] == "conversation_expired"
    assert not any(s == ask.REDEEM_SQL for s, _ in d.selected), "refused before the ticket burns"
    # Still a member: the same follow-up goes through, history and all.
    _person_is(monkeypatch, person(7, ("member", "project:procurement-integrity")))
    out = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY))
    assert out["conversation"]["history"] == LEFT["history"] and out["project"] == "procurement-integrity"
    # A disabled account (person_by_id: None) reads as having left.
    _person_is(monkeypatch, None)
    r = asyncio.run(ask.redeem(ask.RedeemIn(ticket="t" * 40, conversation_id="c" * 22), KEY))
    assert r.status_code == 409


def test_a_left_projects_chat_leaves_the_list_and_its_page_reads_as_missing(env, monkeypatch):
    d = _db(monkeypatch, convo=LEFT)
    d.listed = [{"id": "a" * 22, "title": "x", "turns": 1, "created_at": 0, "updated_at": 0, "archived_at": None,
                 "project": p} for p in (None, "digital-services", "procurement-integrity")]
    _as(monkeypatch, FORMER)
    listed = _body(asyncio.run(ask.conversations(None)))["conversations"]
    assert [c["project"] for c in listed] == [None, "digital-services"]
    # The SQL does the filtering, before its LIMIT (proved against Postgres in test_ask_sql_pg.py):
    # it is handed the person's projects, never "all".
    (_, params), = [(s, p) for s, p in d.selected if s == ask.LIST_SQL]
    assert params == [7, 100, False, False, ["digital-services"]]
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.conversation(None, "c" * 22))
    assert e.value.status_code == 404
    _as(monkeypatch, person(1, ADMIN))
    asyncio.run(ask.conversations(None))
    assert [p for s, p in d.selected if s == ask.LIST_SQL][-1][3:] == [True, []], "an admin: every project"


def test_a_left_projects_chat_cannot_be_moved_out_or_its_answers_read_or_published(env, monkeypatch):
    d = _db(monkeypatch, convo=LEFT)
    _as(monkeypatch, FORMER)
    with pytest.raises(HTTPException) as e:         # to No project: would make it readable again
        asyncio.run(ask.move_conversation(None, ask.MoveIn(project=None), "c" * 22))
    assert e.value.status_code == 404 and not any(s == ask.MOVE_SQL for s, _ in d.selected)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.own_answer(None, 5))
    assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        asyncio.run(ask.publish(None, 5))
    assert e.value.status_code == 404
    assert not any(s.startswith("UPDATE answer_record") for s, _ in d.selected)
    # An answer published while they were a member stays public.
    d.visibility = "public"

    async def render(r):
        return {"id": r["id"]}
    monkeypatch.setattr(answers, "render", render)
    assert _body(asyncio.run(ask.own_answer(None, 5)))["id"] == 5


class _SaveConn:
    """ask_artifacts' connection, holding one conversation; it records every statement run."""
    def __init__(self, conv):
        self.conv, self.ran = conv, []

    async def fetchrow(self, sql, *args):
        self.ran.append(sql)
        if sql.startswith("SELECT transcript, project FROM ask_conversation"):
            return self.conv if args[1] == 7 else None
        raise AssertionError(f"save went past reading the conversation: {sql[:60]}")

    async def execute(self, sql, *args):
        self.ran.append(sql)
        raise AssertionError(f"save wrote: {sql[:60]}")

    def transaction(self):
        raise AssertionError("save opened a transaction")

    async def close(self):
        pass


def test_saving_from_a_left_projects_chat_is_refused(env, monkeypatch):
    from routers import ask_artifacts as art
    spec = importlib.util.spec_from_file_location("askartifacts_for_save", os.path.join(_API, "modules/askartifacts.py"))
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    monkeypatch.setattr(art, "aa", real)
    transcript = json.dumps([{"question": "q", "answer": "members-only", "turn": 1}])
    conn = _SaveConn({"transcript": transcript, "project": "procurement-integrity"})

    async def connect():
        return conn
    monkeypatch.setattr(art, "_conn", connect)
    save = lambda: asyncio.run(art.save(None, art.SaveIn(conversation_id="c" * 22, turn=9, item="answer")))
    _as(monkeypatch, FORMER)
    with pytest.raises(HTTPException) as e:
        save()
    assert e.value.status_code == 404 and "gone" in e.value.detail
    assert len(conn.ran) == 1, "refused after reading the conversation, before anything is copied"
    # Still a member: the same call passes the gate (and stops at the turn, which is not there).
    _as(monkeypatch, person(7, ("member", "project:procurement-integrity")))
    with pytest.raises(HTTPException) as e:
        save()
    assert e.value.status_code == 404 and "not in this conversation" in e.value.detail


# ── a left project's saved artifacts go with it (S0a, follow-on) ─────────────

def test_an_artifact_restricted_to_a_left_project_is_closed_to_its_owner(env, monkeypatch):
    from routers import ask_artifacts as art
    spec = importlib.util.spec_from_file_location("askartifacts_for_s0a", os.path.join(_API, "modules/askartifacts.py"))
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    monkeypatch.setattr(art, "aa", real)             # the real owner rule (conftest mocks `modules`)
    row = lambda restricted: {"owner_person_id": 7, "taken_down_at": None, "restricted_to": restricted}
    r = lambda who, restricted: asyncio.run(art.readable(who, row(restricted)))
    assert r(FORMER, None) and r(FORMER, "*"), "open, or NO_PROJECT: the owner's, as before"
    assert r(FORMER, "digital-services"), "still a member"
    assert not r(FORMER, "procurement-integrity"), "a left project's artifact reads as missing"
    assert not r(person(8, ADMIN), None), "someone else's stays missing, admin or not"
    # By id (the chat service's paths): membership is read again now.
    _person_is(monkeypatch, FORMER)
    assert not r(7, "procurement-integrity") and r(7, "digital-services")
    _person_is(monkeypatch, None)                     # a disabled account
    assert not r(7, "digital-services") and r(7, None)


def test_no_route_reads_an_artifact_around_the_membership_rule():
    import glob
    for path in glob.glob(os.path.join(_API, "routers", "*.py")):
        src = open(path).read()
        calls = re.findall(r"aa\.readable\(", src)
        if path.endswith("ask_artifacts.py"):
            assert len(calls) == 1, "only art.readable itself calls aa.readable"
        else:
            assert not calls, f"{os.path.basename(path)} reads an artifact around art.readable"
