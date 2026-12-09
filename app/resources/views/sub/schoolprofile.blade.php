<div class="inner_container">


	<div class="row justify-content-center map_right">

		@php
			// The school register (api modules/schoolregister): a report year '2025' is the 2024-25 school year.
			$ry = (int) ($school['report_year'] ?? 0);
			$schoolYear = $ry ? ($ry - 1) . '-' . substr((string) $ry, -2) : null;
			$placedBy = [
				'facdb_building' => "the Facilities Database's entry at its building",
				'facdb_name' => "the Facilities Database's entry of the same name",
				'building' => "its building's address in the School Construction Authority's files",
			][$school['place_source'] ?? ''] ?? null;
			$sd = $school['geo_district'] ?? null;
		@endphp
		@if (($school['lat'] ?? null) !== null)
			<div id="map_container" data-embed-hide class="col-lg-5 col-md-12 col-sm-12 col-12 mt-4" style="display:block; min-height:410px;">
				<!--
				<button id="map_button_alt" class="btn btn-outline map_btn" style="margin:0 20px 20px 10px; z-index: 10; max-width: 40px; float:right;" onclick="toggleMap();"><img src="/img/map_location.png" alt=""></button>
				-->
				<!-- toggles -->
				<div class="select_district" id="toggles" style="left:0px; top:10px;">
					<img src="/img/eyes.png" alt="">
					<ul class="inner_district">
						<li class="dropdown">
							<a class="dropdown-toggle" id="toggle_boundries" role="button" aria-haspopup="true" aria-expanded="true">Show District Boundaries</a>
							<div class="dropdown-menu" style="width:100%;padding:0px 0px 0px 10px;">
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="cd-switch">
									<label class="custom-control-label" for="cd-switch">Community Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="ed-switch">
									<label class="custom-control-label" for="ed-switch">Election Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="pp-switch">
									<label class="custom-control-label" for="pp-switch">Police Precincts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="dsny-switch">
									<label class="custom-control-label" for="dsny-switch">Sanitation Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="fb-switch">
									<label class="custom-control-label" for="fb-switch">Fire Battilion<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="sd-switch">
									<label class="custom-control-label" for="sd-switch">School Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="hc-switch">
									<label class="custom-control-label" for="hc-switch">Health Center Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="cc-switch">
									<label class="custom-control-label" for="cc-switch">City Council Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="nycongress-switch">
									<label class="custom-control-label" for="nycongress-switch">Congressional Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="sa-switch">
									<label class="custom-control-label" for="sa-switch">State Assembly Dist...<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="ss-switch">
									<label class="custom-control-label" for="ss-switch">State Senate Districts<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="bid-switch">
									<label class="custom-control-label" for="bid-switch">Business Improvem...<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="nta-switch">
									<label class="custom-control-label" for="nta-switch">Neighborhood Tab...<hr class="border-sample"></label>
								</div>
								<div class="custom-control custom-switch">
									<input type="checkbox" class="custom-control-input" id="zipcode-switch">
									<label class="custom-control-label" for="zipcode-switch">Zip Code<hr class="border-sample"></label>
								</div>
							</div>
						</li>
					</ul>
				</div>
				<!-- /toggles -->
				{{-- Open in Maps: Schools, this school's building selected (owner, 2026-11-20); #map is position: relative --}}
				<div id="map" class="map flex-fill d-flex" style="width:100%;height:100%;border:4px solid #112F4E; position:relative; min-height:400px;">
					<x-db.map-open :href="\App\Http\Controllers\MapPage::themeHref('map.schools', 'school:' . $school['location_code'], $school['name'])" /></div>
			</div>
		@endif

		<div class="col-lg-7 col-md-12 col-sm-12 col-12">
			<div class="db-profile-main mb-3">
				<div class="db-profile-kicker">
					<span class="db-type-label">School</span>
					<span class="db-badge db-badge-neutral">{{ ($school['charter'] ?? false) ? 'Charter' : 'DOE' }}</span>
					@if($school['level'] ?? null)
						<span class="db-badge db-badge-neutral">{{ $school['level'] }}</span>
					@endif
				</div>
				<h1 class="db-profile-title">{{ $school['name'] }}</h1>
				{{-- Follow this school (Following plan §6c): its building's SCA work and cafeteria inspections. --}}
				@if (!empty($school['dbn']) && preg_match('/^[0-9]{2}[A-Z][0-9]{3}$/', (string) $school['dbn']))
					<x-db.follow kind="school" :target="(string) $school['dbn']" :params="['code' => (string) $code, 'slug' => Str::slug($school['name'], '-')]" class="d-flex flex-wrap gap-2 mt-2" />
				@endif
			</div>

			<div class="row mx-0 my-1">
				<div class="col-lg-4 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Address</small><br />
					<h6>{{ $school['address'] ?? 'No address on record' }}@if($school['zipcode'] ?? null), {{ $school['zipcode'] }}@endif</h6>
				</div>
				<div class="col-lg-4 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Managed By</small><br />
					<h6>{{ ($school['charter'] ?? false) ? 'Charter' : 'DOE' }}</h6>
				</div>
				<div class="col-lg-4 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Level</small><br />
					<h6>{{ $school['level'] ?? '' }}</h6>
				</div>
			</div>

			<div class="row mx-0 mb-3">
				<div class="col-lg-4 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Facility Type</small><br />
					<h6>{{ $school['facdb_type'] ?? '' }}</h6>
				</div>
				<div class="col-lg-4 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Seats</small><br />
					<h6>{{ ($school['seats'] ?? null) ? number_format((int) $school['seats']) : '' }}</h6>
				</div>
				<div class="col-lg-4 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Principal and grades</small><br />
					{{-- No current City dataset names a school's principal or lists its grades: DOE's last list
					     with them was 2019-20's, so the page says so instead of showing 2019's (owner, 2026-11-30). --}}
					<p class="small text-muted mb-0">Not published: no current City dataset names a school's principal or lists its grades.</p>
				</div>
			</div>

			<h4>Profiles</h4>
			<div class="row mx-0 my-1">
				<div class="col-lg-6 col-md-6 col-sm-12 col-12">
					<small class="text-muted">DOE School Profile</small><br />
					<h6 class="text-break"><a href="https://www.schools.nyc.gov/schools/{{ $school['location_code'] }}" target="_blank">https://www.schools.nyc.gov/schools/{{ $school['location_code'] }}</a></h6>
				</div>
				<div class="col-lg-6 col-md-6 col-sm-12 col-12">
					<small class="text-muted">The City Mental Health Project</small><br />
					<h6 class="text-break"><a href="https://projects.thecity.nyc/school-mental-health/{{ $school['dbn'] }}" target="_blank">https://projects.thecity.nyc/school-mental-health/{{ $school['dbn'] }}</a></h6>
				</div>
			</div>

			<h4>Districts</h4>
			<div class="row mx-0 my-1">
				<div class="col-lg-3 col-md-3 col-sm-6 col-12">
					<small class="text-muted">School District</small><br />
					<h6>@if($sd)<a href="{{ route('districtsPreset', ['type' => 'sd', 'id' => $sd, 'dslug' => "school-district-{$sd}", 'section' => 'schools']) }}">{{ $sd }}</a>@endif</h6>
				</div>
				<div class="col-lg-3 col-md-3 col-sm-6 col-12">
					<small class="text-muted">Neighborhood (NTA)</small><br />
					<h6>{{ $school['nta2020'] ?? '' }}</h6>
				</div>
				<div class="col-lg-3 col-md-3 col-sm-6 col-12">
					<small class="text-muted">Council District</small><br />
					<h6>{{ $school['council'] ?? '' }}</h6>
				</div>
				<div class="col-lg-3 col-md-3 col-sm-6 col-12">
					<small class="text-muted">Community District</small><br />
					<h6>{{ $school['cd'] ?? '' }}</h6>
				</div>
			</div>

			<h4>IDs & Codes</h4>
			<div class="row mx-0 my-1 id_code_school">
				<div class="col-lg-3 col-md-4 col-sm-6 col-12">
					<small class="text-muted">DBN</small><br />
					<h6>{{ $school['dbn'] ?? '' }}</h6>
				</div>
				<div class="col-lg-3 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Location Code</small><br />
					<h6>{{ $school['location_code'] ?? '' }}</h6>
				</div>
				<div class="col-lg-3 col-md-4 col-sm-6 col-12">
					<small class="text-muted">Building Code</small><br />
					<h6>{{ str_replace(',', ', ', (string) ($school['bldgs'] ?? '')) }}</h6>
				</div>
				<div class="col-lg-3 col-md-4 col-sm-6 col-12">
					<small class="text-muted">BBL</small><br />
					<h6>{{ $school['bbl'] ?? '' }}</h6>
				</div>
				<div class="col-lg-3 col-md-4 col-sm-6 col-12">
					<small class="text-muted">BIN</small><br />
					<h6>{{ $school['bin'] ?? '' }}</h6>
				</div>
			</div>

			<p class="small text-muted mt-2 mb-0">
				@if($schoolYear)On DOE's {{ $schoolYear }} School Quality Reports. @endif
				@if($placedBy)Address and map point from {{ $placedBy }}.@else The City's current files place this school in no building with an address, so it has no address or map point here.@endif
			</p>

		</div>

	</div>


	<div id="stats_collapse" class="collapse show mt-3 mb-4">
		<div class="db-stat-grid">
			<div class="db-stat"><div class="db-stat-label">% Students in Poverty</div><div class="db-stat-value prj_stat" id="povetry_perc">&nbsp;</div></div>
			<div class="db-stat"><div class="db-stat-label"># of Students</div><div class="db-stat-value prj_stat" id="students_no">&nbsp;</div><div id="students_no_sub" class="db-stat-sub"></div></div>
			<div class="db-stat"><div class="db-stat-label"><x-db.term slug="school-capital-project">Projects</x-db.term></div><div class="db-stat-value prj_stat" id="prj_no">&nbsp;</div><div id="prj_no_sub" class="db-stat-sub"></div></div>
			<div class="db-stat"><div class="db-stat-label">Projects Budget</div><div class="db-stat-value prj_stat" id="prj_budget">&nbsp;</div><div id="prj_budget_sub" class="db-stat-sub"></div></div>
			<div class="db-stat"><div class="db-stat-label">Project Costs</div><div class="db-stat-value prj_stat" id="prj_costs">&nbsp;</div><div id="prj_costs_sub" class="db-stat-sub"></div></div>
			<div class="db-stat"><div class="db-stat-label">Project Cost per Student <x-db.provenance-mark tier="derived"><p class="mb-0">Calculated by Databook: the projects' spending to date divided by the students in the SCA's newest enrollment report.</p></x-db.provenance-mark></div><div class="db-stat-value prj_stat" id="pcosts_per_student">&nbsp;</div><div id="pcosts_per_student_sub" class="db-stat-sub"></div></div>
		</div>
		{{-- ⚠ A FAILED STATS REQUEST IS NOT A SCHOOL WITH NO DATA. Written by
		     `schoolStatTiles`; hidden while the figures are fine. Without it six
		     em dashes are indistinguishable from a school the City has never
		     spent anything on.
		     ⚠⚠ IT SITS OUTSIDE `.db-stat-grid`, AS IT DOES ON THE OTHER TWO
		     PAGES, AND THAT IS NOT COSMETIC. The grid is
		     `repeat(auto-fit, minmax(165px, 1fr))`, so a <p> inside it is a GRID
		     ITEM: measured at 1440 it rendered **186x110px** — a seventh
		     tile-shaped cell of wrapped text, against **1376x21** here. The
		     element existed, was visible and held the right sentence in both
		     positions, so only looking at the box caught it. --}}
		<p id="schoolStatsNote" class="text-muted small mb-0" style="display:none;"></p>
		@include('partials.school-project-sources', ['class' => 'mt-1'])
	</div>






		<div class="db-tabs-wrap org_headermenu">
		@if ($menu ?? null)
			<nav class="db-tabs submenu_org" aria-label="School sections">
				@foreach ($menu as $h=>$sect)
					@if (is_string($sect))
						<a class="db-tab @if ($active == $sect) is-active @endif" href="{{ route('schoolSection', ['code' => $code, 'slug' => Str::slug($school['name'], '-'), 'section' => $sect]) }}">{{ $slist[$sect] }}</a>
					@else
						<div class="db-tab-dd">
							<button type="button" class="db-tab @if (($activeDropDown ?? '') == $h) is-active @endif" data-dd aria-haspopup="true" aria-expanded="false" aria-controls="schooldd-{{ $loop->index }}">
								{{ $h }} <i class="bi bi-chevron-down db-caret"></i>
							</button>
							<div class="db-tab-menu" id="schooldd-{{ $loop->index }}" role="menu">
								@foreach ($sect as $subsect)
									<a role="menuitem" class="@if ($active == $subsect) is-active @endif" href="{{ route('schoolSection', ['code' => $code, 'slug' => Str::slug($school['name'], '-'), 'section' => $subsect]) }}">{{ $slist[$subsect] }}</a>
								@endforeach
							</div>
						</div>
					@endif
				@endforeach
				<a class="db-icon-btn share_icon_container" style="margin-left:auto; cursor:pointer;" data-bs-toggle="popover" data-content="Link copied to clipboard" placement="left" trigger="manual" title="Share direct link" onclick="copyLink();">
					<i class="bi bi-share"></i>
					<textarea id="details-permalink" class="details">{!! route('schoolSection', compact(['code', 'slug', 'section'])) !!}</textarea>
					<span id="details-addr"></span>
				</a>
			</nav>
		@endif
		</div>

</div>
