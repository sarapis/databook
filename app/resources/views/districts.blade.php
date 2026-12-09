@extends('layout')

@section('head')
	@if($noindex ?? null)
		<meta name="robots" content="noindex,nofollow">
	@else
		<meta name="description" content="{{ $snippet ?? '' }}" />
	@endif
	<style>#section_content:not(:empty) + .district-empty { display: none; }</style>

@endsection


@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
{{-- District-type switcher lives in the submenu now (sub/menubar districts config).
     These buttons are kept (hidden) ONLY as JS plumbing: orgSectionMapInit() inits the
     map by clicking #{type}-button, and changeToggle2() tracks state via .btn.active.
     Do not remove — removing them breaks initial map load + type switching. --}}
<div class="d-none" id="button-addon3" aria-hidden="true">
	<button class="btn" id="cd-button" type="button" onclick="changeToggle2('cd');">Community Districts</button>
	<button class="btn" id="cc-button" type="button" onclick="changeToggle2('cc');">City Council Districts</button>
	<button class="btn" id="nta-button" type="button" onclick="changeToggle2('nta');">Neighborhood (NTA)</button>
	<button class="btn" id="sd-button" type="button" onclick="changeToggle2('sd');">School Districts</button>
	<span trg=""></span>
</div>

<div class="inner_container">
	@if (empty($subview))
	{{-- Landing only: a district page (/d/…) opens on that district's own <h1>. --}}
	<div class="container">
		{{-- Titled by the menu's page (SiteNav::sections), /districts by the section. --}}
		<x-db.page-head :title="request()->is('districts/*') ? (['cd' => 'Community Districts', 'cc' => 'City Council', 'nta' => 'Neighborhoods (NTA)', 'sd' => 'School Districts'][$type] ?? 'Districts') : 'Districts'"
			description="What the City records for one district: budget requests, Council discretionary funding, capital projects, facilities, schools and more. Click a district on the map or search an address." />
	</div>
	@endif
	{{-- Full-bleed map stage; all overlay chrome is absolutely positioned inside it. --}}
	{{-- float:none/width:100% override the legacy `#map_container{float:right}` rule, which
	     collapsed this to 0 width once the old .row/.col-12 flex wrapper was removed. --}}
	<div id="map_container" class="db-map-stage" data-embed-hide style="position:relative; float:none; width:100%; height:min(70vh, 720px); min-height:480px;">
		<div class="map-loading" style="display:none; position:absolute; top:0; left:0; right:0; bottom:0; background:rgba(255,255,255,0.8); z-index:1000; align-items:center; justify-content:center;">
			<div style="text-align:center;">
				<div class="spinner-border text-primary" role="status" style="width:3rem; height:3rem;"></div>
				<div class="mt-2 text-muted">Loading map data...</div>
			</div>
		</div>
		<div id="map" class="map" style="width:100%;height:100%;"></div>

		{{-- Address search, top-left --}}
		<div class="db-map-search" style="top: var(--db-space-2); left: var(--db-space-2);">
			<i class="bi bi-search"></i>
			<input id="addrSearch" type="text" placeholder="Search an address…" aria-label="Enter address to find districts" aria-describedby="searchBtn">
			<button class="db-map-search-go" id="searchBtn" type="button" onclick="addrSearch();" data-bs-toggle="popover" data-content="" data-placement="bottom" data-trigger="manual" aria-label="Search address"><i class="bi bi-arrow-right"></i></button>
		</div>

		{{-- "Show District Boundaries" overlay control, top-right --}}
		<div class="db-map-control" id="boundaries-control" style="top: var(--db-space-2); right: var(--db-space-2);">
			<button type="button" class="db-btn db-btn-outline db-btn-sm" id="boundaries-toggle" aria-haspopup="true" aria-expanded="false" style="background:var(--db-white);">
				<i class="bi bi-bounding-box-circles"></i> Show District Boundaries <i class="bi bi-chevron-down db-caret"></i>
			</button>
			<div class="db-map-control-menu" id="boundaries_controls">
				<p class="db-map-control-label">Overlay boundaries</p>
				@php
					$boundaryLayers = [
						'cd' => 'Community Districts',
						'ed' => 'Election Districts',
						'pp' => 'Police Precincts',
						'dsny' => 'Sanitation Districts',
						'fb' => 'Fire Battalions',
						'sd' => 'School Districts',
						'hc' => 'Health Center Districts',
						'cc' => 'City Council Districts',
						'nycongress' => 'Congressional Districts',
						'sa' => 'State Assembly Districts',
						'ss' => 'State Senate Districts',
						'bid' => 'Business Improvement Districts',
						'nta' => 'Neighborhood Tabulation Areas',
						'zipcode' => 'Zip Code',
					];
				@endphp
				@foreach ($boundaryLayers as $code => $label)
					<label class="db-map-control-row" for="{{ $code }}-switch">
						<input type="checkbox" id="{{ $code }}-switch">
						<span>{{ $label }}</span>
						<hr class="border-sample db-map-swatch">
					</label>
				@endforeach
			</div>
		</div>

		{{-- Legend for what the map draws on load. The district swatch and name follow
		     the type (changeToggle2 sets them from script.js's `zones`). The projects
		     are coloured and keyed by phase from script.js's CAP_PHASES, the one owner
		     every capital map uses, and the coverage line is the endpoint's own
		     sentence. The school-district view draws schools instead of projects. --}}
		<div class="db-map-legend" id="districtLegend" aria-label="Map legend">
			<div class="db-map-legend-row">
				<span class="db-map-legend-fill" id="districtLegendFill"></span>
				<span><span id="districtLegendName">Community districts</span>: click one to see its data</span>
			</div>
			<div id="districtLegendProjects">
				<div class="db-map-legend-title">Capital projects, by phase</div>
				<div id="districtLegendPhases"></div>
			</div>
			<div id="districtLegendSchools" hidden>
				{{-- The dot is the map's own school colour (js/script.js CAP_PHASE_OTHER, the markers'
				     default), read from there so the legend cannot drift from the map. --}}
				<div class="db-map-legend-row"><span class="db-map-legend-dot" id="districtLegendSchoolDot"></span> Schools</div>
				<script>(function () { var d = document.getElementById('districtLegendSchoolDot'); if (d && window.CAP_PHASE_OTHER) d.style.background = CAP_PHASE_OTHER[1]; })();</script>
			</div>
		</div>
	</div>

	<div class="container">
		<p class="text-muted small mt-2 mb-0" id="districtLegendCoverage" data-embed-hide></p>
		<div class="row justify-content-center">
			{{-- ⚠ Keep the section on ONE line: the empty state below shows while it is
			     `:empty`, and any whitespace inside counts as content. mapAction() fills
			     it on a click; changeToggle2() empties it again on a switch to or from
			     school districts, which brings the empty state back. --}}
			<div id="section_content" class="col-12 mb-4 p-0 district_section">{!! $subview ?? '' !!}</div>
			<div class="db-empty district-empty col-12 mb-4" data-embed-hide>
				<div class="db-empty-icon"><i class="bi bi-geo-alt"></i></div>
				<div class="db-empty-title">No district selected</div>
				<div class="db-empty-text">Click a district on the map, or search an address, and its data appears here.</div>
			</div>
		</div>
	</div>
</div>
	<script src="https://typeahead.js.org/releases/latest/typeahead.bundle.js"></script>
	@include('sub.address-districts-js')
	<script>

		var globfilter = []
		var defSection = '{{ $section ?? '' }}'
		var defId = '{{ $id ?? '' }}'
		var menu = {{ Js::from($menu) }}

		function getBounds(coords, bounds) {		// recursively walks over multilevel object calculating leaves-points coords
			if (typeof coords[0][0] == 'object')
				return coords.reduce(function (bounds, subcoords) {
						return getBounds(subcoords, bounds)
					},
					bounds
				)
			else {
				return coords.reduce(function (bounds, coord) {
							return bounds.extend(coord);
						}, (typeof bounds == 'undefined') ? new maplibregl.LngLatBounds(coords[0], coords[0]) : bounds
					);
			}
		}

		// Inside a map's expanded panel (?embed=map; owner, 2026-11-19) this page draws no map of its own: a section
		// tab loads its section and nothing else (the map beside it is the map)
		var DB_EMBED = document.body.classList.contains('db-embedded');
		function mapAction(filter, type, sect, reloadSection=true) {
			if (DB_EMBED) {
				// a section's markup comes with its heading empty (the map named it): keep the name it had
				var name = $('#section_content h1').first().text();
				$.get(`/districtXHR/${type}/{{ $id }}/${sect}`, function (html) {
					if (!reloadSection) return;
					$('#section_content').html(html);
					var h = $('#section_content h1').first(); if (!h.text().trim()) h.text(name);
				});
				return;
			}
			$('.map-loading').show()
			if (sect == 'inherit')
				if ($('.dsmenu.is-active').length) {
					sect = $('.dsmenu.is-active').attr('id').replace('dsmenu-', '')
				} else {
					//sect = '{{ array_keys($slist)[0] }}'
					sect = menu[type][0]
				}
			globfilter = filter

			$.get(`/districtXHR/${type}/${filter[2]}/${sect}`, function (html) {
				if (reloadSection) {
					$('#section_content').html(html)
				}

				window.setTimeout(function (){
					var features = map.querySourceFeatures(type, {
						filter: filter
					});
					//console.log(filter, features, features.length)
					if (features.length) {
						var title = features[0].properties['nameCol']
						var center = getBounds(features[0].geometry.coordinates).getCenter()
						{{-- ⚠ ONE OWNER. This map was typed here as well as in Schema.php and
						     Organizations::sitemap(); emitting it from PHP keeps the JS reading
						     the same values the server-rendered titles use. See
						     App\Custom\DistrictName.
						     ⚠⚠ THE SEMICOLON IS LOAD-BEARING — A BLADE COMMENT EATS THE NEWLINE
						     AFTER IT. The line above this one used to end in a newline, so
						     automatic semicolon insertion closed the statement; with a comment
						     before it, `tt = {…}` and the `$(…)` below rendered on ONE line and
						     the whole block threw `Unexpected identifier '$'` — every function
						     on /districts undefined, while the page still returned 200. Same
						     family as the documented Blade-directive-inside-a-JS-comment trap.
						     Caught by verify_uncaught_js, not by reading the diff. --}}
						tt = @json(\App\Custom\DistrictName::PREFIX);
						$('#section_content h1').html(tt[type]+title)
						$('#details-permalink').text($('#details-permalink').text().replace('dslug', slug(tt[type]+title)))
						$('.map-loading').hide()
						window.setTimeout(function (){
							map.flyTo({
								center: center,
								speed: 0.4
							});
							}, 1000
						)
					} else {
						$('.map-loading').hide()
					}
				}, 1000);
			})
		}


		function addrSearchPopover(msg) {
			$('#searchBtn').attr('data-content', msg)
			$('#searchBtn').popover('show')
			setTimeout(function(){
				$('#searchBtn').popover('hide')
			}, 2000);
		}


		function addrSearch() {
			var addr = $('#addrSearch').val()
			if (!addr || (addr.length < 6)) {
				addrSearchPopover('Please enter valid address')
				return
			}

			dbAddressLookup(addr, function (r) {
					var addr = `${r.houseNumber} ${r.firstStreetNameNormalized}, ${r.uspsPreferredCityName}`.replace('  ', ' ').replace(' ,', '')
					var description = `
						<h4 style="font-size:18px;">${addr}</h4>
						<table><tbody>
							<tr><th scope="row">Community District</th>
								<td>
									<a href="/d/cd-${r.communityDistrict}-community-district-${r.communityDistrict}/city-council-discretionary">${r.communityDistrict}</a>
									<a id="cd-agency" style="display:none;" target="_blank"><i class="bi bi-link-45deg"></i></a>
									<a id="cd-url" style="display:none;" target="_blank"><i class="bi bi-box-arrow-up-right"></i></a>
								</td>
							</tr>
							<tr><th scope="row">City Council District</th>
								<td>
									<a href="/d/cc-${r.cityCouncilDistrict.replace(/^0+/g, '')}-city-council-district-${r.cityCouncilDistrict.replace(/^0+/g, '')}/city-council-discretionary">${r.cityCouncilDistrict}</a>
									<a id="cc-agency" style="display:none;" target="_blank"><i class="bi bi-link-45deg"></i></a>
									<a id="cc-url" style="display:none;" target="_blank"><i class="bi bi-box-arrow-up-right"></i></a>
								</td>
							</tr>
							{{--<tr><th scope="row">Neighborhood (NTA)</th><td><a href="/d/nta-${r.nta}-${r.nta}/city-council-discretionary">${r.nta}</a></td></tr>--}}
							<tr><th scope="row">School District</th>
								<td>
									<a href="/d/sd-${r.communitySchoolDistrict}-community-school-district-${r.communitySchoolDistrict}/schools">${r.communitySchoolDistrict}</a>
								</td>
							</tr>
							<tr><th scope="row">Zip Code</th><td>${r.zipCode}</td></tr>
							<tr><th scope="row">Election District</th><td>${r.electionDistrict}</td></tr>
							<tr><th scope="row">State Assembly District</th><td>${r.assemblyDistrict}</td></tr>
							<tr><th scope="row">State Senate District</th><td>${r.stateSenatorialDistrict}</td></tr>
							<tr><th scope="row">Congressional District</th><td>${r.congressionalDistrict}</td></tr>
							<tr><th scope="row">Police Precinct</th><td>${r.policePrecinct}</td></tr>
							<tr><th scope="row">Sanitation District</th><td>${r.sanitationDistrict}</td></tr>
							<tr><th scope="row">Fire Company</th><td>${r.fireCompany}</td></tr>
							<tr><th scope="row">Health Center District</th><td>${r.healthCenterDistrict}</td></tr>
						</tbody></table>`

					map.fitBounds([
						[r.longitude - 0.002,r.latitude - 0.0005], // southwestern corner of the bounds
						[r.longitude + 0.002,r.latitude + 0.0035] // northeastern corner of the bounds
					], {
						padding: [50, 50],
						maxZoom: 18,
						duration: 1000,
						animate: true,
						essential: true,
					})

					if (popup)
						popup.remove()

					popup = new maplibregl.Popup()
						.setLngLat([r.longitude,r.latitude])
						.setHTML(description)
						.addTo(map)

					// The community board and council member's org, when Databook has one. ⚠ The URL carries
					// its placeholder as `@@@` (it was replaced only in its encoded form, so it asked for
					// /bycd/@@@); a lookup with no row hides the link (fapireq's three shapes, never data[0] bare).
					var agencyLink = function (tpl, id, kind) {
						if (!id) return;
						fapireq(tpl.replace(/@@@|%40%40%40/, encodeURIComponent(id.replace(/^0+/g, ''))), function (resp) {
							var org = resp && resp.data && resp.data[0];
							if (!org || !org.id) return;
							$('#' + kind + '-agency').attr('href', '/organization/' + org.id).show();
							if (org.url) $('#' + kind + '-url').attr('href', org.url).show();
						});
					};
					agencyLink({{ Js::from($cdAgencyUrl) }}, r.communityDistrict, 'cd');
					agencyLink({{ Js::from($ccAgencyUrl) }}, r.cityCouncilDistrict, 'cc');
			}, function () { addrSearchPopover('Not found, please try again') });
		}

		$(document).ready(function() {
			if (DB_EMBED) return;   // no map to start (see mapAction)
			orgSectionMapInit({{ Js::from($map) }}, {!! $type ? "'{$type}'" : "''" !!});

			{{-- ⚠⚠ THIS BLOCK IS COMMENTED OUT DELIBERATELY AND MUST STAY THAT WAY,
			     and the page draws its projects anyway. Checked 2026-09-14 because
			     this is the last page calling `projectsMapDrawFeatures` with no
			     hold-and-draw guard, and the question was whether the style-vs-data
			     race is reachable here. IT IS NOT, measured rather than reasoned:

			     `showObjects` is reached ONLY through `changeToggle2`, and
			     `changeToggle2` is reached only from the four `#{type}-button`
			     onclick attributes — plus ONE programmatic click, which
			     `orgSectionMapInit` (script.js) fires from INSIDE `map.on('load')`
			     behind a 500ms setTimeout. So every path runs after the style has
			     loaded. ⭐ And `changeToggle2` calls `map.setLayoutProperty` several
			     lines BEFORE it reaches `showObjects`, so an early call would throw
			     there first: the race would not even be the first failure.

			     ⚠ The `''` filterType branch cannot occur either — the controller
			     passes `$type ?? 'cd'`, so this view is never handed an empty type.

			     ⭐ Restoring this block would draw `$prjUrl` a SECOND time, since
			     that programmatic click already draws it. Measured on the rendered
			     page (map GEOMETRY, never pixels): /districts 3,077 source features
			     with `cd-button` active, 0 uncaught JS, container 1400x630.
			     /districts/sd draws 2,190 — ⚠ it reads 0 on a LOCAL stack, which is
			     the documented local-data-gating trap and not a defect:
			     `/get/schools/geojson` serves `{"rows":[]}` locally and 2,190 on
			     prod. Verify this page's sd branch on prod or not at all. --}}

			$('.dropdown-menu').click(function (e) {
				e.stopPropagation();
			});

			// "Show District Boundaries" overlay control (.db-map-control) — open/close,
			// aria sync, outside-click close. Replaces the old Bootstrap dropdown.
			var boundariesControl = document.getElementById('boundaries-control');
			var boundariesToggle = document.getElementById('boundaries-toggle');
			if (boundariesControl && boundariesToggle) {
				boundariesToggle.addEventListener('click', function (e) {
					e.stopPropagation();
					var open = boundariesControl.classList.toggle('is-open');
					boundariesToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
				});
				document.addEventListener('click', function (e) {
					if (!e.target.closest || !e.target.closest('#boundaries-control')) {
						boundariesControl.classList.remove('is-open');
						boundariesToggle.setAttribute('aria-expanded', 'false');
					}
				});
			}

		})


		function showObjects(url) {
			fapireq(url, function (jj) {
				//console.log(jj)
				var features = []
				jj.data.forEach(function (j) {
					try {
						// parseGeoJSON tries the value AS SERVED first. The two replaces
						// this line used to apply broke 5 of the 3,082 projects (names like
						// 6" sewers, Plaza "A"), which silently vanished from every district
						// map; all 3,082 parse as served (measured 2026-09-29).
						geo_json = parseGeoJSON(j['GEO_JSON'])
						geo_json.properties['AG_ID'] = j['wegov-org-id']
						features.push(geo_json)
					} catch (error) {
						console.error(error);
					}
				})
				projectsMapDrawFeatures(features, false);
				$('.map-loading').hide()
			});
		}


		// Capital projects from the spine (`/get/capital/geojson`, centroids), the source
		// /projects and every other capital map read. ⚠ This map drew the retired
		// series' GEO_JSON (`/get/capitalprojects/geojson`, ~10.8 MB of footprints)
		// coloured by Ten-Year category, so its dots meant something else here.
		$('#districtLegendPhases').html(capPhaseLegendHTML());
		function showProjects(url) {
			$.ajax({
				url: url,
				dataType: 'json',
				success: function (fc) {
					projectsMapDrawFeatures(capSpineFeatures(fc), false);
					// The endpoint's own sentence: only some projects have a published
					// location, and the map must not read as the whole programme.
					$('#districtLegendCoverage').text(fc && fc.coverage && fc.coverage.note ? fc.coverage.note : '');
					$('.map-loading').hide();
				},
				error: function () {
					$('#districtLegendCoverage').text('Project locations could not be loaded. This is a problem with this page, not a statement about the capital programme.');
					$('.map-loading').hide();
				}
			});
		}

		function changeToggle2 (type) {
			var prev_type = ($('.btn.active').attr('id')) ? $('.btn.active').attr('id').replace('-button', '') : null;
			if ((type == 'sd' && prev_type != 'sd') || (type != 'sd' && (prev_type == 'sd' || prev_type == null)))	 {
				$('.map-loading').show()
			}
			if ((type == 'sd' && prev_type != 'sd' && prev_type != null) || (type != 'sd' && prev_type == 'sd'))	 {
				defId = null
				defSection = null
				$('#section_content').html('')
			}

			['cd', 'cc', 'nta', 'sd'].forEach(function(i) {
				if (i == type) {
					boundaryLoad(type);   // its file loads now, not at map load (script.js)
					map.setLayoutProperty(type + 'FL', 'visibility', 'visible');
					map.setLayoutProperty(type + 'FS', 'visibility', 'visible');
					map.setLayoutProperty(type + 'FH', 'visibility', 'visible');
					map.setLayoutProperty(type + 'FHH', 'visibility', 'visible');
				} else {
					map.setLayoutProperty(i + 'FL', 'visibility', 'none');
					map.setLayoutProperty(i + 'FS', 'visibility', 'none');
					map.setLayoutProperty(i + 'FH', 'visibility', 'none');
					map.setLayoutProperty(i + 'FHH', 'visibility', 'none');
				}
			})
			$('#button-addon3 span').attr('trg', type);

			var id = defId
			defId = null

			var section = defSection ? defSection : 'inherit'
			defSection = null

			if (id) {
				var tmpfilter = ['in', filtFields[type], id]
				mapAction(tmpfilter, type, section, false);
				map.setFilter(type+'FH', tmpfilter);
				//html = $('html').innerHTML()
				//title = '{{ $pagetitle }}';
				//window.history.pushState({'html': html, 'pageTitle': title}, '', '{{ route('districts') }}');
				//window.history.pushState(null, '', '{{ route('districts') }}');
			}

			var legendNames = {cd: 'Community districts', cc: 'City Council districts', nta: 'Neighborhoods (NTA)', sd: 'School districts'};
			$('#districtLegendName').text(legendNames[type] || '');
			$('#districtLegendFill').css({'background-color': zones[type], 'border-color': zones[type], 'opacity': 0.6});
			$('#districtLegendProjects').prop('hidden', type == 'sd');
			$('#districtLegendSchools').prop('hidden', type != 'sd');
			if (type == 'sd') $('#districtLegendCoverage').text('');

			$('#button-addon3 button').removeClass('active');
			$(`#${type}-button`).addClass('active');

			if (type == 'sd' && prev_type != 'sd') {
				showObjects({{ Js::from($schoolsUrl) }})
			} else if (type != 'sd' && (prev_type == 'sd' || prev_type == null)) {
				showProjects({{ Js::from($prjUrl) }});
			}

		}

		$('#toggle_boundries').click( function (e) {
			$(this).next('.dropdown-menu').toggleClass('show');
		})


		var autocomplete = new Bloodhound({
		  datumTokenizer: Bloodhound.tokenizers.whitespace,
		  queryTokenizer: Bloodhound.tokenizers.whitespace,
		  remote: {
			url: 'https://geosearch.planninglabs.nyc/v2/autocomplete?text=%QUERY',
			wildcard: '%QUERY',
			transform: function (resp) {
			  var rr = []
			  resp.features.forEach(function (f) {
				  rr.push(f['properties']['label'].replace('NY, ', ''))
			  })
			  return rr
			}
		  }
		});
		$('#addrSearch').typeahead(null, {
		  name: 'autocomplete',
		  limit: 16,
		  source: autocomplete
		});

		autocomplete.clearPrefetchCache();
		autocomplete.initialize(true);


	</script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/dataTables.buttons.min.js"></script>
	<script type="text/javascript" language="javascript" src="https://cdn.datatables.net/buttons/1.6.5/js/buttons.colVis.min.js"></script>
	<link rel="stylesheet" type="text/css" href="https://cdn.datatables.net/buttons/1.6.5/css/buttons.dataTables.min.css"/>
	<script type="application/ld+json">@json($schema ?? [])</script>
@endsection
