"""The api's real project-site and connector routers, alone, for the end-to-end check
(run.sh). Two stand-ins, and only two:
  - the signed-in person: `gate` returns PERSON when the request carries X-E2E-Person
    (in production the app sends the person's verified token);
  - /connect/authorize: the APP's approval page, here a route that approves at once as
    PERSON by calling the api's own /oauth/codes, then redirects as the app does.
Everything else (registration, PKCE, codes, tokens, refresh, the connector, the tools,
the answer written to project_site_comment) is the code under test.
"""
import os
import sys
from urllib.parse import urlencode

sys.path.insert(0, "/app")
sys.path.insert(0, "/app/modules")
from config import Config  # noqa: E402

Config.load(data={"db": {}, "fastapi": {"key": "e2e-machine-key"}})

import httpx  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import RedirectResponse  # noqa: E402

from modules import useridentity  # noqa: E402
from routers import project_sites, site_connector  # noqa: E402

PERSON = useridentity.Person(id=7, email="ana@un.test", name="Ana Answerer", grants=[])


async def fake_gate(request, role, scope=None, project=None):
    return None, (PERSON if request.headers.get("X-E2E-Person") else None)


async def person_by_id(pid):
    return PERSON if pid == PERSON.id else None


site_connector.gate = fake_gate
project_sites.gate = fake_gate
useridentity.person_by_id = person_by_id
app = FastAPI()
app.include_router(project_sites.router)
app.include_router(site_connector.router)


@app.get("/connect/authorize")
async def authorize(request: Request):
    q = dict(request.query_params)
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000") as c:
        r = await c.post("/oauth/codes", headers={"X-E2E-Person": "1"}, json={
            "client_id": q["client_id"], "redirect_uri": q["redirect_uri"], "resource": q.get("resource", ""),
            "code_challenge": q.get("code_challenge", ""), "code_challenge_method": q.get("code_challenge_method", "")})
    r.raise_for_status()
    return RedirectResponse(q["redirect_uri"] + "?" + urlencode({"code": r.json()["code"], "state": q.get("state", "")}))
