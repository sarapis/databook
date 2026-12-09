@extends('layout')

@section('head')
	{{-- Signed in only, as every map for now (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/housing-development (MapPage::housingDevelopment; owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 6), in the
     one map frame (<x-db.map-shell>). Lead layer: City Planning's Housing Database (maptiles.OVERLAYS["housing"]),
     filtered by job type, status, net homes and completion year. HPD's affordable housing (OVERLAYS["affordable"]) a
     building at a time, sized by its counted homes, with its homes by income band. DOB permits (OVERLAYS["permits"],
     modules/dobpermits): DOB NOW jobs first permitted in the last twelve months, from Databook's copy, as the totals. Inclusionary housing areas and
     zoning are context. The tiles thin crowded areas below street level, so the count is of what is in view once
     the map shows every project (from zoom 14), never a guessed city-wide total. --}}
<x-db.map-shell id="hou" :boundary-on="[$defaultBoundary]" title="Housing & Development" icon="house"
	purpose="Where homes are being built, altered and demolished, and the City's affordable housing: how many homes each adds and for whom.">
	<x-slot:search>
		<form class="db-map-search" id="houSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="houAddr" type="text" placeholder="Address, neighborhood, district…" aria-label="Search the map: an address, a neighborhood or district" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="houSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	@isset($overlays['housing'])
	<x-db.map-layer title="Housing projects" icon="cone-striped" toggle="hou-on" :on="true">
			<p class="small mb-1" aria-live="polite" id="houCity"></p>
			<p class="small mb-1 db-my-muted" id="houCount"></p>
			<div class="small db-my-muted mt-1">Kind of job</div>
			@foreach ($housingTypes as $ht => $htLabel)
				<label class="db-map-control-row" for="hou-t-{{ $loop->index }}">
					<input type="checkbox" id="hou-t-{{ $loop->index }}" data-type="{{ $ht }}" data-mapshell-sub checked>
					<span>{{ $htLabel }}</span>
					<span class="db-map-legend-dot ms-auto" data-category="{{ [0, 5, 1][$loop->index] }}" aria-hidden="true"></span>
				</label>
			@endforeach
			<label class="d-block small db-my-muted mt-2" for="houStatus">Status</label>
			<select id="houStatus" class="form-select form-select-sm mt-1">
				<option value="">Any status</option>
				@foreach ($housingStatuses as $hs => $hsLabel)
					<option value="{{ $hs }}">{{ $hsLabel }}</option>
				@endforeach
			</select>
			<label class="d-block small db-my-muted mt-2" for="houUnits">Net homes</label>
			<select id="houUnits" class="form-select form-select-sm mt-1">
				<option value="">Any</option>
				<option value="10">Adds 10 or more</option>
				<option value="50">Adds 50 or more</option>
				<option value="100">Adds 100 or more</option>
				<option value="-1">Removes homes</option>
			</select>
			<label class="d-block small db-my-muted mt-2" for="houSince">Completed</label>
			<select id="houSince" class="form-select form-select-sm mt-1">
				<option value="">Any time, or not yet</option>
				<option value="2020">Since 2020</option>
				<option value="2015">Since 2015</option>
				<option value="2010">Since 2010</option>
			</select>
			<p class="db-mapshell-note">City Planning's Housing Database: every Department of Buildings job that adds or removes homes. Dots grow with the homes a job adds.</p>
	</x-db.map-layer>
	@else
	<x-db.map-layer title="Housing projects" icon="cone-striped">
			<p class="db-mapshell-note">Housing projects are built with the monthly map tiles and are not in this month's build yet.</p>
	</x-db.map-layer>
	@endisset

	@isset($overlays['permits'])
	<x-db.map-layer title="DOB permits" icon="clipboard-check" toggle="per-on">
			<div data-legend="permits" hidden>
				<p class="small mb-1" aria-live="polite" id="perCity"></p>
				<p class="small mb-1 db-my-muted" id="perCount"></p>
				<div class="small db-my-muted mt-1">Kind of job</div>
				@foreach ($permitKinds as $pk => $pkLabel)
					<label class="db-map-control-row" for="per-k-{{ $pk }}">
						<input type="checkbox" id="per-k-{{ $pk }}" data-permit-kind="{{ $pk }}" data-mapshell-sub checked>
						<span>{{ $pkLabel }}</span>
						<span class="db-map-legend-dot db-map-legend-dot-outlined ms-auto" data-category="{{ [0, 5, 1][$loop->index] }}" aria-hidden="true"></span>
					</label>
				@endforeach
				<label class="db-map-control-row mt-1" for="perHomes">
					<input type="checkbox" id="perHomes" data-mapshell-sub>
					<span>Only jobs whose filing changes the number of homes</span>
				</label>
				<p class="db-mapshell-note">DOB NOW jobs whose first permit was issued in the twelve months shown, one dot a job, outlined to tell
					them from the Housing Database's projects. New buildings and demolitions grow with the homes they add or remove; an alteration's
					homes are shown as filed and never added up, as DOB's forms often get them wrong (the Housing Database is the measure).
					DOB's older BIS system issues few permits now and is not included.</p>
			</div>
	</x-db.map-layer>
	@else
	<x-db.map-layer title="DOB permits" icon="clipboard-check">
			<p class="db-mapshell-note">DOB permits are built with the monthly map tiles and are not in this month's build yet.</p>
	</x-db.map-layer>
	@endisset

	@isset($overlays['affordable'])
	<x-db.map-layer title="Affordable housing (HPD)" icon="house-heart" toggle="aff-on">
			<div data-legend="affordable" hidden>
				<div class="db-map-legend-row small"><span class="db-map-legend-ring" data-ring-category="3" aria-hidden="true"></span>A building in HPD's affordable housing production</div>
				<label class="d-block small db-my-muted mt-1" for="affKind">Kind</label>
				<select id="affKind" class="form-select form-select-sm mt-1">
					<option value="">New construction and preservation</option>
					<option value="New Construction">New construction</option>
					<option value="Preservation">Preservation</option>
				</select>
				<label class="d-block small db-my-muted mt-2" for="affMin">Affordable homes in the building</label>
				<select id="affMin" class="form-select form-select-sm mt-1">
					<option value="">Any</option>
					<option value="25">25 or more</option>
					<option value="100">100 or more</option>
				</select>
				<p class="db-mapshell-note">HPD's buildings in its affordable housing production since 2014, each with its homes by income band. HPD publishes no location for some buildings (shelters, for example), and they are not on the map.</p>
			</div>
	</x-db.map-layer>
	@else
	<x-db.map-layer title="Affordable housing (HPD)" icon="house-heart">
			<p class="db-mapshell-note">HPD's affordable housing is built with the monthly map tiles and is not in this month's build yet.</p>
	</x-db.map-layer>
	@endisset

	<x-db.map-layer title="Context" icon="layers">
		@isset($overlays['planning'])
			@foreach (['mih' => 'Mandatory Inclusionary Housing areas', 'ih' => 'Inclusionary Housing designated areas'] as $pl => $plLabel)
				<label class="db-map-control-row" for="ovl-{{ $pl }}">
					<input type="checkbox" id="ovl-{{ $pl }}" data-overlay="planning" data-layers="{{ $pl }}">
					<span>{{ $plLabel }}</span>
					<span class="db-map-legend-dot ms-auto" data-category="{{ $loop->index + 3 }}" aria-hidden="true"></span>
				</label>
			@endforeach
		@endisset
		@isset($overlays['zoning'])
			<label class="db-map-control-row" for="ovl-zoning_districts">
				<input type="checkbox" id="ovl-zoning_districts" data-overlay="zoning" data-layers="zoning_districts">
				<span>Zoning districts</span>
			</label>
			<div class="db-mapshell-key" data-legend="zoning_districts" hidden>
				@foreach ($zoning as [$zLabel, $zColour])
					<div class="db-map-legend-row"><span class="db-map-legend-fill" style="background:{{ $zColour }}; border-color:{{ $zColour }};"></span>{{ $zLabel }}</div>
				@endforeach
			</div>
		@endisset
	</x-db.map-layer>


	<x-slot:about>
		<p><strong>Housing projects</strong> are City Planning's
			<a href="https://data.cityofnewyork.us/d/br6q-ssj3" target="_blank" rel="noopener">Housing Database</a>: every Department of
			Buildings job that adds or removes homes (new buildings, alterations, demolitions), with the net change in homes, its status
			and when it was permitted and completed.</p>
		<p><strong>DOB permits</strong> are the Department of Buildings'
			<a href="https://data.cityofnewyork.us/d/w9ak-ipjd" target="_blank" rel="noopener">DOB NOW job filings</a>: every job whose first
			permit was issued in the twelve months up to the newest first permit in Databook's monthly copy, with the homes before and after.
			The dots and the citywide totals are the same jobs. DOB's older BIS system issues few permits now and is not included.</p>
		<p><strong>Affordable housing</strong> is HPD's
			<a href="https://data.cityofnewyork.us/d/hg8x-zxpr" target="_blank" rel="noopener">Affordable Housing Production by Building</a>:
			the buildings in the City's affordable housing plans since 2014, new and preserved, with their homes by income band.</p>
		<p class="mb-0">Inclusionary housing areas are City Planning's; zoning is City Planning's map service (ZoLa's). All are rebuilt
			with the map's monthly tiles. Below street level the map thins crowded areas, so the count beside the filters is of what is
			in view once every project shows.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('houMap')) return;
	var shell = DBMapShell.mount('hou'); var UI = DBMapShell.ui;
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary(), WHITE = THEME.white();
	var OVL = window.DB_OVERLAYS || {}, ZONING = @json($zoning), BANDS = @json($affordableBands), STATUSES = @json($housingStatuses), SUMMED = @json($permitSummed);
	var BOUNDARY_PAGES = @json($boundaryPages), WHATS_HERE = @json(route('map')), NAMES = @json($namesUrl);
	// From zoom 14 the tiles hold every project: measured 2026-11-19 against Open Data's own count for the same box
	// (z14 7,111 vs 7,054; z15 2,095 vs 2,064; z16 505 vs 490: the rest is where each places a job). At z13.2 the
	// tiles held 6,287 of 15,513, so below 14 the page counts nothing rather than a thinned subset.
	var COUNT_ZOOM = 14;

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
			if (r[1].nodeType) dd.appendChild(r[1]);           // a building or lot: UI.place(), address over BIN · BBL
			else if (r[2]) dd.appendChild(el('a', String(r[1]), { href: r[2] })); else dd.textContent = String(r[1]);
			dl.appendChild(dd);
		});
		return dl;
	}
	function bin(v) { v = String(v || ''); return /^[1-5](?!000000)\d{6}$/.test(v) ? v : null; }
	// the building a job or project is in, by its MAIN address (the tiles' bldg_addr, built monthly; owner 2026-11-30),
	// its BIN and BBL beneath; null when the feature names no building
	function building(p) { var b = bin(p.bin); return b ? UI.place(p.bldg_addr, b, p.bldg_bbl || p.bbl, '/building/' + b) : null; }
	function whatsHere(ll) { return el('a', 'Everything at this place (What’s here) →', { href: WHATS_HERE + '#17/' + ll[1].toFixed(5) + '/' + ll[0].toFixed(5), class: 'small d-block mt-2' }); }
	document.querySelectorAll('[data-category]').forEach(function (d) { d.style.background = THEME.category(+d.dataset.category); });
	document.querySelectorAll('[data-ring-category]').forEach(function (d) { d.style.borderColor = THEME.category(+d.dataset.ringCategory); });
	document.querySelectorAll('[data-swatch]').forEach(function (s) { s.style.borderColor = THEME.colour(s.dataset.swatch); s.style.backgroundColor = THEME.colour(s.dataset.swatch); });

	var map = new maplibregl.Map({
		container: 'houMap', style: DBBasemap.style(), center: [-73.94, 40.70], zoom: 11,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);
	var FC0 = { type: 'FeatureCollection', features: [] };
	shell.onClose(function () { if (map.getSource('hou-pick')) map.getSource('hou-pick').setData(FC0); });
	function select(ll) { map.getSource('hou-pick').setData({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: ll }, properties: {} }] }); }

	map.on('load', function () {
		var sets = {};
		document.querySelectorAll('[data-boundary]').forEach(function (box) {
			var code = box.dataset.boundary;
			sets[code] = DBBasemap.boundary(map, code);
			if (!sets[code]) { box.closest('label').hidden = true; return; }
			if (box.checked) sets[code].show(true);
			box.addEventListener('change', function () { sets[code].show(box.checked); });
		});
		var below = DBBasemap.beneathLabels(map);
		map.addSource('hou-pick', { type: 'geojson', data: FC0 });

		// ── context: inclusionary housing areas and zoning, beneath everything ──
		document.querySelectorAll('[data-overlay]').forEach(function (box) {
			box.addEventListener('change', function () {
				var g = box.dataset.overlay, layer = box.dataset.layers, id = 'hou-' + layer;
				if (box.checked && !map.getLayer(id + '-fill')) {
					if (!DBBasemap.tileSource(map, 'db-ovl-' + g, OVL[g])) { box.checked = false; return; }
					var fill = layer === 'zoning_districts'
						? (function () { var m = ['match', ['slice', ['get', 'zone'], 0, 1]]; Object.keys(ZONING).forEach(function (k) { m.push(k.charAt(0), ZONING[k][1]); }); m.push(THEME.colour('ct')); return m; })()
						: THEME.category(layer === 'mih' ? 3 : 4);
					var at = { source: 'db-ovl-' + g, 'source-layer': layer };
					map.addLayer(Object.assign({ id: id + '-fill', type: 'fill', paint: { 'fill-color': fill, 'fill-opacity': THEME.feature.fill } }, at), below);
					map.addLayer(Object.assign({ id: id + '-line', type: 'line', paint: { 'line-color': fill, 'line-width': THEME.boundary.line } }, at), below);
				}
				['-fill', '-line'].forEach(function (s) { if (map.getLayer(id + s)) map.setLayoutProperty(id + s, 'visibility', box.checked ? 'visible' : 'none'); });
				var key = document.querySelector('[data-legend="' + layer + '"]');
				if (key) key.hidden = !box.checked;
			});
		});

		// ── HPD's affordable housing: a ring sized by its counted homes ──
		if (OVL.affordable && DBBasemap.tileSource(map, 'db-ovl-affordable', OVL.affordable)) {
			map.addLayer({ id: 'hou-aff', type: 'circle', source: 'db-ovl-affordable', 'source-layer': 'affordable', layout: { visibility: 'none' },
				paint: { 'circle-radius': ['interpolate', ['linear'], ['coalesce', ['get', 'counted'], 0], 0, 4, 100, 9, 500, 15],
					'circle-color': WHITE, 'circle-opacity': THEME.ring.fill, 'circle-stroke-color': THEME.category(3), 'circle-stroke-width': THEME.ring.stroke } });
			function affFilter() {
				var k = document.getElementById('affKind').value, m = +document.getElementById('affMin').value || 0, f = ['all'];
				if (k) f.push(['==', ['get', 'kind'], k]);
				if (m) f.push(['>=', ['coalesce', ['get', 'counted'], 0], m]);
				map.setFilter('hou-aff', f.length > 1 ? f : null);
			}
			document.getElementById('aff-on').addEventListener('change', function () {
				map.setLayoutProperty('hou-aff', 'visibility', this.checked ? 'visible' : 'none');
				document.querySelector('[data-legend="affordable"]').hidden = !this.checked;
			});
			document.querySelectorAll('#affKind, #affMin').forEach(function (b) { b.addEventListener('change', affFilter); });
		}

		// ── the Housing Database: the lead layer, coloured by job type, sized by the homes it adds ──
		var jobsOn = !!(OVL.housing && DBBasemap.tileSource(map, 'db-ovl-housing', OVL.housing));
		if (jobsOn) {
			var types = ['match', ['get', 'type']];
			document.querySelectorAll('[data-type]').forEach(function (b, i) { types.push(b.dataset.type, THEME.category([0, 5, 1][i])); });
			types.push(PRIMARY);
			map.addLayer({ id: 'hou-jobs', type: 'circle', source: 'db-ovl-housing', 'source-layer': 'housing',
				paint: { 'circle-radius': ['interpolate', ['linear'], ['abs', ['coalesce', ['get', 'units'], 0]], 0, 3, 50, 6, 300, 11],
					'circle-color': types, 'circle-opacity': THEME.point.opacity, 'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } });
			function filter() {
				var on = Array.prototype.map.call(document.querySelectorAll('[data-type]:checked'), function (b) { return b.dataset.type; });
				var st = document.getElementById('houStatus').value, u = document.getElementById('houUnits').value, since = +document.getElementById('houSince').value || 0;
				var f = ['all', ['in', ['get', 'type'], ['literal', on]]];
				if (st) f.push(['==', ['get', 'status'], st]);
				if (u === '-1') f.push(['<', ['coalesce', ['get', 'units'], 0], 0]);
				else if (u) f.push(['>=', ['coalesce', ['get', 'units'], 0], +u]);
				if (since) f.push(['>=', ['to-number', ['coalesce', ['get', 'complete_year'], 0], 0], since]);
				map.setFilter('hou-jobs', f);
				count();
				cityTotals(on, st, u, since);
			}
			// citywide, for exactly this filter, from Databook's copy of the Housing Database (/get/map/housing/stats)
			var cityEl = document.getElementById('houCity'), cityReq = 0;
			function cityTotals(on, st, u, since) {
				// nothing ticked draws nothing, so no citywide total either (review 2026-11-20 L11; the permits' own wording)
				if (!on.length) { ++cityReq; cityEl.textContent = 'No kind of job is chosen.'; return; }
				var q = new URLSearchParams({ types: on.join(',') });
				if (st) q.set('status', st);
				if (u) q.set('units', u);
				if (since) q.set('since', since);
				var mine = ++cityReq;
				fetch(@json($housingStatsUrl) + '?' + q.toString()).then(function (r) { return r.json(); }).then(function (d) {
					if (mine !== cityReq) return;
					if (!d.available) throw new Error(d.reason);
					cityEl.replaceChildren(el('strong', d.projects.toLocaleString()), document.createTextNode(' projects citywide: ' + d.added.toLocaleString() + ' homes added' +
						(d.removed ? ', ' + d.removed.toLocaleString() + ' removed' : '') + '.' + (d.projects - d.placed > 0 ? ' ' + (d.projects - d.placed).toLocaleString() + ' have no location and are not on the map.' : '')));
				}).catch(function () { if (mine === cityReq) cityEl.textContent = 'The citywide totals could not be loaded.'; });
			}
			// what is in view, counted once the tiles hold every project; homes added and removed apart
			var countEl = document.getElementById('houCount');
			function count() {
				if (!document.getElementById('hou-on').checked) { countEl.textContent = ''; return; }
				if (map.getZoom() < COUNT_ZOOM) { countEl.textContent = 'Zoom in to count the projects in view.'; return; }
				var seen = {}, n = 0, add = 0, rem = 0;
				map.queryRenderedFeatures({ layers: ['hou-jobs'] }).forEach(function (f) {
					var j = f.properties.job; if (seen[j]) return; seen[j] = 1; n++;
					var u = +f.properties.units || 0; if (u > 0) add += u; else rem -= u;
				});
				countEl.replaceChildren(el('strong', n.toLocaleString()), document.createTextNode(' projects in view: ' + add.toLocaleString() + ' homes added' + (rem ? ', ' + rem.toLocaleString() + ' removed' : '') + '.'));
			}
			document.getElementById('hou-on').addEventListener('change', function () { map.setLayoutProperty('hou-jobs', 'visibility', this.checked ? 'visible' : 'none'); count(); });
			document.querySelectorAll('[data-type], #houStatus, #houUnits, #houSince').forEach(function (b) { b.addEventListener('change', filter); });
			map.on('moveend', count);
			map.on('idle', function once() { count(); map.off('idle', once); });
			filter();
		}
		// ── DOB permits: DOB NOW jobs first permitted in the twelve months the totals state (modules/dobpermits: the
		//    tiles and /permits/stats read the same copy and window), outlined, sized by the homes a job adds or removes ──
		if (OVL.permits && DBBasemap.tileSource(map, 'db-ovl-permits', OVL.permits)) {
			var kinds = ['match', ['get', 'kind']];
			document.querySelectorAll('[data-permit-kind]').forEach(function (b, i) { kinds.push(b.dataset.permitKind, THEME.category([0, 5, 1][i])); });
			kinds.push(PRIMARY);
			// the smaller dot drawn on top, so a big new building never hides the job beside it
			map.addLayer({ id: 'hou-permits', type: 'circle', source: 'db-ovl-permits', 'source-layer': 'permits',
				layout: { visibility: 'none', 'circle-sort-key': ['case', ['in', ['get', 'kind'], ['literal', SUMMED]], ['-', 0, ['abs', ['coalesce', ['get', 'net'], 0]]], 0] },
				// sized by homes for new buildings and demolitions only: an alteration's homes are as filed (modules/dobpermits.SUMMED)
				paint: { 'circle-radius': ['case', ['in', ['get', 'kind'], ['literal', SUMMED]],
						['interpolate', ['linear'], ['abs', ['coalesce', ['get', 'net'], 0]], 0, 3, 50, 6, 300, 11], 3],
					'circle-color': kinds, 'circle-opacity': THEME.point.opacity, 'circle-stroke-color': PRIMARY, 'circle-stroke-width': THEME.point.stroke } });
			var perCity = document.getElementById('perCity'), perCount = document.getElementById('perCount'), perReq = 0;
			function permitCount() {
				if (!document.getElementById('per-on').checked) { perCount.textContent = ''; return; }
				if (map.getZoom() < COUNT_ZOOM) { perCount.textContent = 'Zoom in to count the jobs in view.'; return; }
				var seen = {}, n = 0;
				map.queryRenderedFeatures({ layers: ['hou-permits'] }).forEach(function (f) { var j = f.properties.job; if (!seen[j]) { seen[j] = 1; n++; } });
				perCount.replaceChildren(el('strong', n.toLocaleString()), document.createTextNode(' jobs in view.'));
			}
			// citywide, for exactly this filter, from the same copy and the same twelve months (/get/map/permits/stats)
			function permitFilter() {
				var on = Array.prototype.map.call(document.querySelectorAll('[data-permit-kind]:checked'), function (b) { return b.dataset.permitKind; });
				var homes = document.getElementById('perHomes').checked, f = ['all', ['in', ['get', 'kind'], ['literal', on]]];
				if (homes) f.push(['!=', ['coalesce', ['get', 'net'], 0], 0]);
				map.setFilter('hou-permits', f);
				permitCount();
				if (!on.length) { perCity.textContent = 'No kind of job is chosen.'; return; }
				var q = new URLSearchParams({ kinds: on.join(',') }), mine = ++perReq;
				if (homes) q.set('homes', '1');
				fetch(@json($permitStatsUrl) + '?' + q.toString()).then(function (r) { return r.json(); }).then(function (d) {
					if (mine !== perReq) return;
					if (!d.available) throw new Error(d.reason);
					var homes = on.some(function (k) { return SUMMED.indexOf(k) > -1; })
						? ' New buildings and demolitions among them: ' + d.added.toLocaleString() + ' homes added' + (d.removed ? ', ' + d.removed.toLocaleString() + ' removed' : '') + '.' : '';
					perCity.replaceChildren(el('strong', d.jobs.toLocaleString()), document.createTextNode(' jobs citywide first permitted after ' + DBDate.date(d.since) + ', up to ' + DBDate.date(d.to) + '.' + homes +
						(d.jobs - d.placed > 0 ? ' ' + (d.jobs - d.placed).toLocaleString() + ' have no location and are not on the map.' : '')));
				}).catch(function () { if (mine === perReq) perCity.textContent = 'The citywide totals could not be loaded.'; });
			}
			function permitsShown() {
				var on = document.getElementById('per-on').checked;
				map.setLayoutProperty('hou-permits', 'visibility', on ? 'visible' : 'none');
				document.querySelector('[data-legend="permits"]').hidden = !on;
				if (on) permitFilter(); else permitCount();
			}
			document.getElementById('per-on').addEventListener('change', permitsShown);
			document.querySelectorAll('[data-permit-kind], #perHomes').forEach(function (b) { b.addEventListener('change', permitFilter); });
			map.on('idle', permitCount);   // after every draw: a just-shown or just-filtered layer is counted once it is on screen
			if (document.getElementById('per-on').checked) permitsShown();   // switched on before the map had loaded
		}
		map.addLayer({ id: 'hou-pick', type: 'circle', source: 'hou-pick',
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': PRIMARY, 'circle-opacity': THEME.ring.fill, 'circle-stroke-color': PRIMARY, 'circle-stroke-width': THEME.focus.line } });

		// ── a click: a housing job, or an affordable building ──
		function showJob(p, ll) {
			select(ll);
			var units = p.units != null ? (p.units > 0 ? '+' : '') + p.units + ' homes' : null;
			shell.open([el('h2', UI.address(p.address || [p.num, p.street].filter(Boolean).join(' ')) || ('Job ' + p.job), { class: 'h5 mb-1' }),
				el('div', 'Housing project · ' + [p.type, STATUSES[p.status] || p.status].filter(Boolean).join(' · '), { class: 'db-my-muted small mb-2' }),
				facts([['Net change in homes', units], ['Homes when complete', p.units_proposed], ['Permitted', p.permit_year],
					['Completed', p.complete_year], ['Owner', p.owner], ['DOB job', p.job], ['Building', building(p)]]),
				whatsHere(ll)]);
		}
		function showAffordable(p, ll) {
			select(ll);
			var table = el('table', null, { class: 'db-table small mb-2' }), tb = el('tbody');
			Object.keys(BANDS).forEach(function (k) {
				if (!p[k]) return;
				var tr = el('tr'); tr.appendChild(el('td', BANDS[k])); tr.appendChild(el('td', (+p[k]).toLocaleString(), { class: 'text-end' })); tb.appendChild(tr);
			});
			table.appendChild(tb);
			shell.open([el('h2', p.name || UI.address(p.address) || 'Affordable housing', { class: 'h5 mb-1' }),
				el('div', 'HPD affordable housing · ' + (p.kind || ''), { class: 'db-my-muted small mb-2' }),
				facts([['Affordable homes', p.counted != null ? (+p.counted).toLocaleString() + (p.total ? ' of ' + (+p.total).toLocaleString() + ' in the building' : '') : null],
					['Project started', p.started ? DBDate.date(String(p.started)) : null], ['Building completed', p.completed ? DBDate.date(String(p.completed)) : 'Not yet'],
					['HPD project', p.project], ['Building', building(p)]]),
				tb.children.length ? el('div', 'Homes by income band', { class: 'small db-my-muted' }) : el('span'), tb.children.length ? table : el('span'),
				whatsHere(ll)]);
		}
		function showPermit(p, ll) {
			select(ll);
			var net = +p.net || 0, filed = SUMMED.indexOf(p.kind) > -1 ? '' : ' (as filed)';
			shell.open([el('h2', UI.address(p.address) || ('DOB job ' + p.job), { class: 'h5 mb-1' }),
				el('div', 'DOB permit · ' + p.type, { class: 'db-my-muted small mb-2' }),
				facts([['First permit', p.permitted], ['Filing status', p.status],
					['Homes before' + filed, p.existing], ['Homes after' + filed, p.proposed != null ? p.proposed : (p.kind === 'dm' && p.existing != null ? 0 : null)],
					['Net change in homes' + filed, net ? (net > 0 ? '+' : '') + net + ' homes' : null],
					['DOB job', p.job], ['Building', building(p)]]),
				whatsHere(ll)]);
		}
		function clickable() { return ['hou-aff', 'hou-permits', 'hou-jobs'].filter(function (l) { return map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none'; }); }
		map.on('click', function (e) {
			var hit = map.queryRenderedFeatures(e.point, { layers: clickable() }), f = hit[0];
			if (!f) { shell.close(); return; }
			if (f.layer.id === 'hou-aff') showAffordable(f.properties, f.geometry.coordinates);
			else if (f.layer.id === 'hou-permits') showPermit(f.properties, f.geometry.coordinates);
			else showJob(f.properties, f.geometry.coordinates);
		});
		map.on('mousemove', function (e) { map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: clickable() }).length ? 'pointer' : ''; });

		DBMapSearch.attach({
			map: map, input: document.getElementById('houAddr'), list: document.getElementById('houSuggest'), providers: [], namesUrl: NAMES,
			onDistrict: function (code, id, name, bbox) {
				var box = document.getElementById('hou-bnd-' + code);
				if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }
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
