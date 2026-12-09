{{-- "Where this came from" (owner, 2026-10-07): the City file behind each table a page
     rests on, from App\Custom\SourceFiles. For each: when Databook fetched it, the
     SHA-256 of the exact bytes the City served, the City's own URL, and a download of
     those bytes where they are kept (pinned files only; reading a page pins nothing).
     Renders nothing when no source is known.
     <x-db.source-files :sources="$sources" /> --}}
@props(['sources' => [], 'title' => 'Where this came from'])
@php
    $sfApi = rtrim(config('services.databook_api.public_url', 'https://api.databook.nyc'), '/');
    $sfDate = function ($ts) {
        return \App\Custom\DateText::dateTime((string) $ts) ?? (string) $ts;
    };
    $sfMb = fn ($b) => !$b ? '' : ($b >= 1000000 ? number_format($b / 1000000, 1) . ' MB' : number_format(max(1, $b / 1000)) . ' KB');
@endphp
@if (!empty($sources))
<section {{ $attributes->merge(['class' => 'db-card mt-4 db-source-files']) }} aria-labelledby="sfTitle">
    <div class="db-card-body">
        <h2 class="h5 mb-1" id="sfTitle"><i class="bi bi-fingerprint" aria-hidden="true"></i> {{ $title }}</h2>
        <p class="text-muted small mb-2">The City files this page rests on, as Databook last fetched them. Each is named by
            the SHA-256 of the exact bytes the City served, so anyone can check a copy against it.</p>
        <ul class="list-unstyled mb-0 small">
        @foreach ($sources as $table => $s)
            <li class="py-2 @if (!$loop->first) border-top @endif">
                <strong>{{ \App\Custom\SourceFiles::label($table) }}</strong>
                @if (($s['kind'] ?? '') === 'checkbook-pages')
                    &middot; {{ number_format($s['pages'] ?? 0) }} pages fetched from Checkbook NYC for {{ str_replace('fiscal_year=', 'FY', $s['partition'] ?? '') }}
                    @if (($s['partitions'] ?? 1) > 1)(newest of {{ $s['partitions'] }} years)@endif
                    @if (!empty($s['fetched_at'])) &middot; from {{ $sfDate($s['fetched_at']) }} @endif
                    <div class="text-muted">Digest <code title="{{ $s['digest'] ?? '' }}">{{ substr($s['digest'] ?? '', 0, 16) }}…</code></div>
                @else
                    &middot; fetched {{ $sfDate($s['fetched_at'] ?? '') }}
                    @if (($s['kind'] ?? '') === 'pages') &middot; {{ number_format($s['pages'] ?? 0) }} pages @endif
                    @if ($sfMb($s['bytes'] ?? 0)) &middot; {{ $sfMb($s['bytes']) }} @endif
                    {{-- A paged fetch is named by its MANIFEST (every page, its request and its hash).
                         Composed in a php block: a directive glued to "256" is not compiled. --}}
                    @php $sfHashLabel = ($s['kind'] ?? '') === 'pages' ? 'SHA-256 of the page manifest' : 'SHA-256'; @endphp
                    <div class="text-muted">{{ $sfHashLabel }} <code class="user-select-all" title="{{ $s['sha256'] ?? '' }}">{{ $s['sha256'] ?? '' }}</code></div>
                    <div>
                        @if (!empty($s['source_url']))<a href="{{ $s['source_url'] }}" target="_blank" rel="noopener nofollow">The City's source</a>@endif
                        @if (!empty($s['downloadable']))
                            &middot; <a href="{{ $sfApi }}/provenance/files/{{ $s['sha256'] }}">Download the exact file (gzip)</a>
                        @else
                            <span class="text-muted">&middot; not kept for download here (only files an answer cites are)</span>
                        @endif
                    </div>
                @endif
            </li>
        @endforeach
        </ul>
    </div>
</section>
@endif
