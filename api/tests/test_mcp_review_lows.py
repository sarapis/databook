"""MCP fixes from Alix's review of 2026-11-14, each executed rather than grepped:
M13 (rest) a call that failed answers "not available right now", never a fact
    (get_database_overview, get_web_estate_host, get_agency_budget, get_agency_projects);
L17 a caller's contract id stays ONE path segment of the keyed review POST;
L18 limit has a floor of 1, and "Found N" only when N is the whole match;
L19 no unverified-TLS retry; L21 a failed read is remembered briefly;
L20 file_answer survives a non-dict reply from the evidence POST;
L9  the OAuth stub escapes what it reflects and refuses a non-https redirect_uri."""
import asyncio
import os
import sys
import types

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import aiohttp  # noqa: E402
import yarl  # noqa: E402

import mcp_server as ms  # noqa: E402
import serve_mcp  # noqa: E402


def _fn(name):
    f = getattr(ms, name)
    return getattr(f, "fn", None) or getattr(f, "__wrapped__", None) or f


def _text(r):
    return r if isinstance(r, str) else ms._result_text(r)


async def _none(*a, **k):
    return None


# ── M13: an unreadable call is "not available", never a fact ──
def test_the_overview_never_prints_zero_records_when_the_counts_cannot_be_read(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(ms, "query", boom)
    monkeypatch.setattr(ms, "query_one", boom)
    monkeypatch.setattr(ms, "_ds_get", _none)
    out = _text(asyncio.run(_fn("get_database_overview")()))
    assert "0 records" not in out
    assert out.count("count not available right now") >= 7


def test_the_overview_prints_the_counts_it_read(monkeypatch):
    async def q(sql, *p):
        return [{"relname": "vendors", "c": 1234}]
    monkeypatch.setattr(ms, "query", q)
    monkeypatch.setattr(ms, "query_one", _none)
    monkeypatch.setattr(ms, "_ds_get", _none)
    out = _text(asyncio.run(_fn("get_database_overview")()))
    assert "**Registered vendors**: 1,234 records" in out
    assert "**Solicitation rows (every status, past and present; an EPIN can repeat)**: " \
           "count not available right now" in out
    assert "**Open or upcoming solicitations**: count not available right now" in out


def test_the_overview_counts_open_solicitations_by_the_one_definition(monkeypatch):
    """MCP audit 2026-12-02: "Active solicitations: 12,684" was every row of every status.
    The open count is solicitationscope's UPCOMING (get_open_solicitations' set)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_solicitationscope_real",
                                                  os.path.join(API, "modules", "solicitationscope.py"))
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    monkeypatch.setattr(ms, "solicitationscope", real)
    seen = []

    async def q(sql, *p):
        return [{"relname": "solicitations", "c": 12684}]

    async def q1(sql, *p):
        seen.append(sql)
        if "UPCOMING" in sql or "Released" in sql:
            return {"epins": 11107, "released": 96, "planned": 40}
        return None
    monkeypatch.setattr(ms, "query", q)
    monkeypatch.setattr(ms, "query_one", q1)
    monkeypatch.setattr(ms, "_ds_get", _none)
    out = _text(asyncio.run(_fn("get_database_overview")()))
    assert "Active solicitations" not in out
    assert "**Solicitation rows (every status, past and present; an EPIN can repeat)**: 12,684 records" in out
    assert "**Solicitations (one per EPIN)**: 11,107" in out
    assert ("**Open or upcoming solicitations**: 96 released with a due date ahead, and 40 planned and "
            "released in the last 90 days") in out
    assert any(ms.solicitationscope.UPCOMING_WHERE in s for s in seen)


def test_a_web_estate_host_is_not_called_absent_when_the_audit_cannot_be_read(monkeypatch):
    monkeypatch.setattr(ms, "_ds_get", _none)
    out = _text(asyncio.run(_fn("get_web_estate_host")(host="a866-dcwpbp.nyc.gov")))
    assert "not available right now" in out and "is not in the web-estate audit" not in out

    async def missing(path, **k):
        return {"available": True, "found": False}
    monkeypatch.setattr(ms, "_ds_get", missing)
    out = _text(asyncio.run(_fn("get_web_estate_host")(host="a866-dcwpbp.nyc.gov")))
    assert out == "'a866-dcwpbp.nyc.gov' is not in the web-estate audit."


def _budget(monkeypatch, readable_years):
    async def ds(path, **k):
        if path == "/oce/budget/summary":
            return {"by_year": [{"year": y} for y in range(2020, 2027)]}
        if path == "/oce/budget/agencies" and k.get("fiscal_year") in readable_years:
            return {"fiscal_year": k["fiscal_year"], "pages": 1,
                    "data": [{"agency": "DEPT X", "adopted": 10e6, "modified": 12e6, "committed": 9e6, "spent": 8e6}]}
        return None

    async def group(term, strings):
        return [{"org_id": None, "label": "Dept X", "spellings": ["DEPT X"]}]
    monkeypatch.setattr(ms, "_ds_get", ds)
    monkeypatch.setattr(ms, "_group_agency_strings", group)
    return _text(asyncio.run(_fn("get_agency_budget")(agency="Dept X", fiscal_year=2026)))


def test_an_unreadable_budget_year_is_not_available_never_absent(monkeypatch):
    out = _budget(monkeypatch, {2026})
    assert "not in Checkbook's budget" not in out
    assert out.count("not available right now (could not be read)") == 4  # FY2022-FY2025


def test_a_readable_budget_year_without_the_agency_is_still_said_absent(monkeypatch):
    out = _budget(monkeypatch, set(range(2020, 2027)) - {2024})
    assert "- FY2024: not available right now" in out
    assert "- FY2025: adopted" in out


def test_a_budget_page_that_fails_is_unavailable_never_a_short_sum(monkeypatch):
    async def ds(path, **k):
        if k.get("page") == 2:
            return None
        return {"fiscal_year": 2026, "pages": 2, "data": [{"agency": "A"}]}
    monkeypatch.setattr(ms, "_ds_get", ds)
    assert asyncio.run(ms._budget_agencies(2026)) is None


def _capital(monkeypatch, payloads):
    async def ds(path, **k):
        v = payloads.get(path)
        return v(k) if callable(v) else v

    async def group(term, strings):
        return [{"org_id": 170010841, "label": "Department of Transportation", "spellings": ["DOT"]}]
    monkeypatch.setattr(ms, "_ds_get", ds)
    monkeypatch.setattr(ms, "_group_agency_strings", group)
    return _text(asyncio.run(_fn("get_agency_projects")(agency="DOT")))


FILTERS = {"agencies": [{"value": "DOT", "label": "Department of Transportation", "n": 1130}]}


def test_an_unreadable_capital_list_is_not_available_never_no_match(monkeypatch):
    out = _capital(monkeypatch, {})
    assert out == ms._CAP_UNAVAILABLE and "No agency" not in out


@pytest.mark.parametrize("down", ["projects", "stats", "dropped"])
def test_an_unreadable_capital_read_never_prints_a_count(monkeypatch, down):
    def projects(k):
        if k.get("in_plan") == "true":
            return None if down == "projects" else {"total": 0, "rows": [{"wegov_org_id": "170010841"}]}
        return None if down == "dropped" else {"total": 345, "rows": []}
    out = _capital(monkeypatch, {
        "/get/capital/projects/filters": FILTERS,
        "/get/capital/projects": projects,
        "/get/capital/stats/org/170010841": None if down == "stats" else {"found": False}})
    assert out == ms._CAP_UNAVAILABLE


# ── L17: the contract id is one path segment ──
class _Resp:
    def __init__(self, status, body):
        self.status, self._body = status, body

    async def json(self, content_type=None):
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def _fake_session(urls, status=404, body=None, raise_on_get=None):
    class S:
        def __init__(self, *a, **k):
            urls.append(("session", k))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def post(self, url, json=None, headers=None, timeout=None):
            urls.append(url)
            return _Resp(status, body if body is not None else {"detail": "nope"})

        def get(self, url, headers=None, timeout=None):
            urls.append(url)
            if raise_on_get is not None:
                raise raise_on_get
            return _Resp(status, body)
    return S


@pytest.mark.parametrize("cid", ["../../provenance/mcp-answers", "CT1/../../x", "a?b#c"])
def test_a_contract_id_cannot_move_the_keyed_post_to_another_route(monkeypatch, cid):
    urls = []
    monkeypatch.setattr(ms.aiohttp, "ClientSession", _fake_session(urls))

    async def key_row():
        return {"person_id": 1, "id": 2}, None
    monkeypatch.setattr(ms, "_key_row", key_row)
    asyncio.run(_fn("get_review_questions")(contract_id=cid))
    posted = [u for u in urls if isinstance(u, str)]
    assert len(posted) == 1
    u = yarl.URL(posted[0])  # what aiohttp sends: yarl resolves ".." segments here
    assert u.raw_path.startswith("/contract-review/mcp/") and u.raw_path.endswith("/brief")
    assert u.raw_path.count("/") == 4 and not u.raw_query_string and not u.raw_fragment


def test_an_id_of_only_dots_posts_nothing(monkeypatch):
    urls = []
    monkeypatch.setattr(ms.aiohttp, "ClientSession", _fake_session(urls))
    assert ms._review_path("..", "brief") is None
    assert asyncio.run(ms._review_post(None, {}))[0] == 404 and urls == []


def test_an_ordinary_id_is_unchanged():
    assert ms._review_path(" CT1-002-20268802000 ", "evidence") == "/contract-review/mcp/CT1-002-20268802000/evidence"


# ── L18: a floor of 1, and "Found" only for the whole match ──
def _vendors(monkeypatch, n_rows, limit):
    seen = []

    async def q(sql, *p):
        seen.append(p)
        return [{"passport_supplier_id": f"S{i}", "name": f"V{i}", "certification_type": None,
                 "ethnicity": None, "business_category": None} for i in range(n_rows)]

    async def ids(names):
        return {}
    monkeypatch.setattr(ms, "query", q)
    monkeypatch.setattr(ms, "_vendor_name_ids", ids)
    return _text(asyncio.run(_fn("search_vendors")(query_text="acme", limit=limit))), seen


def test_limit_zero_asks_for_one_row_not_none(monkeypatch):
    _, seen = _vendors(monkeypatch, 1, 0)
    assert seen[0][-1] == 1


def test_found_n_only_when_fewer_than_the_limit_came_back(monkeypatch):
    out, _ = _vendors(monkeypatch, 3, 5)
    assert out.startswith("**Found 3 vendor(s) matching 'acme'")
    out, _ = _vendors(monkeypatch, 5, 5)
    assert out.startswith("**Showing 5 vendor(s) matching 'acme' (the first 5; more may match)")
    assert "Found 5" not in out


@pytest.mark.parametrize("tool,kw", [("get_organization_notices", {"org_id": 1}),
                                     ("get_title_positions", {"job_code": "10251"}),
                                     ("search_notices", {"query_text": "x"}),
                                     ("search_contracts", {"agency": ""}),
                                     ("search_solicitations", {}),
                                     ("get_open_solicitations", {})])
def test_every_unfloored_tool_now_asks_for_at_least_one_row(monkeypatch, tool, kw):
    limits = []

    async def q(sql, *p):
        if "LIMIT" in sql:
            limits.append(p)
        return []
    class Row(dict):
        def __missing__(self, k):
            return 1

    async def q1(sql, *p):
        return Row(code="10251", title="Title", cl_year=2025, people=3, positions=1, ps_publication="2026")
    async def no_names(*a, **k):
        return {}
    monkeypatch.setattr(ms, "titlenames", types.SimpleNamespace(full_names=no_names, pad=lambda c: c))
    monkeypatch.setattr(ms, "query", q)
    monkeypatch.setattr(ms, "query_one", q1)
    try:
        asyncio.run(_fn(tool)(limit=0, **kw))
    except Exception:  # noqa: BLE001 - a later stubbed read may fail; the LIMIT was already bound
        pass
    assert limits and all(1 in p and 0 not in p for p in limits), limits


# ── L19 + L21: TLS verified only; a failure is remembered briefly ──
def _cert_error():
    key = aiohttp.client_reqrep.ConnectionKey(*([None] * len(aiohttp.client_reqrep.ConnectionKey._fields)))
    return aiohttp.ClientConnectorCertificateError(key, Exception("self-signed"))


def test_a_certificate_error_is_never_retried_unverified(monkeypatch):
    ms._legislation_cache.clear()
    ms._legislation_misses.clear()
    urls = []
    monkeypatch.setattr(ms.aiohttp, "ClientSession", _fake_session(urls, raise_on_get=_cert_error()))
    assert asyncio.run(ms._fetch_json("https://example.test/a.json")) is None
    sessions = [k for x, k in (u for u in urls if isinstance(u, tuple))]
    assert len(sessions) == 1 and "connector" not in sessions[0]


@pytest.mark.parametrize("how", ["error", "404"])
def test_a_failed_read_is_not_fetched_again_within_two_minutes(monkeypatch, how):
    ms._legislation_cache.clear()
    ms._legislation_misses.clear()
    urls = []
    monkeypatch.setattr(ms.aiohttp, "ClientSession",
                        _fake_session(urls, status=404, raise_on_get=RuntimeError("403 rate limit") if how == "error" else None))
    url = "https://api.github.com/repos/jehiah/nyc_legislation/contents/events/1999"
    for _ in range(5):
        assert asyncio.run(ms._fetch_json(url)) is None
    assert sum(isinstance(u, str) for u in urls) == 1
    assert ms._legislation_misses.ttl <= 300


# ── L20: a non-dict evidence reply does not break the filed answer ──
@pytest.mark.parametrize("reply", [["unexpected"], "Bad gateway", None, {"evidence": [{"oops": 1}]}])
def test_file_answer_reports_the_filed_record_whatever_the_evidence_post_returns(monkeypatch, reply):
    monkeypatch.setenv(ms.MCP_RECORD_KEY_ENV, "rk")
    monkeypatch.setattr(ms, "_bearer_key", lambda: "dbk_x")

    async def q1(sql, *p):
        return {"id": 2, "person_id": 1}
    monkeypatch.setattr(ms, "query_one", q1)
    monkeypatch.setattr(ms, "session_evidence", lambda sid: {"texts": ["5 contracts"], "tools": ["t"], "dropped": 3})
    monkeypatch.setattr(ms, "grounding", types.SimpleNamespace(
        ground=lambda a, t: types.SimpleNamespace(answer=a, removed=[], checked=1)))
    urls = []
    monkeypatch.setattr(ms.aiohttp, "ClientSession", _fake_session(urls, status=200, body={"id": 7, "evidence": []}))

    async def review_post(path, body):
        return 200, reply
    monkeypatch.setattr(ms, "_review_post", review_post)
    out = _text(asyncio.run(_fn("file_answer")(question="q?", answer="5 contracts.",
                                               contract_id="CT1-1", question_id="q1")))
    assert out.startswith("Filed as answer #7")
    assert "Saved as evidence (id ?) for question q1 of CT1-1." in out
    assert "3 older tool result(s)" in out, "the session's evidence, not the reply, is read for `dropped`"


# ── L9: the OAuth stub ──
def _authorize(qs: bytes):
    out = {}
    body = []

    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]
        elif msg["type"] == "http.response.body":
            body.append(msg.get("body", b""))

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    scope = {"type": "http", "path": "/authorize", "method": "GET", "headers": [], "query_string": qs,
             "server": ("test", 80), "scheme": "http", "root_path": ""}
    asyncio.run(serve_mcp.combined_app(scope, receive, send))
    return out["status"], b"".join(body).decode()


def test_the_authorize_stub_escapes_state_and_redirect_uri():
    from urllib.parse import urlencode
    st, body = _authorize(urlencode({"redirect_uri": "https://claude.ai/api/mcp/auth_callback",
                                     "state": '"><script>alert(1)</script>'}).encode())
    assert st == 200 and "<script>" not in body and '">' not in body.split('content="', 1)[1].rsplit('">', 1)[0]
    assert "url=https://claude.ai/api/mcp/auth_callback?code=" in body
    assert "state=%22%3E%3Cscript%3Ealert%281%29%3C%2Fscript%3E" in body


@pytest.mark.parametrize("uri,ok", [("javascript:alert(1)", False), ("http://evil.example/cb", False),
                                    ("data:text/html,x", False), ('https://x.example/"><b>', False), ("", False),
                                    ("http://localhost:3334/callback", True), ("http://127.0.0.1:9/cb", True),
                                    ("https://claude.ai/api/mcp/auth_callback?x=1", True)])
def test_the_authorize_stub_accepts_only_https_or_loopback_http(uri, ok):
    from urllib.parse import urlencode
    st, body = _authorize(urlencode({"redirect_uri": uri, "state": "s"}).encode())
    assert (st == 200) is ok, (uri, st, body)
    if ok and "?x=1" in uri:
        assert "auth_callback?x=1&amp;code=" in body
