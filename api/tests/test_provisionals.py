"""DCAS's quarterly report on provisionals: ingested, derived, shown (handoff §7 A3).

NYC Open Data uxsm-hzx3, 131,046 rows, 73 report dates 2008-05-31 to 2026-08-31
(measured 2026-10-19). A dry run of the build on prod, inside a rolled-back
transaction over the real CSV: 131,044 rows (the two undated rows dropped), 9.7 s;
13,528 provisionals in 62 agency codes on 2026-08-31, every code resolved to an org;
one code unresolved over all dates (130, the retired Department of Juvenile Justice,
284 rows, 0.19% of the people counted).
"""
import asyncio
import importlib.util
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API = os.path.join(ROOT, "api")
_spec = importlib.util.spec_from_file_location("build_provisionals", os.path.join(API, "build_provisionals.py"))
bp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bp)


def _read(*p):
    return open(os.path.join(ROOT, *p), encoding="utf-8").read()


def test_the_dataset_is_registered_where_main_reads_it():
    src = _read("api", "setup_data_pipeline.py")
    assert '"provisionals":       ("Charter Mandated Quarterly Report on Provisionals", "socrata", "HR/Payroll")' in src
    assert '"provisionals":         {"socrata_id": "uxsm-hzx3"' in src
    assert 'CIVIL_SERVICE_DATASETS = ["provisionals"]' in src
    # UNTRACKED_TABLES alone registers nothing on prod (docs/GRADUATION-INGEST-PLAN.md §2c).
    assert "EXPLICIT_DATASETS = CAPITAL_DATASETS + GRADUATION_DATASETS + CIVIL_SERVICE_DATASETS" in src
    sched = _read("api", "data_scheduler.py")
    assert 'POST_INGEST_HOOKS.setdefault("provisionals", []).append(rebuild_provisionals_hook)' in sched
    # Its org ids are civillist's: a civillist reload that re-matches an agency rebuilds it
    # (2026-10-30, community boards), before the title rollups that read it.
    on_cl = 'POST_INGEST_HOOKS.setdefault("civillist", []).append(rebuild_provisionals_hook)'
    assert on_cl in sched
    assert sched.index(on_cl) < sched.index("append(rebuild_title_rollups_hook)")


def test_the_build_drops_the_undated_total_rows_and_pads_codes():
    sql = bp.BUILD_SQL
    # The two undated rows are a grand total and percentages: a sum over them double counts.
    assert "WHERE " + bp._DATE_OK in sql and "~ '^\\d\\d/\\d\\d/\\d{4}$'" in bp._DATE_OK
    assert "lpad(trim(p.\"Title Code\"), 5, '0') AS title_code" in sql
    # One org per agency code, or none: a code that maps to two orgs resolves to neither.
    assert "HAVING count(DISTINCT \"wegov-org-id\") = 1" in sql
    assert "WITH codes AS MATERIALIZED (" in sql, "inlined, the dry run on prod ran past 5 minutes"
    assert "LEFT JOIN codes" in sql, "an unresolved code is kept with a NULL org, never dropped"
    assert set(bp.COUNTS.values()) == {"pure_0_9", "pure_10_24", "pure_25", "pure_total",
                                       "step_0_9", "step_10_24", "step_25", "step_total", "total"}


class _Conn:
    def __init__(self, rows, live=0):
        self.rows, self.live, self.run, self.rolled_back = rows, live, [], False

    async def fetchval(self, sql, *a):
        if "to_regclass" in sql:
            return a[0] != f"public.{bp.TABLE}" or bool(self.live)
        if f"count(*) FROM {bp.TABLE}" in sql:
            return self.live
        return 0

    async def fetchrow(self, sql, *a):
        if "count(DISTINCT report_date)" in sql:
            return {"rows": self.rows, "dates": 73, "newest": "2026-08-31", "source_rows": self.rows + 2,
                    "unmapped_rows": 0, "unmapped_codes": 0}
        return {"people": 13528, "codes": 62, "people_unmapped": None}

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


def test_a_dry_run_and_an_empty_build_roll_back():
    c = _Conn(131044)
    assert asyncio.run(bp.build(c, apply=False))["status"] == "dry-run" and c.rolled_back
    assert not any("RENAME" in s for s in c.run)
    c = _Conn(0)
    assert asyncio.run(bp.build(c, apply=True))["status"] == "fail" and c.rolled_back
    c = _Conn(1000, live=131044)
    assert asyncio.run(bp.build(c, apply=True))["status"] == "fail", "a build half the size of the live one is refused"
    c = _Conn(131044)
    assert asyncio.run(bp.build(c, apply=True))["status"] == "ok" and not c.rolled_back
    assert sum("RENAME TO" in s for s in c.run) == 1


def test_the_title_tab_and_the_workforce_band_read_the_derived_table():
    main = _read("api", "main.py")
    assert "'provisionals_by_title': 'title_code'," in main
    body = main[main.index("async def _org_provisionals("):]
    body = body[:body.index("\n\n\n")]
    assert "except asyncpg.exceptions.UndefinedTableError:" in body
    assert "FROM provisionals_by_title WHERE org_id = $1" in body
    assert "FROM provisionals " not in body, "pages never read the raw table (its undated total rows)"
    titles = _read("app", "app", "Custom", "TitlesDatasets.php")
    assert "'table' => 'provisionals_by_title'," in titles and "'provisionals' => 'Provisionals'," in titles
    assert re.search(r"public \$menu = \[[^\]]*'provisionals',", titles)


def test_the_share_names_both_of_its_dates():
    view = _read("app", "resources", "views", "org_workforce.blade.php")
    # Two sources, two dates: the provisionals report's quarter end and the Civil List's year.
    assert "Provisional employees, {{ substr($prov['report_date'], 0, 10) }}" in view
    assert "'of ' . $n($clLatest['people']) . ' people listed in ' . $clLatest['calendar_year']" in view


def test_the_report_date_travels_as_text():
    """select() returns the newest date as a STRING (jsonsafe); `$2::date` makes asyncpg
    type the parameter as a date and refuse a str ("'str' object has no attribute
    'toordinal'"): every org with provisionals 500ed its Workforce payload on prod
    (2026-10-19 20:47). The fake connection in these tests could not see it."""
    main = _read("api", "main.py")
    body = main[main.index("async def _org_provisionals("):]
    body = body[:body.index("\n\n\n")]
    assert "$2::date" not in body
    assert body.count("report_date = $2::text::date") == 2
