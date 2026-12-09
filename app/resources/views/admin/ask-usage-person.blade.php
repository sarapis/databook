@extends('layouts.workspace')

@section('head')
	<meta name="robots" content="noindex, nofollow" />
@endsection

@php
    $A = \App\Http\Controllers\AskUsageAdmin::class;
    $kind = $p['who'] ?? 'people';
    $label = $A::who($id, $kind, isset($p['name']) && $p['name'] !== '' ? [$id => $p['name']] : []);
    $usage = $p['usage'] ?? [];
    $asked = array_sum(array_map(fn ($d) => (int) ($d['questions'] ?? 0), $usage));
    $spent = array_sum(array_map(fn ($d) => (float) ($d['cost_usd'] ?? 0), $usage));
    $rated = [];
    foreach ($p['feedback'] ?? [] as $f)
        if (($f['kind'] ?? '') === 'turn')
            $rated[$f['conversation_id'] . '#' . (int) $f['turn']] = $f;
@endphp

@section('content')
{{-- /admin/usage/ask/people/{id} (AskUsageAdmin::person): one person's Ask Databook use, ADMINS
     ONLY. Their conversations as they saw them (a refused turn included: its question is kept
     only there), their tickets (a ticket names no conversation, so they are listed apart), the
     days they were counted on, and their ratings. --}}
<x-db.workspace section="usage">
    <div class="mb-3">
        <div class="db-eyebrow"><a href="{{ route('admin.ask-usage') }}">Ask Databook usage</a> · Person {{ $id }}</div>
        <h1 class="mb-1">{{ $label }}</h1>
        @if ($p !== null && ($p['names_available'] ?? true) === false)
            <p class="small text-muted">Their name can't be read right now.</p>
        @elseif ($p !== null && $kind === 'people' && ($p['name'] ?? null) === null)
            <p class="small text-muted">No account holds this number.</p>
        @endif
        <p class="small"><a href="{{ route('admin.people') }}#person-{{ $id }}">Their roles on People</a></p>
    </div>
    <div class="db-alert db-alert-warning mb-4" role="note">
        <i class="bi bi-lock"></i>
        <div class="db-alert-body"><strong>Private.</strong> This person's own questions and answers. Do not share or quote them.</div>
    </div>

    @if ($p === null)
        <div class="db-alert db-alert-danger" role="alert"><i class="bi bi-exclamation-triangle"></i>
            <div class="db-alert-body">This person's use can't be read right now (api status {{ (int) $apiStatus }}).</div></div>
    @else
        <x-db.stat-grid class="mb-4">
            <x-db.stat label="Questions in the chat" :sub="$A::usd($spent)" accent>{{ number_format($asked) }}</x-db.stat>
            <x-db.stat label="Conversations">{{ number_format(count($p['conversations'])) }}</x-db.stat>
            <x-db.stat label="Refused" sub="their tickets">{{ number_format(count(array_filter($p['tickets'] ?? [], fn ($t) => ($t['outcome'] ?? '') === 'out_of_scope'))) }}</x-db.stat>
            <x-db.stat label="Ratings">{{ number_format(count($p['feedback'] ?? [])) }}</x-db.stat>
        </x-db.stat-grid>

        <h2 class="h4" id="conversations">Conversations</h2>
        @forelse ($p['conversations'] as $conv)
            <div class="db-card mb-3" id="c-{{ $conv['id'] }}"><div class="db-card-body">
                <h3 class="h5 mb-1">{{ $conv['title'] }}</h3>
                <p class="small text-muted mb-2">
                    Started {{ $A::when($conv['created_at']) }} · last {{ $A::when($conv['updated_at']) }} ·
                    {{ (int) $conv['turns'] }} {{ (int) $conv['turns'] === 1 ? 'turn' : 'turns' }}
                    @if ($conv['project']) · project <a href="/sites/{{ $conv['project'] }}">{{ $conv['project'] }}</a>@endif
                    @if ($conv['model']) · model {{ $conv['model'] }}@endif
                    @if ($conv['artifact_id']) · an artifact's thread (artifact/{{ $conv['artifact_id'] }})@endif
                    @if ($conv['archived_at']) · <span class="db-badge db-badge-neutral">archived</span>@endif
                </p>
                @foreach ($conv['transcript'] as $t)
                    @php $fb = $rated[$conv['id'] . '#' . (int) $t['turn']] ?? null; @endphp
                    <div class="border-top pt-2 mt-2" id="c-{{ $conv['id'] }}-t{{ (int) $t['turn'] }}">
                        <div class="small text-muted">Turn {{ (int) $t['turn'] }} · {{ $A::when($t['at']) }}
                            @if ($t['cost_usd'] !== null) · {{ $A::usd($t['cost_usd']) }}@endif
                            @if ($t['out_of_scope']) <span class="db-badge db-badge-danger">refused: out of scope</span>@endif
                            @if ($t['limited']) <span class="db-badge db-badge-warning">limited</span>@endif
                            @if ($fb) <span class="db-badge {{ $fb['rating'] === 'up' ? 'db-badge-success' : 'db-badge-danger' }}">rated {{ $fb['rating'] }}</span>@endif
                        </div>
                        <p class="mb-1"><strong>{{ $t['question'] }}</strong></p>
                        @if ($t['tools'])<div class="small text-muted mb-1">Lookups: {{ implode(', ', $t['tools']) }}</div>@endif
                        @if ($fb && (($fb['comment'] ?? '') !== '' || $fb['reasons']))
                            <div class="small mb-1">Their rating: {{ implode(', ', $fb['reasons']) }}@if (($fb['comment'] ?? '') !== '') “{{ $fb['comment'] }}”@endif</div>
                        @endif
                        @if ($t['answer'] !== '')
                            <details><summary class="small">Answer ({{ number_format($t['answer_chars']) }} characters)</summary>
                                <div class="small mt-1" style="white-space:pre-line">{{ $t['answer'] }}@if ($t['answer_chars'] > mb_strlen($t['answer']))…@endif</div>
                            </details>
                        @endif
                    </div>
                @endforeach
            </div></div>
        @empty
            <p>No saved conversation{{ $kind === 'probe' ? ': the health check deletes its own after each run' : '' }}.</p>
        @endforelse

        <h2 class="h4 mt-4" id="tickets">Questions asked (tickets)</h2>
        <p class="small text-muted mb-2">One per question, kept after a conversation is deleted. A ticket does not say which conversation it was for.</p>
        <div class="table-responsive mb-4">
            <table class="table db-table db-dt" data-db-page="25">
                <thead><tr><th>When</th><th>Where</th><th>Outcome</th><th class="db-num">Cost</th><th>Lookups</th></tr></thead>
                <tbody>
                @forelse ($p['tickets'] ?? [] as $t)
                    <tr><td data-order="{{ $t['created_at'] }}">{{ $A::when($t['created_at']) }}</td>
                        <td>{{ $t['mode'] === 'public' ? 'Project site' : 'Chat' }}{{ $t['project'] ? ' · ' . $t['project'] : '' }}</td>
                        <td>@if ($t['outcome'] === 'out_of_scope')<span class="db-badge db-badge-danger">refused: out of scope</span>@else{{ str_replace('_', ' ', (string) ($t['outcome'] ?? 'not settled')) }}@endif
                            @if ($t['refunded']) <span class="db-badge db-badge-neutral">refunded</span>@endif</td>
                        <td class="db-num" data-order="{{ (float) $t['cost_usd'] }}">{{ $A::usd($t['cost_usd']) }}</td>
                        <td class="small">{{ implode(', ', $t['tools']) ?: '—' }}</td></tr>
                @empty
                    <tr><td colspan="5">None kept.</td></tr>
                @endforelse
                </tbody>
            </table>
        </div>

        <h2 class="h4" id="days">Days</h2>
        <div class="table-responsive mb-4" style="max-width:480px">
            <table class="table db-table table-sm">
                <thead><tr><th>Day</th><th class="db-num">Questions</th><th class="db-num">Cost</th></tr></thead>
                <tbody>
                @forelse ($usage as $d)
                    <tr><td>{{ $A::when($d['day']) }}</td><td class="db-num">{{ (int) $d['questions'] }}</td><td class="db-num">{{ $A::usd($d['cost_usd']) }}</td></tr>
                @empty
                    <tr><td colspan="3">Not counted in the chat.</td></tr>
                @endforelse
                </tbody>
            </table>
        </div>

        @if (!empty($p['feedback']))
            <h2 class="h4" id="ratings">Ratings</h2>
            <ul>
            @foreach ($p['feedback'] as $f)
                <li>{{ $A::when($f['created_at']) }}: <strong>{{ $f['rating'] }}</strong>
                    @if ($f['kind'] === 'turn') on <a href="#c-{{ $f['conversation_id'] }}-t{{ (int) $f['turn'] }}">turn {{ (int) $f['turn'] }}</a>
                    @else on artifact/{{ $f['artifact_id'] }} version {{ (int) $f['artifact_version'] }}@endif
                    · {{ str_replace('_', ' ', $f['status']) }}</li>
            @endforeach
            </ul>
        @endif
    @endif
</x-db.workspace>
@endsection
