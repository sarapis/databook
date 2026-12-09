@extends('layout')

@section('head')
	<meta name="description" content="Browse all current NYC job postings with filters by agency, category, salary, and more" />
	<style>
		/* Jobs Browser — db-* design system. Only page-specific glue lives here;
		   facets/pills/range/cards/badges all use the shared component classes. */

		/* Job card (light .db-card) inner layout */
		.jc-badges { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: var(--db-space-1); }
		.jc-title { font-size: var(--db-text-md); font-weight: var(--db-weight-bold); color: var(--db-primary); line-height: var(--db-leading-snug); margin: 2px 0;
			display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
		.jc-agency { font-size: var(--db-text-sm); color: var(--db-text-muted); margin: 4px 0; display: flex; align-items: center; gap: 6px;
			white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.jc-agency a { color: var(--db-link); }
		.jc-agency a:hover { color: var(--db-link-hover); }
		.jc-salary { font-weight: var(--db-weight-bold); color: var(--db-primary); font-variant-numeric: tabular-nums; margin: var(--db-space-1) 0; }
		.jc-footer { display: flex; justify-content: space-between; align-items: center; gap: var(--db-space-1);
			margin-top: var(--db-space-15); padding-top: var(--db-space-15); border-top: 1px solid var(--db-border); }
		.jc-date { font-size: var(--db-text-2xs); color: var(--db-text-muted); display: flex; align-items: center; gap: 5px; }
		.jc-links { display: inline-flex; gap: 6px; flex-shrink: 0; }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar', ['active' => 'titles'])
@endsection

@section('content')

<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-5);">

		<x-db.page-head title="Jobs" tab="NYC government jobs">
			<strong id="hero-count">{!! $jobsNow ? number_format($jobsNow['total']) : '&mdash;' !!}</strong> current openings on the City's central careers portal. Filter by agency, salary, category and exam status.
		</x-db.page-head>

		{{-- City employees: where your civil service title leads (docs/TITLE-EXPLORER-PLAN.md §8 item 5). --}}
		<form method="get" action="{{ route('jobsFromTitle') }}" class="db-card mb-3" id="from-my-title">
			<div class="db-card-body d-flex flex-wrap gap-2 align-items-end">
				<div><label class="form-label small mb-1" for="fmt-q"><strong>Already work for the City?</strong> See where your civil service title leads</label>
					<input class="form-control form-control-sm" id="fmt-q" name="q" maxlength="80" placeholder="Your title or its code, e.g. Clerical Associate or 10251" style="min-width: 22rem"></div>
				<button type="submit" class="db-btn db-btn-primary db-btn-sm">Show my paths</button>
			</div>
		</form>

		{{-- Mobile filters toggle --}}
		<button class="db-btn db-btn-outline db-btn-sm db-facets-toggle" id="facets-toggle" style="margin-bottom: var(--db-space-2);">
			<i class="bi bi-funnel"></i> Filters
		</button>

		<div class="db-layout-facets">
			{{-- SIDEBAR --}}
			<aside class="db-facets" id="jobs-sidebar">
				<div class="db-facet">
					<label class="db-facet-label">Search</label>
					<div class="db-search" style="max-width:100%;">
						<i class="bi bi-search"></i>
						<input type="text" id="f-search" placeholder="Job title or keyword…">
					</div>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Career Level</label>
					<div class="db-filter-pills" id="f-career">
						<div class="db-filter-pill" data-val="">All</div>
						<div class="db-filter-pill" data-val="Entry-Level">Entry</div>
						<div class="db-filter-pill" data-val="Experienced (non-manager)">Experienced</div>
						<div class="db-filter-pill" data-val="Manager">Manager</div>
						<div class="db-filter-pill" data-val="Executive">Executive</div>
						<div class="db-filter-pill" data-val="Student">Student</div>
					</div>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Posting Type</label>
					<div class="db-filter-pills" id="f-posting">
						<div class="db-filter-pill" data-val="">All</div>
						<div class="db-filter-pill" data-val="External">External</div>
						<div class="db-filter-pill" data-val="Internal">Internal</div>
					</div>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Pay Type</label>
					<div class="db-filter-pills" id="f-salfreq">
						<div class="db-filter-pill" data-val="">All</div>
						<div class="db-filter-pill" data-val="Annual">Annual</div>
						<div class="db-filter-pill" data-val="Hourly">Hourly</div>
						<div class="db-filter-pill" data-val="Daily">Daily</div>
					</div>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Full / Part Time</label>
					<div class="db-filter-pills" id="f-fullpart">
						<div class="db-filter-pill" data-val="">All</div>
						<div class="db-filter-pill" data-val="F">Full-Time</div>
						<div class="db-filter-pill" data-val="P">Part-Time</div>
					</div>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Salary Minimum</label>
					<div class="db-range">
						<div class="db-range-display" id="sal-display">Any</div>
						<input type="range" id="f-salary" min="0" max="250000" step="5000" value="0">
						<div style="display:flex; justify-content:space-between; font-size:var(--db-text-2xs); color:var(--db-text-muted);"><span>$0</span><span>$250K+</span></div>
					</div>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Agency</label>
					<select id="f-agency" class="db-input"><option value="">All Agencies</option></select>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Job Category</label>
					<select id="f-category" class="db-input"><option value="">All Categories</option></select>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Title Classification</label>
					<select id="f-classification" class="db-input"><option value="">All Classifications</option></select>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Civil Service Exam</label>
					<div class="db-filter-pills" id="f-exam">
						<div class="db-filter-pill" data-val="">All</div>
						<div class="db-filter-pill" data-val="active">Active Exam</div>
						<div class="db-filter-pill" data-val="upcoming">Upcoming Exam</div>
					</div>
				</div>

				<div class="db-facet">
					<label class="db-facet-label">Posted</label>
					<div class="db-filter-pills" id="f-posted">
						<div class="db-filter-pill" data-val="">Any</div>
						<div class="db-filter-pill" data-val="7">7d</div>
						<div class="db-filter-pill" data-val="30">30d</div>
						<div class="db-filter-pill" data-val="90">90d</div>
					</div>
				</div>

				<button class="db-btn db-btn-ghost db-btn-sm" id="clear-all"><i class="bi bi-x-circle"></i> Clear All Filters</button>
			</aside>

			{{-- CONTENT --}}
			<div class="jobs-content" style="min-width:0;">
				<div class="db-results-head">
				<div class="db-alert db-alert-info mt-3">
					<div class="db-alert-body">
						<i class="bi bi-info-circle"></i> <strong>Scope:</strong> this is the City's
						<strong>central careers portal</strong> only. Employers that run their own hiring
						systems do not post here &mdash; including the Department of Education, CUNY,
						the Board of Elections and the City Council &mdash; and some other offices post only
						some of their jobs here. So this is <strong>not a count of every City vacancy</strong>, and an
						agency showing no openings may simply hire elsewhere.
					</div>
				</div>
					{{-- Follow this search (docs/FOLLOWING-EXPANSION-PLAN.md §3a J3): the words, agency, minimum
					     salary and full/part time set below, filled in when the panel opens. --}}
					<div class="w-100 mb-2"><x-db.follow kind="job_search" :params="['q' => '', 'org' => '', 'min_salary' => '', 'ft' => '']" source="jobs" class="d-flex flex-wrap gap-2" /></div>
					<div class="db-results-count">
						Showing <strong id="shown-count">{{ $jobsNow ? number_format(count($jobsNow['rows'])) : '—' }}</strong> of <strong id="total-count">{{ $jobsNow ? number_format($jobsNow['total']) : '—' }}</strong> open job postings
						<div id="count-note" style="font-size:var(--db-text-2xs); color:var(--db-text-muted);"></div>
					</div>
					<div class="db-active-filters" id="active-filters"></div>
					<div class="db-spacer"></div>
					<label class="db-facet-label" for="sort-by" style="margin:0;">Sort</label>
					<select id="sort-by" class="db-input" style="width:auto;">
						<option value="date-desc">Newest First</option>
						<option value="date-asc">Oldest First</option>
						<option value="salary-desc">Highest Salary</option>
						<option value="salary-asc">Lowest Salary</option>
						<option value="agency-asc">Agency A–Z</option>
						<option value="title-asc">Title A–Z</option>
					</select>
				</div>

				<div id="jobs-loading" style="text-align:center; padding: var(--db-space-5) var(--db-space-2); color: var(--db-text-muted);@if ($jobsNow) display:none;@endif">
					<div class="db-spinner db-spinner-lg" style="margin:0 auto var(--db-space-1);"></div>
					<div>Loading job postings…</div>
				</div>

				{{-- Every open posting as plain HTML (App\Custom\JobsNow), newest first, for readers and crawlers
				     that run no script; processJobs() removes it when it draws the cards below. --}}
				@if ($jobsNow)
				<div class="db-panel" id="jobs-static">
					@foreach ($jobsNow['rows'] as $r)
						@php
							[$jnAgency, $jnAgencyUrl] = \App\Custom\JobsNow::agency($r);
							$jnTitle = \App\Custom\JobsNow::titleUrl($r);
							$jnSal = \App\Custom\JobsNow::salary($r);
							$jnDetails = \App\Custom\JobsNow::detailsUrl($r);
							$jnPosted = preg_match('~^(\d{1,2})/(\d{1,2})/(\d{4})~', (string) ($r['Posting Date'] ?? ''), $jnM)
								? \App\Custom\DateText::date($jnM[0]) : null;
						@endphp
						<div class="db-list-item">
							<div class="db-list-item-main">
								<div class="db-list-item-title">{{ ($r['Business Title'] ?? '') ?: ($r['Civil Service Title'] ?? 'Untitled') }}</div>
								<div class="db-list-item-meta">
									@if ($jnAgencyUrl)<a href="{{ $jnAgencyUrl }}">{{ $jnAgency }}</a>@else{{ $jnAgency }}@endif
									@if (!empty($r['Civil Service Title'])) · Civil service title: @if ($jnTitle)<a href="{{ $jnTitle }}">{{ $r['Civil Service Title'] }}</a>@else{{ $r['Civil Service Title'] }}@endif @endif
									@if ($jnSal) · {{ $jnSal }}@endif
								</div>
							</div>
							<div class="db-list-item-aside">@if ($jnPosted)Posted {{ $jnPosted }}@endif</div>
							@if ($jnDetails)<div class="exam-actions"><a class="db-btn db-btn-outline db-btn-sm" href="{{ $jnDetails }}" target="_blank" rel="noopener">Details</a></div>@endif
						</div>
					@endforeach
				</div>
				@endif
				<div class="db-jobs-grid" id="job-cards" style="display:none"></div>

				<div class="db-empty" id="no-results" style="display:none">
					<div class="db-empty-icon"><i class="bi bi-search"></i></div>
					<div class="db-empty-title">No jobs match your filters</div>
					<div class="db-empty-text">Try adjusting your criteria.</div>
				</div>
			</div>
		</div>
	</div>
</div>

<script src="{{ asset('js/db-job-postings.js') }}?v={{ filemtime(public_path('js/db-job-postings.js')) }}"></script>
<script>
$(document).ready(function() {
	var ALL_JOBS = [];
	var EXAMS_MAP = {}; // title_code => exam info
	var AGENCY_IDS = {}; // agency name shown => its org id (a followed search names the agency by id)
	// Save a posting (§3a J4): signed in only (null signed out); the reader's saved Job IDs.
	var SAVED = @json($savedPostings ?? null), SAVE_URL = @json(route('jobs.save')), CSRF = @json(csrf_token());

	// ===== Normalize job row (handles both Databook API and Socrata column names) =====
	function norm(j) {
		return {
			jobId: j['Job ID'] || j['job_id'] || '',
			title: j['Business Title'] || j['business_title'] || '',
			csTitle: j['Civil Service Title'] || j['civil_service_title'] || '',
			agency: j['wegov-org-name'] || j['Agency'] || j['agency'] || '',
			agencyId: j['wegov-org-id'] || '',
			salaryFrom: parseFloat(j['Salary Range From'] || j['salary_range_from'] || 0) || 0,
			salaryTo: parseFloat(j['Salary Range To'] || j['salary_range_to'] || 0) || 0,
			salaryFreq: j['Salary Frequency'] || j['salary_frequency'] || '',
			postingType: j['Posting Type'] || j['posting_type'] || '',
			careerLevel: j['Career Level'] || j['career_level'] || '',
			titleCode: (j['Title Code No'] || j['title_code_no'] || '').trim(),
			postingDate: j['Posting Date'] || j['posting_date'] || '',
			postUntil: j['Post Until'] || j['post_until'] || '',
			fullPart: j['Full-Time/Part-Time indicator'] || j['full_time_part_time_indicator'] || '',
			category: j['Job Category'] || j['job_category'] || '',
			classification: j['Title Classification'] || j['title_classification'] || '',
			location: j['Work Location'] || j['work_location'] || '',
			positions: j['# Of Positions'] || j['_of_positions'] || '1',
			level: j['Level'] || j['level'] || ''
		};
	}

	// ===== Format helpers =====
	function slugify(str) {
		return (str||'').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
	}

	// The api's link (modules/examschedule.noe_url: the fiscal year of the open date).
	function noeUrl(exam) { return (exam && exam.noe) || 'https://www.nyc.gov/site/dcas/employment/take-an-exam.page'; }
	var DCAS_UPDATES_URL = 'https://www.nyc.gov/site/dcas/about/citywide-administrative-services-newsletter-sign-up.page';

	function fmtSalary(from, to, freq) {
		var f = Math.round(from), t = Math.round(to);
		var suffix = freq.toLowerCase() === 'hourly' ? '/hr' : freq.toLowerCase() === 'daily' ? '/day' : '';
		if (f && t && f !== t) return '$' + f.toLocaleString() + ' – $' + t.toLocaleString() + suffix;
		return '$' + (t || f).toLocaleString() + suffix;
	}

	function relDate(dateStr) {
		if (!dateStr) return '';
		var parts = dateStr.split('/');
		if (parts.length < 3) return dateStr;
		var d = new Date(parts[2].length === 2 ? '20'+parts[2] : parts[2], parts[0]-1, parts[1]);
		var diff = Math.floor((Date.now() - d.getTime()) / 86400000);
		if (diff < 0) return 'Just posted';
		if (diff === 0) return 'Today';
		if (diff === 1) return 'Yesterday';
		if (diff < 7) return diff + 'd ago';
		if (diff < 30) return Math.floor(diff/7) + 'w ago';
		if (diff < 365) return Math.floor(diff/30) + 'mo ago';
		return Math.floor(diff/365) + 'y ago';
	}

	function parseDateForSort(dateStr) {
		if (!dateStr) return 0;
		var parts = dateStr.split('/');
		if (parts.length < 3) return 0;
		var y = parts[2].length === 2 ? '20'+parts[2] : parts[2];
		return new Date(y, parts[0]-1, parts[1]).getTime();
	}

	function daysSince(dateStr) {
		if (!dateStr) return 9999;
		var parts = dateStr.split('/');
		if (parts.length < 3) return 9999;
		var d = new Date(parts[2].length === 2 ? '20'+parts[2] : parts[2], parts[0]-1, parts[1]);
		return Math.floor((Date.now() - d.getTime()) / 86400000);
	}

	// ===== Build dropdowns from data =====
	function populateDropdowns(jobs) {
		var agencies = {}, categories = {}, classifications = {};
		jobs.forEach(function(j) {
			if (j.agency) agencies[j.agency] = (agencies[j.agency]||0) + 1;
			if (j.agency && j.agencyId) AGENCY_IDS[j.agency] = j.agencyId;
			if (j.category) categories[j.category] = (categories[j.category]||0) + 1;
			if (j.classification) classifications[j.classification] = (classifications[j.classification]||0) + 1;
		});

		function fillSelect(sel, map) {
			var sorted = Object.entries(map).sort(function(a,b) { return b[1]-a[1]; });
			sorted.forEach(function(entry) {
				$(sel).append('<option value="'+entry[0]+'">'+entry[0]+' ('+entry[1]+')</option>');
			});
		}
		fillSelect('#f-agency', agencies);
		fillSelect('#f-category', categories);
		fillSelect('#f-classification', classifications);
	}

	// ===== Filter & Render =====
	function getFilters() {
		return {
			search: $('#f-search').val().toLowerCase().trim(),
			career: $('#f-career .db-filter-pill.is-active').data('val') || '',
			posting: $('#f-posting .db-filter-pill.is-active').data('val') || '',
			salfreq: $('#f-salfreq .db-filter-pill.is-active').data('val') || '',
			fullpart: $('#f-fullpart .db-filter-pill.is-active').data('val') || '',
			salaryMin: parseInt($('#f-salary').val()) || 0,
			agency: $('#f-agency').val() || '',
			category: $('#f-category').val() || '',
			classification: $('#f-classification').val() || '',
			posted: parseInt($('#f-posted .db-filter-pill.is-active').data('val')) || 0,
			hasExam: $('#f-exam .db-filter-pill.is-active').data('val') || '',
			sort: $('#sort-by').val()
		};
	}

	function matchesFilter(j, f) {
		if (f.search && j.title.toLowerCase().indexOf(f.search) < 0 &&
			j.csTitle.toLowerCase().indexOf(f.search) < 0 &&
			j.agency.toLowerCase().indexOf(f.search) < 0) return false;
		if (f.career && j.careerLevel !== f.career) return false;
		if (f.posting && j.postingTypes.indexOf(f.posting) < 0) return false;
		if (f.salfreq && j.salaryFreq !== f.salfreq) return false;
		if (f.fullpart && j.fullPart !== f.fullpart) return false;
		if (f.salaryMin > 0) {
			var sal = j.salaryTo || j.salaryFrom;
			if (sal < f.salaryMin) return false;
		}
		if (f.agency && j.agency !== f.agency) return false;
		if (f.category && j.category !== f.category) return false;
		if (f.classification && j.classification !== f.classification) return false;
		if (f.posted && daysSince(j.postingDate) > f.posted) return false;
		if (f.hasExam === 'active' && !j._activeExam) return false;
		if (f.hasExam === 'upcoming' && !j._upcomingExam) return false;
		if (f.hasExam === 'any' && !j._exam) return false;
		return true;
	}

	function sortJobs(jobs, sortKey) {
		var sorted = jobs.slice();
		switch(sortKey) {
			case 'date-desc': sorted.sort(function(a,b) { return parseDateForSort(b.postingDate) - parseDateForSort(a.postingDate); }); break;
			case 'date-asc': sorted.sort(function(a,b) { return parseDateForSort(a.postingDate) - parseDateForSort(b.postingDate); }); break;
			case 'salary-desc': sorted.sort(function(a,b) { return (b.salaryTo||b.salaryFrom) - (a.salaryTo||a.salaryFrom); }); break;
			case 'salary-asc': sorted.sort(function(a,b) { return (a.salaryTo||a.salaryFrom) - (b.salaryTo||b.salaryFrom); }); break;
			case 'agency-asc': sorted.sort(function(a,b) { return a.agency.localeCompare(b.agency); }); break;
			case 'title-asc': sorted.sort(function(a,b) { return a.title.localeCompare(b.title); }); break;
		}
		return sorted;
	}

	function renderCards(jobs) {
		if (!jobs.length) {
			$('#job-cards').hide();
			$('#no-results').show();
			$('#shown-count').text('0');
			return;
		}
		$('#no-results').hide();
		var html = '';
		jobs.forEach(function(j) {
			var sal = (j.salaryFrom || j.salaryTo) ? fmtSalary(j.salaryFrom, j.salaryTo, j.salaryFreq) : '';
			var titleUrl = j.titleCode ? '/t/' + j.titleCode : null;
			var activeEx = j._activeExam;
			var upcomingEx = j._upcomingExam;
			var exam = j._exam;
			var typeBadgeCls = (j.postingTypes.length === 1 && j.postingTypes[0].toLowerCase().indexOf('internal') >= 0) ? 'db-badge-neutral' : 'db-badge-navy';

			html += '<div class="db-card is-hoverable"><div class="db-card-body">';

			html += '<div class="jc-badges">';
			if (j.postingType) html += '<span class="db-badge ' + typeBadgeCls + '">' + j.postingType + '</span>';
			if (activeEx) {
				html += '<span class="db-badge db-badge-success"><span class="db-dot"></span> Exam Open — Apply by ' + activeEx.end.substring(5) + '</span>';
			} else if (upcomingEx) {
				html += '<span class="db-badge db-badge-warning"><i class="bi bi-card-checklist"></i> Exam: ' + upcomingEx.start.substring(5) + ' to ' + upcomingEx.end.substring(5) + '</span>';
			} else if (j.classification && j.classification.indexOf('Competitive') === 0) {
				html += '<span class="db-badge db-badge-warning"><i class="bi bi-mortarboard"></i> Exam req\'d</span>';
			} else {
				html += '<span class="db-badge db-badge-success">No exam</span>';
			}
			if (j.careerLevel) html += '<span class="db-badge db-badge-neutral">' + j.careerLevel.replace(' (non-manager)','') + '</span>';
			if (j.fullPart === 'P') html += '<span class="db-badge db-badge-neutral">Part-Time</span>';
			html += '</div>';

			html += '<div class="jc-title">' + (j.title || j.csTitle) + '</div>';

			html += '<div class="jc-agency"><i class="bi bi-building"></i> ';
			if (j.agencyId) html += '<a href="/o/' + j.agencyId + '-' + slugify(j.agency) + '/jobs">' + j.agency + '</a>';
			else html += j.agency;
			html += '</div>';

			if (sal) html += '<div class="jc-salary">' + sal + '</div>';

			html += '<div class="jc-footer">';
			html += '<div class="jc-date"><i class="bi bi-calendar-event"></i> Posted ' + relDate(j.postingDate) + (parseInt(j.positions) > 1 ? ' \u00b7 ' + j.positions + ' pos.' : '') + '</div>';
			html += '<div class="jc-links">';
			html += '<a class="db-btn db-btn-primary db-btn-sm" href="https://cityjobs.nyc.gov/jobs?q=' + j.jobId + '" target="_blank"><i class="bi bi-box-arrow-up-right"></i> Details</a>';
			if (SAVED !== null) {
				var isSaved = SAVED.indexOf(String(j.jobId)) >= 0;
				html += '<button type="button" class="db-btn db-btn-ghost db-btn-sm js-save-posting" data-job="' + j.jobId + '" aria-pressed="' + isSaved + '"'
					+ ' title="Saved postings are listed under Work, and Databook emails you three days before one is listed to close.">'
					+ '<i class="bi ' + (isSaved ? 'bi-bookmark-check-fill' : 'bi-bookmark') + '" aria-hidden="true"></i> ' + (isSaved ? 'Saved' : 'Save') + '</button>';
			}
			if (titleUrl) html += '<a class="db-btn db-btn-ghost db-btn-sm" href="' + titleUrl + '">Title</a>';
			if (activeEx) {
				html += '<a class="db-btn db-btn-outline db-btn-sm" href="' + noeUrl(activeEx) + '" target="_blank">Notice</a>';
			} else if (upcomingEx) {
				html += '<a class="db-btn db-btn-outline db-btn-sm" href="' + DCAS_UPDATES_URL + '" target="_blank">Updates</a>';
			}
			html += '</div></div></div></div>';
		});
		$('#job-cards').html(html).show();
		$('#shown-count').text(jobs.length.toLocaleString());
	}

	function renderActiveTags(f) {
		var tags = [];
		if (f.search) tags.push({label: 'Search: ' + f.search, clear: function(){ $('#f-search').val(''); }});
		if (f.career) tags.push({label: f.career, clear: function(){ selectPill('#f-career', ''); }});
		if (f.posting) tags.push({label: f.posting, clear: function(){ selectPill('#f-posting', ''); }});
		if (f.salfreq) tags.push({label: f.salfreq, clear: function(){ selectPill('#f-salfreq', ''); }});
		if (f.fullpart) tags.push({label: f.fullpart === 'F' ? 'Full-Time' : 'Part-Time', clear: function(){ selectPill('#f-fullpart', ''); }});
		if (f.salaryMin > 0) tags.push({label: '$' + f.salaryMin.toLocaleString() + '+', clear: function(){ $('#f-salary').val(0).trigger('input'); }});
		if (f.agency) tags.push({label: f.agency, clear: function(){ $('#f-agency').val(''); }});
		if (f.category) tags.push({label: f.category, clear: function(){ $('#f-category').val(''); }});
		if (f.classification) tags.push({label: f.classification, clear: function(){ $('#f-classification').val(''); }});
		if (f.posted) tags.push({label: 'Last ' + f.posted + 'd', clear: function(){ selectPill('#f-posted', ''); }});
		if (f.hasExam) tags.push({label: f.hasExam === 'active' ? 'Active Exam' : f.hasExam === 'upcoming' ? 'Upcoming Exam' : 'Has Exam', clear: function(){ selectPill('#f-exam', ''); }});

		var html = '';
		tags.forEach(function(t, i) {
			html += '<span class="db-tag" data-idx="'+i+'">' + t.label + ' <i class="bi bi-x"></i></span>';
		});
		$('#active-filters').html(html);
		$('#active-filters .db-tag').each(function(i) {
			$(this).on('click', function() { tags[i].clear(); applyFilters(); });
		});
	}

	function applyFilters() {
		var f = getFilters();
		var filtered = ALL_JOBS.filter(function(j) { return matchesFilter(j, f); });
		filtered = sortJobs(filtered, f.sort);
		renderCards(filtered);
		renderActiveTags(f);
	}

	// ===== Pill interaction =====
	function selectPill(group, val) {
		$(group + ' .db-filter-pill').removeClass('is-active');
		$(group + ' .db-filter-pill').each(function() {
			if ($(this).data('val') === val || (val === '' && $(this).data('val') === ''))
				$(this).addClass('is-active');
		});
	}

	$('.db-filter-pills .db-filter-pill').on('click', function() {
		var group = '#' + $(this).parent().attr('id');
		$(group + ' .db-filter-pill').removeClass('is-active');
		$(this).addClass('is-active');
		applyFilters();
	});

	// Initialize "All" pills as active
	$('.db-filter-pills').each(function() {
		$(this).find('.db-filter-pill').first().addClass('is-active');
	});

	// Text search (debounced)
	var searchTimer;
	$('#f-search').on('input', function() {
		clearTimeout(searchTimer);
		searchTimer = setTimeout(applyFilters, 250);
	});

	// Dropdowns
	$('#f-agency, #f-category, #f-classification').on('change', applyFilters);

	// Salary slider
	$('#f-salary').on('input', function() {
		var v = parseInt($(this).val());
		$('#sal-display').text(v > 0 ? '$' + v.toLocaleString() + '+' : 'Any');
	});
	$('#f-salary').on('change', applyFilters);
	// The follow panel carries what the follow can hold: words, agency (by org id), minimum salary and
	// full or part time (J3). It says so, so a reader with other filters set knows what is followed.
		// Save / Saved: one click, signed in (J4). The api keeps the saves; this page only toggles them.
	$(document).on('click', '.js-save-posting', function () {
		var b = this, id = String(b.dataset.job), on = b.getAttribute('aria-pressed') !== 'true';
		b.disabled = true;
		fetch(SAVE_URL, {method: 'POST', credentials: 'same-origin',
			headers: {'Content-Type': 'application/json', 'Accept': 'application/json', 'X-CSRF-TOKEN': CSRF},
			body: JSON.stringify({job_id: id, saved: on ? '1' : '0'})})
			.then(function (r) { return r.json().then(function (d) { return [r.ok, d]; }); })
			.then(function (res) {
				b.disabled = false;
				if (!res[0]) { b.title = res[1].error || 'Not saved. Try again.'; return; }
				var now = !!res[1].saved;
				if (now && SAVED.indexOf(id) < 0) SAVED.push(id);
				if (!now) SAVED = SAVED.filter(function (x) { return x !== id; });
				b.setAttribute('aria-pressed', now);
				b.innerHTML = '<i class="bi ' + (now ? 'bi-bookmark-check-fill' : 'bi-bookmark') + '" aria-hidden="true"></i> ' + (now ? 'Saved' : 'Save');
				if (window.gtag) gtag('event', now ? 'posting_save' : 'posting_unsave', {follow_kind: 'saved_posting'});
			})
			.catch(function () { b.disabled = false; b.title = 'Not saved. Try again.'; });
	});
$(document).on('show.bs.modal', '#followModal', function () {
		var f = getFilters(), form = document.getElementById('followForm');
		if (!form || form.querySelector('[name=kind]').value !== 'job_search') return;
		form.querySelector('[name=q]').value = $('#f-search').val().trim();
		form.querySelector('[name=org]').value = f.agency ? (AGENCY_IDS[f.agency] || '') : '';
		form.querySelector('[name=min_salary]').value = f.salaryMin || '';
		form.querySelector('[name=ft]').value = f.fullpart || '';
		var bits = [];
		if ($('#f-search').val().trim()) bits.push('"' + $('#f-search').val().trim() + '"');
		if (f.agency) bits.push(f.agency);
		if (f.salaryMin) bits.push('$' + f.salaryMin.toLocaleString() + '+');
		if (f.fullpart) bits.push(f.fullpart === 'F' ? 'full time' : 'part time');
		var other = f.career || f.posting || f.salfreq || f.category || f.classification || f.posted || f.hasExam;
		var note = document.getElementById('jobFollowNote');
		if (!note) { note = document.createElement('p'); note.id = 'jobFollowNote'; note.className = 'small';
			form.querySelector('.modal-body fieldset').before(note); }
		note.textContent = bits.length
			? 'You will follow: ' + bits.join(' · ') + '.' + (other ? ' The other filters you set are not part of the follow.' : '')
			: 'Set some words, an agency, a minimum salary or full or part time first: those are what a job search follows.';
	});

	// Sort
	$('#sort-by').on('change', applyFilters);

	// Clear all
	$('#clear-all').on('click', function() {
		$('#f-search').val('');
		$('#f-agency, #f-category, #f-classification').val('');
		$('#f-salary').val(0).trigger('input');
		$('.db-filter-pills').each(function() {
			$(this).find('.db-filter-pill').removeClass('is-active').first().addClass('is-active');
		});
		applyFilters();
	});

	// Mobile facets drawer toggle
	$('#facets-toggle').on('click', function() {
		$('#jobs-sidebar').toggleClass('is-open');
	});

	// ===== Load exams for cross-reference (match by civil service title name) =====
	function loadExams() {
		// Databook's copy of DCAS's exam schedule, one row per application window (test_exam_schedule.py).
		$.getJSON({{ Js::from($examsUrl) }}, function(resp) {
			var exams = (resp && resp.rows) || [];
			var now = new Date().toISOString().substring(0, 10);
			var dominated = ['canceled', 'postponed'];
			exams.forEach(function(e) {
				var title = (e.exam_title || '').trim().toUpperCase();
				var status = (e.open_competitive_promotion || '').toLowerCase();
				if (!title) return;
				// Skip canceled/postponed exams
				if (dominated.indexOf(status) >= 0) return;
				var entry = {
					title: e.exam_title || '',
					number: e.exam_number || '',
					noe: e.noe_url || null,
					type: e.open_competitive_promotion || '',
					start: (e.application_period_start || '').substring(0, 10),
					end: (e.application_period_end_date || '').substring(0, 10)
				};
				if (!EXAMS_MAP[title]) EXAMS_MAP[title] = [];
				EXAMS_MAP[title].push(entry);
			});

			// Attach exam info to each job: Active / Upcoming / Any
			ALL_JOBS.forEach(function(j) {
				var cs = j.csTitle.toUpperCase();
				var matched = EXAMS_MAP[cs];
				if (matched && matched.length) {
					// Active: filing period includes today (start <= today <= end)
					var active = matched.filter(function(ex) { return ex.start && ex.end && ex.start <= now && ex.end >= now; });
					// Upcoming: filing starts in the future (start > today)
					var upcoming = matched.filter(function(ex) { return ex.start && ex.start > now; });

					if (active.length) {
						active.sort(function(a,b) { return a.end.localeCompare(b.end); });
						j._activeExam = active[0];
						j._exam = active[0];
					} else if (upcoming.length) {
						upcoming.sort(function(a,b) { return a.start.localeCompare(b.start); });
						j._upcomingExam = upcoming[0];
						j._exam = upcoming[0];
					} else {
						j._exam = matched[0];
					}
				}
			});

			// Update exam counts in filter pills
			var actCount = ALL_JOBS.filter(function(j){return j._activeExam;}).length;
			var upCount = ALL_JOBS.filter(function(j){return j._upcomingExam;}).length;
			var anyCount = ALL_JOBS.filter(function(j){return j._exam;}).length;
			$('#f-exam .db-filter-pill[data-val="active"]').text('Active (' + actCount + ')');
			$('#f-exam .db-filter-pill[data-val="upcoming"]').text('Upcoming (' + upCount + ')');
			$('#f-exam .db-filter-pill[data-val="any"]').text('Any Exam (' + anyCount + ')');

			applyFilters();
		});
	}

	// ===== Load jobs from Databook API =====
	fapireq({{ Js::from($jobsUrl) }}, function(resp) {
		var jobs = resp.data || [];
		if (jobs.length > 0) {
			processJobs(jobs);
		} else {
			$('#jobs-loading').html('<div class="text-danger">No job data available. Please try again later.</div>');
		}
	});

	// ===== One card per POSTING, not per listing (js/db-job-postings.js, shared with the Dashboard) =====
	var foldPostings = DBJobPostings.fold, parsePostUntil = DBJobPostings.parsePostUntil;

	function processJobs(rawJobs) {
		var folded = foldPostings(rawJobs.map(norm));
		ALL_JOBS = folded.open;
		$('#jobs-loading').hide();
		$('#jobs-static').remove();   // the server's plain list (App\Custom\JobsNow): the cards replace it
		$('#total-count').text(ALL_JOBS.length.toLocaleString());
		$('#hero-count').text(ALL_JOBS.length.toLocaleString());
		$('#count-note').text('Each posting counted once (most are listed both internally and externally)' +
			(folded.closed ? '; ' + folded.closed.toLocaleString() + ' past their Post Until date not shown.' : '.'));
		populateDropdowns(ALL_JOBS);
		applyFilters();
		loadExams();
	}
});
</script>
@endsection
