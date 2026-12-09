"""The org register decides org names (owner, 2026-10-09): the Databook
Maintenance `org-names` queue matches the names the City's datasets use to the
register, and each answer becomes one of the org's names (modules/orgaliases),
re-matched in every normalizer dataset (POST /names/orgs/resolve).

Measured on prod's normalizer the same day: 101 names wait (12 the register
disagrees with, 8 conflicts, 8 unmatched, 73 machine-only guesses).
"""
import asyncio
import importlib.util
import os
import sys

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
for p in (ROOT, os.path.join(ROOT, 'modules')):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rq = _load('_reviewqueue_orgnames', 'modules/reviewqueue.py')
oa = _load('orgaliases', 'modules/orgaliases.py')     # the name apply_live imports

MOCJ = "Mayor's Office of Criminal Justice"
ORGS = {170011021: "Office of Criminal Justice", 170010002: "Mayor's Office",
        170010057: "Fire Department", 811254850: "New York City Fire Museum"}


def name_row(source, status, register=None, choices=(), suggestions=(), datasets=()):
    return {"source_text": source, "status": status, "register": register,
            "choices": list(choices), "suggestions": list(suggestions),
            "datasets": list(datasets) or [{"id": 6, "name": "Budget requests", "core_text": None,
                                            "matched_by": "auto", "rows": 95389}]}


REPORT = {"names": [
    name_row(MOCJ, "register_disagrees",
             register={"core_text": MOCJ, "org_id": "170011021"},
             choices=[{"core_text": "Mayor's Office", "org_id": "170010002",
                       "datasets": [67, 191], "matched_by": ["manual"]}]),
    name_row("Fire Department, New York City (FDNY)", "conflict",
             choices=[{"core_text": "New York City Fire Museum", "org_id": "811254850",
                       "datasets": [64], "matched_by": ["manual"]},
                      {"core_text": "Fire Department", "org_id": "170010057",
                       "datasets": [65, 66], "matched_by": ["manual"]}]),
    name_row("DEPARTME{", "unmatched"),
    name_row("Office of Criminal Justce", "guess",
             choices=[{"core_text": "Office of Criminal Justice", "org_id": "170011021",
                       "datasets": [6], "matched_by": ["llm"]}]),
]}


class FakeConn:
    async def fetch(self, sql, *args):
        if "FROM wegov_orgs" in sql and "::int[]" in sql:
            return [{"id": i, "name": ORGS[i]} for i in args[0] if i in ORGS]
        if "FROM wegov_orgs" in sql:
            return [{"id": i, "name": n} for i, n in sorted(ORGS.items(), key=lambda x: x[1])]
        raise AssertionError(sql)


REGISTER_NOW = {"Mayor's Office": "170010002", "Office of Criminal Justice": "170011021",
                "Fire Department": "170010057", "New York City Fire Museum": "811254850",
                "Department of Health and Mental Hygiene": "170010816", "Board of Health": "170100255"}


@pytest.fixture
def queue(monkeypatch):
    q = rq.REGISTRY["org-names"]
    rq._names_invalidate()

    async def report(fresh=False):
        return REPORT
    monkeypatch.setattr(q, "_report", report)

    async def dictionary(conn, create=True):
        assert create is False, "the queue reads the register; it never runs DDL on a page view"
        return REGISTER_NOW
    monkeypatch.setattr(oa, "dictionary", dictionary)
    yield q
    rq._names_invalidate()


def run(coro):
    return asyncio.run(coro)


# ── the alias rules (modules/orgaliases.verdict) ─────────────────────────────

ORG = {"id": 170011021, "name": "Office of Criminal Justice", "type": "Mayoral Office",
       "retired_at": None}


def test_a_new_name_is_added():
    assert oa.verdict("Criminal Justice, Mayor's Office of (MOCJ)", 170011021, ORG,
                      {"Office of Criminal Justice": "170011021"}) is None


def test_a_name_already_this_orgs_is_a_no_op():
    assert "already" in oa.verdict(MOCJ, 170011021, ORG, {MOCJ: "170011021"})


def test_a_name_another_org_has_is_refused_ignoring_case():
    with pytest.raises(oa.Refused, match="/admin/orgs/170010002"):
        oa.verdict("mayor's office", 170011021, ORG, {"Mayor's Office": "170010002"})


def test_a_name_is_kept_exactly_as_the_city_writes_it(monkeypatch):
    # "Dept.  for the Aging" (two spaces) stored as one space never matched.
    assert oa._clean("  Dept.  for the Aging ") == "Dept.  for the Aging"
    with pytest.raises(oa.Refused):     # ...and spacing does not dodge the clash check
        oa.verdict("Mayor's  Office", 170011021, ORG, {"Mayor's Office": "170010002"})


def test_the_target_must_be_a_live_matchable_org():
    with pytest.raises(oa.Refused, match="no org"):
        oa.verdict("x", 1, None, {})
    with pytest.raises(oa.Refused, match="retired"):
        oa.verdict("x", 1, dict(ORG, retired_at="2026-01-01"), {})
    with pytest.raises(oa.Refused, match="leaves out"):
        oa.verdict("x", 1, dict(ORG, type="Classification"), {})


def test_a_name_the_register_leaves_out_as_a_collision_may_be_given_one_org():
    # orgcore omits a variant several orgs share (DC37: 19 bargaining units); an
    # alias is the deliberate choice of one, which its collision policy asks for.
    assert oa.verdict("DC37", 170011021, ORG, {"Office of Criminal Justice": "170011021"}) is None


# ── what a reviewer sees ─────────────────────────────────────────────────────

def test_each_status_proposes_the_right_org(queue):
    items = {i.subject: i for i in run(queue.fetch(FakeConn(), limit=50))}
    assert items[MOCJ].proposal_value == "170011021" and items[MOCJ].confidence == "high"
    fdny = items["Fire Department, New York City (FDNY)"]
    assert fdny.proposal_value == "170010057"          # the answer more datasets gave
    assert items["DEPARTME{"].proposal_value is None
    assert items["Office of Criminal Justce"].confidence == "low"   # the LLM's guess


def test_an_even_split_is_broken_by_the_closest_register_name_not_the_alphabet(queue, monkeypatch):
    split = name_row("Criminal Justice, Mayor's Office of (MOCJ)", "conflict",
                     choices=[{"core_text": "Mayor's Office", "org_id": "170010002",
                               "datasets": [64], "matched_by": ["manual"]},
                              {"core_text": "Office of Criminal Justice", "org_id": "170011021",
                               "datasets": [65], "matched_by": ["manual"]}],
                     # As prod's normalizer answered (2026-10-09): the right org first, and
                     # again under its other name below the wrong one.
                     suggestions=[{"core_text": MOCJ, "org_id": "170011021", "score": 0.92},
                                  {"core_text": "Mayor's Office", "org_id": "170010002", "score": 0.75},
                                  {"core_text": "Office of Criminal Justice", "org_id": "170011021", "score": 0.75}])

    async def report(fresh=False):
        return {"names": [split]}
    monkeypatch.setattr(queue, "_report", report)
    item = run(queue.fetch(FakeConn()))[0]
    assert item.proposal_value == "170011021" and item.confidence == "low"
    assert "split evenly" in item.why


def test_an_item_offers_its_candidates_and_links_each_to_the_register(queue):
    fdny = next(i for i in run(queue.fetch(FakeConn())) if i.subject.startswith("Fire"))
    assert [v for v, _ in fdny.amend_options] == ["170010057", "811254850"]
    assert "New York City Fire Museum · 811254850" in dict(fdny.amend_options).values()
    assert {e.href for e in fdny.evidence if e.href} == {"/admin/orgs/170010057", "/admin/orgs/811254850"}
    assert [r["dataset"] for r in fdny.records] == ["Budget requests"]


def test_item_ids_survive_a_slash_in_the_name(queue):
    iid = queue.item_id_for("Parks/Recreation")
    assert "/" not in iid and iid == queue.item_id_for("Parks/Recreation")


def test_the_search_list_is_every_matchable_org(queue):
    opts = run(queue.amend_lookup(FakeConn()))
    assert ("170010057", "Fire Department · 170010057") in opts


# ── what an answer does ──────────────────────────────────────────────────────

class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        return self._body


@pytest.fixture
def wire(monkeypatch):
    """Record alias writes and normalizer calls; answer with `wire.reply`."""
    calls = {"alias": [], "post": [], "reply": FakeResponse(200, {"org_id": "170011021", "datasets": [6, 67]})}

    async def add(conn, name, org_id, actor, note=""):
        calls["alias"].append((name, org_id))
        return {"added": True}
    monkeypatch.setattr(oa, "add", add)

    class Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            calls["post"].append((url, json, headers))
            if isinstance(calls["reply"], Exception):
                raise calls["reply"]
            return calls["reply"]
    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", Client)
    monkeypatch.setenv("NORMALIZER_API_KEY", "k" * 32)
    monkeypatch.setenv("NORMALIZER_BASE_URL", "http://databook-nginx/normalizer")
    return calls


def decide(q, source, verb, value=None):
    return rq.Decision(item_id=q.item_id_for(source), verb=verb, value=value, actor="owner@example.org")


def test_confirming_the_register_adds_nothing_new_and_rematches_everywhere(queue, wire):
    out = run(queue.apply_live(FakeConn(), decide(queue, MOCJ, rq.ACCEPT)))
    assert wire["alias"] == [(MOCJ, 170011021)]
    url, body, headers = wire["post"][0]
    assert url == "http://databook-nginx/normalizer/names/orgs/resolve"
    assert body == {"source_text": MOCJ, "org_id": "170011021"} and headers == {"X-API-Key": "k" * 32}
    assert out["applied"] and out["datasets"] == [6, 67]


def test_choosing_another_org_from_the_search_box(queue, wire):
    run(queue.apply_live(FakeConn(), decide(queue, "Fire Department, New York City (FDNY)",
                                            rq.AMEND, "Fire Department · 170010057")))
    assert wire["alias"] == [("Fire Department, New York City (FDNY)", 170010057)]
    assert wire["post"][0][1]["org_id"] == "170010057"


def test_not_an_organization_adds_no_name(queue, wire):
    run(queue.apply_live(FakeConn(), decide(queue, "DEPARTME{", rq.REJECT)))
    assert wire["alias"] == [] and wire["post"][0][1] == {"source_text": "DEPARTME{", "skip": True}


def test_no_suggestion_cannot_be_accepted(queue, wire):
    with pytest.raises(ValueError, match="no suggestion"):
        run(queue.apply_live(FakeConn(), decide(queue, "DEPARTME{", rq.ACCEPT)))
    assert wire["alias"] == wire["post"] == []


def test_a_refusal_from_the_normalizer_rolls_the_answer_back(queue, wire):
    # The decision's transaction holds the alias; raising rolls both back.
    wire["reply"] = FakeResponse(409, {"detail": "the register says it is org 170011021"})
    with pytest.raises(ValueError, match="refused it \\(409\\): the register says"):
        run(queue.apply_live(FakeConn(), decide(queue, MOCJ, rq.ACCEPT)))


def test_an_unreachable_normalizer_changes_nothing(queue, wire):
    import httpx
    wire["reply"] = httpx.ConnectError("refused")
    with pytest.raises(ValueError, match="could not be reached"):
        run(queue.apply_live(FakeConn(), decide(queue, MOCJ, rq.ACCEPT)))


def test_without_the_shared_key_nothing_is_written(queue, wire, monkeypatch):
    monkeypatch.delenv("NORMALIZER_API_KEY")
    with pytest.raises(ValueError, match="NORMALIZER_API_KEY"):
        run(queue.apply_live(FakeConn(), decide(queue, MOCJ, rq.ACCEPT)))
    assert wire["alias"] == wire["post"] == []


def test_a_register_refusal_is_the_reviewers_message(queue, wire, monkeypatch):
    async def refuse(*a, **k):
        raise oa.Refused("the register already gives 'X' to org 1")
    monkeypatch.setattr(oa, "add", refuse)
    with pytest.raises(ValueError, match="already gives"):
        run(queue.apply_live(FakeConn(), decide(queue, MOCJ, rq.AMEND, "170010002")))
    assert wire["post"] == []


def test_a_name_no_longer_waiting_is_refused(queue, wire):
    with pytest.raises(ValueError, match="no longer waiting"):
        run(queue.apply_live(FakeConn(), decide(queue, "Settled elsewhere", rq.ACCEPT)))


def test_the_queue_is_for_maintenance_reviewers_not_volunteers():
    q = rq.REGISTRY["org-names"]
    assert q.open_to_volunteers is False and q.kind == "data" and q.record_in_database
    import json
    projects = json.load(open(os.path.join(ROOT, 'seed', 'workspace_projects.json')))
    maint = next(p for p in projects["projects"] if p["slug"] == "ops")
    assert {"key": "queue:org-names", "status": "active"} in maint["tasks"]


# ── names people matched by hand (curated) ───────────────────────────────────

def _curated(name, matched, org_id, sim, register_names, datasets=(64,), suggestions=()):
    x = name_row(name, "curated",
                 choices=[{"core_text": matched, "org_id": org_id, "datasets": list(datasets), "matched_by": ["manual"]}],
                 suggestions=list(suggestions),
                 datasets=[{"id": d, "name": f"ds {d}", "core_text": matched, "matched_by": "manual", "rows": 1}
                           for d in datasets])
    x.update(similarity=sim, register_names=register_names, person={"core_text": matched, "org_id": org_id})
    return x


def test_only_hand_matches_a_check_flags_are_asked_and_most_datasets_come_first(queue, monkeypatch):
    names = [
        # fine and clear: goes to the register by the import, never asked
        _curated("Police Department (NYPD)", "Police Department", "170010056", 0.83, ["Police Department"]),
        # fine, not clear, nothing flags it: stays as people matched it, not asked
        _curated("Admin for Children Svcs", "Administration for Children's Services", "170010012", 0.6,
                 ["Administration for Children's Services"]),
        # a name for several orgs: waits for a group entry
        _curated("BXCB", "Community Boards", "170010499", 0.0, ["Community Boards"]),
        # probably wrong, in 1 and in 3 datasets
        _curated("DHMH", "Board of Health", "170100255", 0.0, ["Board of Health"],
                 suggestions=[{"core_text": "Department of Health and Mental Hygiene", "org_id": "170010816", "score": 0.7}]),
        _curated("NEW YORK CITY FIRE PENSION FUND", "New York City Fire Museum", "811254850", 0.42,
                 ["New York City Fire Museum"], datasets=(64, 65, 66)),
    ]

    async def report(fresh=False):
        return {"names": REPORT["names"][:1] + names}
    monkeypatch.setattr(queue, "_report", report)
    items = run(queue.fetch(FakeConn(), limit=100))
    assert [i.subject for i in items] == [MOCJ, "NEW YORK CITY FIRE PENSION FUND", "DHMH"]
    dhmh = items[2]
    assert any(e.label == "Why it is here" and "initials" in e.value for e in dhmh.evidence)
    # never proposes the match it suspects; offers the closest other org, keeps the hand match as an option
    assert dhmh.proposal_value == "170010816" and "170100255" in dict(dhmh.amend_options)
    fund = items[1]
    assert fund.proposal_value is None and fund.confidence == "none"


def test_a_curated_item_proposes_the_persons_org_not_a_machine_guess_before_it(queue, monkeypatch):
    # Review 2026-10-09: the import must read the person's org, not choices[0].
    cur = name_row("COMMUNITY BOARD NO.3-QUEEN", "curated",
                   choices=[{"core_text": "Bronx Community Board # 3", "org_id": "170010402",
                             "datasets": [6], "matched_by": ["auto"]},
                            {"core_text": "Queens Community Board # 3", "org_id": "170010497",
                             "datasets": [64], "matched_by": ["manual"]}])
    cur.update(similarity=1.0, register_names=["Queens Community Board # 3"],
               person={"core_text": "Queens Community Board # 3", "org_id": "170010497"})
    imp = _load('_import_curated', 'import_curated_org_names.py')
    (x, org_id, clear, _), = imp.plan([cur], 0.9)
    assert org_id == "170010497" and clear
    (_, org_id, clear, why), = imp.plan([dict(cur, person=None)], 0.9)
    assert org_id == "" and not clear and "no person" in why


# ── which hand matches become register names without review ──────────────────

cn = _load('curatednames', 'modules/curatednames.py')


@pytest.mark.parametrize("name,org_names,sim,ok", [
    # measured on prod 2026-10-09: plain variants
    ("NYC Brooklyn Community Board 10", ["Brooklyn Community Board # 10"], 1.0, True),
    ("Management & Budget, Office of", ["Office of Management and Budget"], 1.0, True),
    ("City University of New York (CUNY)", ["City University of New York"], 0.9, True),
    # ...and the hand matches that were wrong
    ("COMMUNITY BOARD NO.3-QUEEN", ["Bronx Community Board # 3"], 0.68, False),
    ("NYC Board of Correction", ["New York City Loft Board"], 0.50, False),
    ("NYC Office of the Comptroller", ["NYS Office of the Comptroller"], 0.97, False),
    ("NYC Department of Transportation", ["NYS Department of Transportation"], 0.97, False),
    ("US Department of Transportation", ["NYS Department of Transportation"], 0.95, False),
    ("New York State Surrogate's Court - Kings County",
     ["New York City Surrogate's Court - Kings County"], 0.91, False),
    # guards no measured name tripped at >= 0.9, pinned anyway
    ("Bronx Community Board # 1", ["Bronx Community Board # 11"], 0.95, False),
    ("QUEENS COMMUNITY BOARD 5", ["Brooklyn Community Board # 5"], 0.92, False),
])
def test_only_a_clear_variant_skips_review(name, org_names, sim, ok):
    assert cn.clear_variant(name, org_names, sim)[0] is ok, cn.clear_variant(name, org_names, sim)


def test_the_import_dry_run_writes_nothing():
    # CLAUDE.md: dry runs touch nothing, not even DDL. The import reads the
    # dictionary with create=False unless --apply.
    src = open(os.path.join(ROOT, 'import_curated_org_names.py')).read()
    assert "orgaliases.dictionary(conn, create=apply)" in src
    assert "if not apply:" in src and src.index("if not apply:") < src.index("orgaliases.add(")


@pytest.mark.parametrize("name,matched,org_id,sim,org_names,suggestions,expect", [
    # measured on prod 2026-10-09, each a pattern from the owner's review
    ("Mayor's Office of Immigrant Affairs (MOIA)", "Mayor's Office", "170010002", 0.75, ["Mayor's Office"],
     [{"core_text": "Mayor's Office of Immigrant Affairs", "org_id": "170011038", "score": 0.94}], "specific Mayor's office"),
    ("NYC Office of the Comptroller", "NYS Office of the Comptroller", "1", 0.97, ["NYS Office of the Comptroller"], [], "State"),
    ("Waterfront Management Advisory Board (WMAB)", "Economic Development Corporation", "2", 0.0,
     ["Economic Development Corporation"], [], "advisory"),
    ("NYC-Unknown", "NOW NYC", "3", 0.0, ["NOW NYC"], [], "placeholder"),
    ("City University", "City University Construction Fund", "170010043", 0.75, ["City University Construction Fund"],
     [{"core_text": "City University of New York", "org_id": "170010042", "score": 0.75}], "just as close"),
    ("OFFICE OF RACIAL EQUITY", "Office of Equity", "170100229", 0.83, ["Office of Equity"],
     [{"core_text": "Mayor's Office of Equity and Racial Justice", "org_id": "170100325", "score": 0.75}], "'racial'"),
    ("NYC Council", "Doctors' Council", "4", 0.6, ["Doctors' Council"],
     [{"core_text": "City Council", "org_id": "170010001", "score": 0.8}], "just as close"),
])
def test_the_checks_flag_each_pattern_the_owner_found(name, matched, org_id, sim, org_names, suggestions, expect):
    why = cn.likely_wrong(name, {"core_text": matched, "org_id": org_id}, org_names, sim, suggestions, {})
    assert any(expect in w for w in why), why


@pytest.mark.parametrize("name,matched,sim,org_names,suggestions", [
    ("Dept. of Buildings", "Department of Buildings", 1.0, ["Department of Buildings"], []),
    # a second register entry spelled like the org's own is not "another org"
    ("MUNICIPAL WATER FINANCE AU", "Municipal Water Finance Authority", 0.8, ["Municipal Water Finance Authority"],
     [{"core_text": "NYC Municipal Water Finance Authority", "org_id": "9", "score": 0.8}]),
    # a generic word ("board") shared with some other org says nothing
    ("City University of New York - Board of Trustees", "City University of New York", 0.8,
     ["City University of New York"], [{"core_text": "New York City Loft Board", "org_id": "9", "score": 0.7}]),
])
def test_the_checks_leave_plain_variants_alone(name, matched, sim, org_names, suggestions):
    assert cn.likely_wrong(name, {"core_text": matched, "org_id": "1"}, org_names, sim, suggestions, {}) == []


def test_a_bracketed_acronym_or_nyc_prefix_does_not_hold_a_name_back():
    assert cn.clear_variant("Police Department (NYPD)", ["Police Department"], 0.83)[0]
    assert cn.clear_variant("NYC Department of Buildings", ["Department of Buildings"], 0.5)[0]
    # ...but the guards still apply
    assert not cn.clear_variant("NYC Office of the Comptroller (OSC)", ["NYS Office of the Comptroller"], 0.5)[0]


def test_group_names_wait():
    for n in ("BXCB", "sicb", "Libraries", "Research Libraries", "PUBLIC LIBRARIES", "Community Boards (All)"):
        assert cn.group_name(n), n
    for n in ("Brooklyn Public Library", "New York State Supreme Court Libraries (New York City)", "Bronx Community Board # 1"):
        assert not cn.group_name(n), n


def test_the_import_reaches_the_api_by_service_name_and_fails_loudly():
    # 2026-10-09: run in its own container (CLAUDE.md), the pre-flight's default
    # localhost:8000 could not connect; the traceback was the only sign.
    src = open(os.path.join(ROOT, 'import_curated_org_names.py')).read()
    assert 'os.environ.setdefault("API_BASE_URL", "http://api:8000")' in src
    assert src.index('setdefault("API_BASE_URL"') < src.index("import seed_org_core_aliases")
    assert "the pre-flight could not run" in src


@pytest.mark.parametrize("name,matched,expect", [
    # measured on prod 2026-10-09, after the import: matched by number, wrong borough
    ("COMMUNITY BOARD NO.10-BRON", "Queens Community Board # 10", "bronx"),
    ("COMMUNITY BOARD NO.2-BROOK", "Manhattan Community Board # 2", "brooklyn"),
    ("COMMUNITY BOARD NO.4-MANHA", "Brooklyn Community Board # 4", "manhattan"),
    ("COMMUNITY BOARD NO.2-RICHM", "Manhattan Community Board # 2", "staten island"),
])
def test_a_wrong_borough_is_flagged_however_low_the_score(name, matched, expect):
    why = cn.likely_wrong(name, {"core_text": matched, "org_id": "1"}, [matched], 0.4, [], {})
    assert any(expect in w for w in why), why


def test_a_board_the_name_spells_out_is_found():
    reg = {"Bronx Community Board # 10": "170010460", "Brooklyn Community Board # 2": "170010470",
           "Staten Island Community Board # 2": "170010492"}
    assert cn.community_board("COMMUNITY BOARD NO.10-BRON", reg) == ("Bronx Community Board # 10", "170010460")
    assert cn.community_board("COMMUNITY BOARD NO.2-BROOK", reg)[1] == "170010470"
    assert cn.community_board("COMMUNITY BOARD NO.2-RICHM", reg)[1] == "170010492"
    assert cn.community_board("Community Board 2", reg) is None          # no borough: a person decides


def test_a_flagged_board_proposes_the_board_its_name_spells_out(queue, monkeypatch):
    x = _curated("COMMUNITY BOARD NO.2-BROOK", "Manhattan Community Board # 2", "170010402", 0.68,
                 ["Manhattan Community Board # 2"],
                 suggestions=[{"core_text": "COMMUNITY BOARD NO.2-BRONX", "org_id": "170010452", "score": 0.95}])

    async def report(fresh=False):
        return {"names": [x]}
    monkeypatch.setattr(queue, "_report", report)

    async def dictionary(conn, create=True):
        return dict(REGISTER_NOW, **{"Brooklyn Community Board # 2": "170010470",
                                     "COMMUNITY BOARD NO.2-BRONX": "170010452"})
    monkeypatch.setattr(oa, "dictionary", dictionary)
    item = run(queue.fetch(FakeConn()))[0]
    assert item.proposal_value == "170010470" and item.confidence == "high"


def test_a_board_matched_to_the_board_its_name_spells_out_is_not_asked(queue, monkeypatch):
    x = _curated("COMMUNITY BOARD NO.2-BROOK", "Brooklyn Community Board # 2", "170010470", 0.68,
                 ["Brooklyn Community Board # 2"],
                 suggestions=[{"core_text": "COMMUNITY BOARD NO.2-BRONX", "org_id": "170010452", "score": 0.95}])

    async def report(fresh=False):
        return {"names": [x]}
    monkeypatch.setattr(queue, "_report", report)

    async def dictionary(conn, create=True):
        return {"Brooklyn Community Board # 2": "170010470", "COMMUNITY BOARD NO.2-BRONX": "170010452"}
    monkeypatch.setattr(oa, "dictionary", dictionary)
    assert run(queue.fetch(FakeConn())) == []
