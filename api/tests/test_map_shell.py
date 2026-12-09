"""The ONE frame for Databook's maps (docs/MAPS-DESIGN.md §1; owner, 2026-11-18): the map is the page, edge to edge
under the top menu, and every map's controls and info panel float on it in the same two cards. These pin the parts
a map would otherwise re-invent: its own frame, its own floating Layers menu or legend, its own panel."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(*p):
    return (ROOT.joinpath(*p)).read_text()


SHELL_PAGES = [('app', 'resources', 'views', 'maps', 'capital-planning.blade.php'), ('app', 'resources', 'views', 'map.blade.php'),
               ('app', 'resources', 'views', 'maps', 'city-facilities.blade.php'),
               ('app', 'resources', 'views', 'maps', 'city-council.blade.php'),
               ('app', 'resources', 'views', 'maps', 'housing-development.blade.php'),
               ('app', 'resources', 'views', 'maps', 'buildings-lots.blade.php'),
               ('app', 'resources', 'views', 'maps', 'schools.blade.php'),
               ('app', 'resources', 'views', 'maps', 'public-safety.blade.php')]


def test_the_shell_is_one_component_one_script_and_one_block_of_css():
    comp = _read('app', 'resources', 'views', 'components', 'db', 'map-shell.blade.php')
    for part in ('id="{{ $id }}Map"', 'id="{{ $id }}Side"', 'id="{{ $id }}Panel"', 'id="{{ $id }}PanelBody"',
                 'data-mapshell-about', 'data-mapshell-share', 'data-mapshell-layers', '<dialog'):
        assert part in comp, part
    assert 'aria-live="polite"' in comp.split('id="{{ $id }}Panel"')[1].split('>')[0], 'the info panel is announced'
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    assert 'innerHTML' not in js and 'insertAdjacentHTML' not in js, 'every text the shell writes is DOM text'
    assert "e.key !== 'Escape'" in js and 'map.setPadding(' in js, 'Escape closes the topmost thing; the camera frames the open map'
    css = _read('app', 'public', 'css', 'databook-components.css')
    assert '.db-ws-main:has(.db-mapshell), main.container:has(.db-mapshell) { padding: 0; max-width: none; }' in css, \
        'nothing between the menu and the map, in both layouts'
    assert '.db-mapshell > .db-mapshell-map { position: absolute; inset: 0; }' in css, \
        "two classes: MapLibre's .maplibregl-map { position: relative } collapsed the map to zero height"


def test_the_phone_rule_for_floating_map_searches_leaves_the_shells_search_in_line():
    """The old floating searches stack edge to edge on a phone with left/right offsets; the shell's search
    sits in the card's flow (relative), where the same offsets pushed it 8px right of the Boundaries row."""
    css = _read('app', 'public', 'css', 'databook-components.css')
    phone = [l for l in css.splitlines() if 'left: var(--db-space-1) !important; right: var(--db-space-1) !important; width: auto' in l]
    assert phone and all(l.lstrip().startswith('.db-map-search:not(.db-mapshell-search *)') for l in phone), phone

def test_a_map_page_on_the_shell_draws_no_frame_menu_legend_or_panel_of_its_own():
    for f in SHELL_PAGES:
        view = _read(*f)
        assert '<x-db.map-shell id=' in view and "DBMapShell.mount(" in view and 'shell.attach(map)' in view, f
        assert "asset('js/db-map-shell.js')" in view, f
        for own in ('db-map-control-menu', 'db-map-legend"', 'class="db-map-panel"', '<x-db.page-head', 'inner_container'):
            assert own not in view, f'{f}: {own} (the shell owns it)'
        assert not re.search(r'<(?:div|aside|section)[^>]*style="[^"]*position:\s*absolute', view), f'{f}: nothing floats on the map but the shell'
        assert 'innerHTML' not in view


def test_a_map_page_ends_at_the_map_with_its_own_footer_saying_who_makes_it_and_that_it_is_not_the_city():
    """Owner, 2026-11-19: "a map bleedable footer". The map runs under a slim translucent bar; a map page draws no
    site footer and no report bar, so the bar carries the same facts and the report button."""
    comp = _read('app', 'resources', 'views', 'components', 'db', 'map-shell.blade.php')
    foot = comp.split('<footer class="db-mapshell-foot"')[1].split('</footer>')[0]
    assert 'not NYC government' in foot and 'Sarapis' in foot, 'the not-the-City line every page carries'
    for r in ("route('about.methods')", "route('about.log')"):
        assert r in foot, r
    assert 'data-db-report-open' in foot and 'hidden>' in foot, 'the report button, hidden unless the panel exists'
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    assert "document.getElementById('dbReportPanel')" in js and 'report.hidden = false' in js
    css = _read('app', 'public', 'css', 'databook-components.css')
    assert 'body:has(.db-mapshell) .db-site-footer, body:has(.db-mapshell) .db-footer, body:has(.db-mapshell) .db-report-bar { display: none; }' in css
    assert '.db-ws:has(.db-mapshell) { min-height: 0; }' in css, "the shell layout's min-height left 46px of scroll under the map"
    assert '.db-mapshell .maplibregl-ctrl-bottom-left, .db-mapshell .maplibregl-ctrl-bottom-right { bottom: var(--db-mapshell-foot); }' in css, \
        "the map's own controls sit above the footer"


def test_the_footer_fades_on_the_side_that_has_more_to_scroll_to():
    """Design review 2026-12-03, m14: at 375 the footer's links ran off the edge ("Data f…") with no scrollbar, so it
    read as cut off. A fade marks each side with more; the script sets it from the scroll position, so a footer that
    fits (desktop) or is scrolled to its end shows none on that side."""
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    assert "classList.toggle('is-more-start'" in js and "classList.toggle('is-more-end'" in js
    assert "foot.addEventListener('scroll', footEdges" in js and "window.addEventListener('resize', footEdges)" in js
    css = _read('app', 'public', 'css', 'databook-components.css')
    assert '.db-mapshell-foot.is-more-start::before, .db-mapshell-foot.is-more-end::after { opacity: 1; }' in css
    # sticky stops at the padding: without the negative inset the fade sits a padding's width in from the edge
    assert '.db-mapshell-foot::after { right: calc(-1 * var(--db-mapshell-foot-pad));' in css
    assert 'padding: 0 var(--db-mapshell-foot-pad);' in css
    # every page drawing the shell loads its script, or its footer never gets the fade
    views = ROOT / 'app' / 'resources' / 'views'
    for f in views.rglob('*.blade.php'):
        t = f.read_text()
        if '<x-db.map-shell' in t:
            assert 'db-map-shell.js' in t, f'{f.relative_to(ROOT)} draws the map shell without its script'


def test_every_map_on_the_shell_uses_the_one_map_search():
    """docs/MAPS-DESIGN.md §2.1 and §6 row 0 (owner, 2026-11-19): one search box on every map. Addresses, districts
    and coordinates are built in; a map adds its own kinds as providers. Districts are found from the boundary sets'
    own bounding-box index, so a district search costs no api request."""
    js = _read('app', 'public', 'js', 'db-map-search.js')
    assert 'innerHTML' not in js and 'insertAdjacentHTML' not in js, 'names are data: DOM text only'
    assert ".replace(/\\.pmtiles$/, '.json')" in js, "districts from each set's bbox index, never a new endpoint"
    assert 'DBAddress.GEOSEARCH' in js, "addresses from the City's GeoSearch, the one address owner (db-address.js)"
    assert "e.key === 'Escape' && !list.hidden) { e.preventDefault(); close(); }" in js
    shell = _read('app', 'public', 'js', 'db-map-shell.js')
    assert 'e.defaultPrevented' in shell, "a list that closed on Escape does not also close the info panel"
    for f in SHELL_PAGES:
        view = _read(*f)
        assert "asset('js/db-map-search.js')" in view and 'DBMapSearch.attach(' in view, f
        assert 'DBAddress.attach(' not in view, f'{f}: the map search owns addresses too'


def test_capital_planning_finds_a_project_by_id_even_when_the_map_does_not_show_it():
    view = _read('app', 'resources', 'views', 'maps', 'capital-planning.blade.php')
    assert "label: 'Capital projects'" in view and "label: 'Schools (SCA buildings)'" in view
    assert 'id.length >= 6 &&' in view, 'a 5-digit ZIP is not a project-ID prefix (11201 matched a Bellevue project)'
    assert "URLS.capitalGeometry + encodeURIComponent(id)" in view and 'the City publishes no location: open its page' in view, \
        "an ID the map does not show is looked up on its project page's payload and said so"


# ── What's here (/maps, owner 2026-11-19): every district a point is in, from Databook's own boundary files ────

import importlib.util as _ilu


def _pointin():
    spec = _ilu.spec_from_file_location('_pointin_test', ROOT / 'api' / 'modules' / 'pointin.py')
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sq(x, y, d=1.0, hole=False):
    outer = [[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]
    if not hole:
        return {"type": "Polygon", "coordinates": [outer]}
    h = [[x + d / 4, y + d / 4], [x + 3 * d / 4, y + d / 4], [x + 3 * d / 4, y + 3 * d / 4], [x + d / 4, y + 3 * d / 4], [x + d / 4, y + d / 4]]
    return {"type": "Polygon", "coordinates": [outer, h]}


def test_a_point_is_in_the_district_whose_shape_holds_it_holes_and_parts_included():
    pi = _pointin()
    fc = {"features": [
        {"properties": {"n": "1", "name": "One"}, "geometry": _sq(0, 0, hole=True)},
        {"properties": {"n": "2", "name": "Two"}, "geometry": {"type": "MultiPolygon", "coordinates": [
            _sq(5, 5)["coordinates"], _sq(8, 8)["coordinates"]]}},
        {"properties": {"n": None, "name": "No id"}, "geometry": _sq(20, 20)},
        {"properties": {"n": "3", "name": "Park Slope"}, "geometry": _sq(10, 0)}]}
    shapes = pi.compile_set(fc, lambda p: p["n"], lambda p: p["name"])
    assert len(shapes) == 3, 'a shape with no id opens no page and is left out'
    assert pi.locate(shapes, 0.1, 0.1) == ("1", "One")
    assert pi.locate(shapes, 0.5, 0.5) is None, 'inside a hole is not inside the district'
    assert pi.locate(shapes, 8.5, 8.5) == ("2", "Two"), 'every part of a district counts'
    assert pi.locate(shapes, 3, 3) is None and pi.locate(shapes, 20.5, 20.5) is None
    hits = pi.find(shapes, "slope park")
    assert [h[0] for h in hits] == ["3"] and hits[0][2] == (10.0, 0.0, 11.0, 1.0), 'every word, any order, with its box'


def test_whats_here_reads_databooks_own_boundaries_and_says_what_it_could_not_read():
    src = _read('api', 'routers', 'mapdata.py')
    body = src.split('async def at_point(')[1].split('@router.get')[0]
    assert 'pointin.locate(' in body and 'AT_RADIUS_M' in body
    assert '"incomplete": failed or None' in body and '"Cache-Control": "no-store"' in body, \
        'a partial answer says so and is never cached'
    assert '_unavailable(' in body, 'no boundaries at all is a 503, never an empty list'
    load = src.split('def _load_shapes(')[1].split('async def _sets(')[0]
    assert 'dg.file_url(code, dg.base_url())' in load, "the same files the tiles and district pages are built from"
    assert 'to_duckdb_thread(_load_shapes' in src and 'asyncio.to_thread' not in src
    assert '"ed"' not in src.split('AT_SETS = ')[1].split(')')[0] and '"ct"' not in src.split('AT_SETS = ')[1].split(')')[0], \
        'election districts and tracts (thousands of thin pages) are not listed'
    view = _read('app', 'resources', 'views', 'map.blade.php')
    assert "fetch(AT_URL + '?lng='" in view and 'DBAddress.reverse(' in view
    assert 'm.metres <= 30' in view, 'the nearest address names the place only when it IS the place'
    assert "onPoint: function (ll, label, m) { goTo(ll, label ? { title: label } : null, m && m.bin, m && m.bbl); }" in view, \
        "an address keeps its own building and lot"


# ── City Facilities (/maps/city-facilities, owner 2026-11-19): facilities as tiles, exact counts, the City's property ─

def test_city_facilities_counts_what_the_tiles_draw_and_spells_domains_as_the_database_does():
    import re as _re
    router = _read('api', 'routers', 'mapdata.py')
    py = dict(_re.findall(r'^    "([a-z]+)": "([A-Z ,]+)",$', router.split('FACILITY_DOMAINS = {')[1].split('}')[0], _re.M))
    ctrl = _read('app', 'app', 'Http', 'Controllers', 'MapPage.php')
    php = dict(_re.findall(r"^        '([a-z]+)' => '([A-Z ,]+)',$", ctrl.split('const FACILITY_DOMAIN_SOURCE = [')[1].split('];')[0], _re.M))
    assert py and py == php, "the page filters the tiles' `domain` by the database's own spelling (the labels matched nothing: 0 shown)"
    counts = router.split('async def facilities_counts(')[1].split('@router.get')[0]
    assert 'lat BETWEEN 40.4 AND 41.0 AND lng BETWEEN -74.3 AND -73.6' in counts, 'unplaced as the tiles drop it'
    job = _read('api', 'build_map_tiles.py')
    layer = job.split('async def _socrata_layer(')[1].split('async def _carto_layer(')[0]
    assert '-74.3 < x < -73.6 and 40.4 < y < 41.0' in layer and 'spec.get("latlng")' in layer, \
        "a point outside the city is not drawn (the Facilities Database's own `geometry` is state-plane text)"
    mt = _read('api', 'modules', 'maptiles.py')
    assert '"socrata": "ji82-xba5", "geometry": "point", "latlng": ["latitude", "longitude"]' in mt
    assert '"colp": {"socrata": "fn4k-qyk2"' in mt
    view = _read('app', 'resources', 'views', 'maps', 'city-facilities.blade.php')
    assert "@isset($overlays['facilities'])" in view and "@isset($overlays['property'])" in view, \
        "a layer this month's build could not make is not offered"
    assert "'circle-color': WHITE" in view.split("id: 'db-ovl-colp'")[1].split('}, below)')[0], \
        "the City's lots are rings: the facilities' dots use the same palette"
    assert '"/facilities-find")' in router.split('async def facilities_find(')[0][-200:], \
        '/facilities/{domain} is declared first and would take /facilities/find'
    web = _read('app', 'routes', 'web.php')
    line = [l for l in web.splitlines() if "'/maps/city-facilities'" in l][0]
    assert "->middleware('workspace:person')" in line, 'signed in, as every map for now'
    nav = _read('app', 'app', 'Custom', 'SiteNav.php')
    assert "self::link('map.facilities', 'City Facilities', route('map.facilities'))" in nav


# ── City Council (/maps/city-council, owner 2026-11-19): every district's money, on the terms its other pages use ──

def test_a_districts_discretionary_total_means_what_a_residents_page_means():
    yp = _read('api', 'modules', 'yourplace.py')
    one = yp.split('DISCRETIONARY_SQL = """')[1].split('"""')[0]
    every = yp.split('DISCRETIONARY_BY_DISTRICT_SQL = """')[1].split('"""')[0]
    for term in ('FROM council_discretionary_public', '"Fiscal Year" ~ \'^[0-9]{4}$\'',
                 'THEN "Amount ($)"::numeric END AS amount', 'latest AS (SELECT max(fy) AS fy FROM d)', 'WHERE d.fy = latest.fy'):
        assert term in one and term in every, term
    router = _read('api', 'routers', 'mapdata.py')
    council = router.split('async def council_districts(')[1].split('@router.get')[0]
    # summed, never overwritten (review 2026-11-20 L19): test_review_1120_map_lows executes it
    assert 'yp.DISCRETIONARY_BY_DISTRICT_SQL' in council and 'citywide = _add_award(citywide, r)' in council, \
        'awards that name no district are counted apart, never spread over the districts'
    assert 'committed_usd' not in council and 'planned_usd' in council and "scope_type = 'cc'" in council, \
        "the district pages' own capital figures (Projects in this district, Planned commitments), never a second one"
    view = _read('app', 'resources', 'views', 'maps', 'city-council.blade.php')
    assert 'github.com/BetaNYC/New-York-City-Budget' in view and '4d7f-74pe' not in view, \
        "the table's own source (dataset_registry), not the Open Data set its columns resemble"
    assert "'Planned commitments'" in view and 'Projects in the district' in view
    web = _read('app', 'routes', 'web.php')
    line = [l for l in web.splitlines() if "'/maps/city-council'" in l][0]
    assert "->middleware('workspace:person')" in line


# ── Housing & Development (/maps/housing-development, owner 2026-11-19) ──────────────────────────────────────────

def test_the_housing_map_counts_only_where_the_tiles_hold_every_project():
    """Measured 2026-11-19 against Open Data's own count for the same box: from zoom 14 the tiles hold every job
    (7,111 vs 7,054); at 13.2 they held 6,287 of 15,513. A count of a thinned subset would read as the truth."""
    view = _read('app', 'resources', 'views', 'maps', 'housing-development.blade.php')
    assert 'var COUNT_ZOOM = 14;' in view and "if (map.getZoom() < COUNT_ZOOM) { countEl.textContent = 'Zoom in to count the projects in view.'" in view
    mt = _read('api', 'modules', 'maptiles.py')
    assert '"affordable": {"socrata": "hg8x-zxpr", "geometry": "point", "latlng": ["latitude", "longitude"]' in mt
    assert '"eli", "vli", "li", "mod", "mid", "other", "counted", "total"' in mt, 'homes by income band filter and size as numbers'
    web = _read('app', 'routes', 'web.php')
    line = [l for l in web.splitlines() if "'/maps/housing-development'" in l][0]
    assert "->middleware('workspace:person')" in line
    assert "@isset($overlays['housing'])" in view and "@isset($overlays['affordable'])" in view


# ── Buildings & Lots (/maps/buildings-lots, owner 2026-11-19): lots drawn from tiles, counted from the same copy ────

def test_the_lot_map_draws_and_counts_the_same_pluto_copy_with_the_same_filters():
    mt = _read('api', 'modules', 'maptiles.py')
    assert '"lotfacts": {"pluto": True, "geometry": "point"' in mt
    job = _read('api', 'build_map_tiles.py')
    layer = job.split('def _pluto_layer(')[1].split('async def _carto_layer(')[0]
    assert 'bc.copy_file("pluto")' in layer, "Databook's own PLUTO copy, the one the building pages read"
    assert 'if k == "yearbuilt" and f < 1600' in layer and 'v.zfill(2)' in layer, \
        "a year of 0 is not recorded, never drawn as a year; land use keyed as MapPage::LAND_USE keys it ('01')"
    assert 'PLUTO_NUMBERS = {' in job, 'the copy holds every column as text: numbers are typed before they are tiled'
    router = _read('api', 'routers', 'mapdata.py')
    stats = router.split('async def lots_stats(')[1].split('@router.get')[0] if '@router.get' in router.split('async def lots_stats(')[1] else router.split('async def lots_stats(')[1]
    assert 'to_duckdb_thread(_lots_stats' in stats and "BETWEEN 1600 AND ?" in stats, \
        'counted off the event loop; the year bounds skip unrecorded years, as the tiles do'
    assert '"U": None' in router and "nullif(trim(ownertype), '') IS NULL" in stats, 'not recorded is its own owner choice'
    view = _read('app', 'resources', 'views', 'maps', 'buildings-lots.blade.php')
    assert "['in', ['coalesce', ['get', 'owner'], 'U'], ['literal', c.owners]]" in view
    assert "['all', ['has', 'year'], ['<=', ['to-number', ['get', 'year'], 0], c.ymax]]" in view
    assert "@isset($overlays['lotfacts'])" in view
    web = _read('app', 'routes', 'web.php')
    line = [l for l in web.splitlines() if "'/maps/buildings-lots'" in l][0]
    assert "->middleware('workspace:person')" in line


# ── Schools (/maps/schools, owner 2026-11-19): SCA's buildings, its own utilisation, the zones at any point ────────

def _schoolfigures():
    import importlib.util
    spec = importlib.util.spec_from_file_location('schoolfigures_map', ROOT / 'api' / 'modules' / 'schoolfigures.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_buildings_band_is_scas_own_percent_with_100_the_line_and_a_blank_not_reported():
    sf = _schoolfigures()
    got = [sf.util_band(v) for v in ('58', 79.9, '80', '99', '100', '124', '125', '210', '', None, 'n/a')]
    assert got == ['under80', 'under80', '80to99', '80to99', '100to124', '100to124', '125up', '125up', 'none', 'none', 'none']
    assert list(sf.UTIL_BANDS) == ['under80', '80to99', '100to124', '125up', 'none']


def test_the_school_map_reads_the_newest_snapshot_through_the_term_date_rule_and_the_school_register():
    src = _read('api', 'modules', 'schoolfigures.py')
    body = src.split('def map_rows_sql(')[1].split('def charter_sql(')[0]
    assert "contractterm.sql_date('e.\"Data As Of\"')" in body and '_snapshot()' in body, \
        'the snapshot is picked by DATE, never a text max() of MM/DD/YYYY (the December 2019 bug)'
    assert 'LEFT JOIN {REGISTER} r ON r.location_code = ' in body, \
        'one register row per school (its key), never a fan-out; never the 2019-20 locations file'
    router = _read('api', 'routers', 'mapdata.py')
    ep = router.split('async def schools_map(')[1]
    assert 'sf.map_rows_sql()' in ep and 'sf.charter_sql()' in ep and 'schoollocations' not in ep
    assert '_unavailable(' in ep, 'a failed read is a 503, never a cached empty map'
    grp = router.split('def school_buildings(')[1].split('@router.get')[0]
    assert 'if r["o_enroll"] is None and not r.get("category"):' in grp, 'a service sharing a building is not a school'
    assert 'if r["code"] in in_report:' in grp, 'a charter school in a DOE building is not drawn twice'
    assert 'unplaced.append(' in grp, 'a building SCA cannot place is named, never dropped'


def test_the_school_map_offers_zones_only_from_the_tiles_and_names_them_wherever_the_reader_points():
    view = _read('app', 'resources', 'views', 'maps', 'schools.blade.php')
    assert "'source-layer': 'school_zones_' + z" in view
    assert "map.setPaintProperty('zone-' + z + '-fill', 'fill-opacity', 0)" in view and 'map.areTilesLoaded()' in view, \
        'unseen copies of the zones, so a click or an address can always name them'
    assert "'school_zones_es']" in view, 'the map opens on the elementary zones (its Boundaries preset)'
    assert 'innerHTML' not in view, 'every text the page writes is DOM text'
    web = _read('app', 'routes', 'web.php')
    line = [l for l in web.splitlines() if "'/maps/schools'" in l][0]
    assert "->middleware('workspace:person')" in line and "->name('map.schools')" in line


# ── One boundaries menu and one layer group on every map (owner, 2026-11-19) ────────────────────────────────────

def test_every_map_takes_its_boundaries_from_the_one_menu_and_draws_no_list_of_its_own():
    comp = _read('app', 'resources', 'views', 'components', 'db', 'map-shell.blade.php')
    assert '\\App\\Http\\Controllers\\MapPage::BOUNDARIES' in comp and 'MapPage::ADMIN_LAYERS' in comp, \
        'every boundary Databook has, the same list on every map'
    assert 'data-boundary-tile=' in comp and 'data-mapshell-bounds' in comp
    for f in SHELL_PAGES:
        view = _read(*f)
        assert ':boundary-on=' in view, (f, 'each map names its preset')
        assert 'data-boundary="{{ $code }}"' not in view, (f, 'no map lists the boundaries itself')
        assert 'db-mapshell-section' not in view, (f, 'the left card is layer groups only (<x-db.map-layer>)')
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    assert "m.once('idle', boundsLabel)" in js, 'a page that ticks boundaries on load still names them on the button'


def test_a_layer_group_opens_closes_and_switches_the_same_way_on_every_map():
    comp = _read('app', 'resources', 'views', 'components', 'db', 'map-layer.blade.php')
    assert 'aria-expanded="false"' in comp and 'hidden>{{ $slot }}' in comp, 'every group starts closed'
    assert 'role="switch"' in comp and 'data-mapshell-set' in comp
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    assert "if (!on) was = boxes.filter(function (b) { return b.checked; });" in js, \
        'a set turned off and on comes back as it was, not all on or all off'
    assert "sw.disabled = true" in js, 'a group with nothing to show this month cannot be switched on'
    whats = _read('app', 'resources', 'views', 'map.blade.php')
    assert "!box.closest('label').hidden" in whats and "!box.closest('[hidden]')" not in whats, \
        '?layers= must reach a layer inside a closed group'


# ── Public safety (/maps/public-safety, owner 2026-11-19): precincts from the copies, heat as counts in squares ───

def _maptiles():
    import importlib.util
    spec = importlib.util.spec_from_file_location('maptiles_safety', ROOT / 'api' / 'modules' / 'maptiles.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_safety_heat_is_counts_in_squares_and_never_an_incident():
    mt = _maptiles()
    g = mt.OVERLAYS["safety"]
    assert g.get("keep_all") is True, 'every square at every zoom: a heat map from thinned points undercounts'
    assert all("grid" in s for s in g["layers"].values()), 'no safety layer is tiled row by row'
    cells = mt.grid_cells([({"type": "Point", "coordinates": [-73.95001, 40.65001]}, {"law_cat_cd": "FELONY"}),
                           ({"type": "Point", "coordinates": [-73.95002, 40.65002]}, {"law_cat_cd": "VIOLATION"}),
                           ({"type": "Point", "coordinates": [-73.80, 40.70]}, {"law_cat_cd": "?"}),
                           (None, {"law_cat_cd": "FELONY"})], g["layers"]["complaints"]["grid"])
    assert sorted(c["n"] for _p, c in cells) == [1, 2], 'two rows in one square, one alone; no point, not counted'
    assert all(set(c) <= {"n", "fel", "mis", "vio"} for _p, c in cells), 'a square carries counts only, nothing of a row'
    crash = mt.grid_cells([({"type": "Point", "coordinates": [-73.9, 40.7]},
                            {"number_of_persons_injured": "2", "number_of_persons_killed": "0"})], g["layers"]["crashes"]["grid"])
    assert crash[0][1] == {"n": 1, "injured": 2}
    assert mt.window_where(g["layers"]["crashes"], __import__("datetime").date(2026, 11, 19)) == "crash_date >= '2025-11-19'"
    sh = _read('map-tiles', 'build.sh')
    assert "-r1 --no-feature-limit --no-tile-size-limit" in sh and ".keep_all // false" in sh
    job = _read('api', 'build_map_tiles.py')
    assert 'feats = mt.grid_cells(feats, spec["grid"])' in job


def test_the_precinct_counts_are_the_precinct_pages_copies_and_say_their_period():
    router = _read('api', 'routers', 'mapdata.py')
    fn = router.split('def _precinct_counts(')[1].split('@router.get')[0]
    assert 'opendata.copy_file("nypd-complaints")' in fn and 'opendata.copy_file("hate-crimes")' in fn, \
        "the district pages' own copies, so a precinct's figure is its page's"
    assert 'left(record_create_date, 4) = ?' in fn, 'hate crimes for the complaints\' year only: one period'
    ep = router.split('async def safety_precincts(')[1]
    assert 'to_duckdb_thread(_precinct_counts)' in ep and '_unavailable(' in ep
    view = _read('app', 'resources', 'views', 'maps', 'public-safety.blade.php')
    assert "type: 'heatmap'" in view and "type: 'circle'" not in view, 'heat only: no incident is drawn as a dot'
    assert "d.period.from" in view and 'year-to-date' in view, 'the period is the file\'s own, always stated'
    assert ":boundary-except=\"['pp']\"" in view, 'the precincts are the map\'s own subject'



def test_at_street_level_the_heat_becomes_the_squares_never_a_pin():
    """Owner, 2026-11-19: "the street level is general so it shouldn't just be a pin": the heat fades out as the
    170 m squares fade in (40% at most), numbered closer in; a click names one square's counts."""
    view = _read('app', 'resources', 'views', 'maps', 'public-safety.blade.php')
    assert "'heatmap-opacity': ['interpolate', ['linear'], ['zoom'], STREET - 0.5, THEME.point.opacity, STREET + 1, 0]" in view
    assert "'fill-opacity': ['interpolate', ['linear'], ['zoom'], STREET - 0.5, 0, STREET + 1, 0.4]" in view
    assert "var GRID = [0.0015, 0.002]" in view, "the squares are the build's own grid (maptiles.GRID_LAT, GRID_LNG)"
    mt = _maptiles()
    assert (mt.GRID_LAT, mt.GRID_LNG) == (0.0015, 0.002)
    assert "if (v > last) { e.push(v, SQ[i + 1]); last = v; }" in view, 'a break of 1 must not repeat the first step'
    assert "type: 'circle'" not in view

# ── Housing & Development's citywide totals (owner, 2026-11-19): the copy, the page's own filter ────────────────

def test_the_housing_totals_read_the_copy_with_the_pages_filter_rule_for_rule():
    import importlib.util
    spec = importlib.util.spec_from_file_location('bc_housing', ROOT / 'api' / 'modules' / 'buildingcopies.py')
    bc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bc)
    h = bc.DATASETS["housingdb"]
    assert h["id"] == "br6q-ssj3" and h["key"] == "job_number", 'the tiles\' dataset, one row per job'
    assert {"job_type", "job_status", "classanet", "compltyear", "latitude"} <= set(h["columns"])
    router = _read('api', 'routers', 'mapdata.py')
    ep = router.split('async def housing_stats(')[1].split('@router.get')[0]
    # the page: type in list, status equal, units >= N or < 0, complete_year >= since (filter() in the view)
    for rule in ('job_type IN (', 'job_status = ?', 'TRY_CAST(classanet AS DOUBLE), 0) < 0',
                 'TRY_CAST(classanet AS DOUBLE), 0) >= ?', 'TRY_CAST(compltyear AS INTEGER), 0) >= ?'):
        assert rule in ep, rule
    assert 'to_duckdb_thread(_housing_stats' in ep and '_unavailable(' in ep
    view = _read('app', 'resources', 'views', 'maps', 'housing-development.blade.php')
    assert 'cityTotals(on, st, u, since);' in view and "@json($housingStatsUrl)" in view
    assert 'have no location and are not on the map' in view, 'a project the map cannot draw is still counted, and said so'


# ── DOB permits on Housing & Development (owner, 2026-11-20): ONE owner, the dots and the totals the same jobs ──

def _dobpermits():
    import importlib.util
    spec = importlib.util.spec_from_file_location('dobpermits_t', ROOT / 'api' / 'modules' / 'dobpermits.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _permit_copy(tmp_path, rows):
    import duckdb
    path = str(tmp_path / 'dobjobs.parquet')
    con = duckdb.connect()
    cols = ['job_filing_number', 'job_type', 'first_permit_date', 'existing_dwelling_units', 'proposed_dwelling_units', 'latitude', 'longitude']
    con.execute(f"CREATE TABLE t ({', '.join(c + ' VARCHAR' for c in cols)})")
    con.executemany(f"INSERT INTO t VALUES ({', '.join('?' for _ in cols)})", rows)
    con.execute(f"COPY t TO '{path}' (FORMAT parquet)")
    return con, path


def test_the_permit_window_is_the_datas_own_twelve_months_and_a_job_counts_once_however_many_filings(tmp_path):
    import datetime
    dp = _dobpermits()
    con, path = _permit_copy(tmp_path, [
        ('A01-I1', 'New Building', '2026-11-18T00:00:00.000', None, '40', '40.7', '-73.9'),
        ('A01-S1', 'New Building', '2026-11-18T00:00:00.000', None, '40', '40.7', '-73.9'),   # a later filing: same job
        ('A01-S2', 'New Building', None, None, '40', '40.7', '-73.9'),                        # not yet permitted
        ('B01-I1', 'Alteration', '2025-11-18T00:00:00.000', '2', '3', '40.7', '-73.9'),       # exactly a year: out
        ('B01-S1', 'Alteration', '2026-06-01T00:00:00.000', '2', '3', '40.7', '-73.9'),       # its job's FIRST permit is out
        ('C01-I1', 'Full Demolition', '2026-03-01T00:00:00.000', '6', None, '40.7', '-73.9'),  # demolished: 6 removed
        ('D01-I1', 'Alteration', '2026-05-01T00:00:00.000', '3', None, '40.7', '-73.9'),       # blank after: no change
        ('E01-I1', 'Sign', '2026-05-01T00:00:00.000', None, None, '40.7', '-73.9'),            # not one of the kinds
        ('F01-I1', 'Alteration', '2031-01-01T00:00:00.000', None, None, '40.7', '-73.9'),      # a typo in the future
        ('G01-S3', 'Alteration CO', '2026-07-01T00:00:00.000', '0', '9', '40.7', '-73.9'),     # no initial filing copied
    ])
    since, to = dp.window(con, path, today=datetime.date(2026, 11, 20))
    assert (since, to) == ('2025-11-18', '2026-11-18'), 'the newest first permit (never a future typo), a year back'
    rows = con.execute(f"SELECT job, kind, net, first_day FROM ({dp.jobs_sql()}) ORDER BY 1", [path, since, to]).fetchall()
    assert rows == [('A01', 'nb', 40.0, '2026-11-18'), ('C01', 'dm', -6.0, '2026-03-01'), ('D01', 'alt', 0.0, '2026-05-01'),
                    ('E01', None, 0.0, '2026-05-01'), ('G01', 'alt', 9.0, '2026-07-01')]
    assert dp.SUMMED == ('nb', 'dm'), "an alteration's homes are as filed: never summed (2 Times Square 0 -> 7,501)"


def test_the_permit_dots_and_totals_read_one_owner_and_the_page_says_the_period():
    import re
    dp = _dobpermits()
    php = _read('app', 'app', 'Http', 'Controllers', 'MapPage.php')
    kinds = dict(re.findall(r"'(\w+)' => '([^']+)'", php.split('PERMIT_KINDS = [')[1].split('];')[0]))
    assert kinds == {k: v[0] for k, v in dp.KINDS.items()}, 'the page names the kinds as modules/dobpermits does'
    assert "PERMIT_SUMMED = ['nb', 'dm'];" in php and dp.SUMMED == ('nb', 'dm')
    build = _read('api', 'build_map_tiles.py').split('def _dobjobs_layer(')[1].split('\nasync def ')[0]
    router = _read('api', 'routers', 'mapdata.py').split('def _permits_stats(')[1].split('# ──')[0]
    for body in (build, router):
        assert 'dp.window(con, path)' in body and 'dp.jobs_sql()' in body, 'the same rows and the same twelve months'
    assert 'to_duckdb_thread(_permits_stats' in router and '_unavailable(' in router
    assert "summed} AND net > 0" in router and "summed} AND net < 0" in router, "an alteration's homes are never summed"
    assert _maptiles().OVERLAYS['permits']['layers']['permits'].get('dobjobs'), 'the tiles come from the copy, never Open Data again'
    view = _read('app', 'resources', 'views', 'maps', 'housing-development.blade.php')
    assert "@json($permitStatsUrl)" in view and "first permitted after ' + DBDate.date(d.since) + ', up to ' + DBDate.date(d.to)" in view, 'the period is stated'
    assert 'have no location and are not on the map' in view.split('function permitFilter()')[1]


# ── Landlord portfolios, a view of Buildings & Lots (owner, 2026-11-19) ───────────────────────────────────────────

def test_a_landlord_portfolio_is_nycdbs_and_a_name_is_only_the_way_in():
    router = _read('api', 'routers', 'mapdata.py')
    find = router.split('def _owners_find(')[1].split('@router.get')[0]
    assert 'ownername ILIKE ?' in find and 'GROUP BY ownername' in find, 'names as the tax records spell them, bound'
    lots = router.split('def _owner_lots(')[1].split('@router.get')[0]
    assert 'WHERE ownername = ?' in lots and 'LIMIT ?' in lots, 'an exact name, capped and said so'
    for ep in ('async def owners_find(', 'async def owner_lots('):
        body = router.split(ep)[1].split('@router.get')[0]
        assert 'to_duckdb_thread(' in body and '_unavailable(' in body, ep
    view = _read('app', 'resources', 'views', 'maps', 'buildings-lots.blade.php')
    assert "fetch(PF.owner + encodeURIComponent(bbl))" in view, "the portfolio is the owner page's own payload"
    assert "if (name) return showNameGroup(name, true);" in view, 'no registered portfolio: the name group, said so'
    assert 'A name is not an owner' in view, 'a name group is never presented as one landlord'
    assert "providers: [byOwner]" in view


def test_the_boundaries_menu_sits_in_the_left_card_and_the_right_side_is_the_panels():
    """Owner, 2026-11-19: "the boundaries control should be on the left side; it gives the right side more space"."""
    comp = _read('app', 'resources', 'views', 'components', 'db', 'map-shell.blade.php')
    side = comp.split('id="{{ $id }}Side"')[1].split('</aside>')[0]
    assert 'data-mapshell-bounds' in side and side.index('db-mapshell-search') < side.index('data-mapshell-bounds'), \
        'in the left card, under the search'
    css = _read('app', 'public', 'css', 'databook-components.css')
    assert '.db-mapshell:has(.db-mapshell-bounds) .db-mapshell-panel' not in css, 'the info panel is not pushed down any more'
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    assert "bounds.addEventListener('toggle', placeBounds)" in js, 'the list is placed beside the card when it opens'


# ── A profile in full, beside the map (owner, 2026-11-19: "the user never leaves the map") ─────────────────────────

def test_a_profile_link_in_a_panel_opens_the_profile_embedded_beside_the_map():
    layout = _read('app', 'resources', 'views', 'layout.blade.php')
    assert "@php($embedded = request()->query('embed') === 'map')" in layout and '<body class="db-embedded">' in layout
    embed_body = layout.split('<body class="db-embedded">')[1].split('</body>')[0]
    for chrome in ("@yield('menubar')", 'sub.report-problem', 'disclaimer-bar', 'db-footer', 'x-db.site-shell'):
        assert chrome not in embed_body, chrome
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    assert "var PROFILE = /^\\/(building|owner|p|d|s)\\//" in js
    assert "url.searchParams.set('embed', 'map')" in js and "e.metaKey || e.ctrlKey" in js, 'a modifier keeps the new tab'
    assert "if (expanded) { collapse(); return; }" in js, 'Escape collapses before it closes'
    assert "e.origin !== location.origin" in js, "only the site's own pages may name the panel"
    emb = _read('app', 'public', 'js', 'db-embed.js')
    assert 'PROFILE.test(url.pathname)' in emb and 'window.top.location.href' in emb, 'profiles stay inside, the rest leave'
    assert 'innerHTML' not in js.split('function expand(')[1].split('function collapse(')[0]


def test_every_ready_profile_marks_its_own_map_for_the_embedded_view():
    for view, mark in (('building.blade.php', 'data-embed-hide><div id="buildingMap"'),
                       ('owner.blade.php', 'data-embed-hide><div id="ownerMap"'),
                       ('district.blade.php', 'data-embed-hide><div id="districtMap"'),
                       ('capitalproject.blade.php', '<div class="col-md-5" data-embed-hide>')):
        assert mark in _read('app', 'resources', 'views', view), view
    css = _read('app', 'public', 'css', 'databook-components.css')
    assert '.db-embedded [data-embed-hide] { display: none !important; }' in css


def test_a_legacy_district_page_embedded_draws_no_citywide_map_names_itself_and_switches_sections():
    view = _read('app', 'resources', 'views', 'districts.blade.php')
    assert 'id="map_container" class="db-map-stage" data-embed-hide' in view, 'the citywide map is the map beside it'
    assert "var DB_EMBED = document.body.classList.contains('db-embedded');" in view
    assert "if (DB_EMBED) return;   // no map to start" in view, 'no citywide map is started inside a panel'
    assert "$.get(`/districtXHR/${type}/{{ $id }}/${sect}`" in view, 'a section tab loads its section without the map'
    ctrl = _read('app', 'app', 'Http', 'Controllers', 'Districts.php')
    assert "'subview' => self::titled(" in ctrl and 'DistrictName::name($type, $id)' in ctrl, \
        'the heading is named on the server (the map used to fill it), from the one owner of district names'
    assert "self::ntaName((string) $id)" in ctrl, 'a neighborhood by its own name, not its code'
    assert 'data-embed-hide' in _read('app', 'resources', 'views', 'sub', 'district-map-link.blade.php')


def test_a_school_page_embedded_draws_no_map_of_its_own_and_its_content_takes_the_row():
    assert '<div id="map_container" data-embed-hide' in _read('app', 'resources', 'views', 'sub', 'schoolprofile.blade.php')
    css = _read('app', 'public', 'css', 'databook-components.css')
    # Bootstrap 5 sizes a column by its width, and a school's row is inline-block, not flex: flex/max-width alone
    # left the school at 646 of 1,150px and a capital project at 7/12 (measured 2026-11-19)
    assert '.db-embedded .row > [data-embed-hide] ~ [class*="col-"] { flex: 0 0 100%; max-width: 100%; width: 100%; }' in css
    layout = _read('app', 'resources', 'views', 'layout.blade.php')
    assert "@include('sub.tab-dd-script')" in layout.split('<body class="db-embedded">')[1].split('</body>')[0], \
        "a school's dropdown sections need the menu script inside the panel too"


# ── Compact panels (owner, 2026-11-19: "no scroll on the map profile on standard desktop sizes") ─────────────────

def test_the_long_panels_use_the_compact_parts_and_cut_every_list():
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    for part in ('stats: function (items)', 'facts: function (rows)', 'chips: function (items)', 'list: function (items, max, more)'):
        assert part in js, part
    assert "window.DBMapShell = { mount: mount, ui: ui };" in js
    # measured 2026-11-19 at 1280x800: What's here 1,806px -> 612, City Council 1,168 -> 592, a lot 649 -> 426
    whats = _read('app', 'resources', 'views', 'map.blade.php')
    assert 'UI.chips(d.districts.map(' in whats and 'UI.list(n.capital.map(' in whats and '), 3, (n.capital.length - 3)' in whats
    council = _read('app', 'resources', 'views', 'maps', 'city-council.blade.php')
    assert "UI.stats([[tile('discretionary'" in council and "UI.list(t.map(function (o) { return [o.organization, money(o.amount)]; }), 3," in council
    lots = _read('app', 'resources', 'views', 'maps', 'buildings-lots.blade.php')
    assert 'var tiles = UI.stats(' in lots and 'var dl = UI.facts(' in lots
    cap = _read('app', 'resources', 'views', 'maps', 'capital-planning.blade.php')
    assert "UI.list(d.requests.map(" in cap and '}), 5, all));' in cap and '}), 4, first ?' in cap
    assert 'function projectItem' not in cap, 'the old one-project-per-card list is gone'


def _route_closures(web):
    """(uri, body) for every closure route in web.php: the text from Route::get( to the closure's closing '})'."""
    for m in re.finditer(r"Route::get\('([^']+)',\s*function\b", web):
        end = web.find('\n})', m.end())
        yield m.group(1), web[m.end():end]


def test_map_embed_redirects():
    """A map's expanded panel loads a profile with ?embed=map (db-map-shell.js expand()), which draws the page without
    the site's header and footer. A redirect that drops the query string loads the whole site inside the panel
    (owner, 2026-11-30: community districts and schools did). Every redirect on a profile address the panel opens
    passes the query on."""
    js = _read('app', 'public', 'js', 'db-map-shell.js')
    prefixes = re.search(r"PROFILE = /\^\\/\(([a-z|]+)\)\\//", js).group(1).split('|')
    assert set(prefixes) >= {'building', 'owner', 'p', 'd', 's'}, prefixes
    web = _read('app', 'routes', 'web.php')
    checked = 0
    for uri, body in _route_closures(web):
        if uri.split('/')[1] not in prefixes or 'redirect(' not in body:
            continue
        checked += 1
        assert 'request()->query()' in body, f'{uri} redirects without the query string, so ?embed=map is lost'
    assert checked >= 4, f'found only {checked} profile redirects: the scan no longer reads web.php'
