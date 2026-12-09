@extends('layout')

@section('head')
<style>
    /* Digital Services Analysis: what doesn't reconcile (2026-10-17). */
    .db-page-lead { max-width: none; }
</style>
@include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    // ⚠ Precomputed: a Blade directive beside punctuation does not compile.
    $fmtM = \App\Custom\Money::short(...);
    $available = (bool) ($rc['available'] ?? false);
    $items = $rc['items'] ?? [];
    $none = array_values(array_filter($items, fn ($i) => ($i['kind'] ?? '') === 'no_orders'));
    $checked = (int) ($rc['masters_checked'] ?? 0);
    // Context, never items (audit M8): orders traced, but their payments short of Checkbook's figure.
    $partly = $rc['partly_traced'] ?? ['count' => 0, 'gap' => 0, 'threshold_pct' => 80];
    $partlyNote = ((int) ($partly['count'] ?? 0)) > 0
        ? number_format($partly['count']) . ' more ' . ($partly['count'] == 1 ? 'agreement has' : 'agreements have')
          . ' orders traced whose City payments account for less than ' . (int) ($partly['threshold_pct'] ?? 80)
          . '% of what Checkbook reports spent through them (' . $fmtM($partly['gap'] ?? 0) . ' between the two). '
          . 'They are not listed: the payment records Databook holds may not reach every year an order was paid in, '
          . 'so the difference may be ours rather than the City\'s.'
        : '';
    $agencyCell = function ($agency) {
        $h = \App\Custom\DigitalServicesScope::agencyHref($agency);
        return $h ? '<a href="' . e($h) . '">' . e($agency) . '</a>' : e($agency);
    };
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        @if (empty($siteFrame))
        <a href="{{ route('research.digital-reform.agreements') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Master agreements</a>
        @endif
        <h1>What doesn't reconcile <x-db.provenance-mark tier="derived" /></h1>
        <p class="db-page-lead">
            Master agreements whose City records disagree with each other. Each line sets two of Checkbook NYC's
            own figures side by side; neither is ours. A difference is not by itself a finding of wrongdoing:
            it may have an explanation the records do not show, such as an amendment not yet registered.
        </p>

        @if (!$available)
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">This comparison is not available right now. Please try again shortly.</div>
            </div>
        @else
        <p class="ds-chart-note mb-4">
            Checked: all {{ number_format($checked) }} registered technology master agreements on the
            <a href="{{ route('research.digital-reform.agreements') }}">Master agreements</a> list, whose orders
            Databook searches both by PIN and order by order. Spending above a requirements
            contract's registered amount is not listed here: that amount is an estimate of need, not a cap, and
            each agreement's own page states it.
        </p>

        <h2 class="h4" id="no-orders">Spending with no orders traced to it</h2>
        <p class="mb-2">
            {{ number_format(count($none)) }} {{ count($none) === 1 ? 'agreement' : 'agreements' }} where Checkbook
            reports money spent through the agreement, yet no order in Checkbook's contract records names it as the
            agreement it was placed under, as far as Databook's searches by PIN and by order find.
        </p>
        <div class="db-table-wrap mb-4">
            <div class="table-responsive">
                <table class="db-table db-table-striped">
                    <thead><tr><th>Agreement</th><th>Vendor</th><th>Agency</th><th class="db-num">Checkbook: spent to date</th></tr></thead>
                    <tbody>
                    @forelse ($none as $i)
                        <tr>
                            <td><a href="{{ \App\Custom\MasterAgreementPage::href($i['contract_id']) }}">{{ $i['contract_id'] }}</a></td>
                            <td class="small">{{ $i['vendor_name'] }}</td>
                            <td class="small">{!! $agencyCell($i['agency'] ?? '') !!}</td>
                            <td class="db-num">{{ $fmtM($i['cb_spent']) }}</td>
                        </tr>
                    @empty
                        <tr><td colspan="4" class="text-center text-muted py-4">Nothing to list right now: every agreement checked with spending in Checkbook has at least one order traced to it.</td></tr>
                    @endforelse
                    </tbody>
                </table>
            </div>
        </div>

        @if ($partlyNote !== '')
        <p class="mb-4" id="partly-traced">{{ $partlyNote }}</p>
        @endif

        <p class="ds-chart-note">
            Figures are Checkbook NYC's: each agreement's spent-to-date, and the parent agreement each delivery
            order names. {{ \App\Custom\MasterFigures::asOf($rc['as_of'] ?? []) }}
        </p>
        @endif
    </div>
</div>
@endsection
