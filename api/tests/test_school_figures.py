"""Guards for `modules/schoolfigures` — the school tiles' enrolment and school count.

The bug (measured on prod 2026-10-12): `"Data As Of"` is MM/DD/YYYY TEXT, and
every school tile picked its "latest" snapshot with a TEXT `max()`, which sorts
by month first. `12/18/2019` beat `09/09/2026`, so Brooklyn Tech read 5,937
students (Dec 2019) against 5,659 current, the city 1,012,342 against 863,190,
and every district likewise. The "2,131 schools" also counted 253 Closed and 35
never-opened records from the City's 2019-20 list.

BEHAVIOURAL guards run the module's own SQL in DuckDB over a fixture with the
real snapshot dates (a three-macro shim stands in for Postgres's TO_DATE /
to_char). A BANNED-PATTERN scan keeps a text max on the column out of `api/`
and `agent/`, so a sixth reader cannot reintroduce it.
"""
import importlib.util
import os
import re
import sys
import types

import pytest

duckdb = pytest.importorskip("duckdb")

_API = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ROOT = os.path.dirname(_API)


def _load(name, deps=None):
    spec = importlib.util.spec_from_file_location(
        f"_{name}_under_test", os.path.join(_API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    # ⚠ conftest replaces `modules` with a MagicMock; hand the module its real
    # dependency for the duration of the import, then put things back.
    saved = sys.modules.get("modules")
    if deps:
        pkg = types.ModuleType("modules")
        for k, v in deps.items():
            setattr(pkg, k, v)
        sys.modules["modules"] = pkg
    try:
        spec.loader.exec_module(mod)
    finally:
        if deps:
            if saved is None:
                sys.modules.pop("modules", None)
            else:
                sys.modules["modules"] = saved
    return mod


contractterm = _load("contractterm")
schoolfigures = _load("schoolfigures", {"contractterm": contractterm})
assert isinstance(schoolfigures.enrollment_sql("city"), str), "loaded a mock, not the module"

# The seven snapshots the City publishes for Brooklyn Tech (K430), with its
# real Org Enroll sums — the text max of these is 12/18/2019.
_K430 = {"04/27/2015": 5458, "09/12/2017": 5534, "01/08/2018": 5682,
         "01/31/2019": 5838, "12/18/2019": 5937, "01/04/2023": 5958,
         "09/09/2026": 5659}


def _db():
    con = duckdb.connect()
    # Postgres spellings the module emits, in DuckDB terms.
    con.execute("CREATE MACRO TO_DATE(s, f) AS CAST(strptime(s, '%m/%d/%Y') AS DATE)")
    con.execute("CREATE MACRO to_char(d, f) AS strftime(d, '%m/%d/%Y')")
    con.execute('CREATE TABLE scaenrollmentcapacity ("Geo Dist" VARCHAR, "Bldg ID" VARCHAR, '
                '"Org Enroll" VARCHAR, "Data As Of" VARCHAR)')
    rows = []
    for d, n in _K430.items():
        rows.append(("13", "K430", str(n), d))
    # A campus building in district 2 whose id is no school's location_code,
    # present only in the two newest snapshots; and an old-only building.
    rows += [("2", "M535", "1000", "09/09/2026"), ("02", "M535", "900", "01/04/2023"),
             ("2", "M999", "400", "12/18/2019"),
             ("2", "M535", "", "09/09/2026")]          # a CBO row with no enrolment
    con.executemany("INSERT INTO scaenrollmentcapacity VALUES (?, ?, ?, ?)", rows)
    # The school register (modules/schoolregister): every row a current school; a charter (DBN district 84)
    # counts in the geographic district where it sits.
    con.execute('CREATE TABLE school_register (location_code VARCHAR, report_year VARCHAR, geo_district VARCHAR)')
    con.executemany("INSERT INTO school_register VALUES (?, ?, ?)", [
        ("K430", "2025", "13"), ("M001", "2025", "2"), ("M002", "2025", "2"), ("X123", "2025", None)])
    return con


def _pg_to_duck(sql, param=None):
    # DuckDB's `~` is a FULL regex match; the module's patterns are anchored
    # or digit-only, so it means the same here.
    if param is not None:
        sql = sql.replace("$1", "'" + param + "'")
    return sql


def _one(con, sql, param=None):
    cur = con.execute(_pg_to_duck(sql, param))
    cols = [c[0] for c in cur.description]
    return dict(zip(cols, cur.fetchone()))


def test_the_newest_snapshot_is_picked_by_date_not_by_text():
    """The bug itself: 12/18/2019 sorts after 09/09/2026 as text."""
    con = _db()
    text_max = con.execute('SELECT max("Data As Of") FROM scaenrollmentcapacity').fetchone()[0]
    assert text_max == "12/18/2019", "fixture no longer reproduces the text-max trap"
    r = _one(con, schoolfigures.enrollment_sql("building"), "K430")
    assert r["as_of"] == "09/09/2026"
    assert int(r["res"]) == 5659, "Brooklyn Tech must read its 2026 enrolment, not 5,937 (Dec 2019)"


def test_city_and_district_figures_carry_their_snapshot_date():
    con = _db()
    city = _one(con, schoolfigures.enrollment_sql("city"))
    assert city["as_of"] == "09/09/2026"
    assert int(city["res"]) == 5659 + 1000, "the old-only building (M999) is not current"
    # District by the SCA report's own "Geo Dist", leading zeros folded either side.
    for d in ("2", "02"):
        r = _one(con, schoolfigures.enrollment_sql("district"), d)
        assert int(r["res"]) == 1000 and r["as_of"] == "09/09/2026"


def test_a_building_absent_from_the_report_is_null_never_zero():
    con = _db()
    r = _one(con, schoolfigures.enrollment_sql("building"), "ZZZZ")
    assert r["res"] is None and r["as_of"] is None
    f = schoolfigures.figures(None, r, 1_000_000.0)
    assert f["students_no"] is None and f["pcosts_per_student"] is None, \
        "cost per student must not divide by a default"


def test_a_closed_building_reads_its_own_last_snapshot_dated():
    con = _db()
    r = _one(con, schoolfigures.enrollment_sql("building"), "M999")
    assert int(r["res"]) == 400 and r["as_of"] == "12/18/2019"


def test_the_school_count_is_the_register_with_its_school_year():
    con = _db()
    city = _one(con, schoolfigures.schools_sql())
    f = schoolfigures.figures(city, {"res": 10, "as_of": "09/09/2026"}, 0)
    assert f["schools_no"] == 4 and f["schools_not_open_no"] == 0, "every register row is a current school"
    assert f["schools_year"] == "2024-25"
    d2 = _one(con, schoolfigures.schools_sql(district=True), "02")
    assert d2["open_no"] == 2 and d2["records_no"] == 2


def test_the_figures_name_the_register_table_the_register_owns():
    sr = _load("schoolregister")
    assert schoolfigures.REGISTER == sr.TABLE
    assert "schoollocations" not in schoolfigures.schools_sql() + schoolfigures.map_rows_sql() \
        + schoolfigures.charter_sql()


def test_school_year_labels():
    assert schoolfigures.school_year("2020") == "2019-20"
    assert schoolfigures.school_year(2000) == "1999-00"
    assert schoolfigures.school_year(None) is None
    assert schoolfigures.school_year("n/a") is None


def test_the_district_figure_never_joins_the_2019_locations_file():
    """The old join matched "Bldg ID" to a SCHOOL's location_code: campus
    buildings and every building since 2019-20 fell out (16% of students)."""
    sql = schoolfigures.enrollment_sql("district")
    assert "schoollocations" not in sql and '"Geo Dist"' in sql


_TEXT_MAX = re.compile(r'(max|min)\s*\(\s*"Data As Of"\s*\)|ORDER\s+BY\s+"Data As Of"', re.I)


def test_no_reader_takes_a_text_max_over_data_as_of():
    """Banned pattern across api/ and agent/: a raw MAX/MIN/ORDER BY on the
    MM/DD/YYYY column sorts by month. Route it through modules/schoolfigures
    (or contractterm.sql_date)."""
    problems = []
    for base in (_API, os.path.join(_ROOT, "agent")):
        for dp, dns, fns in os.walk(base):
            dns[:] = [d for d in dns if d not in ("tests", "__pycache__", "node_modules", ".venv")]
            for fn in fns:
                if not fn.endswith(".py"):
                    continue
                p = os.path.join(dp, fn)
                src = open(p, encoding="utf-8", errors="replace").read()
                for m in _TEXT_MAX.finditer(src):
                    line = src.count("\n", 0, m.start()) + 1
                    problems.append(f"{os.path.relpath(p, _ROOT)}:{line}")
    assert not problems, "text max/order over \"Data As Of\":\n  " + "\n  ".join(problems)


def test_every_school_tile_reads_through_the_owner():
    main = open(os.path.join(_API, "main.py"), encoding="utf-8").read()
    sched = open(os.path.join(_API, "data_scheduler.py"), encoding="utf-8").read()
    assert main.count("schoolfigures.enrollment_sql(") == 3, "city, district, building"
    assert main.count("schoolfigures.schools_sql(") == 2, "city, district"
    assert "schoolfigures.enrollment_sql('city')" in sched
    assert "schoolfigures.schools_sql(" in sched


# The MCP school search reads many buildings in one scan (enrollment_by_building_sql);
# it must give each building exactly its page tile's figure and date.

def test_batched_enrolment_matches_the_single_building_figure():
    con = duckdb.connect()
    con.execute("CREATE MACRO TO_DATE(s, f) AS CAST(strptime(s, '%m/%d/%Y') AS DATE)")
    con.execute("CREATE MACRO to_char(d, f) AS strftime(d, '%m/%d/%Y')")
    con.execute('CREATE TABLE scaenrollmentcapacity ("Geo Dist" VARCHAR, "Bldg ID" VARCHAR, '
                '"Org Enroll" VARCHAR, "Data As Of" VARCHAR)')
    k430 = {"04/27/2015": 5458, "12/18/2019": 5937, "01/04/2023": 5958, "09/09/2026": 5659}
    rows = [("13", "K430", str(n), d) for d, n in k430.items()]
    rows += [("2", "M999", "400", "12/18/2019"),                                # closed: last figure
             ("2", "M535", "600", "09/09/2026"), ("2", "M535", "400", "09/09/2026"),  # two orgs
             ("2", "M535", "", "09/09/2026"), ("2", "M535", "900", "01/04/2023"),
             ("2", "M777", "", "09/09/2026"), ("2", "M777", "50", "01/04/2023")]   # newest is blank
    con.executemany("INSERT INTO scaenrollmentcapacity VALUES (?, ?, ?, ?)", rows)
    codes = ["K430", "M999", "M535", "M777", "ZZZZ"]
    batched = schoolfigures.enrollment_by_building_sql().replace(
        "ANY($1::text[])", "ANY(['" + "','".join(codes) + "'])")
    got = {r[0]: (r[1], r[2]) for r in con.execute(batched).fetchall()}
    for code in codes:
        single = con.execute(schoolfigures.enrollment_sql("building").replace("$1", f"'{code}'")).fetchone()
        if code not in got:
            assert single[0] is None, code
            continue
        res, as_of = got[code]
        assert (None if res is None else int(res)) == (None if single[0] is None else int(single[0])), code
        assert as_of == single[1], code
    assert int(got["K430"][0]) == 5659 and got["K430"][1] == "09/09/2026", "the text max (12/18/2019) won"
    assert int(got["M535"][0]) == 1000
    assert got["M777"][0] is None, "a building whose newest row is blank reads NULL, as its page tile does"
    assert "ZZZZ" not in got


# ---- Capital projects: the count and the money are one set (2026-10-23) ----
#
# "# of Projects" counted SCA's under-construction list (965) beside the schedules
# file's money ($18.4B over 7,534 projects); a school's tile counted schedule ROWS
# (phases). These run `projects_sql` over a fixture with the shapes that matter:
# a project with several phases, a phase whose budget is a programme CODE, two
# projects sharing a DSF number across buildings, and a zero-padded district.

def _projects_db():
    con = duckdb.connect()
    con.execute(
        'CREATE TABLE scacapitalprojectschedules ("Project Geographic District" VARCHAR, '
        '"Project Building Identifier" VARCHAR, "Project Description" VARCHAR, '
        '"Project Phase Name" VARCHAR, "Project Budget Amount" VARCHAR, '
        '"Total Phase Actual Spending Amount" VARCHAR, "DSF Number(s)" VARCHAR)')
    con.executemany("INSERT INTO scacapitalprojectschedules VALUES (?, ?, ?, ?, ?, ?, ?)", [
        # K564 boiler: four phases, four different budgets -> ONE project
        ("15", "K564", "BOILER", "Scope", "100", "90", "DSF1"),
        ("15", "K564", "BOILER", "Design", "500", "400", "DSF1"),
        ("15", "K564", "BOILER", "Construction", "11000", "700", "DSF1"),
        ("15", "K564", "BOILER", "CM,F&E", "700", "100", "DSF1"),
        # K564 fountains: budget is a programme code -> counted, never summed
        ("15", "K564", "WATER FOUNTAINS", "Construction", "DOER", "1000", "DSF2"),
        # one DSF across two buildings in district 2 -> TWO projects
        ("2", "M001", "ROOFS", "Construction", "300", "", "DSF3"),
        ("02", "M002", "ROOFS", "Construction", "200", "50", "DSF3"),
    ])
    con.execute('CREATE TABLE scaactiveprojects ("Geographical District" VARCHAR, "Building ID" VARCHAR)')
    con.executemany("INSERT INTO scaactiveprojects VALUES (?, ?)",
                    [("15", "K564"), ("2", "M001"), ("5", "M046")])
    return con


def _projects(scope, *params):
    con = _projects_db()
    cur = con.execute(schoolfigures.projects_sql(scope), list(params))
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, cur.fetchone()))


def test_a_project_is_counted_once_however_many_phases_it_has():
    r = _projects("building", "K564")
    assert r["prj_no"] == 2, "boiler (4 phases) + fountains, never 5 rows"
    assert float(r["prj_budget"]) == 100 + 500 + 11000 + 700
    assert float(r["prj_costs"]) == 90 + 400 + 700 + 100 + 1000


def test_a_coded_budget_counts_the_project_and_adds_no_dollars():
    r = _projects("building", "K564")
    assert r["prj_budgeted_no"] == 1, "only the boiler has a dollar budget"
    assert r["prj_no"] - r["prj_budgeted_no"] == 1


def test_one_dsf_in_two_buildings_is_two_projects():
    r = _projects("city")
    assert r["prj_no"] == 4, "boiler, fountains, roofs at M001, roofs at M002"


def test_the_count_and_the_money_are_one_set_at_every_scope():
    city = _projects("city")
    assert float(city["prj_budget"]) == 12300 + 300 + 200
    assert city["prj_active_no"] == 3, "the under-construction subset is stated apart"
    d2 = _projects("district", "2")
    assert d2["prj_no"] == 2, "'02' and '2' are one district, by SCA's own column"
    assert float(d2["prj_budget"]) == 500
    assert d2["prj_active_no"] == 1
    assert _projects("building", "M046")["prj_no"] == 0
    assert _projects("building", "M046")["prj_active_no"] == 1
    assert _projects("building", "M046")["prj_budget"] is None, "no dollar budget is NULL, never 0"


def test_every_project_tile_reads_through_the_owner():
    main = open(os.path.join(_API, "main.py"), encoding="utf-8").read()
    sched = open(os.path.join(_API, "data_scheduler.py"), encoding="utf-8").read()
    assert main.count("schoolfigures.projects_sql(") == 3, "city, district, building"
    assert "schoolfigures.projects_sql('city')" in sched
    # No second reader may count the under-construction list as "the projects".
    for rel, src in (("main.py", main), ("data_scheduler.py", sched)):
        assert not re.search(r"count\(\*\)[^'\"]*FROM\s+scaactiveprojects", src), \
            f"{rel} counts scaactiveprojects itself; read schoolfigures.projects_sql"
