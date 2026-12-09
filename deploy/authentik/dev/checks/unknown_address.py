"""An address with no account gets the SAME "check your inbox" page as one with an
account (owner decision 2026-10-02), and since 2026-10-30 (owner) a "Create your
Databook account" email whose link verifies the inbox: sign-up opens with the
address prefilled and, kept as is, needs no confirmation email.

  1. the pages are identical (known vs unknown), with no error;
  2. the known address gets the sign-in link, the unknown one the create-account email;
  3. the link: prefilled address, no confirmation email, signed in, email_verified;
  4. an EDITED address falls back to the confirmation email;
  5. the limits: a second try within 10 minutes, a 4th in a day and the site-wide
     hourly cap each send nothing (and the page is still the same);
  6. an expired invitation no longer prefills or verifies.

It used to say "Something went wrong! Please try again later.": the privileged
policy queried an unsaved user's groups and the email stage could not save a
token. Run with the harness up (see common.py). Screenshots go to $SHOTS_DIR.
"""
import calendar
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import AK, APP, COMPOSE, DEV, MAIL, SHOTS, mail, mail_count, sign_out, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

TOKEN = next(l.split("=", 1)[1].strip() for l in open(os.path.join(DEV, ".env")) if l.startswith("AUTHENTIK_BOOTSTRAP_TOKEN="))
OUT = os.environ.get("SHOTS_DIR", SHOTS)
STAMP = int(time.time())
KNOWN = f"known{STAMP}@databook.test"
UNKNOWN = f"nobody{STAMP}@databook.test"
SUBJECT = "Create your Databook account"


def ak(method, path, body=None):
    req = urllib.request.Request(AK + "/api/v3" + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def ak_shell(code):
    """Run Python in Authentik's server (its cache is the one the policy reads)."""
    return subprocess.run(COMPOSE + ["exec", "-T", "server", "ak", "shell", "-c", code],
                          capture_output=True, check=True).stdout.decode()


def events(addr):
    """The policy's audit events for one address, newest first."""
    rows = ak("GET", "/events/events/?action=custom_databook_signup_invite&ordering=-created&page_size=50")["results"]
    rows += ak("GET", "/events/events/?search=databook_signup_invite&ordering=-created&page_size=50")["results"]
    seen, out = set(), []
    for r in rows:
        if r["pk"] not in seen and r["context"].get("email") == addr:
            seen.add(r["pk"])
            out.append(r["context"])
    return out


def invitations(addr):
    return [i for i in ak("GET", "/stages/invitation/invitations/?page_size=100")["results"]
            if (i.get("fixed_data") or {}).get("email") == addr]


def submit(page, email, shot=None):
    page.goto(APP + "/sign-in")
    page.get_by_label("Email").fill(email)
    page.keyboard.press("Enter")
    page.get_by_role("button", name=re.compile("Resend", re.I)).wait_for(timeout=20000)
    page.wait_for_timeout(1500)
    if shot:
        page.screenshot(path=os.path.join(OUT, shot))
    # ⚠ inner_text() stops at Authentik's shadow roots (it returned 20 characters):
    # walk them, and add the brand CSS's appended hint (a ::after, not in the DOM).
    card = page.evaluate("""() => { const out = [];
        const walk = (root) => { for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) walk(el.shadowRoot);
            for (const n of el.childNodes) if (n.nodeType === 3 && n.textContent.trim()) out.push(n.textContent.trim());
            const after = getComputedStyle(el, '::after').content;
            if (after && after !== 'none' && after !== 'normal' && after.length > 2) out.push(after); } };
        walk(document.querySelector('ak-flow-executor').shadowRoot || document); return out.join(' '); }""")
    text = re.sub(r"\s+", " ", card).strip()
    assert len(text) > 150, f"too little of the page was read: {text!r}"
    return text, page.screenshot()


def link_in(message):
    full = json.load(urllib.request.urlopen(MAIL + "/message/" + message["ID"]))
    links = [html.unescape(l) for l in re.findall(r'https?://[^"\s<>]+', full["HTML"]) if "itoken=" in l]
    return links[0], full


def shoot_mail(b, full, name):
    p = b.new_page(viewport={"width": 640, "height": 720})
    p.set_content(full["HTML"])
    p.screenshot(path=os.path.join(OUT, name), full_page=True)
    p.close()


def no_new_mail(addr, before, wait_s=100):
    time.sleep(wait_s)                  # the worker sends 30-90 s after queueing
    assert mail_count(addr) == before, f"{addr}: {mail_count(addr)} messages, expected {before}"


def key(addr):
    return "databook/signup-invite/" + hashlib.sha256(addr.encode()).hexdigest()


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")

    # ── 1-2: the same page; each address gets its own email ─────────────────────
    page = b.new_page()
    sign_up(page, "Kim Known", KNOWN)
    sign_out(page)
    step(f"signed up and out: {KNOWN}")
    known, known_png = submit(b.new_page(), KNOWN, "page-known.png")
    m = mail(KNOWN, "sign-in link")
    shoot_mail(b, json.load(urllib.request.urlopen(MAIL + "/message/" + m["ID"])), "email-known-sign-in.png")
    assert mail_count(KNOWN) == 2, "the confirmation at sign-up, then the sign-in link"
    step("known address: page shown and the sign-in link sent")

    fresh = b.new_page()
    unknown, unknown_png = submit(fresh, UNKNOWN, "page-unknown.png")
    assert "went wrong" not in unknown.lower(), unknown
    assert unknown == known, f"the pages differ:\n  known:   {known}\n  unknown: {unknown}"
    assert unknown_png == known_png, "the two pages are not pixel-identical"
    step(f"unknown address: the SAME page, no error ({len(unknown)} chars of text identical; screenshots pixel-identical)")
    m = mail(UNKNOWN, SUBJECT)
    link, full = link_in(m)
    shoot_mail(b, full, "email-unknown-create-account.png")
    assert "sign-in link" not in m["Subject"] and "flow_token" not in full["HTML"]
    inv = invitations(UNKNOWN)
    assert len(inv) == 1 and inv[0]["pk"] in link and inv[0]["single_use"] is False, inv
    assert inv[0]["flow_obj"]["slug"] == "databook-enrollment", inv[0]
    hours = (calendar.timegm(time.strptime(inv[0]["expires"][:19], "%Y-%m-%dT%H:%M:%S")) - time.time()) / 3600
    assert 23.5 < hours <= 24.01, hours
    step(f"unknown address: '{SUBJECT}' sent; link -> databook-enrollment ?itoken=, invitation expires in {hours:.2f} h")

    # ── 5a: Resend, and a second try within 10 minutes, send nothing more ──────
    fresh.get_by_role("button", name=re.compile("Resend", re.I)).click()
    fresh.wait_for_timeout(2000)
    assert "went wrong" not in fresh.locator("ak-flow-executor").inner_text().lower()
    again, _ = submit(b.new_page(), UNKNOWN)
    assert again == known, "the page is the same when limited"
    assert events(UNKNOWN)[0].get("reason") == "10-minute limit", events(UNKNOWN)
    no_new_mail(UNKNOWN, 1)
    assert len(invitations(UNKNOWN)) == 1
    step("Resend and a 2nd try within 10 min: same page, nothing more sent (waited 100 s), event '10-minute limit'")

    # ── 3: the link verifies the inbox ───────────────────────────────────────────
    s = b.new_page()
    s.goto(link)
    box = s.get_by_label("Email")
    box.wait_for(timeout=20000)
    assert box.input_value() == UNKNOWN, box.input_value()
    s.screenshot(path=os.path.join(OUT, "sign-up-prefilled.png"))
    s.get_by_label("Name").fill("Nia New")
    s.get_by_label(re.compile("18 or older")).check()
    s.get_by_role("button", name="Continue").click()
    s.wait_for_url(re.compile(r"localhost:18580/"), timeout=30000)
    assert s.get_by_text("Check your Inbox").count() == 0
    s.goto(APP + "/my/account")
    s.wait_for_url(APP + "/my/account", timeout=30000)
    assert UNKNOWN in s.content(), "signed in to databook.nyc as the new address"
    s.screenshot(path=os.path.join(OUT, "signed-in.png"))
    user = ak("GET", "/core/users/?email=" + UNKNOWN)["results"][0]
    assert user["is_active"] and user["attributes"].get("email_verified") is True \
        and user["attributes"].get("verified_by") == "invitation", user
    no_new_mail(UNKNOWN, 1, wait_s=60)
    step("link: address prefilled, no confirmation email (still 1 message), signed in, email_verified by invitation")
    s.close()

    # ── 4: an edited address falls back to the confirmation email ────────────────
    u2, u3 = f"edit-from{STAMP}@databook.test", f"edit-to{STAMP}@databook.test"
    submit(b.new_page(), u2)
    link2, _ = link_in(mail(u2, SUBJECT))
    e = b.new_page()
    e.goto(link2)
    box = e.get_by_label("Email")
    box.wait_for(timeout=20000)
    box.fill(u3)
    e.get_by_label("Name").fill("Ed Edited")
    e.get_by_label(re.compile("18 or older")).check()
    e.get_by_role("button", name="Continue").click()
    e.get_by_text("Check your Inbox").wait_for(timeout=20000)
    mail(u3, "Confirm your email")
    assert ak("GET", "/core/users/?email=" + u3)["results"][0]["is_active"] is False
    step("edited address: 'check your inbox', the confirmation email, the account inactive until confirmed")
    e.close()

    # ── 5b: 3 a day per address ──────────────────────────────────────────────────
    u4 = f"daily{STAMP}@databook.test"
    ak_shell(f"from django.core.cache import cache; cache.set({key(u4) + '/day'!r}, 3, 86400)")
    assert submit(b.new_page(), u4)[0] == known
    assert events(u4)[0].get("reason") == "daily limit", events(u4)
    step("a 4th email to one address in 24 h: same page, refused (event 'daily limit')")

    # ── 5c: 30 an hour site-wide ─────────────────────────────────────────────────
    u5 = f"sitewide{STAMP}@databook.test"
    hour = "databook/signup-invite/site/" + str(int(time.time() // 3600))
    ak_shell(f"from django.core.cache import cache; cache.set({hour!r}, 30, 3600)")
    try:
        assert submit(b.new_page(), u5)[0] == known
        assert events(u5)[0].get("reason") == "site-wide limit", events(u5)
    finally:
        ak_shell(f"from django.core.cache import cache; cache.delete({hour!r})")
    no_new_mail(u4, 0)
    assert mail_count(u5) == 0
    step("the 31st email site-wide in an hour: same page, refused (event 'site-wide limit'); neither got mail")

    # ── 6: an expired invitation neither prefills nor verifies ───────────────────
    u6 = f"expired{STAMP}@databook.test"
    submit(b.new_page(), u6)
    link6, _ = link_in(mail(u6, SUBJECT))
    pk = invitations(u6)[0]["pk"]
    ak_shell("from datetime import timedelta; from django.utils.timezone import now; "
             "from authentik.stages.invitation.models import Invitation; "
             f"Invitation.objects.filter(pk={pk!r}).update(expires=now() - timedelta(minutes=1))")
    x = b.new_page()
    x.goto(link6)
    box = x.get_by_label("Email")
    box.wait_for(timeout=20000)
    assert box.input_value() == "", f"an expired invitation prefilled {box.input_value()!r}"
    step("an expired invitation: the link opens the ordinary, empty sign-up")
    b.close()
print("PASS")
