"""Nobody decides their own contribution, end to end (routers/review.py).

A reviewer can contribute (a reviewer counts as a volunteer), so before
2026-10-02 they could accept their own contract note and publish it unchecked.
Now the api refuses that decision, and a second reviewer can still make it.
Run with the harness up (see common.py)."""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

PAGE = APP + "/research/digital-reform/contracts/review"
T = int(time.time())
SELF, OTHER = f"sam{T}@databook.test", f"ola{T}@databook.test"
NOTE = f"Self-decision check {T}."
SOURCE = f"https://a856-cityrecord.nyc.gov/RequestDetail/20264444444?run={T}"


def grant(email, role):
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", email, role],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def first_dossier(page):
    page.goto(PAGE)
    page.locator("button.rr-toggle").first.click()
    page.wait_for_timeout(500)
    return page.locator(".rr-dossier-row").first


def own_item(page):
    page.goto(APP + "/review/contract-annotations")
    for href in page.eval_on_selector_all("table a[href*='/review/contract-annotations/']", "els => els.map(e => e.href)"):
        page.goto(href)
        if SOURCE in page.content():
            return href
    raise SystemExit("this run's note never reached the moderation queue")


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    me = b.new_context().new_page()
    sign_up(me, "Sam Self", SELF)
    grant(SELF, "reviewer")
    first_dossier(me).locator("[data-contribute]").click()
    dlg = me.locator("#contribute-dialog")
    dlg.locator("input[name=field][value=note]").check()
    dlg.locator("#contribute-body").fill(NOTE)
    dlg.locator("#contribute-source").fill(SOURCE)
    dlg.get_by_role("button", name="Send").click()
    me.wait_for_load_state()
    step("a reviewer sent a contract note")

    href = own_item(me)
    me.get_by_role("button", name=re.compile("Accept")).click()
    me.wait_for_load_state()
    body = me.locator("body").inner_text()
    assert "another reviewer has to decide it" in body, body[:600]
    step("accepting their OWN note was refused: 'another reviewer has to decide it'")

    other = b.new_context().new_page()
    sign_up(other, "Ola Other", OTHER)
    grant(OTHER, "reviewer")
    other.goto(href)
    other.get_by_role("button", name=re.compile("Accept")).click()
    other.wait_for_load_state()
    assert "another reviewer has to decide it" not in other.locator("body").inner_text()
    anon = b.new_context().new_page()
    assert NOTE in first_dossier(anon).inner_text(), "the note did not publish after a second reviewer accepted it"
    step("a second reviewer accepted it, and it published")
    b.close()
print("PASS")
