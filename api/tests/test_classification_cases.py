"""Group H classification cases: the Workspace queues for what the rules cannot decide
(docs/GROUP-H-CLASSIFIER-CURATION-PLAN.md §3, owner 2026-10-20).

What is pinned, each a rule that re-breaks something when violated:
  - the candidate table's DDL is the text the two builders that fill it use;
  - only the Digital Services project's reviewers (and admins) decide a case;
  - a decision writes EXACTLY ONE curated row (live and in the seed), and the
    same decision twice changes nothing more;
  - the daily seed PR carries it (the seed files are in seed_paths(), the row is
    appended, and once main holds it it is marked, never appended again);
  - a Checkbook-only master is REFUSED, loudly, until group H T1 gives
    checkbook_master_enrichment its curated column;
  - nothing public reads the candidate table (an unreviewed case changes no page);
  - an empty queue says which empty, and health() names a queue never filled.

The real modules, loaded by path (conftest replaces `modules` with a MagicMock), with
the database faked. The SQL itself was run against a real Postgres 17 (the PR records
the run: fixture cases -> fetch ranked by value -> record() -> live rows -> the
export's plan -> second plan appends nothing and marks).
"""
import asyncio
import importlib.util
import os
import re
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REPO = os.path.dirname(API)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rq = _load("reviewqueue_for_cases", "modules/reviewqueue.py")
cc = sys.modules["classificationcases"]
assert hasattr(cc, "TECH_RULINGS"), "the real classificationcases did not load"
wp = _load("workspaceprojects", "modules/workspaceprojects.py")
uid = _load("useridentity_for_cases", "modules/useridentity.py")
TQ, PQ = rq.REGISTRY["tech-scope-cases"], rq.REGISTRY["publisher-cases"]
DS = "digital-services"


def run(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


# ── the table and the registry ───────────────────────────────────────────────

def test_the_candidate_table_is_the_ddl_the_builders_share():
    want = ("CREATE TABLE IF NOT EXISTS classification_review_candidate (kind text, item_key text, "
            "title text, value numeric, reason text, rule text, source text, detected_at timestamptz DEFAULT now(), "
            "PRIMARY KEY (kind, item_key))")
    assert " ".join(cc.DDL.split()) == want
    assert cc.KINDS == ("technology", "publisher")


def test_both_queues_are_digital_services_tasks_backed_by_git_and_safe():
    for q, kind in ((TQ, "technology"), (PQ, "publisher")):
        assert q.case_kind == kind and q.fills_from == cc.TABLE
        assert wp.project_of(q.name) == DS, q.name
        assert q.seed_in_git and q.safe_by_construction
        assert not q.open_to_volunteers and q.kind == "data"
    assert TQ.seed_path == "api/seed/contract_enrichment_curated.csv"
    assert PQ.seed_path == "api/seed/license_family_publisher.csv"
    # the app reads a byte-identical copy of the project file
    a = open(os.path.join(REPO, "api/seed/workspace_projects.json"), "rb").read()
    b = open(os.path.join(REPO, "app/resources/data/workspace_projects.json"), "rb").read()
    assert a == b and b'"queue:tech-scope-cases"' in a and b'"queue:publisher-cases"' in a


def test_health_names_a_queue_that_never_received_an_item():
    h = {r["queue"]: r for r in rq.health({"tech-scope-cases": 0, "publisher-cases": None})}
    for name in ("tech-scope-cases", "publisher-cases"):
        assert h[name]["fills_from"] == cc.TABLE
        assert h[name]["never_received"] is True and "never received" in h[name]["note"]
    h = {r["queue"]: r for r in rq.health({"tech-scope-cases": 12, "publisher-cases": 3})}
    assert h["tech-scope-cases"]["never_received"] is False and "note" not in h["tech-scope-cases"]
    # unmeasured is not "fine": it says so, and a queue nobody fills carries no such field
    h = {r["queue"]: r for r in rq.health()}
    assert h["tech-scope-cases"]["received"] == "unmeasured"
    assert "fills_from" not in h["program-names"]


class _EmptyConn:
    def __init__(self, exists, counts=()):
        self.exists, self.counts = exists, list(counts)

    async def fetchval(self, sql, *a):
        return self.exists

    async def fetch(self, sql, *a):
        return [{"kind": k, "n": n} for k, n in self.counts]


def test_an_empty_queue_says_which_empty():
    assert run(TQ.empty_note(_EmptyConn(False))).startswith("No cases yet: the classifier runs fill this")
    assert run(PQ.empty_note(_EmptyConn(True))).startswith("No cases yet")
    note = run(TQ.empty_note(_EmptyConn(True, [("technology", 40), ("publisher", 0)])))
    assert note.startswith("Every case is settled") and "40" in note
    hm = {r["queue"]: r for r in run(rq.measured_health(_EmptyConn(True, [("technology", 40)])))}
    assert hm["tech-scope-cases"]["received"] == 40 and hm["publisher-cases"]["never_received"]
    # and the page renders the queue's own sentence rather than the generic one
    view = open(os.path.join(REPO, "app/resources/views/review/queue.blade.php"), encoding="utf-8").read()
    assert "@if (($queue['empty_note'] ?? '') !== '')" in view and "{{ $queue['empty_note'] }}" in view


# ── the gate: only the project's reviewers, and admins, decide ───────────────

def _person(*grants):
    return uid.Person(id=9, email="p@example.org", name="P",
                      grants=[{"role": r, "scope": s} for r, s in grants])


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Conn:
    def transaction(self):
        return _Tx()

    async def close(self):
        pass


def _router(monkeypatch, who):
    review = _load("review_for_cases", "routers/review.py")
    recorded = []

    async def gate(request, role, scope=None, project=None):
        uid.require(who, role, scope) if project is None else uid.require(who, role, scope, project)
        return {"email": "service"}, who

    async def conn():
        return _Conn()

    async def record(conn, name, decision):
        recorded.append((name, decision.item_id, decision.verb, decision.value))
        return {"applied": True}

    async def noop(*a, **k):
        return set()

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    # The proposal-binding check (review 2026-11-14 M8) has its own tests
    # (test_review_proposal_binding.py); this file is about who may decide.
    async def shown(conn, q, item_id, sig):
        return SimpleNamespace(item_id=item_id, proposal_value=None)
    monkeypatch.setattr(review, "_shown_item", shown)
    monkeypatch.setattr(review, "actor_of", lambda u, p, payload: f"person:{p.id}")
    monkeypatch.setattr(review, "rq", SimpleNamespace(
        REGISTRY={"tech-scope-cases": TQ, "publisher-cases": PQ}, AMEND="amend", record=record,
        Decision=lambda **kw: SimpleNamespace(**kw)))
    monkeypatch.setattr(review, "ta", SimpleNamespace(answered_by=noop, close_pending=noop,
                                                      settle_checks=noop))
    return review, recorded


DECISIONS = (("tech-scope-cases", {"item_id": "CT1-001-X", "verb": "accept"}),
             ("tech-scope-cases", {"item_id": "CT1-001-X", "verb": "amend", "value": "Water or parking meters"}),
             ("publisher-cases", {"item_id": "IBM SPSS", "verb": "amend", "value": "IBM"}),
             ("publisher-cases", {"item_id": "JFROG and PLANVIEW", "verb": "accept"}),
             ("publisher-cases", {"item_id": "Admins Software", "verb": "reject"}))


@pytest.mark.parametrize("grants,decides", [
    ((("reviewer", f"project:{DS}"),), True),
    ((("admin", None),), True),
    ((("manager", f"project:{DS}"),), True),
    ((("project-admin", f"project:{DS}"),), True),
    ((("manager", "project:ops"),), False),
    ((("moderator", None),), False),                  # D1: a Moderator decides no queue
    ((("volunteer", None),), False),
    ((("member", f"project:{DS}"),), False),          # a Member answers, never decides
])
def test_only_the_projects_reviewers_and_admins_decide(monkeypatch, grants, decides):
    who = _person(*grants)
    for queue, payload in DECISIONS:
        review, recorded = _router(monkeypatch, who)
        out = run(review.record_decision(queue, SimpleNamespace(headers={}), dict(payload)))
        want = decides is True or (decides == "tech-only" and queue == "tech-scope-cases")
        if want:
            assert not isinstance(out, HTTPException), (grants, queue, out.detail)
            assert recorded == [(queue, payload["item_id"], payload["verb"], payload.get("value"))]
        else:
            assert isinstance(out, HTTPException) and out.status_code == 403, (grants, queue, out)
            assert recorded == []


def test_the_router_refuses_a_ruling_that_is_not_one_of_the_owners(monkeypatch):
    review, recorded = _router(monkeypatch, _person(("reviewer", f"project:{DS}")))
    out = run(review.record_decision("tech-scope-cases", SimpleNamespace(headers={}),
                                     {"item_id": "CT1-001-X", "verb": "amend", "value": "Vibes"}))
    assert isinstance(out, HTTPException) and out.status_code == 400 and recorded == []
    out = run(review.record_decision("publisher-cases", SimpleNamespace(headers={}),
                                     {"item_id": "IBM SPSS", "verb": "dismiss"}))
    assert isinstance(out, HTTPException) and out.status_code == 400   # not a verb this queue takes


# ── one decision, one curated row ────────────────────────────────────────────

def _item(q, item_id):
    return rq.Item(queue=q.name, item_id=item_id, subject=item_id, proposal="", proposal_value=None,
                   confidence="none", why="")


def _dec(item_id, verb, value=None, note=""):
    return rq.Decision(item_id=item_id, verb=verb, value=value, note=note, actor="person:1")


def test_every_decision_writes_exactly_one_seed_row_and_the_same_one_twice():
    cases = [(TQ, _dec("CT1-001-X", "accept"), 4),
             (TQ, _dec("CT1-001-X", "amend", "Staffed call centre (the service, not the phone system)"), 4),
             (TQ, _dec("CT1-001-X", "amend", cc.OTHER_RULING, "fleet outsourcing"), 4),
             (PQ, _dec("IBM SPSS", "amend", "IBM"), 5),
             (PQ, _dec("JFROG and PLANVIEW", "accept"), 5),
             (PQ, _dec("Admins Software", "reject"), 5)]
    for q, d, width in cases:
        rows = q.seed_rows(_item(q, d.item_id), d)
        assert len(rows) == 1 and rows == q.seed_rows(_item(q, d.item_id), d), (q.name, d)
        assert rows[0][0] == d.item_id and len(rows[0]) == width
        # the row a decision writes is the row the queue recognises as that decision
        assert q.in_seed(d.item_id, d.verb, rows), (q.name, d, rows)
        # ... and as no OTHER kind of decision
        for other in q.verbs:
            if other != d.verb:
                assert not q.in_seed(d.item_id, other, rows), (q.name, d.verb, other)
    assert TQ.seed_rows(_item(TQ, "X"), _dec("X", "accept"))[0][1:3] == ["1", ""]
    row = TQ.seed_rows(_item(TQ, "X"), _dec("X", "amend", "Water or parking meters", "DEP meters"))[0]
    assert row[1:3] == ["0", ""] and "Water or parking meters" in row[3] and "DEP meters" in row[3]
    # the publisher seed the build reads (license_family_publisher.csv: line,publisher,basis,vendor_id,why)
    assert PQ.seed_rows(_item(PQ, "IBM SPSS"), _dec("IBM SPSS", "amend", "IBM"))[0][:4] == ["IBM SPSS", "IBM", "reviewed", ""]
    assert PQ.seed_rows(_item(PQ, "J"), _dec("J", "accept"))[0][:3] == ["J", "J", "reviewed"]
    assert PQ.seed_rows(_item(PQ, "A"), _dec("A", "reject"))[0][:3] == ["A", "", "generic"]


def test_a_decision_the_rulings_do_not_name_is_refused():
    with pytest.raises(ValueError):
        TQ.seed_rows(_item(TQ, "X"), _dec("X", "amend", "Engineering"))
    with pytest.raises(ValueError):                    # "Other" owes a note
        TQ.seed_rows(_item(TQ, "X"), _dec("X", "amend", cc.OTHER_RULING, "  "))
    # a line belongs to ONE publisher, and a reseller never publishes
    for bad in ("", "   ", "JFrog + Planview", "A +", "x" * 121, "two\nlines", "CDW Government", "Dell Marketing LP"):
        with pytest.raises(ValueError):
            cc.parse_publisher(bad)
    assert cc.parse_publisher("  Esri ") == "Esri"
    assert cc.parse_publisher("Notepad++") == "Notepad++"
    assert cc.parse_publisher("Dell Technologies") == "Dell Technologies"   # the maker, not the reseller


class _LiveConn:
    """digital_contract_enrichment / checkbook_master_enrichment / license_family (by
    product line) / the candidate table, as dicts, for the live writers."""

    def __init__(self, master_curated=False):
        self.dce = {"CT1-001-X": {"tech_relevant": True, "curated": False, "curated_note": None}}
        self.cme = {"MA1-040-Z": {"tech_relevant": True}}
        self.master_curated = master_curated
        self.lf = {"IBM SPSS": {"product_line": "IBM SPSS", "family": "IBM SPSS", "slug": "ibm-spss",
                                "curated": False, "is_generic": False, "publisher_basis": "review"},
                   "SPSS": {"product_line": "IBM SPSS", "family": "IBM SPSS", "slug": "ibm-spss",
                            "curated": True, "is_generic": False, "publisher_basis": "review"},
                   "IBM": {"product_line": "IBM", "family": "IBM", "slug": "ibm", "curated": False,
                           "is_generic": False, "publisher_basis": "vendor"}}
        self.cases = {("technology", "CT1-001-X"), ("technology", "MA1-040-Z"), ("publisher", "IBM SPSS")}
        self.writes = []

    async def fetchval(self, sql, *a):
        s = " ".join(sql.split())
        if "to_regclass" in s:
            return True
        if s.startswith("SELECT 1 FROM classification_review_candidate"):
            return 1 if (a[0], a[1]) in self.cases else None
        if s.startswith("SELECT 1 FROM checkbook_master_enrichment"):
            return 1 if a[0] in self.cme else None
        if s.startswith("SELECT 1 FROM license_family WHERE product_line"):
            return 1 if any(r["product_line"] == a[0] for r in self.lf.values()) else None
        if s.startswith("SELECT slug FROM license_family"):
            return next((r["slug"] for r in self.lf.values() if r["family"] == a[0] and r["slug"]), None)
        raise AssertionError(s)

    async def fetch(self, sql, *a):
        s = " ".join(sql.split())
        if "information_schema.columns" in s:
            if a[0] == "license_family":
                return [{"column_name": c} for c in ("family", "product_line", "publisher_basis")]
            return [{"column_name": c} for c in ("contract_id", "tech_relevant")
                    + (("curated", "curated_note") if self.master_curated else ())]
        if s.startswith("SELECT DISTINCT slug FROM license_family"):
            return []
        raise AssertionError(s)

    async def fetchrow(self, sql, *a):
        s = " ".join(sql.split())
        if s.startswith("UPDATE digital_contract_enrichment"):
            row = self.dce.get(a[0])
            if row is None:
                return None
            row.update(tech_relevant=a[1], curated=True, curated_note=a[2])
            self.writes.append(("dce", a[0]))
            return {"contract_id": a[0]}
        if s.startswith("UPDATE checkbook_master_enrichment"):
            assert "curated = true" in s
            self.cme[a[0]].update(tech_relevant=a[1], curated=True)
            self.writes.append(("cme", a[0]))
            return {"contract_id": a[0]}
        raise AssertionError(s)

    async def execute(self, sql, *a):
        s = " ".join(sql.split())
        assert s.startswith("UPDATE license_family SET family") and "WHERE product_line = $1" in s, s
        for r in self.lf.values():
            if r["product_line"] == a[0]:
                if "is_generic = true" in s:
                    r.update(family=a[0], slug=a[1], is_generic=True, curated=True, publisher_basis="")
                else:
                    r.update(family=a[1], slug=a[2], is_generic=False, curated=True, publisher_basis="reviewed")
        self.writes.append(("lf", a[0]))


def test_a_live_decision_writes_one_curated_row_and_is_idempotent():
    conn = _LiveConn()
    d = _dec("CT1-001-X", "amend", "Card acceptance or payment processing")
    first = run(TQ.apply_live(conn, d))
    state = dict(conn.dce["CT1-001-X"])
    second = run(TQ.apply_live(conn, d))
    assert first == second and first["applied"] and first["target"] == "digital_contract_enrichment"
    assert conn.dce["CT1-001-X"] == state and state["tech_relevant"] is False and state["curated"] is True
    assert conn.writes == [("dce", "CT1-001-X")] * 2          # one row, rewritten to the same values
    # publisher: EVERY row of the product line takes the publisher's name and slug; the same
    # decision again leaves the table as it was
    out = run(PQ.apply_live(conn, _dec("IBM SPSS", "amend", "IBM")))
    assert out["applied"] and out["slug"] == "ibm"
    lines = {k: dict(v) for k, v in conn.lf.items()}
    assert lines["IBM SPSS"]["family"] == lines["SPSS"]["family"] == "IBM"
    assert lines["SPSS"]["publisher_basis"] == "reviewed" and lines["IBM"]["publisher_basis"] == "vendor"
    again = run(PQ.apply_live(conn, _dec("IBM SPSS", "amend", "IBM")))
    assert again == out and conn.lf == lines


def test_a_two_publisher_line_stays_its_own_and_a_generic_one_is_marked():
    conn = _LiveConn()
    out = run(PQ.apply_live(conn, _dec("IBM SPSS", "accept")))
    assert out["publisher"] == "IBM SPSS" and conn.lf["SPSS"]["publisher_basis"] == "reviewed"
    out = run(PQ.apply_live(conn, _dec("IBM SPSS", "reject")))
    assert out["generic"] and conn.lf["SPSS"]["is_generic"] and conn.lf["IBM"]["is_generic"] is False


def test_an_id_that_is_not_a_case_is_refused_before_anything_is_written():
    conn = _LiveConn()
    with pytest.raises(ValueError, match="not a technology case"):
        run(TQ.apply_live(conn, _dec("CT1-999-NOPE", "accept")))
    with pytest.raises(ValueError, match="not a publisher case"):
        run(PQ.apply_live(conn, _dec("Oracle", "reject")))
    with pytest.raises(ValueError, match="belongs to one publisher"):
        run(PQ.apply_live(conn, _dec("IBM SPSS", "amend", "IBM + Red Hat")))
    with pytest.raises(ValueError, match="reseller"):
        run(PQ.apply_live(conn, _dec("IBM SPSS", "amend", "CDW Government")))
    assert conn.writes == []


def test_a_checkbook_only_master_is_refused_until_t1_adds_its_curated_column():
    """⚠ TODO(group H T1): write_master_curated is the ONE writer; this fails loudly
    (ValueError -> HTTP 400, and record() rolls the decision back) rather than writing
    tech_relevant alone, which the classifier's next `--force` run would silently undo."""
    conn = _LiveConn(master_curated=False)
    with pytest.raises(ValueError, match="no `curated` column yet"):
        run(TQ.apply_live(conn, _dec("MA1-040-Z", "amend", "Banking or card facility")))
    assert conn.writes == [] and "curated" not in conn.cme["MA1-040-Z"]
    conn = _LiveConn(master_curated=True)
    out = run(TQ.apply_live(conn, _dec("MA1-040-Z", "amend", "Banking or card facility")))
    assert out["applied"] and out["target"] == "checkbook_master_enrichment"
    assert conn.cme["MA1-040-Z"] == {"tech_relevant": False, "curated": True}


# ── the seed PR carries it ───────────────────────────────────────────────────

ex = _load("export_for_cases", "export_review_decisions.py")
pub = sys.modules.get("publishers") or _load("publishers", "modules/publishers.py")


def _plan(q, d, main):
    pending = [{"item_id": d.item_id, "verb": d.verb, "path": q.seed_path,
                "rows": q.seed_rows(_item(q, d.item_id), d), "decided_at": "2026-10-20"}]
    ph = ex.placeholder_for(q.seed_path)
    new, refused, emitted = ex.emit_plan(pending, q.seed_path, ex.seed_keys(main, ph))
    return pending, new, refused, emitted, ph


def test_the_daily_seed_pr_carries_both_queues_and_marks_instead_of_appending_twice():
    assert {TQ.seed_path, PQ.seed_path} <= set(ex.seed_paths())
    assert {TQ.name, PQ.name} <= {q.name for q in ex.seed_backed_queues()}
    assert ex.placeholder_for(TQ.seed_path) is None          # append-only, as every other seed
    main = open(os.path.join(REPO, TQ.seed_path), encoding="utf-8", newline="").read()
    d = _dec("CT1-001-X", "amend", "Water or parking meters")
    pending, new, refused, emitted, ph = _plan(TQ, d, main)
    assert len(new) == 1 and not refused and emitted == pending
    after, before_n, after_n = ex.placed_text(main, new, TQ.seed_path, ph)
    assert after.startswith(main) and after_n == before_n + 1
    assert ex._in_text(TQ, pending[0], after) and not ex._in_text(TQ, pending[0], main)
    assert ex.emit_plan(pending, TQ.seed_path, ex.seed_keys(after))[0] == []


@pytest.mark.parametrize("line,verb,value", [("JFROG and PLANVIEW", "accept", None),
                                              ("Admins Software", "reject", None),
                                              ("GrayKey and Magnet", "amend", "Magnet Forensics")])
def test_a_publisher_decision_replaces_its_lines_review_row_so_the_seed_keeps_one_row(line, verb, value):
    """license_family_publisher.csv holds ONE row per line (test_publishers.py), and an
    undecided line's row is a `review` placeholder: the seed PR REPLACES it in place."""
    main = open(os.path.join(REPO, PQ.seed_path), encoding="utf-8", newline="").read()
    seed = pub.load_seed(os.path.join(REPO, PQ.seed_path))
    assert seed[pub.fold(line)]["basis"] == "review", "the fixture line must be a review placeholder today"
    d = _dec(line, verb, value)
    pending, new, refused, emitted, ph = _plan(PQ, d, main)
    assert len(new) == 1 and not refused, refused
    after, before_n, after_n = ex.placed_text(main, new, PQ.seed_path, ph)
    assert after_n == before_n                                 # replaced, not appended
    changed = [(a, b) for a, b in zip(main.split("\n"), after.split("\n")) if a != b]
    assert len(changed) == 1 and changed[0][1].rstrip("\r") == new[0]
    rows = ex._data_rows(after)
    keys = [pub.fold(r[0]) for r in rows[1:] if r]
    assert len(keys) == len(set(keys)), "two rows for one line"
    assert ex._in_text(PQ, pending[0], after) and not ex._in_text(PQ, pending[0], main)
    # the build reads the decision from the seed: reviewed / generic, never review
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "_tmp_pub_seed.csv")
    try:
        open(path, "w", encoding="utf-8", newline="").write(after)
        got = pub.assign(line, pub.load_seed(path))
    finally:
        os.remove(path)
    want = {"accept": (line, "reviewed"), "reject": (line, "generic"), "amend": (value, "reviewed")}[verb]
    assert got[:2] == want and got[2] is None
    # main now holds it: a second plan appends nothing
    assert ex.emit_plan(pending, PQ.seed_path, ex.seed_keys(after, ph))[0] == []


def test_a_line_the_seed_already_decides_is_never_asked_and_never_given_a_second_row():
    main = open(os.path.join(REPO, PQ.seed_path), encoding="utf-8", newline="").read()
    decided = run(PQ.already_decided(None))
    assert pub.fold("IBM SPSS") in decided                    # basis maker/vendor/classified
    assert pub.fold("JFROG and PLANVIEW") not in decided      # a review placeholder
    pending, new, refused, _e, _ph = _plan(PQ, _dec("IBM SPSS", "amend", "Oracle"), main)
    assert new == [] and refused == [("IBM SPSS", "ibm spss")]


def test_the_status_never_reads_a_placeholder_as_a_conflict():
    rows = ex._data_rows(open(os.path.join(REPO, PQ.seed_path), encoding="utf-8").read())
    ph_rows = [r for r in rows if PQ.placeholder_row(r)]
    assert len(ph_rows) > 10 and not any(PQ.placeholder_row(r) for r in rows if len(r) > 2 and r[2] != "review")
    src = open(os.path.join(API, "modules", "reviewqueue.py"), encoding="utf-8").read()
    assert 'x[0].strip().lower() == key and not placeholder(x)' in src


# ── the family build: the queue's keys and decisions are the build's ─────────



def _load_builder():
    """The builder with its REAL familyslug and publishers (conftest's `modules` is a
    MagicMock, whose fold_key would compare equal to nothing), restored afterwards."""
    mods = sys.modules["modules"]
    saved = {k: getattr(mods, k, None) for k in ("familyslug", "publishers")}
    mods.familyslug = _load("familyslug_for_cases", "modules/familyslug.py")
    mods.publishers = pub
    try:
        return _load("build_license_families_for_cases", "build_license_families.py")
    finally:
        for k, v in saved.items():
            setattr(mods, k, v)


blf = _load_builder()


def test_the_queue_folds_lines_exactly_as_the_build_does():
    for s in ("Accellion/Kiteworks", "  Esri  ArcGIS ", "Elastic Search", "Elasticsearch", "S-Docs",
              "OpenText LiquidOffice", "OpenText Liquid Office", ""):
        assert cc.family_norm(s) == blf.family_key(s) == pub.fold(s), s
        assert cc.slugify(s) == blf.slugify(s)


class _RecordedConn:
    def __init__(self, rows):
        self.rows = rows

    async def fetchval(self, sql, *a):
        return True

    async def fetch(self, sql, *a):
        assert a == ("publisher-cases",)
        return self.rows


def test_the_build_keeps_a_decision_until_its_seed_row_lands():
    rows = [{"item_id": "IBM SPSS", "verb": "amend", "value": "IBM", "note": "", "exported_at": None},
            {"item_id": "Admins Software", "verb": "reject", "value": None, "note": "", "exported_at": None},
            {"item_id": "JFROG and PLANVIEW", "verb": "accept", "value": None, "note": "", "exported_at": None},
            {"item_id": "Old One", "verb": "amend", "value": "Newco", "note": "", "exported_at": "2026-10-19"}]
    got = run(cc.recorded_publisher_rules(_RecordedConn(rows), {"OLDONE"}))
    assert {k: (v["publisher"], v["basis"]) for k, v in got.items()} == {
        "IBMSPSS": ("IBM", "reviewed"), "ADMINSSOFTWARE": ("", "generic"),
        "JFROGANDPLANVIEW": ("JFROG and PLANVIEW", "reviewed")}
    # exported but the box's seed does not decide the line yet (main merged, not deployed)
    got = run(cc.recorded_publisher_rules(_RecordedConn(rows), set()))
    assert got["OLDONE"]["publisher"] == "Newco"
    # each recorded row is one the publisher rules accept
    for k, row in got.items():
        p, basis, reason = pub.assign(row["line"], {k: row})
        assert reason is None and basis in ("reviewed", "generic"), (k, p, basis)
    src = open(os.path.join(API, "build_license_families.py"), encoding="utf-8").read()
    assert "recorded_publisher_rules(" in src and "pseed.update(recorded)" in src
    assert '.get("basis") == "generic"' in src


# ── nothing unreviewed changes a public page ─────────────────────────────────

# Code that READS the candidate table: its owner, and the queues that put each case in
# front of a reviewer. A page, a payload, an MCP tool or a router reading it would publish
# a case nobody decided.
READERS = {"api/modules/classificationcases.py", "api/modules/reviewqueue.py"}
# Internal checks that read it and publish nothing.
CHECKS = {"api/site_consistency.py": "verifies every undecided product line is listed for review"}
# Code that WRITES its own kind and never reads a case back: the builders that fill it
# (INSERT, and DELETE … WHERE kind = its own).
WRITERS = {"api/build_license_families.py": "publisher", "api/apply_tech_rules.py": "technology",
           # owner ruling 5: reviewed assessments that lost their unit (re-home queue)
           "api/modules/assessmentunit.py": "assessment-rehome"}
_READ = re.compile(r"\b(?:FROM|JOIN)\s+classification_review_candidate\b", re.I)
_WRITE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+classification_review_candidate\b", re.I)


def _scan_for_the_table(read=lambda p: open(p, encoding="utf-8", errors="ignore").read()):
    reads, writes = set(), set()
    for top in ("api", "app/app", "app/resources/views", "app/routes"):
        for dirpath, dirs, files in os.walk(os.path.join(REPO, top)):
            dirs[:] = [d for d in dirs if d not in ("tests", "seed", "__pycache__", "vendor", "node_modules")]
            for f in files:
                if f.endswith((".py", ".php")):
                    path = os.path.join(dirpath, f)
                    rel = os.path.relpath(path, REPO)
                    src = read(path)
                    # through the owner's constant: `{cc.TABLE}`, or `{TABLE}` where it is defined
                    src = src.replace("{cc.TABLE}", "classification_review_candidate")
                    if 'TABLE = "classification_review_candidate"' in src:
                        src = src.replace("{TABLE}", "classification_review_candidate")
                    # a DELETE FROM is a write, never a read
                    if _READ.search(re.sub(r"DELETE\s+FROM\s+classification_review_candidate", "", src, flags=re.I)):
                        reads.add(rel)
                    if _WRITE.search(src):
                        writes.add(rel)
    return reads, writes


def test_no_public_surface_reads_the_candidate_table():
    reads, writes = _scan_for_the_table()
    assert reads <= READERS | set(CHECKS), f"only the queue may read classification cases: {sorted(reads - READERS - set(CHECKS))}"
    assert not (reads & set(WRITERS)), f"a builder reads cases back: {sorted(reads & set(WRITERS))}"
    assert writes <= set(WRITERS) | READERS, f"an unexpected writer: {sorted(writes - set(WRITERS) - READERS)}"
    assert "api/build_license_families.py" in writes and READERS <= reads


def test_the_reader_guard_sees_a_new_reader_and_a_builder_that_reads():
    real = lambda p: open(p, encoding="utf-8", errors="ignore").read()
    target = os.path.join(API, "routers", "licenses.py")
    mutated = lambda p: (real(p) + "\nQ = 'SELECT * FROM classification_review_candidate'\n") if p == target else real(p)
    assert "api/routers/licenses.py" in _scan_for_the_table(mutated)[0]
    builder = os.path.join(API, "build_license_families.py")
    mutated = lambda p: (real(p) + "\nQ = 'SELECT item_key FROM classification_review_candidate'\n") if p == builder else real(p)
    assert "api/build_license_families.py" in _scan_for_the_table(mutated)[0]


def test_a_rule_vs_curated_conflict_stays_listed_though_its_id_is_in_the_seed(monkeypatch):
    # Review 2026-10-21: a conflict's id IS in the curated seed (a person curated it as
    # technology), so the seed-settles-it filter hid every conflict case.
    from unittest import mock
    stubs = {"modules": SimpleNamespace(autoload=None, contractkind=mock.MagicMock(),
                                        classificationcases=cc,
                                        techrules=_load("techrules_for_cases", "modules/techrules.py")),
             "postgrex": SimpleNamespace(PostgresModelAsync=mock.MagicMock())}
    with mock.patch.dict(sys.modules, stubs):
        job = _load("apply_tech_rules_for_cases", "apply_tech_rules.py")
    seeded = "CT1-841-20268804141"        # curated technology in contract_enrichment_curated.csv
    assert seeded.lower() in run(TQ.already_decided(None))
    row = {"contract_id": seeded, "curated": True, "contract_title": "Fuel card services", "source": "passport"}
    flips, candidates = job.decide([row], {})
    assert flips == [] and len(candidates) == 1
    case = {"item_key": seeded, "reason": candidates[0]["reason"]}
    plain = {"item_key": seeded, "reason": "banking_card_facility: 'fuel card' but also 'software'"}

    async def cases(conn, kind, keep=(), limit=10000):
        return [case, plain]

    async def no_decisions(conn, name):
        return {}

    monkeypatch.setattr(rq.cc, "cases", cases)
    monkeypatch.setattr(rq, "decisions_for", no_decisions)
    assert run(TQ._rows(None, 200)) == [case], "the conflict is listed; a plain case the seed settles is not"
