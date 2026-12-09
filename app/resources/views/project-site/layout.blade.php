@extends('layout')
{{-- A project site's page (App\Http\Controllers\ProjectSite; docs/PROJECT-SITES-PLAN.md):
     the head, then project-site/_frame (the same frame the project's artifacts render
     in). Pages fill `ps-content`. $site is the api's payload
     (api/modules/projectsites.for_viewer); $frame is ProjectSite::frame. --}}

@section('head')
    {{-- Each page its own (SEO review 2026-12-03: every page of a site carried the site's tagline alone):
         a document's own summary where it has one, else the page's name before the tagline. --}}
    @php $psHere = trim((string) ($frame['here'] ?? '')); $psSummary = trim((string) ($doc['summary'] ?? $doc['description'] ?? '')); @endphp
    <meta name="description" content="{{ $psSummary !== '' ? $psSummary : ($psHere !== '' && $psHere !== ($site['name'] ?? '') ? $psHere . ' — ' . $site['tagline'] : $site['tagline']) }}" />
    {{-- Decision 19: out of search engines while any sample document remains. --}}
    {{-- A private site (phase 5) is never indexed, and has no public manifest to point at. --}}
    @if(($site['noindex'] ?? true) || !empty($site['preview']) || !empty($site['private']))<meta name="robots" content="noindex, nofollow" />@endif
    @if(empty($site['private']))<link rel="alternate" type="application/json" href="{{ route('project-site.manifest', ['project' => $site['slug']]) }}" />@endif
@endsection

@section('menubar')
    @include('sub.menubar')
@endsection

@section('content')
{{-- The frame straight in the base layout's container, as the artifacts are (no second
     inner_container/container: it moved every site page 12px in from the analysis pages). --}}
@include('project-site._frame', ['f' => $frame, 'yieldName' => 'ps-content', 'sideActive' => $active])
@endsection
