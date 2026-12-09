@extends('layout')

@section('head')
	<meta name="description" content="{{ ($kind ?? 'owner') === 'management' ? 'The buildings a New York City managing agent manages: their units, housing violations and evictions.' : 'A New York City owner portfolio: its buildings, units, housing violations and evictions.' }}" />
@endsection

@section('menubar')
	@include('sub.menubar', ['active' => 'districts'])
@endsection

@section('content')
@php
	// Owner portfolios: map convergence Phase 2 (routers/buildings.py, /get/owner/{bbl}), and management
	// portfolios (/get/management/{bbl}): who OWNS and who MANAGES are two groupings (owner, 2026-12-04).
	// A portfolio is reached through any of its buildings' BBLs (api2's only key).
	$kind = $kind ?? 'owner';
	$isMgmt = $kind === 'management';
	$kindLabel = $isMgmt ? 'Management portfolio' : 'Owner portfolio';
	$t = $o['totals'] ?? [];
	$ll = $o['landlord'] ?? null;
	$mg = $o['manager'] ?? null;
	$corp = $o['corporate'] ?? null;
	$rows = $o['buildings'] ?? [];
	$trend = $o['trend'] ?? null;
	// The trend loads after the page (GET /owner/{bbl}/trend): api2 serializes its
	// timeline calls, so building it inline held the page at ~3 s.
	$trendDeferred = !$trend && ($o['trend_deferred'] ?? false);
	$nf = function ($v) { return $v === null || $v === '' ? '—' : number_format((float) $v); };
	$unitsSub = ($t['units_known'] ?? 0) < ($t['buildings'] ?? 0)
		? 'Known for ' . number_format($t['units_known'] ?? 0) . ' of ' . number_format($t['buildings'] ?? 0) . ' buildings'
		: 'Residential units (PLUTO)';
	$trendNote = $trend
		? 'Summed across ' . ($trend['capped'] ? 'the ' . number_format($trend['buildings']) . ' buildings with the most open violations' : 'all ' . number_format($trend['buildings']) . ' buildings') . '.'
		: null;
@endphp
<div class="db-profile-header">
	<div class="inner_container">
		<div class="container">
			<div class="db-profile-header-top">
				<div class="db-profile-main">
					<div class="db-profile-kicker"><span class="db-type-label">{{ $kindLabel }}</span></div>
					<h1 class="db-profile-title">{{ $ownerName ?: $kindLabel }}</h1>
					@if ($isMgmt)
						<p class="db-profile-subtitle">Buildings whose HPD registrations name this managing agent. Their owners differ: this is who manages them, not who owns them.</p>
					@else
						<p class="db-profile-subtitle">{{ ($ll['head_officer'] ?? null) ? 'Head officer ' . \App\Custom\DisplayCase::name($ll['head_officer']) . ' · ' : '' }}Buildings linked through their owners' HPD registration contacts</p>
					@endif
				</div>
			</div>
		</div>
	</div>
</div>

<div class="inner_container">
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

@if (!$o)
	<div class="db-alert db-alert-warning">
		{{ $kindLabel }} data is not available right now{{ $unavailableReason ? ': ' . $unavailableReason : '' }}. Please try again later.
	</div>
@else
	<div class="db-stat-grid mb-3">
		<div class="db-stat"><div class="db-stat-label">Buildings</div><div class="db-stat-value">{{ $nf($t['buildings'] ?? null) }}</div><div class="db-stat-sub">In this {{ $isMgmt ? 'management' : 'owner' }} portfolio</div></div>
		<div class="db-stat"><div class="db-stat-label">Units</div><div class="db-stat-value">{{ $nf($t['units'] ?? null) }}</div><div class="db-stat-sub">{{ $unitsSub }}</div></div>
		<div class="db-stat"><div class="db-stat-label">Open HPD violations</div><div class="db-stat-value">{{ $nf($t['open_violations'] ?? null) }}</div><div class="db-stat-sub">{{ $nf($t['total_violations'] ?? null) }} recorded in total</div></div>
		<div class="db-stat"><div class="db-stat-label">Evictions</div><div class="db-stat-value">{{ $nf($t['evictions'] ?? null) }}</div><div class="db-stat-sub">Executed by City marshals</div></div>
	</div>

	<div class="row g-3 mb-4">
		<div class="col-lg-7">
			<div class="db-table-wrap h-100">
				<div class="px-3 pt-3"><h2 class="h5 mb-0">Buildings, ranked by open violations</h2></div>
				<table class="db-table db-dt" id="ownerBuildings">
					<thead><tr><th>Building</th><th class="text-end">Units</th><th class="text-end">Open violations</th></tr></thead>
					<tbody>
						@foreach ($rows as $r)
							<tr>
								{{-- the building by its main address, BIN and BBL beneath (owner, 2026-11-30); sorted by the address --}}
								<td data-order="{{ \App\Custom\PlaceLabel::label($r['address'], $r['bin'], $r['bbl']) }}"><x-db.place :address="$r['address']" :bin="$r['bin']" :bbl="$r['bbl']" :href="$r['bin'] ? route('building', ['bin' => $r['bin']]) : null" /></td>
								<td class="text-end" data-order="{{ $r['units'] ?? -1 }}">{{ $nf($r['units']) }}</td>
								<td class="text-end" data-order="{{ $r['open_violations'] }}">{{ number_format($r['open_violations']) }}</td>
							</tr>
						@endforeach
					</tbody>
				</table>
				@if (!($o['lots_available'] ?? true))
					<p class="small text-muted px-3 pb-2 mb-0">Units and locations are not available right now.</p>
				@endif
			</div>
		</div>
		<div class="col-lg-5">
			{{-- Open in Maps: Buildings & Lots, this portfolio ringed (owner, 2026-11-20) --}}
			<div class="db-card mb-3 db-map-open-host" data-embed-hide><div id="ownerMap" style="height: 300px; border-radius: inherit;" aria-label="Map of these buildings"></div>
				{{-- the map's portfolio view is the OWNER portfolio's; a management page has no Open in Maps --}}
				<x-db.map-open :href="$isMgmt ? null : \App\Http\Controllers\MapPage::themeHref('map.lots', 'portfolio:' . $bbl, $ownerName ?: 'Owner portfolio')" /></div>
			@if ($trend || $trendDeferred)
				<div class="db-chart-card" id="ownerTrendCard">
					<div class="db-chart-head"><span class="db-chart-title">The last 24 months</span></div>
					<div class="db-chart-body" style="height: 200px;"><canvas id="ownerTrend" aria-label="HPD violations, complaints and eviction filings per month"></canvas></div>
					<p class="ds-chart-note small text-muted px-3 pb-2 mb-0" id="ownerTrendNote">@if ($trend)HPD violations, complaints and evictions per month. {{ $trendNote }}@else<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>Loading the monthly trend…@endif</p>
				</div>
			@endif
		</div>
	</div>

	<div class="row g-3 mb-4">
		@if ($isMgmt)
			<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
				<h2 class="db-card-title">Who links these buildings</h2>
				<p class="small text-muted mb-2">The managing agent named on this lot's HPD registration; each building here names the same agent, or one linked to it.</p>
				<dl class="db-meta-list">
					<dt>Managing agent</dt><dd>{{ \App\Custom\DisplayCase::name($mg['agent_corp'] ?? null) ?? '—' }}</dd>
					<dt>Agent contact</dt><dd>{{ \App\Custom\DisplayCase::name($mg['agent_person'] ?? null) ?? '—' }}</dd>
					<dt>Site manager</dt><dd>{{ \App\Custom\DisplayCase::name($mg['site_manager'] ?? null) ?? '—' }}</dd>
					<dt>Business address</dt><dd>{{ \App\Custom\DisplayCase::address($mg['business_address'] ?? null) ?? '—' }}</dd>
				</dl>
				@if ($o['vendor'] ?? null)
					<p class="mt-2 mb-0"><a href="{{ route('procurement.vendor', $o['vendor']['vendor_id']) }}"><i class="bi bi-briefcase"></i> Also a City vendor: see its contracts</a></p>
				@endif
				<p class="mt-2 mb-0 small"><a href="{{ route('owner', ['bbl' => $bbl]) }}">Who owns this lot: its owner portfolio <i class="bi bi-arrow-right"></i></a></p>
				<p class="small text-muted mt-2 mb-0">Source: HPD registration contacts (agent, site manager); units and locations from PLUTO.</p>
			</div></div></div>
		@else
		<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
			<h2 class="db-card-title">Who links these buildings</h2>
			<p class="small text-muted mb-2">The owner-side contacts on this lot's HPD registration. A managing agent links none of these buildings: its buildings are its management portfolio.</p>
			<dl class="db-meta-list">
				<dt>Corporate owner</dt><dd>{{ \App\Custom\DisplayCase::name($ll['corp'] ?? null) ?? '—' }}</dd>
				<dt>Head officer</dt><dd>{{ \App\Custom\DisplayCase::name($ll['head_officer'] ?? null) ?? '—' }}</dd>
				<dt>Business address</dt><dd>{{ \App\Custom\DisplayCase::address($ll['business_address'] ?? null) ?? '—' }}</dd>
			</dl>
			@if ($o['vendor'] ?? null)
				<p class="mt-2 mb-0"><a href="{{ route('procurement.vendor', $o['vendor']['vendor_id']) }}"><i class="bi bi-briefcase"></i> Also a City vendor: see its contracts</a></p>
			@endif
			@if ($mg)
				<p class="mt-2 mb-0 small"><a href="{{ route('management', ['bbl' => $bbl]) }}">Managed by {{ $mg['name'] ?: 'its managing agent' }}: {{ number_format($mg['building_count']) }} {{ $mg['building_count'] === 1 ? 'building' : 'buildings' }} <i class="bi bi-arrow-right"></i></a></p>
			@endif
			<p class="small text-muted mt-2 mb-0">Source: HPD registration contacts; units and locations from PLUTO.</p>
		</div></div></div>
		@endif
		@if ($corp)
			<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
				<h2 class="db-card-title">Corporate record</h2>
				<dl class="db-meta-list">
					<dt>Entity</dt><dd>{{ \App\Custom\DisplayCase::name($corp['entity_name'] ?? null) ?? '—' }}</dd>
					<dt>Type</dt><dd>{{ $corp['entity_type'] ?? '—' }}</dd>
					<dt>Filed</dt><dd>{{ \App\Custom\DateText::date($corp['filing_date'] ?? null) ?? '—' }}</dd>
					<dt>DOS ID</dt><dd class="is-mono"><a href="https://apps.dos.ny.gov/publicInquiry/" target="_blank" rel="noopener">{{ $corp['dos_id'] ?? '—' }}</a></dd>
					@if (!empty($corp['county']))<dt>County</dt><dd>{{ $corp['county'] }}</dd>@endif
					@if (!empty($corp['ceo_name']))<dt>CEO</dt><dd>{{ \App\Custom\DisplayCase::name($corp['ceo_name']) }}</dd>@endif
					@if (!empty($corp['registered_agent']))<dt>Process agent</dt><dd>{{ \App\Custom\DisplayCase::name($corp['registered_agent']) }}</dd>@endif
				</dl>
				<p class="small text-muted mt-2 mb-0">Source: NY Department of State, active corporations.</p>
			</div></div></div>
		@endif
	</div>
@endif

</div>
</div>
@endsection

@section('scripts')
@php
	// ⚠ Read by this section, so set from the unconditional top of the section.
	$mapPoints = [];
	foreach (((is_array($o ?? null) ? ($o['buildings'] ?? []) : [])) as $r) {
		if (($r['lat'] ?? null) !== null && ($r['lng'] ?? null) !== null && count($mapPoints) < 500) {
			$mapPoints[] = ['lat' => $r['lat'], 'lng' => $r['lng'], 'label' => \App\Custom\PlaceLabel::label($r['address'], $r['bin'], $r['bbl']),
			                'href' => $r['bin'] ? route('building', ['bin' => $r['bin']]) : null,
			                'open' => $r['open_violations']];
		}
	}
	$trendData = is_array($o ?? null) ? ($o['trend'] ?? null) : null;
	$trendUrl = (is_array($o ?? null) && ($o['trend_deferred'] ?? false) && !$trendData)
		? (($kind ?? 'owner') === 'management' ? route('managementTrend', ['bbl' => $bbl]) : route('ownerTrend', ['bbl' => $bbl])) : null;
@endphp
@include('sub.maplibre')
@include('sub.chartjs')
<script>
document.addEventListener('DOMContentLoaded', function () {
	var pts = @json($mapPoints);
	if (window.DBBasemap && pts.length && document.getElementById('ownerMap')) {
		var fc = { type: 'FeatureCollection', features: pts.map(function (p, i) {
			return { type: 'Feature', id: i, geometry: { type: 'Point', coordinates: [p.lng, p.lat] }, properties: { open: p.open } };
		}) };
		var view = pts.length === 1 ? { center: [pts[0].lng, pts[0].lat], zoom: 15 }
			: { bounds: DBBasemap.bounds(fc), fitBoundsOptions: { padding: 40, maxZoom: 16 } };
		DBBasemap.small('ownerMap', view, function (map) {
			map.addSource('db-owner', { type: 'geojson', data: fc });
			map.addLayer({ id: 'db-owner', type: 'circle', source: 'db-owner', paint: {
				'circle-radius': DBMapTheme.point.radius, 'circle-stroke-width': DBMapTheme.point.stroke,
				'circle-stroke-color': DBMapTheme.white(), 'circle-opacity': DBMapTheme.point.opacity,
				'circle-color': ['case', ['>', ['get', 'open'], 0], DBMapTheme.bad(), DBMapTheme.good()] } });
			map.on('mouseenter', 'db-owner', function () { map.getCanvas().style.cursor = 'pointer'; });
			map.on('mouseleave', 'db-owner', function () { map.getCanvas().style.cursor = ''; });
			map.on('click', 'db-owner', function (e) {
				var p = pts[e.features[0].id];
				// Popup text is built from DOM nodes, never HTML strings: addresses are data.
				var el = document.createElement('div');
				var name = document.createElement(p.href ? 'a' : 'strong');
				name.textContent = p.label;
				if (p.href) { name.href = p.href; }
				el.appendChild(name);
				el.appendChild(document.createElement('br'));
				el.appendChild(document.createTextNode(p.open.toLocaleString() + ' open HPD violations'));
				new maplibregl.Popup().setLngLat([p.lng, p.lat]).setDOMContent(el).addTo(map);
			});
		});
	} else if (document.getElementById('ownerMap')) {
		document.getElementById('ownerMap').closest('.db-card').hidden = true;
	}

	var el = document.getElementById('ownerTrend');
	function drawTrend(tr) {
		if (!(tr && el && window.Chart)) { return false; }
		if (window.DBChart) { DBChart.apply(Chart); }
		new Chart(el, {
			type: 'line',
			data: { labels: tr.months, datasets: [
				{ label: 'HPD violations', data: tr.hpd_violations, borderColor: '#c2850c', backgroundColor: '#c2850c', tension: 0.25, pointRadius: 0 },
				{ label: 'HPD complaints', data: tr.hpd_complaints, borderColor: '#2491ff', backgroundColor: '#2491ff', tension: 0.25, pointRadius: 0 },
				{ label: 'Evictions', data: tr.evictions, borderColor: '#b50909', backgroundColor: '#b50909', tension: 0.25, pointRadius: 0 }
			] },
			options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
				scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
				plugins: { legend: { position: 'bottom' } } }
		});
		return true;
	}
	var trendUrl = @json($trendUrl);
	if (trendUrl) {
		var card = document.getElementById('ownerTrendCard');
		var note = document.getElementById('ownerTrendNote');
		fetch(trendUrl, { headers: { 'Accept': 'application/json' } })
			.then(function (r) { return r.ok ? r.json() : null; })
			.then(function (d) {
				var tr = d && d.available ? d.trend : null;
				if (!drawTrend(tr)) { if (card) { card.hidden = true; } return; }
				// Text, never HTML: the note is built from numbers in the payload.
				note.textContent = 'HPD violations, complaints and evictions per month. Summed across '
					+ (tr.capped ? 'the ' + tr.buildings.toLocaleString() + ' buildings with the most open violations'
					             : 'all ' + tr.buildings.toLocaleString() + ' buildings') + '.';
			})
			.catch(function () { if (card) { card.hidden = true; } });
	} else {
		drawTrend(@json($trendData));
	}
});
</script>
@endsection
