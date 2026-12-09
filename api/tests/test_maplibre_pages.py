"""Every interactive map on Databook draws with MapLibre GL on Databook's own basemap (2026-11-17).

Mapbox GL 2.4.1 drew /districts, /projects, /schools and the project, school and capital pages until
2026-11-17. That build is not open source, and every page load used a token from an outside Mapbox
account: if that account's owner revoked it or stopped paying, the maps on all those pages would go blank.
"""
import os
import re

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
APP = os.path.join(ROOT, 'app')


def _read(*p):
    with open(os.path.join(*p), encoding='utf-8') as fh:
        return fh.read()


def _front_end_files():
    for base in ('resources/views', 'public/js'):
        for d, _, names in os.walk(os.path.join(APP, base)):
            for n in names:
                if n.endswith(('.blade.php', '.js')) and not n.endswith('.min.js'):
                    yield os.path.join(d, n)


def test_no_page_loads_mapbox_or_carries_a_mapbox_token():
    bad = re.compile(r'mapboxgl\.|api\.mapbox\.com|mapbox://|pk\.eyJ1')
    offenders = [os.path.relpath(f, ROOT) for f in _front_end_files() if bad.search(_read(f))]
    assert not offenders, offenders


def test_the_map_pages_load_maplibre_through_the_one_partial():
    head = _read(APP, 'resources/views/sub/head.blade.php')
    block = head[head.index('@if ($map ?? null)'):head.index('@endif', head.index('@if ($map ?? null)'))]
    assert "@include('sub.maplibre')" in block


def test_the_partial_pins_the_same_versions_as_the_city_map():
    """/map (map.blade.php) and every other map draw with the same MapLibre, PMTiles and basemap code."""
    part = _read(APP, 'resources/views/sub/maplibre.blade.php')
    city = _read(APP, 'resources/views/map.blade.php')
    pins = re.compile(r'(maplibre-gl/[0-9.]+/|pmtiles@[0-9.]+/|@protomaps/basemaps@[0-9.]+/)')
    assert set(pins.findall(part)) == set(pins.findall(city)) and len(set(pins.findall(part))) == 3


def test_every_map_takes_its_style_from_the_one_basemap_helper():
    created = 0
    for f in _front_end_files():
        src = _read(f)
        for m in re.finditer(r'new maplibregl\.Map\(\{(.*?)\}\)', src, re.S):
            if 'map.blade.php' in f:
                continue   # /map builds its own style: the basemap plus buildings, lots and heat
            created += 1
            assert 'style: DBBasemap.style()' in m.group(1), os.path.relpath(f, ROOT)
    assert created >= 4   # script.js newMap() + mProject, orgproject, schoolSection


def test_no_layer_is_placed_under_a_mapbox_style_layer():
    """Mapbox's `settlement-label` does not exist in the Protomaps basemap, and MapLibre refuses a layer
    added before a missing id: the district layers on /districts would silently not draw."""
    src = _read(APP, 'public/js/script.js')
    assert 'settlement-label' not in src
    assert src.count('DBBasemap.beneathLabels(map)') == 4


def test_every_text_layer_names_a_font_the_basemap_serves():
    """The Protomaps assets carry Noto Sans only: a text layer with Mapbox's default font draws nothing."""
    for f in _front_end_files():
        if f.endswith('map.blade.php'):
            continue
        src = _read(f)
        for m in re.finditer(r"'text-field'", src):
            window = src[m.start():m.start() + 200]
            # db-basemap.js defines the constant DBBasemap.FONT exports, and names it FONT
            ok = "'text-font': FONT" if f.endswith('db-basemap.js') else "'text-font': DBBasemap.FONT"
            assert ok in window, os.path.relpath(f, ROOT)
    assert 'FONT: FONT' in _read(APP, 'public/js/db-basemap.js'), 'the constant pages read is the one it uses'


def test_the_app_reads_the_tile_set_from_the_folder_nginx_serves():
    compose = _read(ROOT, 'docker-compose.yml')
    app = compose[compose.index('\n  app:'):compose.index('\n  api:')]
    nginx = compose[compose.index('\n  nginx:'):compose.index('\n  mysql:')]
    mount = '${DATA_LAKE_PATH:-./data-lake}/map-tiles:/srv/map-tiles:ro'
    assert mount in app and mount in nginx
    assert "'/srv/map-tiles'" in _read(APP, 'app/Custom/MapTiles.php')


# The five small maps Leaflet drew on OpenStreetMap's own tile servers until 2026-11-17.
SMALL_MAPS = ['district.blade.php', 'district-index.blade.php', 'building.blade.php', 'owner.blade.php',
              'my/place.blade.php']


def test_no_page_loads_leaflet():
    bad = re.compile(r'leaflet|\bL\.(map|geoJSON|marker|tileLayer|circleMarker)\(|window\.L\b')
    offenders = [os.path.relpath(f, ROOT) for f in _front_end_files() if bad.search(_read(f))]
    assert not offenders, offenders


def test_the_small_maps_load_maplibre_through_the_one_partial_and_the_one_helper():
    for v in SMALL_MAPS:
        src = _read(APP, 'resources/views', v)
        assert "@include('sub.maplibre')" in src, v
        assert 'DBBasemap.small(' in src, v


def test_every_small_map_layer_is_named_apart_from_the_basemaps():
    """The Protomaps basemap has 71 layers of its own, `buildings` among them: the owner map's points layer
    of that name failed to add (found in the harness 2026-11-17). Page layers and sources start `db-`."""
    seen = 0
    for v in SMALL_MAPS:   # the building map draws a marker only
        src = _read(APP, 'resources/views', v)
        names = re.findall(r"(?:addSource\(|\bid: )\s*'([^']+)'", src)
        seen += len(names)
        assert all(n.startswith('db-') for n in names), (v, names)
    assert seen >= 8


def test_no_map_types_its_own_widths_opacities_or_colours():
    """One map style (2026-11-18): every map's paint reads DBMapTheme (js/db-basemap.js). Before it, the same
    boundary was 1, 1.2 or 1.4 px depending on the page, a district page drew in navy what /map draws in
    the district type's colour, and project shapes were a typed teal at full opacity.
    /map's own lot, building and heat layers are its alone (the land-use palette, the heat ramp) and exempt."""
    literal = re.compile(r"""['"](?:line|fill|circle|circle-stroke)-(?:width|opacity|radius)['"]\s*:\s*[0-9]"""
                         r"""|['"](?:line|fill|circle|circle-stroke|text|text-halo)-color['"]\s*:\s*['"](?:#|hsl|rgb)""")
    offenders = []
    for f in _front_end_files():
        if f.endswith(('map.blade.php', 'db-basemap.js')):
            continue
        for m in literal.finditer(_read(f)):
            offenders.append(f"{os.path.relpath(f, ROOT)}: {m.group(0)}")
    assert not offenders, offenders


def test_the_city_map_draws_boundaries_focus_and_points_from_the_theme():
    src = _read(APP, 'resources/views/map.blade.php')
    assert "asset('js/db-basemap.js')" in src
    for k in ('THEME.boundary.fill', 'THEME.boundary.line', 'THEME.focus.line', 'THEME.point.radius',
              'THEME.colour(code)'):
        assert k in src, k
    assert 'COLOURS' not in src


def test_a_district_draws_in_its_types_colour_on_every_map():
    for v in ('district.blade.php', 'district-index.blade.php'):
        assert 'DBMapTheme.colour(@json($type))' in _read(APP, 'resources/views', v), v
    place = _read(APP, 'resources/views/my/place.blade.php')
    assert "T.colour('cd')" in place and 'T.colour(o.type)' in place
    js = _read(APP, 'public/js/db-basemap.js')
    assert '(window.zones || {})[code]' in js   # script.js `zones`, the one owner of the type colours


def test_the_styleguide_documents_the_map_theme_by_reading_it():
    """The styleguide's Maps section (/sites/ops/styleguide#maps) shows every role's values and every district
    colour READ from DBMapTheme on the page, so it cannot drift from the maps. It types none of them."""
    src = _read(APP, 'resources/views/styleguide.blade.php')
    sec = src[src.index('<section id="maps"'):src.index('</section>', src.index('<section id="maps"'))]
    assert '<a href="#maps">Maps</a>' in src and "@include('sub.maplibre')" in src
    roles = set(re.findall(r'data-role="([a-z]+)"', sec))
    js = _read(APP, 'public/js/db-basemap.js')
    theme = js[js.index('var theme = {'):js.index('};', js.index('var theme = {'))]
    assert roles == {k for k in re.findall(r'^\t\t([a-z]+): \{|^\t\t(dash):', theme, re.M) for k in k if k} | {'dash'}
    assert 'MapPage::BOUNDARIES' in sec and 'T.colour(z.dataset.zone)' in src
    assert not re.search(r'#[0-9a-fA-F]{6}|\b\d+\.\d+\b', sec), 'a value typed into the Maps section'
