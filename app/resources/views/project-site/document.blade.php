@extends('project-site.layout')
@section('ps-content')
{{-- A document (and About): the text and its comments on the left; on the right, the
     site's documents and where things stand (owner, 2026-10-14), kept in view while the
     text scrolls. Below 1200px the rail follows the text. A preview has no rail. --}}
@php
    $here = $doc['slug'] ?? null;
    $isAbout = ($active ?? '') === 'about';
@endphp
<div class="{{ isset($rail) ? 'ps-doc-layout' : '' }}">
<article class="ps-doc mt-3">
    @include('project-site._status-banner', ['status' => $doc['status'] ?? 'published', 'what' => 'document'])
    @if(!empty($doc['sample']))
        <x-db.alert tone="warning" icon="cone-striped"><strong>Sample content.</strong> Written to build this site, not a finding.</x-db.alert>
    @endif
    @if(($doc['type'] ?? '') === 'decision' && !empty($doc['date']))
        <x-db.eyebrow>Decision · {{ \App\Custom\DateText::date($doc['date']) }}</x-db.eyebrow>
    @endif
    {{-- The compiled fragment, as the api serves it to this viewer: members-only
         questions already removed and links pointed inside the project. --}}
    <div class="db-prose ps-prose">{!! $html !!}</div>
    @unless(!empty($site['preview']))
    <section id="comments" class="mt-4">
        <h2 class="h6">Comments</h2>
        @include('project-site._comments', ['site' => $site, 'kind' => 'document', 'target' => $doc['slug'],
            'items' => $comments, 'back' => \App\Custom\ProjectSites::url($site['slug'], ($isAbout ? 'about' : $doc['slug']) . '#comments'), 'me' => $me ?? null])
    </section>
    <p class="ps-muted mt-4"><a href="{{ route('project-site.markdown', ['project' => $site['slug'], 'doc' => $doc['slug']]) }}">This page as markdown</a></p>
    @endunless
</article>

@isset($rail)
    @php $c = $rail['counts']; @endphp
    <aside class="ps-rail" aria-label="{{ $site['name'] }}: documents and where things stand">
        <nav class="ps-rail-card" aria-label="Documents">
            <x-db.eyebrow>Documents</x-db.eyebrow>
            <ul class="ps-rail-docs">
                @foreach($rail['documents'] as $d)
                    <li>
                        @if($d['slug'] === $here)
                            <span class="is-current" aria-current="page">{{ $d['title'] }}</span>
                        @else
                            <a href="{{ route('project-site.document', ['project' => $site['slug'], 'doc' => $d['slug']]) }}">{{ $d['title'] }}</a>
                        @endif
                        @if(!empty($d['sample']))<x-db.badge tone="warning">Sample</x-db.badge>@endif
                        @if(($d['status'] ?? '') === 'members')<i class="bi bi-lock" title="Members only" aria-label="Members only"></i>@endif
                    </li>
                @endforeach
            </ul>
            @if($rail['decisions'])
                <a class="ps-rail-more" href="{{ route('project-site.activity', ['project' => $site['slug'], 'type' => 'decisions']) }}">{{ $rail['decisions'] }} {{ \Illuminate\Support\Str::plural('decision', $rail['decisions']) }} &rarr;</a>
            @endif
        </nav>
        {{-- id="status": About's anchor for this since before the rail; links to it still land here. --}}
        <section id="status" class="ps-rail-card" aria-label="Where things stand">
            <x-db.eyebrow>Where things stand</x-db.eyebrow>
            <dl class="ps-rail-stats">
                <div><dt>Open questions</dt><dd><a href="{{ route('project-site.questions', ['project' => $site['slug']]) }}">{{ $c['open'] ?? 0 }}</a></dd></div>
                <div><dt>Resolved questions</dt><dd>{{ $c['resolved'] ?? 0 }}</dd></div>
                <div><dt>Documents</dt><dd>{{ count($rail['documents']) }}</dd></div>
                <div><dt>Decisions</dt><dd>{{ $rail['decisions'] }}</dd></div>
            </dl>
            <p class="ps-rail-note">Counted from the published version of this site, not typed.</p>
        </section>
    </aside>
@endisset
</div>
@endsection
