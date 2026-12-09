{{-- One data artifact: a table a chat lookup returned (design study 2026-11-21, A2), drawn by
     js/db-artifact.js from its DATA with textContent only, exactly as the chat's panel draws it.
     <x-db.artifact :table="$table" />
     The table travels as a JSON data block (Blade's @json escapes <, >, & and quotes), never as
     markup and never in an inline script, so a page under a strict Content-Security-Policy can
     carry it. The script is included once per page. --}}
@props(['table'])
<div {{ $attributes->merge(['class' => 'db-artifact']) }} data-db-artifact>
    <script type="application/json">@json($table)</script>
    <noscript><p class="db-ask-art-note">This table needs JavaScript to draw.</p></noscript>
</div>
@once
    <script src="{{ asset('js/db-artifact.js') }}?v={{ filemtime(public_path('js/db-artifact.js')) }}" defer></script>
@endonce
