@extends('project-site.layout')
@section('ps-content')
{{-- A new task (docs/SITE-TASKS-PLAN.md; managers: SiteTasks::create asks the api who it may be
     assigned to, which only a manager may read). "Make a task" on a question opens this with
     the question as its source. The api checks the source exists and that you can see it. --}}
@php
    $sources = ['question' => 'A question (Q4)', 'answer' => 'An answer (its number)', 'decision' => 'A decision (its page, with #section)',
                'comment' => 'A comment (its number)', 'request' => 'A request (who asked)', 'external' => 'Something outside the site (a URL or a few words)'];
@endphp
<p class="ps-muted mb-1"><a href="{{ route('project-site.tasks', ['project' => $site['slug']]) }}">&larr; Tasks</a></p>
<h1>New task</h1>
@if(session('task_error'))<x-db.alert tone="danger" icon="exclamation-triangle">{{ session('task_error') }}</x-db.alert>@endif
<form method="post" action="{{ route('project-site.task.store', ['project' => $site['slug']]) }}" class="ps-task-form">
    @csrf
    <div class="row g-2">
        <div class="col-12">
            <label class="form-label" for="t-title">Title</label>
            <input class="form-control" id="t-title" name="title" maxlength="200" required value="{{ old('title') }}" aria-describedby="t-title-help">
            <div class="form-text" id="t-title-help">@include('project-site._task-title-help')</div>
        </div>
        <div class="col-12">
            <label class="form-label" for="t-body">Description <span class="ps-muted">(optional)</span></label>
            <textarea class="form-control" id="t-body" name="body" rows="4" maxlength="8000" aria-describedby="t-body-help">{{ old('body') }}</textarea>
            <div class="form-text" id="t-body-help">What was asked, then what done looks like, then any open questions. The people it came from read this page.</div>
        </div>
        <div class="col-md-6">
            <label class="form-label" for="t-source">Where it came from</label>
            <select class="form-select" id="t-source" name="source">
                @foreach($sources as $k => $label)<option value="{{ $k }}" @selected(old('source', $source) === $k)>{{ $label }}</option>@endforeach
            </select>
        </div>
        <div class="col-md-6">
            <label class="form-label" for="t-ref">Which one</label>
            <input class="form-control" id="t-ref" name="ref" maxlength="500" value="{{ old('ref', $ref) }}" placeholder="Q4">
        </div>
        <div class="col-md-6">
            <label class="form-label" for="t-status">Status</label>
            <select class="form-select" id="t-status" name="status">
                @foreach(['idea' => 'Idea', 'open' => 'Open', 'in_progress' => 'In Progress', 'review' => 'Review'] as $k => $label)
                    <option value="{{ $k }}" @selected(old('status', 'open') === $k)>{{ $label }}</option>
                @endforeach
            </select>
        </div>
        <div class="col-md-6">
            <label class="form-label" for="t-assignee">Who has it</label>
            <select class="form-select" id="t-assignee" name="assignee">
                <option value="">Nobody yet</option>
                @foreach(($assignees['groups'] ?? []) as $g)<option value="group:{{ $g['id'] }}" @selected(old('assignee') === 'group:' . $g['id'])>{{ $g['name'] }} (group)</option>@endforeach
                @foreach(($assignees['people'] ?? []) as $p)<option value="person:{{ $p['id'] }}" @selected(old('assignee') === 'person:' . $p['id'])>{{ $p['name'] }}</option>@endforeach
            </select>
        </div>
        <div class="col-12">
            <label class="form-label" for="t-links">Links <span class="ps-muted">(optional: a pull request, owner/repo#12 or its URL; or a Claude session, local_…)</span></label>
            <input class="form-control" id="t-links" name="links" value="{{ old('links') }}">
        </div>
    </div>
    <button type="submit" class="db-btn db-btn-primary mt-3">Make the task</button>
</form>
@endsection
