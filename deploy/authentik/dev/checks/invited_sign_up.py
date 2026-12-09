"""Invited sign-up, end to end in the harness (owner, 2026-10-16): databook.nyc's
invitation email -> /invite/{token} -> Authentik sign-up with ?itoken=.

  A. invited, address kept: the email box is PREFILLED, there is no "check your inbox"
     and no confirmation email, the person lands signed in on databook.nyc, the role the
     invitation carried is granted, and the Authentik invitation is deleted.
  B. invited, address EDITED: the ordinary sign-up (confirmation email required).
  C. invited, but ANOTHER account already holds the address: the skip is refused (the
     confirmation email is required), so an invitation can never reach an existing account.

Plain sign-up is terms_and_emails.py. Exits non-zero on any failure.

    python3 deploy/authentik/dev/checks/invited_sign_up.py
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import AK, APP, COMPOSE, DEV, MAIL, mail, mail_count, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

TOKEN = next(l.split("=", 1)[1].strip() for l in open(os.path.join(DEV, ".env")) if l.startswith("AUTHENTIK_BOOTSTRAP_TOKEN="))


def php(code):
    """Run PHP inside the harness app with Laravel booted; returns stdout."""
    script = ('<?php require "/var/www/vendor/autoload.php"; $app = require "/var/www/bootstrap/app.php";'
              '$app->make(Illuminate\\Contracts\\Console\\Kernel::class)->bootstrap();' + code)
    subprocess.run(COMPOSE + ["exec", "-T", "app", "sh", "-c", "cat > /tmp/check.php"], input=script.encode(), check=True)
    return subprocess.run(COMPOSE + ["exec", "-T", "app", "php", "/tmp/check.php"], capture_output=True, check=True).stdout.decode()


def ak(method, path, body=None):
    req = urllib.request.Request(AK + "/api/v3" + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def invite(email, role=None):
    """Invite through the app's own service; returns the /invite/ link from the email."""
    r = repr(role) if role else "null"
    out = php(f"echo json_encode(app(App\\Identity\\Invitations::class)->invite([{email!r}], 'Come help.',"
              f" ['id' => null, 'name' => 'Harness Admin', 'email' => 'admin@databook.test'], {r}, null));")
    assert json.loads(out)["sent"] == [email], out
    m = mail(email, "invited you to Databook", wait_s=30)
    full = json.load(urllib.request.urlopen(MAIL + "/message/" + m["ID"]))
    return re.findall(r'https?://[^"\s<>]+/invite/[0-9a-f]{48}', full["Text"])[0]


def open_sign_up(page, link, email):
    page.goto(link)
    box = page.get_by_label("Email")
    box.wait_for(timeout=20000)
    assert "itoken=" in page.url or "databook-enrollment" in page.url, page.url
    return box


stamp = int(time.time())
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")

    # ── A: invited, address kept ────────────────────────────────────────────────
    a = f"invited-a{stamp}@databook.test"
    link = invite(a, "volunteer")
    row = json.loads(php(f"echo json_encode(DB::connection('accounts')->table('invitation')->where('email', {a!r})->first());"))
    assert row["ak_invitation"], "the app made an Authentik invitation"
    step(f"A: invitation sent with an Authentik invitation behind it ({row['ak_invitation'][:8]}…)")
    page = b.new_page()
    box = open_sign_up(page, link, a)
    assert box.input_value() == a, f"the email box is prefilled: {box.input_value()!r}"
    step("A: the sign-up's email box is prefilled with the invited address")
    page.get_by_label("Name").fill("Ada Invited")
    page.get_by_label(re.compile("18 or older")).check()
    page.get_by_role("button", name="Continue").click()
    page.wait_for_url(re.compile(r"localhost:18580/"), timeout=30000)
    assert page.get_by_text("Check your Inbox").count() == 0
    page.goto(APP + "/my/account")
    page.wait_for_url(APP + "/my/account", timeout=30000)
    assert a in page.content(), "signed in to databook.nyc as the invited address"
    step("A: no 'check your inbox': signed straight in to databook.nyc")
    time.sleep(5)
    assert mail_count(a) == 1, f"only the invitation reached {a}: {mail_count(a)} messages"
    step("A: no confirmation email was sent (1 message: the invitation)")
    got = json.loads(php(f"$db = DB::connection('accounts'); $p = $db->table('person')->whereRaw('lower(email) = ?', [{a!r}])->first();"
                         f"echo json_encode(['grants' => $db->table('grants')->where('person_id', $p->id)->pluck('role'),"
                         f" 'inv' => $db->table('invitation')->where('email', {a!r})->first()]);"))
    assert got["grants"] == ["volunteer"], got
    assert got["inv"]["applied_at"] and got["inv"]["ak_invitation"] is None, got["inv"]
    left = ak("GET", f"/stages/invitation/invitations/?name=databook-invite-{row['id']}-")
    assert all(i["pk"] != row["ak_invitation"] for i in left["results"]), "the Authentik invitation is deleted"
    step("A: the invitation's role (volunteer) is granted; its Authentik invitation is deleted")
    user = ak("GET", "/core/users/?email=" + a)["results"][0]
    assert user["is_active"] and user["attributes"].get("email_verified") is True and user["attributes"].get("verified_by") == "invitation", user
    step("A: the Authentik account is active, email_verified, verified_by=invitation")
    page.close()

    # ── B: invited, address edited ──────────────────────────────────────────────
    bb = f"invited-b{stamp}@databook.test"
    other = f"edited-b{stamp}@databook.test"
    link = invite(bb)
    page = b.new_page()
    box = open_sign_up(page, link, bb)
    assert box.input_value() == bb
    box.fill(other)
    page.get_by_label("Name").fill("Ben Edited")
    page.get_by_label(re.compile("18 or older")).check()
    page.get_by_role("button", name="Continue").click()
    page.get_by_text("Check your Inbox").wait_for(timeout=20000)
    mail(other, "Confirm your email")
    step("B: an edited address gets the ordinary confirmation email")
    page.close()

    # ── C: invited, but another account already holds the address ──────────────
    c = f"invited-c{stamp}@databook.test"
    ak("POST", "/core/users/", {"username": f"someone-else-{stamp}", "name": "Someone Else", "email": c, "is_active": True})
    link = invite(c)
    page = b.new_page()
    box = open_sign_up(page, link, c)
    page.get_by_label("Name").fill("Cy Collides")
    page.get_by_label(re.compile("18 or older")).check()
    page.get_by_role("button", name="Continue").click()
    page.get_by_text("Check your Inbox").wait_for(timeout=20000)
    mail(c, "Confirm your email")
    step("C: an address another account holds is NOT verified by the invitation: confirmation email required")
    page.close()
    b.close()

print("OK: invited sign-up")
