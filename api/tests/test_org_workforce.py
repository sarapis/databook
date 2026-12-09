"""The org profile's Workforce tab (People, 2026-10-19; handoff §7 A2).

Computed after load by build_org_workforce (a per-agency payroll query took 2.9 s
for NYPD on prod; the whole-table build takes about 50 s), served by
/get/orgs/workforce/{id}, rendered by Organizations::orgWorkforce. Dry run on prod
2026-10-19, in a rolled-back transaction: 1,661 org-years over 143 orgs; Sanitation
FY2025 11,144 people paid and 1,197 Ceased, both as the live MCP get_salary_stats
states them.
"""
import asyncio
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("build_org_workforce", os.path.join(API, "build_org_workforce.py"))
bw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bw)


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


# ── the build ────────────────────────────────────────────────────────────────

def test_a_person_is_counted_within_the_org_not_per_payroll_agency():
    assert "Agency Name" not in bw._PERSON, \
        "keyed per payroll agency, Education's pedagogical and per-session lines count one teacher twice"
    assert '"First Name", "Mid Init", "Last Name", "Agency Start Date"' in bw._PERSON


def test_starts_are_the_fiscal_year_and_leavers_are_ceased():
    assert "sd BETWEEN make_date(fy - 1, 7, 1) AND make_date(fy, 6, 30)" in bw.FY_SQL
    assert "st = 'CEASED'" in bw.FY_SQL
    # A median salary never mixes day and hour rates into annual ones.
    assert "\"Pay Basis\" ILIKE 'per annum'" in bw.TITLES_SQL
    # Amounts are TEXT: a value that is not a number is NULL, never a failed build.
    assert "pg_input_is_valid" in bw._num('"x"') and "pg_input_is_valid" in bw._START


class _Conn:
    """Records statements; `counts` is what each staging table holds."""
    def __init__(self, counts, live=None, unnamed=None):
        self.counts, self.live, self.run, self.rolled_back = counts, live or {}, [], False
        self.unnamed = unnamed      # what UNNAMED_YEARS_SQL finds: "2026", or None

    async def fetchval(self, sql, *a):
        if sql == bw.UNNAMED_YEARS_SQL:
            return self.unnamed
        if "to_regclass" in sql:
            name = a[0].split(".", 1)[1]
            return name in ("payrolldata", "civillist") or name in self.live
        m = re.search(r"count\(\*\) FROM (\w+)", sql)
        if m:
            t = m.group(1)
            return self.counts.get(t[:-4], 0) if t.endswith("_new") else self.live.get(t, 0)
        return 1

    async def execute(self, sql, *a):
        self.run.append(sql)

    def transaction(self):
        conn = self

        class _T:
            async def __aenter__(self):
                return self

            async def __aexit__(self, et, e, tb):
                conn.rolled_back = et is not None
                return False
        return _T()


def _build(conn, apply):
    return asyncio.run(bw.build(conn, apply=apply))


FULL = {"org_workforce_fy": 1661, "org_workforce_titles": 1814, "org_workforce_cl": 1215,
        "payroll_fy_agency": 2100, "payroll_fy_title": 160000}


def test_a_dry_run_rolls_everything_back_and_swaps_nothing():
    c = _Conn(FULL)
    res = _build(c, apply=False)
    assert res["status"] == "dry-run" and c.rolled_back
    assert not any("RENAME" in s for s in c.run)
    assert "SET LOCAL statement_timeout = 0" in c.run, "a plain SET leaks into the other hooks on the connection"


def test_an_empty_build_fails_and_a_halved_one_is_refused():
    c = _Conn({**FULL, "org_workforce_titles": 0})
    res = _build(c, apply=True)
    assert res["status"] == "fail" and c.rolled_back and not any("RENAME" in s for s in c.run)
    c = _Conn(FULL, live={"org_workforce_fy": 4000})
    assert _build(c, apply=True)["status"] == "fail" and c.rolled_back


def test_an_applied_build_swaps_all_five_in_one_transaction():
    c = _Conn(FULL)
    res = _build(c, apply=True)
    assert res["status"] == "ok" and not c.rolled_back
    assert sum("RENAME TO" in s for s in c.run) == len(bw.TABLES) == 5


def test_a_row_with_no_agency_name_takes_its_payroll_numbers_agency():
    """⚠ The City published FY2026 with `agency_name` blank on all 561,580 rows; the build
    grouped them as ONE blank identity and the Payroll page listed one nameless $36.5B row
    (2026-11-30). A blank name now takes the agency (and org) its Payroll Number names in
    the newest year that names it; a row that has a name keeps it."""
    assert "ORDER BY num, fy DESC" in bw.PAYROLL_NUMBER_SQL, "the NEWEST year's name for each number"
    assert 'NULLIF(trim("Agency Name"), \'\') IS NOT NULL' in bw.PAYROLL_NUMBER_SQL
    # Joined only for a row whose own name is blank: never renames or re-maps a named row.
    assert "AND NULLIF(trim(d.\"Agency Name\"), '') IS NULL" in bw._BY_NUMBER
    for name in ("FY_SQL", "TITLES_SQL", "PAYROLL_BASE_SQL"):
        sql = getattr(bw, name)
        assert bw._BY_NUMBER in sql and bw._ORG in sql, f"{name} reads the row's own org only"
    assert bw._AGENCY in bw.PAYROLL_BASE_SQL
    assert "'agency:' || upper(coalesce(" + bw._AGENCY in bw.PAYROLL_BASE_SQL, "the identity uses the resolved name"
    # The lookup is built before anything reads it.
    c = _Conn(FULL)
    _build(c, apply=False)
    at = c.run.index(bw.PAYROLL_NUMBER_SQL)
    assert all(at < c.run.index(getattr(bw, n)) for n in ("FY_SQL", "TITLES_SQL", "PAYROLL_BASE_SQL"))


def test_every_payroll_table_keys_on_the_resolved_org_never_the_raw_column():
    """⚠ #1480 joined TITLES_SQL on the resolved org but still SELECTED the raw
    `wegov-org-id`: every FY2026 title row had a NULL org, all orgs ranked as ONE group,
    and the prod build was refused (titles 30 vs 1,814 live, 2026-11-30). Each table that
    reads payrolldata selects its org as the resolved `_ORG`, never the raw column."""
    for name in ("FY_SQL", "TITLES_SQL", "PAYROLL_BASE_SQL"):
        sql = getattr(bw, name)
        assert f"{bw._ORG} AS org_id" in sql, f"{name} selects the resolved org"
        assert not re.search(r'd\."wegov-org-id"\s+AS\s+org_id', sql), f"{name} selects the raw column as its org"


def test_a_year_with_no_agency_name_fails_the_build():
    """The collapsed shape (a fiscal year whose every row has no org and no name) is
    refused, never swapped in for the Payroll page to list as one blank agency."""
    c = _Conn(FULL, unnamed="2026")
    res = _build(c, apply=True)
    assert res["status"] == "fail" and "2026" in res["error"]
    assert c.rolled_back and not any("RENAME" in s for s in c.run)
    assert "bool_and(org_id IS NULL AND agency_name IS NULL)" in bw.UNNAMED_YEARS_SQL


def test_the_workforce_tab_marks_a_year_matched_by_payroll_number():
    """FY2026's records reach an org only through their Payroll Number (the City left the
    agency names blank). The build counts them per org and year, the endpoint returns the
    count (through to_jsonb: an older table reads 0, never an error), and the tab marks
    those years, and the headline stats when they show one, as Calculated."""
    assert "(count(*) FILTER (WHERE bn))::int AS named_by_number" in bw.FY_SQL
    # The row's own blank NAME decides, not where its org came from: once the normalizer
    # fills wegov-org-id through the payroll number too, the mark must stay.
    assert "(NULLIF(trim(d.\"Agency Name\"), '') IS NULL) AS bn" in bw.FY_SQL
    main = _read("api", "main.py")
    body = main[main.index("async def organization_workforce("):]
    assert "coalesce((to_jsonb(a) ->> 'named_by_number')::int, 0) AS named_by_number" in body[:body.index("\n@app.get(")]
    view = _read("app", "resources", "views", "org_workforce.blade.php")
    assert "($r['named_by_number'] ?? 0) > 0" in view
    row = view[view.index("@foreach (array_reverse($fys) as $r)"):view.index("@endforeach", view.index("@foreach (array_reverse($fys) as $r)"))]
    assert "in_array($r['fiscal_year'], $byNumber)" in row and '<x-db.provenance-mark tier="derived">' in row
    assert view.count("in_array($latest['fiscal_year'], $byNumber)") == 4, "each headline stat says so when it shows such a year"
    assert "@if ($byNumber)" in view


def test_both_sources_rebuild_it():
    src = _read("api", "data_scheduler.py")
    assert 'POST_INGEST_HOOKS.setdefault("payrolldata", []).append(rebuild_org_workforce_hook)' in src
    assert 'POST_INGEST_HOOKS.setdefault("civillist", []).append(rebuild_org_workforce_hook)' in src


def test_the_batch_entry_point_imports_dbcreds_apart_from_config():
    """`docker compose run api python build_org_workforce.py` has `modules` but no
    `config`: one try for both made dbcreds None and the job died at connect."""
    src = _read("api", "build_org_workforce.py")
    head = src[:src.index("TABLES =")]
    assert "from modules import dbcreds\nexcept ImportError" in head
    assert "from config import Config\nexcept ImportError:\n    Config = None" in head


# ── the endpoint and the page ────────────────────────────────────────────────

def test_the_endpoint_reads_the_built_tables_and_states_what_ll18_withholds():
    main = _read("api", "main.py")
    body = main[main.index("async def organization_workforce("):]
    body = body[:body.index("\n@app.get(")]
    for t in bw.WORKFORCE_TABLES:
        assert f"FROM {t} WHERE org_id = $1" in body or f"FROM {t} a WHERE org_id = $1" in body
    assert "except asyncpg.exceptions.UndefinedTableError:" in body and "{'available': False}" in body
    assert "withheld_groups" in body, "an LL18 sum is a floor: the withheld groups travel with it"


def test_the_tab_is_in_the_people_menu_and_rendered_before_the_dataset_lookup():
    ds = _read("app", "app", "Custom", "OrgsDatasets.php")
    people = ds[ds.index("'People' =>"):ds.index("'Finances' =>")]
    assert "'workforce'," in people
    assert "'workforce' => 'Workforce'," in ds
    ctrl = _read("app", "app", "Http", "Controllers", "Organizations.php")
    sect = ctrl[ctrl.index("public function orgSection("):]
    assert sect.index("if ($section === 'workforce')") < sect.index("$details = $ds->get($section);")
    wf = ctrl[ctrl.index("protected function orgWorkforce("):]
    wf = wf[:wf.index("\n\t}\n")]
    assert 'DatabookAPI::reqOCE("/get/orgs/workforce/{$id}", 10)' in wf
    assert "if (is_array($wf) && array_key_exists('available', $wf))" in wf, "only an answer is cached"


def test_the_page_marks_calculated_figures_and_never_totals_ll18():
    view = _read("app", "resources", "views", "org_workforce.blade.php")
    assert view.count('<x-db.provenance-mark tier="derived"') >= 6
    # the headline stats each say how they were counted (test_provenance_mark_panels)
    assert view.count('<x-db.provenance-mark tier="derived"><dl><dt>How</dt>') >= 5
    assert "$demo['withheld_groups']" in view and "$demo['counted']" in view
    assert "could not be loaded" in view, "a failed call says so, never an empty tab"


def test_the_about_page_skips_a_section_without_a_dataset():
    """#882 put 'workforce' in the section list, which has no dataset config, and the
    About page read $allDS[$dsName]['table'] for every section: every org About page
    500ed (prod, 2026-10-19 19:34). CI's empty stack has no org to render."""
    view = _read("app", "resources", "views", "organization.blade.php")
    loop = view[view.index("@foreach(array_keys($slist) as $i=>$dsName)"):]
    loop = loop[:loop.index("@endforeach")]
    assert "($allDS[$dsName]['table'] ?? null)" in loop.split("loadTableStat(")[0], \
        "the record-count loop must skip a section with no table before reading it"
