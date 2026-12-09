@extends('project-site.layout')
@section('ps-content')
{{-- One question's own page (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §3; ProjectSite::question): what an
     email links to. The question, where it stands, the tasks it led to (as this reader may see
     them: linked signed in, a bare number and status signed out, CONTRIBUTION-LOOP-PLAN §3), its
     answers and the answer form. The list (questions.blade.php) keeps every question inline. --}}
@php
    $docHref = route('project-site.document', ['project' => $site['slug'], 'doc' => $q['doc']]) . (!empty($q['section']) ? '#' . $q['section'] : '');
    $here = route('project-site.question', ['project' => $site['slug'], 'number' => (int) $q['number']]);
    $back = \App\Custom\ProjectSites::url($site['slug'], 'questions/' . (int) $q['number']);
    $toNames = !empty($q['to']) && is_array($q['to']) ? collect($q['to'])->map(fn ($k) => $addressees[$k]['name'] ?? $k)->join(', ') : '';
@endphp
<p class="ps-muted mb-1"><a href="{{ route('project-site.questions', ['project' => $site['slug']]) }}#q{{ (int) $q['number'] }}">&larr; Questions</a></p>
<h1 class="ps-question-title"><span class="ps-q-num">Q{{ (int) $q['number'] }}</span></h1>
{{-- Where it stands (owner, 2026-11-16): the stages it has reached, under its number. --}}
<ol class="ps-q-chain" aria-label="Where this question stands">
    @foreach($chain as $step)
        @if($step['reached'])<li class="is-reached">{{ $step['label'] }}</li>@endif
    @endforeach
</ol>
<p class="ps-muted mb-1">Raised in <a href="{{ $docHref }}">{{ $q['section_title'] ?? 'its passage' }}</a></p>
@if($toNames !== '')<p class="ps-muted mb-2">Directed at: {{ $toNames }}</p>@endif
@include('project-site._task-notices', ['notices' => $taskNotices ?? null])
{{-- Signed in by a suggestion email's button (§8.1), which signs in whoever clicks it: a forwarded
     email's reader is told whose account this is, and "Not you?" signs out and offers to pass it on (§10.4). --}}
@if(($arrivedAs ?? null) !== null)
    <div class="ps-muted small mb-2" id="not-you">Signed in as <strong>{{ $arrivedAs }}</strong> by the button in your email.
        <form method="post" action="{{ route('answer.link.not-you') }}" class="d-inline">@csrf
            <button type="submit" class="btn btn-link btn-sm p-0 align-baseline">Not you?</button></form></div>
@endif
{{-- Someone suggested this reader for it (§8 step 4): who, in their words, and that they will hear. --}}
@if(!empty($suggestedBy))
    <div class="ps-q-welcome mb-3" role="note">
        @foreach($suggestedBy as $s)
            <p class="mb-1"><strong>{{ ($s['by'] ?? '') !== '' && ($s['by'] ?? '') !== 'a Databook User' ? $s['by'] : 'Someone' }}</strong> suggested you for this question.</p>
            @if(!empty($s['note']))<blockquote class="ps-q-welcome-note mb-2">{{ $s['note'] }}</blockquote>@endif
        @endforeach
        <p class="ps-muted small mb-0">Read it and the answers so far, then add yours below. {{ count($suggestedBy) === 1 ? 'They' : 'Each of them' }} will be told you answered.</p>
    </div>
@endif
@if(session('resolution_ok'))<x-db.alert tone="success" icon="check2-circle">{{ session('resolution_ok') }}</x-db.alert>@endif
@if(session('resolution_error'))<x-db.alert tone="danger" icon="exclamation-triangle">{{ session('resolution_error') }}</x-db.alert>@endif
{{-- Its resolution leads (QUESTIONS-ANSWER-FLOW-PLAN §4.3, §8 "resolved before Jordan clicks"):
     what was decided, the answers and tasks it rests on; answering stays open. --}}
@if(!empty($q['resolution']))
    @php $res = $q['resolution']; @endphp
    <div class="ps-q-resolution mb-3" role="note">
        <p class="mb-1"><strong>Resolved{{ !empty($res['resolved_at']) ? ' on ' . \App\Custom\DateText::date($res['resolved_at']) : '' }}:</strong>
            {{ $res['text'] }}</p>
        @php
            $citedAnswers = collect($res['cites'] ?? [])->where('kind', 'answer')->pluck('ref')->all();
            $citedTasks = collect($res['cites'] ?? [])->where('kind', 'task')->pluck('ref')->all();
            $taskById = collect($linkedTasks ?? [])->keyBy('number');
        @endphp
        @if($citedAnswers || $citedTasks)
            <p class="ps-muted small mb-1">It rests on
                @foreach($citedAnswers as $a)<a href="#c{{ (int) $a }}">answer {{ (int) $a }}</a>{{ ($loop->last && !$citedTasks) ? '' : ', ' }}@endforeach
                @if($citedTasks)
                    @include('project-site._task-refs', ['refs' => array_map(fn ($n) => $taskById[$n] ?? ['number' => $n, 'status_label' => ''], $citedTasks),
                        'linked' => $taskRefs['linked']])
                @endif
            </p>
        @endif
        <p class="ps-muted small mb-0">You can still add to it below.</p>
    </div>
@endif
<div class="ps-q-body ps-question-body mb-3">{!! $q['body'] !!}</div>
{{-- Why it is asked: the compiler's `why` (HTML), as the document shows it beside the question; a
     "Why asked:" its own text repeats is left out (the label is ours). --}}
@if(!empty($q['why']))
    @php $why = preg_replace('~^(\s*(?:<p>)?)\s*(?:<(strong|b|em)>\s*)?Why (?:it\'s |it is )?asked:?\s*(?(2)</\2>)\s*~i', '$1', (string) $q['why']); @endphp
    <div class="ps-q-why mb-3"><strong>Why it’s asked:</strong> {!! $why !!}</div>
@endif
@if(($q['audience'] ?? '') !== 'public')
    <p class="ps-muted small mb-2"><x-db.badge tone="warning">Members only</x-db.badge> Only the project's members see this question and its answers.</p>
@endif

@include('project-site._question-moves', ['site' => $site, 'waiting' => $waiting ?? [], 'tasks' => $tasks,
    'affects' => $affects ?? [], 'linked' => $taskRefs['linked'], 'back' => $back])

<h2 class="h6 mt-3">{{ count($answers) ? 'Existing answers (' . count($answers) . ')' : 'Answers' }}</h2>
@if(!count($answers))<p class="ps-muted small">No one has answered yet.</p>@endif
{{-- After answering (§8 step 5): what happens next, and at most two more questions for the same people (R6). --}}
@if(session('site_comment_ok') && session('site_comment_target') === 'question:' . $qslug)
    <div class="ps-q-next mb-3">
        <p class="mb-1"><strong>What happens next:</strong> a project manager reads it. If it is used for a task, you will hear; when the question is resolved, you get the resolution.
            <a href="{{ route('my.contributions') }}">Your contributions</a> · <a href="{{ route('my.notifications') }}">Your email choices</a></p>
        @if(!empty($moreQuestions))
            <p class="mb-0 small">Could you answer these too?
                @foreach($moreQuestions as $o)<a href="{{ route('project-site.question', ['project' => $site['slug'], 'number' => (int) $o['number']]) }}">Q{{ (int) $o['number'] }}</a>{{ $loop->last ? '' : ' · ' }}@endforeach</p>
        @endif
    </div>
@endif
@include('project-site._comments', ['site' => $site, 'kind' => 'question', 'target' => $qslug,
    'items' => $answers, 'back' => $back, 'me' => $me ?? null, 'taskRefs' => $taskRefs, 'resolution' => $q['resolution'] ?? null,
    'resolved' => !empty($q['resolved']), 'privateAnswers' => $privateAnswers ?? null,
    'formButton' => true])
{{-- The two ways in (owner, 2026-11-16): each a button that opens its form. Answering opens by
     itself for someone a suggestion brought here, or after a failed send. --}}
<div class="ps-q-actions mt-3">
@if(empty($site['preview']))
    <details class="ps-q-action" id="answer" @if(!empty($suggestedBy) || session('site_comment_target') === 'question:' . $qslug) open @endif>
        <summary class="btn btn-sm btn-primary">Answer this question</summary>
        <div class="mt-2">@include('project-site._comment-form', ['site' => $site, 'kind' => 'question', 'target' => $qslug,
            'back' => $back, 'me' => $me ?? null, 'privateAnswers' => $privateAnswers ?? null])</div>
    </details>
@endif
{{-- Know someone who could answer this? (§2 J3): signed in, public questions only. One answer
     whatever happens; the note is plain text, links removed. --}}
@if(($q['audience'] ?? '') === 'public' && empty($site['preview']) && config('identity.enabled'))
    <details class="ps-q-action ps-q-recommend" id="recommend" @if(session('recommend_ok') || session('recommend_error')) open @endif>
        <summary class="btn btn-sm btn-outline-primary">Refer someone to answer</summary>
        <h2 class="h6 mt-2" id="q-recommend">Know someone who could answer this?</h2>
        @if(session('recommend_ok'))<x-db.alert tone="success" icon="check2-circle">{{ session('recommend_ok') }}</x-db.alert>@endif
        @if(session('recommend_error'))<x-db.alert tone="danger" icon="exclamation-triangle">{{ session('recommend_error') }}</x-db.alert>@endif
        @if(!empty($me))
            <form method="post" action="{{ route('project-site.question.recommend', ['project' => $site['slug'], 'number' => (int) $q['number']]) }}">
                @csrf
                <div class="row g-2">
                    <div class="col-md-6"><label class="form-label small" for="rec-email">Their email</label>
                        <input class="form-control" type="email" id="rec-email" name="email" maxlength="254" required value="{{ old('email') }}"></div>
                    <div class="col-md-6"><label class="form-label small" for="rec-name">Their name <span class="ps-muted">(optional)</span></label>
                        <input class="form-control" id="rec-name" name="name" maxlength="80" value="{{ old('name') }}"></div>
                    <div class="col-12"><label class="form-label small" for="rec-note">Why them <span class="ps-muted">(optional, 500 characters, no links; they will read it)</span></label>
                        <textarea class="form-control" id="rec-note" name="note" rows="2" maxlength="500">{{ old('note') }}</textarea></div>
                </div>
                <div class="d-flex flex-wrap gap-2 align-items-center mt-2">
                    <button type="submit" class="btn btn-sm btn-outline-primary">Suggest them</button>
                    <span class="ps-muted small">We email them this question once, with your name as it shows on <a href="{{ route('identity.account') }}">your account</a>. Your address is never shared.</span>
                </div>
            </form>
        @else
            <p class="ps-muted mb-0"><a href="{{ route('identity.signin', ['return' => $back]) }}">Sign in</a> to suggest someone.</p>
        @endif
    </details>
@endif
</div>
{{-- A manager resolves it here (§4.3): prompted once every task from or waiting on it is closed;
     a person decides, never a rule. The api checks the manager and each citation. --}}
@if(!empty($site['viewer']['manager']) && empty($site['preview']))
    @if(!empty($readyToResolve))
        <x-db.alert tone="info" icon="flag">Every task from this question is closed. Is it resolved? Say what was decided below.</x-db.alert>
    @endif
    <details class="ps-q-resolve mb-3" @if(!empty($readyToResolve) || session('resolution_error')) open @endif>
        <summary>{{ !empty($q['resolution']) ? 'Managers: change or reopen the resolution' : 'Managers: close this question' }}</summary>
        <p class="ps-muted small mt-2 mb-0">Only the project's managers see this. Say what was decided and which answers and tasks it rests on; everyone who answered gets the resolution by email.</p>
        <form method="post" action="{{ route('project-site.question.resolve', ['project' => $site['slug'], 'number' => (int) $q['number']]) }}" class="mt-2">
            @csrf
            <label class="form-label" for="q-resolution">What was decided <span class="ps-muted">(a sentence or two; everyone who answered will get it)</span></label>
            <textarea class="form-control" id="q-resolution" name="resolution" rows="3" maxlength="600" required>{{ old('resolution', $q['resolution']['text'] ?? '') }}</textarea>
            @php $cited = collect($q['resolution']['cites'] ?? []); @endphp
            @if(count($answers))
                <fieldset class="mt-2"><legend class="form-label small mb-1">Answers it rests on</legend>
                    @foreach($answers as $a)
                        <div class="form-check"><input class="form-check-input" type="checkbox" name="cite_answers[]" value="{{ (int) $a['id'] }}" id="cite-a{{ (int) $a['id'] }}"
                            @checked($cited->contains(fn ($c) => $c['kind'] === 'answer' && (int) $c['ref'] === (int) $a['id']))>
                            <label class="form-check-label small" for="cite-a{{ (int) $a['id'] }}">Answer {{ (int) $a['id'] }} from {{ $a['credit'] ?? 'a Databook User' }}: {{ \Illuminate\Support\Str::limit($a['body'], 90) }}</label></div>
                    @endforeach
                </fieldset>
            @endif
            @if(!empty($linkedTasks))
                <fieldset class="mt-2"><legend class="form-label small mb-1">Tasks it rests on</legend>
                    @foreach($linkedTasks as $t)
                        <div class="form-check"><input class="form-check-input" type="checkbox" name="cite_tasks[]" value="{{ (int) $t['number'] }}" id="cite-t{{ (int) $t['number'] }}"
                            @checked($cited->contains(fn ($c) => $c['kind'] === 'task' && (int) $c['ref'] === (int) $t['number']))>
                            <label class="form-check-label small" for="cite-t{{ (int) $t['number'] }}">T{{ (int) $t['number'] }} {{ $t['title'] ?? '' }} ({{ $t['status_label'] ?? '' }})</label></div>
                    @endforeach
                </fieldset>
            @endif
            <button type="submit" class="db-btn db-btn-primary db-btn-sm mt-2">{{ !empty($q['resolution']) ? 'Save the resolution' : 'Resolve' }}</button>
        </form>
        @if(!empty($q['resolution']))
            <form method="post" action="{{ route('project-site.question.reopen', ['project' => $site['slug'], 'number' => (int) $q['number']]) }}" class="mt-2">
                @csrf
                <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Reopen this question</button>
            </form>
        @endif
    </details>
@endif

@endsection
