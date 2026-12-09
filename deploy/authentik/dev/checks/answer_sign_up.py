"""The sign-up for someone suggested to answer a question, and "Not you?", against the REAL
Authentik (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §9 R1, §10.4;
deploy/authentik/blueprints/databook-answer-enrollment.yaml; App\\Identity\\Invitations::linkToAnswer;
App\\Http\\Controllers\\AnswerLink::notYou).

  A. a suggestion's invitation opens "Answer a question on Databook": the address prefilled,
     none of the volunteer's optional questions, the terms still required; kept as is, it
     signs the person straight in to databook.nyc with no confirmation email (the volunteer
     sign-up's own gate), and the account is verified by the invitation;
  B. the flow opened WITHOUT an invitation signs nobody up (its invitation stage refuses);
  C. an address that already has an Authentik account gets the confirmation email, as on the
     volunteer sign-up (an invitation never reaches an existing account);
  E. the DEFAULT sign-up is the same short form (owner, 2026-11-15), titled "Join Databook";
  D. "Not you?" signs out of databook.nyc AND Authentik (a fresh visit to sign-in asks again)
     and lands on the email's "Not the right person?" page at its pass-it-on form.

Needs the harness up (pg redis mail server worker app) with blueprints applied; the api is not
needed. Exits non-zero on any failure.

    python3 deploy/authentik/dev/checks/answer_sign_up.py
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
FLOW = AK + "/if/flow/databook-answer-enrollment/"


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


def suggestion_link(email):
    """The sign-up link a suggestion email carries for an address with no account (§8 step 3a)."""
    out = php(f"echo json_encode(app(App\\Identity\\Invitations::class)->linkToAnswer({email!r},"
              f" ['project' => 'digital-services', 'site' => 'Digital Services'], '/sites/digital-services/questions/1'));")
    got = json.loads(out)
    assert got and "/invite/" in got["url"], out
    return got["url"].replace("https://databook.nyc", APP).replace("http://localhost", "http://localhost")


stamp = int(time.time())
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")

    # ── A: a suggestion's sign-up ───────────────────────────────────────────────
    a = f"answer-a{stamp}@databook.test"
    link = suggestion_link(a)
    row = json.loads(php(f"echo json_encode(DB::connection('accounts')->table('invitation')->where('email', {a!r})->first());"))
    inv = ak("GET", f"/stages/invitation/invitations/{row['ak_invitation']}/")
    flow = ak("GET", "/flows/instances/databook-answer-enrollment/")
    assert inv["flow"] == flow["pk"], f"the Authentik invitation names the answer sign-up: {inv['flow']} vs {flow['pk']}"
    step("A: the suggestion's Authentik invitation is made for databook-answer-enrollment")
    page = b.new_page()
    page.goto(link)
    page.get_by_label("Email").wait_for(timeout=20000)
    assert "databook-answer-enrollment" in page.url and "itoken=" in page.url, page.url
    assert page.get_by_text("Answer a question on Databook").count() > 0, "the page's title"
    assert page.get_by_text("volunteer", exact=False).count() == 0, "no word of volunteering"
    for label in ("Affiliation", "What do you know about", "Why are you interested"):
        assert page.get_by_label(re.compile(label)).count() == 0, f"no {label!r} question"
    assert page.get_by_label("Email").input_value() == a, "the address is prefilled"
    step("A: 'Answer a question on Databook': name, email (prefilled) and the terms; no volunteer questions")
    page.get_by_label("Name").fill("Jordan Answers")
    page.get_by_role("button", name="Continue").click()
    time.sleep(2)
    assert "databook-answer-enrollment" in page.url, "the terms box is still required"
    page.get_by_label(re.compile("18 or older")).check()
    page.get_by_role("button", name="Continue").click()
    page.wait_for_url(re.compile(r"localhost:18580/"), timeout=30000)
    page.goto(APP + "/my/account")
    page.wait_for_url(APP + "/my/account", timeout=30000)
    assert a in page.content(), "signed in to databook.nyc as the suggested address"
    time.sleep(5)
    assert mail_count(a) == 0, f"no confirmation email: {mail_count(a)}"
    user = ak("GET", "/core/users/?email=" + a)["results"][0]
    assert user["is_active"] and user["attributes"].get("verified_by") == "invitation", user
    assert not user["attributes"].get("affiliation") and not user["attributes"].get("why")
    step("A: signed straight in, no confirmation email; the account is verified by the invitation")

    # ── D: "Not you?" (the browser A signed in) ─────────────────────────────────
    link_token = "lnk" + "x" * 40
    cookie = next(c["value"] for c in page.context.cookies() if c["name"] == "databook_session")
    php("$id = Illuminate\\Cookie\\CookieValuePrefix::remove(Illuminate\\Support\\Facades\\Crypt::decryptString(urldecode("
        f"{cookie!r}))); $h = app('session')->driver()->getHandler(); $d = json_decode($h->read($id), true);"
        f" $d['answer_link'] = ['token' => {link_token!r}, 'email' => {a!r}, 'question' => '/sites/digital-services/questions/1'];"
        " $h->write($id, json_encode($d));")
    page.evaluate("""() => { const f = document.createElement('form'); f.method = 'post'; f.action = '/a/not-you';
        const t = document.createElement('input'); t.name = '_token';
        t.value = document.querySelector('meta[name=csrf-token]')?.content || document.querySelector('input[name=_token]').value;
        f.appendChild(t); document.body.appendChild(f); f.submit(); }""")
    page.wait_for_url(re.compile(r"localhost:18580/r/" + link_token + r"#pass-on$"), timeout=30000)
    step("D: 'Not you?' passed through Authentik's sign-out and landed on the email's pass-it-on form")
    page.goto(APP + "/my/account")
    page.wait_for_url(re.compile(r"localhost:19600/"), timeout=30000)
    assert page.get_by_label(re.compile("Email|Username", re.I)).count() > 0 or "flow" in page.url, page.url
    step("D: signed out of Authentik too: /my/account now asks to sign in")
    page.close()

    # ── B: the answer sign-up without an invitation ─────────────────────────────
    page = b.new_page()
    page.goto(FLOW)
    time.sleep(4)
    assert page.get_by_label("Name").count() == 0, "no sign-up form without an invitation"
    step("B: opened without an invitation, the answer sign-up shows no form")
    page.close()

    # ── E: the default sign-up is the short form too ────────────────────────────
    page = b.new_page()
    page.goto(AK + "/if/flow/databook-enrollment/")
    page.get_by_label("Email").wait_for(timeout=20000)
    assert page.get_by_text("Join Databook", exact=True).count() > 0, "the default's title"
    assert page.get_by_text("volunteer", exact=False).count() == 0
    for label in ("Affiliation", "What do you know about", "Why are you interested"):
        assert page.get_by_label(re.compile(label)).count() == 0, f"no {label!r} question"
    assert page.get_by_label(re.compile("18 or older")).count() == 1
    step("E: the default sign-up is the short form, 'Join Databook': name, email, terms")
    page.close()

    # ── C: an address that already has an account ───────────────────────────────
    c = f"answer-c{stamp}@databook.test"
    ak("POST", "/core/users/", {"username": f"someone-c-{stamp}", "name": "Someone Else", "email": c, "is_active": True})
    link = suggestion_link(c)
    page = b.new_page()
    page.goto(link)
    page.get_by_label("Name").fill("Cy Collides")
    page.get_by_label(re.compile("18 or older")).check()
    page.get_by_role("button", name="Continue").click()
    page.get_by_text("Check your Inbox").wait_for(timeout=20000)
    mail(c, "Confirm your email")
    step("C: an address another account holds still needs the confirmation email")
    page.close()
    b.close()

print("OK: answer sign-up and Not you")
