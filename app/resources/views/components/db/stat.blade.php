{{-- <x-db.stat label="Agencies" sub="FY25" :accent>167</x-db.stat>
     Value is the slot so callers keep hooks, e.g. <span id="agencies_no" class="prj_stat">.
     item: `kind:id` for "Report a problem" (data-db-item; js/db-report.js). Without it the
     picker still names the stat by its label and value. --}}
@props(['label' => null, 'sub' => null, 'accent' => false, 'item' => null])
@php $classes = 'db-stat' . ($accent ? ' is-accent' : ''); @endphp
<div {{ $attributes->merge(['class' => $classes] + ($item ? ['data-db-item' => $item] : [])) }}>
    @if($label)<div class="db-stat-label">{{ $label }}</div>@endif
    <div class="db-stat-value">{{ $slot }}</div>
    @if($sub)<div class="db-stat-sub">{{ $sub }}</div>@endif
</div>
