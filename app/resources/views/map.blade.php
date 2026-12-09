@extends('layout')

@section('head')
	{{-- Signed in only for now (owner, 2026-11-12): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
	<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/4.7.1/maplibre-gl.min.css" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps (App\Http\Controllers\MapPage::show): WHAT'S HERE, the default map (owner, 2026-11-19; docs/MAPS-DESIGN.md
     §6 row 1), in the one map frame (<x-db.map-shell>). Search anything or click anywhere: the panel says what is
     there (the building and its lot's owner, every district the point is in, what is near it) and links each to
     its Databook page. The districts and what is near come from the api's point lookup (/get/map/at: Databook's own
     boundary files, the capital projects' published points, City Planning's facilities); the building and lot
     from the tiles and the City's GeoSearch.
     ⚠ The buildings, lots and basemap are Databook's own PMTiles (api/modules/maptiles.py, monthly),
     found through /map-tiles/current.json. Without that file (CI, a fresh box) the page draws on
     OpenStreetMap's tiles and offers no building or lot layer: it never shows a layer it cannot fill.
     Boundaries are tiles too when the build has them (boundary-<code>-<stamp>.pmtiles, a file per set:
     only the sets switched on, and only what is on screen, load); otherwise each set's whole file loads when it is first switched on. --}}
<x-db.map-shell id="city" boundary-prefix="layer-" :boundary-on="$defaultOn" title="What's here" icon="geo-alt"
	purpose="Search anything, or click anywhere: the building and lot there, who owns it, every district it is in and what is near it, each with its Databook page.">
	<x-slot:search>
		<form class="db-map-search" id="cityMapSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="cityMapAddr" type="text" placeholder="Address, neighborhood, district, BIN…" aria-label="Search the map: an address, a neighborhood or district, a building number (BIN), a capital project ID" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="cityMapSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	<x-db.map-layer title="Buildings and lots" icon="building">
		<label class="db-map-control-row" for="layer-buildings" data-needs-tiles hidden>
			<input type="checkbox" id="layer-buildings" checked>
			<span>Buildings</span>
			<span class="db-map-legend-fill ms-auto" style="background:var(--db-gray-300); border-color:var(--db-gray-600);"></span>
		</label>
		<label class="db-map-control-row" for="layer-lots" data-needs-tiles hidden>
			<input type="checkbox" id="layer-lots">
			<span>Tax lots by land use</span>
			<span class="db-map-legend-fill ms-auto" style="background:{{ $landUse['01'][1] }}; border-color:var(--db-gray-600);"></span>
		</label>
		<div class="db-mapshell-key" id="cityMapLandUse" hidden>
			@foreach ($landUse as [$label, $colour])
				<div class="db-map-legend-row"><span class="db-map-legend-fill" style="background:{{ $colour }}; border-color:{{ $colour }};"></span>{{ $label }}</div>
			@endforeach
		</div>
		<p class="db-mapshell-note" id="cityMapZoomHint" hidden></p>
	</x-db.map-layer>

	<x-db.map-layer title="Capital projects" icon="bank" toggle="layer-capital">
		<div class="db-map-legend-row small"><span class="db-map-legend-dot" style="background:var(--db-primary);"></span>A capital project, where the City publishes a location</div>
		<p class="db-mapshell-note" id="cityMapNote" hidden></p>
	</x-db.map-layer>

	{{-- Per-lot activity, built monthly with the tiles (shown only when the build has them). --}}
	<x-db.map-layer title="Activity (heat maps)" icon="thermometer-half">
		@foreach ($heat as $hk => $hLabel)
			<label class="db-map-control-row" for="layer-{{ $hk }}" data-heat="{{ $hk }}" hidden>
				<input type="checkbox" id="layer-{{ $hk }}">
				<span>{{ $hLabel }}</span>
				<i class="bi bi-thermometer-half ms-auto" style="color:var(--db-danger);" aria-hidden="true"></i>
			</label>
		@endforeach
		<p class="db-mapshell-note" id="cityMapHeat" hidden></p>
	</x-db.map-layer>

	{{-- Databook's Facilities Database (routers/mapdata.py), not map.databook.nyc's static files. --}}
	<x-db.map-layer title="Police and fire" icon="shield">
		<label class="db-map-control-row" for="layer-police">
			<input type="checkbox" id="layer-police" data-station="police">
			<span>Police stations</span>
			<i class="bi bi-shield-fill ms-auto" style="color:var(--db-primary);" aria-hidden="true"></i>
		</label>
		<label class="db-map-control-row" for="layer-fire">
			<input type="checkbox" id="layer-fire" data-station="fire">
			<span>Firehouses</span>
			<i class="bi bi-fire ms-auto" style="color:var(--db-danger);" aria-hidden="true"></i>
		</label>
	</x-db.map-layer>

	<x-slot:about>
		<p>A click anywhere, or a search, lists what is at that point. The <strong>districts</strong> come from Databook's
			own boundary files, the same shapes the map draws and the district pages describe (City Planning and NYC Open
			Data). The <strong>building and lot</strong> come from the building footprints and the Digital Tax Map (DOF,
			PLUTO), and the nearest address from NYC Planning's GeoSearch.</p>
		<p><strong>What is near</strong>: capital projects within 250 metres of the point, at the location the City
			publishes for each (the Capital Commitment Plan), and City Planning's
			<a href="https://data.cityofnewyork.us/d/ji82-xba5" target="_blank" rel="noopener">Facilities Database</a>.</p>
		<p class="mb-0">The heat layers count HPD records per tax lot as of the monthly build; lots NYC Open Data does not
			place are left out. Every layer is rebuilt monthly.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/4.7.1/maplibre-gl.min.js"></script>
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
{{-- every district set's tiles and names, for the search's districts by number (sub.maplibre sets it on the other maps) --}}
<script>window.DB_BOUNDARIES = @json(\App\Custom\MapTiles::boundarySets());</script>
<script src="https://cdn.jsdelivr.net/npm/pmtiles@4.5.0/dist/pmtiles.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@protomaps/basemaps@5.7.2/dist/basemaps.js"></script>
{{-- The one map theme (DBMapTheme): /map builds its own style, but its colours and weights are every map's. --}}
<script src="{{ asset('js/db-basemap.js') }}?v={{ filemtime(public_path('js/db-basemap.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBMapTheme || !window.DBMapShell || !document.getElementById('cityMap')) return;
	var shell = DBMapShell.mount('city'); var UI = DBMapShell.ui;

	var BOUNDARIES = @json($boundaries);
	var LAND_USE = @json($landUse), HEAT = @json($heat);
	var CAPITAL_URL = @json($capitalUrl), STATIONS_URL = @json($stationsUrl);
	var AT_URL = @json($atUrl), NAMES_URL = @json($namesUrl), BUILDING_URL = @json($buildingUrl), PROJECT_URL = @json($projectUrl);
	var CAPITAL_PLANNING = @json(route('map.capital'));
	var TILES = location.origin + '/map-tiles/';
	var css = getComputedStyle(document.documentElement);
	var token = function (n) { return css.getPropertyValue(n).trim(); };
	// Every map's colours and weights (DBMapTheme, js/db-basemap.js): a district type keeps its colour everywhere.
	var THEME = window.DBMapTheme;
	// ?layers=cd,capital,lots switches those on; ?focus=cd:101 fits the map to that district and
	// outlines it (the "View on map" links). The position is MapLibre's own #zoom/lat/lng hash.
	var params = new URLSearchParams(location.search);
	var ASKED = (params.get('layers') || '').split(',').filter(Boolean);
	var FOCUS = (params.get('focus') || '').split(':');
	var PRIMARY = token('--db-primary'), WHITE = token('--db-white');
	var note = document.getElementById('cityMapNote');
	var landUseKey = document.getElementById('cityMapLandUse'), zoomHint = document.getElementById('cityMapZoomHint');
	// Buildings draw from z14 and lots from z15 (map-tiles/build.sh's -Z).
	var MIN_ZOOM = { buildings: 14, lots: 15 };

	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}
	function li(child) { var n = el('li'); n.appendChild(typeof child === 'string' ? el('span', child) : child); return n; }

	// ── the style: Databook's own tiles when they are built, else OpenStreetMap's raster tiles ──
	function ownStyle(t) {
		var style = {
			version: 8,
			glyphs: TILES + t.assets + '/fonts/{fontstack}/{range}.pbf',
			sprite: TILES + t.assets + '/sprites/v4/light',
			sources: {
				protomaps: { type: 'vector', url: 'pmtiles://' + TILES + t.basemap,
					attribution: '<a href="https://protomaps.com">Protomaps</a> &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' },
				buildings: { type: 'vector', url: 'pmtiles://' + TILES + t.buildings, attribution: 'NYC Open Data' },
				lots: { type: 'vector', url: 'pmtiles://' + TILES + t.lots, attribution: 'DOF Digital Tax Map, PLUTO' }
			},
			layers: basemaps.layers('protomaps', basemaps.namedFlavor('light'), { lang: 'en' })
		};
		if (t.heat) style.sources.heat = { type: 'vector', url: 'pmtiles://' + TILES + t.heat, attribution: 'NYC Open Data (HPD)' };
		return style;
	}
	function rasterStyle() {
		return { version: 8, sources: { base: { type: 'raster', tileSize: 256, maxzoom: 19,
			tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
			attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' } },
			layers: [{ id: 'base', type: 'raster', source: 'base', paint: { 'raster-saturation': -0.85, 'raster-opacity': 0.85 } }] };
	}

	fetch(TILES + 'current.json', { cache: 'no-cache' })
		.then(function (r) { return r.ok ? r.json() : null; })
		.catch(function () { return null; })
		.then(function (t) {
			var own = !!(t && t.basemap && t.buildings && t.lots && t.assets && window.pmtiles && window.basemaps);
			if (own) {
				var protocol = new pmtiles.Protocol();
				maplibregl.addProtocol('pmtiles', protocol.tile);
			}
			start(own ? t : null);
		});

	function start(tiles) {
		var map = new maplibregl.Map({
			container: 'cityMap', style: tiles ? ownStyle(tiles) : rasterStyle(),
			center: [-73.957, 40.727], zoom: 10.3, maxBounds: [[-74.6, 40.35], [-73.4, 41.1]],
			hash: true   // #zoom/lat/lng: a position can be shared, and "View on map" links open there
		});
		map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
		shell.attach(map);
		if (tiles) document.querySelectorAll('[data-needs-tiles]').forEach(function (n) { n.hidden = false; });
		var HEAT_ON = tiles && tiles.heat ? (tiles.heat_layers || []).filter(function (k) { return HEAT[k]; }) : [];
		HEAT_ON.forEach(function (k) { document.querySelector('[data-heat="' + k + '"]').hidden = false; });

		document.querySelectorAll('[data-swatch]').forEach(function (sw) {
			sw.style.borderColor = THEME.colour(sw.dataset.swatch);
			sw.style.backgroundColor = THEME.colour(sw.dataset.swatch);
		});

		// A set is TILED (its own boundary-<code>-<stamp>.pmtiles, map-tiles/build.sh) when the build has it:
		// the map then reads only the tiles on screen. Otherwise, as before, its whole file /data/{code}.geojson.
		var TILED = {};
		if (tiles && tiles.boundaries)
			Object.keys(tiles.boundaries).forEach(function (k) { if (BOUNDARIES[k]) TILED[k] = true; });
		// A shape's id (its page, ?focus=) and its name, by its set's definition (district_types.json). A tiled
		// shape carries both already (district_id, district_name: modules/districtgeo, as its page names it).
		function districtId(code, p) { return p.district_id != null ? String(p.district_id) : p[BOUNDARIES[code].id]; }
		var BOROUGH = { 'New York': 'Manhattan', 'Kings': 'Brooklyn', 'Richmond': 'Staten Island' };
		function shapeName(code, p) {
			if (p.district_name != null) return p.district_name;
			var q = Object.assign({}, p, { nameCol: String(p.nameCol || '').replace(/\?/g, ' ') });
			if (code === 'bb') q.borough = BOROUGH[q.nameCol] || q.nameCol;
			return BOUNDARIES[code].name.replace(/\{(\w+)\}/g, function (_, k) { return q[k] == null ? '' : q[k]; }).replace(' ()', '').trim();
		}
		function districtHref(code, p) {
			var id = districtId(code, p);
			return id ? '/d/' + code + '-' + encodeURIComponent(id) + '_' + slug(shapeName(code, p)) : null;
		}
		// The boundary fills that exist now (a tiled set gets its layers when first shown); MapLibre warns
		// about, and queries nothing for, a layer that is not in the style.
		function fills() { return Object.keys(BOUNDARIES).map(function (c) { return c + '-fill'; }).filter(function (id) { return map.getLayer(id); }); }
		// ── the panel: what was clicked (if anything), then WHAT'S HERE at that point ──
		function section(title, rows) {
			var box = el('div', null, { class: 'db-wh-section' });
			box.appendChild(el('h3', title, { class: 'db-wh-h' }));
			var ul = el('ul', null, { class: 'list-unstyled mb-0' });
			rows.forEach(function (r) { ul.appendChild(r); });
			box.appendChild(ul);
			return box;
		}
		function muted(t) { return el('span', t, { class: 'db-my-muted' }); }
		function row(label, child, wide) {
			var n = el('li', null, { class: 'db-wh-row' + (wide ? ' is-wide' : '') });
			if (!wide) n.appendChild(el('span', label, { class: 'db-wh-label' }));
			n.appendChild(typeof child === 'string' ? el('span', child) : child);
			return n;
		}
		var pin = null;
		shell.onClose(function () { if (pin) { pin.remove(); pin = null; } });
		function one(code) { return code === 'bb' ? 'Borough' : String((BOUNDARIES[code] || {}).label || code).replace(/s( \(.*\))?$/, '$1').replace(/ \(NTA\)$/, ''); }
		// lead: { title, rows } for a thing the click or the search named; bin, bbl: the building and lot, when known
		function whatsHere(ll, lead, bin, bbl) {
			ll = Array.isArray(ll) ? ll : [ll.lng, ll.lat];
			if (pin) pin.remove();
			pin = new maplibregl.Marker({ color: PRIMARY }).setLngLat(ll).addTo(map);
			var head = el('h2', lead && lead.title ? lead.title : 'This place', { class: 'h5 mb-1' });
			var where = el('div', ll[1].toFixed(5) + ', ' + ll[0].toFixed(5), { class: 'db-my-muted small mb-2' });
			// a building or lot named by its address leads with it; its BIN and BBL follow, small and grey (owner, 2026-11-30)
			var ids = lead && lead.ids ? el('div', lead.ids, { class: 'db-place-ids' }) : null;
			var place = el('div'), dists = el('div'), near = el('div');
			var nodes = ids ? [head, ids, where] : [head, where];
			if (lead && lead.rows && lead.rows.length) nodes.push(section(lead.kind || 'What you clicked', lead.rows));
			place.appendChild(muted('Finding the building and lot…'));
			dists.appendChild(muted('Finding the districts…'));
			var also = el('p', null, { class: 'small mt-2 mb-0' });
			also.appendChild(el('a', 'This place on the Capital Planning map →', { href: CAPITAL_PLANNING + '#16/' + ll[1].toFixed(5) + '/' + ll[0].toFixed(5) }));
			nodes.push(place, dists, near, also);
			shell.open(nodes);

			// the building and lot: what the click or the search named (bin, bbl), else the nearest address the City
			// knows if it is this place (within 30 metres). The address names the place either way. A building or
			// lot the click landed on already leads the panel with its links, so they are not repeated.
			var named = !!(bin || bbl), led = named && lead && lead.rows && lead.rows.length;
			DBAddress.reverse(ll[0], ll[1]).catch(function () { return null; }).then(function (m) {
				var here = m && m.label && m.metres != null && m.metres <= 30, rows = [];
				if (here && (!lead || !lead.title)) head.textContent = m.label;
				else if (m && m.label && m.metres != null && !named) rows.push(['Nearest', m.label + ' (' + m.metres + ' m)']);
				var b = named ? bin : here ? m.bin : null, l = named ? bbl : here ? m.bbl : null;
				if (!led) {
					// A BIN of the form B000000 is a placeholder for a lot without a building.
					// by its MAIN address (the building tiles', built monthly), else the one the search named; else "BIN n"
					if (/^[1-5](?!000000)\d{6}$/.test(b || '')) rows.push(['Building', UI.place(tileAddress(b) || (named && lead && lead.address) || null, b, l, '/building/' + b)]);
					if (/^\d{10}$/.test(l || '')) rows.push(['Lot', el('a', 'Who owns it', { href: '/owner/' + l })]);
				}
				// compact (owner, 2026-11-19: no scroll): two facts to a row
				place.replaceChildren.apply(place, rows.length ? [UI.h('Building and lot'), UI.facts(rows)] : led ? [el('span')] : [muted('No building or lot at this point.')]);
			});

			// every district the point is in, and what is near it (the api's point lookup)
			fetch(AT_URL + '?lng=' + ll[0] + '&lat=' + ll[1]).then(function (r) { return r.json(); }).then(function (d) {
				if (!d.available) { dists.replaceChildren(muted(d.reason || 'The districts could not be read.')); return; }
				// every district as a chip: each name says its kind ("Police Precinct 84"), or is prefixed with it
				dists.replaceChildren.apply(dists, d.districts.length ? [UI.h('In ' + d.districts.length + ' districts'), UI.chips(d.districts.map(function (x) {
					var page = BOUNDARIES[x.code] && BOUNDARIES[x.code].page;
					var name = x.name.toLowerCase().indexOf(one(x.code).toLowerCase()) > -1 ? x.name : one(x.code) + ': ' + x.name;
					return [name, page ? '/d/' + x.code + '-' + encodeURIComponent(x.id) + '_' + slug(x.name) : null];
				}))] : [muted('This point is in no district (water, or outside the city).')]);
				var n = d.near || {}, kids = [];
				// what is near: the three nearest of each, one line each; the rest are on the Capital Planning map
				if ((n.capital && n.capital.length) || (n.facilities && n.facilities.length)) kids.push(UI.h('Within ' + d.radius_m + ' m: capital projects, then facilities'));
				if (n.capital && n.capital.length) kids.push(UI.list(n.capital.map(function (c) {
					return [el('a', c.description || c.id, { href: '/p/' + encodeURIComponent(c.id) + '_' + encodeURIComponent(slug(c.description || c.id)) }), c.metres + ' m'];
				}), 3, (n.capital.length - 3) + ' more nearby, on the Capital Planning map'));
				if (n.facilities && n.facilities.length) kids.push(UI.list(n.facilities.map(function (f) {
					var name = f.facname || f.factype || 'Facility', ok = /^[1-5](?!000000)\d{6}$/.test(String(f.bin || ''));
					return [ok ? el('a', name, { href: '/building/' + f.bin }) : name, f.metres + ' m'];
				}), 2, (n.facilities.length - 2) + ' more facilities nearby'));
				if (d.incomplete) kids.push(el('p', 'Some layers could not be read just now, so this list may be missing things.', { class: 'small text-danger' }));
				near.replaceChildren.apply(near, kids);
			}).catch(function () {
				dists.replaceChildren(el('p', 'The districts could not be read. This is a problem with this page, not a statement about this place.', { class: 'small text-danger' }));
			});
		}
		// a building's main address from the building tiles (api/modules/mainaddress.py, joined in when they are built:
		// never looked up on a click), when its tile is loaded; null otherwise
		function tileAddress(bin) {
			if (!tiles || !map.getSource('buildings')) return null;
			var f = map.querySourceFeatures('buildings', { sourceLayer: 'buildings', filter: ['==', ['get', 'bin'], String(bin)] })[0];
			return f && f.properties.address || null;
		}
		function buildingRows(p) {
			var rows = [li(el('a', 'The building', { href: '/building/' + p.bin }))];
			if (p.base_bbl) rows.push(li(el('a', 'Who owns the lot', { href: '/owner/' + p.base_bbl })));
			var facts = [p.construction_year ? 'Built ' + p.construction_year : null,
				p.height_roof ? 'roof ' + Math.round(p.height_roof) + ' ft' : null].filter(Boolean).join(' · ');
			if (facts) rows.push(li(facts));
			return rows;
		}
		function lotRows(p) {
			var rows = [li(el('a', 'Who owns the lot', { href: '/owner/' + p.bbl }))];
			if (p.landuse && LAND_USE[p.landuse]) rows.push(li(LAND_USE[p.landuse][0]));
			return rows;
		}

		// ── the legend: land use when the lots show, a zoom hint below the tiles' first zoom ──
		function paintLegend() {
			var lotsOn = tiles && document.getElementById('layer-lots').checked;
			// The hint names only the layers that are on and not drawn yet at this zoom.
			var waiting = !tiles ? [] : [
				document.getElementById('layer-buildings').checked && map.getZoom() < MIN_ZOOM.buildings ? 'buildings' : null,
				lotsOn && map.getZoom() < MIN_ZOOM.lots ? 'lots' : null].filter(Boolean);
			zoomHint.textContent = waiting.length ? 'Zoom in to see ' + waiting.join(' and ') + '.' : '';
			landUseKey.hidden = !lotsOn;
			zoomHint.hidden = !waiting.length;
		}

		// ── boundaries: a set's layers exist from the start, empty and hidden, except a TILED set's, whose
		// source and layers are added the first time it is shown: MapLibre reads every vector source's
		// header when the source is added, so 16 sources up front cost 16 × 17 KB on every visit, for sets
		// nobody switched on (map review 2026-11-18: 268 KB of a 287 KB default view). ──
		function boundaryLayers(code, src, before) {
			var clr = THEME.colour(code);
			// A faint fill, so a click INSIDE a shape finds it (a line alone is only its edge).
			map.addLayer(Object.assign({ id: code + '-fill', type: 'fill', layout: { visibility: 'none' },
				paint: { 'fill-color': clr, 'fill-opacity': THEME.boundary.fill } }, src), before);
			map.addLayer(Object.assign({ id: code + '-line', type: 'line', layout: { visibility: 'none' },
				paint: { 'line-color': clr, 'line-width': THEME.boundary.line } }, src), before);
			// Each district's name, once, at a point inside it (the tiles' `labels` layer, map-tiles/build.sh),
			// in its set's colour: with two sets on, the names tell their lines apart, not colour alone.
			if (src['source-layer']) map.addLayer({ id: code + '-label', type: 'symbol', source: src.source,
				'source-layer': 'labels', minzoom: BOUNDARIES[code].labelZoom,
				layout: { visibility: 'none', 'text-field': ['get', 'district_name'], 'text-font': window.DBBasemap.FONT,
					'text-size': THEME.labelSize, 'text-max-width': THEME.labelWrap },
				paint: THEME.label(clr) }, before);
		}
		var loaded = {};
		function setBoundary(code, on) {
			if (on && !loaded[code] && TILED[code]) {
				map.addSource('boundary-' + code, { type: 'vector', url: 'pmtiles://' + TILES + tiles.boundaries[code] });
				// beneath the focus outline and the points, where the sets added up front sit
				boundaryLayers(code, { source: 'boundary-' + code, 'source-layer': code }, 'focus-line');
				loaded[code] = Promise.resolve(null);
			}
			if (on && !loaded[code]) {
				loaded[code] = fetch('/data/' + code + '.geojson').then(function (r) { return r.json(); })
					.then(function (fc) { map.getSource(code).setData(fc); return fc; });
			}
			if (!loaded[code]) return loaded[code];   // a tiled set never shown has no layers yet
			['-line', '-fill', '-label'].forEach(function (s) {
				if (map.getLayer(code + s)) map.setLayoutProperty(code + s, 'visibility', on ? 'visible' : 'none');
			});
			return loaded[code];
		}
		// ?focus=type:id: switch the boundary on, outline that one shape and fit the map to it.
		function focusOn(code, id) {
			var box = document.getElementById('layer-' + code);
			if (!BOUNDARIES[code] || !box) return;
			box.checked = true;
			if (TILED[code]) {
				// the outline is the tiled shape itself; the fit comes from the build's index of bounding boxes
				setBoundary(code, true);
				map.addLayer({ id: 'focus-tiled', type: 'line', source: 'boundary-' + code, 'source-layer': code,
					filter: ['==', ['get', 'district_id'], id], paint: { 'line-color': PRIMARY, 'line-width': THEME.focus.line } });
				// the set's index ({id: [w, s, e, n]}) sits beside its tiles: boundary-<code>-<stamp>.json
				fetch(TILES + tiles.boundaries[code].replace(/\.pmtiles$/, '.json')).then(function (r) { return r.ok ? r.json() : {}; }).then(function (ix) {
					var b = ix[id];
					if (b) map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, maxZoom: 16, duration: 0 });
				}).catch(function () {});
				return;
			}
			setBoundary(code, true).then(function (fc) {
				var f = (fc.features || []).find(function (x) { return String(districtId(code, x.properties)) === id; });
				if (!f) return;
				map.getSource('focus').setData({ type: 'FeatureCollection', features: [f] });
				var b = new maplibregl.LngLatBounds();
				(function walk(c) { if (typeof c[0] === 'number') b.extend(c); else c.forEach(walk); })(f.geometry.coordinates);
				map.fitBounds(b, { padding: 40, maxZoom: 16, duration: 0 });
			});
		}

		map.on('load', function () {
			// Buildings and lots sit under the basemap's labels, so street names stay readable.
			var labels = (map.getStyle().layers.find(function (l) { return l.type === 'symbol'; }) || {}).id;
			if (tiles) {
				var landUse = ['match', ['get', 'landuse']];
				Object.keys(LAND_USE).forEach(function (k) { landUse.push(k, LAND_USE[k][1]); });
				landUse.push(token('--db-gray-200'));
				map.addLayer({ id: 'lots-fill', type: 'fill', source: 'lots', 'source-layer': 'lots', minzoom: MIN_ZOOM.lots,
					layout: { visibility: 'none' }, paint: { 'fill-color': landUse, 'fill-opacity': 0.6 } }, labels);
				map.addLayer({ id: 'lots-line', type: 'line', source: 'lots', 'source-layer': 'lots', minzoom: MIN_ZOOM.lots,
					layout: { visibility: 'none' }, paint: { 'line-color': token('--db-gray-600'), 'line-width': 0.4 } }, labels);
				map.addLayer({ id: 'buildings-fill', type: 'fill', source: 'buildings', 'source-layer': 'buildings', minzoom: MIN_ZOOM.buildings,
					paint: { 'fill-color': token('--db-gray-300'), 'fill-opacity': 0.75, 'fill-outline-color': token('--db-gray-600') } }, labels);
				[['layer-buildings', ['buildings-fill']], ['layer-lots', ['lots-fill', 'lots-line']]].forEach(function (pair) {
					document.getElementById(pair[0]).addEventListener('change', function () {
						var on = this.checked;
						pair[1].forEach(function (id) { map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none'); });
						paintLegend();
					});
				});
				map.on('zoomend', paintLegend);
				paintLegend();
			}

			// ── heat: a count per tax lot, weighted by the count, as of the build ──
			var asOf = tiles && tiles.built_at ? DBDate.date(tiles.built_at) : '';
			HEAT_ON.forEach(function (k) {
				map.addLayer({ id: 'heat-' + k, type: 'heatmap', source: 'heat', 'source-layer': k, layout: { visibility: 'none' },
					paint: {
						// Tuned so the worst lots stand out, not every block (2.9M open violations in Nov 2026
						// on 158k lots; a linear weight on a few records made whole boroughs one colour).
						'heatmap-weight': ['interpolate', ['linear'], ['get', 'n'], 1, 0.01, 20, 0.12, 100, 0.45, 400, 1],
						'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 9, 0.25, 13, 0.7, 16, 1.4],
						'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 9, 3, 13, 9, 16, 22],
						'heatmap-opacity': 0.75,
						'heatmap-color': ['interpolate', ['linear'], ['heatmap-density'],
							0, 'rgba(255,255,178,0)', 0.2, 'rgba(254,217,118,0.7)', 0.45, 'rgba(254,178,76,0.8)',
							0.7, 'rgba(240,59,32,0.85)', 1, 'rgba(189,0,38,0.9)']
					} }, labels);
				document.getElementById('layer-' + k).addEventListener('change', function () {
					map.setLayoutProperty('heat-' + k, 'visibility', this.checked ? 'visible' : 'none');
					heatNote();
				});
			});
			function heatNote() {
				var on = HEAT_ON.filter(function (k) { return document.getElementById('layer-' + k).checked; });
				var line = document.getElementById('cityMapHeat');
				line.textContent = on.length ? on.map(function (k) { return HEAT[k]; }).join(' and ') + ', by tax lot' + (asOf ? ', as of ' + asOf : '') + '. Lots NYC Open Data does not place (no BBL) are left out.' : '';
				line.hidden = !on.length;
				paintLegend();
			}

			Object.keys(BOUNDARIES).forEach(function (code) {
				if (TILED[code]) return;   // added when first shown (setBoundary)
				map.addSource(code, { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
				boundaryLayers(code, { source: code });
			});
			map.addSource('focus', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
			map.addLayer({ id: 'focus-line', type: 'line', source: 'focus', paint: { 'line-color': PRIMARY, 'line-width': THEME.focus.line } });
			// ?layers= switches boundaries on before the defaults apply
			ASKED.forEach(function (k) { if (BOUNDARIES[k]) document.getElementById('layer-' + k).checked = true; });
			document.querySelectorAll('[data-boundary]').forEach(function (box) {
				if (box.checked) setBoundary(box.dataset.boundary, true);
				box.addEventListener('change', function () { setBoundary(box.dataset.boundary, box.checked); });
			});

			// ── capital projects: the spine's centroids, coverage stated (script.js owns the features and popup) ──
			map.addSource('capital', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
			map.addLayer({ id: 'capital', type: 'circle', source: 'capital', layout: { visibility: 'none' },
				paint: { 'circle-radius': THEME.point.radius, 'circle-color': ['coalesce', ['get', 'custom_color'], PRIMARY],
					'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke, 'circle-opacity': THEME.point.opacity } });
			var capitalLoaded = false;
			document.getElementById('layer-capital').addEventListener('change', function () {
				var on = this.checked;
				map.setLayoutProperty('capital', 'visibility', on ? 'visible' : 'none');
				note.hidden = !on;
				paintLegend();
				if (!on || capitalLoaded) return;
				capitalLoaded = true;
				note.textContent = 'Loading capital projects…';
				fetch(CAPITAL_URL).then(function (r) { if (!r.ok) throw r; return r.json(); }).then(function (fc) {
					map.getSource('capital').setData({ type: 'FeatureCollection', features: capSpineFeatures(fc) });
					note.textContent = (fc.coverage && fc.coverage.note) || '';
				}).catch(function () {
					capitalLoaded = false;
					note.textContent = 'Capital project locations could not be loaded. This is a problem with this page, not a statement about the capital programme.';
				});
			});

			// ── police stations and firehouses: Databook's Facilities Database (routers/mapdata.py) ──
			map.addSource('stations', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
			[['police', PRIMARY], ['fire', token('--db-danger')]].forEach(function (k) {
				map.addLayer({ id: 'station-' + k[0], type: 'circle', source: 'stations', filter: ['==', ['get', 'kind'], k[0]],
					layout: { visibility: 'none' }, paint: { 'circle-radius': THEME.point.radius,
						'circle-color': k[1], 'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke, 'circle-opacity': THEME.point.opacity } });
			});
			var stationsLoaded = null;
			document.querySelectorAll('[data-station]').forEach(function (box) {
				box.addEventListener('change', function () {
					map.setLayoutProperty('station-' + box.dataset.station, 'visibility', box.checked ? 'visible' : 'none');
					if (!box.checked || stationsLoaded) return;
					stationsLoaded = fetch(STATIONS_URL).then(function (r) { return r.json(); }).then(function (fc) {
						if (!fc.available) throw new Error('unavailable');
						map.getSource('stations').setData(fc);
					}).catch(function () {
						stationsLoaded = null;
						note.textContent = 'Police stations and firehouses could not be loaded right now.'; note.hidden = false; paintLegend();
					});
				});
			});
			function stationRows(p) {
				return [p.address ? li(UI.address(p.address + (p.borough ? ', ' + p.borough : ''))) : null,
					p.operator ? li(p.operator) : null].filter(Boolean);
			}

			// A click opens the most specific thing under it: a station, a project, a building, a lot, then districts.
			function clickable() {
				return ['station-police', 'station-fire', 'capital'].concat(tiles ? ['buildings-fill', 'lots-fill'] : [], fills())
					.filter(function (id) { return map.getLayer(id); });
			}
			// A click anywhere says what is there; what it landed on (a station, a project, a building, a lot) leads.
			function capitalRows(p) {
				var pid = (p.agency_key || '') + (p.fms_id || '');
				return [li(el('a', 'The project (' + pid + ')', { href: '/p/' + encodeURIComponent(pid) + '_' + encodeURIComponent(slug(p.description || pid)) })),
					p.agency ? li(p.agency) : null, li('Phase: ' + (p.phase || 'not published'))].filter(Boolean);
			}
			map.on('click', function (e) {
				var hit = map.queryRenderedFeatures(e.point, { layers: clickable() });
				var stn = hit.find(function (f) { return /^station-/.test(f.layer.id); });
				if (stn) { whatsHere(e.lngLat, { kind: stn.properties.kind === 'police' ? 'Police station' : 'Firehouse', title: stn.properties.name, rows: stationRows(stn.properties) }); return; }
				var top = hit.find(function (f) { return f.layer.id === 'capital'; })
					|| hit.find(function (f) { return f.layer.id === 'buildings-fill'; })
					|| hit.find(function (f) { return f.layer.id === 'lots-fill'; });
				if (top && top.layer.id === 'capital') {
					whatsHere(e.lngLat, { kind: 'Capital project', title: top.properties.description, rows: capitalRows(top.properties) });
					return;
				}
				if (top && top.layer.id === 'buildings-fill') {
					var bp = top.properties;
					whatsHere(e.lngLat, { kind: 'Building', title: UI.placeLabel(bp.address, bp.bin), ids: UI.placeIds(bp.bin, bp.base_bbl),
						rows: buildingRows(bp) }, bp.bin, bp.base_bbl);
					return;
				}
				if (top) {
					whatsHere(e.lngLat, { kind: 'Tax lot', title: UI.placeLabel(top.properties.address, null, top.properties.bbl),
						ids: UI.placeIds(null, top.properties.bbl), rows: lotRows(top.properties) }, null, top.properties.bbl);
					return;
				}
				whatsHere(e.lngLat);
			});
			map.on('mousemove', function (e) {
				map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: clickable() }).length ? 'pointer' : '';
			});

			// ?layers=capital,lots,police… switches the other layers on, as a click on each would.
			ASKED.forEach(function (k) {
				var box = document.getElementById('layer-' + k);
				// ⚠ the label's own `hidden` (a layer this month's tiles lack), never an ancestor's: every layer group starts closed
				if (box && !box.dataset.boundary && !box.checked && !box.closest('label').hidden) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }
			});
			if (FOCUS.length === 2 && FOCUS[1]) focusOn(FOCUS[0], FOCUS[1]);
		});

		// ── search (DBMapSearch, the one every map uses): addresses, coordinates and districts by number or name are
		//    built in; this map adds a building by its BIN and a capital project by its ID. A pick goes there and says
		//    what is there. ──
		function goTo(ll, lead, bin, bbl) {
			map.once('moveend', function () { whatsHere(ll, lead, bin, bbl); });
			map.flyTo({ center: ll, zoom: Math.max(map.getZoom(), 17), essential: true });
		}
		var buildingsByBin = {
			label: 'Buildings', icon: 'building',
			find: function (q) {
				var bin = q.trim();
				if (!/^[1-5]\d{6}$/.test(bin)) return [];
				return fetch(BUILDING_URL + bin).then(function (r) { return r.json(); }).then(function (d) {
					if (!d.found || d.lat == null) return [];
					// the building page's own payload: its title's address leads, BIN and BBL beneath
					var name = UI.placeLabel(d.address, bin, d.bbl), ids = UI.placeIds(bin, d.bbl);
					return [{ label: name, sub: ids, go: function () { goTo([d.lng, d.lat], { title: name, ids: ids, address: d.address }, bin, d.bbl); } }];
				}).catch(function () { return []; });
			}
		};
		var projectsById = {
			label: 'Capital projects', icon: 'bank',
			find: function (q) {
				var id = q.replace(/\s+/g, '').toUpperCase();
				if (!(id.length >= 6 && /^[0-9A-Z-]+$/.test(id) && /\d/.test(id) && /[A-Z]/.test(id))) return [];
				return fetch(PROJECT_URL + encodeURIComponent(id)).then(function (r) { return r.json(); }).then(function (d) {
					if (!d.found) return [];
					var h = d.header || {}, g = d.geometry && d.geometry.rows && d.geometry.rows[0], pid = (d.id && d.id.maprojid) || id;
					var href = '/p/' + encodeURIComponent(pid) + '_' + encodeURIComponent(slug(h.description || pid));
					if (!g || g.centroid_lng == null) return [{ label: h.description || pid, sub: pid + ' · the City publishes no location: open its page', go: function () { window.location.href = href; } }];
					return [{ label: h.description || pid, sub: pid + (h.agency_acro ? ' · ' + h.agency_acro : ''),
						go: function () { goTo([g.centroid_lng, g.centroid_lat], { kind: 'Capital project', title: h.description, rows: [li(el('a', 'The project (' + pid + ')', { href: href }))] }); } }];
				}).catch(function () { return []; });
			}
		};
		DBMapSearch.attach({
			map: map, input: document.getElementById('cityMapAddr'), list: document.getElementById('cityMapSuggest'),
			providers: [buildingsByBin, projectsById], namesUrl: NAMES_URL,
			// an address keeps ITS building and lot (the nearest one to its point can be the next door: 250 Broadway read 241's)
			onPoint: function (ll, label, m) { goTo(ll, label ? { title: label } : null, m && m.bin, m && m.bbl); },
			onDistrict: function (code, id, name, bbox) {
				var box = document.getElementById('layer-' + code);
				if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change')); }
				map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 40, maxZoom: 16, essential: true });
				var nodes = [el('h2', name, { class: 'h5 mb-1' }), el('div', one(code), { class: 'db-my-muted small mb-2' })];
				if (BOUNDARIES[code] && BOUNDARIES[code].page) nodes.push(el('a', 'Open its page', { href: '/d/' + code + '-' + encodeURIComponent(id) + '_' + slug(name) }));
				shell.open(nodes);
			}
		});
	}
})();
</script>
@endsection
