"""get_agency_workforce and get_provisionals (handoff 2026-10-19 §7 A7).

Both read the tables built after load (build_org_workforce, build_provisionals),
never payrolldata or the raw provisionals table. Run against prod's database in a
throwaway mcp container on 2026-10-19 before this test was written: Parks 478
provisionals on 2026-08-31 (pure 364, step 114; 195 at 25+ months), title 10251
108 across 16 agencies, the citywide newest date 13,528, the same figures the
Workforce tab and /t/10251/provisionals render. Stubbed here (the mcp package is
required in CI: REQUIRE_MCP=1).
"""
import asyncio
import datetime
import os
import sys

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _m():
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import mcp_server
    return mcp_server


class _DB:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _match(self, sql):
        for frag, val in self.routes:
            if frag in sql:
                return val
        return []

    async def query(self, sql, *params):
        self.calls.append((sql, params))
        v = self._match(sql)
        return v if isinstance(v, list) else [v]

    async def query_one(self, sql, *params):
        self.calls.append((sql, params))
        v = self._match(sql)
        return (v[0] if v else None) if isinstance(v, list) else v


def _install(monkeypatch, m, routes, ids=(170010846,)):
    db = _DB(routes)
    monkeypatch.setattr(m, 'query', db.query)
    monkeypatch.setattr(m, 'query_one', db.query_one)

    async def _ids(pg, term, logger=None):
        return list(ids)
    # The module's OWN reference, never an attribute of the shared `modules` mock:
    # on Python 3.14 monkeypatch's undo DELETES that attribute (it reads as absent),
    # and every later test that patches `modules.agencyalias.*` then fails.
    import types
    monkeypatch.setattr(m, 'agencyalias', types.SimpleNamespace(org_ids_for_term=_ids))
    return db


PARKS = {'id': 170010846, 'name': 'Department of Parks and Recreation', 'people': 13550}
D = datetime.date(2026, 8, 31)


def test_workforce_reads_the_built_tables_and_states_its_definitions(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [
        ('FROM wegov_orgs o', [PARKS, {'id': 170020073, 'name': 'Office of Parks, Recreation & Historic Preservation', 'people': None}]),
        ('FROM org_workforce_fy', [{'fiscal_year': 2025, 'people': 13550, 'starts': 3563, 'ceased': 3826,
                                    'gross': 600000000, 'ot': 1, 'other': 1}]),
        ('FROM org_workforce_titles', [{'fiscal_year': 2025, 'rank': 1, 'title': 'URBAN PARK RANGER', 'people': 300,
                                        'median_annual_base': None, 'gross': 1}]),
        ('FROM org_workforce_cl', [{'calendar_year': 2025, 'people': 12216}]),
        ('FROM provisionals_by_title', [{'report_date': D, 'total': 478, 'pure': 364, 'step': 114, 'm25': 195}]),
        ('max("Data Year")', {'y': '2022'}),
        ('FROM ll18payanddemo', [{'k': 'Male', 'n': 3306, 'withheld': 384}]),
    ])
    out = asyncio.run(m.get_agency_workforce('Parks'))
    assert '# Workforce: Department of Parks and Recreation (org 170010846)' in out
    assert 'Also matching: Office of Parks, Recreation & Historic Preservation (170020073)' in out
    assert '| FY2025 (July 1, 2024 to June 30, 2025) | 13,550 | 3,563 | 3,826 |' in out
    assert 'paid by the day or hour' in out, "a median never mixes day and hour rates into annual ones"
    assert 'Provisional employees on August 31, 2026: 478 (pure 364, step 114); 195 have served 25 months or more' in out
    assert 'these counts are a floor' in out
    assert 'https://databook.nyc/o/170010846-department-of-parks-and-recreation/workforce' in out
    sqls = ' '.join(sql for sql, _ in db.calls)
    assert 'payrolldata' not in sqls, 'the tool must read the built tables, never scan the payroll'


def test_workforce_says_when_nothing_matches(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [], ids=())
    assert asyncio.run(m.get_agency_workforce('zzqqxx')).startswith("No organization matches 'zzqqxx'")


def test_provisionals_pads_a_title_code_and_defaults_to_the_newest_date(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [
        ('sum(total) AS total', {'d': D, 'total': 108, 'pure': 103, 'step': 5, 'm0': 0, 'm10': 39, 'm25': 69}),
        ('ORDER BY total DESC', [{'agency_name': 'DEPARTMENT OF SOCIAL SERVICES', 'org_id': '170010069',
                                  'title_code': '10251', 'title_description': 'CLERICAL ASSOCIATE', 'total': 28, 'm25': 14}]),
    ])
    out = asyncio.run(m.get_provisionals(title='10251'))
    assert '**108** (pure 103, step 5)' in out and '| DEPARTMENT OF SOCIAL SERVICES | CLERICAL ASSOCIATE (10251) | 28 | 14 |' in out
    sql, params = db.calls[0]
    assert 'title_code = $1' in sql and params[0] == '10251'
    assert 'report_date = (SELECT max(report_date) FROM provisionals_by_title)' in sql
    asyncio.run(m.get_provisionals(title='5277'))
    assert db.calls[-2][1][0] == '05277', 'a title code is padded to five characters'


def test_provisionals_passes_a_report_date_as_text_and_refuses_a_bad_one(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [('sum(total) AS total', {'d': D, 'total': 0})])
    asyncio.run(m.get_provisionals(report_date='2025-08-31'))
    sql, params = db.calls[0]
    assert 'report_date = $1::text::date' in sql and params == ('2025-08-31',), \
        "a str bound to $n::date fails in asyncpg (the #892 hotfix)"
    # the date a tool's text prints ("August 31, 2025", the site's one format) is accepted back
    asyncio.run(m.get_provisionals(report_date='August 31, 2025'))
    assert db.calls[-1][1] == ('2025-08-31',)
    assert asyncio.run(m.get_provisionals(report_date='Aug 2025')) == 'report_date must be a date, e.g. `2026-03-31` or March 31, 2026.'


DSNY = {'id': 170010827, 'name': 'Department of Sanitation', 'people': 17528}
DSNY_FY = [{'fiscal_year': 2026, 'people': 17528, 'starts': 7143, 'ceased': 7463, 'gross': 1, 'ot': 1, 'other': 1},
           {'fiscal_year': 2025, 'people': 11144, 'starts': 778, 'ceased': 1197, 'gross': 1, 'ot': 1, 'other': 1},
           {'fiscal_year': 2024, 'people': 12065, 'starts': 1035, 'ceased': 1974, 'gross': 1, 'ot': 1, 'other': 1}]


def _t(fy, title, people, records, annual):
    return {'fiscal_year': fy, 'title': title, 'people': people, 'records': records, 'annual_base_count': annual}


def test_a_jump_driven_by_seasonal_titles_is_said_with_the_count_without_them(monkeypatch):
    # 2026-12-02: DSNY's people paid read 11,144 (FY2025) -> 17,528 (FY2026) with no note;
    # 6,220 of them were City Seasonal Aides, paid by the hour. Generic: any title paid
    # mostly by the day or hour, from the build's own per-title rollup.
    m = _m()
    db = _install(monkeypatch, m, [
        ('FROM wegov_orgs o', [DSNY]), ('FROM org_workforce_fy', DSNY_FY),
        ('FROM payroll_fy_title', [
            _t(2026, 'CITY SEASONAL AIDE', 6220, 6300, 4), _t(2026, 'SANITATION WORKER', 7596, 7700, 7700),
            _t(2026, 'JOB TRAINING PARTICIPANT', 300, 310, 0),
            _t(2025, 'SANITATION WORKER', 7500, 7600, 7600), _t(2025, 'JOB TRAINING PARTICIPANT', 120, 125, 0),
            _t(2024, 'SANITATION WORKER', 8400, 8500, 8500), _t(2024, 'JOB TRAINING PARTICIPANT', 140, 150, 0)]),
    ], ids=(170010827,))
    out = asyncio.run(m.get_agency_workforce('170010827'))
    note = [x for x in out.splitlines() if x.startswith('⚠ FY2026')]
    assert note, out
    assert ('people paid rose by 6,384 (57%) from FY2025, and a net 6,400 of that rise is in titles paid mostly by '
            'the day or hour') in note[0]
    assert 'led by City Seasonal Aide 0 to 6,220; Job Training Participant 120 to 300' in note[0]
    assert 'the change is about -16 people' in note[0]
    assert not [x for x in out.splitlines() if x.startswith('⚠ FY2025')], "a 7.6% fall is not a jump"
    sql, params = [c for c in db.calls if 'payroll_fy_title' in c[0]][0]
    assert params == ('170010827', 2024, 2026) and 'payrolldata' not in sql


def test_a_jump_in_salaried_titles_gets_no_seasonal_note():
    m = _m()
    fy = [{'fiscal_year': 2026, 'people': 2000}, {'fiscal_year': 2025, 'people': 1000}]
    rows = [_t(2026, 'CLERICAL ASSOCIATE', 1500, 1500, 1500), _t(2025, 'CLERICAL ASSOCIATE', 500, 500, 500),
            _t(2026, 'CITY SEASONAL AIDE', 100, 100, 0)]
    assert m._workforce_jump_notes(fy, rows) == []
    # A fall driven by seasonal titles leaving is said too.
    fy = [{'fiscal_year': 2026, 'people': 1000}, {'fiscal_year': 2025, 'people': 2000}]
    rows = [_t(2025, 'CITY SEASONAL AIDE', 1000, 1000, 0)]
    notes = m._workforce_jump_notes(fy, rows)
    assert len(notes) == 1 and 'fell by 1,000 (50%)' in notes[0] and 'City Seasonal Aide 1,000 to 0' in notes[0]
