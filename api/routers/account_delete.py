"""Delete your account, the api's half (owner, 2026-12-04): what the databook database holds
for the signed-in person. The app (App\\Identity\\AccountDeletion) calls this FIRST, then ends
their grants and scrubs the accounts database, then sends them to Authentik to remove their
sign-in account.

  POST /my-account/forget   the token's person only; refused while an admin views as someone

Each store through its owner, the same ones the Contributions page and the download read:

  KEPT (published, public), credited by person id, which the accounts database then names
  "a former contributor" (App\\Identity\\AccountDeletion::CREDIT, the one place):
    annotations accepted or counted (annotate.KEPT_ON_DELETE), task answers counted or
    accepted (taskanswers.KEPT_ON_DELETE), published project-site answers and comments,
    published Ask answers (unlinked by ask.forget_person, as before).
  DELETED (private or waiting):
    every other annotation, task answer and site comment; follows with their address, hash,
    deliveries and reader row (routers/follows.forget_person); the suggestions they made
    (siterecommend.forget_recommender: the name and address typed are another person's);
    their notices (personnotices); Ask conversations, private answers, tickets, saved
    artifacts, ratings, helper runs, saved postings and personal MCP keys
    (ask.forget_person, account=True).
  UNLINKED: their reports on pages stay in triage, no one's (pagereports.unlink_person).

Every step is idempotent: a failure is a 503 and the app stops before touching the accounts
database, so the person can simply try again.
"""
from __future__ import annotations

import logging
import os
import sys

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules"))
# ⚠ routers/review.py's idiom: conftest.py replaces the `modules` package with a MagicMock.
try:
    import annotate
    import errfmt
    import pagereports
    import personnotices
    import sitecomments
    import siterecommend
    import taskanswers as ta
except ImportError:                                     # pragma: no cover
    from modules import annotate
    from modules import errfmt
    from modules import pagereports
    from modules import personnotices
    from modules import sitecomments
    from modules import siterecommend
    from modules import taskanswers as ta

from routers.org_admin import gate

logger = logging.getLogger(__name__)
router = APIRouter(tags=["My account"])
NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}


async def _conn():
    from routers import project_sites as psr         # late: a pooled connection, as page_reports'
    return await psr._conn()


async def _follows(person) -> int:
    from routers import follows                      # late: the follow tables' one writer
    return await follows.forget_person(person)


async def _ask(person_id: int) -> dict:
    from routers import ask                          # late: Ask's own forgetting, account=True
    return await ask.forget_person(person_id, account=True)


async def forget(person) -> dict:
    """Everything the databook database holds for this person that is not published."""
    out = {}
    conn = await _conn()
    try:
        out["annotations"] = await annotate.forget_person(conn, person.id)
        out["task_answers"] = await ta.forget_person(conn, person.id)
        out["site_comments"] = await sitecomments.forget_person(conn, person.id)
        out["page_reports_unlinked"] = await pagereports.unlink_person(conn, person.id)
        out["referrals"] = await siterecommend.forget_recommender(conn, person.id)
        out["notices"] = await personnotices.forget_person(conn, person.id)
    finally:
        await conn.close()
    out["follows"] = await _follows(person)
    out["ask"] = await _ask(person.id)
    return out


@router.post("/my-account/forget", summary="Delete what the databook database holds for the signed-in person (account deletion)")
async def forget_mine(request: Request):
    _, person = await gate(request, "person")
    if person is None:
        raise HTTPException(401, "this needs a signed-in person")
    if getattr(request.state, "viewing_as", False):
        raise HTTPException(403, "an account is deleted only by its own person")
    try:
        out = await forget(person)
    except Exception as exc:                            # noqa: BLE001 - the app stops and says so
        logger.error("[account-delete] person %s: the databook part failed: %s", person.id, errfmt.exc_str(exc))
        raise HTTPException(503, "your account could not be deleted just now; please try again")
    logger.info("[account-delete] person %s: databook part done", person.id)
    return JSONResponse({"ok": True, "deleted": out}, headers=NO_STORE)
