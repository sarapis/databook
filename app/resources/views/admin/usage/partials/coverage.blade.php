{{-- Which days a rollup counted: usagestats.coverage's shape, the same as routers/mcp_usage.coverage_of
     ({days, ok, partial: [day…], missing: [day…]}). Pass `cov` and `what` (the rollup's name). --}}
@php
    $list = function (array $days) {
        $shown = array_map(fn ($d) => \App\Custom\DateText::date($d), array_slice($days, -6));
        return implode(', ', $shown) . (count($days) > 6 ? ' and ' . (count($days) - 6) . ' more' : '');
    };
    $missing = $cov['missing'] ?? [];
    $partial = $cov['partial'] ?? [];
@endphp
@if ($missing || $partial)
    <x-db.alert tone="warning" icon="calendar-x" class="mb-3">
        <strong>{{ $what }} fully counted {{ (int) ($cov['ok'] ?? 0) }} of these {{ (int) ($cov['days'] ?? 0) }} days.</strong>
        @if ($missing) Not counted: {{ $list($missing) }}. @endif
        @if ($partial) Counted from part of the day only: {{ $list($partial) }}. @endif
        A day not counted is unknown, not quiet: it reads as zero below.
    </x-db.alert>
@else
    <p class="small text-muted mb-3">{{ $what }} fully counted all {{ (int) ($cov['days'] ?? 0) }} of these days.</p>
@endif
