@extends('layout')

@section('head')
	@if ($noindex)
		{{-- Election districts and census tracts: thousands of thin pages, reached from overlaps and search (the plan's terms). --}}
		<meta name="robots" content="noindex,follow">
	@endif
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- A district page for the 12 boundary sets the original pages never had (App\Http\Controllers\DistrictPage;
     owner, 2026-11-12). Its name and shape are the set's own file's (district_types.json: one definition);
     its overlaps and census load after the page and each says when it could not be read. --}}
<div class="db-profile-header">
	<div class="inner_container">
		<div class="container">
			<div class="db-profile-header-top">
				<div class="db-profile-main">
					<div class="db-profile-kicker"><span class="db-type-label">{{ $def['one'] }}</span></div>
					<h1 class="db-profile-title">{{ $name }}</h1>
					<p class="db-profile-subtitle">{{ $def['plural'] }}@if ($borough && $type !== 'bb') · {{ $borough }}@endif</p>
					{{-- Follow a borough, a police precinct or a ZIP code (Following plan §6a): a weekly count line only, from
					     the same copies its Open Data tabs read; it has no capital projects to hear. --}}
					@if (in_array($type, ['bb', 'pp', 'zipcode'], true) && ctype_digit((string) $id))
						<x-db.follow kind="place_district" :target="$type . ':' . (int) $id" :only="\App\Http\Controllers\Follow::onlyOptions('place_district', $type . ':' . (int) $id)"
							:lead="'Get one line a week counting what the City recorded in ' . $name . ': HPD violations, DOB permits issued, requests to 311, rodent inspections, evictions and restaurant inspections, where its data covers this kind of district, and NYPD complaints each quarter.'"
							class="d-flex flex-wrap gap-2 mt-2" :feed="route('feed.district', ['type' => $type, 'id' => (int) $id])" />
					@endif
				</div>
			</div>
		</div>
	</div>
</div>

<div class="inner_container">
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
	<div class="row g-3">
		<div class="col-lg-7 order-2 order-lg-1">
			<div class="db-card">
				<div class="db-card-body">
					<h2 class="db-card-title">Who lives here</h2>
					<p class="small text-muted mb-2" id="censusMethod">Loading the census figures…</p>
					<div class="table-responsive">
						<table class="db-table w-100" id="censusTable" hidden>
							<thead><tr><th>Indicator</th><th class="text-end">Estimate</th><th class="text-end">Margin</th></tr></thead>
							<tbody></tbody>
						</table>
					</div>
					<p class="small text-muted mt-2 mb-0" id="censusSource" hidden></p>
				</div>
			</div>
		</div>
		<div class="col-lg-5 order-1 order-lg-2">
			{{-- Open in Maps: the district's theme map with it selected (owner, 2026-11-20; MapPage::districtHref) --}}
			<div class="db-card db-map-open-host" data-embed-hide><div id="districtMap" style="height: 320px; border-radius: inherit;" aria-label="Map of {{ $name }}"></div>
				<x-db.map-open :href="\App\Http\Controllers\MapPage::districtHref($type, (string) $id, $name)" /></div>
		</div>
	</div>
	{{-- NYC Open Data about this district (owner, 2026-11-12): the tabs api/modules/opendata.py maps for this
	     type, each loaded when opened, newest records first. Hidden when the type has none. --}}
	<div class="db-card mt-3" id="districtData" hidden>
		<div class="db-card-body">
			<h2 class="db-card-title">Data about this district</h2>
			<div class="db-tabs mb-2" role="tablist" id="districtDataTabs" style="flex-wrap: wrap;"></div>
			<p class="small text-muted mb-2" id="districtDataNote"></p>
			<div class="table-responsive" style="max-height: 520px; overflow-y: auto;">
				<table class="db-table w-100 small" id="districtDataTable" hidden><thead></thead><tbody></tbody></table>
			</div>
			<button type="button" class="db-btn db-btn-ghost db-btn-sm mt-2" id="districtDataMore" hidden>Show more</button>
		</div>
	</div>
	@include('sub.district-overlaps', ['type' => $type, 'id' => $id])
</div>
</div>
@endsection

@section('scripts')
@include('sub.maplibre')
<script>
document.addEventListener('DOMContentLoaded', function () {
	// The shape, on Databook's basemap (DBBasemap), as the building pages draw.
	var geometry = @json($geometry);
	var shapeBounds = window.DBBasemap && geometry ? DBBasemap.bounds(geometry) : null;
	if (shapeBounds && document.getElementById('districtMap')) {
		var clr = DBMapTheme.colour(@json($type));   // the type's colour on every map (DBMapTheme)
		DBBasemap.small('districtMap', { bounds: shapeBounds, fitBoundsOptions: { padding: 12, maxZoom: 16 } }, function (map) {
			var under = DBBasemap.beneathLabels(map);
			map.addSource('db-shape', { type: 'geojson', data: { type: 'Feature', geometry: geometry, properties: {} } });
			map.addLayer({ id: 'db-shape-fill', type: 'fill', source: 'db-shape', paint: { 'fill-color': clr, 'fill-opacity': DBMapTheme.shape.fill } }, under);
			map.addLayer({ id: 'db-shape-line', type: 'line', source: 'db-shape', paint: { 'line-color': clr, 'line-width': DBMapTheme.shape.line } }, under);
		});
	}

	// ── NYC Open Data tabs: the index says which this type has; a tab's rows load when it is opened ──
	(function () {
		var card = document.getElementById('districtData'), tabs = document.getElementById('districtDataTabs');
		var note = document.getElementById('districtDataNote'), table = document.getElementById('districtDataTable');
		var more = document.getElementById('districtDataMore'), base = @json($dataUrl), rows = [], shown = 0, PAGE = 25;
		// Each tab's headings from the registry (DistrictPage::columnLabels); a field it does not name reads as itself.
		var LABELS = @json($columnLabels), current = null;
		function label(k) { return (LABELS[current] || {})[k] || k.replace(/_/g, ' ').replace(/^./, function (c) { return c.toUpperCase(); }); }
		function cell(v) {
			if (v === null || v === undefined) return '';
			var s = String(v);
			return /^\d{4}-\d{2}-\d{2}(T|$)/.test(s) ? DBDate.date(s) : (s.length > 120 ? s.slice(0, 120) + '…' : s);
		}
		function paint() {
			var tb = table.querySelector('tbody');
			rows.slice(shown, shown + PAGE).forEach(function (r) {
				var tr = document.createElement('tr');
				Object.keys(rows[0]).forEach(function (k) { var td = document.createElement('td'); td.textContent = cell(r[k]); tr.appendChild(td); });
				tb.appendChild(tr);
			});
			shown = Math.min(rows.length, shown + PAGE);
			more.hidden = shown >= rows.length;
		}
		more.addEventListener('click', paint);
		function open(key, btn) {
			tabs.querySelectorAll('button').forEach(function (b) { b.classList.toggle('is-active', b === btn); b.setAttribute('aria-selected', b === btn ? 'true' : 'false'); });
			table.hidden = true; more.hidden = true; note.textContent = 'Loading…'; current = key;
			fetch(base + '/' + encodeURIComponent(key)).then(function (r) { return r.json().then(function (d) { return [r.status, d]; }); }).then(function (x) {
				var d = x[1];
				if (x[0] !== 200 || !d || !Array.isArray(d.rows)) { note.textContent = (d && (d.detail || d.reason)) || 'This data could not be loaded right now.'; return; }
				rows = d.rows; shown = 0;
				var src = d.source || {};
				note.textContent = (rows.length ? 'Newest ' + rows.length.toLocaleString() + (d.total != null ? ' of ' + Number(d.total).toLocaleString() : ' records') : 'No records for this district')
					+ (d.as_of ? ', Databook copy as of ' + DBDate.date(String(d.as_of)) : '') + '. Source: ' + (src.name || 'NYC Open Data') + '.';
				if (src.url) { var a = document.createElement('a'); a.href = src.url; a.target = '_blank'; a.rel = 'nofollow'; a.textContent = ' Open the dataset'; note.appendChild(a); }
				if (!rows.length) return;
				var head = document.createElement('tr');
				Object.keys(rows[0]).forEach(function (k) { var th = document.createElement('th'); th.textContent = label(k); head.appendChild(th); });
				table.querySelector('thead').replaceChildren(head);
				table.querySelector('tbody').replaceChildren();
				paint(); table.hidden = false;
			}).catch(function () { note.textContent = 'This data could not be loaded right now. This is a problem with this page, not a statement about the district.'; });
		}
		fetch(base).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
			var list = (d && d.rows) || [];
			if (!list.length) return;
			list.forEach(function (t, i) {
				var b = document.createElement('button');
				b.type = 'button'; b.className = 'db-tab'; b.setAttribute('role', 'tab'); b.textContent = t.name;
				b.addEventListener('click', function () { open(t.key, b); });
				tabs.appendChild(b);
				if (i === 0) open(t.key, b);
			});
			card.hidden = false;
		}).catch(function () {});
	})();

	// Census: NYC Planning's FactFinder, by the district's own geography or the tracts mostly inside it.
	var method = document.getElementById('censusMethod'), table = document.getElementById('censusTable'), src = document.getElementById('censusSource');
	fetch(@json($censusUrl)).then(function (r) {
		// 404 "No census geography": nothing to ask the Census for (an election district is smaller than a
		// tract, so no tract lies mostly inside it). Said as that, never as a failure.
		if (r.status === 503) { method.textContent = 'Census figures for this district are not ready yet. They are built monthly with the map; check back later.'; return null; }
		if (r.status === 404) { method.textContent = 'There are no census figures for this district: the Census Bureau publishes none for an area this size, and no census tract lies mostly inside it. The tracts it overlaps are listed under Overlapping districts.'; return null; }
		if (!r.ok) throw r;
		return r.json();
	}).then(function (d) {
		if (d === null) return;
		if (!d || !d.rows || !d.rows.length) throw new Error('empty');
		method.textContent = (d.survey || 'ACS five-year estimates') + ', for ' + d.geography
			+ (d.method === 'tracts' ? '. An approximation: the district is not a census geography.' : '.')
			+ (d.status === 'too_small' ? ' Few people live here, so most estimates are unreliable.' : '');
		var tbody = table.querySelector('tbody'), group = null;
		d.rows.forEach(function (r) {
			if (r.group !== group) {
				group = r.group;
				var gh = document.createElement('tr'), th = document.createElement('th');
				th.colSpan = 3; th.className = 'db-map-legend-title pt-3'; th.textContent = group; gh.appendChild(th); tbody.appendChild(gh);
			}
			var tr = document.createElement('tr');
			var a = document.createElement('td'); a.textContent = r.indicator;
			var b = document.createElement('td'); b.className = 'text-end'; b.innerHTML = censusEstimate(r);
			var c = document.createElement('td'); c.className = 'text-end text-muted';
			c.textContent = r.moe == null ? '' : '± ' + (r.format === 'decimal' ? Number(r.moe).toFixed(1) : Math.round(r.moe).toLocaleString());
			tr.appendChild(a); tr.appendChild(b); tr.appendChild(c); tbody.appendChild(tr);
		});
		table.hidden = false;
		if (d.source && d.source.url) {
			src.innerHTML = 'Source: <a href="" target="_blank" rel="nofollow"></a>. Estimates marked * are ones NYC Planning marks unreliable.';
			src.querySelector('a').href = d.source.url; src.querySelector('a').textContent = d.source.name;
			src.hidden = false;
		}
	}).catch(function () {
		method.textContent = 'Census figures could not be loaded right now. This is a problem with this page, not a statement about who lives here.';
	});
});
</script>
@endsection
