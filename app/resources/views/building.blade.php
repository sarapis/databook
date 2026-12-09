@extends('layout')

@section('head')
	<meta name="description" content="A New York City building: lot, zoning, ownership, housing records and the districts it sits in." />
@endsection

@section('menubar')
	@include('sub.menubar', ['active' => 'districts'])
@endsection

@section('content')
@php
	// ⚠ Building profiles: map convergence Phase 2. Every part of `$b` can be null on
	// its own (routers/buildings.py degrades per source), so every block below checks
	// its own part. Formatters are here so no Blade directive is glued to a word.
	$num = function ($v, $suffix = '') {
		return ($v === null || $v === '') ? '—' : number_format((float) $v, (floor((float) $v) == (float) $v) ? 0 : 2) . $suffix;
	};
	$money = function ($v) {
		if ($v === null || $v === '') { return '—'; }
		$n = (float) preg_replace('~[^0-9.\-]~', '', (string) $v);
		return '$' . number_format($n, 0);
	};
	$cell = function ($v, $fmt) use ($num, $money) {
		if ($v === null || $v === '') { return '—'; }
		if ($fmt === 'money') { return $money($v); }
		if ($fmt === 'number') { return $num($v); }
		if ($fmt === 'date') { return \App\Custom\DateText::date((string) $v) ?? (string) $v; }
		$s = (string) $v;
		return mb_strlen($s) > 120 ? mb_substr($s, 0, 120) . '…' : $s;
	};
	$boroughs = ['MN' => 'Manhattan', 'BX' => 'Bronx', 'BK' => 'Brooklyn', 'QN' => 'Queens', 'SI' => 'Staten Island'];
	$h = $b['housing'] ?? null;
	$hOk = is_array($h) && ($h['available'] ?? false);
	$own = $b['owner'] ?? null;
	$m = $hOk ? ($h['metrics'] ?? []) : [];
	$bld = $b['building'] ?? [];
	$units = $b['units'] ?? [];
	// District links: a Databook page where one exists for the type (DistrictName::PAGES, one list);
	// otherwise the name alone. Never map.databook.nyc (owner, 2026-11-12).
	$distLinks = [];
	foreach (($b['boundaries'] ?? []) as $bd) {
		$distLinks[] = $bd + ['href' => \App\Custom\DistrictName::href($bd['type'], $bd['id'], $bd['label'])];
	}
	// under the address: BIN and BBL, small and grey (DOB's and Finance's keys; owner, 2026-11-30), then the borough
	$placeIds = \App\Custom\PlaceLabel::ids($bin, $b['bbl'] ?? null);
	$subtitle = $boroughs[$b['borough'] ?? ''] ?? null;
	$rsLabel = ($hOk && ($h['rent_stabilized'] ?? false))
		? 'Likely rent stabilized' . (count($h['rent_stabilized_programs'] ?? []) ? ' (' . implode(', ', $h['rent_stabilized_programs']) . ')' : '')
		: null;
	$lat = $b['lat'] ?? null;
	$lng = $b['lng'] ?? null;
@endphp
<div class="db-profile-header">
	<div class="inner_container">
		<div class="container">
			<div class="db-profile-header-top">
				<div class="db-profile-main">
					<div class="db-profile-kicker"><span class="db-type-label">Building</span></div>
					<h1 class="db-profile-title">{{ $b ? \App\Custom\PlaceLabel::label($b['address'] ?? null, $bin) : 'Building ' . $bin }}</h1>
					<div class="db-place-ids">{{ $placeIds }}</div>
					@if ($subtitle)<p class="db-profile-subtitle">{{ $subtitle }}</p>@endif
					@if ($rsLabel || ($hOk && ($h['is_nycha'] ?? false)))
						<div class="db-profile-meta">
							@if ($rsLabel)<span class="db-badge db-badge-success">{{ $rsLabel }}</span>@endif
							@if ($hOk && ($h['is_nycha'] ?? false))<span class="db-badge db-badge-info">NYCHA public housing</span>@endif
						</div>
					@endif
					{{-- Follow this building (Following plan §6): by its lot's BBL, the BIN to link back here. --}}
					@if (!empty($b['bbl']) && preg_match('/^[1-5][0-9]{9}$/', (string) $b['bbl']))
						<x-db.follow kind="place_building" :target="(string) $b['bbl']" :params="['bin' => $bin]" class="d-flex flex-wrap gap-2 mt-2" />
					@endif
				</div>
			</div>
		</div>
	</div>
</div>

<div class="inner_container">
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

@if (!$b)
	<div class="db-alert db-alert-warning">
		Building data is not available right now{{ $unavailableReason ? ': ' . $unavailableReason : '' }}. Please try again later.
	</div>
@else

	<div class="db-stat-grid mb-3">
		<div class="db-stat">
			<div class="db-stat-label">Open HPD violations</div>
			<div class="db-stat-value">{{ $hOk && ($m['open_violations'] ?? null) !== null ? number_format($m['open_violations']) : '—' }}</div>
			<div class="db-stat-sub">{{ $hOk ? number_format($m['total_violations'] ?? 0) . ' recorded in total' : 'Housing records unavailable' }}</div>
		</div>
		<div class="db-stat">
			<div class="db-stat-label">Evictions</div>
			<div class="db-stat-value">{{ $hOk ? number_format($m['evictions'] ?? 0) : '—' }}</div>
			<div class="db-stat-sub">Executed by City marshals</div>
		</div>
		<div class="db-stat">
			<div class="db-stat-label">Residential units</div>
			<div class="db-stat-value">{{ $num($units['residential'] ?? null) }}</div>
			<div class="db-stat-sub">{{ $num($units['total'] ?? null) }} units in total</div>
		</div>
		<div class="db-stat">
			<div class="db-stat-label">Year built</div>
			<div class="db-stat-value">{{ $bld['year_built'] ?? '—' }}</div>
			<div class="db-stat-sub">{{ ($bld['floors'] ?? null) ? $num($bld['floors']) . ' floors' : '' }}</div>
		</div>
	</div>

	<div class="row g-3 mb-4">
		<div class="col-lg-8">
			@if (!($b['pluto_available'] ?? false))
				<div class="db-alert db-alert-info mb-3">The City's lot record (<x-db.term slug="pluto">PLUTO</x-db.term>) has no entry for this building, so lot, zoning and ownership details are missing.</div>
			@endif
			<div class="row g-3">
				<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
					<h2 class="db-card-title">Building</h2>
					<dl class="db-meta-list">
						<dt>Height</dt><dd>{{ ($bld['height_ft'] ?? null) ? round($bld['height_ft']) . ' ft' : '—' }}</dd>
						<dt>Ground elevation</dt><dd>{{ ($bld['ground_elevation_ft'] ?? null) ? round($bld['ground_elevation_ft']) . ' ft' : '—' }}</dd>
						<dt>Floors</dt><dd>{{ $num($bld['floors'] ?? null) }}</dd>
						<dt>Building class</dt><dd>{{ $bld['building_class'] ?? '—' }}</dd>
						<dt>Building area</dt><dd>{{ $num($bld['building_area'] ?? null, ' sq ft') }}</dd>
					</dl>
				</div></div></div>
				<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
					<h2 class="db-card-title">Lot and zoning</h2>
					<dl class="db-meta-list">
						<dt>Lot area</dt><dd>{{ $num($b['lot']['lot_area'] ?? null, ' sq ft') }}</dd>
						<dt>Zoning</dt><dd>{{ count($b['lot']['zoning'] ?? []) ? implode(' / ', $b['lot']['zoning']) : '—' }}</dd>
						<dt>Overlay</dt><dd>{{ $b['lot']['overlay'] ?? '—' }}</dd>
						<dt>Land use</dt><dd>{{ $b['lot']['land_use'] ?? '—' }}</dd>
						<dt>Special district</dt><dd>{{ $b['lot']['special_district'] ?? '—' }}</dd>
					</dl>
				</div></div></div>
				<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
					<h2 class="db-card-title">Ownership and assessment</h2>
					<dl class="db-meta-list">
						<dt>Owner (tax lot)</dt><dd>{{ \App\Custom\DisplayCase::name($b['assessment']['owner'] ?? null) ?? '—' }}</dd>
						<dt>Owner type</dt><dd>{{ $b['assessment']['owner_type'] ?? '—' }}</dd>
						<dt>Assessed total</dt><dd>{{ $money($b['assessment']['assessed_total'] ?? null) }}</dd>
						<dt>Assessed land</dt><dd>{{ $money($b['assessment']['assessed_land'] ?? null) }}</dd>
						<dt>Exempt total</dt><dd>{{ $money($b['assessment']['exempt_total'] ?? null) }}</dd>
					</dl>
				</div></div></div>
				<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
					<h2 class="db-card-title">Units and area</h2>
					<dl class="db-meta-list">
						<dt>Total units</dt><dd>{{ $num($units['total'] ?? null) }}</dd>
						<dt>Residential units</dt><dd>{{ $num($units['residential'] ?? null) }}</dd>
						<dt>Residential area</dt><dd>{{ $num($units['residential_area'] ?? null, ' sq ft') }}</dd>
						<dt>Commercial area</dt><dd>{{ $num($units['commercial_area'] ?? null, ' sq ft') }}</dd>
						<dt>Office area</dt><dd>{{ $num($units['office_area'] ?? null, ' sq ft') }}</dd>
						<dt>Retail area</dt><dd>{{ $num($units['retail_area'] ?? null, ' sq ft') }}</dd>
					</dl>
				</div></div></div>
				<div class="col-md-6"><div class="db-card h-100"><div class="db-card-body">
					<h2 class="db-card-title">Floor area ratio</h2>
					<dl class="db-meta-list">
						<dt>Built</dt><dd>{{ $num($b['far']['built'] ?? null) }}</dd>
						<dt>Residential allowed</dt><dd>{{ $num($b['far']['residential'] ?? null) }}</dd>
						<dt>Commercial allowed</dt><dd>{{ $num($b['far']['commercial'] ?? null) }}</dd>
						<dt>Facility allowed</dt><dd>{{ $num($b['far']['facility'] ?? null) }}</dd>
						<dt>Buildings on the lot</dt><dd>{{ $num($b['far']['buildings_on_lot'] ?? null) }}</dd>
					</dl>
				</div></div></div>
			</div>
		</div>

		<div class="col-lg-4">
			@if ($lat !== null && $lng !== null)
				{{-- Open in Maps: Buildings & Lots, on this building's lot (owner, 2026-11-20) --}}
				<div class="db-card mb-3 db-map-open-host" data-embed-hide><div id="buildingMap" style="height: 240px; border-radius: inherit;" aria-label="Location of this building"></div>
					<x-db.map-open :href="!empty($b['bbl']) ? \App\Http\Controllers\MapPage::themeHref('map.lots', 'lot:' . $b['bbl'], \App\Custom\PlaceLabel::label($b['address'] ?? null, $bin), [18, $lat, $lng]) : null" /></div>
			@endif
			@if (count($distLinks))
				<div class="db-card mb-3"><div class="db-card-body">
					<h2 class="db-card-title">Districts</h2>
					<ul class="list-unstyled mb-0">
						@foreach ($distLinks as $dl)
							<li class="mb-1">@if ($dl['href'])<a href="{{ $dl['href'] }}">{{ $dl['label'] }} {{ $dl['id'] }}</a>@else{{ $dl['label'] }} {{ $dl['id'] }}@endif</li>
						@endforeach
					</ul>
				</div></div>
			@endif
			@if (count($b['schools'] ?? []))
				<div class="db-card mb-3"><div class="db-card-body">
					<h2 class="db-card-title">Zoned schools</h2>
					@foreach ($b['schools'] as $sz)
						<div class="mb-2">
							<div class="small fw-semibold">{{ $sz['name'] }}</div>
							@if ($sz['school_code'])
								<a href="{{ url('/s/' . $sz['school_code'] . '-' . ($sz['school_slug'] ?: strtolower($sz['school_code'])) . '/enrollment') }}">{{ $sz['link_label'] }}</a>
							@else
								{{ $sz['link_label'] }}
							@endif
						</div>
					@endforeach
					<p class="small text-muted mb-0">Source: NYC DOE school zones, NYC Open Data.</p>
				</div></div>
			@endif
		</div>
	</div>

	{{-- ===== Who owns it, and who manages it (owner, 2026-12-04: two groupings, an owner portfolio and a
	     management portfolio; `manager` is absent from an api2 without management portfolios) ===== --}}
	@php $mgr = is_array($own) ? ($own['manager'] ?? null) : null; @endphp
	@if (is_array($own) && ($own['landlord'] || $own['corporate'] || $own['portfolio'] || $mgr))
		<h2 class="h5 mb-2"><i class="bi bi-person-badge"></i> {{ $mgr ? 'Who owns and manages it' : 'Who owns it' }}</h2>
		<div class="row g-3 mb-4">
			@if ($own['landlord'])
				<div class="col-md-4"><div class="db-card h-100"><div class="db-card-body">
					<h3 class="db-card-title">Registered owner</h3>
					<div class="fw-semibold mb-2">{{ \App\Custom\DisplayCase::name($own['landlord']['corp'] ?: ($own['landlord']['head_officer'] ?: null)) ?? '—' }}</div>
					<dl class="db-meta-list">
						<dt>Head officer</dt><dd>{{ \App\Custom\DisplayCase::name($own['landlord']['head_officer'] ?? null) ?? '—' }}</dd>
						<dt>Business address</dt><dd>{{ \App\Custom\DisplayCase::address($own['landlord']['business_address'] ?? null) ?? '—' }}</dd>
						<dt>Registrations</dt><dd>{{ number_format($own['landlord']['registrations'] ?? 0) }} on file for this lot</dd>
					</dl>
					@if ($own['vendor'])
						<p class="mt-2 mb-0"><a href="{{ route('procurement.vendor', $own['vendor']['vendor_id']) }}"><i class="bi bi-briefcase"></i> Also a City vendor: see its contracts</a></p>
					@endif
					<p class="small text-muted mt-2 mb-0">Source: HPD registration contacts.</p>
				</div></div></div>
			@endif
			@if ($own['corporate'])
				<div class="col-md-4"><div class="db-card h-100"><div class="db-card-body">
					<h3 class="db-card-title">Corporate record</h3>
					<div class="fw-semibold mb-2">{{ \App\Custom\DisplayCase::name($own['corporate']['entity_name'] ?? null) ?? '—' }}</div>
					<dl class="db-meta-list">
						<dt>Type</dt><dd>{{ $own['corporate']['entity_type'] ?? '—' }}</dd>
						<dt>Filed</dt><dd>{{ $own['corporate']['filing_date'] ?? '—' }}</dd>
						<dt>DOS ID</dt><dd class="is-mono"><a href="https://apps.dos.ny.gov/publicInquiry/" target="_blank" rel="noopener">{{ $own['corporate']['dos_id'] ?? '—' }}</a></dd>
						@if (!empty($own['corporate']['ceo_name']))<dt>CEO</dt><dd>{{ \App\Custom\DisplayCase::name($own['corporate']['ceo_name']) }}</dd>@endif
						@if (!empty($own['corporate']['registered_agent']))<dt>Process agent</dt><dd>{{ \App\Custom\DisplayCase::name($own['corporate']['registered_agent']) }}</dd>@endif
					</dl>
					<p class="small text-muted mt-2 mb-0">Source: NY Department of State, active corporations.</p>
				</div></div></div>
			@endif
			@if ($own['portfolio'])
				@php $pf = $own['portfolio']; $ownerLabel = \App\Custom\DisplayCase::name(($own['landlord']['corp'] ?? null) ?: ($own['landlord']['head_officer'] ?? null)); @endphp
				<div class="col-md-4"><div class="db-card h-100"><div class="db-card-body">
					<h3 class="db-card-title">Owner portfolio</h3>
					<p class="small text-muted mb-2">Owned by {{ $ownerLabel ?: 'this owner' }}: {{ number_format($pf['building_count']) }} {{ $pf['building_count'] === 1 ? 'building' : 'buildings' }}{{ $pf['units_total'] ? ', ' . number_format($pf['units_total']) . ' units' : '' }}, linked through their owners' HPD registration contacts.</p>
					<ul class="list-unstyled mb-0 small">
						@foreach ($pf['buildings'] as $pb)
							<li class="d-flex justify-content-between gap-2 py-1 border-bottom">
								<x-db.place :address="$pb['address']" :bin="$pb['bin']" :bbl="$pb['bbl']" :href="$pb['bin'] && (string) $pb['bin'] !== $bin ? route('building', ['bin' => $pb['bin']]) : null" />
								<span class="text-muted text-nowrap">{{ $pb['units'] !== null ? number_format($pb['units']) . ' units · ' : '' }}{{ number_format($pb['open_violations']) }} open</span>
							</li>
						@endforeach
						@if ($pf['more'] > 0)<li class="py-1 text-muted">and {{ number_format($pf['more']) }} more</li>@endif
					</ul>
					@if (!empty($b['bbl']))
						<p class="mt-2 mb-0 small"><a href="{{ route('owner', ['bbl' => $b['bbl']]) }}">View the owner portfolio <i class="bi bi-arrow-right"></i></a></p>
					@endif
				</div></div></div>
			@endif
			@if ($mgr)
				<div class="col-md-4"><div class="db-card h-100"><div class="db-card-body">
					<h3 class="db-card-title">Managed by</h3>
					<div class="fw-semibold mb-2">{{ \App\Custom\DisplayCase::name($mgr['name'] ?: null) ?? '—' }}</div>
					<dl class="db-meta-list">
						@if (!empty($mgr['agent_person']))<dt>Agent contact</dt><dd>{{ \App\Custom\DisplayCase::name($mgr['agent_person']) }}</dd>@endif
						@if (!empty($mgr['site_manager']))<dt>Site manager</dt><dd>{{ \App\Custom\DisplayCase::name($mgr['site_manager']) }}</dd>@endif
						<dt>Business address</dt><dd>{{ \App\Custom\DisplayCase::address($mgr['business_address'] ?? null) ?? '—' }}</dd>
						<dt>Management portfolio</dt><dd>{{ number_format($mgr['building_count']) }} {{ $mgr['building_count'] === 1 ? 'building' : 'buildings' }}</dd>
					</dl>
					@if (!empty($b['bbl']))
						<p class="mt-2 mb-0 small"><a href="{{ route('management', ['bbl' => $b['bbl']]) }}">View the management portfolio <i class="bi bi-arrow-right"></i></a></p>
					@endif
					<p class="small text-muted mt-2 mb-0">The managing agent on this lot's HPD registration. Its buildings have other owners: who manages, not who owns.</p>
				</div></div></div>
			@endif
		</div>
	@endif

	{{-- ===== Housing records (NYCDB) ===== --}}
	<h2 class="h5 mb-2"><i class="bi bi-clipboard-data"></i> Housing records</h2>
	@if (!$hOk)
		<p class="text-muted">Housing records are not available right now{{ is_array($h) && !empty($h['reason']) ? ': ' . $h['reason'] : '' }}.</p>
	@elseif (!count($h['tables'] ?? []))
		<p class="text-muted">No housing records are on file for this lot.</p>
	@else
		<div class="db-table-wrap mb-3" id="housingRecords">
			<div class="db-tabs-wrap px-2"><nav class="db-tabs" role="tablist" style="overflow-x: auto;">
				@foreach ($h['tables'] as $ti => $t)
					<button type="button" class="db-tab{{ $ti === 0 ? ' is-active' : '' }}" role="tab" data-tab="{{ $t['key'] }}" aria-selected="{{ $ti === 0 ? 'true' : 'false' }}">{{ $t['name'] }} <span class="db-badge db-badge-neutral">{{ number_format($t['count']) }}</span></button>
				@endforeach
			</nav></div>
			@foreach ($h['tables'] as $ti => $t)
				<div class="px-3 py-3" data-panel="{{ $t['key'] }}" @if ($ti !== 0) hidden @endif>
					<div class="db-table-scroll"><table class="db-table">
						<thead><tr>@foreach ($t['columns'] as $c)<th @if (in_array($c['format'], ['money', 'number'], true)) class="text-end" @endif>{{ $c['label'] }}</th>@endforeach</tr></thead>
						<tbody>
							@foreach ($t['rows'] as $row)
								<tr>@foreach ($t['columns'] as $ci => $c)<td @if (in_array($c['format'], ['money', 'number'], true)) class="text-end" @endif>{{ $cell($row[$ci] ?? null, $c['format']) }}</td>@endforeach</tr>
							@endforeach
						</tbody>
					</table></div>
					<div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mt-2 small text-muted">
						<span>Source: {{ $t['name'] }} · {{ $t['agency'] }} · <a href="https://data.cityofnewyork.us/d/{{ $t['dataset'] }}" target="_blank" rel="noopener">NYC Open Data</a></span>
						@if ($t['count'] > count($t['rows']))
							<span>Showing {{ count($t['rows']) }} of {{ number_format($t['count']) }} · <button type="button" class="db-btn db-btn-ghost db-btn-sm" data-load-all="{{ $t['key'] }}">Load all</button></span>
						@endif
					</div>
				</div>
			@endforeach
		</div>
		@if (count($h['empty'] ?? []))
			<details class="mb-4"><summary class="small text-muted">No records in {{ count($h['empty']) }} other datasets</summary>
				<p class="small mt-2">
					@foreach ($h['empty'] as $e)<a class="db-chip me-1 mb-1" href="https://data.cityofnewyork.us/d/{{ $e['dataset'] }}" target="_blank" rel="noopener">{{ $e['agency'] }}: {{ $e['name'] }}</a>@endforeach
				</p>
			</details>
		@endif
	@endif
@endif

</div>
</div>
@endsection

@section('scripts')
@php
	// ⚠ Read by this section, so set from the unconditional top of the section.
	$mapLat = is_array($b ?? null) ? ($b['lat'] ?? null) : null;
	$mapLng = is_array($b ?? null) ? ($b['lng'] ?? null) : null;
	$recordsBase = url('/building/' . $bin . '/records');
@endphp
@include('sub.maplibre')
<script>
document.addEventListener('DOMContentLoaded', function () {
	// The location map: one marker on Databook's basemap (DBBasemap).
	var lat = @json($mapLat), lng = @json($mapLng);
	if (window.DBBasemap && lat !== null && lng !== null && document.getElementById('buildingMap')) {
		var map = DBBasemap.small('buildingMap', { center: [lng, lat], zoom: 16 });
		new maplibregl.Marker({ color: getComputedStyle(document.documentElement).getPropertyValue('--db-primary').trim() })
			.setLngLat([lng, lat]).addTo(map);
	}

	// Housing record tabs.
	var wrap = document.getElementById('housingRecords');
	if (!wrap) { return; }
	wrap.addEventListener('click', function (e) {
		var tab = e.target.closest('[data-tab]');
		if (tab) {
			wrap.querySelectorAll('[data-tab]').forEach(function (t) {
				t.classList.toggle('is-active', t === tab);
				t.setAttribute('aria-selected', t === tab ? 'true' : 'false');
			});
			wrap.querySelectorAll('[data-panel]').forEach(function (p) { p.hidden = p.dataset.panel !== tab.dataset.tab; });
			return;
		}
		// "Load all": the whole dataset for this building, same-origin, rendered with
		// the same columns (textContent, never innerHTML).
		var btn = e.target.closest('[data-load-all]');
		if (!btn) { return; }
		var panel = btn.closest('[data-panel]');
		btn.disabled = true; btn.textContent = 'Loading…';
		fetch(@json($recordsBase) + '/' + encodeURIComponent(btn.dataset.loadAll))
			.then(function (r) { return r.json(); })
			.then(function (d) {
				if (!d || !d.available) { btn.textContent = 'Unavailable'; return; }
				var tbody = panel.querySelector('tbody'); tbody.innerHTML = '';
				var fmt = function (v, f) {
					if (v === null || v === undefined || v === '') { return '—'; }
					if (f === 'money') { var n = Number(String(v).replace(/[^0-9.\-]/g, '')); return isNaN(n) ? String(v) : '$' + Math.round(n).toLocaleString(); }
					if (f === 'number') { var k = Number(v); return isNaN(k) ? String(v) : k.toLocaleString(); }
					if (f === 'date') { return DBDate.date(String(v)) || String(v); }
					var s = String(v); return s.length > 120 ? s.slice(0, 120) + '…' : s;
				};
				d.rows.forEach(function (row) {
					var tr = document.createElement('tr');
					d.columns.forEach(function (c, i) {
						var td = document.createElement('td');
						if (c.format === 'money' || c.format === 'number') { td.className = 'text-end'; }
						td.textContent = fmt(row[i], c.format);
						tr.appendChild(td);
					});
					tbody.appendChild(tr);
				});
				// The api caps "load all" (d.capped, d.limit; review 2026-11-14 L27): never call a capped list "all".
				btn.parentElement.textContent = d.capped
					? 'Showing the first ' + d.rows.length.toLocaleString() + (typeof d.count === 'number' ? ' of ' + d.count.toLocaleString() : '') + ' records'
					: 'Showing all ' + d.rows.length.toLocaleString() + ' records';
			})
			.catch(function () { btn.disabled = false; btn.textContent = 'Error, try again'; });
	});
});
</script>
@endsection
