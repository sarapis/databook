"""Databook's wording for Authentik's own server-side strings (deploy/authentik/locale).

The 2026-10-02 sign-in review: the page said "Sign in to Databook", then "Log in
to continue", then a "Log in" button, for a flow with no password; and the
emails promised a "Sign in" button on a page whose button says Continue.
Authentik's server-side strings are overridden by an English catalog mounted
over its EMPTY /locale/en/LC_MESSAGES/django.mo; its browser-side strings are
handled in the brand CSS (hidden whole, or appended to, never replaced)."""
import gettext
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
LOC = os.path.join(ROOT, "deploy", "authentik", "locale")

_spec = importlib.util.spec_from_file_location("ak_locale_build", os.path.join(LOC, "build.py"))
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)


def test_the_compiled_catalog_is_the_source_catalog():
    po = build.parse(os.path.join(LOC, "en", "django.po"))
    raw = open(os.path.join(LOC, "en", "django.mo"), "rb").read()
    assert raw == build.mo_bytes(po), "django.mo is stale: python3 deploy/authentik/locale/build.py"
    mo = gettext.GNUTranslations(open(os.path.join(LOC, "en", "django.mo"), "rb"))
    for msgid, msgstr in po.items():
        if msgid:
            assert mo.gettext(msgid) == msgstr


def test_the_sign_in_button_says_what_happens_and_the_link_page_names_its_button():
    po = build.parse(os.path.join(LOC, "en", "django.po"))
    assert po["Log in"] == "Email me a sign-in link"
    assert "Press Continue" in po["Continue to confirm this email address."]
    for t in ("databook-sign-in.html", "databook-confirm-sign-up.html"):
        src = open(os.path.join(ROOT, "deploy", "authentik", "templates", t)).read()
        assert "a page with a <strong>Continue</strong> button" in src, t
        assert "<strong>Sign in</strong> button" not in src, t


def test_prod_and_the_harness_mount_the_catalog_on_both_containers():
    mount = "locale/en/django.mo:/locale/en/LC_MESSAGES/django.mo:ro"
    prod = open(os.path.join(ROOT, "docker-compose.yml")).read()
    dev = open(os.path.join(ROOT, "deploy", "authentik", "dev", "docker-compose.yml")).read()
    assert prod.count(mount) == 2 and dev.count(mount) == 2


def test_browser_side_strings_are_hidden_whole_or_appended_never_replaced():
    css = open(os.path.join(ROOT, "deploy", "authentik", "blueprints", "databook-branding.yaml")).read()
    assert ":host(ak-stage-identification) .pf-c-form > p:first-child { display: none; }" in css
    assert re.search(r':host\(ak-stage-email\) [^{]*p::after \{\s*content: "No email after a few minutes\?', css)
    # replacing words inside an element (font-size:0 / visibility tricks) leaves
    # the old words in the accessibility tree: measured with "or passkey"
    assert "font-size: 0" not in css and "font-size:0" not in css
