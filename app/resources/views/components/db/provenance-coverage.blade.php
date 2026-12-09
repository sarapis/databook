{{-- How much of a set a person has reviewed, stated rather than implied.
     <x-db.provenance-coverage :reviewed="18" :total="146" noun="contracts" /> --}}
@props(['reviewed' => 0, 'total' => 0, 'noun' => 'values'])
@php
    $total = max(0, (int) $total);
    $reviewed = min((int) $reviewed, $total);
    $pct = $total ? round(100 * $reviewed / $total) : 0;
    $pctLabel = ($total && $reviewed && $pct == 0) ? '<1' : $pct;
@endphp
<div {{ $attributes->merge(['class' => 'db-prov-coverage']) }}>
    <div class="db-prov-coverage-bar" role="img" aria-label="{{ $reviewed }} of {{ $total }} {{ $noun }} reviewed">
        <span class="is-reviewed" style="width: {{ $total ? 100 * $reviewed / $total : 0 }}%"></span>
        <span class="is-ai" style="width: {{ $total ? 100 * ($total - $reviewed) / $total : 0 }}%"></span>
    </div>
    <strong>{{ number_format($reviewed) }} of {{ number_format($total) }}</strong> {{ $noun }} ({{ $pctLabel }}%) reviewed by a person; the rest are AI output.
</div>
