"""Review 2026-11-14, the public read routers (M4 api half, M15, M16, L5, L14, L15, L16, L25-L28, L34).

Every test here EXECUTES the router code against stubbed upstreams; each fails on the code before
the fix (checked by running this file against the base branch's routers).

M4: a failure is never a cacheable 200 "no data". The repo's pattern is districtdata._unavailable:
a 503 with `no-store`, the body unchanged so the app (reqOCE decodes any status) reads it as before.
"""
import asyncio
import importlib.util
import io
import json
import os
import sys
import types
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, Response
from fastapi.responses import JSONResponse

API = os.path.realpath(os.path.join(os.path.dirname(__file__), '..'))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _body(out):
    return json.loads(out.body) if isinstance(out, JSONResponse) else out


# ── buildings ──────────────────────────────────────────────────────────────────

BD = _load('_bd_review', os.path.join(API, 'modules', 'buildingdatasets.py'))


def _buildings():
    """The real router by path, with the real dataset module (as test_buildings.py does)."""
    for pth in (API, os.path.join(API, 'modules')):
        if pth not in sys.path:
            sys.path.insert(0, pth)
    import modules
    saved = getattr(modules, 'buildingdatasets', None)
    modules.buildingdatasets = BD
    try:
        mod = _load('_buildings_review', os.path.join(API, 'routers', 'buildings.py'))
    finally:
        if saved is not None:
            modules.buildingdatasets = saved
    mod.bd = BD
    mod.vendorids = types.SimpleNamespace(unique_map=lambda *a, **k: asyncio.sleep(0, {}),
                                          key=lambda n: (n or '').upper())
    mod.opendata = types.SimpleNamespace(socrata_credentials=lambda: None)
    return mod


PL = {'bbl': '2033440102', 'address': '1 MAIN ST', 'latitude': '40.87', 'longitude': '-73.87',
      'cd': '207', 'council': '11', 'firecomp': 'E007', 'unitsres': '10'}
FP = [{'bin': '2092536', 'base_bbl': '2033440102', 'mappluto_bbl': '2033440102'}]


def _wire(mod, responses, copies, calls=None):
    async def fake_get(url, params=None, **kw):
        if calls is not None:
            calls.append(url)
        for frag, ans in responses:
            if frag in url:
                return ans(params) if callable(ans) else ans
        return None, 'HTTP 404'

    async def fake_copies(key, col, values):
        rows = copies.get(key)
        return None if rows is None else [r for r in rows if str(r.get(col)) in {str(v) for v in values}]
    mod._get, mod._copies = fake_get, fake_copies
    for c in (mod._profiles, mod._failed, mod._districts, getattr(mod, "_districts_short", {})):
        c.clear()


HOUSING_OK = [('/summary', ({}, None)), ('/metrics', ({}, None))]


def test_a_profile_with_a_part_unread_is_not_kept_an_hour_and_goes_out_no_store():
    mod = _buildings()
    _wire(mod, HOUSING_OK + [('data.cityofnewyork.us', (None, 'timeout'))], {'footprints': FP, 'pluto': [PL]})
    resp = Response()
    out = asyncio.run(mod.building('2092536', response=resp))
    assert out['found'] and out['unread'] == ['schools'], out.get('unread')
    assert '2092536' not in mod._profiles, 'a profile missing its schools must not be kept for an hour'
    assert resp.headers.get('cache-control') == 'no-store'
    # every part answered ("no zoned school" is an answer): kept, and cacheable
    _wire(mod, HOUSING_OK + [('data.cityofnewyork.us', ([], None))], {'footprints': FP, 'pluto': [PL]})
    resp = Response()
    out = asyncio.run(mod.building('2092536', response=resp))
    assert out['unread'] == [] and '2092536' in mod._profiles and 'cache-control' not in resp.headers


def test_an_unreadable_owner_call_marks_the_profile_incomplete():
    mod = _buildings()
    _wire(mod, HOUSING_OK + [('/landlord', (None, 'Cannot connect')), ('data.cityofnewyork.us', ([], None))],
          {'footprints': FP, 'pluto': [PL]})
    out = asyncio.run(mod.building('2092536'))
    assert out['unread'] == ['owner'] and '2092536' in mod._failed


def test_no_lot_data_is_a_503_no_store():
    mod = _buildings()
    _wire(mod, [], {})
    resp = Response()
    out = asyncio.run(mod.building('2092536', response=resp))
    assert out['available'] is False and resp.status_code == 503 and resp.headers['cache-control'] == 'no-store'


def test_the_fire_company_reaches_the_districts_answer():
    """L15: the type is "fc" since 2026-11-12; the answer read "fb" and was always null."""
    mod = _buildings()
    _wire(mod, HOUSING_OK + [('data.cityofnewyork.us', ([], None))], {'footprints': FP, 'pluto': [PL]})
    out = asyncio.run(mod.building_districts('2092536'))
    assert out['districts']['fire_company'] == 'E007'


def test_a_missing_bin_does_not_cost_four_socrata_calls_on_every_repeat():
    """M16: a BIN with no building answers from the caller's point; that answer was cached nowhere."""
    mod = _buildings()
    calls = []
    _wire(mod, [('data.cityofnewyork.us', ([], None))], {'footprints': [], 'pluto': []}, calls)
    asyncio.run(mod.building_districts('3999999', lat=40.7, lng=-73.9))
    first = len([c for c in calls if 'cityofnewyork' in c])
    assert first == 4
    resp = Response()
    asyncio.run(mod.building_districts('3999999', lat=40.7, lng=-73.9, response=resp))
    assert len([c for c in calls if 'cityofnewyork' in c]) == first, 'the repeat must come from the short cache'
    assert resp.headers.get('cache-control') == 'no-store'
    # a point outside the city is in no NYC district: no call at all
    calls.clear()
    asyncio.run(mod.building_districts('3999998', lat=0.0, lng=0.0))
    assert not [c for c in calls if 'cityofnewyork' in c]


def test_load_all_reports_the_datasets_count_not_the_cap():
    """L27: "Load all" read 5,000 rows and reported 5,000 as the count."""
    mod = _buildings()
    t = BD.TABLES[0]

    def rows(params):
        if params and params.get('table') == t:
            return {t: [{} for _ in range(mod.RECORDS_CAP)]}, None
        return {}, None
    _wire(mod, [('/summary', ({t: 7000}, None)), ('/metrics', ({}, None)),
                ('data.cityofnewyork.us', ([], None)), ('/building/2033440102', rows)],
          {'footprints': FP, 'pluto': [PL]})
    out = asyncio.run(mod.building_records('2092536', t))
    assert out['count'] == 7000 and out['capped'] is True and len(out['rows']) == mod.RECORDS_CAP


def test_a_portfolio_past_the_lot_cap_serves_no_partial_unit_sum():
    """L27: units were summed over the first 500 lots beside the full building count."""
    mod = _buildings()
    blds = [{'bbl': f'2033{n:06d}', 'address': f'{n} X ST', 'open_violations': 0} for n in range(501)]
    lots = [{'bbl': b['bbl'], 'unitsres': '4'} for b in blds]
    _wire(mod, [('/portfolio', ({'building_count': 501, 'buildings': blds}, None))],
          {'pluto': lots, 'footprints': []})
    own, ok = asyncio.run(mod._owner('2033440102', None))
    assert ok and own['portfolio']['units_total'] is None and own['portfolio']['units_capped'] is True
    assert own['portfolio']['units_known'] == 500


def test_an_owner_trend_missing_a_timeline_is_not_kept_an_hour():
    mod = _buildings()
    blds = [{'bbl': f'10091400{n:02d}', 'address': 'A', 'open_violations': n} for n in range(3)]
    tl = {'months': ['2026-08'], 'hpd_violations': [1], 'hpd_complaints': [0], 'evictions': [0]}

    def timeline(params):
        return tl, None
    responses = [('/portfolio', ({'buildings': blds}, None)), ('1009140000/timeline', (None, 'Cannot connect')),
                 ('/timeline', timeline)]
    _wire(mod, responses, {'pluto': [], 'footprints': []})
    mod._owners.clear(); mod._owners_failed.clear(); mod._trends.clear(); mod._trends_failed.clear()
    resp = Response()
    out = asyncio.run(mod.owner_trend('1009140057', response=resp))
    assert out['trend']['buildings'] == 2 and out['trend']['buildings_unread'] == 1
    assert '1009140057' not in mod._trends and resp.headers.get('cache-control') == 'no-store'


# ── mapdata ────────────────────────────────────────────────────────────────────

def test_a_failed_facilities_read_is_a_503_never_an_edge_cached_200(monkeypatch):
    from routers import mapdata

    class Down:
        @staticmethod
        async def select(*a, **k):
            raise RuntimeError('db down')
    monkeypatch.setattr(mapdata, 'PostgresModelAsync', Down)
    mapdata._cache.clear()
    out = asyncio.run(mapdata.stations())
    assert isinstance(out, JSONResponse) and out.status_code == 503
    assert out.headers['cache-control'] == 'no-store' and _body(out)['available'] is False


# ── budget explorer ────────────────────────────────────────────────────────────

def test_a_failed_budget_query_is_a_503_and_a_missing_table_is_not(monkeypatch):
    import asyncpg
    from routers import budget_stages as bs
    bs._CACHE.clear()

    async def boom(fy):
        raise RuntimeError('pool exhausted')
    monkeypatch.setattr(bs, '_citywide', boom)
    out = asyncio.run(bs.stages(None))
    assert isinstance(out, JSONResponse) and out.status_code == 503 and out.headers['cache-control'] == 'no-store'
    assert _body(out) == {'available': False, 'source': bs.SOURCE, 'error': 'unavailable'}

    async def absent(fy):
        raise asyncpg.exceptions.UndefinedTableError('no table')
    monkeypatch.setattr(bs, '_citywide', absent)
    assert asyncio.run(bs.stages(None)) == {'available': False, 'source': bs.SOURCE}


def test_the_citywide_row_sums_every_unit_like_the_trend(monkeypatch):
    """L25: the Citywide row summed only units with an org id; the trend summed all."""
    from routers import budget_stages as bs
    seen = []

    async def rows(sql, params=()):
        seen.append(sql)
        return [{'ps': 10.0, 'otps': 5.0, 'positions': 2.0}]
    monkeypatch.setattr(bs, '_rows', rows)
    out = asyncio.run(bs._citywide_adopted(2026))
    assert out['total'] == 15.0 and out['positions'] == 2.0
    assert 'org_id' not in seen[0] and "stage = 'Adopted'" in seen[0]
    src = open(os.path.join(API, 'routers', 'budget_stages.py'), encoding='utf-8').read()
    assert '"citywide": {"adopted": await _citywide_adopted(fy)}' in src


@pytest.mark.parametrize('modname,domain,rel', [
    ('budget_revenue', 'budget', 'budget/budget.parquet'),
    ('nycha', 'nycha_budget', 'nycha_budget/nycha_budget.parquet'),
])
def test_an_unreadable_parquet_is_a_503_and_an_absent_one_is_not_built(tmp_path, monkeypatch, modname, domain, rel):
    """M4: a failed read and "not ingested yet" were the same 200, cached 5 min here and 600s at the edge."""
    mod = importlib.import_module(f'routers.{modname}')
    monkeypatch.setattr(mod, '_BASE', str(tmp_path))
    monkeypatch.setattr(mod, '_avail_cache', {'ts': 0.0, 'val': {}})
    empty = {'available': False}
    assert mod._not_ready(domain, empty) == empty, 'no file: the labelled "not built yet" 200'
    p = tmp_path / rel
    p.parent.mkdir(parents=True)
    p.write_bytes(b'not a parquet file')
    monkeypatch.setattr(mod, '_avail_cache', {'ts': 0.0, 'val': {}})
    out = mod._not_ready(domain, empty)
    assert isinstance(out, JSONResponse) and out.status_code == 503 and out.headers['cache-control'] == 'no-store'
    assert domain not in mod._avail_cache['val'], 'a failed read is never cached'
    # Owner, 2026-11-16: the body says the read FAILED, so a page says "could not be loaded"
    # rather than "not yet available"; the not-built answer never carries the mark.
    assert json.loads(out.body)['read_failed'] is True
    assert 'read_failed' not in empty, 'the caller\'s empty body is not mutated'


def test_the_nycha_vendor_directory_is_a_503_when_its_sources_are_unreadable(monkeypatch):
    """The directory reads two domains; when neither reads because one FAILED, it is a 503 marked
    `read_failed`, not the 200 "not yet available" (owner, 2026-11-16)."""
    mod = importlib.import_module('routers.nycha')
    monkeypatch.setattr(mod, '_available', lambda d: False)
    monkeypatch.setattr(mod, '_spending_available', lambda: False)
    monkeypatch.setattr(mod, '_avail_why', {'nycha_contracts': 'absent', 'nycha_spending': 'absent'})
    out = asyncio.run(mod.nycha_vendors())
    assert out == {'available': False, 'data': [], 'total': 0, 'page': 1, 'pages': 1}
    monkeypatch.setattr(mod, '_avail_why', {'nycha_contracts': 'unreadable', 'nycha_spending': 'absent'})
    out = asyncio.run(mod.nycha_vendors())
    assert isinstance(out, JSONResponse) and out.status_code == 503 and out.headers['cache-control'] == 'no-store'
    assert json.loads(out.body)['read_failed'] is True


# ── search ─────────────────────────────────────────────────────────────────────

def test_ilike_terms_are_literals():
    """L28: `q=%%` ran nine match-everything queries."""
    from routers import search, payroll
    term, like, prefix = search._prep('50%_off\\x')
    assert like == '%50\\%\\_off\\\\x%' and prefix == '50\\%\\_off\\\\x%'
    _, params = payroll._records_where(2025, '100%', None)
    assert params[-1] == '%100\\%%'


@pytest.mark.asyncio
async def test_a_search_with_a_failed_query_goes_out_no_store(client, monkeypatch):
    from routers import search
    monkeypatch.setattr(search.PostgresModelAsync, 'select_safe', AsyncMock(side_effect=RuntimeError('timeout')))
    # Every query failed and nothing was found: a 503 since review M11 (owner, 2026-11-15), the body
    # unchanged (test_search_failures.py holds the partial and success cases).
    r = await client.get('/get/search', params={'q': 'garcia'})
    assert r.status_code == 503 and r.json()['incomplete'] is True
    assert r.headers['cache-control'] == 'no-store'
    r = await client.get('/get/search/suggest', params={'q': 'garcia'})
    assert r.status_code == 503
    assert r.json()['incomplete'] is True and r.headers['cache-control'] == 'no-store'


@pytest.mark.asyncio
async def test_a_missing_table_is_not_a_failed_search(client, monkeypatch):
    import asyncpg
    from routers import search
    monkeypatch.setattr(search.PostgresModelAsync, 'select_safe',
                        AsyncMock(side_effect=asyncpg.exceptions.UndefinedTableError('fresh env')))
    r = await client.get('/get/search', params={'q': 'garcia'})
    assert r.json()['incomplete'] is False and r.headers['cache-control'] != 'no-store'


# ── capital ────────────────────────────────────────────────────────────────────

TCD = _load('_tcd_review', os.path.join(API, 'tests', 'test_capital_districts.py'))
cap, StubPG = TCD.cap, TCD._StubPG


def test_a_page_past_the_end_runs_no_offset_query():
    """L26: `page` has no ceiling, and OFFSET past bigint was a 500."""
    StubPG.queue = [[{'n': 10}]]
    out = TCD._run(cap.capital_projects(page=str(10 ** 30)))
    assert out['rows'] == [] and out['total'] == 10
    assert not [s for s, _ in StubPG.seen if 'OFFSET' in s], 'no query with that OFFSET may run'


def test_the_no_location_groups_count_only_projects_with_no_location():
    """L26: "no published location" counted projects whose published location is in no district."""
    ctx = TCD._ctx()
    counts = [sql for sql, _p in StubPG.seen if sql.startswith('SELECT count(*)')]
    for g, sql in zip(ctx['groups'], counts):
        if g['key'] in ('borough', 'no_location'):
            assert 'capital_project_geometry' in sql and g['filters']['has_location'] is False, g['key']


def test_the_org_tab_coverage_is_measured_not_typed():
    StubPG.queue = [[], [{'total': 18000, 'with_org': 13000}]]
    out = TCD._run(cap.capital_projects_by_org('123'))
    assert out['coverage']['spine_total'] == 18000 and out['coverage']['with_org_id'] == 13000
    assert '13,000 of 18,000' in out['coverage']['note']


def test_the_capital_text_filter_is_a_literal():
    _, params = cap._list_filters(q='50%_off')
    assert '%50\\%\\_off%' in params


# ── public v1 ──────────────────────────────────────────────────────────────────

class _PG:
    def __init__(self, answers):
        self.answers, self.seen = answers, []

    async def select_safe(self, sql, params=()):
        self.seen.append((sql, params))
        for frag, ans in self.answers:
            if frag in sql:
                if isinstance(ans, Exception):
                    raise ans
                return ans
        return []


def test_org_search_queries_and_caches_one_normalised_term(monkeypatch):
    """L16: the key was stripped and the query was not."""
    from routers import public_v1 as pv
    pg = _PG([])
    monkeypatch.setattr(pv, 'PostgresModelAsync', pg)
    pv._cache.clear()
    asyncio.run(pv.orgs_search(Response(), q=' fdny ', limit=20, x_api_key=None))
    sql, params = [s for s in pg.seen if 'FROM wegov_orgs' in s[0] and 'ILIKE' in s[0]][-1]
    assert params[0] == '%fdny%' and params[2] == 'fdny'
    assert 'search|fdny|20' in pv._cache
    assert asyncio.run(pv.orgs_search(Response(), q='   ', limit=20, x_api_key=None)) == []
    asyncio.run(pv.orgs_search(Response(), q='a%', limit=20, x_api_key=None))
    assert pg.seen[-1][1][0] == '%a\\%%', 'a LITERAL in the pattern (L28)'


def test_the_org_summary_matches_every_spelling_of_the_org(monkeypatch):
    """M15: by identity (agencyalias), never LOWER(TRIM(agency)) = the org's name."""
    from routers import public_v1 as pv
    oti = 'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS'
    pg = _PG([('FROM wegov_orgs WHERE id::text', [{'id': 5, 'name': 'Office of Technology and Innovation',
                                                    'type': 'Agency'}]),
              ('SELECT DISTINCT TRIM(agency)', [{'a': oti}, {'a': 'POLICE DEPARTMENT'}])])

    async def resolve_many(_pg, names, logger=None):
        return {oti: 5, 'POLICE DEPARTMENT': 9}
    monkeypatch.setattr(pv, 'PostgresModelAsync', pg)
    monkeypatch.setattr(pv, 'agencyalias', types.SimpleNamespace(resolve_many=resolve_many))
    monkeypatch.setattr(pv, '_spellings', {'ts': 0.0, 'map': {}})
    pv._cache.clear()
    asyncio.run(pv.org_summary('5', Response(), x_api_key=None))
    matched = [p for s, p in pg.seen if 'ANY($1::text[])' in s]
    assert len(matched) == 5 and all(p == [[oti]] for p in matched), matched
    assert not [s for s, _ in pg.seen if 'LOWER(TRIM($1))' in s]


def test_a_failed_budget_read_is_not_zero_and_not_cached(monkeypatch):
    from routers import public_v1 as pv
    pg = _PG([('FROM wegov_orgs WHERE id::text', [{'id': 5, 'name': 'X', 'type': 'Agency'}]),
              ('FROM budget_stage_agency', RuntimeError('timeout'))])
    monkeypatch.setattr(pv, 'PostgresModelAsync', pg)
    monkeypatch.setattr(pv, 'agencyalias', types.SimpleNamespace(resolve_many=AsyncMock(return_value={})))
    monkeypatch.setattr(pv, '_spellings', {'ts': 0.0, 'map': {}})
    pv._cache.clear()
    resp = Response()
    out = asyncio.run(pv.org_summary('5', resp, x_api_key=None))
    assert out['budget']['total_adopted'] is None and out['budget']['error'] == 'unavailable'
    assert resp.headers['cache-control'] == 'no-store' and 'summary|5' not in pv._cache


# ── main.py: district tables ───────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize('cd', ['1ab', '1²1', '901'])
async def test_a_malformed_community_district_is_a_404_not_a_500(client, mock_select, cd):
    """L14: int(id[1:]) was a 500 on caller input."""
    mock_select.return_value = {'rows': [{'column_name': 'Community Board'}]}
    for tbl in ('budgetrequestsregister', 'councilstatcases'):
        r = await client.get(f'/get/districts/cd/{cd}/{tbl}')
        assert r.status_code == 404, (tbl, r.status_code, r.text[:200])


# ── data pipeline ──────────────────────────────────────────────────────────────

class _NoNetwork:
    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        raise OSError('unreachable')

    async def __aexit__(self, *a):
        return False


def test_health_says_unknown_when_the_normalizer_did_not_answer(monkeypatch):
    """L34: an unreachable normalizer summed to `total_alerts: 0`."""
    import httpx
    from routers import data_pipeline as dp
    row = {'table_name': 't', 'display_name': 'T', 'source_type': 'socrata', 'is_active': True,
           'normalizer_dataset_id': 'n1', 'last_status': 'success', 'actual_row_count': 1, 'estimated_rows': 1}
    calls = []

    async def _select(sql, *a, **k):
        calls.append(sql)
        return {'rows': [dict(row)] if len(calls) == 1 else []}
    monkeypatch.setattr(dp, '_select', _select)
    monkeypatch.setattr(httpx, 'AsyncClient', _NoNetwork)
    out = asyncio.run(dp.data_health())
    s = _body(out)['summary']
    assert s['total_alerts'] is None and s['alerts_status'] == 'unknown' and s['alerts_error']
    assert _body(out)['datasets'][0]['alert_count'] is None


# ── district data (NYC Open Data, FactFinder) ──────────────────────────────────

@pytest.fixture
def dd(monkeypatch):
    from routers import districtdata as mod
    monkeypatch.setattr(mod, 'opendata', _load('_od_review', os.path.join(API, 'modules', 'opendata.py')))
    monkeypatch.setattr(mod, 'census', _load('_census_review', os.path.join(API, 'modules', 'census.py')))
    monkeypatch.setattr(mod, '_geo_seed', None)
    # census_panel imports districtgeo when called; the suite's `modules` is a stub package.
    monkeypatch.setattr(sys.modules['modules'], 'districtgeo',
                        _load('_dg_review', os.path.join(API, 'modules', 'districtgeo.py')), raising=False)
    for c in (mod._census_cache, getattr(mod, "_census_missing", {}), mod._opendata_cache, mod._inflight):
        c.clear()
    return mod


def test_an_open_data_tab_for_a_district_that_does_not_exist_is_a_404_before_any_call(dd, monkeypatch):
    """M16: any regex-valid id was a distinct Socrata query."""
    calls = []

    async def fetch(*a, **k):
        calls.append(a)
        return []
    monkeypatch.setattr(dd, '_get_json', fetch)
    assert dd._listed('cc', '51') and dd._listed('cc', '07') and not dd._listed('cc', '52')
    assert dd._listed('nta', 'BK0101') and not dd._listed('nta', 'BK9999') and not dd._listed('bb', '6')
    assert dd._listed('pp', '999'), 'no complete list for precincts: the pattern alone decides'
    with pytest.raises(HTTPException) as e:
        asyncio.run(dd.opendata_rows('cc', '52', '311-requests'))
    assert e.value.status_code == 404 and not calls
    with pytest.raises(HTTPException):
        asyncio.run(dd.opendata_index('sd', '33'))


def test_a_census_geography_factfinder_does_not_have_is_a_404_kept_six_hours(dd, monkeypatch):
    """M16: FactFinder's `[]` read as "implausible", was logged at ERROR and fetched every time."""
    calls = []

    async def fetch(url, params=None):
        calls.append(url)
        return []
    monkeypatch.setattr(dd, '_get_json', fetch)
    for _ in range(2):
        with pytest.raises(HTTPException) as e:
            asyncio.run(dd.census_panel('cd', '199'))
        assert e.value.status_code == 404
    assert len(calls) == 1, 'the second request must come from the negative cache'
