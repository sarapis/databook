@props(['extra' => '', 'tone' => 'dark'])
{{-- Databook's brand lockup (owner, 2026-12-04, option C): the skyline-D mark, then DATABOOK
     over NEW YORK CITY. ONE owner for every header, app bar, drawer and footer.
     tone="dark" (navy bars): the orange mark, its letter a hole the navy shows through; white name.
     tone="light" (the light site footer): the navy mark, its letter the page's white; navy name,
     NEW YORK CITY in --db-brand-fg (the orange that passes AA on light).
     The marks are app/public/brand/*.svg (scripts/brand/make-icon.py); decorative: the words name the link. --}}
@php
    $dbMark = $tone === 'light' ? 'brand/databook-icon-navy.svg' : 'brand/databook-icon-flat.svg';
@endphp
<a href="{{ route('root') }}" class="db-brand db-brand-lockup{{ $tone === 'light' ? ' is-light' : '' }}{{ $extra !== '' ? ' ' . $extra : '' }}">
    <img class="db-brand-mark" src="{{ asset($dbMark) }}?v={{ filemtime(public_path($dbMark)) }}" alt="" width="44" height="44">
    <span class="db-brand-name"><span class="db-brand-word">DATABOOK</span><span class="db-brand-place">NEW YORK CITY</span></span>
</a>
