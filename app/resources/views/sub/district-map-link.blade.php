{{-- "Open in Maps" in a district page's header, where the page draws no map of its own (the section pages;
     owner, 2026-11-12, 2026-11-20): the district's theme map with it selected (MapPage::districtHref: precincts on
     Public safety, council districts on City Council, school districts on Schools), any other set on What's here,
     outlined. A page WITH a map carries the same link on the map instead (<x-db.map-open>, district.blade.php).
     Only for someone the maps will open (MapPage::canOpen, signed in for now).
     @include('sub.district-map-link', ['type' => $type, 'id' => $id, 'name' => …optional…]) --}}
@if (\App\Http\Controllers\MapPage::canOpen($me ?? null))
	<a class="dp-census" data-embed-hide href="{{ \App\Http\Controllers\MapPage::districtHref($type, (string) $id, $name ?? \App\Custom\DistrictName::name($type, $id)) }}"><i class="bi bi-arrows-fullscreen" aria-hidden="true"></i> Open in Maps</a>
@endif
