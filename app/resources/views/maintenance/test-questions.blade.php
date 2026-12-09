@extends('layout')

@section('head')
<style>
    /* The public test set (PublicEvals::questions). */
    .tq-history { white-space: nowrap; }
    .tq-dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 2px; background: var(--db-border); }
    .tq-dot.is-right { background: var(--db-success); }
    .tq-dot.is-failed { background: var(--db-danger); }
</style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Improve Databook AI › Test questions (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P2).
     Every test question as api/seed/eval_test_set.csv holds it, with its verdict after
     review in each public run (modules/evalpublic). A question changes only by an
     approved proposal in the Workspace (#751); this page shows when, never who. --}}
@php
    $latest = $runs[0] ?? null;
    // Oldest first, so the dots read left to right as time.
    $history = array_reverse(array_slice($runs, 0, 8));
@endphp
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
    <div class="db-eyebrow">Improve Databook AI</div>
    <h1 class="mb-1">Test questions</h1>
    <p class="db-page-lead">The questions Ask Databook is tested on, each with the answer it should give and how the
        judge grades it. Many figures move with the data: those questions also carry a live reference, a Databook
        tool call made on the day of each run, and the judge grades against that day's figure. Open a question to
        see the chat's answer in each run. Results over time are on <a href="{{ route('maintenance.evals') }}">Evals</a>.</p>
    @include('sub.analysis-tag', ['tagBody' => 'The verdicts on this page are a model\'s (the judge), checked by people in part; the expected answers were written by people and change only by an approved proposal.'])

    @if (!$available)
        <x-db.alert tone="warning">The test questions could not be read just now. Try again in a few minutes.</x-db.alert>
    @else
        <p class="db-meta mt-3">{{ number_format(count($questions)) }} questions.
            @if ($latest) Verdicts: the latest public run, <span class="db-mono">{{ \App\Custom\DateText::date($latest['run_on'] ?? null) ?? 'undated' }}</span> ({{ $latest['agent_model'] ?? 'unknown model' }}, scope {{ $latest['scope'] ?? 'unknown' }}); the dots are the last {{ count($history) }} public runs, oldest first (grey: not asked or not judged). @endif</p>
        <x-db.table-wrap>
            <table class="table db-table">
                <thead>
                    <tr>
                        <th scope="col">Id</th>
                        <th scope="col">Question</th>
                        <th scope="col">Expected answer</th>
                        <th scope="col">Latest</th>
                        <th scope="col">History</th>
                    </tr>
                </thead>
                <tbody>
                    @foreach ($questions as $q)
                        @php $v = $latest ? ($q['verdicts'][$latest['id']] ?? null) : null; @endphp
                        <tr>
                            <td><a class="db-mono" href="{{ route('maintenance.test-question', ['qid' => $q['id']]) }}">{{ $q['id'] }}</a></td>
                            <td>{{ $q['question'] }}<div class="db-meta">{{ $q['category'] }}@if (!empty($q['follow_up_of'])) &middot; follows {{ $q['follow_up_of'] }}@endif</div></td>
                            <td>{{ \Illuminate\Support\Str::limit($q['expected_answer'] ?? '', 220) }}
                                @if (!empty($q['live_reference']))<div class="db-meta">graded against the day's live figure</div>@endif</td>
                            <td>@if ($v) @include('maintenance.partials.verdict', ['v' => $v]) @else <span class="db-meta">not asked</span> @endif</td>
                            <td class="tq-history">
                                @foreach ($history as $r)
                                    @php
                                        $hv = $q['verdicts'][$r['id']] ?? null;
                                        $cls = $hv && $hv['group'] !== 'not judged' ? 'is-' . $hv['group'] : '';
                                        $tip = (\App\Custom\DateText::date($r['run_on'] ?? null) ?? 'undated') . ': ' . ($hv ? str_replace('_', ' ', $hv['verdict']) . (!empty($hv['after_review']) ? ' (after review)' : '') : 'not asked');
                                    @endphp
                                    <span class="tq-dot {{ $cls }}" title="{{ $tip }}" aria-label="{{ $tip }}" role="img"></span>
                                @endforeach
                            </td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
    @endif
</div>
@endsection
