{{-- ============================================================
     THE PAYROLL BOOK: what the City paid its workforce in ONE fiscal year, from NYC
     Open Data's Citywide Payroll (/oce/payroll/summary; owner, 2026-10-27: not
     Checkbook, whose feed files uniformed overtime under "other"). ONE partial for the
     Finances overview's Payroll band AND the Payroll page. Needs $payroll.
     ============================================================ --}}
@php
    $short = \App\Custom\Money::short(...);
    $t = $payroll['totals'] ?? [];
    $byYear = $payroll['by_year'] ?? [];
    $partial = $payroll['partial'] ?? [];
    $chart = ['labels' => array_map(fn ($y) => 'FY' . $y['year'], $byYear), 'series' => [
        ['label' => 'Total pay', 'data' => array_column($byYear, 'total_pay'), 'color' => 'navy'],
        ['label' => 'Overtime', 'data' => array_column($byYear, 'overtime'), 'color' => 'accent']]];
@endphp
@if(!($payroll['available'] ?? false) || !($payroll['latest_year'] ?? null))
    <x-db.empty title="Payroll is not available right now." />
@else
    <h3 class="fin-book-h">FY{{ $payroll['fiscal_year'] ?? $payroll['latest_year'] }} <span class="fin-book-src">NYC Open Data, Citywide Payroll</span></h3>
    <div class="db-stat-grid mb-3">
        <x-db.stat label="Total pay" sub="regular, overtime and other pay" :accent="true">{{ $short($t['total_pay'] ?? 0) }}</x-db.stat>
        <x-db.stat label="Regular pay">{{ $short($t['regular'] ?? 0) }}</x-db.stat>
        <x-db.stat label="Overtime" :sub="number_format(($t['ot_share'] ?? 0) * 100, 1) . '% of total pay'">{{ $short($t['overtime'] ?? 0) }}</x-db.stat>
        <x-db.stat label="People paid" sub="counted once in each agency">{{ number_format($t['people'] ?? 0) }}
            <x-db.provenance-mark tier="derived"><dl><dt>How</dt><dd>People with a payroll record in the year. The payroll has no employee ID, so a person is a name plus agency start date, counted once within each agency; someone paid by two agencies counts twice.</dd></dl></x-db.provenance-mark></x-db.stat>
    </div>
    @if($byYear)
        <div class="db-chart-card">
            <div class="db-chart-head"><span class="db-chart-title">Total pay and overtime, by fiscal year</span></div>
            <div class="db-chart-body" style="height: 240px;"><canvas id="{{ $bookChart ?? 'payrollBookChart' }}" data-fin-chart='@json($chart)'></canvas></div>
            @if($partial)
                <p class="fin-note fin-chart-note">
                    @foreach($partial as $p)FY{{ $p['year'] }}@if(!$loop->last), @endif @endforeach
                    {{ count($partial) === 1 ? 'is' : 'are' }} still in progress and not drawn.
                </p>
            @endif
        </div>
    @endif
@endif
