"""Delivering contribution notices (docs/CONTRIBUTION-LOOP-PLAN.md §5.5; modules/personnotices,
routers/person_notices).

Pins: the ONE resolution of a person's choice (most specific row wins; default a daily
digest); a bad choice saves nothing; the app's due list is re-checked against the read rule
AS THAT PERSON before anything is sent, and what they may no longer read is withheld, never
sent; only the last SEND_WINDOW_DAYS are ever sent; the person's own settings need their
signed-in token; nothing is under the edge-cached /oce/. Against a throwaway Postgres
(SITE_TASKS_TEST_PG_DSN): due() and mark_emailed() send nothing twice.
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
pn = _load("personnotices")
st = _load("sitetasks")
for _n in ("projectsites", "sitecomments", "personnotices", "sitetasks"):
    sys.modules.pop(_n, None)

ROUTER = open(os.path.join(API, "routers", "person_notices.py")).read()


def _fn(name):
    body = ROUTER[ROUTER.index(f"async def {name}("):]
    m = re.search(r"\n(@router|async def |def )", body[10:])
    return body[:m.start() + 10] if m else body


def test_the_most_specific_choice_wins_and_the_default_is_a_daily_digest():
    assert pn.delivery_for({}, "csr", "task_made") == "digest"
    prefs = {("", "*"): "off"}
    assert pn.delivery_for(prefs, "csr", "task_made") == "off"
    prefs[("", "task_closed")] = "immediate"
    assert pn.delivery_for(prefs, "csr", "task_closed") == "immediate"
    assert pn.delivery_for(prefs, "csr", "task_made") == "off"
    prefs[("csr", "*")] = "digest"
    assert pn.delivery_for(prefs, "csr", "task_closed") == "digest", "a project's own choice wins over a kind's"
    prefs[("csr", "task_closed")] = "off"
    assert pn.delivery_for(prefs, "csr", "task_closed") == "off"
    assert pn.delivery_for(prefs, "ds", "task_closed") == "immediate", "another project keeps the wider choice"


def test_a_choice_is_checked_and_default_removes_the_row():
    assert pn.check_pref({"project": "", "kind": "*", "delivery": "off"}) == ("", "*", "off")
    assert pn.check_pref({"project": "civil-service-reform", "kind": "*", "delivery": "default"}) == ("civil-service-reform", "*", None)
    for bad in ({"kind": "everything", "delivery": "off"}, {"kind": "*", "delivery": "hourly"},
                {"project": "x; drop", "kind": "*", "delivery": "off"}, "off"):
        with pytest.raises(pn.Invalid):
            pn.check_pref(bad)


def test_the_due_list_is_rechecked_as_each_person_and_what_they_cannot_read_is_withheld():
    body = _fn("notices_due")
    assert "await require_editor(request)" in body, "the app's machine credential"
    assert "useridentity.person_by_id(pid)" in body
    assert "st.readable(tasks, person, view, access[\"manager\"], hidden)" in body
    assert "ps.project_access(person, project)" in ROUTER[ROUTER.index("async def _site_view"):]
    assert 'psr._live(project, access["member"])' in ROUTER[ROUTER.index("async def _site_view"):], "a private site's non-member: nothing"
    assert "withheld += [n[\"id\"] for n in mine]" in body and '"withheld": sorted(withheld)' in body
    assert 'response.headers["Cache-Control"] = "no-store"' in body
    # an unreadable person is tried again next run, never marked
    assert "continue                                 # not withheld" in body


def test_machine_endpoints_take_the_machine_credential_and_the_settings_the_person():
    for name in ("notices_sent", "notices_stop_all"):
        assert "await require_editor(request)" in _fn(name), name
    for name in ("settings", "save_settings", "set_reminders"):
        assert "person = await _person(request)" in _fn(name), name
    person = ROUTER[ROUTER.index("async def _person"):ROUTER.index("async def _settings")]
    assert 'gate(request, "person")' in person and "raise HTTPException(401" in person
    assert 'prefix="/notices"' in ROUTER and not re.search(r'@router\.\w+\("/oce', ROUTER)


def test_the_reminder_switch_acts_only_on_the_persons_own_address():
    body = _fn("set_reminders")
    assert 'email = (person.email or "").strip().lower()' in body
    assert "payload.get(\"email\")" not in body, "never an address from the request"


DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")


@pg
def test_due_follows_each_choice_sends_nothing_twice_and_nothing_old():
    async def run():
        import asyncpg
        c = await asyncpg.connect(DSN)
        try:
            await c.execute("DROP TABLE IF EXISTS person_notice_pref, person_notice, project_site_task_source, project_site_task_seen, "
                            "project_site_task_event, project_site_task, project_site_comment, project_site_suspension")
            st._ready = sc._ready = pn._ready = False
            await st.ensure_schema(c)
            await pn.ensure_schema(c)
            for i, (pid, project, kind, age) in enumerate([(6, "p", "task_made", 1), (6, "q", "task_made", 1),
                                                           (7, "p", "task_made", 1), (8, "p", "task_made", 30)]):
                await c.execute("INSERT INTO person_notice (person_id, project, kind, task_id, reason, created_at) "
                                "VALUES ($1, $2, $3, $4, 'answer', now() - make_interval(days => $5))", pid, project, kind, i + 1, age)
            await pn.set_prefs(c, 7, [{"project": "", "kind": "*", "delivery": "immediate"}])
            await pn.set_prefs(c, 6, [{"project": "q", "kind": "*", "delivery": "off"}])
            digest = await pn.due(c, "digest")
            assert sorted(digest) == [6] and [n["project"] for n in digest[6]] == ["p"], "q is off for 6; 7 chose immediate"
            assert 8 not in digest, "older than the send window: never sent"
            assert sorted(await pn.due(c, "immediate")) == [7]
            assert await pn.mark_emailed(c, [n["id"] for n in digest[6]]) == 1
            assert await pn.due(c, "digest") == {}, "sent once"
            assert await pn.mark_emailed(c, [n["id"] for n in digest[6]]) == 0
            with pytest.raises(pn.Invalid):
                await pn.set_prefs(c, 6, [{"project": "", "kind": "*", "delivery": "off"}, {"kind": "nope", "delivery": "off"}])
            assert await pn.prefs_of(c, 6) == {("q", "*"): "off"}, "a bad row saves nothing"
            await pn.stop_all(c, 6)
            assert await pn.prefs_of(c, 6) == {("", "*"): "off"}
            assert pn.delivery_for(await pn.prefs_of(c, 6), "q", "task_closed") == "off"
            for t in pn.TABLES:
                assert t in ("person_notice", "person_notice_pref")
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_turning_email_back_on_never_sends_what_was_made_while_it_was_off_and_one_run_is_capped():
    """Review 2026-11-20 L9: a notice made while its kind was Off is marked when the person turns
    it back on (none from before the switch: a judgement call), and one run hands the app at most
    PER_PROJECT_CAP of one person's notices in one project, the newest; the rest wait."""
    async def run():
        import asyncpg
        c = await asyncpg.connect(DSN)
        try:
            await c.execute("DROP TABLE IF EXISTS person_notice_pref, person_notice, project_site_task_source, project_site_task_seen, "
                            "project_site_task_event, project_site_task, project_site_comment, project_site_suspension")
            st._ready = sc._ready = pn._ready = False
            await st.ensure_schema(c)
            await pn.ensure_schema(c)
            add = ("INSERT INTO person_notice (person_id, project, kind, task_id, reason, created_at) "
                   "VALUES ($1, $2, 'task_made', $3, 'answer', now() - make_interval(hours => $4)) RETURNING id")
            await pn.set_prefs(c, 6, [{"project": "", "kind": "*", "delivery": "off"}])
            old = await c.fetchval(add, 6, "p", 1, 48)                 # made while Off
            other = await c.fetchval(add, 6, "q", 2, 48)                # q stays Off
            await pn.set_prefs(c, 6, [{"project": "", "kind": "*", "delivery": None},
                                      {"project": "q", "kind": "*", "delivery": "off"}])
            assert await pn.due(c, "digest") == {}, "turning email on sends none of what was made while it was off"
            assert await c.fetchval("SELECT emailed_at IS NOT NULL FROM person_notice WHERE id = $1", old)
            assert await c.fetchval("SELECT emailed_at IS NULL FROM person_notice WHERE id = $1", other), "still off: untouched"
            new = await c.fetchval(add, 6, "p", 3, 1)
            assert [n["id"] for n in (await pn.due(c, "digest"))[6]] == [new], "what happens from then on is sent"

            cap = pn.PER_PROJECT_CAP
            ids = [await c.fetchval(add, 7, "p", 100 + i, i + 1) for i in range(cap + 3)]   # ids[0] is the newest
            first = (await pn.due(c, "digest"))[7]
            assert [n["id"] for n in first] == ids[:cap], "the newest PER_PROJECT_CAP, newest first"
            await pn.mark_emailed(c, [n["id"] for n in first])
            assert [n["id"] for n in (await pn.due(c, "digest"))[7]] == ids[cap:], "the rest on the next run"
        finally:
            await c.close()
    asyncio.run(run())
