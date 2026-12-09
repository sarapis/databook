"""Disconnecting a sign-in provider from /my/account, end to end against the
real Authentik (Hub task 3617788a). Needs databook-signin.yaml applied with the
sync role's 2026-10-05 permissions. Uses the LinkedIn source (the harness's mock
OIDC provider). Run with the harness up (see common.py)."""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())
EMAIL = f"dora{T}@databook.test"


def connections():
    out = subprocess.run(COMPOSE + ["exec", "-T", "server", "ak", "shell", "-c",
        "from authentik.sources.oauth.models import UserOAuthSourceConnection as C\n"
        f"print('OUT', sorted(c.source.slug for c in C.objects.filter(user__email='{EMAIL}')))"],
        capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if l.startswith("OUT")][-1][4:]


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    page = b.new_context().new_page()
    sign_up(page, "Dora Disconnect", EMAIL)
    page.get_by_role("link", name="Connect LinkedIn").click()
    page.wait_for_url(re.compile(r"localhost:18082"), timeout=20000)
    page.locator("input[name=username]").fill(f"dora-li-{T}")
    page.locator("textarea[name=claims]").fill(json.dumps({"email": f"dora-li{T}@example.test", "email_verified": True}))
    page.locator("input[type=submit]").click()
    page.get_by_text("Connected: LinkedIn").wait_for(timeout=30000)
    assert connections() == "['linkedin']", connections()
    step("connected LinkedIn (Authentik holds the connection)")

    page.get_by_role("button", name="Disconnect LinkedIn").click()
    page.get_by_text("Disconnected LinkedIn.").wait_for(timeout=15000)
    body = page.locator("body").inner_text()
    assert "Connected:" not in body and "Connect LinkedIn" in body, body[:800]
    assert connections() == "[]", "the page says disconnected but Authentik still holds the connection"
    step("Disconnect LinkedIn -> gone from the page AND from Authentik (the email link still signs her in)")

    b.close()
print("PASS")
