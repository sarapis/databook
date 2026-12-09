{{-- "Open in Maps" (owner, 2026-11-20, option A of three): a button ON a page's own small map, lower left like the
     map's own controls, to the Maps section's theme map opened on the same thing (MapPage::themeHref / districtHref).
     The map's container carries .db-map-open-host (position: relative). Only for someone the maps will open
     (MapPage::canOpen: signed in while the maps are), so no reader meets a sign-in wall; never inside a map's own
     expanded panel (data-embed-hide).

       <div class="db-card db-map-open-host"><div id="buildingMap"></div><x-db.map-open :href="$mapsHref" /></div> --}}
@props(['href' => null])
@if ($href && \App\Http\Controllers\MapPage::canOpen($me ?? null))
	<a class="db-map-open" href="{{ $href }}" data-embed-hide><i class="bi bi-arrows-fullscreen" aria-hidden="true"></i>Open in Maps</a>
@endif
