"""The opportunity event model (docs/OPPORTUNITIES-PLAN.md §5 step 2): ONE read model
over the renewal queue and the upcoming technology solicitations, modules/opportunities.py.

Pinned here:
  - the rules: product line / publisher resolution (unknown stays unknown, marked), the
    money labels (a master's registered amount is never committed and adds no size points),
    the decision date (renewal pending = now), the planning window, the 1-10 rating and its parts;
  - the link: its measured confidence table, a link below the threshold is never shown,
    and a link is NEVER computed per request (only the job computes one);
  - one owner: no other router, module or the MCP server re-derives the list, and the
    router takes its two sets from their owners.
"""
import ast
import datetime as dt
import importlib.util
import io
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


opp = _load('opportunities_mod', 'modules/opportunities.py')
sb = _load('solicitationbriefs_mod', 'modules/solicitationbriefs.py')

TODAY = dt.date(2026, 10, 21)
FAMILIES = [
    {"product_raw": "Figma", "product_norm": "FIGMA", "family": "Figma", "product_line": "Figma", "slug": "figma"},
    {"product_raw": "AutoCAD", "product_norm": "AUTOCAD", "family": "Autodesk", "product_line": "AutoCAD",
     "slug": "autodesk"},
    {"product_raw": "Innovyze Infoworks", "product_norm": "INNOVYZE INFOWORKS", "family": "Autodesk",
     "product_line": "Innovyze Infoworks", "slug": "autodesk"},
    {"product_raw": "Various", "product_norm": "VARIOUS", "family": "Various", "product_line": "Various",
     "slug": "", "is_generic": True},
]
IDX = opp.family_index(FAMILIES)


def _read(rel):
    return io.open(os.path.join(ROOT, rel), encoding='utf-8').read()


# ── product line and publisher ────────────────────────────────────────────────

def test_a_product_resolves_to_its_line_and_publisher_and_unknown_stays_unknown():
    assert opp.resolve_product("Figma", IDX)["status"] == "line"
    hit = opp.resolve_product("FIGMA", IDX)                 # the classifier's spelling: product_norm
    assert (hit["product_line"], hit["publisher"], hit["basis"]) == ("Figma", "Figma", "product_norm")
    pub = opp.resolve_product("Autodesk", IDX)              # a publisher with two lines: line unknown
    assert (pub["status"], pub["publisher"], pub["product_line"]) == ("publisher_only", "Autodesk", None)
    unk = opp.resolve_product("Articulate 360", IDX)
    assert (unk["status"], unk["publisher"], unk["product_line"]) == ("unknown", None, None)
    assert opp.resolve_product("Various", IDX)["status"] == "unknown", "a generic family is not a product"
    assert opp.resolve_product("", IDX)["status"] == "none"


def test_the_candidate_key_is_read_through_one_function():
    """Assessments are read at their unit (ruling 5) through assessmentunit's two readers,
    keyed by oss_key; nothing reads the assessment tables around them."""
    src = _read('api/modules/opportunities.py')
    assert src.count("oss_key(prod[") == 2, "renewal and upcoming entries both key candidates through oss_key"
    assert opp.oss_key("AutoCAD", "Autodesk") == ("AutoCAD", "Autodesk") and opp.oss_key("", "") is None
    router = _read('api/routers/opportunities.py')
    assert 'assessmentunit.candidates_for(conn, line, pub, tiers=opp.CANDIDATE_TIERS' in router
    assert 'assessmentunit.ai_coding_for(conn, line, pub' in router
    assert set(opp.CANDIDATE_TIERS) == {"curated", "auto"}, "a suggested (unmoderated) row is never read"
    for rel in ('api/routers/opportunities.py', 'api/modules/opportunities.py',
                'api/build_opportunity_links.py', 'api/mcp_server.py'):
        s = _read(rel)
        assert 'FROM license_replacement_candidate' not in s and 'FROM ai_coding_assessment' not in s, \
            f'{rel} reads assessments around the unit readers'


# ── money, decision, score ─────────────────────────────────────────────────────

def _key(publisher):
    """The unit key of a one-line publisher in FAMILIES (its line, its publisher)."""
    line = next(f["product_line"] for f in FAMILIES if f["family"] == publisher)
    return opp.oss_key(line, publisher)


def _ctx(**kw):
    """Candidates and AI-coding assessments keyed as the router keys them (oss_key)."""
    return {"families": IDX,
            "candidates": {_key(f): v for f, v in opp.candidate_index(kw.get("cands", [])).items()},
            "ai_coding": {_key(f): v for f, v in (kw.get("ai") or {}).items()},
            "units": {}, "idents": {}, "route": lambda m: (m or "").title(), "classify": lambda p: ""}


def _renewal(cid="CT1-858-1", kind="committed", value=1_000_000.0, end="06/30/2027", pending=False,
             product="Figma", agency="DOITT", title="FIGMA FY27 RENEWAL"):
    return {"contract_id": cid, "contract_title": title, "vendor_name": "COMPULINK", "vendor_id": 7,
            "agency": agency, "procurement_method": "RENEWAL", "end_date": end, "renewal_pending": pending,
            "pending_end_date": "06/30/2028" if pending else None, "value": value, "value_recorded": True,
            "amount_kind": kind, "license_product": product, "purchase_class": "software-licence",
            "is_license": True, "flag_keys": []}


PENPOT = [{"family": "Figma", "candidate": "Penpot", "candidate_kind": "oss-replacement",
           "confidence": "strong", "tier": "curated"}]


def test_a_masters_registered_amount_is_labelled_and_adds_no_size_points():
    """Owner, 2026-10-21: a master's registered amount is not committed money: it adds 0
    size points, but the entry still rates on its strength."""
    e = opp.renewal_entry(_renewal(cid="MMA1-858-1", kind="ceiling", value=50e6), _ctx(cands=PENPOT), TODAY)
    assert e["value"] == {"amount": 50e6, "kind": "registered", "recorded": True}
    size = e["rating_breakdown"]["size"]
    assert size["points"] == 0 and size["value_basis"] == "registered" and "registered amount" in size["why"]
    assert e["rating"] == 4, "reviewed strong open source (3.5) and nothing for size: round(3.5) = 4"
    c = opp.renewal_entry(_renewal(), _ctx(cands=PENPOT), TODAY)   # $1M committed: the $1M-$10M band
    assert c["value"]["kind"] == "committed" and c["rating_breakdown"]["size"]["points"] == 2
    assert c["rating"] == 6 and c["provenance"] == "calculated"
    assert set(c["rating_breakdown"]) >= {"open_source", "ai_coding", "size", "strength_points", "total_points"}
    assert c["rating_breakdown"]["ai_coding"] == {"points": 0.0, "max": 3.5, "why": "not yet assessed",
                                                  "provenance": None}
    assert c["rating_breakdown"]["open_source"]["provenance"] == "reviewed"
    ai = {"Figma": {"verdict": "strong", "kind": "customise-open-source", "oss_base": "", "provenance": "ai",
                    "tier": "ai"}}
    a = opp.renewal_entry(_renewal(), _ctx(cands=PENPOT, ai=ai), TODAY)
    assert a["rating_breakdown"]["ai_coding"]["points"] == 3.15, "the classifier's (AI) strong verdict counts 90% of 3.5"
    assert a["rating"] == 9 and a["customise"] == {"base": "Penpot", "provenance": "ai",
                                                   "base_source": "reviewed candidate"}
    got, _ = opp.select([a, c], ai_coding=True)
    assert [e["ai_coding"] for e in got] == [a["ai_coding"]]
    assert "score" not in a and "components" not in a, "the raw score is gone: one figure, the rating"


def test_the_size_bands_are_fixed_at_their_edges():
    """SIZE_BANDS, edge by edge: $10M or more 3, $1M to $10M 2, $100K to $1M 1, under 0."""
    want = [(10_000_000, 3), (9_999_999.99, 2), (1_000_000, 2), (999_999.99, 1), (100_000, 1),
            (99_999.99, 0), (0, 0), (250e6, 3)]
    for basis in ("committed", "linked_contract"):
        got = [(v, opp.size_points(v, basis)["points"]) for v, _ in want]
        assert got == want, basis
    assert opp.size_points(5e6, "committed")["band"] == "$1M to $10M"


def test_only_committed_money_earns_size_points():
    for basis in ("registered", None, "estimate"):
        assert opp.size_points(50e6, basis)["points"] == 0, basis
    assert opp.size_points(None, "committed")["points"] == 0
    r = opp.rating(opp.candidate_index(PENPOT)["Figma"], None, 50e6, "registered")
    assert r["rating_breakdown"]["size"]["points"] == 0 and r["rating"] == 4


def test_no_opportunity_means_no_rating_whatever_the_size():
    no = {"verdict": "no", "provenance": "reviewed"}
    for cands, ac in (([], None), ([], no)):
        r = opp.rating(cands, ac, 500e6, "committed")
        assert r["rating"] is None and r["rating_breakdown"]["size"]["points"] == 3
        assert r["rating_breakdown"]["why_none"]


def test_the_rating_rounds_half_up_and_stays_within_one_to_ten():
    strong = opp.candidate_index(PENPOT)["Figma"]
    full = opp.rating(strong, {"verdict": "strong", "provenance": "reviewed"}, 20e6, "committed")
    assert full["rating"] == 10 and full["rating_breakdown"]["total_points"] == 10.0
    adj_ai = opp.candidate_index([{**PENPOT[0], "confidence": "adjacent", "tier": "auto"}])["Figma"]
    tiny = opp.rating(adj_ai, None, None, None)
    assert tiny["rating_breakdown"]["open_source"]["points"] == 0.945 and tiny["rating"] == 1
    half = opp.rating(strong, None, 5e6, "registered")        # 3.5 exactly: half up, never to even
    assert half["rating"] == 4
    weights = {round(opp.RATING_PART_MAX * w, 3) for w in opp.OSS_WEIGHT.values()}
    assert weights == {3.5, 2.1, 1.05}


def test_reviewed_always_counts_more_and_the_ai_factor_is_the_one_measured():
    """Owner, 2026-10-21: "spread it a bit more so our current high is an 8". AUTO_FACTOR 0.9
    puts prod's best shape today (a reviewed strong candidate + the classifier's strong
    verdict + a $100K-$1M contract: 3.5 + 3.15 + 1 = 7.65) at 8; 0.85 left it at 7 (7.475).
    A reviewed signal must still count more than an AI-suggested one, everywhere."""
    assert opp.AUTO_FACTOR == 0.9
    for conf in opp.OSS_WEIGHT:
        rev = opp.candidate_index([{**PENPOT[0], "confidence": conf}])["Figma"]
        ai = opp.candidate_index([{**PENPOT[0], "confidence": conf, "tier": "auto"}])["Figma"]
        assert opp.oss_strength(rev) > opp.oss_strength(ai), conf
    for verdict in ("strong", "possible"):
        assert opp.ai_coding_strength({"verdict": verdict, "provenance": "reviewed"}) > \
            opp.ai_coding_strength({"verdict": verdict, "provenance": "ai"}), verdict
    strong = opp.candidate_index(PENPOT)["Figma"]
    top = opp.rating(strong, {"verdict": "strong", "provenance": "ai"}, 500_000, "committed")
    assert top["rating_breakdown"]["total_points"] == 7.65 and top["rating"] == 8
    rev = opp.rating(strong, {"verdict": "strong", "provenance": "reviewed"}, 500_000, "committed")
    assert rev["rating"] == 8 and rev["rating_breakdown"]["total_points"] == 8.0


def test_the_rating_sort_breaks_ties_by_the_soonest_decision_then_committed_value():
    def e(eid, rating, months, value):
        return {"kind": "renewal", "id": eid, "rating": rating, "value": {"amount": value, "kind": "committed"},
                "decision": {"date": "2027-01-01", "months_away": months},
                "rating_breakdown": {"size": {"value": value, "value_basis": "committed"}}}
    rows = [e("none", None, 1, 9e9), e("six-late", 6, 9, 1e6), e("six-soon-small", 6, 2, 1e5),
            e("six-soon-big", 6, 2, 2e6), e("seven", 7, 20, 1)]
    got, _ = opp.select(rows, sort="score")
    assert [x["id"] for x in got] == ["seven", "six-soon-big", "six-soon-small", "six-late", "none"]


def test_an_ai_suggested_candidate_counts_half_and_none_found_is_no_candidate():
    auto = opp.candidate_index([{"family": "F", "candidate": "X", "candidate_kind": "oss-replacement",
                                 "confidence": "strong", "tier": "auto"}])["F"]
    assert auto[0]["provenance"] == "ai" and opp.oss_strength(auto) == 0.9
    none = opp.candidate_index([{"family": "F", "candidate": "Y", "candidate_kind": "oss-replacement",
                                 "confidence": "none", "tier": "curated"},
                                {"family": "F", "candidate": "Z", "candidate_kind": "hosting-alt",
                                 "confidence": "strong", "tier": "curated"}])
    assert none == {"F": []}, "a 'none found' row and a non-open-source kind are no candidate"


def test_renewal_pending_is_a_decision_now_and_planned_stale_dates_are_not_decision_dates():
    e = opp.renewal_entry(_renewal(end="06/30/2026", pending=True), _ctx(), TODAY)
    assert e["decision"]["date"] is None and e["decision"]["months_away"] == 0.0
    assert e["decision"]["renewal_pending"]
    s = {"epin": "85827Y1387", "name": "X", "agency": "DOITT", "status": "Planned",
         "due_date": "2026-08-04", "release_date": "2026-08-01", "method": "Small Purchase"}
    u = opp.upcoming_entry(s, _ctx(), TODAY)
    assert u["decision"]["date"] is None and u["decision"]["months_away"] == 0.0
    assert u["decision"]["passed_planned_date"] == "2026-08-04"
    r = opp.upcoming_entry({**s, "status": "Released", "due_date": "2027-01-15"}, _ctx(), TODAY)
    assert r["decision"]["date"] == "2027-01-15" and r["decision"]["basis"] == "responses due"
    assert u["value"] == {"amount": None, "kind": None, "recorded": False}, "PASSPort publishes no estimate"


def test_the_planning_window_is_six_to_twelve_months_highest_rating_first():
    ctx = _ctx(cands=PENPOT)
    rows = [_renewal(cid="A", end="12/31/2026", value=9e6),      # 2.3 months: outside
            _renewal(cid="B", end="06/30/2027", value=5e5),      # 8.3 months: rates 5, C rates 6
            _renewal(cid="C", end="09/30/2027", value=5e6),      # 11.3 months
            _renewal(cid="D", end="06/30/2028", value=7e6)]      # 20 months: outside
    entries = opp.build(rows, [], [], ctx, TODAY)
    got, applied = opp.select(entries, preset="planning_window")
    assert [e["id"] for e in got] == ["C", "B"] and applied["sort"] == "score"
    soon, _ = opp.select(entries)
    assert [e["id"] for e in soon] == ["A", "B", "C", "D"]
    assert opp.counts(entries)["planning_window"] == 2
    # The planning window is a FILTER too (owner, 2026-10-21): the same entries, soonest first.
    filt, applied = opp.select(entries, when="planning_window")
    assert [e["id"] for e in filt] == ["B", "C"] and applied["sort"] == "soonest"


def _timeline():
    """A decision ahead, today, a renewal pending, a planned solicitation whose date passed,
    a released one due soon: every kind of decision timing the list holds."""
    ctx = _ctx()
    sol = {"epin": "P1", "name": "Planned, date passed", "agency": "DOITT", "status": "Planned",
           "due_date": "2026-08-04", "release_date": "2026-08-01", "method": "Small Purchase"}
    rel = {**sol, "epin": "R1", "name": "Released", "status": "Released", "due_date": "2026-11-15"}
    rows = [_renewal(cid="LATER", end="06/30/2027", value=5e6),
            _renewal(cid="TODAY", end="10/21/2026", value=1e6),
            _renewal(cid="PEND", end="06/30/2026", pending=True, value=9e6)]
    return opp.build(rows, [sol, rel], [], ctx, TODAY)


def test_the_default_view_is_the_decisions_ahead_soonest_first_and_overdue_is_its_own_filter():
    """Owner, 2026-10-21: the public list opens on future decisions, soonest first, both
    types; renewal-pending and passed-plan entries ("decision now, 0 months, no date",
    #940) are never in it and are listed by the Overdue filter instead."""
    entries = _timeline()
    ahead, applied = opp.select(entries, when="ahead")
    assert [e["id"] for e in ahead] == ["TODAY", "R1", "LATER"] and applied["kind"] == ""
    assert not any(opp.is_overdue(e) for e in ahead), "overdue never in the default"
    over, _ = opp.select(entries, when="overdue")
    assert sorted(e["id"] for e in over) == ["P1", "PEND"]
    assert all(e["decision"]["date"] is None for e in over)
    c = opp.counts(entries)
    assert (c["decision_ahead"], c["overdue"], c["undated"]) == (3, 2, 0)
    assert c["decision_ahead"] + c["overdue"] + c["undated"] == c["total"]
    # A decision date in the past is overdue too (none today: the queue holds future ends).
    past = {**ahead[0], "decision": {**ahead[0]["decision"], "date": "2026-09-01", "months_away": -1.6}}
    assert opp.is_overdue(past) and not opp.has_decision_ahead(past)
    # The api's default stays every entry (the Workspace and the MCP tool keep their sets).
    assert len(opp.select(entries)[0]) == len(entries)


def test_the_value_sort_is_largest_first_and_a_solicitation_without_an_estimate_comes_last():
    got, applied = opp.select(_timeline(), sort="value")
    assert applied["sort"] == "value"
    assert [e["id"] for e in got][:3] == ["PEND", "LATER", "TODAY"]
    assert all(e["value"]["amount"] is None for e in got[3:])


def test_the_value_sort_ranks_registered_amounts_after_every_committed_figure():
    """Owner, 2026-10-21: a master agreement's registered amount is not money committed,
    so the value sort never ranks it among committed figures (on prod the top two had
    been registered amounts). Committed first, then registered, then no figure."""
    ctx = _ctx()
    rows = [_renewal(cid="SMALL", value=1e6), _renewal(cid="MMA1-BIG", kind="ceiling", value=900e6),
            _renewal(cid="BIG", value=50e6), _renewal(cid="MMA1-MID", kind="ceiling", value=20e6)]
    got, _ = opp.select(opp.build(rows, [], [], ctx, TODAY), sort="value")
    assert [e["id"] for e in got] == ["BIG", "SMALL", "MMA1-BIG", "MMA1-MID"]
    assert [e["value"]["kind"] for e in got] == ["committed", "committed", "registered", "registered"]


def test_an_empty_combination_says_which_filter_excludes_what():
    """#948, superseded: e.g. no solicitation's decision falls in 6-12 months. `relaxed`
    counts the matches with each filter that is ON taken off, one at a time."""
    entries = _timeline()
    params = {"kind": "upcoming", "when": "planning_window", "has_oss": False}
    assert opp.select(entries, **params)[0] == []
    assert opp.relaxed(entries, params) == {"kind": 1, "when": 2}
    assert opp.relaxed(entries, {"kind": "upcoming", "when": "overdue", "sort": "value"}) == {"kind": 2, "when": 2}


# ── the link ──────────────────────────────────────────────────────────────────

def test_the_link_confidence_follows_the_measured_table():
    t = opp.LINK_THRESHOLD
    assert opp.link_confidence({"product_line": "Figma"}) >= t
    assert opp.link_confidence({"title_words": ["a", "b", "c"]}) >= t, "three title words: 3 of 3 right"
    assert opp.link_confidence({"title_words": ["a", "b"]}) < t, "two title words: 1 of 3 right"
    assert opp.link_confidence({"publisher": "Autodesk"}) < t, "a publisher alone does not name the contract"
    assert "vendor" not in opp.LINK_RULES, "a vendor-name word was 0 of 5 right"


def test_a_link_needs_the_same_agency_and_drops_fiscal_year_words():
    tokens = opp.link_tokens("85827Y1387-FIGMA FY27 RENEWAL", sb.name_tokens)
    assert tokens == ["figma"]
    sol = {"agency_group": "org:1", "agency_label": "DoITT", "product_line": "Figma", "publisher": "Figma"}
    ren = [{"agency_group": "org:1", "contract_id": "CT1", "contract_title": "FIGMA FY27 RENEWAL",
            "product_line": "Figma", "publisher": "Figma"},
           {"agency_group": "org:2", "contract_id": "CT2", "contract_title": "FIGMA FY27 RENEWAL",
            "product_line": "Figma", "publisher": "Figma"}]
    got = opp.link_candidates(sol, ren, tokens)
    assert [c["contract_id"] for c in got] == ["CT1"]
    assert got[0]["matched_on"]["product_line"] == "Figma" and got[0]["matched_on"]["title_words"] == ["figma"]


def test_only_a_link_at_the_threshold_or_reviewed_is_shown_and_it_joins_both_ways():
    ren = [_renewal(cid="CT1"), _renewal(cid="CT2", title="Other")]
    sols = [{"epin": "E1", "name": "n", "agency": "DOITT", "status": "Released", "due_date": "2027-01-15"},
            {"epin": "E2", "name": "n", "agency": "DOITT", "status": "Released", "due_date": "2027-01-15"},
            {"epin": "E3", "name": "n", "agency": "DOITT", "status": "Released", "due_date": "2027-01-15"}]
    links = [{"epin": "E1", "contract_id": "CT1", "rank": 1, "confidence": 0.935, "matched_on": {}, "reviewed": False},
             {"epin": "E2", "contract_id": "CT2", "rank": 1, "confidence": 0.55, "matched_on": {}, "reviewed": False},
             {"epin": "E3", "contract_id": "CT2", "rank": 1, "confidence": 1.0, "matched_on": {}, "reviewed": True}]
    by = {e["id"]: e for e in opp.build(ren, sols, links, _ctx(), TODAY)}
    assert by["E1"]["link"]["contract_id"] == "CT1"
    assert by["E2"]["link"] is None, "below the threshold: stored, never shown"
    assert by["E3"]["link"]["reviewed"]
    assert [x["epin"] for x in by["CT1"]["replaced_by"]] == ["E1"]
    assert by["E1"]["rating_breakdown"]["size"]["value_basis"] == "linked_contract"
    assert by["E2"]["rating"] is None


def test_a_link_is_never_computed_per_request():
    """Only the job (build_opportunity_links.py) runs the link rule; every reader reads
    the stored table. Scans the api's routers and modules, the MCP server and the app."""
    callers = []
    scan = ['api/routers', 'api/modules', 'app/app', 'app/resources/views']
    for d in scan:
        for base, _dirs, names in os.walk(os.path.join(ROOT, d)):
            for n in names:
                rel = os.path.relpath(os.path.join(base, n), ROOT)
                if not n.endswith(('.py', '.php')) or rel == 'api/modules/opportunities.py':
                    continue
                if re.search(r'(?<!def )\b(?:link_candidates|link_confidence|rank_candidates)\(', _read(rel)):
                    callers.append(rel)
    callers += ['api/mcp_server.py'] if re.search(r'\blink_(candidates|confidence)\(', _read('api/mcp_server.py')) else []
    # The solicitation brief (Workspace, one solicitation at a time) lists its POSSIBLE
    # current contracts per request by design (UPCOMING-SOLICITATIONS-PLAN PR 2); it is
    # a brief's facts, not the stored link, and never reaches this list.
    assert sorted(callers) == ['api/routers/solicitation_briefs.py'], callers
    assert 'link_candidates(' in _read('api/build_opportunity_links.py')
    router = _read('api/routers/opportunities.py')
    assert 'FROM opportunity_link' in router


def test_the_job_refuses_an_empty_or_partial_input_and_dry_runs_write_nothing():
    src = _read('api/build_opportunity_links.py')
    assert 'len(renewals) != rcount' in src and 'return 2' in src
    head, _, tail = src.partition('if not args.apply:')
    assert tail and not re.search(r'\b(execute|copy_records_to_table)\(', head), 'a dry run writes nothing'


# ── one owner ─────────────────────────────────────────────────────────────────

def test_the_module_is_the_one_owner_of_the_list():
    """No other router, module or the MCP server builds the list or scores an entry:
    they read /oce/opportunities (the MCP tool through _ds_get)."""
    offenders = []
    for d in ('api/routers', 'api/modules'):
        for base, _dirs, names in os.walk(os.path.join(ROOT, d)):
            for n in names:
                rel = os.path.relpath(os.path.join(base, n), ROOT)
                # ALLOWLIST (step 4): the contribution router READS the built list
                # (routers.opportunities.entries) to take an entry's unit, and annotate
                # writes an accepted current contract through the module's own
                # store_reviewed_link / drop_reviewed_link. Neither builds or scores.
                # (step 6) /my's dashboard READS the built list and counts it with the
                # module's own counts() and in_planning_window(): the Workspace's count
                # is the list's (test_opportunities_workspace.py).
                if not n.endswith('.py') or rel in ('api/modules/opportunities.py', 'api/routers/opportunities.py',
                                                    'api/routers/opportunity_contribute.py',
                                                    'api/modules/annotate.py', 'api/routers/review.py'):
                    continue
                s = _read(rel)
                if re.search(r'\bopportunities\b\s+import|import\s+opportunities\b|from modules\.opportunities',
                             s) or 'opportunity_link' in s or 'planning_window' in s:
                    offenders.append(rel)
    mcp = _read('api/mcp_server.py')
    assert 'opportunity_link' not in mcp and 'import opportunities' not in mcp
    assert '_ds_get("/oce/opportunities"' in mcp
    assert not offenders, offenders


def test_the_router_takes_both_sets_from_their_owners():
    tree = ast.parse(_read('api/routers/opportunities.py'))
    src = _read('api/routers/opportunities.py')
    assert 'oce.get_digital_reform_all(' in src and 'oce.get_upcoming_tech_solicitations("tech")' in src
    tables = re.findall(r'\bFROM\s+(\w+)', src)                     # SQL is upper-case here
    assert tables, 'non-vacuity'
    for sql in tables:
        # The entry page (step 3) also reads the stored AI briefs, newest first: the
        # Workspace's own tables, made public by the owner's ruling 1 (marked AI).
        assert sql in ('license_family', 'opportunity_link', 'license_family_class',
                       'license_product_class', 'solicitation_brief', 'review_question_ai'), \
            f'the router reads {sql} itself'
    assert 'route' in src and 'agencyalias.identities' in src
    names = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert 'get_opportunities' in names


def test_the_cache_is_keyed_on_the_day_and_scope_never_on_a_filter():
    src = _read('api/routers/opportunities.py')
    m = re.search(r'key = f"([^"]+)"', src)
    assert m and set(re.findall(r'\{([^}]+)\}', m.group(1))) == {
        'datetime.date.today()', 'digitalscope.mode()', 'digitalscope.queue_mode()'}


def test_the_weekly_consistency_check_compares_the_counts():
    s = _read('api/site_consistency.py')
    assert 'def the_opportunities_list_counts_the_renewal_queue_and_the_solicitations' in s
    assert '/oce/opportunities' in s and '/oce/digital-reform/solicitations' in s
