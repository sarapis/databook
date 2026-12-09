"""A task WAITS ON a question, and a question shows what answering it moves
(docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.1, §4.2, §4.6; PR 2 of its sequence).

Pins: a source's role (`from`, `waits_on`), a question only, never the made-from source; a
task waiting on a members-only question is members-only (the one read rule, unchanged);
only `from` sources tell answerers; a question's first answer tells the assignee and the
managers of each open task waiting on it, once, never the person who answered; "Affects"
shows only a public Databook page on the allowlist; every path that publishes an answer
tells. Against a throwaway Postgres (SITE_TASKS_TEST_PG_DSN or ASK_TEST_PG_DSN) where it
needs one, including the move of a table made before roles existed.
"""
import asyncio
import importlib.util
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.dirname(HERE)


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


ps = _load("projectsites")
sc = _load("sitecomments")
pn = _load("personnotices")
st = _load("sitetasks")
for _n in ("projectsites", "sitecomments", "personnotices", "sitetasks"):
    sys.modules.pop(_n, None)

ROUTER = open(os.path.join(API, "routers", "site_tasks.py")).read()
SITES = open(os.path.join(API, "routers", "project_sites.py")).read()
CONNECTOR = open(os.path.join(API, "routers", "site_connector.py")).read()

MANIFEST = {
    "project": {"slug": "p", "read": "public", "tasks": "on"},
    "docs": [{"slug": "start", "title": "Start"}],
    "questions": [{"slug": "open", "number": 1, "audience": "public", "doc": "start"},
                  {"slug": "other", "number": 2, "audience": "public", "doc": "start"},
                  {"slug": "ours", "number": 3, "audience": "members", "doc": "start"}],
}


def view(member=False, manager=False):
    return ps.for_viewer("p", MANIFEST, {}, member=member, manager=manager)["manifest"]


# ── pure rules ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url,label", [
    ("/t/56058/overview", "the Titles explorer"),
    ("/finances/budget/agency/170010312?tab=plans", "the Budget explorer"),
    ("/finances/revenue", "Finances"),
    ("/glossary#pay-class", "the Glossary"),
    ("/sites/p/exams#promotion-alone", "this project's site"),
    ("/sites/other-project/x", None),          # another site, maybe private
    ("https://example.org/x", None),           # outside Databook
    ("//evil.example/t/1", None),
    ("/admin/security", None),
    ("/my/notifications", None),
    ("/review/org-matching", None),
    ("/financesx", None),
    ("/t/1?token=abc", None),
    ("", None),
    (None, None),
])
def test_affects_shows_only_a_public_page_on_the_allowlist(url, label):
    got = st.affects(url, "p")
    assert (got or {}).get("label") == label
    if got:
        assert got["url"] == url


def test_a_role_is_from_or_waits_on_and_only_a_question_waits():
    async def run():
        for raw in ({"kind": "answer", "ref": "12", "role": "waits_on"}, {"kind": "decision", "ref": "x", "role": "waits_on"},
                    {"kind": "question", "ref": "Q1", "role": "blocks"}):
            with pytest.raises(st.Invalid):
                await st._resolve(None, "p", view(), raw)
        s = await st._resolve(None, "p", view(), {"kind": "question", "ref": "Q1", "role": "waits_on"})
        assert s["role"] == "waits_on" and s["target_id"] == "open"
        assert st.source_label_key(s) == "waits_on:question:open"
        assert st._key(s) != st._key({**s, "role": "from"}), "the same question may be both a source and waited on"
    asyncio.run(run())


def test_waiting_and_from_questions_are_kept_apart():
    t = {"sources": [{"kind": "request", "made_from": True, "role": "from"},
                     {"kind": "question", "target_kind": "question", "target_id": "open", "role": "waits_on"},
                     {"kind": "answer", "target_kind": "question", "target_id": "other", "comment_id": 4, "role": "from"}]}
    assert st.question_slugs(t) == ["other"]
    assert st.waiting_slugs(t) == ["open"]


def test_waiting_on_a_members_only_question_makes_the_task_members_only():
    t = {"sources": [{"kind": "request", "made_from": True},
                     {"kind": "question", "target_kind": "question", "target_id": "ours", "role": "waits_on"}]}
    assert not st.visible(t, view())
    assert st.visible(t, view(member=True))


def test_only_from_sources_tell_answerers():
    assert "WHERE s.task_id = $1 AND s.role = 'from'" in pn._RECIPIENTS


def test_every_path_that_publishes_an_answer_tells_the_waiting_tasks():
    assert "await sts.first_answer(conn, project, saved[\"target_id\"], saved[\"id\"], person.id)" in SITES
    assert "await sts.first_answer(conn, project, saved[\"target_id\"], saved[\"id\"], person.id)" in CONNECTOR


def test_the_refs_door_names_a_page_only_through_the_one_rule():
    body = ROUTER[ROUTER.index("async def task_refs"):]
    body = body[:body.index("\n@router")]
    assert "page = st.affects(t.get(\"outcome_url\"), project)" in body
    assert body.count("outcome_url") == 1, "the refs door never passes a raw outcome_url"


def test_a_waiting_notice_is_its_own_kind_with_its_own_label():
    assert "waiting_question_moved" in pn.KINDS and "waiting_question_moved" in pn.KIND_LABELS
    assert "'waiting_question_moved'" in pn.DDL and "'waiting'" in pn.DDL


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")
MGR = {"member": True, "manager": True}


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS person_notice, person_notice_pref, project_site_task_source, "
                    "project_site_task_seen, project_site_task_event, project_site_task, project_site_comment, "
                    "project_site_suspension")
    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    st._ready = sc._ready = pn._ready = False
    return c


async def _answer(c, slug, person, status="published"):
    await sc.ensure_schema(c)
    return await c.fetchval(
        "INSERT INTO project_site_comment (project, target_kind, target_id, person_id, body, status) "
        "VALUES ('p', 'question', $1, $2, 'an answer', $3) RETURNING id", slug, person, status)


@pg
def test_a_task_waits_on_a_question_beside_what_it_comes_from():
    async def run():
        c = await _fresh()
        try:
            v = view(member=True, manager=True)
            with pytest.raises(st.Invalid):
                await st.create(c, "p", 5, MGR, v, {"title": "x", "source": {"kind": "question", "ref": "Q1", "role": "waits_on"}})
            t = await st.create(c, "p", 5, MGR, v, {"title": "Show the band", "source": {"kind": "question", "ref": "Q1"},
                                                    "sources": [{"kind": "question", "ref": "Q1", "role": "waits_on"}]})
            assert st.question_slugs(t) == ["open"] and st.waiting_slugs(t) == ["open"]
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "add_sources": [{"kind": "question", "ref": "Q2", "role": "waits_on"}]}, view=v)
            assert st.waiting_slugs(t) == ["open", "other"]
            evs = await st.events(c, t["id"])
            assert any(e["kind"] == "source" and e.get("to") == "waits_on:question:other" for e in evs)
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "remove_sources": [{"kind": "question", "ref": "Q1", "role": "waits_on"}]}, view=v)
            assert st.waiting_slugs(t) == ["other"] and st.question_slugs(t) == ["open"], "the made-from Q1 stays"
            # an outcome_url while open is "the page this will change"
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"], "outcome_url": "/t/56058/overview"})
            assert t["outcome_url"] == "/t/56058/overview" and t["status"] == "open"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_answerers_of_a_question_a_task_only_waits_on_are_not_told_it_was_made():
    async def run():
        c = await _fresh()
        try:
            await _answer(c, "open", 7)
            await _answer(c, "other", 8)
            v = view(member=True, manager=True)
            t = await st.create(c, "p", 5, MGR, v, {"title": "x", "source": {"kind": "question", "ref": "Q2"},
                                                    "sources": [{"kind": "question", "ref": "Q1", "role": "waits_on"}]})
            told = {r["person_id"] for r in await c.fetch("SELECT person_id FROM person_notice WHERE task_id = $1", t["id"])}
            assert told == {8}, "Q2's answerer (made from) is told; Q1's (waited on) is not"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_question_moving_tells_each_person_once_and_never_the_actor():
    async def run():
        c = await _fresh()
        try:
            v = view(member=True, manager=True)
            t = await st.create(c, "p", 5, MGR, v, {"title": "x", "source": {"kind": "request"},
                                                    "sources": [{"kind": "question", "ref": "Q1", "role": "waits_on"}]})
            n = await pn.question_moved(c, "p", "open", "answered", {t["id"]: {5, 9, 11}}, actor=11)
            assert n == 2
            assert await pn.question_moved(c, "p", "open", "answered", {t["id"]: {5, 9}}, actor=None) == 0, "once"
            assert await pn.question_moved(c, "p", "open", "resolved", {t["id"]: {5}}, actor=None) == 1, "a new move"
            rows = await c.fetch("SELECT person_id, kind, reason, occurrence FROM person_notice "
                                 "WHERE kind = 'waiting_question_moved' ORDER BY person_id, occurrence")
            assert [(r["person_id"], r["occurrence"]) for r in rows] == [(5, "answered:open"), (5, "resolved:open"), (9, "answered:open")]
            assert {r["reason"] for r in rows} == {"waiting"}
            with pytest.raises(ValueError):
                await pn.question_moved(c, "p", "open", "reopened", {t["id"]: {5}}, actor=None)
            mine = await pn.of_person(c, 9, "p")
            assert mine[0]["occurrence"] == "answered:open"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_source_table_from_before_roles_moves_with_every_row_from():
    async def run():
        c = await _fresh()
        try:
            # the table as it stood before 2026-11-15: no role, one unique key per (task, kind, ref)
            await c.execute("""CREATE TABLE project_site_task (id bigserial PRIMARY KEY, project text NOT NULL, number int NOT NULL,
                title text NOT NULL, body text NOT NULL DEFAULT '', status text NOT NULL DEFAULT 'open',
                assignee_kind text, assignee text, source_kind text NOT NULL, source_ref text, source_anchor text,
                target_kind text, target_id text, comment_id bigint, links jsonb NOT NULL DEFAULT '[]'::jsonb,
                created_by bigint NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now(), closed_at timestamptz, UNIQUE (project, number))""")
            await c.execute("""CREATE TABLE project_site_task_source (id bigserial PRIMARY KEY,
                task_id bigint NOT NULL REFERENCES project_site_task(id), project text NOT NULL, kind text NOT NULL,
                ref text, anchor text, target_kind text, target_id text, comment_id bigint,
                made_from boolean NOT NULL DEFAULT false, added_by bigint NOT NULL, added_at timestamptz NOT NULL DEFAULT now())""")
            await c.execute("CREATE UNIQUE INDEX uq_project_site_task_source ON project_site_task_source (task_id, kind, coalesce(ref, ''))")
            tid = await c.fetchval("INSERT INTO project_site_task (project, number, title, source_kind, source_ref, target_kind, "
                                   "target_id, created_by) VALUES ('p', 1, 't', 'question', 'open', 'question', 'open', 5) RETURNING id")
            await c.execute("INSERT INTO project_site_task_source (task_id, project, kind, ref, target_kind, target_id, made_from, added_by) "
                            "VALUES ($1, 'p', 'question', 'open', 'question', 'open', true, 5)", tid)
            await st.ensure_schema(c)
            assert await c.fetchval("SELECT role FROM project_site_task_source WHERE task_id = $1", tid) == "from"
            assert not await c.fetchval("SELECT 1 FROM pg_indexes WHERE indexname = 'uq_project_site_task_source'")
            t = await st.task(c, "p", 1)
            v = view(member=True, manager=True)
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "add_sources": [{"kind": "question", "ref": "Q1", "role": "waits_on"}]}, view=v)
            assert st.waiting_slugs(t) == ["open"] and st.question_slugs(t) == ["open"]
            import asyncpg
            with pytest.raises(asyncpg.CheckViolationError):
                await c.execute("INSERT INTO project_site_task_source (task_id, project, kind, ref, role, added_by) "
                                "VALUES ($1, 'p', 'answer', '4', 'waits_on', 5)", tid)
        finally:
            await c.close()
    asyncio.run(run())
