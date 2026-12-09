"""The `pro` grant (docs/PRODUCT-TIERS-PLAN.md §5.1): a year of Pro, written with an
`expires_at` and a `source` (gift, complimentary, enterprise).

THE test the plan says to write first: a grant past its `expires_at` grants nothing,
at any door. Getting it wrong gives the product away or locks out a paying person, so
it is held three ways:
  1. the api's Person ignores an expired grant even if one reaches it;
  2. every reader of `grants`, in the api and the app, filters on the ONE live
     predicate, and a new reader that forgets it fails here;
  3. the predicate itself, against a real Postgres (test_pro_grant_pg.py).

`holds('pro')` is true for a live pro grant AND for volunteer, trusted, reviewer and
admin: the people doing Databook's own work keep the harness without paying. A pro
grant confers nothing else: not contributing, not review, not trust.
"""
import datetime
import importlib.util
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _uid():
    path = os.path.join(ROOT, "api", "modules", "useridentity.py")
    spec = importlib.util.spec_from_file_location("useridentity_pro", path)
    mod = importlib.util.module_from_spec(spec)
    # @dataclass resolves its module through sys.modules, so register it first.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


uid = _uid()
NOW = datetime.datetime.now(datetime.timezone.utc)
PAST = NOW - datetime.timedelta(days=1)
FUTURE = NOW + datetime.timedelta(days=365)


def person(*grants):
    return uid.Person(id=1, email="a@example.org", name="A", grants=list(grants))


def pro(expires_at, source="gift"):
    return {"role": "pro", "scope": None, "expires_at": expires_at, "source": source}


# ── 1. the api: an expired grant grants nothing ──────────────────────────────

def test_an_expired_pro_grant_grants_nothing():
    p = person(pro(PAST))
    assert not p.may("pro")
    assert not p.holds_pro


def test_a_live_pro_grant_holds_pro_and_nothing_else():
    p = person(pro(FUTURE))
    assert p.may("pro") and p.holds_pro
    for role in ("reviewer", "admin", "trusted", "vendor-review", "ai", "moderator"):
        assert not p.may(role), role
    assert not p.may("access", project="digital-services")
    assert not p.may("reviewer", "contract-annotations")


def test_any_expired_grant_grants_nothing_whatever_its_role():
    # Only pro carries an expiry today (the database refuses one on any other role),
    # but the rule is general: an admin row past its expiry must not be admin.
    for role in ("admin", "reviewer", "ai", "moderator"):
        p = person({"role": role, "scope": None, "expires_at": PAST})
        assert not p.may(role, "program-names") and not p.may("pro"), role
    p = person({"role": "manager", "scope": "project:ops", "expires_at": PAST})
    assert not p.may("manager", project="ops")


def test_pro_is_parked_only_a_pro_grant_or_admin_holds_it():
    """docs/ACCESS-MODEL-PLAN.md D4: the implied-Pro rule (PRO_HOLDERS) is gone."""
    assert person({"role": "admin", "scope": None}).may("pro")
    for role, scope in (("volunteer", None), ("trusted", "project:ops"), ("reviewer", None), ("ai", None),
                        ("manager", "project:ops"), ("project-admin", "project:ops"), ("moderator", None)):
        assert not person({"role": role, "scope": scope}).may("pro"), role
    assert not person().may("pro")


def test_an_expiry_read_as_text_still_counts():
    # asyncpg hands back datetimes, but a grant built elsewhere may carry ISO text.
    assert not person(pro(PAST.isoformat())).may("pro")
    assert person(pro(FUTURE.isoformat())).may("pro")


def test_the_api_loads_grants_through_the_live_predicate_only():
    src = open(os.path.join(ROOT, "api", "modules", "useridentity.py")).read()
    assert "expires_at IS NULL OR expires_at > now()" in uid.LIVE_GRANT
    assert "revoked_at IS NULL" in uid.LIVE_GRANT
    assert uid.LIVE_GRANT in uid.GRANTS_SQL and "expires_at" in uid.GRANTS_SQL.split("FROM")[0]
    # Both loaders run GRANTS_SQL, and no other query of grants exists in the module.
    assert src.count("GRANTS_SQL,") == 2
    assert len(re.findall(r"FROM grants", src)) == 1


def test_pro_is_a_role_everywhere():
    assert "pro" in uid.ROLES
    assert uid.PRO_SOURCES == ("gift", "complimentary", "enterprise")
    assert not hasattr(uid, "PRO_HOLDERS"), "Pro is parked (D4): nothing implies it"


# ── 2. every door: each reader of `grants` filters on the live predicate ─────

APP = os.path.join(ROOT, "app")


def _php_files():
    for base in ("app", "routes", "resources/views"):
        for dirpath, _, files in os.walk(os.path.join(APP, base)):
            for f in files:
                if f.endswith(".php"):
                    yield os.path.join(dirpath, f)


def _statements(src: str):
    """Each PHP statement (to the next `;`) that queries the grants table."""
    for m in re.finditer(r"table\('grants(?: as \w+)?'\)|from\('grants(?: as \w+)?'\)", src):
        start = max(src.rfind(c, 0, m.start()) for c in ";{}") + 1
        end = src.find(";", m.end())
        yield src[start:end], src[:m.start()].count("\n") + 1


def test_every_app_reader_of_grants_skips_expired_grants():
    """A reader is any query of `grants` that is not an insert or an update by id.
    Each must go through People::live (revoked_at AND expires_at), never a bare
    whereNull('revoked_at'): that is the reader that would keep an expired Pro
    member's harness open."""
    readers, bare = [], []
    for path in _php_files():
        src = open(path).read()
        for stmt, line in _statements(src):
            if "insertGetId" in stmt or ("->update(" in stmt and "where('id'" in stmt
                                          and "whereNull" not in stmt):
                continue
            where = f"{os.path.relpath(path, ROOT)}:{line}"
            readers.append(where)
            if not re.search(r"(People|self)::live\(", stmt):
                bare.append(where)
    assert len(readers) >= 9, f"the scan found too few readers to be looking: {readers}"
    assert not bare, "these read grants without People::live, so an expired grant still counts:\n" + "\n".join(bare)


def test_people_live_is_the_one_predicate():
    src = open(os.path.join(APP, "app", "Identity", "People.php")).read()
    body = src[src.index("public static function live"):]
    body = body[:body.index("\n    }") + 6]
    assert "whereNull($p . 'revoked_at')" in body
    assert "whereNull($p . 'expires_at')" in body and "orWhere($p . 'expires_at', '>', now())" in body


def test_the_app_holds_pro_only_for_a_pro_grant_or_admin():
    """D4: Pro is parked on both sides; no other role implies it."""
    src = open(os.path.join(APP, "app", "Http", "Middleware", "RequireWorkspaceRole.php")).read()
    assert "'pro' => in_array('pro', $roles, true)," in src
    acc = open(os.path.join(APP, "app", "Identity", "Access.php")).read()
    assert "if ($this->pro)\n            $roles[] = 'pro';" in acc


def test_a_pro_grant_alone_does_not_approve_a_volunteer():
    """`approved` is the volunteer approval the dashboard and the account page read;
    a supporter's year of Pro is not that."""
    src = open(os.path.join(APP, "app", "Http", "Middleware", "LoadIdentity.php")).read()
    assert "'approved' => $grants !== []" not in src
    assert re.search(r"'approved' => .*'pro'", src)


def test_the_database_holds_the_shape_of_a_pro_grant():
    mig = open(os.path.join(APP, "database", "migrations", "2026_10_20_000000_pro_grant.php")).read()
    up = mig[mig.index("function up"):mig.index("function down")]
    assert "ADD COLUMN IF NOT EXISTS expires_at timestamptz" in up
    assert "ADD COLUMN IF NOT EXISTS source varchar(20)" in up
    # pro carries both an expiry and a source; every other role carries neither.
    assert ("CHECK ((role = 'pro' AND expires_at IS NOT NULL AND source IS NOT NULL AND source IN ('gift', 'complimentary', 'enterprise')) "
            "OR (role <> 'pro' AND expires_at IS NULL AND source IS NULL))") in up


def test_the_grant_writer_requires_a_term_for_pro_and_refuses_one_elsewhere():
    src = open(os.path.join(APP, "app", "Identity", "Grants.php")).read()
    assert "a pro grant needs an expiry" in src
    assert "only a pro grant expires" in src
    assert "People::PRO_SOURCES" in src
    people = open(os.path.join(APP, "app", "Identity", "People.php")).read()
    assert "const PRO_SOURCES = ['gift', 'complimentary', 'enterprise']" in people
