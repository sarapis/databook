"""The official MCP Python client (mcp, in the databook-mcp image) against the connector,
signing in by OAuth the way claude.ai does: 401 -> discovery -> registration -> PKCE
authorization -> token -> MCP calls -> refresh. Prints what each step returned and exits
non-zero on the first thing that is not as it should be."""
import asyncio
import os
import sys
from urllib.parse import parse_qs, urlparse

import httpx
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken

BASE = os.environ.get("E2E_BASE", "http://server:8000")
URL = f"{BASE}/sites/conformance/mcp"
CALLBACK = "http://localhost:33418/callback"
step = 0


def ok(cond, what):
    global step
    step += 1
    print(("PASS " if cond else "FAIL ") + f"{step:02d} {what}", flush=True)
    if not cond:
        sys.exit(1)


class Memory(TokenStorage):
    def __init__(self):
        self.tokens = self.client = None

    async def get_tokens(self): return self.tokens
    async def set_tokens(self, t: OAuthToken): self.tokens = t
    async def get_client_info(self): return self.client
    async def set_client_info(self, c: OAuthClientInformationFull): self.client = c


got = {}


async def redirect_handler(url: str):
    # The "browser": open the approval page, which answers with a redirect to our callback.
    async with httpx.AsyncClient() as c:
        r = await c.get(url, follow_redirects=False)
    got["code"] = parse_qs(urlparse(r.headers["location"]).query)


async def callback_handler():
    q = got["code"]
    return q["code"][0], q.get("state", [None])[0]


async def main():
    async with httpx.AsyncClient() as c:
        r = await c.post(URL, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        ok(r.status_code == 401 and "resource_metadata=" in r.headers.get("www-authenticate", ""),
           f"no token: 401 with the way to sign in ({r.headers.get('www-authenticate')})")
        r = await c.post(URL, headers={"Authorization": "Bearer dbs_made-up"}, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        ok(r.status_code == 401, "a made-up token: 401")
        bad = await c.post(f"{BASE}/oauth/register", json={"redirect_uris": ["http://evil.example/cb"]})
        ok(bad.status_code == 400 and bad.json()["error"] == "invalid_redirect_uri", "registering an http redirect off this machine is refused")

    store = Memory()
    auth = OAuthClientProvider(server_url=URL, client_metadata=OAuthClientMetadata(
        client_name="E2E client", redirect_uris=[CALLBACK], grant_types=["authorization_code", "refresh_token"],
        response_types=["code"], token_endpoint_auth_method="none", scope="site"),
        storage=store, redirect_handler=redirect_handler, callback_handler=callback_handler)

    async with streamablehttp_client(URL, auth=auth) as (read, write, _):
        async with ClientSession(read, write) as s:
            init = await s.initialize()
            ok(init.serverInfo.name == "databook-project-site", f"signed in and initialized ({init.protocolVersion})")
            ok(store.tokens and store.tokens.access_token.startswith("dbs_"), "the client holds a dbs_ access token")
            tools = {t.name: t for t in (await s.list_tools()).tools}
            ok(set(tools) == {"about_this_site", "read_document", "list_questions", "read_question", "post_answer"},
               f"five tools: {sorted(tools)}")
            ok(tools["post_answer"].annotations.readOnlyHint is False and tools["read_question"].annotations.readOnlyHint,
               "post_answer is marked as a write, the rest read-only")
            text = lambda r: r.content[0].text
            about = text(await s.call_tool("about_this_site", {}))
            ok("Conformance Project" in about and "Ana Answerer" in about, "about_this_site names the site and the person")
            qs = text(await s.call_tool("list_questions", {"open_only": False}))
            ok("Q1" in qs and "waiting on Reviewers" in qs, "list_questions shows who a question waits on")
            ok("MEMBERS-ONLY-SENTINEL" not in qs and "Q4" not in qs, "a non-member never sees the members-only question")
            doc = text(await s.call_tool("read_document", {"slug": "guide"}))
            ok("# " in doc and "MEMBERS-ONLY-SENTINEL" not in doc, "read_document gives markdown, members-only text removed")
            r = await s.call_tool("read_question", {"number": 4})
            ok(r.isError and "no question 4" in text(r), "a members-only question cannot be read by number either")
            mine = text(await s.call_tool("list_questions", {"waiting_on_me": True}))
            ok(mine.startswith("Q1 ") and "Waiting on you: 1" in about, "Q1 is waiting on the person (they are a Reviewer)")
            r = await s.call_tool("post_answer", {"number": 1, "answer": "E2E: yes, the scope is right."})
            ok(not r.isError and "Posted your answer to Q1" in text(r), text(r))
            mine = text(await s.call_tool("list_questions", {"waiting_on_me": True}))
            ok(mine == "No questions match.", "once answered, it no longer waits on them")
            q1 = text(await s.call_tool("read_question", {"number": 1}))
            ok("E2E: yes, the scope is right." in q1, "the answer reads back on the question")
            r = await s.call_tool("post_answer", {"number": 4, "answer": "should not land"})
            ok(r.isError, "answering a members-only question is refused")

    # Refresh: a new access token for the same connection, and the old refresh token is spent.
    old = store.tokens
    async with httpx.AsyncClient() as c:
        r = await c.post(f"{BASE}/oauth/token", data={"grant_type": "refresh_token", "refresh_token": old.refresh_token,
                                                      "client_id": store.client.client_id})
        ok(r.status_code == 200 and r.json()["access_token"] != old.access_token, "refresh gives a new access token")
        new = r.json()
        again = await c.post(f"{BASE}/oauth/token", data={"grant_type": "refresh_token", "refresh_token": old.refresh_token,
                                                          "client_id": store.client.client_id})
        ok(again.status_code == 400 and again.json()["error"] == "invalid_grant", "the old refresh token is spent")
        r = await c.post(URL, headers={"Authorization": "Bearer " + old.access_token}, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        ok(r.status_code == 401, "the old access token stopped working")
        r = await c.post(URL.replace("conformance", "other"), headers={"Authorization": "Bearer " + new["access_token"]},
                         json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        ok(r.status_code == 401, f"the token does not open another live project ({r.status_code})")
        await c.post(f"{BASE}/oauth/revoke", data={"token": new["refresh_token"]})
        r = await c.post(URL, headers={"Authorization": "Bearer " + new["access_token"]}, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        ok(r.status_code == 401, "revoking ends the connection")
    print(f"ALL {step} CHECKS PASSED")


asyncio.run(main())
