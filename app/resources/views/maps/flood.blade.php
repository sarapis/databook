@extends('layout')

@section('head')
	{{-- Signed in only, as every map for now (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/flood (MapPage::flood; owner, 2026-11-20; docs/FLOOD-MAP-PLAN.md), in the one map frame. Every layer is the
     publisher's own footprint, tiled monthly (maptiles.OVERLAYS floodfuture, hightides, stormwater, evacuation,
     floodrisk, and FEMA's zones from "flood"), each chosen with a picker so the map never stacks two scenarios of one
     hazard. A click reads every layer at that point from the tiles the browser already holds (no request), and names
     the nearest evacuation centre from the api's copy of all 60. --}}
<x-db.map-shell id="fl" title="Flood & Resilience" icon="water" :boundary-on="['cd']"
	purpose="Where the sea, high tides and heavy rain reach today and in future decades, who is most vulnerable, and where to evacuate.">
	<x-slot:search>
		<form class="db-map-search" id="flSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="flAddr" type="text" placeholder="Address, neighborhood, district…" aria-label="Search the map: an address, a neighborhood, a district" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="flSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	@if (isset($overlays['floodfuture']) || isset($overlays['flood']))
		<x-db.map-layer title="Coastal flooding" icon="tsunami" toggle="fl-coast" :on="true">
			<label class="d-block small db-my-muted" for="flYear">When</label>
			<select id="flYear" class="form-select form-select-sm mt-1" data-mapshell-sub>
				@isset($overlays['flood'])<option value="today">Today (FEMA’s 2015 flood maps)</option>@endisset
				@isset($overlays['floodfuture'])
					@foreach ($decades as $dk => $dLabel)
						<option value="{{ $dk }}" @selected($dk === 2050)>The {{ $dLabel }}</option>
					@endforeach
				@endisset
			</select>
			<label class="d-block small db-my-muted mt-2" for="flStorm">Storm</label>
			<select id="flStorm" class="form-select form-select-sm mt-1" data-mapshell-sub>
				@foreach ($storms as $sk => $sLabel)
					<option value="{{ $sk }}">{{ $sLabel }}</option>
				@endforeach
				<option value="both">Both</option>
			</select>
			<div class="db-mapshell-key" id="flCoastKey"></div>
			<p class="db-mapshell-note" id="flCoastNote"></p>
		</x-db.map-layer>
	@endif

	<x-db.map-layer title="City flood-resilience projects" icon="bank" toggle="fl-proj" :on="true">
		@foreach ($ratings as $rk => $rWhy)
			<label class="db-map-control-row" for="fl-rating-{{ $loop->index }}">
				<input type="checkbox" id="fl-rating-{{ $loop->index }}" data-rating="{{ $rk }}" data-mapshell-sub checked>
				<span>{{ $rk }}</span>
				<span class="db-map-legend-dot ms-auto" data-rating-dot="{{ $loop->index }}" aria-hidden="true"></span>
			</label>
		@endforeach
		<label class="d-block small db-my-muted mt-2" for="flCategory">OMB’s tracking category</label>
		<select id="flCategory" class="form-select form-select-sm mt-1" data-mapshell-sub><option value="">Every category</option></select>
		<p class="db-mapshell-note" id="flProjNote" aria-live="polite">Loading OMB’s ratings…</p>
		<a class="small" id="flProjCsv" href="{{ $projectsCsv }}">Download every rated project (CSV) →</a>
	</x-db.map-layer>

	@isset($overlays['hightides'])
		<x-db.map-layer title="High tides" icon="moisture" toggle="fl-tide">
			<label class="d-block small db-my-muted" for="flTideYear">When</label>
			<select id="flTideYear" class="form-select form-select-sm mt-1" data-mapshell-sub>
				@foreach ($decades as $dk => $dLabel)
					<option value="{{ $dk }}" @selected($dk === 2050)>The {{ $dLabel }}</option>
				@endforeach
			</select>
			<div class="db-mapshell-key"><div class="db-map-legend-row"><span class="db-map-legend-fill" data-flood-colour="tide"></span>Land under an ordinary high tide</div></div>
			<p class="db-mapshell-note">City Planning’s future high tides: where the average daily higher high tide reaches, with sea level rise. Not a storm.</p>
		</x-db.map-layer>
	@else
		<x-db.map-layer title="High tides" icon="moisture">
			<p class="db-mapshell-note">This layer will appear after the next monthly map update.</p>
		</x-db.map-layer>
	@endisset

	@isset($overlays['stormwater'])
		<x-db.map-layer title="Heavy rain (stormwater)" icon="cloud-rain-heavy" toggle="fl-rain">
			<label class="d-block small db-my-muted" for="flRain">Rain</label>
			<select id="flRain" class="form-select form-select-sm mt-1" data-mapshell-sub>
				@foreach ($stormwater as $rk => $rLabel)
					<option value="{{ $rk }}">{{ $rLabel }}</option>
				@endforeach
			</select>
			<div class="db-mapshell-key">
				@foreach ($stormwaterCategories as $ck => [$cLabel, $cColour])
					<div class="db-map-legend-row"><span class="db-map-legend-fill" data-rain-cat="{{ $ck }}"></span>{{ $cLabel }}</div>
				@endforeach
			</div>
			<p class="db-mapshell-note">DEP’s stormwater flood maps: where an hour of very heavy rain floods streets and buildings. DEP also publishes “{{ $stormwaterUnreadable }}”, in a format open tools cannot read, so it is not drawn here.</p>
		</x-db.map-layer>
	@else
		<x-db.map-layer title="Heavy rain (stormwater)" icon="cloud-rain-heavy">
			<p class="db-mapshell-note">This layer will appear after the next monthly map update.</p>
		</x-db.map-layer>
	@endisset

	@isset($overlays['evacuation'])
		<x-db.map-layer title="Hurricane evacuation" icon="sign-turn-right" toggle="fl-evac">
			<div class="db-mapshell-key">
				@foreach ($evacZones as $zk => $zColour)
					<div class="db-map-legend-row"><span class="db-map-legend-fill" data-evac-zone="{{ $zk }}"></span>Zone {{ $zk }}</div>
				@endforeach
				<div class="db-map-legend-row"><span class="db-map-legend-dot" data-swatch="primary"></span>Evacuation centre</div>
			</div>
			<p class="db-mapshell-note">NYC Emergency Management’s zones, as its file holds them (zone 1 is evacuated first), and its evacuation centres. An evacuation zone is not a flood zone.</p>
		</x-db.map-layer>
	@else
		<x-db.map-layer title="Hurricane evacuation" icon="sign-turn-right">
			<p class="db-mapshell-note">This layer will appear after the next monthly map update.</p>
		</x-db.map-layer>
	@endisset

	@isset($overlays['floodrisk'])
		<x-db.map-layer title="Flood vulnerability" icon="people" toggle="fl-fvi">
			<label class="d-block small db-my-muted" for="flFvi">Scenario</label>
			<select id="flFvi" class="form-select form-select-sm mt-1" data-mapshell-sub>
				@foreach ($fviScenarios as $vk => $vLabel)
					<option value="{{ $vk }}" @selected($vk === 'ss_50s')>{{ $vLabel }}</option>
				@endforeach
			</select>
			<div class="db-mapshell-key" id="flFviKey"></div>
			<p class="db-mapshell-note">The Mayor’s Office of Climate and Environmental Justice’s Flood Vulnerability Index, by census tract: how exposed its people are and how hard it would be for them to recover, from 1 (lowest) to 5 (highest). A tract with no shade is outside that scenario’s flood area.</p>
		</x-db.map-layer>
	@else
		<x-db.map-layer title="Flood vulnerability" icon="people">
			<p class="db-mapshell-note">This layer will appear after the next monthly map update.</p>
		</x-db.map-layer>
	@endisset

	<x-slot:about>
		<p><strong>Coastal flooding.</strong> “Today” is FEMA’s
			<a href="https://data.cityofnewyork.us/d/w8eg-8ha6" target="_blank" rel="noopener">2015 Preliminary Flood Insurance Rate Maps</a>,
			as City Planning publishes them. The future decades are City Planning’s
			<a href="https://data.cityofnewyork.us/d/29fz-v4rp" target="_blank" rel="noopener">Future Floodplains</a>: the area a {{ $storms[100] }}
			or a {{ $storms[500] }} would flood in each decade from the {{ reset($decades) }} to the {{ end($decades) }}, using the New York City Panel on
			Climate Change’s high (90th percentile) sea level rise projections on FEMA’s 2015 flood elevations. They are a planning
			scenario, not a forecast.</p>
		<p><strong>High tides</strong> are City Planning’s
			<a href="https://data.cityofnewyork.us/d/xbxf-ev5m" target="_blank" rel="noopener">Future High Tides</a>: land an ordinary high
			tide would reach as the sea rises. <strong>Heavy rain</strong> is DEP’s
			<a href="https://data.cityofnewyork.us/d/9i7c-xyvv" target="_blank" rel="noopener">NYC Stormwater Flood Maps</a> (2024);
			its “{{ $stormwaterUnreadable }}” scenario is published in a format open tools cannot read and is not drawn.</p>
		<p><strong>Hurricane evacuation</strong> zones and centres are NYC Emergency Management’s
			(<a href="https://data.cityofnewyork.us/d/epne-qv9x" target="_blank" rel="noopener">zones</a>,
			<a href="https://data.cityofnewyork.us/d/p5md-weyf" target="_blank" rel="noopener">centres</a>); its file holds zones 1 to 7
			and X, shown as published. <strong>Flood vulnerability</strong> is the Mayor’s Office of Climate and Environmental
			Justice’s <a href="https://data.cityofnewyork.us/d/mrjc-v9pm" target="_blank" rel="noopener">Flood Vulnerability Index</a>.</p>
		<p><strong>City flood-resilience projects</strong> are the capital projects OMB’s
			<a href="https://data.cityofnewyork.us/d/c99a-c5ux" target="_blank" rel="noopener">Climate Budgeting report</a> rates for flood
			resilience in its newest edition: Aligned, Aligned Component (only part of the project serves flood resilience) and
			Special Projects. Projects OMB rates as a missed opportunity, not yet rated or with no impact are not shown. Amounts are
			OMB’s planned commitments by fiscal year, as published; an Aligned Component project’s amount is the whole project’s,
			so no figure here adds the ratings together. A pin is the project’s location in the City’s capital data; many projects
			have none and are in the download only.</p>
		<p class="mb-0">Every layer is rebuilt from the publisher’s file with the map’s monthly tiles. A click reads each layer at that
			spot from the map’s shapes: exact at street level, approximate when zoomed out. In an emergency, follow
			<a href="https://www.nyc.gov/site/em/ready/hurricane-evacuation.page" target="_blank" rel="noopener">NYC Emergency Management</a>.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('flMap')) return;
	var shell = DBMapShell.mount('fl');
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary(), WHITE = THEME.white(), CLEAR = 'rgba(0,0,0,0)';
	var OVL = window.DB_OVERLAYS || {};
	var URLS = { centres: @json($centresUrl), names: @json($namesUrl), here: @json(route('map')) };
	var DECADES = @json($decades), STORMS = @json($storms), RAIN = @json($stormwater), RAIN_CAT = @json($stormwaterCategories);
	var COLOUR = @json($floodColours), FEMA = @json($floodZones), EVAC = @json($evacZones), FVI = @json($fviScenarios);
	var BOUNDARY_PAGES = @json($boundaryPages), RATINGS = @json($ratings);
	URLS.projects = @json($projectsUrl);
	var css = getComputedStyle(document.documentElement);
	function token(n) { return css.getPropertyValue(n).trim(); }
	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}
	function hex(c) { var m = /^#?([0-9a-f]{6})$/i.exec(c.trim()); return m ? [0, 2, 4].map(function (i) { return parseInt(m[1].substr(i, 2), 16); }) : [200, 210, 225]; }
	function mix(a, b, t) { var x = hex(a), y = hex(b); return '#' + x.map(function (v, i) { return ('0' + Math.round(v + (y[i] - v) * t).toString(16)).slice(-2); }).join(''); }
	// vulnerability 1-5: amber to deep red, from the tokens (water is blue on this map)
	var FVI_RAMP = [0, 0.25, 0.5, 0.75, 1].map(function (t) { return mix(mix(WHITE, token('--db-warning'), 0.45), token('--db-danger'), t); });
	var DEC = Object.keys(DECADES), STO = Object.keys(STORMS);
	var has = { flood: !!OVL.flood, floodfuture: !!OVL.floodfuture, hightides: !!OVL.hightides, stormwater: !!OVL.stormwater,
		evacuation: !!OVL.evacuation, floodrisk: !!OVL.floodrisk };

	// the keys' swatches, from the one set of colours (MapPage)
	document.querySelectorAll('[data-flood-colour]').forEach(function (s) { s.style.background = s.style.borderColor = COLOUR[s.dataset.floodColour]; });
	document.querySelectorAll('[data-rain-cat]').forEach(function (s) { s.style.background = s.style.borderColor = RAIN_CAT[s.dataset.rainCat][1]; });
	document.querySelectorAll('[data-evac-zone]').forEach(function (s) { s.style.background = EVAC[s.dataset.evacZone]; s.style.borderColor = token('--db-gray-400'); });
	document.querySelectorAll('[data-swatch]').forEach(function (s) { s.style.borderColor = s.style.backgroundColor = THEME.colour(s.dataset.swatch); });
	(function () {
		var key = document.getElementById('flFviKey');
		if (!key) return;
		key.replaceChildren.apply(key, FVI_RAMP.map(function (c, i) {
			var r = el('div', null, { class: 'db-map-legend-row' }), sw = el('span', null, { class: 'db-map-legend-fill' });
			sw.style.background = sw.style.borderColor = c;
			r.appendChild(sw); r.appendChild(document.createTextNode((i + 1) + (i === 0 ? ' (lowest)' : i === 4 ? ' (highest)' : '')));
			return r;
		}));
	})();

	var map = new maplibregl.Map({
		container: 'flMap', style: DBBasemap.style(), center: [-73.94, 40.68], zoom: 10.4,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);

	function val(id) { var n = document.getElementById(id); return n ? n.value : null; }
	function on(id) { var n = document.getElementById(id); return !!(n && n.checked); }
	function show(layer, v) { if (map.getLayer(layer)) map.setLayoutProperty(layer, 'visibility', v ? 'visible' : 'none'); }

	// ── what each picker shows ──
	function coast() {
		var year = val('flYear'), storm = val('flStorm'), lit = on('fl-coast');
		show('fl-fema', lit && year === 'today');
		STO.forEach(function (s) { DEC.forEach(function (d) {
			show('fl-fp' + s + '_' + d, lit && year === d && (storm === 'both' || storm === s));
		}); });
		// FEMA's zones carry their own two classes: the storm picker reads them there
		if (map.getLayer('fl-fema')) {
			var zones = storm === '500' ? ['0.2 PCT ANNUAL CHANCE FLOOD HAZARD'] : storm === '100' ? Object.keys(FEMA).filter(function (z) { return z.indexOf('PCT') < 0; }) : Object.keys(FEMA);
			map.setFilter('fl-fema', ['in', ['get', 'zone'], ['literal', zones]]);
		}
		var key = document.getElementById('flCoastKey'), rows = [];
		if (year === 'today') {
			var seen = {};
			Object.keys(FEMA).forEach(function (z) { var l = FEMA[z]; if (!seen[l[0]]) { seen[l[0]] = 1; rows.push([l[1], l[0]]); } });
		} else {
			STO.forEach(function (s) { if (storm === 'both' || storm === s) rows.push([COLOUR['fp' + s], STORMS[s] + ', the ' + DECADES[year]]); });
		}
		if (key) key.replaceChildren.apply(key, rows.map(function (r) {
			var row = el('div', null, { class: 'db-map-legend-row' }), sw = el('span', null, { class: 'db-map-legend-fill' });
			sw.style.background = sw.style.borderColor = r[0];
			row.appendChild(sw); row.appendChild(document.createTextNode(r[1]));
			return row;
		}));
		var note = document.getElementById('flCoastNote');
		if (note) note.textContent = year === 'today'
			? 'FEMA’s 2015 preliminary flood maps, the City’s basis for building rules. V zones also face waves.'
			: 'City Planning’s future floodplain: what this storm would flood in the ' + DECADES[year] + ', with high sea level rise.';
	}
	function tide() { var y = val('flTideYear'); DEC.forEach(function (d) { show('fl-ht_' + d, on('fl-tide') && y === d); }); }
	function rain() { var r = val('flRain'); Object.keys(RAIN).forEach(function (k) { show('fl-sw-' + k, on('fl-rain') && r === k); }); }
	function evac() { show('fl-evac', on('fl-evac')); show('fl-evac-line', on('fl-evac')); show('fl-centres', on('fl-evac')); }
	function fvi() {
		show('fl-fvi', on('fl-fvi'));
		if (!map.getLayer('fl-fvi')) return;
		var c = val('flFvi');
		map.setFilter('fl-fvi', ['has', c]);
		map.setPaintProperty('fl-fvi', 'fill-color', ['match', ['to-number', ['get', c]], 1, FVI_RAMP[0], 2, FVI_RAMP[1], 3, FVI_RAMP[2], 4, FVI_RAMP[3], 5, FVI_RAMP[4], CLEAR]);
	}

	// ── the panel: every layer at one spot, read from the tiles in the browser ──
	function inRing(x, y, ring) {
		var inside = false;
		for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
			var xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
			if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / (yj - yi) + xi)) inside = !inside;
		}
		return inside;
	}
	function inPoly(x, y, rings) { if (!inRing(x, y, rings[0])) return false; for (var h = 1; h < rings.length; h++) if (inRing(x, y, rings[h])) return false; return true; }
	function contains(g, x, y) {
		if (!g) return false;
		if (g.type === 'Polygon') return inPoly(x, y, g.coordinates);
		if (g.type === 'MultiPolygon') return g.coordinates.some(function (p) { return inPoly(x, y, p); });
		return false;
	}
	// the properties of the first shape in a tile layer holding the point (null: none), from the tiles loaded
	function at(source, layer, ll) {
		if (!map.getSource(source)) return undefined;   // that group is not in this month's build
		var hit = null;
		map.querySourceFeatures(source, { sourceLayer: layer }).some(function (f) {
			if (contains(f.geometry, ll.lng, ll.lat)) { hit = f.properties || {}; return true; }
			return false;
		});
		return hit;
	}
	function section(title) { var s = el('div', null, { class: 'db-wh-section' }); s.appendChild(el('h3', title, { class: 'db-wh-h' })); return s; }
	function row(label, v) { var n = el('div', null, { class: 'db-wh-row' }); n.appendChild(el('span', label, { class: 'db-wh-label' })); n.appendChild(el('span', v)); return n; }
	function miles(a, b) {
		var R = 3958.8, r = Math.PI / 180, dLat = (b.lat - a.lat) * r, dLng = (b.lng - a.lng) * r;
		var h = Math.sin(dLat / 2) * Math.sin(dLat / 2) + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dLng / 2) * Math.sin(dLng / 2);
		return 2 * R * Math.asin(Math.sqrt(h));
	}
	var centres = fetch(URLS.centres).then(function (r) { return r.json(); }).then(function (d) { return d.available ? d.centres : null; }).catch(function () { return null; });
	var marker = null;
	function report(ll, title) {
		if (marker) marker.remove();
		marker = new maplibregl.Marker({ color: PRIMARY }).setLngLat(ll).addTo(map);
		var nodes = [el('h2', title || 'This spot', { class: 'h5 mb-1' }),
			el('a', 'What’s here: the building, the lot and its districts →', { href: URLS.here + '#17/' + ll.lat.toFixed(5) + '/' + ll.lng.toFixed(5), class: 'small d-block mb-2' })];
		var c = section('Coastal flooding');
		if (has.flood) {
			var z = at('db-ovl-flood', 'pfirm2015', ll);
			c.appendChild(row('Today (FEMA 2015)', z && FEMA[z.zone] ? FEMA[z.zone][0] : 'Outside FEMA’s flood zones'));
		}
		if (has.floodfuture) STO.forEach(function (s) {
			var first = null;
			DEC.some(function (d) { if (at('db-ovl-floodfuture', 'fp' + s + '_' + d, ll)) { first = d; return true; } return false; });
			c.appendChild(row(s + '-year storm', first ? 'Floods from the ' + DECADES[first] : 'Not flooded through the 2150s'));
		});
		nodes.push(c);
		if (has.hightides) {
			var firstTide = null;
			DEC.some(function (d) { if (at('db-ovl-hightides', 'ht_' + d, ll)) { firstTide = d; return true; } return false; });
			var t = section('High tides');
			t.appendChild(row('Ordinary high tide', firstTide ? 'Reaches it from the ' + DECADES[firstTide] : 'Does not reach it through the 2150s'));
			nodes.push(t);
		}
		if (has.stormwater) {
			var w = section('Heavy rain');
			Object.keys(RAIN).forEach(function (k) {
				var p = at('db-ovl-stormwater', k, ll), cat = p && RAIN_CAT[p.cat];
				w.appendChild(row(RAIN[k], cat ? cat[0] : 'Not flooded'));
			});
			nodes.push(w);
		}
		var ev = has.evacuation ? section('Hurricane evacuation') : null;
		if (ev) {
			var zone = at('db-ovl-evacuation', 'zones', ll);
			ev.appendChild(row('Evacuation zone', zone && zone.zone ? (zone.zone === 'X' ? 'X (NYCEM’s file)' : 'Zone ' + zone.zone) : 'Not in a zone'));
			var near = el('div', 'Finding the nearest centre…', { class: 'small db-my-muted' });
			ev.appendChild(near);
			nodes.push(ev);
			centres.then(function (list) {
				if (!list || !list.length) { near.textContent = 'The evacuation centres could not be loaded.'; return; }
				var best = list.map(function (x) { return [miles(ll, { lat: x.lat, lng: x.lng }), x]; }).sort(function (a, b) { return a[0] - b[0]; })[0];
				near.replaceChildren();
				near.className = 'db-wh-row';
				near.appendChild(el('span', 'Nearest centre', { class: 'db-wh-label' }));
				var v = el('span');
				var name = best[1].bin ? el('a', best[1].name, { href: '/building/' + encodeURIComponent(best[1].bin) }) : el('span', best[1].name);
				v.appendChild(name);
				var dist = best[0] < 0.1 ? 'under 0.1' : best[0].toFixed(1);
				v.appendChild(document.createTextNode(', ' + DBMapShell.ui.address(best[1].address + (best[1].city ? ', ' + best[1].city : '')) + ' · ' +
					dist + ' mi in a straight line' + (best[1].accessible ? ' · accessible' : '')));
				near.appendChild(v);
			});
		}
		if (has.floodrisk) {
			var tr = at('db-ovl-floodrisk', 'fvi', ll), v2 = section('Flood vulnerability (census tract)');
			if (tr) {
				v2.appendChild(row('Tract', String(tr.geoid || '')));
				Object.keys(FVI).forEach(function (k) { v2.appendChild(row(FVI[k], tr[k] != null ? tr[k] + ' of 5' : 'Outside this flood area')); });
			} else {
				v2.appendChild(el('p', 'No census tract here (water or a park).', { class: 'small db-my-muted mb-0' }));
			}
			nodes.push(v2);
		}
		nodes.push(el('p', map.getZoom() < 14 ? 'Read from the map’s shapes at this zoom: zoom in for street-level accuracy.' : 'Read from the map’s shapes.', { class: 'db-my-muted small mt-2 mb-0' }));
		shell.open(nodes);
	}
	shell.onClose(function () { if (marker) { marker.remove(); marker = null; } });

	map.on('load', function () {
		document.querySelectorAll('[data-boundary]').forEach(function (box) {
			var set = DBBasemap.boundary(map, box.dataset.boundary);
			if (!set) { box.closest('label').hidden = true; return; }
			if (box.checked) set.show(true);
			box.addEventListener('change', function () { set.show(box.checked); });
		});
		var below = DBBasemap.beneathLabels(map);
		Object.keys(has).forEach(function (g) { if (has[g] && !DBBasemap.tileSource(map, 'db-ovl-' + g, OVL[g])) has[g] = false; });
		// every group's tiles load whatever is shown (an empty layer per group), so a click can read every layer
		Object.keys(has).forEach(function (g) {
			if (!has[g]) return;
			var first = { flood: 'pfirm2015', floodfuture: 'fp100_2050', hightides: 'ht_2050', stormwater: 'moderate', evacuation: 'zones', floodrisk: 'fvi' }[g];
			map.addLayer({ id: 'fl-load-' + g, type: 'fill', source: 'db-ovl-' + g, 'source-layer': first, filter: ['==', ['get', '__none__'], 1], paint: { 'fill-opacity': THEME.hazard.none } });
		});
		if (has.floodrisk) map.addLayer({ id: 'fl-fvi', type: 'fill', source: 'db-ovl-floodrisk', 'source-layer': 'fvi', layout: { visibility: 'none' },
			paint: { 'fill-color': CLEAR, 'fill-opacity': THEME.hazard.fill, 'fill-outline-color': WHITE } }, below);
		if (has.evacuation) {
			var zcol = ['match', ['to-string', ['get', 'zone']]];
			Object.keys(EVAC).forEach(function (k) { zcol.push(k, EVAC[k]); });
			zcol.push(CLEAR);
			map.addLayer({ id: 'fl-evac', type: 'fill', source: 'db-ovl-evacuation', 'source-layer': 'zones', layout: { visibility: 'none' },
				paint: { 'fill-color': zcol, 'fill-opacity': THEME.hazard.fill } }, below);
			map.addLayer({ id: 'fl-evac-line', type: 'line', source: 'db-ovl-evacuation', 'source-layer': 'zones', layout: { visibility: 'none' },
				paint: { 'line-color': token('--db-gray-500'), 'line-width': THEME.boundary.line } }, below);
		}
		if (has.flood) {
			var fcol = ['match', ['get', 'zone']];
			Object.keys(FEMA).forEach(function (z) { fcol.push(z, FEMA[z][1]); });
			fcol.push(CLEAR);
			map.addLayer({ id: 'fl-fema', type: 'fill', source: 'db-ovl-flood', 'source-layer': 'pfirm2015', layout: { visibility: 'none' },
				paint: { 'fill-color': fcol, 'fill-opacity': THEME.hazard.fill } }, below);
		}
		// the 500-year beneath the 100-year, so "both" shows the 100-year inside the 500-year
		if (has.floodfuture) ['500', '100'].forEach(function (s) { DEC.forEach(function (d) {
			map.addLayer({ id: 'fl-fp' + s + '_' + d, type: 'fill', source: 'db-ovl-floodfuture', 'source-layer': 'fp' + s + '_' + d, layout: { visibility: 'none' },
				paint: { 'fill-color': COLOUR['fp' + s], 'fill-opacity': THEME.hazard.fill } }, below);
		}); });
		if (has.hightides) DEC.forEach(function (d) {
			map.addLayer({ id: 'fl-ht_' + d, type: 'fill', source: 'db-ovl-hightides', 'source-layer': 'ht_' + d, layout: { visibility: 'none' },
				paint: { 'fill-color': COLOUR.tide, 'fill-opacity': THEME.hazard.strong } }, below);
		});
		if (has.stormwater) {
			var rcol = ['match', ['to-number', ['get', 'cat']]];
			Object.keys(RAIN_CAT).forEach(function (k) { rcol.push(+k, RAIN_CAT[k][1]); });
			rcol.push(CLEAR);
			Object.keys(RAIN).forEach(function (k) {
				map.addLayer({ id: 'fl-sw-' + k, type: 'fill', source: 'db-ovl-stormwater', 'source-layer': k, layout: { visibility: 'none' },
					paint: { 'fill-color': rcol, 'fill-opacity': THEME.hazard.strong } }, below);
			});
		}
		if (has.evacuation) map.addLayer({ id: 'fl-centres', type: 'circle', source: 'db-ovl-evacuation', 'source-layer': 'centres', layout: { visibility: 'none' },
			paint: { 'circle-radius': THEME.point.radius, 'circle-color': PRIMARY, 'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } });

		// ── OMB's flood-resilience projects: pins where the capital data has a location, coloured by rating ──
		var RK = Object.keys(RATINGS), PROJ = {};
		document.querySelectorAll('[data-rating-dot]').forEach(function (d) { d.style.background = THEME.category(+d.dataset.ratingDot); });
		var rcolour = ['match', ['get', 'rating']];
		RK.forEach(function (k, i) { rcolour.push(k, THEME.category(i)); });
		rcolour.push(PRIMARY);
		map.addSource('fl-proj', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
		map.addLayer({ id: 'fl-proj', type: 'circle', source: 'fl-proj',
			paint: { 'circle-radius': THEME.point.radius, 'circle-color': rcolour, 'circle-opacity': THEME.point.opacity,
				'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } });
		var projData = null;
		function money(k) { return window.toFinShortK ? toFinShortK(k, 1000) : String(k); }
		function projects() {
			show('fl-proj', on('fl-proj'));
			if (!projData) return;
			var picked = RK.filter(function (k) { var b = document.querySelector('[data-rating="' + k + '"]'); return b && b.checked; });
			var cat = val('flCategory');
			var shown = projData.projects.filter(function (p) {
				return p.ratings.some(function (r) { return picked.indexOf(r) > -1; }) && (!cat || p.categories.indexOf(cat) > -1);
			});
			var feats = shown.filter(function (p) { return p.lat != null && p.lng != null; }).map(function (p) {
				return { type: 'Feature', geometry: { type: 'Point', coordinates: [p.lng, p.lat] },
					properties: { id: p.id, rating: RK.filter(function (k) { return p.ratings.indexOf(k) > -1; })[0] } };
			});
			map.getSource('fl-proj').setData({ type: 'FeatureCollection', features: feats });
			var note = document.getElementById('flProjNote'), lines = [];
			lines.push(feats.length.toLocaleString() + ' of ' + shown.length.toLocaleString() + ' rated projects shown have a location in the City’s capital data.');
			projData.by_rating.forEach(function (b) {
				if (picked.indexOf(b.rating) < 0) return;
				lines.push(b.rating + ': ' + b.projects.toLocaleString() + ' projects, ' + money(b.planned_thousands) + ' planned across the plan’s years.');
			});
			lines.push('OMB’s ' + projData.financial_plan + ' (published ' + projData.edition + '). Ratings are never added together: an Aligned Component amount is the whole project’s.');
			note.textContent = lines.join(' ');
		}
		var projLoaded = fetch(URLS.projects).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			projData = d;
			d.projects.forEach(function (p) { PROJ[p.id] = p; });
			var cats = {};
			d.projects.forEach(function (p) { p.categories.forEach(function (c) { cats[c] = (cats[c] || 0) + 1; }); });
			var sel = document.getElementById('flCategory');
			Object.keys(cats).sort().forEach(function (c) { sel.appendChild(el('option', c + ' (' + cats[c].toLocaleString() + ')', { value: c })); });
			projects();
			return true;
		}).catch(function () {
			document.getElementById('flProjNote').textContent = 'OMB’s flood-resilience ratings could not be loaded. This is a problem with this page, not a statement about the capital plan.';
		});
		function openProject(id) {
			var p = PROJ[id];
			if (!p) return;
			var nodes = [el('h2', p.description || p.id, { class: 'h5 mb-1' }),
				el('div', 'Capital project ' + p.id + (p.agency ? ' · ' + p.agency : ''), { class: 'db-my-muted small mb-2' })];
			if (p.in_spine) nodes.push(el('a', 'Open the project’s page →', { href: '/p/' + encodeURIComponent(p.agency_key + p.fms_id), class: 'small d-block mb-2' }));
			var s = section('OMB’s flood-resilience rating');
			p.ratings.forEach(function (r) { s.appendChild(row(r, RATINGS[r] || '')); });
			if (p.categories.length) s.appendChild(row('Tracking category', p.categories.join('; ')));
			nodes.push(s);
			var y = section('Planned, by fiscal year (' + projData.financial_plan + ')');
			Object.keys(p.years).forEach(function (fy) { y.appendChild(row('FY' + fy, money(p.years[fy]))); });
			nodes.push(y);
			shell.open(nodes);
		}
		document.querySelectorAll('[data-rating]').forEach(function (b) { b.addEventListener('change', projects); });

		[['fl-coast', coast], ['flYear', coast], ['flStorm', coast], ['fl-tide', tide], ['flTideYear', tide], ['fl-rain', rain], ['flRain', rain],
		 ['fl-evac', evac], ['fl-fvi', fvi], ['flFvi', fvi], ['fl-proj', projects], ['flCategory', projects]].forEach(function (p) {
			var n = document.getElementById(p[0]);
			if (n) n.addEventListener('change', p[1]);
		});
		coast(); tide(); rain(); evac(); fvi();

		map.on('click', function (e) {
			// a pin is small: a few pixels around the click count (a finger on a phone)
			var box = [[e.point.x - 6, e.point.y - 6], [e.point.x + 6, e.point.y + 6]];
			var pj = on('fl-proj') ? map.queryRenderedFeatures(box, { layers: ['fl-proj'] })[0] : null;
			if (pj) { openProject(pj.properties.id); return; }
			var c = map.queryRenderedFeatures(box, { layers: ['fl-centres'].filter(function (l) { return map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none'; }) })[0];
			report(e.lngLat, c ? (c.properties.name || 'Evacuation centre') + ' (evacuation centre)' : null);
		});
		// a search lands on its place and reports it once the tiles there have loaded
		DBMapSearch.attach({
			map: map, input: document.getElementById('flAddr'), list: document.getElementById('flSuggest'), providers: [], namesUrl: URLS.names,
			onPoint: function (ll, label) {
				map.flyTo({ center: ll, zoom: Math.max(map.getZoom(), 16), essential: true });
				map.once('idle', function () { report(maplibregl.LngLat.convert(ll), label); });
			},
			// a capital project page's link (?select=project:<agency_key><fms_id>): its pin and panel, once the ratings load
			select: { project: function (canon) {
				projLoaded.then(function (ok) {
					if (!ok) return;
					var p = Object.keys(PROJ).map(function (k) { return PROJ[k]; })
						.filter(function (x) { return (x.agency_key + x.fms_id).toUpperCase() === String(canon).toUpperCase(); })[0];
					if (!p) return;
					if (p.lat != null) map.flyTo({ center: [p.lng, p.lat], zoom: Math.max(map.getZoom(), 15), essential: true });
					openProject(p.id);
				});
			} },
			onDistrict: function (code, id, name, bbox) {
				map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 40, essential: true });
				var box = document.getElementById('fl-bnd-' + code);
				if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }
			}
		});
	});
})();
</script>
@endsection
