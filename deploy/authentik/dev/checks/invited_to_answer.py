"""Invited to ANSWER a project's questions, end to end in the harness (PROJECT-SITES-PLAN
decision 46, owner 2026-10-16: option A). An outsider with no account goes from the
email to a posted answer, and every step they take is counted.

  A. no account: the email names the project and the questions; its link opens the
     sign-up with the address prefilled; name and terms, Continue; no confirmation
     email; the first sign-in lands on the questions waiting on them; one answer
     posted and stored for that person.
  B. an account already: the email's link is a sign-in that returns to the same page,
     and a second send the same day sends nothing.

The project site is the conformance sample, published into the harness api's database,
with the addressee `reviewers` listing the invited addresses. Exits non-zero on any failure.

    COMPOSE_PROJECT_NAME=<the harness's> python3 deploy/authentik/dev/checks/invited_to_answer.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, COMPOSE, DEV, MAIL, mail, mail_count, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(DEV)))


def php(code):
    script = ('<?php require "/var/www/vendor/autoload.php"; $app = require "/var/www/bootstrap/app.php";'
              '$app->make(Illuminate\\Contracts\\Console\\Kernel::class)->bootstrap();' + code)
    subprocess.run(COMPOSE + ["exec", "-T", "app", "sh", "-c", "cat > /tmp/check.php"], input=script.encode(), check=True)
    return subprocess.run(COMPOSE + ["exec", "-T", "app", "php", "/tmp/check.php"], capture_output=True, check=True).stdout.decode()


def api_py(code):
    code = textwrap.dedent(code)
    return subprocess.run(COMPOSE + ["exec", "-T", "api", "python", "-c", code], capture_output=True, check=True).stdout.decode()


def publish_site(emails):
    """The conformance sample, live in the harness, with `reviewers` = these addresses."""
    out = os.path.join(tempfile.mkdtemp(), "version.json")
    subprocess.run(["node", os.path.join(REPO, "scripts/site-connector-e2e/build-site.mjs"), out], check=True)
    subprocess.run(COMPOSE + ["cp", out, "api:/tmp/version.json"], check=True)
    rows = ", ".join(f"('conformance', 'reviewers', '{e}')" for e in emails)
    api_py(f"""
import asyncio, json, sys
sys.path.insert(0, '/app'); sys.path.insert(0, '/app/modules')
from config import Config; Config.load(file='/app/env.yaml')
from routers import project_sites as psr
from modules import projectsites as ps
async def main():
    v = json.load(open('/tmp/version.json'))
    conn = await psr._conn()
    await ps.store_version(conn, 'conformance', v['git_commit'], v['manifest'], v['fragments'], v['sources'], True)
    await conn.execute("INSERT INTO project_site_content (project, config) VALUES ('conformance', '{{}}') ON CONFLICT DO NOTHING")
    if {bool(emails)!r}:
        await conn.execute("INSERT INTO project_site_addressee_person (project, addressee, email) VALUES {rows} ON CONFLICT DO NOTHING")
    await conn.close()
asyncio.run(main())
""")


def invite_to_answer(email):
    ctx = {"project": "conformance", "site": "Conformance Project", "addressee": "Reviewers", "waiting": 1,
           "questions": [{"number": 1, "text": "Is the scope right for a first version?",
                          "url": APP + "/sites/conformance/questions#q1"}]}
    out = php(f"echo json_encode(app(App\\Identity\\Invitations::class)->inviteToAnswer([{email!r}], "
              f"json_decode({json.dumps(json.dumps(ctx))}, true), ['id' => null, 'name' => 'Harness Editor', 'email' => 'editor@databook.test']));")
    return json.loads(out)


def links(message, pattern):
    full = json.load(urllib.request.urlopen(MAIL + "/message/" + message["ID"]))
    return full, [urllib.parse.unquote(l) if "%2F" in l else l for l in re.findall(pattern, full["Text"])]


def main():
    stamp = int(time.time())
    a = f"outsider-a{stamp}@un.test"
    bb = f"member-b{stamp}@un.test"
    publish_site([a, bb])
    step("the conformance site is live in the harness; `reviewers` lists the two addresses")

    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, channel="chrome")

        # ── A: no account ──────────────────────────────────────────────────────────
        r = invite_to_answer(a)
        assert r["sent"] == [a], r
        m = mail(a, "A question is waiting for you on Conformance Project", wait_s=30)
        full, found = links(m, r'https?://[^"\s<>]+/invite/[0-9a-f]{48}')
        assert "Q1 Is the scope right for a first version?" in full["Text"] and "Answer:" in full["Text"], full["Text"]
        step("A: the email names the project, the question and who asked")
        actions = []
        page = b.new_page()
        page.goto(found[0]); actions.append("open the link in the email")
        box = page.get_by_label("Email")
        box.wait_for(timeout=20000)
        assert box.input_value() == a, box.input_value()
        page.get_by_label("Name").fill("Una Outsider"); actions.append("type a name")
        page.get_by_label(re.compile("18 or older")).check(); actions.append("tick the terms")
        page.get_by_role("button", name="Continue").click(); actions.append("Continue")
        page.wait_for_url(re.compile(r"localhost:18580/sites/conformance/questions\?waiting=1"), timeout=45000)
        step(f"A: signed up and landed on the questions waiting on them: {page.url}")
        assert page.get_by_text("Check your Inbox").count() == 0
        html = page.content()
        assert "You (1)" in html and 'id="q1"' in html and 'id="q3"' not in html, "only the question waiting on them is listed"
        step("A: the page lists exactly the one question waiting on them ('You (1)')")
        page.locator("#q1 textarea[name=body]").fill(f"Yes, for a first version ({stamp})."); actions.append("type the answer")
        page.locator("#q1").get_by_role("button", name="Post answer").click(); actions.append("Post answer")
        page.wait_for_load_state()
        stored = api_py(f"""
    import asyncio, sys
    sys.path.insert(0, '/app'); sys.path.insert(0, '/app/modules')
    from config import Config; Config.load(file='/app/env.yaml')
    from routers import project_sites as psr
    async def main():
        conn = await psr._conn()
        print(await conn.fetchval("SELECT count(*) FROM project_site_comment WHERE project = 'conformance' AND target_id = 'what-scope' AND body = 'Yes, for a first version ({stamp}).'"))
        await conn.close()
    asyncio.run(main())
    """).strip()
        assert stored == "1", stored
        page.goto(APP + "/sites/conformance/questions")
        assert f"Yes, for a first version ({stamp})." in page.content()
        step("A: the answer is stored and shows on the site")
        time.sleep(5)
        assert mail_count(a) == 1, f"only the invitation reached {a}"
        step(f"A: one email in all (no confirmation). From the email to a posted answer: {len(actions)} actions — " + "; ".join(actions))
        page.close()

        # ── B: an account already ──────────────────────────────────────────────────
        php(f"DB::connection('accounts')->table('person')->insert(['email' => {bb!r}, 'display_name' => 'Ben Member', 'created_at' => now()]);")
        r = invite_to_answer(bb)
        assert r["notified"] == [bb] and r["sent"] == [], r
        m = mail(bb, "A question is waiting for you on Conformance Project", wait_s=30)
        full, found = links(m, r'https?://[^"\s<>]+/sign-in\?return=[^"\s<>]+')
        assert "Sign in to answer:" in full["Text"] and "/sites/conformance/questions?waiting=1" in urllib.parse.unquote(found[0]), found
        step("B: an existing account gets a sign-in link that returns to the questions waiting")
        again = invite_to_answer(bb)
        assert again["notified_recently"] == [bb] and again["notified"] == [], again
        time.sleep(3)
        assert mail_count(bb) == 1
        step("B: a second send the same day sends nothing")
        b.close()

    print("OK: invited to answer")


if __name__ == "__main__":
    main()
