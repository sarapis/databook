"""Organization matching (owner, 2026-10-08): the standard match queue (MatchQueue),
and ONE queue over its sources (OrgMatchingQueue) that keeps each source's seed,
its past decisions and its access. The real modules, with the database stubbed.
"""
import asyncio
import datetime
import importlib.util
import os
import sys
from types import SimpleNamespace

from fastapi import HTTPException

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rq = _load("reviewqueue_for_org_matching", "modules/reviewqueue.py")


class _Row(dict):
    def keys(self):
        return list(super().keys())


NYCHA = [_Row(nycha_vendor_name="MAGNUSSON ARCHITECTURE & PLANNING P.C.", passport_supplier_id=None,
              _candidate="1702378", passport_vendor_name="MAGNUSSON ARCHITECTURE AND PLANNING PC",
              confidence="fuzzy-review", match_score=0.9315),
         _Row(nycha_vendor_name="EXAMPLE FIXTURE VENDOR LLC (NEVER IN A SEED)", passport_supplier_id=None,
              _candidate="1832046", passport_vendor_name="Mimar Architects & Engineers",
              confidence="fuzzy-review", match_score=0.88)]
ORG = [_Row(org_id=170013219, org_name="The Nation", matched_variant="nation", _candidate="555",
            vendor_name="NATION GROUP INC", match_tier="suffix-review", match_score=1.0)]


class _Conn:
    def __init__(self, decided=None):
        self.decided = decided or {}            # queue -> [item_id]

    async def execute(self, *a, **k):
        return None                            # ensure_schema

    async def fetchval(self, *a, **k):
        return None                            # ensure_schema's column check

    async def fetch(self, sql, *args):
        if "FROM review_decision" in sql:
            now = datetime.datetime(2026, 10, 7)
            return [{"item_id": i, "verb": "accept", "value": None, "note": "", "actor": "person:1",
                     "decided_at": now, "exported_at": None} for i in self.decided.get(args[0], [])]
        if "FROM nycha_vendor_crosswalk" in sql:
            assert "candidate_supplier_id AS _candidate" in sql
            return NYCHA
        if "FROM org_vendor_crosswalk" in sql:
            return ORG
        raise AssertionError(sql)


def _run(c):
    return asyncio.run(c)


def test_both_matching_jobs_are_the_standard_match_queue():
    for q in (rq.NychaVendorQueue(), rq.OrgVendorQueue()):
        assert isinstance(q, rq.MatchQueue) and q.safe_by_construction and q.seed_in_git, q.name
    assert rq.NychaVendorQueue.open_to_volunteers is False, 'NYCHA stays with reviewers (owner, 2026-10-08)'
    assert rq.OrgVendorQueue.open_to_volunteers is True


def test_a_nycha_yes_exports_the_candidates_supplier_id_never_the_no_match_marker():
    """⚠⚠ The bug this fixes: the queue read `passport_supplier_id`, which the builder
    leaves NULL for every held match since 2026-08-28, so a YES exported as `-`, a
    recorded NO. Five decisions made on 2026-10-07 waited on exactly this."""
    q = rq.NychaVendorQueue()
    items = {i.item_id: i for i in _run(q.fetch(_Conn()))}
    item = items["MAGNUSSON ARCHITECTURE & PLANNING P.C."]
    assert item.proposal_value == "1702378" and item.proposal == "MAGNUSSON ARCHITECTURE AND PLANNING PC"
    yes = q.seed_rows(item, rq.Decision(item_id=item.item_id, verb=rq.ACCEPT, actor="person:1"))
    assert yes == [["MAGNUSSON ARCHITECTURE & PLANNING P.C.", "1702378", ""]]
    no = q.seed_rows(item, rq.Decision(item_id=item.item_id, verb=rq.REJECT, actor="person:1"))
    assert no[0][1] == "-"
    bare = rq.Item(queue=q.name, item_id="X", subject="X", proposal="", proposal_value=None,
                   confidence="low", why="")
    try:
        q.seed_rows(bare, rq.Decision(item_id="X", verb=rq.ACCEPT, actor="person:1"))
    except ValueError as exc:
        assert "supplier id" in str(exc)
    else:
        raise AssertionError("a YES with no candidate must refuse, never write `-`")


def test_the_merged_queue_lists_every_source_with_its_source_named():
    q = rq.OrgMatchingQueue()
    items = _run(q.fetch(_Conn(), limit=50))
    ids = [i.item_id for i in items]
    assert ids == ["nycha-vendors:MAGNUSSON ARCHITECTURE & PLANNING P.C.", "nycha-vendors:EXAMPLE FIXTURE VENDOR LLC (NEVER IN A SEED)",
                   "org-vendors:170013219"]
    assert all(i.queue == "org-matching" for i in items)
    assert items[0].evidence[0].label == "Source" and items[0].evidence[0].value == "NYCHA vendor"
    assert items[2].evidence[0].value == "Org register"


def test_each_decision_lands_in_its_sources_seed_with_the_sources_own_id():
    q = rq.OrgMatchingQueue()
    items = {i.item_id: i for i in _run(q.fetch(_Conn()))}
    n = items["nycha-vendors:MAGNUSSON ARCHITECTURE & PLANNING P.C."]
    o = items["org-vendors:170013219"]
    assert q.seed_path_for(rq.ACCEPT, n.item_id) == "api/seed/nycha_curated_xwalk.csv"
    assert q.seed_path_for(rq.REJECT, o.item_id) == "api/seed/org_vendor_curated.csv"
    assert q.seed_rows(n, rq.Decision(item_id=n.item_id, verb=rq.ACCEPT, actor="a")) == \
        [["MAGNUSSON ARCHITECTURE & PLANNING P.C.", "1702378", ""]]
    assert q.seed_rows(o, rq.Decision(item_id=o.item_id, verb=rq.REJECT, actor="a")) == [["170013219", "-", ""]]


def test_a_decision_recorded_under_a_sources_old_name_still_settles_the_item():
    q = rq.OrgMatchingQueue()
    conn = _Conn({"nycha-vendors": ["MAGNUSSON ARCHITECTURE & PLANNING P.C."]})
    items = {i.item_id: i for i in _run(q.fetch(conn))}
    settled = _run(q.already_decided(conn))
    assert q.seed_key(items["nycha-vendors:MAGNUSSON ARCHITECTURE & PLANNING P.C."]) in settled
    assert q.seed_key(items["nycha-vendors:EXAMPLE FIXTURE VENDOR LLC (NEVER IN A SEED)"]) not in settled


def test_volunteers_get_only_the_sources_open_to_them():
    q = rq.OrgMatchingQueue()
    assert q.volunteer_item("org-vendors:170013219") is True
    assert q.volunteer_item("nycha-vendors:EXAMPLE FIXTURE VENDOR LLC (NEVER IN A SEED)") is False
    assert q.volunteer_item("no-such-source:1") is False and q.volunteer_item("garbage") is False


def test_the_sources_are_registered_hidden_and_the_merged_queue_listed():
    assert rq.REGISTRY["org-matching"].hidden is False
    assert rq.REGISTRY["nycha-vendors"].hidden is True and rq.REGISTRY["org-vendors"].hidden is True


# ── the router: hidden queues are listed nowhere; volunteers answer per item ────

uid = _load("useridentity_for_org_matching", "modules/useridentity.py")


def _person(pid, *grants):
    return uid.Person(id=pid, email="p@example.org", name="P", grants=[{"role": r, "scope": s} for r, s in grants])


class _Item:
    def __init__(self, item_id):
        self.item_id, self.subject, self.proposal = item_id, f"subject {item_id}", "p"
        self.proposal_value, self.confidence, self.why = "v", "low", "why"
        self.proposed_by, self.source_url = "generator", ""
        self.evidence, self.records, self.record_columns, self.records_note = (), (), (), ""


class _Merged:
    name, question, kind, open_to_volunteers, hidden = "org-matching", "?", "data", True, False
    seed_path, seed_in_git, safe_by_construction = "a + b", True, True
    verbs, verb_labels, pair_labels = ("accept", "reject"), {}, ()

    async def fetch(self, conn, limit=200):
        return [_Item("org-vendors:1"), _Item("nycha-vendors:A")]

    async def item(self, conn, item_id):          # the one item a decision or answer names
        return next((i for i in await self.fetch(conn) if i.item_id == item_id), None)

    async def already_decided(self, conn):
        return set()

    def seed_key(self, item):
        return item.item_id

    def volunteer_item(self, item_id):
        return item_id.startswith("org-vendors:")


class _Hidden(_Merged):
    name, hidden = "org-vendors", True


def _router(monkeypatch, who, submitted):
    review = _load("review_under_test_org_matching", "routers/review.py")

    async def gate(request, role, scope=None):
        return {"email": "service"}, who

    async def conn():
        return SimpleNamespace(close=lambda: asyncio.sleep(0))

    async def empty(*a, **k):
        return {}

    async def submit(conn, *args, **kwargs):
        submitted.append(args)
        return {"id": 1, "status": "pending"}

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "rq", SimpleNamespace(
        proposal_sig=lambda i: "S", QueueUnavailable=LookupError,
        REGISTRY={"org-matching": _Merged(), "org-vendors": _Hidden()}, decisions_for=empty, links_for=empty,
        history_for=empty, source_clauses=lambda l: [], AMEND="amend",
        Decision=lambda **kw: SimpleNamespace(**kw), clean_link_url=lambda u: u))
    monkeypatch.setattr(review, "ta", SimpleNamespace(mine=empty, submit=submit, Invalid=ValueError))
    return review


def _call(c):
    try:
        return asyncio.run(c)
    except HTTPException as exc:
        return exc


REQ = SimpleNamespace(headers={})


def test_a_hidden_source_is_listed_nowhere_and_a_volunteer_counts_only_their_items(monkeypatch):
    review = _router(monkeypatch, _person(5, ("volunteer", None)), [])
    out = _call(review.list_queues(REQ))
    assert [q["queue"] for q in out["queues"]] == ["org-matching"]
    assert out["queues"][0]["awaiting"] == 1, "the NYCHA item is not theirs to answer"
    items = _call(review.list_items("org-matching", REQ))
    assert [i["item_id"] for i in items["items"]] == ["org-vendors:1"]


def test_a_volunteer_cannot_answer_a_nycha_item_and_a_reviewer_sees_both(monkeypatch):
    submitted = []
    review = _router(monkeypatch, _person(5, ("volunteer", None)), submitted)
    out = _call(review.submit_answer("org-matching", REQ, {"proposal_sig": "S", "item_id": "nycha-vendors:A", "verb": "accept"}))
    assert isinstance(out, HTTPException) and out.status_code == 403 and submitted == []
    out = _call(review.submit_answer("org-matching", REQ, {"proposal_sig": "S", "item_id": "org-vendors:1", "verb": "accept"}))
    assert out["ok"] and len(submitted) == 1
    review = _router(monkeypatch, _person(6, ("reviewer", None)), [])
    items = _call(review.list_items("org-matching", REQ))
    assert [i["item_id"] for i in items["items"]] == ["org-vendors:1", "nycha-vendors:A"]
