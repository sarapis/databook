@extends('layout')

@section('head')
	{{-- Signed in only, as every map for now (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/schools (MapPage::schools; owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 6), in the one map frame
     (<x-db.map-shell>). One point per building in the School Construction Authority's newest enrolment report,
     coloured by SCA's own utilisation figure, with every school in it (/get/map/schools, schoolfigures "The Schools
     map": its student total is the home page's). Charter schools outside SCA's report come from Databook's school
     register (api modules/schoolregister: DOE's newest Quality Reports, placed by the Facilities Database). The school zones are the monthly tiles
     (maptiles.OVERLAYS["admin"]); a click anywhere, or an address, names the zoned schools there. --}}
<x-db.map-shell id="sch" title="Schools" icon="mortarboard" :boundary-on="[$defaultBoundary, 'school_zones_es']"
	purpose="Every public school building: its schools, how many students it holds against its capacity, the zoned schools for any address, and the school construction under way.">
	<x-slot:search>
		<form class="db-map-search" id="schSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="schAddr" type="text" placeholder="School name or code, address, district…" aria-label="Search the map: a school by name or code, an address, a district" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="schSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	<x-db.map-layer title="School buildings" icon="mortarboard" toggle="sch-on" :on="true">
		<p class="small mb-1" aria-live="polite">Showing <strong id="schCount">…</strong> <span id="schOf"></span></p>
		<div class="small db-my-muted mt-1">How full (students against SCA's target capacity)</div>
		<div id="schBands"></div>
		<label class="d-block small db-my-muted mt-2" for="schLevel">Holds a school that is</label>
		<select id="schLevel" class="form-select form-select-sm mt-1">
			<option value="">Any level</option>
			@foreach ($schoolLevels as $lv => $lvLabel)
				<option value="{{ $lv }}">{{ $lvLabel }}</option>
			@endforeach
		</select>
		<p class="db-mapshell-note" id="schNote"></p>
		<p class="db-mapshell-note">Click anywhere, or search an address, to see the schools zoned for it. The zones themselves are in Boundaries.</p>
	</x-db.map-layer>

	<x-db.map-layer title="Charter schools in their own buildings" icon="bookmark" toggle="charter-on">
		<div class="db-map-legend-row small"><span class="db-map-legend-ring" data-ring-category="2" aria-hidden="true"></span>A charter school with a building of its own</div>
		<p class="db-mapshell-note" id="charterNote">A charter school that shares a DOE building is already in that building's list.</p>
	</x-db.map-layer>

	<x-db.map-layer title="School construction" icon="cone-striped" toggle="active-on">
		<div class="db-map-legend-row small"><span class="db-map-legend-ring" data-ring-accent aria-hidden="true"></span>Projects under construction now</div>
		<p class="db-mapshell-note">Every SCA project, planned and finished too, is on the <a href="{{ route('map.capital') }}">Capital Planning map</a>.</p>
	</x-db.map-layer>

	<x-slot:about>
		<p><strong>School buildings</strong> are the buildings in the School Construction Authority's
			<a href="https://data.cityofnewyork.us/browse?q=Enrollment+Capacity+And+Utilization+Reports" target="_blank" rel="noopener">Enrollment, Capacity and Utilization Report</a>,
			its newest edition, with every school in each. How full a building is, is SCA's own utilization figure: its students
			against its target capacity. A building SCA's files cannot place is listed in the note, never dropped.</p>
		<p><strong>Charter schools in their own buildings</strong> come from Databook's school register: every school in the
			Department of Education's newest <a href="https://data.cityofnewyork.us/d/dnpx-dfnc" target="_blank" rel="noopener">School Quality Reports</a>,
			at its address in City Planning's <a href="https://data.cityofnewyork.us/d/ji82-xba5" target="_blank" rel="noopener">Facilities Database</a>.</p>
		<p><strong>School zones</strong> are the Department of Education's zones for this school year, rebuilt with the map's monthly
			tiles. <strong>School construction</strong> is SCA's list of projects under construction now.</p>
		<p class="mb-0">Each school links to its Databook page.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('schMap')) return;
	var shell = DBMapShell.mount('sch');
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary(), WHITE = THEME.white();
	var OVL = window.DB_OVERLAYS || {};
	var URLS = { schools: @json($schoolsUrl), active: @json($activeUrl), names: @json($namesUrl), capital: @json(route('map.capital')) };
	var LEVELS = @json($schoolLevels), BOUNDARY_PAGES = @json($boundaryPages), WHATS_HERE = @json(route('map'));
	function token(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
	// how full: two steps of the one blue under capacity, amber and red over it, grey where SCA reports none
	// (the lighter blue is mixed from the navy tokens, as the Buildings & Lots ramp is: there is no navy-300)
	function mix(a, b, t) {
		var h = function (c) { var m = /^#?([0-9a-f]{6})$/i.exec(c); return m ? [0, 2, 4].map(function (i) { return parseInt(m[1].substr(i, 2), 16); }) : [150, 160, 180]; };
		var x = h(a), y = h(b);
		return '#' + x.map(function (v, k) { return ('0' + Math.round(v + (y[k] - v) * t).toString(16)).slice(-2); }).join('');
	}
	var BAND_COLOUR = { under80: mix(token('--db-navy-100'), token('--db-navy-900'), 0.4), '80to99': token('--db-navy-600'), '100to124': token('--db-warning'),
		'125up': token('--db-danger'), none: token('--db-gray-500') };
	var ZONE_LAYERS = ['es', 'ms', 'hs'];

	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}
	function facts(rows) {
		var dl = el('dl', null, { class: 'small mb-2' });
		rows.forEach(function (r) {
			if (r[1] == null || r[1] === '') return;
			dl.appendChild(el('dt', r[0], { class: 'db-my-muted fw-normal' }));
			var dd = el('dd', null, { class: 'mb-1' });
			if (r[2]) dd.appendChild(el('a', String(r[1]), { href: r[2] })); else dd.textContent = String(r[1]);
			dl.appendChild(dd);
		});
		return dl;
	}
	function n(v) { return v == null ? null : Number(v).toLocaleString(); }
	function schoolHref(code, name) { return /^[KMQRX]\d{3}$/.test(code || '') ? '/s/' + encodeURIComponent(code) + '-' + slug(name || code) : null; }
	function full(p) { return p.util == null ? null : p.util + '% (' + n(p.enroll) + ' students, room for ' + n(p.capacity) + ')'; }
	function whatsHere(ll) {
		return el('a', 'Everything at this place (What’s here) →', { href: WHATS_HERE + '#17/' + ll[1].toFixed(5) + '/' + ll[0].toFixed(5), class: 'small d-block mt-2' });
	}
	document.querySelectorAll('[data-ring-category]').forEach(function (d) { d.style.borderColor = THEME.category(+d.dataset.ringCategory); });
	document.querySelectorAll('[data-ring-accent]').forEach(function (d) { d.style.borderColor = THEME.projectKind('capacity'); });
	document.querySelectorAll('[data-swatch]').forEach(function (s) { s.style.borderColor = THEME.colour(s.dataset.swatch); s.style.backgroundColor = THEME.colour(s.dataset.swatch); });

	var map = new maplibregl.Map({
		container: 'schMap', style: DBBasemap.style(), center: [-73.94, 40.71], zoom: 10.6,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);
	var EMPTY = { type: 'FeatureCollection', features: [] }, DATA = null, byCode = {};
	shell.onClose(function () { if (map.getSource('sch-pick')) map.getSource('sch-pick').setData(EMPTY); });
	function select(ll) { map.getSource('sch-pick').setData({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: ll }, properties: {} }] }); }

	map.on('load', function () {
		var sets = {};
		document.querySelectorAll('[data-boundary]').forEach(function (box) {
			var code = box.dataset.boundary;
			sets[code] = DBBasemap.boundary(map, code);
			if (!sets[code]) { box.closest('label').hidden = true; shell.boundsLabel(); return; }
			if (box.checked) sets[code].show(true);
			box.addEventListener('change', function () { sets[code].show(box.checked); });
		});
		var below = DBBasemap.beneathLabels(map);

		// ── school zones: the Boundaries menu draws them (the shell); these copies are never seen, only asked, so a click or
		// an address can always name the zones at a point whether or not they are shown ──
		var zonesOn = !!(OVL.admin && DBBasemap.tileSource(map, 'db-ovl-admin', OVL.admin));
		if (zonesOn) ZONE_LAYERS.forEach(function (z) {
			map.addLayer({ id: 'zone-' + z + '-fill', type: 'fill', source: 'db-ovl-admin', 'source-layer': 'school_zones_' + z,
				paint: { 'fill-color': PRIMARY, 'fill-opacity': THEME.boundary.fill } }, below);
			map.setPaintProperty('zone-' + z + '-fill', 'fill-opacity', 0);
		});

		map.addSource('sch-charter', { type: 'geojson', data: EMPTY });
		map.addLayer({ id: 'sch-charter', type: 'circle', source: 'sch-charter', layout: { visibility: 'none' },
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': WHITE, 'circle-opacity': THEME.ring.fill,
				'circle-stroke-color': THEME.category(2), 'circle-stroke-width': THEME.ring.stroke } });
		map.addSource('sch-active', { type: 'geojson', data: EMPTY });
		map.addLayer({ id: 'sch-active', type: 'circle', source: 'sch-active', layout: { visibility: 'none' },
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': WHITE, 'circle-opacity': THEME.ring.fill,
				'circle-stroke-color': THEME.projectKind('capacity'), 'circle-stroke-width': THEME.ring.stroke } });
		map.addSource('sch-bldg', { type: 'geojson', data: EMPTY });
		var colour = ['match', ['get', 'band']];
		Object.keys(BAND_COLOUR).forEach(function (k) { colour.push(k, BAND_COLOUR[k]); });
		colour.push(BAND_COLOUR.none);
		// a building SCA reports no figure for is hollow: a grey dot read as one more step of the blue
		map.addLayer({ id: 'sch-bldg', type: 'circle', source: 'sch-bldg',
			paint: { 'circle-radius': THEME.point.radius, 'circle-color': ['match', ['get', 'band'], 'none', WHITE, colour],
				'circle-opacity': THEME.point.opacity, 'circle-stroke-width': THEME.point.stroke,
				'circle-stroke-color': ['match', ['get', 'band'], 'none', BAND_COLOUR.none, WHITE] } });
		map.addSource('sch-pick', { type: 'geojson', data: EMPTY });
		map.addLayer({ id: 'sch-pick', type: 'circle', source: 'sch-pick',
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': PRIMARY, 'circle-opacity': THEME.ring.fill, 'circle-stroke-color': PRIMARY, 'circle-stroke-width': THEME.focus.line } });

		// ── the buildings: coloured by how full, filtered by band and level; the counts are of exactly this filter ──
		var levelSel = document.getElementById('schLevel');
		function bandsOn() { return Array.prototype.map.call(document.querySelectorAll('[data-band]:checked'), function (b) { return b.dataset.band; }); }
		function apply() {
			if (!DATA) return;
			var on = bandsOn(), lv = levelSel.value;
			var f = ['all', ['in', ['get', 'band'], ['literal', on]]];
			if (lv) f.push(['in', lv, ['get', 'levels']]);
			map.setFilter('sch-bldg', f);
			var b = 0, s = 0;
			DATA.features.forEach(function (x) {
				var p = x.properties;
				if (on.indexOf(p.band) < 0 || (lv && p.levels.indexOf(lv) < 0)) return;
				b++; s += p.students;
			});
			document.getElementById('schCount').textContent = b.toLocaleString() + ' buildings';
			document.getElementById('schOf').textContent = 'with ' + s.toLocaleString() + ' students, of ' + DATA.counts.placed.toLocaleString() + ' on the map';
		}
		fetch(URLS.schools).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			DATA = d;
			// ⚠ the map's copy of a feature holds its arrays as JSON text, so the level filter is a substring test on
			// '["Elementary","K-8"]' (no level's name is part of another's); the page's own copy keeps the arrays
			d.features.forEach(function (f) {
				f.properties.schools.forEach(function (s) { byCode[s.code] = f; });
			});
			map.getSource('sch-bldg').setData({ type: 'FeatureCollection', features: d.features });
			map.getSource('sch-charter').setData(d.charter);
			var tally = {};
			d.features.forEach(function (f) { tally[f.properties.band] = (tally[f.properties.band] || 0) + 1; });
			var host = document.getElementById('schBands');
			Object.keys(d.bands).forEach(function (k) {
				if (k === 'none' && !tally[k]) return;
				var lab = el('label', null, { class: 'db-map-control-row', for: 'sch-b-' + k });
				var box = el('input', null, { type: 'checkbox', id: 'sch-b-' + k, 'data-band': k, 'data-mapshell-sub': '' });
				box.checked = true;
				box.addEventListener('change', apply);
				lab.appendChild(box);
				lab.appendChild(el('span', d.bands[k] + ' (' + (tally[k] || 0).toLocaleString() + ')'));
				var dot = el('span', null, { class: 'db-map-legend-dot ms-auto', 'aria-hidden': 'true' });
				if (k === 'none') { dot.style.background = WHITE; dot.style.border = '2px solid ' + BAND_COLOUR.none; } else dot.style.background = BAND_COLOUR[k];
				lab.appendChild(dot);
				host.appendChild(lab);
			});
			var notes = [];
			if (d.unplaced.length) notes.push(d.unplaced.length.toLocaleString() + ' buildings in SCA’s report (' + d.unplaced.reduce(function (a, u) { return a + u.students; }, 0).toLocaleString() + ' students) have no location in its files and are not on the map.');
			if (d.as_of) notes.push('SCA’s report as of ' + DBDate.date(d.as_of) + '.');
			document.getElementById('schNote').textContent = notes.join(' ');
			if (d.charter.school_year) document.getElementById('charterNote').textContent = d.charter.features.length.toLocaleString() + ' charter schools on DOE\'s ' + d.charter.school_year + ' Quality Reports. A charter school that shares a DOE building is already in that building’s list.';
			apply();
		}).catch(function () {
			document.getElementById('schCount').textContent = 'school buildings';
			document.getElementById('schNote').textContent = 'The school buildings could not be loaded. This is a problem with this page, not a statement about the City’s schools.';
		});
		levelSel.addEventListener('change', apply);
		document.getElementById('sch-on').addEventListener('change', function () { map.setLayoutProperty('sch-bldg', 'visibility', this.checked ? 'visible' : 'none'); });
		document.getElementById('charter-on').addEventListener('change', function () { map.setLayoutProperty('sch-charter', 'visibility', this.checked ? 'visible' : 'none'); });
		var activeLoaded = false;
		document.getElementById('active-on').addEventListener('change', function () {
			map.setLayoutProperty('sch-active', 'visibility', this.checked ? 'visible' : 'none');
			if (!this.checked || activeLoaded) return;
			activeLoaded = true;
			fetch(URLS.active).then(function (r) { return r.json(); }).then(function (d) {
				if (!d.available) throw new Error(d.reason);
				map.getSource('sch-active').setData(d);
			}).catch(function () { activeLoaded = false; });
		});

		// ── a click: a building, a charter school, a construction site, or the zoned schools at that point ──
		function schoolList(p) {
			var ul = el('ul', null, { class: 'list-unstyled small mb-2' });
			(typeof p.schools === 'string' ? JSON.parse(p.schools) : p.schools).forEach(function (s) {
				var li = el('li', null, { class: 'mb-2' }), href = schoolHref(s.code, s.name);
				li.appendChild(href ? el('a', s.name, { href: href, class: 'fw-semibold' }) : el('span', s.name, { class: 'fw-semibold' }));
				li.appendChild(el('div', [s.code, LEVELS[s.level] || s.level, s.managed === 'Charter' ? 'Charter' : null,
					s.enroll != null ? n(s.enroll) + ' students' : null, s.util != null ? s.util + '% full' : null].filter(Boolean).join(' · '), { class: 'db-my-muted' }));
				ul.appendChild(li);
			});
			return ul;
		}
		function showBuilding(p, ll) {
			select(ll);
			// one school: its own name (SCA writes a building's name in capitals, 'BROOKLYN TECH HS - K')
			var list = typeof p.schools === 'string' ? JSON.parse(p.schools) : p.schools;
			shell.open([el('h2', list.length === 1 ? list[0].name : p.name || p.bldg, { class: 'h5 mb-1' }),
				el('div', 'School building ' + p.bldg + (p.district ? ' · School District ' + p.district : ''), { class: 'db-my-muted small mb-2' }),
				facts([['Address', DBMapShell.ui.address(p.address)], ['How full', full(p)], ['Report as of', DATA && DATA.as_of]]),
				el('h3', 'Schools in this building', { class: 'h6 mt-2' }), schoolList(p),
				el('a', 'This building’s construction projects (Capital Planning) →', { href: URLS.capital + '#17/' + ll[1].toFixed(5) + '/' + ll[0].toFixed(5), class: 'small d-block' }),
				whatsHere(ll)]);
		}
		function showCharter(p, ll) {
			select(ll);
			var href = schoolHref(p.code, p.name);
			shell.open([el('h2', p.name, { class: 'h5 mb-1' }),
				el('div', 'Charter school · ' + (DATA && DATA.charter.school_year ? 'DOE\'s ' + DATA.charter.school_year + ' list' : 'DOE\'s list'), { class: 'db-my-muted small mb-2' }),
				facts([['Code', p.code, href], ['Level', LEVELS[p.level] || p.level], ['Grades', p.grades], ['Address', DBMapShell.ui.address(p.address)],
					['School District', p.district]]),
				whatsHere(ll)]);
		}
		function showActive(p, ll) {
			select(ll);
			var ul = el('ul', null, { class: 'small mb-2 ps-3' });
			(typeof p.projects === 'string' ? JSON.parse(p.projects) : p.projects).forEach(function (x) {
				ul.appendChild(el('li', x.description + (x.award != null ? ' · ' + DBChart.money(x.award) + ' awarded' : '')));
			});
			shell.open([el('h2', p.school || p.bldg || 'School construction', { class: 'h5 mb-1' }),
				el('div', p.count + ' project' + (p.count === 1 ? '' : 's') + ' under construction', { class: 'db-my-muted small mb-2' }), ul,
				el('a', 'Every project here (Capital Planning) →', { href: URLS.capital + '#17/' + ll[1].toFixed(5) + '/' + ll[0].toFixed(5), class: 'small d-block' })]);
		}
		var ZONE_NAMES = { es: 'Zoned elementary school', ms: 'Zoned middle school', hs: 'Zoned high school' };
		function zonedAt(ll, title) {
			var pt = map.project(ll), nodes = [el('h2', title || 'Zoned schools here', { class: 'h5 mb-2' })], found = 0;
			if (!zonesOn) { nodes.push(el('p', 'The school zones are not in this month’s map tiles.', { class: 'small db-my-muted' })); shell.open(nodes); return; }
			ZONE_LAYERS.forEach(function (z) {
				var f = map.queryRenderedFeatures(pt, { layers: ['zone-' + z + '-fill'] })[0];
				if (!f) return;
				found++;
				var dbn = String(f.properties.dbn || f.properties.name || ''), code = dbn.replace(/^\d+/, '');
				var name = z === 'hs' ? f.properties.name : null, b = byCode[code];
				var row = el('div', null, { class: 'mb-2 small' });
				row.appendChild(el('div', ZONE_NAMES[z], { class: 'db-my-muted' }));
				var school = b && b.properties.schools.find(function (s) { return s.code === code; });
				var label = (school && school.name) || name || dbn, href = schoolHref(code, label);
				row.appendChild(href ? el('a', label, { href: href, class: 'fw-semibold' }) : el('span', label, { class: 'fw-semibold' }));
				if (b && b.properties.util != null) row.appendChild(el('div', 'Its building: ' + full(b.properties), { class: 'db-my-muted' }));
				if (f.properties.remarks) row.appendChild(el('div', f.properties.remarks, { class: 'db-my-muted' }));
				nodes.push(row);
			});
			if (!found) nodes.push(el('p', 'No school zone covers this point. Many middle and high schools admit students from a whole district or the city instead.', { class: 'small db-my-muted' }));
			nodes.push(whatsHere(ll));
			shell.open(nodes);
		}
		function clickable() { return ['sch-bldg', 'sch-charter', 'sch-active'].filter(function (l) { return map.getLayoutProperty(l, 'visibility') !== 'none'; }); }
		map.on('click', function (e) {
			var hit = map.queryRenderedFeatures(e.point, { layers: clickable() });
			var f = hit.find(function (h) { return h.layer.id === 'sch-bldg'; }) || hit[0];
			if (f && f.layer.id === 'sch-bldg') { showBuilding(f.properties, f.geometry.coordinates); return; }
			if (f && f.layer.id === 'sch-charter') { showCharter(f.properties, f.geometry.coordinates); return; }
			if (f) { showActive(f.properties, f.geometry.coordinates); return; }
			select([e.lngLat.lng, e.lngLat.lat]);
			zonedAt([e.lngLat.lng, e.lngLat.lat]);
		});
		map.on('mousemove', function (e) {
			map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: clickable() }).length ? 'pointer' : '';
		});

		// ── search: schools by name or code (the loaded list), and the built-in addresses, districts and coordinates ──
		var bySchool = {
			label: 'Schools', icon: 'mortarboard', kind: 'school',   // ?select=school:<location code> (a school page's Open in Maps)
			find: function (q) {
				if (!DATA || q.length < 2) return [];
				var t = q.trim().toLowerCase(), out = [];
				function add(s, f, charter) {
					if (out.length >= 8) return;
					var ll = f.geometry.coordinates;
					out.push({ label: s.name, sub: [s.code, LEVELS[s.level] || s.level, charter ? 'Charter' : null].filter(Boolean).join(' · '),
						go: function () {
							// the panel first: opening it pans the map, which would cut a flight already under way short
							if (charter) showCharter(f.properties, ll); else showBuilding(f.properties, ll);
							map.flyTo({ center: ll, zoom: Math.max(map.getZoom(), 16), essential: true });
						} });
				}
				DATA.features.forEach(function (f) {
					f.properties.schools.forEach(function (s) {
						if ((s.code || '').toLowerCase() === t || (s.name || '').toLowerCase().indexOf(t) > -1) add(s, f, false);
					});
				});
				DATA.charter.features.forEach(function (f) {
					var s = f.properties;
					if ((s.code || '').toLowerCase() === t || (s.name || '').toLowerCase().indexOf(t) > -1) add(s, f, true);
				});
				return out;
			}
		};
		DBMapSearch.attach({
			map: map, input: document.getElementById('schAddr'), list: document.getElementById('schSuggest'),
			providers: [bySchool], namesUrl: URLS.names,
			onPoint: function (ll, label) {
				select(ll);
				map.flyTo({ center: ll, zoom: Math.max(map.getZoom(), 15), essential: true });
				// the zones are tiles: name them once the map has flown there and drawn that place (⚠ 'idle' fires only on
				// a change, so a place whose tiles are already drawn when the flight ends would never be named)
				var title = label ? 'Zoned schools for ' + label : null;
				map.once('moveend', function () {
					if (map.areTilesLoaded()) zonedAt(ll, title); else map.once('idle', function () { zonedAt(ll, title); });
				});
			},
			onDistrict: function (code, id, name, bbox) {
				var box = document.getElementById('sch-bnd-' + code);
				if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }   // the menu's label follows (bubbles)
				map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 40, essential: true });
				var nodes = [el('h2', name, { class: 'h5 mb-1' })];
				if (BOUNDARY_PAGES.indexOf(code) > -1) nodes.push(el('a', 'Open its page', { href: '/d/' + code + '-' + encodeURIComponent(id) + '_' + slug(name), class: 'small' }));
				shell.open(nodes);
			}
		});
	});
})();
</script>
@endsection
