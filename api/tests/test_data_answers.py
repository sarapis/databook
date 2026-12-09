"""Volunteers answer data tasks (docs/VOLUNTEER-TRUST-TIERS-PLAN.md PR 3):
routers/review.py's volunteer paths, with the database and the queue registry
stubbed. The full round trip (answer, moderate, decision credited to the
volunteer) is deploy/authentik/dev/checks/data_answers.py.
"""
import ast
import asyncio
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


uid = _load("useridentity_for_answers", "modules/useridentity.py")


def person(pid, *grants):
    return uid.Person(id=pid, email="p@example.org", name="P",
                      grants=[{"role": r, "scope": s} for r, s in grants])


class _Conn:
    async def close(self):
        pass


class _Item:
    def __init__(self, item_id):
        self.item_id, self.subject, self.proposal = item_id, f"subject {item_id}", "p"
        self.proposal_value, self.confidence, self.why = "v", "low", "why"
        self.proposed_by, self.source_url = "generator", ""
        self.evidence, self.records, self.record_columns, self.records_note = (), (), (), ""


class _Q:
    seed_path, seed_in_git, safe_by_construction = "x.csv", True, True
    verbs, verb_labels, pair_labels, kind = ("accept", "reject", "amend"), {}, (), "data"

    def __init__(self, name, open_to_volunteers):
        self.name, self.question, self.open_to_volunteers = name, f"{name}?", open_to_volunteers

    async def fetch(self, conn, limit=200):
        return [_Item("1"), _Item("2"), _Item("3")]

    async def item(self, conn, item_id):          # the one item a decision or answer names
        return next((i for i in await self.fetch(conn) if i.item_id == item_id), None)

    async def already_decided(self, conn):
        return {"3"}                        # item 3 is in the seed

    def seed_key(self, item):
        return item.item_id


def _router(monkeypatch, who, submitted=None):
    review = _load("review_under_test_answers", "routers/review.py")
    submitted = submitted if submitted is not None else []

    async def gate(request, role, scope=None):
        return {"email": "service"}, who

    async def conn():
        return _Conn()

    async def decisions_for(conn, name):
        return {"2": {"verb": "accept", "actor": "person:99"}}     # item 2 is decided

    async def links_for(conn, name):
        return {"1": [{"url": "https://lead", "actor": "person:99"}]}

    async def history_for(conn, name):
        return {"2": [{"verb": "accept", "actor": "person:99"}]}

    async def mine(conn, name, pid):
        return {}

    async def submit(conn, *args, **kwargs):
        submitted.append(args)
        return {"id": 1, "status": "pending", "created_at": "now"}

    rq = SimpleNamespace(
        proposal_sig=lambda i: "S", QueueUnavailable=LookupError,
        REGISTRY={"org-vendors": _Q("org-vendors", True), "nycha-vendors": _Q("nycha-vendors", False)},
        decisions_for=decisions_for, links_for=links_for, history_for=history_for,
        source_clauses=lambda links: [], AMEND="amend", record=lambda *a, **k: None,
        Decision=lambda **kw: _decision(**kw),
        clean_link_url=lambda u: u if u.startswith(("http://", "https://")) else "")
    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "rq", rq)
    monkeypatch.setattr(review, "ta", SimpleNamespace(mine=mine, submit=submit, Invalid=ValueError))
    return review, submitted


def _decision(**kw):
    if kw["verb"] == "amend" and kw.get("value") is None:
        raise ValueError("an amend decision must carry a value")
    return SimpleNamespace(**kw)


def _call(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


REQ = SimpleNamespace(headers={})
VOL = person(5, ("volunteer", None))


def test_a_volunteer_is_listed_only_the_queues_open_to_volunteers(monkeypatch):
    review, _ = _router(monkeypatch, VOL)
    out = _call(review.list_queues(REQ))
    assert [q["queue"] for q in out["queues"]] == ["org-vendors"]
    assert out["queues"][0]["mode"] == "answer"
    assert out["queues"][0]["awaiting"] == 1, "item 1 only: 2 is decided, 3 is in the seed"


def test_a_volunteer_sees_only_unsettled_items_and_none_of_the_reviewers_trail(monkeypatch):
    review, _ = _router(monkeypatch, VOL)
    out = _call(review.list_items("org-vendors", REQ))
    assert out["mode"] == "answer"
    assert [i["item_id"] for i in out["items"]] == ["1"]
    item = out["items"][0]
    assert item["links"] == [] and item["history"] == [] and item["decision"] is None, \
        "a volunteer must not see reviewers' links, history or decisions (they name people)"


def test_a_volunteer_is_refused_a_queue_not_open_to_volunteers(monkeypatch):
    review, submitted = _router(monkeypatch, VOL)
    assert _call(review.list_items("nycha-vendors", REQ)).status_code == 403
    out = _call(review.submit_answer("nycha-vendors", REQ, {"proposal_sig": "S", "item_id": "1", "verb": "accept"}))
    assert out.status_code == 403 and submitted == []


def test_a_reviewer_still_decides_and_sees_everything(monkeypatch):
    review, _ = _router(monkeypatch, person(6, ("reviewer", None)))
    out = _call(review.list_items("org-vendors", REQ))
    assert out["mode"] == "decide" and [i["item_id"] for i in out["items"]] == ["1", "2", "3"]
    out = _call(review.submit_answer("org-vendors", REQ, {"proposal_sig": "S", "item_id": "1", "verb": "accept"}))
    assert out.status_code == 409, "a reviewer decides directly; an answer from them is refused"


def test_an_answer_is_recorded_and_is_not_a_decision(monkeypatch):
    review, submitted = _router(monkeypatch, VOL)
    out = _call(review.submit_answer("org-vendors", REQ, {
        "proposal_sig": "S", "item_id": "1", "verb": "accept", "note": " same EIN ", "source_url": "https://example.org/x"}))
    assert out["ok"] is True and len(submitted) == 1
    queue, item_id, pid, verb, value, note, source = submitted[0]
    assert (queue, item_id, pid, verb, value, note, source) == \
        ("org-vendors", "1", 5, "accept", None, "same EIN", "https://example.org/x")


def test_answers_are_validated_like_decisions(monkeypatch):
    review, submitted = _router(monkeypatch, VOL)
    cases = [
        ({"proposal_sig": "S", "item_id": "2", "verb": "accept"}, 409),                          # decided
        ({"proposal_sig": "S", "item_id": "3", "verb": "accept"}, 409),                          # in the seed
        ({"proposal_sig": "S", "item_id": "9", "verb": "accept"}, 404),                          # no such item
        ({"proposal_sig": "S", "item_id": "1", "verb": "dismiss"}, 400),                         # not this queue's verb
        ({"proposal_sig": "S", "item_id": "1", "verb": "amend"}, 400),                           # amend needs a value
        ({"proposal_sig": "S", "item_id": "1", "verb": "accept", "source_url": "javascript:alert(1)"}, 400),
    ]
    for payload, status in cases:
        out = _call(review.submit_answer("org-vendors", REQ, payload))
        assert isinstance(out, HTTPException) and out.status_code == status, (payload, out)
    assert submitted == []


def test_answering_needs_a_signed_in_person(monkeypatch):
    review, submitted = _router(monkeypatch, None)        # the legacy path
    assert _call(review.submit_answer("org-vendors", REQ, {"proposal_sig": "S", "item_id": "1", "verb": "accept"})).status_code == 403


def test_only_the_safe_by_construction_queues_open_first():
    """Decision 10: program-names and org-vendors open; nycha-vendors waits.
    org-matching (2026-10-08) merges org-vendors and nycha-vendors and opens PER
    SOURCE (OrgMatchingQueue.volunteer_item): a volunteer sees org-vendors' items and
    never NYCHA's (owner: reviewers only). license-replacements opened 2026-10-21
    (docs/OPPORTUNITIES-PLAN.md ruling 3: anyone signed in contributes, moderated
    unless trusted); its answers are moderated in Data answers like the others."""
    src = open(os.path.join(_API, "modules", "reviewqueue.py")).read()
    opened = set()
    for node in ast.parse(src).body:
        if isinstance(node, ast.ClassDef):
            attrs = {t.id: n.value.value for n in node.body if isinstance(n, ast.Assign)
                     for t in n.targets if isinstance(t, ast.Name) and isinstance(n.value, ast.Constant)}
            if attrs.get("open_to_volunteers") is True:
                opened.add(attrs["name"])
    assert opened == {"program-names", "org-vendors", "org-matching", "license-replacements", "ai-coding"}, opened


# ── trusted volunteers (PR 4: §3.3-3.4) ─────────────────────────────────────

def test_a_members_answer_waits_and_a_legacy_queue_trust_opens_nothing(monkeypatch):
    """D8: trusted is dropped. A legacy trusted@<queue> row (the accounts DB refuses new ones)
    reads as nothing, and an ordinary contributor's answer waits for a Manager."""
    review, submitted, counted = _router_trusted(monkeypatch, VOL)
    out = _call(review.submit_answer("org-vendors", REQ, {"proposal_sig": "S", "item_id": "1", "verb": "accept"}))
    assert out["counted"] is False and counted == [] and len(submitted) == 1
    assert not TRUSTED.may("trusted", "org-vendors") and not TRUSTED.may("reviewer", "nycha-vendors")


def _router_trusted(monkeypatch, who):
    review, submitted = _router(monkeypatch, who)
    counted = []

    async def count_directly(conn, *args, **kwargs):
        counted.append(args)
        return {"id": 2, "status": "counted", "spot_check": False, "created_at": "now"}
    review.ta.count_directly = count_directly
    return review, submitted, counted


TRUSTED = person(7, ("trusted", "org-vendors"))


def test_trust_is_per_queue(monkeypatch):
    """Trusted for org-vendors only: on another open queue their answer waits."""
    review, _, _ = _router_trusted(monkeypatch, person(7, ("trusted", "nycha-vendors")))
    out = _call(review.list_items("org-vendors", REQ))
    assert out["trusted"] is False


def test_trust_never_reaches_a_moderation_queue():
    review = _load("review_under_test_trust_kind", "routers/review.py")
    q = SimpleNamespace(name="data-answers", kind="moderation", open_to_volunteers=False)
    assert review._trusted(person(7, ("trusted", "data-answers")), q) is False
    assert review._mode(person(7, ("trusted", "data-answers")), q) is None


def test_the_spot_check_rate_is_a_bounded_setting(monkeypatch):
    ta = _load("taskanswers_under_test", "modules/taskanswers.py")
    for raw, want in ((None, 0.1), ("0.25", 0.25), ("7", 1.0), ("-1", 0.0), ("nonsense", 0.1)):
        if raw is None:
            monkeypatch.delenv("SPOT_CHECK_RATE", raising=False)
        else:
            monkeypatch.setenv("SPOT_CHECK_RATE", raw)
        assert ta.spot_check_rate() == want, (raw, ta.spot_check_rate())


def test_every_data_queue_decision_closes_waiting_answers_and_settles_checks():
    src = open(os.path.join(_API, "routers", "review.py")).read()
    body = src[src.index("async def record_decision"):src.index('@router.post("/queues/{name}/answers")')]
    tx = body[body.index("async with conn.transaction():"):]
    assert 'if getattr(q, "kind", "data") == "data":' in tx
    assert "await ta.close_pending(conn, q.name, item_id)" in tx
    assert "await ta.settle_checks(conn, q.name, item_id, verb, decision.value, actor)" in tx


class _CheckConn:
    """Records settle_checks' UPDATEs; answers its SELECT with the given open checks."""
    def __init__(self, rows):
        self.rows, self.results = rows, []

    async def execute(self, sql, *args):
        if sql.startswith("UPDATE task_answer SET check_result"):
            self.results.append(args[1])

    async def fetch(self, sql, *args):
        return self.rows


def _settle(answer_verb, answer_value, verb, value):
    ta = _load("taskanswers_settle", "modules/taskanswers.py")
    conn = _CheckConn([{"id": 1, "verb": answer_verb, "value": answer_value, "person_id": 7}])

    async def _noop(c):
        return None
    ta.ensure_schema = _noop
    asyncio.run(ta.settle_checks(conn, "ai-coding", "x", verb, value, "person:9"))
    return conn.results


def test_a_reviewer_confirming_an_accept_passes_the_spot_check_whatever_the_form_posted():
    # Review 2026-11-14 M9: the decision form always posts its amend <select>, so the
    # reviewer's ACCEPT carries a value the volunteer's ACCEPT (stored NULL) never had.
    assert _settle("accept", None, "accept", "strong") == ["passed"]
    assert _settle("reject", None, "reject", "strong") == ["passed"]
    assert _settle("accept", None, "reject", None) == ["failed"]
    # An amend still has to agree on its value.
    assert _settle("amend", "strong", "amend", "strong") == ["passed"]
    assert _settle("amend", "strong", "amend", "no") == ["failed"]
