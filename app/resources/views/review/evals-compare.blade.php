@extends('layouts.workspace')

@section('content')
{{-- Two eval runs side by side (EvalRuns::compare). Each question's kind is the
     api's (modules/evalruns.kind): regression = right in A, failed in B; drift =
     failed in both (the data or the expectation moved, not the change); fixed =
     failed in A, right in B; not judged = either run could not score it. --}}
@php
    $tone = ['correct' => 'success', 'declined_correctly' => 'success', 'wrong' => 'danger',
             'partial' => 'warning', 'declined_wrongly' => 'warning'];
    $kindTone = ['regression' => 'danger', 'drift' => 'warning', 'fixed' => 'success', 'not judged' => 'neutral',
                 'only in one run' => 'info', 'changed, still right' => 'neutral', 'same' => 'neutral'];
    $label = fn ($v) => $v === null ? 'not in this run' : str_replace('_', ' ', $v);
    $shown = $show === 'all' ? $rows : array_values(array_filter($rows, fn ($r) => $r['kind'] !== 'same'));
    $kinds = ['regression', 'drift', 'not judged', 'fixed', 'only in one run', 'changed, still right', 'same'];
@endphp
<x-db.workspace section="evals">
    <div class="db-eyebrow"><a href="{{ route('review.evals') }}">Ask Databook evals</a></div>
    <h1 class="mb-1">Compare two runs</h1>
    @include('review.partials.evals-tabs', ['active' => 'runs'])
    <p class="db-ws-hub-intro">
        <strong>A</strong> {{ $a['label'] ?? '' }} <span class="db-meta">({{ $a['run_on'] ?? 'undated' }}, scope {{ $a['scope'] ?? '—' }}, {{ $a['questions'] ?? 0 }} questions)</span><br>
        <strong>B</strong> {{ $b['label'] ?? '' }} <span class="db-meta">({{ $b['run_on'] ?? 'undated' }}, scope {{ $b['scope'] ?? '—' }}, {{ $b['questions'] ?? 0 }} questions)</span>
    </p>

    <p class="db-meta">
        @foreach ($kinds as $k)
            @if (($counts[$k] ?? 0) > 0)
                <x-db.badge :tone="$kindTone[$k]">{{ $k }} {{ $counts[$k] }}</x-db.badge>
            @endif
        @endforeach
    </p>
    <nav class="db-ws-status-filter" aria-label="Show">
        <a href="{{ route('review.evals.compare', ['a' => $a['id'] ?? 0, 'b' => $b['id'] ?? 0]) }}"
           class="db-ws-status-tab{{ $show === 'changed' ? ' is-active' : '' }}"@if ($show === 'changed') aria-current="page"@endif>Not right in both</a>
        <a href="{{ route('review.evals.compare', ['a' => $a['id'] ?? 0, 'b' => $b['id'] ?? 0, 'show' => 'all']) }}"
           class="db-ws-status-tab{{ $show === 'all' ? ' is-active' : '' }}"@if ($show === 'all') aria-current="page"@endif>Every question</a>
    </nav>

    @if (!$shown)
        <x-db.alert tone="success">Every question both runs share was right in both.</x-db.alert>
    @else
        <x-db.table-wrap>
            <table class="table db-table">
                <thead>
                    <tr>
                        <th scope="col">Question</th>
                        <th scope="col">A</th>
                        <th scope="col">B</th>
                        <th scope="col">Reading</th>
                    </tr>
                </thead>
                <tbody>
                    @foreach ($shown as $r)
                        <tr>
                            <td>
                                <span class="db-mono"><strong>{{ $r['qid'] }}</strong></span>
                                @if ($r['category'])<span class="db-meta"> &middot; {{ $r['category'] }}</span>@endif
                                @if ($r['question'])<div>{{ $r['question'] }}</div>@endif
                            </td>
                            <td>
                                <x-db.badge :tone="$tone[$r['a']] ?? 'neutral'">{{ $label($r['a']) }}</x-db.badge>
                                @if ($r['a_reason'] && !in_array($r['a'], ['correct', 'declined_correctly'], true))<div class="db-meta">{{ $r['a_reason'] }}</div>@endif
                            </td>
                            <td>
                                <x-db.badge :tone="$tone[$r['b']] ?? 'neutral'">{{ $label($r['b']) }}</x-db.badge>
                                @if ($r['b_reason'] && !in_array($r['b'], ['correct', 'declined_correctly'], true))<div class="db-meta">{{ $r['b_reason'] }}</div>@endif
                            </td>
                            <td><x-db.badge :tone="$kindTone[$r['kind']] ?? 'neutral'">{{ $r['kind'] }}</x-db.badge></td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
    @endif
    <p class="db-meta mt-3">A regression is a question right in A and not in B. Drift is a question not right in either: something other than the change moved (its figures, or what it expects). The judge's reason shows under every verdict that is not right.</p>
</x-db.workspace>
@endsection
