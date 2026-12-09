@extends('layout')

@section('head')
	{{-- Signed in only for now, as /map (owner, 2026-11-18): never indexed. --}}
	<meta name="robots" content="noindex,nofollow">
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- /maps/capital-planning (MapPage::capitalPlanning): Databook's version of the City's Capital Planning Explorer,
     its own map beside the /maps overview, in the ONE map frame (<x-db.map-shell>, docs/MAPS-DESIGN.md): the map
     edge to edge, the controls in the left card, what is clicked in the right one. Step 1 is the School
     Construction Authority's layer, on SCA's CURRENT files (api/modules/scamap.py; the City's froze on the FY2015-19
     plan): every project at its building (/get/map/sca/buildings), SCA's own list of projects under construction
     now (/get/map/sca/active), and a building's projects on a click (/get/map/sca/building/{code}). Boundaries come
     from DBBasemap.boundary, drawn exactly as /map draws them. Every figure on the page comes from those payloads.
     Each layer's key and what it covers sit with its switch, never over the map. --}}
<x-db.map-shell id="cap" :boundary-on="[$defaultBoundary]" title="Capital Planning" icon="bank"
	purpose="The City's capital projects, school construction, public facilities and community boards' budget requests. Click anything on the map to see what it is.">
	<x-slot:search>
		<form class="db-map-search" id="capSearch" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input id="capAddr" type="text" placeholder="Address, project ID, school, district…" aria-label="Search the map: an address, a capital project ID or name, a school, a district" autocomplete="off">
			<button class="db-map-search-go" type="submit" aria-label="Search"><i class="bi bi-arrow-right"></i></button>
			<div class="db-place-suggest" id="capSuggest" role="listbox" aria-label="Matches" hidden></div>
		</form>
	</x-slot:search>

	{{-- the lead layer: every agency's capital projects, its filters, its key (the phases' own colours) and coverage --}}
	<x-db.map-layer title="Capital projects" icon="bank" toggle="cap-capital" :on="true">
		<div data-legend="capital">
			<label class="d-block small db-my-muted mt-1" for="cap-capital-agency">Agency</label>
			<select id="cap-capital-agency" class="form-select form-select-sm mt-1 mb-1"><option value="">All agencies</option></select>
			<div class="small db-my-muted mt-1">Phase</div>
			<div id="capPhaseBoxes"></div>
		</div>
		<p class="db-mapshell-note" id="capCapitalNote"></p>
	</x-db.map-layer>

	<x-db.map-layer title="School construction (SCA)" icon="mortarboard">
		<label class="db-map-control-row" for="cap-projects">
			<input type="checkbox" id="cap-projects" checked>
			<span>Projects by school building</span>
		</label>
		@foreach (['planned' => 'Planned', 'in_progress' => 'In progress', 'complete' => 'Complete'] as $st => $stLabel)
			<label class="db-map-control-row ps-4" for="cap-status-{{ $st }}">
				<input type="checkbox" id="cap-status-{{ $st }}" data-status="{{ $st }}" data-mapshell-sub checked>
				<span>{{ $stLabel }}</span>
			</label>
		@endforeach
		<label class="db-map-control-row" for="cap-active">
			<input type="checkbox" id="cap-active" checked>
			<span>Under construction now</span>
			<span class="db-map-legend-ring ms-auto" aria-hidden="true"></span>
		</label>
		<div class="db-mapshell-key" data-legend="sca">
			<div class="db-map-legend-row"><span class="db-map-legend-dot" data-kind="capacity"></span>Adds seats (new schools, additions, 3-K and pre-K)</div>
			<div class="db-map-legend-row"><span class="db-map-legend-dot" data-kind="repair"></span>Repairs and upgrades only</div>
		</div>
		<p class="db-mapshell-note" id="capCoverage"></p>
		<p class="db-mapshell-note" id="capUnplacedNote"></p>
	</x-db.map-layer>

	{{-- every other layer, in groups that say how many of theirs are on; a group missing this month is not offered --}}
	<x-db.map-layer title="Facilities and program sites" icon="buildings">
				@foreach ($facilityDomains as $fd => $fdLabel)
					<label class="db-map-control-row" for="cap-fac-{{ $fd }}">
						<input type="checkbox" id="cap-fac-{{ $fd }}" data-facility="{{ $fd }}" data-i="{{ $loop->index }}">
						<span>{{ $fdLabel }}</span>
						<span class="db-map-legend-dot ms-auto" data-category="{{ $loop->index }}" aria-hidden="true"></span>
					</label>
				@endforeach
				<p class="db-mapshell-note" id="capFacilitiesNote" hidden></p>
	</x-db.map-layer>
		{{-- Step 3: monthly tiles (MapTiles::overlays) --}}
		@isset($overlays['housing'])
	<x-db.map-layer title="Housing development" icon="house">
					<label class="db-map-control-row" for="ovl-housing">
						<input type="checkbox" id="ovl-housing" data-overlay="housing" data-layers="housing">
						<span>Housing projects (City Planning's Housing Database)</span>
					</label>
					@foreach ($housingTypes as $ht => $htLabel)
						<label class="db-map-control-row ps-4" for="ovl-housing-{{ $loop->index }}">
							<input type="checkbox" id="ovl-housing-{{ $loop->index }}" data-housing-type="{{ $ht }}" data-mapshell-sub checked>
							<span>{{ $htLabel }}</span>
							<span class="db-map-legend-dot ms-auto" data-category="{{ [0, 5, 1][$loop->index] }}" aria-hidden="true"></span>
						</label>
					@endforeach
					<p class="db-mapshell-note" id="capHousingNote" hidden>City Planning's Housing Database: new buildings, alterations and demolitions that add or remove homes. Below street level the map thins crowded areas; zoom in to see every project.</p>
	</x-db.map-layer>
		@endisset
		@isset($overlays['zoning'])
	<x-db.map-layer title="Zoning" icon="grid-3x3">
					@foreach (['zoning_districts' => 'Zoning districts', 'commercial_overlays' => 'Commercial overlays', 'special_districts' => 'Special purpose districts'] as $zl => $zlLabel)
						<label class="db-map-control-row" for="ovl-{{ $zl }}">
							<input type="checkbox" id="ovl-{{ $zl }}" data-overlay="zoning" data-layers="{{ $zl }}">
							<span>{{ $zlLabel }}</span>
						</label>
					@endforeach
					<div class="db-mapshell-key" data-legend="zoning_districts" hidden>
						@foreach ($zoning as [$zLabel, $zColour])
							<div class="db-map-legend-row"><span class="db-map-legend-fill" style="background:{{ $zColour }}; border-color:{{ $zColour }};"></span>{{ $zLabel }}</div>
						@endforeach
					</div>
	</x-db.map-layer>
		@endisset
		@isset($overlays['planning'])
	<x-db.map-layer title="Planning areas" icon="bounding-box">
					@foreach (['mih' => 'Mandatory Inclusionary Housing', 'ih' => 'Inclusionary Housing'] as $pl => $plLabel)
						<label class="db-map-control-row" for="ovl-{{ $pl }}">
							<input type="checkbox" id="ovl-{{ $pl }}" data-overlay="planning" data-layers="{{ $pl }}">
							<span>{{ $plLabel }}</span>
							<span class="db-map-legend-dot ms-auto" data-category="{{ $loop->index + 3 }}" aria-hidden="true"></span>
						</label>
					@endforeach
	</x-db.map-layer>
		@endisset
		@isset($overlays['flood'])
	<x-db.map-layer title="Flood hazards" icon="water">
					<label class="db-map-control-row" for="ovl-pfirm2015">
						<input type="checkbox" id="ovl-pfirm2015" data-overlay="flood" data-layers="pfirm2015">
						<span>Preliminary flood insurance rate maps (2015)</span>
					</label>
					<div class="db-mapshell-key" data-legend="pfirm2015" hidden>
						@foreach (collect($floodZones)->unique(fn ($z) => $z[0]) as [$fLabel, $fColour])
							<div class="db-map-legend-row"><span class="db-map-legend-fill" style="background:{{ $fColour }}; border-color:{{ $fColour }};"></span>{{ $fLabel }}</div>
						@endforeach
					</div>
					<p class="db-mapshell-note" id="capFloodNote" hidden>FEMA's 2015 Preliminary Flood Insurance Rate Maps as City Planning publishes them, not the 2007 maps in effect for flood insurance.</p>
	</x-db.map-layer>
		@endisset
		@if (isset($overlays['transit']) || isset($overlays['stops']))
	<x-db.map-layer title="Transportation" icon="train-front">
					@foreach ($transit as $tk => [$tLabel, $tLayers])
						@php $tGroups = collect(explode(' ', $tLayers))->map(fn ($x) => explode(':', $x)[0])->unique(); @endphp
						@if ($tGroups->every(fn ($g) => isset($overlays[$g])))
							<label class="db-map-control-row" for="ovl-t-{{ $tk }}">
								<input type="checkbox" id="ovl-t-{{ $tk }}" data-ovl="{{ $tLayers }}">
								<span>{{ $tLabel }}</span>
							</label>
						@endif
					@endforeach
					<div class="db-mapshell-key" data-legend="bike_routes" hidden>
						<div class="db-map-legend-row"><span class="db-map-legend-fill" data-category="6"></span>Bike routes (NYC DOT)</div>
					</div>
					<p class="db-mapshell-note" id="capTransitNote" hidden>Subway lines and stations are the MTA's (New York State Open Data), drawn in the MTA's own line colours from its timetable feed; bus stops are the MTA's bus timetable feeds; PATH is the Port Authority's feed; bike routes are NYC DOT's.</p>
	</x-db.map-layer>
		@endif


	<x-slot:about>
		<p>
			Capital projects are the City's current Capital Commitment Plan, located where the City publishes a location
			(<a href="/projects">all projects</a>); facilities are City Planning's
			<a href="https://data.cityofnewyork.us/d/ji82-xba5" target="_blank" rel="noopener">Facilities Database</a>;
			a community board is its community district, so a click inside a community district lists its board's requests
			from the City's latest <a href="https://data.cityofnewyork.us/d/vn4m-mk4t" target="_blank" rel="noopener">Register of Community Board Budget Requests</a>.
		</p>
		<p>
			School construction projects are the School Construction Authority's, counted as on each school's page, from its
			<a href="https://data.cityofnewyork.us/d/2xh6-psuq" target="_blank" rel="noopener">Capital Project Schedules and Budgets</a>;
			those under construction now from its
			<a href="https://data.cityofnewyork.us/d/8586-3zfm" target="_blank" rel="noopener">Active Projects Under Construction</a>.
			A project's status <x-db.provenance-mark tier="derived" compact /> is Databook's reading of its phases: complete when every
			phase is, planned when none has started, otherwise in progress.
		</p>
		<p>
			SCA's files name each project's building by code; the map places a code where the City's own files put it
			(<a href="https://data.cityofnewyork.us/d/8586-3zfm" target="_blank" rel="noopener">active projects</a>,
			<a href="https://data.cityofnewyork.us/d/8gpu-s594" target="_blank" rel="noopener">applications for state aid</a>,
			<a href="https://data.cityofnewyork.us/d/wg9x-4ke6" target="_blank" rel="noopener">DOE school locations</a>).
		</p>
		<p class="mb-0">
			Zoning, special districts and the 2015 flood maps come from City Planning's own map service (the one its
			<a href="https://zola.planning.nyc.gov" target="_blank" rel="noopener">ZoLa</a> zoning map reads); housing, inclusionary housing
			areas, school zones, fire and court districts and PUMAs from NYC Open Data. All are rebuilt monthly. The City
			explorer's Traffic Analysis Zones and Study Context Areas have no current City source and are not shown.
		</p>
	</x-slot:about>
</x-db.map-shell>
@endsection

@section('scripts')
<script src="{{ asset('js/db-address.js') }}?v={{ filemtime(public_path('js/db-address.js')) }}"></script>
<script src="{{ asset('js/db-map-shell.js') }}?v={{ filemtime(public_path('js/db-map-shell.js')) }}"></script>
<script src="{{ asset('js/db-map-search.js') }}?v={{ filemtime(public_path('js/db-map-search.js')) }}"></script>
<script>
(function () {
	if (!window.maplibregl || !window.DBBasemap || !window.DBMapShell || !document.getElementById('capMap')) return;
	var shell = DBMapShell.mount('cap'); var UI = DBMapShell.ui;
	var THEME = window.DBMapTheme, PRIMARY = THEME.primary(), WHITE = THEME.white();
	var OVL = window.DB_OVERLAYS || {}, ZONING = @json($zoning), FLOOD = @json($floodZones), BIKE = @json($bikeClasses);
	var URLS = { buildings: @json($buildingsUrl), active: @json($activeUrl), building: @json($buildingUrl),
		capital: @json($capitalUrl), capitalFilters: @json($capitalFiltersUrl), capitalGeometry: @json($capitalGeometryUrl),
		facilities: @json($facilitiesUrl), facility: @json($facilityUrl),
		districtRequests: @json($districtRequestsUrl) };
	var BOUNDARY_ONE = @json($boundaryOne), BOUNDARY_PAGES = @json($boundaryPages);
	// arriving from an organisation's capital projects tab (MapPage::orgCapitalHref): its projects only, under its name
	@php $capOrgName = trim((string) request()->query('fromt')); @endphp
	var CAP_ORG = @json($capOrg ?? null), CAP_ORG_NAME = @json($capOrgName !== '' && mb_strlen($capOrgName) <= 120 ? $capOrgName : 'This organisation');
	var STATUS = { planned: 'Planned', in_progress: 'In progress', complete: 'Complete' };

	function el(tag, text, attrs) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		Object.keys(attrs || {}).forEach(function (k) { n.setAttribute(k, attrs[k]); });
		return n;
	}
	function money(v) { return v == null ? null : DBChart.money(v); }
	function plural(n, one, many) { return n.toLocaleString() + ' ' + (n === 1 ? one : many); }

	// the legend and the menu's swatches, from the theme
	document.querySelectorAll('[data-kind]').forEach(function (d) { d.style.background = THEME.projectKind(d.dataset.kind); });
	document.querySelectorAll('[data-category]').forEach(function (d) { d.style.background = THEME.category(+d.dataset.category); });
	document.querySelectorAll('[data-category-line]').forEach(function (d) {
		var c = THEME.category(+d.dataset.categoryLine + 3); d.style.borderColor = c; d.style.backgroundColor = 'transparent'; });
	document.querySelectorAll('.db-map-legend-ring').forEach(function (d) { d.style.borderColor = PRIMARY; });
	document.querySelectorAll('[data-swatch]').forEach(function (s) {
		s.style.borderColor = THEME.colour(s.dataset.swatch); s.style.backgroundColor = THEME.colour(s.dataset.swatch);
	});

	var map = new maplibregl.Map({
		container: 'capMap', style: DBBasemap.style(), center: [-73.957, 40.715], zoom: 10.2,
		maxBounds: [[-74.6, 40.35], [-73.4, 41.1]], hash: true
	});
	map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'bottom-right');
	shell.attach(map);

	// ── the info panel: the shell's (Escape and its close button close it; the page clears its selection) ──
	function closePanel() { shell.close(); }
	shell.onClose(function () {
		if (map.getSource('db-sca-pick')) map.getSource('db-sca-pick').setData({ type: 'FeatureCollection', features: [] });
		if (map.getSource('db-cap-outline')) map.getSource('db-cap-outline').setData({ type: 'FeatureCollection', features: [] });
	});
	function openPanel(nodes) { shell.open(nodes); }

	function showBuilding(props, active) {
		var nodes = [el('h2', props.school || ('Building ' + props.bldg), { class: 'h5 mb-1' })];
		nodes.push(el('div', ['School district ' + (props.district || '–'), UI.address(props.address), 'SCA building ' + props.bldg]
			.filter(Boolean).join(' · '), { class: 'db-my-muted small mb-2' }));
		// compact (owner, 2026-11-19: no scroll): the counts and money as tiles, each list cut to its first few
		nodes.push(UI.stats([[props.projects, plural(props.projects, 'project', 'projects').replace(/^\d[\d,]*\s/, '') + ' (' +
			[['planned', 'planned'], ['in_progress', 'in progress'], ['complete', 'done']].filter(function (s) { return props[s[0]]; })
				.map(function (s) { return props[s[0]] + ' ' + s[1]; }).join(', ') + ')'],
			[props.budget != null ? money(props.budget) : null, 'budgeted'], [props.spent != null ? money(props.spent) : null, 'spent']]));
		if (active && active.length) nodes.push(UI.h('Under construction now'), UI.list(active.map(function (p) {
			return [p.description, p.award ? money(p.award) : null]; }), 2));
		var schools = el('div');
		var list = el('div');
		list.appendChild(el('p', 'Loading projects…', { class: 'db-my-muted small mb-0' }));
		nodes.push(schools, list);
		openPanel(nodes);
		fetch(URLS.building + encodeURIComponent(props.bldg)).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			if (d.schools && d.schools.length) {
				schools.replaceChildren(UI.h('Schools in this building'), UI.chips(d.schools.map(function (s) {
					return [s.name, '/s/' + encodeURIComponent(s.code) + '-' + slug(s.name)]; })));
			} else if (d.schools === null) {
				schools.replaceChildren(el('p', 'The schools in this building could not be listed.', { class: 'db-my-muted small mb-0' }));
			}
			var first = d.schools && d.schools[0];
			list.replaceChildren(UI.h('Projects, newest plans first'), UI.list(d.projects.map(function (p) {
				var t = el('span'), dot = el('span', null, { class: 'db-map-legend-dot me-1', 'aria-hidden': 'true' });
				dot.style.background = THEME.projectKind(p.kind); t.appendChild(dot); t.appendChild(document.createTextNode(p.description || 'Project'));
				return [t, [STATUS[p.status] || p.status, p.budget != null ? money(p.budget) : null].filter(Boolean).join(' · ')];
			}), 4, first ? el('a', 'Every project, on ' + first.name + '’s page →', { href: '/s/' + encodeURIComponent(first.code) + '-' + slug(first.name) + '/project-schedules' }) : null));
		}).catch(function () {
			list.replaceChildren(el('li', 'This building’s projects could not be loaded.', { class: 'text-danger small' }));
		});
	}

	function showActiveOnly(props) {
		var nodes = [el('h2', props.school || 'School building', { class: 'h5 mb-1' }),
			el('p', 'Under construction now (SCA). The School Construction Authority’s schedules file lists no project at this building.', { class: 'db-my-muted small' })];
		var ul = el('ul', null, { class: 'list-unstyled' });
		props.projects.forEach(function (p) {
			ul.appendChild(el('li', p.description + (p.award ? ' (' + money(p.award) + ' awarded)' : ''), { class: 'db-map-panel-item small' }));
		});
		nodes.push(ul);
		openPanel(nodes);
	}

	function facts(rows) {
		var dl = el('dl', null, { class: 'small mb-2' });
		rows.forEach(function (r) {
			if (r[1] == null || r[1] === '') return;
			dl.appendChild(el('dt', r[0], { class: 'db-my-muted fw-normal' }));
			var dd = el('dd', null, { class: 'mb-1' });
			if (r[1].nodeType) dd.appendChild(r[1]);           // a building or lot: UI.place(), address over BIN · BBL
			else if (r[2]) dd.appendChild(el('a', String(r[1]), { href: r[2] })); else dd.textContent = String(r[1]);
			dl.appendChild(dd);
		});
		return dl;
	}

	function showCapital(p) {
		var pid = (p.agency_key || '') + (p.fms_id || '');
		var desc = p.description || pid;
		openPanel([el('h2', desc, { class: 'h5 mb-1' }),
			el('div', 'Capital project · ' + (p.agency || ''), { class: 'db-my-muted small mb-2' }),
			facts([['Project', pid, '/p/' + encodeURIComponent(pid) + '_' + encodeURIComponent(slug(desc))],
				['Category', p.category || 'Not published'], ['Phase', p.phase || 'Not published'],
				['Planned commitments', p.planned_usd === null || p.planned_usd === undefined || p.planned_usd === '' ? 'Not published' : money(p.planned_usd)],
				['Pin', p.geometry_kind === 'polygon' ? 'The centre of its published outline, drawn on the map' : 'Its published point']])]);
		if (p.geometry_kind !== 'polygon') return;
		fetch(URLS.capitalGeometry + encodeURIComponent(pid) + '/geometry').then(function (r) { return r.json(); }).then(function (g) {
			if (g.found && g.has_geometry && g.features) map.getSource('db-cap-outline').setData(g);
		}).catch(function () {});
	}

	function showFacility(domain, p) {
		var nodes = [el('h2', 'Facility', { class: 'h5 mb-1' }), el('p', 'Loading…', { class: 'db-my-muted small' })];
		openPanel(nodes);
		fetch(URLS.facility + encodeURIComponent(p.uid)).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			var bin = /^[1-5](?!000000)\d{6}$/.test(String(d.bin || '')) ? String(d.bin) : null;
			openPanel([el('h2', d.facname || 'Facility', { class: 'h5 mb-1' }),
				el('div', [d.factype, d.facgroup].filter(Boolean).join(' · '), { class: 'db-my-muted small mb-2' }),
				facts([['Address', UI.address([d.address, d.city, d.zipcode].filter(Boolean).join(', '))], ['Operated by', d.opname],
					['Overseen by', d.overagency], ['Capacity', +d.capacity > 0 ? d.capacity + (d.captype ? ' ' + d.captype : '') : null],
					// the building by its main address, from the facility's tile feature (built monthly; owner 2026-11-30)
					['Building', bin ? UI.place(p.bldg_addr, bin, p.bldg_bbl || d.bbl, '/building/' + bin) : null]])]);
		}).catch(function () { openPanel([el('p', 'This facility could not be loaded.', { class: 'text-danger small' })]); });
	}

	function showHousing(p) {
		var bin = /^[1-5](?!000000)\d{6}$/.test(String(p.bin || '')) ? String(p.bin) : null;
		var units = p.units != null ? (p.units > 0 ? '+' : '') + p.units + ' homes' : null;
		openPanel([el('h2', UI.address(p.address) || ('Job ' + p.job), { class: 'h5 mb-1' }),
			el('div', 'Housing project · ' + [p.type, p.status].filter(Boolean).join(' · '), { class: 'db-my-muted small mb-2' }),
			facts([['Net change in homes', units], ['Homes when complete', p.units_proposed], ['Permitted', p.permit_year],
				['Completed', p.complete_year], ['Owner', p.owner], ['DOB job', p.job],
				['Building', bin ? UI.place(p.bldg_addr, bin, p.bldg_bbl, '/building/' + bin) : null]])]);
	}

	// What a click on the overlay shapes says: every shape under the point, one line each, by its layer.
	var SHAPE = {
		zoning_districts: function (p) { return ['Zoning district', p.zone]; },
		commercial_overlays: function (p) { return ['Commercial overlay', p.overlay]; },
		special_districts: function (p) { return ['Special purpose district', p.name]; },
		mih: function (p) { return ['Mandatory Inclusionary Housing', [p.project, p.option ? 'option ' + p.option : null, p.status].filter(Boolean).join(' · ')]; },
		ih: function (p) { return ['Inclusionary Housing', [p.project, p.status].filter(Boolean).join(' · ')]; },
		pfirm2015: function (p) { return ['Flood zone (2015 preliminary)', ((FLOOD[p.zone] || [p.zone])[0]) + (p.bfe ? ' · base flood elevation ' + p.bfe + ' ft' : '')]; },
		puma: function (p) { return ['PUMA', p.name]; },
		municipal_court: function (p) { return ['Municipal Court District', [p.name, p.borough].filter(Boolean).join(', ')]; },
		fire_divisions: function (p) { return ['Fire Division', p.name]; },
		fire_companies: function (p) { return ['Fire Company', [p.kind, p.name].filter(Boolean).join(' ') + (p.battalion ? ' · battalion ' + p.battalion : '')]; },
		school_zones_es: function (p) { return ['Elementary school zone', [p.name, p.remarks].filter(Boolean).join(' · ')]; },
		school_zones_ms: function (p) { return ['Middle school zone', [p.name, p.remarks].filter(Boolean).join(' · ')]; },
		school_zones_hs: function (p) { return ['High school zone', [p.name, p.dbn].filter(Boolean).join(' · ')]; },
		subway_lines: function (p) { return ['Subway', [p.service, p.name].filter(Boolean).join(' · ')]; },
		path_lines: function (p) { return ['PATH', p.name]; },
		bike_routes: function (p) { return ['Bike route', [UI.address(p.street), BIKE[p['class']] || p['class'], p.direction === 'TW' ? 'both ways' : null].filter(Boolean).join(' · ')]; },
		subway_stations: function (p) { return ['Subway station', [p.name, p.routes, p.ada === '1' ? 'accessible' : null].filter(Boolean).join(' · ')]; },
		bus_stops: function (p) { return ['Bus stop', p.name]; },
		path_stations: function (p) { return ['PATH station', p.name]; }
	};
	function showShapes(hits) {
		var seen = {}, rows = [], cd = null;
		hits.forEach(function (h) {
			var m = /^db-bnd-([a-z]+)-fill$/.exec(h.layer.id);
			if (m) {
				// a district: its name, linked to its Databook page
				var code = m[1], p = h.properties, id = p.district_id != null ? String(p.district_id) : null;
				if (seen['bnd-' + code]) return;
				seen['bnd-' + code] = true;
				var name = p.district_name || p.nameCol || id;
				var href = id && BOUNDARY_PAGES.indexOf(code) > -1 ? '/d/' + code + '-' + encodeURIComponent(id) + '_' + slug(name) : null;
				rows.push([BOUNDARY_ONE[code] || code, name, href]);
				if (code === 'cd' && id) cd = { id: id, name: name };
				return;
			}
			var layer = h.layer['source-layer'];
			if (seen[layer] || !SHAPE[layer]) return;
			seen[layer] = true;
			rows.push(SHAPE[layer](h.properties));
		});
		if (!rows.length) return;
		var nodes = [el('h2', 'At this point', { class: 'h5 mb-2' }), UI.facts(rows.map(function (r) {
			return [r[0], r[2] ? el('a', String(r[1]), { href: r[2] }) : r[1]]; }))];
		if (cd) {
			var box = el('div', null, { class: 'small' });
			box.appendChild(el('p', 'Loading this community board’s budget requests…', { class: 'db-my-muted' }));
			nodes.push(box);
			districtRequests(cd, box);
		}
		openPanel(nodes);
	}

	// A community board IS its community district (owner, 2026-11-18): every request it made in the latest
	// register, most of which the register gives no location, listed with its agency's response.
	function districtRequests(cd, box) {
		fetch(URLS.districtRequests + encodeURIComponent(cd.id)).then(function (r) { return r.json(); }).then(function (d) {
			if (!d.available) throw new Error(d.reason);
			// the board's own name: City Planning's district id is the borough's digit and the board's number
			var boro = { '1': 'Manhattan', '2': 'Bronx', '3': 'Brooklyn', '4': 'Queens', '5': 'Staten Island' }[cd.id.charAt(0)];
			var board = boro ? boro + ' Community Board ' + (+cd.id.slice(1)) : cd.name;
			var head = UI.h(board + ': ' + plural(d.requests.length, 'budget request', 'budget requests') + (d.publication ? ' (' + d.publication + ')' : ''));
			var all = el('a', 'Every request, with each agency’s response →', { href: '/d/cd-' + encodeURIComponent(cd.id) + '_' + slug(cd.name) + '/requests' });
			box.replaceChildren(head, UI.list(d.requests.map(function (q) {
				// the request alone, one line each (its agency and response are on the district's page)
				return [q.request || q.agency || 'Request', null]; }), 5, all));
		}).catch(function () {
			box.replaceChildren(el('p', 'This board’s budget requests could not be loaded.', { class: 'text-danger' }));
		});
	}

	map.on('load', function () {
		// the boundaries, beneath the page's points; school districts on
		var sets = {};
		document.querySelectorAll('[data-boundary]').forEach(function (box) {
			var code = box.dataset.boundary;
			sets[code] = DBBasemap.boundary(map, code, { before: 'db-sca-active' });
			if (!sets[code]) { box.closest('label').hidden = true; return; }
			if (box.checked) sets[code].show(true);
			box.addEventListener('change', function () { sets[code].show(box.checked); });
		});

		map.addSource('db-sca', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
		map.addSource('db-sca-active', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
		map.addSource('db-sca-pick', { type: 'geojson', data: { type: 'FeatureCollection', features: [] } });
		map.addLayer({ id: 'db-sca-active', type: 'circle', source: 'db-sca-active',
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': PRIMARY, 'circle-opacity': THEME.ring.fill,
				'circle-stroke-color': PRIMARY, 'circle-stroke-width': THEME.ring.stroke } });
		map.addLayer({ id: 'db-sca-points', type: 'circle', source: 'db-sca',
			paint: { 'circle-radius': THEME.point.radius, 'circle-opacity': THEME.point.opacity,
				'circle-color': ['case', ['>', ['get', 'capacity'], 0], THEME.projectKind('capacity'), THEME.projectKind('repair')],
				'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } });
		map.addLayer({ id: 'db-sca-pick', type: 'circle', source: 'db-sca-pick',
			paint: { 'circle-radius': THEME.ring.radius, 'circle-color': PRIMARY, 'circle-opacity': THEME.ring.fill,
				'circle-stroke-color': PRIMARY, 'circle-stroke-width': THEME.focus.line } });
		// ── step 2: every agency's capital projects, facilities, budget requests (beneath the school layer) ──
		var FC0 = { type: 'FeatureCollection', features: [] };
		map.addSource('db-cap-outline', { type: 'geojson', data: FC0 });
		map.addLayer({ id: 'db-cap-outline-fill', type: 'fill', source: 'db-cap-outline',
			paint: { 'fill-color': PRIMARY, 'fill-opacity': THEME.feature.fill } }, 'db-sca-active');
		map.addLayer({ id: 'db-cap-outline-line', type: 'line', source: 'db-cap-outline',
			paint: { 'line-color': PRIMARY, 'line-width': THEME.feature.line } }, 'db-sca-active');
		var FAC = [];
		document.querySelectorAll('[data-facility]').forEach(function (box) {
			var d = box.dataset.facility, id = 'db-fac-' + d;
			FAC.push(id);
			map.addSource(id, { type: 'geojson', data: FC0 });
			map.addLayer({ id: id, type: 'circle', source: id, layout: { visibility: 'none' },
				paint: { 'circle-radius': THEME.point.radius, 'circle-color': THEME.category(+box.dataset.i),
					'circle-opacity': THEME.point.opacity, 'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } }, 'db-sca-active');
		});
		map.addSource('db-cap', { type: 'geojson', data: FC0 });
		map.addLayer({ id: 'db-cap', type: 'circle', source: 'db-cap',
			paint: { 'circle-radius': THEME.point.radius, 'circle-color': ['coalesce', ['get', 'custom_color'], PRIMARY],
				'circle-opacity': THEME.point.opacity, 'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } }, 'db-sca-active');

		// capital projects: the capital spine's pins (its phase colours, script.js), filtered by agency on the
		// server (so its coverage sentence stays true) and by phase here
		var capNote = document.getElementById('capCapitalNote');
		var PHASES = CAP_PHASES.map(function (p) { return { key: p[0], label: p[1], colour: p[2] }; })
			.concat([{ key: 'other', label: CAP_PHASE_OTHER[0], colour: CAP_PHASE_OTHER[1] }]);
		var STD = CAP_PHASES.map(function (p) { return p[0]; });
		var phaseBoxes = document.getElementById('capPhaseBoxes');
		PHASES.forEach(function (p) {
			var lab = el('label', null, { class: 'db-map-control-row ps-4', for: 'cap-phase-' + p.key.replace(/\W/g, '') });
			var cb = el('input', null, { type: 'checkbox', id: 'cap-phase-' + p.key.replace(/\W/g, ''), 'data-phase': p.key });
			cb.checked = true;
			lab.appendChild(cb); lab.appendChild(el('span', p.label));
			var dot = el('span', null, { class: 'db-map-legend-dot ms-auto', 'aria-hidden': 'true' }); dot.style.background = p.colour;
			cb.setAttribute('data-mapshell-sub', '');
			lab.appendChild(dot); phaseBoxes.appendChild(lab);
		});
		var agencySel = document.getElementById('cap-capital-agency');
		// the organisation a reader came from is one more choice in the agency menu, chosen; "All agencies" widens it
		if (CAP_ORG) {
			var orgOpt = el('option', CAP_ORG_NAME, { value: 'org:' + CAP_ORG });
			agencySel.insertBefore(orgOpt, agencySel.options[1] || null);
			agencySel.value = 'org:' + CAP_ORG;
		}
		var capFramed = !CAP_ORG;   // frame the organisation's projects once, on arrival
		fetch(URLS.capitalFilters).then(function (r) { return r.json(); }).then(function (f) {
			(f.agencies || []).forEach(function (a) {
				agencySel.appendChild(el('option', (a.label || a.value) + ' (' + a.n.toLocaleString() + ')', { value: a.value }));
			});
		}).catch(function () {});
		var capFC = null, capFeatures = [];
		function phaseFilter() {
			var on = PHASES.filter(function (p) { var b = document.querySelector('[data-phase="' + p.key + '"]'); return b && b.checked; })
				.map(function (p) { return p.key; });
			var ph = ['downcase', ['coalesce', ['get', 'phase'], '']];
			var any = ['any', ['in', ph, ['literal', on.filter(function (k) { return k !== 'other'; })]]];
			if (on.indexOf('other') > -1) any.push(['!', ['in', ph, ['literal', STD]]]);
			map.setFilter('db-cap', any);
			if (capFC) {
				var shown = capFC.features.filter(function (f) {
					var p = String(f.properties.phase || '').toLowerCase();
					return STD.indexOf(p) > -1 ? on.indexOf(p) > -1 : on.indexOf('other') > -1;
				}).length;
				capNote.textContent = ((capFC.coverage && capFC.coverage.note) || '') +
					(shown < capFC.features.length ? ' ' + plural(shown, 'is', 'are') + ' in the phases ticked.' : '');
			}
		}
		function loadCapital() {
			var on = document.getElementById('cap-capital').checked;
			map.setLayoutProperty('db-cap', 'visibility', on ? 'visible' : 'none');
			document.querySelector('[data-legend="capital"]').hidden = !on;
			capNote.hidden = !on;
			if (!on) return;
			capNote.textContent = 'Loading capital projects…';
			var v = agencySel.value;
			var q = !v ? '' : v.indexOf('org:') === 0 ? '?org=' + encodeURIComponent(v.slice(4)) : '?agency=' + encodeURIComponent(v);
			fetch(URLS.capital + q).then(function (r) { if (!r.ok) throw r; return r.json(); }).then(function (fc) {
				capFC = fc;
				capFeatures = capSpineFeatures(fc);
				map.getSource('db-cap').setData({ type: 'FeatureCollection', features: capFeatures });
				phaseFilter();
				if (!capFramed && capFeatures.length) {
					capFramed = true;
					var b = new maplibregl.LngLatBounds();
					capFeatures.forEach(function (f) { var c = f.geometry && f.geometry.coordinates; if (c && f.geometry.type === 'Point') b.extend(c); });
					if (!b.isEmpty()) map.fitBounds(b, { padding: 60, maxZoom: 15, essential: true });
				}
			}).catch(function () {
				capNote.textContent = 'Capital project locations could not be loaded. This is a problem with this page, not a statement about the capital programme.';
			});
		}
		document.getElementById('cap-capital').addEventListener('change', loadCapital);
		agencySel.addEventListener('change', loadCapital);
		phaseBoxes.addEventListener('change', phaseFilter);
		loadCapital();

		// facilities: one domain at a time, fetched the first time it is ticked
		var facGroups = {}, facNote = document.getElementById('capFacilitiesNote'), facCounts = {}, facUnplaced = {};
		function facLegend() {
			var on = Object.keys(facCounts).filter(function (d) { return document.getElementById('cap-fac-' + d).checked; });
			facNote.hidden = !on.length;
			var shown = on.reduce(function (s, d) { return s + facCounts[d]; }, 0);
			var missing = on.reduce(function (s, d) { return s + (facUnplaced[d] || 0); }, 0);
			facNote.textContent = on.length ? plural(shown, 'facility', 'facilities') + ' shown' +
				(missing ? '; ' + missing.toLocaleString() + ' more have no location in the Facilities Database' : '') + '.' : '';
		}
		document.querySelectorAll('[data-facility]').forEach(function (box) {
			var d = box.dataset.facility, id = 'db-fac-' + d, loaded = false;
			box.addEventListener('change', function () {
				map.setLayoutProperty(id, 'visibility', box.checked ? 'visible' : 'none');
				facLegend();
				if (!box.checked || loaded) return;
				loaded = true;
				fetch(URLS.facilities + d).then(function (r) { if (!r.ok) throw r; return r.json(); }).then(function (fc) {
					facGroups[d] = fc.groups || [];
					facCounts[d] = fc.counts ? fc.counts.placed : fc.features.length;
				facUnplaced[d] = fc.counts ? fc.counts.unplaced : 0;
					map.getSource(id).setData(fc);
					facLegend();
				}).catch(function () {
					loaded = false;
					facNote.hidden = false;
					facNote.textContent = 'Facilities could not be loaded. This is a problem with this page, not a statement about City facilities.';
				});
			});
		});

		// ── step 3: the monthly overlay tiles (housing, zoning, planning areas, flood, more boundaries) ──
		// Each layer is added the first time its box is ticked: shapes beneath the place names, housing's
		// points beneath the projects. Colours: the City's own conventions (MapPage::ZONING, ::FLOOD_ZONES)
		// or the theme's categories; widths and opacities the theme's.
		var OVL_FILLS = [];
		function zoneColour() {
			var m = ['match', ['slice', ['get', 'zone'], 0, 1]];
			Object.keys(ZONING).forEach(function (k) { m.push(k.charAt(0), ZONING[k][1]); });
			m.push(THEME.colour('ct'));
			return m;
		}
		function floodColour() {
			var m = ['match', ['get', 'zone']];
			Object.keys(FLOOD).forEach(function (k) { m.push(k, FLOOD[k][1]); });
			m.push(THEME.colour('ct'));
			return m;
		}
		function addOverlay(group, layer, box) {
			var src = 'db-ovl-' + group, id = 'db-ovl-' + layer;
			if (map.getLayer(id) || map.getLayer(id + '-fill')) return true;
			if (!DBBasemap.tileSource(map, src, OVL[group])) return false;
			var below = DBBasemap.beneathLabels(map), at = { source: src, 'source-layer': layer };
			if (group === 'transit') {
				// a transit line in its operator's own colour (the MTA's, the Port Authority's, from their feeds);
				// bike routes in ONE muted colour, beneath the transit lines: by class they took the subway's
				// reds and greens and buried it (2026-11-18). A route's class is in its click.
				var bike = layer === 'bike_routes';
				var under = bike ? ['db-ovl-path_lines', 'db-ovl-subway_lines'].filter(function (l) { return map.getLayer(l); })[0] : null;
				map.addLayer(Object.assign({ id: id, type: 'line', layout: { 'line-cap': 'round', 'line-join': 'round' },
					paint: { 'line-color': bike ? THEME.category(6) : ['coalesce', ['get', 'color'], PRIMARY],
						'line-width': bike ? THEME.boundary.line : THEME.feature.line } }, at), under || 'db-cap');
				OVL_FILLS.push(id);
				return true;
			}
			if (group === 'stops') {
				// stations white, outlined; a bus stop small, from street zoom (11,496 of them)
				var bus = layer === 'bus_stops';
				map.addLayer(Object.assign({ id: id, type: 'circle', minzoom: bus ? 13 : 0,
					paint: { 'circle-radius': THEME.point.radius, 'circle-color': bus ? THEME.category(5) : WHITE,
						'circle-stroke-color': bus ? WHITE : PRIMARY, 'circle-stroke-width': THEME.point.stroke,
						'circle-opacity': THEME.point.opacity } }, at), 'db-cap');
				OVL_FILLS.push(id);
				return true;
			}
			if (layer === 'housing') {
				var types = ['match', ['get', 'type']];
				// new buildings green, alterations blue, demolitions red: the menu's swatches say the same (data-category)
				document.querySelectorAll('[data-housing-type]').forEach(function (b, i) { types.push(b.dataset.housingType, THEME.category([0, 5, 1][i])); });
				types.push(PRIMARY);
				map.addLayer(Object.assign({ id: id, type: 'circle', paint: { 'circle-radius': THEME.point.radius, 'circle-color': types,
					'circle-opacity': THEME.point.opacity, 'circle-stroke-color': WHITE, 'circle-stroke-width': THEME.point.stroke } }, at), 'db-cap');
				OVL_FILLS.push(id);
				return true;
			}
			var fill = layer === 'zoning_districts' ? zoneColour() : layer === 'pfirm2015' ? floodColour()
				: group === 'admin' ? THEME.category(+box.dataset.i + 3) : layer === 'mih' ? THEME.category(3) : layer === 'ih' ? THEME.category(4)
				: layer === 'commercial_overlays' ? ZONING.C[1] : PRIMARY;
			var opacity = group === 'admin' || layer === 'special_districts' || layer === 'commercial_overlays' ? THEME.boundary.fill : THEME.feature.fill;
			map.addLayer(Object.assign({ id: id + '-fill', type: 'fill', paint: { 'fill-color': fill, 'fill-opacity': opacity } }, at), below);
			var line = { 'line-color': fill, 'line-width': THEME.boundary.line };
			if (layer === 'special_districts') line['line-dasharray'] = THEME.dash;
			map.addLayer(Object.assign({ id: id + '-line', type: 'line', paint: line }, at), below);
			OVL_FILLS.push(id + '-fill');
			return true;
		}
		function setOverlay(box) {
			var group = box.dataset.overlay, layer = box.dataset.layers;
			if (box.checked && !addOverlay(group, layer, box)) { if (box.nodeType) box.checked = false; return; }
			['db-ovl-' + layer, 'db-ovl-' + layer + '-fill', 'db-ovl-' + layer + '-line'].forEach(function (l) {
				if (map.getLayer(l)) map.setLayoutProperty(l, 'visibility', box.checked ? 'visible' : 'none');
			});
			var key = document.querySelector('[data-legend="' + layer + '"]');
			if (key) key.hidden = !box.checked;
			if (layer === 'housing') document.getElementById('capHousingNote').hidden = !box.checked;
			if (layer === 'pfirm2015') document.getElementById('capFloodNote').hidden = !box.checked;
		}
		document.querySelectorAll('[data-overlay]').forEach(function (box) {
			box.addEventListener('change', function () { setOverlay(box); });
		});
		document.querySelectorAll('[data-ovl]').forEach(function (box) {
			box.addEventListener('change', function () {
				box.dataset.ovl.split(' ').forEach(function (pair) {
					var gl = pair.split(':');
					setOverlay({ checked: box.checked, dataset: { overlay: gl[0], layers: gl[1] } });
				});
				document.getElementById('capTransitNote').hidden = !document.querySelector('[data-ovl]:checked');
			});
		});
		function housingFilter() {
			if (!map.getLayer('db-ovl-housing')) return;
			var on = [];
			document.querySelectorAll('[data-housing-type]').forEach(function (b) { if (b.checked) on.push(b.dataset.housingType); });
			map.setFilter('db-ovl-housing', ['in', ['get', 'type'], ['literal', on]]);
		}
		document.querySelectorAll('[data-housing-type]').forEach(function (b) { b.addEventListener('change', housingFilter); });
		document.getElementById('ovl-housing') && document.getElementById('ovl-housing').addEventListener('change', housingFilter);

		// a boundary set shown before the points existed sits beneath them: move its names above the shapes
		Object.keys(sets).forEach(function (c) { var l = 'db-bnd-' + c + '-label'; if (sets[c] && map.getLayer(l)) map.moveLayer(l, 'db-sca-active'); });

		var activeByBldg = {}, scaFeatures = [];
		var coverage = document.getElementById('capCoverage'), unplacedNote = document.getElementById('capUnplacedNote');
		Promise.all([
			fetch(URLS.buildings).then(function (r) { return r.json(); }),
			fetch(URLS.active).then(function (r) { return r.json(); })
		]).then(function (res) {
			var b = res[0], a = res[1];
			if (!b.available) throw new Error(b.reason);
			map.getSource('db-sca').setData(b);
			scaFeatures = b.features;
			if (a.available) {
				map.getSource('db-sca-active').setData(a);
				a.features.forEach(function (f) { if (f.properties.bldg) activeByBldg[f.properties.bldg] = f.properties.projects; });
			}
			var c = b.counts;
			coverage.textContent = plural(c.projects_placed, 'project', 'projects') + ' at ' + plural(c.placed, 'building', 'buildings') +
				' on the map' + (a.available ? '; ' + plural(a.counts.projects, 'project', 'projects') + ' under construction now' : '') +
				(b.as_of ? '. SCA data as of ' + DBDate.date(b.as_of) : '') + '.';
			if (b.unplaced && b.unplaced.length) {
				var n = b.unplaced.reduce(function (s, u) { return s + u.projects; }, 0);
				unplacedNote.textContent = 'The City’s files give no location for ' + plural(b.unplaced.length, 'building', 'buildings') +
					' with ' + plural(n, 'project', 'projects') + ' (' + b.unplaced.slice(0, 4).map(function (u) { return u.school || u.bldg; }).join(', ') +
					(b.unplaced.length > 4 ? ', and others' : '') + '); they are not on the map.';
			}
		}).catch(function () {
			coverage.textContent = 'The School Construction Authority’s projects could not be loaded. This is a problem with this page, not a statement about school construction.';
			coverage.className = 'text-danger';
		});

		// status filters and the layers' own switches
		function applyFilters() {
			var on = Object.keys(STATUS).filter(function (s) { return document.getElementById('cap-status-' + s).checked; });
			map.setFilter('db-sca-points', on.length ? ['any'].concat(on.map(function (s) { return ['>', ['get', s], 0]; })) : ['==', 1, 0]);
			map.setLayoutProperty('db-sca-points', 'visibility', document.getElementById('cap-projects').checked ? 'visible' : 'none');
			map.setLayoutProperty('db-sca-active', 'visibility', document.getElementById('cap-active').checked ? 'visible' : 'none');
			document.querySelector('[data-legend="sca"]').hidden =
				!document.getElementById('cap-projects').checked && !document.getElementById('cap-active').checked;
			document.getElementById('capCoverage').hidden = document.querySelector('[data-legend="sca"]').hidden;
		}
		document.querySelectorAll('#cap-projects, #cap-active, [data-status]').forEach(function (b) { b.addEventListener('change', applyFilters); });
		applyFilters();

		var CLICKABLE = ['db-sca-points', 'db-sca-active', 'db-cap'].concat(FAC);
		// a district set's fill, while it is shown: a click inside a district names it (and, for a community
		// district, lists its board's budget requests)
		function boundaryFills() { return Object.keys(sets).filter(function (c) { return sets[c]; }).map(function (c) { return sets[c].fill; }); }
		function clickable() {
			return CLICKABLE.concat(OVL_FILLS, boundaryFills()).filter(function (l) { return map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none'; });
		}
		map.on('click', function (e) {
			var hit = map.queryRenderedFeatures(e.point, { layers: clickable() });
			var pt = hit.find(function (f) { return f.layer.id === 'db-sca-points'; });
			var act = hit.find(function (f) { return f.layer.id === 'db-sca-active'; });
			var other = hit.find(function (f) { return f.layer.id !== 'db-sca-points' && f.layer.id !== 'db-sca-active'; });
			if (!pt && !act && !other) return;
			var f = pt || act || other;
			map.getSource('db-sca-pick').setData({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: f.geometry, properties: {} }] });
			map.getSource('db-cap-outline').setData(FC0);
			if (!pt && !act) {
				// a point (a project, a facility, a request, a housing job) wins over the shapes under it
				var point = hit.find(function (h) { return h.layer.type === 'circle' && h.layer.id.indexOf('db-sca') !== 0; });
				if (!point) { showShapes(hit.filter(function (h) { return h.layer.id.indexOf('db-ovl-') === 0 || h.layer.id.indexOf('db-bnd-') === 0; })); return; }
				other = point;
				if (other.layer.id === 'db-ovl-housing') { showHousing(other.properties); return; }
				// a station or a stop: what it is, and the shapes under it
				if (other.layer.id.indexOf('db-ovl-') === 0) {
					showShapes([other].concat(hit.filter(function (h) { return h !== other && h.layer.id.indexOf('db-ovl-') === 0; })));
					return;
				}
				if (other.layer.id === 'db-cap') showCapital(other.properties);
				else showFacility(other.layer.id.replace('db-fac-', ''), other.properties);
				return;
			}
			if (pt) {
				var props = pt.properties;
				showBuilding(props, activeByBldg[props.bldg]);
			} else {
				var ap = Object.assign({}, act.properties);
				if (typeof ap.projects === 'string') ap.projects = JSON.parse(ap.projects);   // MapLibre serialises nested properties
				showActiveOnly(ap);
			}
		});
		map.on('mousemove', function (e) {
			map.getCanvas().style.cursor = map.queryRenderedFeatures(e.point, { layers: clickable() }).length ? 'pointer' : '';
		});

		// ── the map's search (DBMapSearch, the one every map uses): addresses, districts and coordinates are
		// built in; this map adds its capital projects by ID or name, and SCA's school buildings. A pick flies
		// there and opens it, the same as a click. ──
		function select(geom, fly) {
			map.getSource('db-sca-pick').setData({ type: 'FeatureCollection', features: [{ type: 'Feature', geometry: geom, properties: {} }] });
			map.getSource('db-cap-outline').setData(FC0);
			map.flyTo({ center: geom.coordinates, zoom: Math.max(map.getZoom(), fly || 16), essential: true });
		}
		function words(q) { return q.toLowerCase().split(/\s+/).filter(Boolean); }
		function hasAll(text, ws) { text = String(text || '').toLowerCase(); return ws.every(function (w) { return text.indexOf(w) > -1; }); }
		var ID_LIKE = /^[0-9a-z]{3}[0-9a-z-]{2,16}$/i;
		var projects = {
			label: 'Capital projects', icon: 'bank', kind: 'project',   // ?select=project:<id> (a project page's Open in Maps)
			find: function (q) {
				var feats = capFeatures;
				var id = q.replace(/\s+/g, '').toUpperCase(), ws = words(q), out = [];
				// ⚠ an EXACT id ranks first (0), a prefix next (1), a description last (2): a prefix-first list let
				// ?select=project:850HWK1000 open its sibling 850HWK1000A (review 2026-11-20 L14)
				feats.forEach(function (f) {
					var p = f.properties, pid = String((p.agency_key || '') + (p.fms_id || '')).toUpperCase(), fms = String(p.fms_id || '').toUpperCase();
					var exact = id.length >= 6 && (pid === id || fms === id);
					var byId = exact || (id.length >= 6 && ID_LIKE.test(id) && /\d/.test(id) && (pid.indexOf(id) === 0 || fms.indexOf(id) === 0));
					if (byId || (q.length >= 3 && hasAll(p.description, ws))) out.push({ f: f, rank: exact ? 0 : byId ? 1 : 2 });
				});
				out.sort(function (a, b) { return a.rank - b.rank; });
				var hasExact = out.length && out[0].rank === 0;
				var items = out.slice(0, 6).map(function (o) {
					var p = o.f.properties;
					return { label: p.description || ((p.agency_key || '') + (p.fms_id || '')), sub: (p.agency_key || '') + (p.fms_id || '') + (p.agency ? ' · ' + p.agency : ''),
						go: function () { select(o.f.geometry); showCapital(p); } };
				});
				if (hasExact || !(ID_LIKE.test(id) && /\d/.test(id) && /[A-Z]/.test(id))) return items;
				// an ID the map does not show (another agency is filtered, or the City publishes no location): ask its page's
				// api, and put it before any project the id is only the start of
				return fetch(URLS.capitalGeometry + encodeURIComponent(id))   // /get/capital/project/{id}: the project page's own payload
					.then(function (r) { return r.json(); }).then(function (d) {
					if (!d.found) return items;
					return [one(d)].concat(items).slice(0, 6);
				}).catch(function () { return items; });
				function one(d) {
					var h = d.header || {}, row = d.geometry && d.geometry.rows && d.geometry.rows[0], pid = d.id && d.id.maprojid || id;
					var href = '/p/' + encodeURIComponent(pid) + '_' + encodeURIComponent(slug(h.description || pid));
					if (row && row.centroid_lng != null) return { label: h.description || pid, sub: pid + (h.agency_acro ? ' · ' + h.agency_acro : '') + ' · not in the projects shown',
						go: function () { select({ type: 'Point', coordinates: [row.centroid_lng, row.centroid_lat] }); showCapital({ agency_key: d.id.agency_key, fms_id: d.id.fms_id, description: h.description, agency: h.agency_acro, category: h.type_category, geometry_kind: row.geom_kind }); } };
					return { label: h.description || pid, sub: pid + ' · the City publishes no location: open its page', go: function () { window.location.href = href; } };
				}
			}
		};
		var schools = {
			label: 'Schools (SCA buildings)', icon: 'mortarboard',
			find: function (q) {
				var ws = words(q), code = q.trim().toUpperCase();
				return scaFeatures.filter(function (f) {
					var p = f.properties;
					return String(p.bldg || '').toUpperCase() === code || (q.length >= 3 && hasAll(p.school, ws));
				}).slice(0, 6).map(function (f) {
					var p = f.properties;
					return { label: p.school || ('Building ' + p.bldg), sub: [UI.address(p.address), 'SCA building ' + p.bldg].filter(Boolean).join(' · '),
						go: function () { select(f.geometry); showBuilding(p, activeByBldg[p.bldg]); } };
				});
			}
		};
		DBMapSearch.attach({
			map: map, input: document.getElementById('capAddr'), list: document.getElementById('capSuggest'),
			providers: [projects, schools],
			// a district: shown, fitted, and named in the panel with its page (and a community district's requests)
			onDistrict: function (code, id, name, bbox) {
				var box = document.getElementById('cap-bnd-' + code);
				if (box && !box.checked) { box.checked = true; box.dispatchEvent(new Event('change', { bubbles: true })); }
				map.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 40, essential: true });
				var nodes = [el('h2', name, { class: 'h5 mb-1' })];
				if (BOUNDARY_PAGES.indexOf(code) > -1) nodes.push(el('a', 'Open its page', { href: '/d/' + code + '-' + encodeURIComponent(id) + '_' + slug(name), class: 'small' }));
				if (code === 'cd') {
					var reqs = el('div', null, { class: 'small' });
					reqs.appendChild(el('p', 'Loading this community board’s budget requests…', { class: 'db-my-muted' }));
					nodes.push(reqs);
					districtRequests({ id: id, name: name }, reqs);
				}
				openPanel(nodes);
			}
		});
	});
})();
</script>
@endsection
