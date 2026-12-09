{{-- One follower's follows on /admin/people: active ones by kind, then their newest follows
     (MAX_FOLLOWS_SHOWN in modules/follows) behind a <details>. Gets $pf (one entry of
     /restricted/follows/followers) and $kindNames (kind => admin name). Admin only. --}}
@php
    $pfKinds = [];
    foreach ($pf['kinds'] ?? [] as $kk => $kn)
        $pfKinds[] = ($kindNames[$kk] ?? ucfirst(str_replace('_', ' ', $kk))) . ' ' . number_format((int) $kn);
    $pfAll = (int) ($pf['active'] ?? 0) + (int) ($pf['waiting'] ?? 0) + (int) ($pf['stopped'] ?? 0);
    $pfShown = count($pf['follows'] ?? []);
    $pfMore = $pfAll > $pfShown ? 'the newest ' . $pfShown . ' of ' . $pfAll : '';
    $pfTones = ['active' => 'db-badge-success', 'waiting' => 'db-badge-warning', 'stopped' => ''];
    $pfLabels = ['active' => 'following', 'waiting' => 'not confirmed yet', 'stopped' => 'stopped'];
@endphp
@if ($pfKinds)
    <div class="small text-muted">{{ implode(' · ', $pfKinds) }}</div>
@endif
@if ($pfShown)
    <details class="small mt-1">
        <summary>Their follows @if ($pfMore)<span class="text-muted">({{ $pfMore }})</span>@endif</summary>
        <ul class="list-unstyled mb-0 mt-1">
            @foreach ($pf['follows'] as $ff)
                <li>{{ $ff['label'] }} <span class="db-badge {{ $pfTones[$ff['status']] ?? '' }}">{{ $pfLabels[$ff['status']] ?? $ff['status'] }}</span></li>
            @endforeach
        </ul>
    </details>
@endif
