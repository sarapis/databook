"""Nobody decides their own contribution (routers/review.py record_decision).

docs/VOLUNTEER-ANNOTATION-PLAN.md §4.2 said "A reviewer never decides their own
submission. The API enforces this, not the UI." Until 2026-10-02 nothing did: a
reviewer could accept their own contract note and publish it unchecked. The
queue names the submitter (`Queue.submitted_by`); the router refuses that person
with a 403 before anything is recorded. Loaded by path with the database and the
queue registry stubbed; `modules` is a MagicMock under conftest.
"""
import ast
import asyncio
import importlib.util
import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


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


class _Queue:
    name = "contract-annotations"
    kind = "moderation"
    verbs = ("accept", "reject", "dismiss")

    def __init__(self, submitter):
        self._submitter = submitter

    async def submitted_by(self, conn, item_id):
        return self._submitter

    async def on_decision(self, conn, decision):
        return None


def _decide(monkeypatch, person, submitter, queue=None, answerers=()):
    review = _load("review_under_test_selfdecision", "routers/review.py")
    recorded = []
    queue = queue or _Queue(submitter)

    async def answered_by(conn, qname, item_id):
        return set(answerers)

    async def noop(*args, **kwargs):
        return 0
    monkeypatch.setattr(review, "ta", SimpleNamespace(answered_by=answered_by,
                                                      close_pending=noop, settle_checks=noop))

    async def gate(request, role, scope=None):
        return {"email": "service"}, person

    async def conn():
        return _Conn()

    async def record(conn, name, decision):
        recorded.append((name, decision))

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    # The proposal-binding check (review 2026-11-14 M8) has its own tests
    # (test_review_proposal_binding.py); this file is about who may decide.
    async def shown(conn, q, item_id, sig):
        return SimpleNamespace(item_id=item_id, proposal_value=None)
    monkeypatch.setattr(review, "_shown_item", shown)
    monkeypatch.setattr(review, "actor_of",
                        lambda user, p, payload: f"person:{p.id}" if p else "devin")
    monkeypatch.setattr(review, "rq", SimpleNamespace(
        REGISTRY={queue.name: queue},
        Decision=lambda **kw: SimpleNamespace(**kw),
        record=record))
    payload = {"item_id": "42", "verb": "accept"}
    try:
        out = asyncio.run(review.record_decision(queue.name, SimpleNamespace(headers={}), payload))
    except HTTPException as exc:
        return exc, recorded
    return out, recorded


def _person(pid):
    uid = _load("useridentity_for_selfdecision", "modules/useridentity.py")
    return uid.Person(id=pid, email="r@example.org", name="R", grants=[{"role": "reviewer", "scope": None}])


def test_a_reviewer_cannot_decide_their_own_contribution(monkeypatch):
    out, recorded = _decide(monkeypatch, _person(7), submitter=7)
    assert isinstance(out, HTTPException) and out.status_code == 403, out
    assert recorded == [], "a refused decision must record nothing"


def test_another_reviewer_can(monkeypatch):
    out, recorded = _decide(monkeypatch, _person(8), submitter=7)
    assert out["ok"] is True and len(recorded) == 1


def test_a_generator_item_has_no_submitter_and_is_decided_as_before(monkeypatch):
    out, recorded = _decide(monkeypatch, _person(7), submitter=None)
    assert out["ok"] is True and len(recorded) == 1


def test_every_queue_of_peoples_submissions_names_the_submitter():
    """A moderation queue (kind "moderation": its items are people's
    submissions) that forgot to override submitted_by would silently fall back
    to "nobody submitted this" and let its submitters decide their own."""
    src = open(os.path.join(_API, "modules", "reviewqueue.py")).read()
    tree = ast.parse(src)
    moderation, overriding = set(), set()
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for n in node.body:
            if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "kind" for t in n.targets) \
                    and getattr(n.value, "value", None) == "moderation":
                moderation.add(node.name)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "submitted_by" and node.name != "Queue":
                overriding.add(node.name)
    assert moderation, "no moderation queue found: is the scan reading the right file?"
    assert moderation <= overriding, f"moderation queues without submitted_by: {sorted(moderation - overriding)}"


def test_contract_notes_name_their_submitter_from_the_submission():
    src = open(os.path.join(_API, "modules", "reviewqueue.py")).read()
    body = src[src.index("class ContractAnnotationQueue"):]
    body = body[body.index("async def submitted_by"):]
    body = body[:body.index("\n    async def ") if "\n    async def " in body[10:] else len(body)]
    assert "SELECT person_id FROM annotation_submission WHERE id = $1" in body


class _DataQueue(_Queue):
    name = "program-names"
    kind = "data"
    verbs = ("accept", "reject", "amend")

    def __init__(self):
        super().__init__(None)


def test_a_reviewer_who_answered_a_data_task_does_not_decide_it(monkeypatch):
    """docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.6: a reviewer who ALSO answered the
    item as a volunteer does not decide it."""
    out, recorded = _decide(monkeypatch, _person(7), submitter=None, queue=_DataQueue(), answerers={7, 9})
    assert isinstance(out, HTTPException) and out.status_code == 403 and recorded == []
    out, recorded = _decide(monkeypatch, _person(8), submitter=None, queue=_DataQueue(), answerers={7, 9})
    assert out["ok"] is True and len(recorded) == 1


def test_a_moderator_who_answered_cannot_moderate_the_answers(monkeypatch):
    """The Data answers queue names EVERY volunteer with a pending answer."""
    class _Answers(_Queue):
        name = "data-answers"

        async def submitted_by(self, conn, item_id):
            return {7, 9}
    out, recorded = _decide(monkeypatch, _person(9), submitter=None, queue=_Answers(None))
    assert isinstance(out, HTTPException) and out.status_code == 403 and recorded == []
