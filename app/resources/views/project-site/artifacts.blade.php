@extends('project-site.layout')
@section('ps-content')
<h1>Artifacts</h1>
{{-- D2: the site's artifact pages this viewer may see (ProjectSite::artifacts). --}}
@if (empty($items))
<x-db.empty>No artifacts yet. Tables and documents the project's managers save from Ask Databook will be listed here.</x-db.empty>
@else
<ul class="ps-artifact-list">
    @foreach ($items as $it)
        @php $itMeta = $it['kind'] . ' · version ' . $it['version'] . ($it['status'] === 'members' ? ' · members only' : ($it['status'] === 'draft' ? ' · draft' : '')); @endphp
        <li><a href="{{ $it['href'] }}">{{ $it['title'] }}</a> <span class="ps-muted small">{{ $itMeta }}</span></li>
    @endforeach
</ul>
@endif
@endsection
