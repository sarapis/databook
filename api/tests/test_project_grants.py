"""Grants scoped to a Workspace PROJECT (owner, 2026-10-08): the rules RUN.

A grant's scope may be `project:<slug>` (modules/workspaceprojects.py, one data
file shared with the app). On every task in that project:
  - reviewer@project decides/moderates (moderation follows the ITEM's project);
  - trusted@project counts at once (with the 1-in-10 spot check);
  - volunteer@project (ACCESS) works items closed to ordinary volunteers.
Existing grants mean exactly what they meant; a project grant only adds, never to
another project; nobody decides their own submission.

routers/review.py, annotations.py and modules/annotate.py are loaded by path with
the database and registry stubbed (`modules` is a MagicMock under conftest). The
gate below is org_admin.gate after the token check: it calls the REAL
useridentity.require, so the gate's role/scope/project rule is exercised too.
"""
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


uid = _load("useridentity_for_projects", "modules/useridentity.py")
wp = _load("workspaceprojects", "modules/workspaceprojects.py")

DS, MAINT = "digital-services", "ops"
SCOPES = {"none": None, "project:DS": f"project:{DS}", "project:Maint": f"project:{MAINT}",
          "queue:program-names": "program-names"}


def person(pid, *grants):
    return uid.Person(id=pid, email="p@example.org", name="P",
                      grants=[{"role": r, "scope": s} for r, s in grants])


def run(coro):
    try:
        return asyncio.run(coro)
    except HTTPException as exc:
        return exc


# ── stub queues, under their REAL names (the project file maps the names) ────

class _Item:
    def __init__(self, item_id, unit="", records=()):
        self.item_id, self.unit, self.records = item_id, unit, records
        self.subject, self.proposal, self.proposal_value = f"s {item_id}", "p", "v"
        self.confidence, self.why, self.proposed_by, self.source_url = "low", "why", "generator", ""
        self.evidence, self.record_columns, self.records_note = (), (), ""


class _Q:
    seed_path, seed_in_git, safe_by_construction = "x.csv", True, True
    verbs, verb_labels, pair_labels = ("accept", "reject"), {}, ()

    def __init__(self, name, kind="data", open_to_volunteers=False, items=(), closed=(), units=None,
                 submitters=None):
        self.name, self.kind, self.open_to_volunteers = name, kind, open_to_volunteers
        self.question = f"{name}?"
        self._items, self._closed, self._units = list(items), set(closed), units or {}
        self._submitters = submitters or {}

    def volunteer_item(self, item_id):
        return self.open_to_volunteers and item_id not in self._closed

    async def fetch(self, conn, limit=200):
        return [_Item(i, self._units.get(i, "")) for i in self._items]

    async def item(self, conn, item_id):          # the one item a decision or answer names
        return next((i for i in await self.fetch(conn) if i.item_id == item_id), None)

    async def already_decided(self, conn):
        return set()

    def seed_key(self, item):
        return item.item_id

    def unit_of(self, item):
        return getattr(item, "unit", "") or self.name

    async def unit_of_id(self, conn, item_id):
        return self._units.get(item_id, self.name)

    async def submitted_by(self, conn, item_id):
        return self._submitters.get(item_id)

    async def on_decision(self, conn, decision):
        return None


def _registry():
    return {
        # Digital Services: a data queue closed to ordinary volunteers
        "license-replacements": _Q("license-replacements", items=["L1"]),
        # Maintenance: open, and a merged queue with a closed NYCHA source
        "program-names": _Q("program-names", open_to_volunteers=True, items=["P1"]),
        "org-matching": _Q("org-matching", open_to_volunteers=True,
                           items=["org-vendors:1", "nycha-vendors:A"], closed={"nycha-vendors:A"}),
        # moderation: per item (contract vs solicitation contributions)
        "contract-annotations": _Q("contract-annotations", kind="moderation", items=["10", "11"],
                                   units={"10": "contract-annotations#contract",
                                          "11": "contract-annotations#solicitation"},
                                   submitters={"10": 7, "11": 7}),
        # moderation: per the answered data queue
        "data-answers": _Q("data-answers", kind="moderation",
                           items=["license-replacements:L1", "program-names:P1", "check:5"],
                           units={"license-replacements:L1": "license-replacements",
                                  "program-names:P1": "program-names",
                                  "check:5": "license-replacements"}),
        # moderation: every item is a Renewal review (Digital Services)
        "contract-reviews": _Q("contract-reviews", kind="moderation", items=["R1"]),
    }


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
    review = _load("review_under_test_projects", "routers/review.py")
    reg = _registry()
    recorded = []

    async def gate(request, role, scope=None, project=None):
        # the real rule (org_admin.gate's own call shape, so this harness also
        # runs against main's useridentity for the "only add" comparison)
        if project is None:
            uid.require(who, role, scope)
        else:
            uid.require(who, role, scope, project)
        return {"email": "service"}, who

    async def conn():
        return _Conn()

    async def empty(*a, **k):
        return {}

    async def record(conn, name, decision):
        recorded.append((name, decision.item_id))

    async def noop(*a, **k):
        return set()

    monkeypatch.setattr(review, "gate", gate)
    monkeypatch.setattr(review, "_conn", conn)
    monkeypatch.setattr(review, "actor_of", lambda u, p, payload: f"person:{p.id}" if p else "devin")
    monkeypatch.setattr(review, "rq", SimpleNamespace(
        proposal_sig=lambda i: "S", QueueUnavailable=LookupError,
        REGISTRY=reg, decisions_for=empty, links_for=empty, history_for=empty,
        source_clauses=lambda links: [], AMEND="amend", record=record,
        Decision=lambda **kw: SimpleNamespace(**kw)))
    monkeypatch.setattr(review, "ta", SimpleNamespace(mine=empty, answered_by=noop,
                                                      close_pending=noop, settle_checks=noop))
    return review, reg, recorded


REQ = SimpleNamespace(headers={})


def _decides(review, reg, who, queue, item_id):
    out = run(review.record_decision(queue, REQ, {"proposal_sig": "S", "item_id": item_id, "verb": "accept"}))
    return not isinstance(out, HTTPException), out


def _listed(review, queue):
    out = run(review.list_items(queue, REQ))
    return None if isinstance(out, HTTPException) else (out["mode"], [i["item_id"] for i in out["items"]])


# ── the project file says what the owner decided ─────────────────────────────

def test_the_project_file_places_every_unit_the_owner_named():
    assert wp.project_of("license-replacements") == DS
    assert wp.project_of("contract-reviews") == DS
    assert wp.project_of("contract-annotations#contract") == DS
    assert wp.project_of("contract-annotations#solicitation") == DS
    assert wp.project_of("vendor-hq") == DS
    assert wp.project_of("opinions") == DS
    assert wp.project_of("org-matching") == MAINT
    assert wp.project_of("nycha-vendors") == MAINT and wp.project_of("org-vendors") == MAINT
    assert wp.project_of("program-names") == MAINT
    assert wp.project_of("a-queue-nobody-named") == wp.unassigned() == MAINT
    # an item-scoped queue is in no ONE project: only its items are
    assert wp.whole_queue_project("contract-annotations") is None
    assert wp.whole_queue_project("data-answers") is None
    assert wp.project_of("contract-annotations") is None


# ── the matrix: role x scope x queue/item ────────────────────────────────────

# (role, scope key) -> {queue: expected decide-ability per item}. docs/ACCESS-MODEL-PLAN.md D11:
# a project's Managers (and Project admins) decide every queue the project owns; a legacy
# scope-less reviewer reads as Manager of every project until the migration rewrites it.
DECIDE = {
    ("reviewer", "none"): {"license-replacements": {"L1"}, "program-names": {"P1"},
                           "contract-annotations": {"10", "11"},
                           "data-answers": {"license-replacements:L1", "program-names:P1", "check:5"},
                           "contract-reviews": {"R1"}},
    ("manager", "project:DS"): {"license-replacements": {"L1"}, "program-names": set(),
                                "contract-annotations": {"10", "11"},
                                "data-answers": {"license-replacements:L1", "check:5"},
                                "contract-reviews": {"R1"}},
    ("manager", "project:Maint"): {"license-replacements": set(), "program-names": {"P1"},
                                   "contract-annotations": set(),
                                   "data-answers": {"program-names:P1"},
                                   "contract-reviews": set()},
    ("admin", "none"): {"license-replacements": {"L1"}, "program-names": {"P1"},
                        "contract-annotations": {"10", "11"},
                        "data-answers": {"license-replacements:L1", "program-names:P1", "check:5"},
                        "contract-reviews": {"R1"}},
}
DECIDE[("project-admin", "project:DS")] = DECIDE[("manager", "project:DS")]
DECIDE[("reviewer", "project:DS")] = DECIDE[("manager", "project:DS")]     # legacy row, same meaning
# Members, Moderators and AI holders NEVER decide a queue (D1, D11)
for role, scope_key in (("member", "project:DS"), ("member", "project:Maint"),
                        ("moderator", "none"), ("ai", "none"), ("nobody", "none")):
    DECIDE[(role, scope_key)] = {q: set() for q in DECIDE[("reviewer", "none")]}


def _who(pid, role, scope_key):
    return person(pid) if role == "nobody" else person(pid, (role, SCOPES[scope_key]))


@pytest.mark.parametrize("role,scope_key", sorted(DECIDE))
def test_who_decides_which_item(monkeypatch, role, scope_key):
    who = _who(99, role, scope_key)
    for queue, allowed in DECIDE[(role, scope_key)].items():
        review, reg, recorded = _router(monkeypatch, who)
        for item in reg[queue]._items:
            ok, out = _decides(review, reg, who, queue, item)
            assert ok == (item in allowed), (role, scope_key, queue, item, out)
            if not ok:
                assert out.status_code == 403
        # and the LISTING agrees with the decisions: the items they decide, nothing else
        listed = _listed(review, queue)
        if allowed:
            assert listed is not None and listed[0] == "decide" and set(listed[1]) == allowed, \
                (role, scope_key, queue, listed)
        elif reg[queue].kind == "moderation":
            assert listed is None, f"{role}@{scope_key} must not see {queue}: {listed}"


# (role, scope key) -> {queue: items they may ANSWER}. Everyone signed in answers the queues
# open to contributors (D10); a project's Members also answer its closed ones.
ANSWER = {
    ("nobody", "none"): {"license-replacements": None, "program-names": {"P1"},
                         "org-matching": {"org-vendors:1"}},
    ("member", "project:DS"): {"license-replacements": {"L1"}, "program-names": {"P1"},
                               "org-matching": {"org-vendors:1"}},
    ("member", "project:Maint"): {"license-replacements": None, "program-names": {"P1"},
                                  "org-matching": {"org-vendors:1", "nycha-vendors:A"}},
}
ANSWER[("volunteer", "project:DS")] = ANSWER[("member", "project:DS")]    # legacy row, same meaning


@pytest.mark.parametrize("role,scope_key", sorted(ANSWER))
def test_who_answers_which_item(monkeypatch, role, scope_key):
    """None = the queue is closed to them (403)."""
    who = _who(99, role, scope_key)
    review, reg, _ = _router(monkeypatch, who)
    for queue, items in ANSWER[(role, scope_key)].items():
        listed = _listed(review, queue)
        if items is None:
            assert listed is None, (role, scope_key, queue, listed)
            continue
        assert listed[0] == "answer", (role, scope_key, queue, listed)
        assert set(listed[1]) == items, (role, scope_key, queue, listed)
        for i in reg[queue]._items:
            assert review._volunteer_item(who, reg[queue], i) == (i in items), (role, scope_key, i)


def test_no_contribution_publishes_at_once():
    """D8: trusted is dropped. Every correction or note waits for one of the owning
    project's Managers, whoever wrote it (a Manager or an admin included)."""
    annotate = _load_annotate()
    for grant in (("trusted", f"project:{DS}"), ("trusted", "contract-annotations"), ("manager", f"project:{DS}"),
                  ("admin", None), ("member", f"project:{DS}")):
        for kind in ("contract", "solicitation"):
            assert not annotate.trusted_for(person(1, grant), kind), (grant, kind)


def _load_annotate():
    _load("reviewqueue", "modules/reviewqueue.py")
    _load("solicitationscope", "modules/solicitationscope.py")
    _load("taskanswers", "modules/taskanswers.py")
    return _load("annotate", "modules/annotate.py")


# ── self-decision, Vendor HQ, opinions ───────────────────────────────────────

def test_a_project_reviewer_never_decides_their_own_contribution(monkeypatch):
    who = person(7, ("reviewer", f"project:{DS}"))       # 7 submitted items 10 and 11
    review, reg, recorded = _router(monkeypatch, who)
    ok, out = _decides(review, reg, who, "contract-annotations", "10")
    assert not ok and out.status_code == 403 and "you submitted this" in out.detail
    assert recorded == []


def test_digital_services_managers_work_vendor_hq_and_no_one_else_gains_it():
    """D11: Vendor HQ is a Digital Services queue; its Managers decide it."""
    assert person(1, ("manager", f"project:{DS}")).may("vendor-review")
    assert person(1, ("project-admin", f"project:{DS}")).may("vendor-review")
    assert not person(2, ("manager", f"project:{MAINT}")).may("vendor-review")
    assert not person(5, ("member", f"project:{DS}")).may("vendor-review")
    assert not person(7, ("moderator", None)).may("vendor-review"), "a Moderator decides no queue (D1)"
    assert person(6, ("vendor-review", None)).may("vendor-review"), "the legacy grant reads as a DS Manager"


@pytest.mark.parametrize("grant,allowed", [
    (("moderator", None), True), (("manager", f"project:{DS}"), True), (("admin", None), True),
    (("reviewer", None), True), (("reviewer", f"project:{DS}"), True),
    (("manager", f"project:{MAINT}"), False), (("reviewer", "program-names"), False),
    (("member", f"project:{DS}"), False), (("ai", None), False),
])
def test_who_moderates_opinions(monkeypatch, grant, allowed):
    ann = _load("annotations_under_test_projects", "routers/annotations.py")
    who = person(9, grant)

    async def gate(request, role, scope=None, project=None):
        uid.require(who, role, scope, project)
        return {"email": "service"}, who
    monkeypatch.setattr(ann, "gate", gate)
    out = run(ann._opinion_moderator(REQ))
    assert (not isinstance(out, HTTPException)) == allowed, (grant, out)


# ── legacy rows read as what the migration writes (modules/access docstring) ──

LEGACY_CASES = [
    ([("reviewer", None)], "reviewer", "program-names", True),      # manager everywhere
    ([("reviewer", None)], "moderator", None, True),                 # + moderator
    ([("reviewer", "program-names")], "reviewer", "program-names", True),     # manager@ops
    ([("reviewer", "program-names")], "reviewer", "license-replacements", False),
    ([("trusted", "project:ops")], "reviewer", "program-names", True),        # D8: manager@ops
    ([("trusted", "project:ops")], "reviewer", "license-replacements", False),
    ([("volunteer", None)], "ai", None, True),                       # had /ask (ASK_ROLE=volunteer)
    ([("volunteer", None)], "reviewer", "program-names", False),
    ([("volunteer", f"project:{DS}")], "access", "license-replacements", True),  # member@DS
    ([("vendor-review", None)], "vendor-review", None, True),
    ([("vendor-review", None)], "ai", None, False),
    ([("admin", None)], "reviewer", "contract-annotations", True),
    ([], "volunteer", None, True),                                   # D10: contributing is open
    ([], "person", None, True),
    ([], "ai", None, False),
]


@pytest.mark.parametrize("grants,role,scope,expected", LEGACY_CASES)
def test_legacy_rows_mean_what_the_migration_will_write(grants, role, scope, expected):
    assert person(1, *grants).may(role, scope) is expected


def test_a_signed_in_person_without_grants_answers_the_open_queues(monkeypatch):
    """D10: what an approved volunteer saw before, everyone signed in sees now."""
    who = person(5)
    review, reg, _ = _router(monkeypatch, who)
    out = run(review.list_queues(REQ))
    assert [(q["queue"], q["mode"], q["awaiting"]) for q in out["queues"]] == [
        ("program-names", "answer", 1), ("org-matching", "answer", 1)]
    assert _listed(review, "org-matching") == ("answer", ["org-vendors:1"])
    for closed in ("license-replacements", "contract-annotations", "data-answers", "contract-reviews"):
        assert _listed(review, closed) is None, closed


def test_membership_only_adds(monkeypatch):
    """The same person, plus Member of Digital Services: everything they had, plus the
    Digital Services queue closed to others, and nothing to decide."""
    who = person(5, ("member", f"project:{DS}"))
    review, reg, _ = _router(monkeypatch, who)
    out = run(review.list_queues(REQ))
    assert [(q["queue"], q["mode"]) for q in out["queues"]] == [
        ("license-replacements", "answer"), ("program-names", "answer"), ("org-matching", "answer")]


def test_a_manager_is_counted_only_their_projects_items(monkeypatch):
    who = person(9, ("manager", f"project:{MAINT}"))
    review, reg, _ = _router(monkeypatch, who)
    out = {q["queue"]: q for q in run(review.list_queues(REQ))["queues"]}
    assert out["data-answers"]["awaiting"] == 1, "only the program-names answer is Maintenance's"
    assert "contract-annotations" not in out and "contract-reviews" not in out


def test_a_project_admin_manages_its_project_and_no_other():
    """Owner, 2026-10-30: a Project admin is its project's manager (it decides the
    project's queues like reviewer@project) and also adds and removes members; it
    covers nothing outside its project."""
    pa = person(1, ("project-admin", f"project:{DS}"))
    assert pa.may("project-admin", project=DS) and not pa.may("project-admin", project=MAINT)
    assert pa.may("reviewer", "contract-annotations", project=DS)
    assert not pa.may("reviewer", "contract-annotations", project=MAINT)
    assert pa.may("vendor-review"), "Digital Services governs Vendor HQ"
    assert not person(2, ("project-admin", f"project:{MAINT}")).may("vendor-review")
    assert pa.may("volunteer") and not pa.holds_pro, "Pro is parked (D4)"
    assert not pa.may("admin"), "a project admin is never a Databook admin"
    assert pa.projects_for("reviewer") == {DS}
    # Breaking the rule must fail here: a project admin who reads as scope-less.
    assert not pa.may("reviewer", project=MAINT)


# ── a project's Moderation task (docs/WORKSPACE-REGROUP-PLAN.md §2, owner 2026-11-24) ──

def test_a_project_filter_narrows_a_queue_to_that_projects_items_and_never_widens_it(monkeypatch):
    admin = _who(99, "admin", "none")
    review, reg, _ = _router(monkeypatch, admin)
    out = run(review.list_items("data-answers", REQ, project=MAINT))
    assert [i["item_id"] for i in out["items"]] == ["program-names:P1"]
    out = run(review.list_items("data-answers", REQ, project=DS))
    assert [i["item_id"] for i in out["items"]] == ["license-replacements:L1", "check:5"]
    # a Manager of Maint asking for Digital Services' items gets none, not Digital Services'
    review, reg, _ = _router(monkeypatch, _who(98, "manager", "project:Maint"))
    out = run(review.list_items("data-answers", REQ, project=DS))
    assert out["items"] == []
    # a slug that is no project is a 404, never "every item"
    out = run(review.list_items("data-answers", REQ, project="no-such-project"))
    assert isinstance(out, HTTPException) and out.status_code == 404


def test_every_moderation_row_counts_its_waiting_items_per_project():
    """The menu's per-project Moderation task reads `by_project` from /review/queues, so it is on
    every moderation row, not only when the dashboard asks for `next`."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "routers", "review.py")).read()
    rows = src[src.index("async def _queue_rows"):src.index('@router.get("/queues")')]
    block = rows[rows.index('if row["kind"] == "moderation" and mode == "decide":'):]
    assert rows.index('if row["kind"] == "moderation" and mode == "decide":') < rows.index("if next_n:")
    assert 'row["by_project"] = by' in block[:block.index("if next_n:")]
