"""/my, the signed-in dashboard (owner, 2026-10-05), end to end: a volunteer's
open tasks, Start, an answer, then that answer waiting and counted in their
record; an admin's to-dos; then (PR 2) the volunteer turns on public credit,
the admin accepts the answer, and both dashboards show it settled and the
volunteer on the leaderboard by name. Needs open org-vendors items in the
harness databook DB. Run with the harness up (see common.py)."""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())
VOL, ADMIN = f"dee{T}@databook.test", f"ann{T}@databook.test"
NOTE = f"Dashboard check (run {T})."
SHOTS = os.environ.get("SHOTS")


def grant(email, role):
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", email, role],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    vol = b.new_context(viewport={"width": 1400, "height": 1000}).new_page()
    sign_up(vol, "Dee Volunteer", VOL)
    vol.goto(APP + "/my")
    assert "An admin will approve your account" in vol.locator("body").inner_text()
    assert vol.get_by_text("Your tasks").count() == 0
    step("before approval: /my shows only the notice")

    grant(VOL, "volunteer")
    vol.goto(APP + "/my")
    body = vol.locator("body").inner_text()
    assert "Welcome, Dee" in body and "Org vendors" in body and "to answer" in body.lower(), body[:900]
    side = vol.locator(".db-ws-side").inner_text()
    assert "Dashboard" in side, side
    step("a volunteer's dashboard lists Org vendors with work waiting; the sidebar links Dashboard")

    card = vol.locator(".db-card", has_text="Org vendors").first
    card.get_by_role("link", name="Start").click()
    vol.wait_for_load_state()
    assert re.search(r"/review/org-vendors/[^/]+$", vol.url), vol.url
    ANSWERED_URL = vol.url
    vol.locator("textarea[name=note]").fill(NOTE)
    vol.locator("form[action$='/answer'] button[value=accept]").click()
    vol.wait_for_load_state()
    step("Start opened the next item; answered it")

    vol.goto(APP + "/my")
    body = vol.locator("body").inner_text().upper()
    assert "YOUR ANSWERS WAITING FOR A MODERATOR" in body, body[:1500]
    assert "1 THIS WEEK" in body, body[:2000]
    if SHOTS:
        vol.screenshot(path=os.path.join(SHOTS, "dashboard-volunteer.png"), full_page=True)
    step("back on /my: the answer waits for a moderator, and the record reads 1 this week")

    adm = b.new_context(viewport={"width": 1400, "height": 1000}).new_page()
    sign_up(adm, "Ann Admin", ADMIN)
    grant(ADMIN, "admin")
    adm.goto(APP + "/my")
    body = adm.locator("body").inner_text()
    assert "Admin to-dos" in body and re.search(r"\d+ (people wait|person waits) for approval", body), body[:1200]
    if SHOTS:
        adm.screenshot(path=os.path.join(SHOTS, "dashboard-admin.png"), full_page=True)
    step("an admin's dashboard opens with their to-dos (people waiting for approval)")

    # ── PR 2: public credit, the feed and the leaderboard ──────────────────
    assert "Across Databook" in body and "Queue progress" in body, body[-1500:]
    vol.goto(APP + "/my/account")
    vol.locator("#public-credit").check()
    vol.locator("form[action$='/my/account/credit'] button[type=submit]").click()
    vol.wait_for_load_state()
    assert "Your name will be shown" in vol.locator("body").inner_text()
    step("the volunteer chose to show their name (Account > Public credit)")

    item = re.search(r"/review/org-vendors/([^/?#]+)", ANSWERED_URL).group(1)
    adm.goto(APP + f"/review/data-answers/org-vendors:{item}")
    adm.locator("tr", has_text=NOTE).get_by_role("button", name="Accept").click()
    adm.wait_for_load_state()
    step(f"the admin accepted the volunteer's answer on org-vendors {item}")

    # The band is cached for 5 minutes for everyone; a test cannot wait that long.
    subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "cache:clear"], capture_output=True)
    for page, who in ((adm, "admin"), (vol, "volunteer")):
        page.goto(APP + "/my")
        text = page.locator("body").inner_text()
        board = text[text.index("Leaderboard"):text.index("Recently settled")]
        feed = text[text.index("Recently settled"):]
        assert "Dee Volunteer" in board, (who, board)
        assert "Dee Volunteer" in feed[:600], (who, feed[:600])
    if SHOTS:
        vol.screenshot(path=os.path.join(SHOTS, "dashboard-community.png"), full_page=True)
    step("both dashboards: the volunteer is on the leaderboard and named in Recently settled")
    b.close()
print("PASS")
