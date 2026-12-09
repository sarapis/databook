"""An organization is SHOWN by one name, decided in one place (owner, 2026-12-04).

Community boards are "Manhattan Community Board 8", never the City's published "Manhattan
Community Board # 8". `name` keeps the published spelling because it is a JOIN KEY
(routers/org_admin.py invariant 2); the shown name is `display_name` when set, else `name`,
decided ONLY by modules/orgname.py (SQL and Python) and its app twin App\\Custom\\OrgName.
apply_community_board_display_names.py sets the boards' display names through the register's
one audited write (org_admin.apply_update, behind PATCH /admin/orgs/{id}).

The app renders the result in app/tests/Feature/CommunityBoardNameTest.php.
"""
import asyncio
import importlib.util
import os
import re
import sys
from unittest.mock import AsyncMock

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ON = _load('_orgname_test', 'modules/orgname.py')
JOB = _load('_cb_names_job', 'apply_community_board_display_names.py')


def _read(*p):
    with open(os.path.join(ROOT, *p), encoding='utf-8') as fh:
        return fh.read()


BOARD = {"id": 170010348, "name": "Manhattan Community Board # 8", "display_name": None}


# ── the rule ─────────────────────────────────────────────────────────────────

def test_the_shown_name_is_the_display_name_else_the_name():
    assert ON.shown(BOARD) == "Manhattan Community Board # 8"
    assert ON.shown({**BOARD, "display_name": "Manhattan Community Board 8"}) == "Manhattan Community Board 8"
    assert ON.shown({**BOARD, "display_name": "   "}) == "Manhattan Community Board # 8"
    assert ON.shown(None) == ""
    assert ON.sql("w") == "coalesce(nullif(btrim(w.display_name), ''), w.name)"
    assert ON.sql("w", "p.agency") == "coalesce(nullif(btrim(w.display_name), ''), w.name, p.agency)"
    assert ON.sql() == "coalesce(nullif(btrim(display_name), ''), name)"


def test_every_served_org_row_carries_its_shown_name():
    rows = [{**BOARD, "display_name": "Manhattan Community Board 8"}, {"id": 1, "name": "Fire Department"}]
    assert [r["shown_name"] for r in ON.annotate({"rows": rows})["rows"]] == ["Manhattan Community Board 8", "Fire Department"]
    assert ON.annotate([{"name": "X"}])[0]["shown_name"] == "X"
    assert ON.annotate({"detail": "err"}) == {"detail": "err"}           # an error passes untouched


def test_a_name_differing_only_by_the_citys_hash_is_never_printed_again():
    board = {**BOARD, "display_name": "Manhattan Community Board 8"}
    assert ON.filed_as(board) is None
    assert ON.filed_as({"name": "Department of Education", "display_name": "NYC Public Schools"}) == "Department of Education"
    assert ON.filed_as({"name": "Fire Department"}) is None


def test_every_board_parses_and_nothing_else_does():
    want = {"Manhattan": 12, "Bronx": 12, "Brooklyn": 18, "Queens": 14, "Staten Island": 3}
    seen = 0
    for boro, n in want.items():
        for i in range(1, n + 1):
            assert ON.community_board_display(f"{boro} Community Board # {i}") == f"{boro} Community Board {i}"
            seen += 1
    assert seen == 59
    assert ON.community_board_display("Bronx Community Board #01") == "Bronx Community Board 1"
    assert ON.community_board_display("staten island community board # 2") == "Staten Island Community Board 2"
    for bad in ("Staten Island Community Board # 4", "Queens Community Board # 15", "Manhattan Community Board # 0",
                "Community Boards", "Manhattan Community Board", "Bronx Borough President", "", None,
                "Harlem Community Board # 1", "Manhattan Community Board # 8 Office"):
        assert ON.community_board_display(bad) is None, bad


# ── the job ──────────────────────────────────────────────────────────────────

def _boards(**over):
    rows = [{"id": 170010341, "name": "Manhattan Community Board # 1", "display_name": None},
            {"id": 170010348, "name": "Manhattan Community Board # 8", "display_name": ""},
            {"id": 170010381, "name": "Bronx Community Board # 1", "display_name": "Bronx Community Board # 1"}]
    return rows


def test_the_plan_sets_each_board_and_refuses_what_it_cannot_read_or_would_collide():
    boards = _boards() + [
        {"id": 1, "name": "Brooklyn Community Board # 2", "display_name": "Brooklyn Community Board 2"},   # done
        {"id": 2, "name": "Queens Community Board # 3", "display_name": "CB3 Queens"},                     # a person's
        {"id": 3, "name": "Community Board Nine", "display_name": None},                                    # unreadable
        {"id": 4, "name": "Queens Community Board # 7", "display_name": None},                             # collides
    ]
    taken = [(b["id"], b["name"]) for b in boards] + [(99, "Queens Community Board 7")]
    todo, kept, refused = JOB.plan(boards, taken)
    assert [(t[0], t[2], t[3]) for t in todo] == [
        (170010341, None, "Manhattan Community Board 1"),
        (170010348, None, "Manhattan Community Board 8"),
        (170010381, "Bronx Community Board # 1", "Bronx Community Board 1")]
    assert [k[0] for k in kept] == [2]
    assert {r[0] for r in refused} == {3, 4}
    assert "99" in [r for r in refused if r[0] == 4][0][2]


def test_an_alias_with_no_org_id_is_read_and_still_holds_its_name():
    # Prod 12-04: org_core_aliases holds id-less stubs (org_id NULL); the dry run crashed on int(None).
    boards = _boards() + [{"id": 5, "name": "Queens Community Board # 9", "display_name": None}]
    taken = [(b["id"], b["name"]) for b in boards] + [(None, "Queens Community Board 9"),
                                                      (None, "Upper Manhattan Empowerment Zone")]
    todo, kept, refused = JOB.plan(boards, taken)
    assert {t[0] for t in todo} == {170010341, 170010348, 170010381}
    assert [(r[0], "id-less" in r[2]) for r in refused] == [(5, True)]


def test_a_second_run_finds_nothing_to_do():
    done = [{**b, "display_name": ON.community_board_display(b["name"])} for b in _boards()]
    assert JOB.plan(done, [(b["id"], b["name"]) for b in done]) == ([], [], [])


def test_a_follow_label_is_rewritten_only_where_it_holds_the_old_name():
    rl = JOB.fl.org_relabelled
    assert rl("Manhattan Community Board # 8", "Manhattan Community Board # 8",
              "Manhattan Community Board 8") == "Manhattan Community Board 8"
    assert rl('Jobs: "clerk" · Manhattan Community Board # 8', "Manhattan Community Board # 8",
              "Manhattan Community Board 8") == 'Jobs: "clerk" · Manhattan Community Board 8'
    assert rl("Something else", "Manhattan Community Board # 8", "x") is None
    assert rl("Manhattan Community Board 8", "Manhattan Community Board # 8", "Manhattan Community Board 8") is None


class _Pg:
    """The job's reads, from a fixture; every write recorded."""
    def __init__(self, boards):
        self.boards, self.writes = boards, []

    async def select_safe(self, sql, params=()):
        if "type = 'Community Board'" in sql:
            return [dict(b) for b in self.boards]
        if "to_regclass('public.follow')" in sql:
            return [{"ok": True}]
        if "FROM follow" in sql:
            return [{"id": 7, "kind": "org", "label": "Manhattan Community Board # 8"}] if params[0] == "170010348" else []
        return [{"id": b["id"], "n": b["name"]} for b in self.boards]

    async def execute(self, sql, params=()):
        self.writes.append((sql, list(params)))


def _run(monkeypatch, boards, apply, changed=True):
    pg = _Pg(boards)
    pgmod = sys.modules["postgrex"]
    monkeypatch.setattr(pgmod.PostgresModelAsync, "select_safe", pg.select_safe, raising=False)
    monkeypatch.setattr(pgmod.PostgresModelAsync, "execute", pg.execute, raising=False)
    from routers import org_admin
    calls = AsyncMock(side_effect=lambda oid, payload, actor: {
        "ok": True, "changed": {"display_name": payload["display_name"]} if changed else {}})
    monkeypatch.setattr(org_admin, "apply_update", calls)
    code = asyncio.run(JOB.run(apply, "owner@example.org"))
    return code, calls, pg


def test_a_dry_run_prints_before_and_after_and_touches_nothing(monkeypatch, capsys):
    code, calls, pg = _run(monkeypatch, _boards(), apply=False)
    out = capsys.readouterr().out
    assert code == 0
    assert "170010348  'Manhattan Community Board # 8' -> 'Manhattan Community Board 8'  (1 follow label(s))" in out
    assert "dry run: nothing was written" in out
    assert not calls.await_count and not pg.writes


def test_apply_writes_through_the_registers_audited_path_and_relabels_follows(monkeypatch, capsys):
    code, calls, pg = _run(monkeypatch, _boards(), apply=True)
    assert code == 0
    assert [(c.args[0], c.args[1]["display_name"], c.args[2]) for c in calls.await_args_list] == [
        (170010341, "Manhattan Community Board 1", {"email": "owner@example.org"}),
        (170010348, "Manhattan Community Board 8", {"email": "owner@example.org"}),
        (170010381, "Bronx Community Board 1", {"email": "owner@example.org"})]
    assert all("apply_community_board_display_names.py" in c.args[1]["note"] for c in calls.await_args_list)
    assert pg.writes == [(JOB.fl.SET_LABEL_SQL, [7, "Manhattan Community Board 8"])]
    assert "wrote 3 display name(s)" in capsys.readouterr().out


def test_candidates_with_nothing_written_fail_the_run(monkeypatch):
    code, _, _ = _run(monkeypatch, _boards(), apply=True, changed=False)
    assert code == 1


def test_an_unreadable_board_fails_the_run_even_as_a_dry_run(monkeypatch, capsys):
    code, _, _ = _run(monkeypatch, _boards() + [{"id": 5, "name": "Community Board Nine", "display_name": None}], apply=False)
    assert code == 1
    assert "REFUSED 5 'Community Board Nine'" in capsys.readouterr().out


def test_the_job_writes_only_through_org_admin_apply_update():
    src = _read('api', 'apply_community_board_display_names.py')
    assert "org_admin.apply_update(" in src
    assert not re.search(r"UPDATE\s+wegov_orgs", src, re.I), "a raw UPDATE skips the register's audit trail"
    admin = _read('api', 'routers', 'org_admin.py')
    patch = admin[admin.index('async def update_org('):admin.index('async def apply_update(')]
    assert "return await apply_update(" in patch, "the PATCH and the job must share one audited write"
    body = admin[admin.index('async def apply_update('):admin.index('def _actor_text(')]
    assert "UPDATE wegov_orgs" in body and "await _audit(" in body


# ── one owner: no surface spells the rule itself ─────────────────────────────

# The rule spelled inline: nullif(display_name …) in SQL, or `display_name or name` in Python.
_PY_INLINE = re.compile(r"nullif\(\s*(?:b?trim\(\s*)?(?:coalesce\(\s*)?(?:\w+\.)?display_name|"
                        r"""get\(\s*['"]display_name['"]\s*\)\s*(?:or|\))""", re.I)
# PHP/Blade: ($x['display_name'] ?? null) ?: …
_PHP_INLINE = re.compile(r"""\[\s*['"]display_name['"]\s*\]\s*\?\?\s*null\s*\)\s*\?:""")
_PY_ALLOWED = {
    "api/modules/orgname.py",
    # A DATASET's display_name (data_pipeline's catalogue), not an org's.
    "api/routers/data_pipeline.py",
}


def _files(top, exts):
    for d, dirs, files in os.walk(os.path.join(ROOT, top)):
        dirs[:] = [x for x in dirs if x not in ("tests", "vendor", "node_modules", "__pycache__", "seed")]
        for f in files:
            if f.endswith(exts):
                yield os.path.relpath(os.path.join(d, f), ROOT)


def test_no_python_file_spells_the_shown_name_rule_itself():
    bad = []
    for rel in list(_files('api', '.py')) + list(_files('agent', '.py')):
        if rel in _PY_ALLOWED:
            continue
        for i, line in enumerate(_read(rel).splitlines(), 1):
            if _PY_INLINE.search(line):
                bad.append(f"{rel}:{i}: {line.strip()[:120]}")
    assert not bad, "use modules/orgname (sql/shown), the one owner:\n" + "\n".join(bad)


def test_the_mcp_and_the_matching_code_name_orgs_through_the_owner():
    mcp = _read('api', 'mcp_server.py')
    assert "coalesce(nullif(display_name" not in mcp and 'org.get("display_name") or' not in mcp
    aa = _read('api', 'modules', 'agencyalias.py')
    assert "NULLIF(TRIM(COALESCE(display_name" not in aa and "(r.get('display_name') or '').strip() or" not in aa


def test_no_view_or_class_spells_the_shown_name_rule_itself():
    bad = []
    for rel in _files(os.path.join('app', 'app'), '.php'):
        if rel.endswith(os.path.join('Custom', 'OrgName.php')):
            continue
        for i, line in enumerate(_read(rel).splitlines(), 1):
            if _PHP_INLINE.search(line):
                bad.append(f"{rel}:{i}")
    for rel in _files(os.path.join('app', 'resources', 'views'), '.php'):
        for i, line in enumerate(_read(rel).splitlines(), 1):
            if _PHP_INLINE.search(line):
                bad.append(f"{rel}:{i}")
    assert not bad, "use App\\Custom\\OrgName::shown, the one owner:\n" + "\n".join(bad)


# ── the surfaces a board appears on ──────────────────────────────────────────

def test_every_org_row_endpoint_serves_the_shown_name():
    main = _read('api', 'main.py')
    assert "return orgprivate.strip(" not in main, "an org-row endpoint around _org_payload serves no shown_name"
    for route in ("/get/orgs/chart", "/get/orgs/directory", "/get/orgs/agencies", "/get/orgs/all",
                  "/get/orgs/profile/{id}", "/get/orgs/bycd/{cd}", "/get/orgs/bycc/{cc}"):
        body = main[main.index(f"@app.get('{route}'"):]
        body = body[:body.index("\n@app.")]
        assert "_org_payload(" in body, route
    assert "orgname.annotate(orgtext.clean(orgprivate.strip(" in _read('api', 'routers', 'place.py')


@pytest.mark.parametrize("view, needle", [
    ("orgsAll.blade.php", "r['shown_name']"),
    ("orgsAgencies.blade.php", "r['shown_name']"),
    ("distsection.blade.php", "dd['shown_name']"),
])
def test_the_lists_and_district_panels_print_the_shown_name(view, needle):
    src = _read('app', 'resources', 'views', view)
    assert needle in src
    # no org row's bare `name` is printed as a label (the slug may still use it)
    assert not re.search(r"""\+\s*\(?r\['name'\]\s*(\|\||\+)""", src), view
    assert "${dd['name']}" not in src, view


def test_the_org_header_prints_the_shown_name_and_never_the_hash_form_again():
    src = _read('app', 'resources', 'views', 'sub', 'orgheader.blade.php')
    assert "OrgName::shown($org)" in src and "OrgName::filedAs($org)" in src
    assert "Also known as {{ $org['name'] }}" not in src


def test_each_named_surface_goes_through_the_owner():
    checks = {
        ('api', 'routers', 'search.py'): "orgname.shown(r)",                      # search results + typeahead
        ('api', 'modules', 'yourplace.py'): "_on.shown(r)",                       # /my/places
        ('api', 'modules', 'titleanalysis.py'): '_orgname.sql("w", "t.agency")',  # /my/work's agency list, /titles picker
        ('api', 'routers', 'follows.py'): "orgname.sql()",                        # follow labels
        ('api', 'build_follow_events.py'): "orgname.sql('w')",                    # the Feed and digest lines
        ('api', 'mcp_server.py'): "orgname.shown(org)",                           # MCP org tools
        ('api', 'modules', 'agencyalias.py'): "orgname.shown(r)",                 # MCP search_organizations labels
        ('app', 'app', 'Custom', 'OrgChart.php'): "OrgName::shown($node)",        # OrgChart
        ('app', 'app', 'Http', 'Controllers', 'Organizations.php'): "OrgName::shown($org)",   # title, breadcrumbs
    }
    for parts, needle in checks.items():
        assert needle in _read(*parts), "/".join(parts)
