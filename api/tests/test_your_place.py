"""Where I live (/my/place; api GET /get/place/{bin}): everything about an address, for a resident.

The page is assembled from parts that fail independently (the building profile, the districts,
NYC Open Data, the Council calendar, Postgres); each must degrade on its own, and never as a zero
or an empty list posing as "none". The shaping is the pure `modules/yourplace.py`.
"""
import asyncio
import importlib.util
import io
import os
import sys
import types

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


YP = _load('_yourplace_test', 'modules/yourplace.py')
CM = _load('_councilmembers_test', 'modules/councilmembers.py')


# ── the pure half ────────────────────────────────────────────────────────────

def test_a_council_agenda_item_is_matched_on_the_council_district_never_the_community_district():
    named = YP.council_districts_named
    assert named('Gowanus Green A: Block 471, Lot 1, Brooklyn, Community District 6, Council District 39.') == {'39'}
    assert named('Fordham Bedford Cluster: Bronx, Community District 7, Council Districts 11 and 15.') == {'11', '15'}
    assert named('MHANY Cluster 2: Bronx, Community Districts 1, 3, and 6, Council Districts 15, 17 and 18') == {'15', '17', '18'}
    assert named('Brooklyn, Community District 2.') == set(), 'every borough has a CD 2: not enough to place it'
    assert named('a pilot program for sidewalk cafes in certain council districts.') == set()


def test_hearings_keep_only_upcoming_ones_naming_the_district_each_item_once():
    ev = [
        {'date': '2026-10-01', 'is_past': True, 'agenda_items': [{'matter_name': 'X, Council District 33.'}]},
        {'date': '2026-11-20', 'committee': 'Finance', 'event_id': '1', 'is_past': False, 'deferred': False,
         'agenda_items': [{'matter_name': 'A, Brooklyn, Community District 2, Council District 33.'},
                          {'matter_name': 'A, Brooklyn, Community District 2, Council District 33.'},
                          {'matter_name': 'B, Council District 3.'}]},
        {'date': '2026-11-21', 'is_past': False, 'deferred': True, 'agenda_items': [{'matter_name': 'C, Council District 33.'}]},
        {'date': '2026-11-22', 'is_past': False, 'agenda_items': [{'matter_name': 'D, Council Districts 3 and 4.'}]},
    ]
    out = YP.hearings_for(ev, '33')
    assert [e['event_id'] for e in out] == ['1']
    assert out[0]['items'] == ['A, Brooklyn, Community District 2, Council District 33.']
    assert YP.hearings_for(ev, '03')[0]['items'] == ['B, Council District 3.'], 'a leading zero is the same district'


def test_home_takes_the_buildings_own_figures_and_says_when_housing_was_not_read():
    prof = {'available': True, 'found': True, 'address': '509 PACIFIC STREET', 'bbl': '3001867502',
            'building': {'year_built': 2019, 'floors': 7.0}, 'units': {'residential': 38.0},
            'assessment': {'owner': 'UNAVAILABLE OWNER'},
            'housing': {'available': True, 'rent_stabilized': False, 'is_nycha': False,
                        'metrics': {'open_violations': 0, 'total_violations': 4, 'evictions': 0},
                        'tables': [{'key': 'hpd_complaints', 'count': 4}]},
            'owner': {'landlord': {'corp': 'THE HENDRIK CONDOMINIUM', 'head_officer': 'JOHN ROUSE'},
                      'portfolio': {'building_count': 17, 'units_total': 540}}}
    h = YP.home(prof)
    assert h['housing'] == {'open_violations': 0, 'total_violations': 4, 'complaints': 4, 'evictions': 0,
                            'rent_stabilized': False, 'is_nycha': False}
    # Names in normal case for display (design review 2026-12-03, M6); the address stays as published (the main-address rule).
    assert h['owner']['registered'] == 'The Hendrik Condominium' and h['owner']['buildings'] == 17
    assert (h['owner']['head_officer'], h['owner']['on_tax_roll'], h['address']) == ('John Rouse', 'Unavailable Owner', '509 PACIFIC STREET')
    down = YP.home(dict(prof, housing={'available': False, 'reason': 'NYCDB (api2) did not answer'}))
    assert down['housing'] is None and down['housing_reason'] == 'NYCDB (api2) did not answer', 'never zeros'
    assert YP.home(None)['available'] is False
    assert YP.home({'available': False, 'reason': 'not loaded'}) == {'available': False, 'reason': 'not loaded'}
    assert YP.home({'available': True, 'found': False}) == {'available': True, 'found': False}


def test_active_projects_are_the_ones_on_the_street_largest_first():
    rows = [{'id': 'A', 'current_phase': 'Construction', 'planned_total_usd': 5.0},
            {'id': 'B', 'current_phase': 'Design', 'planned_total_usd': 99.0},
            {'id': 'C', 'current_phase': 'Construction Procurement', 'planned_total_usd': 9.0},
            {'id': 'D', 'current_phase': 'Construction', 'planned_total_usd': None}]
    out = YP.active_projects({'available': True, 'rows': rows})
    assert out['count'] == 3 and [r['id'] for r in out['rows']] == ['C', 'A', 'D']
    assert YP.active_projects(None) == {'available': False}
    assert YP.active_projects({'available': False, 'reason': 'x'}) == {'available': False}


def test_capital_counts_are_the_district_pages_own():
    st = {'available': True, 'found': True, 'projects': 260,
          'schedule': {'in_construction': 13, 'completed': 23, 'late_forecast': 44}}
    assert YP.capital_counts(st) == {'available': True, 'projects': 260, 'in_construction': 13,
                                     'completed': 23, 'late_forecast': 44}
    assert YP.capital_counts({'available': True, 'found': False}) == {'available': False}


def test_discretionary_sums_the_newest_year_and_says_unreadable_apart_from_none():
    rows = [{'fy': '2027', 'org': 'A', 'ein': '1', 'awards': 3, 'amount': 300.0, 'sources': 'Local'},
            {'fy': '2027', 'org': 'B', 'ein': None, 'awards': 1, 'amount': None, 'sources': 'Youth'}]
    out = YP.discretionary(rows)
    assert (out['fiscal_year'], out['awards'], out['organizations'], out['amount']) == ('2027', 4, 2, 300.0)
    assert YP.discretionary(None) == {'available': False}
    assert YP.discretionary([dict(rows[0], sources='A; B; C; D; E')])['top'][0]['sources'] == 'A; B; C and 2 more'
    assert YP.discretionary([])['awards'] == 0 and YP.discretionary([])['available'] is True
    sql = YP.DISCRETIONARY_SQL
    assert '"Council District" = $1' in sql and 'max(fy)' in sql, 'the newest year, by the recipient\'s district'
    assert "~ '^-?[0-9]+" in sql, 'a malformed amount is skipped, never a failed page'


def test_representatives_and_services_link_only_well_formed_districts():
    d = {'cd': '302', 'assembly': '52', 'state_senate': '26', 'congressional': '10', 'zipcode': '11217',
         'police': '84', 'fire_company': 'E226', 'sanitation': '2', 'health': '38'}
    sf = YP.state_and_federal(d)
    assert [s['url'] for s in sf] == ['https://nyassembly.gov/mem/?ad=052', 'https://www.nysenate.gov/district/26',
                                      'https://ziplook.house.gov/htbin/findrep_house?ZIP=11217']
    blank = YP.state_and_federal({'assembly': None, 'state_senate': None, 'congressional': None})
    assert all(s['district'] is None and s['url'] is None for s in blank), 'Open Data down: blank, never an error'
    s = YP.services(d, [{'name': 'Zoned elementary school', 'link_label': 'K038', 'school_code': 'K038', 'school_slug': 'k038'}])
    assert s['police'] == {'precinct': '84', 'url': 'https://www.nyc.gov/site/nypd/bureaus/patrol/precincts/84th-precinct.page'}
    assert s['sanitation']['district'] == 'BK02' and s['schools'][0]['school_code'] == 'K038'
    # Names, never raw codes (design review 2026-12-03, M13): "L025" is Ladder 25, "107" Manhattan 7, a zoned
    # school is the register's name for its code, and an unknown code stays as published.
    assert s['fire_company'] == 'Engine 226' and s['fire_company_code'] == 'E226' and s['sanitation']['name'] == 'Brooklyn 2'
    assert s['schools'][0]['label'] == 'K038', 'no register name: the zone file\'s own label'
    named = YP.services(d, [{'name': 'Zoned elementary school', 'link_label': '03M087', 'school_code': 'M087'}], {'M087': 'P.S. 087 William Sherman'})
    assert named['schools'][0]['label'] == 'P.S. 087 William Sherman'
    assert YP.fire_company_name('L025') == 'Ladder 25' and YP.fire_company_name('X9') == 'X9' and YP.fire_company_name(None) is None
    assert YP.sanitation_name('107', '107') == 'Manhattan 7' and YP.sanitation_name('302', '02') == 'Brooklyn 2'
    assert YP.sanitation_name('302', '0') == '0' and YP.sanitation_name(None, None) is None
    assert YP.precinct_url('14').endswith('/midtown-south-precinct.page') and YP.precinct_url('1').endswith('/1st-precinct.page')
    assert YP.precinct_url('112').endswith('/112th-precinct.page') and YP.precinct_url("1'") is None
    assert YP.org([{'id': 170010472, 'name': 'Brooklyn Community Board # 2', 'url': 'https://x',
                    'description': 'Neighborhoods: X\\n- Chair: Y\\n- Board Meeting: Second Wednesday, 6:00pm\\n- Cabinet'}]) == \
        {'id': 170010472, 'name': 'Brooklyn Community Board # 2', 'url': 'https://x', 'meeting': 'Second Wednesday, 6:00pm'}
    assert YP.org([]) is None


def test_the_map_takes_only_a_point_in_the_city_and_real_polygons():
    assert YP.point('40.6849', '-73.9807') == {'lat': 40.6849, 'lng': -73.9807}
    for bad in ((None, None), ('x', '1'), (0, 0), (51.5, -0.12)):
        assert YP.point(*bad) is None, bad
    poly = {'type': 'MultiPolygon', 'coordinates': [[[[-73.9, 40.6], [-73.8, 40.6], [-73.8, 40.7], [-73.9, 40.6]]]]}
    assert YP.geometry([{'boro_cd': '302', 'the_geom': poly}]) == poly
    assert YP.geometry([{'the_geom': {'type': 'Point', 'coordinates': [1, 2]}}]) is None
    assert YP.geometry([]) is None and YP.geometry(None) is None
    assert [o[1] for o in YP.OUTLINES] == ['5crt-au7u', '872g-cjhh'], "the City's own boundary files"


# ── the router ───────────────────────────────────────────────────────────────

def _router():
    for pth in (API, os.path.join(API, 'modules')):
        if pth not in sys.path:
            sys.path.insert(0, pth)
    try:
        import modules
        modules.yourplace = YP
        modules.councilmembers = CM
        return _load('_place_test', 'routers/place.py')
    except Exception:  # heavy deps absent
        return None


def _stub(mod, fail=()):
    async def profile(b):
        if 'building' in fail:
            raise RuntimeError('copies unreadable')
        return {'available': True, 'found': True, 'address': '509 PACIFIC STREET', 'bbl': '3001867502',
                'housing': {'available': False, 'reason': 'NYCDB (api2) did not answer'}, 'owner': None, 'schools': []}

    async def districts(b):
        return {'available': True, 'lat': 40.6849, 'lng': -73.9807, 'districts': {'cd': '302', 'cc': '33', 'sd': '15', 'police': '84',
                                                  'assembly': None, 'state_senate': None, 'congressional': None}}

    async def boom(*a, **k):
        raise RuntimeError('down')

    async def orgs(col, v):
        return [{'id': 1, 'name': f'{col} {v}', 'description': ''}]

    async def member(cc):
        return {'name': 'Lincoln Restler', 'term_end': '2029-12-31', 'slug': 'lincoln-restler'}

    async def hearings():
        return {'events': [{'date': '2026-11-20', 'event_id': '9', 'is_past': False,
                            'agenda_items': [{'matter_name': 'Y, Council District 33.'}]}]}

    async def outline(did, col, value):
        if did == '872g-cjhh':
            raise RuntimeError('Open Data down')
        return {'type': 'Polygon', 'coordinates': [[[-73.9, 40.6], [-73.8, 40.6], [-73.9, 40.6]]]}

    mod._cache.clear()
    mod._outline = outline
    mod._profile, mod._districts, mod._orgs, mod._member, mod._hearings = profile, districts, orgs, member, hearings
    mod._capital_stats = mod._capital_projects = mod._discretionary = boom


def test_every_part_degrades_on_its_own_and_a_degraded_answer_is_not_kept():
    mod = _router()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable')
    _stub(mod)
    out = asyncio.run(mod.place('3425041'))
    assert out['home']['found'] and out['home']['housing'] is None
    assert out['representatives']['council']['member']['name'] == 'Lincoln Restler'
    assert out['representatives']['council']['org']['id'] == 1
    assert out['nearby']['capital']['cd'] == {'available': False}, 'the capital stats down: said, not zero'
    assert out['nearby']['discretionary'] == {'available': False}
    assert [e['event_id'] for e in out['nearby']['hearings']['events']] == ['9']
    assert [s['district'] for s in out['representatives']['state_federal']] == [None, None, None]
    assert out['map']['point'] == {'lat': 40.6849, 'lng': -73.9807}
    assert [(o['type'], o['label']) for o in out['map']['outlines']] == [('cd', 'Brooklyn Community District 2')], \
        'an outline that cannot be read is left off, never a failed page'
    assert '3425041' in mod._cache
    _stub(mod, fail=('building',))
    out = asyncio.run(mod.place('3425041'))
    assert out['home']['available'] is False and out['representatives']['council']['district'] == '33'
    assert '3425041' not in mod._cache, 'a degraded answer is never cached'


def test_a_zoned_school_is_named_from_the_register_by_its_code_in_one_query():
    mod = _router()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable')
    seen = []

    async def select(sql, params=()):
        seen.append((sql, params))
        return [{'location_code': 'M087', 'name': 'P.S. 087 William Sherman'}]

    mod._select = select
    assert asyncio.run(mod._school_names(['M087', 'm087', '', 'X; DROP'])) == {'M087': 'P.S. 087 William Sherman'}
    assert seen[0][1] == (['M087'],) and 'location_code = ANY($1::text[])' in seen[0][0], 'one query, only well-formed codes'
    seen.clear()
    assert asyncio.run(mod._school_names(['', None])) == {} and seen == [], 'nothing to name: no query'


def test_a_bin_is_checked_before_any_upstream_call():
    mod = _router()
    if mod is None:
        import pytest
        pytest.skip('router deps unavailable')
    from fastapi import HTTPException
    for bad in ('1', "3425041'", '9425041', '0000000'):
        try:
            asyncio.run(mod.place(bad))
        except HTTPException as e:
            assert e.status_code == 404
        else:
            raise AssertionError(bad)


def test_the_router_is_mounted_and_reads_orgs_as_live_ones():
    main = _read('api', 'main.py')
    assert 'from routers.place import router as place_router' in main and 'app.include_router(place_router)' in main
    src = _read('api', 'routers', 'place.py')
    assert 'orgfilter.live_clause' in src, 'a retired org is never served'
    assert 'asyncio.to_thread' not in src
