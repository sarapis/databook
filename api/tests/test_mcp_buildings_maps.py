"""The Buildings, owners and maps tools of the open MCP (find_building, get_building, get_owner,
get_flood_resilience_projects, get_public_safety, get_housing_development).

Each states what its page states, from the endpoint the page reads, over a stubbed `_ds_get`
(payload shapes as prod's public api served them on 2026-12-02, trimmed): a building is named by
its MAIN address with BIN · BBL beneath; flood amounts are OMB's thousands shown in dollars and
never added across ratings; DOB homes are never an alteration's; an unavailable endpoint is said in
words, never "$0" or "none"; no figure is printed that the endpoint did not return.

Needs the `mcp` package: skipped without it, run in CI's api job with REQUIRE_MCP=1.
"""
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

BUILDING = {
    'available': True, 'found': True, 'bin': '1074279', 'bbl': '1016807501', 'address': '305 EAST 108 STREET',
    'borough': 'MN', 'lat': 40.79, 'lng': -73.94, 'pluto_available': True, 'pluto_version': '26v3',
    'building': {'height_ft': 106.0, 'ground_elevation_ft': 10.0, 'year_built': 1926, 'floors': 6.0,
                 'building_class': 'RM', 'building_area': 63249.0},
    'lot': {'lot_area': 15138.0, 'zoning': ['R7A'], 'overlay': None, 'land_use': 'Mixed residential & commercial',
            'special_district': None},
    'assessment': {'owner': 'BOARD OF MANAGERS OF MAGNOLIA MANSION CONDOMINIUM', 'owner_type': None,
                   'assessed_total': 4406411.0, 'assessed_land': 400506.0, 'exempt_total': 82629.0},
    'units': {'total': 40.0, 'residential': 33.0, 'residential_area': 46751.0, 'commercial_area': 16498.0,
              'office_area': 10951.0, 'retail_area': 0.0},
    'far': {'built': 4.18, 'residential': 4.0, 'commercial': 0.0, 'facility': 4.0, 'buildings_on_lot': 1.0},
    'boundaries': [{'type': 'cd', 'id': '111', 'label': 'Community District'},
                   {'type': 'pp', 'id': '23', 'label': 'Police Precinct'},
                   {'type': 'fc', 'id': 'E091', 'label': 'Fire Company'}],
    'schools': [{'name': 'Zoned elementary school', 'dataset': 'cmjf-yawu', 'fields': [], 'school_code': 'M146',
                 'school_slug': 'm146', 'link_label': '04M146'}],
    'housing': {'available': True, 'rent_stabilized': False, 'rent_stabilized_programs': [], 'is_nycha': False,
                'metrics': {'open_violations': 81, 'total_violations': 107, 'evictions': 1},
                'tables': [{'key': 'hpd_violations', 'name': 'HPD Violations', 'agency': 'HPD', 'dataset': 'wvxf-dwi5',
                            'count': 107, 'columns': [{'label': 'Date', 'format': 'date'}],
                            'rows': [['2023-12-08']]}],
                'empty': [{'key': 'hpd_vacate_orders', 'name': 'Vacate Orders', 'agency': 'HPD', 'dataset': 'mdz6-bv3a'}]},
    'owner': {'landlord': {'corp': 'Magnolia Mansion Condominium', 'head_officer': 'Chris Swensen',
                           'business_address': '385 5th Ave, New York NY 10016', 'registrations': 1},
              'corporate': None, 'vendor': None,
              'portfolio': {'building_count': 200, 'units_total': 4456, 'units_known': 199, 'units_capped': False,
                            'buildings': [{'bbl': '1012150056', 'address': '160 WEST 85 STREET', 'bin': '1032133',
                                           'units': 60, 'open_violations': 69},
                                          {'bbl': '3011760036', 'address': None, 'bin': '3029525',
                                           'units': None, 'open_violations': 50}],
                            'more': 198}},
    'unread': [],
}

OWNER = {
    'available': True, 'found': True, 'bbl': '1016807501',
    'landlord': {'corp': 'Magnolia Mansion Condominium', 'head_officer': 'Chris Swensen',
                 'business_address': '385 5th Ave, New York NY 10016'},
    'corporate': None, 'vendor': {'vendor_id': '1621568', 'name': 'X'},
    'totals': {'buildings': 200, 'units': 4456, 'units_known': 199, 'open_violations': 1051, 'total_violations': 2870,
               'evictions': 7},
    'lots_available': True,
    'buildings': [{'bbl': '1016807501', 'address': '305 EAST 108 STREET', 'bin': '1074279', 'units': 33,
                   'open_violations': 81},
                  {'bbl': '1012150056', 'address': '160 WEST 85 STREET', 'bin': '1032133', 'units': 60,
                   'open_violations': 69}],
    'unread': [],
}

FLOOD = {
    'available': True, 'edition': '2026-05-12', 'financial_plan': 'Fiscal Year 2027 Executive Budget',
    'by_rating': [{'rating': 'Aligned', 'projects': 603, 'located': 204, 'planned_thousands': 7530346.0},
                  {'rating': 'Aligned Component', 'projects': 1319, 'located': 704, 'planned_thousands': 33731231.0},
                  {'rating': 'Special Projects', 'projects': 211, 'located': 3, 'planned_thousands': 23505879.0}],
    'unit': 'thousands of dollars',
    'source': "OMB: NYC Climate Budgeting Report, Climate Alignment Assessment (c99a-c5ux), Databook's copy",
    'projects': [
        {'id': '040 SCA26', 'agency_key': '040', 'fms_id': 'SCA26', 'description': 'SCA26', 'agency': 'DOE',
         'ratings': ['Aligned', 'Special Projects'], 'categories': ['Green Infrastructure'],
         'years': {'2026': 4709688.0, '2027': 0.0}, 'by_rating': {'Special Projects': 4706460.0, 'Aligned': 3228.0},
         'in_spine': True, 'lat': None, 'lng': None},
        {'id': '826 SE-1', 'agency_key': '826', 'fms_id': 'SE-1', 'description': 'Sewer upgrade', 'agency': 'DEP',
         'ratings': ['Aligned'], 'categories': [], 'years': {'2026': 1500.0}, 'by_rating': {'Aligned': 1500.0},
         'in_spine': True, 'lat': 40.7, 'lng': -73.9},
        {'id': '040 DUMMY LINE', 'agency_key': '040', 'fms_id': 'DUMMY LINE', 'description': 'Heating Plant Upgrades',
         'agency': None, 'ratings': ['Aligned Component'], 'categories': [], 'years': {'2026': 62670.0},
         'by_rating': {'Aligned Component': 62670.0}, 'in_spine': False, 'lat': None, 'lng': None},
    ],
}

SAFETY = {
    'available': True, 'period': {'from': '2026-01-01', 'to': '2026-09-30'}, 'hate_to': '2026-09-30', 'no_precinct': 4,
    'totals': {'n': 427038, 'fel': 136006, 'mis': 222182, 'vio': 68850, 'hate': 511},
    'source': "NYPD: Complaint Data Current, year to date (5uac-w243), and NYPD Hate Crimes (bqiq-cu78), from Databook's daily copies",
    'precincts': {'1': {'n': 5797, 'fel': 2018, 'mis': 3295, 'vio': 484, 'hate': 8},
                  '79': {'n': 6100, 'fel': 2000, 'mis': 3000, 'vio': 1100, 'hate': 2},
                  '10': {'n': 3193, 'fel': 1028, 'mis': 1675, 'vio': 490, 'hate': 4}},
}

HOUSING = {'available': True, 'projects': 111909, 'added': 708550, 'removed': 52896, 'placed': 111902,
           'source': "City Planning: Housing Database, project level (br6q-ssj3), Databook's copy"}
PERMITS = {'available': True, 'jobs': 60909, 'added': 37068, 'removed': 1735, 'placed': 60681, 'since': '2025-11-30',
           'to': '2026-11-30', 'source': "DOB NOW: Build – Job Application Filings (w9ak-ipjd), Databook's copy"}

GEO = {'features': [
    {'properties': {'housenumber': '305', 'name': '305 EAST 108 STREET', 'borough': 'Manhattan',
                    'addendum': {'pad': {'bbl': '1016807501', 'bin': '1074279'}}}},
    {'properties': {'housenumber': '1', 'name': '1 VACANT LOT', 'borough': 'Queens',
                    'addendum': {'pad': {'bbl': '4000010001', 'bin': '4000000'}}}},
    {'properties': {'name': 'East 108 Street', 'borough': 'Manhattan', 'addendum': {}}},
]}


@pytest.fixture
def stub(monkeypatch):
    s = {'calls': [], 'down': set(), 'data': {
        '/get/building/1074279': BUILDING, '/get/owner/1016807501': OWNER, '/get/map/flood/projects': FLOOD,
        '/get/map/safety/precincts': SAFETY, '/get/map/housing/stats': HOUSING, '/get/map/permits/stats': PERMITS,
        '/get/map/owners/find': {'available': True, 'source': "DCP: PLUTO (Databook's copy)", 'results': [
            {'name': 'BOARD OF MANAGERS OF MAGNOLIA MANSION CONDOMINIUM', 'lots': 1, 'units': 33, 'bbl': '1016807501'}]},
        '/get/building/1074279/records/hpd_violations': {
            'available': True, 'key': 'hpd_violations', 'name': 'HPD Violations', 'agency': 'HPD', 'dataset': 'wvxf-dwi5',
            'count': 107, 'capped': False, 'columns': [{'label': 'Date', 'format': 'date'}, {'label': 'Class', 'format': None}],
            'rows': [['2023-12-08', 'B'], ['2023-11-01', 'C']]},
    }, 'geo': GEO}

    async def ds_get(path, **params):
        s['calls'].append((path, params))
        return None if path in s['down'] else s['data'].get(path)

    async def fetch_json(url):
        s['calls'].append((url, {}))
        return s['geo']

    monkeypatch.setattr(mcp_server, '_ds_get', ds_get)
    monkeypatch.setattr(mcp_server, '_fetch_json', fetch_json)
    return s


def _run(coro):
    r = asyncio.run(coro)
    return r if isinstance(r, str) else r.content[0].text


def test_find_building_lists_bins_and_their_pages_and_says_a_lot_has_no_building(stub):
    out = _run(mcp_server.find_building('305 East 108 Street'))
    assert stub['calls'][0][0].startswith('https://geosearch.planninglabs.nyc/v2/search?')
    assert 'BIN 1074279 · BBL 1016807501' in out and 'https://databook.nyc/building/1074279' in out
    assert 'a tax lot with no building on record (BBL 4000010001)' in out, 'B000000 is a lot, never a building'
    assert 'East 108 Street, Manhattan' not in out, 'a street is not an address'
    stub['geo'] = None
    assert 'not available right now' in _run(mcp_server.find_building('305 East 108 Street'))


def test_get_building_names_it_by_main_address_and_states_the_page(stub):
    out = _run(mcp_server.get_building('1074279'))
    head = out.splitlines()
    assert head[0] == '**305 EAST 108 STREET**' and head[1] == 'BIN 1074279 · BBL 1016807501'
    assert 'Page: https://databook.nyc/building/1074279' in out
    assert 'Open HPD violations: 81 (107 recorded in total)' in out
    assert 'Evictions executed by City marshals: 1' in out
    assert 'assessed total $4,406,411' in out and 'zoning R7A' in out
    assert 'Manhattan Community District 11: https://databook.nyc/d/cd-111_community-district-111' in out
    assert 'Police Precinct 23: https://databook.nyc/d/pp-23_police-precinct-23' in out
    assert '- Fire Company E091\n' in out, 'a fire company has no page, so no link'
    assert 'https://databook.nyc/s/M146-m146/enrollment' in out
    # the portfolio's buildings: main address, BIN · BBL; without an address the BIN leads
    assert '**160 WEST 85 STREET** (BIN 1032133 · BBL 1012150056) https://databook.nyc/building/1032133' in out
    assert '**BIN 3029525** (BIN 3029525 · BBL 3011760036)' in out
    assert "200 buildings, 4,456 units" in out and 'https://databook.nyc/owner/1016807501' in out
    assert 'HPD Violations (HPD), key `hpd_violations`: 107 records' in out
    assert 'PLUTO 26v3' in out


def test_get_building_lists_a_datasets_rows_and_refuses_an_unknown_key(stub):
    out = _run(mcp_server.get_building('1074279', dataset='hpd_violations', limit=1))
    assert 'showing 1 of 107' in out and '- Date: December 8, 2023; Class: B' in out and 'C' not in out.split('Class: B')[1][:5]
    assert 'no records on file' in _run(mcp_server.get_building('1074279', dataset='hpd_vacate_orders'))
    assert 'is not one of this building' in _run(mcp_server.get_building('1074279', dataset='nonsense'))
    stub['down'].add('/get/building/1074279/records/hpd_violations')
    assert 'records are not available right now' in _run(mcp_server.get_building('1074279', dataset='hpd_violations'))


def test_get_building_unavailable_missing_and_bad_bin_are_said_in_words(stub):
    stub['down'].add('/get/building/1074279')
    assert 'not available right now' in _run(mcp_server.get_building('1074279'))
    stub['data']['/get/building/1000001'] = {'available': True, 'found': False, 'bin': '1000001'}
    assert 'No building with BIN 1000001' in _run(mcp_server.get_building('1000001'))
    assert '7-digit BIN' in _run(mcp_server.get_building('12'))
    assert not [c for c in stub['calls'] if c[0].endswith('/12')], 'a bad BIN never reaches the api'


def test_get_building_says_when_housing_records_were_not_read(stub):
    b = dict(BUILDING, housing={'available': False, 'reason': 'NYCDB (api2) did not answer'}, unread=['housing'])
    stub['data']['/get/building/1074279'] = b
    out = _run(mcp_server.get_building('1074279'))
    assert 'Housing records (violations, evictions) are not available right now: NYCDB (api2) did not answer' in out
    assert 'Open HPD violations' not in out and 'Not read this time (try again shortly): housing' in out


def test_get_owner_by_bbl_states_the_owner_page(stub):
    out = _run(mcp_server.get_owner(bbl='1016807501'))
    assert out.startswith('**Magnolia Mansion Condominium**')
    assert 'Page: https://databook.nyc/owner/1016807501' in out
    assert 'Units: 4,456 (known for 199 of 200 buildings)' in out
    assert 'Open HPD violations: 1,051 (2,870 recorded in total)' in out and 'marshals: 7' in out
    assert '**305 EAST 108 STREET** (BIN 1074279 · BBL 1016807501)' in out
    assert 'https://databook.nyc/procurement/vendor/1621568' in out
    stub['down'].add('/get/owner/1016807501')
    assert 'not available right now' in _run(mcp_server.get_owner(bbl='1016807501'))
    stub['data']['/get/owner/1000000001'] = {'available': True, 'found': False}
    assert 'No HPD-registered portfolio' in _run(mcp_server.get_owner(bbl='1000000001'))


def test_get_owner_by_name_says_a_name_is_not_an_owner(stub):
    out = _run(mcp_server.get_owner(name='magnolia'))
    assert ('/get/map/owners/find', {'q': 'magnolia'}) in stub['calls']
    assert 'not an owner' in out and 'get_owner(bbl="1016807501")' in out and '1 lots, 33 residential units' in out
    assert 'Give a BBL' in _run(mcp_server.get_owner())


def test_flood_totals_are_per_rating_in_dollars_and_never_added(stub):
    out = _run(mcp_server.get_flood_resilience_projects())
    assert 'Aligned: 603 projects (204 with a location), $7.53B planned' in out
    assert 'Aligned Component: 1,319 projects (704 with a location), $33.73B planned' in out
    assert 'never added together' in out and 'thousands of dollars' in out
    # no all-ratings total: 7.53 + 33.73 + 23.51 = 64.77B appears nowhere
    assert '64.77' not in out and '$64' not in out
    assert 'Fiscal Year 2027 Executive Budget' in out and 'May 12, 2026' in out
    # a project with two ratings prints each rating's own amount; ordered by its largest single-rating amount
    first = [l for l in out.splitlines() if l.startswith('- **')][0]
    assert first.startswith('- **SCA26**') and 'Special Projects: $4.71B; Aligned: $3.2M' in first
    assert 'https://databook.nyc/p/040SCA26' in first
    hp = [l for l in out.splitlines() if 'Heating Plant' in l][0]
    assert 'https://databook.nyc/p/' not in hp, 'a project outside the capital spine has no page'


def test_flood_filters_and_unavailable(stub):
    out = _run(mcp_server.get_flood_resilience_projects(agency='dep'))
    assert 'Sewer upgrade' in out and 'SCA26**' not in out and '(1 of 1)' in out
    assert 'is not a rating shown' in _run(mcp_server.get_flood_resilience_projects(rating='No Impact'))
    stub['down'].add('/get/map/flood/projects')
    out = _run(mcp_server.get_flood_resilience_projects())
    assert 'not available right now' in out and '$0' not in out


def test_public_safety_one_precinct_and_citywide(stub):
    out = _run(mcp_server.get_public_safety('79th precinct'))
    assert '**Police Precinct 79**, January 1, 2026 to September 30, 2026' in out
    assert '6,100 complaints: 2,000 felonies, 3,000 misdemeanors, 1,100 violations; 2 hate crimes' in out
    assert 'https://databook.nyc/d/pp-79_police-precinct-79' in out and 'year to date' in out
    assert 'No complaint' in _run(mcp_server.get_public_safety('500'))
    out = _run(mcp_server.get_public_safety(limit=2))
    assert '427,038 complaints' in out and '4 complaints name no precinct' in out
    tops = [l for l in out.splitlines() if l.startswith('- Police Precinct')]
    assert [t.split(':')[0] for t in tops] == ['- Police Precinct 79', '- Police Precinct 1']
    stub['down'].add('/get/map/safety/precincts')
    assert 'not available right now' in _run(mcp_server.get_public_safety())


def test_housing_development_passes_the_maps_filters_and_never_sums_alteration_homes(stub):
    out = _run(mcp_server.get_housing_development(kinds='new buildings, demolitions', status='completed',
                                                  min_homes=10, completed_since=2020, homes_only=True))
    hcall = [p for c, p in stub['calls'] if c == '/get/map/housing/stats'][-1]
    pcall = [p for c, p in stub['calls'] if c == '/get/map/permits/stats'][-1]
    assert hcall == {'types': 'New Building,Demolition', 'status': '5. Completed Construction', 'units': '10', 'since': 2020}
    assert pcall == {'kinds': 'nb,dm', 'homes': 1}
    assert '111,909 projects: 708,550 homes added, 52,896 removed. 111,902 of them have a location' in out
    assert '60,909 jobs first permitted after November 30, 2025, up to November 30, 2026.' in out
    assert 'New buildings and demolitions among them: 37,068 homes added, 1,735 removed.' in out
    # alterations alone: no homes total for the permits
    out = _run(mcp_server.get_housing_development(kinds='alterations'))
    assert 'homes added, 1,735' not in out and 'among them' not in out
    assert 'is not a Housing Database status' in _run(mcp_server.get_housing_development(status='done'))
    assert 'Give kinds' in _run(mcp_server.get_housing_development(kinds='towers'))


def test_housing_development_unavailable_is_said_per_source(stub):
    stub['down'].update({'/get/map/housing/stats', '/get/map/permits/stats'})
    out = _run(mcp_server.get_housing_development())
    assert out.count('not available right now') == 2 and ' 0 projects' not in out


def test_no_new_tool_uses_retired_money_words():
    src = open(os.path.join(API, 'mcp_server.py'), encoding='utf-8').read()
    start = src.index('# Buildings, owners and maps (/building/{bin}')
    end = src.index('# People Search Tools')
    block = src[start:end]
    assert not re.search(r'authorized limit|ceiling|headroom', block, re.I)
