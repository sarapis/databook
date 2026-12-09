"""The sign-in pages' layout and Authentik settings render as intended
(2026-10-02 review, PR 3 of 3). Measures the rendered page, not the CSS text.
Needs the tenant settings applied first:
  COMPOSE="docker compose -f deploy/authentik/dev/docker-compose.yml --env-file deploy/authentik/dev/.env" \\
  AK_SERVICE=server DATABOOK_HOME=http://localhost:18580/ bash scripts/identity-tenant-settings.sh --apply"""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, flow_link, mail, sign_out, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

STAMP = int(time.time())
EMAIL = f"layout{STAMP}@databook.test"

DEEP = """(sel) => { const out = [];
  const walk = (root) => { root.querySelectorAll(sel).forEach(e => out.push(e));
    root.querySelectorAll('*').forEach(e => e.shadowRoot && walk(e.shadowRoot)); };
  walk(document); return out.map(e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return {w: r.width, x: r.x, display: cs.display, border: cs.borderTopWidth, filter: cs.filter,
            text: (e.innerText || '').trim(), src: e.src || '', href: e.href || ''}; }); }"""


def deep(page, sel):
    return page.evaluate(DEEP, sel)


with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    page = b.new_page(viewport={"width": 1280, "height": 900})
    gravatar = []
    page.on("request", lambda r: "gravatar" in r.url and gravatar.append(r.url))

    page.goto(APP + "/sign-in")
    page.get_by_label("Email").wait_for(timeout=20000)
    page.wait_for_timeout(1500)
    field = deep(page, "#ak-identifier-input")[0]
    sources = deep(page, "button.source-button")
    assert len(sources) == 3 and all(abs(s["w"] - field["w"]) < 2 for s in sources), (field, sources)
    assert any("/static/dist/custom/linkedin.svg" in i["src"] for i in deep(page, "img[part=source-icon]"))
    assert all(l["display"] == "none" for l in deep(page, "ak-locale-select"))
    assert all(f["filter"] == "none" for f in deep(page, "footer.pf-c-login__footer")), "the footer is still blurred"
    back = [a for a in deep(page, "ak-brand-links a") if a["text"] == "Back to Databook.nyc"]
    assert back and back[0]["href"].startswith(APP), deep(page, "ak-brand-links a")
    card = deep(page, "main.pf-c-login__main")[0]
    centre = page.evaluate("""() => { const r = document.querySelector('ak-brand-links ul').children;
        const a = r[0].getBoundingClientRect(), z = r[r.length - 1].getBoundingClientRect();
        return (Math.min(a.left, z.left) + Math.max(a.right, z.right)) / 2; }""")
    assert abs(centre - (card["x"] + card["w"] / 2)) < 4, ("footer links not centred under the card", centre, card)
    step("sign-in: 3 full-width provider buttons, LinkedIn's own icon, no language picker, a link back")

    page.get_by_text("Sign up.").click()
    page.get_by_label("Name").wait_for(timeout=20000)
    page.wait_for_timeout(1000)
    name = deep(page, "#field-name")[0]
    assert float(name["border"].rstrip("px")) >= 1, name
    box = deep(page, ".pf-c-check__input")[0]
    label = deep(page, ".pf-c-check__label")[0]
    assert label["x"] - (box["x"] + box["w"]) <= 16, (box, label)
    helper = [h for h in deep(page, ".pf-c-check > .pf-c-form__helper-text") if h["text"] == "Required."][0]
    assert abs(helper["x"] - label["x"]) < 2, ("'Required.' must sit under the sentence", helper, label)
    step("sign-up: fields boxed before focus; the terms box sits beside its sentence")

    sign_up(page, "Lee Layout", EMAIL)
    page.goto(APP + "/my/account")
    page.locator("form[action$='/sign-out'] button").last.click()
    page.wait_for_url(re.compile(r"localhost:18580/signed-out$"), timeout=30000)
    page.get_by_text("You're signed out", exact=True).wait_for(timeout=10000)
    step("sign-out ends on /signed-out, which says so")

    page.goto(APP + "/sign-in")
    page.get_by_label("Email").fill(EMAIL)
    page.keyboard.press("Enter")
    link, _ = flow_link(mail(EMAIL, "sign-in link"))
    page.goto(link)
    page.get_by_role("button", name="Continue").wait_for(timeout=20000)
    page.wait_for_timeout(1000)
    assert all(a["display"] == "none" for a in deep(page, ".pf-c-avatar")), deep(page, ".pf-c-avatar")
    page.get_by_role("button", name="Continue").click()
    page.wait_for_url(re.compile(r"localhost:18580/"), timeout=30000)
    step("link page: no avatar; signed back in")

    out = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "/var/www/artisan", "identity:grant", EMAIL, "admin"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    other = b.new_page(viewport={"width": 1280, "height": 900})
    other.on("request", lambda r: "gravatar" in r.url and gravatar.append(r.url))
    other.goto(APP + "/sign-in")
    other.get_by_label("Email").fill(EMAIL)
    other.keyboard.press("Enter")
    other.get_by_text(re.compile("can't sign in with an email link")).wait_for(timeout=20000)
    other.wait_for_timeout(1000)
    assert not other.get_by_text("Request has been denied.").is_visible()
    icons = deep(other, "ak-stage-access-denied")
    step("admin + email link: the denial says what to do; no 'Request has been denied.' heading")

    # Authentik's SERVER asks Gravatar about each address (a HEAD request with a
    # hash of the email, authentik/lib/avatars.py), so the browser seeing no
    # request is not enough: read the setting that turns it off.
    out = subprocess.run(COMPOSE + ["exec", "-T", "server", "ak", "shell", "-c",
                                    "from authentik.tenants.models import Tenant; "
                                    "print('AVATARS=' + Tenant.objects.get(schema_name='public').avatars)"],
                         capture_output=True, text=True)
    assert "AVATARS=none" in out.stdout, out.stdout[-300:]
    assert not gravatar, f"the browser fetched from Gravatar: {gravatar[:2]}"
    step("avatars=none (the server asks Gravatar nothing); the browser fetched nothing from it")
    b.close()
print("PASS")
