"""Delete your account, the api's half (owner, 2026-12-04; routers/account_delete.py).

Pins: what is PUBLISHED stays (annotations accepted or counted, task answers counted or
accepted, published site answers and comments), credited by id, and the credit a deleted
person's row then carries reads "a former contributor"; everything private or waiting goes
(other submissions, team and hidden comments, follows with their address, deliveries and
reader row, suggestions made, notices); page reports stay, no one's; another person's rows
are untouched. The endpoint is the token's person only (401 without one), refused while
viewing as someone (403, nothing touched), and a failure is a 503 that says so. Each store is
changed through its owner: the router holds no SQL. The Authentik flow the app sends the
person to deletes only the signed-in, unprivileged user, after they type DELETE.
Against a throwaway Postgres where it needs one.
"""
import asyncio
import importlib.util
import json
import os
import re
import sys
import types

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.dirname(HERE)
ROOT = os.path.dirname(API)


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


_NAMES = ("taskanswers", "annotate", "sitecomments", "personnotices", "siterecommend", "pagereports", "follows")
_saved = {n: sys.modules.get(n) for n in _NAMES}
ta = _load("taskanswers")
an = _load("annotate")
sc = _load("sitecomments")
pn = _load("personnotices")
sr = _load("siterecommend")
pr = _load("pagereports")
fl = _load("follows")
for _n, _m in _saved.items():
    if _m is None:
        sys.modules.pop(_n, None)
    else:
        sys.modules[_n] = _m


def _src(*parts):
    return open(os.path.join(ROOT, *parts)).read()


ROUTER = _src("api", "routers", "account_delete.py")
MAIN = _src("api", "main.py")
DELETION_PHP = _src("app", "app", "Identity", "AccountDeletion.php")


# ── the shape of it (source) ─────────────────────────────────────────────────

def test_the_router_is_registered():
    assert "from routers.account_delete import router as account_delete_router" in MAIN
    assert "app.include_router(account_delete_router)" in MAIN


def test_the_router_changes_each_store_only_through_its_owner():
    """No SQL in the router: every table is written by the module that owns it."""
    code = re.sub(r'"""[\s\S]*?"""', "", ROUTER)
    for word in ("DELETE ", "UPDATE ", "INSERT ", "SELECT ", "execute(", "fetch("):
        assert word not in code, word
    for call in ("annotate.forget_person(conn, person.id)", "ta.forget_person(conn, person.id)",
                 "sitecomments.forget_person(conn, person.id)", "pagereports.unlink_person(conn, person.id)",
                 "siterecommend.forget_recommender(conn, person.id)", "personnotices.forget_person(conn, person.id)",
                 "follows.forget_person(person)", "ask.forget_person(person_id, account=True)"):
        assert call in ROUTER, call


def test_what_is_kept_is_what_was_published():
    assert set(an.KEPT_ON_DELETE) == {"accepted", "counted"}
    assert set(ta.KEPT_ON_DELETE) == {"accepted", "counted"}


# ── the credit a deleted person's row carries ────────────────────────────────

class _Accounts:
    def __init__(self, rows):
        self.rows = rows

    async def fetch(self, sql, ids):
        return [r for r in self.rows if r["id"] in ids]


def _credit_word():
    return re.search(r"const CREDIT = '([^']+)'", DELETION_PHP).group(1)


def test_a_deleted_persons_kept_work_is_credited_to_a_former_contributor():
    """People::scrub writes AccountDeletion::CREDIT as the display name with attribution on,
    so every reader that credits by person id (annotate.credits, the site comments, the
    public evals) shows it with no reader of its own to change."""
    assert _credit_word() == "a former contributor"
    scrub = _src("app", "app", "Identity", "People.php")
    scrub = scrub[scrub.index("public function scrub("):]
    assert "'display_name' => AccountDeletion::CREDIT" in scrub and "'public_attribution' => true" in scrub
    rows = [{"id": 7, "display_name": _credit_word(), "public_attribution": True},   # deleted, scrubbed
            {"id": 8, "display_name": "Jo Doe", "public_attribution": False}]        # someone else
    got = asyncio.run(an.credits(_Accounts(rows), [7, 8]))
    assert got == {7: "a former contributor", 8: an.ANONYMOUS_CREDIT}


# ── the endpoint ─────────────────────────────────────────────────────────────

@pytest.fixture
def ep(monkeypatch):
    import routers.account_delete as r
    calls = []

    def owner(name, result):
        async def f(*a, **k):
            calls.append((name, a))
            if state.get("boom") == name:
                raise RuntimeError("db gone")
            return result
        return f

    state = {"person": types.SimpleNamespace(id=7, email="jo@example.org"), "calls": calls, "closed": False}

    class Conn:
        async def close(self):
            state["closed"] = True

    async def conn():
        return Conn()

    async def gate(request, role, scope=None, project=None):
        assert role == "person"
        return {"id": None}, state["person"]

    monkeypatch.setattr(r, "gate", gate)
    monkeypatch.setattr(r, "_conn", conn)
    monkeypatch.setattr(r, "annotate", types.SimpleNamespace(forget_person=owner("annotate", {"deleted": 1})))
    monkeypatch.setattr(r, "ta", types.SimpleNamespace(forget_person=owner("ta", {"deleted": 2})))
    monkeypatch.setattr(r, "sitecomments", types.SimpleNamespace(forget_person=owner("sitecomments", {"deleted": 3})))
    monkeypatch.setattr(r, "pagereports", types.SimpleNamespace(unlink_person=owner("pagereports", 4)))
    monkeypatch.setattr(r, "siterecommend", types.SimpleNamespace(forget_recommender=owner("siterecommend", {"deleted": 5})))
    monkeypatch.setattr(r, "personnotices", types.SimpleNamespace(forget_person=owner("personnotices", 6)))
    monkeypatch.setattr(r, "_follows", owner("follows", 7))
    monkeypatch.setattr(r, "_ask", owner("ask", {"deleted": 8}))
    state["r"] = r
    return state


def _req(viewing_as=False):
    return types.SimpleNamespace(state=types.SimpleNamespace(viewing_as=viewing_as), headers={})


def test_the_databook_part_runs_every_owner_for_the_tokens_person(ep):
    resp = asyncio.run(ep["r"].forget_mine(_req()))
    body = json.loads(resp.body)
    assert resp.status_code == 200 and body["ok"] is True
    assert resp.headers["cache-control"] == "private, no-store"
    assert [c[0] for c in ep["calls"]] == ["annotate", "ta", "sitecomments", "pagereports", "siterecommend",
                                           "personnotices", "follows", "ask"]
    assert all(any(x == 7 or getattr(x, "id", None) == 7 for x in c[1]) for c in ep["calls"])
    assert body["deleted"]["follows"] == 7 and ep["closed"]


def test_no_person_is_401(ep):
    from fastapi import HTTPException
    ep["person"] = None
    with pytest.raises(HTTPException) as e:
        asyncio.run(ep["r"].forget_mine(_req()))
    assert e.value.status_code == 401 and ep["calls"] == []


def test_viewing_as_someone_is_refused_and_touches_nothing(ep):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        asyncio.run(ep["r"].forget_mine(_req(viewing_as=True)))
    assert e.value.status_code == 403 and ep["calls"] == []


def test_a_failure_is_a_503_and_logged_as_an_error(ep, caplog):
    from fastapi import HTTPException
    ep["boom"] = "sitecomments"
    with caplog.at_level("ERROR"):
        with pytest.raises(HTTPException) as e:
            asyncio.run(ep["r"].forget_mine(_req()))
    assert e.value.status_code == 503 and ep["closed"]
    assert any("[account-delete]" in m.getMessage() and "db gone" in m.getMessage() for m in caplog.records)


# ── follows: by id and by address, deliveries, reader row ────────────────────

def test_follows_forget_by_id_and_by_the_address_hash(monkeypatch):
    import routers.follows as rf
    seen = []

    class Tx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class Conn:
        def transaction(self):
            return Tx()

        async def fetch(self, sql, *args):
            seen.append((sql, args))
            return [{"id": 11, "legacy_title_follow_id": 3}, {"id": 12, "legacy_title_follow_id": None}]

        async def execute(self, sql, *args):
            seen.append((sql, args))

        async def close(self):
            seen.append(("close", ()))

    async def conn():
        return Conn()

    stopped = []

    async def stop_legacy(c, ids):
        stopped.extend(ids)

    monkeypatch.setattr(rf, "fl", fl)
    monkeypatch.setattr(rf, "_conn", conn)
    monkeypatch.setattr(rf, "_key", lambda: b"k" * 32)
    monkeypatch.setattr(rf, "_stop_legacy", stop_legacy)
    n = asyncio.run(rf.forget_person(types.SimpleNamespace(id=7, email="Jo@Example.org")))
    ehash = fl.email_hash(b"k" * 32, "Jo@Example.org")
    assert n == 2
    assert (fl.FORGET_PERSON_SQL, (7, ehash)) in seen
    assert (fl.FORGET_DELIVERIES_SQL, ([11, 12],)) in seen
    assert (fl.FORGET_READER_SQL, (ehash,)) in seen
    assert stopped == [3, None] and seen[-1][0] == "close"


# ── the Authentik flow (deploy/authentik/blueprints/databook-account-delete.yaml) ──

BP = os.path.join(ROOT, "deploy", "authentik", "blueprints")


class _Loader(yaml.SafeLoader):
    pass


_Loader.add_constructor("!KeyOf", lambda l, n: ("KeyOf", l.construct_scalar(n)))
_Loader.add_constructor("!Find", lambda l, n: ("Find", l.construct_sequence(n)))
_Loader.add_constructor("!Env", lambda l, n: ("Env", l.construct_scalar(n)))


def _flow():
    return yaml.load(open(os.path.join(BP, "databook-account-delete.yaml")), Loader=_Loader)["entries"]


def _run_policy(expr, **ns):
    body = "def _p():\n" + "\n".join("    " + line for line in expr.splitlines())
    scope = dict(ns)
    exec(body, scope)
    return scope["_p"]()


def test_the_flow_is_the_apps_and_needs_the_signed_in_person():
    flow = next(e for e in _flow() if e["model"] == "authentik_flows.flow")
    assert flow["identifiers"]["slug"] == re.search(r"DELETE_FLOW = '([^']+)'", DELETION_PHP).group(1)
    assert flow["attrs"]["designation"] == "unenrollment"
    assert flow["attrs"]["authentication"] == "require_authenticated"


def test_the_typed_word_is_checked_by_authentik_not_only_the_browser():
    entries = _flow()
    prompt = next(e for e in entries if e["model"] == "authentik_stages_prompt.promptstage")
    typed = next(e for e in entries if e.get("id") == "p-delete-typed")
    assert prompt["attrs"]["validation_policies"] == [("KeyOf", "p-delete-typed")]
    expr = typed["attrs"]["expression"]
    said = []
    for value, ok in (("DELETE", True), (" DELETE ", True), ("delete", False), ("", False), (None, False)):
        req = types.SimpleNamespace(context={"prompt_data": {"confirm": value}})
        assert _run_policy(expr, request=req, ak_message=said.append) is ok, value


def test_the_user_is_deleted_only_after_the_prompt_and_never_a_privileged_one():
    entries = _flow()
    binds = sorted((e for e in entries if e["model"] == "authentik_flows.flowstagebinding"),
                   key=lambda e: e["identifiers"]["order"])
    assert [b["identifiers"]["stage"] for b in binds] == [("KeyOf", "s-delete-prompt"), ("KeyOf", "s-delete-user")]
    delete = binds[-1]
    assert delete["attrs"] == {"evaluate_on_plan": False, "re_evaluate_policies": True}
    [gate] = [e for e in entries if e["model"] == "authentik_policies.policybinding"]
    assert gate["identifiers"]["target"] == ("KeyOf", "b-delete-user")
    expr = next(e for e in entries if e.get("id") == "p-delete-not-privileged")["attrs"]["expression"]

    def member(groups):
        return lambda user, name__in: bool(set(groups) & set(name__in))

    plain = types.SimpleNamespace(pk=1, is_active=True)
    req = types.SimpleNamespace(context={}, user=plain)
    assert _run_policy(expr, request=req, ak_is_group_member=member([])) is True
    for g in ("databook-admins", "databook-reviewers"):
        assert _run_policy(expr, request=req, ak_is_group_member=member([g])) is False, g
    nobody = types.SimpleNamespace(context={}, user=types.SimpleNamespace(pk=None, is_active=False))
    assert _run_policy(expr, request=nobody, ak_is_group_member=member([])) is False


def test_the_apps_service_account_still_may_not_change_or_delete_users():
    for name in os.listdir(BP):
        src = open(os.path.join(BP, name)).read()
        assert "authentik_core.change_user" not in src and "authentik_core.delete_user" not in src, name


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")
ME, OTHER = 7, 8


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS annotation_overlay, annotation_submission, task_answer, project_site_comment, "
                    "project_site_suspension, person_notice, person_notice_pref, project_site_recommendation, "
                    "recommendation_optout, page_report, contract_message, follow, follow_event, follow_delivery, "
                    "follow_reader, follow_state CASCADE")
    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    an._schema_ready = False
    ta._SCHEMA_READY = False
    sc._ready = pn._ready = sr._ready = False
    await an.ensure_schema(c)
    await ta.ensure_schema(c)
    await sc.ensure_schema(c)
    await pn.ensure_schema(c)
    await sr.ensure_schema(c)
    for stmt in pr.DDL:
        await c.execute(stmt)
    for stmt in [s.strip() for s in fl.DDL.split(";") if s.strip()]:
        await c.execute(stmt)
    return c


async def _seed(c, who):
    for status in ("pending", "accepted", "rejected", "counted", "dismissed"):
        await c.execute("INSERT INTO annotation_submission (target_kind, target_id, field, kind, person_id, status) "
                        "VALUES ('contract', $2, 'note', 'note', $1, $3)", who, f"{who}-{status}", status)
    for status in ("pending", "counted", "accepted", "rejected", "superseded"):
        await c.execute("INSERT INTO task_answer (queue, item_id, person_id, verb, status) VALUES ('q', $2, $1, 'yes', $3)",
                        who, f"{who}-{status}", status)
    for status in ("published", "team", "hidden"):
        await c.execute("INSERT INTO project_site_comment (project, target_kind, target_id, person_id, body, status) "
                        "VALUES ('p', 'question', '1', $1, 'hi', $2)", who, status)
    await c.execute("INSERT INTO person_notice (person_id, project, kind, task_id, reason) VALUES ($1, 'p', 'task_made', 1, 'answer')", who)
    await c.execute("INSERT INTO person_notice_pref (person_id, kind, delivery) VALUES ($1, '*', 'off')", who)
    await c.execute("INSERT INTO page_report (message, person_id, page_path) VALUES ('wrong', $1, '/t/1')", who)
    await c.execute("INSERT INTO follow (kind, target, person_id, email, email_hash) VALUES ('title', '1', $1, 'a@x.org', $2)",
                    who, f"h{who}")
    await c.execute("INSERT INTO follow (kind, target, email, email_hash) VALUES ('title', '2', 'a@x.org', $1)", f"h{who}")
    await c.execute("INSERT INTO follow_delivery (follow_id, event_id, mode) SELECT id, 1, 'digest' FROM follow "
                    "WHERE email_hash = $1", f"h{who}")
    await c.execute("INSERT INTO follow_reader (email_hash) VALUES ($1)", f"h{who}")


async def _rec(c, who, state, parent=None):
    return await c.fetchval(
        "INSERT INTO project_site_recommendation (project, slug, number, recommender_id, parent_id, email, email_hash, "
        "name, note, state, token_hash) VALUES ('p', 'q', 1, $1, $2, 'them@x.org', 'eh', 'Them', 'a note', $3, "
        "md5(random()::text)) RETURNING id", who, parent, state)


@pg
def test_published_work_stays_private_work_goes_and_another_person_is_untouched():
    async def run():
        c = await _fresh()
        try:
            await _seed(c, ME)
            await _seed(c, OTHER)
            # A pending submission an overlay still names is the public record's: it stays.
            named = await c.fetchval("SELECT id FROM annotation_submission WHERE person_id = $1 AND status = 'dismissed'", ME)
            await c.execute("INSERT INTO annotation_overlay (target_kind, target_id, field, value, provenance, "
                            "submission_id, contributed_by, decided_by) VALUES ('contract', 'x', 'note', '{}', "
                            "'volunteer', $1, $2, 'r')", named, ME)
            await c.execute("UPDATE annotation_overlay SET body = 'kept note' WHERE submission_id = $1", named)
            before_other = {t: await c.fetchval(f"SELECT count(*) FROM {t} WHERE person_id = $1", OTHER)
                            for t in ("annotation_submission", "task_answer", "project_site_comment", "person_notice",
                                      "page_report", "follow")}

            assert await an.forget_person(c, ME) == {"deleted": 2}
            assert await ta.forget_person(c, ME) == {"deleted": 3}
            assert await sc.forget_person(c, ME) == {"deleted": 2}
            assert await pr.unlink_person(c, ME) == 1
            assert await pn.forget_person(c, ME) == 1
            async with c.transaction():
                rows = await c.fetch(fl.FORGET_PERSON_SQL, ME, f"h{ME}")
                await c.execute(fl.FORGET_DELIVERIES_SQL, [r["id"] for r in rows])
                await c.execute(fl.FORGET_READER_SQL, f"h{ME}")
            assert len(rows) == 2, "by id, and by the address hash"

            kept = lambda t, col="status": c.fetch(f"SELECT {col} FROM {t} WHERE person_id = $1 ORDER BY 1", ME)
            assert [r["status"] for r in await kept("annotation_submission")] == ["accepted", "counted", "dismissed"]
            assert [r["status"] for r in await kept("task_answer")] == ["accepted", "counted"]
            assert [r["status"] for r in await kept("project_site_comment")] == ["published"]
            assert await c.fetchval("SELECT count(*) FROM person_notice WHERE person_id = $1", ME) == 0
            assert await c.fetchval("SELECT count(*) FROM person_notice_pref WHERE person_id = $1", ME) == 0
            assert await c.fetchval("SELECT count(*) FROM page_report WHERE person_id IS NULL") == 1, "the report stays, no one's"
            assert await c.fetchval("SELECT count(*) FROM follow WHERE email_hash = $1", f"h{ME}") == 0
            assert await c.fetchval("SELECT count(*) FROM follow_delivery d WHERE NOT EXISTS "
                                    "(SELECT 1 FROM follow f WHERE f.id = d.follow_id)") == 0
            assert await c.fetchval("SELECT count(*) FROM follow_reader WHERE email_hash = $1", f"h{ME}") == 0

            after_other = {t: await c.fetchval(f"SELECT count(*) FROM {t} WHERE person_id = $1", OTHER) for t in before_other}
            assert after_other == before_other
            assert await c.fetchval("SELECT count(*) FROM follow_reader WHERE email_hash = $1", f"h{OTHER}") == 1
            assert await c.fetchval("SELECT count(*) FROM follow WHERE email_hash = $1", f"h{OTHER}") == 2
            # The kept note, on the public contract payload, once the accounts row is scrubbed
            # (People::scrub writes exactly these two columns).
            await c.execute("DROP TABLE IF EXISTS person")
            await c.execute("CREATE TABLE person (id bigint PRIMARY KEY, display_name text, public_attribution boolean)")
            await c.execute("INSERT INTO person VALUES ($1, $2, true), ($3, 'Jo Doe', true)", ME, _credit_word(), OTHER)
            public = await an.for_contracts(c, ["x"], c)
            assert [n["credit"] for n in public["x"]["notes"]] == ["a former contributor"]
            await c.execute("DROP TABLE person")
            # Twice is the same as once: the app may simply try again.
            assert await an.forget_person(c, ME) == {"deleted": 0}
            assert await ta.forget_person(c, ME) == {"deleted": 0}
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_the_suggestions_they_made_go_and_a_link_in_someone_elses_chain_keeps_nothing_of_the_person_suggested():
    async def run():
        c = await _fresh()
        try:
            leaf = await _rec(c, ME, "sent")
            parent = await _rec(c, ME, "ready")
            child = await _rec(c, OTHER, "sent", parent=parent)      # someone passed it on
            theirs = await _rec(c, OTHER, "ready")
            assert await sr.forget_recommender(c, ME) == {"deleted": 1, "scrubbed": 1}
            assert await c.fetchval("SELECT count(*) FROM project_site_recommendation WHERE id = $1", leaf) == 0
            row = await c.fetchrow("SELECT name, email, note, state FROM project_site_recommendation WHERE id = $1", parent)
            assert dict(row) == {"name": None, "email": None, "note": None, "state": "revoked"}
            for rid in (child, theirs):
                row = await c.fetchrow("SELECT name, email FROM project_site_recommendation WHERE id = $1", rid)
                assert dict(row) == {"name": "Them", "email": "them@x.org"}
        finally:
            await c.close()
    asyncio.run(run())
