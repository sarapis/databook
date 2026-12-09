"""The ONE project-access rule (owner, 2026-10-30): a project has Members and Managers, a
Databook admin is both everywhere, and a scope-less or queue-scoped reviewer is neither.
projectsites.project_access answers the truth table api/seed/project_access_cases.json; the
app's twin (WorkspaceProjects::member/manager, ProjectAccessTest) answers the same byte-
identical copy. Site comment moderation follows it: the suspension endpoints and the
site-comments queue are a project's MANAGERS' (and admins'), never a reviewer's who is no
member of the site."""
import asyncio
import importlib.util
import json
import os
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.dirname(HERE)
ROOT = os.path.dirname(API)
API_COPY = os.path.join(API, "seed", "project_access_cases.json")
APP_COPY = os.path.join(ROOT, "app", "resources", "data", "project_access_cases.json")


def _load(name):
    spec = importlib.util.spec_from_file_location(f"_pa_{name}", os.path.join(API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod                  # a dataclass needs its module registered
    spec.loader.exec_module(mod)
    return mod


ps = _load("projectsites")
TABLE = json.load(open(API_COPY))


def _person(grants):
    return None if grants is None else SimpleNamespace(grants=grants)


def test_the_app_reads_a_byte_identical_copy_of_the_table():
    assert open(API_COPY, "rb").read() == open(APP_COPY, "rb").read(), (
        "edit api/seed/project_access_cases.json and copy it to app/resources/data/")


@pytest.mark.parametrize("case", TABLE["cases"], ids=[c["name"] for c in TABLE["cases"]])
def test_project_access_answers_the_truth_table(case):
    got = ps.project_access(_person(case["grants"]), TABLE["project"])
    assert got == {"member": case["member"], "manager": case["manager"],
                   "project_admin": case["project_admin"]}, case["name"]


def test_the_table_covers_the_site_levels_that_are_no_project_level():
    """D1, D3, D4: a Moderator, AI and Pro are site levels; none is a member of any project."""
    names = {c["name"]: c for c in TABLE["cases"]}
    for n in ("site moderator (content only, no project level)", "ai", "Pro is never access",
              "project admin of another project", "legacy scope-less volunteer = no project level"):
        assert names[n]["member"] is False and names[n]["manager"] is False, n
        assert names[n]["project_admin"] is False, n
    assert names["project admin of the project"]["manager"] is True, "a project admin is a manager too"
    assert names["legacy trusted on the project = manager (D8)"]["manager"] is True


# ── moderation follows the rule ──────────────────────────────────────────────

def _src(rel):
    return open(os.path.join(API, rel)).read()


def test_the_site_moderator_gate_is_project_access_manager():
    src = _src("routers/project_sites.py")
    seg = src[src.index("async def _moderator"):]
    seg = seg[:seg.index("\n\n\n")]
    assert 'ps.project_access(person, project)["manager"]' in seg
    assert '"reviewer"' not in seg, "a reviewer role (scope-less or the queue's) must not open a site's moderation"
    for ep in ("suspensions(", "suspend(", "lift("):
        body = src[src.index(f"async def {ep}"):]
        body = body[:body.index("\n\n\n")]
        assert "await _moderator(request, project)" in body, ep


@pytest.fixture()
def review(monkeypatch):
    """routers/review.py's _review_scope over the real projectsites + workspaceprojects."""
    wp = _load("workspaceprojects")
    src = _src("routers/review.py")
    seg = src[src.index("SITE_MODERATION = "):src.index("def _members_may_see")]
    ns = {"ps": ps, "wp": wp}
    exec(seg, ns)
    return ns, wp


uid = _load("useridentity")


class _P(SimpleNamespace):
    def access(self):
        return uid.Person.access(self)

    def may(self, role, scope=None, project=None):
        return uid.Person.may(self, role, scope, project)

    def projects_for(self, role):
        return uid.Person.projects_for(self, role)


def _p(*grants):
    return _P(grants=[{"role": r, "scope": s} for r, s in grants], id=1)


def test_site_comments_are_decided_only_by_the_projects_managers(review, monkeypatch):
    ns, wp = review
    q = SimpleNamespace(name="site-comments")
    projects = sorted(wp.projects_touching("site-comments"))
    p0 = projects[0]
    assert ns["_review_scope"](_p(("admin", None)), q) is None, "an admin decides every project"
    assert ns["_review_scope"](_p(("manager", f"project:{p0}")), q) == frozenset({p0})
    assert ns["_review_scope"](_p(("moderator", None)), q) is None, "D1: a Moderator moderates every site"
    assert ns["_review_scope"](_p(("ai", None)), q) == frozenset()
    assert ns["_review_scope"](_p(("member", f"project:{p0}")), q) == frozenset(), "a member is no manager"


def test_other_queues_keep_their_reviewers(review):
    ns, _ = review
    q = SimpleNamespace(name="org-names")
    assert ns["_review_scope"](_p(("reviewer", None)), q) is None, "legacy: manager everywhere"
    assert ns["_review_scope"](_p(("manager", "project:ops")), q) is None, "org-names is Ops'"
    assert ns["_review_scope"](_p(("moderator", None)), q) == frozenset(), "D1: content only"
