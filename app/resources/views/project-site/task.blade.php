@extends('project-site.layout')
@section('ps-content')
{{-- One task (docs/SITE-TASKS-PLAN.md; App\Http\Controllers\SiteTasks): where it came from (every
     source: a task can come from several questions and answers, docs/CONTRIBUTION-LOOP-PLAN.md), who
     has it, its links, its history and its comments. A manager changes it here; a member
     comments. Every form works without script; the api checks each save again. A comment is a
     member's text: escaped, never markup. --}}
@php
    $tones = \App\Http\Controllers\SiteTasks::STATUS_TONES;
    $taskUrl = route('project-site.task', ['project' => $site['slug'], 'number' => $task['number']]);
    $srcHref = \App\Http\Controllers\SiteTasks::siteHref($site['slug'], $task['source']['href']);
    $isManager = !empty($viewer['manager']);
    $verbs = ['created' => 'made it', 'status' => 'moved it', 'assignee' => 'assigned it', 'edit' => 'edited it', 'link' => 'changed a link',
              'source' => 'changed where it comes from'];
    $sourceKinds = ['question' => 'A question (Q4)', 'answer' => 'An answer (its number)', 'decision' => 'A decision (its page, with #section)',
                    'comment' => 'A comment (its number)', 'request' => 'A request (who asked)', 'external' => 'Outside the site (a URL or a few words)',
                    'waits_on' => 'It waits on a question (Q4)'];
    $allSources = $task['sources'] ?? [$task['source'] + ['made_from' => true, 'id' => null]];
    // A question the task WAITS on is not where it comes from (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.1).
    $sources = array_values(array_filter($allSources, fn ($x) => ($x['role'] ?? 'from') !== 'waits_on'));
    $waitsOn = array_values(array_filter($allSources, fn ($x) => ($x['role'] ?? 'from') === 'waits_on'));
    $more = count($sources) - 1;
    $current = $task['assignee'] ? $task['assignee']['kind'] . ':' . $task['assignee']['id'] : '';
@endphp
<p class="ps-muted mb-1"><a href="{{ route('project-site.tasks', ['project' => $site['slug']]) }}">&larr; Tasks</a></p>
<h1><span class="ps-task-num">{{ $task['ref'] }}</span> {{ $task['title'] }}</h1>
<p class="mb-2">
    <x-db.badge :tone="$tones[$task['status']] ?? 'neutral'">{{ $task['status_label'] }}</x-db.badge>
    <span class="ps-muted">
        @if($task['assignee']){{ $task['assignee']['kind'] === 'group' ? 'For' : 'With' }} {{ !empty($task['assignee']['me']) ? 'you' : $task['assignee']['name'] }}@else Nobody has it yet @endif
        · from @if($srcHref)<a href="{{ $srcHref }}">{{ $task['source']['label'] }}</a>@else{{ $task['source']['label'] }}@endif
        @if(in_array($task['source']['kind'], ['request', 'external'], true) && $task['source']['ref'] && !$srcHref) ({{ $task['source']['ref'] }})@endif
        @if($more > 0) <a href="#sources">and {{ $more }} more</a>@endif
    </span>
</p>
@if(session('task_ok'))<x-db.alert tone="success" icon="check2-circle">{{ session('task_ok') }}</x-db.alert>@endif
@if(session('task_error'))<x-db.alert tone="danger" icon="exclamation-triangle">{{ session('task_error') }}</x-db.alert>@endif
{{-- What the people it came from now see (its outcome, set when it closed; their email says the same). --}}
@if(!empty($task['outcome']) && in_array($task['status'], ['done'], true))
    <x-db.alert tone="success" icon="check2-circle"><strong>What you will see:</strong> {{ $task['outcome'] }}@if(!empty($task['outcome_url'])) <a href="{{ \App\Custom\MailText::absolute($task['outcome_url']) }}">See it &rarr;</a>@endif</x-db.alert>
@endif
{{-- The page it will change, while it is open (§4.2): the questions it comes from or waits on show it as "Affects". --}}
@if(!empty($task['affects']) && !in_array($task['status'], ['done', 'dropped'], true))
    <p class="ps-muted mb-2">It will change <a href="{{ $task['affects']['url'] }}">{{ $task['affects']['label'] }}</a>.</p>
@endif
@if($task['body'] !== '')<div class="ps-task-body">{!! nl2br(e($task['body'])) !!}</div>@endif
{{-- Where it comes from (owner, 2026-11-02): each source with what it says, so the task reads
     in its context: the question (the site's own compiled text, as on Questions) and the
     answer or comment in its writer's words (escaped, never markup), with who and when. --}}
@php $withContext = collect($sources)->contains(fn ($x) => !empty($x['context'])); @endphp
@if($more > 0 || $isManager || $withContext)
    <h2 class="h6 mt-3" id="sources">Where it comes from</h2>
    @foreach($sources as $src)
        @php
            $h = \App\Http\Controllers\SiteTasks::siteHref($site['slug'], $src['href']);
            $ctx = $src['context'] ?? [];
            $qHref = !empty($ctx['question']['href']) ? \App\Http\Controllers\SiteTasks::siteHref($site['slug'], $ctx['question']['href']) : null;
        @endphp
        <div class="ps-task-source">
            <p class="mb-1">@if($h)<a href="{{ $h }}">{{ $src['label'] }}</a>@else{{ $src['label'] }}@endif
                @if(in_array($src['kind'], ['request', 'external'], true) && $src['ref'] && !$h) ({{ $src['ref'] }})@endif
                @if($src['made_from'] && $more > 0)<span class="ps-muted"> · made from this</span>@endif
                @if($isManager && !$src['made_from'] && $src['id'] !== null)
                    <form method="post" action="{{ $taskUrl }}" class="d-inline">@csrf
                        <input type="hidden" name="base_updated_at" value="{{ $task['updated_at_raw'] }}">
                        <input type="hidden" name="remove_source" value="{{ (int) $src['id'] }}">
                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm" title="It no longer comes from this">Remove</button>
                    </form>
                @endif
            </p>
            @if(!empty($ctx['question']))
                <div class="ps-task-question">
                    <span class="ps-muted small">@if($qHref)<a href="{{ $qHref }}">Q{{ (int) $ctx['question']['number'] }}</a>@else Q{{ (int) $ctx['question']['number'] }}@endif asked:</span>
                    <div class="ps-q-body">{!! $ctx['question']['html'] !!}</div>
                </div>
            @endif
            @if(!empty($ctx['words']))
                <div class="ps-comment{{ $ctx['words']['hidden'] ? ' ps-comment-hidden' : '' }}">
                    <p class="ps-comment-body">{{ $ctx['words']['body'] }}</p>
                    <div class="ps-comment-meta">
                        <x-db.provenance-mark tier="volunteer" :label="($ctx['words']['kind'] ?? '') === 'answer' ? 'Answer' : 'Comment'" />
                        From {{ $ctx['words']['by'] }}, {{ \App\Custom\DateText::date($ctx['words']['date']) }}. Not reviewed.
                        @if($ctx['words']['hidden'])<x-db.badge tone="warning">Hidden</x-db.badge> Only managers see it.@endif
                        @if(!empty($ctx['words']['private']))<x-db.badge tone="info">Sent privately</x-db.badge> Only the project team sees it, and this task with it.@endif
                    </div>
                </div>
            @endif
        </div>
    @endforeach
@endif
{{-- Waiting on (QUESTIONS-ANSWER-FLOW-PLAN §2 J5): each question this task waits on, where it stands.
     When one gets its first answer or is resolved, this task's assignee and managers are told; a
     PERSON then moves the task, never a rule. --}}
@if($waitsOn)
    <h2 class="h6 mt-3" id="waiting">Waiting on</h2>
    <ul class="ps-task-waiting">
        @foreach($waitsOn as $w)
            @php
                $wq = collect($site['manifest']['questions'] ?? [])->first(fn ($q) => ($q['slug'] ?? '') === ($w['ref'] ?? ''));
                $wn = count($site['comments']['questions'][$w['ref'] ?? ''] ?? []);
            @endphp
            <li>@if($wq && isset($wq['number']))<a href="{{ route('project-site.question', ['project' => $site['slug'], 'number' => (int) $wq['number']]) }}">Q{{ (int) $wq['number'] }}</a>@else{{ $w['label'] }}@endif
                <span class="ps-muted">· {{ !empty($wq['resolved']) ? 'Resolved' : ($wn ? $wn . ' ' . \Illuminate\Support\Str::plural('answer', $wn) : 'No answers yet') }}</span>
                @if($isManager && $w['id'] !== null)
                    <form method="post" action="{{ $taskUrl }}" class="d-inline">@csrf
                        <input type="hidden" name="base_updated_at" value="{{ $task['updated_at_raw'] }}">
                        <input type="hidden" name="remove_source" value="{{ (int) $w['id'] }}">
                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm" title="It no longer waits on this question">Remove</button>
                    </form>
                @endif
            </li>
        @endforeach
    </ul>
@endif
@if($task['links'])
    <h2 class="h6 mt-3">Links</h2>
    <ul class="ps-task-links">
        @foreach($task['links'] as $ln)
            <li>{{ $ln['kind'] === 'pr' ? 'Pull request' : 'Claude session' }}:
                @if($ln['href'])<a href="{{ $ln['href'] }}"@if($ln['kind'] === 'pr') rel="nofollow noopener" target="_blank"@endif>{{ $ln['ref'] }}</a>@else{{ $ln['ref'] }}@endif
                @if($isManager)
                    <form method="post" action="{{ $taskUrl }}" class="d-inline">@csrf
                        <input type="hidden" name="base_updated_at" value="{{ $task['updated_at_raw'] }}">
                        <input type="hidden" name="remove_link" value="{{ $ln['ref'] }}">
                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm" title="Remove this link">Remove</button>
                    </form>
                @endif
            </li>
        @endforeach
    </ul>
@endif

@if($isManager)
    <x-db.card class="mt-3">
        <div class="db-card-title">Change this task</div>
        <form method="post" action="{{ $taskUrl }}" class="ps-task-form">
            @csrf
            <input type="hidden" name="base_updated_at" value="{{ $task['updated_at_raw'] }}">
            <div class="row g-2">
                <div class="col-md-6">
                    <label class="form-label" for="t-status">Status</label>
                    <select class="form-select" id="t-status" name="status">
                        @foreach($statuses as $k => $label)<option value="{{ $k }}" @selected(old('status', $task['status']) === $k)>{{ $label }}</option>@endforeach
                    </select>
                </div>
                <div class="col-md-6">
                    <label class="form-label" for="t-assignee">Who has it</label>
                    <select class="form-select" id="t-assignee" name="assignee">
                        <option value="">Nobody yet</option>
                        @php $known = false; @endphp
                        @foreach(($assignees['groups'] ?? []) as $g)
                            @php $v = 'group:' . $g['id']; $known = $known || $v === $current; @endphp
                            <option value="{{ $v }}" @selected($v === $current)>{{ $g['name'] }} (group)</option>
                        @endforeach
                        @foreach(($assignees['people'] ?? []) as $p)
                            @php $v = 'person:' . $p['id']; $known = $known || $v === $current; @endphp
                            <option value="{{ $v }}" @selected($v === $current)>{{ $p['name'] }}</option>
                        @endforeach
                        {{-- The current assignee is always an option, so a save never unassigns by accident
                             (template v1.13.1). --}}
                        @if($current !== '' && !$known)<option value="{{ $current }}" selected>{{ $task['assignee']['name'] }} (no longer active)</option>@endif
                    </select>
                </div>
                <div class="col-12">
                    <label class="form-label" for="t-note">Note <span class="ps-muted">(needed for Done and Dropped: what was done, and the evidence)</span></label>
                    <textarea class="form-control" id="t-note" name="note" rows="2" maxlength="2000" aria-describedby="t-note-help">{{ old('note') }}</textarea>
                    <div class="form-text" id="t-note-help">For the project: what changed, where, how it was checked. Start with "Merged into T8:" or "No change needed:" when that is what happened.</div>
                </div>
                {{-- What the people it came from will see (sitetasks.WRITING; their email reads these, never the note). --}}
                <div class="col-md-7">
                    <label class="form-label" for="t-outcome">What they will see <span class="ps-muted">(when Done)</span></label>
                    <input class="form-control" id="t-outcome" name="outcome" maxlength="240" value="{{ old('outcome', $task['outcome'] ?? '') }}" aria-describedby="t-outcome-help">
                    <div class="form-text" id="t-outcome-help">One sentence to the people whose answers led here, e.g. "Title pages show the published pay band beside the range actually paid." No PR numbers or shorthand.</div>
                </div>
                <div class="col-md-5">
                    <label class="form-label" for="t-outcome-url">The page it changes</label>
                    <input class="form-control" id="t-outcome-url" name="outcome_url" maxlength="500" placeholder="/t/56058/overview" value="{{ old('outcome_url', $task['outcome_url'] ?? '') }}">
                </div>
                <div class="col-md-5">
                    <label class="form-label" for="t-src-kind">It also comes from, or waits on</label>
                    <select class="form-select" id="t-src-kind" name="add_source_kind">
                        @foreach($sourceKinds as $k => $label)<option value="{{ $k }}" @selected(old('add_source_kind', 'answer') === $k)>{{ $label }}</option>@endforeach
                    </select>
                </div>
                <div class="col-md-7">
                    <label class="form-label" for="t-src-ref">Which one <span class="ps-muted">(leave empty to add none)</span></label>
                    <input class="form-control" id="t-src-ref" name="add_source_ref" maxlength="500" value="{{ old('add_source_ref') }}">
                </div>
                <div class="col-12">
                    <div class="form-check">
                        <input class="form-check-input" type="checkbox" value="1" id="t-narrow" name="confirm_narrow">
                        <label class="form-check-label ps-muted" for="t-narrow">If that source is for the project's members only, make this task members-only too (a task is as private as its most private source)</label>
                    </div>
                </div>
                <div class="col-12">
                    <label class="form-label" for="t-links">Add links <span class="ps-muted">(a pull request, owner/repo#12 or its URL; or a Claude session, local_…)</span></label>
                    <input class="form-control" id="t-links" name="add_links" value="{{ old('add_links') }}">
                </div>
                <div class="col-12">
                    <details>
                        <summary class="ps-muted">Edit the title and description</summary>
                        <label class="form-label mt-2" for="t-title">Title</label>
                        <input class="form-control" id="t-title" name="title" maxlength="200" required value="{{ old('title', $task['title']) }}" aria-describedby="t-title-help">
                        <div class="form-text" id="t-title-help">@include('project-site._task-title-help')</div>
                        <label class="form-label mt-2" for="t-body">Description</label>
                        <textarea class="form-control" id="t-body" name="body" rows="4" maxlength="8000">{{ old('body', $task['body']) }}</textarea>
                    </details>
                </div>
            </div>
            <button type="submit" class="db-btn db-btn-primary db-btn-sm mt-2">Save</button>
        </form>
    </x-db.card>
@endif

<h2 class="h5 mt-4" id="comments">History and comments</h2>
@foreach($task['events'] as $e)
    @if($e['kind'] === 'comment')
        <div class="ps-comment{{ $e['hidden'] ? ' ps-comment-hidden' : '' }}" id="c{{ (int) $e['id'] }}">
            <p class="ps-comment-body">{{ $e['note'] }}</p>
            <div class="ps-comment-meta">
                <x-db.provenance-mark tier="volunteer" label="Comment" />
                From {{ $e['by'] }}, {{ \App\Custom\DateText::date($e['at']) }}.
                @if($e['hidden'])<x-db.badge tone="warning">Hidden</x-db.badge> Only managers see it.@endif
                @if($isManager && !$e['hidden'])
                    <form method="post" action="{{ route('project-site.task.comment.hide', ['project' => $site['slug'], 'number' => $task['number'], 'id' => $e['id']]) }}" class="d-inline">@csrf
                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Hide</button></form>
                @endif
            </div>
        </div>
    @else
        <p class="ps-task-event small mb-1">
            <span class="ps-muted">{{ \App\Custom\DateText::date($e['at']) }}</span>
            {{ $e['by'] }} {{ $verbs[$e['kind']] ?? $e['kind'] }}@if($e['kind'] === 'status' || $e['kind'] === 'created') {{ $e['kind'] === 'created' ? 'as' : 'to' }} <strong>{{ $e['to_label'] }}</strong>@elseif($e['kind'] === 'assignee') to {{ $e['to_label'] ?? 'nobody' }}@elseif($e['kind'] === 'link') {{ $e['to'] ? 'added ' . $e['to'] : 'removed ' . $e['from'] }}@elseif($e['kind'] === 'source'): {{ $e['to'] ? 'added ' . $e['to_label'] : 'removed ' . $e['from_label'] }}@endif.
            @if($e['note'] && $e['kind'] !== 'created')<br><span class="ps-task-note">{{ $e['note'] }}</span>@endif
        </p>
    @endif
@endforeach
@if(!empty($viewer['may_comment']))
    <form method="post" action="{{ route('project-site.task.comment', ['project' => $site['slug'], 'number' => $task['number']]) }}" class="ps-comment-form mt-3">
        @csrf
        <label class="form-label ps-muted" for="t-comment">Your comment</label>
        <textarea class="form-control" rows="3" maxlength="2000" required name="body" id="t-comment">{{ old('body') }}</textarea>
        <div class="d-flex flex-wrap gap-2 align-items-center mt-2">
            <button type="submit" class="btn btn-sm btn-outline-primary">Post comment</button>
            <span class="ps-muted">Only people who can read this task see it. Managers may hide it.</span>
        </div>
    </form>
@else
    <p class="ps-muted mt-3">The project's members comment on its tasks.</p>
@endif
@endsection
