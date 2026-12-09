@extends('layout')

@section('head')
	{{-- Signed in only, as every map for now (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/buildings-lots (MapPage::buildingsLots; owner, 2026-11-19; docs/MAPS-DESIGN.md §6 row 5), in the one map
     frame (<x-db.map-shell>). Every tax lot, as a point at its PLUTO location, coloured by one fact and filtered by
     the rest. The points are monthly tiles from Databook's own PLUTO copy (maptiles.OVERLAYS["lotfacts"]) and thin
     when zoomed out; the counts read the same copy (/get/map/lots/stats), so they are exact for any filter, city-wide
     or in view. Every value on the page comes from those two. --}}
<x-db.map-shell id="lot" :boundary-on="[$defaultBoundary]" title="Buildings & Lots" icon="building"
	purpose="Every tax lot in the city: what is on it, how old and tall it is, how many homes it holds, what it is worth and who owns it.">
	<x-slot:search>
		<form class="db-map-search" id="lotSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="lotAddr" type="text" placeholder="Address, owner, neighborhood, district…" aria-label="Search the map: an address, an owner's name, a neighborhood or district" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="lotSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	@isset($overlays['lotfacts'])
	<x-db.map-layer title="Tax lots" icon="building" toggle="lot-on" :on="true">
			<p class="small mb-1" aria-live="polite" id="lotCount">…</p>
			<label class="db-map-control-row" for="lot-view">
				<input type="checkbox" id="lot-view" data-mapshell-sub>
				<span>Count only what is in view</span>
			</label>
			<label class="d-block small db-my-muted mt-2" for="lotColour">Colour by</label>
			<select id="lotColour" class="form-select form-select-sm mt-1">
				<option value="landuse">Land use</option>
				<option value="year">Year built</option>
				<option value="floors">Floors</option>
				<option value="units">Homes (residential units)</option>
				<option value="value">Assessed value</option>
			</select>
			<div class="db-mapshell-key" id="lotKey"></div>

			<details class="db-mapshell-group mt-2">
				<summary>Land use <span data-mapshell-count></span></summary>
				<div>
					@foreach ($landUse as $lu => [$luLabel, $luColour])
						<label class="db-map-control-row" for="lot-lu-{{ $lu }}">
							<input type="checkbox" id="lot-lu-{{ $lu }}" data-landuse="{{ $lu }}">
							<span>{{ $luLabel }}</span>
							<span class="db-map-legend-fill ms-auto" style="background:{{ $luColour }}; border-color:{{ $luColour }};"></span>
						</label>
					@endforeach
					<p class="db-mapshell-note">None ticked: every land use.</p>
				</div>
			</details>
			<details class="db-mapshell-group">
				<summary>Owner <span data-mapshell-count></span></summary>
				<div>
					@foreach ($lotOwners as $lo => $loLabel)
						<label class="db-map-control-row" for="lot-o-{{ $lo }}">
							<input type="checkbox" id="lot-o-{{ $lo }}" data-owner="{{ $lo }}">
							<span>{{ $loLabel }}</span>
						</label>
					@endforeach
					<p class="db-mapshell-note">None ticked: every owner. PLUTO records the owner's type, not who it is; the lot's page says who.</p>
				</div>
			</details>
			<label class="d-block small db-my-muted mt-2" for="lotYear">Built</label>
			<select id="lotYear" class="form-select form-select-sm mt-1">
				<option value="">Any year</option>
				<option value="-1900">Before 1900</option>
				<option value="1900-1945">1900 to 1945</option>
				<option value="1946-1979">1946 to 1979</option>
				<option value="1980-2009">1980 to 2009</option>
				<option value="2010-">2010 or later</option>
			</select>
			<label class="d-block small db-my-muted mt-2" for="lotFloors">Floors</label>
			<select id="lotFloors" class="form-select form-select-sm mt-1">
				<option value="">Any height</option>
				<option value="3">3 or more</option>
				<option value="6">6 or more</option>
				<option value="13">13 or more</option>
				<option value="30">30 or more</option>
			</select>
			<label class="d-block small db-my-muted mt-2" for="lotUnits">Homes</label>
			<select id="lotUnits" class="form-select form-select-sm mt-1">
				<option value="">Any</option>
				<option value="1">1 or more</option>
				<option value="6">6 or more</option>
				<option value="50">50 or more</option>
				<option value="200">200 or more</option>
			</select>
			<label class="d-block small db-my-muted mt-2" for="lotZone">Zoning</label>
			<select id="lotZone" class="form-select form-select-sm mt-1">
				<option value="">Any district</option>
				<option value="R">Residence (R)</option>
				<option value="C">Commercial (C)</option>
				<option value="M">Manufacturing (M)</option>
				<option value="P">Park (P)</option>
			</select>
			<p class="db-mapshell-note" id="lotNote"></p>
	</x-db.map-layer>
	@else
	<x-db.map-layer title="Tax lots" icon="building">
			<p class="db-mapshell-note">The tax lots are built with the monthly map tiles and are not in this month's build yet.</p>
	</x-db.map-layer>
	@endisset

	{{-- Landlord portfolios (owner, 2026-11-19: "a view of Buildings & Lots"): a landlord's buildings, ringed on the map.
	     The portfolio is NYCDB's (HPD registrations), the owner page's (/get/owner/{bbl}); a name a search picks is
	     PLUTO's tax-record spelling, which reaches the portfolio through one of its lots. --}}
	<x-db.map-layer title="Landlord portfolios" icon="briefcase" toggle="lot-pf">
		<p class="db-mapshell-note mt-0" id="pfHint">Search an owner's name above, or click a lot and choose "Show this landlord's portfolio".</p>
		<div id="pfCard" aria-live="polite"></div>
	</x-db.map-layer>

	<x-slot:about>
		<p>Every lot is City Planning's <a href="https://www.nyc.gov/site/planning/data-maps/open-data/dwn-pluto-mappluto.page" target="_blank" rel="noopener">PLUTO</a>,
			as Databook's building pages read it: one point per tax lot at its PLUTO location, with its land use, building class, year
			built, floors, residential units, building and lot area, zoning district, assessed value and owner type.</p>
		<p>The counts beside the filters are counted from the same copy, so they are exact for any filter; the map thins the lots when
			zoomed out, so zoom in to see every one. A year of 0 in PLUTO means not recorded, and such a lot is left out of the year
			filters and colours.</p>
		<p><strong>Landlord portfolios</strong> are NYCDB's owner portfolios: buildings linked by their owners' HPD registration contacts (a managing agent links none; the buildings it manages are its management portfolio, on each building's page), the same as each
			portfolio's own page. A search finds owner names as the tax records spell them in PLUTO: a name is not an owner (two can share
			one, and one owner can spell itself many ways), so a name leads to the landlord portfolio of one of its lots, or, where none is
			registered, to the lots under that exact name.</p>
		<p class="mb-0">PLUTO records an owner's type (City, other public, private, tax-exempt), not the owner: a lot's page says who
			owns it. It is rebuilt with the map's monthly tiles.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('lotMap')) return;
	var shell = DBMapShell.mount('lot'); var UI = DBMapShell.ui;
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary(), WHITE = THEME.white();
	var OVL = window.DB_OVERLAYS || {}, LAND_USE = @json($landUse), OWNERS = @json($lotOwners);
	var PF = { find: @json($ownersFindUrl), lots: @json($ownerLotsUrl), owner: @json($ownerUrl) };
	var STATS = @json($statsUrl), NAMES = @json($namesUrl), BOUNDARY_PAGES = @json($boundaryPages), WHATS_HERE = @json(route('map'));
	var css = getComputedStyle(document.documentElement);
	function token(n) { return css.getPropertyValue(n).trim(); }
	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}
	function num(v) { return v == null ? '—' : Number(v).toLocaleString(); }
	function money(v) { return v == null ? '—' : DBChart.money(v); }
	document.querySelectorAll('[data-swatch]').forEach(function (s) { s.style.borderColor = THEME.colour(s.dataset.swatch); s.style.backgroundColor = THEME.colour(s.dataset.swatch); });

	// one hue, light to dark, from the design tokens (as the City Council map's): the steps of an ordered measure
	function hex(c) { var m = /^#?([0-9a-f]{6})$/i.exec(c.trim()); return m ? [0, 2, 4].map(function (i) { return parseInt(m[1].substr(i, 2), 16); }) : [200, 210, 225]; }
	var LO = hex(token('--db-navy-100')), HI = hex(token('--db-navy-900'));
	// from a fifth of the way along: the lightest token is too close to white to read as a dot on the basemap
	function ramp(n) { return Array.from({ length: n }, function (_, i) { var t = 0.22 + 0.78 * (n === 1 ? 1 : i / (n - 1)); return '#' + LO.map(function (v, k) { return ('0' + Math.round(v + (HI[k] - v) * t).toString(16)).slice(-2); }).join(''); }); }
	var GREY = token('--db-gray-300');
	// each ordered measure: its tile property, the class breaks and their labels
	var MEASURES = {
		year: { prop: 'year', breaks: [1900, 1946, 1980, 2010], labels: ['Before 1900', '1900 to 1945', '1946 to 1979', '1980 to 2009', '2010 or later'] },
		floors: { prop: 'floors', breaks: [3, 6, 13, 30], labels: ['1 or 2', '3 to 5', '6 to 12', '13 to 29', '30 or more'] },
		units: { prop: 'units', breaks: [1, 6, 50, 200], labels: ['None', '1 to 5', '6 to 49', '50 to 199', '200 or more'] },
		// the class labels are written from the breaks by the one money formatter, never typed
		value: { prop: 'value', breaks: [500000, 1000000, 5000000, 25000000], labels: null }
	};

	(function (M) { var b = M.breaks; M.labels = ['Under ' + money(b[0])].concat(b.slice(1).map(function (x, i) { return money(b[i]) + ' to ' + money(x); }), [money(b[b.length - 1]) + ' or more']); })(MEASURES.value);
	var map = new maplibregl.Map({
		container: 'lotMap', style: DBBasemap.style(), center: [-73.96, 40.72], zoom: 12.5,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);
	var FC0 = { type: 'FeatureCollection', features: [] };
	shell.onClose(function () { if (map.getSource('lot-pick')) map.getSource('lot-pick').setData(FC0); });

	map.on('load', function () {
		var sets = {};
		document.querySelectorAll('[data-boundary]').forEach(function (box) {
			var code = box.dataset.boundary;
			sets[code] = DBBasemap.boundary(map, code);
			if (!sets[code]) { box.closest('label').hidden = true; return; }
			if (box.checked) sets[code].show(true);
			box.addEventListener('change', function () { sets[code].show(box.checked); });
		});
		map.addSource('lot-pick', { type: 'geojson', data: FC0 });
		if (!(OVL.lotfacts && DBBasemap.tileSource(map, 'db-ovl-lotfacts', OVL.lotfacts))) return;
		map.addLayer({ id: 'lot-pts', type: 'circle', source: 'db-ovl-lotfacts', 'source-layer': 'lotfacts',
			paint: { 'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, 1.4, 13, 2.6, 16, 6],
				'circle-opacity': THEME.point.opacity, 'circle-stroke-color': WHITE, 'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 13, 0, 15, 1] } });
		map.addLayer({ id: 'lot-pick', type: 'circle', source: 'lot-pick',
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': PRIMARY, 'circle-opacity': THEME.ring.fill, 'circle-stroke-color': PRIMARY, 'circle-stroke-width': THEME.focus.line } });

		// ── colour: land use in the City's own colours, an ordered measure in steps of one hue ──
		var keyEl = document.getElementById('lotKey');
		function colour() {
			var by = document.getElementById('lotColour').value, rows = [];
			if (by === 'landuse') {
				var m = ['match', ['get', 'landuse']];
				Object.keys(LAND_USE).forEach(function (k) { m.push(k, LAND_USE[k][1]); rows.push([LAND_USE[k][1], LAND_USE[k][0]]); });
				m.push(GREY);
				map.setPaintProperty('lot-pts', 'circle-color', m);
			} else {
				var M = MEASURES[by], c = ramp(M.labels.length), step = ['step', ['to-number', ['get', M.prop], -1], c[0]];
				M.breaks.forEach(function (b, i) { step.push(b, c[i + 1]); });
				map.setPaintProperty('lot-pts', 'circle-color', ['case', ['has', M.prop], step, GREY]);
				rows = M.labels.map(function (l, i) { return [c[i], l]; });
				rows.push([GREY, 'Not recorded']);
			}
			keyEl.replaceChildren.apply(keyEl, rows.map(function (r) {
				var row = el('div', null, { class: 'db-map-legend-row' }), sw = el('span', null, { class: 'db-map-legend-fill' });
				sw.style.background = r[0]; sw.style.borderColor = r[0]; row.appendChild(sw); row.appendChild(document.createTextNode(r[1])); return row;
			}));
		}

		// ── filters: one set of choices, drawn by MapLibre and counted by the api, so the two agree ──
		function choices() {
			var lus = Array.prototype.map.call(document.querySelectorAll('[data-landuse]:checked'), function (b) { return b.dataset.landuse; });
			var owners = Array.prototype.map.call(document.querySelectorAll('[data-owner]:checked'), function (b) { return b.dataset.owner; });
			var yr = document.getElementById('lotYear').value.split('-');
			return { lus: lus, owners: owners, ymin: yr[0] ? +yr[0] : null, ymax: yr.length > 1 && yr[1] ? +yr[1] - (yr[0] ? 0 : 1) : null,
				fmin: +document.getElementById('lotFloors').value || null, umin: +document.getElementById('lotUnits').value || null,
				zone: document.getElementById('lotZone').value };
		}
		function filter(c) {
			var f = ['all'];
			if (c.lus.length) f.push(['in', ['get', 'landuse'], ['literal', c.lus]]);
			if (c.owners.length) f.push(['in', ['coalesce', ['get', 'owner'], 'U'], ['literal', c.owners]]);
			if (c.ymin != null) f.push(['>=', ['to-number', ['get', 'year'], 0], c.ymin]);
			if (c.ymax != null) f.push(['all', ['has', 'year'], ['<=', ['to-number', ['get', 'year'], 0], c.ymax]]);
			if (c.fmin) f.push(['>=', ['to-number', ['get', 'floors'], 0], c.fmin]);
			if (c.umin) f.push(['>=', ['to-number', ['get', 'units'], 0], c.umin]);
			if (c.zone) f.push(['==', ['slice', ['coalesce', ['get', 'zone'], ''], 0, 1], c.zone]);
			map.setFilter('lot-pts', f.length > 1 ? f : null);
		}
		var countEl = document.getElementById('lotCount'), seq = 0;
		function count(c) {
			var q = [];
			if (c.lus.length) q.push('lu=' + c.lus.join(','));
			if (c.owners.length) q.push('owner=' + c.owners.join(','));
			if (c.ymin != null) q.push('ymin=' + c.ymin);
			if (c.ymax != null) q.push('ymax=' + c.ymax);
			if (c.fmin) q.push('fmin=' + c.fmin);
			if (c.umin) q.push('umin=' + c.umin);
			if (c.zone) q.push('zone=' + c.zone);
			var inView = document.getElementById('lot-view').checked;
			if (inView) { var b = map.getBounds(); q.push('bbox=' + [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map(function (v) { return v.toFixed(5); }).join(',')); }
			var mine = ++seq;
			fetch(STATS + (q.length ? '?' + q.join('&') : '')).then(function (r) { return r.json(); }).then(function (d) {
				if (mine !== seq) return;
				if (!d.available) throw new Error(d.reason);
				countEl.replaceChildren(el('strong', num(d.lots)), document.createTextNode(' lots' + (inView ? ' in view' : '') + ': ' + num(d.units) + ' homes, ' + num(d.area) + ' square feet of building.'));
				document.getElementById('lotNote').textContent = d.pluto_version ? 'PLUTO version ' + d.pluto_version + '.' : '';
			}).catch(function () { if (mine === seq) countEl.textContent = 'The lot counts could not be loaded right now.'; });
		}
		function apply() { var c = choices(); filter(c); count(c); }
		document.getElementById('lotColour').addEventListener('change', colour);
		document.querySelectorAll('[data-landuse], [data-owner], #lotYear, #lotFloors, #lotUnits, #lotZone, #lot-view').forEach(function (b) { b.addEventListener('change', apply); });
		map.on('moveend', function () { if (document.getElementById('lot-view').checked) count(choices()); });
		colour(); apply();

		// ── a click: the lot's facts, who owns it, and everything at the place ──
		var OWNER = Object.assign({}, OWNERS);
		map.on('click', function (e) {
			var f = map.queryRenderedFeatures([[e.point.x - 4, e.point.y - 4], [e.point.x + 4, e.point.y + 4]], { layers: ['lot-pts'] })[0];
			if (!f) { shell.close(); return; }
			showLot(f);
		});
		function showLot(f) {
			var p = f.properties, ll = f.geometry.coordinates;
			map.getSource('lot-pick').setData({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: f.geometry, properties: {} }] });
			// compact (owner, 2026-11-19: no scroll): the four figures as tiles, the rest two to a row
			var tiles = UI.stats([[p.units != null ? num(p.units) : null, 'homes' + (p.units_total != null && p.units_total !== p.units ? ' (' + num(p.units_total) + ' units)' : '')],
				[p.floors, 'floors'], [p.year, 'built'], [p.value != null ? money(p.value) : null, 'assessed']]);
			var dl = UI.facts([['Use', LAND_USE[p.landuse] ? LAND_USE[p.landuse][0] : p.landuse], ['Class', p.class], ['Zoning', p.zone],
				['Owner', OWNER[p.owner || 'U']], ['Building', p.area != null ? num(p.area) + ' sq ft' : null], ['Lot', p.lot_area != null ? num(p.lot_area) + ' sq ft' : null]]);
			shell.open([el('h2', UI.placeLabel(p.address, null, p.bbl), { class: 'h5 mb-1' }), el('div', 'Tax lot · ' + UI.placeIds(null, p.bbl), { class: 'db-place-ids mb-1' }), tiles, dl,
				el('a', 'Who owns it →', { href: '/owner/' + p.bbl, class: 'small d-block' }),
				pfButton(p.bbl),
				el('a', 'Everything at this place (What’s here) →', { href: WHATS_HERE + '#17/' + ll[1].toFixed(5) + '/' + ll[0].toFixed(5), class: 'small d-block mt-1' })]);
		}
		// ?select=lot:<bbl> (a building page's Open in Maps, which opens the map on the lot's own position): the lot is
		// the one of that BBL in the tiles loaded there, once the map has loaded them. ⚠ The SOURCE's features, not the
		// rendered ones: a lot the reader's filter hides was never found (review 2026-11-20 L19)
		function arriveAtLot(bbl) {
			function find() {
				var f = map.querySourceFeatures('db-ovl-lotfacts', { sourceLayer: 'lotfacts' }).filter(function (x) { return String(x.properties.bbl) === bbl; })[0];
				if (f) showLot(f);
			}
			if (map.loaded() && map.areTilesLoaded()) find(); else map.once('idle', find);
		}
		map.on('mousemove', function (e) { map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: ['lot-pts'] }).length ? 'pointer' : ''; });
		// the group's switch (the Tax lots group, toggle "lot-on") shows and hides the lots
		var lotOn = document.getElementById('lot-on');
		if (lotOn) lotOn.addEventListener('change', function () { if (map.getLayer('lot-pts')) map.setLayoutProperty('lot-pts', 'visibility', lotOn.checked ? 'visible' : 'none'); });

		// ── Landlord portfolios: a landlord's buildings, ringed, the map fitted to them ──
		map.addSource('lot-pf', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
		map.addLayer({ id: 'lot-pf', type: 'circle', source: 'lot-pf', layout: { visibility: 'none' },
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': THEME.white(), 'circle-opacity': THEME.ring.fill,
				'circle-stroke-color': THEME.projectKind('capacity'), 'circle-stroke-width': THEME.ring.stroke } });
		var pfOn = document.getElementById('lot-pf'), pfCard = document.getElementById('pfCard');
		pfOn.addEventListener('change', function () { map.setLayoutProperty('lot-pf', 'visibility', pfOn.checked ? 'visible' : 'none'); });
		function pfDraw(points) {
			var feats = points.filter(function (b) { return b.lat != null && b.lng != null; }).map(function (b) {
				return { type: 'Feature', geometry: { type: 'Point', coordinates: [b.lng, b.lat] }, properties: { bbl: b.bbl, address: b.address || '' } };
			});
			map.getSource('lot-pf').setData({ type: 'FeatureCollection', features: feats });
			if (!pfOn.checked) { pfOn.checked = true; pfOn.dispatchEvent(new Event('change', { bubbles: true })); }
			if (feats.length) {
				var xs = feats.map(function (f) { return f.geometry.coordinates[0]; }), ys = feats.map(function (f) { return f.geometry.coordinates[1]; });
				map.fitBounds([[Math.min.apply(null, xs), Math.min.apply(null, ys)], [Math.max.apply(null, xs), Math.max.apply(null, ys)]], { padding: 60, maxZoom: 16, essential: true });
			}
			return feats.length;
		}
		function pfFacts(rows) {
			var dl = el('dl', null, { class: 'small mb-2' });
			rows.forEach(function (r) { if (r[1] == null || r[1] === '') return; dl.appendChild(el('dt', r[0], { class: 'db-my-muted fw-normal' })); dl.appendChild(el('dd', String(r[1]), { class: 'mb-1' })); });
			return dl;
		}
		// the portfolio's card sits in its group and opens in the info panel
		function pfShow(nodes) {
			pfCard.replaceChildren.apply(pfCard, nodes);
			document.getElementById('pfHint').hidden = true;
			shell.open(nodes.map(function (n) { return n.cloneNode(true); }));
		}
		// a landlord's portfolio through any of its lots; where NYCDB has none, the lots under the tax records' name
		function showPortfolio(bbl, name) {
			pfShow([el('p', 'Loading the portfolio…', { class: 'small db-my-muted' })]);
			fetch(PF.owner + encodeURIComponent(bbl)).then(function (r) { return r.json(); }).then(function (o) {
				if (!o.available) throw new Error(o.reason);
				if (!o.found) {
					if (name) return showNameGroup(name, true);
					pfShow([el('p', 'No landlord portfolio is registered with HPD for this lot.', { class: 'small db-my-muted' })]);
					return;
				}
				var t = o.totals || {}, ll = o.landlord || {}, all = o.buildings || [], drawn = pfDraw(all);
				pfShow([el('h2', UI.name(ll.corp || ll.head_officer) || 'Landlord portfolio', { class: 'h5 mb-1' }),
					el('div', 'Landlord portfolio (HPD registrations, NYCDB)', { class: 'db-my-muted small mb-2' }),
					pfFacts([['Buildings', num(t.buildings)],
						['Homes', t.units != null ? num(t.units) + (t.units_known < t.buildings ? ' (known for ' + num(t.units_known) + ' buildings)' : '') : null],
						['Open HPD violations', num(t.open_violations)], ['Evictions', num(t.evictions)],
						['On the map', drawn < all.length ? num(drawn) + ' of ' + num(all.length) + ' (the rest have no location)' : null]]),
					el('a', 'The portfolio’s page: every building, violations over time →', { href: '/owner/' + bbl, class: 'small d-block' })]);
			}).catch(function () { pfShow([el('p', 'The portfolio could not be loaded (NYCDB).', { class: 'small text-danger' })]); });
		}
		function showNameGroup(name, noPortfolio) {
			return fetch(PF.lots + '?name=' + encodeURIComponent(name)).then(function (r) { return r.json(); }).then(function (d) {
				if (!d.available) throw new Error(d.reason);
				// the group's totals are the api's, over every lot: a sum over the capped list read as the group's homes
				// (review 2026-11-20 L16); only the map is capped, and says so
				var drawn = pfDraw(d.lots);
				pfShow([el('h2', UI.name(name), { class: 'h5 mb-1' }),
					el('div', 'Lots under this name in the tax records (PLUTO)' + (noPortfolio ? '; no landlord portfolio is registered with HPD for them' : ''), { class: 'db-my-muted small mb-2' }),
					pfFacts([['Lots', num(d.lots_total) + (d.capped ? ' (the map shows the first ' + num(d.lots.length) + ', most homes first)' : '')], ['Homes', num(d.units_total)],
						['On the map', drawn < d.lots.length ? num(drawn) + ' (the rest have no location)' : null]]),
					el('p', 'A name is not an owner: other owners may share it, and this owner may spell itself other ways.', { class: 'small db-my-muted mb-0' })]);
			}).catch(function () { pfShow([el('p', 'The lots could not be loaded.', { class: 'small text-danger' })]); });
		}
		function pfButton(bbl) {
			var b = el('button', 'Show this landlord’s portfolio', { type: 'button', class: 'btn btn-sm btn-outline-primary mt-2' });
			b.addEventListener('click', function () { showPortfolio(bbl, null); });
			return b;
		}
		var byOwner = {
			label: 'Owners (as the tax records name them)', icon: 'briefcase',
			find: function (q) {
				if (q.length < 3) return [];
				return fetch(PF.find + '?q=' + encodeURIComponent(q)).then(function (r) { return r.json(); }).then(function (d) {
					return (d.results || []).map(function (x) {
						return { label: UI.name(x.name), sub: num(x.lots) + ' lot' + (x.lots === 1 ? '' : 's') + (x.units ? ' · ' + num(x.units) + ' homes' : ''),
							go: function () { showPortfolio(x.bbl, x.name); } };
					});
				}).catch(function () { return []; });
			}
		};

		DBMapSearch.attach({
			map: map, input: document.getElementById('lotAddr'), list: document.getElementById('lotSuggest'), providers: [byOwner], namesUrl: NAMES,
			// arriving from a building page (lot:<bbl>) or an owner page (portfolio:<bbl>): MapPage::themeHref
			select: { lot: arriveAtLot, portfolio: function (bbl) { showPortfolio(bbl, null); } },
			onDistrict: function (code, id, name, bbox) {
				var box = document.getElementById('lot-bnd-' + code);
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
