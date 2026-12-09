"""The track record and a volunteer's own answers (docs/VOLUNTEER-TRUST-TIERS-PLAN.md
PR 5): modules/taskanswers.track_record over canned rows, and the two
routes' gates in routers/review.py. The rendered pages are
deploy/authentik/dev/checks/track_record.py and the app's PHPUnit tests.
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


ta = _load("taskanswers_for_track", "modules/taskanswers.py")


class _Conn:
    """Answers the two GROUP BYs with canned rows. The SQL's own WHERE
    (superseded excluded) is asserted on the text, since no database runs here."""

    def __init__(self, answers, annotations=None):
        self.answers, self.annotations, self.sql = answers, annotations, []

    async def execute(self, sql, *args):
        pass

    async def fetchval(self, sql, *args):
        return self.annotations is not None             # to_regclass

    async def fetch(self, sql, *args):
        self.sql.append(sql)
        if "annotation_submission" in sql:
            return self.annotations
        return self.answers

    async def close(self):
        pass


def _row(pid, queue, status, n, check=None):
    return {"person_id": pid, "queue": queue, "status": status, "check_result": check, "n": n}


def test_the_record_counts_each_outcome_per_person_per_queue():
    conn = _Conn([
        _row(5, "org-vendors", "accepted", 4), _row(5, "org-vendors", "rejected", 1),
        _row(5, "org-vendors", "pending", 2),
        _row(5, "program-names", "counted", 3), _row(5, "program-names", "counted", 1, "passed"),
        _row(5, "program-names", "counted", 1, "failed"),
        _row(6, "org-vendors", "accepted", 1),
    ])
    out = asyncio.run(ta.track_record(conn))
    assert out[5]["org-vendors"] == {"answers": 7, "accepted": 4, "rejected": 1, "waiting": 2,
                                     "counted": 0, "checks_passed": 0, "checks_failed": 0}
    assert out[5]["program-names"] == {"answers": 5, "accepted": 0, "rejected": 0, "waiting": 0,
                                       "counted": 5, "checks_passed": 1, "checks_failed": 1}
    assert out[6] == {"org-vendors": {"answers": 1, "accepted": 1, "rejected": 0, "waiting": 0,
                                      "counted": 0, "checks_passed": 0, "checks_failed": 0}}
    assert all("status <> 'superseded'" in s for s in conn.sql), \
        "a superseded answer is nobody's judgement and must not count"


def test_contract_notes_join_the_same_record_and_opinions_do_not():
    conn = _Conn([_row(5, "org-vendors", "accepted", 1)], annotations=[
        {"person_id": 5, "status": "accepted", "n": 2},
        {"person_id": 5, "status": "dismissed", "n": 1},
        {"person_id": 5, "status": "pending", "n": 1},
        {"person_id": 7, "status": "rejected", "n": 3},
    ])
    out = asyncio.run(ta.track_record(conn))
    assert out[5]["contract-annotations"]["answers"] == 4
    assert out[5]["contract-annotations"]["rejected"] == 1, "dismissed is not accepted"
    assert out[5]["contract-annotations"]["waiting"] == 1
    assert out[7]["contract-annotations"]["rejected"] == 3
    notes_sql = next(s for s in conn.sql if "annotation_submission" in s)
    assert "kind IN ('correction', 'note')" in notes_sql, \
        "opinions are counted at once and are not a judgement anyone moderated"


def test_no_annotations_table_is_not_an_error():
    out = asyncio.run(ta.track_record(_Conn([_row(5, "org-vendors", "pending", 1)])))
    assert list(out[5]) == ["org-vendors"]


# ── the routes ──────────────────────────────────────────────────────────────

def _router(monkeypatch, who):
    review = _load("review_under_test_track", "routers/review.py")
    gated = []

    async def gate(request, role, scope=None):
        gated.append(role)
        return {"email": "service"}, who

    async def conn():
        return _Conn([])

    async def answers_of(conn, pid):
        return [{"person": pid}]

    async def track_record(conn):
        return {5: {"org-vendors": dict.fromkeys(ta.TRACK_FIELDS, 0)}}

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "ta", SimpleNamespace(
        answers_of=answers_of, track_record=track_record, TRACK_FIELDS=ta.TRACK_FIELDS))
    return review, gated


def _call(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


REQ = SimpleNamespace(headers={})


def test_the_track_record_is_for_admins_and_keyed_by_string_id(monkeypatch):
    review, gated = _router(monkeypatch, SimpleNamespace(id=1))
    out = _call(review.track_record(REQ))
    assert gated == ["admin"]
    assert list(out["people"]) == ["5"], "JSON keys are strings; the app looks people up by id"


def test_my_answers_are_only_my_own(monkeypatch):
    review, gated = _router(monkeypatch, SimpleNamespace(id=9))
    assert _call(review.my_answers(REQ)) == {"answers": [{"person": 9}]}
    assert gated == ["volunteer"]


def test_my_answers_need_a_signed_in_person(monkeypatch):
    review, _ = _router(monkeypatch, None)                 # the legacy basic-auth path
    assert _call(review.my_answers(REQ)).status_code == 403


# ── one person's record, and the dashboard (/my, 2026-10-05) ────────────────

class _SqlConn(_Conn):
    """Records each query and its arguments."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.calls = []

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return await super().fetch(sql, *args)


def test_one_persons_record_is_filtered_in_sql_with_parameters():
    conn = _SqlConn([_row(5, "org-vendors", "accepted", 1)], annotations=[])
    asyncio.run(ta.track_record(conn, person_id=5, since_days=7))
    for sql, args in conn.calls:
        assert "person_id = $1" in sql and "make_interval(days => $2)" in sql, sql
        assert args == (5, 7), "values go as parameters, never into the SQL text"


def test_the_admins_record_of_everyone_has_no_filter():
    conn = _SqlConn([_row(5, "org-vendors", "accepted", 1)], annotations=[])
    asyncio.run(ta.track_record(conn))
    assert all(args == () and "person_id = $" not in sql for sql, args in conn.calls)


# The dashboard's routes (/review/dashboard) are tested in test_my_dashboard.py.
