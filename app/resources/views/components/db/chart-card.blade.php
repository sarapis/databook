{{-- <x-db.chart-card title="…"> <canvas>…</canvas> </x-db.chart-card>
     The .db-chart-body wrapper gives the canvas a fixed height (required for
     Chart.js maintainAspectRatio:false — else it grows unboundedly).
     item: `kind:id` for "Report a problem" (data-db-item; js/db-report.js). --}}
@props(['title' => null, 'item' => null])
<div {{ $attributes->merge(['class' => 'db-chart-card'] + ($item ? ['data-db-item' => $item, 'data-db-item-label' => 'Chart “' . $title . '”'] : [])) }}>
    @if($title)<div class="db-chart-head"><div class="db-chart-title">{{ $title }}</div></div>@endif
    <div class="db-chart-body">{{ $slot }}</div>
</div>
