"""The Workspace's projects have ONE owner (owner, 2026-10-08): the data file
api/seed/workspace_projects.json, which the api enforces grants from
(modules/workspaceprojects.py) and the app builds the menu and the grant form
from (App\\Custom\\WorkspaceProjects, reading a COPY: the app's image cannot read
api/). These tests keep the two copies, the queue registry and the app's mirrors
of the rules in step."""
import importlib.util
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
API = os.path.join(ROOT, "api")
API_COPY = os.path.join(API, "seed", "workspace_projects.json")
APP_COPY = os.path.join(ROOT, "app", "resources", "data", "workspace_projects.json")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


wp = _load("workspaceprojects", "modules/workspaceprojects.py")


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding="utf-8").read()


def test_the_app_and_the_api_read_the_same_bytes():
    assert open(API_COPY, "rb").read() == open(APP_COPY, "rb").read(), \
        "edit api/seed/workspace_projects.json and copy it to app/resources/data/ (the app image cannot read api/)"


def test_every_queue_in_the_registry_is_in_a_project_or_follows_its_items():
    """A queue no project names is NOT invisible (it lands in the unassigned
    project, menu and permissions alike), but that should be a choice: this lists
    them, and today there are none."""
    _load("solicitationscope", "modules/solicitationscope.py")
    _load("taskanswers", "modules/taskanswers.py")
    rq = _load("reviewqueue", "modules/reviewqueue.py")
    data = json.load(open(API_COPY))
    named = set()
    for p in data["projects"]:
        for t in p["tasks"]:
            if t["key"].startswith("queue:"):
                named.add(t["key"][6:])
            named |= {u.split("#", 1)[0] for u in t.get("governs", [])}
    unplaced = sorted(set(rq.REGISTRY) - named - set(data["item_scoped"]))
    assert unplaced == [], f"in no project (they fall to {data['unassigned']!r}): {unplaced}"
    for p in data["projects"]:
        for t in p["tasks"]:
            if t["key"].startswith("queue:"):
                assert t["key"][6:] in rq.REGISTRY, f"{t['key']} names no queue"


def test_every_contribution_target_is_named():
    """contract-annotations is per ITEM: a target kind no task governs would fall
    to the unassigned project and to its reviewers (projects_touching would not
    even list the queue for them)."""
    _load("solicitationscope", "modules/solicitationscope.py")
    _load("taskanswers", "modules/taskanswers.py")
    _load("reviewqueue", "modules/reviewqueue.py")
    annotate = _load("annotate", "modules/annotate.py")
    for kind in annotate.TARGETS:
        unit = f"{annotate.QUEUE}#{kind}"
        assert unit in wp._data()["units"], f"{unit} is in no project"


def test_one_unit_one_project():
    data = json.load(open(API_COPY))
    seen = {}
    for p in data["projects"]:
        for t in p["tasks"]:
            for u in ([t["key"][6:]] if t["key"].startswith("queue:") else []) + t.get("governs", []):
                assert seen.get(u, p["slug"]) == p["slug"], f"{u} in two projects"
                seen[u] = p["slug"]


def test_the_menu_reads_the_file_and_keeps_no_copy_of_its_own():
    nav = _read("app", "app", "Custom", "WorkspaceNav.php")
    assert "public const PROJECTS" not in nav and "UNASSIGNED_PROJECT =" not in nav
    assert "WorkspaceProjects::definitions()" in nav and "WorkspaceProjects::unassigned()" in nav
    ds = re.search(r"public const DS_PROJECT = '([a-z-]+)';", nav).group(1)
    assert wp.is_project(ds)


def test_the_app_mirrors_the_apis_rules():
    """The app decides what to SHOW (menu, gates, form); the api enforces. Where
    the app re-states a rule it must say the same thing."""
    php = _read("app", "app", "Custom", "WorkspaceProjects.php")
    assert "public const SCOPE_PREFIX = 'project:';" in php and wp.SCOPE_PREFIX == "project:"
    # Vendor HQ is worked by the Managers of the project that governs it, on both sides
    access_php = _read("app", "app", "Identity", "Access.php")
    assert "WorkspaceProjects::projectOf('vendor-hq')" in access_php and "'vendor-review'" in access_php
    access_py = _read("api", "modules", "access.py")
    assert 'access.manager(wp.project_of("vendor-hq"))' in access_py
    load = _read("app", "app", "Http", "Middleware", "LoadIdentity.php")
    assert "Access::of($grants)->roles()" in load


def test_which_role_carries_which_scope_agrees_with_the_database():
    scopes = _read("app", "app", "Identity", "GrantScopes.php")
    assert "PROJECT_ROLES = ['member', 'manager', 'project-admin']" in scopes
    assert "QUEUE_ROLES = []" in scopes
    # The newest migration that sets grants_scope_fits_role (2026_11_24 replaced 2026_11_01's);
    # legacy reviewer rows may still name a queue until the migration rewrites them.
    mig = _read("app", "database", "migrations", "2026_11_24_000000_access_model_roles.php")
    assert ("CHECK (scope IS NULL OR (scope <> '' AND (role = 'reviewer' OR (role IN "
            "('volunteer', 'trusted', 'member', 'manager', 'project-admin') AND scope LIKE 'project:%'))))") in mig
    assert "ADD CONSTRAINT grants_scope_fits_role ' . self::SCOPE_CHECK" in mig
    grants = _read("app", "app", "Identity", "Grants.php")
    assert "$this->scopes->check($role, $scope);" in grants, "every grant is checked before it is written"


def test_every_project_names_a_first_task_it_holds():
    """/my offers a newcomer each project's good first task (owner, 2026-10-08):
    it must be one of the project's own tasks, and come with a one-line purpose."""
    data = json.load(open(API_COPY))
    for p in data["projects"]:
        keys = [t["key"] for t in p["tasks"]]
        assert p.get("first_task") in keys, f"{p['slug']}: first_task {p.get('first_task')!r} is not one of {keys}"
        assert p.get("purpose", "").strip().endswith("."), f"{p['slug']}: purpose is one sentence"
