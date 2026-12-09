"""The MCP tools for four site sections that had none (2026-12-02): district profiles,
City revenue, M/WBE spending, and a capital project's planned commitment lines (what the
minor-projects page lists).

Pinned here, by running the real tools against stubbed endpoints (payload shapes are
prod's, read 2026-12-02):
- each tool reads the endpoint its page reads and writes no SQL of its own;
- a district is named and linked as its page is (/d/{type}-{id}_{slug}, a section per
  tab on the four original types); a 2020 NTA is found by code or name; census figures
  print as the page prints them (one decimal on a decimal, the unreliable mark, the
  tract approximation said); a tab that is still being fetched or did not answer is
  never "no records", and an unknown district is said so;
- revenue states adopted / modified / recognized with the page's own realization, the
  page's floor in words, closed or in progress by the page's rule, one agency by
  identity or the candidates, never a sum; a failure is never $0;
- M/WBE: certified, woman-owned and emerging each apart, the sub-vendor figure beside
  and never added, an agency read by its org id, and no share computed;
- a project's planned commitment lines are listed, never summed.

Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1.
"""
import ast
import asyncio
import os
import re
import sys

import pytest

if os.environ.get('REQUIRE_MCP') != '1':
    pytest.importorskip('mcp')

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, API)
import mcp_server  # noqa: E402

NEW_TOOLS = ('get_district_profile', 'get_district_data', 'get_city_revenue', 'get_mwbe_spending',
             '_district_arg', '_district_url', '_district_get', '_census_value', '_cap_commitment_lines')


def _text(result):
    return result if isinstance(result, str) else result.content[0].text


def _run(coro):
    return asyncio.run(coro)


def _fn(name):
    f = getattr(mcp_server, name)
    return getattr(f, 'fn', f)


ORGS = {'Department of Sanitation': 170010827, 'Mayoralty': 170010002, 'Board of Elections': 170010003,
        'Department of Health and Mental Hygiene': 170010040, 'Health and Hospitals Corporation': 170010819}
ORG_NAMES = {170010827: 'New York City Department of Sanitation', 170010002: 'Office of the Mayor',
             170010003: 'Board of Elections', 170010040: 'Department of Health and Mental Hygiene',
             170010819: 'NYC Health + Hospitals'}


class FakeAlias:
    key = staticmethod(lambda n: ' '.join((n or '').split()).upper())

    @staticmethod
    def agency_strings_for_term(term, logger=None):
        return []

    @staticmethod
    async def org_ids_for_term(pg, term, logger=None):
        return {'DSNY': ['170010827']}.get((term or '').upper(), [])

    @staticmethod
    async def resolve_many(pg, names, logger=None):
        return {n.strip(): ORGS[n.strip()] for n in names if n and n.strip() in ORGS}

    @staticmethod
    async def org_names(pg, ids, logger=None):
        return {i: ORG_NAMES[i] for i in ids if i in ORG_NAMES}


# ── prod's shapes, 2026-12-02 ────────────────────────────────────────────────
CENSUS_CD = {
    'rows': [
        {'group': 'Population', 'indicator': 'Total population', 'estimate': 128393, 'moe': 3293,
         'percent': None, 'reliable': True, 'format': 'count'},
        {'group': 'Population', 'indicator': 'Median age', 'estimate': 35.64, 'moe': 0.46,
         'percent': None, 'reliable': True, 'format': 'decimal'},
        {'group': 'Race & ethnicity', 'indicator': 'Some other race, non-Hispanic', 'estimate': 1087, 'moe': 452,
         'percent': 0.008, 'reliable': False, 'format': 'count'},
        {'group': 'Housing', 'indicator': 'Median gross rent', 'estimate': 2942, 'moe': 101,
         'percent': None, 'reliable': True, 'format': 'money'},
    ],
    'population': 128393, 'status': 'ok', 'note': None, 'method': 'cdta',
    'geography': 'Community District Tabulation Area BK02', 'survey': 'ACS 2020–2024 five-year estimates',
    'source': {'name': 'NYC Planning Population FactFinder',
               'url': 'https://popfactfinder.planning.nyc.gov/explorer/cdtas/BK02'}}
TABS_CD = {'rows': [
    {'key': '311-requests', 'name': '311 Service Requests', 'citation': 'https://data.cityofnewyork.us/d/erm2-nwe9'},
    {'key': 'rodent-inspections', 'name': 'Rodent Inspections',
     'citation': 'https://data.cityofnewyork.us/d/p937-wjvj'}]}
RODENTS = {'total': 35012, 'limit': 1000,
           'source': {'name': 'Rodent Inspections', 'url': 'https://data.cityofnewyork.us/d/p937-wjvj'},
           'copy': True, 'as_of': '2026-12-02T06:06:53+00:00',
           'rows': [{'inspection_date': '2026-11-20T12:53:00.000', 'result': 'Passed', 'street_name': 'STATE STREET'},
                    {'inspection_date': '2026-11-20T12:42:00.000', 'result': 'Passed',
                     'street_name': 'LIVINGSTON STREET'},
                    {'inspection_date': '2026-11-19T09:00:00.000', 'result': 'Failed', 'street_name': 'SMITH STREET'}]}
LIVE_311 = {'total': None, 'limit': 1000, 'fetched_at': '2026-12-02T15:00:00Z',
            'source': {'name': '311 Service Requests', 'url': 'https://data.cityofnewyork.us/d/erm2-nwe9'},
            'rows': [{'created_date': '2026-12-02T10:00:00.000', 'complaint_type': 'Noise'}]}

REV_SUMMARY = {
    'available': True, 'latest_year': 2026, 'fiscal_year': 2026,
    'totals': {'adopted': 118347103250.0, 'modified': 135195014358.0, 'recognized': 128377430964.58,
               'realization': 0.9495722277497103},
    'by_year': [{'year': y, 'adopted': 1e11, 'modified': 1.1e11, 'recognized': 1.05e11} for y in range(2013, 2026)]
    + [{'year': 2026, 'adopted': 118347103250.0, 'modified': 135195014358.0, 'recognized': 128377430964.58}],
    'partial': [{'year': 2027, 'adopted': 121267363252.0, 'modified': 128519783321.0, 'recognized': 50035292066.53}],
    'by_category': [
        {'category': 'TAXES', 'modified': 86494393000.0, 'recognized': 86328707234.82, 'realization': 0.998084},
        {'category': 'State Grants and Contracts-Categorical', 'modified': 22119142448.0,
         'recognized': 21474316869.0, 'realization': 0.970848},
        {'category': 'Federal Grants and Contracts-Categorical', 'modified': 15115190461.0,
         'recognized': 8304278231.66, 'realization': 0.549399}]}
REV_2027 = dict(REV_SUMMARY, fiscal_year=2027,
                totals={'adopted': 121267363252.0, 'modified': 128519783321.0, 'recognized': 50035292066.53,
                        'realization': 0.3893197667596314})
REV_AGENCIES = {'available': True, 'fiscal_year': 2026, 'total': 3, 'page': 1, 'pages': 1,
                'realization_floor': 1000000, 'data': [
                    {'agency': 'Mayoralty', 'adopted': 85944123987.0, 'modified': 94747592597.0,
                     'recognized': 89436581887.32, 'org_id': 170010002, 'spellings': ['Mayoralty'],
                     'name': 'Office of the Mayor', 'realization': 0.9439456922956353},
                    {'agency': 'Department of Sanitation', 'adopted': 200e6, 'modified': 210e6,
                     'recognized': 190e6, 'org_id': 170010827, 'spellings': ['Department of Sanitation'],
                     'name': 'New York City Department of Sanitation', 'realization': 0.9047619},
                    {'agency': 'Board of Elections', 'adopted': 38000.0, 'modified': 38000.0,
                     'recognized': 2274856.02, 'org_id': 170010003, 'spellings': ['Board of Elections'],
                     'name': 'Board of Elections', 'realization': None}]}

MWBE = {'available': True,
        'by_category': [
            {'category': 'Individuals and Others', 'payment_count': 1043183, 'total_amount': 113000565669.33},
            {'category': 'Non-M/WBE', 'payment_count': 1960119, 'total_amount': 28809838583.0},
            {'category': 'Asian American', 'payment_count': 119988, 'total_amount': 1720234668.63}],
        'certified_mwbe': {'payment_count': 334579, 'total_amount': 3596828954.25},
        'woman_owned': {'payment_count': 203502, 'total_amount': 1640902066.08},
        'emerging': {'payment_count': 9, 'total_amount': 103511.4},
        'sub_vendor_reported': {
            'label': "reported by the prime as paid on to sub-vendors: part of the prime's payments, not added to paid",
            'certified_mwbe': {'payment_count': 11498, 'total_amount': 243900000.0},
            'woman_owned': {'payment_count': 0, 'total_amount': 0.0},
            'emerging': {'payment_count': 0, 'total_amount': 0.0}}}


@pytest.fixture
def stub(monkeypatch):
    st = {'ds': [], 'dd': [], 'district': {}, 'rev': {}, 'mwbe': MWBE}

    async def ds_get(path, **params):
        params = {k: v for k, v in params.items() if v not in (None, '')}
        st['ds'].append((path, params))
        if path == '/oce/revenue/summary':
            if 'fail' in st['rev']:
                return None
            fy = params.get('fiscal_year')
            assert fy is None or isinstance(fy, int)
            return REV_2027 if fy == 2027 else REV_SUMMARY
        if path == '/oce/revenue/agencies':
            return REV_AGENCIES
        if path == '/oce/spending/mwbe':
            return st['mwbe']
        if path == '/oce/transactions/charts':
            return {'by_year': {'labels': ['2023', '2024', '2025', '2026', '2027'], 'values': [1, 2, 3, 4, 5]}}
        if path == '/oce/transactions/facets':
            return {'agency': [{'value': 'Department of Sanitation', 'amount': 2e9, 'count': 100},
                               {'value': 'Mayoralty', 'amount': 1e9, 'count': 50}]}
        return None

    async def district_get(path):
        st['dd'].append(path)
        return st['district'].get(path, (404, {'detail': 'Unknown district'}))

    async def query(sql, *args):
        raise AssertionError('these tools read the page endpoints, never SQL: ' + sql[:80])

    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, '_district_get', district_get)
    monkeypatch.setattr(mcp_server, 'query', query)
    monkeypatch.setattr(mcp_server, 'agencyalias', FakeAlias)
    monkeypatch.setattr(mcp_server, '_current_fy', lambda today=None: 2027)
    return st


def _cd302(st, census=(200, CENSUS_CD), tabs=(200, TABS_CD)):
    st['district']['/get/district-data/cd/302/census'] = census
    st['district']['/get/district-data/cd/302/opendata'] = tabs


# ── the rules every new tool keeps ──────────────────────────────────────────

def test_the_new_tools_write_no_sql_and_never_say_ceiling():
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    seen = set()
    for node in ast.parse(src).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in NEW_TOOLS:
            seen.add(node.name)
            body = ast.get_source_segment(src, node)
            assert 'query(' not in body and 'select(' not in body, node.name
            low = body.lower()
            assert 'ceiling' not in low and 'authorized limit' not in low and 'headroom' not in low, node.name
    assert seen == set(NEW_TOOLS)


# ── districts ───────────────────────────────────────────────────────────────

def test_a_district_profile_prints_the_census_as_the_page_does_and_links_each_tab(stub):
    _cd302(stub)
    out = _text(_run(_fn('get_district_profile')('CD', '302')))
    assert '**Brooklyn Community District 2**' in out
    assert 'District page: https://databook.nyc/d/cd-302_community-district-302' in out
    assert '- Total population: 128,393 (± 3,293)' in out
    assert '- Median age: 35.6 (± 0.5)' in out                      # one decimal, as the page
    assert '1,087 (± 452), 0.8% [NYC Planning marks this estimate unreliable]' in out
    assert '- Median gross rent: $2,942 (± 101)' in out
    assert 'ACS 2020–2024 five-year estimates' in out and 'popfactfinder.planning.nyc.gov' in out
    assert 'https://databook.nyc/d/cd-302_community-district-302/census' in out
    assert 'dataset="rodent-inspections"' in out
    assert 'https://databook.nyc/d/cd-302_community-district-302/rodent-inspections' in out
    assert 'https://data.cityofnewyork.us/d/p937-wjvj' in out
    assert 'approximation' not in out                              # a CDTA is NYC Planning's own geography


def test_a_tract_built_census_says_it_is_an_approximation_and_a_new_type_has_one_page(stub):
    stub['district']['/get/district-data/pp/75/census'] = (200, dict(CENSUS_CD, method='tracts',
                                                                     geography='58 census tracts'))
    stub['district']['/get/district-data/pp/75/opendata'] = (200, {'rows': [
        {'key': 'shootings', 'name': 'Shootings', 'citation': 'https://data.cityofnewyork.us/d/5ucz-vwe8'}]})
    out = _text(_run(_fn('get_district_profile')('pp', '075')))
    assert '**Police Precinct 75**' in out
    assert 'https://databook.nyc/d/pp-75_police-precinct-75' in out
    assert 'approximation' in out
    assert '/d/pp-75_police-precinct-75/shootings' not in out       # one page for the new types


def test_an_nta_is_a_2020_code_or_name_and_a_2010_one_is_refused(stub):
    stub['district']['/get/district-data/nta/BK0101/census'] = (200, CENSUS_CD)
    stub['district']['/get/district-data/nta/BK0101/opendata'] = (200, {'rows': []})
    out = _text(_run(_fn('get_district_profile')('nta', 'Greenpoint')))
    assert '**Greenpoint (BK0101)**' in out
    assert 'https://databook.nyc/d/nta-BK0101_bk0101' in out
    assert 'none for this kind of district' in out
    out = _text(_run(_fn('get_district_profile')('nta', 'BK17')))          # a 2010 code
    assert 'No 2020 neighborhood' in out and '2010' in out
    assert not [p for p in stub['dd'] if 'BK17' in p]                   # never asked the api


def test_an_unknown_district_is_said_and_an_outage_is_never_none(stub):
    out = _text(_run(_fn('get_district_profile')('cd', '399')))
    assert 'Databook has no Community District 399' in out
    _cd302(stub, census=(503, {'detail': 'x'}), tabs=(504, {'detail': 'y'}))
    out = _text(_run(_fn('get_district_profile')('cd', '302')))
    assert 'not available right now' in out and 'still being fetched' in out
    assert 'never read this as none' in out and 'no records' in out
    assert 'Give dist_type' in _text(_run(_fn('get_district_profile')('borough', '3')))


def test_a_district_tab_prints_its_total_source_date_and_newest_rows(stub):
    _cd302(stub)
    stub['district']['/get/district-data/cd/302/opendata/rodent-inspections'] = (200, RODENTS)
    out = _text(_run(_fn('get_district_data')('cd', '302', 'rodent-inspections', limit=2)))
    assert '**Brooklyn Community District 2: Rodent Inspections**' in out
    assert 'Page: https://databook.nyc/d/cd-302_community-district-302/rodent-inspections' in out
    assert "Databook's daily copy" in out and 'December 2, 2026, 1:06 am' in out
    assert '35,012 in all' in out and 'newest 1,000' in out
    assert 'STATE STREET' in out and 'LIVINGSTON STREET' in out and 'SMITH STREET' not in out


def test_a_live_tab_whose_count_timed_out_says_so_never_zero(stub):
    _cd302(stub)
    stub['district']['/get/district-data/cd/302/opendata/311-requests'] = (200, LIVE_311)
    out = _text(_run(_fn('get_district_data')('cd', '302', '311-requests')))
    assert 'Read live, NYC Open Data, at December 2, 2026, 10:00 am.' in out
    assert 'the total did not come back in time' in out
    assert '0 in all' not in out


def test_no_dataset_or_an_unknown_one_lists_the_tabs_and_a_slow_one_is_not_empty(stub):
    _cd302(stub)
    out = _text(_run(_fn('get_district_data')('cd', '302')))
    assert '"311-requests": 311 Service Requests' in out and '"rodent-inspections"' in out
    out = _text(_run(_fn('get_district_data')('cd', '302', 'shootings')))
    assert "no tab 'shootings'" in out and '"311-requests"' in out
    stub['district']['/get/district-data/cd/302/opendata/rodent-inspections'] = (504, {'detail': 'slow'})
    out = _text(_run(_fn('get_district_data')('cd', '302', 'rodent-inspections')))
    assert 'still being fetched' in out and 'not a finding that there are no records' in out


# ── City revenue ────────────────────────────────────────────────────────────

def test_city_revenue_is_the_revenue_pages_figures_with_its_labels(stub):
    out = _text(_run(_fn('get_city_revenue')(limit=3)))
    assert '**NYC revenue, FY2026 (City fiscal year July 1, 2025 to June 30, 2026; closed)**' in out
    assert 'Revenue page: https://databook.nyc/finances/revenue?fiscal_year=2026' in out
    assert '- Adopted: $118,347.1M' in out and '- Modified: $135,195.0M (by year end)' in out
    assert '- Recognized: $128,377.4M' in out and '- Realization 95.0%' in out
    assert '1. TAXES: recognized $86,328.7M of modified $86,494.4M, realization 99.8%' in out
    assert ("1. Office of the Mayor [citywide revenue as Checkbook files it, not this office's own]: "
            "adopted $85,944.1M") in out
    assert "Checkbook files the City's citywide revenue under \"Mayoralty\"" in out
    assert 'Sanitation [citywide' not in out
    # the page's floor, in words: never a 5,986.5% ratio
    assert 'Board of Elections' in out and 'under $1.0M' in out and '5,986' not in out
    assert 'FY2027 recognized to date $50,035.3M' in out
    assert 'Never add them' in out
    assert ('/oce/revenue/agencies', {'limit': 200}) in stub['ds'] or \
        ('/oce/revenue/agencies', {'fiscal_year': 2026, 'limit': 200}) in stub['ds']


def test_a_year_in_progress_says_so_and_a_year_outside_the_data_is_refused(stub):
    out = _text(_run(_fn('get_city_revenue')(fiscal_year='FY2027')))
    assert 'FY2027 (City fiscal year July 1, 2026 to June 30, 2027; IN PROGRESS' in out
    assert '(current estimate)' in out and '- Recognized: $50,035.3M' in out
    assert 'outside it' in _text(_run(_fn('get_city_revenue')(fiscal_year=2005)))
    assert 'fiscal_year must be a year' in _text(_run(_fn('get_city_revenue')(fiscal_year='soon')))


def test_one_agency_is_its_page_row_by_identity_and_a_failure_is_never_zero(stub):
    out = _text(_run(_fn('get_city_revenue')(agency='DSNY')))
    assert '**New York City Department of Sanitation: revenue it collects, FY2026' in out
    assert '- Adopted: $200.0M' in out and '- Recognized: $190.0M' in out and '- Realization 90.5%' in out
    assert 'https://databook.nyc/o/170010827-' in out
    out = _text(_run(_fn('get_city_revenue')(agency='Board of Elections')))
    assert 'Realization not shown' in out and 'under $1.0M' in out
    assert 'citywide revenue' not in out
    # MCP audit 2026-12-02: the Mayor's row is Checkbook's citywide filing, said so.
    out = _text(_run(_fn('get_city_revenue')(agency='Mayoralty')))
    assert '- Recognized: $89,436.6M' in out
    assert "Note: Checkbook files the City's citywide revenue under \"Mayoralty\"" in out
    # Owner 12-04: say only what the data shows (the filing), no inference about what is in it.
    assert "so this row is Checkbook's citywide filing, not money the Office of the Mayor" in out
    assert 'taxes are filed' not in out
    assert 'agency OR category' in _text(_run(_fn('get_city_revenue')(agency='DSNY', category='taxes')))
    stub['rev']['fail'] = True
    out = _text(_run(_fn('get_city_revenue')()))
    assert 'not available right now' in out and 'never read this as $0' in out


def test_a_category_is_the_pages_row_and_an_unknown_one_lists_the_pages(stub):
    out = _text(_run(_fn('get_city_revenue')(category='taxes')))
    assert '**Revenue category TAXES: FY2026' in out
    assert '- Modified: $86,494.4M' in out and '- Recognized: $86,328.7M' in out
    out = _text(_run(_fn('get_city_revenue')(category='Grants')))
    assert "'Grants' matches 2" in out and '$' not in out
    out = _text(_run(_fn('get_city_revenue')(category='parking')))
    assert 'No revenue category' in out and '- TAXES' in out


# ── M/WBE ───────────────────────────────────────────────────────────────────

def test_mwbe_citywide_is_the_spending_pages_lens_each_figure_apart(stub):
    out = _text(_run(_fn('get_mwbe_spending')()))
    assert ('/oce/spending/mwbe', {'fiscal_year': 2027}) in stub['ds']     # the Spending page's year
    assert 'Page: https://databook.nyc/procurement/transactions?fiscal_year=2027' in out
    assert '- Certified M/WBE: $3,596.8M in 334,579 payments' in out
    assert '- Woman-owned: $1,640.9M' in out and 'not added to them' in out
    assert '- Asian American: $1,720.2M in 119,988 payments' in out
    assert 'mwbe_category=Asian+American' in out
    assert '$243.9M in 11,498 payments' in out and 'never add the two' in out
    assert '$3,840' not in out                                    # certified + subs, never printed
    assert 'No M/WBE share is printed' in out and not re.search(r'\d%', out)


def test_mwbe_for_an_agency_reads_its_org_id_over_the_pages_window(stub):
    out = _text(_run(_fn('get_mwbe_spending')(agency='DSNY')))
    assert ('/oce/spending/mwbe', {'org_id': 170010827}) in stub['ds']
    assert '**New York City Department of Sanitation: City payments to M/WBE firms, FY2023 to FY2027' in out
    assert 'https://databook.nyc/o/170010827-' in out and 'procurement-highlights' in out


def test_mwbe_unavailable_or_not_loaded_is_never_zero(stub):
    stub['mwbe'] = None
    out = _text(_run(_fn('get_mwbe_spending')(fiscal_year=2025)))
    assert 'not available right now' in out and 'never read this as $0' in out
    stub['mwbe'] = {'available': False, 'certified_mwbe': {'payment_count': 0, 'total_amount': 0.0}}
    out = _text(_run(_fn('get_mwbe_spending')(fiscal_year=2025)))
    assert 'not loaded' in out and '$0' not in out
    assert 'outside them' in _text(_run(_fn('get_mwbe_spending')(fiscal_year=2030)))


# ── a capital project's plan lines (the minor-projects page) ────────────────

def test_a_projects_planned_commitment_lines_are_listed_never_summed():
    d = {'commitments': {'available': True, 'count': 2, 'rows': [
        {'budgetline': 'LN-0008', 'plancommdate_label': 'June 1, 2027', 'commitmentdescription': 'CONSTRUCTION',
         'typcname': 'ESSENTIAL RECONSTRUCTION OF FACILITIES', 'plannedcommit_total': '24680000'},
        {'budgetline': 'LN-D008', 'plancommdate_label': 'June 1, 2028', 'commitmentdescription': 'CONSTRUCTION',
         'typcname': 'ESSENTIAL RECONSTRUCTION OF FACILITIES', 'plannedcommit_total': '1324000'}]}}
    out = '\n'.join(mcp_server._cap_commitment_lines(d, 'https://databook.nyc/p/037LNLCGTSCN'))
    assert '- June 1, 2027: CONSTRUCTION' in out and 'budget line LN-0008, planned $24.7M' in out
    assert 'planned $1.3M' in out and '$26.0M' not in out             # never a total of its own
    out = '\n'.join(mcp_server._cap_commitment_lines(
        {'commitments': {'available': False, 'rows': [], 'reason': 'No planned commitment lines are published'}},
        'u'))
    assert 'No planned commitment lines are published' in out


def test_every_community_district_name_follows_the_one_borough_rule():
    """Owner, 2026-12-03: a real community district names its borough ("Brooklyn Community District 2"), any other
    cd code keeps its number. The rule is district_types.json `boroughs`; its readers in the api must all agree."""
    import importlib.util as iu
    def load(n, rel):
        s = iu.spec_from_file_location(n, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), rel))
        m = iu.module_from_spec(s)
        s.loader.exec_module(m)
        return m
    dg, fl, yp = load('_dg_rule', 'modules/districtgeo.py'), load('_fl_rule', 'modules/follows.py'), load('_yp_rule', 'modules/yourplace.py')
    types = mcp_server._district_seed('district_types.json').get('types') or {}
    real = 0
    for n in range(100, 600):
        c = str(n)
        want = dg.cd_name(c) or f'Community District {c}'
        real += dg.cd_name(c) is not None
        assert fl.district_label(f'cd:{c}') == want, c
        assert yp.outline_label('cd', 'Community District', c) == want, c
        assert (mcp_server._cd_name(c, types) or f'Community District {c}') == want, c
    assert real == 59, 'the 59 real community districts, nothing else'
