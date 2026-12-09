"""Telling people what happened with their contributions (docs/CONTRIBUTION-LOOP-PLAN.md §5.5;
modules/personnotices).

The app sends; the api decides. For the app's command (machine credential only):
- `GET /notices/due?mode=digest|immediate`: each person with notices waiting for that
  delivery, each notice RE-CHECKED against the one read rule as that person
  (useridentity.person_by_id, projectsites.project_access, their view of the live
  version), with what the email says. A person whose address bounced or complained
  (siterecommend.stops) is left out. A notice whose task they may no longer read is
  `withheld`: never sent, and marked so it is not considered again.
- `POST /notices/sent`: the ids sent (and withheld).
- `POST /notices/stop-all`: the email's signed "stop all of these" link, checked by the app.

For the signed-in person (the /my/notifications page; gate "person"):
- `GET /notices/settings`: their choices per kind and project, and the other emails
  Databook sends them (project reminders, title updates), each with its switch.
- `PUT /notices/settings`, `POST /notices/settings/reminders`.

Never under the edge-cached /oce/.
"""
from __future__ import annotations

import logging
import os
import sys

import asyncpg
from fastapi import APIRouter, Body, HTTPException, Request, Response

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import personnotices as pn
    import projectsites as ps
    import sitereminders
    import siterecommend as sr
    import sitetasks as st
    import useridentity
except ImportError:                                     # pragma: no cover
    from modules import personnotices as pn
    from modules import projectsites as ps
    from modules import sitereminders
    from modules import siterecommend as sr
    from modules import sitetasks as st
    from modules import useridentity

from routers import project_sites as psr
from routers.org_admin import gate, require_editor

router = APIRouter(prefix="/notices", tags=["Notices"])
logger = logging.getLogger(__name__)


def _base() -> str:
    return (os.environ.get("SITE_PUBLIC_BASE") or "https://databook.nyc").rstrip("/")


async def _site_view(project: str, person, cache: dict):
    """(manifest, view, access) of a live site for this person, or None: a site that is
    gone or private to them gives them nothing. A site with tasks off still has questions
    (a resolution notice is about one); the caller reads no tasks there."""
    if project in cache:
        return cache[project]
    access = ps.project_access(person, project)
    try:
        _, manifest = await psr._live(project, access["member"])
    except HTTPException:
        cache[project] = None
        return None
    view = ps.for_viewer(project, manifest, {}, member=access["member"], manager=access["manager"])["manifest"]
    cache[project] = (manifest, view, access)
    return cache[project]


def _email_item(i: dict, project: str) -> dict:
    """What the email says of one task: the reader's words (pn.reader_item: kind, label, line,
    see_url, from), and the older fields an app from before 2026-11-03 still reads."""
    return {**pn.reader_item(i, _base(), ps.site_root(project)),
            "status_label": i["status_label"], "reason": i["reason"], "from_line": i.get("from_line"), "note": i.get("note")}


def _moved_item(i: dict, project: str) -> dict:
    """What the email says of a waiting task whose question moved: "Q24, which T18 waits on, has
    its first answer" (or "was resolved"), with absolute links to both."""
    root = f"{_base()}{ps.site_root(project)}"
    return {"ref": i["ref"], "title": i["title"], "move": i["move"], "question": i["question"],
            "label": f"Q{i['question']}, which {i['ref']} waits on, " + ("has its first answer" if i["move"] == "answered" else "was resolved"),
            "question_url": f"{root}/questions/{i['question']}", "url": f"{root}/tasks/{i['number']}"}


@router.get("/due", summary="What to email whom, re-checked as each person (the app's command; machine only)")
async def notices_due(request: Request, response: Response, mode: str = "digest"):
    await require_editor(request)
    response.headers["Cache-Control"] = "no-store"
    if mode not in ("digest", "immediate"):
        raise HTTPException(422, "mode is digest or immediate")
    from routers import site_tasks as sts            # late: that router imports project_sites
    conn = await psr._conn()
    try:
        waiting = await pn.due(conn, mode)
        out, withheld = [], []
        for pid, notices in waiting.items():
            try:
                person = await useridentity.person_by_id(pid)
            except (OSError, asyncpg.PostgresError) as e:
                logger.warning("[notices] person %s unreadable: %s", pid, type(e).__name__)
                continue                                 # not withheld: tried again next run
            if person is None or not person.email:
                withheld += [n["id"] for n in notices]   # gone or disabled: never sent
                continue
            # An address that bounced or complained (Resend's webhook) is mailed for no purpose
            # (review 2026-11-20 M6). Not withheld: the notices stay on /my, unmailed, and age out.
            if await sr.stops(conn, person.email, "notice") is not None:
                logger.info("[notices] person %s: their address is not mailed (bounce or complaint)", pid)
                continue
            cache: dict = {}
            projects, sent_ids = [], []
            for project in sorted({n["project"] for n in notices}):
                mine = [n for n in notices if n["project"] == project]
                site = await _site_view(project, person, cache)
                if site is None:
                    withheld += [n["id"] for n in mine]
                    continue
                manifest, view, access = site
                readable = []
                if st.enabled(manifest):                 # tasks off: no task notice is said, a question's may be
                    tasks = await st.tasks_of(conn, project)
                    hidden = await st.hidden_comments(conn, project, tasks)
                    readable = st.readable(tasks, person, view, access["manager"], hidden)
                items = sts._notice_items(mine, readable, view)
                said = {i["notice"] for i in items["made"] + items["done"] + items["moved"] + items["resolved"] + items["suggested"]}
                # a notice of a task they may no longer read, or one superseded by a newer
                # notice of the same task, is not sent; it is marked all the same.
                sent_ids += [n["id"] for n in mine]
                if not said:
                    continue
                projects.append({"project": project, "site": (manifest.get("project") or {}).get("name") or project,
                                 "url": f"{_base()}{ps.site_root(project)}",
                                 "made": [_email_item(i, project) for i in items["made"]],
                                 "done": [_email_item(i, project) for i in items["done"]],
                                 # a question a task of theirs waits on moved (QUESTIONS-ANSWER-FLOW-PLAN §4.6)
                                 "moved": [_moved_item(i, project) for i in items["moved"]],
                                 # a question they answered was resolved (§4.3)
                                 "resolved": [{"question": i["question"], "text": i["text"],
                                               "url": f"{_base()}{ps.site_root(project)}/questions/{i['question']}"}
                                              for i in items["resolved"]],
                                 # someone they suggested answered (R3)
                                 "suggested": [{"question": i["question"],
                                                "url": f"{_base()}{ps.site_root(project)}/questions/{i['question']}"
                                                       + (f"#c{int(i['answer'])}" if str(i.get("answer") or "").isdigit() else "")}
                                               for i in items["suggested"]]})
            if projects:
                out.append({"person_id": pid, "email": person.email, "name": person.name, "projects": projects,
                            "ids": sent_ids})
            else:
                withheld += sent_ids
        return {"mode": mode, "people": out, "withheld": sorted(withheld)}
    finally:
        await conn.close()


@router.post("/sent", summary="Mark notices sent, or withheld (the app's command; machine only)")
async def notices_sent(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    ids = [i for i in (payload.get("ids") or []) if isinstance(i, int)]
    conn = await psr._conn()
    try:
        return {"marked": await pn.mark_emailed(conn, ids)}
    finally:
        await conn.close()


@router.post("/stop-all", summary="Every notice email off for one person (the email's signed link, checked by the app)")
async def notices_stop_all(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    pid = payload.get("person_id")
    if not isinstance(pid, int):
        raise HTTPException(422, "person_id is required")
    conn = await psr._conn()
    try:
        await pn.stop_all(conn, pid)
    finally:
        await conn.close()
    logger.info("[notices] person %s stopped every notice email", pid)
    return {"ok": True}


async def _person(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    return person


async def _settings(conn, person) -> dict:
    prefs = await pn.prefs_of(conn, person.id)
    projects = {r["project"] for r in await conn.fetch(
        "SELECT DISTINCT project FROM person_notice WHERE person_id = $1", person.id)}
    projects |= person.projects_for("member")
    email = (person.email or "").strip().lower()
    addressed = {r["project"] for r in await conn.fetch(
        "SELECT DISTINCT project FROM project_site_addressee_person WHERE email = $1", email)} if email else set()
    projects |= addressed
    names = {r["project"]: r["name"] for r in await conn.fetch(
        "SELECT l.project, v.manifest->'project'->>'name' AS name FROM project_site_live l "
        "JOIN project_site_version v ON v.id = l.version_id WHERE l.project = ANY($1::text[])", sorted(projects))}
    stopped = {r["project"] for r in await conn.fetch(
        "SELECT project FROM project_site_reminder_stop WHERE email = $1", email)} if email else set()
    from routers import title_follow as tfr          # the one reader of the follows
    follows = await tfr.follows_of(conn, email) if email else []
    return {
        "kinds": [{"kind": k, "label": pn.KIND_LABELS[k]} for k in pn.KINDS],
        "deliveries": [{"delivery": d, "label": pn.DELIVERY_LABELS[d]} for d in pn.DELIVERIES],
        "default": pn.DEFAULT_DELIVERY,
        "everything": prefs.get(("", pn.ALL)),
        "kind_choices": {k: prefs.get(("", k)) for k in pn.KINDS},
        "projects": [{"project": p, "name": names.get(p) or p, "choice": prefs.get((p, pn.ALL))}
                     for p in sorted(projects) if p and p in names],
        "resolved": {k: pn.delivery_for(prefs, "", k) for k in pn.KINDS},
        "reminders": [{"project": p, "name": names.get(p) or p, "stopped": p in stopped}
                      for p in sorted(addressed) if p in names],
        "title_follows": follows,
        # 'bounce' / 'complaint' when Resend said this address cannot be mailed: then no email
        # goes out whatever the choices above say, and the page says so (review 2026-11-22 C10).
        "address_stopped": await sr.stops(conn, email, "notice") if email else None,
    }


@router.get("/settings", summary="The signed-in person's email choices (the /my/notifications page)")
async def settings(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    person = await _person(request)
    conn = await psr._conn()
    try:
        await pn.ensure_schema(conn)
        return await _settings(conn, person)
    finally:
        await conn.close()


@router.put("/settings", summary="Save the signed-in person's email choices")
async def save_settings(request: Request, response: Response, payload: dict = Body(...)):
    response.headers["Cache-Control"] = "no-store"
    person = await _person(request)
    conn = await psr._conn()
    try:
        try:
            await pn.set_prefs(conn, person.id, payload.get("choices") or [])
        except pn.Invalid as e:
            raise HTTPException(422, str(e))
        return await _settings(conn, person)
    finally:
        await conn.close()


@router.post("/settings/reminders", summary="Turn one project's reminder emails off or on for the signed-in person")
async def set_reminders(request: Request, response: Response, payload: dict = Body(...)):
    response.headers["Cache-Control"] = "no-store"
    person = await _person(request)
    email = (person.email or "").strip().lower()
    project = psr._slug(str(payload.get("project") or ""))
    if "@" not in email:
        raise HTTPException(422, "your account has no email address")
    conn = await psr._conn()
    try:
        if payload.get("stopped") is True:
            await sitereminders.stop(conn, project, email)
        else:
            await sitereminders.unstop(conn, project, email)
        return await _settings(conn, person)
    finally:
        await conn.close()
