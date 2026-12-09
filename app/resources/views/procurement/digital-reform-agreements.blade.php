@extends('layout')

@section('head')
<style>
    /* Digital Services Analysis: Master Agreements (2026-08-21 reorg). */
    .db-page-lead { max-width: none; }
</style>
@include('procurement.partials.ds-styles')
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
@php
    // Precomputed — a Blade directive glued to a word character is not compiled.
    $maRows  = $ma['rows'] ?? [];
    $maCount = (int) ($ma['count'] ?? 0);
    $maCeil  = (float) ($ma['total_ceiling'] ?? 0);
    // Checkbook's own spent-to-date per agreement (the sum of its orders), served (audit M1/M2).
    $maCb    = $ma['checkbook'] ?? ['tracked' => 0, 'with_spending' => 0, 'spent_total' => 0, 'untracked' => 0];
    $maAsOf  = $ma['as_of'] ?? [];
    $fmtM = \App\Custom\Money::short(...);
    // Precomputed: a Blade directive beside punctuation is how this section 500'd.
    // ⚠ TWO UNIVERSES, LABELLED (audit H2/M12): PASSPort's registered masters are the ones
    // the Overview's contract figures count; the rest are registered only in Checkbook.
    $maUniverse = number_format((int) ($ma['passport_count'] ?? 0)) . ' registered in PASSPort, '
        . number_format((int) ($ma['checkbook_only'] ?? 0)) . ' registered only in Checkbook NYC';
    $maPend = (int) ($ma['in_approval']['count'] ?? 0);
    $maPendNote = $maPend > 0
        ? ' ' . number_format($maPend) . ' more in PASSPort are still in approval and not counted.' : '';
    $cbSpentNote = ($maCb['spent_total'] ?? 0) > 0 ? ', ' . $fmtM($maCb['spent_total']) . ' in all' : '';
    // The worked example, from its payload row (ProcurementController::_maWorkedExample).
    // It was typed — "Dell Marketing $1.86bn across 29,822 contract ids", "the $573.8M
    // Citywide Microsoft agreement shows zero" — and drifted once orders were traced to it.
    $maEx = $maExample ?? null;
    if ($maEx && ($maEx['orders_paid'] ?? 0) > 0 && !($maEx['own_paid'] ?? 0)) {
        $maExampleLine = 'The <a href="' . e($maEx['href']) . '">' . e($maEx['name']) . '</a>, registered at <strong>'
            . $fmtM($maEx['registered']) . '</strong>, shows <strong>nothing</strong> paid under its own contract id, while the '
            . 'purchase orders traced to it carry <strong>' . $fmtM($maEx['orders_paid']) . '</strong> of City payments. '
            . 'Reading that blank as "unused" would be exactly backwards.';
    } else {
        $maExampleLine = 'An agreement can show nothing paid under its own contract id while the purchase orders '
            . 'raised against it carry the money. Reading that blank as "unused" would be exactly backwards.';
    }
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">

        {{-- Inside its project site the top menu's Home is the way back (decision 26). --}}
        @if (empty($siteFrame))
        <a href="{{ route('research.digital-reform') }}" class="db-btn db-btn-ghost db-btn-sm mb-2"><i class="bi bi-arrow-left"></i> Digital Services</a>
        @endif
        <h1>Master agreements</h1>
        @include('project-site._citing')
        {{-- ⚠ RENAMED "Master Agreements" -> "Agreements" (owner, 2026-09-16), in
             the submenu, the heading and the URL together. The prose below still
             says "master agreement" where it names the INSTRUMENT, because that is
             what PASSPort calls it and what the contract ids encode (MA/MMA) — the
             page title is a label, the instrument is a fact. --}}
        <p class="db-page-lead">
            The master agreements agencies buy technology <em>against</em>. Each figure is a
            <strong>registered amount &mdash; for most of them, requirements contracts, an estimate of what agencies will order rather than a cap, and never spend</strong>. Agreements still in
            approval are <a href="#awaiting-registration">listed separately</a>.
        </p>
        @include('sub.analysis-tag')
        @include('sub.registered-amount-note')

        @if(!($ma['available'] ?? false))
            <div class="db-alert db-alert-warning" role="alert">
                <i class="bi bi-exclamation-triangle"></i>
                <div class="db-alert-body">Master agreement data is not available right now. Please try again shortly.</div>
            </div>
        @else

        {{-- The same three views the Overview's Agreements band previews (2026-09-23). --}}
        <div class="mt-3 mb-4">
            @include('procurement.partials.agreements-book')
        </div>

        <div class="db-stat-grid mb-4">
            <div class="db-stat">
                <div class="db-stat-label">Registered master agreements</div>
                <div class="db-stat-value">{{ number_format($maCount) }}</div>
                <div class="db-stat-sub">MA and MMA instruments in the technology universe: {{ $maUniverse }}.{{ $maPendNote }}</div>
            </div>
            <div class="db-stat is-accent">
                <div class="db-stat-label">Combined registered amount</div>
                <div class="db-stat-value">${{ number_format($maCeil / 1000000, 0) }}M</div>
                <div class="db-stat-sub">Registered for the agreements &mdash; <strong>not</strong> spend</div>
            </div>
            <div class="db-stat">
                <div class="db-stat-label">Agencies &middot; vendors</div>
                <div class="db-stat-value">{{ number_format($ma['agencies'] ?? 0) }} &middot; {{ number_format($ma['vendors'] ?? 0) }}</div>
                <div class="db-stat-sub">Holding agencies and counterparties</div>
            </div>
        </div>

        {{-- ============ THE MECHANISM, explained once, with measured numbers.
             This story previously lived in footnotes across three pages. ============ --}}
        <div class="db-alert db-alert-info mb-5" role="region" aria-label="How master agreements are drawn against">
            <i class="bi bi-info-circle"></i>
            <div class="db-alert-body">
                <strong>Why a master's own record looks unspent</strong>
                {{-- ⚠⚠ Audit M2 (2026-10-20): this said "747 of 1,167 show any payment under their
                     own contract id". None does: that count was of Checkbook's spent-to-date for
                     the agreement, which is the sum of the ORDERS placed under it. --}}
                <p class="mb-1 mt-1" style="font-size: var(--db-text-sm);">
                    Payments are not filed under a master agreement's own contract id. That is how the
                    instrument works: an agency buying against a master raises its own purchase order,
                    and the payment is filed there. Checkbook NYC's <em>spent to date</em> for an
                    agreement adds up those orders: it reports spending through
                    <strong>{{ number_format($maCb['with_spending']) }} of the {{ number_format($maCount) }}
                    agreements{{ $cbSpentNote }}</strong>. The last column is the same money, traced by
                    Databook through each order's own record: never add the two.
                </p>
                <details class="lic-more">
                    <summary>The clearest example, and what a blank cell means</summary>
                    <p class="lic-sub mb-0 mt-1">
                        {!! $maExampleLine !!}
                        {{-- ⚠ Only 22 of 186 carry a Checkbook record at all, so a blank
                             cell means "not tracked under this id", never "$0". --}}
                        Where Checkbook has no record of an agreement, or no order has been traced to
                        it, the cell reads <em>not tracked here</em>, never zero.
                    </p>
                </details>
            </div>
        </div>

        {{-- ============ All registered agreements ============ --}}
        <h2 class="mb-2" style="font-size: var(--db-text-lg);"><i class="bi bi-journal-check"></i> All registered agreements</h2>
        <div class="row g-4 mb-3">
            <div class="col-lg-6">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">Registered amount by holding agency</span></div>
                    <div class="db-chart-body" style="height: 240px;"><canvas id="agrAgencyChart"></canvas></div>
                    <div class="ds-seglinks">
                        @foreach($agrSlices['agency']['items'] ?? [] as $it)
                            @php $oh = (!$it['grey'] && ($it['slug'] ?? '') !== '') ? \App\Custom\DigitalServicesScope::orgHref($it['slug'], $it['label'] ?? '') : null; @endphp
                            @if($oh)<a href="{{ $oh }}" data-c="{{ $it['color'] }}"><i class="ds-sw"></i>{{ $it['label'] }}</a>@else<span data-c="{{ $it['color'] }}"><i class="ds-sw"></i>{{ $it['label'] }}</span>@endif
                        @endforeach
                    </div>
                    <p class="ds-chart-note">
                        Which agency holds the agreement.
                        @if(($agrSlices['top_share'] ?? null) !== null)
                            {{ $agrSlices['top_agency'] }} holds {{ $agrSlices['top_share'] }}% of the registered amount:
                            most are citywide vehicles agencies buy against.
                        @endif
                    </p>
                </div>
            </div>
            <div class="col-lg-6">
                <div class="db-chart-card h-100">
                    <div class="db-chart-head"><span class="db-chart-title">Still running, or ended</span></div>
                    <div class="db-chart-body" style="height: 240px;"><canvas id="agrStatusChart"></canvas></div>
                    <div class="ds-seglinks">
                        @foreach($agrSlices['status']['items'] ?? [] as $it)
                            <span data-c="{{ $it['color'] }}"><i class="ds-sw"></i>{{ $it['label'] }}: {{ $fmtM($it['value']) }}</span>
                        @endforeach
                    </div>
                    <p class="ds-chart-note">
                        {{ number_format($agrSlices['active_n'] ?? 0) }} of {{ number_format($maCount) }}
                        agreements are still running. Registered amount, not spend.
                    </p>
                </div>
            </div>
        </div>

        <div class="db-table-wrap mb-2" id="master-agreements">
            <div class="table-responsive">
                <table class="db-table db-table-striped db-dt">
                    <thead>
                        <tr><th>Agreement</th><th>Kind</th><th>Vendor</th><th>Agency</th>
                            <th>Title</th><th>Ends</th><th class="db-num">Registered amount</th>
                            <th class="db-num" title="Checkbook NYC's own spent-to-date for the agreement: the sum of the orders placed under it">Spent to date (Checkbook)</th>
                            <th class="db-num" title="City payments on the orders placed under the agreement, traced through Checkbook's contract records">Paid through its orders</th></tr>
                    </thead>
                    <tbody>
                        @forelse($maRows as $r)
                        {{-- The id is what a pending agreement below links to. --}}
                        <tr id="ma-{{ $r['contract_id'] }}">
                            <td>
                                {{-- Each id opens its own page (2026-10-16), which links on to the
                                     PASSPort contract record where there is one. --}}
                                <a href="{{ \App\Custom\MasterAgreementPage::href($r['contract_id']) }}">{{ $r['contract_id'] }}</a>
                                @if($r['ctr_id'] === '')
                                    {{-- Registered in Checkbook, not in PASSPort (owner, 2026-10-01). --}}
                                    @if(($r['source'] ?? '') === 'checkbook')
                                        <span class="db-badge db-badge-neutral">Checkbook only</span>{!! \App\Custom\HelpIcon::info('Registered in Checkbook NYC but not in PASSPort, the City\'s procurement system this page otherwise reads: DOE buys outside PASSPort, and older citywide agreements predate it. Its purpose, amounts and spent-to-date are Checkbook\'s; that it is technology is our classifier\'s verdict.') !!}
                                    @endif
                                @endif
                            </td>
                            <td><span class="db-badge db-badge-warning">{{ $r['kind'] }}</span></td>
                            {{-- ⚠ Same rule as the Overview's band: linked only where
                                 `vendorids.unique_map` resolved the name to exactly ONE
                                 supplier id. Adding the link here too, rather than only
                                 on the summary, so the Overview never out-links the page
                                 it summarises. --}}
                            <td class="small">
                                @if(!empty($r['vendor_id']))
                                <a href="{{ route('procurement.vendor', ['id' => $r['vendor_id']]) }}">{{ $r['vendor_name'] }}</a>
                                @else
                                {{ $r['vendor_name'] }}
                                @endif
                            </td>
                            {{-- ⚠ Same rule as everywhere else: linked only where the
                                 shared two-tier resolver named an org. --}}
                            <td class="small">
                                @if(!empty($r['org_id']))
                                <a href="{{ \App\Custom\DigitalServicesScope::orgHref($r['org_id'], $r['agency'] ?? '') }}">{{ $r['agency'] }}</a>
                                @else
                                @if ($ah = \App\Custom\DigitalServicesScope::agencyHref($r['agency']))<a href="{{ $ah }}">{{ $r['agency'] }}</a>@else{{ $r['agency'] }}@endif
                                @endif
                            </td>
                            <td class="text-muted small">{{ \Illuminate\Support\Str::limit($r['title'], 70) }}</td>
                            <td class="small" data-order="{{ \App\Custom\DateText::order($r['end_date']) }}">{{ \App\Custom\DateText::date($r['end_date']) }}</td>
                            <td class="db-num" data-order="{{ (float) $r['ceiling'] }}">{{ $fmtM($r['ceiling']) }}</td>
                            {{-- ⚠ null, not 0: "not tracked here" is a different
                                 statement from "nothing was paid", and only one of
                                 them is supported by the data. --}}
                            <td class="db-num">
                                @if(($r['spent'] ?? null) === null)
                                    <span class="text-muted small">not tracked here</span>
                                @else
                                    {{ $fmtM($r['spent']) }}
                                @endif
                            </td>
                            {{-- 2026-10-17: the job's per-master totals. null = not traced, never $0. --}}
                            <td class="db-num" data-order="{{ (float) ($r['paid_orders'] ?? -1) }}">
                                @if(($r['paid_orders'] ?? null) === null)
                                    <span class="text-muted small">not tracked here</span>
                                @else
                                    {{ $fmtM($r['paid_orders']) }}
                                @endif
                            </td>
                        </tr>
                        @empty
                        <tr><td colspan="9" class="text-center text-muted py-4">No registered master agreements found.</td></tr>
                        @endforelse
                    </tbody>
                </table>
            </div>
        </div>
        {{-- Audit M9: both money columns are batch figures with dates of their own. --}}
        <p class="ds-chart-note mb-5" id="master-figures-as-of">{{ \App\Custom\MasterFigures::asOf($maAsOf) }}</p>
        @endif

        {{-- ============ REQUIREMENTS CONTRACTS PAST THEIR ESTIMATE (2026-10-18). INFORMATION,
             never a finding: a requirements contract's registered amount is the agency's estimate
             of need, not a cap, so spending past it is how these contracts work. ⚠ The glossary
             owns the wording: never "over", "overrun" or "exceeds the limit". `times_estimate` is
             Databook's division of two Checkbook figures, so it carries the Calculated mark, its
             tier read from the payload. Ranked by the api (spent beyond the estimate). --}}
        @if(($reqEst['available'] ?? false) && !empty($reqEst['rows']))
        @php
            $reqRows = $reqEst['rows'];
            $reqLead = number_format($reqEst['past_estimate'] ?? 0) . ' of the ' . number_format($reqEst['with_spending'] ?? 0)
                . ' requirements contracts with spending recorded in Checkbook have spent more than their registered estimate';
            // Precomputed: a placeholder amount (under $1,000) is no estimate, so it is left out and said so.
            $reqNominal = ($reqEst['nominal'] ?? 0) > 0
                ? ' (' . number_format($reqEst['nominal']) . ' registered at a nominal amount under $1,000 '
                  . (($reqEst['nominal'] ?? 0) == 1 ? 'is' : 'are') . ' left out)' : '';
        @endphp
        <h2 class="mt-2" style="font-size: var(--db-text-lg);" id="requirements-estimates"><i class="bi bi-graph-up-arrow"></i> Requirements contracts: spending against the estimate</h2>
        <p class="text-muted" style="font-size: var(--db-text-sm);">
            {{ $reqLead }}{{ $reqNominal }}. For a <x-db.term slug="requirements-contract">requirements contract</x-db.term> the
            <x-db.term slug="registered-amount">registered amount</x-db.term> is the agency's estimate of what it will order,
            not a cap, so this is information about how much was ordered, not a finding.
            Figures are Checkbook NYC's <x-db.term slug="spent-to-date">spent to date</x-db.term>; showing the
            {{ number_format(count($reqRows)) }} with the most spent beyond their estimate.
            {{ \App\Custom\MasterFigures::checkbookAsOf($reqEst['as_of'] ?? []) }}
        </p>
        <div class="db-table-wrap mb-5">
            <div class="table-responsive">
                <table class="db-table db-table-striped db-dt">
                    <thead>
                        <tr><th>Agreement</th><th>Vendor</th><th>Agency</th><th>Ends</th>
                            <th class="db-num">Registered estimate</th>
                            <th class="db-num">Spent to date (Checkbook)</th>
                            <th class="db-num">Times the estimate <x-db.provenance-mark :tier="$reqEst['provenance'] ?? 'derived'" compact><dl><dt>How</dt><dd>Spent to date (Checkbook NYC's figure) divided by the registered estimate, to one decimal place.</dd><dt>Left out</dt><dd>Contracts registered at a nominal amount under $1,000.</dd></dl></x-db.provenance-mark></th></tr>
                    </thead>
                    <tbody>
                        @foreach($reqRows as $r)
                        <tr>
                            <td><a href="{{ \App\Custom\MasterAgreementPage::href($r['contract_id']) }}">{{ $r['contract_id'] }}</a>
                                <span class="text-muted small d-block">{{ \Illuminate\Support\Str::limit($r['title'], 60) }}</span></td>
                            <td class="small">
                                @if(!empty($r['vendor_id']))
                                <a href="{{ route('procurement.vendor', ['id' => $r['vendor_id']]) }}">{{ $r['vendor_name'] }}</a>
                                @else
                                {{ $r['vendor_name'] }}
                                @endif
                            </td>
                            <td class="small">
                                @if(!empty($r['org_id']))
                                <a href="{{ \App\Custom\DigitalServicesScope::orgHref($r['org_id'], $r['agency'] ?? '') }}">{{ $r['agency'] }}</a>
                                @else
                                {{ $r['agency'] }}
                                @endif
                            </td>
                            <td class="small" data-order="{{ \App\Custom\DateText::order($r['end_date']) }}">{{ \App\Custom\DateText::date($r['end_date']) }}</td>
                            <td class="db-num" data-order="{{ (float) $r['registered_amount'] }}">{{ $fmtM($r['registered_amount']) }}</td>
                            <td class="db-num" data-order="{{ (float) $r['spent'] }}">{{ $fmtM($r['spent']) }}</td>
                            <td class="db-num" data-order="{{ (float) $r['times_estimate'] }}">{{ number_format($r['times_estimate'], 1) }}&times;</td>
                        </tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
        </div>
        @endif

        {{-- ============ AGREEMENTS IN THE PIPELINE (moved from the Contracts page,
             2026-09-23). ⚠⚠ CEILINGS ON UNSIGNED PAPER, NEVER ADDED TO ANY TOTAL.
             PASSPort assigns a contract id only at registration, and every other
             figure in this section keys on it, so none of them counts these.
             ⚠ Selected by VENDOR, not by classification: an unregistered row has no
             contract id for the classifier to reach, so this is every pending
             agreement from a vendor holding at least one AI-classified technology
             contract — and some are not technology at all. The page says so. --}}
        @if(($pipe['count'] ?? 0) > 0)
        @php
            // Precomputed: a Blade directive glued to a word character is not compiled.
            $pipeStaleNote = ($pipe['stale_n'] ?? 0) > 0
                ? ' ' . number_format($pipe['stale_n']) . ' of the rows shown have a start date more than two years past and are still unregistered.'
                : '';
        @endphp
        <h2 class="mt-2" style="font-size: var(--db-text-lg);" id="awaiting-registration"><i class="bi bi-hourglass"></i> Awaiting registration</h2>
        <p class="text-muted" style="font-size: var(--db-text-sm);">
            {{ number_format($pipe['count']) }} agreements from {{ number_format($pipe['vendors'] ?? 0) }} vendors
            ({{ number_format($pipe['masters'] ?? 0) }} of them masters) are still in approval: a combined
            <em>registered amount</em> of ${{ number_format(($pipe['ceiling'] ?? 0) / 1000000, 1) }}M, never added to anything
            above. Showing the {{ number_format(count($pipe['rows'] ?? [])) }} above
            ${{ number_format(($pipe['floor'] ?? 0) / 1000000, 0) }}M.{{ $pipeStaleNote }}
        </p>
        <details class="lic-more mb-2">
            <summary>Why some of these are not technology</summary>
            <p class="lic-sub mb-0 mt-1">
                An unregistered agreement has no contract id for the classifier to reach, so these are
                selected by vendor: every pending agreement from a vendor holding at least one contract
                classified as technology.
            </p>
        </details>
        <div class="db-table-wrap mb-5">
            <div class="table-responsive">
                <table class="db-table db-table-striped db-dt">
                    <thead>
                        <tr><th>Vendor</th><th>Agency</th><th>Agreement</th><th>Status</th><th>Starts</th>
                            <th class="db-num">Registered amount</th><th>Registered with the same vendor and agency</th></tr>
                    </thead>
                    <tbody>
                        @foreach(($pipe['rows'] ?? []) as $p)
                        <tr>
                            <td class="small">{{ $p['vendor_name'] }}
                                @if($p['is_master'] ?? false)<span class="db-badge db-badge-warning">Master</span>@endif
                            </td>
                            <td class="small">@if ($ah = \App\Custom\DigitalServicesScope::agencyHref($p['agency']))<a href="{{ $ah }}">{{ $p['agency'] }}</a>@else{{ $p['agency'] }}@endif</td>
                            <td class="text-muted small">{{ $p['contract_title'] }}</td>
                            <td class="small">{{ $p['status'] }}</td>
                            <td class="small text-nowrap" data-order="{{ \App\Custom\DateText::order($p['start_date'] ?? null) }}">
                                {{ \App\Custom\DateText::date($p['start_date']) }}
                                @if($p['stale'] ?? false)<div><span class="db-badge db-badge-danger" title="Start date passed more than two years ago; still not registered">over two years late</span></div>@endif
                            </td>
                            <td class="db-num" data-order="{{ (float) ($p['ceiling'] ?? 0) }}">{{ $fmtM($p['ceiling'] ?? 0) }}</td>
                            <td class="small">
                                @forelse(($p['registered'] ?? []) as $rg)
                                    <div><a href="#ma-{{ $rg['contract_id'] }}">{{ $rg['contract_id'] }}</a>
                                        <span class="text-muted">ends {{ \App\Custom\DateText::date($rg['end_date']) }}</span></div>
                                @empty
                                    <span class="text-muted">none</span>
                                @endforelse
                                @if(($p['registered_n'] ?? 0) > count($p['registered'] ?? []))
                                    <div class="text-muted">+ {{ number_format($p['registered_n'] - count($p['registered'])) }} more</div>
                                @endif
                            </td>
                        </tr>
                        @endforeach
                    </tbody>
                </table>
            </div>
        </div>
        @endif

    </div> <!-- /.container -->
</div> <!-- /.inner_container -->
@endsection

@section('scripts')
@include('sub.chartjs')
<script>
document.addEventListener('DOMContentLoaded', function () {
    if (!window.Chart) { return; }
    if (window.DBChart) { DBChart.apply(Chart); }
    @include('procurement.partials.slice-pies-js')
    @include('procurement.partials.agreements-book-js')
    ovPie('agrAgencyChart', @json($agrSlices['agency'] ?? null));
    ovPie('agrStatusChart', @json($agrSlices['status'] ?? null));
    // AFTER the pies: the HTML legends are the only legend, painted from the
    // same colour resolver as the arcs.
    paintLegends();
});
</script>
@endsection
