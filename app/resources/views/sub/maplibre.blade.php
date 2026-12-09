{{-- MapLibre GL and Databook's basemap, for every page that sets $map (sub/head). It replaced Mapbox GL 2.4.1
     on 2026-11-17: that build is not open source, and every load used an outside Mapbox account's token.
     Same versions as /map (map.blade.php). DB_BASEMAP is App\Custom\MapTiles::basemap(): null draws
     OpenStreetMap's tiles (public/js/db-basemap.js). --}}
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/4.7.1/maplibre-gl.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/4.7.1/maplibre-gl.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/pmtiles@4.5.0/dist/pmtiles.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@protomaps/basemaps@5.7.2/dist/basemaps.js"></script>
<script>window.DB_BASEMAP = @json(\App\Custom\MapTiles::basemap());
	window.DB_BOUNDARIES = @json(\App\Custom\MapTiles::boundarySets());
	window.DB_OVERLAYS = @json((object) \App\Custom\MapTiles::overlays());</script>
<script src="{{ asset('js/db-basemap.js') }}?v={{ filemtime(public_path('js/db-basemap.js')) }}"></script>
