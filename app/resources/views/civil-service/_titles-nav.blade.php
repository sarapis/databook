{{-- The Titles tab's three pages (2026-10-23): how the City uses its titles, their
     specifications, and the low-paying ones. They live under /sites/civil-service-reform/titles/,
     so the site menu marks Titles on all three; this row moves between them. --}}
{{-- Once the site's menu has topics (project.sections), the frame draws this row itself. --}}
@if(empty($siteFrame['sections'] ?? null))
<x-db.tabs class="cs-titles-nav mb-3" aria-label="Titles">
    <x-db.tab :href="route('civil-service.titles')" :active="request()->routeIs('civil-service.titles')">How the City uses its titles</x-db.tab>
    <x-db.tab :href="route('civil-service.descriptions')" :active="request()->routeIs('civil-service.descriptions')">Specifications</x-db.tab>
    <x-db.tab :href="route('civil-service.low-pay')" :active="request()->routeIs('civil-service.low-pay')">Low-paying titles</x-db.tab>
</x-db.tabs>
@endif
