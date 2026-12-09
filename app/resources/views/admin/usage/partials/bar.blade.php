{{-- A small horizontal bar with its figure. Pass `value` and `max`. --}}
@php $pct = $max > 0 ? round(100 * $value / $max, 1) : 0; @endphp
<div class="d-flex align-items-center gap-2">
    <div class="flex-grow-1" aria-hidden="true" style="background: var(--db-bg-tertiary); height: .5rem; border-radius: .25rem; min-width: 6rem;">
        <div style="width: {{ $pct }}%; height: 100%; border-radius: .25rem; background: var(--db-primary);"></div>
    </div>
    <span class="small text-nowrap">{{ number_format((int) $value) }}</span>
</div>
