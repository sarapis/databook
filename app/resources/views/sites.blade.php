@extends('layout')
{{-- /sites (App\Http\Controllers\ProjectsIndex): the Projects area's own page, every project
     site the reader may open. Every value from the api renders escaped. --}}
@section('head')
    <meta name="description" content="Databook's projects: each has its own site with what it made, its documents, the questions it's asking and what it decided." />
@endsection

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
<div class="inner_container">
<div class="container">
    {{-- The menu's top-level pages lead the same way (owner, 2026-11-13): <x-db.page-head>. --}}
    <x-db.page-head title="Projects" description="Each project has its own site: what it made, its documents, the questions it's asking and what it decided. Anyone can read them." :trail="[]" />

    @if ($unavailable)
        <x-db.alert tone="warning" icon="exclamation-triangle">The projects could not be loaded just now. Please try again shortly.</x-db.alert>
    @elseif (!$sites)
        <x-db.empty>No project has published a site yet.</x-db.empty>
    @else
        <div class="row">
            @foreach ($sites as $slug => $s)
                <div class="col-md-6 col-lg-4 mb-3">
                    <x-db.project-card :slug="$slug" :site="$s" />
                </div>
            @endforeach
        </div>
    @endif

    {{-- The way to take part, to everyone: the open questions across the projects (when the
         api counted any) and where people answer them. --}}
    <aside class="db-projects-ask" aria-label="Take part">
        <div>
            <p class="db-projects-ask-title">@if ($openTotal){{ number_format($openTotal) }} open {{ \Illuminate\Support\Str::plural('question', $openTotal) }} across the projects @else Take part @endif</p>
            <p>Databook Workspace is where people answer a project's questions and do its research.</p>
        </div>
        <x-db.button variant="outline" :href="route('workspace')">@if ($signedIn) Answer a question @else Open the Workspace @endif <i class="bi bi-arrow-right" aria-hidden="true"></i></x-db.button>
    </aside>
</div>
</div>
@endsection
