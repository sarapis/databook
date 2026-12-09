"""The vendor HQ review queue (/admin/vendor-hq, owner 2026-10-02).

A person with the `vendor-review` grant decides where a Digital Services vendor
is headquartered, and the decision is live on the public map. These pin the
precedence (review > hand edit > research > PASSPort, `undetermined` falls
through), the queue's flagging rule, what a reviewer may save, that every route
needs the machine credential and lives off the edge-cached /oce/ prefix, and that
every decision is appended to the log in the same transaction.
"""
import os
import re
import sys

import pytest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'modules'))

from routers import org_admin, vendor_hq_review as vr  # noqa: E402
import vendorhq  # noqa: E402

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
EDITOR = {"id": 1, "email": "devin", "scope": "full"}


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# ── the precedence ──────────────────────────────────────────────────────────

KEY, NAME = "1871820", "TYLERTECHNOLOGIESINC"
REVIEW = {KEY: {"decision": "custom", "company_city": "Plano", "company_state": "Texas",
                "company_country": "United States", "parent_country": "United States"}}
CURATED = {KEY: {"company_city": "Boston", "company_state": "Massachusetts",
                 "company_country": "United States", "parent_country": "United States"}}
RESEARCHED = {KEY: {"company_city": "Austin", "company_state": "Texas",
                    "company_country": "United States", "parent_country": "Canada"}}
PASSPORT = {NAME: {"city": "Yarmouth", "state": "Maine", "country": "UNITED STATES"}}


def _src(reviews, curated, researched, passport):
    return vendorhq.resolve(KEY, NAME, reviews, curated, researched, passport)


def test_a_review_decision_wins_then_the_csv_then_research_then_passport():
    r = _src(REVIEW, CURATED, RESEARCHED, PASSPORT)
    assert (r["source"], r["city"]) == ("reviewed", "Plano")
    r = _src({}, CURATED, RESEARCHED, PASSPORT)
    assert (r["source"], r["city"]) == ("curated", "Boston")
    r = _src({}, {}, RESEARCHED, PASSPORT)
    assert (r["source"], r["city"], r["parent_country"]) == ("researched", "Austin", "Canada")
    r = _src({}, {}, {}, PASSPORT)
    assert (r["source"], r["city"], r["state"], r["country"]) == \
        ("passport", "Yarmouth", "Maine", "United States")
    assert _src({}, {}, {}, {})["source"] == "unknown"


def test_undetermined_keeps_todays_best_guess():
    und = {KEY: {"decision": "undetermined", "company_city": None, "company_country": None}}
    assert _src(und, CURATED, RESEARCHED, PASSPORT)["source"] == "curated"
    assert _src(und, {}, RESEARCHED, PASSPORT)["source"] == "researched"
    assert _src(und, {}, {}, PASSPORT)["source"] == "passport"


def test_a_research_or_passport_decision_is_frozen_against_later_research():
    """The decision stores the values resolved at decision time; a later research
    run rewriting `vendor_hq` must not change what the map shows."""
    v = {"research": RESEARCHED[KEY], "passport": PASSPORT[NAME]}
    row = vr.decision_values(v, {"decision": "research"})
    later = {KEY: {**RESEARCHED[KEY], "company_city": "Somewhere Else", "company_state": "Ohio"}}
    r = _src({KEY: row}, {}, later, PASSPORT)
    assert (r["source"], r["city"], r["state"], r["parent_country"]) == \
        ("reviewed", "Austin", "Texas", "Canada")
    row = vr.decision_values(v, {"decision": "passport"})
    assert (row["company_city"], row["company_state"], row["company_country"]) == \
        ("Yarmouth", "Maine", "United States")
    assert _src({KEY: row}, CURATED, later, PASSPORT)["city"] == "Yarmouth"


def test_a_us_state_the_map_does_not_count_is_nulled_on_every_path():
    bad = {KEY: {"decision": "custom", "company_state": "Ontario", "company_country": "United States"}}
    assert _src(bad, {}, {}, {})["state"] is None


def test_the_endpoint_counts_reviewed_vendors():
    oce = _read('api', 'routers', 'oce.py')
    ep = oce[oce.index('async def get_digital_vendor_locations('):]
    assert 'sources = {"reviewed": 0, "curated": 0, "researched": 0, "passport": 0, "unknown": 0}' in ep


# ── what a reviewer may save ────────────────────────────────────────────────

def test_a_custom_location_needs_a_state_the_map_counts_and_a_real_country():
    ok = vendorhq.custom_location({"company_city": "Plano", "company_state": "TX",
                                   "company_country": "USA", "parent_country": ""})
    assert ok == {"company_city": "Plano", "company_state": "Texas",
                  "company_country": "United States", "parent_country": "United States"}
    ie = vendorhq.custom_location({"company_city": "Dublin", "company_state": "Leinster",
                                   "company_country": "Ireland", "parent_country": "ireland"})
    assert (ie["company_state"], ie["parent_country"]) == ("Leinster", "Ireland")
    for bad in ({"company_state": "Texsa", "company_country": "United States"},
                {"company_state": "", "company_country": "United States"},
                {"company_state": "Texas", "company_country": "Untied States"},
                {"company_state": "Texas", "company_country": ""},
                {"company_state": "Texas", "company_country": "United States", "parent_country": "Atlantis"},
                {"company_city": "a\nb", "company_state": "Texas", "company_country": "United States"}):
        with pytest.raises(ValueError):
            vendorhq.custom_location(bad)


def test_custom_and_undetermined_need_a_note_and_a_url_must_be_absolute():
    v = {"research": RESEARCHED[KEY], "passport": PASSPORT[NAME]}
    loc = {"company_state": "Texas", "company_country": "United States"}
    with pytest.raises(ValueError, match="note"):
        vr.decision_values(v, {"decision": "custom", **loc})
    with pytest.raises(ValueError, match="note"):
        vr.decision_values(v, {"decision": "undetermined", "note": "  "})
    with pytest.raises(ValueError, match="source_url"):
        vr.decision_values(v, {"decision": "custom", **loc, "note": "10-K", "source_url": "sec.gov/x"})
    row = vr.decision_values(v, {"decision": "custom", **loc, "note": "10-K",
                                 "source_url": "https://www.sec.gov/x"})
    assert row["source_url"] == "https://www.sec.gov/x" and row["note"] == "10-K"
    assert vr.decision_values(v, {"decision": "research"})["note"] is None   # optional
    with pytest.raises(ValueError, match="decision"):
        vr.decision_values(v, {"decision": "delete"})
    with pytest.raises(ValueError, match="no grounded research"):
        vr.decision_values({"research": None}, {"decision": "research"})
    with pytest.raises(ValueError, match="no PASSPort"):
        vr.decision_values({"passport": {"city": "X", "country": ""}}, {"decision": "passport"})


def test_the_table_constraint_is_built_from_the_one_decision_list():
    assert vendorhq.DECISIONS == ("research", "passport", "custom", "undetermined")
    assert "CHECK (decision IN ('research', 'passport', 'custom', 'undetermined'))" in vr.DDL


# ── the queue ───────────────────────────────────────────────────────────────

def _r(**kw):
    base = {"grounded": True, "confidence": "high", "company_state": "Texas",
            "company_country": "United States", "passport_state": "TX",
            "passport_country": "UNITED STATES"}
    return {**base, **kw}


def test_the_flagging_rule():
    assert vendorhq.flag_reasons(_r()) == [], "high confidence, agreeing with PASSPort"
    assert vendorhq.flag_reasons(_r(confidence="medium")) == ["medium confidence"]
    assert vendorhq.flag_reasons(_r(confidence="LOW")) == ["low confidence"]
    assert vendorhq.flag_reasons(_r(passport_state="ME")) == \
        ["state differs from PASSPort (Texas vs Maine)"]
    got = vendorhq.flag_reasons(_r(company_state="Leinster", company_country="Ireland"))
    assert got == ["state differs from PASSPort (Leinster vs Texas)",
                   "country differs from PASSPort (Ireland vs United States)"]
    # one side unstated is not a disagreement
    assert vendorhq.flag_reasons(_r(passport_state=None)) == []
    assert vendorhq.flag_reasons(_r(passport_country="")) == []
    # ungrounded research never reaches the queue (it never reaches the map either)
    assert vendorhq.flag_reasons(_r(grounded=False, confidence="low")) == []
    assert vendorhq.flag_reasons(None) == []


def _vendor(key, **kw):
    return {"key": key, "vendor_id": None, "vendor_name": key, "contracts": 1, "committed": 1.0,
            "ceiling": 0.0, "source": "researched", "city": None, "state": None, "country": None,
            "parent_country": None, "research": None, "passport": None, "curated": None,
            "review": None, **kw}


def test_the_queue_is_flagged_undecided_and_not_hand_edited():
    rows = [
        _vendor("1", research=_r(confidence="low"), committed=5.0),           # queue
        _vendor("2", research=_r()),                                          # agrees: not flagged
        _vendor("3", research=_r(confidence="low"), curated={"company_country": "Ireland"}),
        _vendor("4", research=_r(confidence="low"), review={"decision": "undetermined",
                                                           "decided_at": "2026-10-02"}),
        _vendor("5", research=_r(passport_state="ME"), committed=9.0),        # queue, larger
        _vendor("6"),                                                         # no research
    ]
    s = vr.sections(rows)
    assert [i["key"] for i in s["queue"]] == ["5", "1"], "flagged, undecided, largest first"
    assert [i["key"] for i in s["curated"]] == ["3"]
    assert [i["key"] for i in s["decided"]] == ["4"], "undetermined leaves the queue"


def test_only_citation_links_reach_the_page():
    got = vr._sources('[{"title": "SEC", "uri": "https://sec.gov"}, {"title": "x", "uri": "javascript:alert(1)"}]')
    assert got == [{"title": "SEC", "uri": "https://sec.gov"}]


# ── auth ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_every_route_needs_the_machine_credential(client):
    for method, path in (("get", "/admin/vendor-hq"),
                         ("get", "/admin/vendor-hq/1871820/log"),
                         ("post", "/admin/vendor-hq/1871820/decision"),
                         ("post", "/admin/vendor-hq/name:ACME/decision")):
        kw = {"json": {"decision": "research"}} if method == "post" else {}
        resp = await getattr(client, method)(path, **kw)
        assert resp.status_code in (401, 403), \
            f"{method.upper()} {path} answered {resp.status_code} unauthenticated"
    # the query-string form of the key is refused even when it is the right key
    resp = await client.get("/admin/vendor-hq?api_key=test-secret-key")
    assert resp.status_code == 400 and "X-API-Key" in resp.text


def test_every_route_uses_the_one_gate_with_the_vendor_review_role():
    import inspect
    src = inspect.getsource(vr)
    handlers = re.findall(r"@router\.\w+\([^)]*\)\nasync def (\w+)\(", src)
    assert len(handlers) == 3, handlers
    for h in handlers:
        body = inspect.getsource(getattr(vr, h))
        assert "await _gate(request)" in body, f"{h} skips the gate"
    assert "return await gate(request, ROLE)" in inspect.getsource(vr._gate)
    assert vr.ROLE == "vendor-review"


def test_the_routes_live_under_admin_never_the_edge_cached_oce_prefix():
    from main import app, CACHEABLE_API_PREFIXES

    def walk(routes):
        # FastAPI 0.142 (pinned) nests each include_router as an _IncludedRouter
        # with its routes under `original_router`; 0.115 flattened them.
        for r in routes:
            yield r
            inner = getattr(r, "original_router", None)
            if inner is not None:
                yield from walk(inner.routes)

    paths = [r.path for r in walk(app.routes) if getattr(r, "endpoint", None)
             and getattr(r.endpoint, "__module__", "") == vr.__name__]
    assert len(paths) == 3, paths
    for p in paths:
        assert p.startswith("/admin/vendor-hq"), p
        assert not p.startswith(CACHEABLE_API_PREFIXES), p


def test_the_vendor_review_grant_opens_only_this_surface():
    import useridentity as uid
    assert "vendor-review" in uid.ROLES
    vr_person = uid.Person(1, "a@b", "A", [{"role": "vendor-review", "scope": None}])
    assert vr_person.may("vendor-review"), "the legacy grant reads as a Digital Services Manager (D11)"
    assert not vr_person.may("admin") and not vr_person.may("reviewer", "program-names")
    assert uid.Person(2, "c@d", "C", [{"role": "admin", "scope": None}]).may("vendor-review")
    assert uid.Person(3, "e@f", "E", [{"role": "manager", "scope": "project:digital-services"}]).may("vendor-review")
    assert not uid.Person(4, "g@h", "G", [{"role": "manager", "scope": "project:ops"}]).may("vendor-review")
    assert not uid.Person(5, "i@j", "I", [{"role": "moderator", "scope": None}]).may("vendor-review")


# ── the write ───────────────────────────────────────────────────────────────

class _Tx:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        self.conn.in_tx = True

    async def __aexit__(self, *a):
        self.conn.in_tx = False


class _Conn:
    def __init__(self):
        self.calls, self.in_tx = [], False

    async def execute(self, sql, *args):
        self.calls.append((sql, args, self.in_tx))

    def transaction(self):
        return _Tx(self)

    async def close(self):
        pass


ROW = _vendor("1871820", vendor_name="Tyler Technologies Inc", research=dict(RESEARCHED[KEY], grounded=True),
              passport=PASSPORT[NAME], review={"decision": "undetermined"})


@pytest.mark.asyncio
async def test_a_decision_is_stored_and_appended_to_the_log_in_one_transaction(client):
    conn = _Conn()
    with patch.object(org_admin, "require_editor", new=AsyncMock(return_value=EDITOR)), \
         patch.object(vr, "_rows", new=AsyncMock(return_value=[ROW])), \
         patch.object(vr, "_conn", new=AsyncMock(return_value=conn)), \
         patch.object(vr, "_READY", True):
        resp = await client.post("/admin/vendor-hq/1871820/decision",
                                 json={"decision": "research", "actor": "person:7"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["resolved"]["source"] == "reviewed" and body["resolved"]["city"] == "Austin"
    assert body["previous"] == "undetermined" and "10 minutes" in body["note"]
    writes = [(sql.split("(")[0].strip(), args, tx) for sql, args, tx in conn.calls]
    assert [w[0] for w in writes] == ["INSERT INTO vendor_hq_review",
                                      "INSERT INTO vendor_hq_review_log"]
    assert all(tx for _, _, tx in writes), "the decision and its log line must share a transaction"
    log = writes[1][1]
    assert log[0] == "1871820" and log[2] == "research" and log[3] == "Austin"
    assert log[-2] == "undetermined" and log[-1] == "person:7", "previous decision and who"


@pytest.mark.asyncio
async def test_a_refused_decision_writes_nothing(client):
    conn = _Conn()
    with patch.object(org_admin, "require_editor", new=AsyncMock(return_value=EDITOR)), \
         patch.object(vr, "_rows", new=AsyncMock(return_value=[ROW])), \
         patch.object(vr, "_conn", new=AsyncMock(return_value=conn)), \
         patch.object(vr, "_READY", True):
        bad = await client.post("/admin/vendor-hq/1871820/decision",
                                json={"decision": "custom", "company_country": "Atlantis", "note": "x"})
        unknown = await client.post("/admin/vendor-hq/1871820/decision",
                                    json={"decision": "research", "grounded": True})
        missing = await client.post("/admin/vendor-hq/999/decision", json={"decision": "research"})
        badkey = await client.post("/admin/vendor-hq/name:acme/decision", json={"decision": "research"})
    assert bad.status_code == 400 and "Atlantis" in bad.text
    assert unknown.status_code == 400 and "grounded" in unknown.text
    assert missing.status_code == 404
    assert badkey.status_code == 400
    assert conn.calls == []


def test_the_log_is_append_only():
    src = _read('api', 'routers', 'vendor_hq_review.py')
    assert not re.search(r"(UPDATE|DELETE FROM)\s+vendor_hq_review_log", src, re.I)
    assert not re.search(r"DELETE FROM\s+vendor_hq_review\b", src, re.I)


# ── the app side ────────────────────────────────────────────────────────────

def test_the_app_forgets_the_cached_map_on_every_decision():
    ctl = _read('app', 'app', 'Http', 'Controllers', 'VendorHqReview.php')
    proc = _read('app', 'app', 'Http', 'Controllers', 'ProcurementController.php')
    m = re.search(r"const VENDOR_LOCATIONS_CACHE_KEY = '([^']+)'", proc)
    assert m, "the vendor-locations cache key must be a named constant"
    assert "self::_rememberValid(self::VENDOR_LOCATIONS_CACHE_KEY," in proc
    assert "Cache::forget(ProcurementController::VENDOR_LOCATIONS_CACHE_KEY)" in ctl
    decide = ctl[ctl.index('public function decide'):]
    assert decide.index("adminReq(") < decide.index("Cache::forget(")


def test_the_app_forwards_the_gate_identity_and_discards_the_browsers():
    ctl = _read('app', 'app', 'Http', 'Controllers', 'VendorHqReview.php')
    decide = ctl[ctl.index('public function decide'):]
    assert "unset($payload['actor'])" in decide
    assert decide.index("unset($payload['actor'])") < decide.index("adminReq(")


def test_the_page_never_holds_the_api_credential():
    src = _read('app', 'resources', 'views', 'admin', 'vendor-hq.blade.php')
    for leak in ("fapi_key", "X-Api-Key", "X-API-Key", "api.databook.nyc"):
        assert leak not in src, leak
    assert "within about 10 minutes" in src
