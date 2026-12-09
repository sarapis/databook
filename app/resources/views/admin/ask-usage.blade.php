@extends('layouts.workspace')

@section('head')
	<meta name="robots" content="noindex, nofollow" />
@endsection

@php
    // Read by @section('scripts') too, so set here, unconditionally.
    $A = \App\Http\Controllers\AskUsageAdmin::class;
    $names = is_array($u['names'] ?? null) ? $u['names'] : null;
    $tot = $u['totals'] ?? [];
    $real = $u['real_use'] ?? [];
    $weeks = array_reverse(array_slice($u['weeks'] ?? [], 0, 26));
    $chart = [
        'labels' => array_map(fn ($w) => \App\Custom\DateText::date($w['period']), $weeks),
        'people' => array_map(fn ($w) => (int) ($w['people']['questions'] ?? 0), $weeks),
        'public' => array_map(fn ($w) => (int) ($w['public']['questions'] ?? 0), $weeks),
    ];
    $q = fn ($row, $who) => (int) ($row[$who]['questions'] ?? 0);
    $c = fn ($row, $who) => (float) ($row[$who]['cost_usd'] ?? 0);
    $kindBadge = ['probe' => ['Health check', 'db-badge-warning'], 'test' => ['Test id', 'db-badge-neutral'], 'people' => ['Person', 'db-badge-info']];
@endphp

@section('content')
{{-- /admin/usage/ask (AskUsageAdmin): Ask Databook's use, ADMINS ONLY. Every figure is the api's
     (routers/ask_usage.py, /restricted/ask-usage), which tells real people from the health-check
     probe and the launch's test ids. --}}
<x-db.workspace section="usage">
    @include('admin.usage.partials.tabs', ['tab' => 'ask'])
    <div class="mb-3">
        <h1 class="mb-1">Ask Databook usage</h1>
        <p class="db-page-lead">Who asks the chat and the project sites' assistants, what it costs, which questions it refused, and how people rated the answers.</p>
    </div>
    <div class="db-alert db-alert-warning mb-4" role="note">
        <i class="bi bi-lock"></i>
        <div class="db-alert-body"><strong>Private.</strong> These are people's own questions and answers. Do not share this page or quote from it.</div>
    </div>

    @if ($u === null)
        <div class="db-alert db-alert-danger" role="alert"><i class="bi bi-exclamation-triangle"></i>
            <div class="db-alert-body">Usage can't be read right now (api status {{ (int) $apiStatus }}).</div></div>
    @else
        @if ($names === null)
            <div class="db-alert db-alert-info mb-3" role="status"><div class="db-alert-body">Names can't be read right now: people are shown by number.</div></div>
        @endif

        <h2 class="h4 mt-2" id="totals">Real use</h2>
        <p class="small text-muted mb-2">People with an account, in the chat and on the project sites. The health check and the test ids are left out and counted below.</p>
        <x-db.stat-grid class="mb-3">
            <x-db.stat label="Questions, all time" :sub="$A::usd($real['cost_usd'] ?? 0) . ' since ' . $A::when($tot['people']['first_day'] ?? null)" accent>{{ number_format($real['questions'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Last 7 days" :sub="$A::usd($real['cost_7d'] ?? 0)">{{ number_format($real['questions_7d'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Last 30 days" :sub="$A::usd($real['cost_30d'] ?? 0)">{{ number_format($real['questions_30d'] ?? 0) }}</x-db.stat>
            <x-db.stat label="People who asked" sub="signed-in chat">{{ count(array_filter($u['people'] ?? [], fn ($p) => ($p['who'] ?? '') === 'people' && ($p['questions'] ?? 0) > 0)) }}</x-db.stat>
        </x-db.stat-grid>

        <div class="table-responsive mb-4">
            <table class="table db-table" id="auTotals">
                <thead><tr><th>Who</th><th class="db-num">Questions</th><th class="db-num">Cost</th>
                    <th class="db-num">Last 7 days</th><th class="db-num">Last 30 days</th><th>First</th><th>Last</th></tr></thead>
                <tbody>
                @foreach ([['people', 'People (signed-in chat)', true], ['public', "Project sites' assistants", true],
                           ['probe', 'Health-check probe (scripts/ask-health.sh, person ' . (int) ($u['probe_person'] ?? 0) . ')', false],
                           ['test', 'Test ids (' . number_format((int) ($u['test_floor'] ?? 0)) . ' and up, no account)', false]] as [$k, $label, $isReal])
                    @php $t = $tot[$k] ?? []; @endphp
                    <tr class="{{ $isReal ? '' : 'text-muted' }}">
                        <td>{{ $label }} @unless ($isReal)<span class="db-badge db-badge-neutral">not real use</span>@endunless</td>
                        <td class="db-num">{{ number_format($t['questions'] ?? 0) }}</td>
                        <td class="db-num">{{ $A::usd($t['cost_usd'] ?? 0) }}</td>
                        <td class="db-num">{{ number_format($t['questions_7d'] ?? 0) }} · {{ $A::usd($t['cost_7d'] ?? 0) }}</td>
                        <td class="db-num">{{ number_format($t['questions_30d'] ?? 0) }} · {{ $A::usd($t['cost_30d'] ?? 0) }}</td>
                        <td>{{ $A::when($t['first_day'] ?? null) }}</td>
                        <td>{{ $A::when($t['last_day'] ?? null) }}</td>
                    </tr>
                @endforeach
                </tbody>
                <tfoot><tr><th>Everything recorded</th><th class="db-num">{{ number_format($u['all']['questions'] ?? 0) }}</th>
                    <th class="db-num">{{ $A::usd($u['all']['cost_usd'] ?? 0) }}</th><th colspan="4" class="small text-muted fw-normal">
                    @php $allCost = (float) ($u['all']['cost_usd'] ?? 0); @endphp
                    @if ($allCost > 0) The health check is {{ number_format(100 * (float) ($tot['probe']['cost_usd'] ?? 0) / $allCost) }}% of all spend. @endif
                    A signed-out question on a project site is counted once, not again on its IP's row.</th></tr></tfoot>
            </table>
        </div>

        <h2 class="h4" id="weeks">By week</h2>
        @if ($weeks)
            <div class="db-card mb-3" style="max-width:860px"><div class="db-card-body">
                <div style="position:relative;height:240px"><canvas id="auWeeks" role="img" aria-label="Real-use questions per week: people and the project sites' assistants"></canvas></div>
            </div></div>
        @endif
        <div class="table-responsive mb-2">
            <table class="table db-table">
                <thead><tr><th>Week of</th><th class="db-num">People</th><th class="db-num">Sites' assistants</th>
                    <th class="db-num">Real use</th><th class="db-num">Real cost</th>
                    <th class="db-num text-muted">Health check</th><th class="db-num text-muted">Test ids</th></tr></thead>
                <tbody>
                @forelse ($u['weeks'] ?? [] as $w)
                    <tr><td>{{ $A::when($w['period']) }}</td>
                        <td class="db-num">{{ $q($w, 'people') }}</td><td class="db-num">{{ $q($w, 'public') }}</td>
                        <td class="db-num"><strong>{{ $q($w, 'people') + $q($w, 'public') }}</strong></td>
                        <td class="db-num">{{ $A::usd($c($w, 'people') + $c($w, 'public')) }}</td>
                        <td class="db-num text-muted">{{ $q($w, 'probe') }} · {{ $A::usd($c($w, 'probe')) }}</td>
                        <td class="db-num text-muted">{{ $q($w, 'test') }}</td></tr>
                @empty
                    <tr><td colspan="7">No questions yet.</td></tr>
                @endforelse
                </tbody>
            </table>
        </div>
        <details class="mb-4"><summary>By day, last 30 days</summary>
            <div class="table-responsive mt-2">
                <table class="table db-table table-sm">
                    <thead><tr><th>Day</th><th class="db-num">People</th><th class="db-num">Sites' assistants</th><th class="db-num">Real cost</th>
                        <th class="db-num text-muted">Health check</th><th class="db-num text-muted">Test ids</th></tr></thead>
                    <tbody>
                    @foreach ($u['days'] ?? [] as $d)
                        <tr><td>{{ $A::when($d['period']) }}</td><td class="db-num">{{ $q($d, 'people') }}</td><td class="db-num">{{ $q($d, 'public') }}</td>
                            <td class="db-num">{{ $A::usd($c($d, 'people') + $c($d, 'public')) }}</td>
                            <td class="db-num text-muted">{{ $q($d, 'probe') }}</td><td class="db-num text-muted">{{ $q($d, 'test') }}</td></tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        </details>

        <h2 class="h4" id="people">People</h2>
        <p class="small text-muted mb-2">Everyone who asked, newest first. Open one to read their conversations turn by turn.</p>
        <div class="table-responsive mb-4">
            <table class="table db-table db-dt" data-db-page="25">
                <thead><tr><th>Who</th><th class="db-num">Questions</th><th class="db-num">Cost</th><th class="db-num">On sites</th>
                    <th class="db-num">Conversations</th><th class="db-num">Turns</th><th class="db-num">Refused</th><th class="db-num">Ratings</th>
                    <th>First</th><th>Last</th></tr></thead>
                <tbody>
                @foreach ($u['people'] ?? [] as $p)
                    @php $pid = (int) $p['person_id']; [$bl, $bc] = $kindBadge[$p['who']] ?? $kindBadge['people']; @endphp
                    <tr>
                        <td data-order="{{ $A::who($pid, $p['who'], $names) }}">
                            @if ($p['who'] === 'people')
                                <a href="{{ route('admin.ask-usage.person', ['id' => $pid]) }}">{{ $A::who($pid, $p['who'], $names) }}</a>
                                @if ($names !== null && !isset($names[$pid]))<span class="db-badge db-badge-neutral">no account</span>@endif
                            @else
                                {{ $A::who($pid, $p['who'], $names) }} <span class="db-badge {{ $bc }}">{{ $bl }}</span>
                            @endif
                        </td>
                        <td class="db-num">{{ number_format($p['questions']) }}</td>
                        <td class="db-num" data-order="{{ (float) $p['cost_usd'] + (float) $p['public_cost_usd'] }}">{{ $A::usd((float) $p['cost_usd'] + (float) $p['public_cost_usd']) }}</td>
                        <td class="db-num">{{ number_format($p['public_questions']) }}</td>
                        <td class="db-num">{{ number_format($p['conversations']) }}</td>
                        <td class="db-num">{{ number_format($p['turns']) }}</td>
                        <td class="db-num">{{ number_format($p['refused']) }}</td>
                        <td class="db-num">{{ number_format($p['ratings']) }}</td>
                        <td data-order="{{ $p['first_day'] }}">{{ $A::when($p['first_day']) }}</td>
                        <td data-order="{{ $p['last_day'] }}">{{ $A::when($p['last_day']) }}</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>

        <h2 class="h4" id="refusals">Refused questions</h2>
        <p class="small text-muted mb-2">Questions the chat answered as out of its scope. A refused turn files no answer, so its question is read from the conversation.</p>
        @if (empty($u['refusals']))
            <p>No refused question in a saved conversation.</p>
        @else
            <div class="table-responsive mb-2">
                <table class="table db-table">
                    <thead><tr><th>When</th><th>Who</th><th>Question</th><th>Project</th><th></th></tr></thead>
                    <tbody>
                    @foreach ($u['refusals'] as $r)
                        @php $pid = (int) $r['person_id']; $kind = $pid === (int) ($u['probe_person'] ?? 0) ? 'probe' : ($pid >= (int) ($u['test_floor'] ?? PHP_INT_MAX) ? 'test' : 'people'); @endphp
                        <tr><td>{{ $A::when($r['at']) }}</td><td>{{ $A::who($pid, $kind, $names) }}</td>
                            <td>{{ $r['question'] }}</td><td>{{ $r['project'] ?: '—' }}</td>
                            <td><a href="{{ route('admin.ask-usage.person', ['id' => $pid]) }}#c-{{ $r['conversation_id'] }}-t{{ (int) $r['turn'] }}">Turn {{ (int) $r['turn'] }}</a></td></tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif
        @if (!empty($u['refusal_counts']))
            <p class="small text-muted mb-4">All refusals, from the tickets:
                @foreach ($u['refusal_counts'] as $rc){{ $loop->first ? '' : ' · ' }}{{ $rc['mode'] === 'public' ? 'project site' : 'chat' }}{{ $rc['project'] ? ' (' . $rc['project'] . ')' : '' }}: {{ (int) $rc['refused'] }}@endforeach.
                A project site's assistant keeps no refused question.</p>
        @endif

        <h2 class="h4 mt-4" id="feedback">Ratings</h2>
        @if (empty($u['feedback']))
            <p>No ratings yet.</p>
        @else
            <div class="table-responsive mb-4">
                <table class="table db-table">
                    <thead><tr><th>When</th><th>Who</th><th>Rating</th><th>Rated</th><th>Reasons and comment</th><th>Status</th></tr></thead>
                    <tbody>
                    @foreach ($u['feedback'] as $f)
                        @php $pid = (int) $f['person_id']; @endphp
                        <tr><td>{{ $A::when($f['created_at']) }}</td>
                            <td><a href="{{ route('admin.ask-usage.person', ['id' => $pid]) }}">{{ $A::who($pid, 'people', $names) }}</a></td>
                            <td>@if ($f['rating'] === 'up')<i class="bi bi-hand-thumbs-up" aria-hidden="true"></i> Up @else<i class="bi bi-hand-thumbs-down" aria-hidden="true"></i> Down @endif</td>
                            <td>@if ($f['kind'] === 'turn')
                                    <a href="{{ route('admin.ask-usage.person', ['id' => $pid]) }}#c-{{ $f['conversation_id'] }}-t{{ (int) $f['turn'] }}">{{ \Illuminate\Support\Str::limit((string) ($f['question'] ?? ''), 120) ?: 'Turn ' . (int) $f['turn'] }}</a>
                                @else
                                    Artifact {{ $f['title'] ?? $f['artifact_id'] }}, version {{ (int) $f['artifact_version'] }}
                                @endif</td>
                            <td>@if ($f['reasons'])<div class="small">{{ implode(', ', $f['reasons']) }}</div>@endif
                                @if (($f['comment'] ?? '') !== '')<div style="white-space:pre-line">{{ $f['comment'] }}</div>@endif
                                @if (!$f['reasons'] && ($f['comment'] ?? '') === '')<span class="text-muted">—</span>@endif</td>
                            <td>{{ str_replace('_', ' ', $f['status']) }}</td></tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif

        <h2 class="h4" id="public">Project sites' assistants</h2>
        @if (empty($u['public_projects']))
            <p>No questions on a project site yet.</p>
        @else
            <div class="table-responsive mb-2">
                <table class="table db-table">
                    <thead><tr><th>Project site</th><th class="db-num">Questions</th><th class="db-num">Answered</th><th class="db-num">Refused</th>
                        <th class="db-num">Other</th><th class="db-num">Signed in</th><th class="db-num">Cost</th><th>First</th><th>Last</th></tr></thead>
                    <tbody>
                    @foreach ($u['public_projects'] as $pp)
                        <tr><td>@if ($pp['project'])<a href="/sites/{{ $pp['project'] }}">{{ $pp['project'] }}</a>@else <span class="text-muted">none</span>@endif</td>
                            <td class="db-num">{{ (int) $pp['tickets'] }}</td><td class="db-num">{{ (int) $pp['answered'] }}</td>
                            <td class="db-num">{{ (int) $pp['refused'] }}</td><td class="db-num">{{ (int) $pp['other'] }}</td>
                            <td class="db-num">{{ (int) $pp['signed_in'] }}</td><td class="db-num" data-order="{{ (float) $pp['cost_usd'] }}">{{ $A::usd($pp['cost_usd']) }}</td>
                            <td>{{ $A::when($pp['first_at'], false) }}</td><td>{{ $A::when($pp['last_at'], false) }}</td></tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
            <details class="mb-4"><summary>Each question</summary>
                <div class="table-responsive mt-2">
                    <table class="table db-table table-sm">
                        <thead><tr><th>When</th><th>Site</th><th>Who</th><th>Outcome</th><th class="db-num">Cost</th><th>Question</th></tr></thead>
                        <tbody>
                        @foreach ($u['public_questions'] ?? [] as $pq)
                            <tr><td>{{ $A::when($pq['created_at']) }}</td><td>{{ $pq['project'] ?: '—' }}</td>
                                <td>@if ($pq['person_id'] !== null)<a href="{{ route('admin.ask-usage.person', ['id' => (int) $pq['person_id']]) }}">{{ $A::who((int) $pq['person_id'], 'people', $names) }}</a>@else Signed out @endif</td>
                                <td>{{ str_replace('_', ' ', (string) $pq['outcome']) }}</td><td class="db-num">{{ $A::usd($pq['cost_usd']) }}</td>
                                <td>@if (($pq['question'] ?? '') !== ''){{ $pq['question'] }}@else<span class="text-muted">not kept</span>@endif</td></tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
                <p class="small text-muted">A question is kept only when its answer was filed and linked to its ticket (since 2026-11-20).</p>
            </details>
        @endif
    @endif
</x-db.workspace>
@endsection

@section('scripts')
@if ($u !== null && $weeks)
@include('sub.chartjs')
<script>
(function () {
    var el = document.getElementById('auWeeks');
    if (!el || !window.Chart) return;
    if (window.DBChart) DBChart.apply(Chart);
    var d = @json($chart);
    new Chart(el, {
        type: 'bar',
        data: { labels: d.labels, datasets: [
            { label: 'People', data: d.people, backgroundColor: (window.DBChart || {}).navy || '#162e51', stack: 'q' },
            { label: "Sites' assistants", data: d.public, backgroundColor: (window.DBChart || {}).accent || '#2491ff', stack: 'q' }
        ] },
        options: { responsive: true, maintainAspectRatio: false,
            scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } },
            plugins: { legend: { position: 'bottom' } } }
    });
})();
</script>
@endif
@endsection
