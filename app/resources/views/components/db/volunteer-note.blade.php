{{-- A volunteer's note, accepted by a reviewer, or published at once by a trusted
     volunteer (plan §5.4; docs/VOLUNTEER-TRUST-TIERS-PLAN.md). `reviewed` is a date
     ONLY when a reviewer looked; without one the note says it was published and
     not yet reviewed (`published` is its date), never "reviewed". Rendered ESCAPED and
     never as Markdown/HTML: it is text a stranger wrote. Anonymous unless the
     contributor opted in; the source is required and shown by domain.
     <x-db.volunteer-note source="https://…" reviewed="2026-09-30" credit="J. Doe">…</x-db.volunteer-note>
     <x-db.volunteer-note :body="$text" … />   (text from data: raw in, escaped here) --}}
@props(['source' => null, 'reviewed' => null, 'published' => null, 'credit' => null, 'body' => null])
@php
    // ⚠ http(s) ONLY, checked here as well as at submission: a URL like
    // `javascript://host/%0Aalert(1)` has a host and would otherwise render as a
    // live link. Anything else shows no link at all.
    $scheme = $source ? strtolower((string) parse_url($source, PHP_URL_SCHEME)) : '';
    $host = in_array($scheme, ['http', 'https'], true)
        ? preg_replace('/^www\./', '', (string) parse_url($source, PHP_URL_HOST)) : null;
    $creditText = $credit ?: 'a Databook User';
    // "reviewed" only over a date a reviewer looked; a trusted volunteer's note
    // published without review says so.
    $when = $reviewed ? ', reviewed ' . \App\Custom\DateText::date($reviewed)
        : ($published ? ', published ' . \App\Custom\DateText::date($published) . ' by a trusted volunteer' : '');
@endphp
<aside {{ $attributes->merge(['class' => 'db-vnote']) }}>
    <div class="db-vnote-eyebrow"><i class="bi bi-people" aria-hidden="true"></i> Volunteer note &middot; {{ $reviewed ? 'reviewed' : 'not yet reviewed' }}</div>
    {{-- ⚠ Escaped HERE, exactly once. Pass a stranger's text as `body` (raw);
         putting {{ $text }} in the slot escapes it twice, and readers saw "&lt;"
         for every "<" a volunteer wrote (Tests\Feature\ContributeTest). --}}
    @if ($body !== null)
    <p class="db-vnote-body">{{ $body }}</p>
    @else
    <p class="db-vnote-body">{{ trim((string) $slot) }}</p>
    @endif
    <div class="db-vnote-meta">
        From {{ $creditText }}{{ $when }}.
        @if ($host) Source: <a href="{{ $source }}" rel="nofollow ugc noopener" target="_blank">{{ $host }}</a>.@endif
        <a href="https://creativecommons.org/licenses/by/4.0/" rel="license noopener" target="_blank">CC BY 4.0</a>
    </div>
</aside>
