@extends('layout')

@section('head')
	{{-- Signed in only, as every map for now (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/public-safety (MapPage::publicSafety; owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 8), in the one map frame.
     The lead layer is the police precincts, shaded by NYPD complaints so far this year (/get/map/safety/precincts,
     from the district pages' own copies, so a precinct's figure is its page's). The heat maps are COUNTS IN SQUARES of
     about 170 m (maptiles.OVERLAYS["safety"], monthly): no complaint, arrest, shooting or crash is ever drawn on its
     own (owner's choice: no individual incidents). Complaints and arrests are NYPD's year-to-date files, emptied
     each January; shootings and crashes are the 12 months before the build. Every period is stated with its layer. --}}
<x-db.map-shell id="saf" title="Public Safety" icon="shield-check" :boundary-on="[]" :boundary-except="['pp']"
	purpose="NYPD complaints by police precinct, and where complaints, arrests, shootings and traffic crashes cluster, counted in small squares.">
	<x-slot:search>
		<form class="db-map-search" id="safSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="safAddr" type="text" placeholder="Address, precinct, district…" aria-label="Search the map: an address, a police precinct, a district" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="safSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	<x-db.map-layer title="Complaints by precinct" icon="shield" toggle="saf-pct" :on="true">
		<label class="d-block small db-my-muted" for="safMeasure">Shade the precincts by</label>
		<select id="safMeasure" class="form-select form-select-sm mt-1">
			@foreach ($measures as $mk => $mLabel)
				<option value="{{ $mk }}">{{ $mLabel }}</option>
			@endforeach
		</select>
		<div class="db-mapshell-key" id="safKey" aria-live="polite"></div>
		<div class="small db-my-muted mt-2">Highest</div>
		<ol class="db-ccm-rank" id="safRank"></ol>
		<p class="db-mapshell-note" id="safNote"></p>
	</x-db.map-layer>

	@foreach ($heat as $hk => [$hLabel, $hIcon, $hMeasures])
		@isset($overlays['safety'])
			<x-db.map-layer :title="$hLabel . ' (heat map)'" :icon="$hIcon" :toggle="'saf-h-' . $hk">
				@if (count($hMeasures) > 1)
					<label class="d-block small db-my-muted" for="safHm-{{ $hk }}">Count</label>
					<select id="safHm-{{ $hk }}" class="form-select form-select-sm mt-1" data-heat-measure="{{ $hk }}">
						@foreach ($hMeasures as $hmk => $hmLabel)
							<option value="{{ $hmk }}">{{ $hmLabel }}</option>
						@endforeach
					</select>
				@endif
				<p class="db-mapshell-note" data-heat-period="{{ $hk }}"></p>
			</x-db.map-layer>
		@else
			<x-db.map-layer :title="$hLabel . ' (heat map)'" :icon="$hIcon">
				<p class="db-mapshell-note">The heat maps are built with the monthly map tiles and are not in this month's build yet.</p>
			</x-db.map-layer>
		@endisset
	@endforeach

	<x-slot:about>
		<p><strong>Complaints by precinct</strong> are NYPD's
			<a href="https://data.cityofnewyork.us/d/5uac-w243" target="_blank" rel="noopener">Complaint Data Current (year to date)</a>:
			every felony, misdemeanor and violation reported to the NYPD this year, by the precinct where it happened, with
			<a href="https://data.cityofnewyork.us/d/bqiq-cu78" target="_blank" rel="noopener">hate crimes</a> for the same year.
			NYPD publishes them every quarter and empties the file each January, when the year just ended moves to its historic
			file; the period shown is the file's own. A precinct's figures here are the ones on its Databook page.</p>
		<p><strong>The heat maps</strong> count NYPD's year-to-date complaints and
			<a href="https://data.cityofnewyork.us/d/uip8-fykc" target="_blank" rel="noopener">arrests</a>, and the last 12 months of
			<a href="https://data.cityofnewyork.us/d/5ucz-vwe8" target="_blank" rel="noopener">shootings</a> and
			<a href="https://data.cityofnewyork.us/d/h9gi-nx95" target="_blank" rel="noopener">traffic crashes</a>, in squares of about
			170 metres. No single incident is drawn: zoomed in to street level, the heat becomes those squares, shaded by their count and, closer still, numbered. NYPD itself moves each location to the middle of its block, and publishes no
			location for some offences; a row with no location is not counted. They are rebuilt with the map's monthly tiles.</p>
		<p class="mb-0">A complaint is a report, not a finding that a crime happened; an arrest is not a conviction.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('safMap')) return;
	var shell = DBMapShell.mount('saf');
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary();
	var OVL = window.DB_OVERLAYS || {};
	var URLS = { precincts: @json($precinctsUrl), names: @json($namesUrl) };
	var MEASURES = @json($measures), HEAT = @json($heat), PP_NAME = @json($ppNames), PP_HREF = @json($ppHrefs);
	var BOUNDARY_PAGES = @json($boundaryPages);
	var css = getComputedStyle(document.documentElement);
	function token(n) { return css.getPropertyValue(n).trim(); }
	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}
	function num(v) { return v == null ? '—' : Number(v).toLocaleString(); }
	function day(s) { return DBDate.date(s) || ''; }
	// one hue, light to dark, from the design tokens (as the City Council map's)
	function hex(c) { var m = /^#?([0-9a-f]{6})$/i.exec(c.trim()); return m ? [0, 2, 4].map(function (i) { return parseInt(m[1].substr(i, 2), 16); }) : [200, 210, 225]; }
	function mix(a, b, t) { var x = hex(a), y = hex(b); return '#' + x.map(function (v, i) { return ('0' + Math.round(v + (y[i] - v) * t).toString(16)).slice(-2); }).join(''); }
	var RAMP = [0, 0.25, 0.5, 0.75, 1].map(function (t) { return mix(token('--db-navy-100'), token('--db-navy-900'), t); });
	// the heat: see-through, then amber, then red, from the tokens
	var WARN = token('--db-warning'), DANGER = token('--db-danger'), WHITE = THEME.white();
	function rgba(c, a) { var x = hex(c); return 'rgba(' + x.join(',') + ',' + a + ')'; }
	// the count at which a square reads hottest, per layer and measure (a square is about 170 m on a side)
	// at street level the heat becomes the squares themselves (owner, 2026-11-19): a square is about 170 m, so a
	// location reads as an area, never a pin. Each layer and measure's class breaks (counts in one square)
	var BREAKS = { complaints: { n: [5, 15, 40, 80], fel: [2, 5, 15, 30], mis: [3, 10, 25, 50], vio: [1, 4, 10, 20] },
		arrests: { n: [3, 8, 20, 40], fel: [1, 3, 8, 16], mis: [2, 5, 12, 25], vio: [1, 2, 4, 8] },
		shootings: { n: [1, 2, 3, 4] }, crashes: { n: [2, 5, 10, 20], injured: [1, 3, 6, 12], killed: [1, 2, 3, 4] } };
	var STREET = 13.5;   // the heat fades out and the squares in between here and a zoom and a half on
	var HOT = { complaints: { n: 60, fel: 20, mis: 35, vio: 12 }, arrests: { n: 30, fel: 12, mis: 15, vio: 4 },
		shootings: { n: 1 }, crashes: { n: 12, injured: 10, killed: 1 } };

	var map = new maplibregl.Map({
		container: 'safMap', style: DBBasemap.style(), center: [-73.94, 40.70], zoom: 10.2,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);

	// DATA_FAILED: the figures could not be loaded; DATA null and not failed: not arrived yet.
	// Neither is "no complaint in this precinct" (review 2026-11-20 M9).
	var DATA = null, DATA_FAILED = false, pp = null, openId = null;
	shell.onClose(function () { openId = null; if (map.getLayer('saf-focus')) map.setFilter('saf-focus', ['==', ['get', 'district_id'], '']); });

	// the precincts fade while a heat map is on, so the heat reads over them
	function fade() {
		if (!pp || !map.getLayer(pp.fill)) return;
		var heat = Array.prototype.some.call(document.querySelectorAll('[id^="saf-h-"]'), function (b) { return b.checked; });
		map.setPaintProperty(pp.fill, 'fill-opacity', heat ? 0.12 : 0.55);
	}
	function value(id, m) { var p = DATA && DATA.precincts[id]; return p ? p[m] : null; }
	function paint() {
		if (!DATA || !pp || !map.getLayer(pp.fill)) return;
		var m = document.getElementById('safMeasure').value, ids = Object.keys(DATA.precincts);
		var vals = ids.map(function (id) { return value(id, m); }).filter(function (v) { return v != null; }).sort(function (a, b) { return a - b; });
		// five classes by rank (quantiles), so a few busy precincts do not wash the rest into one colour
		var cuts = [0.2, 0.4, 0.6, 0.8].map(function (q) { return vals[Math.min(vals.length - 1, Math.floor(q * vals.length))]; });
		function cls(v) { var i = 0; while (i < cuts.length && v >= cuts[i]) i++; return i; }
		var expr = ['match', ['get', 'district_id']];
		ids.forEach(function (id) { var v = value(id, m); expr.push(id, v == null ? token('--db-gray-200') : RAMP[cls(v)]); });
		expr.push(token('--db-gray-200'));
		map.setPaintProperty(pp.fill, 'fill-color', expr);
		fade();
		var key = document.getElementById('safKey'), lo = vals[0];
		key.replaceChildren.apply(key, RAMP.map(function (c, i) {
			var row = el('div', null, { class: 'db-map-legend-row' }), sw = el('span', null, { class: 'db-map-legend-fill' });
			sw.style.background = c; sw.style.borderColor = c;
			var a = i === 0 ? lo : cuts[i - 1], b = i < cuts.length ? cuts[i] : vals[vals.length - 1];
			row.appendChild(sw); row.appendChild(document.createTextNode(num(a) + (i < cuts.length ? ' to under ' + num(b) : ' to ' + num(b))));
			return row;
		}));
		var top = ids.filter(function (id) { return value(id, m) != null; }).sort(function (a, b) { return value(b, m) - value(a, m); }).slice(0, 10);
		var rank = document.getElementById('safRank');
		rank.replaceChildren.apply(rank, top.map(function (id) {
			var li = el('li'), b = el('button', null, { type: 'button', class: 'db-ccm-rank-btn' });
			b.appendChild(el('span', PP_NAME[id] || 'Precinct ' + id));
			b.appendChild(el('span', num(value(id, m)), { class: 'db-ccm-rank-v' }));
			b.addEventListener('click', function () { openPrecinct(id, true); });
			li.appendChild(b); return li;
		}));
	}

	function section(title) { var s = el('div', null, { class: 'db-wh-section' }); s.appendChild(el('h3', title, { class: 'db-wh-h' })); return s; }
	function row(label, v) {
		var n = el('div', null, { class: 'db-wh-row' });
		n.appendChild(el('span', label, { class: 'db-wh-label' }));
		n.appendChild(el('span', v));
		return n;
	}
	var bboxes = null;
	function openPrecinct(id, fly) {
		var p = DATA && DATA.precincts[id];
		if (map.getLayer('saf-focus')) map.setFilter('saf-focus', ['==', ['get', 'district_id'], id]);
		if (fly && bboxes && bboxes[id]) { var b = bboxes[id]; map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, essential: true }); }
		var nodes = [el('h2', PP_NAME[id] || 'Precinct ' + id, { class: 'h5 mb-1' })];
		if (PP_HREF[id]) nodes.push(el('a', 'Open the precinct’s page: every complaint, arrest and shooting →', { href: PP_HREF[id], class: 'small d-block mb-2' }));
		openId = id;
		var s = section(DATA ? 'Complaints, ' + day(DATA.period.from) + ' to ' + day(DATA.period.to) : 'Complaints');
		if (!DATA) {
			s.appendChild(el('p', DATA_FAILED ? 'NYPD’s complaint figures could not be loaded.' : 'Loading NYPD’s complaint figures…', { class: 'small db-my-muted mb-0' }));
		} else if (p) {
			s.appendChild(row('All complaints', num(p.n)));
			s.appendChild(row('Felonies', num(p.fel)));
			s.appendChild(row('Misdemeanors', num(p.mis)));
			s.appendChild(row('Violations', num(p.vio)));
			s.appendChild(row('Hate crimes', num(p.hate)));
		} else {
			s.appendChild(el('p', 'NYPD’s file has no complaint in this precinct this year.', { class: 'small db-my-muted mb-0' }));
		}
		nodes.push(s);
		shell.open(nodes);
	}

	document.querySelectorAll('[data-swatch]').forEach(function (s) { s.style.borderColor = THEME.colour(s.dataset.swatch); s.style.backgroundColor = THEME.colour(s.dataset.swatch); });
	map.on('load', function () {
		// the Boundaries menu's district sets (the precincts are this map's own subject, drawn below)
		document.querySelectorAll('[data-boundary]').forEach(function (box) {
			var set = DBBasemap.boundary(map, box.dataset.boundary);
			if (!set) { box.closest('label').hidden = true; return; }
			if (box.checked) set.show(true);
			box.addEventListener('change', function () { set.show(box.checked); });
		});
		pp = DBBasemap.boundary(map, 'pp');
		if (pp) pp.show(true);
		var s = window.DB_BOUNDARIES && DB_BOUNDARIES.pp;
		if (s && s.tiles) {
			map.addLayer({ id: 'saf-focus', type: 'line', source: 'db-bnd-pp', 'source-layer': 'pp', filter: ['==', ['get', 'district_id'], ''],
				paint: { 'line-color': PRIMARY, 'line-width': THEME.focus.line } });
			fetch(location.origin + '/map-tiles/' + s.tiles.replace(/\.pmtiles$/, '.json')).then(function (r) { return r.ok ? r.json() : null; }).then(function (ix) { bboxes = ix; }).catch(function () {});
		}
		document.getElementById('saf-pct').addEventListener('change', function () {
			var on = this.checked;
			if (pp) pp.show(on);
			if (map.getLayer('saf-focus')) map.setLayoutProperty('saf-focus', 'visibility', on ? 'visible' : 'none');
		});
		var figures = fetch(URLS.precincts).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			DATA = d;
			var t = d.totals, notes = [num(t.n) + ' complaints from ' + day(d.period.from) + ' to ' + day(d.period.to) +
				' (NYPD’s year-to-date file, published quarterly): ' + num(t.fel) + ' felonies, ' + num(t.mis) + ' misdemeanors, ' +
				num(t.vio) + ' violations; ' + num(t.hate) + ' hate crimes.'];
			if (d.no_precinct) notes.push(num(d.no_precinct) + ' name no precinct and are not shaded.');
			document.getElementById('safNote').textContent = notes.join(' ');
			paint();
			if (openId) openPrecinct(openId, false);
		}).catch(function () {
			DATA_FAILED = true;
			document.getElementById('safNote').textContent = 'NYPD’s complaint figures could not be loaded. This is a problem with this page, not a statement about public safety.';
			if (openId) openPrecinct(openId, false);
		});
		document.getElementById('safMeasure').addEventListener('change', paint);

		// ── the heat maps: counts in squares, never an incident ──
		var heatOK = !!(OVL.safety && DBBasemap.tileSource(map, 'db-ovl-safety', OVL.safety));
		var built = OVL.safety ? (/-(\d{4})(\d{2})(\d{2})\d{4}\.pmtiles$/.exec(OVL.safety) || []) : [];
		var builtOn = built.length ? day(built[1] + '-' + built[2] + '-' + built[3]) : null;
		// ⚠ every heat map's period is the TILE BUILD's: the complaint squares were labelled with the daily copy's period,
		// which they are not counted from (review 2026-11-20 L15)
		var PERIOD = {
			complaints: 'NYPD’s year-to-date complaints' + (builtOn ? ', as published when the map was built (' + builtOn + ')' : '') + '. Squares of about 170 m; no single complaint is drawn.',
			arrests: 'NYPD’s year-to-date arrests' + (builtOn ? ', as published when the map was built (' + builtOn + ')' : '') + '. Squares of about 170 m; no single arrest is drawn.',
			shootings: 'Shootings in the 12 months before ' + (builtOn || 'the map was built') + '. Squares of about 170 m; no single shooting is drawn.',
			crashes: 'Crashes in the 12 months before ' + (builtOn || 'the map was built') + ', as the NYPD reports them. Squares of about 170 m; no single crash is drawn.'
		};
		Object.keys(PERIOD).forEach(function (k) { var n = document.querySelector('[data-heat-period="' + k + '"]'); if (n) n.textContent = PERIOD[k]; });
		var below = DBBasemap.beneathLabels(map);
		// the grid the build counts in (maptiles.GRID_LAT, GRID_LNG), and the squares' five shades: amber to deep red
		var GRID = [0.0015, 0.002], SQUARE_LAYERS = {};
		var SQ = [mix(WHITE, WARN, 0.35), mix(WHITE, WARN, 0.7), WARN, DANGER, token('--db-danger-fg')];
		Object.keys(HEAT).forEach(function (k) {
			var box = document.getElementById('saf-h-' + k);
			if (!box || !heatOK) return;
			var id = 'saf-heat-' + k, sel = document.querySelector('[data-heat-measure="' + k + '"]');
			function weight() {
				var m = sel ? sel.value : 'n';
				return ['interpolate', ['linear'], ['coalesce', ['get', m], 0], 0, 0, HOT[k][m] || 10, 1];
			}
			map.addLayer({ id: id, type: 'heatmap', source: 'db-ovl-safety', 'source-layer': k, layout: { visibility: 'none' },
				paint: { 'heatmap-weight': weight(),
					// gentle across the city (squares overlap there), stronger on a street
					'heatmap-intensity': ['interpolate', ['linear'], ['zoom'], 9, 0.45, 12, 0.9, 15, 1.6],
					'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 9, k === 'shootings' ? 8 : 5, 12, k === 'shootings' ? 18 : 14, 15, 40],
					'heatmap-opacity': ['interpolate', ['linear'], ['zoom'], STREET - 0.5, THEME.point.opacity, STREET + 1, 0],
					'heatmap-color': ['interpolate', ['linear'], ['heatmap-density'], 0, rgba(WHITE, 0), 0.15, rgba(WARN, 0.35),
						0.5, rgba(WARN, 0.8), 0.85, DANGER, 1, mix(DANGER, token('--db-navy-900'), 0.35)] } }, below);
			// the squares: built from the tiles in view (at street zoom they hold every square), shaded by the measure
			map.addSource(id + '-sq', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
			map.addSource(id + '-pt', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
			function steps() {
				var m = sel ? sel.value : 'n', b = BREAKS[k][m] || BREAKS[k].n;
				// one or more, then each break above the last (a break of 1 repeats the first: MapLibre refuses it)
				var e = ['step', ['coalesce', ['get', m], 0], 'rgba(0,0,0,0)', 1, SQ[0]], last = 1;
				b.forEach(function (v, i) { if (v > last) { e.push(v, SQ[i + 1]); last = v; } });
				return e;
			}
			map.addLayer({ id: id + '-sq', type: 'fill', source: id + '-sq', minzoom: STREET - 0.5, layout: { visibility: 'none' },
				paint: { 'fill-color': steps(), 'fill-outline-color': WHITE,
					'fill-opacity': ['interpolate', ['linear'], ['zoom'], STREET - 0.5, 0, STREET + 1, 0.4] } }, below);
			// the numbers, from street level: re-added when the measure changes (one definition, with its font)
			function numbers() {
				var m = sel ? sel.value : 'n';
				if (map.getLayer(id + '-n')) map.removeLayer(id + '-n');
				map.addLayer({ id: id + '-n', type: 'symbol', source: id + '-pt', minzoom: 15, layout: { visibility: box.checked ? 'visible' : 'none',
					'text-field': ['to-string', ['coalesce', ['get', m], 0]], 'text-font': DBBasemap.FONT, 'text-size': 11 },
					filter: ['>', ['coalesce', ['get', m], 0], 0], paint: THEME.label(token('--db-navy-900')) });
			}
			numbers();
			function squares() {
				if (!box.checked || map.getZoom() < STREET - 0.5) return;
				var seen = {}, polys = [], pts = [];
				map.querySourceFeatures('db-ovl-safety', { sourceLayer: k }).forEach(function (f) {
					var c = f.geometry.coordinates, key = c[0].toFixed(5) + ',' + c[1].toFixed(5);
					if (seen[key]) return; seen[key] = 1;
					var x = c[0], y = c[1], dx = GRID[1] / 2, dy = GRID[0] / 2;
					polys.push({ type: 'Feature', properties: f.properties, geometry: { type: 'Polygon', coordinates: [[[x - dx, y - dy], [x + dx, y - dy], [x + dx, y + dy], [x - dx, y + dy], [x - dx, y - dy]]] } });
					pts.push({ type: 'Feature', properties: f.properties, geometry: { type: 'Point', coordinates: c } });
				});
				map.getSource(id + '-sq').setData({ type: 'FeatureCollection', features: polys });
				map.getSource(id + '-pt').setData({ type: 'FeatureCollection', features: pts });
			}
			map.on('idle', squares);
			box.addEventListener('change', function () {
				[id, id + '-sq', id + '-n'].forEach(function (l) { map.setLayoutProperty(l, 'visibility', box.checked ? 'visible' : 'none'); });
				fade(); squares();
			});
			if (sel) sel.addEventListener('change', function () {
				map.setPaintProperty(id, 'heatmap-weight', weight());
				map.setPaintProperty(id + '-sq', 'fill-color', steps());
				numbers();
			});
			SQUARE_LAYERS[id + '-sq'] = k;
		});

		// ── a click: a square at street level (its counts), else the precinct there ──
		var SQ_LABEL = { n: 'In all', fel: 'Felonies', mis: 'Misdemeanors', vio: 'Violations', injured: 'People injured', killed: 'People killed' };
		map.on('click', function (e) {
			var on = Object.keys(SQUARE_LAYERS).filter(function (l) { return map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none'; });
			var sq = on.length && map.getZoom() >= STREET ? map.queryRenderedFeatures(e.point, { layers: on })[0] : null;
			if (sq) {
				var k = SQUARE_LAYERS[sq.layer.id], p = sq.properties, nodes = [el('h2', HEAT[k][0] + ' in this square', { class: 'h5 mb-1' }),
					el('div', (document.querySelector('[data-heat-period="' + k + '"]') || {}).textContent || 'A square about 170 m across.', { class: 'db-my-muted small mb-2' })];
				var s = section(HEAT[k][0]);
				Object.keys(SQ_LABEL).forEach(function (m) { if (p[m] != null && (m === 'n' || HEAT[k][2][m])) s.appendChild(row(SQ_LABEL[m], num(p[m]))); });
				nodes.push(s);
				shell.open(nodes);
				return;
			}
			if (!pp || !document.getElementById('saf-pct').checked) return;
			var f = map.queryRenderedFeatures(e.point, { layers: [pp.fill] })[0];
			var id = f && pp.districtId(f.properties);
			if (id) openPrecinct(id, false); else shell.close();
		});

		DBMapSearch.attach({
			map: map, input: document.getElementById('safAddr'), list: document.getElementById('safSuggest'),
			providers: [], namesUrl: URLS.names,
			onDistrict: function (code, id, name, bbox) {
				map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 40, essential: true });
				// the panel waits for the figures (an arrival from a precinct page opens before they load); a failure opens it without them
				if (code === 'pp') { figures.then(function () { openPrecinct(String(id), false); }); return; }
				var box = document.getElementById('saf-bnd-' + code);
				if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }
				var nodes = [el('h2', name, { class: 'h5 mb-1' })];
				if (BOUNDARY_PAGES.indexOf(code) > -1) nodes.push(el('a', 'Open its page', { href: '/d/' + code + '-' + encodeURIComponent(id) + '_' + slug(name), class: 'small' }));
				shell.open(nodes);
			}
		});
	});
})();
</script>
@endsection
