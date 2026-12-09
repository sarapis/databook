"""A private answer: "Send privately to the project team" (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §9 R2,
decided 2026-11-04: for suggested people and members; modules/sitecomments TEAM).

The privacy rule it must keep (CONTRIBUTION-LOOP-PLAN §2.3, "a task is as private as its most private
source") and how, pinned here:
- FAIL CLOSED: a private answer's status is 'team', so every reader that shows answers (they read
  status = 'published') leaves it out with no change of its own. ONE function reads 'team':
  sitecomments.for_team, for the project's managers and the answer's author.
- A task made from one is hidden from all but managers by the existing rule
  (sitetasks.hidden_comments: any source answer not published).
- A moderator's Keep NEVER publishes one, even after Hide (set_status reads its `private` flag).
- A resolution cannot cite one (it cites published answers only), so it never reaches the public.
- Its recommender is not told (after_answer), and in the queue it is members-only.
"""
import asyncio
import importlib.util
import os
import re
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
st = _load("sitetasks")
for _n in ("projectsites", "sitecomments", "sitetasks"):
    sys.modules.pop(_n, None)


def _src(*parts):
    return open(os.path.join(API, *parts)).read()


QUESTIONS, SITES, TASKS, QUEUE = (_src("routers", "site_questions.py"), _src("routers", "project_sites.py"),
                                  _src("routers", "site_tasks.py"), _src("modules", "reviewqueue.py"))


# ── the rule, read from the code ─────────────────────────────────────────────

def _api_sources():
    for root, _, files in os.walk(API):
        rel = os.path.relpath(root, API)
        if rel.split(os.sep)[0] in ("tests", "venv", ".venv") or any(p.startswith(".") and p != "." for p in rel.split(os.sep)):
            continue
        for f in files:
            if f.endswith(".py"):
                yield os.path.relpath(os.path.join(root, f), API), open(os.path.join(root, f)).read()


def test_one_function_reads_a_private_answer():
    readers = [rel for rel, src in _api_sources() if re.search(r"status\s*=\s*'team'", src)]
    assert readers == ["modules/sitecomments.py"], readers
    src = _src("modules", "sitecomments.py")
    assert src.count("status = 'team'") == 1 and "async def for_team(" in src
    body = src.split("async def for_team(", 1)[1].split("\nasync def ", 1)[0]
    assert '("" if manager else "AND person_id = $3 ")' in body, "anyone but a manager reads only their own"


def test_every_public_reader_still_reads_published_only():
    body = _src("modules", "sitecomments.py").split("async def for_site(", 1)[1].split("\nasync def ", 1)[0]
    assert "status = 'published'" in body
    hidden = _src("modules", "sitetasks.py").split("async def hidden_comments(", 1)[1].split("\nasync def ", 1)[0]
    assert "status = 'published'" in hidden and "if i not in live" in hidden, \
        "a task from any answer that is not published is the managers' alone"


def test_a_private_answers_task_is_the_managers_alone():
    task = {"sources": [{"kind": "answer", "target_kind": "question", "target_id": "q", "comment_id": 41, "role": "from"}]}
    view = {"questions": [{"id": "question:q", "slug": "q", "number": 1, "audience": "public"}]}
    private = frozenset({41})                       # what hidden_comments returns for a 'team' answer
    assert st.visible(task, view, manager=True, hidden_comments=private)
    assert not st.visible(task, view, manager=False, hidden_comments=private)


def test_who_may_send_one_and_the_door_checks_it():
    body = QUESTIONS.split("async def may_answer_privately(", 1)[1].split("\n@router", 1)[0]
    assert 'access.get("member") or access.get("manager")' in body
    assert "sr.for_viewer(conn, project, slug, email)" in body, "or suggested for THIS question"
    door = SITES.split("async def comment(", 1)[1].split("\n@router", 1)[0]
    assert 'private = payload.get("private") is True' in door
    assert door.index("may_answer_privately") < door.index("sc.submit("), "checked before anything is stored"
    assert "private=private" in door.split("sc.submit(", 1)[1].split(")", 1)[0] + ")" or "private=private)" in door


def test_its_recommender_is_not_told_and_the_queue_keeps_it_to_members():
    body = QUESTIONS.split("async def after_answer(", 1)[1].split("\n\n\n", 1)[0]
    assert "if not recs or private:" in body
    queue = QUEUE.split("class SiteCommentsQueue", 1)[1].split("\nclass ", 1)[0]
    assert '"members_only": bool(r["private"])' in queue
    assert 'if r["private"]:\n            return r["project"], True' in queue


def test_the_private_answers_door_is_signed_in_and_never_cached():
    body = QUESTIONS.split("async def private_answers(", 1)[1].split("\n\n\n", 1)[0]
    assert 'response.headers["Cache-Control"] = "no-store"' in body
    assert 'raise HTTPException(401' in body
    assert 'sc.for_team(conn, project, slug, person.id, access["manager"]' in body
    assert "/oce/" not in body


def test_only_an_answer_can_be_private():
    class Conn:
        async def fetchval(self, sql, *a):
            return None if "suspension" in sql else 0

        async def execute(self, *a):
            return None

        async def fetchrow(self, sql, *a):
            raise AssertionError("nothing is stored")
    manifest = {"documents": [{"slug": "brief", "title": "Brief"}], "questions": []}
    sc._ready = True
    with pytest.raises(sc.Invalid):
        asyncio.run(sc.submit(Conn(), 7, "p", manifest, 1, "document", "brief", "My words.", private=True))
    sc._ready = False


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")
MANIFEST = {"questions": [{"id": "question:q", "slug": "q", "number": 1, "audience": "public", "text": "Why?"}]}


@pg
def test_stored_private_kept_from_every_public_read_and_never_published_by_a_moderator():
    async def run():
        import asyncpg
        c = await asyncpg.connect(DSN)
        try:
            await c.execute("DROP TABLE IF EXISTS project_site_comment, project_site_suspension")
            sc._ready = False
            pub = await sc.submit(c, 7, "p", MANIFEST, 1, "question", "q", "In public.")
            prv = await sc.submit(c, 8, "p", MANIFEST, 1, "question", "q", "Only for the team.", private=True)
            assert (pub["status"], prv["status"], prv["private"]) == ("published", "team", True)
            site = await sc.for_site(c, "p")
            assert [a["body"] for a in site["questions"]["q"]] == ["In public."]
            assert await st.hidden_comments(c, "p", [{"sources": [{"comment_id": prv["id"]}]}]) == frozenset({prv["id"]})

            async def names(ids):
                return {i: f"Person {i}" for i in ids}
            team = await sc.for_team(c, "p", "q", 1, True, names)
            assert [(a["body"], a["credit"]) for a in team] == [("Only for the team.", "Person 8")]
            assert [a["body"] for a in await sc.for_team(c, "p", "q", 8, False, names)] == ["Only for the team."]
            assert (await sc.for_team(c, "p", "q", 8, False, names))[0]["credit"] == "You"
            assert await sc.for_team(c, "p", "q", 9, False, names) == [], "nobody else's"

            assert (await sc.set_status(c, prv["id"], "published", "person:1"))["status"] == "team", "Keep keeps it private"
            assert (await sc.set_status(c, prv["id"], "hidden", "person:1"))["status"] == "hidden"
            assert await sc.for_team(c, "p", "q", 1, True, names) == [], "hidden from the team view too"
            assert (await sc.set_status(c, prv["id"], "published", "person:1"))["status"] == "team", "Keep after Hide: back to the team, never public"
            assert [a["body"] for a in (await sc.for_site(c, "p"))["questions"]["q"]] == ["In public."]
            assert (await sc.set_status(c, pub["id"], "hidden", "person:1"))["status"] == "hidden"
            assert (await sc.set_status(c, pub["id"], "published", "person:1"))["status"] == "published", "a public one as before"
            mine = await sc.mine(c, 8)
            assert mine[0]["status"] == "team"
        finally:
            await c.close()
    asyncio.run(run())
