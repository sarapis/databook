"""Trusted volunteers' answers count directly; spot checks (docs/VOLUNTEER-
TRUST-TIERS-PLAN.md PR 4), end to end. The harness api runs SPOT_CHECK_RATE=1,
so every trusted answer is also a spot check. Needs at least two open
org-vendors items in the harness databook DB. Run with the harness up."""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())
TRU, VOL, MOD = f"tia{T}@databook.test", f"val{T}@databook.test", f"mia{T}@databook.test"
NOTE_T, NOTE_V = f"Trusted check (run {T}).", f"Untrusted guess (run {T})."


def artisan(*args):
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", *args], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def sql(q):
    return subprocess.run(COMPOSE + ["exec", "-T", "pg", "psql", "-U", "postgres", "-d", "databook", "-At", "-c", q],
                          capture_output=True, text=True).stdout.strip()


def answer(page, item_id, verb, note):
    page.goto(APP + f"/review/org-vendors/{item_id}")
    page.locator("textarea[name=note]").fill(note)
    page.locator(f"form[action$='/answer'] button[value={verb}]").click()
    page.wait_for_load_state()


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    tru = b.new_context().new_page(); sign_up(tru, "Tia Trusted", TRU); artisan("identity:grant", TRU, "trusted", "--scope=org-vendors")
    vol = b.new_context().new_page(); sign_up(vol, "Val Volunteer", VOL); artisan("identity:grant", VOL, "volunteer")
    mod = b.new_context().new_page(); sign_up(mod, "Mia Moderator", MOD); artisan("identity:grant", MOD, "reviewer")
    step("a trusted volunteer (org-vendors), an ordinary volunteer and a moderator")

    tru.goto(APP + "/review/org-vendors")
    hrefs = tru.eval_on_selector_all("table a[href*='/review/org-vendors/']", "els => els.map(e => e.href)")
    assert len(hrefs) >= 2, f"need two open org-vendors items, found {len(hrefs)}"
    a, bb = (h.rstrip("/").split("/")[-1] for h in hrefs[:2])
    tru.goto(hrefs[0])
    assert "You are trusted for this queue" in tru.locator("body").inner_text()
    step("the trusted volunteer's item page says their answer counts straight away")

    answer(vol, a, "reject", NOTE_V)
    answer(tru, a, "accept", NOTE_T)
    assert "is now its decision" in tru.locator("body").inner_text()
    tid = sql(f"select person_id from task_answer where note = '{NOTE_T}'")
    assert sql(f"select actor||' '||verb from review_decision where queue='org-vendors' and item_id='{a}'") == f"person:{tid} accept"
    assert sql(f"select status||' '||spot_check from task_answer where note = '{NOTE_T}'") == "counted true"
    assert sql(f"select status from task_answer where note = '{NOTE_V}'") == "superseded"
    step(f"item {a}: the trusted answer IS the decision (person:{tid}); the waiting untrusted answer was closed")

    check_a = sql(f"select id from task_answer where note = '{NOTE_T}'")
    mod.goto(APP + f"/review/data-answers/check:{check_a}")
    body = mod.locator("body").inner_text()
    assert "Spot check" in body and "Tia Trusted" in body, body[:600]
    mod.get_by_role("button", name="Confirm").click()
    mod.wait_for_load_state()
    assert sql(f"select check_result||' '||coalesce(checked_by,'') from task_answer where id = {check_a}").startswith("passed person:")
    step("the moderator confirmed the spot check: passed")

    answer(tru, bb, "accept", NOTE_T + " B")
    check_b = sql(f"select id from task_answer where note = '{NOTE_T} B'")
    mod.goto(APP + f"/review/data-answers/check:{check_b}")
    mod.get_by_role("link", name=re.compile("Decide it on org-vendors")).click()
    mod.wait_for_load_state()
    mod.locator("form[action$='/review/org-vendors/" + bb + "'] button[value=reject]").click()
    mod.wait_for_load_state()
    mid = sql(f"select actor from review_decision where queue='org-vendors' and item_id='{bb}'")
    assert sql(f"select check_result from task_answer where id = {check_b}") == "failed", "the overturn did not fail the check"
    assert sql(f"select verb from review_decision where queue='org-vendors' and item_id='{bb}'") == "reject"
    step(f"the moderator overturned the second by deciding it on org-vendors ({mid}): check failed, decision corrected")

    b.close()
print("PASS")
