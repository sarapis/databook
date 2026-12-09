"""Addressing on project sites: who a question is WAITING ON (PROJECT-SITES-PLAN
decision 45; collab-template v1.10.0, HOST-CONTRACT.md "Addressing").

Two fields, two meanings, never mixed:
  audience  VISIBILITY, exactly `public` or `members` (decision 4, projectsites.py)
  to        ADDRESSING, a list of the project's declared `addressees` (a role such as
            `platform-team`, or one named person); absent = no one in particular

An addressee is declared in the content (`config.addressees`: key -> {name,
describes}), so its NAME is public. Who it IS is not content: a list of email
addresses per addressee (project_site_addressee_person, sitecontent.DDL), matched to
a signed-in person's email. That list never reaches the config, a compiled version,
the git export or any page; the live payload says only which addressees the viewer
is, and which questions wait on them.

"Waiting on you" is one pure rule (`waiting`), with the collab-site's round rule: an
answer written BEFORE the round a question is now in answered an earlier version of
it, so the question waits again (worker/src/index.js in the template; parity item 9).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
MAX_PEOPLE = 200            # per addressee: a roster, not a mailing list


def names(question: dict) -> list:
    """The addressee keys a compiled question names (manifest `to`; absent = [])."""
    to = question.get("to")
    return [n for n in to if isinstance(n, str)] if isinstance(to, list) else []


def _opened(manifest: dict, question: dict):
    r = (manifest.get("asked_rounds") or {}).get(question.get("asked")) or {}
    try:
        return datetime.fromisoformat(str(r.get("opened")).replace("Z", "+00:00"))
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def waiting(manifest: dict, mine, answered: dict) -> list:
    """The questions waiting on this viewer, in number order: open (not resolved, not
    hidden), addressed to one of `mine`, and not answered by the viewer since its round
    opened. Members-only questions count for members (phase 5): `manifest` holds them only
    for a member.

    `manifest` is the VIEWER's (projectsites.for_viewer), so nothing they may not see
    is counted. `answered` maps a question slug to the viewer's newest answer to it."""
    mine = set(mine or ())
    out = []
    for q in manifest.get("questions") or []:
        if q.get("resolved") or q.get("hidden"):
            continue
        if not mine.intersection(names(q)):
            continue
        slug = q.get("slug") or str(q.get("id") or "").split(":", 1)[-1]
        last = answered.get(slug)
        if last is not None and last >= _opened(manifest, q):
            continue
        out.append(slug)
    return out


def waiting_on(manifest: dict) -> dict:
    """addressee key -> how many open public questions wait on it (the Questions page)."""
    out: dict = {}
    for q in manifest.get("questions") or []:
        if q.get("resolved") or q.get("hidden"):
            continue
        for n in names(q):
            out[n] = out.get(n, 0) + 1
    return out


def clean_emails(raw) -> list:
    """An editor's list (one per line, or comma-separated) -> sorted lowercase emails.
    Refuses (ValueError) anything that is not an address, rather than dropping it."""
    items = raw if isinstance(raw, list) else re.split(r"[\s,;]+", str(raw or ""))
    out = set()
    for x in items:
        x = str(x).strip().lower()
        if not x:
            continue
        if not EMAIL.match(x):
            raise ValueError(f"{x} is not an email address")
        out.add(x)
    if len(out) > MAX_PEOPLE:
        raise ValueError(f"at most {MAX_PEOPLE} people per addressee")
    return sorted(out)


# --- the database --------------------------------------------------------------

async def addressees_of(conn, project: str, email: str | None) -> list:
    """The addressees this person IS on this project (by their email)."""
    if not email:
        return []
    rows = await conn.fetch(
        "SELECT addressee FROM project_site_addressee_person WHERE project = $1 AND email = $2 "
        "ORDER BY addressee", project, email.strip().lower())
    return [r["addressee"] for r in rows]


async def answered_by(conn, project: str, person_id: int) -> dict:
    """question slug -> the person's newest PUBLISHED answer to it (a hidden one is
    not an answer anyone can see, so it does not take the question off their list)."""
    rows = await conn.fetch(
        "SELECT target_id, max(created_at) AS latest FROM project_site_comment "
        "WHERE project = $1 AND person_id = $2 AND target_kind = 'question' AND status = 'published' "
        "GROUP BY target_id", project, person_id)
    return {r["target_id"]: r["latest"] for r in rows}


async def people(conn, project: str) -> dict:
    """addressee -> [email], for the project's editors only."""
    out: dict = {}
    for r in await conn.fetch(
            "SELECT addressee, email FROM project_site_addressee_person WHERE project = $1 "
            "ORDER BY addressee, email", project):
        out.setdefault(r["addressee"], []).append(r["email"])
    return out


async def set_people(conn, project: str, roster: dict, by: str) -> None:
    """Replace who each addressee is: {addressee: [email]}. Addressees not in `roster`
    lose their people (an addressee removed from the config takes its list with it)."""
    keep = [f"{a}\n{e}" for a, emails in roster.items() for e in emails]
    # Who stays keeps the date they were added.
    await conn.execute(
        "DELETE FROM project_site_addressee_person WHERE project = $1 "
        "AND NOT (addressee || chr(10) || email = ANY($2::text[]))", project, keep)
    rows = [(project, a, e, by) for a, emails in roster.items() for e in emails]
    if rows:
        await conn.executemany(
            "INSERT INTO project_site_addressee_person (project, addressee, email, added_by) "
            "VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING", rows)
