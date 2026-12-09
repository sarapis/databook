@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

{{-- ============================================================
     /finances/revenue: what the City expected to collect and what it collected
     (Checkbook NYC, /oce/revenue/*). Leads with the revenue book (the overview's band),
     then each agency (grouped by organisation) and the largest categories. Computes nothing.
     ============================================================ --}}
@php
    $short = \App\Custom\Money::short(...);
    $fy = $revenue['fiscal_year'] ?? $revenue['latest_year'] ?? null;
    $years = array_column($revenue['by_year'] ?? [], 'year');
    $rows = $agencies['data'] ?? [];
    $cats = $revenue['by_category'] ?? [];
@endphp

@section('content')
@include('finances.partials.styles')
<div class="inner_container">
    <div class="container" style="padding-bottom: var(--db-space-6);">
        <x-db.page-head title="Revenue"
            description="What the City expected to collect, and what it collected: taxes, state and federal aid, charges and fees." />
        <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">
            The adopted and modified revenue budgets are what the City expected; <x-db.term slug="recognized-revenue">recognized revenue</x-db.term> is what it recorded as received.
        </p>
        @if($years)
            <form class="fin-year" method="get" action="{{ route('finances.revenue') }}">
                <h2>FY{{ $fy }}</h2>
                <label class="visually-hidden" for="finYear">Fiscal year</label>
                <select id="finYear" name="fiscal_year" class="form-select form-select-sm" style="width: auto;" onchange="this.form.submit()">
                    @foreach(array_reverse($years) as $y)<option value="{{ $y }}" @selected($y == $fy)>FY{{ $y }}</option>@endforeach
                </select>
                <noscript><button class="db-btn db-btn-secondary db-btn-sm">Show</button></noscript>
            </form>
        @endif

        @include('finances.partials.revenue-book', ['bookChart' => 'revenueBook'])

        <section class="fin-band" aria-labelledby="rev-ag-h">
            <h2 id="rev-ag-h" class="fin-band-title">By agency</h2>
            <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">FY{{ $fy }}: the agency that collects the revenue, which is not always the one that spends it.</p>
            @if($rows)
                <div class="db-table-wrap fin-table-wrap">
                    <table class="db-table">
                        <thead><tr><th>Agency</th><th class="fin-num">Adopted</th><th class="fin-num">Modified</th><th class="fin-num">Recognized</th><th class="fin-num">Realization</th></tr></thead>
                        <tbody>
                            @foreach($rows as $r)
                                <tr>
                                    <td class="fw-semibold">@if($r['org_id'] ?? null)<a href="{{ route('orgProfile', ['id' => $r['org_id'], 'orgslug' => \Illuminate\Support\Str::slug($r['name'] ?? $r['agency'])]) }}">{{ $r['name'] ?? $r['agency'] }}</a>@else{{ $r['agency'] }}@endif</td>
                                    <td class="fin-num" data-order="{{ $r['adopted'] }}">{{ $short($r['adopted']) }}</td>
                                    <td class="fin-num" data-order="{{ $r['modified'] }}">{{ $short($r['modified']) }}</td>
                                    <td class="fin-num" data-order="{{ $r['recognized'] }}">{{ $short($r['recognized']) }}</td>
                                    @if($r['realization'] === null)
                                        <td class="fin-num text-muted" data-order="-1" title="A modified revenue budget under {{ $short($agencies['realization_floor'] ?? 0) }}: the ratio would mislead.">—</td>
                                    @else
                                        <td class="fin-num" data-order="{{ $r['realization'] }}">{{ number_format($r['realization'] * 100, 1) }}%</td>
                                    @endif
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </div>
            @else
                <x-db.empty title="Revenue by agency is not available right now." />
            @endif
        </section>

        @if($cats)
            <section class="fin-band" aria-labelledby="rev-cat-h">
                <h2 id="rev-cat-h" class="fin-band-title">Largest revenue categories</h2>
                <div class="db-ranked-list mt-2">
                    @foreach($cats as $i => $c)
                        <div class="db-ranked-item">
                            <span class="db-ranked-rank">{{ $i + 1 }}</span>
                            <span class="db-ranked-name">{{ $c['category'] }}<span class="text-muted" style="font-size: var(--db-text-2xs);"> · {{ number_format(($c['realization'] ?? 0) * 100, 1) }}% realized</span></span>
                            <span class="db-ranked-value">{{ $short($c['recognized'] ?? 0) }}</span>
                        </div>
                    @endforeach
                </div>
            </section>
        @endif
    </div>
</div>
@endsection

@section('scripts')
	@include('finances.partials.charts-js')
@endsection
