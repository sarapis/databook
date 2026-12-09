@extends('layouts.workspace')

@section('content')
{{-- Test questions (EvalRuns::questions; phase 3 of the evals pages, mockup approved 2026-10-09).
     The file api/seed/eval_test_set.csv is the record. Every change is a proposal, and no one
     approves their own (modules/evalreview.approve_error); approved changes reach the file
     through the daily seed PR (scripts/review-seed-pr.py). --}}
@php
    $tone = ['correct' => 'success', 'declined_correctly' => 'success', 'wrong' => 'danger',
             'partial' => 'warning', 'declined_wrongly' => 'warning'];
    $statusTone = ['open' => 'warning', 'approved' => 'info', 'in_main' => 'success', 'withdrawn' => 'neutral', 'rejected' => 'neutral'];
    $statusLabel = ['open' => 'needs a second reviewer', 'approved' => 'approved, waiting for the seed PR',
                    'in_main' => 'in the test set', 'withdrawn' => 'withdrawn', 'rejected' => 'rejected'];
    $colLabel = ['category' => 'Category', 'question' => 'Question', 'expected_answer' => 'Expected answer',
                 'grading' => 'Grading', 'source_url' => 'Source', 'wrong_answer_to_catch' => 'Wrong answer to catch',
                 'volatile' => 'Volatile (yes/no)', 'live_reference' => 'Live reference (tool call)', 'follow_up_of' => 'Follow-up of', 'retired' => 'Retired (yes, or empty to keep asking it)'];
    $label = fn ($v) => str_replace('_', ' ', (string) $v);
    $when = fn ($t) => $t ? str_replace('T', ' ', substr($t, 0, 16)) . ' UTC' : '';
    $byId = [];
    foreach ($questions as $q) $byId[$q['id']] = $q;
    $noLive = fn ($q) => strtolower(trim($q['volatile'] ?? '')) === 'yes' && trim($q['live_reference'] ?? '') === '';
    $open = array_values(array_filter($proposals, fn ($p) => $p['status'] === 'open'));
    $decidedVerb = ['approved' => 'approved', 'in_main' => 'approved', 'rejected' => 'rejected', 'withdrawn' => 'withdrawn'];
    $filters = [
        'proposals' => ['All proposals', count($proposals)],
        'signoff' => ['Needs a second reviewer', count($open)],
        'all' => ['All questions', count($questions)],
        'nolive' => ['Moving figure, no live reference', count(array_filter($questions, $noLive))],
    ];
    $shownProposals = $show === 'signoff' ? $open : ($show === 'proposals' ? $proposals : []);
    // A pure retirement: an existing question whose only change is retired = yes. These are the
    // ones "Approve every retirement" takes, and only those this reviewer may approve.
    $isRetirement = fn ($p) => !$p['is_new'] && array_keys($p['fields'] ?? []) === ['retired']
        && strtolower(trim((string) ($p['fields']['retired'] ?? ''))) === 'yes';
    $retireIds = array_values(array_map(fn ($p) => $p['id'], array_filter($open, fn ($p) => $p['may_approve'] && $isRetirement($p))));
    $shownQuestions = $show === 'all' ? $questions : ($show === 'nolive' ? array_values(array_filter($questions, $noLive)) : []);
@endphp
<x-db.workspace section="evals">
    <div class="db-eyebrow"><a href="{{ route('my.project', ['project' => \App\Custom\ProjectSites::OPS]) }}">Databook Ops</a></div>
    <div class="d-flex flex-wrap align-items-end gap-2">
        <div class="flex-grow-1">
            <h1 class="mb-1">Test questions</h1>
            <p class="db-ws-hub-intro mb-0">{{ count($questions) }} questions. The file <code>api/seed/eval_test_set.csv</code> is the record: a change is proposed here, approved by a second Databook Ops reviewer (never the person who proposed it), and reaches the file through the daily seed pull request.</p>
        </div>
        <a class="db-btn db-btn-outline" href="{{ route('review.evals.questions', ['new' => 1]) }}">Propose a new question</a>
    </div>
    <div class="mt-3"></div>
    @include('review.partials.evals-tabs', ['active' => 'questions'])

    @if ($creating)
        <section class="db-card p-3 mb-4" aria-labelledby="newq">
            <h2 id="newq" class="h5">Propose a new question</h2>
            <form method="post" action="{{ route('review.evals.propose') }}">
                @csrf
                <input type="hidden" name="is_new" value="1">
                <div class="mb-2" style="max-width: 12rem;">
                    <label for="qid" class="form-label">Id</label>
                    <input id="qid" name="qid" class="form-control font-monospace" required pattern="[A-Za-z][0-9]{2,3}" value="{{ old('qid') }}" aria-describedby="qid-help">
                    <div id="qid-help" class="form-text">A letter and 2-3 digits, e.g. B32.</div>
                </div>
                @foreach ($columns as $k)
                    <div class="mb-2">
                        <label for="n-{{ $k }}" class="form-label">{{ $colLabel[$k] ?? $k }}</label>
                        <textarea id="n-{{ $k }}" name="f[{{ $k }}]" rows="{{ in_array($k, ['volatile', 'follow_up_of', 'category'], true) ? 1 : 2 }}" class="form-control">{{ old('f.' . $k) }}</textarea>
                    </div>
                @endforeach
                <div class="mb-3">
                    <label for="n-reason" class="form-label fw-semibold">Why this question belongs in the test set</label>
                    <textarea id="n-reason" name="reason" rows="2" class="form-control" required>{{ old('reason') }}</textarea>
                </div>
                <button type="submit" class="db-btn db-btn-primary">Open the proposal</button>
                <a class="db-btn db-btn-ghost" href="{{ route('review.evals.questions') }}">Cancel</a>
            </form>
        </section>
    @endif

    @if ($selected)
        @php $q = $selected; @endphp
        <section class="db-card p-3 mb-4" aria-labelledby="selq">
            <h2 id="selq" class="h5"><span class="font-monospace">{{ $q['id'] }}</span> &middot; {{ $q['question'] }}</h2>
            <p class="db-meta">
                Latest verdict:
                @if ($q['latest'])
                    <x-db.badge :tone="$tone[$q['latest']['verdict']] ?? 'neutral'">{{ $label($q['latest']['verdict']) }}</x-db.badge> in {{ $q['latest']['label'] }}
                @else
                    not in any uploaded run
                @endif
            </p>
            @if ($q['open_proposal'])
                <x-db.alert tone="warning">Proposal #{{ $q['open_proposal'] }} for this question is open. Decide or withdraw it before proposing another (<a href="{{ route('review.evals.questions', ['show' => 'signoff']) }}">see it</a>).</x-db.alert>
            @else
                <form method="post" action="{{ route('review.evals.propose') }}">
                    @csrf
                    <input type="hidden" name="qid" value="{{ $q['id'] }}">
                    <p class="db-meta">Edit what should change; untouched columns stay as they are. Another reviewer must approve it.</p>
                    @foreach ($columns as $k)
                        <div class="mb-2">
                            <label for="e-{{ $k }}" class="form-label">{{ $colLabel[$k] ?? $k }}</label>
                            <textarea id="e-{{ $k }}" name="f[{{ $k }}]" rows="{{ in_array($k, ['volatile', 'follow_up_of', 'category'], true) ? 1 : 2 }}" class="form-control">{{ old('f.' . $k, $q[$k] ?? '') }}</textarea>
                        </div>
                    @endforeach
                    <div class="mb-3">
                        <label for="e-reason" class="form-label fw-semibold">Why it should change</label>
                        <textarea id="e-reason" name="reason" rows="2" class="form-control" required>{{ old('reason') }}</textarea>
                    </div>
                    <button type="submit" class="db-btn db-btn-primary">Propose this change</button>
                    <a class="db-btn db-btn-ghost" href="{{ route('review.evals.questions', ['show' => 'all']) }}">Cancel</a>
                </form>
            @endif
        </section>
    @endif

    <x-db.tabs aria-label="Show" class="mb-3">
        @foreach ($filters as $k => [$lbl, $n])
            <x-db.tab :href="route('review.evals.questions', ['show' => $k])" :active="$show === $k">{{ $lbl }} &middot; {{ $n }}</x-db.tab>
        @endforeach
    </x-db.tabs>

    @if (in_array($show, ['proposals', 'signoff'], true))
        @if (!$shownProposals)
            <x-db.alert tone="info">{{ $show === 'signoff' ? 'No proposal is waiting for a second reviewer.' : 'No proposals yet. Open one from a question (All questions), or from Check the judge with "The question is wrong".' }}</x-db.alert>
        @endif
        @if ($show === 'signoff' && $retireIds)
            <form method="post" action="{{ route('review.evals.proposal.approve_batch') }}" class="db-card p-3 mb-3 d-flex flex-wrap align-items-center gap-2">
                @csrf
                @foreach ($retireIds as $rid)<input type="hidden" name="ids[]" value="{{ $rid }}">@endforeach
                <p class="mb-0 flex-grow-1">{{ count($retireIds) }} {{ count($retireIds) === 1 ? 'proposal only retires a question' : 'proposals only retire a question' }} and you may approve {{ count($retireIds) === 1 ? 'it' : 'them' }}. Each is still checked: no one approves their own.</p>
                <button type="submit" class="db-btn db-btn-primary">Approve every retirement ({{ count($retireIds) }})</button>
            </form>
        @endif
        @foreach ($shownProposals as $p)
            @php $cur = $byId[$p['qid']] ?? []; @endphp
            <article class="db-card p-3 mb-3" aria-labelledby="p{{ $p['id'] }}">
                <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
                    <h2 id="p{{ $p['id'] }}" class="h6 mb-0 flex-grow-1">
                        #{{ $p['id'] }} &middot; <a class="font-monospace" href="{{ route('review.evals.questions', ['q' => $p['qid']]) }}">{{ $p['qid'] }}</a>
                        {{ $p['is_new'] ? '(new question)' : '' }} {{ \Illuminate\Support\Str::limit($cur['question'] ?? ($p['fields']['question'] ?? ''), 100) }}
                    </h2>
                    @if ($p['after_results'])<x-db.badge tone="warning">changed after results</x-db.badge>@endif
                    <x-db.badge :tone="$statusTone[$p['status']] ?? 'neutral'">{{ $statusLabel[$p['status']] ?? $p['status'] }}</x-db.badge>
                    @if (!empty($p['seed_pr']))<x-db.badge tone="info">in seed PR #{{ $p['seed_pr'] }}</x-db.badge>@endif
                </div>
                <x-db.table-wrap>
                    <table class="table db-table mb-2">
                        <thead><tr><th scope="col">Column</th><th scope="col">{{ $p['is_new'] ? '' : 'Now' }}</th><th scope="col">Proposed</th></tr></thead>
                        <tbody>
                            @foreach ($p['fields'] as $k => $v)
                                <tr>
                                    <th scope="row">{{ $colLabel[$k] ?? $k }}</th>
                                    <td>@if (!$p['is_new'])<del>{{ $p['base'][$k] ?? '' }}</del>@endif</td>
                                    <td>{{ $v }}</td>
                                </tr>
                            @endforeach
                        </tbody>
                    </table>
                </x-db.table-wrap>
                <p class="mb-1"><strong>Why:</strong> {{ $p['reason'] }}</p>
                <p class="db-meta mb-2">
                    Proposed by {{ $p['mine'] ? 'you' : ($p['proposed_by_name'] ?? $p['proposed_by']) }}, {{ $when($p['proposed_at'] ?? null) }}
                    @if ($p['source_run_label']) &middot; from Check the judge on {{ $p['source_run_label'] }} @endif
                    @if ($p['decided_by']) &middot; {{ $decidedVerb[$p['status']] ?? $label($p['status']) }} by {{ $p['decided_by_name'] ?? $p['decided_by'] }}, {{ $when($p['decided_at'] ?? null) }}@if ($p['decision_note']): {{ $p['decision_note'] }}@endif @endif
                </p>
                @if ($p['status'] === 'open')
                    <div class="d-flex flex-wrap gap-2 align-items-start">
                        @if ($p['may_approve'])
                            <form method="post" action="{{ route('review.evals.proposal.decide', ['id' => $p['id'], 'action' => 'approve']) }}">
                                @csrf
                                <button type="submit" class="db-btn db-btn-primary">Approve</button>
                            </form>
                        @else
                            <button type="button" class="db-btn db-btn-outline" disabled aria-describedby="why{{ $p['id'] }}">Approve</button>
                        @endif
                        @if ($p['mine'])
                            <form method="post" action="{{ route('review.evals.proposal.decide', ['id' => $p['id'], 'action' => 'withdraw']) }}">
                                @csrf
                                <button type="submit" class="db-btn db-btn-ghost">Withdraw</button>
                            </form>
                        @else
                            <form method="post" action="{{ route('review.evals.proposal.decide', ['id' => $p['id'], 'action' => 'reject']) }}" class="d-flex flex-wrap gap-2 align-items-start">
                                @csrf
                                <label for="rn{{ $p['id'] }}" class="visually-hidden">Why reject it</label>
                                <input id="rn{{ $p['id'] }}" name="note" class="form-control form-control-sm" style="min-width: 16rem;" placeholder="Why reject it (required)" required>
                                <button type="submit" class="db-btn db-btn-ghost">Reject</button>
                            </form>
                        @endif
                        @if (!$p['may_approve'])
                            <span id="why{{ $p['id'] }}" class="db-meta">{{ $p['mine'] ? 'You proposed this change, so another Databook Ops reviewer must approve it.' : 'You ran the eval that prompted this change, so another reviewer must approve it.' }}</span>
                        @endif
                    </div>
                @endif
            </article>
        @endforeach
    @else
        <x-db.table-wrap>
            <table class="table db-table">
                <thead>
                    <tr><th scope="col">Question</th><th scope="col">Category</th><th scope="col">Figures</th><th scope="col">Latest verdict</th><th scope="col">Proposal</th></tr>
                </thead>
                <tbody>
                    @foreach ($shownQuestions as $q)
                        <tr>
                            <td><a class="font-monospace fw-bold" href="{{ route('review.evals.questions', ['q' => $q['id']]) }}">{{ $q['id'] }}</a> {{ $q['question'] }}</td>
                            <td class="db-meta">{{ $q['category'] }}</td>
                            <td class="small">
                                @if (trim($q['live_reference'] ?? '') !== '') live
                                @elseif (strtolower(trim($q['volatile'] ?? '')) === 'yes') <x-db.badge tone="warning">moving, no live reference</x-db.badge>
                                @else fixed @endif
                            </td>
                            <td>@if ($q['latest'])<x-db.badge :tone="$tone[$q['latest']['verdict']] ?? 'neutral'">{{ $label($q['latest']['verdict']) }}</x-db.badge>@else <span class="db-meta">not run</span>@endif</td>
                            <td>@if ($q['open_proposal'])<a href="{{ route('review.evals.questions', ['show' => 'signoff']) }}">#{{ $q['open_proposal'] }}</a>@endif</td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
    @endif
</x-db.workspace>
@endsection
