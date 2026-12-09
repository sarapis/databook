{{-- One heading for a band within a page (owner, 2026-11-13: "standardize" the menu's top-level
     pages): an h2 with an optional icon and, on the right, one "more" link or anything in `aside`
     (the City Briefing's date). Below a page's <x-db.page-head>; the home page's bands and About's
     use it, so a band reads the same on every page.

     <x-db.section-head title="Blog" icon="newspaper" :more="route('blog')" more-label="More posts" />
     <x-db.section-head title="City Briefing" icon="buildings"><x-slot:aside>…</x-slot:aside></x-db.section-head> --}}
@props(['title', 'icon' => null, 'more' => null, 'moreLabel' => 'More', 'id' => null])
<div {{ $attributes->merge(['class' => 'db-section-head']) }}>
    <h2 class="db-section-head-title"@if ($id) id="{{ $id }}"@endif>@if ($icon)<i class="bi bi-{{ $icon }}" aria-hidden="true"></i> @endif{{ $title }}</h2>
    @isset($aside)
        {{ $aside }}
    @elseif ($more)
        <a class="db-section-head-more" href="{{ $more }}">{{ $moreLabel }} <i class="bi bi-arrow-right" aria-hidden="true"></i></a>
    @endisset
</div>
