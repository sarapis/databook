"""Tasks on project sites (docs/SITE-TASKS-PLAN.md PR 1; modules/sitetasks, routers/site_tasks).

Pins: the ONE read rule (signed out sees nothing; a task whose source the viewer cannot
see is hidden, per source kind; a hidden answer or comment hides its task from all but
managers); the ONE write path (managers only; Done and Dropped need a note; a stale
update is refused; the source must exist and be visible to the writer); links as the
template validates them; every endpoint behind a signed-in person and the site's switch.
Against a throwaway Postgres (SITE_TASKS_TEST_PG_DSN, or ASK_TEST_PG_DSN): numbers are
never reused through a drop and a race, and the open MCP's role cannot read the tables.
"""
import asyncio
import importlib.util
import os
import re
import sys
from types import SimpleNamespace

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
for _n in ("projectsites", "sitecomments", "personnotices", "sitetasks"):    # loaded by path; leave no bare names behind
    sys.modules.pop(_n, None)

MANIFEST = {
    "project": {"slug": "p", "read": "public", "tasks": "on",
                "artifacts": [{"slug": "pub", "title": "Public page", "route": "x"},
                              {"slug": "inner", "title": "Members page", "route": "y", "status": "members"}]},
    "docs": [{"slug": "start", "title": "Start"},
             {"slug": "secret", "title": "Members doc", "status": "members"},
             {"slug": "d-2026-10-01", "title": "A decision", "type": "decision"},
             {"slug": "d-members", "title": "Members decision", "type": "decision", "status": "members"}],
    "questions": [{"slug": "open", "number": 1, "audience": "public", "doc": "start"},
                  {"slug": "inside", "number": 2, "audience": "public", "doc": "secret"},
                  {"slug": "ours", "number": 3, "audience": "members", "doc": "start"}],
}


def view(member=False, manager=False):
    return ps.for_viewer("p", MANIFEST, {}, member=member, manager=manager)["manifest"]


def T(**kw):
    base = {"number": 1, "source_kind": "request", "target_kind": None, "target_id": None, "comment_id": None}
    return {**base, **kw}


ME = SimpleNamespace(id=5)

# ── the read rule ────────────────────────────────────────────────────────────

CASES = [
    # (task, seen by a signed-in non-member, seen by a member)
    (T(source_kind="request"), True, True),
    (T(source_kind="external"), True, True),
    (T(source_kind="question", target_kind="question", target_id="open"), True, True),
    (T(source_kind="question", target_kind="question", target_id="ours"), False, True),     # members-only question
    (T(source_kind="question", target_kind="question", target_id="inside"), False, True),   # question in a members doc
    (T(source_kind="question", target_kind="question", target_id="gone"), False, False),    # retired: no one
    (T(source_kind="decision", target_kind="document", target_id="d-2026-10-01"), True, True),
    (T(source_kind="decision", target_kind="document", target_id="d-members"), False, True),
    (T(source_kind="comment", target_kind="artifact", target_id="pub", comment_id=9), True, True),
    (T(source_kind="comment", target_kind="artifact", target_id="inner", comment_id=9), False, True),
    (T(source_kind="answer", target_kind="question", target_id="ours", comment_id=9), False, True),
]


@pytest.mark.parametrize("task,outsider,member", CASES, ids=[f"{c[0]['source_kind']}:{c[0]['target_id']}" for c in CASES])
def test_a_task_is_as_visible_as_its_source(task, outsider, member):
    assert st.visible(task, view(member=False)) is outsider
    assert st.visible(task, view(member=True)) is member


def test_signed_out_sees_no_task_at_all():
    tasks = [c[0] for c in CASES]
    assert st.readable(tasks, None, view(member=True), manager=True) == []
    assert len(st.readable(tasks, ME, view(member=True), manager=False)) == 10


def test_a_hidden_answer_hides_its_task_from_all_but_managers():
    t = T(source_kind="answer", target_kind="question", target_id="open", comment_id=9)
    assert st.readable([t], ME, view(member=True), manager=False, hidden_comments=frozenset({9})) == []
    assert st.readable([t], ME, view(member=True, manager=True), manager=True, hidden_comments=frozenset({9})) == [t]


def test_the_switch_is_off_by_default():
    assert st.enabled(MANIFEST)
    assert not st.enabled({"project": {}})
    assert not st.enabled({"project": {"tasks": "off"}})
    assert not st.enabled({})


# ── the source, resolved against the writer's view ─────────────────────────────

def test_each_source_resolves_or_is_refused():
    v = view(member=True, manager=True)
    q = st.resolve_source(v, "question", "Q1")
    assert (q["source_ref"], q["target_kind"], q["target_id"]) == ("open", "question", "open")
    assert st.resolve_source(v, "question", "ours")["target_id"] == "ours"
    d = st.resolve_source(v, "decision", "d-2026-10-01#why")
    assert (d["target_id"], d["source_anchor"]) == ("d-2026-10-01", "why")
    with pytest.raises(st.Invalid):
        st.resolve_source(v, "decision", "start")              # a document, not a decision
    with pytest.raises(st.Invalid):
        st.resolve_source(v, "question", "Q99")
    a = st.resolve_source(v, "answer", "9", {"id": 9, "target_kind": "question", "target_id": "open", "status": "published"})
    assert (a["comment_id"], a["target_id"]) == (9, "open")
    with pytest.raises(st.Invalid, match="hidden"):
        st.resolve_source(v, "answer", "9", {"id": 9, "target_kind": "question", "target_id": "open", "status": "hidden"})
    with pytest.raises(st.Invalid):
        st.resolve_source(v, "comment", "9", {"id": 9, "target_kind": "question", "target_id": "open", "status": "published"})
    with pytest.raises(st.Invalid):
        st.resolve_source(v, "answer", "9", None)
    assert st.resolve_source(v, "request", "the EEPC ED")["target_kind"] is None
    with pytest.raises(st.Invalid):
        st.resolve_source(v, "rumour", "x")


def test_a_writer_cannot_source_a_task_from_what_they_cannot_see():
    outsider = view(member=False)
    with pytest.raises(st.Invalid):
        st.resolve_source(outsider, "question", "ours")
    with pytest.raises(st.Invalid):
        st.resolve_source(outsider, "decision", "d-members")


# ── changes and links ────────────────────────────────────────────────────────

def test_done_and_dropped_need_a_note():
    cur = {"title": "x", "body": "", "status": "open"}
    for closed in ("done", "dropped", "Done"):
        with pytest.raises(st.Invalid, match="closing note"):
            st.check_change(cur, {"status": closed})
        assert st.check_change(cur, {"status": closed, "note": "PR merged, live"})["status"] == closed.lower()
    assert st.check_change(cur, {"status": "In Progress"}) == {"status": "in_progress"}
    with pytest.raises(st.Invalid):
        st.check_change(cur, {"status": "blocked"})
    with pytest.raises(st.Invalid):
        st.check_change(cur, {"title": "  "})


def test_links_are_prs_and_sessions_only():
    sid = "local_0123abcd-0000-4000-8000-0123456789ab"
    assert st.parse_link("sarapis/databook-private#1140") == {"kind": "pr", "ref": "sarapis/databook-private#1140"}
    assert st.parse_link("https://github.com/sarapis/databook-private/pull/1140") == \
        {"kind": "pr", "ref": "sarapis/databook-private#1140"}
    assert st.parse_link(sid) == {"kind": "session", "ref": sid}
    assert st.parse_link(f"claude://claude.ai/epitaxy/{sid}") == {"kind": "session", "ref": sid}
    assert st.link_href({"kind": "pr", "ref": "a/b#3"}) == "https://github.com/a/b/pull/3"
    for bad in ("javascript:alert(1)", "data:text/html,x", "claude://evil.ai/epitaxy/" + sid,
                f"claude://claude.ai/other/{sid}", f"CLAUDE://claude.ai/epitaxy/{sid}",
                "https://example.com/pull/3", f"claude://claude.ai/epitaxy/../{sid}", "local_nope"):
        with pytest.raises(st.Invalid):
            st.parse_link(bad)
    with pytest.raises(st.Invalid):
        st.parse_link({"kind": "pr", "ref": sid})                # a session under the pr kind


def test_task_numbers_parse():
    assert st.parse_number("T7") == st.parse_number("7") == st.parse_number(7) == 7
    for bad in ("T0", "x7", "", "T-1"):
        with pytest.raises(st.Invalid):
            st.parse_number(bad)


# ── the write gate ───────────────────────────────────────────────────────────

class _NoDB:
    """Any database call fails the test: the gate must refuse before one."""
    def __getattr__(self, name):
        raise AssertionError(f"the gate let a non-manager reach the database ({name})")


@pytest.mark.parametrize("access", [{"member": False, "manager": False}, {"member": True, "manager": False}, None])
def test_only_managers_write(access):
    for call in (st.create(_NoDB(), "p", 5, access, view(), {"title": "x", "source": {"kind": "request"}}),
                 st.update(_NoDB(), "p", 1, 5, access, {"base_updated_at": "2026-10-30T00:00:00+00:00"}),
                 st.hide_comment(_NoDB(), "p", 1, 1, access, "person:5")):
        with pytest.raises(PermissionError):
            asyncio.run(call)


def test_only_members_comment():
    with pytest.raises(PermissionError):
        asyncio.run(st.comment(_NoDB(), "p", 1, 5, {"member": False, "manager": False}, "hello"))


# ── the router: every door behind a person, the switch and the one rule ──────

ROUTER = open(os.path.join(API, "routers", "site_tasks.py")).read()


def _endpoints():
    return re.findall(r'@router\.(get|post|patch|put|delete)\("([^"]+)".*?\nasync def (\w+)\((.*?)(?=\n@router|\Z)',
                      ROUTER, re.S)


def test_every_endpoint_starts_with_the_site_gate():
    eps = [e for e in _endpoints() if e[1] not in ("/_tasks/mine", "/_tasks/closed", "/{project}/tasks/refs")]   # refs: its own test
    assert len(eps) == 9, [e[2] for e in eps]
    for method, path, name, body in eps:
        assert "s = await _site(request, project, response)" in body.split("\n", 2)[1] + body, name
    site = ROUTER[ROUTER.index("async def _site"):ROUTER.index("async def _members")]
    assert 'gate(request, "person")' in site and "raise HTTPException(401" in site
    assert "st.enabled(manifest)" in site and 'psr._live(project, access["member"])' in site
    assert 'response.headers["Cache-Control"] = "no-store"' in site


def test_reads_go_through_the_one_rule():
    assert "st.readable(" in ROUTER[ROUTER.index("async def _visible_tasks"):]
    assert "st.readable(" in ROUTER[ROUTER.index("async def _readable_task"):]
    for name in ("read_task", "update_task", "comment_task"):
        body = ROUTER[ROUTER.index(f"async def {name}"):]
        body = body[:body.index("\n@router") if "\n@router" in body else len(body)]
        assert "_readable_task(conn, s, n)" in body, name


def test_writes_check_the_manager_and_comments_the_member():
    for name in ("create_task", "update_task", "assignees"):
        body = ROUTER[ROUTER.index(f"async def {name}"):]
        assert 'if not s["access"]["manager"]' in body[:600], name
    body = ROUTER[ROUTER.index("async def comment_task"):]
    assert 'if not s["access"]["member"]' in body[:500]


def test_activity_lists_only_readable_tasks_and_only_made_or_closed():
    body = ROUTER[ROUTER.index("async def task_activity"):]
    body = body[:body.index("\n@router")]
    assert "await _visible_tasks(conn, s)" in body and "t is None" in body
    assert 'e["to"] not in st.CLOSED' in body


def test_the_switch_is_a_project_admins_and_rides_the_published_config():
    src = open(os.path.join(API, "routers", "project_sites.py")).read()
    body = src[src.index("async def set_tasks"):]
    body = body[:body.index("\n@router")]
    assert "await _project_admin(request, project)" in body, "J2 (owner, 2026-11-02): Project admins, via project_access"
    assert 'proj["tasks"] = "on"' in body and "sitewrite.write_config" in body and "_change(project, apply)" in body


def test_nothing_is_under_the_edge_cached_prefix():
    assert 'prefix="/project-sites"' in ROUTER
    assert not any(path.startswith("/oce") for _, path, _, _ in _endpoints())


# ── against a throwaway Postgres ─────────────────────────────────────────────

DSN = os.environ.get("SITE_TASKS_TEST_PG_DSN") or os.environ.get("ASK_TEST_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="SITE_TASKS_TEST_PG_DSN not set (needs a throwaway Postgres)")
MGR = {"member": True, "manager": True}


async def _fresh():
    import asyncpg
    c = await asyncpg.connect(DSN)
    await c.execute("DROP TABLE IF EXISTS person_notice, project_site_task_source, project_site_task_seen, "
                    "project_site_task_event, project_site_task, project_site_comment, project_site_suspension")
    await c.execute("DO $$ BEGIN CREATE ROLE databook_mcp; EXCEPTION WHEN duplicate_object THEN NULL; END $$")
    await c.execute("GRANT SELECT ON ALL TABLES IN SCHEMA public TO databook_mcp")
    await c.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO databook_mcp")
    st._ready = False
    sc._ready = False
    pn._ready = False
    return c


@pg
def test_numbers_are_never_reused_through_a_drop_and_a_race():
    import asyncpg

    async def run():
        c = await _fresh()
        try:
            v = view(member=True, manager=True)
            t1 = await st.create(c, "p", 5, MGR, v, {"title": "one", "source": {"kind": "question", "ref": "Q1"}})
            assert t1["number"] == 1
            t1 = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t1["updated_at"], "status": "dropped",
                                                     "note": "not needed"})
            assert t1["status"] == "dropped" and t1["closed_at"]
            t2 = await st.create(c, "p", 5, MGR, v, {"title": "two", "source": {"kind": "request"}})
            assert t2["number"] == 2
            other = await st.create(c, "q", 5, MGR, v, {"title": "q1", "source": {"kind": "request"}})
            assert other["number"] == 1, "numbers are per project"
            conns = [await asyncpg.connect(DSN) for _ in range(6)]
            try:
                made = await asyncio.gather(*[
                    st.create(x, "p", 5, MGR, v, {"title": f"race {i}", "source": {"kind": "request"}})
                    for i, x in enumerate(conns)])
            finally:
                for x in conns:
                    await x.close()
            assert sorted(t["number"] for t in made) == [3, 4, 5, 6, 7, 8]
            evs = await st.events(c, t1["id"])
            assert [e["kind"] for e in evs] == ["created", "status"] and evs[1]["note"] == "not needed"
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_stale_update_is_refused_and_closed_needs_a_note():
    async def run():
        c = await _fresh()
        try:
            v = view(member=True, manager=True)
            t = await st.create(c, "p", 5, MGR, v, {"title": "one", "source": {"kind": "request"},
                                                    "assignee": "group:eepc"}, groups=["eepc"])
            base = t["updated_at"]
            t2 = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": base, "status": "in_progress",
                                                     "add_links": ["sarapis/databook-private#1"]})
            assert t2["status"] == "in_progress" and t2["links"] == [{"kind": "pr", "ref": "sarapis/databook-private#1"}]
            with pytest.raises(st.Stale):
                await st.update(c, "p", 1, 5, MGR, {"base_updated_at": base, "title": "lost write"})
            with pytest.raises(st.Invalid):
                await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t2["updated_at"], "status": "done"})
            with pytest.raises(st.Invalid):
                await st.create(c, "p", 5, MGR, v, {"title": "x", "source": {"kind": "request"}, "assignee": "person:77"},
                                people=[5])
            got = await st.assigned(c, 5, {"p": ["eepc"]})
            assert [x["number"] for x in got] == [1]
            assert await st.assigned(c, 5, {"p": ["other"]}) == []
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_comments_share_the_sites_daily_limit_and_managers_hide_them():
    async def run():
        c = await _fresh()
        try:
            v = view(member=True, manager=True)
            await st.create(c, "p", 5, MGR, v, {"title": "one", "source": {"kind": "request"}})
            member = {"member": True, "manager": False}
            first = await st.comment(c, "p", 1, 6, member, "on it")
            for i in range(sc.DAILY_LIMIT - 1):
                await st.comment(c, "p", 1, 6, member, f"note {i}")
            with pytest.raises(sc.RateLimited):
                await st.comment(c, "p", 1, 6, member, "one too many")
            await st.hide_comment(c, "p", 1, first["id"], MGR, "person:5")
            t = await st.task(c, "p", 1)
            assert first["id"] not in [e["id"] for e in await st.events(c, t["id"], manager=False)]
            assert first["id"] in [e["id"] for e in await st.events(c, t["id"], manager=True)]
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_the_open_mcp_role_cannot_read_either_table():
    async def run():
        c = await _fresh()
        try:
            assert await st.ensure_schema(c) is True
            for t in st.TABLES:
                assert not await c.fetchval("SELECT has_table_privilege('databook_mcp', $1, 'SELECT')", t), t
        finally:
            await c.close()
    asyncio.run(run())



# ── PR 4: what is assigned to a person, across sites ─────────────────────────

def test_my_tasks_needs_a_person_and_reads_each_site_through_its_own_rule():
    body = ROUTER[ROUTER.index("async def my_tasks"):]
    body = body[:body.index("\n\n\n")]
    assert 'gate(request, "person")' in body and "raise HTTPException(401" in body and "no-store" in body
    closed = ROUTER[ROUTER.index("async def my_closed_tasks"):]
    closed = closed[:closed.index("\n\n\n")]
    assert 'gate(request, "person")' in closed and "raise HTTPException(401" in closed and "no-store" in closed
    assert "days: int = Query(30, ge=1, le=90)" in closed and "assigned_to(person, days)" in closed, \
        "Done's closed tasks come through the same read and the same rule, a bounded window"
    fn = ROUTER[ROUTER.index("async def assigned_to"):ROUTER.index('@router.get("/_tasks/mine"')]
    assert 'psr._live(project, access["member"])' in fn, "a private site's non-member gets none of its tasks"
    assert "if not st.enabled(manifest):" in fn, "a site with tasks off gives none"
    assert "st.readable(ts, person, s[\"view\"], access[\"manager\"], hidden)" in fn


@pg
def test_assigned_finds_a_persons_and_their_groups_open_tasks_only():
    async def run():
        c = await _fresh()
        try:
            await c.execute("CREATE TABLE IF NOT EXISTS project_site_addressee_person "
                            "(project text, addressee text, email text, PRIMARY KEY (project, addressee, email))")
            await c.execute("INSERT INTO project_site_addressee_person VALUES ('p', 'eepc', 'ana@x.org') "
                            "ON CONFLICT DO NOTHING")
            v = view(member=True, manager=True)
            mk = lambda title, who: st.create(c, "p", 1, MGR, v, {"title": title, "source": {"kind": "request"},
                                                                    "assignee": who}, groups=["eepc"], people=[5, 6])
            a = await mk("to ana", "person:5")
            await mk("to bo", "person:6")
            await mk("to the group", "group:eepc")
            await st.update(c, "p", a["number"], 1, MGR, {"base_updated_at": a["updated_at"], "status": "done", "note": "ok"})
            groups = await st.groups_of(c, "ANA@x.org")
            assert groups == {"p": ["eepc"]}
            got = sorted(t["title"] for t in await st.assigned(c, 5, groups))
            assert got == ["to the group"], "a Done task drops off; another person's never appears"
            # Tasks' Done (owner, 2026-12-04): closed=N lists what was closed as DONE in N days, never a dropped one.
            d = await mk("dropped", "person:5")
            await st.update(c, "p", d["number"], 1, MGR, {"base_updated_at": d["updated_at"], "status": "dropped", "note": "no"})
            done = await st.assigned(c, 5, groups, 30)
            assert [t["title"] for t in done] == ["to ana"] and done[0]["closed_at"], done
            await c.execute("UPDATE project_site_task SET closed_at = now() - interval '40 days' WHERE number = $1", a["number"])
            assert await st.assigned(c, 5, groups, 30) == [], "closed before the window: not listed"
        finally:
            await c.close()
    asyncio.run(run())


# ── PR 5: notices and a question's tasks ──────────────────────────────────────

def test_notices_go_through_the_one_rule_and_reading_a_task_marks_it_seen():
    body = ROUTER[ROUTER.index("async def task_notices"):]
    body = body[:body.index("\n@router")]
    assert "await _visible_tasks(conn, s)" in body
    assert "_notice_items(notices, tasks, s[\"view\"])" in body, "notices only for tasks the one rule lets them read"
    items = ROUTER[ROUTER.index("def _notice_items"):]
    assert 'by_id = {t["id"]: t for t in readable_tasks}' in items and "if t is None" in items
    read = ROUTER[ROUTER.index("async def read_task"):]
    read = read[:read.index("\n@router")]
    assert read.index("_readable_task(conn, s, n)") < read.index('st.mark_seen(conn, s["person"].id, t["id"])'), \
        "only a task the reader may read is marked seen"


async def _closed(c, person):
    return [n["task_id"] for n in await pn.of_person(c, person, "p", unseen=True) if n["kind"] == "task_closed"]


@pg
def test_a_done_task_notifies_the_people_who_answered_until_they_open_it():
    async def run():
        c = await _fresh()
        try:
            await sc.ensure_schema(c)
            v = view(member=True, manager=True)
            ans = await sc.submit(c, 6, "p", MANIFEST, 1, "question", "open", "my answer")
            await sc.submit(c, 7, "p", MANIFEST, 1, "question", "ours", "other question")
            await sc.submit(c, 5, "p", MANIFEST, 1, "question", "open", "the manager answered too")
            t = await st.create(c, "p", 5, MGR, v, {"title": "act on Q1", "source": {"kind": "question", "ref": "Q1"}})
            assert await _closed(c, 6) == [], "open: no done notice"
            made = await pn.of_person(c, 6, "p")
            assert [(n["kind"], n["reason"]) for n in made] == [("task_made", "question")], "made from a question they answered"
            t = await st.update(c, "p", t["number"], 5, MGR, {"base_updated_at": t["updated_at"], "status": "done",
                                                               "note": "DCAS sent the list"})
            assert await _closed(c, 6) == [t["id"]]
            note = [n for n in await pn.of_person(c, 6, "p") if n["kind"] == "task_closed"][0]
            assert (note["closed_as"], note["note"]) == ("done", "DCAS sent the list")
            assert await _closed(c, 7) == [], "they answered another question"
            assert await pn.of_person(c, 5, "p") == [], "the manager is never told of their own change"
            await pn.seen_task(c, 6, t["id"])
            assert await _closed(c, 6) == [], "opened: the notice stops"
            await c.execute("UPDATE project_site_comment SET status = 'hidden' WHERE id = $1", ans["id"])
            t2 = await st.task(c, "p", t["number"])
            await st.update(c, "p", t2["number"], 5, MGR, {"base_updated_at": t2["updated_at"], "status": "open"})
            t3 = await st.task(c, "p", t["number"])
            await st.update(c, "p", t3["number"], 5, MGR, {"base_updated_at": t3["updated_at"], "status": "done", "note": "again"})
            assert await _closed(c, 6) == [], "a hidden answer is no answer"
        finally:
            await c.close()
    asyncio.run(run())


# ── many sources (owner, 2026-11-02; docs/CONTRIBUTION-LOOP-PLAN.md §2) ─────────

def S(kind, target_kind=None, target_id=None, comment_id=None, made_from=False, ref=None):
    return {"kind": kind, "ref": ref or target_id, "target_kind": target_kind, "target_id": target_id,
            "comment_id": comment_id, "made_from": made_from}


def test_a_task_is_as_private_as_its_most_private_source():
    public = S("question", "question", "open", made_from=True)
    both = {"number": 1, "sources": [public, S("answer", "question", "ours", comment_id=9)]}
    assert st.visible(both, view(member=False)) is False, "one members-only source hides it from non-members"
    assert st.visible(both, view(member=True)) is True
    wide = {"number": 2, "sources": [S("request", made_from=True), public]}
    assert st.visible(wide, view(member=False)) is True
    gone = {"number": 3, "sources": [public, S("question", "question", "gone")]}
    assert st.visible(gone, view(member=True)) is False, "a retired source hides it from everyone"


def test_a_hidden_answer_in_any_source_hides_the_task_from_all_but_managers():
    t = {"number": 1, "sources": [S("question", "question", "open", made_from=True),
                                  S("answer", "question", "open", comment_id=9)]}
    assert st.readable([t], ME, view(member=True), manager=False, hidden_comments=frozenset({9})) == []
    assert st.readable([t], ME, view(member=True, manager=True), manager=True, hidden_comments=frozenset({9})) == [t]


def test_a_task_without_source_rows_reads_its_own_columns():
    t = T(source_kind="question", target_kind="question", target_id="ours")
    assert st.sources_of(t)[0]["made_from"] is True and st.sources_of(t)[0]["target_id"] == "ours"
    assert st.visible(t, view(member=False)) is False


def test_question_slugs_lists_each_question_once_made_from_first():
    t = {"sources": [S("answer", "question", "open", comment_id=4, made_from=True), S("question", "question", "ours"),
                     S("answer", "question", "open", comment_id=5), S("decision", "document", "d-2026-10-01")]}
    assert st.question_slugs(t) == ["open", "ours"]


def test_a_source_that_hides_the_task_from_its_readers_needs_confirming():
    out = view(member=False)
    before = [S("question", "question", "open", made_from=True)]
    after = before + [S("question", "question", "ours")]
    with pytest.raises(st.Narrows):
        st.check_narrow(before, after, out, None)
    st.check_narrow(before, after, out, True)
    st.check_narrow(before, after, None, None)                 # a private site: every reader is a member
    st.check_narrow(after, after + [S("request")], out, None)  # already members-only: nothing narrows
    st.check_narrow(before, before + [S("request")], out, None)


def test_the_write_path_is_handed_the_outsiders_view_and_the_writers_view():
    for name in ("create_task", "update_task"):
        body = ROUTER[ROUTER.index(f"async def {name}"):]
        body = body[:body.index("\n@router")]
        assert "outsider_view=_outsider_view(s)" in body, name
    assert 'view=s["view"], outsider_view=_outsider_view(s)' in ROUTER[ROUTER.index("async def update_task"):]
    fn = ROUTER[ROUTER.index("def _outsider_view"):ROUTER.index("async def _members")]
    assert "ps.is_private(" in fn and "member=False, manager=False" in fn
    assert "(st.Stale, st.Narrows)" in ROUTER, "refused unconfirmed: 409"


def test_a_questions_tasks_are_found_through_every_source():
    assert ROUTER.count("if slug and (slug in st.question_slugs(t) or slug in st.waiting_slugs(t))") == 2, \
        "the list's ?question= and the connector's question filter: a task from it or waiting on it"
    assert '"questions": st.question_slugs(t)' in ROUTER


@pg
def test_the_move_gives_each_existing_task_its_one_source_once():
    async def run():
        c = await _fresh()
        try:
            v = view(member=True, manager=True)
            t = await st.create(c, "p", 5, MGR, v, {"title": "old", "source": {"kind": "question", "ref": "Q1"}})
            await c.execute("DELETE FROM project_site_task_source")      # as it stood before 2026-11-02
            st._ready = False
            await st.ensure_schema(c)
            st._ready = False
            await st.ensure_schema(c)                                    # every start runs it: nothing twice
            rows = await c.fetch("SELECT kind, ref, target_id, made_from, added_by FROM project_site_task_source")
            assert [tuple(r) for r in rows] == [("question", "open", "open", True, 5)]
            assert (await st.task(c, "p", t["number"]))["sources"][0]["made_from"] is True
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_sources_are_added_and_removed_and_the_made_from_one_stays():
    async def run():
        c = await _fresh()
        try:
            await sc.ensure_schema(c)
            v = view(member=True, manager=True)
            out = view(member=False)
            a1 = await sc.submit(c, 6, "p", MANIFEST, 1, "question", "open", "first answer")
            a2 = await sc.submit(c, 7, "p", MANIFEST, 1, "question", "open", "second answer")
            t = await st.create(c, "p", 5, MGR, v, {"title": "from two answers",
                                                    "source": {"kind": "answer", "ref": str(a1["id"])},
                                                    "sources": [{"kind": "answer", "ref": str(a2["id"])},
                                                                {"kind": "answer", "ref": str(a1["id"])}]},
                                outsider_view=out)
            assert [(x["kind"], x["comment_id"], x["made_from"]) for x in t["sources"]] == \
                [("answer", a1["id"], True), ("answer", a2["id"], False)], "the repeat of the made-from one is dropped"
            with pytest.raises(st.Narrows):
                await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "add_sources": [{"kind": "question", "ref": "Q3"}]},
                                view=v, outsider_view=out)
            assert len((await st.task(c, "p", 1))["sources"]) == 2, "refused: nothing stored"
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"], "confirm_narrow": True,
                                                    "add_sources": [{"kind": "question", "ref": "Q3"}]},
                                view=v, outsider_view=out)
            assert st.question_slugs(t) == ["open", "ours"] and not st.visible(t, out)
            made = t["sources"][0]
            with pytest.raises(st.Invalid, match="made from stays"):
                await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "remove_sources": [{"id": made["id"]}]}, view=v)
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "remove_sources": [{"kind": "question", "ref": "Q3"}]}, view=v)
            assert len(t["sources"]) == 2 and st.visible(t, out), "removing the members-only source opens it again"
            with pytest.raises(st.Invalid):
                await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "remove_sources": [{"kind": "question", "ref": "Q3"}]}, view=v)
            kinds = [(e["kind"], e["from"], e["to"]) for e in await st.events(c, t["id"]) if e["kind"] == "source"]
            assert kinds == [("source", None, f"answer:{a2['id']}"), ("source", None, "question:ours"),
                             ("source", "question:ours", None)]
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_done_task_notifies_the_answerers_of_every_question_it_comes_from():
    async def run():
        c = await _fresh()
        try:
            await sc.ensure_schema(c)
            v = view(member=True, manager=True)
            await sc.submit(c, 6, "p", MANIFEST, 1, "question", "open", "answer on Q1")
            await sc.submit(c, 7, "p", MANIFEST, 1, "question", "ours", "answer on Q3")
            t = await st.create(c, "p", 5, MGR, v, {"title": "both", "source": {"kind": "question", "ref": "Q1"}})
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "add_sources": [{"kind": "question", "ref": "Q3"}]}, view=v)
            await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"], "status": "done", "note": "shipped"})
            assert await _closed(c, 6) == [t["id"]]
            assert await _closed(c, 7) == [t["id"]], "an added source counts"
        finally:
            await c.close()
    asyncio.run(run())


# ── "Led to T5": the refs door (docs/CONTRIBUTION-LOOP-PLAN.md §3) ─────────────

def _refs_body():
    body = ROUTER[ROUTER.index("async def task_refs"):]
    return body[:body.index("\n@router")]


def test_the_refs_door_gives_signed_out_readers_numbers_statuses_and_titles_only():
    body = _refs_body()
    assert 'response.headers["Cache-Control"] = "no-store"' in body
    assert 'gate(request, "person")' in body, "the machine credential always; a bad person token is refused"
    assert 'psr._live(project, access["member"])' in body, "a private site's non-member gets no site"
    assert "st.enabled(manifest)" in body
    # signed out: the non-member view, through visible() with hidden answers; signed in: the one rule
    assert 'if person is None:\n        tasks = [t for t in tasks if st.visible(t, view, False, hidden)]' in body
    assert 'st.readable(tasks, person, view, access["manager"], hidden)' in body
    ref = body[body.index("ref = {"):body.index("for slug in")]
    assert '"title": t["title"]' in ref and "if person" not in ref, "the title, signed in or out (owner, 2026-11-16)"
    for word in ('"body"', '"note"', '"links"', '"assignee"', "href"):
        assert word not in body, f"the refs door never carries {word}"


def test_the_refs_door_is_declared_before_a_task_number():
    assert ROUTER.index('"/{project}/tasks/refs"') < ROUTER.index('"/{project}/tasks/{number}"')



# ── the notice store (modules/personnotices; docs/CONTRIBUTION-LOOP-PLAN.md §5) ─────

@pg
def test_a_task_from_an_answer_tells_its_author_once_and_the_backfill_writes_nothing_twice():
    async def run():
        c = await _fresh()
        try:
            await sc.ensure_schema(c)
            v = view(member=True, manager=True)
            a1 = await sc.submit(c, 6, "p", MANIFEST, 1, "question", "open", "answer one")
            a2 = await sc.submit(c, 6, "p", MANIFEST, 1, "question", "open", "answer two, same person")
            a3 = await sc.submit(c, 7, "p", MANIFEST, 1, "question", "open", "someone else")
            t = await st.create(c, "p", 5, MGR, v, {"title": "from two of hers", "source": {"kind": "answer", "ref": str(a1["id"])},
                                                    "sources": [{"kind": "answer", "ref": str(a2["id"])}]})
            got = await pn.of_person(c, 6, "p")
            assert [(n["kind"], n["reason"], n["task_id"]) for n in got] == [("task_made", "answer", t["id"])], \
                "one notice for two of her answers on one task"
            assert await pn.of_person(c, 7, "p") == [], "an answer the task does not come from is not told"
            t = await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "add_sources": [{"kind": "answer", "ref": str(a3["id"])}]}, view=v)
            assert [n["kind"] for n in await pn.of_person(c, 7, "p")] == ["task_made"], "an added source tells its author"
            assert len(await pn.of_person(c, 6, "p")) == 1, "and nobody twice"
            before = await c.fetchval("SELECT count(*) FROM person_notice")
            assert await pn.backfill(c) == {"task_made": 0, "task_closed": 0}
            await c.execute("DELETE FROM person_notice")
            assert (await pn.backfill(c))["task_made"] == 2, "the backfill tells the two authors"
            assert await c.fetchval("SELECT count(*) FROM person_notice") == before
            made_at = await c.fetchval("SELECT created_at FROM project_site_task WHERE id = $1", t["id"])
            assert await c.fetchval("SELECT min(created_at) FROM person_notice") == made_at, "dated when the task was made"
            assert await c.fetchval("SELECT count(*) FROM person_notice WHERE emailed_at IS NOT NULL") == 0
        finally:
            await c.close()
    asyncio.run(run())


@pg
def test_a_refused_task_tells_nobody():
    async def run():
        c = await _fresh()
        try:
            await sc.ensure_schema(c)
            v = view(member=True, manager=True)
            a = await sc.submit(c, 6, "p", MANIFEST, 1, "question", "open", "an answer")
            t = await st.create(c, "p", 5, MGR, v, {"title": "x", "source": {"kind": "answer", "ref": str(a["id"])}})
            with pytest.raises(st.Narrows):
                await st.update(c, "p", 1, 5, MGR, {"base_updated_at": t["updated_at"],
                                                    "add_sources": [{"kind": "question", "ref": "Q3"}]},
                                view=v, outsider_view=view(member=False))
            assert len(await pn.of_person(c, 6, "p")) == 1, "the refused change wrote no notice"
        finally:
            await c.close()
    asyncio.run(run())


def test_every_task_write_tells_people_inside_its_own_transaction():
    src = open(os.path.join(API, "modules", "sitetasks.py")).read()
    create = src[src.index("async def create("):src.index("def _ts(")]
    assert create.index("async with conn.transaction():") < create.index("await pn.task_made(conn, r[\"id\"], project, person_id)")
    update = src[src.index("async def update("):src.index("# ── comments")]
    assert "await pn.task_made(conn, r[\"id\"], project, person_id)" in update
    assert "await pn.task_closed(conn, r[\"id\"], project, person_id, closed_event)" in update
    assert "done_for_answerer" not in src, "one owner of the done notice: the store"
    assert "pn.of_person(" in ROUTER[ROUTER.index("async def task_notices"):]
    read = ROUTER[ROUTER.index("async def read_task"):]
    assert read.index("_readable_task(conn, s, n)") < read.index('pn.seen_task(conn, s["person"].id, t["id"])')


# ── a task's sources in context (owner, 2026-11-02) ─────────────────────────────

def test_a_task_read_carries_each_sources_question_and_words_only_as_the_viewer_may_see_them():
    full = ROUTER[ROUTER.index("async def _full("):ROUTER.index("def _value_label")]
    assert 'out["sources"] = await _with_context(conn, s, t, out["sources"])' in full
    ctx = ROUTER[ROUTER.index("async def _with_context("):ROUTER.index("async def _full(")]
    assert 'view, manager = s["view"], s["access"]["manager"]' in ctx, "the viewer's own view of the live version"
    assert 'c["status"] == "published" or manager' in ctx, "a hidden answer reaches managers alone"
    assert '"hidden": c["status"] == "hidden"' in ctx and '"private": c["status"] == sc.TEAM' in ctx
    assert "await _names(" in ctx, "public credit for readers, as everywhere on the task"
    assert "project = $1" in ctx, "an answer of this project only"
