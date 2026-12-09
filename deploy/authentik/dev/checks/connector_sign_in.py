"""A project site's connector, signed in for real (PROJECT-SITES-PLAN decision 47): a person
signed in through Authentik approves an assistant on databook.nyc's /connect/authorize, and
the code the app obtains for THEIR session becomes a token that reads the site and answers
as them. scripts/site-connector-e2e/run.sh proves the protocol with the official MCP client
against a stand-in session; this proves the approval page and the real session.

The harness has no nginx, so the client calls the api on its own port (18581) and the
browser the app (18580). Run after invited_to_answer.py (it publishes the conformance site).

    COMPOSE_PROJECT_NAME=<the harness's> python3 deploy/authentik/dev/checks/connector_sign_in.py
"""
import base64
import hashlib
import json
import os
import re
import secrets
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import APP, SHOTS, sign_up, step  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

API = "http://localhost:18581"
CB = "http://127.0.0.1:9/callback"          # nothing listens: the code is read from the URL


def post(path, body=None, form=None, token=None):
    data = json.dumps(body).encode() if body is not None else urllib.parse.urlencode(form).encode()
    h = {"Content-Type": "application/json" if body is not None else "application/x-www-form-urlencoded"}
    if token:
        h["Authorization"] = "Bearer " + token
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, data=data, headers=h)) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


client = post("/oauth/register", {"client_name": "Harness Claude", "redirect_uris": [CB]})[1]
verifier = secrets.token_urlsafe(48)
challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
query = urllib.parse.urlencode({"response_type": "code", "client_id": client["client_id"], "redirect_uri": CB,
                                "state": "s1", "code_challenge": challenge, "code_challenge_method": "S256",
                                "resource": APP + "/sites/conformance/mcp", "scope": "site"})
step(f"registered a client ({client['client_id'][:10]}…)")

with sync_playwright() as p:
    b = p.chromium.launch(headless=True, channel="chrome")
    page = b.new_page()
    stamp = int(time.time())
    sign_up(page, "Cora Connector", f"connector{stamp}@databook.test")
    page.goto(APP + "/connect/authorize?" + query)
    page.get_by_role("heading", name="Connect Harness Claude to Conformance Project?").wait_for(timeout=20000)
    shot = os.path.join(SHOTS, "connector-approval.png")
    page.screenshot(path=shot, full_page=True)
    step(f"the approval page names the assistant and the project (screenshot {shot})")
    with page.expect_request(re.compile(r"^http://127\.0\.0\.1:9/callback")) as req:
        page.get_by_role("button", name="Allow").click()
    got = urllib.parse.parse_qs(urllib.parse.urlparse(req.value.url).query)
    assert got["state"] == ["s1"] and got.get("code"), req.value.url
    step("Allow sends the code back to the registered redirect, with the state")
    b.close()

status, tok = post("/oauth/token", form={"grant_type": "authorization_code", "code": got["code"][0],
                                         "client_id": client["client_id"], "redirect_uri": CB, "code_verifier": verifier})
assert status == 200 and tok["access_token"].startswith("dbs_"), (status, tok)
again = post("/oauth/token", form={"grant_type": "authorization_code", "code": got["code"][0],
                                   "client_id": client["client_id"], "redirect_uri": CB, "code_verifier": verifier})
assert again[0] == 400, again
step("the code becomes a token once, and only once")

rpc = lambda method, params=None: post("/sites/conformance/mcp", {"jsonrpc": "2.0", "id": 1, "method": method,
                                                                  "params": params or {}}, token=tok["access_token"])
status, r = rpc("tools/call", {"name": "about_this_site", "arguments": {}})
assert status == 200 and "Cora Connector" in r["result"]["content"][0]["text"], r
step("the connector acts as the person who approved it (about_this_site names Cora)")
status, r = rpc("tools/call", {"name": "post_answer", "arguments": {"number": 5, "answer": "Monthly is right."}})
assert status == 200 and not r["result"]["isError"], r
assert "as Cora Connector" in r["result"]["content"][0]["text"], r
with urllib.request.urlopen(APP + "/sites/conformance/questions") as resp:
    assert "Monthly is right." in resp.read().decode()
step("an answer posted through the connector shows on the site, credited to the person's account")
print("OK: connector sign-in")
