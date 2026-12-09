@extends('layout')

@section('head')
<style>
    /* Digital Services Analysis: one master agreement (2026-10-16). */
    .db-page-lead { max-width: none; }
    .ma-meta { display: flex; flex-wrap: wrap; gap: var(--db-space-1) var(--db-space-4); margin-bottom: var(--db-space-3); }
    .ma-meta dt { font-weight: 600; margin-right: var(--db-space-1); }
    .ma-meta div { display: flex; }
    .ma-chart { position: relative; height: 260px; }
</style>
@include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    // ⚠ Every variable the scripts section reads is set here, unconditionally.
    $m   = $master ?? null;
    $rec = $record ?? null;
    $fmtM = \App\Custom\Money::short(...);
    $cid     = $m['contract_id'] ?? ($rec['contract_id'] ?? $key);
    $title   = $m['title'] ?? ($rec['title'] ?? '');
    $vendor  = $m['vendor_name'] ?? ($rec['vendor_name'] ?? '');
    $vendorId = $m['vendor_id'] ?? ($rec['vendor_id'] ?? null);
    $agency  = $m['agency'] ?? ($rec['agency'] ?? '');
    $orgId   = $rec['org_id'] ?? null;
    $start   = $m['start_date'] ?? '';
    $end     = $m['end_date'] ?? ($rec['end_date'] ?? '');
    $term    = trim($start . ($start !== '' && $end !== '' ? ' to ' : '') . $end);
    $limit   = (float) ($m['authorized_limit'] ?? ($rec['ceiling'] ?? 0));
    $limitCb = ($m['limit_source'] ?? '') === 'checkbook';
    $source  = $m['source'] ?? ($rec['source'] ?? 'passport');
    $ctrId   = $rec['ctr_id'] ?? '';
    $status  = $m['status'] ?? null;
    $paid    = $m['paid_orders'] ?? null;
    $cbSpent = $m['cb_spent'] ?? null;
    $years   = $m['by_year'] ?? null;
    $yearsJs = [];
    $traced  = 0.0;
    foreach (($years ?? []) as $y) {
        $traced += (float) $y['paid'];
        $yearsJs[] = ['label' => 'FY' . $y['fy'], 'paid' => (float) $y['paid']];
    }
    $agencies = $m['by_agency'] ?? [];
    $payees   = $m['payees'] ?? [];
    $orders   = $m['orders'] ?? [];
    $ordersN  = (int) ($m['orders_total'] ?? 0);
    $family   = $m['family'] ?? '';
    $slug     = $m['slug'] ?? '';
    // The status, in words (precomputed: a directive beside punctuation does not compile).
    $cover = ($cbSpent !== null && $cbSpent > 0) ? round(100 * $traced / $cbSpent) : null;
    if ($m === null) {
        $statusText = 'What was bought under this agreement is not tracked here: only the licence agreements on the Products page are traced to their orders.';
    } elseif (!$paidLoaded || $paid === null) {
        $statusText = 'Payments are still loading. Try again in a minute.';
    } elseif ($status === 'measured') {
        $statusText = 'Measured: its ' . number_format($ordersN) . ' traced orders account for '
            . ($cover !== null ? $cover . '% of the ' . $fmtM($cbSpent) : 'all of what')
            . ' Checkbook reports spent through it.';
    } elseif ($status === 'checkbook_total') {
        $statusText = 'Its orders are not traced yet, so Paid is Checkbook\'s own total for the agreement, and the years below show only the '
            . $fmtM($traced) . ' that is traced so far.';
    } elseif ($status === 'partial') {
        $statusText = 'Partly traced: its orders account for ' . $fmtM($traced) . ' of the ' . $fmtM($cbSpent ?? 0)
            . ' Checkbook reports spent through it, so about ' . $fmtM(max(($cbSpent ?? 0) - $traced, 0)) . ' is not yet traced.';
    } else {
        $statusText = 'Not found in Checkbook\'s records, so nothing paid under it can be traced.';
    }
    // ⚠ A REQUIREMENTS contract's registered amount is the agency's ESTIMATE of need, not a
    // cap (Checkbook's contract type; 804 of 1,166 technology masters, 2026-10-18).
    $isReq   = (bool) ($m['requirements'] ?? false);
    $regAmt  = (float) ($m['registered_amount'] ?? 0);
    $cbForX  = (float) ($cbSpent ?? ($rec['spent'] ?? 0));
    $reqText = null;
    if ($isReq) {
        $reqText = 'This is a requirements contract: its registered amount is the agency\'s estimate of what it will order, not a cap.';
        if ($regAmt > 0 && $cbForX > $regAmt) {
            $reqText .= ' Checkbook reports ' . $fmtM($cbForX) . ' spent, ' . number_format($cbForX / $regAmt, 1)
                . ' times its registered estimate of ' . $fmtM($regAmt) . '.';
        }
    }
    $orgHref = !empty($orgId) ? \App\Custom\DigitalServicesScope::orgHref($orgId, $agency) : \App\Custom\DigitalServicesScope::agencyHref($agency);
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        @if (empty($siteFrame))
        <a href="{{ route('research.digital-reform.agreements') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Master agreements</a>
        @endif
        <h1>Master agreement {{ $cid }}</h1>
        @if ($title !== '')
        <p class="db-page-lead">{{ $title }}</p>
        @endif

        @if (!$available)
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">Master agreement data is not available right now. Please try again shortly.</div>
            </div>
        @else

        <dl class="ma-meta">
            <div><dt>Vendor</dt><dd class="mb-0">
                @if (!empty($vendorId))<a href="{{ route('procurement.vendor', ['id' => $vendorId]) }}">{{ $vendor }}</a>@else{{ $vendor }}@endif
            </dd></div>
            <div><dt>Agency</dt><dd class="mb-0">@if ($orgHref)<a href="{{ $orgHref }}">{{ $agency }}</a>@else{{ $agency }}@endif</dd></div>
            @if ($term !== '')
            <div><dt>Term</dt><dd class="mb-0">{{ $term }}</dd></div>
            @endif
            @if ($family !== '')
            <div><dt>Product</dt><dd class="mb-0">@if ($famHref = \App\Custom\FamilyLink::href($slug))<a href="{{ $famHref }}">{{ $family }}</a>@else{{ $family }}@endif</dd></div>
            @endif
            <div><dt>Record</dt><dd class="mb-0">
                @if ($ctrId !== '')
                    <a href="{{ route('procurement.contract', $ctrId) }}">PASSPort contract record</a>
                @elseif ($source === 'checkbook')
                    <span class="db-badge db-badge-neutral">Checkbook only</span>{!! \App\Custom\HelpIcon::info('Registered in Checkbook NYC but not in PASSPort, the City\'s procurement system this section otherwise reads: DOE buys outside PASSPort, and older citywide agreements predate it. Its purpose, amounts and spent-to-date are Checkbook\'s.') !!}
                @else
                    <span class="text-muted">none</span>
                @endif
            </dd></div>
        </dl>

        {{-- ⚠ Three figures, never summed: the most that may be bought, what the City
             paid through its orders, and Checkbook's own spent-to-date. --}}
        <div class="db-stat-grid mb-3">
            <div class="db-stat">
                <div class="db-stat-label" title="{{ \App\Custom\AuthorizedLimit::DEFINITION }}">Registered amount</div>
                <div class="db-stat-value">{{ $limit > 0 ? $fmtM($limit) : 'not stated' }}</div>
                <div class="db-stat-sub">{{ $isReq ? 'a requirements contract: an estimate of need, not a cap' : 'the amount registered for the agreement, not spend' }}{{ $limitCb ? ' (per Checkbook; PASSPort lists $0)' : '' }}</div>
            </div>
            <div class="db-stat is-accent">
                <div class="db-stat-label">Paid through its orders <x-db.provenance-mark tier="derived" compact><dl><dt>How</dt><dd>City payments, from Checkbook NYC, on the delivery and purchase orders whose Checkbook contract record names this agreement as their parent. Orders are traced through the agreement's PIN and its vendor's orders; an order Checkbook does not link is not counted.</dd><dt>Not</dt><dd>Never added to the registered amount or to Checkbook's spent to date: the three are different measures.</dd></dl></x-db.provenance-mark></div>
                <div class="db-stat-value">
                    @if ($m === null)<span class="text-muted small">not tracked here</span>@elseif ($paid === null)&hellip;@else{{ $fmtM($paid) }}@endif
                </div>
                <div class="db-stat-sub">{{ number_format($ordersN) }} {{ $ordersN === 1 ? 'order' : 'orders' }} traced to it</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Checkbook: spent to date</div>
                <div class="db-stat-value">@if ($cbSpent !== null){{ $fmtM($cbSpent) }}@elseif (($rec['spent'] ?? null) !== null){{ $fmtM($rec['spent']) }}@else<span class="text-muted small">not reported</span>@endif</div>
                <div class="db-stat-sub">Checkbook NYC's own figure for the agreement</div>
            </div>
        </div>
        @include('sub.registered-amount-note', ['noteClass' => 'mb-2'])
        <p class="mb-2">{{ $statusText }}</p>
        {{-- Audit M9: Checkbook's figure and the order totals each have a date of their own. --}}
        <p class="ds-chart-note mb-2">{{ \App\Custom\MasterFigures::asOf($asOf ?? []) }}</p>
        @if ($reqText)
        <p class="mb-4 text-muted">{{ $reqText }} <x-db.provenance-mark tier="derived" compact /></p>
        @else
        <div class="mb-4"></div>
        @endif

        @if ($m !== null && $paid !== null)
        <h2 class="h4">Paid by fiscal year <x-db.provenance-mark tier="derived" compact><dl><dt>How</dt><dd>City payments, from Checkbook NYC, on the delivery and purchase orders whose Checkbook contract record names this agreement as their parent. Orders are traced through the agreement's PIN and its vendor's orders; an order Checkbook does not link is not counted.</dd><dt>Year</dt><dd>Each payment counts in the City fiscal year (July to June) of its date. The current year is in progress.</dd></dl></x-db.provenance-mark></h2>
        @if (count($yearsJs) > 0)
            <div class="ma-chart mb-2"><canvas id="maYearChart" aria-label="Paid through this agreement's orders, by City fiscal year"></canvas></div>
            <p class="ds-chart-note mb-4">City payments on the orders traced to this agreement, by City fiscal year (July to June). The current year is in progress.</p>
        @else
            <p class="text-muted mb-4">No payments on its traced orders yet.</p>
        @endif

        @if (count($agencies) > 0)
        <h2 class="h4">Who ordered under it</h2>
        <div class="db-table-wrap mb-4">
            <div class="table-responsive">
                <table class="db-table db-table-striped">
                    <thead><tr><th>Ordering agency</th><th class="db-num">Orders</th><th class="db-num">Paid</th></tr></thead>
                    <tbody>
                    @foreach ($agencies as $a)
                        <tr>
                            <td>@if ($ah = \App\Custom\DigitalServicesScope::agencyHref($a['agency'], null, $a['org_id'] ?? null))<a href="{{ $ah }}">{{ $a['agency'] }}</a>@else{{ $a['agency'] !== '' ? $a['agency'] : 'Not stated' }}@endif</td>
                            <td class="db-num">{{ number_format($a['orders']) }}</td>
                            <td class="db-num">{{ $fmtM($a['paid'] ?? 0) }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        </div>
        @endif

        @if (count($payees) > 0)
        <h2 class="h4">Who was paid</h2>
        <p class="ds-chart-note mb-2">The payee on the City's payments, often a reseller rather than the agreement's vendor. Each order counts under the payee it paid most.</p>
        <div class="db-table-wrap mb-4">
            <div class="table-responsive">
                <table class="db-table db-table-striped">
                    <thead><tr><th>Payee</th><th class="db-num">Orders</th><th class="db-num">Paid</th></tr></thead>
                    <tbody>
                    @foreach ($payees as $py)
                        <tr>
                            <td>{{ $py['payee'] !== '' ? $py['payee'] : 'Not stated' }}</td>
                            <td class="db-num">{{ number_format($py['orders']) }}</td>
                            <td class="db-num">{{ $fmtM($py['paid'] ?? 0) }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        </div>
        @endif

        @if (count($orders) > 0)
        <h2 class="h4">Largest orders</h2>
        <div class="db-table-wrap mb-2">
            <div class="table-responsive">
                <table class="db-table db-table-striped">
                    <thead><tr><th>Order</th><th>Ordering agency</th><th>Paid to</th><th class="db-num">Paid</th></tr></thead>
                    <tbody>
                    @foreach ($orders as $o)
                        <tr>
                            <td>{{ $o['order_id'] }}</td>
                            <td class="small">{{ $o['agency'] }}</td>
                            <td class="small">{{ $o['payee'] ?? '' }}</td>
                            <td class="db-num">{{ $fmtM($o['paid'] ?? 0) }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        </div>
        @if ($ordersN > count($orders))
            <p class="ds-chart-note mb-4">The {{ count($orders) }} largest of {{ number_format($ordersN) }} orders.</p>
        @endif
        @endif
        @endif

        <p class="ds-chart-note">
            Orders are traced to this agreement through Checkbook NYC's contract records, which name the
            agreement each delivery order was placed under; payments are Checkbook's, City payments only.
        </p>
        @endif
    </div>
</div>
@endsection

@section('scripts')
@include('sub.chartjs')
<script>
{{-- The paid-by-year chart: the api's series; nothing is re-derived. --}}
document.addEventListener('DOMContentLoaded', function () {
    var el = document.getElementById('maYearChart');
    var ys = @json($yearsJs);
    if (!el || !ys.length || typeof Chart === 'undefined') { return; }
    if (window.DBChart) { DBChart.apply(Chart); }
    var money = function (v) { return window.DBChart ? DBChart.money(v) : v; };
    new Chart(el, {
        type: 'bar',
        data: { labels: ys.map(function (y) { return y.label; }),
                datasets: [{ label: 'Paid', data: ys.map(function (y) { return y.paid; }),
                             backgroundColor: (window.DBChart ? DBChart.navy : '#162e51'), borderRadius: 2 }] },
        options: { responsive: true, maintainAspectRatio: false,
                   scales: { y: { ticks: { callback: money } } },
                   plugins: { legend: { display: false },
                              tooltip: { callbacks: { label: function (c) { return 'Paid: ' + money(c.parsed.y); } } } } }
    });
});
</script>
@endsection
