@extends('layout')
@section('head')
	<meta name="description" content="A New York City facility from City Planning's Facilities Database: what it is, who runs and oversees it, its building and the capital projects at it." />
@endsection
@section('menubar')
	@include('sub.menubar', ['active' => 'districts'])
@endsection
@section('content')
{{-- /facility/{uid} (Facility::show; routers/facilities.py; Following plan §6d, Phase 5): one row of City Planning's
     Facilities Database. ⚠ FacDB compiles about 50 City and State sources once a year: a facility that leaves it is
     "no longer listed", never "closed", and nothing here says it is open now. The capital projects are those whose
     mapped point lies near the facility's; a project without a map point, or a long one centred elsewhere, is
     missed, and the page says so. --}}
@php
	$fx = fn ($v) => trim((string) ($v ?? '')) !== '' ? \App\Http\Controllers\Facility::title((string) $v) : null;
	$type = $f ? ($fx($f['factype']) ?? $fx($f['facsubgrp'])) : null;
	$orgHref = $f && !empty($f['org_id']) && !empty($f['org_name'])
		? route('orgProfile', ['id' => $f['org_id'], 'orgslug' => \Illuminate\Support\Str::slug($f['org_name'])]) : null;
	$bin = $f && preg_match('/^[1-5][0-9]{6}$/', (string) ($f['bin'] ?? '')) && !preg_match('/^[1-5]000000$/', (string) $f['bin']) ? (string) $f['bin'] : null;
	$bbl = $f && preg_match('/^[1-5][0-9]{9}/', (string) ($f['bbl'] ?? '')) ? substr((string) $f['bbl'], 0, 10) : null;
@endphp
<div class="db-profile-header">
	<div class="inner_container">
		<div class="container">
			<div class="db-profile-header-top">
				<div class="db-profile-main">
					<div class="db-profile-kicker"><span class="db-type-label">Facility</span></div>
					<h1 class="db-profile-title">{{ $name }}</h1>
					@if ($f)
						<p class="db-profile-subtitle">{{ $type }}@if ($fx($f['facgroup']) && $fx($f['facgroup']) !== $type) · {{ $fx($f['facgroup']) }}@endif</p>
						<div class="db-profile-meta">
							@if ($fx($f['facdomain']))<span class="db-badge db-badge-neutral">{{ $fx($f['facdomain']) }}</span>@endif
						</div>
						{{-- Follow this facility (Following plan §6d): its record, its building, capital work at it. --}}
						<x-db.follow kind="facility" :target="$uid" :params="array_filter(['lat' => $map['lat'] ?? null, 'lng' => $map['lng'] ?? null, 'bbl' => $bbl], fn ($v) => $v !== null)" class="d-flex flex-wrap gap-2 mt-2" />
					@endif
				</div>
			</div>
		</div>
	</div>
</div>

<div class="inner_container">
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
@if (!$f)
	<div class="db-alert db-alert-warning">This facility could not be read just now. Please try again later.</div>
@else
	<div class="row g-4">
		<div class="col-lg-7">
			<section class="db-card mb-4" aria-labelledby="fac-what">
				<div class="db-card-body">
					<h2 class="h5" id="fac-what">What it is</h2>
					<dl class="row mb-2">
						<dt class="col-sm-4">Address</dt>
						<dd class="col-sm-8"><x-db.place :address="$f['address'] ? $f['address'] . ($f['city'] ? ', ' . $f['city'] : '') : null" :bin="$bin" :bbl="$bbl" :href="$bin ? route('building', ['bin' => $bin]) : null" /></dd>
						@if ($fx($f['opname']))<dt class="col-sm-4">Run by</dt><dd class="col-sm-8">{{ $fx($f['opname']) }}@if ($fx($f['optype'])) <span class="db-my-muted">({{ $fx($f['optype']) }})</span>@endif</dd>@endif
						@if ($fx($f['overagency']))<dt class="col-sm-4">Overseen by</dt><dd class="col-sm-8">@if ($orgHref)<a href="{{ $orgHref }}">{{ $fx($f['overagency']) }}</a>@else{{ $fx($f['overagency']) }}@endif</dd>@endif
						@if (is_numeric($f['capacity'] ?? null) && (float) $f['capacity'] > 0)<dt class="col-sm-4">Capacity</dt><dd class="col-sm-8">{{ number_format((float) $f['capacity']) }}@if ($f['captype']) {{ strtolower((string) $f['captype']) }}@endif</dd>@endif
						@if ($f['datasource'])<dt class="col-sm-4">Listed by</dt><dd class="col-sm-8"><code>{{ $f['datasource'] }}</code>, in City Planning's Facilities Database</dd>@endif
					</dl>
					<p class="small db-my-muted mb-0">City Planning compiles this database once a year from about 50 City and State sources. It says what was listed, not whether the facility is open today.</p>
				</div>
			</section>

			<section class="db-card mb-4" aria-labelledby="fac-capital">
				<div class="db-card-body">
					<h2 class="h5" id="fac-capital">Capital projects at it</h2>
					@if ($capital === null)
						<p class="db-my-muted mb-0">Capital projects could not be read just now.</p>
					@elseif (!$capital)
						<p class="db-my-muted mb-0">No current capital project is mapped within about {{ $nearMetres }} metres. A project with no map point, or a long one (a street, a greenway) mapped by its middle, would not show here.</p>
					@else
						<ul class="list-unstyled mb-2">
							@foreach ($capital as $c)
								<li class="mb-2">
									<a href="{{ url('/p/' . rawurlencode($c['agency_key'] . $c['fms_id'])) }}">{{ $c['description'] ?: $c['fms_id'] }}</a>
									<div class="small db-my-muted">{{ $c['agency_name'] }}@if ($c['current_phase']) · {{ $c['current_phase'] }}@endif @if ($c['forecast_completion']) · forecast to finish {{ \App\Custom\DateText::month($c['forecast_completion']) }}@endif · mapped {{ $c['metres'] }} m away</div>
								</li>
							@endforeach
						</ul>
						<p class="small db-my-muted mb-0">Current projects whose mapped point is within about {{ $nearMetres }} metres. A project with no map point would not show here.</p>
					@endif
				</div>
			</section>
		</div>
		<div class="col-lg-5">
			@if ($map)
				<section class="db-card mb-4" aria-label="Map">
					<div id="facilityMap" style="height: 260px;" role="img" aria-label="Map showing {{ $name }}"></div>
				</section>
			@endif
			<section class="db-card" aria-labelledby="fac-around">
				<div class="db-card-body">
					<h2 class="h5" id="fac-around">Around it</h2>
					<ul class="list-unstyled mb-0">
						@if ($bin)<li><a href="{{ route('building', ['bin' => $bin]) }}">Its building</a>: permits, violations and owner</li>@endif
						@if ($f['cd'])<li>@php $cdHref = \App\Custom\DistrictName::href('cd', (string) $f['cd'], null); @endphp
							@if ($cdHref)<a href="{{ $cdHref }}">Community District {{ (int) substr((string) $f['cd'], 1) }}</a>@else Community District {{ (int) substr((string) $f['cd'], 1) }}@endif</li>@endif
						@if ($f['council'])<li>@php $ccHref = \App\Custom\DistrictName::href('cc', (string) (int) $f['council'], null); @endphp
							@if ($ccHref)<a href="{{ $ccHref }}">Council District {{ (int) $f['council'] }}</a>@else Council District {{ (int) $f['council'] }}@endif</li>@endif
						<li><a href="{{ route('map.facilities') }}">City Facilities map</a></li>
					</ul>
				</div>
			</section>
		</div>
	</div>
@endif
</div>
</div>
@endsection

@section('scripts')
@if ($map)
<script>
document.addEventListener('DOMContentLoaded', function () {
	var el = document.getElementById('facilityMap'), p = @json($map);
	if (!el || !window.DBBasemap) { return; }
	var map = DBBasemap.small(el, { center: [p.lng, p.lat], zoom: 15.5 });
	var pin = new maplibregl.Marker({ color: DBMapTheme.primary() }).setLngLat([p.lng, p.lat]).addTo(map);
	pin.getElement().setAttribute('aria-label', @json($name));
});
</script>
@endif
@endsection
