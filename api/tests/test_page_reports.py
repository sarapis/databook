"""Reports of a problem with a page, and messages about a contract page: ONE private store
(owner, 2026-10-21 and 2026-10-30; docs/REPORT-A-PROBLEM-PLAN.md; api routers/page_reports.py,
modules/pagereports.py, reviewqueue.PageReportsQueue; app sub/report-problem, js/db-report.js,
PageReport, ContractShare, ReportsAdmin).

Pinned here, each a CLASS of mistake rather than one line:
  - EVERY public page carries "Report a problem": the one public layout includes it in both
    of its designs, every public view reaches that layout, and the Workspace does not;
  - a report goes to the reviewers of the project its PAGE belongs to, decided from the path;
  - a contract sender's EMAIL never leaves an admin: one reader of the table (the module and
    its router), no MCP tool, no public endpoint or view, no queue item, no log line naming
    it, the MCP role REVOKEd;
  - nothing anonymous is accepted without a verified Turnstile token, and nothing at all with
    no secret (fail closed); a refused sender's token is not spent;
  - the rate limits per network, per email, per person and site-wide hold, under the lock;
  - every public contract page carries the box (the one route that renders the page).
The end-to-end run against a real Postgres is in the PR.
"""
import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess

import pytest

import routers.page_reports as r

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
APP = os.path.join(ROOT, "app")
_spec = importlib.util.spec_from_file_location("_pagereports", os.path.join(API, "modules", "pagereports.py"))
pr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pr)

EMAIL = "tipster@example.org"
IP = "203.0.113.7"
MSG = "The vendor subcontracted the whole job to a second firm in 2024."


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# ── input ───────────────────────────────────────────────────────────────────

def test_a_good_message_is_kept_and_tidied():
    out = pr.clean("  " + MSG + "\x07\n", "  " + EMAIL + " ")
    assert out == {"message": MSG, "email": EMAIL}
    assert pr.clean("line one is long enough\nline two", EMAIL)["message"] == "line one is long enough\nline two"


@pytest.mark.parametrize("message,email,why", [
    ("too short", EMAIL, "at least 20"),
    ("x" * (pr.MAX_MESSAGE + 1), EMAIL, "under 4,000"),
    (MSG, "", "valid email"),
    (MSG, "not-an-address", "valid email"),
    (MSG, "a@b", "valid email"),
    (MSG, "a b@example.org", "valid email"),
    (MSG, "a@example.org\nBcc: x@y.org", "valid email"),
    (MSG, "x" * 250 + "@example.org", "valid email"),
])
def test_the_input_rules_refuse(message, email, why):
    with pytest.raises(pr.Invalid, match=why):
        pr.clean(message, email)


# ── the rate limits ─────────────────────────────────────────────────────────

def test_the_limits_are_the_documented_conservative_ones():
    assert pr.LIMITS == (("ip", 3600, 5), ("ip", 86400, 20), ("email", 3600, 3),
                         ("email", 86400, 10), ("site", 86400, 300))


@pytest.mark.parametrize("kind,window,cap", pr.LIMITS)
def test_each_limit_bites_at_its_cap_and_not_before(kind, window, cap):
    assert pr.over_limit({(kind, window): cap - 1}) is None
    assert pr.over_limit({(kind, window): cap}) == kind


def test_the_ip_and_email_are_hashed_never_stored_and_the_key_comes_from_the_secret():
    k1, k2 = pr.hash_key("secret-one"), pr.hash_key("secret-two")
    assert pr.ip_hash(k1, IP) != pr.ip_hash(k2, IP), "the hash depends on the server's secret"
    assert IP not in pr.ip_hash(k1, IP) and len(pr.ip_hash(k1, IP)) == 64
    assert pr.email_hash(k1, "A@Example.org ") == pr.email_hash(k1, "a@example.org"), "one address, one limit"
    ddl = "\n".join(pr.DDL)
    assert "ip_hash" in ddl and not re.search(r"\bip\s+TEXT", ddl) and "remote_addr" not in ddl


# ── the submission, against a fake database ─────────────────────────────────

class Conn:
    """A fake asyncpg connection: answers the count query with `counts` (the first
    call) and `counts2` (the re-count under the lock), records every statement."""

    def __init__(self, counts=None, counts2=None):
        self.rows = [counts or {}, counts2 if counts2 is not None else (counts or {})]
        self.sql = []
        self.closed = False

    async def fetchrow(self, sql, *a):
        self.sql.append((sql, a))
        return self.rows.pop(0) if self.rows else {}

    async def fetchval(self, sql, *a):
        self.sql.append((sql, a))
        return 41 if sql.startswith("INSERT") else None

    async def execute(self, sql, *a):
        self.sql.append((sql, a))

    def transaction(self):
        conn = self

        class T:
            async def __aenter__(self):
                conn.sql.append(("BEGIN", ()))

            async def __aexit__(self, *exc):
                conn.sql.append(("END", ()))
        return T()

    async def close(self):
        self.closed = True

    def inserted(self):
        return [a for s, a in self.sql if s.startswith("INSERT INTO page_report")]


@pytest.fixture
def wired(monkeypatch):
    """The router with the REAL module (conftest mocks the `modules` package), the
    machine key accepted, one contract on file, and Turnstile answering `verdict`."""
    monkeypatch.setattr(r, "pr", pr)
    monkeypatch.setenv("TURNSTILE_SECRET", "0x" + "s" * 30)
    state = {"verdict": True, "verified": [], "conn": Conn()}

    async def editor(request):
        return {"id": None, "email": "api-key", "scope": "full"}

    async def verify(token, ip):
        state["verified"].append((token, ip))
        return state["verdict"]

    async def conn():
        return state["conn"]

    async def contract_row(ref):
        return {"contract_id": "CT1-856-20238800377", "ctr_id": "5820807"} if ref == "5820807" else None

    monkeypatch.setattr(r, "require_editor", editor)
    monkeypatch.setattr(r, "verify_turnstile", verify)
    monkeypatch.setattr(r, "_conn", conn)
    import routers.oce as oce
    monkeypatch.setattr(oce, "_contract_row", contract_row)
    return state


def _send(ref="5820807", **kw):
    body = r.MessageIn(**{"message": MSG, "email": EMAIL, "ip": IP, "turnstile": "tok", **kw})
    resp = asyncio.run(r.submit(None, body, ref))
    return resp.status_code, json.loads(resp.body)


def test_a_verified_message_is_stored_with_hashes_and_the_reply_carries_nothing_back(wired):
    status, body = _send()
    assert status == 200 and body == {"ok": True}
    [row] = wired["conn"].inserted()
    ref, cid, msg, email, emh, iph, path, project, target = row
    assert (ref, cid, msg, email) == ("5820807", "CT1-856-20238800377", MSG, EMAIL)
    # Described the way every report is: its page, Ops (admins), the contract it is about.
    assert (path, project, target) == ("/procurement/contract/5820807", "ops", "CT1-856-20238800377")
    assert IP not in row and iph == pr.ip_hash(pr.hash_key("0x" + "s" * 30), IP)
    assert emh == pr.email_hash(pr.hash_key("0x" + "s" * 30), EMAIL)
    assert wired["verified"] == [("tok", IP)]
    assert wired["conn"].closed


def test_no_secret_refuses_everything_before_anything_else(wired, monkeypatch):
    monkeypatch.delenv("TURNSTILE_SECRET")
    status, body = _send()
    assert status == 503 and body["code"] == "not_configured"
    assert "temporarily unavailable" in body["detail"]
    assert wired["verified"] == [] and wired["conn"].sql == []


def test_no_token_and_a_failed_token_are_refused_and_nothing_is_stored(wired):
    status, body = _send(turnstile=None)
    assert status == 400 and body["code"] == "turnstile_required"
    wired["verdict"] = False
    status, body = _send(turnstile="forged")
    assert status == 403 and body["code"] == "turnstile_failed"
    assert wired["conn"].inserted() == []


@pytest.mark.parametrize("counts,kind", [
    ({"ip_hour": 5}, "ip"), ({"ip_day": 20}, "ip"),
    ({"email_hour": 3}, "email"), ({"email_day": 10}, "email"),
    ({"site_day": 300}, "site"),
])
def test_a_limited_sender_is_refused_without_spending_their_token(wired, counts, kind):
    wired["conn"] = Conn(counts)
    status, body = _send()
    assert status == 429 and body["code"] == "rate_limited"
    assert wired["verified"] == [], "the cheap refusal runs first: the token is not spent"
    assert wired["conn"].inserted() == []


def test_the_limit_is_counted_again_under_the_lock(wired):
    wired["conn"] = Conn({"ip_hour": 4}, {"ip_hour": 5})       # a second send landed meanwhile
    status, body = _send()
    assert status == 429 and wired["conn"].inserted() == []
    sqls = [s for s, _ in wired["conn"].sql]
    assert sqls.index("SELECT pg_advisory_xact_lock(hashtext('page_report'))") < len(sqls) - 1


def test_bad_input_and_an_unknown_contract_are_refused_before_the_token(wired):
    status, body = _send(message="short")
    assert status == 422 and body["code"] == "invalid"
    status, body = _send(email="nope")
    assert status == 422 and "valid email" in body["detail"]
    status, body = _send(ref="999999999")
    assert status == 404 and body["code"] == "no_contract"
    assert wired["verified"] == [] and wired["conn"].inserted() == []


def test_turnstile_fails_closed(monkeypatch):
    monkeypatch.setattr(r, "pr", pr)
    monkeypatch.setenv("TURNSTILE_SECRET", "0x" + "s" * 30)
    import httpx

    def client(answer=None, raises=None, status=200):
        class C:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *e):
                return False

            async def post(self, url, data=None):
                assert url == r.TURNSTILE_URL and data["secret"] and data["remoteip"] == IP
                if raises:
                    raise raises
                return httpx.Response(status, json=answer)
        return C

    for answer, raises, status, ok in [
        ({"success": True}, None, 200, True),
        ({"success": True, "action": "contract-share"}, None, 200, True),
        ({"success": True, "action": "ask"}, None, 200, False),        # another form's token
        ({"success": False}, None, 200, False),
        ({"success": "true"}, None, 200, False),
        ({}, None, 500, False),
        (None, httpx.ConnectTimeout("t"), 200, False),
    ]:
        monkeypatch.setattr(r.httpx, "AsyncClient", client(answer, raises, status))
        assert asyncio.run(r.verify_turnstile("tok", IP)) is ok, (answer, raises, status)


# ── private: the email reaches admins and nobody else ───────────────────────

def _sources():
    for top in ("api", "app", "agent", "scripts", "nginx", "project-site", "mcp"):
        base = os.path.join(ROOT, top)
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in ("node_modules", "vendor", "tests", "__pycache__", ".git", "storage")]
            for f in files:
                if f.endswith((".py", ".php", ".js", ".sh", ".conf", ".sql", ".ts", ".yml", ".yaml")):
                    yield os.path.join(dirpath, f)


def test_the_module_and_its_router_are_the_one_reader_of_the_table():
    """⚠ The CLASS: any other file naming the table (an MCP tool, a public endpoint, an
    export, a dashboard count) is a way for a sender's email to leave an admin. The
    Workspace queue reads it through the module's own SQL (pagereports.QUEUE_SQL…)."""
    allowed = {os.path.join(API, "modules", "pagereports.py"), os.path.join(API, "routers", "page_reports.py")}
    readers, legacy, scanned = set(), set(), 0
    for path in _sources():
        scanned += 1
        try:
            src = open(path, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        if re.search(r"\bpage_report\b", src):
            readers.add(path)
        if re.search(r"\bcontract_message\b", src):
            legacy.add(path)
    assert scanned > 500, f"only {scanned} files scanned: the walk is broken"
    assert readers == allowed, f"another file names the table: {sorted(readers - allowed)}"
    # The old name survives only in the migration that takes it over.
    assert legacy == {os.path.join(API, "modules", "pagereports.py")}, sorted(legacy)


def test_the_queue_never_selects_the_email_and_reads_only_through_the_module():
    q = re.sub(r"\(email IS NOT NULL\) AS has_email", "", pr.QUEUE_SQL)
    assert not re.search(r"\bemail\b", q), "the queue lists whether there is an address, never the address"
    for sql in (pr.DECIDED_SQL, pr.ROW_SQL, pr.DECIDE_SQL):
        assert not re.search(r"\bemail\b", sql), sql
    rq = _read("api", "modules", "reviewqueue.py")
    cls = rq[rq.index("class PageReportsQueue(Queue):"):rq.index("# ORG NAMES (owner, 2026-10-09)")]
    assert "pr.QUEUE_SQL" in cls and "DECIDED_SQL" in cls and "ROW_SQL" in cls and "DECIDE_SQL" in cls
    assert '"/admin/reports/{r[\'id\']}/reply-to"' in cls.replace("f\"", "\""), "a signed-out sender links an admin to the address"


def test_no_mcp_tool_reaches_it_and_the_mcp_role_loses_it():
    for name in ("mcp_server.py", "serve_mcp.py"):
        p = os.path.join(API, name)
        if os.path.exists(p):
            src = open(p, encoding="utf-8").read()
            for word in ("page_report", "page-reports", "pagereports", "contract_message", "contract-messages"):
                assert word not in src, (name, word)

    class C:
        def __init__(self, role=True, still=False):
            self.role, self.still, self.sql = role, still, []

        async def execute(self, sql, *a):
            self.sql.append(sql)

        async def fetchval(self, sql, *a):
            return (1 if self.role else None) if "pg_roles" in sql else self.still

    c = C()
    assert asyncio.run(pr.ensure(c)) is True
    assert 'REVOKE ALL ON page_report FROM "databook_mcp"' in c.sql
    assert "REVOKE ALL ON page_report FROM PUBLIC" in c.sql
    with pytest.raises(RuntimeError, match="can still read"):
        asyncio.run(pr.ensure(C(still=True)))
    assert asyncio.run(pr.ensure(C(role=False))) is False
    assert not any("GRANT" in s for s in pr.DDL)


def test_the_contract_box_table_is_taken_over_not_dropped():
    """The rename runs only while the old table exists and the new one does not; the old
    rows are described as contract reports; nothing is ever dropped."""
    ddl = "\n".join(pr.DDL)
    rename = pr.DDL[0]
    assert "to_regclass('public.contract_message') IS NOT NULL AND to_regclass('public.page_report') IS NULL" in rename
    assert "ALTER TABLE contract_message RENAME TO page_report" in rename
    assert "DROP TABLE" not in ddl.upper()
    assert "target_kind = 'contract'" in ddl and "WHERE page_path IS NULL AND contract_ref IS NOT NULL" in ddl
    # ⚠ The HMAC key's derivation predates the rename: a new string resets every window.
    assert pr.hash_key("x") == __import__("hashlib").sha256(b"databook contract-message v1|x").digest()


def _endpoints(src):
    """(method, path, body) for each @router endpoint in a router's source."""
    out = []
    for m in re.finditer(r'\n@router\.(get|post)\("([^"]+)"[^\n]*\n(.*?)(?=\n@router\.|\Z)', src, re.S):
        out.append((m.group(1), m.group(2), m.group(3)))
    return out


def test_only_the_restricted_admin_endpoint_reads_the_email_and_none_is_cached():
    src = _read("api", "routers", "page_reports.py")
    eps = _endpoints(src)
    assert [e[:2] for e in eps] == [("post", "/page-reports"), ("get", "/page-reports/mine"),
                                     ("post", "/contract-messages/{ref}"),
                                     ("get", "/restricted/page-reports/{rid}/reply-to")]
    readers = []
    for method, path, body in eps:
        assert not path.startswith("/oce"), "never under the edge-cached /oce/"
        assert body.count("JSONResponse(") == body.count("headers=NO_STORE"), path
        # A query that hands the email BACK: a SELECT of it, or an INSERT/UPDATE returning it.
        reads_email = bool(re.search(r"RETURNING[^\"']*\bemail\b|SELECT[^\"']*?\bemail\b[^\"']*?FROM", body))
        if reads_email:
            readers.append(path)
        if path.startswith("/restricted/"):
            assert "await _admin(request)" in body, f"{path} is not admin-gated"
        elif path.startswith("/page-reports"):
            assert '_, person = await gate(request, "person")' in body and "if person is None:" in body, path
        else:
            assert method == "post" and "await require_editor(request)" in body, path
            # Its only success answer is {"ok": True}: nothing the sender sent comes back.
            assert re.findall(r"JSONResponse\(\{[^}]*\}", body) == ['JSONResponse({"ok": True}'], path
    assert readers == ["/restricted/page-reports/{rid}/reply-to"], f"non-vacuity: the detector sees the read: {readers}"
    assert '"Cache-Control": "private, no-store"' in src
    assert "app.include_router(page_reports_router)" in _read("api", "main.py")


def test_no_log_line_names_the_email_or_the_message():
    for rel in (("api", "routers", "page_reports.py"), ("api", "modules", "pagereports.py"),
                ("app", "app", "Http", "Controllers", "ContractShare.php"),
                ("app", "app", "Http", "Controllers", "PageReport.php"),
                ("app", "app", "Http", "Controllers", "ReportsAdmin.php")):
        src = _read(*rel)
        calls = re.findall(r"(?:logger\.\w+|Log::\w+|error_log|print)\((.*?)\)\s*;?\s*$", src, re.M)
        for c in calls:
            c = re.sub(r"(['\"]).*?\1", "''", c)           # the format string is wording; its ARGUMENTS leak
            assert not re.search(r"email|message\b|rec\[|body\.(?:email|message)|\$m\b|\$person->", c, re.I), (rel, c)


def test_the_email_renders_only_in_the_admin_view():
    """⚠ The CLASS on the app side: the address reaches one view, behind the admin gate. A
    public view or controller that asked the restricted api would be a leak."""
    callers = set()
    for dirpath, dirs, files in os.walk(APP):
        dirs[:] = [d for d in dirs if d not in ("vendor", "node_modules", "storage", "tests")]
        for f in files:
            if f.endswith(".php"):
                p = os.path.join(dirpath, f)
                if "/restricted/" in open(p, encoding="utf-8", errors="ignore").read() and \
                        re.search(r"restricted/(page-reports|contract-messages)",
                                  open(p, encoding="utf-8", errors="ignore").read()):
                    callers.add(os.path.relpath(p, APP))
    assert callers == {"app/Http/Controllers/ReportsAdmin.php"}, callers
    views = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(APP, "resources", "views")) for f in fs]
    assert len(views) > 200
    renders = {os.path.relpath(v, APP) for v in views
               if re.search(r"\$report\['email'\]|\$m\['email'\]", open(v, encoding="utf-8").read())}
    assert renders == {"resources/views/admin/report-reply-to.blade.php"}, renders
    assert "view('admin.report-reply-to'" in _read("app", "app", "Http", "Controllers", "ReportsAdmin.php")
    share = _read("app", "resources", "views", "procurement", "partials", "share-info.blade.php")
    assert "email" in share and "old('email')" in share and "$m[" not in share
    panel = _read("app", "resources", "views", "sub", "report-problem.blade.php")
    assert 'type="email"' not in panel and "name=\"email\"" not in panel, "the public panel asks no address"


def test_the_admin_routes_are_admin_only_and_uncached():
    web = _read("app", "routes", "web.php")
    stmts = re.findall(r"^Route::\w+\('/admin/(?:reports|contract-messages)[^;]*;", web, re.M | re.S)
    assert len(stmts) == 2, stmts
    for st in stmts:
        assert "ReportsAdmin::class" in st and "->middleware('workspace:admin')" in st
    ctrl = _read("app", "app", "Http", "Controllers", "ReportsAdmin.php")
    assert ctrl.count("abort_unless(config('identity.enabled'), 404);") == 1
    assert "'Cache-Control' => 'private, no-store'" in ctrl
    assert "redirect()->route('review.queue', ['queue' => 'page-reports'], 301)" in ctrl


# ── every public contract page carries the box ─────────────────────────────

def test_every_public_contract_page_carries_the_box_and_posts_to_an_uncached_route():
    web = _read("app", "routes", "web.php")
    pages = re.findall(r"^Route::get\('(/[^']*contract/\{[^']+)'", web, re.M)
    assert pages == ["/procurement/contract/{id}"], f"a new public contract page needs the box: {pages}"
    view = _read("app", "resources", "views", "procurement", "contract_profile.blade.php")
    left = view[view.index('<div class="col-md-3 db-share-col">'):view.index("{{-- Main content --}}")]
    assert "@include('procurement.partials.share-info', ['shareRef' => $shareRef])" in left, "in the LEFT column"
    ctrl = _read("app", "app", "Http", "Controllers", "ProcurementController.php")
    assert "'shareRef' => (string) $id," in ctrl
    post = re.search(r"^Route::post\('/procurement/contract/\{id\}/share'[^;]*;", web, re.M | re.S).group(0)
    assert "ContractShare::class" in post and "middleware" not in post, "anyone may send, signed out"
    share = _read("app", "app", "Http", "Controllers", "ContractShare.php")
    assert "DatabookAPI::adminReq('/contract-messages/'" in share
    assert "'cf-turnstile-response'" in share and "$request->ip()" in share
    partial = _read("app", "resources", "views", "procurement", "partials", "share-info.blade.php")
    assert "@csrf" in partial and 'data-action="contract-share"' in partial and pr.ACTION == "contract-share"
    assert "route('identity.signin', ['return' => $shareBack])" in partial, "sign-in returns to this contract"
    assert "@if ($shareSiteKey !== '')" in partial, "no site key, no form"


def test_the_rail_holds_a_button_and_the_form_opens_in_a_modal():
    """Owner, 2026-10-22: the sidebar must not scroll, so the rail carries a small card whose
    button opens the form in a modal. The modal moves to <body> (the sticky rail is its own
    stacking context, under Bootstrap's backdrop), and a refused send reopens it, error and input."""
    partial = _read("app", "resources", "views", "procurement", "partials", "share-info.blade.php")
    card = partial[partial.index('<section id="share"'):partial.index("</section>")]
    assert 'data-bs-toggle="modal" data-bs-target="#shareModal"' in card
    assert "<form" not in card and "<textarea" not in card, "the form lives in the modal, not the rail"
    modal = partial[partial.index('<div class="modal fade" id="shareModal"'):]
    assert "<form method=\"post\"" in modal and "@csrf" in modal and "old('message')" in modal
    assert "document.body.appendChild(modal);" in partial
    assert "$shareReopen" in partial and "data-share-reopen" in modal and "bootstrap.Modal.getOrCreateInstance(modal).show()" in partial


def test_the_widget_is_light_wide_shown_only_when_needed_and_send_waits_for_its_token():
    """Owner, 2026-10-22: the compact box was ugly (dark, following the OS, on a light site).
    Light, as wide as the form, visible only when Cloudflare needs a click, rendered when the
    modal first opens (a hidden widget cannot measure its width); Send is disabled until the
    token arrives, and again when it expires or the widget errors."""
    partial = _read("app", "resources", "views", "procurement", "partials", "share-info.blade.php")
    widget = re.search(r'<div id="shareTurnstile" class="cf-turnstile[^>]*>', partial, re.S).group(0)
    for attr in ('data-theme="light"', 'data-size="flexible"', 'data-appearance="interaction-only"'):
        assert attr in widget, attr
    assert "compact" not in partial
    assert "api.js?render=explicit&onload=dbShareTurnstileLoaded" in partial
    assert "modal.addEventListener('shown.bs.modal', function () { render();" in partial
    assert "callback: ready, 'expired-callback': wait, 'error-callback': wait" in partial
    assert re.search(r'<button type="submit" id="shareSend"[^>]*\bdisabled>', partial)


def test_from_md_up_the_left_column_is_one_sticky_rail_with_the_contents():
    """Owner, 2026-10-22: the box must stick with the left-side menu. The column pins as one
    rail at the contents' own offset (the TOC inside it stops pinning on its own), and below
    md the column still dissolves so the box follows the main column on a phone."""
    css = _read("app", "public", "css", "databook-components.css")
    rail = css[css.index("@media (min-width: 768px) {\n  .db-share-col {"):]
    rail = rail[:rail.index("\n}\n")]
    toc = re.search(r"\.db-toc \{ position: sticky; top: ([^;]+);", css).group(1)
    assert "position: sticky; align-self: flex-start;" in rail and f"top: {toc};" in rail
    assert "overflow-y: auto;" in rail and "max-height: calc(100vh" in rail
    assert ".db-share-col > .db-toc { position: static; max-height: none; overflow: visible; }" in rail
    assert ".db-share-col { display: contents; }" in css and ".db-share-col > .db-share-box { order: 2; }" in css


# ── "Report a problem" on every public page ────────────────────────────────

def _blade(path):
    """A view's source with its Blade comments removed (a comment may mention <body>)."""
    return re.sub(r"\{\{--.*?--\}\}", "", _read(*path.split("/")), flags=re.S)


def test_every_public_page_gets_the_control_from_the_one_layout():
    """⚠ The CLASS: a page that renders outside the one public layout has no way to report a
    problem. The control is ONE include in that layout, in BOTH of its designs (the site
    shell and the classic page); project sites extend it; the Workspace does not carry it.
    Proven by deleting either include: this test fails."""
    views = os.path.join(APP, "resources", "views")
    layout = _blade("app/resources/views/layout.blade.php")
    shell = layout[layout.index("<x-db.site-shell"):layout.index("</x-db.site-shell>")]
    classic = layout[layout.index("@else\n<body>"):]
    assert "@include('sub.report-problem')" in shell, "the site shell's design lacks the control"
    assert "@include('sub.report-problem')" in classic[classic.index("</main>"):classic.index("<footer")], \
        "the classic design lacks it (after the content, before the footer)"
    assert layout.count("@include('sub.report-problem')") == 2
    assert _blade("app/resources/views/project-site/layout.blade.php").lstrip().startswith("@extends('layout')")
    assert "report-problem" not in _blade("app/resources/views/layouts/workspace.blade.php")
    # Only the two layouts (and emails) open a document: any other full page would go around them.
    docs, n = set(), 0
    for dp, _, fs in os.walk(views):
        for f in fs:
            if f.endswith(".blade.php"):
                n += 1
                rel = os.path.relpath(os.path.join(dp, f), views)
                src = re.sub(r"\{\{--.*?--\}\}", "", open(os.path.join(dp, f), encoding="utf-8").read(), flags=re.S)
                if re.search(r"<!doctype html|<body[\s>]", src, re.I):
                    docs.add(rel)
    assert n > 300, f"only {n} views: the walk is broken"
    # An email is its own document and never a page (emails/invitation, emails/contribution-notices).
    # The third: a page a person made (phase C, layouts/shared), under a strict CSP that the one
    # layout's inline scripts would break. It carries its own report link (shared/artifact,
    # $reportUrl) wherever it is shared.
    # And E2's embed (shared/embed), a shared page inside another site's frame: it links to the
    # full page, which carries the report form.
    assert {d for d in docs if not d.startswith("emails/")} == {"layout.blade.php", "layouts/workspace.blade.php",
                                                                 "layouts/shared.blade.php", "shared/embed.blade.php"}, docs
    # Every error page is a public page too ("page is broken" is a report).
    # Except the 404 inside /my (design review 2026-12-03, m20): a Workspace page, which carries no
    # control (above); errors/404 only picks between the two.
    for f in os.listdir(os.path.join(views, "errors")):
        src = _blade(f"app/resources/views/errors/{f}").lstrip()
        if f == "404.blade.php":
            assert src.startswith("@include(") and "'errors.404-site'" in src, f
        elif f == "404-workspace.blade.php":
            assert src.startswith("@extends('layouts.workspace')"), f
        else:
            assert src.startswith("@extends('layout')"), f


def test_the_panel_posts_to_a_signed_in_route_and_offers_sign_in_back_to_the_page():
    web = _read("app", "routes", "web.php")
    post = re.search(r"^Route::post\('/report-a-problem'[^;]*;", web, re.M).group(0)
    assert "PageReport::class, 'store'" in post and "->middleware('workspace:person')" in post
    # One page for everything a person sent (owner, 2026-10-30): the reports are a section of
    # My contributions, open to every signed-in person; the old address 301s there.
    mine = re.search(r"^Route::get\('/my/contributions'[^;]*;", web, re.M).group(0)
    assert "Contribute::class, 'mine'" in mine and "->middleware('workspace:person')" in mine
    old = re.search(r"^Route::get\('/my/reports'[^;]*;", web, re.M).group(0)
    assert "PageReport::class, 'mine'" in old and "middleware" not in old
    assert "redirect()->to(route('my.contributions') . '#reports', 301)" in _read("app", "app", "Http", "Controllers", "PageReport.php")
    assert "route('my.reports')" not in _read("app", "resources", "views", "sub", "report-problem.blade.php")
    panel = _read("app", "resources", "views", "sub", "report-problem.blade.php")
    assert "route('identity.signin', ['return' => $rpHere . '#report'])" in panel
    assert "data-post=\"{{ route('page-report.store') }}\"" in panel and "csrf_token()" in panel
    assert "@if ($rpOn)" in panel, "identity off: no control (nobody could send)"
    for key in pr.CATEGORIES:
        assert f"'{key}' =>" in panel, f"the panel lacks the category {key}"
    ctrl = _read("app", "app", "Http", "Controllers", "PageReport.php")
    assert "DatabookAPI::adminReq('/page-reports', 'post'" in ctrl
    assert "in_array($status, [409, 422, 429], true)" in ctrl, "the api's own words only for refusals it explains"


def test_the_picker_prefers_a_precise_item_never_targets_its_own_ui_and_swallows_the_pick():
    js = _read("app", "public", "js", "db-report.js")
    d = js[js.index("function describe(el)"):js.index("// ── the picker")]
    assert d.index("closest('[data-db-item]')") < d.index("closest('td, th')") < d.index(".db-stat"), \
        "a data-db-item wins over every fallback"
    assert "document.addEventListener('click', pickFrom, true);" in js, "capture phase: a picked link is not followed"
    assert "e.preventDefault();\n        e.stopPropagation();" in js
    assert "if (!picking || isUi(e.target)) return;" in js
    assert "e.key === 'Escape'" in js and "e.key === 'Enter'" in js, "keyboard: Esc cancels, Enter picks"
    assert "page_path: location.pathname + location.search" in js
    assert "'X-CSRF-TOKEN'" in js
    # The UI marks itself, so the picker can never pick it.
    panel = _read("app", "resources", "views", "sub", "report-problem.blade.php")
    assert panel.count("data-db-report-ui") == 3
    kinds = re.findall(r'data-db-item="([a-z-]+):[^"]*?\{\{', "".join(
            open(os.path.join(dp, f), encoding="utf-8").read()
            for dp, _, fs in os.walk(os.path.join(APP, "resources", "views")) for f in fs if f.endswith(".php")))
    assert len(kinds) >= 6 and {"title", "org", "figure", "contract"} <= set(kinds), kinds
    for kind in kinds:
        assert kind in pr.TARGET_KINDS, f"a view tags a kind the api refuses: {kind}"


def test_the_title_pages_and_explorer_carry_precise_items():
    head = _read("app", "resources", "views", "sub", "titleheader.blade.php")
    assert "data-db-item=\"title:{{ $titles[0]['Title Code'] }}\"" in head
    rows = _read("app", "resources", "views", "partials", "title-explorer-results.blade.php")
    assert "<tr data-db-item=\"title:{{ $r['title_code'] }}\"" in rows
    ov = _read("app", "resources", "views", "titleoverview.blade.php")
    # People, Pay band, Paid (the range actually paid, T7 2026-11-02), Eligible list, Open postings.
    assert ov.count("data-db-item=\"figure:title-{{ $s['title_code'] }}.") == 5
    assert "figure:title-{{ $s['title_code'] }}.paid" in ov
    assert 'data-db-item="org:{{ $org[\'id\'] }}"' in _read("app", "resources", "views", "sub", "orgheader.blade.php")


# ── which project's reviewers a report goes to ──────────────────────────────

PROJECTS = {"digital-services", "procurement-integrity", "civil-service-reform", "ops"}


@pytest.mark.parametrize("path,project", [
    ("/t/12702", "civil-service-reform"),
    ("/t/12702-civil-engineer/overview", "civil-service-reform"),
    ("/titles", "civil-service-reform"),
    ("/titles/compare", "civil-service-reform"),
    ("/jobs", "civil-service-reform"),
    ("/research/digital-reform/products", "digital-services"),
    ("/o/12-department-of-x/digital", "digital-services"),
    ("/o/12-department-of-x/digital/estate/a.nyc.gov", "digital-services"),
    ("/procurement/review-priority", "procurement-integrity"),
    ("/sites/civil-service-reform/q/time-to-list", "civil-service-reform"),
    ("/sites/digital-services", "digital-services"),
    ("/sites/databook-maintenance/evals", "ops"),        # a site that is no Workspace project
    ("/o/12-department-of-x/workforce", "ops"),
    ("/procurement/contract/5820807", "ops"),
    ("/", "ops"),
    ("/tools", "ops"),                                     # /t is a whole segment, not a prefix
    ("/titlesx", "ops"),
])
def test_a_report_goes_to_the_project_its_page_belongs_to(path, project):
    assert pr.project_for(path, PROJECTS) == project


def test_every_routing_rule_matches_a_real_route_and_names_a_real_project():
    """A rule for a prefix the app no longer serves routes nothing; a project the Workspace
    no longer has would route reports to nobody."""
    import json as _json
    web = _read("app", "routes", "web.php")
    routes = re.findall(r"^Route::(?:get|any)\('(/[^']*)'", web, re.M)
    projects = {p["slug"] for p in _json.loads(_read("api", "seed", "workspace_projects.json"))["projects"]}
    assert pr.DEFAULT_PROJECT in projects
    for pattern, project in pr.PAGE_PROJECTS:
        assert project in projects, project
        concrete = [re.sub(r"\{[^}]+\}", "x", r) for r in routes]
        assert any(pattern.match(c) for c in concrete), f"no route matches {pattern.pattern}"


def test_page_reports_is_a_by_project_moderation_queue_and_both_copies_agree():
    import json as _json
    a, b = _read("api", "seed", "workspace_projects.json"), _read("app", "resources", "data", "workspace_projects.json")
    assert a == b
    d = _json.loads(a)
    assert pr.QUEUE in d["by_project"] and pr.QUEUE in d["item_scoped"]


# ── a signed-in report's input ─────────────────────────────────────────────

def _report(**kw):
    return {"category": "wrong-figure", "message": "The series also includes 12704.", "page_path": "/t/12702",
            "target_kind": "title", "target_id": "12702", "target_text": "Title 12702 · Civil Engineer",
            "target_locator": "h1.db-profile-title", **kw}


def test_a_good_report_is_kept_and_tidied():
    out = pr.clean_report(_report(message="  The series also includes 12704.\x07 ",
                                  target_text="Title   12702\n· Civil Engineer"))
    assert out == {"message": "The series also includes 12704.", "category": "wrong-figure", "page_path": "/t/12702",
                   "target_kind": "title", "target_id": "12702", "target_text": "Title 12702 · Civil Engineer",
                   "target_locator": "h1.db-profile-title"}
    whole = pr.clean_report(_report(target_kind="page"))
    assert (whole["target_id"], whole["target_text"], whole["target_locator"]) == ("", "", "")


@pytest.mark.parametrize("kw,why", [
    ({"message": "wrong"}, "at least 10"),
    ({"message": "x" * (pr.MAX_MESSAGE + 1)}, "under 4,000"),
    ({"category": "rude"}, "what kind of note"),
    ({"target_kind": "sql"}, "could not be read"),
    ({"target_id": "1; DROP TABLE x"}, "could not be read"),
    ({"page_path": "https://evil.example/t/1"}, "could not be read"),
    ({"page_path": "//evil.example/t/1"}, "could not be read"),
    ({"page_path": "t/1"}, "could not be read"),
    ({"page_path": "/t/1\nSet-Cookie: x"}, "could not be read"),
    ({"page_path": "/t/1\\x"}, "could not be read"),
])
def test_the_report_rules_refuse(kw, why):
    with pytest.raises(pr.Invalid, match=f"(?i){why}"):
        pr.clean_report(_report(**kw))


def test_the_path_keeps_its_filters_and_drops_campaign_tags():
    assert pr.clean_path("/titles?agency=DOT&utm_source=x&UTM_campaign=y&min_agencies=2") == \
        "/titles?agency=DOT&min_agencies=2"
    assert pr.clean_path("/t/12702#explorer") == "/t/12702"
    assert len(pr.clean_path("/t/" + "a" * 2000 if False else "/t/" + "a" * 900)) <= pr.MAX_PATH


def test_the_person_limits_are_the_documented_ones_and_share_the_site_cap():
    assert pr.PERSON_LIMITS == (("person", 600, 5), ("person", 86400, 20), ("site", 86400, 300))
    assert pr.PERSON_LIMITS[-1] == pr.LIMITS[-1], "one site-wide cap over both doors"
    assert "FROM page_report" in pr.PERSON_COUNT_SQL and "FROM page_report" in pr.COUNT_SQL


# ── a signed-in report, against a fake database ────────────────────────────

class Person:
    id = 77
    actor = "person:77"


class RConn(Conn):
    def __init__(self, counts=None, manifest=None):
        super().__init__(counts)
        self.manifest = manifest

    async def fetchval(self, sql, *a):
        self.sql.append((sql, a))
        if "project_site_live" in sql:
            return self.manifest
        return 91 if sql.startswith("INSERT") else None


@pytest.fixture
def signed_in(monkeypatch):
    monkeypatch.setattr(r, "pr", pr)
    state = {"conn": RConn(), "person": Person()}

    async def gate(request, role, scope=None, project=None):
        assert role == "person"
        return {"id": None}, state["person"]

    async def conn():
        return state["conn"]

    monkeypatch.setattr(r, "gate", gate)
    monkeypatch.setattr(r, "_conn", conn)
    return state


def _post(payload):
    resp = asyncio.run(r.report(None, payload))
    return resp.status_code, json.loads(resp.body)


def test_a_report_is_stored_for_the_pages_project_and_says_where_it_went(signed_in):
    status, body = _post(_report())
    assert status == 200 and body == {"ok": True, "id": 91, "project": "civil-service-reform",
                                      "project_label": body["project_label"]} and body["project_label"]
    [row] = signed_in["conn"].inserted()
    assert row == (77, "/t/12702", "civil-service-reform", "wrong-figure", "title", "12702",
                   "Title 12702 · Civil Engineer", "h1.db-profile-title", "The series also includes 12704.", False)
    sqls = [s for s, _ in signed_in["conn"].sql]
    assert "SELECT pg_advisory_xact_lock(hashtext('page_report'))" in sqls
    assert signed_in["conn"].closed


def test_the_request_cannot_choose_the_project(signed_in):
    _post(_report(project="ops", page_path="/t/12702"))
    assert signed_in["conn"].inserted()[0][2] == "civil-service-reform"


@pytest.mark.parametrize("counts,code,status", [
    ({"same": 1}, "duplicate", 409),
    ({"person_10m": 5}, "rate_limited", 429),
    ({"person_day": 20}, "rate_limited", 429),
    ({"site_day": 300}, "rate_limited", 429),
])
def test_a_repeat_or_a_limited_person_is_refused_and_nothing_is_stored(signed_in, counts, code, status):
    signed_in["conn"] = RConn(counts)
    got, body = _post(_report())
    assert (got, body["code"]) == (status, code)
    assert signed_in["conn"].inserted() == []


def test_the_repeat_check_is_asked_about_the_picked_text_too(signed_in):
    _post(_report(target_kind="element", target_id="", target_text="Figure “101”"))
    [(sql, args)] = [(s, a) for s, a in signed_in["conn"].sql if s == pr.PERSON_COUNT_SQL]
    assert args == (77, "/t/12702", "element", "", "Figure “101”")


def test_two_different_fallback_picks_on_one_page_are_not_a_repeat():
    """The picker's fallback sends kind `element` with no id for every row, stat, chart and
    block; only the text tells them apart. Before 11-14 the check ignored it, so a second
    pick anywhere on a page was refused as "reported already today" (an agency user)."""
    duckdb = pytest.importorskip("duckdb")
    db = duckdb.connect()
    db.execute("""CREATE TABLE page_report (person_id INT, page_path TEXT, target_kind TEXT,
                  target_id TEXT, target_text TEXT, submitted_at TIMESTAMPTZ)""")
    db.execute("INSERT INTO page_report VALUES (77, '/titles', 'element', NULL, 'Row “CALL CENTER REP”', now())")
    sql = pr.PERSON_COUNT_SQL

    def same(kind, tid, text):
        return db.execute(sql, [77, "/titles", kind, tid, text]).fetchone()[3]

    assert same("element", "", "Figure “101”") == 0, "another part of the page is a new report"
    assert same("element", "", "Row “CALL CENTER REP”") == 1, "the same pick again is still a repeat"
    assert same("page", "", "") == 0


def test_a_report_on_a_private_site_is_for_its_members_only(signed_in):
    signed_in["conn"] = RConn(manifest=json.dumps({"project": {"read": "private"}}))
    _post(_report(page_path="/sites/civil-service-reform/q/x", target_kind="page"))
    assert signed_in["conn"].inserted()[0][-1] is True


def test_signed_out_and_bad_input_store_nothing(signed_in):
    signed_in["person"] = None
    with pytest.raises(Exception) as e:
        _post(_report())
    assert getattr(e.value, "status_code", None) == 401
    signed_in["person"] = Person()
    status, body = _post(_report(message="short"))
    assert status == 422 and body["code"] == "invalid" and signed_in["conn"].inserted() == []


# ── the Workspace queue ────────────────────────────────────────────────────

def _queue():
    spec = importlib.util.spec_from_file_location("_reviewqueue_pr", os.path.join(API, "modules", "reviewqueue.py"))
    rq = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rq)
    return rq


def test_the_queue_items_are_per_project_carry_no_email_and_a_fix_tells_the_reporter(monkeypatch):
    rq = _queue()
    q = rq.REGISTRY["page-reports"]
    import datetime as dt
    when = dt.datetime(2026, 10, 30, 14, 5, tzinfo=dt.timezone.utc)
    base = {"page_path": "/t/12702", "category": "missing", "target_locator": "", "members_only": False,
            "status": "pending", "submitted_at": when, "decided_at": None, "decided_by": None, "decision_note": ""}
    rows = [dict(base, id=5, project="civil-service-reform", target_kind="title", target_id="12702",
                 target_text="Title 12702", message="12704 is missing from the series.", person_id=77, has_email=False),
            dict(base, id=6, project="ops", page_path="/procurement/contract/5820807", target_kind="contract",
                 target_id="CT1-856-20238800377", target_text=None, message=MSG, person_id=None, has_email=True),
            dict(base, id=7, project="ops", page_path="/artifact", target_kind="artifact", target_id="artifact/Ab3dEf6hIj9kLm2n",
                 target_text="Sample table", message="Wrong.", person_id=77, has_email=False)]

    class QC:
        def __init__(self):
            self.sql = []

        async def execute(self, sql, *a):
            pass

        async def fetchval(self, sql, *a):
            return None

        async def fetch(self, sql, *a):
            self.sql.append(sql)
            return rows if sql == pr.QUEUE_SQL else []

        async def fetchrow(self, sql, *a):
            self.sql.append(sql)
            if sql == pr.DECIDE_SQL:
                return {"id": a[0], "person_id": 77, "page_path": "/t/12702", "target_kind": "title",
                        "target_id": "12702", "target_text": "Title 12702"}
            return {"project": "civil-service-reform", "person_id": 77, "members_only": False}

    async def names(conn, ids):
        return {77: "Pat"}

    monkeypatch.setattr(rq, "_person_names", names)
    monkeypatch.setitem(__import__("sys").modules, "pagereports", pr)
    c = QC()
    items = asyncio.run(q.fetch(c))
    assert [i.unit for i in items] == ["page-reports#civil-service-reform", "page-reports#ops", "page-reports#ops"]
    # Review 2026-11-22 U12: a report about a shared artifact opens its admin page.
    art = dict((e.label, e) for e in items[2].evidence)["About"]
    assert art.href == "/admin/shared-artifacts/Ab3dEf6hIj9kLm2n"
    flat = json.dumps([[(e.label, e.value, e.href) for e in i.evidence] for i in items])
    assert EMAIL not in flat and "email" not in pr.QUEUE_SQL.replace("(email IS NOT NULL) AS has_email", "")
    signed_out = dict((e.label, e) for e in items[1].evidence)["Reporter"]
    assert signed_out.href == "/admin/reports/6/reply-to"
    about = dict((e.label, e) for e in items[0].evidence)["About"]
    assert (about.value, about.href) == ("Title 12702", "/t/12702")
    assert asyncio.run(q.unit_of_id(c, "5")) == "page-reports#civil-service-reform"
    assert asyncio.run(q.submitted_by(c, "5")) == 77, "nobody decides their own report"
    eff = asyncio.run(q.on_decision(c, rq.Decision(item_id="5", verb=rq.ACCEPT, note="  Added   12704. ", actor="rev")))
    assert eff == {"status": "fixed", "report_id": 5, "notify": True, "person_id": 77, "page_path": "/t/12702",
                   "about": "Title 12702", "note": "Added 12704."}
    eff = asyncio.run(q.on_decision(c, rq.Decision(item_id="5", verb=rq.DISMISS, actor="rev")))
    assert eff["status"] == "spam" and eff["notify"] is False
    with pytest.raises(ValueError):
        asyncio.run(q.on_decision(c, rq.Decision(item_id="5", verb=rq.AMEND, value="x", actor="rev")))


def test_a_fixed_report_emails_the_reporter_from_the_app_never_the_api():
    review = _read("app", "app", "Http", "Controllers", "Review.php")
    assert "if ($queue === 'page-reports')\n\t\t\t\\App\\Http\\Controllers\\PageReport::notifyFixed($body['effect'] ?? null);" in review
    ctrl = _read("app", "app", "Http", "Controllers", "PageReport.php")
    assert "app(People::class)->find($effect['person_id'])" in ctrl and "Mail::to($person->email)" in ctrl
    assert "($effect['notify'] ?? false) !== true" in ctrl


# ── a second note starts empty (report 17, 2026-12-01) ─────────────────────

# A small stand-in for the page: just the elements js/db-report.js reaches, by selector.
_FAKE_PAGE = r"""
function El(tag) { this.tagName = tag || 'DIV'; this.hidden = false; this.value = ''; this.disabled = false;
  this.textContent = ''; this.style = {}; this.attrs = {}; this.on = {}; this.kids = {}; this.checked = false;
  var cl = {}; this.classList = {add: function (c) { cl[c] = 1; }, remove: function (c) { delete cl[c]; },
                                 contains: function (c) { return !!cl[c]; }}; }
El.prototype.addEventListener = function (t, f) { (this.on[t] = this.on[t] || []).push(f); };
El.prototype.removeEventListener = function () {};
El.prototype.fire = function (t, e) { e = e || {}; e.preventDefault = function () {}; e.stopPropagation = function () {};
  e.target = e.target || this; (this.on[t] || []).forEach(function (f) { f(e); }); };
El.prototype.querySelector = function (s) { return this.kids[s] || null; };
El.prototype.querySelectorAll = function () { return []; };
El.prototype.getAttribute = function (a) { return this.attrs[a] || null; };
El.prototype.setAttribute = function (a, v) { this.attrs[a] = v; };
El.prototype.hasAttribute = function (a) { return a in this.attrs; };
El.prototype.removeAttribute = function (a) { delete this.attrs[a]; };
El.prototype.focus = function () {}; El.prototype.closest = function () { return null; };
El.prototype.getBoundingClientRect = function () { return {left: 0, top: 0}; };
var panel = new El('ASIDE'), form = new El('FORM'), msg = new El('TEXTAREA'), pickbar = new El();
panel.hidden = true; panel.attrs['data-post'] = '/report-a-problem';
var done = new El(); done.hidden = true;
var first = new El('INPUT'); first.value = 'suggestion'; first.checked = true;
var token = new El('INPUT'); token.value = 't';
form.reset = function () {};   // a browser's reset keeps nothing the script must clear itself
form.kids = {'textarea': msg, 'input[name=category]:checked': first, 'input[name=_token]': token};
['[data-db-report-close]', '[data-db-report-head]', '[data-db-report-move]', '[data-db-report-target-text]',
 '[data-db-report-target-id]', '[data-db-report-clear]', '[data-db-report-point]', '[data-db-report-error]',
 '[data-db-report-send]', '[data-db-report-done-who]', '[data-db-report-done-about]', '[data-db-report-again]'
].forEach(function (s) { panel.kids[s] = new El(); });
panel.kids['[data-db-report-form]'] = form; panel.kids['[data-db-report-done]'] = done;
pickbar.kids['[data-db-report-cancel]'] = new El();
var opener = new El('BUTTON');
var doc = new El('#document'); doc.documentElement = new El('HTML');
doc.getElementById = function (id) { return {dbReportPanel: panel, dbReportPickbar: pickbar}[id] || null; };
doc.querySelectorAll = function (s) { return s === '[data-db-report-open]' ? [opener] : []; };
var win = new El('#window'); win.innerHeight = 800;
win.matchMedia = function () { return {matches: false}; };
globalThis.document = doc; globalThis.window = win; globalThis.location = {hash: '', pathname: '/', search: ''};
globalThis.fetch = function () { return Promise.resolve({ok: true, json: function () {
  return Promise.resolve({ok: true, project_label: 'Databook Ops'}); }}); };
"""


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_a_second_note_starts_empty_after_one_is_sent():
    """Report 17: after one note was sent, the box came back holding its text. The script left
    the text in the textarea, and the browser restored it into the next view of the page
    (Back, bfcache). RUNS js/db-report.js: send a note, close, reopen; the form must be empty
    and showing, not the "Sent" view. Proven against the old script (it fails both checks)."""
    js = _read("app", "public", "js", "db-report.js")
    script = _FAKE_PAGE + js + r"""
opener.fire('click');
msg.value = 'The first note, long enough to send';
form.fire('submit');
setTimeout(function () {
  var afterSend = {text: msg.value, sentShown: !done.hidden};
  panel.kids['[data-db-report-close]'].fire('click');
  opener.fire('click');
  console.log(JSON.stringify({afterSend: afterSend, text: msg.value, formShown: !form.hidden,
                              sentShown: !done.hidden, panelOpen: !panel.hidden}));
}, 20);
"""
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)
    assert out["afterSend"] == {"text": "", "sentShown": True}, \
        "a sent note's text stayed in the form, where the browser restores it"
    assert out == {**out, "text": "", "formShown": True, "sentShown": False, "panelOpen": True}, out


def test_the_form_opts_out_of_restoration_and_the_box_moves_by_its_top_bar():
    panel = _read("app", "resources", "views", "sub", "report-problem.blade.php")
    assert 'data-db-report-form novalidate autocomplete="off"' in panel
    assert re.search(r'<textarea id="dbReportMessage"[^>]*autocomplete="off"', panel)
    head = panel[panel.index('<div class="db-report-head" data-db-report-head>'):]
    head = head[:head.index("</div>")]
    assert "data-db-report-move" in head and "aria-label=" in head and "title=" in head, \
        "the keyboard's way to move it: a labelled grip in the top bar"
    js = _read("app", "public", "js", "db-report.js")
    assert "head.addEventListener('pointerdown'" in js and "grip.addEventListener('keydown'" in js
    assert "window.addEventListener('resize', keepOnScreen);" in js, "a moved box stays on screen"
    assert "x = Math.max(GAP, Math.min(x, vw - w - GAP));" in js and "y = Math.max(GAP, Math.min(y, vh - h - GAP));" in js
    assert "matchMedia('(max-width: 575.98px)')" in js, "never moved on a phone (the bottom sheet)"
    css = _read("app", "public", "css", "databook-components.css")
    phone = css[css.index("@media (max-width: 575.98px) {\n  .db-report-panel"):]
    assert ".db-report-move { display: none; }" in phone[:phone.index("\n}\n")]
