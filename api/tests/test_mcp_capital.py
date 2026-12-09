"""The capital MCP tools read the capital pages' own endpoints, never the retired series.

⚠⚠ THE DEFECT (measured on the public MCP, 2026-10-12). `search_capital_projects`,
`get_project_details`, `get_agency_projects` and `get_project_milestones` read
`capitalprojectsdollarscomp` / `capitalprojectsmilestones`, the OMB series NYC retired on
2023-10-26, while every page reads the spine. They printed its THOUSANDS as dollars
(Croton Filtration Plant "Current Budget: $2,865,791.00" = $2.87B in 2023), could not
resolve "DOT" or "Education", missed every project created after October 2023 (the four
borough-based jails' 2026 figures), and the milestones tool always returned nothing.
`get_organization_profile` ("Active Capital Projects: 1,363" for Parks, against its tab's
2,798) and `get_database_overview` ("Capital projects: 72,437 records") carried the same
series, and `get_hearing_briefing` selected four columns `capitalprojectslist` does not
have, so its capital block always failed into a WARNING.

Static guards run everywhere; the behavioural ones need the `mcp` package (skipped in
the api job unless REQUIRE_MCP=1, as test_mcp_spending.py).
"""
import ast
import asyncio
import copy
import os
import re
import sys

import pytest

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
SRC = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
TREE = ast.parse(SRC)
FUNCS = {n.name: n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
CAPITAL_TOOLS = ('search_capital_projects', 'get_project_details', 'get_agency_projects',
                 'get_capital_district')
RETIRED = ('capitalprojectsdollarscomp', 'capitalprojectsmilestones')


def _code(fn):
    """A function's code as the parser sees it: no comments, no docstring."""
    node = copy.deepcopy(fn)
    if node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant):
        node.body = node.body[1:] or [ast.Pass()]
    node.decorator_list = []
    return ast.unparse(node)


def _is_tool(fn):
    return any(isinstance(getattr(d, 'func', d), ast.Attribute) and getattr(d, 'func', d).attr == 'tool'
               for d in fn.decorator_list)


# ── static guards ────────────────────────────────────────────────────────────

def test_no_mcp_code_reads_the_series_nyc_retired_in_2023():
    """⚠⚠ The headline guard: no SQL in the MCP server names the retired tables. The
    spine keeps that series as LABELLED history, served by the project endpoint."""
    for name, fn in FUNCS.items():
        code = _code(fn)
        for t in RETIRED:
            assert not re.search(r'(?i)\b(FROM|JOIN)\s+"?' + t, code), f'{name} reads {t}'
        assert not re.search(r'(?i)\bFROM\s+"?capitalprojectslist\b', code), (
            f'{name} queries the CPDB table directly; read the capital endpoints instead')


def test_every_capital_tool_reads_the_capital_pages_endpoints():
    for name in CAPITAL_TOOLS:
        assert name in FUNCS and _is_tool(FUNCS[name]), f'{name} is not a registered tool'
        code = _code(FUNCS[name])
        assert re.search(r"_ds_get\(\s*f?['\"]/get/capital/", code), f'{name} reads no capital endpoint'
        assert not re.search(r'\bquery(_one)?\(', code), f'{name} runs its own SQL'


def test_the_milestones_tool_is_retired():
    """It read the retired milestone series and always returned nothing."""
    assert 'get_project_milestones' not in FUNCS


def test_the_capital_endpoints_resolve_to_their_tables_for_answer_records():
    spec = __import__('importlib.util').util.spec_from_file_location(
        'answersources_for_capital', os.path.join(API, 'modules', 'answersources.py'))
    mod = __import__('importlib.util').util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    t = mod.tool_sources(SRC)
    for name in CAPITAL_TOOLS:
        assert 'capitalprojectslist' in t[name], (name, t[name])
        assert not [s for s in t[name] if s.startswith('endpoint:')], (name, t[name])


def test_the_hearing_brief_never_reads_the_retired_capital_columns():
    """The brief's capital block selected columns `capitalprojectslist` no longer has. #769
    (merged first) dropped that block as "not included" rather than print it wrong; whichever
    way a brief ever shows capital again, it reads the capital pages' endpoint, never these."""
    code = _code(FUNCS['get_hearing_briefing'])
    for col in ('MAN_AGENCY_NAME', 'TOTAL_PLAN_COMMTMTS', 'SHORT_DESCRIPTION', 'capitalprojectslist'):
        assert col not in code, col
    assert '/get/capital/projects' in code or 'Capital projects: not included' in code


def test_the_overview_and_org_profile_carry_no_retired_count():
    assert 'capitalprojectsdollarscomp' not in _code(FUNCS['get_database_overview'])
    assert '/get/capital/overview' in _code(FUNCS['get_database_overview'])
    prof = _code(FUNCS['get_organization_profile'])
    assert 'Active Capital Projects' not in prof and '/projects' in prof


# ── behaviour, against stubbed endpoints ─────────────────────────────────────

MEASURES = [
    ('planned_usd', 'Planned commitments', 5104000.0, 9213),
    ('adopt_usd', 'Adopted', 3255883000.0, 11650),
    ('allocate_usd', 'Allocated', 365500000.0, 10767),
    ('committed_usd', 'Committed', 41700000.0, 5158),
    ('spent_usd', 'Spent', 2848700000.0, 7118),
    ('checkbook_usd', 'Paid (Checkbook NYC)', 1460000000.0, 6507),
]
NOTE = 'These are six separate measures, not stages of one pot. Subtracting one from another does not give an amount outstanding.'
SOURCES = [{'source': 'Capital Commitment Plan (CPDB)', 'version': 'fisa_2026'},
           {'source': 'Capital Projects Dashboard', 'period': '202605'}]


def _money(pop):
    return {'measures': [{'key': k, 'label': lab, 'value': v, 'population': p if pop else None}
                         for k, lab, v, p in MEASURES], 'note': NOTE}


BBJ_Q = {
    'available': True, 'found': True,
    'id': {'agency_key': '850', 'fms_id': 'BBJ-Q', 'maprojid': '850BBJ-Q'},
    'header': {'description': 'Boro Based Jails New Queens Detention Facility DesignBuild',
               'agency_name': 'Department of Design and Construction', 'agency_acro': 'DDC',
               'budget_lines': ['CO-0400'], 'scope_2023': None},
    'presence': {'in_current_plan': True, 'in_dashboard': True, 'note': 'x'},
    'money': _money(False),
    'schedule': {'available': True, 'current_phase': 'Construction', 'phase_is_standard': True,
                 'forecast_completion_label': 'February 18, 2024', 'delay_reason': None,
                 'schedule_period': {'available': True, 'period_label': 'May 2026',
                                     'reason_period_label': 'May 2024',
                                     'note': 'As published in the Capital Projects Dashboard for May 2026. '
                                             'The forecast completion date was already past when the City '
                                             'published it.'}},
    'history': {'rows': [{'source': 'dashboard', 'period_label': 'May 2026', 'budget_usd': 4474638690.85,
                          'spend_usd': 235524193.71}]},
    'slippage': {'available': False},
    'districts': {'groups': [], 'reason': 'This project has no published location, so it cannot be placed in a district.'},
    'sources': SOURCES,
}


@pytest.fixture
def mcp_server(monkeypatch):
    if os.environ.get('REQUIRE_MCP') != '1':
        pytest.importorskip('mcp')
    sys.path.insert(0, API)
    import mcp_server as m
    calls = []
    payloads = {}

    async def ds_get(path, **params):
        params = {k: v for k, v in params.items() if v not in (None, '')}
        calls.append((path, params))
        p = payloads.get(path)
        return p(params) if callable(p) else p

    async def no_sql(*a, **k):
        raise AssertionError('a capital tool ran SQL')

    async def groups(term, stored):
        hits = {'dot': ['DOT', 'Department of Transportation'],
                'health': None}.get(term.lower())
        if term.lower() == 'health':
            return [{'org_id': 1, 'label': 'Health and Hospitals Corporation', 'spellings': ['HHC']},
                    {'org_id': 2, 'label': 'Department of Health and Mental Hygiene', 'spellings': ['DOHMH']}]
        return [{'org_id': 170010841, 'label': 'Department of Transportation', 'spellings': hits}] if hits else []

    monkeypatch.setattr(m, '_ds_get', ds_get)
    monkeypatch.setattr(m, 'query', no_sql)
    monkeypatch.setattr(m, 'query_one', no_sql)
    monkeypatch.setattr(m, '_group_agency_strings', groups)
    m._test_calls, m._test_payloads = calls, payloads
    return m


def _text(r):
    return r if isinstance(r, str) else r.content[0].text


def test_a_project_prints_six_labelled_measures_in_dollars_not_thousands(mcp_server):
    mcp_server._test_payloads['/get/capital/project/826HED-545'] = dict(
        BBJ_Q, header=dict(BBJ_Q['header'], description='CROTON FILTRATION PLANT'))
    out = _text(asyncio.run(mcp_server.get_project_details('826HED-545')))
    assert '$2,865,791' not in out and 'Current Budget' not in out
    for _, label, _, _ in MEASURES:
        assert f'- {label}:' in out, label
    assert '- Adopted: $3.26B' in out and '- Spent: $2.85B' in out
    assert NOTE in out
    assert 'fisa_2026' in out and 'May 2026' in out
    assert 'seventh measure' in out, 'the Dashboard budget is named apart from CPDB adopted'


def test_a_past_forecast_is_printed_with_its_period_850bbj_q(mcp_server):
    mcp_server._test_payloads['/get/capital/project/850BBJ-Q'] = BBJ_Q
    out = _text(asyncio.run(mcp_server.get_project_details('850BBJ-Q')))
    assert 'Forecast completion: February 18, 2024' in out
    assert 'May 2026' in out and 'already past when the City published it' in out


def test_a_schedule_without_a_period_is_not_presented_as_current(mcp_server):
    sched = dict(BBJ_Q['schedule'])
    sched.pop('schedule_period')
    mcp_server._test_payloads['/get/capital/project/850BBJ-Q'] = dict(BBJ_Q, schedule=sched)
    out = _text(asyncio.run(mcp_server.get_project_details('850BBJ-Q')))
    assert 'do not present the date as current' in out


def test_a_shared_id_lists_the_agencies_and_never_picks_one(mcp_server):
    mcp_server._test_payloads['/get/capital/project/110WLM'] = {
        'available': True, 'found': False, 'ambiguous': True, 'choices': [
            {'agency_key': '856', 'agency_name': 'Department of Citywide Administrative Services',
             'fms_id': '110WLM', 'maprojid': '856110WLM', 'description': '110 WILLIAM STREET RELOCATION',
             'in_current_plan': True},
            {'agency_key': '068', 'agency_name': None, 'fms_id': '110WLM', 'maprojid': None,
             'description': None, 'in_current_plan': False}]}
    out = _text(asyncio.run(mcp_server.get_project_details('110WLM')))
    assert 'more than one agency' in out
    assert 'agency="856"' in out and 'agency="068"' in out
    assert '/p/856110WLM' in out and '/p/068110WLM' in out
    assert 'Planned commitments' not in out


def test_dot_resolves_and_both_counts_are_stated_apart(mcp_server):
    p = mcp_server._test_payloads
    p['/get/capital/projects/filters'] = {'agencies': [
        {'value': 'DOT', 'label': 'Department of Transportation', 'n': 1130}]}
    rows = [{'agency_key': '841', 'fms_id': 'HW34907', 'maprojid': '841HW34907', 'agency_acro': 'DOT',
             'wegov_org_id': '170010841', 'description': 'IN-HOUSE RESURFACING - CREWS&OTHER NON-ASPHALT OTPS',
             'in_current_plan': True, 'planned_total_usd': 1841855000.0, 'adopt_total_usd': 4240000000.0,
             'spent_total_usd': 2220000000.0, 'current_phase': '(Funding Agreement)'}]
    p['/get/capital/projects'] = lambda q: ({'total': 785, 'rows': rows} if q.get('in_plan') == 'true'
                                            else {'total': 345, 'rows': []})
    p['/get/capital/stats/org/170010841'] = {
        'found': True, 'projects': 785, 'money': _money(True), 'sources': SOURCES,
        'schedule': {'with_published_schedule': 674, 'in_construction': 20, 'completed': 30, 'late_forecast': 82}}
    out = _text(asyncio.run(mcp_server.get_agency_projects('DOT', limit=1)))
    assert 'No capital projects found' not in out
    assert '785 projects in the current Capital Commitment Plan' in out
    assert '1,130 projects carry its agency code' in out and '345 of them are not in the current' in out
    assert 'across 9,213 projects' in out, 'each measure carries its population'
    assert '[programme line?]' in out and "Databook's own rule" in out
    assert '/o/170010841-department-of-transportation/projects' in out


def test_an_ambiguous_agency_is_a_question_never_a_sum(mcp_server):
    mcp_server._test_payloads['/get/capital/projects/filters'] = {'agencies': [
        {'value': 'HHC', 'label': 'Health and Hospitals Corporation', 'n': 918},
        {'value': 'DOHMH', 'label': 'Department of Health and Mental Hygiene', 'n': 117}]}
    out = _text(asyncio.run(mcp_server.get_agency_projects('Health')))
    assert 'matches 2 agencies' in out and 'HHC' in out and 'DOHMH' in out
    assert '$' not in out


def test_search_states_the_true_total_and_labels_nameless_rows(mcp_server):
    mcp_server._test_payloads['/get/capital/projects'] = {'total': 631, 'rows': [
        {'agency_key': '846', 'fms_id': 'ACEDPR601', 'maprojid': None, 'agency_acro': None,
         'description': None, 'in_current_plan': False, 'planned_total_usd': None,
         'adopt_total_usd': None, 'spent_total_usd': None}]}
    out = _text(asyncio.run(mcp_server.search_capital_projects(agency='DPR', in_current_plan=False, limit=1)))
    assert '631 capital project(s) match' in out
    assert 'no name published; not in the current plan' in out
    assert 'planned commitments not published' in out and 'N/A' not in out
    assert '/p/846ACEDPR601' in out


def test_a_district_states_what_it_does_not_count(mcp_server):
    p = mcp_server._test_payloads
    p['/get/capital/stats/cc/33'] = {
        'found': True, 'projects': 223, 'in_current_plan': 223, 'money': _money(True), 'sources': SOURCES,
        'not_in_this_district': {'groups': [
            {'label': 'Citywide projects', 'count': 1482, 'note': 'apply everywhere'},
            {'label': 'Brooklyn projects with no published location', 'count': 1657, 'note': 'may or may not'},
            {'label': 'Projects with no published location at all', 'count': 4240, 'note': 'cannot be placed'}],
            'note': 'never added to them'}}
    p['/get/capital/projects/by-district/cc/33'] = {'count': 223, 'rows': []}
    out = _text(asyncio.run(mcp_server.get_capital_district('cc', '33')))
    assert '223 projects with a published location' in out
    for n in ('1,482', '1,657', '4,240'):
        assert n in out
    assert 'Not counted above (never added to it)' in out


def test_a_slice_never_carries_the_citywide_comparison_as_its_own(mcp_server, monkeypatch):
    """MCP audit 2026-12-02: the agency and district answers printed the CITYWIDE
    "adopted funding is more than twice planned commitments" (Parks: 1.6 times). The
    sentence is now computed from the slice's own measures (modules/capitalmoney.scoped_note)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('_capitalmoney_real',
                                                  os.path.join(API, 'modules', 'capitalmoney.py'))
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    monkeypatch.setattr(mcp_server, 'capitalmoney', real)
    slice_measures = [('planned_usd', 'Planned commitments', 1_000_000_000.0, 900),
                      ('adopt_usd', 'Adopted', 1_600_000_000.0, 1000),
                      ('allocate_usd', 'Allocated', 800_000_000.0, 950),
                      ('committed_usd', 'Committed', 250_000_000.0, 500),
                      ('spent_usd', 'Spent', 1_000_000_000.0, 700),
                      ('checkbook_usd', 'Paid (Checkbook NYC)', 900_000_000.0, 650)]
    money = {'measures': [{'key': k, 'label': lab, 'value': v, 'population': n}
                          for k, lab, v, n in slice_measures], 'note': real.NOT_A_FUNNEL_NOTE}
    p = mcp_server._test_payloads
    p['/get/capital/stats/cc/33'] = {'found': True, 'projects': 223, 'in_current_plan': 223, 'money': money,
                                     'sources': SOURCES, 'not_in_this_district': {}}
    p['/get/capital/projects/by-district/cc/33'] = {'count': 223, 'rows': []}
    p['/get/capital/projects/filters'] = {'agencies': [
        {'value': 'DOT', 'label': 'Department of Transportation', 'n': 1130}]}
    p['/get/capital/projects'] = lambda q: {'total': 1, 'rows': [
        {'wegov_org_id': '170010841', 'agency_key': '841', 'fms_id': 'X', 'maprojid': '841X'}]}
    p['/get/capital/stats/org/170010841'] = {'found': True, 'projects': 785, 'money': money,
                                             'sources': SOURCES, 'schedule': {}}
    for out in (_text(asyncio.run(mcp_server.get_capital_district('cc', '33'))),
                _text(asyncio.run(mcp_server.get_agency_projects('DOT')))):
        assert 'more than twice' not in out and 'Citywide,' not in out
        assert 'Here, adopted funding is 1.6 times planned commitments and committed is 25% of spent.' in out
        assert 'Subtracting one from another' in out
    # The citywide answer keeps the citywide sentence: it is about the city.
    p['/get/capital/overview'] = {'projects': 1, 'in_current_plan': 1, 'money': money, 'coverage': {},
                                  'sources': SOURCES}
    assert 'Citywide, adopted funding is more than twice' in _text(asyncio.run(mcp_server.get_agency_projects('')))
