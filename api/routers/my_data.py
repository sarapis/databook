"""Download your data (owner, 2026-12-04): ONE JSON file of what Databook holds for the
signed-in person, for the Account page (/my/account).

  GET /my-data/download   the file (Content-Disposition: attachment; no-store); one a minute
                          per person, else 429 with Retry-After

What is in it, each part read ONLY through the store's owner (a store has one reader):
  account          their id, name and email (the token's person)
  grants           what they may do: Person.grants, which useridentity loaded through
                   GRANTS_SQL (live grants only), never the raw table
  follows          what they follow and their digest cadence (routers/follows.of_person,
                   the one reader of the follow tables)
  contributions    what /my/contributions lists, all of it: notes and corrections
                   (annotate.mine), answers to data tasks (taskanswers.answers_of),
                   project-site answers and comments (sitecomments.mine), reports on a page
                   (pagereports.mine)
  referrals        the people they suggested for a question (siterecommend.sent_by), WITHOUT
                   the name and address they typed: those are the other person's
  ask_conversations  their Ask Databook chats with what they saw (routers/ask.conversations_of,
                   the same project rule as the chat's own list)
  unavailable      the parts that could not be read just now: the file says so, never an
                   empty list that reads as "nothing"

⚠ Only the person themselves: the token's person, never an id in the URL. While an admin
views as someone (request.state.viewing_as, set by main.py) the api acts as the ADMIN, so the file would be the
admin's under another name: refused. Nothing in the file is another person's private data
(no one else's email, no reviewer's note but the reply a report's sender already reads).

Account DELETE is not built (owner, 2026-12-04: it waits on his ruling about published,
credited contributions).
"""
from __future__ import annotations

import datetime
import json
import logging
import math
import os
import sys
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
# ⚠ routers/review.py's idiom: conftest.py replaces the `modules` package with a MagicMock.
try:
    import annotate
    import pagereports
    import sitecomments
    import siterecommend
    import taskanswers as ta
except ImportError:                                     # pragma: no cover
    from modules import annotate
    from modules import pagereports
    from modules import sitecomments
    from modules import siterecommend
    from modules import taskanswers as ta

from routers.org_admin import gate

logger = logging.getLogger(__name__)
router = APIRouter(tags=["My data"])

# A list's own read caps at 200 (a page); the file carries everything.
EXPORT_LIMIT = 100000
FILE_HEADERS = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}
# The keys of the file, in order (the Account page's sentence names them; the tests pin them).
KEYS = ("about", "account", "grants", "follows", "contributions", "referrals", "ask_conversations", "unavailable")
CONTRIBUTION_KEYS = ("annotations", "task_answers", "site_comments", "page_reports")


# One export a minute per person (review of #1620, LOW): a file is ~7 owner reads at
# EXPORT_LIMIT plus every Ask transcript. Kept in this process's memory, keyed on the person
# id: the api is one process, and nothing here needs to survive a restart. (No limiter to
# reuse: the MCP's per-IP limit is nginx's limit_req, Ask's a daily quota in Postgres.)
EXPORT_EVERY_S = 60
TOO_SOON = "You can download your data once a minute. Try again shortly."
_last_export: dict = {}


def _throttle(person_id: int, now: float | None = None) -> int:
    """0 when this person may export now (and records it), else the seconds to wait."""
    now = time.monotonic() if now is None else now
    last = _last_export.get(person_id)
    if last is not None and now - last < EXPORT_EVERY_S:
        return max(1, math.ceil(EXPORT_EVERY_S - (now - last)))
    if len(_last_export) > 10000:                     # forget the people whose minute is over
        for pid in [p for p, t in _last_export.items() if now - t >= EXPORT_EVERY_S]:
            del _last_export[pid]
    _last_export[person_id] = now
    return 0


async def _conn():
    from routers import project_sites as psr         # late: a pooled connection, as page_reports'
    return await psr._conn()


async def _follows(person):
    from routers import follows                      # late: that router is the follow tables' one reader
    return await follows.of_person(person)


async def _ask(person):
    from routers import ask                          # late: the ask_conversation table's owner
    return await ask.conversations_of(person)


def _iso(v):
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    return str(v)


def _grants(person) -> list:
    return [{"role": g.get("role"), "scope": g.get("scope"), "expires_at": g.get("expires_at")}
            for g in (person.grants or [])]


def _referral(r: dict) -> dict:
    """What THEY did: the question, their note, when, and whether it led to a published
    answer. Never the name or address they typed (another person's)."""
    return {"project": r.get("project"), "number": r.get("number"), "note": r.get("note"),
            "created_at": r.get("created_at"), "answered_publicly": bool(r.get("answered_publicly"))}


async def collect(person) -> dict:
    """The file's content for this person. Each part degrades on its own into `unavailable`."""
    out = {"about": {"site": "databook.nyc",
                     "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                     "what": "Your data on Databook: your account, what you may do, what you follow, "
                             "what you contributed, the people you suggested for a question and your "
                             "Ask Databook conversations."},
           "account": {"id": person.id, "name": person.name, "email": person.email},
           "grants": _grants(person),
           "follows": None, "contributions": {k: None for k in CONTRIBUTION_KEYS},
           "referrals": None, "ask_conversations": None, "unavailable": []}

    async def part(name, fn):
        try:
            return await fn()
        except Exception as exc:                        # noqa: BLE001 - one part degrades, and says so
            logger.warning("[my-data] %s unavailable: %s", name, type(exc).__name__)
            out["unavailable"].append(name)
            return None

    conn = await _conn()
    try:
        owners = {"annotations": lambda: annotate.mine(conn, person.id, limit=EXPORT_LIMIT),
                  "task_answers": lambda: ta.answers_of(conn, person.id, limit=EXPORT_LIMIT),
                  "site_comments": lambda: sitecomments.mine(conn, person.id, limit=EXPORT_LIMIT),
                  "page_reports": lambda: pagereports.mine(conn, person.id, limit=EXPORT_LIMIT)}
        for key, fn in owners.items():
            out["contributions"][key] = await part(f"contributions.{key}", fn)
        refs = await part("referrals", lambda: siterecommend.sent_by(conn, person.id, limit=EXPORT_LIMIT))
        out["referrals"] = None if refs is None else [_referral(dict(r)) for r in refs]
    finally:
        await conn.close()
    follows = await part("follows", lambda: _follows(person))
    if follows is None and "follows" not in out["unavailable"]:
        out["unavailable"].append("follows")          # following not configured: unknown, never "none"
    out["follows"] = follows
    out["ask_conversations"] = await part("ask_conversations", lambda: _ask(person))
    return out


@router.get("/my-data/download", summary="The signed-in person's own data, as one JSON file (the Account page)")
async def download(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    if getattr(request.state, "viewing_as", False):
        raise HTTPException(403, "a download is its own person's: stop viewing as someone first")
    wait = _throttle(person.id)
    if wait:
        raise HTTPException(429, TOO_SOON, headers={"Retry-After": str(wait), **FILE_HEADERS})
    data = await collect(person)
    day = datetime.date.today().isoformat()
    body = json.dumps(data, default=_iso, indent=2, ensure_ascii=False)
    return Response(body, media_type="application/json",
                    headers={**FILE_HEADERS,
                             "Content-Disposition": f'attachment; filename="databook-my-data-{day}.json"'})
