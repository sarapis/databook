@extends('layout')


@section('head')
	<meta name="description" content="Databook combines dozens of open datasets to help people better understand New York City’s government." />
@endsection


@section('menubar')
	@include('sub.menubar', ['active' => null])
@endsection


@section('content')
<!-- Hero (db-* design system) — centered intro, shown once per device (first visit),
     dismissible. Hidden by default; an inline script reveals it for first-timers. -->
<div class="db-hero" id="dbHero" style="display:none;">
	<button type="button" class="db-hero-close" id="dbHeroClose" aria-label="Dismiss intro">&times;</button>
	<div class="inner_container">
		<div class="db-hero-inner is-centered">
			<div class="db-hero-copy">
				<h1>Understand how New York City government works.</h1>
				<p>Databook combines dozens of official open datasets — agencies, people, jobs, capital projects, procurement, and more — into one searchable picture of the city.</p>
				<form class="db-hero-search" action="{{ route('search') }}" method="get" role="search" style="margin: var(--db-space-3) auto 0; max-width: 520px;">
					<i class="bi bi-search"></i>
					<input type="search" name="q" placeholder="Search organizations, people, contracts…" aria-label="Search Databook">
				</form>
			</div>
		</div>
	</div>
</div>
<script>
(function () {
	var hero = document.getElementById('dbHero');
	if (!hero) return;
	var SEEN = 'db_hero_seen';
	var seen;
	try { seen = localStorage.getItem(SEEN); } catch (e) { seen = null; }
	if (!seen) {
		hero.style.display = '';                       // first visit on this device → show once
		try { localStorage.setItem(SEEN, '1'); } catch (e) {}
	}
	var close = document.getElementById('dbHeroClose');
	if (close) close.addEventListener('click', function () {
		hero.style.display = 'none';
		try { localStorage.setItem(SEEN, '1'); } catch (e) {}
	});
})();
</script>

{{-- ⚠ `db-home` EXISTS TO SCOPE THE BAND. The approved treatment was demonstrated
     against `.inner_container`, which is used by 93 views — styling it would have
     repainted every page on the site under a "landing only" heading. Everything in
     the style block below is namespaced to this class or to briefing-only
     selectors that appear in no other view. --}}
<div class="inner_container db-home">
	@include('partials.home-civil-service', ['exams' => $exams ?? null])
	<!-- Morning Briefing Dashboard -->
	<style>
		/* ── The approved treatment (Devin, 2026-08-13): the briefing sits on a
		   faint navy band and its time windows become cards floating on it, which
		   is what the styleguide and the sibling properties already look like.
		   ⚠ Every colour below is a token. The block used to carry Bootstrap and
		   Tailwind-family literals (var(--db-text-muted), var(--db-navy-050), var(--db-navy-100), var(--db-gray-400), var(--db-accent))
		   that belong to no palette this site owns. ── */
		.db-home { background: var(--db-navy-050); padding-bottom: var(--db-space-3); }
		/* The date chip: a navy pill on the City Briefing's section head (the one .briefing-date on the page). */
		.db-section-head .briefing-date {
			background: var(--db-navy-100); color: var(--db-navy-600);
			border-radius: var(--db-radius); padding: 1px 8px;
			font-size: 12.5px; font-weight: 600; border: 0;
		}
		/* ── The briefing as TABS (owner, 2026-11-04: "greatly reduce the height"; it was
		   ~1,500px of six stacked lists). One tab per section group, its count beside it; the
		   open tab shows its first six items and "Show all" opens the rest in place. ── */
		.briefing-tabs {
			display: flex; gap: 2px; overflow-x: auto; scrollbar-width: none;
			border-bottom: 1px solid var(--db-navy-100); margin-top: 6px;
		}
		.briefing-tab {
			display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0;
			padding: 8px 12px; font-size: 14px; font-weight: 600; white-space: nowrap;
			color: var(--db-text); background: none; border: 0;
			border-bottom: 3px solid transparent; margin-bottom: -1px; cursor: pointer;
		}
		.briefing-tab:hover { color: var(--db-primary); }
		.briefing-tab:focus-visible { outline: 2px solid var(--db-accent); outline-offset: -2px; }
		.briefing-tab[aria-selected="true"] { color: var(--db-primary); border-bottom-color: var(--db-primary); }
		/* The section's own hue (the .badge-* class below sets `color`). */
		.briefing-tab .briefing-dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
		.briefing-tab .tab-count {
			font-size: 12px; font-weight: 600; border-radius: 999px; padding: 0 7px;
			background: var(--db-gray-200); color: var(--db-text);
		}
		.briefing-tab[aria-selected="true"] .tab-count { background: var(--db-primary); color: var(--db-white); }
		.briefing-rows { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 24px; }
		.briefing-row {
			display: grid; grid-template-columns: 84px minmax(0, 1fr) auto; gap: 10px; align-items: baseline;
			padding: 8px 0; border-bottom: 1px solid var(--db-navy-100); font-size: 14px;
			color: var(--db-text); text-decoration: none;
		}
		.briefing-row:hover { background: var(--db-white); color: var(--db-primary); text-decoration: none; }
		.briefing-when { font-size: 12px; font-weight: 600; color: var(--db-primary); white-space: nowrap; }
		.briefing-when.is-today {
			justify-self: start; background: var(--db-primary); color: var(--db-white);
			border-radius: var(--db-radius); padding: 1px 6px;
		}
		.briefing-title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.briefing-meta { font-size: 12px; color: var(--db-text-muted); white-space: nowrap; }
		.briefing-more {
			margin-top: 8px; padding: 0; border: 0; background: none;
			font-size: 13px; font-weight: 600; color: var(--db-link, var(--db-primary));
		}
		.briefing-more:hover { text-decoration: underline; }
		@media (max-width: 991.98px) {
			.briefing-rows { grid-template-columns: minmax(0, 1fr); }
			.briefing-row { grid-template-columns: 72px minmax(0, 1fr); }
			.briefing-meta { display: none; }
		}
		/* ⚠ CATEGORICAL, NOT DRIFT. One hue per briefing section — the same job
		   DBChart.palette does for charts. Mapping these onto brand tokens would
		   delete the distinction they carry, so they stay as published. */
		.badge-hearing { background: #dbeafe; color: #1e40af; }
		.badge-rules { background: #ede9fe; color: #6b21a8; }
		.badge-contracts { background: #ffedd5; color: #c2410c; }
		.badge-solicitations { background: #fef9c3; color: #a16207; }
		.badge-capital { background: #dcfce7; color: #166534; }
		.badge-jobs { background: #ccfbf1; color: #0f766e; }
		.badge-personnel { background: #f3f4f6; color: #4b5563; }
		.badge-schools { background: #fce7f3; color: #9d174d; }
		.badge-vendors { background: #ede9fe; color: #7c3aed; }
		/* Scrollbar */ /* the tab strip scrolls sideways on a phone, without a bar */
		.briefing-tabs::-webkit-scrollbar { display: none; }
	</style>

    <div class="homeround_content">

		<x-db.section-head title="City Briefing" icon="buildings">
			<x-slot:aside><span class="briefing-date" id="briefingDate"></span></x-slot:aside>
		</x-db.section-head>
		<div class="briefing-panels">
			{{-- Tabs and their panel are drawn from the api's feed (/pipeline/briefing). --}}
			<div class="briefing-tabs" id="briefingTabs" role="tablist" aria-label="City Briefing sections"></div>
			<div id="tickerFeed" role="tabpanel" aria-labelledby="briefingTabs"></div>
		</div>
		@include('partials.home.city-news')
	
		<style>
			.home-card {
				border: 1px solid var(--db-border);
				border-radius: var(--db-radius);
				padding: var(--db-space-2);
				height: 100%;
				transition: border-color var(--db-transition), background-color var(--db-transition), box-shadow var(--db-transition);
				text-decoration: none;
				color: inherit;
				display: block;
			}
			/* A tile's three figures sit side by side: one tile a row on a phone, two from 768px,
			   four from 1200px (owner, 2026-11-05). At 1200-1399px a tile is 261-311px wide, so
			   its figures there are a size smaller with no gutter (the labels' 11px is inline,
			   hence !important). Measured 390-1920px: no label or figure wider than its column. */
			.home-card .row { --bs-gutter-x: .25rem; }
			@media (min-width: 1200px) and (max-width: 1399.98px) {
				.home-card .row { --bs-gutter-x: 0; }
				.home-card .row strong { font-size: 15px; }
				.home-card .row .col-4 > div { font-size: 10px !important; }
			}
			.home-card:hover {
				border-color: var(--db-border-strong);
				background-color: var(--db-navy-050);
				box-shadow: var(--db-shadow-md);
				text-decoration: none;
				color: inherit;
			}
			/* Blog article cards hover */
			.col-md-4 .card { transition: border-color var(--db-transition), box-shadow var(--db-transition); }
			.col-md-4 a:hover .card {
				border-color: var(--db-border-strong) !important;
				box-shadow: var(--db-shadow-md) !important;
			}
		</style>

		<!-- Our Data -->
		<x-db.section-head title="Our Data" icon="bar-chart" :more="route('about.tables')" more-label="Learn more" />
		<p class="text-muted" style="margin: 8px 0 12px; font-size: 14px;">All our data comes from official, public NYC government sources. We're currently processing <strong id="total_datasets_no" class="prj_stat gs_thousandscomma">&nbsp;</strong> datasets with <strong id="total_records_no" class="prj_stat gs_thousandscomma">&nbsp;</strong> records that were last updated <strong id="latest_update" class="prj_stat">&nbsp;</strong>.</p>
		<div class="row">
			<!-- News (it replaced Notices, 2026-12-07); the counts are still the City Record's notices -->
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('news') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/request.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">News</h5>
					</div>
					<p class="text-muted small mb-2">City Record notices published</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Today</div>
							<strong id="notices_all_1" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">7 Days</div>
							<strong id="notices_all_7" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">30 Days</div>
							<strong id="notices_all_30" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
					</div>
				</a>
			</div>

			<!-- Organizations -->
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('orgs') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/people.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">Organizations</h5>
					</div>
					<p class="text-muted small mb-2">City agencies & groups</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Agencies</div>
							<strong id="agencies_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">All Orgs</div>
							<strong id="orgs_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Sources</div>
							<strong id="orgs_datasets_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
					</div>
				</a>
			</div>

			<!-- People -->
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('people') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/profile.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">People</h5>
					</div>
					<p class="text-muted small mb-2">NYC government profiles</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Salaries</div>
							<strong id="salary" class="prj_stat gs_finshort">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Employees</div>
							<strong id="employees_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Contacts</div>
							<strong id="contacts_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
					</div>
				</a>
			</div>

			<!-- Titles -->
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('titles') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/jobs.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">Titles</h5>
					</div>
					<p class="text-muted small mb-2">Civil service title profiles</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Titles</div>
							<strong id="titles_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Positions</div>
							<strong id="positions_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Jobs</div>
							<strong id="jobs_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
					</div>
				</a>
			</div>

			<!-- Capital Program -->
			@php
				// >> REPOINTED OFF THE RETIRED SERIES, 2026-09-09 (Phase 4).
				// These three tiles hydrated from `globStats` - `cached_stats`
				// over `capitalprojectsdollarscomp`, retired by NYC 2023-10-26
				// - so the front page published 5,128 projects while
				// /procurement and /projects/capital, rebuilt on the spine,
				// published 12,929. Same subject, two numbers, on the two most
				// visited pages of the site.
				//
				// >> AND `data-multiplier="1000"` HAD TO GO WITH THEM. The
				// retired series is denominated in THOUSANDS and the spine in
				// USD, so carrying the multiplier onto spine rows renders
				// $201.6B as $201.6T - plausible-looking, and invisible to a
				// row count or a status code.
				//
				// > Two counts and ONE money measure, deliberately. The six
				// money measures are not a funnel; any two of them side by side
				// need the "do not sum or nest" caveat, and a home card has no
				// honest room for one. In Plan beside Tracked makes both
				// denominators data rather than something a reader infers.
				$hCap   = is_array($capital ?? null) ? $capital : [];
				$hCapOk = !empty($hCap['available']);
				$hFmtN  = function ($v) {
					return is_numeric($v) ? number_format((float) $v) : '—';
				};
				$hMoney = [];
				foreach (($hCap['money']['measures'] ?? []) as $hm) {
					$hMoney[$hm['key'] ?? ''] = $hm;
				}
				$hPlanned = $hMoney['planned_usd']['value'] ?? null;
				$hFmtB = fn ($v) => \App\Custom\Money::short($v, '—');
			@endphp
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('capital') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/projects.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">Capital Projects</h5>
					</div>
					<p class="text-muted small mb-2">Current capital commitment plan</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">In Plan</div>
							<strong>{{ $hCapOk ? $hFmtN($hCap['in_current_plan'] ?? null) : '—' }}</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Tracked</div>
							<strong>{{ $hCapOk ? $hFmtN($hCap['projects'] ?? null) : '—' }}</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Planned</div>
							<strong>{{ $hCapOk ? $hFmtB($hPlanned) : '—' }}</strong>
						</div>
					</div>
				</a>
			</div>

			<!-- Schools -->
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('schools') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/services.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">Schools</h5>
					</div>
					<p class="text-muted small mb-2">K-12 school & building profiles</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Schools</div>
							<strong id="schools_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Students</div>
							<strong id="students_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Projects</div>
							<strong id="prj_no" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
					</div>
					{{-- ⚠ Each figure says which year it is: the school list is the
					     school register's (DOE's newest Quality Reports) and enrolment is the
					     newest SCA snapshot (modules/schoolfigures). Written only when
					     the cached stats carry the dates, so a pre-fix cache shows
					     no half-filled sentence. --}}
					@php
						$schoolsDated = array_values(array_filter([
							!empty($globStats['schools_year']) ? 'Schools on DOE\'s ' . $globStats['schools_year'] . ' list' : null,
							!empty($globStats['students_as_of']) ? 'students as of ' . $globStats['students_as_of'] : null,
							// Projects are the SCA schedules file's; under construction is its subset
							// (api modules/schoolfigures.projects_sql), as on /schools.
							isset($globStats['prj_active_no']) ? number_format((float) $globStats['prj_active_no']) . ' projects under construction now' : null,
						]));
					@endphp
					@if($schoolsDated)
						<div class="text-muted text-center" style="font-size: 11px;">{{ implode(' · ', $schoolsDated) }}</div>
					@endif
				</a>
			</div>

			<!-- Districts -->
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('districts') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/indicators.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">Districts</h5>
					</div>
					<p class="text-muted small mb-2">Neighborhood & council data</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Community</div>
							<strong id="dist_cd" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Council</div>
							<strong id="dist_cc" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Hoods</div>
							<strong id="dist_nta" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
					</div>
				</a>
			</div>

			<!-- Procurement -->
			<div class="col-md-6 col-xl-3 mb-3">
				<a href="{{ route('procurement.index') }}" class="home-card">
					<div class="d-flex align-items-center mb-2">
						<img src="/img/request.png" style="width: 36px; height: 36px; margin-right: 10px;">
						<h5 style="margin: 0; font-weight: 700;">Procurement</h5>
					</div>
					<p class="text-muted small mb-2">Contracts, vendors & bids</p>
					<div class="row text-center mb-0">
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Contracts</div>
							<strong id="procurement_contracts" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Vendors</div>
							<strong id="procurement_vendors" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
						<div class="col-4">
							<div style="font-size: 11px; color: var(--db-text-muted); text-transform: uppercase;">Solicitations</div>
							<strong id="procurement_solicitations" class="prj_stat gs_thousandscomma">&nbsp;</strong>
						</div>
					</div>
				</a>
			</div>
		</div>

	{{--
		<h1 class="my-4">More Apps</h1>
        <div class="row mb-5">
            <div class="col-md-6">
				<div class="circle_img">
					<img src="/img/jobs.png">
				</div>
				<div class="content_area">
					<h4>Auctions</h4>
					<p>A list of items being sold by the city.</p>
					<a class="btn_org_home_sm2" href="{{ route('auctions') }}" role="button" target="_blank">View Auctions</a>
				</div>
            </div>
            <div class="col-md-6">
				<div class="circle_img">
					<img src="/img/profile.png">
				</div>
				<div class="content_area">
					<h4>Participate</h4>
					<p>Tell us what you think on our engagement platform.</p>
					<a class="btn_org_home_sm2" href="https://participate.wegov.nyc/assemblies/wegovga" role="button" target="_blank" rel="nofollow">Join Us</a>
				</div>
            </div>
        </div>
	--}}

    @if(isset($articles) && count($articles) > 0)
	<x-db.section-head title="The Latest from WeGovNYC" icon="newspaper" :more="route('blog')" more-label="More posts" />
    @include('sub.article-cards', ['articles' => $articles])
    @endif
	
		<x-db.section-head title="About" icon="info-circle" :more="route('about')" more-label="About Databook" />

		<!-- Work with Us + About Sarapis — side by side cards -->
		<div class="row mb-4">
			<div class="col-md-6 mb-3">
				<div class="db-card" style="padding: 24px; height: 100%;">
					<h4 style="margin-bottom: 8px;">Work with Us</h4>
					<p class="text-muted">We create information products and experiences for elected officials, journalists, educators, city agencies and others.</p>
					<a href="{{ \App\Custom\SiteLinks::CONTACT_URL }}" target="_blank" rel="nofollow" class="btn_org_home_sm2">Contact Us</a>
				</div>
			</div>
			<div class="col-md-6 mb-3">
				<div class="db-card" style="padding: 24px; height: 100%;">
					<h4 style="margin-bottom: 8px;">About Sarapis</h4>
					<p class="text-muted">Databook is a nonprofit project of Sarapis and is not affiliated with NYC government.</p>
					<a href="https://sarapis.org" target="_blank" rel="noopener" class="btn_org_home_sm2">About Sarapis</a>
				</div>
			</div>
		</div>
    </div>
</div>


@endsection

@section('scripts')
	<script>
		$(document).ready(function() {
			globStatView({{ Js::from($globStats) }})

			// Override stale static stats with live data from the API
			fetch('{{ \App\Custom\DatabookAPI::url("/pipeline/dataset-counts") }}')
				.then(function(r) { return r.ok ? r.json() : Promise.reject('API error'); })
				.then(function(d) {
					if (d.total_datasets_no) $('#total_datasets_no').text(commaThousands(d.total_datasets_no));
					if (d.total_records_no) $('#total_records_no').text(commaThousands(d.total_records_no));
					if (d.latest_update) {
						$('#latest_update').text(DBDate.dateTime(d.latest_update) || '');
					}
				})
				.catch(function(e) { console.log('[stats] Live counts unavailable:', e); });
			
			setTimeout(function(){
				initPopovers();
			}, 700);

			// ── City Briefing ────────────────────────────────────────
			// One tab per GROUP of sections; every section the api sends sits in exactly one
			// (test_briefing_feed_council.py). Public and Council hearings are one tab
			// (owner, 2026-11-04). `soonest`: what is coming first (a hearing, a bid due);
			// otherwise the newest first (a contract or a vendor registered, a rule adopted).
			var GROUPS = [
				{ key: 'hearings',      label: 'Hearings',         sections: ['hearing', 'council'], badge: 'badge-hearing',       soonest: true },
				{ key: 'solicitations', label: 'Solicitations',    sections: ['solicitations'],     badge: 'badge-solicitations', soonest: true },
				{ key: 'contracts',     label: 'Contracts',        sections: ['contracts'],         badge: 'badge-contracts' },
				{ key: 'vendors',       label: 'New vendors',      sections: ['vendors'],           badge: 'badge-vendors' },
				{ key: 'rules',         label: 'Rules',            sections: ['rules'],             badge: 'badge-rules' },
				{ key: 'capital',       label: 'Capital projects', sections: ['capital'],           badge: 'badge-capital' },
				{ key: 'jobs',          label: 'Jobs',             sections: ['jobs'],              badge: 'badge-jobs' },
				{ key: 'personnel',     label: 'Personnel',        sections: ['personnel'],         badge: 'badge-personnel' },
				{ key: 'schools',       label: 'Schools',          sections: ['schools'],           badge: 'badge-schools' }
			];
			var SHOWN = 6;

			// Helper: date offsets from TODAY IN NEW YORK (the feed's dates are New York's;
			// a reader's own clock put "Today" on the wrong day for anyone outside it, and
			// for everyone after 8 PM in UTC-based browsers).
			function nyToday() {
				return new Intl.DateTimeFormat('en-CA', {timeZone: 'America/New_York'}).format(new Date());   // en-CA's default is YYYY-MM-DD
			}
			function dOff(n) { var d = new Date(nyToday() + 'T12:00:00'); d.setDate(d.getDate()+n); return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0'); }
			var TODAY = dOff(0), TOMORROW = dOff(1), WEEK_AGO = dOff(-7), WEEK_ON = dOff(7);

			// ⚠⚠ NO MADE-UP ITEMS. Until 2026-10-13 this array held invented "realistic NYC
			// data" (contracts, a commissioner's appointment, capital milestones, hearings)
			// dated relative to the reader's today, and the page showed it whenever the
			// briefing api failed or returned nothing: fiction presented as the City's
			// news. The feed is the api's (/pipeline/briefing) or a message saying it could
			// not be loaded (test_briefing_feed_council.py).
			var FEED = [];

			// Set date header
			$('#briefingDate').text(new Intl.DateTimeFormat('en-US', {weekday: 'long', timeZone: 'America/New_York'}).format(new Date()) + ', ' + DBDate.date(nyToday()));

			function esc(s) {
				return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
			}
			function whenLabel(date) {
				if (date === TODAY) return 'Today';
				if (date === TOMORROW) return 'Tomorrow';
				return new Intl.DateTimeFormat('en-US', {weekday: 'short'}).format(new Date(date + 'T12:00:00')) + ', ' + DBDate.date(date);
			}
			// A group's items in the fortnight around today, in its reading order.
			function itemsOf(g) {
				var items = FEED.filter(function(m) {
					return g.sections.indexOf(m.s) !== -1 && m.date && m.date >= WEEK_AGO && m.date <= WEEK_ON;
				});
				items.sort(function(a, b) {
					if (g.soonest) {
						var af = a.date >= TODAY, bf = b.date >= TODAY;
						if (af !== bf) return af ? -1 : 1;           // still to come, then just gone
						return af ? a.date.localeCompare(b.date) : b.date.localeCompare(a.date);
					}
					return b.date.localeCompare(a.date);
				});
				return items;
			}
			function rowHtml(m) {
				var ext = /^https?:/.test(m.url || '');
				var meta = [m.agency, m.amount].filter(Boolean).join(' · ');
				return '<a class="briefing-row" href="' + esc(m.url || '#') + '"' + (ext ? ' target="_blank" rel="noopener"' : '') + '>'
					+ '<span class="briefing-when' + (m.date === TODAY ? ' is-today' : '') + '">' + esc(whenLabel(m.date)) + '</span>'
					+ '<span class="briefing-title" title="' + esc(m.title) + '">' + esc(m.title) + '</span>'
					+ '<span class="briefing-meta">' + esc(meta) + '</span></a>';
			}

			var groups = [], current = null;
			function showGroup(key, all) {
				var g = groups.filter(function(x) { return x.key === key; })[0];
				if (!g) return;
				current = key;
				$('#briefingTabs .briefing-tab').each(function() {
					var on = $(this).data('key') === key;
					$(this).attr({'aria-selected': on ? 'true' : 'false', tabindex: on ? '0' : '-1'});
				});
				var list = all ? g.items : g.items.slice(0, SHOWN);
				var html = '<div class="briefing-rows">' + list.map(rowHtml).join('') + '</div>';
				if (!all && g.items.length > SHOWN)
					html += '<button type="button" class="briefing-more" data-key="' + g.key + '">Show all ' + g.items.length + ' ' + esc(g.label.toLowerCase()) + '</button>';
				$('#tickerFeed').html(html);
			}
			function renderBriefing() {
				groups = GROUPS.map(function(g) { return $.extend({}, g, {items: itemsOf(g)}); })
					.filter(function(g) { return g.items.length > 0; });
				if (!groups.length) { briefingUnavailable(' (no items in the last or next seven days)'); return; }
				$('#briefingTabs').html(groups.map(function(g) {
					return '<button type="button" class="briefing-tab" role="tab" id="briefing-tab-' + g.key + '" data-key="' + g.key + '" aria-controls="tickerFeed">'
						+ '<span class="briefing-dot ' + g.badge + '" aria-hidden="true"></span>' + esc(g.label)
						+ ' <span class="tab-count">' + g.items.length + '</span></button>';
				}).join(''));
				showGroup(groups[0].key, false);
			}
			$('#briefingTabs').on('click', '.briefing-tab', function() { showGroup($(this).data('key'), false); });
			$('#briefingTabs').on('keydown', '.briefing-tab', function(e) {
				var tabs = $('#briefingTabs .briefing-tab'), i = tabs.index(this);
				if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
					var next = tabs.eq((i + (e.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length);
					next.trigger('focus'); showGroup(next.data('key'), false); e.preventDefault();
				}
			});
			$('#tickerFeed').on('click', '.briefing-more', function() { showGroup($(this).data('key'), true); });

			// The live feed, or a sentence saying it could not be loaded (never stand-in items).
			function briefingUnavailable(why) {
				$('#tickerFeed').html('<p class="text-muted small mb-0">The City Briefing could not be loaded right now' + why + '. Try again in a few minutes.</p>');
			}
			fetch('{{ \App\Custom\DatabookAPI::url("/pipeline/briefing") }}')
				.then(function(r) { return r.ok ? r.json() : Promise.reject('API error'); })
				.then(function(data) {
					if (data && data.length > 0) {
						FEED = data;
						renderBriefing();
					} else {
						briefingUnavailable(' (no items were returned)');
					}
				})
				.catch(function(err) {
					briefingUnavailable('');
				});
		})
	</script>

@endsection
