@extends('layout')

@section('head')
	{{-- Signed in only, as every map for now (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/city-facilities (MapPage::cityFacilities; owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 3), in the one map
     frame (<x-db.map-shell>). Its lead layer is City Planning's Facilities Database (monthly tiles,
     maptiles.OVERLAYS["facilities"]), filtered by domain, group, overseeing agency and operator; "Showing N" is
     counted from the same database (/get/map/facilities-counts), so it is exact for any filter even where the
     tiles thin crowded areas. The City's owned and leased property (DCAS COLP, OVERLAYS["property"]) is its own
     layer and filters (owner: "can be filters and data in the City Facilities map"). A layer this month's tile
     build could not make is not offered. --}}
<x-db.map-shell id="fac" title="City Facilities" icon="buildings" :boundary-on="[$defaultBoundary]"
	purpose="City Planning's facilities and program sites, and the lots the City owns or leases: who oversees each, who runs it and what it is for.">
	<x-slot:search>
		<form class="db-map-search" id="facSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="facAddr" type="text" placeholder="Facility name, address, district…" aria-label="Search the map: a facility by name, an address, a district" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="facSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	@isset($overlays['facilities'])
	<x-db.map-layer title="Facilities and program sites" icon="buildings" toggle="fac-on" :on="true">
			<p class="small mb-1" aria-live="polite">Showing <strong id="facCount">…</strong> <span id="facOf"></span></p>
			<div class="small db-my-muted mt-1">Kind</div>
			@foreach ($facilityDomains as $fd => $fdLabel)
				<label class="db-map-control-row" for="fac-d-{{ $fd }}">
					<input type="checkbox" id="fac-d-{{ $fd }}" data-domain="{{ $fd }}" data-label="{{ $fdLabel }}" data-mapshell-sub checked>
					<span>{{ $fdLabel }}</span>
					<span class="db-map-legend-dot ms-auto" data-category="{{ $loop->index }}" aria-hidden="true"></span>
				</label>
			@endforeach
			<label class="d-block small db-my-muted mt-2" for="facGroup">Group</label>
			<select id="facGroup" class="form-select form-select-sm mt-1"><option value="">All groups</option></select>
			<label class="d-block small db-my-muted mt-2" for="facAgency">Overseen by</label>
			<select id="facAgency" class="form-select form-select-sm mt-1"><option value="">Every agency</option></select>
			<label class="d-block small db-my-muted mt-2" for="facOp">Run by</label>
			<select id="facOp" class="form-select form-select-sm mt-1">
				<option value="">Anyone</option>
				<option value="Public">A public agency</option>
				<option value="Non-public">A non-profit or private operator</option>
			</select>
			<p class="db-mapshell-note" id="facNote"></p>
	</x-db.map-layer>
	@else
	<x-db.map-layer title="Facilities and program sites" icon="buildings">
			<p class="db-mapshell-note">The facilities layer is built with the monthly map tiles and is not in this month's build yet.</p>
	</x-db.map-layer>
	@endisset

	@isset($overlays['property'])
	<x-db.map-layer title="City-owned and leased property" icon="house-lock" toggle="prop-on">
			<div data-legend="property">
				@foreach ($propertyOwners as $po => $poLabel)
					<label class="db-map-control-row ps-4" for="prop-o-{{ $po }}">
						<input type="checkbox" id="prop-o-{{ $po }}" data-owner="{{ $po }}" data-mapshell-sub checked>
						<span>{{ $poLabel }}</span>
						{{-- a ring, not a dot: the facilities' kinds use the dots' colours --}}
						<span class="db-map-legend-ring ms-auto" data-ring-category="{{ [0, 1, 2, 5][$loop->index] }}" aria-hidden="true"></span>
					</label>
				@endforeach
				<label class="d-block small db-my-muted mt-2" for="propUse">Used for</label>
				<select id="propUse" class="form-select form-select-sm mt-1">
					<option value="">Any use</option>
					@foreach ($propertyUses as $pu => $puLabel)
						<option value="{{ $pu }}">{{ $puLabel }}</option>
					@endforeach
				</select>
				<p class="db-mapshell-note">DCAS's list of every lot the City owns or uses under a lease, with the agency using it and how.</p>
			</div>
	</x-db.map-layer>
	@else
	<x-db.map-layer title="City-owned and leased property" icon="house-lock">
			<p class="db-mapshell-note">The City's owned and leased property is built with the monthly map tiles and is not in this month's build yet.</p>
	</x-db.map-layer>
	@endisset


	<x-slot:about>
		<p><strong>Facilities and program sites</strong> are City Planning's
			<a href="https://data.cityofnewyork.us/d/ji82-xba5" target="_blank" rel="noopener">Facilities Database</a>:
			schools, libraries, parks, shelters, health sites, infrastructure and government offices, run by a public agency or by
			a non-profit or private operator under one. The counts beside the filters are counted from the same database;
			below street level the map thins crowded areas, so zoom in to see every site.</p>
		<p><strong>City-owned and leased property</strong> is DCAS and City Planning's
			<a href="https://data.cityofnewyork.us/d/fn4k-qyk2" target="_blank" rel="noopener">City Owned and Leased Property (COLP)</a>
			list: every lot the City owns, or uses under a lease, with the agency using it and how. DCAS updates it about every six
			months.</p>
		<p class="mb-0">Both are rebuilt with the map's monthly tiles.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('facMap')) return;
	var shell = DBMapShell.mount('fac'); var UI = DBMapShell.ui;
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary(), WHITE = THEME.white();
	var OVL = window.DB_OVERLAYS || {};
	var URLS = { counts: @json($countsUrl), find: @json($findUrl), facility: @json($facilityUrl), names: @json($namesUrl) };
	var DOMAINS = @json($facilitySource), OWNERS = @json($propertyOwners), USES = @json($propertyUses);
	var BOUNDARY_PAGES = @json($boundaryPages), WHATS_HERE = @json(route('map'));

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
	function whatsHere(ll) {
		return el('a', 'Everything at this place (What’s here) →', { href: WHATS_HERE + '#17/' + ll[1].toFixed(5) + '/' + ll[0].toFixed(5), class: 'small d-block mt-2' });
	}
	document.querySelectorAll('[data-category]').forEach(function (d) { d.style.background = THEME.category(+d.dataset.category); });
	document.querySelectorAll('[data-ring-category]').forEach(function (d) { d.style.borderColor = THEME.category(+d.dataset.ringCategory); });
	document.querySelectorAll('[data-swatch]').forEach(function (s) { s.style.borderColor = THEME.colour(s.dataset.swatch); s.style.backgroundColor = THEME.colour(s.dataset.swatch); });

	var map = new maplibregl.Map({
		container: 'facMap', style: DBBasemap.style(), center: [-73.94, 40.71], zoom: 10.6,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);
	var pick = { type: 'FeatureCollection', features: [] };
	shell.onClose(function () { if (map.getSource('fac-pick')) map.getSource('fac-pick').setData(pick); });
	function select(ll) { map.getSource('fac-pick').setData({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Point', coordinates: ll }, properties: {} }] }); }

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
		map.addSource('fac-pick', { type: 'geojson', data: pick });

		// ── City-owned and leased property: a lot's owner by colour, filtered by owner and use ──
		var propOn = false;
		if (OVL.property && DBBasemap.tileSource(map, 'db-ovl-property', OVL.property)) {
			var owner = ['match', ['get', 'owner']];
			Object.keys(OWNERS).forEach(function (k, i) { owner.push(k, THEME.category([0, 1, 2, 5][i])); });
			owner.push(THEME.colour('ct'));
			// a ring in its owner's colour, never a dot: the facilities are dots in the same palette
			map.addLayer({ id: 'db-ovl-colp', type: 'circle', source: 'db-ovl-property', 'source-layer': 'colp', layout: { visibility: 'none' },
				paint: { 'circle-radius': THEME.ring.radius, 'circle-color': WHITE, 'circle-opacity': THEME.ring.fill,
					'circle-stroke-color': owner, 'circle-stroke-width': THEME.ring.stroke } }, below);
			function propFilter() {
				var on = Object.keys(OWNERS).filter(function (k) { return document.getElementById('prop-o-' + k).checked; });
				var use = document.getElementById('propUse').value, f = ['all', ['in', ['get', 'owner'], ['literal', on]]];
				if (use) f.push(['==', ['get', 'category'], use]);
				map.setFilter('db-ovl-colp', f);
			}
			document.getElementById('prop-on').addEventListener('change', function () {
				propOn = this.checked;
				map.setLayoutProperty('db-ovl-colp', 'visibility', propOn ? 'visible' : 'none');
			});
			document.querySelectorAll('[data-owner], #propUse').forEach(function (b) { b.addEventListener('change', propFilter); });
			propFilter();
		}

		// ── facilities: the lead layer, coloured by domain; the counts come from the same database ──
		var facOn = !!(OVL.facilities && DBBasemap.tileSource(map, 'db-ovl-facilities', OVL.facilities)), counts = null;
		if (facOn) {
			var dom = ['match', ['get', 'domain']];
			Object.keys(DOMAINS).forEach(function (k, i) { dom.push(DOMAINS[k], THEME.category(i)); });
			dom.push(THEME.colour('ct'));
			map.addLayer({ id: 'db-ovl-facilities', type: 'circle', source: 'db-ovl-facilities', 'source-layer': 'facilities',
				paint: { 'circle-radius': THEME.point.radius, 'circle-color': dom, 'circle-opacity': THEME.point.opacity,
					'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } });
			var groupSel = document.getElementById('facGroup'), agencySel = document.getElementById('facAgency'), opSel = document.getElementById('facOp');
			function domainsOn() { return Object.keys(DOMAINS).filter(function (k) { return document.getElementById('fac-d-' + k).checked; }).map(function (k) { return DOMAINS[k]; }); }
			function fill(sel, items, keep) {
				var v = sel.value;
				while (sel.options.length > 1) sel.remove(1);
				items.forEach(function (it) { sel.appendChild(el('option', it[1], { value: it[0] })); });
				sel.value = keep && items.some(function (it) { return it[0] === v; }) ? v : '';
			}
			function apply() {
				var ds = domainsOn(), g = groupSel.value, a = agencySel.value, o = opSel.value;
				var f = ['all', ['in', ['get', 'domain'], ['literal', ds]]];
				if (g) f.push(['==', ['get', 'group'], g]);
				if (a) f.push(['==', ['get', 'agency'], a]);
				if (o) f.push(['==', ['get', 'op'], o]);
				map.setFilter('db-ovl-facilities', f);
				if (!counts) return;
				// the counts of exactly this filter, and the groups the chosen kinds hold
				var n = 0, total = 0, groups = {};
				counts.rows.forEach(function (r) {
					total += r[4];
					if (ds.indexOf(r[0]) < 0) return;
					groups[r[1]] = (groups[r[1]] || 0) + ((!a || r[2] === a) && (!o || r[3] === o) ? r[4] : 0);
					if ((!g || r[1] === g) && (!a || r[2] === a) && (!o || r[3] === o)) n += r[4];
				});
				document.getElementById('facCount').textContent = n.toLocaleString();
				document.getElementById('facOf').textContent = 'of ' + total.toLocaleString() + ' facilities';
				fill(groupSel, Object.keys(groups).filter(function (k) { return groups[k]; }).sort().map(function (k) { return [k, k.charAt(0) + k.slice(1).toLowerCase() + ' (' + groups[k].toLocaleString() + ')']; }), true);
			}
			fetch(URLS.counts).then(function (r) { return r.json(); }).then(function (d) {
				if (!d.available) throw new Error(d.reason);
				counts = d;
				fill(agencySel, d.agencies.map(function (x) { return [x.abbr, x.name + ' (' + x.n.toLocaleString() + ')']; }), false);
				document.getElementById('facNote').textContent = d.unplaced ? d.unplaced.toLocaleString() + ' facilities have no location in the database (or one outside the city) and are not on the map.' : '';
				apply();
			}).catch(function () {
				document.getElementById('facCount').textContent = 'facilities';
				document.getElementById('facNote').textContent = 'The facility counts could not be loaded. This is a problem with this page, not a statement about City facilities.';
			});
			document.getElementById('fac-on').addEventListener('change', function () { map.setLayoutProperty('db-ovl-facilities', 'visibility', this.checked ? 'visible' : 'none'); });
			document.querySelectorAll('[data-domain], #facGroup, #facAgency, #facOp').forEach(function (b) { b.addEventListener('change', apply); });
			apply();
		}
		map.addLayer({ id: 'fac-pick', type: 'circle', source: 'fac-pick',
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': PRIMARY, 'circle-opacity': THEME.ring.fill, 'circle-stroke-color': PRIMARY, 'circle-stroke-width': THEME.focus.line } });

		// ── a click: a facility, a City lot, or the districts there ──
		// the facility's tile feature, for the building's main address the tiles carry (built monthly, never looked
		// up on a click): the click passes it; a search pick finds it under the point once the map has moved there
		function tileFacility(uid) {
			if (!map.getSource('db-ovl-facilities')) return null;
			return (map.querySourceFeatures('db-ovl-facilities', { sourceLayer: 'facilities' }).filter(function (x) { return x.properties.uid === uid; })[0] || {}).properties || null;
		}
		function showFacility(uid, ll, tp) {
			select(ll);
			shell.open([el('h2', 'Facility', { class: 'h5 mb-1' }), el('p', 'Loading…', { class: 'db-my-muted small' })]);
			fetch(URLS.facility + encodeURIComponent(uid)).then(function (r) { return r.json(); }).then(function (d) {
				if (!d.available) throw new Error(d.reason);
				var bin = /^[1-5](?!000000)\d{6}$/.test(String(d.bin || '')) ? String(d.bin) : null, t = tp || tileFacility(uid) || {};
				shell.open([el('h2', d.facname || 'Facility', { class: 'h5 mb-1' }),
					el('div', [d.factype, d.facgroup].filter(Boolean).join(' · '), { class: 'db-my-muted small mb-2' }),
					facts([['Address', UI.address([d.address, d.city, d.zipcode].filter(Boolean).join(', '))], ['Run by', d.opname],
						['Overseen by', d.overagency], ['Capacity', +d.capacity > 0 ? d.capacity + (d.captype ? ' ' + d.captype : '') : null],
						['Building', bin ? UI.place(t.bldg_addr, bin, t.bldg_bbl || d.bbl, '/building/' + bin) : null]]),
					// its own page (Following plan §6d): the capital work at it, and Follow
					el('p', null, { class: 'mb-2' }).appendChild(el('a', 'The facility\u2019s page: capital work at it, and Follow', { href: '/facility/' + encodeURIComponent(uid) })).parentNode,
					whatsHere(ll)]);
			}).catch(function () { shell.open([el('p', 'This facility could not be loaded.', { class: 'text-danger small' })]); });
		}
		function showLot(p, ll) {
			select(ll);
			var bbl = /^\d{10}$/.test(String(p.bbl || '').replace(/\.0+$/, '')) ? String(p.bbl).replace(/\.0+$/, '') : null;
			shell.open([el('h2', p.name || UI.address(p.address) || 'City lot', { class: 'h5 mb-1' }),
				el('div', 'City-owned and leased property', { class: 'db-my-muted small mb-2' }),
				facts([['Used by', p.agency], ['Use', p.use], ['Category', USES[p.category] || p.category],
					['Owner', OWNERS[p.owner] || p.owner], ['Lease', p.leased === 'L' ? 'The City uses it under a lease' : null],
					['Disposition', p.disposition === 'D' ? 'The City may dispose of it' : null],
					['Lot', bbl ? UI.place(p.address, null, bbl) : UI.address(p.address)]]),
				bbl ? el('a', 'Who owns it →', { href: '/owner/' + bbl, class: 'small d-block' }) : null, whatsHere(ll)].filter(Boolean));
		}
		function clickable() { return ['db-ovl-facilities', 'db-ovl-colp'].filter(function (l) { return map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none'; }); }
		map.on('click', function (e) {
			var hit = map.queryRenderedFeatures(e.point, { layers: clickable() });
			var f = hit.find(function (h) { return h.layer.id === 'db-ovl-facilities'; }) || hit[0];
			if (f && f.layer.id === 'db-ovl-facilities') { showFacility(f.properties.uid, f.geometry.coordinates, f.properties); return; }
			if (f) { showLot(f.properties, f.geometry.coordinates); return; }
			shell.close();
		});
		map.on('mousemove', function (e) {
			map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: clickable() }).length ? 'pointer' : '';
		});

		// ── search: facilities by name (the database), and the built-in addresses, districts and coordinates ──
		var byName = {
			label: 'Facilities', icon: 'buildings',
			find: function (q) {
				if (q.length < 3) return [];
				return fetch(URLS.find + '?q=' + encodeURIComponent(q)).then(function (r) { return r.json(); }).then(function (d) {
					return (d.results || []).map(function (x) {
						return { label: x.name, sub: [x.type && x.type.charAt(0) + x.type.slice(1).toLowerCase(), UI.address(x.address)].filter(Boolean).join(' · '),
							go: function () { map.once('moveend', function () { map.once('idle', function () { showFacility(x.uid, [x.lng, x.lat]); }); }); map.flyTo({ center: [x.lng, x.lat], zoom: Math.max(map.getZoom(), 16), essential: true }); } };
					});
				}).catch(function () { return []; });
			}
		};
		DBMapSearch.attach({
			map: map, input: document.getElementById('facAddr'), list: document.getElementById('facSuggest'),
			providers: [byName], namesUrl: URLS.names,
			onDistrict: function (code, id, name, bbox) {
				var box = document.getElementById('fac-bnd-' + code);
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
