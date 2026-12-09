"""End to end: a reviewer voids, restores and voids again one person's opinions,
and the PUBLIC count on the dossier follows each time (plan §5.3; api
annotate.set_opinions_counted, app /review/opinions).

A count is public only once MIN_RATERS (3) people gave an opinion, and the test
needs a public count to watch move. It used to rely on earlier runs having left
opinions on the queue's first contract, and failed whenever that contract
changed (2026-10-05). It now primes the contract itself: extra volunteers give
an opinion until the count shows.
"""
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
NAME = f"Olive Opinion {T}"


def grant(email, role):
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", email, role],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def first_dossier(page):
    page.goto(PAGE)
    page.locator("button.rr-toggle").first.click()
    page.wait_for_timeout(400)
    return page.locator(".rr-dossier-row").first


def public_count(page):
    m = re.search(r"(\d+) people weighed in", first_dossier(page).inner_text())
    return int(m.group(1)) if m else 0


def give_opinion(page, reason):
    """The signed-in volunteer on `page` agrees with the first contract's verdict."""
    first_dossier(page).locator("[data-contribute]").click()
    dlg = page.locator("#contribute-dialog")
    dlg.locator("input[name=field][value=build_vs_buy]").check()
    dlg.locator("input[name=opinion][value=agree]").check()
    dlg.locator("#contribute-body").fill(reason)
    dlg.get_by_role("button", name="Send").click()
    page.wait_for_load_state()


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, channel="chrome")
    anon = browser.new_context().new_page()

    # Prime: until the first contract's count is public, more volunteers weigh in.
    for i in range(3):
        if public_count(anon) >= 3:
            break
        pr = browser.new_context().new_page()
        sign_up(pr, f"Pat Primer {T}-{i}", f"primer{T}x{i}@databook.test")
        grant(f"primer{T}x{i}@databook.test", "volunteer")
        give_opinion(pr, "priming the public count (test)")
    assert public_count(anon) >= 3, "could not make the first contract's count public"
    step(f"the first contract's count is public: {public_count(anon)}")

    vol = browser.new_context().new_page()
    sign_up(vol, NAME, f"olive{T}@databook.test")
    grant(f"olive{T}@databook.test", "volunteer")
    contract = first_dossier(vol).locator("[data-contribute]").get_attribute("data-contribute")
    before = public_count(anon)
    give_opinion(vol, "I work for the vendor (test reason)")
    after = public_count(anon)
    step(f"{contract}: public count {before} -> {after} after {NAME}'s opinion")
    assert after == max(before + 1, 0) and after >= 3, (before, after)

    rev = browser.new_context().new_page()
    sign_up(rev, f"Ray Reviewer {T}", f"ray{T}@databook.test")
    grant(f"ray{T}@databook.test", "reviewer")
    rev.goto(APP + "/review/opinions")
    row = rev.locator("table").nth(1).locator("tr", has_text=NAME).filter(has_text=contract)
    assert "I work for the vendor" in row.inner_text(), "the reviewer must see the private reason"
    row.get_by_role("button", name="Void").click()
    rev.wait_for_load_state()
    assert "Voided 1 opinion." in rev.locator(".db-alert").first.inner_text()
    voided = public_count(anon)
    step(f"reviewer voided it on {contract}: public count {after} -> {voided}")
    assert voided == (before if before >= 3 else 0), (before, voided)

    rev.goto(APP + "/review/opinions")
    rev.locator("table").first.locator("tr", has_text=NAME).get_by_role("button", name="Restore all").click()
    rev.wait_for_load_state()
    assert public_count(anon) == after
    step(f"restored: public count back to {after}")

    rev.goto(APP + "/review/opinions")
    rev.locator("table").first.locator("tr", has_text=NAME).get_by_role("button", name="Void all of theirs").click()
    rev.wait_for_load_state()
    assert public_count(anon) == voided
    row = rev.locator("table").nth(1).locator("tr", has_text=NAME)
    assert "Ray Reviewer" in row.inner_text(), "who voided it must be named"
    step(f"voided all of theirs: public count {voided}, attributed to the reviewer")

    # A volunteer cannot moderate.
    r = vol.goto(APP + "/review/opinions")
    assert r.status == 403, r.status
    step("a volunteer gets 403 on /review/opinions")
    print("PASS")
    browser.close()
