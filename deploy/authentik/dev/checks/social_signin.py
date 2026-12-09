"""End to end: signing up and in with a provider (databook-social.yaml), driven
through the LinkedIn source, which in the harness points at a mock OIDC provider
whose login form lets the check choose the claims.

  A. provider vouches for the email -> only the terms box -> signed in on databook.nyc
  B. provider does not -> one extra step asks for an email; the account has NO
     email until the emailed link is followed -> then signed in with it
  C. typing someone else's address and never confirming leaves it OFF every
     account, so that person's email-link sign-in cannot land in this one
  D. coming back with the same provider account -> straight in, no sign-up
  E. an admin signing in with LinkedIn -> refused (only site admins need strong sign-in)
  F. a provider login never links to an existing account by email
  G. ...but a SIGNED-IN person can connect a provider (account settings), and
     signing in with it then reaches their own account
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import AK, APP, COMPOSE, flow_link, mail, sign_out, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

T = int(time.time())


def ak_shell(code):
    out = subprocess.run(COMPOSE + ["exec", "-T", "worker", "ak", "shell", "-c", code],
                         capture_output=True, text=True)
    return [l[4:] for l in out.stdout.splitlines() if l.startswith("OUT ")]


def ak_users(email=None, username_prefix=None):
    q = (f"filter(email__iexact={email!r})" if email else f"filter(username__startswith={username_prefix!r})")
    return ak_shell("from authentik.core.models import User\n"
                    f"for u in User.objects.{q}: print('OUT', u.username, '|', u.email, '|', "
                    "u.attributes.get('email_verified'), '|', u.attributes.get('pending_email'))")


def provider_login(page, sub, claims):
    """From the databook.nyc sign-in page, through the mock provider's form."""
    page.goto(APP + "/sign-in?return=/my/account")
    page.get_by_role("link", name=re.compile("LinkedIn")).or_(
        page.get_by_role("button", name=re.compile("LinkedIn"))).first.click()
    page.wait_for_url(re.compile(r"localhost:18082"), timeout=20000)
    page.locator("input[name=username]").fill(sub)
    page.locator("textarea[name=claims]").fill(json.dumps(claims))
    page.locator("input[type=submit]").click()


def accept_terms(page):
    page.get_by_label(re.compile("18 or older")).check()
    page.get_by_role("button", name="Continue").click()


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, channel="chrome")

    # ── A. the provider vouches ──────────────────────────────────────────────
    a_email = f"ana{T}@databook.test"
    page = browser.new_context().new_page()
    provider_login(page, f"ana-{T}", {"email": a_email, "email_verified": True, "name": "Ana Social"})
    page.get_by_label(re.compile("18 or older")).wait_for(timeout=20000)
    assert page.locator("input[type=email]").count() == 0, "no email step when the provider vouched"
    accept_terms(page)
    page.wait_for_url(APP + "/my/account", timeout=30000)
    assert a_email in page.content()
    step("A: provider vouched -> terms only -> signed in on databook.nyc as " + a_email)
    assert any(a_email in u and "True" in u for u in ak_users(email=a_email)), ak_users(email=a_email)
    sign_out(page)

    # ── D. coming back ──────────────────────────────────────────────────────
    provider_login(page, f"ana-{T}", {"email": a_email, "email_verified": True, "name": "Ana Social"})
    page.wait_for_url(APP + "/my/account", timeout=30000)
    step("D: same provider account again -> straight in, no sign-up")
    sign_out(page)

    # ── E. privileged on LinkedIn ───────────────────────────────────────────
    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", a_email, "admin"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    provider_login(page, f"ana-{T}", {"email": a_email, "email_verified": True, "name": "Ana Social"})
    page.get_by_text(re.compile("can't sign in with LinkedIn")).wait_for(timeout=20000)
    assert "/my/account" not in page.url
    step("E: the same person, now an admin, is refused on LinkedIn: " + page.get_by_text(re.compile("can't sign in with LinkedIn")).first.inner_text().strip())

    # ── B + C. the provider does not vouch ──────────────────────────────────
    b_typed = f"bo{T}@databook.test"
    page = browser.new_context().new_page()
    provider_login(page, f"bo-{T}", {"email": "unverified@example.test", "email_verified": False, "name": "Bo Social"})
    page.get_by_label(re.compile("18 or older")).wait_for(timeout=20000)
    accept_terms(page)
    page.locator("input[type=email]").fill(b_typed)
    page.get_by_role("button", name="Continue").click()
    page.get_by_text(re.compile("Check your", re.I)).wait_for(timeout=20000)
    pending = ak_users(username_prefix=f"linkedin-bo-{T}")
    assert pending and pending[0].split(" | ")[1] == "" and b_typed in pending[0], \
        f"before confirming, the typed address must be pending only: {pending}"
    assert not ak_users(email="unverified@example.test"), "an unverified provider email was stored"
    step("B/C: provider did not vouch -> asked for an email; account email still EMPTY, address pending: " + pending[0])
    assert not ak_users(email=b_typed), "C: an unconfirmed address is on an account"
    step("C: nobody's account carries the unconfirmed address")

    link, _ = flow_link(mail(b_typed, "Confirm your email"))
    page.goto(link)
    for _ in range(3):
        if page.url.startswith(APP):
            break
        btn = page.get_by_role("button", name="Continue")
        if btn.count():
            btn.first.click()
        page.wait_for_timeout(1500)
    page.wait_for_url(APP + "/my/account", timeout=30000)
    assert b_typed in page.content()
    after = ak_users(email=b_typed)
    assert after and "True" in after[0] and after[0].endswith("| None"), after
    step("B: after the link -> signed in; the confirmed address is now the account's email: " + after[0])

    # ── F. no linking by email ──────────────────────────────────────────────
    f_email = f"fay{T}@databook.test"
    page = browser.new_context().new_page()
    sign_up(page, "Fay Email", f_email)
    sign_out(page)
    provider_login(page, f"fay-{T}", {"email": f_email, "email_verified": True, "name": "Fay Social"})
    page.get_by_label(re.compile("18 or older")).wait_for(timeout=20000)
    users = ak_users(email=f_email)
    assert len(users) == 1, f"a provider login was linked to the email account: {users}"
    step("F: a provider login with an existing account's email is a NEW sign-up, never a silent link")

    # ── G. linking from settings ────────────────────────────────────────────
    g_email = f"gus{T}@databook.test"
    page = browser.new_context().new_page()
    sign_up(page, "Gus Email", g_email)                 # signed in, at the IdP too
    page.goto(AK + "/source/oauth/login/linkedin/")     # what "Connect" in settings does
    page.wait_for_url(re.compile(r"localhost:18082"), timeout=20000)
    page.locator("input[name=username]").fill(f"gus-li-{T}")
    page.locator("textarea[name=claims]").fill(json.dumps({"email": "other@example.test", "email_verified": True}))
    page.locator("input[type=submit]").click()
    page.wait_for_timeout(4000)
    conn = ak_shell("from authentik.sources.oauth.models import UserOAuthSourceConnection as C\n"
                    f"for c in C.objects.filter(identifier='gus-li-{T}'): print('OUT', c.user.email, c.source.slug)")
    assert conn == [f"{g_email} linkedin"], f"connecting LinkedIn did not attach it to the signed-in account: {conn}"
    sign_out(page)
    provider_login(page, f"gus-li-{T}", {"email": "other@example.test", "email_verified": True})
    page.wait_for_url(APP + "/my/account", timeout=30000)
    assert g_email in page.content(), "signing in with the connected provider must reach the same account"
    step("G: a signed-in person connected LinkedIn; signing in with it reached their own account")

    print("PASS")
    browser.close()
