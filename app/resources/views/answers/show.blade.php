@extends('layout')

@section('menubar')
    @include('sub.menubar', ['active' => 'about'])
@endsection

@section('content')
@php
    $kindLabel = [
        'city-file' => 'City file',
        'checkbook-pages' => 'Checkbook pages',
        'pages' => 'Fetched pages',
        'no-file-hash' => 'City dataset, file not hashed',
        'derived' => 'Built by Databook',
        'external' => 'External catalogue',
        'web' => 'Web page (not City data)',
    ];
    $pinLabel = [
        'pinned' => 'kept',
        'already-pinned' => 'kept',
        'not-in-buffer' => 'fetched before the archive existed',
        'archive-off' => 'archive off',
        'error' => 'not kept (error)',
    ];
    // Filed by the MCP tool file_answer from someone's own AI tool (api: source).
    $ownTool = ($rec['source'] ?? '') === 'own-ai-tool';
    $created = $rec['created_at'] ?? '';
    $createdLabel = \App\Custom\DateText::dateTime($created) ?? $created;
@endphp
<div class="inner_container">
    <div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5); max-width: 960px;">
        @if($ownTool)
            <p class="db-eyebrow">Answer #{{ $rec['id'] }} &middot; filed from the asker's own AI tool &middot; {{ $rec['model'] ?? '' }} &middot; {{ $createdLabel }}</p>
        @else
            <p class="db-eyebrow">Civic-AI answer #{{ $rec['id'] }} &middot; {{ $rec['model'] ?? '' }} &middot; {{ $createdLabel }}</p>
        @endif
        @if(session('status') === 'published')
            <p class="db-text-muted" role="status"><i class="bi bi-globe" aria-hidden="true"></i> Published: anyone with the link can read this answer now.</p>
        @elseif(!empty($private))
            <div class="db-ask-notice">
                <p><i class="bi bi-lock" aria-hidden="true"></i> Private: only you can see this answer.</p>
                @if(!empty($rec['mine']))
                    <form method="POST" action="{{ route('answers.publish', ['id' => (int) $rec['id']]) }}">
                        @csrf
                        <button type="submit" class="btn btn-sm btn-outline-secondary">Publish this answer</button>
                        <span class="db-text-muted">Anyone with the link can then read it, with the sources it rested on.</span>
                    </form>
                @endif
            </div>
        @endif
        <h1 class="h3">{{ $rec['question'] ?? '' }}</h1>
        @if($ownTool)
            <p class="text-muted small" style="margin-top: var(--db-space-2);">
                <i class="bi bi-patch-check" aria-hidden="true"></i>
                Written by the asker's own AI tool through Databook's MCP server, not by Databook.
                Databook checked every figure in it against what its tools returned in that session
                and removed any sentence carrying a figure none returned; the sources below are the
                tools it used. <a href="{{ url('/mcp') }}">How this works</a>
            </p>
        @endif
        @if(!empty($rec['mine']) && !empty($rec['removed']))
            <details class="small" style="margin-top: var(--db-space-2);">
                <summary>{{ count($rec['removed']) }} sentence(s) removed by the figure check (only you see this list)</summary>
                <ul class="mb-0">
                    @foreach($rec['removed'] as $r)
                        <li>{{ is_array($r) ? ($r[0] ?? '') : $r }} @if(is_array($r) && !empty($r[1]))<span class="text-muted">(not found: {{ implode(', ', (array) $r[1]) }})</span>@endif</li>
                    @endforeach
                </ul>
            </details>
        @endif

        <div class="db-card" style="margin-top: var(--db-space-3);">
            <div class="db-card-body">{!! $answerHtml !!}</div>
        </div>

        <h2 class="h5" style="margin-top: var(--db-space-4);">What this answer rests on</h2>
        <p class="text-muted small">
            Each source the agent's tools read. A City file is named by the SHA-256 of the exact bytes the City served;
            where it is kept, you can download those bytes and check the hash yourself.
        </p>
        <table class="table db-table">
            <thead><tr><th>Source</th><th>Kind</th><th>Evidence</th></tr></thead>
            <tbody>
            @foreach(($rec['evidence'] ?? []) as $e)
                <tr>
                    <td><code>{{ $e['source'] ?? '' }}</code></td>
                    <td>{{ $kindLabel[$e['kind'] ?? ''] ?? ($e['kind'] ?? '') }}</td>
                    <td class="small">
                        @if(($e['kind'] ?? '') === 'pages')
                            {{ number_format($e['pages'] ?? 0) }} pages &middot; digest <code title="{{ $e['digest'] ?? '' }}">{{ substr($e['digest'] ?? '', 0, 12) }}…</code>
                            @if(isset($e['bytes'])) &middot; {{ number_format($e['bytes'] / 1000000, 1) }} MB @endif
                            @if(!empty($e['fetched_at'])) &middot; fetched {{ \App\Custom\DateText::date($e['fetched_at']) }} @endif
                            <br>
                            @if(!empty($e['downloadable']))
                                <a href="{{ $apiBase }}/provenance/files/{{ $e['sha256'] }}">Download the manifest (gzip): every page, its request and its hash</a>
                            @else
                                <span class="text-muted">{{ $pinLabel[$e['pin'] ?? ''] ?? 'manifest not kept' }}</span>
                            @endif
                        @elseif(($e['kind'] ?? '') === 'web' && !empty($e['sha256']))
                            {{-- A web page a chat with web search cited (W1): the hash of the text it read. --}}
                            SHA-256 of the text read <code title="{{ $e['sha256'] }}">{{ substr($e['sha256'], 0, 12) }}…</code>
                            @if(str_starts_with($e['link'] ?? '', 'https://')) &middot; <a href="{{ $e['link'] }}" target="_blank" rel="noopener nofollow">the page</a> @endif
                            <br><span class="text-muted">the page itself is not kept</span>
                        @elseif(!empty($e['sha256']))
                            SHA-256 <code title="{{ $e['sha256'] }}">{{ substr($e['sha256'], 0, 12) }}…</code>
                            @if(isset($e['bytes'])) &middot; {{ number_format($e['bytes'] / 1000000, 1) }} MB @endif
                            @if(!empty($e['fetched_at'])) &middot; fetched {{ \App\Custom\DateText::date($e['fetched_at']) }} @endif
                            @if(!empty($e['url'])) &middot; <a href="{{ $e['url'] }}" target="_blank" rel="noopener">City source</a> @endif
                            <br>
                            @if(!empty($e['downloadable']))
                                <a href="{{ $apiBase }}/provenance/files/{{ $e['sha256'] }}">Download the exact file (gzip)</a>
                            @else
                                <span class="text-muted">{{ $pinLabel[$e['pin'] ?? ''] ?? 'not kept' }}</span>
                            @endif
                        @elseif(($e['kind'] ?? '') === 'checkbook-pages' && !empty($e['digest']))
                            {{ $e['pages'] ?? 0 }} pages &middot; digest <code title="{{ $e['digest'] }}">{{ substr($e['digest'], 0, 12) }}…</code>
                        @elseif(($e['kind'] ?? '') === 'external')
                            {{ $e['version'] ?? '' }}{{ isset($e['entries']) ? ' · ' . number_format($e['entries']) . ' entries' : '' }}
                        @else
                            <span class="text-muted">{{ $e['status'] ?? '' }}</span>
                        @endif
                    </td>
                </tr>
            @endforeach
            </tbody>
        </table>
    </div>
</div>
@endsection
