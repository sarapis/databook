"""Volunteers answer data tasks; a moderator accepts one answer
(docs/VOLUNTEER-TRUST-TIERS-PLAN.md PR 3), end to end.

Needs `org_vendor_crosswalk` in the harness databook DB with at least one open
candidate (candidate_supplier_id set, passport_supplier_id NULL). Run with the
harness up (see common.py)."""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())
V1, V2, MOD = f"vee{T}@databook.test", f"wes{T}@databook.test", f"mod{T}@databook.test"
NOTE = f"Checked the filing (run {T})."   # no apostrophe: it is matched in SQL
NOTE2 = f"Different officers (run {T})."   # this run's answers, matched by their notes
SOURCE = f"https://example.org/filing?run={T}"


def grant(email, role):
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", email, role],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def sql(q):
    out = subprocess.run(COMPOSE + ["exec", "-T", "pg", "psql", "-U", "postgres", "-d", "databook", "-At", "-c", q],
                         capture_output=True, text=True)
    return out.stdout.strip()


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    v1 = b.new_context().new_page(); sign_up(v1, "Vee One", V1); grant(V1, "volunteer")
    v2 = b.new_context().new_page(); sign_up(v2, "Wes Two", V2); grant(V2, "volunteer")
    mod = b.new_context().new_page(); sign_up(mod, "Mo Moderator", MOD); grant(MOD, "reviewer")
    step("two volunteers and a moderator (reviewer)")

    v1.goto(APP + "/my/account")
    side = v1.locator(".db-ws-side").inner_text()
    assert "Org vendors" in side and "Moderation" not in side.title(), side
    step("a volunteer's sidebar lists Org vendors under Data Tasks, no moderation")

    v1.goto(APP + "/review/org-vendors")
    assert "answered by you" in v1.locator("body").inner_text()
    first = v1.locator("table a[href*='/review/org-vendors/']").first
    href = first.get_attribute("href")
    item_id = href.rstrip("/").split("/")[-1]
    v1.goto(href)
    v1.locator("textarea[name=note]").fill(NOTE)
    v1.locator("input[name=source_url]").fill(SOURCE)
    v1.locator("form[action$='/answer'] button[value=accept]").click()
    v1.wait_for_load_state()
    step(f"volunteer 1 answered 'accept' on org-vendors item {item_id}")
    v2.goto(APP + f"/review/org-vendors/{item_id}")
    v2.locator("textarea[name=note]").fill(NOTE2)
    v2.locator("form[action$='/answer'] button[value=reject]").click()
    v2.wait_for_load_state()
    step("volunteer 2 answered 'reject' on the same item")
    # this run's two (an earlier run may have left answers on the same item)
    assert sql(f"select count(*) from task_answer where queue='org-vendors' and item_id='{item_id}' "
               f"and status='pending' and note in ('{NOTE}', '{NOTE2}')") == "2"
    assert sql(f"select count(*) from review_decision where queue='org-vendors' and item_id='{item_id}'") == "0", \
        "an answer must not be a decision"

    r = v1.goto(APP + "/review/nycha-vendors")
    assert r.status == 403, r.status
    step("a volunteer is refused a queue not open to volunteers (403)")

    mod.goto(APP + f"/review/data-answers/org-vendors:{item_id}")
    body = mod.locator("body").inner_text()
    assert "Vee One" in body and "Wes Two" in body and NOTE in body, body[:800]
    step("the moderator sees both answers side by side, with who gave them")
    row = mod.locator("tr", has_text=NOTE)
    row.get_by_role("button", name="Accept").click()
    mod.wait_for_load_state()
    actor = sql(f"select actor from review_decision where queue='org-vendors' and item_id='{item_id}'")
    v1_id = sql(f"select person_id from task_answer where note = '{NOTE}'")
    assert actor == f"person:{v1_id}", (actor, v1_id)
    assert sql(f"select status from task_answer where note = '{NOTE2}'") == "rejected"
    assert sql(f"select status from task_answer where note = '{NOTE}'") == "accepted"
    step(f"accepted volunteer 1's answer: org-vendors decision recorded, credited to {actor}; the other rejected")

    v1.goto(APP + "/review/org-vendors")
    assert f"/review/org-vendors/{item_id}" not in v1.content(), "a settled item is still offered to volunteers"
    step("the settled item is no longer offered to volunteers")
    b.close()
print("PASS")
