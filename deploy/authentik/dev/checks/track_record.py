"""The track record and a volunteer's own answers (docs/VOLUNTEER-TRUST-TIERS-PLAN.md
PR 5), end to end. A volunteer answers two org-vendors items; an admin rejects
the answers on one (the item stays open, so the check consumes no candidate).
/admin/people then shows the volunteer's record for org-vendors, and
/my/contributions lists both answers with their status. Needs at least two
open org-vendors items in the harness databook DB. Run with the harness up."""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())
ADMIN, VOL = f"ada{T}@databook.test", f"vic{T}@databook.test"
NOTE_A, NOTE_B = f"Looks right (run {T}).", f"Different EIN (run {T})."


def grant(email, role):
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", email, role],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def answer(page, item_id, verb, note):
    page.goto(APP + f"/review/org-vendors/{item_id}")
    page.locator("textarea[name=note]").fill(note)
    page.locator(f"form[action$='/answer'] button[value={verb}]").click()
    page.wait_for_load_state()


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    adm = b.new_context().new_page(); sign_up(adm, "Ada Admin", ADMIN); grant(ADMIN, "admin")
    vol = b.new_context().new_page(); sign_up(vol, "Vic Volunteer", VOL); grant(VOL, "volunteer")
    step("an admin and a volunteer")

    adm.goto(APP + "/admin/people")
    row = adm.locator("tr", has_text=VOL).inner_text()
    assert "No tasks yet" in row, row
    step("before: the volunteer's track record reads 'No tasks yet'")

    vol.goto(APP + "/review/org-vendors")
    hrefs = vol.eval_on_selector_all("table a[href*='/review/org-vendors/']", "els => els.map(e => e.href)")
    assert len(hrefs) >= 2, f"need two open org-vendors items, found {len(hrefs)}"
    a, bb = (h.rstrip("/").split("/")[-1] for h in hrefs[:2])
    answer(vol, a, "accept", NOTE_A)
    answer(vol, bb, "reject", NOTE_B)
    step(f"the volunteer answered items {a} (accept) and {bb} (reject)")

    adm.goto(APP + f"/review/data-answers/org-vendors:{bb}")
    adm.locator("form[action*='/review/data-answers/'] button[value=reject]").first.click()
    adm.wait_for_load_state()
    step(f"the admin rejected the answers on {bb}; the item stays open")

    adm.goto(APP + "/admin/people")
    row = adm.locator("tr", has_text=VOL).inner_text()
    assert "org-vendors: 2 answered · 1 rejected · 1 waiting" in row, row
    step("after: /admin/people reads 'org-vendors: 2 answered · 1 rejected · 1 waiting'")

    vol.goto(APP + "/my/contributions")
    body = vol.locator("body").inner_text()
    # innerText applies text-transform, so fold case
    for want in ("Your answers to data tasks", NOTE_A, NOTE_B, "Waiting for a moderator", "Not accepted"):
        assert want.upper() in body.upper(), (want, body[:1200])
    step("/my/contributions lists both answers: one waiting, one not accepted")

    b.close()
print("PASS")
