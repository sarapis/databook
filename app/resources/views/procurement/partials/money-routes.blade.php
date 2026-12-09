{{-- ============================================================
     THE TWO WAYS A PRODUCT IS BOUGHT, side by side (owner, 2026-09-30).
     Needs: $mr (a `money` payload: _money / a family summary's money), $fmtM,
     $mrContracts (contracts in the set). `mrInCard`: inside a card that already
     carries the title, so the first column is headed "Route".
     ⚠⚠ Each row pairs Paid with ITS OWN yardstick and nothing is summed across
     them: an ordinary contract's Paid sits against what it COMMITS; a master
     agreement's Paid (its delivery orders, traced through Checkbook's
     parent_contract_id) sits against its REGISTERED AMOUNT. Before this, one Paid
     tile ($880.9M, both routes) sat beside one Committed tile ($8.9M, ordinary
     contracts only) and read as nonsense.
     ============================================================ --}}
@php
    $mrAL      = \App\Custom\AuthorizedLimit::class;
    $mrMasters = (int) ($mr['masters'] ?? 0);
    $mrOrdinary = max(0, (int) ($mrContracts ?? 0) - $mrMasters);
    $mrCell    = $mrAL::paidCell($fmtM, $mr);
    $mrLoaded  = $mrCell['state'] !== 'loading';
    $mrVia     = (float) ($mr['paid_via_masters'] ?? 0);
    $mrOwn     = (float) ($mr['paid_own'] ?? 0);
    $mrLimit   = (float) ($mr['authorized_limit'] ?? 0);
    $mrUsed    = ($mrLoaded && $mrLimit > 0) ? round(100 * $mrVia / $mrLimit) : null;
    $mrFy      = $mr['last_fy'] ?? null;
    $mrFyPaid  = $mr['paid_last_fy'] ?? null;
@endphp
<div class="db-table-wrap mb-3" data-money-routes>
    <table class="db-table">
        <thead><tr>
            <th>{{ !empty($mrInCard) ? 'Route' : 'How it is bought' }}</th>
            <th class="db-num" title="{{ $mrAL::PAID_COLUMN_NOTE }}">Paid</th>
            <th class="db-num">Against</th>
            <th class="db-num">Used</th>
        </tr></thead>
        <tbody>
        @if($mrMasters > 0)
            <tr>
                <td>Through master agreements <span class="small text-muted">({{ number_format($mrMasters) }})</span></td>
                <td class="db-num"@if(!$mrCell['flag']) title="{{ $mrCell['title'] }}"@endif>
                    @if($mrLoaded){{ $fmtM($mrVia) }}{!! $mrAL::flagIcon($mrCell) !!}@else … @endif
                </td>
                <td class="db-num">{{ $fmtM($mrLimit) }} <span class="small text-muted" title="{{ $mrAL::DEFINITION }}">registered amount</span></td>
                {{-- Over 100% is real, not an error: payments build up across an agreement's
                     earlier terms and versions while the limit is the CURRENT one (LexisNexis:
                     $42.8M paid against $33.7M; Checkbook's own spent-to-date agrees, $43.6M). --}}
                <td class="db-num"@if($mrUsed !== null && $mrUsed > 100) title="Paid is above the current registered amount: payments build up across the agreements' earlier terms and versions, while the limit shown is the current one."@endif>{{ $mrUsed !== null ? $mrUsed . '%' : '—' }}@if($mrUsed !== null && $mrUsed > 100)<div class="small text-muted">across earlier terms</div>@endif</td>
            </tr>
        @endif
            <tr>
                <td>Ordinary contracts <span class="small text-muted">({{ number_format($mrOrdinary) }})</span></td>
                <td class="db-num" title="{{ $mrAL::PAID_NOTE }}">{{ $mrLoaded ? $fmtM($mrOwn) : '…' }}</td>
                <td class="db-num">{{ $fmtM($mr['committed'] ?? 0) }} <span class="small text-muted">committed</span></td>
                <td class="db-num text-muted" title="Payments build up across renewals, so paid can exceed an ordinary contract's current committed amount.">—</td>
            </tr>
        @if($mrMasters > 0 && $mrLoaded)
            {{-- An ordinary body row, not a <tfoot>: the table styles pad body cells only. --}}
            <tr>
                <td><strong>All paid</strong></td>
                <td class="db-num"><strong>{{ $mrCell['text'] }}</strong>{!! $mrAL::flagIcon($mrCell) !!}</td>
                <td colspan="2" class="db-num small text-muted">@if($mrFy && $mrFyPaid !== null){{ $fmtM($mrFyPaid) }} of it paid in FY{{ $mrFy }}@endif</td>
            </tr>
        @endif
        </tbody>
    </table>
    <p class="small text-muted px-3 pb-2 mb-0">
        Each row is paid against its own yardstick, and the two are never added: an ordinary
        contract commits money; a master agreement sets a registered amount that agencies buy
        against on separate orders. {{ $mrAL::DEFINITION }}
    </p>
</div>
