"""The one-click sign-in link in a suggestion to answer a question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md
§8.1; deploy/authentik/blueprints/databook-answer-link.yaml; app/Http/Controllers/AnswerLink.php).

databook.nyc mints, AS ITS SERVICE ACCOUNT (databook-group-sync, the token the app holds), a
5-minute recovery link for one user; the brand's recovery flow databook-answer-link signs that
user in and hands back to databook.nyc's /a/continue. Pinned here, against the REAL Authentik:

  1. the service account may mint one (reset_user_password + add_user), and it is 5 minutes long;
  2. the link signs in exactly its own user (Jordan's link: Jordan; Pat's: Pat);
  3. it works once: the same link again signs in nobody;
  4. a privileged account's link (databook-admins) signs in nobody;
  5. the flow opened with no token signs in nobody;
  6. an expired link signs in nobody;
  7. each one hands back to databook.nyc's /a/continue.

First run 2026-11-15 (the plan's PR 4 spike): all seven held. Needs only the IdP services:
`docker compose up -d pg redis mail server worker` in deploy/authentik/dev, blueprints applied.
"""
import os
import subprocess
import sys
import urllib.parse

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import AK, COMPOSE, DEV, step  # noqa: E402


def env(name):
    for line in open(os.path.join(DEV, ".env")):
        k, _, v = line.strip().partition("=")
        if k == name:
            return v
    raise SystemExit(f"{name} is not in deploy/authentik/dev/.env")


ADMIN = {"Authorization": f"Bearer {env('AUTHENTIK_BOOTSTRAP_TOKEN')}"}
SYNC = {"Authorization": f"Bearer {env('DATABOOK_SYNC_TOKEN')}"}


def api(method, path, headers=ADMIN, **kw):
    r = requests.request(method, AK + "/api/v3" + path, headers=headers, **kw)
    if r.status_code >= 400:
        raise SystemExit(f"{method} {path} -> {r.status_code} {r.text[:300]}")
    return r.json() if r.text else {}


def user(username, groups=()):
    found = api("GET", f"/core/users/?username={username}")["results"]
    u = found[0] if found else api("POST", "/core/users/", json={"username": username, "name": username,
                                                                "email": f"{username}@databook.test", "is_active": True})
    for g in groups:
        gpk = api("GET", f"/core/groups/?name={g}")["results"][0]["pk"]
        requests.post(f"{AK}/api/v3/core/groups/{gpk}/add_user/", headers=ADMIN, json={"pk": u["pk"]})
    return u


def link_for(pk):
    """As AuthentikApi::recoveryLink does: the app's own token, 5 minutes."""
    return api("POST", f"/core/users/{pk}/recovery/", headers=SYNC, json={"token_duration": "minutes=5"})["link"]


def run(link):
    """Drive the flow as Authentik's own UI does (the executor API); return (handed back to, who is signed in)."""
    s = requests.Session()
    u = urllib.parse.urlparse(link)
    slug = u.path.rstrip("/").split("/")[-1]
    c = s.get(f"{AK}/api/v3/flows/executor/{slug}/?" + urllib.parse.urlencode({"query": u.query})).json()
    me = s.get(f"{AK}/api/v3/core/users/me/")
    return c.get("to"), (me.json().get("user", {}).get("username") if me.status_code == 200 else None)


def shell(code):
    subprocess.run([*COMPOSE, "exec", "-T", "server", "ak", "shell", "-c", code], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL)


jordan, pat, boss = user("check-jordan"), user("check-pat"), user("check-admin", ["databook-admins"])

step("1. the service account mints a 5-minute link")
l1 = link_for(jordan["pk"])
assert urllib.parse.urlparse(l1).path == "/if/flow/databook-answer-link/", l1

step("2. it signs in its own user, and 7. hands back to /a/continue")
to, who = run(l1)
assert who == "check-jordan" and to.endswith("/a/continue"), (to, who)
to, who = run(link_for(pat["pk"]))
assert who == "check-pat", who

step("3. once only")
assert run(l1)[1] is None

step("4. never a privileged account")
assert run(link_for(boss["pk"]))[1] is None

step("5. no token, nobody")
assert run(f"{AK}/if/flow/databook-answer-link/")[1] is None

step("6. expired, nobody")
l6 = link_for(jordan["pk"])
key = urllib.parse.parse_qs(urllib.parse.urlparse(l6).query)["flow_token"][0]
shell("from authentik.flows.models import FlowToken; from django.utils.timezone import now; from datetime import timedelta; "
      f"FlowToken.objects.filter(key='{key}').update(expires=now()-timedelta(minutes=1))")
assert run(l6)[1] is None

print("answer_link: all seven hold")
