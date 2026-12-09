"""A question's resolution (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.3; CONTRIBUTION-LOOP-PLAN §3; PR 3).

Pins: the text and its citations are checked (only this question's published answers, only
tasks the manager can read); managers only; every change is an event and a reopen keeps the
history; the ONE read folds a resolution into the live manifest for every reader, keeps a
question resolved in its content as it is, and never shows one the viewer may not see;
resolving tells each answerer once (not the manager), and again only after a reopen; the
digest carries it from a site with tasks off. Against a throwaway Postgres where it needs one.
"""
import asyncio
import datetime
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
sr = _load("siteresolve")
for _n in ("projectsites", "sitecomments", "personnotices", "siteresolve"):
    sys.modules.pop(_n, None)


def _src(*parts):
    return open(os.path.join(API, *parts)).read()


SITES, QUESTIONS, TASKS, NOTICES, MAIN = (_src("routers", "project_sites.py"), _src("routers", "site_questions.py"),
                                          _src("routers", "site_tasks.py"), _src("routers", "person_notices.py"),
                                          _src("main.py"))
MGR = {"member": True, "manager": True}

MANIFEST = {
    "project": {"slug": "p", "read": "public"},
    "docs": [{"slug": "start", "title": "Start"}],
    "questions": [{"slug": "open", "number": 1, "audience": "public", "doc": "start"},
                  {"slug": "passage", "number": 2, "audience": "public", "doc": "start", "resolved": "#answer"},
                  {"slug": "ours", "number": 3, "audience": "members", "doc": "start"}],
}
NOW = datetime.datetime(2026, 11, 15, 12, tzinfo=datetime.timezone.utc)


def _row(slug, text="Decided.", cites=None):
    return {"slug": slug, "text": text, "cites": cites or [], "resolved_at": NOW}


# ── pure rules ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text,cites,why", [
    ("", [], "say what was decided"),
    ("x" * 601, [], "at most 600"),
    ("ok", [{"kind": "answer", "ref": 99}], "not a published answer"),
    ("ok", [{"kind": "task", "ref": 9}], "no task T9"),
    ("ok", [{"kind": "decision", "ref": 1}], "an answer"),
    ("ok", ["T1"], "an answer or a task"),
])
def test_a_resolution_is_refused_when_it_says_nothing_or_cites_what_it_may_not(text, cites, why):
    with pytest.raises(sr.Invalid, match=why):
        sr.check(text, cites, answer_ids=[4, 5], task_numbers=[1, 2])


def test_a_resolution_keeps_each_citation_once_in_order():
    text, cites = sr.check("  Use the  published band. ", [{"kind": "answer", "ref": "5"}, {"kind": "task", "ref": "T2"},
                                                           {"kind": "answer", "ref": 5}], [4, 5], [1, 2])
    assert text == "Use the published band."
    assert cites == [{"kind": "answer", "ref": 5}, {"kind": "task", "ref": 2}]


def test_the_one_read_folds_a_resolution_in_and_keeps_a_passage_resolution():
    out = sr.apply(MANIFEST, [_row("open", cites='[{"kind": "answer", "ref": 4}]'), _row("passage")])
    q1, q2, q3 = out["questions"]
    assert q1["resolution"] == {"text": "Decided.", "cites": [{"kind": "answer", "ref": 4}], "resolved_at": NOW.isoformat()}
    assert q1["resolved"] == "/questions/1", "the slot every reader asks is filled"
    assert q2["resolved"] == "#answer", "a question resolved in its content keeps its passage"
    assert "resolution" not in q3
    assert "resolution" not in MANIFEST["questions"][0] and not MANIFEST["questions"][0].get("resolved"), "a copy"
    assert sr.apply(MANIFEST, []) is MANIFEST


def test_a_resolution_counts_and_hides_as_its_question_does():
    out = sr.apply(MANIFEST, [_row("open"), _row("ours")])
    public = ps.for_viewer("p", out, {}, member=False)["manifest"]
    assert [q["slug"] for q in public["questions"] if q.get("resolution")] == ["open"], "a members-only one is not shown"
    assert public["counts"]["open"] == 0 and public["counts"]["resolved"] == 2
    member = ps.for_viewer("p", out, {}, member=True)["manifest"]
    assert [q["slug"] for q in member["questions"] if q.get("resolution")] == ["open", "ours"]


def test_every_reader_of_the_live_site_gets_resolutions():
    live = SITES[SITES.index("async def _live"):SITES.index("def _payload")]
    assert "siteresolve.rows_of(conn, project)" in live and "siteresolve.apply(" in live
    index = SITES[SITES.index("async def projects"):SITES.index("async def _access")]
    assert "siteresolve.rows_for(" in index and "siteresolve.apply(" in index, "the /sites cards count open questions too"


def test_resolving_is_managers_only_and_tells_the_answerers_and_the_waiting_tasks():
    assert "app.include_router(site_questions_router)" in MAIN
    assert 'if not access["manager"]:' in QUESTIONS
    body = QUESTIONS[QUESTIONS.index("async def resolve"):QUESTIONS.index("async def reopen")]
    assert 'if out["first"]:' in body, "told once, when it is first resolved, not on an edit"
    assert "pn.question_resolved(" in body and 'sts.question_moved(conn, s["project"], s["slug"], "resolved"' in body


def test_the_digest_carries_a_question_notice_from_a_site_with_tasks_off():
    view = NOTICES[NOTICES.index("async def _site_view"):NOTICES.index("def _email_item")]
    assert "st.enabled" not in view
    assert "if st.enabled(manifest):" in NOTICES
    assert '+ items["resolved"]' in NOTICES


def test_a_question_notice_is_said_only_while_its_resolution_stands():
    items = TASKS[TASKS.index("def _notice_items"):TASKS.index('@router.get("/{project}/tasks/refs"')]
    assert 'not q.get("resolution")' in items and 'not q.get("hidden")' in items


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS person_notice, person_notice_pref, project_site_comment, project_site_suspension, "
                    "project_site_question_resolution, project_site_question_resolution_event")
    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    await c.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO databook_mcp")
    sr._ready = sc._ready = pn._ready = False
    return c


async def _answer(c, slug, person):
    await sc.ensure_schema(c)
    return await c.fetchval("INSERT INTO project_site_comment (project, target_kind, target_id, person_id, body) "
                            "VALUES ('p', 'question', $1, $2, 'an answer') RETURNING id", slug, person)


@pg
def test_resolve_change_and_reopen_each_leave_an_event():
    async def run():
        c = await _fresh()
        try:
            a = await _answer(c, "open", 7)
            with pytest.raises(PermissionError):
                await sr.resolve(c, "p", "open", 7, {"member": True, "manager": False}, "x", [])
            out = await sr.resolve(c, "p", "open", 5, MGR, "Use the band.", [{"kind": "answer", "ref": a}], [a], [])
            assert out["first"] and out["changed"]
            again = await sr.resolve(c, "p", "open", 5, MGR, "Use the band.", [{"kind": "answer", "ref": a}], [a], [])
            assert not again["first"] and not again["changed"], "the same text and citations change nothing"
            edit = await sr.resolve(c, "p", "open", 5, MGR, "Use the published band.", [], [a], [])
            assert not edit["first"] and edit["changed"]
            assert await sr.reopen(c, "p", "open", 5, MGR)
            assert not await sr.reopen(c, "p", "open", 5, MGR), "not resolved here any more"
            assert [e["kind"] for e in await sr.history(c, "p", "open")] == ["resolved", "edited", "reopened"]
            assert await sr.rows_of(c, "p") == []
            assert not await c.fetchval("SELECT has_table_privilege('databook_mcp', 'project_site_question_resolution', 'SELECT')")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_each_answerer_hears_once_and_again_only_after_a_reopen():
    async def run():
        c = await _fresh()
        try:
            await _answer(c, "open", 7)
            await _answer(c, "open", 7)
            await _answer(c, "open", 8)
            await _answer(c, "open", 5)                       # the manager answered too: not told of their own act
            await _answer(c, "other", 9)
            await sr.resolve(c, "p", "open", 5, MGR, "Decided.", [], [], [])
            ev = await c.fetchval("SELECT max(id) FROM project_site_question_resolution_event")
            assert await pn.question_resolved(c, "p", "open", ev, actor=5) == 2
            assert await pn.question_resolved(c, "p", "open", ev, actor=5) == 0, "once"
            await sr.reopen(c, "p", "open", 5, MGR)
            await sr.resolve(c, "p", "open", 5, MGR, "Decided again.", [], [], [])
            ev2 = await c.fetchval("SELECT max(id) FROM project_site_question_resolution_event WHERE kind = 'resolved'")
            assert await pn.question_resolved(c, "p", "open", ev2, actor=5) == 2, "a new decision is news"
            mine = await pn.of_person(c, 7, "p", unseen=True)
            assert [(n["kind"], n["question"], n["task_id"]) for n in mine] == [("question_resolved", "open", None)] * 2
            await pn.seen_question(c, 7, "p", "open")
            assert await pn.of_person(c, 7, "p", unseen=True) == []
            import asyncpg
            with pytest.raises(asyncpg.CheckViolationError):
                await c.execute("INSERT INTO person_notice (person_id, project, kind, occurrence, reason) "
                                "VALUES (1, 'p', 'question_resolved', 'x', 'answer')")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_notice_table_from_before_question_notices_moves():
    async def run():
        c = await _fresh()
        try:
            await c.execute("""CREATE TABLE person_notice (id bigserial PRIMARY KEY, person_id bigint NOT NULL,
                project text NOT NULL, kind text NOT NULL CHECK (kind IN ('task_made', 'task_closed')),
                task_id bigint NOT NULL, occurrence text NOT NULL DEFAULT '',
                reason text NOT NULL CHECK (reason IN ('answer', 'question')), created_at timestamptz NOT NULL DEFAULT now(),
                seen_at timestamptz, emailed_at timestamptz, UNIQUE (person_id, kind, task_id, occurrence))""")
            await c.execute("INSERT INTO person_notice (person_id, project, kind, task_id, reason) VALUES (7, 'p', 'task_made', 3, 'answer')")
            await _answer(c, "open", 7)
            await sr.resolve(c, "p", "open", 5, MGR, "Decided.", [], [], [])
            assert await pn.question_resolved(c, "p", "open", 1, actor=5) == 1
            kinds = sorted(n["kind"] for n in await pn.of_person(c, 7, "p"))
            assert kinds == ["question_resolved", "task_made"]
        finally:
            await c.close()
    asyncio.run(run())
