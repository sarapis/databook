"""POST /turnstile/check answers for the app's own forms only: a project's "Keep me updated"
and, since review 2026-11-14 L14 (owner), the footer newsletter. It fails CLOSED without
TURNSTILE_SECRET, and it is machine-key only."""
import asyncio
import json

import pytest
from fastapi import HTTPException

from routers import turnstile_check as tc


@pytest.fixture
def keyed(monkeypatch):
    async def ok(request):
        return None
    monkeypatch.setattr(tc, "require_editor", ok)


def _call(action):
    return asyncio.run(tc.turnstile_check(None, tc.TurnstileCheckIn(token="t", ip="1.2.3.4", action=action)))


@pytest.mark.parametrize("action", ["project-updates", "newsletter"])
def test_each_form_is_checked_with_its_own_action(keyed, monkeypatch, action):
    seen = []
    monkeypatch.setattr(tc.cmr, "_secret", lambda: "s")

    async def verify(token, ip, action=None):
        seen.append(action)
        return True
    monkeypatch.setattr(tc.cmr, "verify_turnstile", verify)
    assert json.loads(_call(action).body) == {"ok": True}
    assert seen == [action], "siteverify must check the form's own action"


def test_no_secret_is_a_no(keyed, monkeypatch):
    monkeypatch.setattr(tc.cmr, "_secret", lambda: "")
    assert json.loads(_call("newsletter").body) == {"ok": False, "reason": "not_configured"}


def test_any_other_action_is_refused(keyed):
    with pytest.raises(HTTPException) as e:
        _call("contract-share")
    assert e.value.status_code == 422
