@extends('layouts.workspace')

@section('content')
{{-- Check the judge (EvalRuns::judge; phase 2 of the evals pages, mockup approved 2026-10-09).
     The queue is the api's (modules/evalreview.in_queue): every answer the judge failed plus a
     fixed share of those it passed (`run.pass_every`: 1 in 10, or 1 in 2 while the run is among
     the first four with its chat and judge models, ops Q33). A decision is recorded on this run only; "the question is wrong"
     opens a proposal that another reviewer must approve on Test questions. --}}
@php
    $tone = ['correct' => 'success', 'declined_correctly' => 'success', 'wrong' => 'danger',
             'partial' => 'warning', 'declined_wrongly' => 'warning'];
    $label = fn ($v) => str_replace('_', ' ', (string) $v);
    $decisions = [
        'judge_right' => ['Judge right', 'The verdict stands.', 'What is wrong in the answer (optional)'],
        'judge_wrong' => ['Judge wrong', 'The verdict is overridden, for this run only.', 'Why the judge was wrong (required)'],
        'question_wrong' => ['The question is wrong', 'Its expected answer or grading is mistaken. Opens a proposed change that another reviewer must approve.', 'What should change, and why (required)'],
        'tool_wrong' => ['A tool is wrong', 'A tool printed a wrong or misleading figure. Listed below until the tool is fixed.', 'Which tool, and what it printed (required)'],
    ];
    $c = $current;
    $graded = $c['graded_as'] ?? null;
    $grading = $graded ?: ($c['grading_now'] ?? []);
    $runId = $run['id'] ?? null;
    $passEvery = max(1, (int) ($run['pass_every'] ?? 10));
    $when = fn ($t) => $t ? str_replace('T', ' ', substr($t, 0, 16)) . ' UTC' : '';
@endphp
<x-db.workspace section="evals">
    <div class="db-eyebrow"><a href="{{ route('my.project', ['project' => \App\Custom\ProjectSites::OPS]) }}">Databook Ops</a></div>
    <h1 class="mb-1">Check the judge</h1>
    <p class="db-ws-hub-intro">The judge is a model too. Every answer it failed, plus 1 in 10 it passed (1 in 2 for a run among the first four with its chat and judge models, when the judge's leniency is least known), waits here for a person: a judge that is too lenient is a defect as well. A decision applies to this run only; changing a test question takes a proposal and a second reviewer.</p>
    @include('review.partials.evals-tabs', ['active' => 'judge'])

    @if (!$run)
        <x-db.alert tone="info">No runs have been uploaded yet.</x-db.alert>
    @else
        <form method="get" action="{{ route('review.evals.judge') }}" class="d-flex flex-wrap gap-2 align-items-end mb-3">
            <div>
                <label for="run" class="form-label mb-1">Run</label>
                <select id="run" name="run" class="form-select">
                    @foreach ($runs as $r)
                        <option value="{{ $r['id'] }}" @selected($r['id'] === $runId)>{{ $r['label'] }} ({{ $r['run_on'] ?? 'undated' }}, {{ $r['scope'] ?? '—' }})</option>
                    @endforeach
                </select>
            </div>
            <button type="submit" class="db-btn db-btn-outline">Show</button>
            <span class="db-meta ms-auto">{{ $toCheck }} of {{ count($items) }} still to check</span>
        </form>
        @if ($passEvery < 10)
            <x-db.alert tone="info">This run is among the first four with its chat model and judge model, so 1 in {{ $passEvery }} of its passes is checked instead of 1 in 10.</x-db.alert>
        @endif

        @if (!$items)
            <x-db.alert tone="success">The judge failed nothing in this run, and none of its passes fell in the 1-in-{{ $passEvery }} sample.</x-db.alert>
        @else
        <div class="row g-4">
            <div class="col-lg-4">
                <nav aria-label="Answers to check" class="list-group">
                    @foreach ($items as $it)
                        @php $on = $c && $it['qid'] === $c['qid']; @endphp
                        <a href="{{ route('review.evals.judge', ['run' => $runId, 'q' => $it['qid']]) }}"
                           class="list-group-item list-group-item-action {{ $on ? 'active' : '' }}" @if ($on) aria-current="true" @endif>
                            <div class="d-flex justify-content-between gap-2 align-items-center">
                                <span class="font-monospace fw-bold">{{ $it['qid'] }}</span>
                                <span>
                                    @if ($it['why'] === 'spot check')<x-db.badge tone="info">spot check</x-db.badge>@endif
                                    <x-db.badge :tone="$tone[$it['verdict']] ?? 'neutral'">{{ $label($it['verdict']) }}</x-db.badge>
                                </span>
                            </div>
                            <div class="small">{{ \Illuminate\Support\Str::limit($it['question'] ?? '', 90) }}</div>
                            @if (!empty($it['decision']))
                                <div class="small"><i class="bi bi-check2" aria-hidden="true"></i> {{ $decisions[$it['decision']][0] ?? $it['decision'] }}</div>
                            @endif
                        </a>
                    @endforeach
                </nav>
            </div>

            <div class="col-lg-8">
            @if ($c)
                <div class="db-eyebrow">{{ $c['qid'] }} &middot; {{ $c['category'] ?? '' }}</div>
                <h2 class="h4 mb-2">{{ $c['question'] }}</h2>
                <p class="mb-3">
                    <x-db.badge :tone="$tone[$c['verdict']] ?? 'neutral'">Judge: {{ $label($c['verdict']) }}</x-db.badge>
                    @if ($c['why'] === 'spot check')<x-db.badge tone="info">spot check of a pass</x-db.badge>@endif
                    @if (($c['reviewed_verdict'] ?? $c['verdict']) !== $c['verdict'])
                        <x-db.badge tone="neutral">after review: {{ $label($c['reviewed_verdict']) }}</x-db.badge>
                    @endif
                    @if (!empty($c['tools']))
                        <span class="db-meta">{{ count($c['tools']) }} lookup{{ count($c['tools']) === 1 ? '' : 's' }}: {{ implode(', ', array_map(fn ($t) => is_array($t) ? ($t['name'] ?? '?') : $t, $c['tools'])) }}</span>
                    @endif
                </p>

                <div class="row g-3 mb-3">
                    <div class="col-md-6"><div class="db-card p-3 h-100">
                        <h3 class="h6 db-meta mb-1">Expected</h3>
                        <p class="mb-0">{{ $grading['expected_answer'] ?? '—' }}</p>
                    </div></div>
                    <div class="col-md-6"><div class="db-card p-3 h-100">
                        <h3 class="h6 db-meta mb-1">{{ $graded ? 'Grading when the run was uploaded' : 'Grading now (this run did not record its own)' }}</h3>
                        <p class="mb-1">{{ $grading['grading'] ?? '—' }}</p>
                        @if (!empty($grading['wrong_answer_to_catch']))
                            <p class="mb-0 db-meta">Wrong answer to catch: {{ $grading['wrong_answer_to_catch'] }}</p>
                        @endif
                    </div></div>
                </div>

                <section class="db-card p-3 mb-3" aria-labelledby="ans">
                    <h3 id="ans" class="h6 db-meta mb-2">The chat's answer</h3>
                    <div style="white-space: pre-wrap;">{{ $c['answer'] ?? '(no answer recorded)' }}</div>
                </section>

                <section class="db-alert db-alert-{{ in_array($c['verdict'], ['correct', 'declined_correctly'], true) ? 'info' : 'danger' }} mb-4" aria-labelledby="jr">
                    <div class="db-alert-body">
                        <h3 id="jr" class="h6 mb-1">The judge's reason{{ !empty($run['judge_model']) ? ' (' . $run['judge_model'] . ')' : '' }}</h3>
                        <p class="mb-0">{{ $c['reason'] ?? '(none recorded)' }}</p>
                    </div>
                </section>

                @if (!empty($c['decision']))
                    <x-db.alert tone="success">
                        Checked: <strong>{{ $decisions[$c['decision']][0] ?? $c['decision'] }}</strong>
                        <span class="db-meta">by {{ $c['decided_by_name'] ?? $c['decided_by'] }}, {{ $when($c['decided_at'] ?? null) }}</span>
                        @if (!empty($c['check_reason']))<br>{{ $c['check_reason'] }}@endif
                        @if (!empty($c['proposal_id']))<br><a href="{{ route('review.evals.questions', ['q' => $c['qid']]) }}">Proposal #{{ $c['proposal_id'] }} on Test questions</a>@endif
                        <br><span class="db-meta">Recording a new decision below replaces this one.</span>
                    </x-db.alert>
                @endif

                <form method="post" action="{{ route('review.evals.judge.check', ['run' => $runId, 'qid' => $c['qid']]) }}">
                    @csrf
                    <fieldset class="mb-3">
                        <legend class="h5">Your decision</legend>
                        <div class="row g-2">
                            @foreach ($decisions as $key => [$title, $help])
                                <div class="col-md-6">
                                    <div class="form-check db-card p-3 h-100 ps-5">
                                        <input class="form-check-input" type="radio" name="decision" id="d-{{ $key }}" value="{{ $key }}" required
                                               @checked(old('decision', $c['decision'] ?? null) === $key)>
                                        <label class="form-check-label" for="d-{{ $key }}"><strong>{{ $title }}</strong><br><span class="db-meta">{{ $help }}</span></label>
                                    </div>
                                </div>
                            @endforeach
                        </div>
                    </fieldset>
                    <div class="mb-3">
                        <label for="reason" class="form-label fw-semibold">Why</label>
                        <textarea id="reason" name="reason" rows="3" class="form-control" aria-describedby="reason-help">{{ old('reason') }}</textarea>
                        <div id="reason-help" class="form-text">Needed for every decision except "Judge right".</div>
                    </div>
                    <details class="mb-3" @if (old('decision') === 'question_wrong') open @endif>
                        <summary class="fw-semibold">If the question is wrong: the change you propose</summary>
                        <p class="db-meta mt-2">Edit only what should change; the rest is left as it is. It is checked against today's row, and another reviewer must approve it before it reaches the test set.</p>
                        @foreach (['expected_answer' => 'Expected answer', 'grading' => 'Grading', 'wrong_answer_to_catch' => 'Wrong answer to catch'] as $k => $lbl)
                            <div class="mb-2">
                                <label for="f-{{ $k }}" class="form-label">{{ $lbl }}</label>
                                <textarea id="f-{{ $k }}" name="f[{{ $k }}]" rows="2" class="form-control">{{ old('f.' . $k, $c['grading_now'][$k] ?? '') }}</textarea>
                            </div>
                        @endforeach
                    </details>
                    <button type="submit" class="db-btn db-btn-primary">Record decision</button>
                </form>
            @endif
            </div>
        </div>
        @endif

        @if ($toolReports)
            <section class="mt-5" aria-labelledby="tools">
                <h2 id="tools" class="h5">Tools reported wrong</h2>
                <p class="db-meta">From "A tool is wrong" on any run, newest first. Each stays here as the record of a defect to fix.</p>
                <x-db.table-wrap>
                    <table class="table db-table">
                        <thead><tr><th scope="col">Question</th><th scope="col">Run</th><th scope="col">What the reviewer saw</th><th scope="col">By</th></tr></thead>
                        <tbody>
                            @foreach ($toolReports as $t)
                                <tr>
                                    <td><a class="font-monospace" href="{{ route('review.evals.judge', ['run' => $t['run_id'], 'q' => $t['qid']]) }}">{{ $t['qid'] }}</a></td>
                                    <td>{{ $t['label'] }}</td>
                                    <td>{{ $t['reason'] }}</td>
                                    <td class="db-meta">{{ $t['decided_by_name'] ?? $t['decided_by'] }}<br>{{ substr($t['decided_at'] ?? '', 0, 10) }}</td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </section>
        @endif
    @endif
</x-db.workspace>
@endsection
