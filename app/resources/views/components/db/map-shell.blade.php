{{-- The ONE frame for Databook's maps (docs/MAPS-DESIGN.md §1; owner, 2026-11-18): the map is the page. It runs
     edge to edge under the top menu (databook-components.css drops the content area's padding for a page holding
     a .db-mapshell), and everything else floats on it as two cards:
       - the LEFT card: the map's name and purpose (the page head), About and Share, then the page's own search and
         sections (`search` slot, default slot): its lead layer with its filters, key and coverage, other layers in
         collapsible groups (<details class="db-mapshell-group">), boundaries;
       - the RIGHT card: the info panel, filled by the page through DBMapShell (public/js/db-map-shell.js).
     About opens a dialog holding the `about` slot: every source, its date, what is calculated, what is left out.
     On a phone the left card is the map's name and search over the map; Layers opens the rest as a sheet, and the
     info panel is a sheet from the bottom.

     <x-db.map-shell id="cap" title="Capital Planning" icon="bank" purpose="…">
         <x-slot:search>…the page's own search form…</x-slot:search>
         <section class="db-mapshell-section">…</section>
         <x-slot:about>…</x-slot:about>
     </x-db.map-shell>

     The map's container is #{id}Map; the panel's body #{id}PanelBody. A map is a short page on this, never its own
     frame: no map draws its own header, accent colour or controls (test_map_shell.py). --}}
@props(['id', 'title', 'purpose' => null, 'icon' => 'map', 'boundaryOn' => [], 'boundaryPrefix' => null, 'boundaryExcept' => []])
@php
    // the tab says what the card's head says, as <x-db.page-head> does (sub.head reads it; content renders first)
    if (!request()->attributes->has('db.tab_title') && ($msTab = \App\Custom\SiteNav::dataTabTitle((string) $title)) !== null)
        request()->attributes->set('db.tab_title', $msTab);
    // every boundary Databook has, the same list on every map: the district sets, then the tiled ones this month's
    // build holds (MapTiles::overlays()['admin']); a map passes only its preset (boundaryOn)
    // a map whose own subject IS a set (the City Council map's council districts) leaves it out (boundaryExcept)
    $bndSets = array_diff_key(\App\Http\Controllers\MapPage::BOUNDARIES, array_flip((array) $boundaryExcept));
    $bndTiled = isset(\App\Custom\MapTiles::overlays()['admin']) ? \App\Http\Controllers\MapPage::ADMIN_LAYERS : [];
    $bndPrefix = $boundaryPrefix ?? $id . '-bnd-';
    $bndOn = (array) $boundaryOn;
    // arriving from a Databook page ("Open in Maps", MapPage::themeHref; owner 2026-11-20): "Back to <its title>".
    // Only a path on this site (never //host or \\host), only with its title: a link can never send a reader away.
    $msBack = request()->query('from');
    $msBackLabel = trim((string) request()->query('fromt'));
    if (!is_string($msBack) || !preg_match('#^/(?![/\\\\])\S*$#', $msBack) || $msBackLabel === '' || mb_strlen($msBackLabel) > 120)
        $msBack = null;
@endphp
<div class="db-mapshell" id="{{ $id }}Stage" data-mapshell="{{ $id }}">
	<div class="db-mapshell-map" id="{{ $id }}Map"></div>

	<aside class="db-mapshell-card db-mapshell-side" id="{{ $id }}Side" aria-label="{{ $title }}: search, layers and filters">
		<header class="db-mapshell-head">
			@if ($msBack)
				<a class="db-mapshell-back" href="{{ $msBack }}"><i class="bi bi-arrow-left" aria-hidden="true"></i>Back to {{ $msBackLabel }}</a>
			@endif
			<div class="db-mapshell-titlerow">
				<h1 class="db-mapshell-title"><i class="bi bi-{{ $icon }}" aria-hidden="true"></i>{{ $title }}</h1>
				<div class="db-mapshell-tools">
					<button type="button" class="db-mapshell-icon" data-mapshell-about aria-haspopup="dialog" aria-controls="{{ $id }}About" title="About this map"><i class="bi bi-info-circle" aria-hidden="true"></i><span class="visually-hidden">About this map</span></button>
					<button type="button" class="db-mapshell-icon" data-mapshell-share title="Copy a link to this view"><i class="bi bi-link-45deg" aria-hidden="true"></i><span class="visually-hidden">Copy a link to this view</span></button>
					<button type="button" class="db-mapshell-icon db-mapshell-layers" data-mapshell-layers aria-expanded="false" aria-controls="{{ $id }}Sections" title="Layers and filters"><i class="bi bi-layers" aria-hidden="true"></i><span class="visually-hidden">Layers and filters</span></button>
				</div>
			</div>
			@if ($purpose)
				<p class="db-mapshell-purpose">{{ $purpose }}</p>
			@endif
			<p class="db-mapshell-status visually-hidden" role="status" aria-live="polite" data-mapshell-status></p>
		</header>
		@isset($search)
			<div class="db-mapshell-search">{{ $search }}</div>
		@endisset
		{{-- District boundaries (owner, 2026-11-19): one menu, the same on every map, in the LEFT card under the search
		     (owner, 2026-11-19: the right side is the info panel's, top to bottom); its list opens beside the card. The same
		     list on every map, each map its own preset. A district set's checkbox is {prefix}{code} with data-boundary
		     (the page draws it, as before: DBBasemap.boundary); a tiled one carries data-boundary-tile and the shell draws it. --}}
		<details class="db-mapshell-bounds" data-mapshell-bounds>
			<summary class="db-mapshell-bounds-btn" title="District boundaries">
				<i class="bi bi-bounding-box-circles" aria-hidden="true"></i>
				<span class="db-mapshell-bounds-label">Boundaries</span>
				<span class="db-mapshell-bounds-on" data-mapshell-bounds-on></span>
				<i class="bi bi-chevron-right db-mapshell-bounds-caret" aria-hidden="true"></i>
			</summary>
			<div class="db-mapshell-bounds-menu" role="group" aria-label="Boundaries">
				<div class="db-mapshell-bounds-h">District boundaries</div>
				@foreach ($bndSets as $code => $label)
					<label class="db-map-control-row" for="{{ $bndPrefix }}{{ $code }}">
						<input type="checkbox" id="{{ $bndPrefix }}{{ $code }}" data-boundary="{{ $code }}" data-label="{{ $label }}" @checked(in_array($code, $bndOn, true))>
						<span>{{ $label }}</span>
						<span class="db-map-swatch ms-auto" data-swatch="{{ $code }}" aria-hidden="true"></span>
					</label>
				@endforeach
				@if ($bndTiled)
					<div class="db-mapshell-bounds-h mt-2">More boundaries</div>
					@foreach ($bndTiled as $layer => $label)
						<label class="db-map-control-row" for="{{ $id }}-bt-{{ $layer }}">
							<input type="checkbox" id="{{ $id }}-bt-{{ $layer }}" data-boundary-tile="{{ $layer }}" data-label="{{ $label }}" data-i="{{ $loop->index }}" @checked(in_array($layer, $bndOn, true))>
							<span>{{ $label }}</span>
							<span class="db-map-swatch ms-auto" data-tile-swatch="{{ $loop->index }}" aria-hidden="true"></span>
						</label>
					@endforeach
				@endif
			</div>
		</details>
		<div class="db-mapshell-scroll" id="{{ $id }}Sections">
			{{ $slot }}
		</div>
	</aside>


	<aside class="db-mapshell-card db-mapshell-panel" id="{{ $id }}Panel" aria-live="polite" aria-label="Selected on the map" hidden>
		<button type="button" class="db-mapshell-close" data-mapshell-close aria-label="Close"><i class="bi bi-x-lg" aria-hidden="true"></i></button>
		{{-- Expand (owner, 2026-11-19): the panel's profile in full, beside the map (db-map-shell.js expand()) --}}
		<button type="button" class="db-mapshell-close db-mapshell-expand" data-mapshell-expand aria-label="Expand: the whole profile, beside the map" title="Expand: the whole profile, beside the map" hidden><i class="bi bi-arrows-angle-expand" aria-hidden="true"></i></button>
		<div id="{{ $id }}PanelBody"></div>
	</aside>

	{{-- The map's own footer (owner, 2026-11-19): a slim bar the map runs under, in place of the site footer, which a
	     map page does not draw (databook-components.css). The same facts in one line: who makes Databook, that it
	     is not the City, where the data's sources are, the report button, the licences. --}}
	<footer class="db-mapshell-foot" aria-label="About Databook">
		<a href="{{ route('root') }}" class="db-mapshell-foot-brand">DATABOOK.NYC</a>
		<span class="db-mapshell-foot-note">Nonprofit <a href="https://sarapis.org" rel="noopener">Sarapis</a> project, not NYC government</span>
		<nav class="db-mapshell-foot-links" aria-label="About the data">
			<a href="{{ route('about') }}">About</a>
			<a href="{{ route('about.methods') }}">Sources and methods</a>
			<a href="{{ route('about.log') }}">Data freshness</a>
			<a href="{{ route('glossary') }}">Glossary</a>
		</nav>
		{{-- shown only where the page's report panel exists (sub.report-problem); db-report.js opens it --}}
		<button type="button" class="db-mapshell-foot-report" data-db-report-open aria-haspopup="dialog" aria-controls="dbReportPanel" hidden><i class="bi bi-chat-square-text" aria-hidden="true"></i> How can we improve this page?</button>
		<span class="db-mapshell-foot-legal">Code <a href="https://github.com/sarapis/databook/blob/main/LICENSE" rel="noopener">MIT</a> &middot; Content <a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener">CC BY-SA 4.0</a></span>
	</footer>

	@isset($about)
		<dialog class="db-mapshell-about" id="{{ $id }}About" aria-labelledby="{{ $id }}AboutTitle">
			<div class="db-mapshell-about-head">
				<h2 id="{{ $id }}AboutTitle">About this map</h2>
				<button type="button" class="db-mapshell-close" data-mapshell-about-close aria-label="Close"><i class="bi bi-x-lg" aria-hidden="true"></i></button>
			</div>
			<div class="db-mapshell-about-body">{{ $about }}</div>
		</dialog>
	@endisset
</div>
