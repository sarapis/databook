{{-- A contributor's source, shown by domain (plan §5.4), for use inside a
     provenance panel. http(s) ONLY, checked here as well as at submission (the
     same rule as <x-db.volunteer-note>): anything else renders nothing.
     <x-db.volunteer-source :href="$url" /> --}}
@props(['href' => null])
@php
    $vsScheme = $href ? strtolower((string) parse_url($href, PHP_URL_SCHEME)) : '';
    $vsHost = in_array($vsScheme, ['http', 'https'], true)
        ? preg_replace('/^www\./', '', (string) parse_url($href, PHP_URL_HOST)) : null;
@endphp
@if ($vsHost)
<p class="db-prov-source">Source: <a href="{{ $href }}" rel="nofollow ugc noopener" target="_blank">{{ $vsHost }}</a></p>
@endif
