@extends('layout')

@section('head')
<style>
    /* One public test question (PublicEvals::question). */
    .tq-answer { white-space: pre-wrap; font-size: var(--db-text-sm); background: var(--db-bg-secondary); border: 1px solid var(--db-border); border-radius: var(--db-radius-sm); padding: var(--db-space-2); max-height: 32rem; overflow: auto; }
    .tq-md { white-space: normal; }
    .tq-md > :last-child { margin-bottom: 0; }
    .tq-md table { font-size: var(--db-text-xs); margin-bottom: var(--db-space-2); }
    .tq-md th, .tq-md td { border: 1px solid var(--db-border); padding: 2px 6px; }
    .tq-run + .tq-run { border-top: 1px solid var(--db-border); }
    .tq-run { padding: var(--db-space-3) 0; }
    .tq-spec dt { font-weight: 600; margin-top: var(--db-space-2); }
    .tq-spec dd { margin: 0; }
</style>
@endsection

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Improve Databook AI › Test questions › one question (docs/PROJECT-SITE-DATABOOK-
     MAINTENANCE.md P2). The chat's answer in each public run, the judge's verdict after
     review (M8: "after review", never who or why), the judge's reason, and the live
     figure the judge was given that day (M7). All of it from modules/evalpublic. --}}
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
    <div class="db-eyebrow"><a href="{{ route('maintenance.test-questions') }}">Test questions</a></div>
    <h1 class="mb-1"><span class="db-mono">{{ $qid }}</span>@if ($q) &middot; {{ $q['category'] }}@endif</h1>
    @include('sub.analysis-tag', ['tagBody' => 'The answers below are Ask Databook\'s, and the verdicts are a model\'s (the judge); where a person checked the judge and overrode it, the verdict says "after review".'])

    @if (!$available || !$q)
        <x-db.alert tone="warning">This test question could not be read just now. Try again in a few minutes.</x-db.alert>
    @else
        <p class="db-page-lead">{{ $q['question'] }}</p>
        <dl class="tq-spec">
            <dt>Expected answer</dt>
            <dd>{{ $q['expected_answer'] }}</dd>
            @if (!empty($q['live_reference']))
                <dt>Live reference</dt>
                <dd>The figure moves with the data, so on the day of each run the judge is also given the output of
                    <code>{{ $q['live_reference'] }}</code> (a Databook MCP tool call), and grades against it. Each run
                    below shows what it returned that day, where the run recorded it.</dd>
            @endif
            <dt>Grading</dt>
            <dd>{{ $q['grading'] }}</dd>
            @if (!empty($q['wrong_answer_to_catch']))
                <dt>A wrong answer to catch</dt>
                <dd>{{ $q['wrong_answer_to_catch'] }}</dd>
            @endif
            @if (!empty($q['follow_up_of']))
                <dt>Asked as a follow-up to</dt>
                <dd><a class="db-mono" href="{{ route('maintenance.test-question', ['qid' => $q['follow_up_of']]) }}">{{ $q['follow_up_of'] }}</a></dd>
            @endif
            @if (!empty($q['source_url']))
                <dt>Where the answer is on Databook</dt>
                <dd><a href="{{ $q['source_url'] }}">{{ $q['source_url'] }}</a></dd>
            @endif
            @if (!empty($q['changes']))
                <dt>Changed by an approved proposal</dt>
                <dd>
                    @foreach ($q['changes'] as $c)
                        <div>{{ $c['on'] ?? 'undated' }}: {{ $c['new'] ? 'added' : implode(', ', array_map(fn ($x) => str_replace('_', ' ', $x), $c['columns'])) }}</div>
                    @endforeach
                </dd>
            @endif
        </dl>

        <h2 class="h4 mt-4">The chat's answer in each public run</h2>
        @if (!$answers)
            <p>No public run has asked this question yet.</p>
        @endif
        @foreach ($answers as $a)
            @php $r = $runs[$a['run_id']] ?? []; @endphp
            <div class="tq-run">
                <div>
                    @include('maintenance.partials.verdict', ['v' => $a])
                    <span class="db-mono">{{ \App\Custom\DateText::date($r['run_on'] ?? null) ?? 'undated' }}</span>
                    <span class="db-meta">&middot; {{ $r['agent_model'] ?? 'unknown model' }} &middot; scope {{ $r['scope'] ?? 'unknown' }}@if (!empty($a['after_review'])) &middot; the judge said {{ str_replace('_', ' ', $a['judge_verdict']) }}@endif</span>
                </div>
                @if (!empty($a['reason']))
                    <p class="mb-2 mt-2"><strong>The judge's reason:</strong> {{ $a['reason'] }}</p>
                @endif
                @if (!empty($a['live_output']))
                    <details class="mb-2"><summary>The live figure the judge was given that day</summary><div class="tq-answer">{{ $a['live_output'] }}</div></details>
                @endif
                @if (!empty($a['answer_html']))
                    <details @if ($loop->first) open @endif><summary>The chat's answer @if (!empty($a['tools'])) <span class="db-meta">(tools: {{ implode(', ', $a['tools']) }})</span>@endif</summary>
                        {{-- Markdown rendered by the controller with raw HTML escaped (Str::markdown). --}}
                        <div class="tq-answer tq-md">{!! $a['answer_html'] !!}</div></details>
                @else
                    <p class="db-meta">No answer recorded (the chat did not answer, or the run did not keep it).</p>
                @endif
            </div>
        @endforeach
    @endif
</div>
@endsection
