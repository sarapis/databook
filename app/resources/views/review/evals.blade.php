@extends('layouts.workspace')

@section('content')
{{-- Ask Databook eval runs (EvalRuns::index; owner 2026-10-09). Read-only. Every
     count and share is the api's (modules/evalruns.summary): right = correct or
     declined correctly; failed = wrong, partial or declined wrongly; the rest were
     not judged and count neither way. --}}
@php
    $tone = ['correct' => 'success', 'declined_correctly' => 'success', 'wrong' => 'danger',
             'partial' => 'warning', 'declined_wrongly' => 'warning'];
    $label = fn ($v) => str_replace('_', ' ', $v);
@endphp
<x-db.workspace section="evals">
    <div class="db-eyebrow"><a href="{{ route('my.project', ['project' => \App\Custom\ProjectSites::OPS]) }}">Databook Ops</a></div>
    <h1 class="mb-1">Ask Databook evals</h1>
    <p class="db-ws-hub-intro">Every scored run of the chat's test questions. A run is uploaded by the eval command (agent/upload_eval.py); nothing here runs a model or spends credit. Pick two runs to see which questions got worse, which stayed wrong in both (the data or the expectation moved), and which were fixed.</p>

    @include('review.partials.evals-tabs', ['active' => 'runs'])
    @include('review.partials.evals-release', ['release' => $release ?? null, 'releaseError' => $releaseError ?? null])

    @if (!$runs)
        <x-db.alert tone="info">No runs have been uploaded yet. Upload one with <code>python3 agent/upload_eval.py agent/results/&lt;file&gt;.jsonl</code>.</x-db.alert>
    @else
        <form method="get" action="{{ route('review.evals.compare') }}">
            <x-db.table-wrap>
                <table class="table db-table">
                    <thead>
                        <tr>
                            <th scope="col">A</th>
                            <th scope="col">B</th>
                            <th scope="col">Run</th>
                            <th scope="col">Scope</th>
                            <th scope="col">Questions</th>
                            <th scope="col">Verdicts</th>
                            <th scope="col" class="text-end">Right of judged</th>
                            <th scope="col" class="text-end">Agent cost</th>
                        </tr>
                    </thead>
                    <tbody>
                        @foreach ($runs as $i => $r)
                            @php
                                $s = $r['summary'] ?? [];
                                $share = $s['right_share'] ?? null;
                            @endphp
                            <tr>
                                <td><input type="radio" name="a" value="{{ $r['id'] }}" aria-label="Compare from {{ $r['label'] }}" @checked($i === 1)></td>
                                <td><input type="radio" name="b" value="{{ $r['id'] }}" aria-label="Compare to {{ $r['label'] }}" @checked($i === 0)></td>
                                <td>
                                    <strong>{{ $r['label'] }}</strong>
                                    <div class="db-meta"><span class="db-mono">{{ $r['run_on'] ?? 'undated' }}</span> &middot; {{ $r['agent_model'] ?? 'unknown model' }} &middot; judge {{ $r['judge_model'] ?? 'unknown' }}</div>
                                </td>
                                <td><span class="db-mono">{{ $r['scope'] ?? '—' }}</span></td>
                                <td>{{ number_format($r['questions'] ?? 0) }}</td>
                                <td>
                                    @foreach (($r['verdicts'] ?? []) as $v => $n)
                                        <x-db.badge :tone="$tone[$v] ?? 'neutral'">{{ $label($v) }} {{ $n }}</x-db.badge>
                                    @endforeach
                                </td>
                                <td class="text-end" data-order="{{ $share ?? -1 }}">
                                    @if ($share === null)
                                        <span class="db-meta">none judged</span>
                                    @else
                                        {{ $s['right'] }} of {{ $s['right'] + $s['failed'] }}
                                        <div class="db-meta">{{ number_format($share * 100, 1) }}%</div>
                                    @endif
                                </td>
                                <td class="text-end db-mono">
                                    @if (($r['unpriced'] ?? 0) >= ($r['questions'] ?? 0))
                                        <span class="db-meta">not recorded</span>
                                    @else
                                        ${{ number_format($r['cost_usd'] ?? 0, 2) }}
                                    @endif
                                </td>
                            </tr>
                        @endforeach
                    </tbody>
                </table>
            </x-db.table-wrap>
            @if (count($runs) >= 2)
                <button type="submit" class="db-btn db-btn-primary">Compare A with B</button>
            @endif
        </form>
        <p class="db-meta mt-3">Right = correct or declined correctly. Failed = wrong, partial or declined wrongly. A question the judge could not score (for example, its same-day figure did not load) counts neither way. Cost is the answering model's, an upper bound from list prices.</p>
    @endif
</x-db.workspace>
@endsection
