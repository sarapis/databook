@extends('project-site.layout')
@section('ps-content')
{{-- An artifact page (design study 2026-11-21, D2): the site's own copy of one version of a saved
     Ask Databook artifact, drawn by the shared page's parts (shared/part) from its body, never as
     HTML. Needs: $pageItem (the menu entry), $shown (App\Custom\SharedPage::fromApi). --}}
@include('project-site._status-banner', ['status' => $pageItem['status'] ?? 'public', 'what' => 'page'])
<h1>{{ $pageItem['title'] ?? $shown['title'] }}</h1>
@php $made = 'Made by ' . $shown['byline'] . ' with Ask Databook' . ($shown['date'] ? ' · version of ' . $shown['date'] : ''); @endphp
<p class="ps-muted small">{{ $made }}</p>
@if ($frame['canEdit'] ?? false)
    {{-- D3 (owner decision 3): its maker changes it in Ask Databook; another manager copies it to edit. --}}
    <div class="ps-artifact-edit mb-2">
        @if ($mineId ?? null)
            <a class="db-btn db-btn-outline db-btn-sm" href="{{ route('ask.artifact', ['artifact' => $mineId]) }}"><i class="bi bi-pencil-square" aria-hidden="true"></i> Change it in your Artifacts</a>
        @else
            <form method="post" action="{{ route('project-site.artifact.copy', ['project' => $site['slug'], 'sha' => $pageItem['artifact']['sha256']]) }}" class="d-inline">
                @csrf
                <input type="hidden" name="slug" value="{{ $pageItem['slug'] }}">
                <button type="submit" class="db-btn db-btn-outline db-btn-sm"><i class="bi bi-copy" aria-hidden="true"></i> Make a copy to edit</button>
            </form>
        @endif
        <span class="ps-muted small">Then <a href="{{ route('my.project.site', ['project' => $site['slug'], 'tab' => 'menu']) }}#row-{{ $pageItem['slug'] }}">Manage site &rsaquo; Menu</a> updates this page with it.</span>
    </div>
@endif
@if (session('psError'))<x-db.alert tone="danger" icon="exclamation-circle" class="mb-2">{{ session('psError') }}</x-db.alert>@endif
@if ($shown['kind'] === 'table')
    @include('shared.part', ['part' => $shown['part']])
@else
    @include('shared._doc', ['shown' => $shown])
@endif
@endsection
