"""A reviewer limited to one queue is listed only that queue (routers/review.py).

The item and decision endpoints already refuse other queues through
org_admin.gate(request, "reviewer", name); this pins the LIST, which gates on the
role alone and must filter what it returns. Loaded by path with the database and
the queue registry stubbed; `modules` is a MagicMock under conftest.
"""
import asyncio
import importlib.util
import os
import sys
from types import SimpleNamespace

_API = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class _Queue:
    def __init__(self, name):
        self.name, self.question, self.seed_path = name, f"{name}?", ""
        self.seed_in_git, self.safe_by_construction, self.verbs = True, True, ("accept",)

    async def fetch(self, conn, limit=10000):
        return []

    async def already_decided(self, conn):
        return set()

    def seed_key(self, item):
        return item.item_id


class _Conn:
    async def close(self):
        pass


def _listed(monkeypatch, person):
    review = _load("review_under_test", "routers/review.py")
    uid = _load("useridentity_for_scope", "modules/useridentity.py")

    async def gate(request, role, scope=None):
        return {"email": "service"}, person

    async def conn():
        return _Conn()

    async def decisions_for(conn, name):
        return {}
    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "rq", SimpleNamespace(
        proposal_sig=lambda i: "S", QueueUnavailable=LookupError,
        REGISTRY={n: _Queue(n) for n in ("contracts", "program-names", "org-vendors")},
        decisions_for=decisions_for))
    out = asyncio.run(review.list_queues(SimpleNamespace(headers={})))
    return uid, sorted(q["queue"] for q in out["queues"])


def _person(uid, *grants):
    return uid.Person(id=1, email="r@example.org", name="R",
                      grants=[{"role": r, "scope": s} for r, s in grants])


def test_a_manager_is_listed_only_their_projects_queues(monkeypatch):
    """D11: these three queues are all Ops' (contracts is unnamed: the unassigned project)."""
    uid = _load("useridentity_for_scope", "modules/useridentity.py")
    _, listed = _listed(monkeypatch, _person(uid, ("manager", "project:ops")))
    assert listed == ["contracts", "org-vendors", "program-names"]
    _, listed = _listed(monkeypatch, _person(uid, ("manager", "project:digital-services")))
    assert listed == []


def test_an_unscoped_reviewer_and_an_admin_see_every_queue(monkeypatch):
    uid = _load("useridentity_for_scope", "modules/useridentity.py")
    everything = ["contracts", "org-vendors", "program-names"]
    assert _listed(monkeypatch, _person(uid, ("reviewer", None)))[1] == everything
    assert _listed(monkeypatch, _person(uid, ("admin", None)))[1] == everything


def test_the_app_credential_alone_is_refused_every_queue(monkeypatch):
    """review 2026-11-10 L1: with no X-Databook-User the app credential used to be the
    "legacy path", a reviewer of every queue. It is refused now (/review/queue-names is
    the machine credential's list of names)."""
    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as refused:
        _listed(monkeypatch, None)
    assert refused.value.status_code == 403
