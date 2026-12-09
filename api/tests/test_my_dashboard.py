"""/my by project (owner, 2026-10-08): the rules RUN. modules/mydashboard.py decides
a person's standing in a project, which three items come first (by deadline) and
how each of their past actions reads (with its status); routers/review.py's
/review/dashboard assembles them in one payload, every part degrading on its own.
The rendered page is the app's tests/Feature/MyDashboardTest.php.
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


md = _load("mydashboard_under_test", "modules/mydashboard.py")
uid = _load("useridentity_for_dashboard", "modules/useridentity.py")
wp = _load("workspaceprojects", "modules/workspaceprojects.py")
DS, MAINT = "digital-services", "ops"
TODAY = datetime.date(2026, 10, 8)


def person(pid, *grants):
    return uid.Person(id=pid, email="p@example.org", name="P",
                      grants=[{"role": r, "scope": s} for r, s in grants])


# ── standing ────────────────────────────────────────────────────────────────

def test_standing_is_the_persons_level_in_that_project():
    """docs/ACCESS-MODEL-PLAN.md §4.2: Project admin > Manager ("reviewer") > Member ("access")."""
    assert md.standing(person(1, ("admin", None)), MAINT, wp) == "project-admin", "an admin is every level"
    p = person(1, ("ai", None), ("manager", f"project:{DS}"))
    assert md.standing(p, DS, wp) == "reviewer"
    assert md.standing(p, MAINT, wp) is None, "a project grant never reaches another project"
    assert md.standing(person(1, ("project-admin", f"project:{DS}")), DS, wp) == "project-admin"
    a = person(1, ("member", f"project:{MAINT}"))
    assert md.standing(a, MAINT, wp) == "access" and md.standing(a, DS, wp) is None
    assert md.standing(person(1, ("moderator", None)), DS, wp) is None, "a Moderator holds no project level"
    assert md.standing(person(1), DS, wp) is None


# ── do next ─────────────────────────────────────────────────────────────────

# Opportunities entries (modules/opportunities), as the list serves them: Do next reads
# the one list the Workspace's Opportunities task reads (docs/OPPORTUNITIES-PLAN.md step 6).
def _e(kind, eid, date, months, title="", basis=None, vendor=""):
    return {"kind": kind, "id": eid, "title": title, "vendor": {"name": vendor} if vendor else None,
            "decision": {"date": date, "months_away": months,
                         "basis": basis or ("contract end date" if kind == "renewal" else "responses due")}}


ENTRIES = [
    _e("upcoming", "S1", "2026-12-01", 1.8, "Far away"),
    _e("upcoming", "S2", "2026-10-01", -0.2, "Past due"),
    _e("upcoming", "S3", None, 0.0, "Planned", basis="planned: PASSPort's planned date has passed, release pending"),
    _e("upcoming", "S4", "2026-10-12", 0.1, "Soon"),
    _e("renewal", "CT1-1", "2026-09-30", -0.3, "Ended"),
    _e("renewal", "CT1-2", "2026-10-10", 0.1, "Ends soonest"),
    _e("renewal", "CT1-3", "2026-10-09", 0.03, "Reviewed already"),
    _e("renewal", "CT1-4", "2026-12-31", 2.8, "", vendor="ACME"),
    _e("renewal", "CT1-5", "2027-06-01", 7.8, "In the planning window"),
]


def WINDOW(e):
    m = e["decision"]["months_away"]
    return m is not None and 6 <= m <= 12


QUEUES = [
    {"queue": "program-names", "kind": "data", "mode": "answer", "awaiting": 4,
     "next": [{"item_id": "p1", "subject": "Fair Fares"}, {"item_id": "p2", "subject": "SNAP"}]},
    {"queue": "contract-annotations", "kind": "moderation", "mode": "decide", "awaiting": 9,
     "next": [{"item_id": "m1", "subject": "a moderation item"}]},
    {"queue": "license-replacements", "kind": "data", "mode": "decide", "awaiting": 0, "next": []},
]


def test_do_next_puts_the_planning_window_first_then_the_soonest_and_caps_at_three():
    dated = md.opportunity_items(ENTRIES, TODAY, skip={("renewal", "CT1-3")}, planning=WINDOW)
    out = md.do_next(dated, md.queue_items(QUEUES))
    assert [i["id"] for i in out] == ["CT1-5", "CT1-2", "S4"], "the planning window first, then the soonest; three"
    assert all(i["task"] == "opportunities" and i["kind"] == "opportunity" and i["verb"] == "Research" for i in out)
    assert [i["deadline_kind"] for i in out] == ["ends", "ends", "due"] and out[0]["planning"] is True
    assert [i["entry_kind"] for i in out] == ["renewal", "renewal", "upcoming"]


def test_do_next_leaves_out_what_cannot_be_acted_on():
    items = md.opportunity_items(ENTRIES, TODAY, skip={("upcoming", "S4")})
    assert [i["id"] for i in items] == ["S1", "CT1-2", "CT1-3", "CT1-4", "CT1-5"], \
        "past, without a decision date, and already worked are out"
    assert items[3]["title"] == "ACME", "no title: the vendor"


def test_queue_items_only_fill_what_deadlines_leave():
    out = md.do_next(md.opportunity_items(ENTRIES[:1], TODAY), md.queue_items(QUEUES))
    assert [i["id"] for i in out] == ["S1", "p1", "p2"]
    assert all(i["kind"] == "queue" and i["verb"] == "Answer" for i in out[1:])
    assert not any(i["id"] == "m1" for i in md.queue_items(QUEUES)), "moderation is not a do-next item"


# ── recent activity ─────────────────────────────────────────────────────────

def test_each_sources_status_maps_to_one_of_three_pills():
    assert md.answer_status({"status": "accepted"}) == md.LIVE
    assert md.answer_status({"status": "counted"}) == md.LIVE
    assert md.answer_status({"status": "counted", "check_result": "failed"}) == md.NOT_ACCEPTED
    assert md.answer_status({"status": "pending"}) == md.WAITING
    assert md.answer_status({"status": "rejected"}) == md.NOT_ACCEPTED
    for s, want in (("accepted", md.LIVE), ("counted", md.LIVE), ("pending", md.WAITING),
                    ("rejected", md.NOT_ACCEPTED), ("dismissed", md.NOT_ACCEPTED), ("voided", md.NOT_ACCEPTED)):
        assert md.annotation_status({"status": s}) == want, s
    for s, want in (("accepted", md.LIVE), ("pending", md.WAITING), ("rejected", md.NOT_ACCEPTED),
                    ("dismissed", md.NOT_ACCEPTED), ("voided", md.NOT_ACCEPTED)):
        assert md.review_status({"status": s}) == want, s
    ev = {"verb": "accept", "value": None}
    assert md.decision_status(ev, {"verb": "accept", "value": None}) == md.LIVE
    assert md.decision_status(ev, None) == md.LIVE
    assert md.decision_status(ev, {"verb": "reject", "value": None}) == md.NOT_ACCEPTED, "overturned"


def test_activity_lines_say_what_was_done():
    assert md.decision_text("org-matching", "accept", "ROBINSON'S INDUSTRIAL GAS") == \
        "Matched ROBINSON'S INDUSTRIAL GAS to its PASSPort record"
    assert md.decision_text("nycha-vendors", "reject", "DK CONNECTIONS") == "Recorded DK CONNECTIONS as no match"
    assert md.decision_text("program-names", "amend", "SNAP", "system") == "Classified SNAP as system"
    assert md.decision_text("new-queue", "accept", "X", verb_label="Yes") == "Yes: X"
    assert md.annotation_text({"target_kind": "solicitation", "target_id": "E1", "kind": "correction",
                               "label": "Current contract"}, {"E1": "Cloud hosting"}) == \
        "Corrected the current contract for solicitation Cloud hosting"
    assert md.annotation_text({"target_kind": "contract", "target_id": "CT1-9", "kind": "note"}) == \
        "Added a note on contract CT1-9"


def test_activity_is_newest_first_and_capped():
    items = [{"at": f"2026-10-0{d}T00:00:00+00:00", "text": str(d)} for d in range(1, 8)] + [{"at": None}]
    assert [i["text"] for i in md.activity(items)] == ["7", "6", "5", "4", "3"]


# ── the route ───────────────────────────────────────────────────────────────

class _Conn:
    async def close(self):
        pass

    async def fetchval(self, sql, *args):
        return True


OPPS = {"entries": ENTRIES, "counts": {"total": 1282, "renewal": 1236, "upcoming": 46, "planning_window": 99}}


def _router(monkeypatch, who, opps=None, mine=None, fail=()):
    review = _load("review_under_test_my_dashboard", "routers/review.py")
    seen = {}

    async def gate(request, role, scope=None):
        seen["role"] = role
        return {"email": "service"}, who

    async def conn():
        return _Conn()

    async def queue_rows(conn, person, next_n=0, subjects=None):
        seen["next_n"] = next_n
        subjects["org-matching"] = {"nycha-vendors:7": "ROBINSON'S"}
        return [dict(q, by_project={DS: 2, MAINT: 1}) if q["kind"] == "moderation" else q for q in QUEUES]

    async def part(value, name):
        if name in fail:
            raise RuntimeError("down")
        return value

    async def my_rows(conn, p):
        seen["mine_for"] = p.id
        return mine or {"answers": [], "annotations": [], "reviews": [], "decisions": [], "evidence": []}

    async def open_checks(conn):
        return [{"queue": "program-names"}] * 3

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "_queue_rows", queue_rows)
    monkeypatch.setattr(review, "_opportunities", lambda: part(opps, "opportunities"))
    monkeypatch.setattr(review, "_my_rows", my_rows)
    monkeypatch.setattr(review, "wp", wp)
    monkeypatch.setattr(review, "md", md)
    reg = {"data-answers": SimpleNamespace(name="data-answers", kind="moderation"),
           "contract-annotations": SimpleNamespace(name="contract-annotations", kind="moderation"),
           "program-names": SimpleNamespace(name="program-names", kind="data", verb_labels={}),
           "org-matching": SimpleNamespace(name="org-matching", kind="data", verb_labels={},
                                           sources={"nycha-vendors": None})}
    monkeypatch.setattr(review, "rq", SimpleNamespace(REGISTRY=reg))
    monkeypatch.setattr(review, "ta", SimpleNamespace(open_checks=open_checks))
    return review, seen


def _call(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


REQ = SimpleNamespace(headers={})


def test_the_dashboard_needs_a_signed_in_person(monkeypatch):
    review, _ = _router(monkeypatch, None)
    assert _call(review.dashboard(REQ)).status_code == 403


def test_the_dashboard_is_the_persons_own_and_counts_by_project(monkeypatch):
    who = person(5, ("volunteer", None), ("reviewer", f"project:{DS}"))
    review, seen = _router(monkeypatch, who, opps=OPPS)
    out = _call(review.dashboard(REQ))
    assert seen["role"] == "volunteer" and seen["next_n"] == 3 and seen["mine_for"] == 5
    # The Opportunities task's count IS the list's (opportunities.counts over the same entries).
    assert out["tasks"] == {"opportunities": {"count": 1282, "unit": "entries", "renewal": 1236,
                                              "upcoming": 46, "planning_window": 99}}
    assert out["projects"][DS]["standing"] == "reviewer"
    assert out["projects"][MAINT]["standing"] is None
    # A project reviewer moderates contract notes in their project only (#708).
    assert out["projects"][DS]["moderates"] and out["projects"][DS]["moderation"] == 2
    assert not out["projects"][MAINT]["moderates"] and out["projects"][MAINT]["moderation"] is None
    assert len(out["do_next"]) == 3
    assert out["open_checks"] == 0, "a project moderator counts only the spot checks in their projects"


def test_a_part_that_fails_degrades_alone(monkeypatch):
    review, _ = _router(monkeypatch, person(5, ("volunteer", None)), opps=OPPS, fail={"opportunities"})
    out = _call(review.dashboard(REQ))
    assert out["open_checks"] is None, "spot checks are counted only for whoever confirms them"
    assert out["tasks"] == {"opportunities": None}, "unknown, never a zero"
    assert [i["kind"] for i in out["do_next"]] == ["queue", "queue"], "the queues still fill Do next"


def test_activity_merges_every_source_and_lists_a_counted_answer_once(monkeypatch):
    ts = lambda d: datetime.datetime(2026, 10, d, tzinfo=datetime.timezone.utc)
    mine = {
        "answers": [{"queue": "org-matching", "item_id": "nycha-vendors:7", "verb": "accept", "value": None,
                     "status": "counted", "check_result": None, "created_at": ts(7).isoformat()}],
        "decisions": [  # the same counted answer, recorded as a decision under the source's name
                      {"queue": "nycha-vendors", "item_id": "7", "verb": "accept", "value": None,
                       "decided_at": ts(7), "current_verb": "accept", "current_value": None},
                      {"queue": "program-names", "item_id": "p9", "verb": "accept", "value": None,
                       "decided_at": ts(3), "current_verb": "reject", "current_value": None},
                      # an earlier decision on the same item: one line, the newest
                      {"queue": "program-names", "item_id": "p9", "verb": "reject", "value": None,
                       "decided_at": ts(2), "current_verb": "reject", "current_value": None}],
        "annotations": [{"target_kind": "solicitation", "target_id": "S4", "kind": "correction",
                         "label": "Current contract", "status": "pending", "check_result": None,
                         "created_at": ts(6).isoformat()}],
        "reviews": [{"contract_id": "CT1-2", "status": "rejected", "created_at": ts(5)}],
        "evidence": [{"epin": "S1", "saved_at": ts(4)}],
    }
    review, _ = _router(monkeypatch, person(5, ("volunteer", None)), opps=OPPS, mine=mine)
    out = _call(review.dashboard(REQ))["activity"]
    # Everything on a contract or a solicitation is the Opportunities task's (step 6).
    assert [(a["task"], a["status"]) for a in out] == [
        ("queue:org-matching", "live"), ("opportunities", "waiting"), ("opportunities", "not_accepted"),
        ("opportunities", None), ("queue:program-names", "not_accepted")]
    assert out[0]["text"] == "Matched ROBINSON'S to its PASSPort record"
    assert out[1]["text"] == "Corrected the current contract for solicitation Soon"
    assert out[3]["text"] == "Saved evidence for solicitation Far away"


def test_a_folded_queues_work_is_its_tasks(monkeypatch):
    """A decision in a queue the assessments task folds is that task's (workspaceprojects.task_of)."""
    review, _ = _router(monkeypatch, person(5, ("volunteer", None)))
    for q in ("license-replacements", "ai-coding", "assessment-rehome"):
        assert review._task_key(q) == "assessments"
    assert review._task_key("program-names") == "queue:program-names"
    assert review._task_key("nycha-vendors") == "queue:org-matching", "a merged queue's source is its merged queue's"
    assert md.task_of_annotation({"target_kind": "opportunity"}) == "opportunities"
    assert md.task_of_annotation({"target_kind": "review"}) == "integrity"


def test_a_merged_queues_item_reads_by_its_name_when_its_queue_no_longer_lists_it(monkeypatch):
    review, _ = _router(monkeypatch, person(5, ("volunteer", None)))
    assert review._subject({}, "org-matching", "nycha-vendors:DK CONNECTIONS") == "DK CONNECTIONS"
    assert review._subject({}, "program-names", "p:1") == "p:1", "only a merged queue's source prefix is dropped"


def test_the_admin_todos_are_for_admins(monkeypatch):
    review, seen = _router(monkeypatch, person(1, ("admin", None)))

    async def export_status(conn, q):
        return {"stages": [{"stage": "in_pr", "label": "In seed PR", "count": 2}]}

    review.rq.REGISTRY["program-names"].seed_in_git = True
    review.rq.export_status = export_status
    out = _call(review.admin_todos(REQ))
    assert seen["role"] == "admin"
    assert out["open_checks"] == 3
    assert out["export"] == [{"queue": "program-names", "stages": [{"stage": "in_pr", "label": "In seed PR", "count": 2}]}]


def test_a_re_decided_item_is_one_line_its_newest(monkeypatch):
    review, _ = _router(monkeypatch, person(5, ("volunteer", None)))
    ts = lambda h: datetime.datetime(2026, 10, 7, h, tzinfo=datetime.timezone.utc)
    mine = {"answers": [], "annotations": [], "reviews": [], "evidence": [], "decisions": [
        {"queue": "program-names", "item_id": "p9", "verb": "accept", "value": None, "decided_at": ts(9),
         "current_verb": "accept", "current_value": None},
        {"queue": "program-names", "item_id": "p9", "verb": "reject", "value": None, "decided_at": ts(8),
         "current_verb": "accept", "current_value": None}]}
    out = review._activity_items(mine, {"program-names": {"p9": "SNAP"}}, {})
    assert [(a["text"], a["status"]) for a in out] == [("Confirmed SNAP as a program name", "live")]


def test_site_tasks_assigned_to_the_person_are_undated_work_under_way_first():
    """docs/SITE-TASKS-PLAN.md PR 4: a site task assigned to the person (each site's read
    rule already applied by routers/site_tasks.assigned_to) joins Do next as an undated item,
    In Progress and Review first, then by newest change; no project takes every slot."""
    mine = {"civil-service-reform": [
        {"number": 1, "ref": "T1", "title": "old open", "status": "open", "status_label": "Open", "updated_at": "2026-10-01"},
        {"number": 2, "ref": "T2", "title": "doing", "status": "in_progress", "status_label": "In Progress", "updated_at": "2026-09-01"},
        {"number": 3, "ref": "T3", "title": "new open", "status": "open", "status_label": "Open", "updated_at": "2026-10-20"}],
        "digital-services": [
        {"number": 9, "ref": "T9", "title": "ds", "status": "review", "status_label": "Review", "updated_at": "2026-10-02"}]}
    items = md.site_task_items(mine)
    assert [(i["project"], i["id"]) for i in items] == [
        ("civil-service-reform", 2), ("digital-services", 9), ("civil-service-reform", 3), ("civil-service-reform", 1)]
    assert items[0] == {"kind": "site_task", "task": "site-tasks:civil-service-reform", "project": "civil-service-reform",
                        "id": 2, "title": "T2 doing", "status": "In Progress", "deadline": None,
                        "deadline_kind": None, "verb": "Open"}
    assert md.site_task_items(None) == [] and md.site_task_items({}) == []
    # Undated: anything with a deadline still comes first.
    dated = [{"deadline": "2026-11-01", "title": "due"}]
    assert md.do_next(dated, items)[0]["title"] == "due"


# ── contribution totals (re-review 2026-12-04, N8) ──────────────────────────

def test_contribution_totals_count_each_source_by_the_activity_lists_own_status():
    out = md.contribution_totals([
        ("annotations", {"status": "accepted", "check_result": None}, 9),
        ("annotations", {"status": "accepted", "check_result": "failed"}, 1),   # a spot check overturned it
        ("annotations", {"status": "pending", "check_result": None}, 2),
        ("annotations", {"status": "superseded", "check_result": None}, 4),     # the newer one counts
        ("answers", {"status": "counted", "check_result": None}, 3),
        ("answers", {"status": "rejected", "check_result": None}, 1),
        ("site_comments", {"status": "published", "check_result": None}, 2),
        ("site_comments", {"status": "team", "check_result": None}, 1),
        ("site_comments", {"status": "hidden", "check_result": None}, 1),
        ("reports", {"status": None, "check_result": None}, 3),
    ])
    assert out == {"live": 14, "waiting": 2, "not_accepted": 3, "private": 4, "total": 23}


class _TotalsConn:
    """Answers each table's GROUP BY with the rows given; a table not in `rows` does not exist."""

    def __init__(self, rows, fail=False):
        self.rows, self.fail, self.sql = rows, fail, []

    async def fetchval(self, sql, *args):
        return any(f"'{t}'" in sql for t in self.rows)

    async def fetch(self, sql, person_id):
        self.sql.append(sql)
        if self.fail:
            raise RuntimeError("down")
        table = next(t for t in self.rows if f"FROM {t}" in sql)
        return [dict(status=s, check_result=c, n=n) for s, c, n in self.rows[table]]

    async def close(self):
        pass


def test_the_totals_are_counted_in_sql_all_time_and_a_missing_table_holds_none(monkeypatch):
    review = _load("review_under_test_totals", "routers/review.py")
    monkeypatch.setattr(review, "md", md)
    conn = _TotalsConn({"annotation_submission": [("accepted", None, 5)],
                        "page_report": [(None, None, 2)]})
    out = asyncio.run(review._contribution_totals(conn, person(5, ("volunteer", None))))
    assert out == {"live": 5, "waiting": 0, "not_accepted": 0, "private": 2, "total": 7}
    assert all("count(*)" in s and "LIMIT" not in s for s in conn.sql), "every row ever sent, never a list's read"


def test_the_endpoint_and_the_dashboard_serve_the_same_totals_and_an_unreadable_one_is_null(monkeypatch):
    rows = {"annotation_submission": [("pending", None, 1)], "task_answer": [("accepted", None, 2)]}
    review, seen = _router(monkeypatch, person(5, ("volunteer", None)), opps=OPPS)
    real_ta = _load("taskanswers_under_test_totals", "modules/taskanswers.py")
    monkeypatch.setattr(review, "ta", SimpleNamespace(open_checks=review.ta.open_checks, status_counts=real_ta.status_counts))
    monkeypatch.setattr(review, "_conn", lambda: _async(_TotalsConn(rows)))
    alone = _call(review.contribution_totals(REQ))
    assert seen["role"] == "volunteer"
    assert alone["totals"] == {"live": 2, "waiting": 1, "not_accepted": 0, "private": 0, "total": 3}

    async def dash_conn():
        c = _Conn()
        t = _TotalsConn(rows)
        c.fetchval, c.fetch = t.fetchval, t.fetch
        return c
    monkeypatch.setattr(review, "_conn", dash_conn)
    assert _call(review.dashboard(REQ))["contribution_totals"] == alone["totals"]

    async def broken_conn():
        c = _Conn()
        t = _TotalsConn(rows, fail=True)
        c.fetchval, c.fetch = t.fetchval, t.fetch
        return c
    monkeypatch.setattr(review, "_conn", broken_conn)
    assert _call(review.dashboard(REQ))["contribution_totals"] is None, "unknown, never a zero"


async def _async(value):
    return value
