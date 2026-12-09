"""The review queues' findings from the 2026-11-14 review (and L1/L14 of 2026-11-10).

Each test EXECUTES the code it guards: the real modules, loaded by path (conftest
replaces `modules` with a MagicMock), with the database faked.

  M8   a decision applies the proposal its decider was SHOWN, or nothing (409)
  M6   --mark-exported compares the decision's ANSWER, not only that a row exists
  M10  a queue page filters before it limits
  L22  an org-names answer the normalizer may have applied is never "nothing changed"
  L23  task_answer's schema runs once per process
  L24  one live contract review per person; title-no-spec's file; multi-line notes
"""
import asyncio
import importlib.util
import json
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


rq = _load("reviewqueue_for_findings", "modules/reviewqueue.py")
ta = _load("taskanswers_for_findings", "modules/taskanswers.py")
ex = _load("export_for_findings", "export_review_decisions.py")
uid = _load("useridentity_for_findings", "modules/useridentity.py")


def run(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


def person(pid, *grants):
    return uid.Person(id=pid, email="p@example.org", name="P",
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


def _item(item_id, proposal="ACME CORP", value="111"):
    return rq.Item(queue="q", item_id=item_id, subject=f"subject {item_id}", proposal=proposal,
                   proposal_value=value, confidence="low", why="why")


class _Queue(rq.Queue):
    name, question, kind = "org-vendors", "same?", "data"
    verbs, verb_labels, pair_labels = (rq.ACCEPT, rq.REJECT), {}, ()
    seed_path, seed_in_git, safe_by_construction, open_to_volunteers = "x.csv", True, True, True

    def __init__(self, items):
        self.items = items

    async def fetch(self, conn, limit=50):
        return list(self.items)[:limit]

    async def already_decided(self, conn):
        return frozenset()

    def seed_key(self, item):
        return item.item_id

    async def on_decision(self, conn, decision):
        return None


def _router(monkeypatch, queue, who):
    review = _load("review_for_findings", "routers/review.py")
    recorded, answered = [], []

    async def gate(request, role, scope=None):
        return {"email": "service"}, who

    async def conn():
        return _Conn()

    async def record(conn, name, decision):
        recorded.append(decision)
        return None

    async def nothing(*a, **k):
        return {}

    async def none_set(*a, **k):
        return set()

    async def submit(conn, *args, **kwargs):
        answered.append(kwargs)
        return {"id": 1, "status": "pending"}

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "rq", SimpleNamespace(
        REGISTRY={queue.name: queue}, Decision=rq.Decision, record=record, AMEND=rq.AMEND,
        proposal_sig=rq.proposal_sig, QueueUnavailable=rq.QueueUnavailable,
        decisions_for=nothing, links_for=nothing, history_for=nothing, source_clauses=lambda l: [],
        clean_link_url=lambda u: u))
    monkeypatch.setattr(review, "ta", SimpleNamespace(
        answered_by=none_set, close_pending=none_set, settle_checks=none_set, mine=nothing,
        submit=submit, Invalid=ValueError))
    return review, recorded, answered


REQ = SimpleNamespace(headers={})
REVIEWER = person(5, ("reviewer", None))


# ── M8: the router binds a decision to the proposal the page showed ─────────────

def test_a_decision_on_the_proposal_shown_is_recorded_with_it(monkeypatch):
    item = _item("1")
    review, recorded, _ = _router(monkeypatch, _Queue([item]), REVIEWER)
    out = run(review.record_decision("org-vendors", REQ, {
        "item_id": "1", "verb": "accept", "proposal_sig": rq.proposal_sig(item)}))
    assert not isinstance(out, HTTPException), out.detail
    assert [(d.item_id, d.proposal_sig, d.seen) for d in recorded] == [("1", rq.proposal_sig(item), "111")]


def test_a_decision_on_a_proposal_that_changed_is_a_409_and_records_nothing(monkeypatch):
    shown = _item("1", value="111")
    now = _item("1", value="222")              # a rebuild moved the candidate
    review, recorded, _ = _router(monkeypatch, _Queue([now]), REVIEWER)
    out = run(review.record_decision("org-vendors", REQ, {
        "item_id": "1", "verb": "accept", "proposal_sig": rq.proposal_sig(shown)}))
    assert isinstance(out, HTTPException) and out.status_code == 409, out
    assert "changed since you opened it" in out.detail and recorded == []


def test_a_decision_that_names_no_proposal_or_a_vanished_item_is_refused(monkeypatch):
    review, recorded, _ = _router(monkeypatch, _Queue([_item("1")]), REVIEWER)
    out = run(review.record_decision("org-vendors", REQ, {"item_id": "1", "verb": "accept"}))
    assert isinstance(out, HTTPException) and out.status_code == 400
    out = run(review.record_decision("org-vendors", REQ, {
        "item_id": "9", "verb": "accept", "proposal_sig": "x"}))
    assert isinstance(out, HTTPException) and out.status_code == 409 and recorded == []


def test_a_volunteers_answer_is_bound_the_same_way(monkeypatch):
    shown, now = _item("1", value="111"), _item("1", value="222")
    vol = person(6, ("volunteer", None))
    review, _, answered = _router(monkeypatch, _Queue([now]), vol)
    out = run(review.submit_answer("org-vendors", REQ, {
        "item_id": "1", "verb": "accept", "proposal_sig": rq.proposal_sig(shown)}))
    assert isinstance(out, HTTPException) and out.status_code == 409 and answered == []
    out = run(review.submit_answer("org-vendors", REQ, {
        "item_id": "1", "verb": "accept", "proposal_sig": rq.proposal_sig(now)}))
    assert out["ok"] and answered == [{"proposal_sig": rq.proposal_sig(now)}]


def test_the_sig_follows_the_proposal_text_and_value():
    a = _item("1")
    assert rq.proposal_sig(a) == rq.proposal_sig(_item("1"))
    assert rq.proposal_sig(a) != rq.proposal_sig(_item("1", value="112"))
    assert rq.proposal_sig(a) != rq.proposal_sig(_item("1", proposal="ACME CO"))
    dict_item = _item("2", value={"status": "open", "project": "x"})
    assert rq.proposal_sig(dict_item) == rq.proposal_sig(_item("2", value={"project": "x", "status": "open"}))


class _XwalkConn:
    """One crosswalk row, for MatchQueue.apply_live's SQL guard."""

    def __init__(self, candidate):
        self.row = {"candidate": candidate, "passport": None}

    async def fetchrow(self, sql, *a):
        s = " ".join(sql.split())
        prop = self.row["candidate"] or self.row["passport"]
        if s.startswith("SELECT coalesce"):
            return {"proposed": prop}
        key, accept, note, bound, seen = a
        assert "IS NOT DISTINCT FROM $5::text" in s, "the UPDATE no longer guards on what was seen"
        if bound and prop != seen:
            return None
        self.row.update(passport=prop if accept else None, candidate=None if accept else prop)
        return {"passport_supplier_id": self.row["passport"]}


def test_the_live_apply_refuses_when_the_candidate_moved_after_the_check():
    q = rq.NychaVendorQueue()
    conn = _XwalkConn("222")
    d = rq.Decision(item_id="ACME", verb=rq.ACCEPT, actor="person:5", proposal_sig="s", seen="111")
    with pytest.raises(rq.ProposalChanged) as refused:
        asyncio.run(q.apply_live(conn, d))
    assert getattr(refused.value, "http_status", None) == 409 and conn.row["passport"] is None
    ok = rq.Decision(item_id="ACME", verb=rq.ACCEPT, actor="person:5", proposal_sig="s", seen="222")
    assert asyncio.run(q.apply_live(conn, ok)) == {"applied": True, "linked": "222"}


class _AnswerConn(_Conn):
    def __init__(self, answered_on):
        self.answered_on, self.recorded = answered_on, []

    async def execute(self, sql, *a):
        return "UPDATE 1"

    async def fetchval(self, sql, *a):
        return None

    async def fetch(self, sql, *a):
        return [{"id": 7, "verb": "accept", "value": None, "note": "", "source_url": "",
                 "person_id": 6, "proposal_sig": self.answered_on}]


def test_a_moderator_cannot_accept_an_answer_given_on_another_proposal(monkeypatch):
    monkeypatch.setattr(ta, "_SCHEMA_READY", True)

    async def record(conn, queue, decision):
        conn.recorded.append(decision)

    conn = _AnswerConn("old-sig")
    with pytest.raises(ta.Stale) as stale:
        asyncio.run(ta.decide(conn, "org-vendors:1", "accept", 7, "person:9", record=record,
                              make_decision=rq.Decision, proposal_sig="new-sig", seen="222"))
    assert getattr(stale.value, "http_status", None) == 409 and conn.recorded == []
    conn = _AnswerConn("new-sig")
    asyncio.run(ta.decide(conn, "org-vendors:1", "accept", 7, "person:9", record=record,
                          make_decision=rq.Decision, proposal_sig="new-sig", seen="222"))
    assert [(d.actor, d.proposal_sig, d.seen) for d in conn.recorded] == [("person:6", "new-sig", "222")]


# ── M6: marking compares the answer ──────────────────────────────────────────

M6_CASES = [
    # (queue, item id, verb, the seed holds, the rows THIS decision writes)
    (rq.NychaVendorQueue(), "ACME", rq.ACCEPT, ["ACME", "111", "r"], [["ACME", "222", ""]]),
    (rq.AiCodingQueue(), "Unit", rq.AMEND, ["Unit", "publisher", "Pub", "", "strong", "build-fresh", "", "", ""],
     [["Unit", "publisher", "Pub", "", "no", "", "", "", ""]]),
    (rq.AssessmentRehomeQueue(), "case-1", rq.AMEND, ["case-1", "Line A", "r"], [["case-1", "Line B", "r"]]),
    (rq.LicenseReplacementQueue(), "Unit", rq.AMEND,
     ["Unit", "publisher", "Pub", "", "QGIS", "oss-replacement", "strong", "", "", "", "w"],
     [["Unit", "publisher", "Pub", "", "QGIS", "oss-replacement", "partial", "", "", "", "w"]]),
    (rq.REGISTRY["publisher-cases"], "IBM SPSS", rq.AMEND, ["IBM SPSS", "IBM", "reviewed", "", "w"],
     [["IBM SPSS", "SPSS Inc", "reviewed", "", "w"]]),
    (rq.REGISTRY["tech-scope-cases"], "CT1-001", rq.AMEND,
     ["CT1-001", "0", "", "Workspace review: not technology, under the owner's ruling “A”."],
     [["CT1-001", "0", "", "Workspace review: not technology, under the owner's ruling “B”."]]),
]


@pytest.mark.parametrize("q,iid,verb,held,writes", M6_CASES, ids=lambda v: getattr(v, "name", None))
def test_a_changed_answer_is_not_marked_exported_by_the_older_seed_row(q, iid, verb, held, writes):
    text = ex._csv_line(held) + "\n"
    p = {"item_id": iid, "verb": verb, "rows": writes}
    assert not ex._in_text(q, p, text), f"{q.name}: a changed decision read as already in the seed"
    assert ex.unmarked_rows(q, [p], text) == [iid]
    same = dict(p, rows=[held])
    assert ex._in_text(q, same, text), f"{q.name}: the decision the seed holds is not recognised"


def test_a_note_with_a_line_break_can_be_marked():
    q = rq.REGISTRY["program-names"]
    row = ["x", "X", "system", "x", "first line\nsecond line"]
    text = "# header\r\nslug,name,kind,token,note\r\n" + ex._csv_line(row) + "\r\n"
    assert '"first line\nsecond line"' in ex._csv_line(row), "a line break was emitted unquoted"
    assert ex._in_text(q, {"item_id": "x", "verb": rq.ACCEPT, "rows": [row]}, text)
    assert ex._data_rows(text)[-1] == row


# ── M10: filter, then limit ──────────────────────────────────────────────────

def test_the_queue_page_never_hides_a_waiting_item_behind_settled_ones(monkeypatch):
    items = [_item(str(i)) for i in range(600)]
    q = _Queue(items)
    review, _, _ = _router(monkeypatch, q, REVIEWER)

    async def decisions_for(conn, name):
        return {str(i): {"verb": "accept"} for i in range(595)}     # the first 595 are decided
    review.rq.decisions_for = decisions_for
    out = run(review.list_items("org-vendors", REQ, limit=500))
    ids = [i["item_id"] for i in out["items"]]
    assert {"595", "596", "597", "598", "599"} <= set(ids), "a waiting item was cut by the limit"
    assert all(i["proposal_sig"] for i in out["items"])


def test_the_classification_cases_filter_before_they_limit(monkeypatch):
    q = rq.REGISTRY["tech-scope-cases"]
    asked = []

    async def cases(conn, kind, keep=(), limit=10000):
        asked.append(limit)
        return [{"item_key": f"C{i}", "reason": "", "value": 1} for i in range(10)]

    async def seeded(conn):
        return frozenset(f"c{i}" for i in range(8))                # the 8 largest are settled

    async def nothing(conn, name):
        return {}
    monkeypatch.setattr(rq.cc, "cases", cases)
    monkeypatch.setattr(q, "already_decided", seeded)
    monkeypatch.setattr(rq, "decisions_for", nothing)
    rows = asyncio.run(q._rows(None, 5))
    assert asked == [None] and [r["item_key"] for r in rows] == ["C8", "C9"]


# ── L22: an unconfirmed normalizer call is never "nothing was changed" ───────

def test_a_normalizer_timeout_commits_the_answer_and_says_it_is_unconfirmed(monkeypatch):
    import httpx
    q = rq.OrgNamesQueue()
    monkeypatch.setenv("NORMALIZER_API_KEY", "k")

    async def find(item_id):
        return {"source_text": "Dept of X", "register": {"org_id": "170011021", "core_text": "X"}}
    monkeypatch.setattr(q, "_find", find)
    orgaliases = SimpleNamespace(Refused=ValueError)

    async def add(conn, name, org_id, actor, note):
        return {"added": True}
    orgaliases.add = add
    monkeypatch.setitem(sys.modules, "orgaliases", orgaliases)

    def client_raising(exc):
        class _Client:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **k):
                raise exc
        return _Client

    d = rq.Decision(item_id="abc", verb=rq.ACCEPT, actor="person:5")
    monkeypatch.setattr(httpx, "AsyncClient", client_raising(httpx.ReadTimeout("slow")))
    out = asyncio.run(q.apply_live(None, d))
    assert out["unconfirmed"] is True and out["applied"] is False and "may already have applied" in out["warning"]
    monkeypatch.setattr(httpx, "AsyncClient", client_raising(httpx.ConnectError("down")))
    with pytest.raises(ValueError, match="nothing was changed"):
        asyncio.run(q.apply_live(None, d))


# ── L23: task_answer's DDL once per process ──────────────────────────────────

def test_the_answers_schema_runs_once_per_process(monkeypatch):
    monkeypatch.setattr(ta, "_SCHEMA_READY", False)
    ran = []

    class C:
        async def execute(self, sql, *a):
            ran.append(sql)
    asyncio.run(ta.ensure_schema(C()))
    first = len(ran)
    assert first and any("ALTER TABLE task_answer" in s for s in ran)
    asyncio.run(ta.ensure_schema(C()))
    asyncio.run(ta.ensure_schema(C()))
    assert len(ran) == first, "the ALTERs (ACCESS EXCLUSIVE) ran again"


# ── L24 ──────────────────────────────────────────────────────────────────────

def test_the_one_live_review_index_is_made_only_when_nobody_holds_two():
    cv = _load("contractreviews_for_findings", "modules/contractreviews.py")
    for dupes, created in (([], True), ([{"person_id": 1, "contract_id": "C", "ids": [3, 4]}], False)):
        ran = []

        async def fetch(sql):
            return [] if "pg_indexes" in sql else dupes

        async def execute(sql):
            ran.append(sql)
        assert asyncio.run(cv.ensure_one_live(fetch, execute)) == dupes
        assert bool([s for s in ran if cv.ONE_LIVE_INDEX in s]) is created


class _ReviewConn:
    def __init__(self, other):
        self.other, self.updated = other, False

    async def execute(self, sql, *a):
        return None

    async def fetch(self, sql, *a):
        return [{"x": 1}]                          # the index exists

    async def fetchval(self, sql, *a):
        if "JOIN contract_review o" in sql:
            return self.other
        self.updated = True
        return a[0]


def test_an_older_review_is_not_accepted_beside_the_persons_newer_one():
    q = rq.REGISTRY["contract-reviews"]
    conn = _ReviewConn(other=12)
    with pytest.raises(ValueError, match="another live review"):
        asyncio.run(q.on_decision(conn, rq.Decision(item_id="10", verb=rq.ACCEPT, actor="person:9")))
    assert conn.updated is False
    conn = _ReviewConn(other=None)
    assert asyncio.run(q.on_decision(conn, rq.Decision(item_id="10", verb=rq.ACCEPT, actor="person:9"))) \
        == {"review_id": 10, "status": "accepted"}


# ── L1: the machine credential's queue list ──────────────────────────────────

def test_the_grant_check_reads_queue_names_with_the_machine_credential_alone(monkeypatch):
    review, _, _ = _router(monkeypatch, _Queue([]), None)

    async def editor(request):
        return {"email": "service"}
    monkeypatch.setattr(review, "require_editor", editor)
    out = run(review.queue_names(REQ))
    assert out == {"queues": [{"queue": "org-vendors"}]}
    refused = run(review.list_queues(REQ))
    assert isinstance(refused, HTTPException) and refused.status_code == 403
    src = open(os.path.join(os.path.dirname(API), "app", "app", "Identity", "GrantScopes.php")).read()
    # Since the access model (D11) no grant names a queue, so the writer reads no queue list at all.
    assert "adminReq(" not in src


# ── M8 follow-up: a decision reads ONE item, never the queue's list ──────────

class _NoListQueue(_Queue):
    async def fetch(self, conn, limit=50):
        raise AssertionError("a decision read the whole queue")

    async def item(self, conn, item_id):
        return next((i for i in self.items if i.item_id == item_id), None)


def test_a_decision_and_an_answer_read_only_the_item_they_name(monkeypatch):
    item = _item("1")
    review, recorded, _ = _router(monkeypatch, _NoListQueue([item]), REVIEWER)
    out = run(review.record_decision("org-vendors", REQ, {
        "item_id": "1", "verb": "accept", "proposal_sig": rq.proposal_sig(item)}))
    assert not isinstance(out, HTTPException), out.detail
    review, _, answered = _router(monkeypatch, _NoListQueue([item]), person(6, ("volunteer", None)))
    out = run(review.submit_answer("org-vendors", REQ, {
        "item_id": "1", "verb": "accept", "proposal_sig": rq.proposal_sig(item)}))
    assert out["ok"] and len(answered) == 1


def test_ai_coding_reads_one_unit_for_a_decision(monkeypatch):
    q = rq.AiCodingQueue()
    units = {f"Unit {n}": {"unit_state": "publisher", "publisher": f"Unit {n}", "product_line": "",
                           "verdict": "strong", "kind": "build-fresh", "oss_base": "", "scope_notes": "",
                           "evidence": "", "model": "m"} for n in range(50)}
    calls = []

    async def rows(conn, tier):
        return units if tier == "ai" else {}

    async def candidates_for(conn, line, publisher):
        calls.append(publisher)
        return {"candidates": []}

    batches = []

    async def candidates_for_many(conn, entries):
        batches.append(list(entries))
        return [{"candidates": []} for _ in entries]

    async def nothing(conn, name):
        return {}
    monkeypatch.setattr(q, "_rows", rows)
    monkeypatch.setattr(rq.au, "candidates_for", candidates_for)
    monkeypatch.setattr(rq.au, "candidates_for_many", candidates_for_many)
    monkeypatch.setattr(rq, "decisions_for", nothing)
    listed = asyncio.run(q.fetch(None, limit=10000))
    # The list reads every unit's candidates in ONE batch (2026-11-18: one query per unit,
    # 883 of them, held the Workspace menu and /my for 3.3 s), never per unit.
    assert calls == [] and len(batches) == 1 and len(batches[0]) == 50, \
        "the list ran a candidates query per unit"
    assert ("", "Unit 7") in batches[0]
    one = asyncio.run(q.item(None, "Unit 7"))
    assert calls == ["Unit 7"], "a decision ran the per-unit query for every unit"
    assert rq.proposal_sig(one) == rq.proposal_sig(next(i for i in listed if i.item_id == "Unit 7"))
    assert asyncio.run(q.item(None, "no such unit")) is None


def test_a_moderation_item_reads_its_one_base_item(monkeypatch):
    import datetime
    base = _item("1")

    class Base(_NoListQueue):
        name = "org-vendors"
    monkeypatch.setitem(rq.REGISTRY, "org-vendors", Base([base]))
    answer = {"id": 7, "queue": "org-vendors", "item_id": "1", "person_id": 6, "verb": "accept",
              "value": None, "note": "", "source_url": "", "created_at": datetime.datetime(2026, 11, 14)}

    async def pending(conn):
        return [answer]

    async def none(conn):
        return []
    monkeypatch.setitem(sys.modules, "taskanswers", SimpleNamespace(
        pending=pending, open_checks=none, CHECK_PREFIX="check:"))

    class C:
        async def execute(self, *a):
            return None

        async def fetchval(self, sql, *a):
            return len(a[0]) if a and isinstance(a[0], list) else None

        async def fetch(self, sql, *a):
            return []
    got = asyncio.run(rq.DataAnswersQueue().item(C(), "org-vendors:1"))
    assert got is not None and rq.proposal_sig(got) == rq.proposal_sig(base)


def test_a_stale_org_names_report_is_served_while_one_fetch_renews_it(monkeypatch):
    """Past its 5 minutes the org-names report is served at once and renewed by ONE
    background fetch (2026-11-18: the 2.5 s fetch held the Workspace menu and /my every 5
    minutes); with nothing cached, or past _NAMES_STALE_MAX, the request waits for it."""
    import time
    q = rq.OrgNamesQueue()
    fetched = []

    async def fetch_report():
        fetched.append(1)
        await asyncio.sleep(0)
        rq._NAMES_CACHE.update(at=time.monotonic(), report={"n": len(fetched)})
        return rq._NAMES_CACHE["report"]
    monkeypatch.setattr(q, "_fetch_report", fetch_report)
    monkeypatch.setattr(rq, "_NAMES_CACHE", {"at": 0.0, "report": None, "refreshing": None})

    async def run():
        assert await q._report() == {"n": 1}, "nothing cached: the request fetches"
        assert await q._report() == {"n": 1} and len(fetched) == 1, "fresh: served from the cache"
        rq._NAMES_CACHE["at"] = time.monotonic() - rq._NAMES_TTL - 1
        stale = [await q._report() for _ in range(3)]
        assert stale == [{"n": 1}] * 3, "stale: served at once"
        await rq._NAMES_CACHE["refreshing"]
        assert len(fetched) == 2, "ONE background renewal for three stale reads"
        assert await q._report() == {"n": 2}
        rq._NAMES_CACHE["at"] = time.monotonic() - rq._NAMES_STALE_MAX - 1
        assert await q._report() == {"n": 3}, "too old to serve: the request waits"
        assert await q._report(fresh=True) == {"n": 4}, "a decision always reads a fresh report"
    asyncio.run(run())
