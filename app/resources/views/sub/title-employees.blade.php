{{-- The Employees tab's visuals (2026-10-26, the title page redesign): people on the Civil
     List each calendar year (the series the Overview draws), and the newest year's pay
     spread (/get/titles/{id}/pay-spread): yearly rates in twelve bands, hourly or daily
     rates apart and never on that axis (the rollup's SALARIED_MIN). People's own rates,
     not budgeted pay. Counts of people, never a sum of rates. --}}
@php
	$ps = $paySpread ?? null;
	if (is_array($ps) && !array_key_exists('available', $ps))
		$ps = false;   // an error body ({"detail": ...}) is a failed call
	$years = is_array($peopleByYear ?? null) ? array_values(array_filter($peopleByYear, fn ($r) => isset($r['year'], $r['employees']))) : [];
	$yearly = is_array($ps) ? ($ps['yearly'] ?? ['count' => 0]) : ['count' => 0];
	$otherRates = is_array($ps) ? ($ps['other'] ?? ['count' => 0]) : ['count' => 0];
	$bands = is_array($ps) ? ($ps['bands'] ?? []) : [];
	$bandMax = $bands ? max(1, max(array_column($bands, 'people'))) : 1;
	$cash = fn ($v, $cents = false) => '$' . number_format($v, $cents ? 2 : 0);
@endphp
<div class="db-title-charts mb-4">
	@if (count($years) > 1)
		@php $vals = array_map(fn ($r) => (int)$r['employees'], $years); $first = $years[0]; $last = end($years); $peak = max($vals); @endphp
		<section class="db-title-chart">
			<h2 class="h6 mb-1">People each year</h2>
			<svg viewBox="0 0 480 72" preserveAspectRatio="none" role="img" aria-label="People on the Civil List in this title each calendar year, {{ $first['year'] }} to {{ $last['year'] }}: {{ number_format($first['employees']) }} to {{ number_format($last['employees']) }}">
				<polyline fill="none" style="stroke: var(--db-accent)" stroke-width="2.5" stroke-linejoin="round" vector-effect="non-scaling-stroke" points="{{ \App\Custom\LineChart::points($vals) }}"></polyline>
			</svg>
			<p class="db-title-chart-note">{{ number_format($first['employees']) }} in {{ $first['year'] }}, {{ number_format($last['employees']) }} in {{ $last['year'] }}{{ $peak > $last['employees'] && $peak > $first['employees'] ? '; the most was ' . number_format($peak) : '' }}.</p>
		</section>
	@endif
	@if ($ps === false)
		<div class="db-alert db-alert-warning"><div class="db-alert-body">This title’s pay spread could not be loaded just now; the table below still lists every rate.</div></div>
	@elseif ($yearly['count'] || $otherRates['count'])
		<section class="db-title-chart">
			<h2 class="h6 mb-1">What they are paid, {{ $ps['year'] }}</h2>
			@if ($bands)
				<div class="db-title-bands" role="img" aria-label="People on a yearly rate in twelve pay bands from {{ $cash($yearly['min']) }} to {{ $cash($yearly['max']) }}: {{ implode(', ', array_map(fn ($b) => number_format($b['people']), $bands)) }}">
					@foreach ($bands as $b)<span style="height: {{ $b['people'] ? max(2, round(100 * $b['people'] / $bandMax)) : 0 }}%"></span>@endforeach
				</div>
				<div class="db-title-bands-axis"><span>{{ $cash($yearly['min']) }}</span><span>{{ $cash($yearly['max']) }} a year</span></div>
				<p class="db-title-chart-note">{{ number_format($yearly['count']) }} on a yearly rate, median {{ $cash($yearly['median']) . (($yearly['at_max'] ?? 0) > 1 ? '; ' . number_format($yearly['at_max']) . ' (' . round(100 * $yearly['at_max'] / $yearly['count']) . '%) at ' . $cash($yearly['max']) . ', the highest on the list' : '') }}.</p>
			@endif
			@if ($otherRates['count'])
				<p class="db-title-chart-note">{{ number_format($otherRates['count']) }} {{ $otherRates['count'] == 1 ? 'person is' : 'people are' }} on an hourly or daily rate: {{ $otherRates['min'] == $otherRates['max'] ? $cash($otherRates['min'], true) : $cash($otherRates['min'], true) . '–' . $cash($otherRates['max'], true) }} (the Civil List doesn’t name the unit).</p>
			@endif
		</section>
	@endif
</div>
