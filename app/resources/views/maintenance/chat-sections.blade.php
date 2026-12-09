@extends('layout')

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Databook Ops › Chat sections (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P3).
     What Ask Databook answers today and what may come next. The sections are
     api/seed/chat_sections.json (a live section's tools pinned to agent/scope.py),
     served by modules/chattools; each links its part of the adding-a-section document. --}}
@php
    $docHref = fn ($anchor) => route('project-site.document', ['project' => \App\Custom\ProjectSites::OPS, 'doc' => 'adding-a-section']) . '#' . $anchor;
    $by = ['live' => [], 'proposed' => [], 'out' => []];
    foreach ($sections as $s)
        $by[$s['state']][] = $s;
@endphp
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
    <div class="db-eyebrow">Databook Ops</div>
    <h1 class="mb-1">Chat sections</h1>
    <p class="db-page-lead">Ask Databook answers with Databook's <a href="{{ route('maintenance.mcp-tools') }}">MCP tools</a>.
        Each section is a set of them, with rules for what the chat may say and test questions that check it. Since
        December 2026 every section is on by default; an admin can switch one tool off, and tools that write or name
        City employees are never offered. Test questions check each tool; they no longer hold a section back.</p>

    @if (!$available)
        <x-db.alert tone="warning">The chat's sections could not be read just now. Try again in a few minutes.</x-db.alert>
    @else
        <h2 class="h4 mt-4">Live</h2>
        @foreach ($by['live'] as $s)
            <x-db.card class="mb-3">
                <div class="db-card-title">{{ $s['name'] }} <x-db.badge tone="success">live</x-db.badge></div>
                @if (!empty($s['note']))<p class="mb-2">{{ $s['note'] }}</p>@endif
                <details>
                    <summary>{{ count($s['tools']) }} tools offered</summary>
                    <ul class="mb-0 mt-2">
                        @foreach ($s['tools'] as $t)
                            <li>
                                @if ($t['server'] === 'databook')
                                    <a class="db-mono" href="{{ route('maintenance.mcp-tools') }}#tool-{{ $t['name'] }}">{{ $t['name'] }}</a>
                                @else
                                    <span class="db-mono">{{ $t['name'] }}</span> <span class="db-meta">&middot; {{ $t['server'] }}</span>
                                @endif
                            </li>
                        @endforeach
                    </ul>
                </details>
            </x-db.card>
        @endforeach

        @if ($by['proposed'])
        <h2 class="h4 mt-4">Proposed</h2>
        <p class="db-meta">Each links its part of <a href="{{ $docHref('adding') }}">adding a section</a>.</p>
        <ol>
            @foreach ($by['proposed'] as $s)
                <li><a href="{{ $docHref($s['doc']) }}">{{ $s['name'] }}</a></li>
            @endforeach
        </ol>
        @endif

        @if ($by['out'])
            <h2 class="h4 mt-4">Kept out</h2>
            <ul>
                @foreach ($by['out'] as $s)
                    <li><a href="{{ $docHref($s['doc']) }}">{{ $s['name'] }}</a>@if (!empty($s['note'])) <span class="db-meta">&middot; {{ $s['note'] }}</span>@endif</li>
                @endforeach
            </ul>
        @endif
    @endif
</div>
@endsection
