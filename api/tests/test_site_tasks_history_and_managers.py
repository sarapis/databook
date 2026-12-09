"""Review 2026-11-20 L10, executed: a task's history names a REMOVED source's ref (a members-only
question's slug, an answer's number) to managers alone; and when the accounts DB cannot say who
a project's managers are, the waiting task's assignee is still told and the miss is an ERROR,
never a silent empty set.

Who a project's managers and members ARE is modules/access's answer over their live grants
(the access model, 2026-11-23): the router names no role. Its old list, `role IN ('reviewer',
'project-admin')`, held no Manager once the migration wrote `manager`.
"""
import asyncio
import logging

import routers.site_tasks as sts


def _source(to=None, frm=None):
    return {"kind": "source", "to": to, "from": frm}


def test_a_removed_sources_ref_is_shown_to_managers_alone():
    removed = _source(frm="waits_on:question:secret-members-question")
    assert sts._value_label(removed, {}, {}, "from") == "waits on a question"
    assert "secret-members-question" not in sts._value_label(removed, {}, {}, "from", labels={})
    assert sts._value_label(removed, {}, {}, "from", manager=True) == "waits on a question (secret-members-question)"
    answer = _source(frm="answer:41")
    assert sts._value_label(answer, {}, {}, "from") == "an answer"
    assert sts._value_label(answer, {}, {}, "from", manager=True) == "an answer (41)"
    # A source the task still has reads its viewer-checked label, as before.
    kept = _source(to="waits_on:question:open")
    assert sts._value_label(kept, {}, {}, labels={"waits_on:question:open": "Q4"}) == "waits on Q4"


class _Conn:
    async def fetch(self, sql, *args):
        return [{"id": 10, "assignee_kind": "person", "assignee": "77"}]


def test_unreadable_managers_still_tell_the_assignee_and_log_an_error(monkeypatch, caplog):
    async def no_accounts():
        raise OSError("accounts down")

    async def ready(conn):
        return None

    told = {}

    async def question_moved(conn, project, slug, move, people, actor):
        told.update(people)
        return sum(len(v) for v in people.values())

    monkeypatch.setattr(sts.useridentity, "_accounts", no_accounts)
    monkeypatch.setattr(sts.st, "ensure_schema", ready)
    monkeypatch.setattr(sts.pn, "question_moved", question_moved)
    assert asyncio.run(sts._managers("p")) is None, "unknown, never an empty set"
    with caplog.at_level(logging.WARNING, logger=sts.logger.name):
        n = asyncio.run(sts.question_moved(_Conn(), "p", "open", "answered", actor=None))
    assert n == 1 and told == {10: {77}}, "the assignee is told"
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert errors and "managers were not told" in errors[0].getMessage()


def _grant(pid, role, scope, name=None):
    return {"id": pid, "display_name": name or f"P{pid}", "public_attribution": False,
            "role": role, "scope": scope, "expires_at": None}


def _accounts_with(rows, seen=None):
    class _Acc:
        async def fetch(self, sql, scope):
            if seen is not None:
                seen.append((sql, scope))
            return rows

    class _Pool:
        def acquire(self):
            class _Ctx:
                async def __aenter__(self):
                    return _Acc()

                async def __aexit__(self, *a):
                    return False
            return _Ctx()

    async def accounts():
        return _Pool()
    return accounts


# One person per shape a grant can take around project "p".
GRANTS = [
    _grant(1, "admin", None),                       # manages everything, told about nothing
    _grant(2, "manager", "project:p"),              # what a Manager holds since 2026-11-23
    _grant(3, "project-admin", "project:p"),
    _grant(4, "reviewer", "project:p"),             # a legacy row still reads as a Manager
    _grant(5, "member", "project:p"),
    _grant(6, "moderator", None),
    _grant(6, "ai", None),
    _grant(7, "ai", None),
    _grant(7, "member", "project:p"),
    _grant(8, "manager", "project:p"),
    _grant(8, "member", "project:p"),               # two grants, one person
]


def test_a_projects_managers_are_whoever_the_access_model_says_manage_it_by_grant(monkeypatch):
    seen = []
    monkeypatch.setattr(sts.useridentity, "_accounts", _accounts_with(GRANTS, seen))
    assert asyncio.run(sts._managers("p")) == {2, 3, 4, 8}
    sql, scope = seen[0]
    assert scope == "project:p" and sts.useridentity.LIVE_GRANT.replace("revoked_at", "g.revoked_at").replace(
        "expires_at", "g.expires_at") in sql and "p.disabled_at IS NULL" in sql
    # A Manager of ANOTHER project is nobody here, whatever the query returned.
    monkeypatch.setattr(sts.useridentity, "_accounts", _accounts_with([_grant(9, "manager", "project:other")]))
    assert asyncio.run(sts._managers("p")) == set()


def test_a_tasks_assignable_members_are_the_projects_members_and_admins(monkeypatch):
    monkeypatch.setattr(sts.useridentity, "_accounts", _accounts_with(GRANTS))
    members = asyncio.run(sts._members("p"))
    assert list(members) == [1, 2, 3, 4, 5, 7, 8], "a moderator or an ai grant alone is no member"
    assert members[5] == ("P5", False)


def test_the_router_names_no_role_and_asks_the_access_model():
    import inspect
    src = inspect.getsource(sts)
    assert "useridentity._access().resolve" in src
    assert "MANAGERS_SQL" not in src and "MEMBERS_SQL" not in src
    for fn in (sts._managers, sts._members):
        assert "PROJECT_GRANTS_SQL" in inspect.getsource(fn) and "_access_by_person" in inspect.getsource(fn)
    assert "g.role," in sts.PROJECT_GRANTS_SQL and "'" not in sts.PROJECT_GRANTS_SQL, "a role is read, never named"


def test_readable_managers_are_told_with_the_assignee(monkeypatch):
    async def ready(conn):
        return None

    told = {}

    async def question_moved(conn, project, slug, move, people, actor):
        told.update(people)
        return 2

    monkeypatch.setattr(sts.useridentity, "_accounts", _accounts_with([_grant(5, "manager", "project:p")]))
    monkeypatch.setattr(sts.st, "ensure_schema", ready)
    monkeypatch.setattr(sts.pn, "question_moved", question_moved)
    assert asyncio.run(sts.question_moved(_Conn(), "p", "open", "answered", actor=None)) == 2
    assert told == {10: {5, 77}}
