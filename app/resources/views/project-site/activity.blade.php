@extends('project-site.layout')
@section('ps-content')
{{-- Activity (owner, 2026-10-13): everything that happened on the site, newest first,
     filterable by type. Decisions live here (the Decisions page 301s to ?type=decisions).
     Built by ProjectSite::activityEvents; a commenter's text is escaped, never markup. --}}
@php $types = $types ?? \App\Http\Controllers\ProjectSite::ACTIVITY_TYPES; $root = route('project-site.activity', ['project' => $site['slug']]); @endphp
<h1>Activity</h1>
<p class="db-page-lead">What happened on this site, newest first: decisions, questions asked{{ isset($types['posts']) ? ', posts' : '' }}, answers and comments{{ isset($types['tasks']) ? ', tasks' : '' }}, and new versions.</p>
<nav class="ps-filter" aria-label="Show activity of one type">
    <a href="{{ $root }}" class="ps-filter-link{{ $type === '' ? ' is-active' : '' }}"@if($type === '') aria-current="true"@endif>All <span class="ps-filter-n">{{ $total }}</span></a>
    @foreach($types as $key => $label)
        <a href="{{ $root }}?type={{ $key }}" class="ps-filter-link{{ $type === $key ? ' is-active' : '' }}"@if($type === $key) aria-current="true"@endif>{{ $label }} <span class="ps-filter-n">{{ $counts[$key] ?? 0 }}</span></a>
    @endforeach
</nav>
@forelse($events as $e)
    <div class="ps-event ps-event-{{ $e['type'] }}">
        <div class="ps-event-head">
            <span class="ps-event-type">{{ $types[$e['type']] ?? $e['type'] }}</span>
            <span class="ps-muted">{{ \App\Custom\DateText::date($e['date']) }}</span>
            @if($e['tag'])<x-db.badge>{{ $e['tag'] }}</x-db.badge>@endif
        </div>
        @if($e['href'])
            <a href="{{ $e['href'] }}" class="ps-event-title">{{ $e['title'] }}</a>
        @else
            <span class="ps-event-title">{{ $e['title'] }}</span>
        @endif
        @if($e['meta'])<p class="ps-event-meta">{{ $e['meta'] }}</p>@endif
    </div>
@empty
    <x-db.empty>{{ $type === '' ? 'Nothing has happened here yet.' : 'Nothing of this type yet.' }}</x-db.empty>
@endforelse
@endsection
