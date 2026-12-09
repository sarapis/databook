"""Ask Databook feedback queues, steps F3 and F4 (docs/ASK-FEEDBACK-PLAN.md), against a throwaway
Postgres (ASK_TEST_PG_DSN): triage a rating, join it to a theme, and accept a theme whose ideas
become Ops site tasks through sitetasks.create. Fictional data only."""
import asyncio
import importlib.util
import json
import os
import sys

import pytest

API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DSN = os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="ASK_TEST_PG_DSN not set (needs a throwaway Postgres)")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _modules():
    """reviewqueue loaded by path; it imports askfeedback and sitetasks from modules/ itself."""
    rq = _load("_rq_feedback", "modules/reviewqueue.py")
    import askfeedback as af               # the same module the queue imports (its dir is on sys.path)
    return rq, af


SNAP = {"question": "Which vendors did Sample Dept pay?", "answer": "Sample Carting.", "tools": ["get_spending"],
        "sources": [], "tables": [], "out_of_scope": False, "at": None}


async def _fresh(af):
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS ask_feedback, ask_feedback_theme, person_notice, project_site_task_source, "
                    "project_site_task_seen, project_site_task_event, project_site_task CASCADE")
    await af.ensure(c)
    for m in ("sitetasks", "personnotices", "sitecomments"):
        if m in sys.modules:
            sys.modules[m]._ready = False
    return c


async def _rating(c, person, rating="down", reasons=("wrong_figure",), comment="The total looks off."):
    return await c.fetchval(
        "INSERT INTO ask_feedback (person_id, kind, conversation_id, turn, rating, reasons, comment, snapshot) "
        "VALUES ($1, 'turn', 'Sample0Chat00', 1, $2, $3, $4, $5::jsonb) RETURNING id",
        person, rating, list(reasons), comment, json.dumps(SNAP))


@pg
def test_a_rating_is_triaged_joined_to_an_open_theme_or_dismissed_and_never_by_its_sender():
    rq, af = _modules()
    q = rq.REGISTRY["ask-feedback"]

    async def run():
        c = await _fresh(af)
        try:
            rid = await _rating(c, 7)
            items = await q.fetch(c)
            it = next(i for i in items if i.item_id == str(rid))
            ev = {e.label: e.value for e in it.evidence}
            assert ev["Question"] == SNAP["question"] and ev["Their words"] == "The total looks off."
            assert ev["What went wrong"] == "Wrong figure" and "person" not in json.dumps([e.value for e in it.evidence]).lower()
            assert await q.submitted_by(c, str(rid)) == 7, "nobody decides their own rating"
            await q.on_decision(c, rq.Decision(item_id=str(rid), verb=rq.ACCEPT, actor="person:1"))
            assert await c.fetchval("SELECT status FROM ask_feedback WHERE id = $1", rid) == "triaged"
            with pytest.raises(ValueError):
                await q.on_decision(c, rq.Decision(item_id=str(rid), verb=rq.AMEND, value="99", actor="person:1"))
            tid = await c.fetchval(af.THEME_SQL, __import__("datetime").date(2026, 11, 23), "Sample theme", "S.",
                                   "[]", "down", "wrong_figure", "{}", "ai")
            assert (str(tid), f"#{tid} Sample theme") in await q.amend_lookup(c)
            await q.on_decision(c, rq.Decision(item_id=str(rid), verb=rq.AMEND, value=f"#{tid} Sample theme", actor="person:1"))
            assert tuple(await c.fetchrow("SELECT status, theme_id FROM ask_feedback WHERE id = $1", rid)) == ("in_theme", tid)
            await q.on_decision(c, rq.Decision(item_id=str(rid), verb=rq.DISMISS, actor="person:1"))
            assert tuple(await c.fetchrow("SELECT status, theme_id FROM ask_feedback WHERE id = $1", rid)) == ("dismissed", None)
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_an_accepted_themes_ideas_become_ops_tasks_and_a_merge_moves_its_ratings():
    rq, af = _modules()
    q = rq.REGISTRY["ask-feedback-themes"]

    async def run():
        c = await _fresh(af)
        try:
            import datetime
            week = datetime.date(2026, 11, 23)
            a = await c.fetchval(af.THEME_SQL, week, "Totals look wrong", "People say totals disagree with the tables.",
                                 json.dumps(["Show how each total is summed.", "Check get_spending's totals."]),
                                 "down", "wrong_figure", json.dumps({"ratings": 2, "with_comment": 2}), "ai")
            b = await c.fetchval(af.THEME_SQL, week, "Slow answers", "S.", "[]", "down", "too_slow",
                                 json.dumps({"ratings": 1}), "calculated")
            r1 = await _rating(c, 7)
            await c.execute("UPDATE ask_feedback SET theme_id = $2, status = 'in_theme' WHERE id = $1", r1, b)
            items = {i.item_id: i for i in await q.fetch(c)}
            ev = {e.label: e.value for e in items[str(a)].evidence}
            assert ev["Where it came from"].startswith("Drafted by an AI model") and ev["Idea 1"] == "Show how each total is summed."
            # merge b into a: its ratings move with it
            await q.on_decision(c, rq.Decision(item_id=str(b), verb=rq.AMEND, value=str(a), actor="person:1"))
            assert await c.fetchval("SELECT theme_id FROM ask_feedback WHERE id = $1", r1) == a
            assert tuple(await c.fetchrow("SELECT status, merged_into FROM ask_feedback_theme WHERE id = $1", b)) == ("merged", a)
            with pytest.raises(ValueError):
                await q.on_decision(c, rq.Decision(item_id=str(a), verb=rq.AMEND, value=str(a), actor="person:1"))
            # accept a: each idea becomes a task on Improve Databook AI's site (decision 6, moved 2026-11-25), the theme is Reviewed
            out = await q.on_decision(c, rq.Decision(item_id=str(a), verb=rq.ACCEPT, actor="person:1"))
            assert out["tasks"] == [1, 2]
            tasks = await c.fetch("SELECT project, number, title, body, status, source_kind, source_ref, created_by "
                                  "FROM project_site_task ORDER BY number")
            assert [(t["project"], t["title"], t["status"], t["source_kind"]) for t in tasks] == [
                ("databook-ai", "Show how each total is summed.", "idea", "external"),
                ("databook-ai", "Check get_spending's totals.", "idea", "external")]
            assert tasks[0]["source_ref"] == f"Ask Databook feedback theme #{a}" and tasks[0]["created_by"] == 1
            assert "drafted by an AI model" in tasks[0]["body"]
            row = await c.fetchrow("SELECT status, tier, tasks FROM ask_feedback_theme WHERE id = $1", a)
            assert (row["status"], row["tier"], list(row["tasks"])) == ("accepted", "reviewed", [1, 2])
            with pytest.raises(ValueError):          # decided once
                await q.on_decision(c, rq.Decision(item_id=str(a), verb=rq.ACCEPT, actor="person:1"))
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_the_weekly_jobs_sql_reads_the_unthemed_ratings_and_joins_them_once():
    rq, af = _modules()

    async def run():
        c = await _fresh(af)
        try:
            import datetime
            a = await _rating(c, 7)
            b = await _rating(c, 8, rating="up", reasons=(), comment=None)
            old = await _rating(c, 9)
            await c.execute("UPDATE ask_feedback SET created_at = now() - interval '20 days' WHERE id = $1", old)
            rows = await c.fetch(af.UNTHEMED_SQL, 7)
            assert [r["id"] for r in rows] == [a, b], "the window's ratings, oldest first"
            tid = await c.fetchval(af.THEME_SQL, datetime.date(2026, 11, 23), "T", "S.", "[]", "down", "wrong_figure",
                                   json.dumps(af.group_counts([dict(r) for r in rows])), "calculated")
            assert await c.execute(af.JOIN_SQL, [a, b], tid) == "UPDATE 2"
            assert await c.execute(af.JOIN_SQL, [a, b], tid) == "UPDATE 0", "a rating joins one theme once"
            assert [r["id"] for r in await c.fetch(af.UNTHEMED_SQL, 7)] == []
            counts = json.loads(await c.fetchval("SELECT counts FROM ask_feedback_theme WHERE id = $1", tid))
            assert counts == {"ratings": 2, "with_comment": 1, "tools": {"get_spending": 2}}
        finally:
            await c.close()
    asyncio.run(run())
