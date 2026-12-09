"""Civil Service Reform's Workspace project and its three tasks (owner, 2026-10-20).

- `cs-questions`: the site's questions addressed to you (?waiting=1).
- `queue:exam-no-list`: closed exam windows that never reached a list; a reviewer
  records why. Measured on prod 2026-10-20 with the real fetch: 457 windows (closed a
  year or more ago; 613 closed windows have no list, 156 closed within the year).
- `queue:title-no-spec`: titles in use with no released specification; a reviewer
  records whether one exists. 1,142 titles, Police Officer (21,405 positions) first.
- `people-finding`: who might answer the site's questions, from public records. Admins
  only (2026-10-20; api/tests/test_people_finding.py).
"""
import asyncio
import datetime as dt
import importlib.util
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("_reviewqueue_cs", os.path.join(API, "modules", "reviewqueue.py"))
rq = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rq)
_es = importlib.util.spec_from_file_location("_examschedule_cs", os.path.join(API, "modules", "examschedule.py"))
es = importlib.util.module_from_spec(_es)
_es.loader.exec_module(es)


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_the_project_names_its_three_tasks_in_both_copies():
    for path in (("api", "seed", "workspace_projects.json"), ("app", "resources", "data", "workspace_projects.json")):
        d = json.loads(_read(*path))
        p = next(x for x in d["projects"] if x["slug"] == "civil-service-reform")
        assert [t["key"] for t in p["tasks"]] == ["cs-questions", "queue:exam-no-list", "queue:title-no-spec",
                                                  "queue:title-ladder", "queue:exam-notices", "people-finding"]
        assert p["first_task"] == "cs-questions"
    nav = _read("app", "app", "Custom", "WorkspaceNav.php")
    assert "self::link('cs-questions', 'Questions waiting on you'" in nav
    assert "route('project-site.questions', ['project' => 'civil-service-reform']) . '?waiting=1'" in nav


def test_both_queues_record_a_finding_and_change_nothing_published():
    for name in ("exam-no-list", "title-no-spec"):
        q = rq.REGISTRY[name]
        assert q.kind == "data" and q.record_in_database and q.safe_by_construction
        assert tuple(q.verbs) == (rq.AMEND, rq.DISMISS) and q.amend_values and "unknown" in q.amend_values
        assert q.seed_rows(None, None) == []
    assert rq.ExamNoListQueue.MIN_DAYS_CLOSED == 365, "a younger window is more likely pending than lost"


class _Conn:
    def __init__(self, rows, table=True):
        self.rows, self.table, self.sql = rows, table, ""

    async def fetchval(self, sql, *a):
        return self.table

    async def fetch(self, sql, *a):
        self.sql = sql
        return self.rows


def test_exam_windows_list_the_newest_lost_ones_with_their_notice(monkeypatch):
    import modules
    monkeypatch.setattr(modules, "examschedule", es, raising=False)
    rows = [{"exam_key": "6301", "exam_title": "Correction Officer", "kind": "Open Competitive",
             "opened": dt.date(2024, 9, 3), "closed": dt.date(2024, 10, 29), "title_code": "70410", "days_closed": 721},
            {"exam_key": "3304", "exam_title": "Correction Officer", "kind": "Open Competitive",
             "opened": dt.date(2022, 9, 7), "closed": dt.date(2022, 10, 4), "title_code": None, "days_closed": 1477}]
    c = _Conn(rows)
    items = asyncio.run(rq.REGISTRY["exam-no-list"].fetch(c, limit=10))
    assert "established IS NULL AND closed <= current_date - 365" in c.sql
    assert [i.item_id for i in items] == ["6301-20240903-20241029", "3304-20220907-20221004"], "newest first"
    ev = {e.label: e for e in items[0].evidence}
    assert ev["Notice of Examination"].href == "https://a856-exams.nyc.gov/OASysWeb/noe/20256301000.pdf"
    assert ev["Title"].href == "/t/70410/exams"
    assert asyncio.run(rq.REGISTRY["exam-no-list"].fetch(_Conn([], table=False))) == [], "no table, no items"


def test_titles_list_the_largest_first_from_the_dashboard(tmp_path, monkeypatch):
    f = tmp_path / "dashboard_data.json"
    f.write_text(json.dumps({"analysis": {"missing_specs": [
        {"code": "10251", "title": "CLERICAL ASSOCIATE", "positions": 3000, "people": 3100},
        {"code": "70210", "title": "POLICE OFFICER", "positions": 21405, "people": 23234}]}}))
    q = rq.REGISTRY["title-no-spec"]
    monkeypatch.setattr(q, "PATH", str(f))
    items = asyncio.run(q.fetch(None, limit=10))
    assert [i.item_id for i in items] == ["70210", "10251"]
    assert {e.label: e.value for e in items[0].evidence}["Budgeted positions"] == "21,405"
    # review 2026-11-14 L24: an unreadable file is an ERROR the page and sidebar show, never
    # an empty queue that reads as "nothing to review" while 1,142 titles wait.
    for bad in (None, "{not json", json.dumps({"analysis": {}})):
        path = tmp_path / "missing.json"
        if bad is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(bad)
        monkeypatch.setattr(q, "PATH", str(path))
        with pytest.raises(rq.QueueUnavailable):
            asyncio.run(q.fetch(None))


# ── the promotion ladder's held specifications (2026-12-02) ────────────────────────────────

class _LadderConn:
    def __init__(self, rows):
        self.rows, self.sql = rows, ""

    async def fetchval(self, sql, *a):
        return 1

    async def fetch(self, sql, *a):
        self.sql = sql
        return self.rows


_HELD = {"title_code": "81112", "title": "Principal Park Supervisor", "source_file": "81112.pdf", "lines_of_promotion": "…",
         "ladder_from": "81111 80440", "ladder_to": None, "ladder_from_text": "Park Supervisor (81111) Recreation Supervisor (80440)",
         "ladder_to_text": "None"}


def test_the_ladder_queue_lists_held_specs_and_its_decisions_land_in_the_ranks_seed(monkeypatch):
    q = rq.REGISTRY["title-ladder"]
    assert q.seed_in_git and q.safe_by_construction and not q.record_in_database
    assert q.seed_path == "api/seed/title_promotion_ranks.csv" and not q.amend_values and q.amend_text["placeholder"]
    async def none(conn):
        return frozenset()
    monkeypatch.setattr(q, "already_decided", none)
    c = _LadderConn([_HELD, dict(_HELD, title_code="10001")])
    items = asyncio.run(q.fetch(c))
    assert "WHERE ladder = 'review'" in c.sql and [i.item_id for i in items] == ["81112", "10001"]
    it = items[0]
    assert it.proposal_value == "from 81111, 80440 to none" and [r["side"] for r in it.records] == ["From", "To"]
    d = lambda verb, value=None: rq.Decision(item_id="81112", verb=verb, value=value, note="", actor="pat")
    assert q.seed_rows(it, d(rq.ACCEPT)) == [["81111", "81112", "reviewed", "", "read from the specification by pat", "81112"],
                                             ["80440", "81112", "reviewed", "", "read from the specification by pat", "81112"]]
    assert [r[:3] for r in q.seed_rows(it, d(rq.AMEND, "from 81111 to none"))] == [["81111", "81112", "reviewed"]]
    assert q.seed_rows(it, d(rq.REJECT))[0][:3] == ["81112", "", "no-ladder"], "a rejection is a row, never silence"
    for bad in ("from Park Supervisor", "from 81112", "hello"):
        try:
            asyncio.run(q.on_decision(None, d(rq.AMEND, bad)))
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")
    rows = q.seed_rows(it, d(rq.ACCEPT))
    assert q.in_seed("81112", rq.ACCEPT, rows, want=rows) and not q.in_seed("10001", rq.ACCEPT, rows)
    assert not q.in_seed("81112", rq.AMEND, rows, want=q.seed_rows(it, d(rq.AMEND, "to 81113"))), "a changed answer is not landed"


def test_a_decided_spec_leaves_the_queue_by_the_seeds_decided_for_column():
    q = rq.REGISTRY["title-ladder"]
    assert asyncio.run(q.already_decided(None)) == frozenset(), "the seed holds no reviewed row yet"
    async def decided(conn):
        return frozenset({"81112"})
    q2 = rq.TitleLadderQueue()
    q2.already_decided = decided
    assert asyncio.run(q2.fetch(_LadderConn([_HELD]))) == []
