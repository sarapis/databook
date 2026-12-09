"""The 16 boundary sets: ONE definition (owner, 2026-11-12; api/seed/district_types.json, the app's copy
byte-identical), and pages for the 12 the original /districts pages never had (Phase 3 of
docs/MAP-CONVERGENCE-PLAN.md; handoffs/MAP1-PARITY-2026-11.md item 4)."""
import importlib.util
import io
import json
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
API = os.path.join(ROOT, 'api')


def _read(*p):
    return io.open(os.path.join(ROOT, *p), encoding='utf-8').read()


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(API, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DEFS = json.loads(_read('api', 'seed', 'district_types.json'))['types']


def test_one_definition_in_two_byte_identical_copies():
    assert _read('api', 'seed', 'district_types.json') == _read('app', 'resources', 'data', 'district_types.json')
    dn = _read('app', 'app', 'Custom', 'DistrictName.php')
    pages = re.findall(r"'([a-z]+)'", re.search(r"const PAGES = \[([^\]]*)\]", dn).group(1))
    legacy = re.findall(r"'([a-z]+)'", re.search(r"const LEGACY = \[([^\]]*)\]", dn).group(1))
    assert pages == list(DEFS), 'every set has a page, in the definition order'
    assert sorted(legacy) == sorted(c for c, d in DEFS.items() if d['page'] == 'legacy') == ['cc', 'cd', 'nta', 'sd']
    for code, d in DEFS.items():
        feats = json.loads(_read('app', 'public', 'data', f'{code}.geojson'))['features']
        ids = [str(f['properties'].get(d['id']) or '').strip() for f in feats]
        assert all(ids), f'{code}: a shape with no {d["id"]}'
        assert all(re.fullmatch(r'[A-Za-z0-9.-]+', i) for i in ids), f'{code}: an id the route cannot carry'
    assert {c for c, d in DEFS.items() if not d['index']} == {'ed', 'ct'}, 'the plan: ed and ct are noindex'


def test_census_asks_each_type_the_right_geography():
    census = _load('_census_t', 'modules/census.py')
    assert census.ff_tract('36047009401') == '3009401' and census.ff_tract('36099000100') is None
    assert census.plan('bb', '3', {})['path'] == 'survey/acs/boroughs/3'
    assert census.plan('bb', '9', {}) is None
    assert census.plan('ct', '36047009401', {})['path'] == 'survey/acs/tracts/3009401'
    sel = census.plan('pp', '75', {}, ['36047120000', '36047119800'])
    assert sel['kind'] == 'selection' and sel['geoids'] == ['3120000', '3119800'] and sel['method'] == 'tracts'
    assert census.plan('pp', '75', {}, []) is None, 'no tracts: no census tab, never a guess'
    for code in DEFS:
        assert code in census.MAX_POPULATION, f'{code} needs a plausibility ceiling'
    route = _read('api', 'routers', 'districtdata.py')
    assert 'census.district_tracts()' in route and 'PostgresModelAsync' not in route
    build = _read('api', 'build_district_overlaps.py')
    assert 'so >= census.TRACT_SHARE' in build and 'os.replace(path + ".next", path)' in build


def test_the_building_page_ids_match_the_pages():
    src = _read('api', 'routers', 'buildings.py')
    assert '("firecomp", "fc", "Fire Company")' in src, 'a fire company is not a fire battalion: never linked to one'
    assert 'return _BORO_DIGIT[str(pl["borough"])] + v.zfill(2)' in src, "sanitation: 'MN' + '1' is page 101"


def test_the_new_pages_are_databooks_frame_and_say_what_they_are():
    ctrl = _read('app', 'app', 'Http', 'Controllers', 'DistrictPage.php')
    assert "abort_unless($def && ($def['page'] ?? null) === 'new', 404)" in ctrl
    assert 'Cache::forever' in ctrl and 'dshape-built' in ctrl, 'a big file is parsed once per release'
    view = _read('app', 'resources', 'views', 'district.blade.php')
    assert view.startswith("@extends('layout')")
    assert '@if ($noindex)' in view and 'noindex,follow' in view
    assert "@include('sub.district-overlaps'" in view and "MapPage::districtHref($type" in view, 'Open in Maps, on its map'
    assert 'An approximation: the district is not a census geography.' in view
    assert 'could not be loaded right now' in view
    assert 'r.status === 404' in view and 'no census tract lies mostly inside it' in view, 'no geography is said, not failed'
    web = _read('app', 'routes', 'web.php')
    assert "app(\\App\\Http\\Controllers\\DistrictPage::class)->show(" in web
    assert web.count("Route::get('/d/{type}-{id}_{dslug}',") == 1, 'one route: a second with this URI replaces the first'


# ── the dataset tabs for the new types (C2, owner 2026-11-12: "Do the dataset tabs next") ───────────

OD = _load('_opendata_t', 'modules/opendata.py')


def test_the_new_types_filter_each_dataset_in_the_form_it_stores():
    """Each value form measured against the live source, 2026-11-12 (scripts/district-data-probe.py)."""
    w = OD.where_clause
    assert w('311-requests', 'pp', '75') == "police_precinct = 'Precinct 75'"
    assert w('fire-dispatch', 'pp', '075') == "policeprecinct = '75'"
    assert w('fire-dispatch', 'bb', '5') == "alarm_box_borough = 'RICHMOND / STATEN ISLAND'"
    assert w('restaurant-inspections', 'bb', '5') == "boro = 'Staten Island'"
    assert w('hpd-violations', 'bb', '3') == "boroid = '3'"
    assert w('evictions', 'bb', '3') == "borough IN ('BROOKLYN', 'KINGS')"
    assert w('hpd-violations', 'zipcode', '11213') == "zip = '11213'"
    assert w('fire-dispatch', 'nycongress', '8') == "congressionaldistrict IN ('8', '08')"
    assert w('dob-job-filings', 'zipcode', '11213') is None, '`zip` is empty on 3.09M of its rows: no ZIP tab'
    assert w('311-requests', 'zipcode', '99999') is None and w('311-requests', 'bb', '6') is None
    for t in ('bb', 'zipcode', 'pp', 'nycongress'):
        assert DEFS[t]['page'] == 'new' and OD.dataset_keys_for(t), t
    # the copies carry what the new filters read (a full rebuild after deploy adds the columns)
    assert 'zip' in OD.copy_columns('hpd-violations') and 'boro_code' in OD.copy_columns('rodent-inspections')


def test_the_empty_types_tabs_filter_each_dataset_in_the_form_it_stores():
    """Police, fire, sanitation, Assembly, Senate (owner, 2026-11-13); each form measured with a GROUP BY
    on the live column, 2026-11-13. Health center districts and BIDs have no dataset: no tab."""
    w = OD.where_clause
    assert w('nypd-complaints', 'pp', '75') == "addr_pct_cd = '75'"
    assert w('nypd-arrests', 'bb', '3') == "arrest_boro = 'K'", 'NYPD writes the borough as one letter'
    assert w('hate-crimes', 'bb', '1') == "county IN ('MANHATTAN', 'NEW YORK')"
    assert w('fire-causes', 'fb', '6') == "battalion IN ('6', '06')"
    assert w('dsny-tonnage', 'dsny', '302') == "borough_id = '3' AND communitydistrict IN ('2', '02')"
    assert w('tree-requests', 'sa', '62') == "stateassembly = '62.0'", "Parks stores '62.0'"
    assert w('tree-requests', 'nycongress', '8') == "congressional = '8.0'"
    for t in ('fb', 'dsny', 'sa', 'ss', 'nycongress', 'pp'):
        assert DEFS[t]['page'] == 'new' and OD.dataset_keys_for(t), t
    for t in ('hc', 'bid', 'ed', 'ct'):
        assert not OD.dataset_keys_for(t), t
    # the original pages too, where the dataset carries the geography (owner, 2026-11-13)
    assert w('fire-causes', 'cd', '302') == "borough = 'Brooklyn' AND community_district IN ('2', '02')"
    assert w('dsny-tonnage', 'cd', '112') == "borough_id = '1' AND communitydistrict = '12'"
    assert w('tree-requests', 'cd', '503') == "communityboard = '503.0'"
    assert w('tree-requests', 'zipcode', '11234') == "zipcode = '11234.0'"
    assert w('tree-requests', 'nta', 'SI0101', 'x') is None, "its nta column holds 2010 codes ('SI08 /')"
    for key in ('nypd-complaints', 'nypd-arrests', 'shootings', 'hate-crimes'):
        assert not {'cd', 'cc', 'nta', 'sd'} & set(OD.DATASETS[key]['where']), 'NYPD publishes no community or council district'
    # a precinct opens on NYPD's own data; every other type keeps the registry's order
    assert OD.dataset_keys_for('pp')[:4] == ['nypd-complaints', 'nypd-arrests', 'shootings', 'hate-crimes']
    assert OD.dataset_keys_for('cd')[0] == '311-requests'
    # complaints and arrests are NYPD's year-to-date sets: the tab's name says so
    assert '(year to date)' in OD.DATASETS['nypd-complaints']['name'] and '(year to date)' in OD.DATASETS['nypd-arrests']['name']


def test_no_police_tab_shows_the_people_involved():
    """Offence fields only: NYPD publishes suspects', victims' and arrestees' age, race and sex; no tab selects them."""
    for key in ('nypd-complaints', 'nypd-arrests', 'shootings', 'hate-crimes'):
        for c in OD.DATASETS[key]['select']:
            assert not re.search(r'(susp|vic|perp)_|race|sex|age_group', c), (key, c)


def test_the_district_page_heads_each_column_from_the_registry():
    """"Offence", never the source's field name "ofns_desc": DistrictPage passes DistDatasets::OPEN_DATA's
    headings and the view reads them for the open tab."""
    ctl = _read('app', 'app', 'Http', 'Controllers', 'DistrictPage.php')
    assert "'columnLabels' => self::columnLabels()" in ctl and 'DistDatasets::OPEN_DATA' in ctl
    view = _read('app', 'resources', 'views', 'district.blade.php')
    assert 'var LABELS = @json($columnLabels)' in view and 'current = key;' in view


def test_census_is_routed_by_the_definition_never_by_the_open_data_ids():
    """pp/zipcode/bb/nycongress are valid Open Data ids now; read as "legacy" they had no tract list and
    their census tab 404'd. And a box without the tract file says "not ready", never "no figures"."""
    route = _read('api', 'routers', 'districtdata.py')
    body = route[route.index('async def census_panel'):]
    assert 'page = districtgeo.DEFS.get(dist_type, {}).get("page")' in body
    assert 'status_code=503' in body and 'if lists is None' in body
    census = _load('_census_t2', 'modules/census.py')
    assert census.district_tracts('/nonexistent/district_tracts.json') is None
    view = _read('app', 'resources', 'views', 'district.blade.php')
    assert 'r.status === 503' in view and 'not ready yet' in view
    assert "id=\"districtData\" hidden" in view and "/opendata" in _read('app', 'app', 'Http', 'Controllers', 'DistrictPage.php')


def test_a_copy_without_a_new_filter_column_reads_live_until_rebuilt():
    """Between deploy and the copies' --full rebuild, a borough or ZIP filter on an old copy would raise
    (logged at ERROR, a Sentry event per visit); it reads live instead, as when there is no copy."""
    route = _read('api', 'routers', 'districtdata.py')
    body = route[route.index('def _copy_query'):route.index('async def _copy_rows')]
    assert body.index('DESCRIBE SELECT') < body.index('SELECT {cols} FROM')
    assert 'if not set(opendata.filter_columns(key)) <= have:\n            return None' in body
    # and the check itself, on a real Parquet file missing `zip`
    import duckdb, tempfile
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'old.parquet')
        duckdb.sql(f"COPY (SELECT '1' AS sid, '3' AS boroid) TO '{path}' (FORMAT parquet)")
        have = {r[0] for r in duckdb.sql(f"DESCRIBE SELECT * FROM read_parquet('{path}')").fetchall()}
        assert not set(OD.filter_columns('hpd-violations')) <= have and 'zip' not in have
