@extends('project-site.layout')
@section('ps-content')
{{-- Tasks (docs/SITE-TASKS-PLAN.md; App\Http\Controllers\SiteTasks): the work this site's
     questions, answers and decisions created, and where each stands. The api sends only
     the tasks this reader may see (one read rule); a task's text is escaped, never markup. --}}
@php
    $root = route('project-site.tasks', ['project' => $site['slug']]);
    $url = fn (array $q) => $root . (($q = array_filter($q)) ? '?' . http_build_query($q) : '');
    $filters = ['active' => 'Not done', 'idea' => 'Idea', 'open' => 'Open', 'in_progress' => 'In Progress',
                'review' => 'Review', 'done' => 'Done', 'dropped' => 'Dropped', 'all' => 'All'];
    $tones = \App\Http\Controllers\SiteTasks::STATUS_TONES;
@endphp
<div class="d-flex flex-wrap align-items-baseline justify-content-between gap-2">
    <h1>Tasks</h1>
    @if(!empty($viewer['manager']))
        <a href="{{ route('project-site.task.new', ['project' => $site['slug']]) }}" class="db-btn db-btn-primary db-btn-sm"><x-db.icon name="plus-lg" /> New task</a>
    @endif
</div>
<p class="db-page-lead">The work this site's questions, answers and decisions created: who has it, where it stands, and what was done.
    Anyone signed in can read them; the project's members comment, and its managers keep them up to date.</p>
@include('project-site._task-notices', ['notices' => $taskNotices ?? null])
<nav class="ps-filter" aria-label="Show tasks by status">
    @foreach($filters as $key => $label)
        <a href="{{ $url(['status' => $key === 'active' ? null : $key, 'mine' => $mine ? 1 : null]) }}" class="ps-filter-link{{ $status === $key ? ' is-active' : '' }}"@if($status === $key) aria-current="true"@endif>{{ $label }}</a>
    @endforeach
    <a href="{{ $url(['status' => $status === 'active' ? null : $status, 'mine' => $mine ? null : 1]) }}" class="ps-filter-link{{ $mine ? ' is-active' : '' }}"@if($mine) aria-current="true"@endif>Assigned to you</a>
</nav>
@if($question)
    <p class="ps-muted">From {{ $question }} only. <a href="{{ $url(['status' => $status === 'active' ? null : $status]) }}">Show every task</a></p>
@endif
@forelse($tasks as $t)
    <div class="ps-task">
        <div class="ps-task-head">
            <a href="{{ route('project-site.task', ['project' => $site['slug'], 'number' => $t['number']]) }}" class="ps-task-num">{{ $t['ref'] }}</a>
            <a href="{{ route('project-site.task', ['project' => $site['slug'], 'number' => $t['number']]) }}" class="ps-task-title">{{ $t['title'] }}</a>
            <x-db.badge :tone="$tones[$t['status']] ?? 'neutral'">{{ $t['status_label'] }}</x-db.badge>
        </div>
        <p class="ps-muted small mb-0">
            @if($t['assignee']){{ $t['assignee']['kind'] === 'group' ? 'For' : 'With' }} {{ !empty($t['assignee']['me']) ? 'you' : $t['assignee']['name'] }} · @else Nobody yet · @endif
            From
            @if($href = \App\Http\Controllers\SiteTasks::siteHref($site['slug'], $t['source']['href']))<a href="{{ $href }}">{{ $t['source']['label'] }}</a>@else{{ $t['source']['label'] }}@endif
            @if(count($t['sources'] ?? []) > 1) and {{ count($t['sources']) - 1 }} more @endif
            · updated {{ \App\Custom\DateText::date($t['updated_at']) }}
        </p>
    </div>
@empty
    <x-db.empty>{{ $mine ? 'Nothing is assigned to you here.' : ($status === 'active' ? 'No open tasks.' : 'No tasks of this kind.') }}</x-db.empty>
@endforelse
@endsection
