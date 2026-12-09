@extends('layout')

@section('head')
	{{-- Signed in only, as every map for now (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/city-council (MapPage::cityCouncil; owner, 2026-11-19: "the home for city council reps and their staff";
     docs/MAPS-DESIGN.md §6 row 4), in the one map frame (<x-db.map-shell>). Its lead layer is the 51 council
     districts coloured by a measure: this fiscal year's discretionary funding (modules/yourplace, the same terms as a
     resident's /my/place) or the capital programme (capital_program_stats, in the district pages' own words). A
     district's panel: its member, its money, the community boards inside it with their budget requests, and what
     residents ask 311. Every figure comes from /get/map/council and the endpoints it names. --}}
<x-db.map-shell id="ccm" :boundary-on="[]" :boundary-except="['cc']" title="City Council" icon="people"
	purpose="The 51 council districts: who represents each, the discretionary funding it gives this year, the capital projects in it, and what its residents and community boards ask for.">
	<x-slot:search>
		<form class="db-map-search" id="ccmSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="ccmAddr" type="text" placeholder="Council member, district, address…" aria-label="Search the map: a council member, a district, an address" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="ccmSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	<x-db.map-layer title="Council districts" icon="people" toggle="ccm-on" :on="true">
		<label class="d-block small db-my-muted" for="ccmMeasure">Colour the districts by</label>
		<select id="ccmMeasure" class="form-select form-select-sm mt-1">
			<option value="disc">Discretionary funding this fiscal year</option>
			<option value="planned">Capital: planned commitments</option>
			<option value="projects">Capital: projects in the district</option>
		</select>
		<div class="db-mapshell-key" id="ccmKey" aria-live="polite"></div>
		<div class="small db-my-muted mt-2">Highest</div>
		<ol class="db-ccm-rank" id="ccmRank"></ol>
		<p class="db-mapshell-note" id="ccmNote"></p>
	</x-db.map-layer>

	<x-db.map-layer title="Capital projects" icon="bank" toggle="ccm-capital">
		<div class="db-map-legend-row small"><span class="db-map-legend-dot" style="background:var(--db-primary);"></span>A capital project, where the City publishes a location</div>
		<p class="db-mapshell-note" id="ccmCapitalNote" hidden></p>
	</x-db.map-layer>


	<x-slot:about>
		<p><strong>Discretionary funding</strong> is the City Council's discretionary awards for the latest fiscal year, as
			<a href="https://github.com/BetaNYC/New-York-City-Budget" target="_blank" rel="noopener">BetaNYC compiles them</a>
			from the Council's own schedules, counted as a resident's own page counts them: every award that names the district.
			Awards that name no district (citywide or borough-wide initiatives) belong to none and are counted apart.</p>
		<p><strong>The capital programme</strong> is the City's Capital Commitment Plan as each district's page shows it: the
			projects in the district and their planned commitments.</p>
		<p><strong>Community boards</strong> are their community districts; a board's budget requests are the City's latest
			<a href="https://data.cityofnewyork.us/d/vn4m-mk4t" target="_blank" rel="noopener">Register of Community Board Budget Requests</a>.
			<strong>311</strong> is NYC Open Data's
			<a href="https://data.cityofnewyork.us/d/erm2-nwe9" target="_blank" rel="noopener">311 Service Requests</a>, read live.</p>
		<p class="mb-0">Members are the Council's own list.</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('ccmMap')) return;
	var shell = DBMapShell.mount('ccm'); var UI = DBMapShell.ui;
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary(), WHITE = THEME.white();
	var URLS = { council: @json($councilUrl), overlaps: @json($overlapsUrl), requests: @json($requestsUrl),
		r311: @json($requests311Url), capital: @json($capitalUrl), names: @json($namesUrl) };
	var BOUNDARY_PAGES = @json($boundaryPages), CC_NAME = @json($ccNames), CC_HREF = @json($ccHrefs);
	var css = getComputedStyle(document.documentElement);
	function token(n) { return css.getPropertyValue(n).trim(); }

	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}
	function money(v) { return v == null ? '—' : DBChart.money(v); }
	function ccHref(id) { return CC_HREF[id] || '#'; }
	// one hue, light to dark, from the design tokens: the ramp's ends are --db-navy-100 and --db-navy-900
	function hex(c) { var m = /^#?([0-9a-f]{6})$/i.exec(c.trim()); return m ? [0, 2, 4].map(function (i) { return parseInt(m[1].substr(i, 2), 16); }) : [200, 210, 225]; }
	var LO = hex(token('--db-navy-100')), HI = hex(token('--db-navy-900'));
	var RAMP = [0, 0.25, 0.5, 0.75, 1].map(function (t) {
		return '#' + LO.map(function (v, i) { return ('0' + Math.round(v + (HI[i] - v) * t).toString(16)).slice(-2); }).join('');
	});
	document.querySelectorAll('[data-swatch]').forEach(function (s) { s.style.borderColor = THEME.colour(s.dataset.swatch); s.style.backgroundColor = THEME.colour(s.dataset.swatch); });

	var MEASURES = {
		disc: { label: 'Discretionary funding', value: function (d) { return d.discretionary ? d.discretionary.amount : null; }, fmt: money },
		planned: { label: 'Planned commitments', value: function (d) { return d.capital ? d.capital.planned_usd : null; }, fmt: money },
		projects: { label: 'Projects in the district', value: function (d) { return d.capital ? d.capital.projects : null; }, fmt: function (v) { return v == null ? '—' : v.toLocaleString(); } }
	};

	var map = new maplibregl.Map({
		container: 'ccmMap', style: DBBasemap.style(), center: [-73.94, 40.70], zoom: 10.2,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);

	// DATA_FAILED: the figures could not be loaded; DATA null and not failed: not arrived yet. Neither, nor a part
	// the api names in `incomplete`, is "Member not listed" or a district with no money (review 2026-11-20 M9).
	var DATA = null, DATA_FAILED = false, BY = {}, cc = null, focus = null, openId = null;
	shell.onClose(function () { openId = null; if (map.getLayer('ccm-focus')) map.setFilter('ccm-focus', ['==', ['get', 'district_id'], '']); });
	function missing(part) { return !DATA || (DATA.incomplete || []).indexOf(part) > -1; }

	function paint() {
		if (!DATA || !cc || !map.getLayer(cc.fill)) return;
		var m = MEASURES[document.getElementById('ccmMeasure').value];
		var vals = DATA.districts.map(m.value).filter(function (v) { return v != null; }).sort(function (a, b) { return a - b; });
		// five classes by rank (quantiles), so a few large districts do not wash the rest into one colour
		var cuts = [0.2, 0.4, 0.6, 0.8].map(function (q) { return vals[Math.min(vals.length - 1, Math.floor(q * vals.length))]; });
		function cls(v) { var i = 0; while (i < cuts.length && v >= cuts[i]) i++; return i; }
		var expr = ['match', ['get', 'district_id']];
		DATA.districts.forEach(function (d) { var v = m.value(d); expr.push(d.id, v == null ? token('--db-gray-200') : RAMP[cls(v)]); });
		expr.push(token('--db-gray-200'));
		map.setPaintProperty(cc.fill, 'fill-color', expr);
		map.setPaintProperty(cc.fill, 'fill-opacity', 0.55);
		// the key: each class's range, from the payload
		var key = document.getElementById('ccmKey'), lo = vals[0];
		key.replaceChildren.apply(key, RAMP.map(function (c, i) {
			var row = el('div', null, { class: 'db-map-legend-row' }), sw = el('span', null, { class: 'db-map-legend-fill' });
			sw.style.background = c; sw.style.borderColor = c;
			var a = i === 0 ? lo : cuts[i - 1], b = i < cuts.length ? cuts[i] : vals[vals.length - 1];
			row.appendChild(sw); row.appendChild(document.createTextNode(m.fmt(a) + (i < cuts.length ? ' to under ' + m.fmt(b) : ' to ' + m.fmt(b))));
			return row;
		}));
		// the ranking: the ten highest, each opens its district
		var top = DATA.districts.filter(function (d) { return m.value(d) != null; }).sort(function (a, b) { return m.value(b) - m.value(a); }).slice(0, 10);
		var rank = document.getElementById('ccmRank');
		rank.replaceChildren.apply(rank, top.map(function (d) {
			var li = el('li'), b = el('button', null, { type: 'button', class: 'db-ccm-rank-btn' });
			b.appendChild(el('span', 'District ' + d.id + (d.member ? ' · ' + d.member : '')));
			b.appendChild(el('span', m.fmt(m.value(d)), { class: 'db-ccm-rank-v' }));
			b.addEventListener('click', function () { openDistrict(d.id, true); });
			li.appendChild(b); return li;
		}));
	}

	function section(title) { var s = el('div', null, { class: 'db-wh-section' }); s.appendChild(el('h3', title, { class: 'db-wh-h' })); return s; }
	function row(label, value) {
		var n = el('div', null, { class: 'db-wh-row' });
		n.appendChild(el('span', label, { class: 'db-wh-label' }));
		n.appendChild(typeof value === 'string' ? el('span', value) : value);
		return n;
	}
	var bboxes = null;
	function openDistrict(id, fly) {
		var d = BY[id] || { id: id };
		openId = id;
		map.setFilter('ccm-focus', ['==', ['get', 'district_id'], id]);
		if (fly && bboxes && bboxes[id]) { var b = bboxes[id]; map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 40, essential: true }); }
		var head = el('h2', CC_NAME[id] || id, { class: 'h5 mb-1' });
		var notRead = DATA_FAILED ? 'could not be loaded' : 'loading…';
		var sub = el('div', d.member ? 'Council member ' + d.member
			: missing('members') ? 'Council member ' + (DATA ? 'could not be loaded' : notRead) : 'Member not listed', { class: 'db-my-muted small mb-2' });
		// a tile whose part did not load says so; a dash is only "none on record"
		function tile(part, has, v) { return has ? v : missing(part) ? (DATA ? 'could not be loaded' : notRead) : '—'; }
		var page = el('a', 'Open the district’s page →', { href: ccHref(id), class: 'small' });
		// compact (owner, 2026-11-19: no scroll): the figures as tiles, every list cut to its first three
		var stats = UI.stats([[tile('discretionary', d.discretionary, d.discretionary && money(d.discretionary.amount)), 'discretionary' + (DATA && DATA.fiscal_year ? ', FY ' + DATA.fiscal_year : '') + (d.discretionary ? ' · ' + d.discretionary.awards.toLocaleString() + ' awards' : '')],
			[tile('capital', d.capital, d.capital && d.capital.projects.toLocaleString()), 'projects in the district'], [tile('capital', d.capital, d.capital && money(d.capital.planned_usd)), 'planned commitments']]);
		var topList = el('div');
		var boards = el('div'); boards.appendChild(el('p', 'Loading the community boards…', { class: 'db-my-muted small mb-0' }));
		var r311 = el('div'); r311.appendChild(el('p', 'Loading 311…', { class: 'db-my-muted small mb-0' }));
		shell.open([head, sub, page, stats, topList, boards, r311]);

		fetch(URLS.council + '/' + id).then(function (r) { return r.json(); }).then(function (x) {
			var t = x.discretionary && x.discretionary.top;
			if (!t || !t.length) return;
			topList.replaceChildren(UI.h('Most discretionary funding to'), UI.list(t.map(function (o) { return [o.organization, money(o.amount)]; }), 3,
				'and ' + (t.length - 3) + ' more on the district’s page'));
		}).catch(function () {});
		// the community districts that share its area, largest share first, each with its board's request count
		fetch(URLS.overlaps + id).then(function (r) { return r.json(); }).then(function (o) {
			var g = (o.groups || []).find(function (x) { return x.type === 'cd'; });
			var items = g ? g.items.filter(function (i) { return i.share_this >= 0.05; }) : [];
			boards.replaceChildren(UI.h('Community boards in the district'));
			if (!items.length) { boards.appendChild(el('p', 'Not available right now.', { class: 'db-my-muted small mb-0' })); return; }
			boards.appendChild(UI.list(items.map(function (i) {
				var link = el('button', i.label, { type: 'button', class: 'db-ccm-link' });
				link.addEventListener('click', function () { showBoard(i.id, i.label); });
				return [link, Math.round(i.share_this * 100) + '% of it'];
			}), 3));
		}).catch(function () { boards.replaceChildren(el('p', 'The community boards could not be loaded.', { class: 'text-danger small mb-0' })); });
		// what residents ask 311: the newest requests and the most common kinds among the latest ones read
		fetch(URLS.r311 + id + '/opendata/311-requests').then(function (r) { return r.json(); }).then(function (q) {
			var rows = q.rows || [];
			r311.replaceChildren(UI.h('311: most common of the latest ' + rows.length.toLocaleString()));
			if (!rows.length) { r311.appendChild(el('p', 'None could be read right now.', { class: 'db-my-muted small mb-0' })); return; }
			var kinds = {};
			rows.forEach(function (x) { kinds[x.complaint_type] = (kinds[x.complaint_type] || 0) + 1; });
			r311.appendChild(UI.list(Object.keys(kinds).sort(function (a, b) { return kinds[b] - kinds[a]; }).map(function (k) { return [k, kinds[k].toLocaleString()]; }), 3,
				el('a', 'Every request in the district' + (q.total ? ' (' + q.total.toLocaleString() + ' since 2010)' : '') + ' →', { href: ccHref(id) + '#311-requests' })));
		}).catch(function () { r311.replaceChildren(el('p', '311 could not be read right now (NYC Open Data).', { class: 'text-danger small mb-0' })); });
	}
	function showBoard(cdId, label) {
		var box = el('div', null, { class: 'small' });
		box.appendChild(el('p', 'Loading the board’s budget requests…', { class: 'db-my-muted' }));
		shell.open([el('h2', label, { class: 'h5 mb-1' }), el('a', 'Open its page →', { href: '/d/cd-' + cdId + '_' + slug(label), class: 'small d-block mb-2' }), box]);
		fetch(URLS.requests + encodeURIComponent(cdId)).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			box.replaceChildren(el('p', d.requests.length + ' requests in the City’s latest register' + (d.publication ? ' (publication ' + d.publication + ')' : '') + ', by the board’s priority.', { class: 'db-my-muted' }));
			d.requests.forEach(function (q) {
				var it = el('div', null, { class: 'db-map-panel-item' });
				it.appendChild(el('div', (q.priority ? q.priority + '. ' : '') + (q.request || 'Request')));
				it.appendChild(el('div', [q.agency, q.response].filter(Boolean).join(' · '), { class: 'db-my-muted' }));
				box.appendChild(it);
			});
		}).catch(function () { box.replaceChildren(el('p', 'This board’s budget requests could not be loaded.', { class: 'text-danger' })); });
	}

	map.on('load', function () {
		cc = DBBasemap.boundary(map, 'cc');
		if (cc) cc.show(true);
		var sets = {};
		document.querySelectorAll('[data-boundary]').forEach(function (box) {
			var code = box.dataset.boundary;
			sets[code] = DBBasemap.boundary(map, code);
			if (!sets[code]) { box.closest('label').hidden = true; return; }
			box.addEventListener('change', function () { sets[code].show(box.checked); });
		});
		var s = window.DB_BOUNDARIES && DB_BOUNDARIES.cc;
		if (s && s.tiles) {
			map.addLayer({ id: 'ccm-focus', type: 'line', source: 'db-bnd-cc', 'source-layer': 'cc', filter: ['==', ['get', 'district_id'], ''],
				paint: { 'line-color': PRIMARY, 'line-width': THEME.focus.line } });
			fetch(location.origin + '/map-tiles/' + s.tiles.replace(/\.pmtiles$/, '.json')).then(function (r) { return r.ok ? r.json() : null; }).then(function (ix) { bboxes = ix; }).catch(function () {});
		}
		fetch(URLS.council).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			DATA = d;
			d.districts.forEach(function (x) { BY[x.id] = x; });
			var notes = [];
			if (d.citywide_discretionary) notes.push(money(d.citywide_discretionary.amount) + ' more in ' + d.citywide_discretionary.awards.toLocaleString() + ' awards names no district (citywide or borough-wide).');
			if (d.incomplete) notes.push('Some figures could not be read right now: ' + d.incomplete.join(', ') + '.');
			document.getElementById('ccmNote').textContent = notes.join(' ');
			paint();
			if (openId) openDistrict(openId, false);
		}).catch(function () {
			DATA_FAILED = true;
			document.getElementById('ccmNote').textContent = 'The council districts’ figures could not be loaded. This is a problem with this page, not a statement about the Council.';
			if (openId) openDistrict(openId, false);
		});
		document.getElementById('ccmMeasure').addEventListener('change', paint);
		// the group's switch (the Council districts group, toggle "ccm-on") shows and hides the council districts themselves
		document.getElementById('ccm-on').addEventListener('change', function () {
			var on = this.checked;
			if (cc) cc.show(on);
			if (map.getLayer('ccm-focus')) map.setLayoutProperty('ccm-focus', 'visibility', on ? 'visible' : 'none');
		});

		// capital projects, on demand (the capital spine's pins and phase colours)
		map.addSource('ccm-cap', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
		map.addLayer({ id: 'ccm-cap', type: 'circle', source: 'ccm-cap', layout: { visibility: 'none' },
			paint: { 'circle-radius': THEME.point.radius, 'circle-color': ['coalesce', ['get', 'custom_color'], PRIMARY],
				'circle-opacity': THEME.point.opacity, 'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } });
		var capLoaded = false, capNote = document.getElementById('ccmCapitalNote');
		document.getElementById('ccm-capital').addEventListener('change', function () {
			map.setLayoutProperty('ccm-cap', 'visibility', this.checked ? 'visible' : 'none');
			capNote.hidden = !this.checked;
			if (!this.checked || capLoaded) return;
			capLoaded = true; capNote.textContent = 'Loading capital projects…';
			fetch(URLS.capital).then(function (r) { if (!r.ok) throw r; return r.json(); }).then(function (fc) {
				map.getSource('ccm-cap').setData({ type: 'FeatureCollection', features: capSpineFeatures(fc) });
				capNote.textContent = (fc.coverage && fc.coverage.note) || '';
			}).catch(function () { capLoaded = false; capNote.textContent = 'Capital project locations could not be loaded.'; });
		});

		map.on('click', function (e) {
			var p = map.queryRenderedFeatures(e.point, { layers: ['ccm-cap'] })[0];
			if (p) {
				var pp = p.properties, pid = (pp.agency_key || '') + (pp.fms_id || '');
				shell.open([el('h2', pp.description || pid, { class: 'h5 mb-1' }), el('div', 'Capital project · ' + (pp.agency || ''), { class: 'db-my-muted small mb-2' }),
					el('a', 'The project (' + pid + ')', { href: '/p/' + encodeURIComponent(pid) + '_' + encodeURIComponent(slug(pp.description || pid)), class: 'small' })]);
				return;
			}
			var f = cc && map.getLayer(cc.fill) && map.queryRenderedFeatures(e.point, { layers: [cc.fill] })[0];
			if (f && f.properties.district_id != null) openDistrict(String(f.properties.district_id), false);
		});
		map.on('mousemove', function (e) {
			var on = (cc && map.getLayer(cc.fill) ? [cc.fill] : []).concat(['ccm-cap']).filter(function (l) { return map.getLayer(l); });
			map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: on }).length ? 'pointer' : '';
		});

		// search: council members (the payload), and the built-in districts, addresses and coordinates
		var members = {
			label: 'Council members', icon: 'person',
			find: function (q) {
				if (!DATA || q.length < 3) return [];
				var ws = q.toLowerCase().split(/\s+/);
				return DATA.districts.filter(function (d) { var n = (d.member || '').toLowerCase(); return n && ws.every(function (w) { return n.indexOf(w) > -1; }); })
					.map(function (d) { return { label: d.member, sub: CC_NAME[d.id] || d.id, go: function () { openDistrict(d.id, true); } }; });
			}
		};
		DBMapSearch.attach({
			map: map, input: document.getElementById('ccmAddr'), list: document.getElementById('ccmSuggest'),
			providers: [members], namesUrl: URLS.names,
			onDistrict: function (code, id, name, bbox) {
				if (code === 'cc') { openDistrict(id, true); return; }
				var box = document.getElementById('ccm-bnd-' + code);
				if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }
				map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 40, essential: true });
				if (code === 'cd') { showBoard(id, name); return; }
				var nodes = [el('h2', name, { class: 'h5 mb-1' })];
				if (BOUNDARY_PAGES.indexOf(code) > -1) nodes.push(el('a', 'Open its page', { href: '/d/' + code + '-' + encodeURIComponent(id) + '_' + slug(name), class: 'small' }));
				shell.open(nodes);
			},
			// an address: the district it is in
			onPoint: function (ll) {
				map.flyTo({ center: ll, zoom: Math.max(map.getZoom(), 13), essential: true });
				map.once('moveend', function () {
					var f = cc && map.queryRenderedFeatures(map.project(ll), { layers: [cc.fill] })[0];
					if (f && f.properties.district_id != null) openDistrict(String(f.properties.district_id), false);
				});
			}
		});
	});
})();
</script>
@endsection
