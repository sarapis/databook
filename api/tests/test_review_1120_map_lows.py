"""Review 2026-11-20, the maps' lows (L11, L12, L13, L16, L17, L18, L19): the api half.

Every test EXECUTES the router against stubbed reads; each failed on the code before the fix (run against
origin/main's routers/mapdata.py and routers/buildings.py).
"""
import asyncio
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import types

import duckdb
import pytest
from fastapi import Response
from fastapi.responses import JSONResponse

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _body(out):
    return json.loads(out.body) if isinstance(out, JSONResponse) else out


def _inline_pool(monkeypatch, calls=None):
    """modules.duckpool.to_duckdb_thread run inline, recording what each call was given."""
    async def run(fn, *a):
        if calls is not None:
            calls.append((fn.__name__, a))
        return fn(*a)
    monkeypatch.setitem(sys.modules, 'modules.duckpool', types.SimpleNamespace(to_duckdb_thread=run))


def _real(monkeypatch, *names):
    """The real dependency-free modules, by path, in place of the package conftest mocks (CLAUDE.md, API code rules)."""
    import modules
    for n in names:
        monkeypatch.setattr(modules, n, _load('_real_' + n, os.path.join(API, 'modules', n + '.py')), raising=False)


class _PG:
    """PostgresModelAsync with an answer per SQL fragment (an Exception is raised), recording every SQL."""
    def __init__(self, answers):
        self.answers, self.sql = answers, []

    async def select(self, sql, params=()):
        self.sql.append((sql, params))
        for frag, ans in self.answers:
            if frag in sql:
                if isinstance(ans, Exception):
                    raise ans
                return {'rows': ans(params) if callable(ans) else ans}
        return {'rows': []}


# ── L11: nothing ticked is nothing, not everything ─────────────────────────────

def test_an_empty_kind_list_counts_nothing_and_an_absent_one_counts_every_kind(monkeypatch):
    from routers import mapdata
    calls = []
    _inline_pool(monkeypatch, calls)
    monkeypatch.setattr(mapdata, '_housing_stats', lambda where, params: {'projects': 9, 'added': 1, 'removed': 0, 'placed': 9})
    monkeypatch.setattr(mapdata, '_permits_stats', lambda kinds, homes: {'jobs': 9, 'added': 0, 'removed': 0, 'placed': 9})
    mapdata._housing.clear()
    mapdata._permits.clear()
    out = asyncio.run(mapdata.housing_stats(types=''))
    assert out['projects'] == 0 and not calls, 'types= (nothing ticked) read the citywide total of every kind'
    out = asyncio.run(mapdata.permits_stats(kinds=''))
    assert out['jobs'] == 0 and not calls
    asyncio.run(mapdata.housing_stats(types=None))
    assert calls and list(calls[-1][1][1]) == list(mapdata.HOUSING_TYPES), 'an absent filter is every kind'


# ── L12: a malformed bbox is ignored, never a 500 ──────────────────────────────

def test_a_bbox_with_a_two_point_number_is_ignored_not_a_500(monkeypatch):
    from routers import mapdata
    calls = []
    _inline_pool(monkeypatch, calls)
    monkeypatch.setattr(mapdata, '_lots_stats', lambda where, params: {'lots': 1, 'units': 0, 'area': 0, 'pluto_version': 'x'})
    mapdata._lotstats.clear()
    out = asyncio.run(mapdata.lots_stats(bbox='1.2.3,40.7,-73.9,40.8'))
    assert out['available'] is True and 'lon BETWEEN' not in calls[-1][1][0]
    asyncio.run(mapdata.lots_stats(bbox='-73.99,40.74,-73.97,40.76'))
    assert 'lon BETWEEN' in calls[-1][1][0] and calls[-1][1][1] == [-73.99, -73.97, 40.74, 40.76]


# ── L13: What's here reads the facility points once, not a regex cast of every row per call ──

def test_whats_here_reads_the_facility_points_once_and_their_details_by_uid(monkeypatch):
    from routers import mapdata

    async def sets():
        return {'cd': object()}, []
    monkeypatch.setattr(mapdata, '_sets', sets)
    monkeypatch.setattr(mapdata, 'AT_SETS', ())
    pts = [{'uid': 'a' * 32, 'lat': 40.7001, 'lng': -73.9001}, {'uid': 'b' * 32, 'lat': 40.8, 'lng': -73.8}]
    detail = lambda p: [{'uid': u, 'facname': 'F ' + u[0], 'factype': 't', 'facgroup': 'g', 'facdomain': 'd',
                         'address': None, 'opname': None, 'bin': None} for u in p[0].split('\n')]
    pg = _PG([('capital_projects', []), ('WHERE uid IN', detail), ('FROM facilitydb', pts)])
    monkeypatch.setattr(mapdata, 'PostgresModelAsync', pg)
    mapdata._facpoints.clear()
    for _ in range(3):
        out = asyncio.run(mapdata.at_point(-73.9, 40.7))
        assert [f['uid'] for f in out['near']['facilities']] == ['a' * 32] and out['near']['facilities'][0]['metres'] < 30
    scans = [s for s, _ in pg.sql if 'facilitydb' in s and 'uid IN' not in s]
    assert len(scans) == 1, f'the whole of facilitydb was read {len(scans)} times for 3 clicks'


# ── L16: a name group's homes are the group's, not the capped list's ──────────

def test_a_capped_name_group_states_its_own_lot_and_home_totals(monkeypatch, tmp_path):
    from routers import mapdata
    from modules import buildingcopies as bc
    path = str(tmp_path / 'pluto.parquet')
    duckdb.connect().execute(
        "COPY (SELECT * FROM (VALUES ('1', 'A', '10', '40.7', '-73.9', 'ACME'), ('2', 'B', '5', '40.7', '-73.9', 'ACME'),"
        " ('3', 'C', '1', '40.7', '-73.9', 'ACME'), ('4', 'D', '99', '40.7', '-73.9', 'OTHER'))"
        " t(bbl, address, unitsres, latitude, longitude, ownername)) TO '" + path + "' (FORMAT parquet)")
    monkeypatch.setattr(bc, 'copy_file', lambda key, base=None: path)
    monkeypatch.setattr(mapdata, 'OWNER_LOT_CAP', 2)
    out = mapdata._owner_lots('ACME')
    assert [l['bbl'] for l in out['lots']] == ['1', '2'] and out['capped'] is True
    assert out['lots_total'] == 3 and out['units_total'] == 16, out
    out = mapdata._owner_lots('OTHER')
    assert out['capped'] is False and out['lots_total'] == 1 and out['units_total'] == 99


# ── L17: a building whose schools could not be read is not kept six hours ─────

def test_a_building_with_its_schools_unread_is_no_store_and_not_cached(monkeypatch):
    from routers import mapdata
    row = {'description': 'Roof', 'ptype': 'CIP', 'dsf': None, 'status': 'Complete', 'kind': 'repair', 'budget': 1,
           'spent': 1, 'phases': None, 'planned_end': None, 'ended': None, 'school': 'PS 1', 'district': '1'}
    _real(monkeypatch, 'schoolfigures', 'scamap', 'sourcedupes')
    down = _PG([('schoollocations', RuntimeError('pool exhausted')), ('', [row])])
    monkeypatch.setattr(mapdata, 'PostgresModelAsync', down)
    mapdata._sca.clear()
    out = asyncio.run(mapdata.sca_building('M001'))
    assert isinstance(out, JSONResponse) and out.headers['cache-control'] == 'no-store'
    assert _body(out)['schools'] is None and _body(out)['projects']
    assert not [k for k in mapdata._sca if k not in ('buildings', 'active')], 'kept six hours without its schools'


# ── L19: the council figures are summed, the facility agencies are the tiles' ──

def test_council_discretionary_rows_of_one_district_or_citywide_are_summed(monkeypatch):
    from routers import mapdata
    rows = [{'fy': '2026', 'cc': '07', 'awards': 2, 'amount': 100.0}, {'fy': '2026', 'cc': '7', 'awards': 3, 'amount': 50.0},
            {'fy': '2026', 'cc': None, 'awards': 1, 'amount': 10.0}, {'fy': '2026', 'cc': 'Citywide', 'awards': 4, 'amount': None}]
    _real(monkeypatch, 'yourplace')
    pg = _PG([('capital_program_stats', []), ('', rows)])
    monkeypatch.setattr(mapdata, 'PostgresModelAsync', pg)

    async def no_member(cc):
        return None
    monkeypatch.setitem(sys.modules, 'routers.place', types.SimpleNamespace(_member=no_member))
    mapdata._layers.pop('council', None)
    out = _body(asyncio.run(mapdata.council_districts()))
    d7 = [d for d in out['districts'] if d['id'] == '7'][0]
    assert d7['discretionary'] == {'awards': 5, 'amount': 150.0}, d7
    assert out['citywide_discretionary'] == {'awards': 5, 'amount': 10.0}


def test_a_facility_with_no_agency_is_counted_but_never_offered_as_an_agency(monkeypatch):
    from routers import mapdata
    rows = [{'facdomain': 'D', 'facgroup': 'G', 'abbr': 'NYCDOE', 'op': 'Public', 'n': 5, 'agency': 'Education', 'level': 'City', 'unplaced': 0},
            {'facdomain': 'D', 'facgroup': 'G', 'abbr': '?', 'op': '', 'n': 2, 'agency': None, 'level': None, 'unplaced': 0}]
    monkeypatch.setattr(mapdata, 'PostgresModelAsync', _PG([('', rows)]))
    mapdata._layers.pop('faccounts', None)
    out = asyncio.run(mapdata.facilities_counts())
    assert [a['abbr'] for a in out['agencies']] == ['NYCDOE'], 'an agency the tiles carry no value for cannot be filtered to'
    assert sum(r[4] for r in out['rows']) == 7, 'still counted under every agency'


# ── L18: an unread copy is unread; the districts' short cache is keyed on the point read ──

def _buildings():
    lows = _load('_lows_1114', os.path.join(API, 'tests', 'test_review_lows_api_routers.py'))
    return lows, lows._buildings()


def test_an_owner_page_whose_lot_copy_could_not_be_read_is_not_kept_an_hour():
    lows, mod = _buildings()
    port = {'buildings': [{'bbl': '2033440102', 'address': '1 MAIN ST', 'open_violations': 0}], 'building_count': 1}
    lows._wire(mod, [('/portfolio', (port, None)), ('/landlord', ({}, None)), ('/corporate', ({}, None))],
               {'footprints': lows.FP})     # no pluto: the copy reads as None
    mod._owners.clear()
    mod._owners_failed.clear()
    resp = Response()
    out = asyncio.run(mod.owner('2033440102', response=resp))
    assert out['found'] and 'lots' in out['unread'], out.get('unread')
    assert '2033440102' not in mod._owners and resp.headers.get('cache-control') == 'no-store'


def test_a_building_portfolio_without_its_bins_is_incomplete():
    lows, mod = _buildings()
    port = {'buildings': [{'bbl': '2033440102', 'address': '1 MAIN ST'}], 'building_count': 1}
    lows._wire(mod, [('/portfolio', (port, None)), ('/landlord', ({}, None)), ('/corporate', ({}, None))],
               {'pluto': [lows.PL]})        # no footprints: the BINs read as None
    _, complete = asyncio.run(mod._owner('2033440102', None))
    assert complete is False


def test_varying_the_callers_point_for_a_found_building_costs_no_more_socrata_calls():
    lows, mod = _buildings()
    calls = []
    lows._wire(mod, lows.HOUSING_OK + [('data.cityofnewyork.us', ([], None))],
               {'footprints': lows.FP, 'pluto': [lows.PL]}, calls)
    asyncio.run(mod.building_districts('2092536', lat=40.70, lng=-73.90))
    first = len([c for c in calls if '.json' in c and 'cityofnewyork' in c])
    for lat in (40.71, 40.72, 40.73):
        asyncio.run(mod.building_districts('2092536', lat=lat, lng=-73.90))
    assert len([c for c in calls if '.json' in c and 'cityofnewyork' in c]) == first, \
        "the lot's own point was read: the caller's lat,lng must not make a new key"
    # a missing BIN answers from the caller's point: trailing digits past a metre are the same point
    calls.clear()
    asyncio.run(mod.building_districts('3999999', lat=40.7, lng=-73.9))
    n = len([c for c in calls if 'cityofnewyork' in c])
    asyncio.run(mod.building_districts('3999999', lat=40.7000001, lng=-73.9000001))
    assert len([c for c in calls if 'cityofnewyork' in c]) == n


# ── L14 (the page): "Open in Maps" opens the project it names, never one its id is the start of ──

def _capital_search_js():
    with open(os.path.join(API, '..', 'app', 'resources', 'views', 'maps', 'capital-planning.blade.php')) as f:
        src = f.read()
    return src[src.index('function words(q)'):src.index('var schools = {')]


def _run_search(features, query, api):
    if not shutil.which('node'):
        pytest.skip('node not installed')
    script = ("var capFeatures = %s, API = %s, URLS = { capitalGeometry: '/g/' };"
              "function slug(s) { return String(s).toLowerCase(); } function select() {} function showCapital() {}"
              "function fetch(u) { var d = API[decodeURIComponent(u.slice(3))] || { found: false };"
              " return Promise.resolve({ json: function () { return d; } }); }"
              "%s; Promise.resolve(projects.find(%s)).then(function (r) { console.log(JSON.stringify(r.map(function (x) { return x.sub; }))); });"
              % (json.dumps(features), json.dumps(api), _capital_search_js(), json.dumps(query)))
    return json.loads(subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout)


def _feat(fms):
    return {'geometry': {'type': 'Point', 'coordinates': [-73.9, 40.7]},
            'properties': {'agency_key': '850', 'fms_id': fms, 'description': 'Project ' + fms, 'agency': 'DEP'}}


def test_an_exact_project_id_opens_before_a_sibling_it_is_the_start_of():
    out = _run_search([_feat('HWK1000A'), _feat('HWK1000')], '850HWK1000', {})
    assert out[0].startswith('850HWK1000 '), out


def test_an_exact_id_the_map_does_not_show_comes_from_its_page_before_a_shown_sibling():
    api = {'850HWK1000': {'found': True, 'id': {'maprojid': '850HWK1000', 'agency_key': '850', 'fms_id': 'HWK1000'},
                          'header': {'description': 'The one asked for'},
                          'geometry': {'rows': [{'centroid_lng': -73.9, 'centroid_lat': 40.7}]}}}
    out = _run_search([_feat('HWK1000A')], '850HWK1000', api)
    assert out[0].startswith('850HWK1000 ') and 'not in the projects shown' in out[0], out
    assert out[1].startswith('850HWK1000A'), 'the sibling is still listed, after it'
