"""The access model (docs/ACCESS-MODEL-PLAN.md, owner 2026-11-23): modules/access is THE owner of
what a grant means, on the api's side; App\\Identity\\Access is the app's twin.

Pins the site levels, the legacy reading (what identity:migrate-roles will write, so nobody's
access changes on migration day), the successors table, and that no other api file re-derives
a role's meaning by comparing role strings."""
import importlib.util
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
API = os.path.join(ROOT, "api")


def _load():
    spec = importlib.util.spec_from_file_location("access_model_under_test", os.path.join(API, "modules", "access.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["access_model_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


acc = _load()


def a(*grants):
    return acc.resolve([{"role": r, "scope": s} for r, s in grants])


# ── site levels ──────────────────────────────────────────────────────────────

def test_the_five_site_levels():
    nobody = a()
    assert not (nobody.admin or nobody.moderator or nobody.ai or nobody.holds_pro)
    assert acc.may(nobody, "person") and acc.may(nobody, "volunteer"), "D10: contributing is open"
    assert a(("ai", None)).ai and not a(("ai", None)).moderator
    m = a(("moderator", None))
    assert m.moderator and m.moderates("digital-services") and m.moderates(None)
    assert not m.decides("program-names") and not m.member("ops"), "D1: content only, no project level"
    ad = a(("admin", None))
    assert ad.admin and ad.ai and ad.moderator and ad.project_admin("anything") and ad.decides("program-names")


def test_a_site_level_with_a_scope_and_a_project_level_without_one_count_for_nothing():
    """The database refuses both shapes; reading one that slipped through grants nothing."""
    assert not a(("ai", "project:ops")).ai
    assert not a(("moderator", "project:ops")).moderator
    assert a(("manager", None)).levels == {}


def test_the_ladder_includes_the_levels_below():
    pa = a(("project-admin", "project:ops"))
    assert pa.member("ops") and pa.manager("ops") and pa.project_admin("ops")
    assert not pa.member("digital-services")
    man = a(("manager", "project:ops"))
    assert man.member("ops") and man.manager("ops") and not man.project_admin("ops")
    assert man.decides("program-names") and not man.decides("license-replacements")
    assert man.moderates("ops") and not man.moderates("digital-services") and not man.moderates(None)


# ── legacy rows: what they read as until the migration ───────────────────────

def test_legacy_rows_read_as_their_successors_or_exactly_as_before():
    assert a(("volunteer", None)).ai and a(("volunteer", None)).levels == {}
    v = a(("volunteer", "project:digital-services"))
    assert v.ai and v.member("digital-services") and not v.manager("digital-services")
    t = a(("trusted", "project:civil-service-reform"))
    assert t.manager("civil-service-reform"), "D8"
    r = a(("reviewer", None))
    assert r.moderator and r.ai and r.decides("program-names") and r.decides("contract-annotations")
    assert r.levels == {}, "a scope-less reviewer is no member of any project (exactly as before; D14 decides)"
    q = a(("reviewer", "program-names"))
    assert q.decides("program-names") and not q.decides("org-names") and q.levels == {}
    assert a(("vendor-review", None)).manager("digital-services")
    assert a(("project-admin", "project:ops")).ai, "a project admin had /ask through may('volunteer')"


def test_the_successors_of_every_legacy_shape():
    S = acc.successors
    assert S("volunteer", None) == [("ai", None)]
    assert S("volunteer", "project:ops") == [("ai", None), ("member", "project:ops")]
    assert S("trusted", "project:ops") == [("ai", None), ("manager", "project:ops")]
    assert S("reviewer", "project:ops") == [("ai", None), ("manager", "project:ops")]
    assert S("reviewer", None) is None and S("reviewer", "program-names") is None, "D14: the owner chooses"
    assert S("vendor-review", None) == [("manager", "project:digital-services")]
    for role, scope in (("admin", None), ("ai", None), ("moderator", None), ("pro", None),
                        ("member", "project:ops"), ("manager", "project:ops"), ("project-admin", "project:ops")):
        assert S(role, scope) == [(role, scope)], role


def test_the_app_twin_maps_the_same_successors():
    php = open(os.path.join(ROOT, "app", "app", "Identity", "Access.php")).read()
    body = php[php.index("public static function successors("):]
    for line in ("'volunteer' => $project !== null ? [['ai', null], ['member', $scope]] : [['ai', null]],",
                 "'trusted' => $project !== null ? [['ai', null], ['manager', $scope]] : [['ai', null]],",
                 "'reviewer' => $project !== null ? [['ai', null], ['manager', $scope]] : null,"):
        assert line in body, line
    for const in ("SITE_ROLES = ['admin', 'moderator', 'ai']", "PROJECT_ROLES = ['member', 'manager', 'project-admin']",
                  "LEGACY_ROLES = ['volunteer', 'reviewer', 'trusted', 'vendor-review']"):
        assert const in php, const
    assert acc.SITE_ROLES == ("admin", "moderator", "ai")
    assert acc.PROJECT_ROLES == ("member", "manager", "project-admin")
    assert acc.LEGACY_ROLES == ("volunteer", "reviewer", "trusted", "vendor-review")


# ── one owner ────────────────────────────────────────────────────────────────

def test_no_api_file_re_derives_what_a_role_means():
    """Comparing a grant's role string outside modules/access re-derives the model somewhere it
    will drift (the 2026-11-23 map found the same rule in five places)."""
    pat = re.compile(r"""g(?:rant)?\.get\("role"\)\s*(?:==|in|!=)|g\["role"\]\s*(?:==|in|!=)""")
    hits = []
    for d in ("modules", "routers"):
        for f in sorted(os.listdir(os.path.join(API, d))):
            if not f.endswith(".py") or f == "access.py":
                continue
            for n, line in enumerate(open(os.path.join(API, d, f), encoding="utf-8"), 1):
                if pat.search(line):
                    hits.append(f"{d}/{f}:{n}: {line.strip()}")
    assert hits == [], hits


def test_no_api_sql_names_a_grant_role():
    """The same rule in SQL: a query that picks grants by a role's NAME re-derives the model too.
    routers/site_tasks listed a project's Managers as `role IN ('reviewer', 'project-admin')`;
    once the migration wrote `manager` (2026-11-23) the list held no Manager, and none was told
    when a question their task waits on moved. Read the live grants and ask modules/access."""
    roles = "|".join(re.escape(r) for r in acc.ROLES)
    pat = re.compile(rf"""\brole\s*(?:=|<>|!=|(?:not\s+)?in)\s*\(?\s*'(?:{roles})'""", re.I)
    assert pat.search("AND g.role IN ('reviewer', 'project-admin')") and pat.search("OR g.role = 'admin'")
    assert not pat.search("AND s.role = 'waits_on'"), "a task source's role is not a grant's"
    files = [os.path.join(API, f) for f in sorted(os.listdir(API)) if f.endswith(".py")]
    for d in ("modules", "routers"):
        files += [os.path.join(API, d, f) for f in sorted(os.listdir(os.path.join(API, d)))
                  if f.endswith(".py") and f != "access.py"]
    assert len(files) > 100, "the scan found the api's sources"
    hits = []
    for path in files:
        for n, line in enumerate(open(path, encoding="utf-8"), 1):
            if pat.search(line):
                hits.append(f"{os.path.relpath(path, API)}:{n}: {line.strip()}")
    assert hits == [], hits
