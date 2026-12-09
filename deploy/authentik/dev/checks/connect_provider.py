"""Connecting a sign-in provider from /my/account, end to end (2026-10-04).

The old "Connect another or manage" button linked to Authentik's settings page,
which refuses Databook people (external users) and sends them back to
/my/account: the button did nothing. Now each provider has its own button that
starts that provider's sign-in at the IdP (which links it to the signed-in
person), and the page re-reads the sign-in methods when it is returned to.
Uses the LinkedIn source (the harness's mock OIDC provider). Run with the
harness up (see common.py)."""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())
EMAIL = f"cora{T}@databook.test"

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    page = b.new_context().new_page()
    sign_up(page, "Cora Connect", EMAIL)
    body = page.locator("body").inner_text()
    assert "Connected:" not in body, body[:600]
    assert page.locator("a[href*='/if/user/']").count() == 0, "a link to Authentik's settings page is back"
    step("signed up by email: nothing connected, and no link to Authentik's settings page")

    page.get_by_role("link", name="Connect LinkedIn").click()
    page.wait_for_url(re.compile(r"localhost:18082"), timeout=20000)
    page.locator("input[name=username]").fill(f"cora-li-{T}")
    page.locator("textarea[name=claims]").fill(json.dumps({"email": f"cora-elsewhere{T}@example.test", "email_verified": True}))
    page.locator("input[type=submit]").click()
    page.wait_for_url(re.compile(r"localhost:18580/my/account$"), timeout=30000)
    page.get_by_text("Connected: LinkedIn").wait_for(timeout=10000)
    assert page.get_by_role("link", name="Connect LinkedIn").count() == 0
    step("Connect LinkedIn -> provider -> back on /my/account (fragment gone), reading 'Connected: LinkedIn'")

    b.close()
print("PASS")
