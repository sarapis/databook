"""Reminders: "N questions are still waiting on you" (PROJECT-SITES-PLAN decision 48;
parity item 8). Built on decision 45 (an addressee is a list of email addresses) and 46
(invited to answer).

Who gets one, decided here and nowhere else:
  - a person listed under an addressee of a project with a live, public site,
  - who has a Databook account OR was invited to answer on this project (never a cold
    email to an address an editor typed and nobody contacted),
  - with at least one open PUBLIC question addressed to them that they have not answered
    since its round opened (siteaddress.waiting, the same rule as "waiting on you"),
  - who has not stopped them for this project,
  - and whose waiting list holds a question the last reminder did not name, or whose last
    reminder was EVERY days ago or more. So: news at once, a standing backlog weekly.

The app sends the email (it holds the mail account) and reports back what went out;
nothing is recorded as sent until it does.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timedelta, timezone

try:                                                    # where a site lives (site_root)
    import projectsites as ps
    import readertext as rt
except ImportError:                                     # pragma: no cover
    from modules import projectsites as ps
    from modules import readertext as rt

EVERY = timedelta(days=7)
MAX_LISTED = 5

DDL = """
CREATE TABLE IF NOT EXISTS project_site_reminder (
    id        bigserial PRIMARY KEY,
    project   text NOT NULL,
    email     text NOT NULL CHECK (email = lower(email)),
    questions json NOT NULL,                 -- the slugs it named
    sent_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS project_site_reminder_last ON project_site_reminder (project, email, sent_at DESC);
CREATE TABLE IF NOT EXISTS project_site_reminder_stop (
    project    text NOT NULL,
    email      text NOT NULL CHECK (email = lower(email)),
    stopped_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project, email)
);
"""


def due(waiting: list, last: dict | None, now: datetime) -> bool:
    """Whether a reminder naming `waiting` is due, given the last one ({questions, sent_at})."""
    if not waiting:
        return False
    if last is None:
        return True
    if set(waiting) - set(last.get("questions") or []):
        return True
    return now - last["sent_at"] >= EVERY


def listed(manifest: dict, slugs: list, base: str, project: str) -> list:
    """The first MAX_LISTED waiting questions as the email shows them."""
    by = {q.get("slug"): q for q in manifest.get("questions") or []}
    out = []
    for s in slugs[:MAX_LISTED]:
        q = by.get(s) or {}
        # Tags out; a block tag's edge becomes a space, an inline tag's nothing.
        text = re.sub(r"</?(p|br|li|ul|ol|div|h\d)\b[^>]*>", " ", q.get("body") or "")
        text = " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())
        # Never cut mid-word; `short` is the digest's one-line title, the full wording is on the site.
        out.append({"number": q.get("number"), "slug": s, "text": rt.clip(text, 200), "short": rt.short_question(text),
                    "url": f"{base}{ps.site_root(project)}/questions#q{q.get('number')}"})
    return out


async def ensure_tables(conn) -> None:
    await conn.execute(DDL)


async def last_sent(conn, project: str) -> dict:
    """email -> the newest reminder on this project {questions, sent_at}."""
    rows = await conn.fetch(
        "SELECT DISTINCT ON (email) email, questions, sent_at FROM project_site_reminder "
        "WHERE project = $1 ORDER BY email, sent_at DESC", project)
    return {r["email"]: {"questions": json.loads(r["questions"]) if isinstance(r["questions"], str) else r["questions"],
                         "sent_at": r["sent_at"]} for r in rows}


async def stopped(conn, project: str) -> set:
    return {r["email"] for r in await conn.fetch(
        "SELECT email FROM project_site_reminder_stop WHERE project = $1", project)}


async def record(conn, items: list) -> int:
    rows = [(i["project"], i["email"].lower(), json.dumps(i["questions"])) for i in items
            if i.get("project") and i.get("email") and isinstance(i.get("questions"), list)]
    if rows:
        await conn.executemany("INSERT INTO project_site_reminder (project, email, questions) VALUES ($1, $2, $3::json)", rows)
    return len(rows)


async def stop(conn, project: str, email: str) -> None:
    await conn.execute("INSERT INTO project_site_reminder_stop (project, email) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                       project, email.lower())


async def unstop(conn, project: str, email: str) -> None:
    """The person turned this project's emails back on (/my/notifications)."""
    await conn.execute("DELETE FROM project_site_reminder_stop WHERE project = $1 AND email = $2", project, email.lower())


def now() -> datetime:
    return datetime.now(timezone.utc)
