@extends('layout')

@section('head')
<style>
    /* The public evals (PublicEvals::evals). One column of figures per public run. */
    .ev-run-cell { white-space: nowrap; }
    .ev-miss + .ev-miss { border-top: 1px solid var(--db-border); }
    .ev-miss { padding: var(--db-space-2) 0; }
</style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Improve Databook AI › Evals (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P2). Every
     figure is the api's (modules/evalpublic): only runs marked public (M6), verdicts
     after review with no names (M8). Nothing here is counted by the view; the
     change since the previous run is the controller's (PublicEvals::change). --}}
@php
    $s = $latest['summary'] ?? [];
    $pct = fn ($x) => $x === null ? null : number_format($x * 100, 1) . '%';
    $recent = array_slice($runs, 0, 6);
    $cats = [];
    foreach ($recent as $r)
        foreach (array_keys($r['by_category'] ?? []) as $c)
            $cats[$c] = true;
    $cats = array_keys($cats);
    sort($cats);
@endphp
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
    <div class="db-eyebrow">Improve Databook AI</div>
    <h1 class="mb-1">Evals</h1>
    <p class="db-page-lead">How often Ask Databook answers its test questions right. Every Monday the chat answers
        every <a href="{{ route('maintenance.test-questions') }}">test question</a>, and a second model, the judge,
        grades each answer against the expected one. Shown here: the weekly runs and the runs that compared models
        or settings. Where a person checked the judge and overrode it, the verdict says &ldquo;after review&rdquo;.</p>
    @include('sub.analysis-tag', ['tagBody' => 'The answers on these pages are Ask Databook\'s, and the verdicts are another model\'s (the judge). They measure the chat on a fixed set of about a hundred questions; a run that passes is not a guarantee about any other question.'])

    @if (!$available)
        <x-db.alert tone="warning">The eval results could not be read just now. Try again in a few minutes.</x-db.alert>
    @elseif (!$latest)
        <x-db.empty icon="clipboard-check" title="No public runs yet">The first weekly run will appear here after it is uploaded.</x-db.empty>
    @else
        <h2 class="h4 mt-4">Latest run</h2>
        <p class="db-meta mb-2"><span class="db-mono">{{ \App\Custom\DateText::date($latest['run_on'] ?? null) ?? 'undated' }}</span> &middot; {{ $latest['label'] }}
            &middot; {{ $latest['agent_model'] ?? 'unknown model' }} &middot; judge {{ $latest['judge_model'] ?? 'unknown' }}
            &middot; scope {{ $latest['scope'] ?? 'unknown' }} &middot; @include('maintenance.partials.router', ['r' => $latest])</p>
        <x-db.stat-grid>
            <x-db.stat label="Right" :sub="($s['right_share'] ?? null) === null ? 'none judged' : $pct($s['right_share']) . ' of judged'" accent>{{ number_format($s['right'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Failed" :sub="number_format($s['wrong'] ?? 0) . ' of them wrong'">{{ number_format($s['failed'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Not judged" sub="counts neither way">{{ number_format($s['not_judged'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Since the previous run" :sub="$previous ? 'vs ' . (\App\Custom\DateText::date($previous['run_on'] ?? null) ?? 'undated') . ', same scope' : 'no earlier run in this scope'">
                @if ($delta === null) &mdash; @else {{ $delta >= 0 ? '+' : '−' }}{{ number_format(abs($delta), 1) }} pts @endif
            </x-db.stat>
        </x-db.stat-grid>

        <h2 class="h4 mt-4" id="missed">What the latest run missed</h2>
        @if (!$misses)
            <p>Every question in this run was judged right.</p>
        @else
            <div>
                @foreach ($misses as $m)
                    <div class="ev-miss">
                        <a href="{{ route('maintenance.test-question', ['qid' => $m['id']]) }}" class="db-mono">{{ $m['id'] }}</a>
                        @include('maintenance.partials.verdict', ['v' => $m['latest']])
                        <span class="db-meta">{{ $m['category'] }}</span>
                        <div>{{ $m['question'] }}</div>
                    </div>
                @endforeach
            </div>
        @endif

        <h2 class="h4 mt-4">Every public run</h2>
        <x-db.table-wrap>
            <table class="table db-table">
                <thead>
                    <tr>
                        <th scope="col">Run</th>
                        <th scope="col">Model</th>
                        <th scope="col">Scope</th>
                        <th scope="col" class="text-end">Questions</th>
                        <th scope="col" class="text-end">Right of judged</th>
                        <th scope="col" class="text-end">Failed</th>
                        <th scope="col" class="text-end">Not judged</th>
                    </tr>
                </thead>
                <tbody>
                    @foreach ($runs as $r)
                        @php $rs = $r['summary'] ?? []; @endphp
                        <tr>
                            <td class="ev-run-cell"><span class="db-mono">{{ \App\Custom\DateText::date($r['run_on'] ?? null) ?? 'undated' }}</span>
                                <div class="db-meta">{{ $r['label'] }}@if (($r['reviewed'] ?? 0) > 0) &middot; {{ $r['reviewed'] }} after review @endif</div></td>
                            <td>{{ $r['agent_model'] ?? 'unknown' }}<div class="db-meta">judge {{ $r['judge_model'] ?? 'unknown' }} &middot; @include('maintenance.partials.router', ['r' => $r])</div></td>
                            <td><span class="db-mono">{{ $r['scope'] ?? '—' }}</span></td>
                            <td class="text-end">{{ number_format($r['questions'] ?? 0) }}</td>
                            <td class="text-end">
                                @if (($rs['right_share'] ?? null) === null)
                                    <span class="db-meta">none judged</span>
                                @else
                                    {{ $rs['right'] }} of {{ $rs['right'] + $rs['failed'] }}
                                    <div class="db-meta">{{ $pct($rs['right_share']) }}</div>
                                @endif
                            </td>
                            <td class="text-end">{{ number_format($rs['failed'] ?? 0) }}</td>
                            <td class="text-end">{{ number_format($rs['not_judged'] ?? 0) }}</td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
        <p class="db-meta">Right = correct, or declined correctly. Failed = wrong, partial, or declined wrongly. A question
            the judge could not score (its same-day figure did not load, or the chat did not answer) counts neither way.
            Runs differ in scope: the procurement scope asks the full test set; the Digital Services scope fewer.</p>

        <h2 class="h4 mt-4">By section</h2>
        <p class="db-meta">Right of judged, per test-question category, in the {{ count($recent) }} most recent public runs.</p>
        <x-db.table-wrap>
            <table class="table db-table">
                <thead>
                    <tr>
                        <th scope="col">Section</th>
                        @foreach ($recent as $r)
                            <th scope="col" class="text-end ev-run-cell"><span class="db-mono">{{ \App\Custom\DateText::date($r['run_on'] ?? null) ?? 'undated' }}</span><div class="db-meta">{{ $r['agent_model'] ?? '' }}</div></th>
                        @endforeach
                    </tr>
                </thead>
                <tbody>
                    @foreach ($cats as $c)
                        <tr>
                            <td>{{ $c }}</td>
                            @foreach ($recent as $r)
                                @php $cs = $r['by_category'][$c] ?? null; @endphp
                                <td class="text-end">
                                    @if ($cs === null)
                                        <span class="db-meta">not asked</span>
                                    @elseif (($cs['right'] ?? 0) + ($cs['failed'] ?? 0) === 0)
                                        <span class="db-meta">none judged</span>
                                    @else
                                        {{ $cs['right'] }} of {{ $cs['right'] + $cs['failed'] }}
                                    @endif
                                </td>
                            @endforeach
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
    @endif
</div>
@endsection
