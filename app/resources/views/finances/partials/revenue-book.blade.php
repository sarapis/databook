{{-- ============================================================
     THE REVENUE BOOK: what the City expected to collect in ONE fiscal year, and what
     it collected (Checkbook NYC, /oce/revenue/summary). ONE partial for the Finances
     overview's Revenue band AND the Revenue page, which leads with it. Needs $revenue.
     ============================================================ --}}
@php
    $short = \App\Custom\Money::short(...);
    $t = $revenue['totals'] ?? [];
    $byYear = $revenue['by_year'] ?? [];
    $partial = $revenue['partial'] ?? [];
    // A year that has closed has a final modified budget, not an estimate.
    $closed = ($revenue['fiscal_year'] ?? null) !== null && ($revenue['latest_year'] ?? null) !== null
        && $revenue['fiscal_year'] <= $revenue['latest_year'];
    $chart = ['labels' => array_map(fn ($y) => 'FY' . $y['year'], $byYear), 'series' => [
        ['label' => 'Recognized', 'data' => array_column($byYear, 'recognized'), 'color' => 'navy']]];
@endphp
@if(!($revenue['available'] ?? false))
    <x-db.empty title="Revenue is not available right now." />
@else
    <h3 class="fin-book-h">FY{{ $revenue['fiscal_year'] ?? $revenue['latest_year'] }} <span class="fin-book-src">Checkbook NYC</span></h3>
    <div class="db-stat-grid mb-3">
        <x-db.stat label="Adopted" sub="revenue budget">{{ $short($t['adopted'] ?? 0) }}</x-db.stat>
        <x-db.stat label="Modified" :sub="$closed ? 'by year end' : 'current estimate'" :accent="true">{{ $short($t['modified'] ?? 0) }}</x-db.stat>
        <x-db.stat label="Recognized" sub="collected and booked">{{ $short($t['recognized'] ?? 0) }}</x-db.stat>
        <x-db.stat label="Realization" sub="recognized ÷ modified">{{ number_format(($t['realization'] ?? 0) * 100, 1) }}%
            <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Recognized revenue divided by the modified revenue budget, both from Checkbook NYC.</dd></dl></x-db.provenance-mark></x-db.stat>
    </div>
    @if($byYear)
        <div class="db-chart-card">
            <div class="db-chart-head"><span class="db-chart-title">Revenue recognized, closed fiscal years</span></div>
            <div class="db-chart-body" style="height: 240px;"><canvas id="{{ $bookChart ?? 'revenueBookChart' }}" data-fin-chart='@json($chart)'></canvas></div>
            @if($partial)
                <p class="fin-note fin-chart-note">
                    @foreach($partial as $p)FY{{ $p['year'] }}@if(!$loop->last), @endif @endforeach
                    {{ count($partial) === 1 ? 'is' : 'are' }} still in progress and not drawn.
                </p>
            @endif
        </div>
    @endif
@endif
