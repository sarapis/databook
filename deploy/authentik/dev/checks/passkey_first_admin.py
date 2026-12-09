"""The runbook's first-admin path (docs/IDENTITY-DEPLOY-RUNBOOK.md step 7), end to
end in the harness with a virtual passkey:
  sign up -> add a passkey -> granted admin from the command line -> sign out ->
  "use a passkey" -> /admin/people; then the email link is REFUSED for that admin.
Exits non-zero if any step fails.

    python3 deploy/authentik/dev/checks/passkey_first_admin.py
"""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, AK, COMPOSE, SHOTS, mail_count, sign_out, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

EMAIL = f"sam{int(time.time())}@databook.test"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, channel="chrome")
    ctx = browser.new_context()
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    auth = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "usb", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})

    sign_up(page, "Sam Passkey", EMAIL)
    step(f"signed up and signed in as {EMAIL}")

    page.goto(AK + "/if/flow/databook-passkey-setup/")      # what /my/account links to
    page.wait_for_timeout(1500)
    btn = page.get_by_role("button", name=re.compile("Register|Continue", re.I))
    if btn.count():
        btn.first.click()
    page.wait_for_timeout(4000)
    creds = cdp.send("WebAuthn.getCredentials", {"authenticatorId": auth["authenticatorId"]})["credentials"]
    assert creds and creds[0]["isResidentCredential"], "no discoverable passkey was registered"
    step(f"passkey registered ({len(creds)}, discoverable)")
    # ...and the flow hands the person back to /my/account, never Authentik's
    # /if/user/ ("Permission denied": Databook people are external users).
    page.wait_for_url(re.compile(r"localhost:18580/my/account"), timeout=15000)
    assert "Permission denied" not in page.content()
    # ...through /sign-in, so the page is drawn from a fresh token and shows the
    # passkey just added (it used to still say "Add a passkey")
    page.get_by_text(re.compile(r"You have 1 passkey")).wait_for(timeout=15000)
    step("returned to " + page.url + ", which shows the new passkey")

    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", EMAIL, "admin"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    step("identity:grant -> " + out.stdout.strip())

    sign_out(page)
    step("signed out; landed on " + page.url)

    page.goto(APP + "/sign-in?return=/admin/people")
    page.wait_for_timeout(3000)
    page.get_by_role("link", name=re.compile("passkey|security key", re.I)).first.click()
    try:
        page.wait_for_url(re.compile(r"localhost:18580/admin/people"), timeout=30000)
    except Exception:
        page.screenshot(path=os.path.join(SHOTS, "passkey_fail.png"))
        raise SystemExit("passkey sign-in did NOT complete; at " + page.url)
    assert page.get_by_text("waiting for approval").count() > 0, "the admin page did not render"
    step("signed in WITH THE PASSKEY -> /admin/people renders")

    page.locator("details.db-usermenu summary").click()
    page.locator("form[action$='/sign-out'] button").first.click()
    page.wait_for_url(re.compile(r"localhost:18580/signed-out$"), timeout=30000)
    before = mail_count(EMAIL)
    page.goto(APP + "/sign-in")
    page.get_by_label(re.compile("Email", re.I)).fill(EMAIL)
    page.keyboard.press("Enter")
    page.wait_for_timeout(3000)
    denied = page.get_by_text("Request has been denied").count() > 0
    sent = mail_count(EMAIL) - before
    step(f"email link for the admin: denied={denied}, emails sent={sent}")
    assert denied and sent == 0, "the email link was NOT refused for an admin"
    browser.close()
print("PASS")
