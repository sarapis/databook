"""Reminders for project sites: "N questions are still waiting on you" (PROJECT-SITES-PLAN
decision 48; modules/sitereminders.py holds the rules).

The app's weekly job (`php artisan sites:remind`, scripts/site-reminders.sh) asks who is
due, sends the emails (it holds the mail account) and reports back what went out; the
email's signed link stops one address's emails about one project. The app's MACHINE
credential only (org_admin.require_editor): these name people's addresses, and no person
is behind the call. Kept out of routers/project_sites.py, whose rule is that nothing there
accepts the machine key (test_storing_needs_the_publish_key_never_the_machine_key).

⚠ Included in main.py BEFORE project_sites' router, so `/project-sites/_reminders` is
never taken for a project called "_reminders".
"""
from __future__ import annotations

import os
import sys

import asyncpg
from fastapi import APIRouter, Body, HTTPException, Request

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))

try:
    import projectsites as ps
    import siteaddress
    import siterecommend as sr
    import sitereminders
    import useridentity
except ImportError:                                     # pragma: no cover
    from modules import projectsites as ps
    from modules import siteaddress
    from modules import siterecommend as sr
    from modules import sitereminders
    from modules import useridentity

from routers import project_sites as psr
from routers.org_admin import require_editor

router = APIRouter(prefix="/project-sites", tags=["Project sites"])
_ready = False


async def _conn():
    global _ready
    conn = await psr._conn()
    if not _ready:
        try:
            await sitereminders.ensure_tables(conn)
            _ready = True
        except BaseException:
            await conn.close()   # a pooled connection: never strand it (performance #1434)
            raise
    return conn


# The app's weekly job (`php artisan sites:remind`) asks who is due, sends the emails
# (it holds the mail account) and reports back what went out. The app's machine
# credential only: these name people's addresses. Declared BEFORE `/{project}`.

async def _known(emails: list, project: str) -> tuple:
    """(email -> person id for an active account, emails invited to answer on this project)."""
    pool = await useridentity._accounts()
    async with pool.acquire() as acc:
        people = {r["email"]: r["id"] for r in await acc.fetch(
            "SELECT lower(email) AS email, id FROM person WHERE lower(email) = ANY($1::text[]) AND disabled_at IS NULL",
            emails)}
        try:
            invited = {r["email"] for r in await acc.fetch(
                "SELECT DISTINCT email FROM invitation WHERE project = $1 AND revoked_at IS NULL "
                "AND email = ANY($2::text[])", project, emails)}
        except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError):
            invited = set()                      # the accounts migration has not run: accounts only
    return people, invited


async def _is_member(person_id, project: str) -> bool:
    """Whether this account is a member of the project (projectsites.project_access). No
    account, or one that cannot be read, is NOT a member: fail closed, so a members-only
    question is never mailed on a guess."""
    if person_id is None:
        return False
    try:
        person = await useridentity.person_by_id(person_id)
    except (OSError, asyncpg.PostgresError):
        return False
    return person is not None and ps.project_access(person, project)["member"]


@router.get("/_reminders", summary="Who is due a 'still waiting on you' reminder (the app's job)")
async def reminders_due(request: Request):
    await require_editor(request)
    conn = await _conn()
    try:
        projects = [r["project"] for r in await conn.fetch(
            "SELECT DISTINCT project FROM project_site_addressee_person ORDER BY project")]
        out = []
        now = sitereminders.now()
        for project in projects:
            row = await conn.fetchrow(psr.LIVE_SQL, project)
            if row is None:
                continue
            manifest = psr._json(row["manifest"])
            # ⚠⚠ PHASE 5: each person's list comes from the view THEY get. A member (an account
            # holding a grant on the project; admins) sees members-only questions; anyone else
            # the public view, and on a PRIVATE site no one but a member is reminded at all.
            # Members' text never reaches an address that is not a member's.
            private = ps.is_private(manifest)
            view = ps.for_viewer(project, manifest, {}, member=False)["manifest"]
            member_view = ps.for_viewer(project, manifest, {}, member=True)["manifest"]
            roster = await siteaddress.people(conn, project)
            groups: dict = {}
            for key, emails in roster.items():
                for e in emails:
                    groups.setdefault(e, []).append(key)
            people, invited = await _known(sorted(groups), project)
            stopped = await sitereminders.stopped(conn, project)
            last = await sitereminders.last_sent(conn, project)
            names = {k: (a or {}).get("name", k) for k, a in (member_view.get("addressees") or {}).items()}
            for email, keys in sorted(groups.items()):
                if email in stopped or (email not in people and email not in invited):
                    continue
                # An address that bounced or complained is mailed nothing (siterecommend.stops,
                # the one question every sender asks; review 2026-11-22 C7, the rest of 11-20 M6).
                if await sr.stops(conn, email, "notice"):
                    continue
                member = await _is_member(people.get(email), project)
                if private and not member:
                    continue                         # a private site reminds its members only
                seen = member_view if member else view
                answered = await siteaddress.answered_by(conn, project, people[email]) if email in people else {}
                waiting = siteaddress.waiting(seen, keys, answered)
                if not sitereminders.due(waiting, last.get(email), now):
                    continue
                out.append({"project": project, "site": (view.get("project") or {}).get("name") or project,
                            "email": email, "has_account": email in people,
                            "as": [names.get(k, k) for k in keys], "waiting": len(waiting), "slugs": waiting,
                            "questions": sitereminders.listed(seen, waiting, (os.environ.get("SITE_PUBLIC_BASE") or "https://databook.nyc").rstrip("/"), project)})
        return {"reminders": out}
    finally:
        await conn.close()


@router.post("/_reminders/sent", summary="Record the reminders the app sent")
async def reminders_sent(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    items = [{"project": i.get("project"), "email": i.get("email"), "questions": i.get("slugs")}
             for i in (payload.get("items") or []) if isinstance(i, dict)]
    conn = await _conn()
    try:
        return {"recorded": await sitereminders.record(conn, items)}
    finally:
        await conn.close()


@router.post("/_reminders/stop", summary="Stop one address's reminders on one project (the email's link)")
async def reminders_stop(request: Request, payload: dict = Body(...)):
    await require_editor(request)
    project, email = psr._slug(str(payload.get("project") or "")), str(payload.get("email") or "").strip().lower()
    if "@" not in email:
        raise HTTPException(422, "an email address is required")
    conn = await _conn()
    try:
        await sitereminders.stop(conn, project, email)
    finally:
        await conn.close()
    return {"ok": True}


@router.get("/_reminders/stopped/{project}", summary="Addresses that stopped this project's emails (the app's invite)")
async def reminders_stopped(project: str, request: Request):
    """The editor's "Invite to answer" skips these: the stop link promises no invitations either."""
    await require_editor(request)
    project = psr._slug(project)
    conn = await _conn()
    try:
        return {"stopped": sorted(await sitereminders.stopped(conn, project))}
    finally:
        await conn.close()
