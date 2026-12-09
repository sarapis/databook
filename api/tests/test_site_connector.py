"""A project site's connector for AI assistants (PROJECT-SITES-PLAN decision 47;
modules/siteconnect.py, modules/sitemcp.py, routers/site_connector.py).

Pins: the OAuth rules a client cannot get around (redirects, PKCE S256, public clients,
one project per token); the MCP protocol answers as the spec says; the tools see only
the viewer's manifest; and the token is read by the connector endpoint and nothing else.
The whole flow against a database and the official MCP client: scripts/site-connector-e2e.py.
"""
import asyncio
import base64
import hashlib
import importlib.util
import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod                     # a dataclass looks its module up while it is built
    spec.loader.exec_module(mod)
    return mod


sx = _load("siteconnect_t", "api/modules/siteconnect.py")
mcp = _load("sitemcp_t", "api/modules/sitemcp.py")
ROUTER = open(os.path.join(ROOT, "api/routers/site_connector.py")).read()


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


# --- OAuth rules ------------------------------------------------------------------

@pytest.mark.parametrize("uri, ok", [
    ("https://claude.ai/api/mcp/auth_callback", True),
    ("http://127.0.0.1:33418/callback", True),
    ("http://localhost:6274/oauth/callback", True),
    ("http://evil.example/callback", False),            # plain http off this machine
    ("https://claude.ai/cb#frag", False),
    ("https://user:pw@claude.ai/cb", False),
    ("javascript:alert(1)", False),
    ("claude://callback", False),
])
def test_only_https_or_loopback_redirects_are_registered(uri, ok):
    assert sx.redirect_uri_ok(uri) is ok


def test_registration_refuses_a_confidential_client_and_a_bad_redirect():
    with pytest.raises(sx.OAuthError, match="public clients"):
        sx.clean_registration({"redirect_uris": ["https://a.example/cb"], "token_endpoint_auth_method": "client_secret_post"})
    with pytest.raises(sx.OAuthError) as e:
        sx.clean_registration({"redirect_uris": ["http://evil.example/cb"]})
    assert e.value.code == "invalid_redirect_uri"
    with pytest.raises(sx.OAuthError):
        sx.clean_registration({"redirect_uris": []})
    c = sx.clean_registration({"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"], "client_name": "  Claude  "})
    assert c == {"client_name": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]}


def test_pkce_is_s256_and_checked():
    verifier = "x" * 64
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert sx.pkce_ok(verifier, challenge)
    assert not sx.pkce_ok("y" * 64, challenge)
    assert not sx.pkce_ok(verifier, verifier), "plain is not accepted"
    assert not sx.pkce_ok("short", challenge)
    assert not sx.pkce_ok(None, challenge)


def test_the_resource_names_one_project_on_this_site_only(monkeypatch):
    monkeypatch.setenv("SITE_PUBLIC_BASE", "https://databook.nyc")
    assert sx.project_of_resource("https://databook.nyc/sites/undata/mcp") == "undata"
    assert sx.project_of_resource("https://databook.nyc/sites/undata/mcp/") == "undata"
    assert sx.project_of_resource("https://evil.example/sites/undata/mcp") is None
    assert sx.project_of_resource("https://databook.nyc/sites/../admin/mcp") is None
    assert sx.resource_url("undata") == "https://databook.nyc/sites/undata/mcp"


def test_the_metadata_points_at_the_site_and_requires_pkce(monkeypatch):
    monkeypatch.setenv("SITE_PUBLIC_BASE", "https://databook.nyc")
    asm = sx.authorization_server_metadata()
    assert asm["issuer"] == "https://databook.nyc"
    assert asm["authorization_endpoint"] == "https://databook.nyc/connect/authorize"
    assert asm["code_challenge_methods_supported"] == ["S256"]
    assert asm["token_endpoint_auth_methods_supported"] == ["none"]
    prm = sx.protected_resource_metadata("undata")
    assert prm["resource"] == "https://databook.nyc/sites/undata/mcp"
    assert prm["authorization_servers"] == ["https://databook.nyc"]
    assert 'resource_metadata="https://databook.nyc/.well-known/oauth-protected-resource/sites/undata/mcp"' \
        in sx.www_authenticate("undata")


def test_tokens_are_prefixed_random_and_only_hashes_are_stored():
    a, b = sx.new_token(sx.ACCESS_PREFIX), sx.new_token(sx.ACCESS_PREFIX)
    assert a != b and a.startswith("dbs_") and len(a) > 40
    assert re.fullmatch(r"[0-9a-f]{64}", sx.hashed(a))
    # Every token column holds a hash, never the token.
    assert re.search(r"access_hash\s+char\(64\)", sx.DDL) and re.search(r"refresh_hash\s+char\(64\)", sx.DDL)
    assert "code_hash" in sx.DDL and not re.search(r"\baccess_token\b|\brefresh_token\s+text", sx.DDL)


def test_a_bearer_is_matched_on_its_project_and_freshness():
    sql = re.search(r"async def bearer.*?(?=\nasync def )", open(os.path.join(ROOT, "api/modules/siteconnect.py")).read(), re.S).group(0)
    for clause in ("project = $2", "revoked_at IS NULL", "access_expires_at > now()"):
        assert clause in sql


def test_a_refresh_token_rotates_and_a_code_is_spent_once():
    src = open(os.path.join(ROOT, "api/modules/siteconnect.py")).read()
    assert "SET used_at = now() WHERE code_hash = $1 AND used_at IS NULL" in src
    refresh = re.search(r"async def refresh.*?(?=\nasync def )", src, re.S).group(0)
    assert "refresh_hash = $5" in refresh and "WHERE refresh_hash = $1" in refresh


# --- the protocol -------------------------------------------------------------------

async def _echo(args):
    return "echo " + json.dumps(args, sort_keys=True)


async def _refuse(_args):
    raise mcp.ToolError("nope")


TOOLS = [mcp.Tool("echo", "Echo", {"type": "object"}, _echo),
         mcp.Tool("refuse", "Refuse", {"type": "object"}, _refuse, read_only=False)]


def rpc(body):
    return run(mcp.handle_body(body, TOOLS, "Use about_this_site."))


def test_initialize_answers_a_version_it_speaks_and_says_it_has_tools():
    status, r = rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t"}}})
    assert status == 200 and r["result"]["protocolVersion"] == "2025-03-26"
    assert r["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert r["result"]["instructions"] == "Use about_this_site."
    _, r = rpc({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert r["result"]["protocolVersion"] == mcp.PROTOCOL_VERSIONS[0]


def test_a_notification_gets_202_and_no_body():
    assert rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}) == (202, None)


def test_tools_are_listed_with_their_hints_and_called():
    _, r = rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    listed = {t["name"]: t for t in r["result"]["tools"]}
    assert listed["echo"]["annotations"]["readOnlyHint"] is True
    assert listed["refuse"]["annotations"]["readOnlyHint"] is False
    _, r = rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "echo", "arguments": {"a": 1}}})
    assert r["result"] == {"content": [{"type": "text", "text": 'echo {"a": 1}'}], "isError": False}


def test_a_tools_refusal_is_a_result_the_model_reads_not_a_protocol_error():
    _, r = rpc({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "refuse"}})
    assert r["result"]["isError"] is True and r["result"]["content"][0]["text"] == "nope"


def test_unknown_methods_and_tools_and_bad_requests_are_errors():
    assert rpc({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})[1]["error"]["code"] == mcp.METHOD_NOT_FOUND
    assert rpc({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "x"}})[1]["error"]["code"] == mcp.INVALID_PARAMS
    assert rpc({"id": 8, "method": "ping"})[1]["error"]["code"] == mcp.INVALID_REQUEST
    status, r = rpc([{"jsonrpc": "2.0", "id": 9, "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/x"}])
    assert status == 200 and r == [{"jsonrpc": "2.0", "id": 9, "result": {}}]


# --- the router ---------------------------------------------------------------------

def test_the_token_is_read_by_the_connector_endpoint_and_nothing_else():
    # Only `mcp` turns a bearer into a person; no other module of the api reads the table.
    assert ROUTER.count("sx.bearer(") == 1
    m = re.search(r"\nasync def mcp\(.*", ROUTER, re.S).group(0)
    assert "sx.bearer(conn, token, project)" in m
    api = os.path.join(ROOT, "api")
    readers = []
    for d, _, files in os.walk(api):
        if "/tests" in d:
            continue
        for f in files:
            if f.endswith(".py") and "site_connector_grant" in open(os.path.join(d, f)).read():
                readers.append(os.path.relpath(os.path.join(d, f), api))
    # rename_site_project.py moves a renamed project's grants (`UPDATE … SET project`); it
    # counts them and reads no token (docs/ONE-MENU-PLAN.md §5).
    # modules/sitecontent.py only names it in PRIVATE_TABLES, the list it REVOKEs from the open MCP's
    # role (re-review 2026-11-23 S2): it reads no row.
    assert sorted(readers) == ["modules/siteconnect.py", "modules/sitecontent.py", "rename_site_project.py"]
    sc_src = open(os.path.join(api, "modules/sitecontent.py")).read()
    assert sc_src.count("site_connector_grant") == 1 and "PRIVATE_TABLES" in sc_src.split("site_connector_grant")[0][-2000:]
    assert "SELECT count(*) FROM {t} WHERE project = $1" in open(os.path.join(api, "rename_site_project.py")).read()
    assert "site_connector" not in open(os.path.join(api, "modules/useridentity.py")).read()


def test_a_missing_or_bad_token_is_401_with_the_way_to_sign_in():
    m = re.search(r"\nasync def mcp\(.*", ROUTER, re.S).group(0)
    assert m.count("return _unauthorized(project") == 3
    assert '"WWW-Authenticate": sx.www_authenticate(project)' in ROUTER


def test_the_tools_read_the_viewers_manifest_never_the_stored_one():
    m = re.search(r"\nasync def mcp\(.*", ROUTER, re.S).group(0)
    assert "tools = await person_tools(project, person)" in m, "the connector and the chat build tools ONE way"
    pt = re.search(r"\nasync def person_tools\(.*?(?=\n# What a project CHAT)", ROUTER, re.S).group(0)
    assert "view = ps.for_viewer(project, manifest, {}, member=access[\"member\"], manager=access[\"manager\"])" in pt
    tools = re.search(r"\ndef tools_for\(.*?(?=\nasync def person_tools)", ROUTER, re.S).group(0)
    assert 'm = view["manifest"]' in tools and "manifest" not in tools.replace('view["manifest"]', "").replace("m.get", "")
    assert "ps.strip_members_markdown(text)" in tools


def test_an_answer_goes_through_the_pages_own_submit():
    tools = re.search(r"\ndef tools_for\(.*?(?=\nasync def person_tools)", ROUTER, re.S).group(0)
    assert 'sc.submit(conn, person.id, project, m, version_id, "question"' in tools


def test_approving_needs_the_signed_in_person_and_a_live_site():
    approve = re.search(r"\nasync def approve\(.*?(?=\n@router)", ROUTER, re.S).group(0)
    assert "person = await _person(request)" in approve and "await psr._live(project, ps.project_access(person, project)[\"member\"])" in approve


def test_the_consent_page_names_where_allow_sends_the_code_and_calls_the_name_unverified():
    """Any client registers itself and names itself (open RFC 7591 registration), so
    "Claude" proves nothing; the page shows the registered redirect's host, the one thing
    the person can check. The rendered check is SiteConnectTest's (PHP)."""
    ctl = open(os.path.join(ROOT, "app/app/Http/Controllers/SiteConnect.php")).read()
    show = ctl[ctl.index("public function show("):ctl.index("public function decide(")]
    assert "'destination' => self::destination($p['redirect_uri'])" in show
    assert "parse_url($uri, PHP_URL_HOST)" in ctl
    view = open(os.path.join(ROOT, "app/resources/views/connect/authorize.blade.php")).read()
    assert "Allowing sends the connection to <strong>{{ $destination['host'] }}</strong>" in view
    assert "is the name the assistant gave itself; Databook has not checked it" in view
    assert "{!!" not in view, "the host and name are escaped"


# ── site tasks on the connector (docs/SITE-TASKS-PLAN.md PR 3) ────────────────

def _task_tools(member, manager):
    import routers.site_tasks as sts
    from types import SimpleNamespace
    s = {"project": "p", "person": SimpleNamespace(id=5, email=None), "access": {"member": member, "manager": manager},
         "manifest": {}, "view": {}}
    return sts.connector_tools(s, "https://databook.test")


def test_the_task_tools_are_listed_by_role_and_writes_only_on_a_managers_token():
    assert [t.name for t in _task_tools(False, False)] == ["list_tasks", "read_task"]
    assert [t.name for t in _task_tools(True, False)] == ["list_tasks", "read_task"]
    tools = {t.name: t for t in _task_tools(True, True)}
    assert list(tools) == ["list_tasks", "read_task", "create_task", "update_task"]
    assert tools["list_tasks"].read_only and tools["read_task"].read_only
    assert not tools["create_task"].read_only and not tools["update_task"].read_only
    # The template's v1.13.4 loop, told rather than done.
    for name in ("list_tasks", "create_task", "update_task"):
        d = tools[name].description
        assert "In Progress" in d and "session link" in d and "`pr` link" in d and "Done (or Dropped) with a note" in d
    assert tools["update_task"].input_schema["required"] == ["number", "base_updated_at"]


def test_task_tools_ride_only_on_a_site_with_tasks_and_go_through_the_one_rule():
    pt = ROUTER[ROUTER.index("async def person_tools"):ROUTER.index("# The project sites' PUBLIC assistant")]
    assert "if st.enabled(manifest):" in pt and "sts.connector_tools(await sts.site_for(project, person, access, manifest)" in pt
    src = open(os.path.join(ROOT, "api/routers/site_tasks.py")).read()
    tools = src[src.index("def connector_tools"):]
    assert "await _visible_tasks(conn, s)" in tools, "list_tasks reads through readable()"
    assert tools.count("await _readable_task(conn, s, n)") == 2, "read_task and update_task check the task is readable"
    assert "st.create, project" in tools and "st.update, project" in tools, "the one write path (it re-checks the manager)"
    assert 'if s["access"]["manager"]:' in tools
    # Not offered to a project CHAT: it reads, never writes, and tasks are not in its list.
    assert 'CHAT_TOOLS = ("about_this_site", "read_document", "list_questions", "read_question")' in ROUTER


# --- review 2026-11-14 L12 / L14 ----------------------------------------------------

def test_a_non_ascii_challenge_is_refused_never_a_type_error():
    assert not sx.pkce_ok("x" * 64, "é" * 43)


class _TxConn:
    """A connection that keeps what a transaction did only if it commits, as Postgres does:
    the code row's `used_at` is the one state that matters here."""
    def __init__(self, challenge):
        self.used = False
        self.pending = None
        self.grants = 0
        self.challenge = challenge

    def transaction(self):
        conn = self

        class T:
            async def __aenter__(self):
                conn.pending = {"used": conn.used}
                return self

            async def __aexit__(self, et, *a):
                if et is not None:                       # rolled back
                    conn.used = conn.pending["used"]
                conn.pending = None
                return False
        return T()

    async def fetchrow(self, sql, *a):
        assert sql.startswith("UPDATE site_connector_code SET used_at = now()")
        if self.used:
            return None
        self.used = True
        return {"client_id": "dbc_1", "person_id": 5, "project": "p", "redirect_uri": "https://claude.ai/cb",
                "code_challenge": self.challenge, "fresh": True}

    async def execute(self, sql, *a):
        assert sql.startswith("INSERT INTO site_connector_grant")
        self.grants += 1


def _challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


@pytest.mark.parametrize("bad", [
    {"client_id": "dbc_other"}, {"redirect_uri": "https://claude.ai/other"}, {"verifier": "y" * 64},
])
def test_a_refused_exchange_still_spends_the_code(bad):
    verifier = "x" * 64
    conn = _TxConn(_challenge(verifier))
    args = {"client_id": "dbc_1", "redirect_uri": "https://claude.ai/cb", "verifier": verifier, **bad}
    with pytest.raises(sx.OAuthError):
        run(sx.exchange_code(conn, "code", args["client_id"], args["redirect_uri"], args["verifier"]))
    assert conn.used, "the spend must survive the refusal (it rolled back inside one transaction)"
    with pytest.raises(sx.OAuthError) as e:                                    # the right values, replayed
        run(sx.exchange_code(conn, "code", "dbc_1", "https://claude.ai/cb", verifier))
    assert "unknown, used or expired" in str(e.value) and conn.grants == 0


def test_a_good_exchange_issues_one_connection():
    verifier = "x" * 64
    conn = _TxConn(_challenge(verifier))
    out = run(sx.exchange_code(conn, "code", "dbc_1", "https://claude.ai/cb", verifier))
    assert out["access_token"].startswith("dbs_") and conn.grants == 1 and conn.used


def test_issuing_a_code_forgets_expired_ones_only():
    src = open(os.path.join(ROOT, "api/modules/siteconnect.py")).read()
    issue = src[src.index("async def issue_code"):src.index("def _tokens")]
    assert 'DELETE FROM site_connector_code WHERE expires_at < now()"' in issue


def test_the_publish_script_dry_run_touches_nothing():
    """CLAUDE.md: dry runs touch nothing. It ran the site tables' DDL before looking at
    --publish (review 2026-11-14 L12)."""
    import types
    pub = _load("site_content_publish_t", "api/site_content_publish.py")
    did = []

    class C:
        async def execute(self, sql, *a):
            did.append(sql)

        async def fetchval(self, sql, *a):
            return True
    ensured = []

    async def ensure(conn):
        ensured.append(conn)
    pub.sitebuild = types.SimpleNamespace(ps=types.SimpleNamespace(DDL="CREATE TABLE x ()"),
                                          sc=types.SimpleNamespace(ensure_tables=ensure))
    assert run(pub.prepare(C(), publish=False)) is True
    assert did == [] and ensured == [], "a dry run ran DDL"
    assert run(pub.prepare(C(), publish=True)) is True
    assert did == ["CREATE TABLE x ()"] and len(ensured) == 1
