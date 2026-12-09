"""The role list lives in three places that must agree: the app
(App\\Identity\\People::ROLES), the api (modules/useridentity.ROLES) and the
accounts database's CHECK constraint (the NEWEST migration that sets
grants_role_check). A role in one but not another fails somewhere unhelpful: a
grant the database refuses, or one the api does not recognise. Added with the
`trusted` role (docs/VOLUNTEER-TRUST-TIERS-PLAN.md PR 2)."""
import ast
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _app_roles():
    src = open(os.path.join(ROOT, "app", "app", "Identity", "People.php")).read()
    return set(re.findall(r"'([\w-]+)'", re.search(r"const ROLES = \[([^\]]*)\]", src).group(1)))


def _api_roles():
    tree = ast.parse(open(os.path.join(ROOT, "api", "modules", "useridentity.py")).read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "ROLES" for t in node.targets):
            return {e.value for e in node.value.elts}
    raise AssertionError("useridentity.ROLES not found")


def _db_roles():
    """The constraint as the newest migration (by filename) that sets it, in up()."""
    newest = None
    for path in sorted(glob.glob(os.path.join(ROOT, "app", "database", "migrations", "*.php"))):
        src = open(path).read()
        up = src[src.index("function up"):src.index("function down")] if "function down" in src else src
        m = re.search(r"grants_role_check\s+CHECK \(role IN \(([^)]*)\)\)", up)
        if m:
            newest = set(re.findall(r"'([\w-]+)'", m.group(1)))
    assert newest, "no migration sets grants_role_check"
    return newest


def test_the_app_the_api_and_the_database_list_the_same_roles():
    app, api, db = _app_roles(), _api_roles(), _db_roles()
    assert app == api == db, f"app {sorted(app)} / api {sorted(api)} / db {sorted(db)}"
    assert {"moderator", "ai", "member", "manager"} <= app


def test_the_retired_roles_are_readable_but_never_written():
    """docs/ACCESS-MODEL-PLAN.md §6: the database still allows the legacy roles (rows exist until
    identity:migrate-roles), the app refuses to write them, and both sides read them."""
    grants = open(os.path.join(ROOT, "app", "app", "Identity", "Grants.php")).read()
    assert "if (in_array($role, Access::LEGACY_ROLES, true))" in grants
    people = open(os.path.join(ROOT, "app", "app", "Identity", "People.php")).read()
    grantable = set(re.findall(r"'([\w-]+)'", re.search(r"const GRANTABLE = \[([^\]]*)\]", people).group(1)))
    assert grantable == {"admin", "moderator", "ai", "member", "manager", "project-admin", "pro"}
    assert not grantable & {"volunteer", "reviewer", "trusted", "vendor-review"}


def test_project_levels_name_a_project_in_the_app_and_the_database():
    """Member, manager and project admin always name one project; no role names a queue (D11)."""
    scopes = open(os.path.join(ROOT, "app", "app", "Identity", "GrantScopes.php")).read()
    assert "public const PROJECT_ROLES = ['member', 'manager', 'project-admin'];" in scopes
    assert "public const QUEUE_ROLES = [];" in scopes
    mig = open(os.path.join(ROOT, "app", "database", "migrations", "2026_11_24_000000_access_model_roles.php")).read()
    up = mig[mig.index("function up"):mig.index("function down")]
    assert "CHECK (role NOT IN ('member', 'manager') OR (scope IS NOT NULL AND scope LIKE 'project:_%'))" in up
    mig = open(os.path.join(ROOT, "app", "database", "migrations", "2026_11_01_000000_project_admin_role.php")).read()
    assert "CHECK (role <> 'project-admin' OR (scope IS NOT NULL AND scope LIKE 'project:_%'))" in mig
    strength = open(os.path.join(ROOT, "app", "app", "Identity", "SigninStrength.php")).read()
    # Owner, 2026-11-06: "only site admins should need a passkey". Admin alone is fixed
    # strong; every other role (reviewer, project-admin, trusted) is standard unless an
    # admin marks it on /admin/access, and the 2026_11_06 migration cleared every mark.
    assert "public const FIXED = ['admin'];" in strength, "only site admins are fixed strong"
    cfg = open(os.path.join(ROOT, "app", "config", "identity.php")).read()
    assert "'privileged_groups' => ['admin' => 'databook-admins']," in cfg
    mig = open(os.path.join(ROOT, "app", "database", "migrations",
                            "2026_11_06_000000_only_admins_sign_in_strongly.php")).read()
    assert "->where('strong', true)" in mig and "'strong' => false" in mig
