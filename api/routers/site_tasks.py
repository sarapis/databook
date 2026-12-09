"""Tasks on a project site, over HTTP (docs/SITE-TASKS-PLAN.md PR 1; modules/sitetasks).

Every endpoint needs the app's machine credential AND a signed-in person (gate "person"):
signed out there are no tasks. A private site answers a non-member exactly as no site
(project_sites._live). A site whose tasks are off (`project.tasks`, Manage site) has none:
404. Reads go through sitetasks.readable(), the one read rule; writes through
sitetasks.create()/update(), the one write path, managers only. Answers are `no-store`
and live under /project-sites, never the edge-cached /oce/.
"""
from __future__ import annotations

import logging
import os
import sys

import asyncpg
from fastapi import APIRouter, Body, HTTPException, Query, Request, Response

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import annotate
    import personnotices as pn
    import projectsites as ps
    import siteaddress
    import sitecomments as sc
    import sitemcp
    import sitetasks as st
    import useridentity
except ImportError:                                     # pragma: no cover
    from modules import sitemcp
    from modules import annotate
    from modules import personnotices as pn
    from modules import projectsites as ps
    from modules import siteaddress
    from modules import sitecomments as sc
    from modules import sitetasks as st
    from modules import useridentity

from modules.pgint import Int8Id
from routers import project_sites as psr
from routers.org_admin import gate

router = APIRouter(prefix="/project-sites", tags=["Project sites: tasks"])

logger = logging.getLogger(__name__)

# The live grants that can bear on ONE project: its own, and the scope-less site levels.
# ⚠ What they MEAN is modules/access's alone: no role is named in this SQL or compared in this
# file (test_access_model.py::test_no_api_sql_names_a_grant_role). A role list here went stale
# when the access model renamed the Manager's grant (2026-11-23): Managers stopped being told.
PROJECT_GRANTS_SQL = (
    "SELECT p.id, p.display_name, p.public_attribution, g.role, g.scope, g.expires_at "
    "FROM grants g JOIN person p ON p.id = g.person_id "
    f"WHERE {useridentity.LIVE_GRANT.replace('revoked_at', 'g.revoked_at').replace('expires_at', 'g.expires_at')} "
    "AND (g.scope = $1 OR g.scope IS NULL) AND p.disabled_at IS NULL ORDER BY p.id, g.id")


def _access_by_person(rows) -> dict:
    """{person_id: (their first row, their Access)}, in the rows' order: each person's grants
    resolved by modules/access."""
    grants, first = {}, {}
    for r in rows:
        first.setdefault(r["id"], r)
        grants.setdefault(r["id"], []).append({"role": r["role"], "scope": r["scope"], "expires_at": r["expires_at"]})
    resolve = useridentity._access().resolve
    return {i: (first[i], resolve(grants[i])) for i in first}


async def _site(request: Request, project: str, response: Response | None = None) -> dict:
    """Who is asking and what they see: {person, access, row, manifest (the full live
    one), view (theirs)}. 401 signed out; 404 for a private site's non-member, or when
    the site has no tasks."""
    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "tasks need a signed-in person")
    access = ps.project_access(person, project)
    row, manifest = await psr._live(project, access["member"])
    if not st.enabled(manifest):
        raise HTTPException(404, "this site has no tasks")
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    return {"project": project, "person": person, "access": access, "row": row, "manifest": manifest, "view": view}


def _outsider_view(s: dict) -> dict | None:
    """What a signed-in reader who is NOT a member sees of the live version: the write
    path refuses, unconfirmed, a source that would hide a task from them (sitetasks.Narrows).
    None on a private site, where every reader is a member."""
    if ps.is_private(s["manifest"]):
        return None
    return ps.for_viewer(s["project"], s["manifest"], {}, member=False, manager=False)["manifest"]


async def _members(project: str) -> dict:
    """{person_id: (display_name, public_attribution)} for the project's members (Member and
    up on it, or an admin; modules/access): the people a task may be assigned to."""
    try:
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            rows = await acc.fetch(PROJECT_GRANTS_SQL, f"project:{project}")
    except (OSError, asyncpg.PostgresError) as e:
        logger.warning("[tasks] members of %s unreadable: %s", project, type(e).__name__)
        return {}
    return {i: (r["display_name"], r["public_attribution"])
            for i, (r, a) in _access_by_person(rows).items() if a.member(project)}


async def _names(ids, manager: bool) -> dict:
    """{person_id: what this viewer reads}: the public credit (annotate.credits: a name only
    for those who opted in, else "a Databook User"). A MANAGER reads the names of the
    people they assign and whose comments they moderate, as a reviewer reads a
    contributor's in a moderation queue."""
    ids = sorted({int(i) for i in ids if i is not None})
    if not ids:
        return {}
    try:
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            if not manager:
                return await annotate.credits(acc, ids)
            rows = await acc.fetch("SELECT id, display_name, public_attribution FROM person "
                                   "WHERE id = ANY($1::bigint[])", ids)
            return {r["id"]: r["display_name"] or sc.ANONYMOUS_CREDIT for r in rows}
    except (OSError, asyncpg.PostgresError):
        return {}


def _groups(manifest: dict) -> dict:
    """The site's addressees, {key: name}: the groups a task may be assigned to."""
    return {k: (v or {}).get("name") or k for k, v in (manifest.get("addressees") or {}).items()}


async def _my_groups(conn, project: str, person) -> list:
    return await siteaddress.addressees_of(conn, project, getattr(person, "email", None))


async def _managers(project: str) -> set | None:
    """The project's own managers: Manager and up on it BY A GRANT (modules/access.projects_at).
    Databook admins manage every project, but are not told about every one.
    None when the accounts DB could not be read: unknown, never "no managers" (review
    2026-11-20 L10); the caller says so at ERROR."""
    try:
        pool = await useridentity._accounts()
        async with pool.acquire() as acc:
            rows = await acc.fetch(PROJECT_GRANTS_SQL, f"project:{project}")
        return {i for i, (_, a) in _access_by_person(rows).items() if project in a.projects_at(2)}
    except (OSError, asyncpg.PostgresError) as e:
        logger.warning("[tasks] managers of %s unreadable: %s", project, type(e).__name__)
        return None


async def question_moved(conn, project: str, slug: str, move: str, actor) -> int:
    """A question was first answered, or resolved: tell the assignee and the project's managers
    of each open task that waits on it (personnotices.question_moved; QUESTIONS-ANSWER-FLOW-PLAN
    §2 J5). Called by every path that publishes an answer or resolves a question. A failure
    to tell is logged, never raised: the answer is already posted."""
    try:
        await st.ensure_schema(conn)
        rows = await conn.fetch(
            "SELECT DISTINCT t.id, t.assignee_kind, t.assignee FROM project_site_task_source s "
            "JOIN project_site_task t ON t.id = s.task_id WHERE s.project = $1 AND s.role = 'waits_on' "
            "AND s.target_kind = 'question' AND s.target_id = $2 AND t.status NOT IN ('done', 'dropped')", project, slug)
        if not rows:
            return 0
        managers = await _managers(project)
        if managers is None:
            # The assignees are still told; the managers are not, and that is an ERROR (a Sentry
            # event), never a silent empty set (review 2026-11-20 L10). Nothing retries it.
            logger.error("[tasks] %s's managers were not told that %s was %s: accounts unreadable", project, slug, move)
            managers = set()
        people = {r["id"]: managers | ({int(r["assignee"])} if r["assignee_kind"] == "person" else set()) for r in rows}
        return await pn.question_moved(conn, project, slug, move, people, actor)
    except (OSError, asyncpg.PostgresError) as e:
        logger.error("[tasks] telling %s's waiting tasks that %s was %s failed: %s", project, slug, move, type(e).__name__)
        return 0


async def first_answer(conn, project: str, slug: str, comment_id: int, actor) -> int:
    """After an answer is published on a question: if it is the question's FIRST published
    answer, its waiting tasks' people are told (question_moved)."""
    try:
        await sc.ensure_schema(conn)
        first = await conn.fetchval(
            "SELECT min(id) FROM project_site_comment WHERE project = $1 AND target_kind = 'question' "
            "AND target_id = $2 AND status = 'published'", project, slug)
    except (OSError, asyncpg.PostgresError) as e:
        logger.error("[tasks] first answer on %s/%s unreadable: %s", project, slug, type(e).__name__)
        return 0
    if first is None or int(first) != int(comment_id):
        return 0
    return await question_moved(conn, project, slug, "answered", actor)

def _source_out(src: dict, view: dict) -> dict:
    """How one source reads, and where it points (relative to the site's root)."""
    k = src["kind"]
    out = {"id": src.get("id"), "kind": k, "ref": src.get("ref"), "label": st.SOURCE_LABELS[k], "href": None,
           "made_from": bool(src.get("made_from")), "question": None, "comment_id": src.get("comment_id"),
           "role": st.role_of(src), "role_label": st.ROLE_LABELS[st.role_of(src)]}
    if k in ("question", "answer") and src.get("target_id"):
        q = next((q for q in view.get("questions") or [] if sc.question_slug(q) == src["target_id"]), None)
        if q and q.get("number") is not None:
            out["label"] = f"Q{q['number']}" + (" (an answer)" if k == "answer" else "")
            out["question"] = q["number"]
            out["href"] = f"/questions#q{q['number']}"
    elif k == "decision" and src.get("target_id"):
        d = next((d for d in view.get("docs") or [] if d.get("slug") == src["target_id"]), None)
        out["label"] = (d or {}).get("title") or src["target_id"]
        out["href"] = f"/{src['target_id']}" + (f"#{src['anchor']}" if src.get("anchor") else "")
    elif k == "comment" and src.get("target_id"):
        out["label"] = "a comment on " + sc.label(view, src["target_kind"], src["target_id"])
        out["href"] = sc.anchor(view, src["target_kind"], src["target_id"])
    elif k == "external" and str(src.get("ref") or "").startswith("https://"):
        out["href"] = src["ref"]
    return out


def _sources(t: dict, view: dict) -> list:
    """Every source of a task, made-from first."""
    return [_source_out(x, view) for x in st.sources_of(t)]


def _source(t: dict, view: dict) -> dict:
    """The source a task was made from (the one a one-line listing names)."""
    return _sources(t, view)[0]


def _from_line(t: dict, view: dict) -> str:
    """"Q4 (an answer)", or "Q4 (an answer) and 2 more": what a task comes FROM, in one line
    (a question it waits on is not where it comes from)."""
    srcs = [x for x in _sources(t, view) if x["role"] == "from"] or _sources(t, view)
    return srcs[0]["label"] + (f" and {len(srcs) - 1} more" if len(srcs) > 1 else "")


def _shape(t: dict, view: dict, names: dict, groups: dict, me) -> dict:
    a = None
    if t.get("assignee_kind") == "person":
        pid = int(t["assignee"])
        a = {"kind": "person", "id": pid, "name": names.get(pid) or sc.ANONYMOUS_CREDIT,
             "me": me is not None and me.id == pid}
    elif t.get("assignee_kind") == "group":
        a = {"kind": "group", "id": t["assignee"], "name": groups.get(t["assignee"], t["assignee"])}
    return {"number": t["number"], "ref": f"T{t['number']}", "title": t["title"], "body": t["body"],
            # The questions it comes from (a question source, or an answer's), for each question's task line.
            "questions": st.question_slugs(t),
            "question": (st.question_slugs(t) or [None])[0],
            # The questions it waits on (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.1), for the task's Waiting on block.
            "waiting": st.waiting_slugs(t),
            # The page it will change (open) or changed (closed), when any reader may be shown it (§4.2).
            "affects": st.affects(t.get("outcome_url"), t.get("project") or ""),
            "status": t["status"], "status_label": st.STATUS_LABELS[t["status"]], "assignee": a,
            "source": _source(t, view), "sources": _sources(t, view), "from_line": _from_line(t, view),
            "links": [{**ln, "href": st.link_href(ln)} for ln in t["links"]],
            "outcome": t.get("outcome"), "outcome_url": t.get("outcome_url"),
            "created_at": t["created_at"], "updated_at": t["updated_at"], "closed_at": t["closed_at"]}


async def _visible_tasks(conn, s: dict) -> list:
    tasks = await st.tasks_of(conn, s["project"])
    hidden = await st.hidden_comments(conn, s["project"], tasks)
    return st.readable(tasks, s["person"], s["view"], s["access"]["manager"], hidden)


async def assigned_to(person, closed_days: int = 0) -> dict:
    """{project: [task, ...]}: the open site tasks assigned to this person, or to a group
    they are in, on every site that has tasks on, each through THAT site's one read rule
    (their view of its live version). The Dashboard's Do Next and the menu's Your work count
    read this, and nothing else. A site that cannot be read, or has tasks off, gives none.
    With `closed_days`, the ones closed as done in that many days instead (Tasks' Done)."""
    if person is None:
        return {}
    conn = await psr._conn()
    try:
        groups = await st.groups_of(conn, getattr(person, "email", None))
        tasks = await st.assigned(conn, person.id, groups, closed_days)
    finally:
        await conn.close()
    by_project: dict = {}
    for t in tasks:
        by_project.setdefault(t["project"], []).append(t)
    out = {}
    for project, ts in by_project.items():
        access = ps.project_access(person, project)
        try:
            _, manifest = await psr._live(project, access["member"])
        except HTTPException:
            continue
        if not st.enabled(manifest):
            continue
        s = await site_for(project, person, access, manifest)
        conn = await psr._conn()
        try:
            hidden = await st.hidden_comments(conn, project, ts)
        finally:
            await conn.close()
        mine = st.readable(ts, person, s["view"], access["manager"], hidden)
        if mine:
            out[project] = [{"number": t["number"], "ref": f"T{t['number']}", "title": t["title"],
                             "status": t["status"], "status_label": st.STATUS_LABELS[t["status"]],
                             "updated_at": t["updated_at"], "closed_at": t.get("closed_at"), "site": (s["manifest"].get("project") or {}).get("name") or project}
                            for t in mine]
    return out


async def led_to(person, comments: list) -> dict:
    """{answer id: [ref, ...]}: the tasks each of this person's answers led to, on every
    site with tasks on, each through THAT site's one read rule (their view of its live
    version): the "Led to" column of /my/contributions (docs/CONTRIBUTION-LOOP-PLAN.md §4).
    A site that cannot be read, or has tasks off, gives none."""
    ids = [int(c["id"]) for c in comments if c.get("target_kind") == "question"]
    if person is None or not ids:
        return {}
    conn = await psr._conn()
    try:
        await st.ensure_schema(conn)
        rows = await conn.fetch("SELECT DISTINCT s.project, s.comment_id, s.task_id FROM project_site_task_source s "
                                "WHERE s.kind = 'answer' AND s.comment_id = ANY($1::bigint[])", ids)
        by_project: dict = {}
        for r in rows:
            by_project.setdefault(r["project"], []).append(r)
        out: dict = {}
        for project, rs in by_project.items():
            access = ps.project_access(person, project)
            try:
                _, manifest = await psr._live(project, access["member"])
            except HTTPException:
                continue
            if not st.enabled(manifest):
                continue
            s = await site_for(project, person, access, manifest)
            tasks = await st.tasks_of(conn, project)
            hidden = await st.hidden_comments(conn, project, tasks)
            mine = {t["id"]: t for t in st.readable(tasks, person, s["view"], access["manager"], hidden)}
            for r in sorted(rs, key=lambda r: (mine[r["task_id"]]["number"] if r["task_id"] in mine else 0)):
                t = mine.get(r["task_id"])
                if t is not None:
                    out.setdefault(str(r["comment_id"]), []).append(
                        {"project": project, "number": t["number"], "ref": f"T{t['number']}", "title": t["title"],
                         "status": t["status"], "status_label": st.STATUS_LABELS[t["status"]]})
        return out
    finally:
        await conn.close()


@router.get("/_tasks/mine", summary="Open site tasks assigned to the signed-in person, every site (signed in)")
async def my_tasks(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    mine = await assigned_to(person)
    return {"projects": {p: {"count": len(ts), "tasks": ts} for p, ts in mine.items()}}


@router.get("/_tasks/closed", summary="Site tasks assigned to the signed-in person and closed as done in the last N days, every site (signed in)")
async def my_closed_tasks(request: Request, response: Response, days: int = Query(30, ge=1, le=90)):
    """Tasks' Done list (owner, 2026-12-04): the same read and the same one rule as /_tasks/mine, a bounded window."""
    response.headers["Cache-Control"] = "no-store"
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    mine = await assigned_to(person, days)
    return {"projects": {p: {"count": len(ts), "tasks": ts} for p, ts in mine.items()}}


@router.get("/{project}/tasks", summary="A site's tasks this person may read (signed in)")
async def list_tasks(project: str, request: Request, response: Response, status: str = "", mine: bool = False,
                     question: str = "", assignee: str = ""):
    s = await _site(request, project, response)
    conn = await psr._conn()
    try:
        tasks = await _visible_tasks(conn, s)
        my_groups = await _my_groups(conn, s["project"], s["person"]) if mine else []
    finally:
        await conn.close()
    if status:
        want = {x.strip().lower().replace(" ", "_") for x in status.split(",")}
        if not want <= set(st.STATUSES) | {"active"}:
            raise HTTPException(422, f"status is one of: {', '.join(st.STATUSES)}, active")
        tasks = [t for t in tasks if t["status"] in want or ("active" in want and t["status"] not in st.CLOSED)]
    if mine:
        me = str(s["person"].id)
        tasks = [t for t in tasks if (t["assignee_kind"] == "person" and t["assignee"] == me)
                 or (t["assignee_kind"] == "group" and t["assignee"] in my_groups)]
    if question:
        q = st._question(s["view"], question)
        slug = sc.question_slug(q) if q else None
        tasks = [t for t in tasks if slug and (slug in st.question_slugs(t) or slug in st.waiting_slugs(t))]
    if assignee:
        kind, _, val = assignee.partition(":")
        tasks = [t for t in tasks if t["assignee_kind"] == kind and t["assignee"] == val]
    names = await _names([t["assignee"] for t in tasks if t["assignee_kind"] == "person"], s["access"]["manager"])
    groups = _groups(s["manifest"])
    return {"project": s["project"], "viewer": {**s["access"], "may_comment": s["access"]["member"]},
            "statuses": st.STATUS_LABELS, "groups": groups,
            "tasks": [_shape(t, s["view"], names, groups, s["person"]) for t in tasks]}


async def _readable_task(conn, s: dict, number: int) -> dict:
    """One task, if this viewer may read it; a hidden one is 404, like a missing one."""
    try:
        t = await st.task(conn, s["project"], number)
    except st.NotFound as e:
        raise HTTPException(404, str(e))
    hidden = await st.hidden_comments(conn, s["project"], [t])
    if not st.readable([t], s["person"], s["view"], s["access"]["manager"], hidden):
        raise HTTPException(404, f"no task T{number}")
    return t


async def _with_context(conn, s: dict, t: dict, shaped: list) -> list:
    """Each source with what it says (the task page's "Where it comes from"; owner, 2026-11-02):
    its question's text, and an answer's or comment's own words with who wrote it and when.
    Only what this viewer may read: the task is readable only if every source is (the one
    rule), and a moderator-hidden answer shows to managers alone, marked hidden."""
    view, manager = s["view"], s["access"]["manager"]
    srcs = st.sources_of(t)
    cids = sorted({int(x["comment_id"]) for x in srcs if x.get("comment_id") is not None})
    comments = {}
    if cids:
        await sc.ensure_schema(conn)
        comments = {r["id"]: r for r in await conn.fetch(
            "SELECT id, person_id, body, status, created_at FROM project_site_comment "
            "WHERE project = $1 AND id = ANY($2::bigint[])", s["project"], cids)}
    names = await _names([r["person_id"] for r in comments.values()], manager)
    for raw, out in zip(srcs, shaped):
        ctx = {}
        if raw.get("target_kind") == "question" and raw.get("target_id"):
            q = next((q for q in view.get("questions") or [] if sc.question_slug(q) == raw["target_id"]), None)
            if q is not None:
                ctx["question"] = {"number": q.get("number"), "html": q.get("body") or "",
                                   "href": f"/questions#q{q['number']}" if q.get("number") is not None else None}
        c = comments.get(raw.get("comment_id"))
        if c is not None and (c["status"] == "published" or manager):
            ctx["words"] = {"kind": raw.get("kind"), "body": c["body"], "by": names.get(c["person_id"]) or sc.ANONYMOUS_CREDIT,
                            "date": c["created_at"].isoformat(), "hidden": c["status"] == "hidden",
                            "private": c["status"] == sc.TEAM}
        out["context"] = ctx
    return shaped


async def _full(conn, s: dict, t: dict) -> dict:
    evs = await st.events(conn, t["id"], s["access"]["manager"])
    ids = [e["person_id"] for e in evs] + ([t["assignee"]] if t["assignee_kind"] == "person" else [])
    names = await _names(ids, s["access"]["manager"])
    groups = _groups(s["manifest"])
    out = _shape(t, s["view"], names, groups, s["person"])
    out["sources"] = await _with_context(conn, s, t, out["sources"])
    out["updated_at_raw"] = t["updated_at"]
    labels = {st.source_label_key(src): o["label"] for src, o in zip(st.sources_of(t), out["sources"])}
    manager = bool(s["access"]["manager"])
    out["events"] = [{**e, "by": names.get(e["person_id"]) or sc.ANONYMOUS_CREDIT,
                      "to_label": _value_label(e, names, groups, labels=labels, manager=manager),
                      "from_label": _value_label(e, names, groups, "from", labels=labels, manager=manager)}
                     for e in evs]
    for e in out["events"]:
        e.pop("person_id", None)
    return out


def _value_label(e: dict, names: dict, groups: dict, side: str = "to", labels: dict | None = None,
                 manager: bool = False):
    v = e.get(side)
    if v is None:
        return None
    if e["kind"] == "status":
        return st.STATUS_LABELS.get(v, v)
    if e["kind"] == "assignee":
        kind, _, val = v.partition(":")
        if kind == "person" and val.isdigit():
            return names.get(int(val)) or sc.ANONYMOUS_CREDIT
        return groups.get(val, val)
    if e["kind"] == "source":
        if v in (labels or {}):                      # a source the task still has: "Q9 (an answer)"
            return ("waits on " if v.startswith("waits_on:") else "") + labels[v]
        waits = v.startswith("waits_on:")
        kind, _, ref = (v[len("waits_on:"):] if waits else v).partition(":")
        # A source the task no longer has is checked against nobody's view: its ref (a members-only
        # question's slug, an answer's number) is shown to managers alone, who may read every
        # source; anyone else reads its kind only (review 2026-11-20 L10).
        if not manager:
            ref = ""
        if waits:
            return f"waits on {st.SOURCE_LABELS.get(kind, kind)}" + (f" ({ref})" if ref else "")
        return f"{st.SOURCE_LABELS.get(kind, kind)} ({ref})" if ref else st.SOURCE_LABELS.get(kind, kind)
    return v


@router.get("/{project}/tasks/activity", summary="Tasks made, done and dropped, for Activity (signed in)")
async def task_activity(project: str, request: Request, response: Response):
    """Activity's Tasks type: each task made, and each Done or Dropped with its note, newest
    first, for the tasks this viewer may read (the one rule) and no other."""
    s = await _site(request, project, response)
    conn = await psr._conn()
    try:
        tasks = {t["number"]: t for t in await _visible_tasks(conn, s)}
        evs = await st.recent_events(conn, s["project"])
    finally:
        await conn.close()
    out = []
    for e in evs:
        t = tasks.get(e["number"])
        if t is None or (e["kind"] == "status" and e["to"] not in st.CLOSED):
            continue
        out.append({"number": e["number"], "title": t["title"], "at": e["at"],
                    "what": "made" if e["kind"] == "created" else e["to"],
                    "label": f"T{e['number']} made" if e["kind"] == "created" else f"T{e['number']} {st.STATUS_LABELS[e['to']]}",
                    "note": e["note"] if e["kind"] == "status" else None,
                    "source": _source(t, s["view"])})
    return {"project": s["project"], "events": out}


@router.get("/{project}/tasks/notices", summary="What a reader should know about this site's tasks (signed in)")
async def task_notices(project: str, request: Request, response: Response, question: str = ""):
    """In-site notices (template v1.13.0; docs/CONTRIBUTION-LOOP-PLAN.md §4): how many open
    tasks are assigned to them or a group they are in, and, from the ONE notice store
    (modules/personnotices), each task made from their answers or questions, and each Done
    or Dropped, that they have not opened since (it stops showing once they do). Only tasks
    they may read now: the one rule."""
    s = await _site(request, project, response)
    conn = await psr._conn()
    try:
        tasks = await _visible_tasks(conn, s)
        groups = await _my_groups(conn, s["project"], s["person"])
        # On a question's own page, its resolution notice has been read (a GET that writes: never
        # while an admin views as someone, review 2026-11-14 M1).
        q = st._question(s["view"], question) if question else None
        if q is not None and not getattr(request.state, "viewing_as", False):
            await pn.seen_question(conn, s["person"].id, s["project"], sc.question_slug(q))
        notices = await pn.of_person(conn, s["person"].id, s["project"], unseen=True)
    finally:
        await conn.close()
    me = str(s["person"].id)
    assigned = [t for t in tasks if t["status"] not in st.CLOSED and (
        (t["assignee_kind"] == "person" and t["assignee"] == me) or (t["assignee_kind"] == "group" and t["assignee"] in groups))]
    return {"project": s["project"], "assigned": len(assigned), **_notice_items(notices, tasks, s["view"])}


def _notice_items(notices: list, readable_tasks: list, view: dict) -> dict:
    """{made: [...], done: [...], moved: [...]} from a person's notices, for the tasks they may
    read: a task's newest notice only (a Done task is not also announced as made). `moved`
    (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.6): a question a waiting task of theirs waits on
    was first answered or resolved, each with that question's number; one per task and move."""
    by_id = {t["id"]: t for t in readable_tasks}
    made, done, moved, said, said_moved = [], [], [], set(), set()
    resolved, said_resolved, suggested = [], set(), []
    for n in notices:                                   # newest first
        if n["kind"] == "recommendation_answered":
            # Someone they suggested answered (R3), while the question is one they may see.
            q = next((q for q in view.get("questions") or [] if sc.question_slug(q) == n.get("question")
                      and not q.get("hidden")), None)
            if q is not None and q.get("number") is not None:
                suggested.append({"notice": n["id"], "question": int(q["number"]), "answer": n.get("occurrence"),
                                  "at": n["created_at"]})
            continue
        if n["kind"] == "question_resolved":
            # A question they answered was resolved (§4.3): told while they may still see it, with
            # what was decided as the site reads it now (reopened since: not said).
            q = next((q for q in view.get("questions") or [] if sc.question_slug(q) == n.get("question")
                      and not q.get("hidden")), None)
            if q is None or q.get("number") is None or not q.get("resolution") or n["question"] in said_resolved:
                continue
            said_resolved.add(n["question"])
            resolved.append({"notice": n["id"], "question": int(q["number"]), "text": q["resolution"]["text"],
                             "reason": n["reason"], "at": n["created_at"]})
            continue
        t = by_id.get(n["task_id"])
        if t is not None and n["kind"] == "waiting_question_moved":
            move, _, slug = str(n.get("occurrence") or "").partition(":")
            q = next((q for q in view.get("questions") or [] if sc.question_slug(q) == slug and not q.get("hidden")), None)
            if q is None or q.get("number") is None or (t["id"], n["occurrence"]) in said_moved:
                continue
            said_moved.add((t["id"], n["occurrence"]))
            moved.append({"notice": n["id"], "number": t["number"], "ref": f"T{t['number']}", "title": t["title"],
                          "status": t["status"], "status_label": st.STATUS_LABELS[t["status"]], "reason": n["reason"],
                          "move": move, "question": int(q["number"]), "at": n["created_at"]})
            continue
        if t is None or t["id"] in said:
            continue
        said.add(t["id"])
        item = {"notice": n["id"], "number": t["number"], "ref": f"T{t['number']}", "title": t["title"],
                "status": t["status"], "status_label": st.STATUS_LABELS[t["status"]], "reason": n["reason"],
                "source": _source(t, view), "sources": len(st.sources_of(t)), "from_line": _from_line(t, view),
                "outcome": t.get("outcome"), "outcome_url": t.get("outcome_url"), "at": n["created_at"]}
        if n["kind"] == "task_closed":
            done.append({**item, "status_label": st.STATUS_LABELS.get(n["closed_as"], item["status_label"]),
                         "note": n["note"]})
        else:
            made.append(item)
    return {"made": made, "done": done, "moved": moved, "resolved": resolved, "suggested": suggested}


@router.get("/{project}/tasks/refs", summary="The tasks each question and answer led to: numbers and statuses (signed in or out)")
async def task_refs(project: str, request: Request, response: Response):
    """The "Led to T5 · Open" lines on Questions (owner, 2026-11-02; docs/CONTRIBUTION-LOOP-PLAN.md
    §3). The ONE door a signed-out reader has to tasks, and it gives a number, a status and a title
    (titles on public questions are public: owner, 2026-11-16), never a body, note or link.
    Signed in: the tasks this person may read (the one rule). Signed out: the tasks a signed-in non-member could read (visible() on
    that view; a hidden answer in any source hides it), so a task with a source the reader
    cannot see is not even numbered. A private site answers a non-member as no site."""
    response.headers["Cache-Control"] = "no-store"
    project = psr._slug(project)
    _, person = await gate(request, "person")
    access = ps.project_access(person, project) if person is not None else {"member": False, "manager": False}
    _, manifest = await psr._live(project, access["member"])
    if not st.enabled(manifest):
        raise HTTPException(404, "this site has no tasks")
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    conn = await psr._conn()
    try:
        tasks = await st.tasks_of(conn, project)
        hidden = await st.hidden_comments(conn, project, tasks)
    finally:
        await conn.close()
    if person is None:
        tasks = [t for t in tasks if st.visible(t, view, False, hidden)]
    else:
        tasks = st.readable(tasks, person, view, access["manager"], hidden)
    by_question: dict = {}
    by_answer: dict = {}
    waiting: dict = {}
    affects: dict = {}
    for t in sorted(tasks, key=lambda t: t["number"]):
        ref = {"number": t["number"], "ref": f"T{t['number']}", "status": t["status"],
               "status_label": st.STATUS_LABELS[t["status"]], "title": t["title"]}
        for slug in st.question_slugs(t):
            by_question.setdefault(slug, []).append(ref)
        for slug in st.waiting_slugs(t):
            waiting.setdefault(slug, []).append(ref)
        # "Affects" (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.2): the public pages the tasks made from
        # or waiting on a question will change, or changed. Only a page st.affects() allows.
        page = st.affects(t.get("outcome_url"), project)
        if page is not None:
            for slug in st.question_slugs(t) + st.waiting_slugs(t):
                mine = affects.setdefault(slug, [])
                if all(p["url"] != page["url"] for p in mine):
                    mine.append({**page, "done": t["status"] == "done"})
        for src in st.sources_of(t):
            if src.get("kind") == "answer" and src.get("comment_id") is not None:
                mine = by_answer.setdefault(str(int(src["comment_id"])), [])
                if ref not in mine:
                    mine.append(ref)
    return {"project": project, "signed_in": person is not None, "questions": by_question, "answers": by_answer,
            "waiting": waiting, "affects": affects}



@router.get("/{project}/tasks/assignees", summary="Who a task may be assigned to (managers)")
async def assignees(project: str, request: Request, response: Response):
    s = await _site(request, project, response)
    if not s["access"]["manager"]:
        raise HTTPException(403, "only this project's managers assign tasks")
    members = await _members(s["project"])
    return {"people": [{"id": pid, "name": name or sc.ANONYMOUS_CREDIT} for pid, (name, _) in members.items()],
            "groups": [{"id": k, "name": v} for k, v in _groups(s["manifest"]).items()]}


@router.get("/{project}/tasks/{number}", summary="One task, its history and comments (signed in)")
async def read_task(project: str, number: str, request: Request, response: Response):
    s = await _site(request, project, response)
    try:
        n = st.parse_number(number)
    except st.Invalid as e:
        raise HTTPException(404, str(e))
    conn = await psr._conn()
    try:
        t = await _readable_task(conn, s, n)
        out = await _full(conn, s, t)
        # A GET that writes: never while an admin views as someone (review 2026-11-14 M1).
        if not getattr(request.state, "viewing_as", False):
            await st.mark_seen(conn, s["person"].id, t["id"])     # its "done" notice, if any, has been read
            await pn.seen_task(conn, s["person"].id, t["id"])     # and its notices in the one store
    finally:
        await conn.close()
    return {"project": s["project"], "viewer": {**s["access"], "may_comment": s["access"]["member"]},
            "statuses": st.STATUS_LABELS, "task": out}


def _write_errors(fn):
    async def run(*a, **kw):
        try:
            return await fn(*a, **kw)
        except PermissionError as e:
            raise HTTPException(403, str(e))
        except st.Invalid as e:
            raise HTTPException(422, str(e))
        except (st.Stale, st.Narrows) as e:
            raise HTTPException(409, str(e))
        except st.NotFound as e:
            raise HTTPException(404, str(e))
        except sc.Suspended as e:
            raise HTTPException(403, str(e))
        except sc.RateLimited as e:
            raise HTTPException(429, str(e))
    return run


@router.post("/{project}/tasks", summary="Make a task (managers)")
async def create_task(project: str, request: Request, response: Response, payload: dict = Body(...)):
    s = await _site(request, project, response)
    if not s["access"]["manager"]:
        raise HTTPException(403, "only this project's managers (and Databook admins) make tasks")
    members = await _members(s["project"])
    conn = await psr._conn()
    try:
        t = await _write_errors(st.create)(conn, s["project"], s["person"].id, s["access"], s["view"], payload,
                                           groups=_groups(s["manifest"]), people=members.keys(),
                                           outsider_view=_outsider_view(s))
        out = await _full(conn, s, t)
    finally:
        await conn.close()
    return {"ok": True, "task": out, "href": f"{ps.site_root(s['project'])}/tasks/{t['number']}"}


@router.patch("/{project}/tasks/{number}", summary="Change a task (managers; names the updated_at it read)")
async def update_task(project: str, number: str, request: Request, response: Response, payload: dict = Body(...)):
    s = await _site(request, project, response)
    if not s["access"]["manager"]:
        raise HTTPException(403, "only this project's managers (and Databook admins) change tasks")
    try:
        n = st.parse_number(number)
    except st.Invalid as e:
        raise HTTPException(404, str(e))
    members = await _members(s["project"])
    conn = await psr._conn()
    try:
        await _readable_task(conn, s, n)
        t = await _write_errors(st.update)(conn, s["project"], n, s["person"].id, s["access"], payload,
                                           groups=_groups(s["manifest"]), people=members.keys(),
                                           view=s["view"], outsider_view=_outsider_view(s))
        out = await _full(conn, s, t)
    finally:
        await conn.close()
    return {"ok": True, "task": out}


@router.post("/{project}/tasks/{number}/comments", summary="Comment on a task (the project's members)")
async def comment_task(project: str, number: str, request: Request, response: Response, payload: dict = Body(...)):
    s = await _site(request, project, response)
    if not s["access"]["member"]:
        raise HTTPException(403, "only this project's members comment on its tasks")
    try:
        n = st.parse_number(number)
    except st.Invalid as e:
        raise HTTPException(404, str(e))
    conn = await psr._conn()
    try:
        await _readable_task(conn, s, n)
        saved = await _write_errors(st.comment)(conn, s["project"], n, s["person"].id, s["access"], payload.get("body"))
    finally:
        await conn.close()
    return {"ok": True, "comment": saved, "href": f"{ps.site_root(s['project'])}/tasks/{n}#c{saved['id']}"}


@router.post("/{project}/tasks/{number}/comments/{event_id}/hide", summary="Hide a comment on a task (managers)")
async def hide_task_comment(project: str, number: str, event_id: Int8Id, request: Request, response: Response):
    s = await _site(request, project, response)
    try:
        n = st.parse_number(number)
    except st.Invalid as e:
        raise HTTPException(404, str(e))
    conn = await psr._conn()
    try:
        return await _write_errors(st.hide_comment)(conn, s["project"], n, event_id, s["access"], s["person"].actor)
    finally:
        await conn.close()


# ── the site connector's task tools (PR 3; routers/site_connector.person_tools) ──────────

LOOP = ("Keeping a task current while you do its work (as the collab template asks of its agents): "
        "1) set it In Progress and add your session link when you start; 2) add a `pr` link when you open "
        "one; 3) set Review when it is ready; 4) set Done (or Dropped) with a note giving the evidence. "
        "Nothing changes on its own: each step is an update_task call.")


async def site_for(project: str, person, access: dict, manifest: dict) -> dict:
    """The same {person, access, manifest, view} _site builds, for a caller that already
    has the person and the live version (the connector): no second gate, no second read."""
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    return {"project": project, "person": person, "access": access, "manifest": manifest, "view": view}


def _task_text(t: dict, base: str, project: str) -> str:
    a = t["assignee"]
    lines = [f"{t['ref']} [{t['status_label']}] {t['title']}",
             f"Link: {base}{ps.site_root(project)}/tasks/{t['number']}",
             f"Assigned to: {a['name'] + (' (a group)' if a['kind'] == 'group' else '') if a else 'nobody yet'}",
             "From: " + "; ".join(
                 src["label"] + (" (made from)" if src["made_from"] and len(t["sources"]) > 1 else "")
                 + (f" ({base}{ps.site_root(project)}{src['href']})" if (src.get("href") or "").startswith("/") else "")
                 + (f" [source id {src['id']}]" if src.get("id") is not None else "")
                 for src in t["sources"]),
             f"Updated: {t['updated_at']}  (base_updated_at for update_task: {t.get('updated_at_raw') or t['updated_at']})"]
    if t["links"]:
        lines.append("Links: " + ", ".join(f"{ln['kind']} {ln['ref']}" for ln in t["links"]))
    if t["body"]:
        lines += ["", t["body"]]
    return "\n".join(lines)


_SOURCE_SCHEMA = {"type": "object", "properties": {
    "kind": {"type": "string", "enum": list(st.SOURCES)},
    "ref": {"type": "string", "description": "Q4; an answer's or comment's number; a decision's slug#section; who asked; a URL"}},
    "required": ["kind"]}
_NARROW_HELP = ("A task is as private as its most private source. Adding a members-only source to a task "
                "others can read is refused unless this is true")


def connector_tools(s: dict, base: str) -> list:
    """list_tasks and read_task for anyone who can read the site's tasks; create_task and
    update_task only for a MANAGER's token (and refused for anyone else's even if called).
    Every one reads through the one read rule and writes through the one write path."""
    project = s["project"]

    async def list_tasks_run(args):
        conn = await psr._conn()
        try:
            tasks = await _visible_tasks(conn, s)
            my_groups = await _my_groups(conn, project, s["person"]) if args.get("mine") else []
        finally:
            await conn.close()
        status = str(args.get("status") or "").strip().lower().replace(" ", "_")
        if status and status != "all":
            tasks = [t for t in tasks if t["status"] == status or (status == "active" and t["status"] not in st.CLOSED)]
        elif not status:
            tasks = [t for t in tasks if t["status"] not in st.CLOSED]
        if args.get("mine"):
            me = str(s["person"].id)
            tasks = [t for t in tasks if (t["assignee_kind"] == "person" and t["assignee"] == me)
                     or (t["assignee_kind"] == "group" and t["assignee"] in my_groups)]
        if args.get("question"):
            q = st._question(s["view"], str(args["question"]))
            slug = sc.question_slug(q) if q else None
            tasks = [t for t in tasks if slug and (slug in st.question_slugs(t) or slug in st.waiting_slugs(t))]
        if args.get("pr") or args.get("session"):
            try:
                want = st.parse_link(args.get("pr") or args.get("session"))
            except st.Invalid as e:
                raise sitemcp.ToolError(str(e))
            tasks = [t for t in tasks if want in t["links"]]
        names = await _names([t["assignee"] for t in tasks if t["assignee_kind"] == "person"], s["access"]["manager"])
        groups = _groups(s["manifest"])
        rows = [_shape(t, s["view"], names, groups, s["person"]) for t in tasks]
        if not rows:
            return "No tasks match."
        return "\n".join(f"{r['ref']} [{r['status_label']}] {r['title']} — "
                         f"{(r['assignee'] or {}).get('name') or 'nobody yet'}; from {r['from_line']}"
                         for r in rows) + "\n\nread_task gives one in full, with its history."

    async def read_task_run(args):
        try:
            n = st.parse_number(args.get("number"))
        except st.Invalid as e:
            raise sitemcp.ToolError(str(e))
        conn = await psr._conn()
        try:
            try:
                t = await _readable_task(conn, s, n)
            except HTTPException:
                raise sitemcp.ToolError(f"There is no task T{n} you can read here. list_tasks shows them.")
            full = await _full(conn, s, t)
        finally:
            await conn.close()
        hist = [f"- {e['at'][:16]} {e['by']}: " + (e["note"] if e["kind"] == "comment" else
                f"{e['kind']} {e.get('from_label') or ''}→{e.get('to_label') or ''}".strip() + (f" — {e['note']}" if e["note"] and e["kind"] != "created" else ""))
                for e in full["events"]]
        return _task_text(full, base, project) + "\n\nHistory and comments:\n" + "\n".join(hist)

    async def write(fn, *a, **kw):
        members = await _members(project)
        conn = await psr._conn()
        try:
            try:
                t = await fn(conn, *a, groups=_groups(s["manifest"]), people=members.keys(),
                             outsider_view=_outsider_view(s), **kw)
            except PermissionError as e:
                raise sitemcp.ToolError(str(e))
            except (st.Invalid, st.Stale, st.NotFound, st.Narrows) as e:
                raise sitemcp.ToolError(f"Not saved: {e}")
            return _task_text(await _full(conn, s, t), base, project)
        finally:
            await conn.close()

    async def create_task_run(args):
        src = args.get("source") or {}
        fields = {"title": args.get("title"), "body": args.get("body"), "status": args.get("status") or "open",
                  "assignee": args.get("assignee"), "links": args.get("links") or [],
                  "source": {"kind": src.get("kind") if isinstance(src, dict) else None,
                             "ref": src.get("ref") if isinstance(src, dict) else None},
                  "sources": [x for x in (args.get("also_from") or []) if isinstance(x, dict)],
                  "confirm_narrow": bool(args.get("confirm_members_only"))}
        return "Made " + await write(st.create, project, s["person"].id, s["access"], s["view"], fields)

    async def update_task_run(args):
        try:
            n = st.parse_number(args.get("number"))
        except st.Invalid as e:
            raise sitemcp.ToolError(str(e))
        conn = await psr._conn()
        try:
            try:
                await _readable_task(conn, s, n)
            except HTTPException:
                raise sitemcp.ToolError(f"There is no task T{n} you can read here.")
        finally:
            await conn.close()
        changes = {k: args[k] for k in ("base_updated_at", "title", "body", "status", "note", "outcome", "outcome_url", "assignee",
                                         "add_links", "remove_links", "add_sources", "remove_sources") if k in args}
        changes["confirm_narrow"] = bool(args.get("confirm_members_only"))
        return "Saved " + await write(st.update, project, n, s["person"].id, s["access"], changes, view=s["view"])

    status_enum = list(st.STATUSES)
    tools = [
        sitemcp.Tool("list_tasks", "The site's tasks you can read: the work its questions, answers and decisions "
                     "created, each with its number (T7), status, who has it and where it came from. Open ones by "
                     "default. " + LOOP,
                     {"type": "object", "properties": {
                         "status": {"type": "string", "enum": status_enum + ["active", "all"],
                                    "description": "Default: every task not Done or Dropped"},
                         "mine": {"type": "boolean", "description": "Only tasks assigned to you or a group you are in"},
                         "question": {"type": "string", "description": "Only tasks from this question, e.g. Q4"},
                         "pr": {"type": "string", "description": "Find the task a pull request belongs to (owner/repo#12 or its URL)"},
                         "session": {"type": "string", "description": "Find the task a Claude session belongs to (local_<id>)"}}},
                     list_tasks_run),
        sitemcp.Tool("read_task", "One task in full: its description, source, links, and its history and comments. "
                     "It gives the base_updated_at update_task needs.",
                     {"type": "object", "properties": {"number": {"type": "string", "description": "T7 or 7"}},
                      "required": ["number"]}, read_task_run),
    ]
    if s["access"]["manager"]:
        tools += [
            sitemcp.Tool("create_task", "Make a task on this site (its managers only). It is seen by everyone signed in "
                         "who can see its source. " + LOOP,
                         {"type": "object", "properties": {
                             "title": {"type": "string", "description": st.WRITING["title"]},
                             "body": {"type": "string", "description": st.WRITING["body"]},
                             "source": {"type": "object", "description": "Where it came from",
                                        "properties": {"kind": {"type": "string", "enum": list(st.SOURCES)},
                                                       "ref": {"type": "string", "description": "Q4; an answer's or comment's number; a decision's slug#section; who asked; a URL"}},
                                        "required": ["kind"]},
                             "also_from": {"type": "array", "items": _SOURCE_SCHEMA,
                                           "description": "More questions or answers it also comes from"},
                             "confirm_members_only": {"type": "boolean", "description": _NARROW_HELP},
                             "status": {"type": "string", "enum": ["idea", "open", "in_progress", "review"]},
                             "assignee": {"type": "string", "description": "person:<id> or group:<addressee key>"},
                             "links": {"type": "array", "items": {"type": "string"},
                                       "description": "Pull requests (owner/repo#12) or Claude sessions (local_<id>)"}},
                          "required": ["title", "source"]}, create_task_run, read_only=False,
                         annotations={"destructiveHint": False, "idempotentHint": False}),
            sitemcp.Tool("update_task", "Change a task (its managers only): status (Done and Dropped need a note giving "
                         "the evidence; when closing, also give `outcome` and `outcome_url` for the people it came from), assignee, title, body, links, sources (the questions and answers it comes from). Pass the base_updated_at read_task gave; if the "
                         "task changed since, it is refused and you read it again. " + LOOP,
                         {"type": "object", "properties": {
                             "number": {"type": "string"}, "base_updated_at": {"type": "string"},
                             "status": {"type": "string", "enum": status_enum},
                             "note": {"type": "string", "description": st.WRITING["note"]},
                             "outcome": {"type": "string", "description": st.WRITING["outcome"]},
                             "outcome_url": {"type": "string", "description": st.WRITING["outcome_url"]},
                             "assignee": {"type": "string", "description": "person:<id>, group:<key>, or empty for nobody"},
                             "title": {"type": "string", "description": st.WRITING["title"]},
                             "body": {"type": "string", "description": st.WRITING["body"]},
                             "add_links": {"type": "array", "items": {"type": "string"}},
                             "remove_links": {"type": "array", "items": {"type": "string"}},
                             "add_sources": {"type": "array", "items": _SOURCE_SCHEMA,
                                             "description": "More questions or answers it comes from"},
                             "remove_sources": {"type": "array", "items": {"type": "object", "properties": {
                                 "id": {"type": "integer", "description": "the source id read_task shows"}}},
                                                "description": "Sources to drop (never the one it was made from)"},
                             "confirm_members_only": {"type": "boolean", "description": _NARROW_HELP}},
                          "required": ["number", "base_updated_at"]}, update_task_run, read_only=False,
                         annotations={"destructiveHint": False, "idempotentHint": False}),
        ]
    return tools
