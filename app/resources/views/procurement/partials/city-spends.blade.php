{{-- ============================================================
     THE ONE COMPARABLE NUMBER (owner, 2026-09-30): "City spends, FY<last full year>",
     both routes. The same partial on the product profile and on the Products page,
     and the same figure (App\Custom\AuthorizedLimit::spendsCell) as the families
     table's sort column, so a product reads the same wherever it appears.
     Needs: $cs (a `money` payload or a family row), $fmtM, $csWhat ('these products'
     or 'this product'). `csBare` emits the card alone, for a caller's own stat grid.
     ============================================================ --}}
@php
    $csAL   = \App\Custom\AuthorizedLimit::class;
    $csCell = $csAL::spendsCell($fmtM, $cs);
    $csFy   = $cs['last_fy'] ?? null;
@endphp
@if(empty($csBare))<div class="db-stat-grid mb-2">@endif
    <div class="db-stat is-accent" data-city-spends>
        <div class="db-stat-label"><i class="bi bi-cash-coin"></i> {{ $csAL::spendsLabel($csFy) }}</div>
        <div class="db-stat-value">{{ $csCell['text'] }}{!! $csAL::flagIcon($csCell) !!}</div>
        <div class="db-stat-sub">
            @if($csCell['state'] === 'loading')
                Payments are still loading.
            @else
                {{-- Short on the card; the full sentence is behind the ⓘ (owner, 2026-09-30). --}}
                Paid July {{ $csFy - 1 }} to June {{ $csFy }}{!! \App\Custom\HelpIcon::info('What the City paid for ' . $csWhat . ' in its fiscal year ' . $csFy . ', July ' . ($csFy - 1) . ' to June ' . $csFy . ': on ordinary contracts and on the orders placed under master agreements. The same year for every product, so they compare.') !!}
            @endif
        </div>
    </div>
@if(empty($csBare))</div>@endif
