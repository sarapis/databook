"""End to end: a volunteer contributes on the Renewal Review dossier, a reviewer
accepts it in /review, and the public page renders it (docs/VOLUNTEER-ANNOTATION-PLAN.md
§5; api modules/annotate.py, app Contribute + the dossier).

Needs the harness up with this branch's api and app, and the `databook` database
holding `contracts`, `digital_contract_enrichment` and `wegov_orgs` (copied from a
local stack: the Renewal Review queue has nothing to show without them).
"""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, SHOTS, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

PAGE = APP + "/research/digital-reform/contracts/review"
T = int(time.time())
VOL, REV = f"vera{T}@databook.test", f"rex{T}@databook.test"
NOTE = f"The agency announced a replatform in its 2026 plan (check {T})."
SOURCE = f"https://a856-cityrecord.nyc.gov/RequestDetail/20263333333?run={T}"


def grant(email, role):
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", email, role],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def open_first_dossier(page):
    page.goto(PAGE)
    page.locator("button.rr-toggle").first.click()
    page.wait_for_timeout(500)
    return page.locator(".rr-dossier-row").first


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, channel="chrome")

    # ── the volunteer ──────────────────────────────────────────────────────
    vol = browser.new_context().new_page()
    sign_up(vol, "Vera Volunteer", VOL)
    dossier = open_first_dossier(vol)
    assert "waiting for approval" in dossier.inner_text(), "an unapproved person must be told so"
    step("unapproved: told the account is waiting for approval")
    step("grant -> " + grant(VOL, "volunteer"))

    dossier = open_first_dossier(vol)
    button = dossier.locator("[data-contribute]")
    contract = button.get_attribute("data-contribute")
    ai_category = re.search(r"Category\s*\n?\s*([^\n]+)", dossier.inner_text())
    step(f"contributing on {contract} (AI category: {ai_category.group(1).strip() if ai_category else 'none'})")

    def contribute(kind, fill):
        open_first_dossier(vol).locator("[data-contribute]").click()
        dlg = vol.locator("#contribute-dialog")
        dlg.locator(f"input[name=field][value={kind}]").check()
        fill(dlg)
        dlg.get_by_role("button", name="Send").click()
        vol.wait_for_load_state()
        return vol.locator("#contribute-flash").inner_text()

    msg = contribute("note", lambda d: (d.locator("#contribute-body").fill(NOTE),
                                        d.locator("#contribute-source").fill(SOURCE)))
    assert "reviewer will look" in msg, msg
    msg = contribute("category", lambda d: (d.locator("#contribute-category").select_option("GIS/mapping"),
                                            d.locator("#contribute-source").fill(SOURCE)))
    assert "reviewer will look" in msg, msg
    msg = contribute("build_vs_buy", lambda d: d.locator("input[name=opinion][value=disagree]").check())
    assert "counted" in msg, msg
    # A bad one comes back with the api's reason, and nothing reaches a reviewer.
    msg = contribute("successor", lambda d: (d.locator("#contribute-successor").fill("CT1-000-00000000000"),
                                             d.locator("#contribute-source").fill(SOURCE)))
    assert "no contract" in msg, msg
    step("sent a note, a category and an opinion; a bad successor was refused: " + msg.strip())

    vol.goto(APP + "/my/contributions")
    mine = vol.locator("table").inner_text()
    assert mine.count("Waiting for a reviewer") == 2 and "Counted" in mine, mine
    step("/my/contributions: 2 waiting, 1 counted")

    # Nothing is public yet.
    anon = browser.new_context().new_page()
    assert NOTE not in open_first_dossier(anon).inner_text()
    step("public page before review: the note is NOT shown")

    # ── the reviewer ───────────────────────────────────────────────────────
    rev = browser.new_context().new_page()
    sign_up(rev, "Rex Reviewer", REV)
    step("grant -> " + grant(REV, "reviewer"))
    rev.goto(APP + "/review/contract-annotations")
    hrefs = rev.eval_on_selector_all("table a[href*='/review/contract-annotations/']",
                                     "els => els.map(e => e.href)")
    accepted = 0
    for href in hrefs:
        # Exactly THIS run's two: both carry the run's own source link. Earlier
        # runs' items (decided ones stay listed for 14 days) are left alone.
        rev.goto(href)
        body = rev.locator("body").inner_text()
        if SOURCE in rev.content():
            assert contract in body and "Vera Volunteer" in body, body[:400]
            rev.get_by_role("button", name=re.compile("Accept")).click()
            rev.wait_for_load_state()
            accepted += 1
    assert accepted == 2, f"found {accepted} of this run's items in the queue"
    step("reviewer accepted this run's two (each showed the contract, who sent it and the source)")

    # ── public again ───────────────────────────────────────────────────────
    anon = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
    d = open_first_dossier(anon)
    text = d.inner_text()
    assert NOTE in text, "the accepted note did not render"
    assert "GIS/mapping" in text, "the accepted category did not render"
    assert "a Databook User" in text, "the credit must be anonymous by default"
    # Opinions are public only as a count, once 3 people gave one. (A fresh harness
    # has one; repeated runs add one each, so the rule is checked, not the count.)
    shown = re.search(r"(\d+) people weighed in", text)
    assert shown is None or int(shown.group(1)) >= 3, f"opinions shown below 3 raters: {shown.group(0)}"
    d.screenshot(path=os.path.join(SHOTS, "annotations_dossier.png"))
    step("public page after review: note, category (with what the AI said) and anonymous credit")

    vol.goto(APP + "/my/contributions")
    assert vol.locator("table").inner_text().count("Published") == 2
    step("/my/contributions: both now Published")

    phone = browser.new_context(viewport={"width": 375, "height": 812}).new_page()
    phone.context.add_cookies(vol.context.cookies())
    open_first_dossier(phone).locator("[data-contribute]").click()
    phone.locator("#contribute-dialog input[name=field][value=note]").check()
    phone.screenshot(path=os.path.join(SHOTS, "annotations_dialog_375.png"))
    width = phone.evaluate("document.documentElement.scrollWidth")
    assert width <= 375, f"the page scrolls sideways at 375px ({width})"
    step(f"dialog at 375px: no sideways scroll ({width}px)")
    print("PASS")
    browser.close()
