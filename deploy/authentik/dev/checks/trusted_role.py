"""The `trusted` grant, end to end (docs/VOLUNTEER-TRUST-TIERS-PLAN.md PR 2).

An admin grants it from /admin/people; it must name a project (trust is per
project since 2026-11-01); and since 2026-11-06 ("only site admins should need a
passkey") a trusted volunteer still signs in by email link. Needs the accounts
migrations through 2026_11_06_000000_only_admins_sign_in_strongly applied to the
harness accounts DB.
Run with the harness up (see common.py)."""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, mail_count, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())
ADMIN, TRUST = f"adm{T}@databook.test", f"tru{T}@databook.test"


def row_form(page, email):
    row = page.locator("tr", has_text=email)
    return row.locator("form[action*='/grants']")


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    adm = b.new_context().new_page()
    sign_up(adm, "Ada Admin", ADMIN)
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", ADMIN, "admin"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    tru = b.new_context().new_page()
    sign_up(tru, "Tess Trusted", TRUST)
    step("signed up an admin and a volunteer-to-be")

    adm.goto(APP + "/admin/people")
    form = row_form(adm, TRUST)
    form.locator("select[name=role]").select_option("trusted")
    form.get_by_role("button", name="Grant").click()
    adm.wait_for_load_state()
    assert "must name the project" in adm.locator("body").inner_text(), adm.locator("body").inner_text()[:500]
    step("a trusted grant without a project was refused")

    form = row_form(adm, TRUST)
    form.locator("select[name=role]").select_option("trusted")
    form.locator("[name=scope]").first.select_option("project:digital-services")
    form.get_by_role("button", name="Grant").click()
    adm.wait_for_load_state()
    body = adm.locator("body").inner_text()
    assert "Granted trusted" in body, body[:500]
    assert re.search(r"Trusted volunteer", adm.locator("tr", has_text=TRUST).inner_text()), "the row does not show the grant"
    step("granted 'trusted' for Digital Services; the People row shows it")

    adm.goto(APP + "/admin/access")
    assert "Trusted volunteer" in adm.locator("body").inner_text()
    step("/admin/access lists Trusted volunteer")

    other = b.new_context().new_page()
    before = mail_count(TRUST)
    other.goto(APP + "/sign-in")
    other.get_by_label("Email").fill(TRUST)
    other.keyboard.press("Enter")
    for _ in range(360):                   # the worker sends 30-90 s after the flow queues it
        if mail_count(TRUST) > before:
            break
        time.sleep(0.5)
    assert mail_count(TRUST) > before, "no sign-in link reached a trusted volunteer"
    step("once trusted, the email link still signs them in (only admins need strong sign-in)")
    b.close()
print("PASS")
