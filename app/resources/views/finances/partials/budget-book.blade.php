{{-- ============================================================
     THE BUDGET BOOK: the City's expense budget for ONE fiscal year. ONE partial for
     the Finances overview's Expense budget band AND the Budget page, which leads with
     it, so the two cannot disagree (site_consistency:
     the_finances_overview_states_each_pages_lead). Needs $stages (/oce/budget/stages:
     OMB, one publication per stage) and $summary (/oce/budget/summary: Checkbook, the
     same year). Computes nothing; `bookChart` names the canvas.
     ============================================================ --}}
@php
    $short = \App\Custom\Money::short(...);
    $stAvail = $stages['available'] ?? false;
    $cbAvail = $summary['available'] ?? false;
    $fy = $stages['fiscal_year'] ?? ($summary['fiscal_year'] ?? null);
    $st = $stages['stages'] ?? [];
    $t = $summary['totals'] ?? [];
    $pubDate = function ($d) {
        $d = (string) $d;
        return strlen($d) >= 8 ? \App\Custom\DateText::month(substr($d, 0, 8)) : '';
    };
    $byYear = $summary['by_year'] ?? [];
    $partial = $summary['partial'] ?? [];
    $chart = ['labels' => array_map(fn ($y) => 'FY' . $y['year'], $byYear), 'series' => [
        ['label' => 'Modified', 'data' => array_column($byYear, 'modified'), 'color' => 'navy'],
        ['label' => 'Spent', 'data' => array_column($byYear, 'spent'), 'color' => 'accent']]];
@endphp
@if(!$stAvail && !$cbAvail)
    <x-db.empty title="The expense budget is not available right now." />
@else
    @if($stAvail && $st)
        <h3 class="fin-book-h">FY{{ $fy }}: the budget at each <x-db.term slug="budget-stage">stage</x-db.term>
            <span class="fin-book-src">OMB, NYC Open Data</span></h3>
        <div class="db-stat-grid fin-stage-grid mb-3">
            @foreach(['Preliminary', 'Executive', 'Adopted'] as $name)
                @php $s = $st[$name] ?? null; @endphp
                <x-db.stat :label="$name . ($s ? ' · ' . $pubDate($s['publication_date']) : '')" :accent="$name === 'Adopted'"
                    :sub="$s ? ('PS ' . $short($s['ps']) . ' · OTPS ' . $short($s['otps']) . ' · ' . number_format($s['positions']) . ' positions') : 'not published'">
                    {{ $s ? $short($s['total']) : '—' }}
                </x-db.stat>
            @endforeach
        </div>
    @endif
    @if($cbAvail)
        <h3 class="fin-book-h">How FY{{ $summary['fiscal_year'] ?? $fy }} went <span class="fin-book-src">Checkbook NYC</span></h3>
        <div class="db-stat-grid mb-3">
            <x-db.stat label="Adopted" sub="the same figure as OMB's">{{ $short($t['adopted'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Modified" sub="by year end">{{ $short($t['modified'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Committed">{{ $short($t['committed'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Spent" :sub="number_format(($t['utilization'] ?? 0) * 100, 1) . '% of modified'">{{ $short($t['spent'] ?? 0) }}
                <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>Spent divided by the modified budget, both from Checkbook NYC.</dd></dl></x-db.provenance-mark></x-db.stat>
        </div>
        @if($byYear)
            <div class="db-chart-card">
                <div class="db-chart-head"><span class="db-chart-title">Modified budget and spending, closed fiscal years</span></div>
                <div class="db-chart-body" style="height: 240px;"><canvas id="{{ $bookChart ?? 'budgetBookChart' }}" data-fin-chart='@json($chart)'></canvas></div>
                @if($partial)
                    <p class="fin-note fin-chart-note">
                        @foreach($partial as $p)FY{{ $p['year'] }} ({{ $short($p['spent'] ?? 0) }} spent so far)@if(!$loop->last), @endif @endforeach
                        {{ count($partial) === 1 ? 'is' : 'are' }} still in progress and not drawn: a part-year bar would read as a fall in spending.
                    </p>
                @endif
            </div>
        @endif
    @endif
@endif
