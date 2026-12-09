@extends('layout')

@section('head')
	@if ($noindex)
		<meta name="robots" content="noindex,follow">
	@endif
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- One boundary set's districts (DistrictPage::index; the Districts submenu, owner 2026-11-12): all of them
     on a map, drawn from the set's own file in the browser, and in a list that filters as you type. Each
     opens its district page. --}}
<div class="inner_container">
	<div class="container">
		<x-db.page-head :title="$def['plural']"
			description="Every {{ strtolower($def['one']) }} in New York City. Pick one on the map or from the list to see who lives there and which other districts it overlaps." />
	</div>
	<div class="container" style="padding-bottom: var(--db-space-5);">
		<div class="row g-3">
			<div class="col-lg-7">
				<div class="db-card"><div id="typeMap" style="height: min(70vh, 560px); border-radius: inherit;" aria-label="Map of every {{ strtolower($def['one']) }}"></div></div>
			</div>
			<div class="col-lg-5">
				<div class="db-card"><div class="db-card-body">
					<label for="typeFilter" class="visually-hidden">Filter</label>
					<input id="typeFilter" type="search" class="db-input w-100 mb-2" placeholder="Filter {{ count($districts) }} {{ strtolower($def['plural']) }}…" autocomplete="off">
					<ul class="list-unstyled mb-0" id="typeList" style="max-height: min(60vh, 480px); overflow-y: auto;">
						@foreach ($districts as [$did, $dname, $dhref])
							<li class="py-1" data-name="{{ strtolower($dname) }}"><a href="{{ $dhref }}">{{ $dname }}</a></li>
						@endforeach
					</ul>
				</div></div>
			</div>
		</div>
	</div>
</div>
@endsection

@section('scripts')
@include('sub.maplibre')
<script>
document.addEventListener('DOMContentLoaded', function () {
	var list = document.getElementById('typeList');
	document.getElementById('typeFilter').addEventListener('input', function () {
		var q = this.value.trim().toLowerCase();
		list.querySelectorAll('li').forEach(function (li) { li.hidden = q !== '' && li.dataset.name.indexOf(q) === -1; });
	});
	if (!window.DBBasemap || !document.getElementById('typeMap')) return;
	// Each shape opens its page: the href the list already carries, keyed by the set's id property.
	var HREF = {};
	@json(array_map(fn ($d) => [$d[0], $d[2]], $districts)).forEach(function (d) { HREF[d[0]] = d[1]; });
	var ID = @json($def['id']);
	var href = function (f) { return HREF[String((f.properties || {})[ID] || '').trim()]; };
	var clr = DBMapTheme.colour(@json($type)), T = DBMapTheme;
	DBBasemap.small('typeMap', { center: [-73.95, 40.71], zoom: 9 }, function (map) {
		fetch('/data/' + @json($type) + '.geojson').then(function (r) { return r.json(); }).then(function (fc) {
			var under = DBBasemap.beneathLabels(map), hovered = null;
			map.addSource('db-districts', { type: 'geojson', data: fc, generateId: true });
			map.addLayer({ id: 'db-districts-fill', type: 'fill', source: 'db-districts', paint: { 'fill-color': clr,
				'fill-opacity': ['case', ['boolean', ['feature-state', 'hover'], false], T.boundary.hover, T.boundary.fill] } }, under);
			map.addLayer({ id: 'db-districts-line', type: 'line', source: 'db-districts', paint: { 'line-color': clr, 'line-width': T.boundary.line } }, under);
			var b = DBBasemap.bounds(fc);
			if (b) map.fitBounds(b, { padding: 8, animate: false });
			map.on('mousemove', 'db-districts-fill', function (e) {
				var f = e.features[0], go = !!href(f);
				if (hovered !== null) map.setFeatureState({ source: 'db-districts', id: hovered }, { hover: false });
				hovered = go ? f.id : null;
				if (go) map.setFeatureState({ source: 'db-districts', id: f.id }, { hover: true });
				map.getCanvas().style.cursor = go ? 'pointer' : '';
			});
			map.on('mouseleave', 'db-districts-fill', function () {
				if (hovered !== null) map.setFeatureState({ source: 'db-districts', id: hovered }, { hover: false });
				hovered = null;
				map.getCanvas().style.cursor = '';
			});
			map.on('click', 'db-districts-fill', function (e) { var h = href(e.features[0]); if (h) location.href = h; });
		});
	});
});
</script>
@endsection
