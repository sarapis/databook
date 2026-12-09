"""Shared helpers for the harness's end-to-end checks (deploy/authentik/dev).

Run each check with the harness up (`docker compose up -d` in deploy/authentik/dev,
blueprints applied) and Playwright installed. ⚠ Use the INSTALLED Google Chrome
(channel="chrome"): Playwright's bundled, unsigned Chromium crashes on macOS as
soon as a page calls the WebAuthn API, even with no virtual authenticator attached.
"""
import html
import json
import os
import re
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEV = os.path.dirname(HERE)
APP = "http://localhost:18580"
AK = "http://localhost:19600"
MAIL = "http://localhost:18025/api/v1"
COMPOSE = ["docker", "compose", "-f", os.path.join(DEV, "docker-compose.yml"),
           "--env-file", os.path.join(DEV, ".env")]
SHOTS = tempfile.gettempdir()


def step(msg):
    print("•", msg, flush=True)


def mail(to, subject_part, wait_s=180):
    """The newest message to `to` whose subject contains `subject_part`.
    ⚠ The worker sends mail 30-90 s after the flow queues it: wait, don't poll once."""
    for _ in range(wait_s * 2):
        for m in json.load(urllib.request.urlopen(MAIL + "/messages"))["messages"]:
            if m["To"][0]["Address"] == to and subject_part in m["Subject"]:
                return m
        time.sleep(0.5)
    raise SystemExit(f"no '{subject_part}' mail for {to} within {wait_s}s")


def flow_link(message):
    full = json.load(urllib.request.urlopen(MAIL + "/message/" + message["ID"]))
    body = full.get("HTML", "") + full.get("Text", "")
    return [html.unescape(l) for l in re.findall(r'https?://[^"\s<>]+', body) if "flow_token" in l][0], full


def mail_count(to):
    return sum(1 for m in json.load(urllib.request.urlopen(MAIL + "/messages"))["messages"]
               if m["To"][0]["Address"] == to)


def sign_up(page, name, email):
    """Sign up through databook.nyc and confirm by email; ends signed in on /my/account."""
    page.goto(APP + "/sign-in?return=/my/account")
    page.get_by_text("Sign up.").click()
    page.get_by_label("Name").fill(name)
    page.get_by_label("Email").fill(email)
    page.get_by_label(re.compile("18 or older")).check()       # the terms box (required)
    page.get_by_role("button", name="Continue").click()
    page.get_by_text("Check your Inbox").wait_for(timeout=20000)
    link, _ = flow_link(mail(email, "Confirm your email"))
    page.goto(link)
    page.get_by_role("button", name="Continue").click()
    page.wait_for_url(APP + "/my/account", timeout=30000)


def sign_out(page):
    """Sign out from /my/account and wait for the logout flow to FINISH: it ends
    on databook.nyc's /signed-out. Leaving earlier leaves the IdP session alive."""
    page.goto(APP + "/my/account")
    page.locator("form[action$='/sign-out'] button").last.click()
    page.wait_for_url(re.compile(r"localhost:18580/signed-out$"), timeout=30000)
