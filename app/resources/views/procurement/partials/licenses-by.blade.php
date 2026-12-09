{{-- Licences by agency or by vendor (owner, 2026-10-12: moved from Products to the
     Agencies and Vendors pages). ⚠ These count LICENCES only, from the Products payload
     (ProcurementController::_licensesBy), unlike the page around them, which counts all
     technology: the heading and the lead say so, and nothing here is added to the page's
     own figures. Include with: licBy (the helper's array), which ('agency'|'vendor'). --}}
@php
    // ⭐ Already RANKED by the controller through App\Custom\FamilyRank (FY paid once
    // loaded): by committed DOE read $0 and came last, and Dell 17th.
    $byAg   = $licBy['by_agency'] ?? [];
    $byVen  = $licBy['by_vendor'] ?? [];
    $totals = $licBy['totals'] ?? [];
    $lbPaid = !empty($licBy['paid']);
    $lbFy   = $licBy['fy'] ?? null;
    $lbBasis = \App\Custom\FamilyRank::basis($lbPaid, $lbFy);
    $fmtM = \App\Custom\Money::short(...);
    $limitOf = function ($a) use ($fmtM) {
        return \App\Custom\AuthorizedLimit::limitText($fmtM, $a['authorized_limit'] ?? 0, $a['masters'] ?? 0);
    };
@endphp
{{-- The few Products rules these blocks use (partials/lic-styles also restyles the
     page, so it is not included whole), scoped to this section. ds-styles, which these
     pages already include, carries the bars. --}}
<style>
    [id^="licenses-by-"] .lic-num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    [id^="licenses-by-"] .lic-sub { font-size: var(--db-text-2xs); color: var(--db-text-muted); }
    [id^="licenses-by-"] .lic-h2 { font-size: var(--db-text-lg); margin: 0; }
    [id^="licenses-by-"] .lic-prod { font-size: var(--db-text-2xs); color: var(--db-text-muted); display: block;
                max-width: 340px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
<section class="mb-5" id="licenses-by-{{ $which }}">
@if(empty($licBy))
    <h2 class="lic-h2">Licenses by {{ $which }}</h2>
    <p class="lic-sub">The license breakdown is unavailable right now.</p>
@elseif($which === 'agency')
<div class="db-table-wrap">
                    <div class="px-3 pt-3">
                        <h2 class="lic-h2"><i class="bi bi-building"></i> Licenses by agency</h2>
                        <p class="lic-sub mb-0">License value per buying agency, ranked by value {{ $lbBasis }}{{ $lbPaid ? ' (own contracts plus orders under the master agreements each agency holds)' : '' }}: licenses only, one part of the technology this page counts. Grouped into products on <a href="{{ route('research.digital-reform.products') }}">Products</a>.
                            {{ \App\Custom\MasterFigures::asOf($licBy['as_of'] ?? []) }}
                            Master agreements here are the license set&rsquo;s, Checkbook-only agreements included, so their count is not this page&rsquo;s own master-agreement figure.
                            @if(($totals['by_agency'] ?? 0) > count($byAg))
                                Showing the top {{ count($byAg) }} of {{ number_format($totals['by_agency']) }};
                                the CSV has them all.
                            @endif
                        </p>
                    </div>
                    <div class="ds-rank px-3 pb-2">
                        @php $barMax = max(1, \App\Custom\FamilyRank::figure($byAg[0] ?? [], $lbPaid)); @endphp
                        @foreach(array_slice($byAg, 0, 10) as $bx)
                            @php $bxFig = \App\Custom\FamilyRank::figure($bx, $lbPaid); @endphp
                            <a class="ds-bar-row" href="{{ route('research.digital-reform.products') }}?agency={{ urlencode($bx['key']) }}#family-detail">
                                <span class="ds-bar-name">{{ $bx['key'] }}</span>
                                <span class="ds-bar-val">{{ $fmtM($bxFig) }}</span>
                                <span class="ds-bar-track" aria-hidden="true"><i style="width: {{ max(1, round(100 * $bxFig / $barMax)) }}%;"></i></span>
                            </a>
                        @endforeach
                    </div>
                    <details class="px-3 pb-3">
                        <summary class="lic-sub">All {{ number_format($totals['by_agency'] ?? count($byAg)) }} agencies, sortable</summary>
                    <table class="db-table db-dt">
                        <thead><tr><th>Agency</th><th class="lic-num">Contracts</th>@if($lbPaid)<th class="lic-num">Paid FY{{ $lbFy }}</th>@endif<th class="lic-num">Committed</th></tr></thead>
                        <tbody>
                        @foreach($byAg as $a)
                            <tr>
                                <td>
                                    <a href="{{ route('research.digital-reform.products') }}?agency={{ urlencode($a['key']) }}#family-detail">{{ $a['key'] }}</a>
                                    <span class="lic-prod"><a href="{{ \App\Custom\DigitalServicesScope::agencyHref($a['key'], route('agency.procurement', ['name' => $a['key']]), $a['org_id'] ?? null) }}">agency profile</a></span>
                                </td>
                                <td class="lic-num">{{ number_format($a['contracts']) }}</td>
                                @if($lbPaid)<td class="lic-num" data-order="{{ (float) ($a['paid_last_fy'] ?? 0) }}">{{ $fmtM($a['paid_last_fy'] ?? 0) }}</td>@endif
                                @php $aLim = $limitOf($a); @endphp
                                <td class="lic-num">{{ $fmtM($a['value']) }}@if($aLim)<div class="small text-muted">+ {{ $aLim }}</div>@endif</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                    </details>
                </div>
@else
<div class="db-table-wrap">
                    <div class="px-3 pt-3">
                        <h2 class="lic-h2"><i class="bi bi-briefcase"></i> Licenses by vendor</h2>
                        {{-- ⚠ Named, but NOT by rank: "the largest line is a reseller"
                             would become false the moment the ordering changed. --}}
                        <p class="lic-sub mb-0">Who the City buys licenses from, ranked by value {{ $lbBasis }}. A reseller can outrank the maker &mdash; Dell Marketing resells the Microsoft agreement.
                            Licenses only, one part of the technology this page counts. Grouped into products on <a href="{{ route('research.digital-reform.products') }}">Products</a>.
                            {{ \App\Custom\MasterFigures::asOf($licBy['as_of'] ?? []) }}
                            @if(($totals['by_vendor'] ?? 0) > count($byVen))
                                Showing the top {{ count($byVen) }} of {{ number_format($totals['by_vendor']) }};
                                the CSV has them all.
                            @endif
                        </p>
                    </div>
                    <div class="ds-rank px-3 pb-2">
                        @php $barMax = max(1, \App\Custom\FamilyRank::figure($byVen[0] ?? [], $lbPaid)); @endphp
                        @foreach(array_slice($byVen, 0, 10) as $bx)
                            @php $bxFig = \App\Custom\FamilyRank::figure($bx, $lbPaid); @endphp
                            <a class="ds-bar-row" href="{{ !empty($bx['vendor_id']) ? route('procurement.vendor', $bx['vendor_id']) : route('research.digital-reform.vendors') . '#licenses-by-vendor' }}">
                                <span class="ds-bar-name">{{ $bx['key'] }}</span>
                                <span class="ds-bar-val">{{ $fmtM($bxFig) }}</span>
                                <span class="ds-bar-track" aria-hidden="true"><i style="width: {{ max(1, round(100 * $bxFig / $barMax)) }}%;"></i></span>
                            </a>
                        @endforeach
                    </div>
                    <details class="px-3 pb-3">
                        <summary class="lic-sub">All {{ number_format($totals['by_vendor'] ?? count($byVen)) }} vendors, sortable</summary>
                    <table class="db-table db-dt">
                        <thead><tr><th>Vendor</th><th class="lic-num">Contracts</th>@if($lbPaid)<th class="lic-num">Paid FY{{ $lbFy }}</th>@endif<th class="lic-num">Committed</th></tr></thead>
                        <tbody>
                        @foreach($byVen as $v)
                            <tr>
                                <td>
                                    @if(!empty($v['vendor_id']))
                                        <a href="{{ route('procurement.vendor', $v['vendor_id']) }}">{{ $v['key'] }}</a>
                                    @else
                                        {{ $v['key'] }}
                                        <span class="lic-sub" title="Name does not resolve to exactly one PASSPort supplier id, so it is left unlinked rather than linked to a guess">(no unique profile)</span>
                                    @endif
                                </td>
                                <td class="lic-num">{{ number_format($v['contracts']) }}</td>
                                @if($lbPaid)<td class="lic-num" data-order="{{ (float) ($v['paid_last_fy'] ?? 0) }}">{{ $fmtM($v['paid_last_fy'] ?? 0) }}</td>@endif
                                @php $vLim = $limitOf($v); @endphp
                                <td class="lic-num">{{ $fmtM($v['value']) }}@if($vLim)<div class="small text-muted">+ {{ $vLim }}</div>@endif</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                    </details>
                </div>
@endif
</section>
