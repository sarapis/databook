"""The MCP school and facility tools say what the school pages and the Facilities Database say.

Measured on the public MCP 2026-10-12, before this fix (defect numbers from the tool review):
- 16 `search_schools("Stuyvesant")` returned 7 Facilities Database rows: the same charter
  school again as SONYC and COMPASS after-school programs, a community center, a private
  satellite site. No school code, status or year.
- 17 `search_facilities(facility_type="Firehouse", borough="Manhattan")` printed
  "Found 25 facilities" (the default limit); there are 48.
- 18 `get_school_stats()` printed "Total: 6,050 education facilities" (after-school programs,
  proprietary schools and colleges included), no count of public schools, no date. The
  /schools page says 1,843 open schools (2019-20 list) and 863,190 students as of 09/09/2026.
- 19 `search_facilities("Bellevue")` printed "(0.0000, 0.0000)" for a mobile van the
  source could not locate.
- 20 `get_facility_types()` printed the 50 largest types under "all facility types", no total,
  with DAY CARE AND PRE-KINDERGARTEN as a heading four times.
- 41 `search_schools` gave no school code and no link to the school's page.

Since 2026-11-30 both school tools read the school REGISTER (modules/schoolregister: DOE's newest
Quality Reports, placed on their buildings), not the 2019-20 School Locations list, and a school's
enrollment is its BUILDING's (the register's `bldg`), never the building whose code equals the
school's (test_the_enrolment_is_the_school_s_building_not_its_code).

The tools run here against a stubbed `query`/`query_one`. The batched enrolment SQL the
search shares with the pages runs in DuckDB in test_school_figures.py (the api job has
DuckDB; this file needs the `mcp` package, which CI's api job installs: REQUIRE_MCP=1).
"""
import ast
import asyncio
import datetime
import importlib.util
import os
import re
import sys
import types

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402


def _load(name, deps=None):
    """A real module from api/modules (conftest replaces the package with a MagicMock)."""
    spec = importlib.util.spec_from_file_location(
        f"_{name}_mcp_sf_under_test", os.path.join(API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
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


def _run(coro):
    return asyncio.run(coro)


def _src(fn_name):
    tree = ast.parse(open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read())
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == fn_name:
            return ast.get_source_segment(open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read(), node)
    raise AssertionError(f"{fn_name} not found")


# ── a stubbed database ────────────────────────────────────────────────────────

_K430 = dict(location_code='K430', dbn='13K430', name='Brooklyn Technical High School',
             address='29 FT GREENE PLACE', charter=False, level='High school', geo_district='13',
             district=13, bldg='K430', borough='Brooklyn')
_M475 = dict(_K430, location_code='M475', dbn='02M475', name='Stuyvesant High School',
             address='345 CHAMBERS STREET', geo_district='2', district=2, bldg='M475', borough='Manhattan')


class _DB:
    """Answers each SQL the tools send from canned rows, and records every call."""

    def __init__(self, **over):
        self.calls = []
        self.over = over

    def rows(self, sql, params):
        self.calls.append((sql, params))
        o = self.over
        if 'dataset_registry' in sql:
            return [{'last_source_updated_at': datetime.datetime(2026, 7, 16, 17, 33)
                     if params[0] == 'facilitydb' else datetime.datetime(2019, 9, 11, 13, 59)}]
        if 'scaenrollmentcapacity' in sql:
            if 'ANY($1::text[])' in sql:
                return [{'bldg': 'K430', 'res': 5659, 'as_of': '09/09/2026'}]
            return [o.get('students', {'res': 863190, 'as_of': '09/09/2026'})]
        if 'school_register' in sql:
            if 'GROUP BY 1, 2, 3' in sql:
                return o.get('breakdown', [
                    {'boro': 'K', 'managed': 'DOE', 'category': 'Elementary', 'n': 1000},
                    {'boro': 'M', 'managed': 'Charter', 'category': 'High school', 'n': 874}])
            if 'COUNT(*) AS n' in sql or 'count(*) AS n' in sql:
                return [{'n': o.get('school_n', 2), 'report_year': '2025'}]
            if 'max(report_year)' in sql:
                return [{'report_year': '2025'}]
            return o.get('schools', [_K430, _M475])
        if 'facilitydb' in sql:
            if 'GROUP BY facgroup' in sql:
                return o.get('types', [])
            if 'COUNT(*) AS n' in sql:
                return [{'n': o.get('fac_n', 48)}]
            return o.get('facilities', [])
        raise AssertionError(f"unexpected SQL: {sql[:200]}")

    async def query(self, sql, *params):
        return self.rows(sql, params)

    async def query_one(self, sql, *params):
        r = self.rows(sql, params)
        return r[0] if r else None

    def sql(self, needle):
        return [s for s, _ in self.calls if needle in s]


@pytest.fixture
def db(monkeypatch):
    def make(**over):
        d = _DB(**over)
        monkeypatch.setattr(mcp_server, 'query', d.query)
        monkeypatch.setattr(mcp_server, 'query_one', d.query_one)
        monkeypatch.setattr(mcp_server, 'schoolfigures', schoolfigures)
        monkeypatch.setattr(mcp_server, '_SCHOOLS', 'school_register s')
        return d
    return make


def _firehouse(i, lat='40.7787', lon='-73.9552'):
    return dict(uid=f'u{i}', facname=f'ENGINE {i}', address=f'{i} SOME STREET', boro='MANHATTAN',
                zipcode='10028', facgroup='EMERGENCY SERVICES', facsubgrp='FIRE SERVICES',
                factype='FIREHOUSE', latitude=lat, longitude=lon, optype='Public',
                opname='Fire Department of New York City')


# ── 16: search_schools reads the school list, not the Facilities Database ────────

def test_16_search_schools_reads_the_school_register(db):
    d = db()
    out = _run(mcp_server.search_schools(query_text='Stuyvesant'))
    assert not d.sql('facilitydb'), "search_schools reads the Facilities Database again"
    assert not d.sql('schoollocations'), "search_schools reads the 2019-20 list again"
    assert d.sql('school_register')
    assert 'school code K430' in out and "on DOE's 2024-25 list" in out
    assert 'COMPASS' not in out and 'AFTER-SCHOOL' not in out
    assert 'Grades' not in out and 'grades 09' not in out, "no current source publishes grades"


def test_16_after_school_and_pre_k_are_sent_to_search_facilities(db):
    d = db()
    for kind in ('after-school', 'Pre-K', 'day care', 'private'):
        out = _run(mcp_server.search_schools(school_type=kind))
        assert 'search_facilities' in out, kind
    assert not d.calls, "a non-school kind still queried something"


def test_16_neither_school_tool_names_the_facilities_table():
    for fn in ('search_schools', 'get_school_stats'):
        assert 'facilitydb' not in _src(fn), f"{fn} reads the Facilities Database"


def test_16_the_server_reads_the_school_register_never_the_2019_list():
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    assert re.search(r'^_SCHOOLS = f"\{schoolregister\.TABLE\} s"$', src, re.M)
    assert not re.search(r"schoollocations", src), "the MCP server names the 2019-20 list again"
    for fn in ('search_schools', 'get_school_stats'):
        body = _src(fn)
        assert '{_SCHOOLS}' in body, fn
        assert 'principal_name' not in body.lower() and 'grades_text' not in body.lower(), fn


def test_16_include_closed_says_the_register_holds_current_schools_only(db):
    db(school_n=0)
    out = _run(mcp_server.search_schools(query_text='Old School', include_closed=True))
    assert 'No schools found' in out and 'current schools only' in out


# ── 17: "Found N" is the number of matches, never the row limit ─────────────────

def test_17_search_facilities_states_the_total_when_the_list_is_cut(db):
    d = db(fac_n=48, facilities=[_firehouse(i) for i in range(25)])
    out = _run(mcp_server.search_facilities(facility_type='Firehouse', borough='Manhattan'))
    assert out.startswith('Found 48 facilities; listing the first 25'), out[:120]
    assert 'Found 25' not in out
    count_sql = [s for s in d.sql('COUNT(*) AS n')][0]
    assert 'LIMIT' not in count_sql


def test_17_search_facilities_with_everything_listed_says_found_n(db):
    db(fac_n=3, facilities=[_firehouse(i) for i in range(3)])
    out = _run(mcp_server.search_facilities(facility_type='Firehouse'))
    assert out.startswith('Found 3 facilities:') and 'listing the first' not in out


def test_17_search_schools_states_the_total_when_the_list_is_cut(db):
    db(school_n=780)
    out = _run(mcp_server.search_schools(school_type='Elementary', limit=2))
    assert out.startswith('Found 780 schools; listing the first 2'), out[:120]


# ── 18: get_school_stats counts open public schools, dated ──────────────────────

def test_18_school_stats_counts_register_schools_with_the_list_year_and_dated_students(db):
    d = db(school_n=1874)
    out = _run(mcp_server.get_school_stats())
    assert 'education facilities**' not in out and '6,050' not in out
    assert "**Schools: 1,874** (DOE's 2024-25 School Quality Reports" in out
    assert '2019-20' not in out and 'Closed' not in out
    assert '**Students: 863,190**, enrollment as of September 9, 2026' in out
    assert not d.sql('facilitydb')
    # The enrolment is the pages' own date-picked snapshot, never a text max.
    assert schoolfigures.enrollment_sql('city') in d.sql('scaenrollmentcapacity')
    assert 'search_facilities' in out, "no pointer to the other education facilities"


def test_18_school_stats_for_a_district_uses_the_reports_own_district(db):
    d = db(students={'res': 58491, 'as_of': '09/09/2026'}, school_n=130)
    out = _run(mcp_server.get_school_stats(district='02'))
    assert schoolfigures.enrollment_sql('district') in d.sql('scaenrollmentcapacity')
    assert '**Schools: 130**' in out and '58,491' in out and 'District 2' in out
    assert all(p == ('2',) for s, p in d.calls if 'school_register' in s or 'scaenrollment' in s)
    assert 's.geo_district = $1' in d.sql('school_register')[0]


def test_18_missing_enrolment_is_said_never_zero(db):
    db(students={'res': None, 'as_of': None})
    out = _run(mcp_server.get_school_stats())
    assert 'Students: not in the SCA enrollment report' in out and 'Students: 0' not in out


# ── 19: no fake coordinates ───────────────────────────────────────────────────

def test_19_an_unlocated_facility_prints_no_coordinates(db):
    db(fac_n=2, facilities=[_firehouse(1, '0', '0'), _firehouse(2, '0.000000', '0.000000')])
    out = _run(mcp_server.search_facilities(query_text='Bellevue'))
    assert '0.0000' not in out
    assert out.count('(not located by the source)') == 2


@pytest.mark.parametrize('lat,lon,want', [
    ('40.7180', '-74.0138', '(40.7180, -74.0138)'),
    ('0', '0', ''), (None, None, ''), ('', '', ''), ('40.7', '0', ''), ('nan', 'x', ''),
])
def test_19_coordinates_print_only_inside_new_york(lat, lon, want):
    assert mcp_server._nyc_coords(lat, lon) == want


# ── 20: get_facility_types is complete, totalled and grouped once ──────────────

_TYPES = [
    {'facgroup': 'DAY CARE AND PRE-KINDERGARTEN', 'facsubgrp': 'DAY CARE', 'factype': None, 'count': 2201},
    {'facgroup': 'TRANSPORTATION', 'facsubgrp': 'PARKING LOTS AND GARAGES', 'factype': None, 'count': 2638},
    {'facgroup': 'DAY CARE AND PRE-KINDERGARTEN', 'facsubgrp': 'DOE UNIVERSAL PRE-KINDERGARTEN',
     'factype': None, 'count': 1852},
    {'facgroup': 'LIBRARIES', 'facsubgrp': 'PUBLIC LIBRARIES', 'factype': None, 'count': 226},
]


def test_20_facility_types_lists_every_group_once_with_a_total(db):
    d = db(types=_TYPES)
    out = _run(mcp_server.get_facility_types())
    sql = d.sql('GROUP BY facgroup')[0]
    assert 'LIMIT' not in sql, "the listing is capped again"
    assert out.count('## DAY CARE AND PRE-KINDERGARTEN') == 1
    assert '**Total: 6,917 facilities** in 3 groups, 4 subgroups' in out
    # Largest group first: day care (4,053) before transportation (2,638) before libraries.
    order = [out.index(f'## {g}') for g in ('DAY CARE', 'TRANSPORTATION', 'LIBRARIES')]
    assert order == sorted(order)
    assert 'updated at source July 16, 2026' in out


def test_20_facility_types_for_a_group_lists_its_types(db):
    d = db(types=[{'facgroup': 'EMERGENCY SERVICES', 'facsubgrp': 'FIRE SERVICES',
                   'factype': 'FIREHOUSE', 'count': 219}])
    out = _run(mcp_server.get_facility_types(group='Emergency'))
    assert 'facgroup ILIKE $1' in d.sql('GROUP BY facgroup')[0]
    assert '- FIRE SERVICES > FIREHOUSE: 219' in out and '**Total: 219 facilities**' in out


# ── 41: school code and page link ─────────────────────────────────────────────

def test_41_each_school_has_its_code_dbn_and_databook_page(db):
    db()
    out = _run(mcp_server.search_schools(query_text='Brooklyn Tech'))
    assert 'school code K430, DBN 13K430' in out
    assert 'Page: https://databook.nyc/s/K430-brooklyn-technical-high-school' in out
    assert 'Students: 5,659 in building K430, as of September 9, 2026' in out
    assert 'building M475 is not in the SCA enrollment report' in out


def test_the_enrolment_is_the_school_s_building_not_its_code(db):
    """A school on a campus or in a newer building has another building's code: K350's is K805."""
    d = db(schools=[dict(_K430, location_code='K350', dbn='13K350', name='Urban Assembly School of Music and Art',
                         bldg='K805')])
    _run(mcp_server.search_schools(query_text='Urban Assembly'))
    enrol = [(s, p) for s, p in d.calls if 'ANY($1::text[])' in s][0]
    assert enrol[1] == (['K805'],), enrol[1]


@pytest.mark.parametrize('name,slug', [
    ('Brooklyn Technical High School', 'brooklyn-technical-high-school'),
    ('P.S. 001 Alfred E. Smith', 'ps-001-alfred-e-smith'),
    ("Children's Workshop School", 'childrens-workshop-school'),
    ('M.S. 255 Salk School of Science', 'ms-255-salk-school-of-science'),
])
def test_41_the_page_slug_matches_laravels_str_slug(name, slug):
    assert mcp_server._page_slug(name) == slug


def test_a_school_code_finds_its_school(db):
    d = db()
    _run(mcp_server.search_schools(query_text='13k430'))
    listing = [(s, p) for s, p in d.calls if 'ORDER BY' in s and 'school_register' in s][0]
    assert 's.dbn = $2' in listing[0] and '13K430' in listing[1]


def test_the_school_named_leads_a_name_search(db):
    """MCP overview 2026-12-02: search_schools("Stuyvesant") listed Stuyvesant High School THIRD,
    after two "Bedford Stuyvesant" charters (all three whole-word matches, then A-Z). The order is
    now: the name itself, names starting with the query as a whole word, other whole-word matches,
    then A-Z. (Checked in Postgres on those three names and on "P.S. 1" / "P.S. 100".)"""
    d = db()
    _run(mcp_server.search_schools(query_text='Stuyvesant'))
    sql, params = [(s, p) for s, p in d.calls if 'ORDER BY' in s and 'school_register' in s][0]
    order = ' '.join(sql.split('ORDER BY', 1)[1].split())
    exact, prefix, word = (order.index('lower(s.name) = $'), order.index('left(lower(s.name)'),
                           order.index('(s.name ~* $'))
    assert exact < prefix < word < order.index('s.name, s.location_code')
    assert 'stuyvesant' in params, 'the exact-name comparison is on the lower-cased query'
