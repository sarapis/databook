"""One contract's review page (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md, PR 1): the
questions each flag raises, the money rules they keep, the endpoint that serves
them from the queue's own computation, and the chat tools the research needs."""
import importlib.util
import os
import re

API = os.path.realpath(os.path.join(os.path.dirname(__file__), ".."))
ROOT = os.path.dirname(API)


def _load(name, *parts):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, *parts))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


rq = _load("reviewquestions_under_test", "modules", "reviewquestions.py")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _flags_in_oce():
    """Every flag key the queue's review flags can append, read from the router."""
    src = _read("api", "routers", "oce.py")
    return set(re.findall(r'flags\.append\(\{\s*"key":\s*"([a-z_]+)"', src))


ROW = {
    "contract_id": "CT1-002-20268802000", "contract_title": "Monday.com Licenses",
    "agency": "OFFICE OF CONTRACT SERVICES", "vendor_name": "SHI INTERNATIONAL CORP",
    "procurement_method": "MWBE Non Competitive Small Purchase",
    "award_amount": 71342.0, "current_amount": 142684.0, "value": 142684.0,
    "amount_kind": "committed", "license_product": "Monday.com", "successor": None,
    "flags": [
        {"key": "class_lever", "label": "Benchmark the price", "reason": "A managed hosting purchase."},
        {"key": "scope_growth", "label": "Scope grew 2.0x", "reason": "Current value $142,684 vs original award $71,342."},
        {"key": "vendor_lock_in", "label": "Vendor lock-in", "reason": "This vendor holds 90 digital contracts."},
        {"key": "renewal_chain", "label": "Renewal chain", "reason": "4 contracts since 2023."},
    ],
}


def _flag(key):
    return {"key": key, "label": key, "reason": "r"}


def test_every_flag_the_queue_raises_has_a_question():
    in_router = _flags_in_oce()
    assert in_router, "found no flag keys in routers/oce.py: the reader is broken"
    assert in_router == set(rq.FLAG_KEYS), f"router {sorted(in_router)} vs module {sorted(rq.FLAG_KEYS)}"
    for key in rq.FLAG_KEYS:
        qs = rq.questions_for({**ROW, "flags": [_flag(key)]})
        assert any(q["id"] == key for q in qs), key


def test_the_monday_contract_gets_its_four_flag_questions_and_two_every_contract_ones():
    qs = rq.questions_for(ROW)
    assert [q["id"] for q in qs] == ["class_lever", "scope_growth", "renewal_chain", "every-successor",
                                     "vendor_lock_in", "every-alternative"]
    assert [q["group"] for q in qs] == ["value", "value", "renewal", "renewal", "alternatives", "alternatives"]


def test_scope_growth_states_the_queue_figures_and_their_difference():
    q = next(q for q in rq.questions_for(ROW) if q["id"] == "scope_growth")
    assert "$71,342 to $142,684" in q["text"] and "extra $71,342" in q["text"]


def test_a_master_agreements_growth_is_an_authorized_limit_never_a_ceiling():
    row = {**ROW, "amount_kind": "ceiling", "flags": [_flag("scope_growth")]}
    text = " ".join(q["text"] + " " + q["why"] for q in rq.questions_for(row))
    assert "registered amount grew" in text
    assert "ceiling" not in text.lower()


def test_the_licensed_product_names_the_price_and_alternative_questions():
    qs = {q["id"]: q["text"] for q in rq.questions_for(ROW)}
    assert "Monday.com" in qs["class_lever"] and "Monday.com" in qs["every-alternative"]


def test_a_registered_successor_changes_the_renewal_question():
    row = {**ROW, "successor": {"contract_id": "CT1-002-20278800001", "end_date": "09/30/2029"}}
    q = next(q for q in rq.questions_for(row) if q["id"] == "every-successor")
    assert "CT1-002-20278800001" in q["text"]


def test_research_names_the_contract_first_so_the_model_looks_up_this_one():
    for q in rq.questions_for(ROW):
        assert q["prompt"].startswith("About contract CT1-002-20268802000 (Monday.com Licenses): ")
        assert q["prompt"].endswith(q["text"])


def test_find_row_matches_the_id_and_nothing_else():
    rows = [{"contract_id": "CT1-1"}, {"contract_id": "CT1-002-20268802000"}]
    assert rq.find_row(rows, "ct1-002-20268802000") is rows[1]
    assert rq.find_row(rows, "CT1-002") is None


# ── the endpoint ──────────────────────────────────────────────────────────────

OCE = _read("api", "routers", "oce.py")


def _endpoint():
    i = OCE.index('@router.get("/digital-reform/review/{contract_id}")')
    return OCE[i:OCE.index("\n\n\n", i)]


def test_the_endpoint_reads_the_queue_through_its_own_computation():
    body = _endpoint()
    assert "await get_digital_reform_all(" in body, "the row must come from the queue's own computation"
    assert "SELECT" not in body.split("async def get_review_contract", 1)[1], \
        "the endpoint itself must run no query of its own over contracts"


def test_the_endpoint_checks_the_id_shape_before_reading_anything():
    body = _endpoint()
    assert body.index("_REVIEW_CONTRACT_ID.fullmatch") < body.index("get_digital_reform_all(")


def test_the_snapshot_read_survives_a_database_with_nothing_signed():
    i = OCE.index("async def _review_snapshot")
    fn = OCE[i:OCE.index("\n\n\n", i)]
    assert fn.index("to_regclass('typed_record')") < fn.index("FROM typed_record")


def test_the_id_shapes_agree_between_api_route_and_ask_page():
    api_shape = re.search(r'_REVIEW_CONTRACT_ID = re\.compile\(r"([^"]+)"\)', OCE).group(1)
    route = _read("app", "routes", "web.php")
    assert f"->where('contract', '{api_shape}')" in route
    assert f"/^{api_shape}$/" in _read("app", "app", "Http", "Controllers", "Ask.php")
    for cid in ("CT1-002-20268802000", "MMA1-858-20218800001"):
        assert re.fullmatch(api_shape, cid), cid
    assert not re.fullmatch(api_shape, "export")


# ── the site ──────────────────────────────────────────────────────────────────

def test_the_page_is_signed_in_only_and_declared_before_the_queue_item_route():
    # A renewal's page is its Opportunities dossier since step 6; the old address 301s there.
    route = _read("app", "routes", "web.php")
    page = route.index("'/review/opportunities/{kind}/{id}'")
    line = route[page:route.index(";", page)]
    assert "->middleware('workspace:person')" in line
    assert "[\\App\\Http\\Controllers\\OpportunitiesWorkspace::class, 'show']" in line
    generic = route.find("'/review/{queue}/{item}'")
    assert generic == -1 or page < generic
    old = route.index("'/review/renewals/{contract}'")
    assert "WorkspaceMoves::renewal($contract), 301)" in route[old:route.index(";", old)] and old < generic


def test_the_page_never_shows_zero_for_an_untracked_payment():
    view = _read("app", "resources", "views", "review", "opportunity.blade.php")
    assert "'not tracked here'" in view
    assert "'Registered amount' : 'Committed'" in view


# ── the chat ──────────────────────────────────────────────────────────────────

def test_the_chat_offers_the_tools_contract_research_needs():
    # Since docs/ASK-TOOL-ROUTING-PLAN.md step 2 the Digital Services area is the MCP server's
    # `technology` group plus what agent/scope.py borrows (AREA_BORROWS) for contract research.
    import ast
    scope = _read("agent", "scope.py")
    groups = ast.literal_eval(re.search(r"^TOOL_GROUPS = (\{.*?\n\})", _read("api", "mcp_server.py"), re.S | re.M).group(1))
    borrows = scope[scope.index("AREA_BORROWS = {"):scope.index('"procurement": frozenset(', scope.index("AREA_BORROWS = {"))]
    for tool in ("get_contract_details", "get_vendor_profile", "search_notices",
                 "get_organization_notices", "search_solicitations", "get_open_solicitations"):
        assert tool in groups["technology"] or f'"{tool}"' in borrows, tool
