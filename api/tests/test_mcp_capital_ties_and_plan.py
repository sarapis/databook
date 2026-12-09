"""Two capital-tool defects (owner: "fix them"), each pinned.

⚠⚠ DEFECT 29 — ONE PHASE CHOSEN ARBITRARILY AMONG SEVERAL AGENCY PROJECTS.
The Capital Projects Dashboard lists one row per AGENCY project (PID), and several
can sit under one capital project (FMS) id in one period: 71 FMS ids carry 225 rows
in May 2026; 73 spine projects carry several in their own period (measured
2026-10-12, local copy). The spine keeps one with no tie-break, so the public MCP
said of 850BBJ-Q (Queens borough-based jail) "Phase: Construction, Forecast
completion: February 18, 2024": that is PID 3882, "Dismantal of Queens Detention
Facility". PID 4440 ("BBJ Construction of New Queens Detention Facility",
"(Design Built)") and PID 4108 (a water main) were never mentioned. Owner's choice:
LIST ALL, every agency project with its own phase and forecast, and a line saying
there are several.

⚠⚠ DEFECT 44 — THE PLAN EDITION NAMED BY AN INTERNAL CODE. Every capital tool
printed "Capital Commitment Plan (CPDB), edition `fisa_2026`". The plan is now
named in words from the data: CPDB's code plus the date DCP published the dataset
(`dataset_registry.last_source_updated_at`), never a hand-typed code table.
"""
import asyncio
import datetime
import importlib.util
import os
import re

import pytest

HERE = os.path.dirname(__file__)
API = os.path.realpath(os.path.join(HERE, '..'))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# The router as the profile tests load it: real capitalmoney/fmsid, a stub Postgres.
_prof = _load('capital_profile_for_ties', os.path.join(HERE, 'test_capital_project_profile.py'))
cap, _StubPG, _spine_row = _prof.cap, _prof._StubPG, _prof._spine_row
# The MCP tests' fixture and payloads, reused rather than re-stubbed.
_mcpt = _load('mcp_capital_for_ties', os.path.join(HERE, 'test_mcp_capital.py'))
mcp_server = _mcpt.mcp_server
BBJ_Q, SOURCES, _text = _mcpt.BBJ_Q, _mcpt.SOURCES, _mcpt._text

TODAY = datetime.date(2026, 10, 12)

# The three May 2026 Dashboard rows under 850BBJ-Q, as `_DASH_PROJECTS_SQL` returns them.
DASH_ROWS = [
    {'agency_key': '850', 'fms_id': 'BBJ-Q', 'period': '202605', 'pid': '3882',
     'name': 'Dismantal of Queens Detention Facility', 'phase': 'Construction',
     'phase_start': '04/25/2023', 'phase_end': '02/18/2024', 'forecast_completion': '02/18/2024'},
    {'agency_key': '850', 'fms_id': 'BBJ-Q', 'period': '202605', 'pid': '4108',
     'name': 'Installation of 48" Steel Trunk Water Main', 'phase': 'Construction',
     'phase_start': '02/28/2022', 'phase_end': '10/31/2023', 'forecast_completion': '10/31/2023'},
    {'agency_key': '850', 'fms_id': 'BBJ-Q', 'period': '202605', 'pid': '4440',
     'name': 'BBJ Construction of New Queens Detention Facility', 'phase': '(Design Built)',
     'phase_start': None, 'phase_end': None, 'forecast_completion': None},
]


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _with_sql(answers):
    """Patch the stub so a query containing a key returns its rows; else the queue."""
    orig = _StubPG.select_safe

    async def select_safe(sql, params):
        for key, rows in answers.items():
            if key in sql:
                _StubPG.seen.append((sql, list(params)))
                return rows
        return await orig(sql, params)
    _StubPG.select_safe = staticmethod(select_safe)
    return orig


# ── defect 29: the api serves every agency project ───────────────────────────

def test_every_agency_project_under_one_id_is_served_with_its_own_phase_850bbj_q():
    row = _spine_row(agency_key='850', fms_id='BBJ-Q', dash_period='202605',
                     dash_pid='3882', current_phase='Construction')
    block = cap._dashboard_projects_block(row, {('850', 'BBJ-Q'): [
        {'pid': r['pid'], 'name': r['name'], 'phase': r['phase'],
         'forecast_completion': r['forecast_completion']} for r in DASH_ROWS]}, today=TODAY)
    assert block['several'] is True and block['count'] == 3
    assert [i['pid'] for i in block['rows']] == ['3882', '4108', '4440']
    assert [i['phase'] for i in block['rows']] == ['Construction', 'Construction', '(Design Built)']
    assert block['rows'][0]['forecast_before_period'] is True
    assert block['rows'][2]['forecast_passed'] is None, 'no forecast is not a passed forecast'
    assert '3 agency projects' in block['note'] and 'May 2026' in block['note']
    assert block['spine_pid'] == '3882'


def test_one_agency_project_is_not_reported_as_several():
    row = _spine_row(agency_key='850', fms_id='BBJ-Q')
    block = cap._dashboard_projects_block(row, {('850', 'BBJ-Q'): [{'pid': '1'}]}, today=TODAY)
    assert block['several'] is False and block['note'] is None


def test_the_agency_projects_are_keyed_exactly_as_the_spine_keys_the_dashboard():
    sql = cap._DASH_PROJECTS_SQL
    assert 'k.id = upper(btrim(b."FMS ID"))' in sql
    assert 'k.period = btrim(b."Reporting Period")' in sql
    assert 'k.akey = coalesce(m.code, btrim(b."Managing Agency"))' in sql
    build = open(os.path.join(API, 'build_capital_projects.py'), encoding='utf-8').read()
    for expr in ('upper(btrim(b."FMS ID"))', 'coalesce(m.code, btrim(b."Managing Agency"))',
                 'btrim(b."Reporting Period")'):
        assert expr in build, f'the spine no longer keys the Dashboard on {expr}'


def test_the_fms_id_index_matches_the_agency_projects_join():
    sched = open(os.path.join(API, 'data_scheduler.py'), encoding='utf-8').read()
    assert '"capprojectsbudgetsandschedule": [("idx_cpbs_fms_id", \'upper(btrim("FMS ID"))\')]' in sched
    assert 'upper(btrim(b."FMS ID"))' in cap._DASH_PROJECTS_SQL


def test_the_project_payload_serves_every_agency_project():
    _StubPG.seen = []
    _StubPG.queue = [[_spine_row(agency_key='850', fms_id='BBJ-Q', dash_pid='3882',
                                 current_phase='Construction', forecast_completion='02/18/2024')]]
    orig = _with_sql({'max(dash_period)': [{'period': '202605'}],
                      'capprojectsbudgetsandschedule b': DASH_ROWS,
                      'dataset_registry': []})
    try:
        out = _run(cap.capital_project('850BBJ-Q'))
    finally:
        _StubPG.select_safe = orig
    ap = out['schedule']['agency_projects']
    assert ap['several'] and [i['pid'] for i in ap['rows']] == ['3882', '4108', '4440']
    sql, params = next(s for s in _StubPG.seen if 'capprojectsbudgetsandschedule b' in s[0])
    assert params == [['850'], ['BBJ-Q'], ['202605']]


def test_the_list_serves_every_agency_project_beside_the_row():
    _StubPG.seen = []
    _StubPG.queue = [[{'n': 1}], [_spine_row(agency_key='850', fms_id='BBJ-Q',
                                             current_phase='Construction')]]
    orig = _with_sql({'capprojectsbudgetsandschedule b': DASH_ROWS})
    try:
        out = _run(cap.capital_projects(q='detention'))
    finally:
        _StubPG.select_safe = orig
    r = out['rows'][0]
    assert r['agency_project_count'] == 3
    assert [i['phase'] for i in r['agency_projects']['rows']] == [
        'Construction', 'Construction', '(Design Built)']


# ── defect 29: the tools list them all ───────────────────────────────────────

def _bbj_q_with_three():
    rows = [dict(pid=r['pid'], name=r['name'], phase=r['phase'],
                 phase_is_standard=not (r['phase'] or '').startswith('('),
                 forecast_completion_label={'02/18/2024': 'February 18, 2024', '10/31/2023': 'October 31, 2023'}.get(
                     r['forecast_completion']),
                 forecast_passed=bool(r['forecast_completion']) or None,
                 forecast_before_period=bool(r['forecast_completion']) or None) for r in DASH_ROWS]
    sched = dict(BBJ_Q['schedule'], delay_reason='Scope change',
                 agency_projects={'count': 3, 'several': True, 'period_label': 'May 2026',
                                  'spine_pid': '3882', 'rows': rows})
    slip = {'available': True, 'total_months': 3.8, 'direction': 'later', 'publications': 4,
            'first': {'forecast_completion_label': 'December 29, 2023', 'period_label': 'May 2023'},
            'latest': {'forecast_completion_label': 'April 22, 2024', 'period_label': 'May 2024'}}
    return dict(BBJ_Q, schedule=sched, slippage=slip)


def test_the_project_tool_lists_every_agency_project_and_picks_none(mcp_server):
    mcp_server._test_payloads['/get/capital/project/850BBJ-Q'] = _bbj_q_with_three()
    out = _text(asyncio.run(mcp_server.get_project_details('850BBJ-Q')))
    assert 'lists 3 agency projects under this capital project id' in out
    for pid, name in (('3882', 'Dismantal of Queens Detention Facility'),
                      ('4108', 'Steel Trunk Water Main'),
                      ('4440', 'BBJ Construction of New Queens Detention Facility')):
        assert f'Agency project {pid}' in out and name in out, pid
    assert 'phase (Design Built) (a status the Dashboard publishes in parentheses' in out
    assert '- Phase: Construction' not in out, 'one agency project printed as THE phase'
    assert 'Forecast completion: February 18, 2024' not in out
    assert 'forecast completion February 18, 2024 (already past when the City published it)' in out
    assert 'moved' in out and 'The forecast completion (agency project 3882 only) moved' in out
    assert '(agency project 3882 only): Scope change' in out


def test_a_single_agency_project_prints_as_before(mcp_server):
    mcp_server._test_payloads['/get/capital/project/850BBJ-Q'] = BBJ_Q
    out = _text(asyncio.run(mcp_server.get_project_details('850BBJ-Q')))
    assert 'Forecast completion: February 18, 2024' in out and 'agency projects' not in out


def test_the_search_tool_lists_every_agency_project(mcp_server):
    three = _bbj_q_with_three()['schedule']['agency_projects']
    mcp_server._test_payloads['/get/capital/projects'] = {'total': 1, 'rows': [
        {'agency_key': '850', 'fms_id': 'BBJ-Q', 'maprojid': '850BBJ-Q', 'agency_acro': 'DDC',
         'description': 'Boro Based Jails New Queens Detention Facility DesignBuild',
         'in_current_plan': True, 'planned_total_usd': 3387410000.0, 'adopt_total_usd': 4608455000.0,
         'spent_total_usd': 241621986.85, 'current_phase': 'Construction',
         'agency_project_count': 3, 'agency_projects': three}]}
    res = asyncio.run(mcp_server.search_capital_projects('Queens detention', limit=5))
    out = _text(res)
    assert 'lists 3 agency projects' in out
    for pid in ('3882', '4108', '4440'):
        assert f'Agency project {pid}' in out, pid
    cell = mcp_server._cap_list_rows(mcp_server._test_payloads['/get/capital/projects']['rows'])[0]['phase']
    assert cell == '3 agency projects: 3882 Construction; 4108 Construction; 4440 (Design Built)'


# ── defect 44: the plan edition in words ─────────────────────────────────────

def test_the_plan_is_named_in_words_with_its_publication_date():
    pub = {'kind': 'published', 'date': datetime.datetime(2026, 8, 24, 15, 50, 51)}
    label = cap._plan_edition_label('fisa_2026', pub)
    assert label.startswith("the City's Capital Commitment Plan as compiled in the Department "
                            "of City Planning's Capital Projects Database")
    assert 'published by DCP on August 24, 2026' in label
    src = cap._sources({'as_of_plan': 'fisa_2026', 'as_of_dashboard': '202605'}, pub)[0]
    assert src['version'] == 'fisa_2026', 'the raw code stays for consumers that join on it'
    assert src['version_label'] == label


def test_an_unloaded_source_update_is_not_claimed_as_the_edition():
    """When DCP has published an update Databook has not loaded, the load date is
    stated, never the newer publication date."""
    src, ing = datetime.datetime(2026, 9, 1), datetime.datetime(2026, 8, 25)
    _StubPG.queue = []
    orig = _with_sql({'dataset_registry': [{'last_source_updated_at': src,
                                            'last_ingested_at': ing}]})
    try:
        pub = _run(cap._plan_published())
    finally:
        _StubPG.select_safe = orig
    assert pub == {'kind': 'loaded', 'date': ing}
    assert 'as loaded by Databook on August 25, 2026' in cap._plan_edition_label('fisa_2026', pub)


def test_the_overview_scope_and_project_endpoints_serve_the_words():
    for fn in ('capital_overview', 'capital_scope_stats', 'capital_project'):
        src = open(os.path.join(API, 'routers', 'capital.py'), encoding='utf-8').read()
        i = src.index(f'async def {fn}(')
        body = src[i:src.index('\n@router', i)]
        assert '_plan_published()' in body, f'{fn} names the plan by code alone'


def test_no_tool_names_the_plan_by_its_code(mcp_server):
    words = [dict(SOURCES[0], version_label=cap._plan_edition_label(
        'fisa_2026', {'kind': 'published', 'date': datetime.date(2026, 8, 24)})), SOURCES[1]]
    out = mcp_server._cap_sources(words)
    assert "Capital Commitment Plan as compiled in the Department of City Planning's" in out
    assert 'August 24, 2026' in out and 'May 2026 reporting period' in out
    # An api that has not been redeployed serves the code alone: still not its name.
    old = mcp_server._cap_sources(SOURCES)
    for text in (out, old):
        assert not re.search(r'edition\s*`?fisa_', text), text
        assert "DCP's version code fisa_2026" in text
    mcp_server._test_payloads['/get/capital/project/850BBJ-Q'] = dict(BBJ_Q, sources=words)
    detail = _text(asyncio.run(mcp_server.get_project_details('850BBJ-Q')))
    assert '- Sources: the City\'s Capital Commitment Plan' in detail
