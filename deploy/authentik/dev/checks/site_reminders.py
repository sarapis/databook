"""Reminders, end to end in the harness (PROJECT-SITES-PLAN decision 48): the app's
`sites:remind` asks the REAL api who is due, emails them through the real mail path
(Mailpit here), and the email's stop link stops them.

Four fresh addresses under the conformance site's `reviewers` addressee:
  member  has an account                 -> "Still waiting for you…", a sign-in link
  invitee invited to answer, not joined  -> the invitation again, with a fresh link
  cold    listed, no account, no invite  -> nothing (never a cold email)
  stopper has an account, then clicks the email's stop link -> nothing after that
A second run at once sends none of them anything (same questions, within the week).
Run after invited_to_answer.py (it publishes the conformance site). Exits non-zero on failure.

    COMPOSE_PROJECT_NAME=<the harness's> python3 deploy/authentik/dev/checks/site_reminders.py
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import COMPOSE, MAIL, mail, mail_count, step  # noqa: E402
from invited_to_answer import api_py, invite_to_answer, php, publish_site  # noqa: E402


def remind(*args):
    r = subprocess.run(COMPOSE + ["exec", "-T", "-u", "www-data", "app", "php", "../artisan", "sites:remind", *args],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout + r.stderr).strip()


def list_people(emails):
    rows = ", ".join(f"('conformance', 'reviewers', '{e}')" for e in emails)
    api_py(f"""
import asyncio, sys
sys.path.insert(0, '/app'); sys.path.insert(0, '/app/modules')
from config import Config; Config.load(file='/app/env.yaml')
from routers import project_sites as psr
async def main():
    conn = await psr._conn()
    await conn.execute("INSERT INTO project_site_addressee_person (project, addressee, email) VALUES {rows} ON CONFLICT DO NOTHING")
    await conn.close()
asyncio.run(main())
""")


publish_site([])                         # the conformance site, live (idempotent)
stamp = int(time.time())
member, invitee, cold, stopper = (f"{k}{stamp}@un.test" for k in ("rem-member", "rem-invitee", "rem-cold", "rem-stopper"))
for e, name in ((member, "Mae Member"), (stopper, "Stu Stopper")):
    php(f"DB::connection('accounts')->table('person')->insert(['email' => {e!r}, 'display_name' => {name!r}, 'created_at' => now()]);")
assert invite_to_answer(invitee)["sent"] == [invitee]
mail(invitee, "waiting for you on Conformance Project", wait_s=30)
list_people([member, invitee, cold, stopper])
step("four addresses listed under `reviewers`: two accounts, one invited, one neither")

rc, out = remind("--dry-run")
assert rc == 0, out
due = set(re.findall(r"due: (\S+) on conformance", out))
assert {member, invitee, stopper} <= due and cold not in due, out
step("the dry run names the account holders and the invitee, never the cold address")

# The stopper stops first, from a stop link exactly like the email's.
link = php(f"echo App\\Custom\\SiteReminders::stopUrl('conformance', {stopper!r});").strip()
link = link.replace("http://localhost", "http://localhost:18580") if "18580" not in link else link
req = urllib.request.Request(link, method="POST", data=b"")
with urllib.request.urlopen(req) as r:
    assert r.status == 200 and "Emails stopped" in r.read().decode()
step("the stop link, posted as a mail client's one-click unsubscribe does, stops the stopper")

rc, out = remind()
assert rc == 0, out
m = mail(member, "Still waiting for you on Conformance Project", wait_s=30)
full = json.load(urllib.request.urlopen(MAIL + "/message/" + m["ID"]))
assert "still waiting on Reviewers" in full["Text"] and "/sign-in?return=" in full["Text"], full["Text"]
assert "Stop emails about Conformance Project" in full["Text"]
step("the member: 'Still waiting for you…', a sign-in link to the questions, a stop link")
again = mail(invitee, "Still waiting for you on Conformance Project", wait_s=30)
body = json.load(urllib.request.urlopen(MAIL + "/message/" + again["ID"]))["Text"]
assert re.search(r"/invite/[0-9a-f]{48}", body), body
step("the invitee: their invitation again, with a fresh /invite/ link")
time.sleep(5)
assert mail_count(cold) == 0 and mail_count(stopper) == 0, (mail_count(cold), mail_count(stopper))
step("the cold address and the stopper got nothing")

before = (mail_count(member), mail_count(invitee))
rc, out = remind()
assert rc == 0, out
time.sleep(5)
assert (mail_count(member), mail_count(invitee)) == before, "a second run at once sends them nothing"
step(f"a second run at once sends them nothing ({out.splitlines()[-1]})")
print("OK: site reminders")
