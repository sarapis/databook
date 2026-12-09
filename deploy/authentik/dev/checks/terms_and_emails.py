"""The sign-up agreement and both Databook emails, end to end in the harness:
  - the terms box is refused BY THE SERVER when omitted (straight to the flow API);
  - a real sign-up gets the Databook confirmation email, signs in, signs out to
    databook.nyc, and gets the Databook sign-in email ("Sign in", never "Confirm").
Exits non-zero on any failure.

    python3 deploy/authentik/dev/checks/terms_and_emails.py
"""
import http.cookiejar
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import AK, APP, flow_link, mail, sign_out, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402


def enrol_via_api(ticked):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(AK + "/if/flow/databook-enrollment/").read()

    def call(method, body=None):
        csrf = next((c.value for c in jar if c.name == "authentik_csrf"), "")
        req = urllib.request.Request(AK + "/api/v3/flows/executor/databook-enrollment/?query=", method=method,
                                     data=json.dumps(body).encode() if body else None,
                                     headers={"Content-Type": "application/json", "X-authentik-CSRF": csrf,
                                              "Referer": AK + "/if/flow/databook-enrollment/"})
        with op.open(req) as r:
            return json.load(r)

    call("GET")
    body = {"component": "ak-stage-prompt", "name": "API Test", "email": f"api{int(time.time()*1000)}@databook.test"}
    if ticked:
        body["attributes.accepted_terms"] = True
    return call("POST", body)


res = enrol_via_api(ticked=False)
assert res.get("component") == "ak-stage-prompt" and res.get("response_errors"), res
step("server refuses a sign-up without the terms box: " + json.dumps(res["response_errors"])[:90])
res = enrol_via_api(ticked=True)
assert res.get("component") == "ak-stage-email", res
step("with the box the flow moves on to the email step")

email = f"casey{int(time.time())}@databook.test"
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    page = b.new_page()
    sign_up(page, "Casey Contributor", email)
    _, confirm = flow_link(mail(email, "Confirm your email"))
    assert "Confirm your email" in confirm["HTML"] and "Confirm Account" not in confirm["HTML"]
    step("Databook confirmation email received; signed in")
    sign_out(page)
    step("signed out; landed on " + page.url)
    page.goto(APP + "/sign-in")
    page.get_by_label("Email").fill(email)
    page.keyboard.press("Enter")
    _, signin = flow_link(mail(email, "sign-in link"))
    assert "Sign in to Databook" in signin["HTML"] and "Confirm" not in signin["HTML"]
    step("Databook sign-in email received (says Sign in, not Confirm)")
    phone = b.new_page(viewport={"width": 375, "height": 740})
    phone.goto(APP + "/sign-in")
    phone.wait_for_timeout(3000)
    width = phone.evaluate("document.documentElement.scrollWidth")
    assert width <= 375, f"sign-in page scrolls sideways at 375px ({width})"
    step("sign-in page at 375px: no sideways scroll")
    b.close()
print("PASS")
