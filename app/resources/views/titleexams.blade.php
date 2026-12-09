@extends('layout')

@section('head')
	<meta name="description" content="{{ $snippet }}" />
	<style>
		/* Exams tab (View D) — db-* design system. Reuses the Civil Service Exams (View C)
		   card/row treatment. Only tab-specific glue lives here. */
		.exams-loading { text-align: center; padding: var(--db-space-5) var(--db-space-2); color: var(--db-text-muted); }
		.exam-card-badges { display: flex; align-items: center; gap: var(--db-space-1); flex-wrap: wrap; margin-bottom: var(--db-space-1); }
		.exam-card-title { font-size: var(--db-text-md); font-weight: var(--db-weight-bold); line-height: var(--db-leading-snug); margin: 2px 0; }
		.exam-card-title a { color: var(--db-primary); }
		.exam-card-examno { font-family: var(--db-font-mono); font-size: var(--db-text-xs); color: var(--db-text-muted); }
		.exam-card-salary { font-weight: var(--db-weight-bold); color: var(--db-primary); font-variant-numeric: tabular-nums; margin: var(--db-space-1) 0; }
		.exam-card-deadline { font-size: var(--db-text-sm); color: var(--db-text-muted); display: flex; align-items: center; gap: 6px; }
		.exam-card-deadline strong { color: var(--db-warning-fg); }
		/* The windows as a grid of cards: one full-width card per exam held its content in the left
		   fifth of the page (owner, 2026-11-17). */
		.exam-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr)); gap: var(--db-space-15); }
		.exam-cards > .db-card { height: 100%; }
		.exam-card-foot { display: flex; gap: var(--db-space-1); margin-top: var(--db-space-15); padding-top: var(--db-space-15); border-top: 1px solid var(--db-border); flex-wrap: wrap; }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	@include('sub.titleheader', ['active' => $section])

	<div class="inner_container">
		<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-5);">
			@include('sub.title-follow-prompt', ['promptSource' => 'exams', 'followCode' => $titles[0]['Title Code'] ?? '',
				'promptText' => 'We will tell you when an exam\'s application window is announced, and when a new eligible list is established.'])
			@include('sub.title-exams')
			{{-- Days from application close to an established list, per window of this title
			     (/get/titles/{id}/time-to-list: build_time_to_list, the civil-service-reform site's
			     Time to hire method; test_time_to_list.py). Computed by Databook, so marked. --}}
			@php $ttl = $timeToList ?? null; @endphp
			@if ($ttl === false)
				<div class="db-alert db-alert-warning mb-4"><div class="db-alert-body">The time from exam to list could not be loaded just now.</div></div>
			@elseif (is_array($ttl) && ($ttl['available'] ?? false) && !empty($ttl['windows']))
				<section class="mb-5" id="time-to-list">
					<h2 class="h4 mb-1">From application close to an established list</h2>
					<p class="mb-2">
						@php $closedN = $ttl['closed_windows'] ?? count($ttl['windows']); $openN = $ttl['open_windows'] ?? 0; @endphp
						@if ($ttl['joined'])
							Median <strong>{{ number_format($ttl['median_days']) }} days</strong> over the {{ $ttl['joined'] }}
							of {{ $closedN }} closed application {{ $closedN === 1 ? 'window' : 'windows' }} that reached a list.
							<x-db.provenance-mark tier="derived" />
						@elseif ($closedN)
							None of this title’s {{ $closedN }} closed application {{ $closedN === 1 ? 'window' : 'windows' }} can be followed to a list.
						@endif
						@if ($openN) {{ $openN }} more {{ $openN === 1 ? 'has' : 'have' }} not closed yet.@endif
					</p>
					<p class="small db-muted mb-2">A window’s list is the earliest list established on its exam number after applications closed, from the
						<a href="https://data.cityofnewyork.us/d/vx8i-nprf" rel="nofollow">active</a> and
						<a href="https://data.cityofnewyork.us/d/qu8g-sxqf" rel="nofollow">terminated</a> eligible lists.
						“No list found” can mean a cancelled exam, a list under another number, or one not yet established.
						Method: <a href="{{ url('/sites/civil-service-reform/time-to-hire') }}">Time to hire</a>.
						@if (!empty($ttl['built_at'])) Built {{ substr($ttl['built_at'], 0, 10) }}.@endif</p>
					<div class="table-responsive">
						<table class="table db-table">
							<thead><tr><th>Applications closed</th><th>Exam</th><th>List established</th><th class="text-end">Days</th><th class="text-end">Candidates</th></tr></thead>
							<tbody>
							@foreach ($ttl['windows'] as $w)
								@php $never = in_array(strtolower(trim((string)($w['kind'] ?? ''))), ['postponed', 'canceled', 'cancelled']); @endphp
								<tr @if ($never) class="db-muted" @endif><td>{{ $w['closed'] }}</td><td>{{ $w['exam_key'] }} · {{ $w['exam_title'] }}@if ($w['kind'] ?? null) · {{ $w['kind'] }}@endif</td>
									{{-- A canceled or postponed window was never given: never "No list found" (#1015). --}}
									{{-- A list usually follows within a year (reviewqueue.ExamNoListQueue): a younger window is pending. --}}
									<td>{{ $never ? ucfirst(strtolower($w['kind'])) . ': never given' : ($w['established'] ?? (($w['open'] ?? false) ? 'Applications close ' . $w['closed'] : (substr((string)$w['closed'], 0, 10) > date('Y-m-d', strtotime('-365 days')) ? 'No list yet' : 'No list found'))) }}</td>
									<td class="text-end">{{ $w['days'] !== null ? number_format($w['days']) : '—' }}</td>
									<td class="text-end">{{ $w['candidates'] !== null ? number_format($w['candidates']) : '—' }}</td></tr>
							@endforeach
							</tbody>
						</table>
					</div>
				</section>
			@endif
			<div class="row justify-content-center">
				<div class="col-md-12">
					<div id="exams-loading" class="exams-loading">
						<div class="db-spinner db-spinner-lg"></div>
						<div class="mt-2">Loading exam schedule for this title…</div>
					</div>
					<div id="exams-content"></div>
				</div>
			</div>
		</div>
	</div>

<script>
$(document).ready(function() {
	var TITLE_DESC = @json($titles[0]['Title Description']);
	var TITLE_CODE = @json($titles[0]['Title Code']);
	var TITLE_MIN = @json($titles[0]['Minimum Salary Rate'] ?? null);
	var TITLE_MAX = @json($titles[0]['Maximum Salary Rate'] ?? null);
	// Databook's copy of DCAS's exam schedule: one row per application window (test_exam_schedule.py).
	var API = {{ Js::from($examsUrl) }};
	var TODAY = new Date().toISOString().substring(0, 10);
	var TITLE_NAME = @json($titles[0]['Title Description'] ?? 'Untitled');
	var YEAR = new Date().getFullYear().toString();

	function fmtDate(d) {
		return DBDate.date(d) || '—';
	}

	function daysUntil(d) {
		if (!d) return null;
		var dt = new Date(d); var now = new Date();
		now.setHours(0,0,0,0); dt.setHours(0,0,0,0);
		return Math.ceil((dt - now) / 86400000);
	}

	// The api's link (modules/examschedule.noe_url: the fiscal year of the open date).
	// A window DCAS's published schedule leaves out, read from the exam's own notice (modules/noticewindows).
	function fromNotice(r) {
		return (r && r.source === 'dcas-notice')
			? ' <span class="text-muted small" title="DCAS’s published schedule leaves this exam out; its dates are read from its Notice of Examination.">· dates from its notice</span>'
			: '';
	}
	function noeUrl(r) { return (r && r.noe_url) || 'https://www.nyc.gov/site/dcas/employment/take-an-exam.page'; }
	function applyUrl(n) { return 'https://a856-exams.nyc.gov/OASysWeb/login?returnUrl=%2Fexam-application%2F' + n; }

	// Fetch all exams, filter by title description match
	$.getJSON(API, function(resp) {
		// Already one row per application window; never re-deduplicate on the number.
		var allExams = (resp && resp.rows) || [];

		// Match: exam title contains or starts with the title description (case-insensitive)
		var clean = TITLE_DESC.toUpperCase().trim();
		var matched = allExams.filter(function(r) {
			var et = (r.exam_title || '').toUpperCase().trim();
			// Strip trailing parentheticals for comparison
			var stripped = et.replace(/\s*\([^)]*\)\s*$/g, '').trim();
			stripped = stripped.replace(/\s*\([^)]*\)\s*$/g, '').trim();
			// A window that names its title code matches on the code (padded, as titles are keyed).
			if (r.title_code && String(r.title_code).trim().padStart(5, '0') === TITLE_CODE) return true;
			// ⚠ A window with no exam title (the 11 read from notices, 2026-11-15) matches only on its
			// code: an empty name is a prefix of every title, so it showed on EVERY title's tab (found
			// 2026-11-17: Community Coordinator listed 11 exams of six other titles).
			if (!stripped) return false;
			return stripped === clean || stripped.indexOf(clean) === 0 || clean.indexOf(stripped) === 0;
		});

		// The salary range from this title's own row (the controller read it from nyccivilservicetitles).
		(function() {
			var sal = '';
			if (TITLE_MIN || TITLE_MAX) {
				var min = parseInt(TITLE_MIN) || 0;
				var max = parseInt(TITLE_MAX) || 0;
				if (min && max && min !== max) sal = '$' + min.toLocaleString() + ' – $' + max.toLocaleString();
				else if (max || min) sal = '$' + (max || min).toLocaleString();
			}

			$('#exams-loading').hide();

			if (matched.length === 0) {
				$('#exams-content').html('<div class="db-empty"><i class="bi bi-card-checklist db-empty-icon"></i><div class="db-empty-title">No exams found for this title.</div><div class="db-empty-text">Check the <a href="/jobs-exams">full exam schedule</a> for all available exams.</div></div>');
				return;
			}

			// Sort: active first, then upcoming, then past
			matched.sort(function(a, b) {
				var aStart = (a.application_period_start || '').substring(0,10);
				var aEnd = (a.application_period_end_date || '').substring(0,10);
				var bStart = (b.application_period_start || '').substring(0,10);
				var bEnd = (b.application_period_end_date || '').substring(0,10);
				var aActive = (aStart <= TODAY && aEnd >= TODAY) ? 0 : (aStart > TODAY ? 1 : 2);
				var bActive = (bStart <= TODAY && bEnd >= TODAY) ? 0 : (bStart > TODAY ? 1 : 2);
				if (aActive !== bActive) return aActive - bActive;
				return (bEnd || '').localeCompare(aEnd || '');
			});

			var html = '<div class="db-table-count"><i class="bi bi-card-checklist"></i> ' + matched.length + ' Exam' + (matched.length > 1 ? 's' : '') + ' Found</div><div class="exam-cards">';
			matched.forEach(function(r) {
				var start = (r.application_period_start || '').substring(0,10);
				var end = (r.application_period_end_date || '').substring(0,10);
				var isActive = start <= TODAY && end >= TODAY;
				var isUpcoming = start > TODAY;
				var badge = isActive ? '<span class="db-badge db-badge-success"><span class="db-dot"></span> Accepting Applications</span>'
					: isUpcoming ? '<span class="db-badge db-badge-navy">Upcoming</span>'
					: '<span class="db-badge db-badge-neutral">Closed</span>';
				var deadlineHtml = '';
				if (isActive) {
					var d = daysUntil(r.application_period_end_date);
					deadlineHtml = '<div class="exam-card-deadline"><i class="bi bi-calendar-event"></i> Apply by <strong>' + fmtDate(r.application_period_end_date) + '</strong>' +
						(d !== null ? ' · ' + (d === 0 ? 'Last day!' : d + ' days left') : '') + '</div>';
				} else if (start && end) {
					deadlineHtml = '<div class="exam-card-deadline"><i class="bi bi-calendar-event"></i> ' + fmtDate(r.application_period_start) + ' – ' + fmtDate(r.application_period_end_date) + '</div>';
				}

				html += '<div class="db-card">' +
					'<div class="db-card-body">' +
						'<div class="exam-card-badges">' +
							badge +
							((r.open_competitive_promotion) ? '<span class="db-type-label">' + r.open_competitive_promotion + '</span>' : '') +
						'</div>' +
						// A window read from its notice carries no exam title: it is this title's exam, so it says so.
						'<div class="exam-card-title">' + (r.exam_title || TITLE_NAME) + '</div>' +
						'<div class="exam-card-examno">Exam #' + (r.exam_number || '') + fromNotice(r) + '</div>' +
						(sal ? '<div class="exam-card-salary">' + sal + '</div>' : '') +
						deadlineHtml +
						'<div class="exam-card-foot">' +
							'<a class="db-btn db-btn-outline db-btn-sm" href="' + noeUrl(r) + '" target="_blank"><i class="bi bi-box-arrow-up-right"></i> Notice of Exam</a>' +
							// Apply only while a window is open or ahead: a closed exam takes no applications.
							((isActive || isUpcoming) ? '<a class="db-btn db-btn-primary db-btn-sm" href="' + applyUrl(r.exam_number) + '" target="_blank"><i class="bi bi-box-arrow-up-right"></i> Apply</a>' : '') +
						'</div>' +
					'</div>' +
				'</div>';
			});

			html += '</div>';
			html += '<div class="db-alert db-alert-info mt-3"><div class="db-alert-body"><i class="bi bi-info-circle"></i> Data from <a href="https://data.cityofnewyork.us/City-Government/Annual-Examination-Schedule-of-Each-Fiscal-Year/4ptz-hmtc" target="_blank">DCAS Annual Examination Schedule</a> on NYC Open Data, which DCAS does not update in real time and may be out of date. A window marked “dates from its notice” is one the schedule leaves out, read from the exam’s Notice of Examination. See all exams on the <a href="/jobs-exams">Exams page</a>.</div></div>';
			$('#exams-content').html(html);
		})();
	}).fail(function() {
		$('#exams-loading').html('<div class="text-danger">Failed to load exam data.</div>');
	});
});
</script>

@endsection
