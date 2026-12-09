{{-- The Positions tab's visuals (2026-10-26, the title page redesign): budgeted positions and
     their mean in every Position Schedule publication, and where the newest publication's
     positions sit. From /get/titles/{id}/positions-history, read with the rollup's rules, so
     the newest total is the Overview's. Budgeted pay of full-time positions, not pay received. --}}
@php
	$ph = $positionsHistory ?? null;
	if (is_array($ph) && !array_key_exists('available', $ph))
		$ph = false;   // an error body ({"detail": ...}) is a failed call
	$pubs = is_array($ph) ? array_values(array_filter($ph['publications'] ?? [], fn ($r) => $r['positions'])) : [];
	$newest = is_array($ph) ? ($ph['newest'] ?? null) : null;
	$pubDay = fn ($p) => preg_match('/^\d{8}$/', (string)$p) ? \App\Custom\DateText::date((string)$p) : $p;
	$unitRows = $newest['rows'] ?? [];
	$unitTotal = array_sum(array_column($unitRows, 'positions'));
	$unitMean = $unitTotal ? round(array_sum(array_map(fn ($r) => $r['positions'] * $r['mean'], $unitRows)) / $unitTotal) : null;
	$money = fn ($v) => $v === null ? '—' : '$' . number_format($v);
@endphp
@if ($ph === false)
	<div class="db-alert db-alert-warning mb-4"><div class="db-alert-body">This title’s positions across publications could not be loaded just now; the table below still lists them.</div></div>
@elseif (count($pubs) > 1)
	@php
		$first = $pubs[0]; $last = end($pubs);
		$peak = max(array_column($pubs, 'positions'));
		$means = array_values(array_filter(array_column($pubs, 'mean'), fn ($v) => $v !== null));
	@endphp
	<div class="db-title-charts mb-4">
		<section class="db-title-chart">
			<h2 class="h6 mb-1">Positions, each publication</h2>
			<svg viewBox="0 0 480 72" preserveAspectRatio="none" role="img" aria-label="Budgeted positions in {{ count($pubs) }} Position Schedule publications, {{ $pubDay($first['publication']) }} to {{ $pubDay($last['publication']) }}: {{ number_format($first['positions']) }} to {{ number_format($last['positions']) }}">
				<polyline fill="none" style="stroke: var(--db-accent)" stroke-width="2.5" stroke-linejoin="round" vector-effect="non-scaling-stroke" points="{{ \App\Custom\LineChart::points(array_column($pubs, 'positions')) }}"></polyline>
			</svg>
			<p class="db-title-chart-note">{{ number_format($first['positions']) }} on {{ $pubDay($first['publication']) }}, {{ number_format($last['positions']) }} on {{ $pubDay($last['publication']) }}{{ $peak > $last['positions'] && $peak > $first['positions'] ? '; the most was ' . number_format($peak) : '' }}. {{ count($pubs) }} publications.</p>
		</section>
		@if (count($means) > 1)
			<section class="db-title-chart">
				<h2 class="h6 mb-1">Budgeted mean pay, each publication</h2>
				<svg viewBox="0 0 480 72" preserveAspectRatio="none" role="img" aria-label="Budgeted mean pay in each publication: {{ $money($means[0]) }} to {{ $money(end($means)) }}">
					<polyline fill="none" style="stroke: var(--db-primary)" stroke-width="2.5" stroke-linejoin="round" vector-effect="non-scaling-stroke" points="{{ \App\Custom\LineChart::points($means) }}"></polyline>
				</svg>
				<p class="db-title-chart-note">{{ $money($means[0]) }} on {{ $pubDay($first['publication']) }}, {{ $money(end($means)) }} on {{ $pubDay($last['publication']) }}: positions-weighted, budgeted, not pay received.</p>
			</section>
		@endif
	</div>
@endif
@if ($unitRows)
	@php $unitPeak = max(array_column($unitRows, 'positions')) ?: 0; @endphp
	<section class="mb-4">
		<h2 class="h6 mb-1">Where the positions sit, {{ $pubDay($newest['publication']) }}</h2>
		<div class="table-responsive">
			<table class="table db-table">
				<thead><tr><th>Agency · unit of appropriation</th><th class="text-end">Positions</th><th style="width: 22%">Share</th><th class="text-end">Minimum</th><th class="text-end">Mean</th><th class="text-end">Maximum</th></tr></thead>
				<tbody>
				@foreach ($unitRows as $i => $r)
					<tr @if ($i >= 15) class="title-unit-more d-none" @endif>
						<td>@if ($r['org_id'])<a href="/o/{{ $r['org_id'] }}-{{ Str::slug($r['org_name'] ?? $r['agency'], '-') }}">{{ $r['org_name'] ?? $r['agency'] }}</a>@else{{ $r['agency'] }}@endif · {{ trim(($r['ua_code'] ?? '') . ' ' . ($r['ua_name'] ?? '')) }}</td>
						<td class="text-end">{{ number_format($r['positions']) }}</td>
						{{-- The bar is drawn against the largest unit, and the share of all positions is written beside
						     it: drawn against the total, every bar but one was a sliver (owner, 2026-11-17). --}}
						<td><div class="d-flex align-items-center gap-2"><span class="db-title-share flex-grow-0" style="width: {{ $unitPeak ? round(80 * $r['positions'] / $unitPeak, 1) : 0 }}%"></span><span class="small text-muted">{{ $unitTotal ? number_format(100 * $r['positions'] / $unitTotal, 1) : 0 }}%</span></div></td>
						<td class="text-end">{{ $money($r['min']) }}</td>
						<td class="text-end">{{ $money($r['mean']) }}</td>
						<td class="text-end">{{ $money($r['max']) }}</td>
					</tr>
				@endforeach
				@if (count($unitRows) > 1)
					<tr class="fw-semibold"><td>{{ count($unitRows) > 15 ? 'Total, all ' . count($unitRows) . ' units' : 'Total' }}</td><td class="text-end">{{ number_format($unitTotal) }}</td><td></td><td></td><td class="text-end">{{ $money($unitMean) }}</td><td></td></tr>
				@endif
				</tbody>
			</table>
		</div>
		@if (count($unitRows) > 15)
			{{-- Clerical Associate's newest publication has 119 units: the largest 15, then all. --}}
			<button type="button" class="db-btn db-btn-outline db-btn-sm"
				onclick="document.querySelectorAll('.title-unit-more').forEach(function (e) { e.classList.remove('d-none') }); this.remove();">Show all {{ count($unitRows) }} units</button>
		@endif
	</section>
@endif
