@extends('layouts.workspace')
{{-- A missing page inside the Workspace (design review 2026-12-03, m20; errors/404 picks it): the Workspace row
     stays, and the way back is the Feed, not the site's home. --}}
@php $pagetitle = 'Page not found'; @endphp

@section('content')
<x-db.workspace width="720px">
    <h1 class="db-my-welcome">Page not found</h1>
    <p class="db-page-lead">This page isn't in your workspace. It may have moved, or the place, project or item it named was removed.</p>
    <div class="d-flex flex-wrap gap-2 mb-3">
        <a href="{{ route('my.dashboard') }}" class="db-btn db-btn-primary"><i class="bi bi-arrow-left me-1" aria-hidden="true"></i>Your feed</a>
        <a href="{{ route('my.places') }}" class="db-btn db-btn-outline">Places</a>
        <a href="{{ route('my.tasks') }}" class="db-btn db-btn-outline">Tasks</a>
    </div>
    <form class="db-search" action="{{ route('search') }}" method="get" role="search">
        <i class="bi bi-search" aria-hidden="true"></i>
        <input type="search" name="q" placeholder="Search Databook…" aria-label="Search Databook">
    </form>
</x-db.workspace>
@endsection
