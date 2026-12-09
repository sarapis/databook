"""People finding: a private list of who might answer a project site's questions
(owner, 2026-10-20; docs/CIVIL-SERVICE-PEOPLE-FINDING.md §4 and step 1).

Three things are pinned: no public route reads the tables, no MCP tool reads them
(and the MCP's role loses them at every schema check), and nobody is marked invited
who was not first approved.
"""
import asyncio
import importlib.util
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("_peoplefinding", os.path.join(API, "modules", "peoplefinding.py"))
pf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pf)

ADDRESSEES = ("databook-team", "dcas-staff", "city-tech-procurement", "researchers", "labor-advocates")
GOOD = {"addressee": "researchers", "kind": "organization", "name": "Independent Budget Office",
        "role": "Author of a report on provisional employees",
        "source_url": "https://www.ibo.nyc.gov/example-report.pdf", "questions": "Q3: they measured it",
        "contact": "press@ibo.nyc.gov", "note": ""}


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# -- nobody is invited without an approval ---------------------------------------

def test_invited_is_reachable_only_from_approved():
    assert [s for s, nxt in pf.TRANSITIONS.items() if "invited" in nxt] == ["approved"]
    assert set(pf.TRANSITIONS) == set(pf.STATUSES)
    for nxt in pf.TRANSITIONS.values():
        assert set(nxt) <= set(pf.STATUSES)


@pytest.mark.parametrize("start", ["candidate", "not-a-fit", "declined", "joined"])
def test_an_unapproved_candidate_cannot_be_invited(start):
    with pytest.raises(pf.Refused, match="approve"):
        pf.check_move(start, "invited", approved_by="person:1")


def test_an_approval_must_be_on_record_to_invite():
    with pytest.raises(pf.Refused, match="approval is not on record"):
        pf.check_move("approved", "invited", approved_by=None)
    pf.check_move("approved", "invited", approved_by="person:1")


def test_the_table_itself_refuses_an_invited_row_without_an_approver():
    ddl = pf.DDL[0]
    assert "CHECK (status NOT IN ('invited', 'joined', 'declined') OR approved_by IS NOT NULL)" in ddl


def test_going_back_to_candidate_clears_the_approval():
    src = _read("api", "routers", "people_finding.py")
    assert "SET status = 'candidate', approved_by = NULL, approved_at = NULL" in src
    assert "approved_by = $2, approved_at = now()" in src, "an approval records who gave it"


# -- one public source, a published contact ---------------------------------------

def test_a_good_record_is_kept_and_tidied():
    out = pf.clean(dict(GOOD, name="  Independent   Budget Office ", contact="mailto:press@ibo.nyc.gov"), ADDRESSEES)
    assert out["name"] == "Independent Budget Office" and out["contact"] == "press@ibo.nyc.gov"
    assert pf.clean(dict(GOOD, contact=""), ADDRESSEES)["contact"] == ""
    assert pf.clean(dict(GOOD, contact="https://www.dc37.net/contact"), ADDRESSEES)


@pytest.mark.parametrize("field,value,why", [
    ("addressee", "everyone", "no addressee"),
    ("kind", "private person", "kind"),
    ("name", "", "name"),
    ("source_url", "", "source"),
    ("source_url", "javascript:alert(1)", "source"),
    ("source_url", "a search I did", "source"),
    ("contact", "https://www.linkedin.com/in/someone", "LinkedIn"),
    ("contact", "https://x.com/someone", "social"),
    ("contact", "https://www.spokeo.com/someone", "people-search"),
    ("contact", "someone@linkedin.com", "published"),
    ("contact", "call her cell", "published email"),
])
def test_the_rules_refuse(field, value, why):
    with pytest.raises(pf.Refused, match=why):
        pf.clean(dict(GOOD, **{field: value}), ADDRESSEES)


# -- private: one reader, admins only, never the MCP -----------------------------

def _sources():
    for top in ("api", "app", "agent", "scripts", "nginx", "project-site"):
        base = os.path.join(ROOT, top)
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in ("node_modules", "vendor", "tests", "__pycache__", ".git", "storage")]
            for f in files:
                if f.endswith((".py", ".php", ".js", ".sh", ".conf", ".sql", ".ts")):
                    yield os.path.join(dirpath, f)


def test_the_router_is_the_one_reader():
    # rename_site_project.py moves a renamed project's rows (`UPDATE … SET project`); it counts
    # them and reads no candidate (docs/ONE-MENU-PLAN.md §5).
    allowed = {os.path.join(API, "modules", "peoplefinding.py"), os.path.join(API, "routers", "people_finding.py"),
               os.path.join(API, "rename_site_project.py")}
    readers = set()
    scanned = 0
    for path in _sources():
        scanned += 1
        try:
            src = open(path, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        if "people_finding_candidate" in src or "people_finding_event" in src:
            readers.add(path)
    assert scanned > 500, f"only {scanned} files scanned: the walk is broken"
    assert readers == allowed, f"another file names the tables: {sorted(readers - allowed)}"


def test_no_mcp_tool_reaches_it():
    for name in ("mcp_server.py", "serve_mcp.py"):
        p = os.path.join(API, name)
        if os.path.exists(p):
            src = open(p, encoding="utf-8").read()
            assert "people_finding" not in src and "people-finding" not in src and "peoplefinding" not in src, name


def test_every_endpoint_is_restricted_admin_and_uncached():
    src = _read("api", "routers", "people_finding.py")
    assert 'APIRouter(prefix="/restricted/people-finding"' in src, "never under the edge-cached /oce/"
    bodies = re.split(r"\n@router\.", src)[1:]
    assert len(bodies) == 3
    for b in bodies:
        assert "await _admin(request)" in b.split("\n@router.")[0], b[:60]
        assert b.count("JSONResponse(") == b.count("headers=NO_STORE"), b[:60]
    assert '"Cache-Control": "private, no-store"' in src
    main = _read("api", "main.py")
    assert "app.include_router(people_finding_router)" in main


def test_the_app_routes_are_admin_only_and_uncached():
    web = _read("app", "routes", "web.php")
    stmts = re.findall(r"^Route::\w+\('/admin/people-finding[^;]*;", web, re.M | re.S)
    assert len(stmts) == 3
    for st in stmts:
        assert "PeopleFindingAdmin::class" in st and "->middleware('workspace:admin')" in st
    ctrl = _read("app", "app", "Http", "Controllers", "PeopleFindingAdmin.php")
    assert ctrl.count("abort_unless(config('identity.enabled'), 404);") == 3
    assert "'Cache-Control' => 'private, no-store'" in ctrl
    assert "DatabookAPI::adminReq('/restricted/people-finding/" in ctrl
    nav = _read("app", "app", "Custom", "WorkspaceNav.php")
    i = nav.index("self::link('people-finding'")
    assert "if ($identity && $isAdmin)" in nav[i - 300:i]


class _Conn:
    def __init__(self, role=True, still=False):
        self.role, self.still, self.sql = role, still, []

    async def execute(self, sql, *a):
        self.sql.append(sql)

    async def fetchval(self, sql, *a):
        if "pg_roles" in sql:
            return 1 if self.role else None
        return self.still


def test_every_schema_check_takes_the_tables_from_the_mcp_role_and_checks():
    c = _Conn()
    assert asyncio.run(pf.ensure(c)) is True
    assert 'REVOKE ALL ON people_finding_candidate FROM "databook_mcp"' in c.sql
    assert 'REVOKE ALL ON people_finding_event FROM "databook_mcp"' in c.sql
    assert any(s.startswith("REVOKE ALL ON people_finding_candidate, people_finding_event FROM PUBLIC") for s in c.sql)
    with pytest.raises(RuntimeError, match="can still read"):
        asyncio.run(pf.ensure(_Conn(still=True)))
    assert asyncio.run(pf.ensure(_Conn(role=False))) is False, "a database without the role is not an error"
    assert not any("GRANT" in s for s in pf.DDL)
