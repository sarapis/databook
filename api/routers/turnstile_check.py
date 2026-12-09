"""Turnstile for the app's own forms (docs/PROJECT-UPDATES-PLAN.md §6).

The secret lives with the api (TURNSTILE_SECRET; routers/page_reports.verify_turnstile). A
form whose store is the app's (a project's "Keep me updated", App\\Identity\\Subscriptions)
asks this one question, with the app's machine key: is this token a plain success for this
form's action? No secret is a no (not_configured), so the form fails CLOSED like every
Turnstile form here.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from routers import page_reports as cmr
from routers.org_admin import require_editor

router = APIRouter(tags=["Turnstile"])

# project-updates: a project's "Keep me updated"; newsletter: the footer's newsletter signup
# (app/app/Custom/NewsletterAPI.php, review 2026-11-14 L14).
CHECKABLE_ACTIONS = ("project-updates", "newsletter")
NO_STORE = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"}


class TurnstileCheckIn(BaseModel):
    token: str = Field(..., min_length=1, max_length=4096)
    ip: Optional[str] = Field(None, max_length=64)
    action: str = Field(..., max_length=40)


@router.post("/turnstile/check", summary="Whether a Turnstile token is good, for one of the app's forms (machine key)")
async def turnstile_check(request: Request, body: TurnstileCheckIn):
    await require_editor(request)
    if body.action not in CHECKABLE_ACTIONS:
        raise HTTPException(status_code=422, detail="not a form this checks")
    if not cmr._secret():
        return JSONResponse({"ok": False, "reason": "not_configured"}, headers=NO_STORE)
    return JSONResponse({"ok": await cmr.verify_turnstile(body.token, body.ip, action=body.action)}, headers=NO_STORE)
