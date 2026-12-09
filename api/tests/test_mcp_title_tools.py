"""MCP get_title_profile and find_titles (docs/TITLE-EXPLORER-PLAN.md): the title page's
Overview figures, read from the one owner (build_title_rollups' title_summary and
title_agency), never a source table of their own and never a name.

Run against a stubbed `query` (needs the `mcp` package; CI's api job sets REQUIRE_MCP=1).
"""
import asyncio
import datetime
import os
import re
import sys

import pytest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _m():
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import importlib.util
    import mcp_server
    # conftest mocks `modules`: the shared filter query must be the real one, loaded by path.
    spec = importlib.util.spec_from_file_location("titleanalysis_real", os.path.join(API, "modules", "titleanalysis.py"))
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    mcp_server.titleanalysis = real
    return mcp_server


SUMMARY = {'title_code': '10251', 'title': 'CLERICAL ASSOCIATE', 'in_titles_dataset': True,
           'union_description': 'CLERICAL TITLES DC37', 'people': 2763, 'people_agencies': 54,
           'positions': 2249, 'positions_agencies': 48, 'agencies': 59, 'provisionals': 108,
           'open_postings': 30, 'lists': 3, 'list_eligibles': 3730,
           'list_newest_established': datetime.date(2026, 10, 14), 'ttl_median_days': 673,
           'ttl_windows': 2, 'ttl_closed_windows': 2, 'next_exam_open': None, 'next_exam_close': None,
           'last_exam_close': datetime.date(2023, 6, 27), 'cl_year': 2025, 'exam_windows_5y': 2,
           'list_life_days': 1461, 'lists_terminated': 6, 'certs_5y': 465, 'cert_names_5y': 93836,
           'cert_vacancies_5y': 3490, 'names_per_vacancy': 26.9,
           'ps_publication': datetime.date(2026, 5, 12), 'prov_date': datetime.date(2026, 8, 31),
           'jobs_as_of': datetime.date(2026, 10, 21), 'matched': 1}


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


def _install(monkeypatch, m, routes):
    db = _DB(routes)
    monkeypatch.setattr(m, 'query', db.query)
    monkeypatch.setattr(m, 'query_one', db.query_one)
    return db


def _tables(db):
    return {t for sql, _ in db.calls for t in re.findall(r'\bFROM\s+(\w+)', sql)}


def test_the_profile_reads_the_rollups_pads_the_code_and_states_each_period(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [
        ('FROM title_summary', SUMMARY),
        ('FROM title_agency', [{'agency': 'Department of Social Services', 'org_id': 170010069, 'people': 487,
                                'positions': 417, 'provisionals': 28, 'open_postings': 5}])])
    out = asyncio.run(m.get_title_profile('10251'))
    assert _tables(db) <= {'title_summary', 'title_agency', 'title_spec', 'title_promotion_edge'}, \
        "the tool counts from a source table of its own"
    assert db.calls[0][1][0] == '10251'
    assert 'People on the Civil List: 2,763 in 54 agencies' in out and 'not positions' in out
    assert 'Budgeted positions: 2,249 in 48 agencies' in out
    assert 'median 673 days over 2 of 2 closed windows (calculated by Databook)' in out
    assert 'Civil List calendar year 2025' in out and 'published May 12, 2026' in out and 'August 31, 2026' in out
    assert 'Department of Social Services: 487 · 417 · 28 · 5' in out
    assert 'Exam windows in the last five years: 2' in out and 'median 1,461 days over 6 ended lists' in out
    assert 'Names certified per vacancy, five years: 26.9 (93,836 names for 3,490 vacancies; names, not hires)' in out
    asyncio.run(m.get_title_profile('4905'))
    assert db.calls[-2][1][0] == '04905', "an unpadded code misses the rollup's padded key"


def test_a_code_the_titles_dataset_omits_says_why_it_has_no_band(monkeypatch):
    m = _m()
    _install(monkeypatch, m, [('FROM title_summary', {**SUMMARY, 'in_titles_dataset': False}),
                              ('FROM title_agency', [])])
    out = asyncio.run(m.get_title_profile('10251'))
    assert "not in the City's civil service titles dataset" in out


def test_find_titles_filters_on_the_rollup_with_bound_parameters(monkeypatch):
    m = _m()

    async def org(_term):
        return {'id': 170010827, 'name': 'Department of Sanitation'}, []
    monkeypatch.setattr(m, '_workforce_org', org)
    db = _install(monkeypatch, m, [('FROM title_summary', [SUMMARY])])
    out = asyncio.run(m.find_titles(agency='sanitation', has_open_postings=True, min_agencies=5,
                                    exam_within_days=90, min_provisional_share=0.1, sort='agencies'))
    sql, params = db.calls[-1]
    assert _tables(db) <= {'title_summary', 'title_agency'}
    assert 'a.org_id = $1' in sql and params[0] == 170010827, "the agency filter is by identity, never a name"
    assert 'coalesce(s.open_postings, 0) > 0' in sql and 's.agencies >= $2' in sql
    assert 'ORDER BY s.agencies DESC' in sql
    assert '1 title matches used by Department of Sanitation' in out and '/t/10251/overview' in out


def test_find_titles_not_at_agency_is_titles_others_use(monkeypatch):
    m = _m()

    async def org(_term):
        return {'id': 1, 'name': 'X'}, []
    monkeypatch.setattr(m, '_workforce_org', org)
    db = _install(monkeypatch, m, [('FROM title_summary', [SUMMARY])])
    asyncio.run(m.find_titles(agency='x', not_at_agency=True))
    assert 'NOT EXISTS' in db.calls[-1][0] and 's.agencies > 0' in db.calls[-1][0]


def test_find_titles_refuses_a_sort_it_does_not_know(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [])
    out = asyncio.run(m.find_titles(sort='people; DROP TABLE users'))
    assert out.startswith('sort must be one of') and not db.calls


def test_get_title_positions_says_when_nobody_holds_the_title_in_the_newest_year(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [
        ('FROM nyccivilservicetitles', {'code': '00031', 'title': 'HCPPA'}),
        ('FROM title_summary', {'people': None, 'positions': None, 'cl_year': 2025,
                                'ps_publication': datetime.date(2026, 5, 12)})])
    out = asyncio.run(m.get_title_positions('31'))
    assert 'No one holds this title on the 2025 Civil List' in out
    assert not [s for s, _ in db.calls if 'EMPLOYEE NAME' in s], "a name sample is fetched for an empty title"


def test_find_titles_searches_the_citys_list_by_default_and_says_so(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [('FROM title_summary', [SUMMARY])])
    out = asyncio.run(m.find_titles())
    assert 's.in_titles_dataset' in db.calls[-1][0], "only codes in the City's titles list by default (agency users, 10-27)"
    assert "Only codes in the City's titles list" in out
    db = _install(monkeypatch, m, [('FROM title_summary', [SUMMARY])])
    out = asyncio.run(m.find_titles(include_outside_list=True))
    assert 's.in_titles_dataset' not in db.calls[-1][0] and "Only codes in" not in out


def test_find_titles_filters_and_prints_the_salaried_mean_beside_the_budgeted_one(monkeypatch):
    m = _m()
    db = _install(monkeypatch, m, [('FROM title_summary', [{**SUMMARY, 'salaried_mean_pay': 61234.5}])])
    out = asyncio.run(m.find_titles(min_salary=50000, max_salary=70000))
    sql, params = db.calls[-1]
    assert 's.salaried_mean_pay >= $' in sql and 's.salaried_mean_pay < $' in sql and 50000 in params and 70000 in params
    assert '$61,234' in out and 'salaried mean salary (Civil List)' in out and 'not pay received' in out


def test_find_titles_with_an_agency_ranks_and_prints_that_agencys_own_figures(monkeypatch):
    # 2026-12-02: find_titles(agency=DSS, sort=provisionals) ranked DSS's titles by their
    # CITY-WIDE provisionals (Maintenance Worker 313) while get_provisionals showed DSS's own
    # (Associate Benefits Opportunity Specialist 166). The agency's row of title_agency now
    # ranks and prints; City-wide figures are labelled as such.
    m = _m()

    async def org(_term):
        return {'id': 170010069, 'name': 'Department of Social Services'}, []
    monkeypatch.setattr(m, '_workforce_org', org)
    row = {**SUMMARY, 'title_code': '56316', 'title': 'ASSOCIATE BENEFITS OPPORTUNITY SPECIALIST', 'provisionals': 170,
           'here_people': 690, 'here_positions': 640, 'here_positions_mean': 74678, 'here_salaried_mean_pay': 75190,
           'here_provisionals': 166, 'here_open_postings': 12}
    db = _install(monkeypatch, m, [('FROM title_summary', [row])])
    out = asyncio.run(m.find_titles(agency='Department of Social Services', sort='provisionals', limit=5))
    sql, params = db.calls[-1]
    assert 'LEFT JOIN title_agency ag ON ag.title_code = s.title_code AND ag.org_id = $' in sql
    assert 'ORDER BY ag.provisionals DESC NULLS LAST' in sql, "ranked by the title's City-wide figure"
    assert params.count(170010069) == 2 and params[-1] == 5
    assert 'by provisionals at Department of Social Services' in out
    line = [x for x in out.splitlines() if x.startswith('- ASSOCIATE')][0]
    assert line.endswith(': 690 · 640 · $74,678 · $75,190 · 166 · 12; City-wide: 2,763 · 170 · 59 · 3 · 673'), line
    # Each agency-held figure ranks by the agency's own column; a title-wide one says so.
    for sort, col in (('people', 'ag.people'), ('positions', 'ag.positions'), ('pay', 'ag.positions_mean'),
                      ('salary', 'ag.salaried_mean_pay'), ('open_postings', 'ag.open_postings')):
        asyncio.run(m.find_titles(agency='dss', sort=sort))
        assert f'ORDER BY {col} DESC' in db.calls[-1][0], sort
    out = asyncio.run(m.find_titles(agency='dss', sort='time_to_list'))
    assert 'ORDER BY s.ttl_median_days DESC' in db.calls[-1][0] and 'time_to_list, a City-wide figure' in out


def _real(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(f"{name}_real", os.path.join(API, "modules", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_get_exams_holds_what_the_notices_own_text_does_not_carry(monkeypatch):
    # /get/exams passes each notice's text check to examnotices.attach; get_exams did not,
    # so a value the check HELD (not in the notice's text) still reached the chat.
    m = _m()
    for name in ("examschedule", "examnotices", "examlookup"):
        monkeypatch.setattr(m, name, _real(name))
    sha = "a" * 64
    sched = {"Title Code": "70210", "exam_title": "POLICE OFFICER", "exam_number": "7316",
             "application_period_start": "12/01/2026", "application_period_end_date": "12/14/2026",
             "open_competitive_promotion": "Open Competitive", "data_current_as_of": "07/22/2026",
             "title_code": "70210", "source": "open-data"}
    notice = {"exam_key": "7316", "notice_year": 2027, "status": "ok", "sha256": sha, "fee_usd": 39,
              "fee_waiver": True, "test_kind": "multiple-choice test", "test_date": None, "job_summary": None,
              "requirements": [], "tier": "ai", "model": "x", "extracted_at": None}
    check = {"exam_key": "7316", "notice_year": 2027, "sha256": sha,
             "checks": '{"fee_usd": false, "fee_waiver": true, "test_kind": true, "test_date": null}'}
    db = _install(monkeypatch, m, [('FROM exam_notice_check', [check]), ('FROM exam_notice ', [notice]),
                                   ('FROM examschedule', [sched])])
    out = asyncio.run(m.get_exams(exam_number="7316"))
    assert any('FROM exam_notice_check' in s for s, _ in db.calls), "the notices' text checks were not read"
    assert "fee $39" not in out and "Fee: not read by Databook" in out
    assert "test: multiple-choice test" in out and "machine check" in out


def test_find_titles_without_an_agency_or_with_not_at_agency_reads_the_city_wide_row(monkeypatch):
    m = _m()

    async def org(_term):
        return {'id': 1, 'name': 'X'}, []
    monkeypatch.setattr(m, '_workforce_org', org)
    db = _install(monkeypatch, m, [('FROM title_summary', [SUMMARY])])
    asyncio.run(m.find_titles(sort='provisionals'))
    assert 'title_agency ag' not in db.calls[-1][0] and 'ORDER BY s.provisionals DESC' in db.calls[-1][0]
    asyncio.run(m.find_titles(agency='x', not_at_agency=True, sort='provisionals'))
    assert 'title_agency ag' not in db.calls[-1][0] and 'ORDER BY s.provisionals DESC' in db.calls[-1][0]
