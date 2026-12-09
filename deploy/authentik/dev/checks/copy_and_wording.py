"""The sign-in pages say one thing, with one verb, and match the emails
(2026-10-02 review). Proves the mounted catalog (deploy/authentik/locale) still
matches Authentik's msgids, and that the brand CSS hides and appends what it
should. Run with the harness up (see common.py)."""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, flow_link, mail, sign_out, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

EMAIL = f"words{int(time.time())}@databook.test"
HINT = "No email after a few minutes? Check your spam folder and the address you typed. If this address has no Databook account yet, the email we send lets you create one."

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    page = b.new_page()
    sign_up(page, "Wren Words", EMAIL)
    sign_out(page)

    page.goto(APP + "/sign-in")
    btn = page.get_by_role("button", name="Email me a sign-in link")
    btn.wait_for(timeout=20000)
    assert page.get_by_role("button", name=re.compile(r"^Log in$")).count() == 0
    assert not page.get_by_text("Log in to continue").is_visible(), "the prelude still shows"
    step("sign-in page: 'Email me a sign-in link', no 'Log in' prelude")

    page.get_by_label("Email").fill(EMAIL)
    btn.click()
    page.get_by_role("button", name=re.compile("Resend", re.I)).wait_for(timeout=20000)
    hint = page.evaluate("""() => {
        const find = (root) => { for (const el of root.querySelectorAll('*')) {
            if (el.tagName === 'P' && el.closest('.pf-c-form__group')) return el;
            if (el.shadowRoot) { const f = find(el.shadowRoot); if (f) return f; } } };
        const p = find(document); return p ? getComputedStyle(p, '::after').content : null; }""")
    assert hint and HINT in hint, f"check-inbox hint missing: {hint!r}"
    step("check-inbox page: the spam/address hint is appended")

    link, full = flow_link(mail(EMAIL, "sign-in link"))
    assert "a page with a <strong>Continue</strong> button" in full["HTML"]
    page.goto(link)
    page.get_by_text(re.compile(r"Press Continue to finish")).wait_for(timeout=20000)
    step("link page: 'Press Continue to finish...', and the email names Continue")
    b.close()
print("PASS")
