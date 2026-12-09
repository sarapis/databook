@extends('layout')

@section('head')
	<meta name="description" content="NYC civil service exams — apply now, upcoming exams, and exam schedule" />
	<style>
		/* Exams page — db-* design system. Only page-specific glue lives here;
		   cards/rows/table/badges all use the shared component classes. */
		.exams-now-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: var(--db-space-2); }
		/* Exam card (light .db-card) inner layout */
		.exam-card-badges { display: flex; align-items: center; gap: var(--db-space-1); flex-wrap: wrap; margin-bottom: var(--db-space-1); }
		.exam-card-title { font-size: var(--db-text-md); font-weight: var(--db-weight-bold); line-height: var(--db-leading-snug); margin: 2px 0; }
		.exam-card-title a { color: var(--db-primary); }
		.exam-card-examno { font-family: var(--db-font-mono); font-size: var(--db-text-xs); color: var(--db-text-muted); }
		.exam-card-salary { font-weight: var(--db-weight-bold); color: var(--db-primary); font-variant-numeric: tabular-nums; margin: var(--db-space-1) 0; }
		.exam-card-deadline { font-size: var(--db-text-sm); color: var(--db-text-muted); display: flex; align-items: center; gap: 6px; }
		.exam-card-deadline strong { color: var(--db-warning-fg); }
		.exam-card-foot { display: flex; gap: var(--db-space-1); margin-top: var(--db-space-15); padding-top: var(--db-space-15); border-top: 1px solid var(--db-border); flex-wrap: wrap; }
		/* Upcoming + table action links reuse db-btn sizing */
		.exam-actions { display: inline-flex; gap: 6px; flex-shrink: 0; }
		.exams-loading { text-align: center; padding: var(--db-space-5) var(--db-space-2); color: var(--db-text-muted); }
		/* The notice's details, as an AI model read them (modules/examnotices; owner 2026-10-27). */
		.exam-card-context { font-size: var(--db-text-sm); color: var(--db-text-muted); display: flex; flex-wrap: wrap; gap: 2px 12px; margin-top: var(--db-space-1); }
		.exam-card-notice { font-size: var(--db-text-sm); margin-top: var(--db-space-1); display: flex; flex-direction: column; gap: 4px; }
		.exam-card-notice-line { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
		.exam-card-notice details summary { cursor: pointer; color: var(--db-link); }
		.exam-card-notice ul { margin: 4px 0 0; padding-left: 1.1rem; }
		.exam-card-notice p { margin: 4px 0 0; color: var(--db-text-muted); }
		/* The notice's own words, read from the PDF by pdf-ocr (modules/pdftext; owner 2026-10-29). */
		.exam-notice-text-body { max-height: 22rem; overflow-y: auto; margin-top: 4px; padding: var(--db-space-1); border: 1px solid var(--db-border); border-radius: var(--db-radius-sm, 4px); }
		.exam-notice-text-body p { color: var(--db-text); }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar', ['active' => 'titles'])
@endsection

@section('content')


{{-- The AI mark each exam card clones beside the notice's details (a model read the notice;
     no person has checked it). Its page-level tag says so once, as every page with AI content does. --}}
<template id="examNoticeMark">
	<x-db.provenance-mark tier="ai" compact>
		<dl>
			<dt>Read from</dt><dd>DCAS's Notice of Examination, by an AI model</dd>
			<dt>Checked</dt><dd>Not reviewed by a person. The notice is the authority: open it before you apply.</dd>
		</dl>
	</x-db.provenance-mark>
</template>
{{-- The same mark where the notice's own text was read (read_pdf_text.py): every value shown
     was found in that text by a machine check, and any that was not is held, never shown. --}}
<template id="examNoticeMarkChecked">
	<x-db.provenance-mark tier="ai" compact>
		<dl>
			<dt>Read from</dt><dd>DCAS's Notice of Examination, by an AI model</dd>
			<dt>Checked</dt><dd>Each value shown was found in the notice's own text by a machine check. Not reviewed by a person: the notice is the authority, so open it before you apply.</dd>
		</dl>
	</x-db.provenance-mark>
</template>
{{-- A notice a Databook reviewer confirmed value by value against the notice (the exam-notices queue). --}}
<template id="examNoticeMarkReviewed">
	<x-db.provenance-mark tier="reviewed" compact>
		<dl>
			<dt>Read from</dt><dd>DCAS's Notice of Examination, by an AI model</dd>
			<dt>Checked</dt><dd>Confirmed against the notice by a Databook reviewer. The notice is still the authority: open it before you apply.</dd>
		</dl>
	</x-db.provenance-mark>
</template>
{{-- The notice's own words: machine-read from the PDF, so Calculated, never the City's as published. --}}
<template id="examNoticeTextMark">
	<x-db.provenance-mark tier="derived" compact>
		<dl>
			<dt>Read from</dt><dd>DCAS's Notice of Examination PDF, by pdf-ocr (Symbiosis Lab)</dd>
			<dt>Checked</dt><dd>Machine-read text: a word can come out split. The notice PDF is the authority.</dd>
		</dl>
	</x-db.provenance-mark>
</template>
<div class="inner_container">
	<div class="container" style="padding-bottom: var(--db-space-5);">

		<x-db.page-head title="Exams" tab="Civil service exams"
			description="Civil service exams accepting applications now, and the schedule ahead, from DCAS’s schedule on NYC Open Data, which DCAS does not update in real time and may be out of date. Apply, read the exam’s Notice of Examination (NOE), or open the title." />
		@include('sub.analysis-tag')

		{{-- The job finder (docs/AI-HELPERS-PLAN.md §6.4, owner decision 6): describe the work, get title cards. --}}
		<div class="db-card" style="margin-bottom: var(--db-space-4);"><div class="db-card-body">
			<x-db.ai-helper key="job-finder" heading="Not sure which title fits you? Describe the work you’re looking for" />
		</div></div>

		<div id="exams-section">
			{{-- Section head --}}
			<div class="d-flex align-items-center flex-wrap" style="gap: var(--db-space-2); margin-bottom: var(--db-space-2);">
				{{-- The count beside it is both groups below, accepting and upcoming: the heading names both
				     (owner, 2026-11-17: "Accepting applications now 98" over a group of 15). --}}
				<h2 style="margin:0;">Exams accepting applications or ahead</h2>
				<span class="db-badge db-badge-success" id="exams-count"><span class="db-dot"></span>{{ $examsNow ? count($examsNow['now']) + count($examsNow['future']) : '…' }}</span>
				<div class="db-spacer" style="margin-left:auto;"></div>
				<div class="db-search" style="max-width:280px;">
					<i class="bi bi-search"></i>
					<input type="search" id="exam-search" placeholder="Search exams…" aria-label="Search exams">
				</div>
				{{-- Reports 20 and 21 (2026-12-01): each set says on hover what it shows and how it
				     differs; the line below says it for a phone, where nothing hovers. --}}
				<div class="db-filter-pills" id="exam-filters" role="group" aria-label="Which exams to show" aria-describedby="exam-sets-note">
					<button type="button" class="db-filter-pill is-active" data-filter="all" aria-pressed="true"
						title="Every exam accepting applications now or scheduled ahead, of every kind: open competitive, promotion, and the few that are neither (Qualified Incumbent exams, and exams DCAS lists as postponed or canceled).">All exams</button>
					<button type="button" class="db-filter-pill" data-filter="open" aria-pressed="false"
						title="Open to the public: anyone who meets the exam’s minimum qualifications may apply, whether or not they work for the City.">Open competitive</button>
					<button type="button" class="db-filter-pill" data-filter="promo" aria-pressed="false"
						title="Only for current City employees who hold a qualifying title, to move up to a higher title. The public cannot take these.">Promotion</button>
				</div>
			</div>
			<p class="db-text-sm text-muted" id="exam-sets-note" style="margin: 0 0 var(--db-space-2);">
				<x-db.term slug="open-competitive-exam">Open competitive</x-db.term> exams are open to anyone who meets the minimum qualifications;
				<x-db.term slug="promotion-exam">promotion</x-db.term> exams only to City employees already in a qualifying title.
				Each exam’s <x-db.term slug="notice-of-examination">Notice of Examination</x-db.term> (NOE) says who may apply, the fee and the dates.
			</p>

			{{-- The windows below are in the HTML (App\Custom\ExamsNow), so the spinner shows only when the
			     server had none; the script redraws them as cards with the notice's details. --}}
			<div id="exams-loading" class="exams-loading"@if ($examsNow) style="display:none"@endif>
				<div class="db-spinner db-spinner-lg"></div>
				<div class="mt-2">Loading exam schedule…</div>
			</div>

			{{-- Active exams as light feature cards --}}
			<div id="now-header"@if (empty($examsNow['now'])) style="display:none"@endif>
				<div class="db-eyebrow" style="margin-bottom: var(--db-space-1);"><i class="bi bi-lightning-charge-fill"></i> Accepting applications now <span class="db-badge db-badge-success" id="now-count">{{ count($examsNow['now'] ?? []) }}</span></div>
			</div>
			<div class="exams-now-grid" id="now-cards">
				@foreach ($examsNow['now'] ?? [] as $r)
					@include('partials.exam-window', ['r' => $r, 'card' => true])
				@endforeach
			</div>

			{{-- Upcoming exams as compact rows --}}
			<div id="future-header"@if (empty($examsNow['future'])) style="display:none"@endif>
				<div class="db-eyebrow" style="margin: var(--db-space-3) 0 var(--db-space-1);"><i class="bi bi-calendar-event"></i> Upcoming <span class="db-badge db-badge-neutral" id="future-count">{{ count($examsNow['future'] ?? []) }}</span></div>
			</div>
			<div id="future-list" class="db-panel" style="margin-top: var(--db-space-1);">
				@foreach ($examsNow['future'] ?? [] as $r)
					@include('partials.exam-window', ['r' => $r, 'card' => false])
				@endforeach
			</div>

			<div id="no-results" class="db-alert db-alert-info mt-3" style="display:none"><div class="db-alert-body">No exams match your search.</div></div>

			<div class="text-center mt-4">
				<button type="button" class="db-btn db-btn-outline" id="toggle-full-schedule" aria-controls="all-section" aria-expanded="false"
					title="Every application window on DCAS’s schedule in one table, past ones included, not only those open now or ahead">
					<i class="bi bi-clock-history"></i> Show the full exam schedule
				</button>
			</div>
		</div>

		{{-- SECTION: Full Exam Schedule (hidden by default) --}}
		<div class="mt-5" id="all-section" style="display:none">
			<div class="d-flex align-items-center" style="gap: var(--db-space-15); margin-bottom: var(--db-space-2);">
				<h2 style="margin:0;">Full exam schedule</h2>
				<span class="db-badge db-badge-navy" id="all-count">…</span>
			</div>
			<div id="all-loading" class="exams-loading">
				<div class="db-spinner db-spinner-lg"></div>
				<div class="mt-2">Loading full schedule…</div>
			</div>
			<div class="db-table-wrap" id="all-table-wrapper" style="display:none;">
				<div class="table-responsive">
					<table id="all-table" class="db-table display table-striped table-hover" style="width:100%">
						<thead>
							<tr>
								<th>Exam Title</th>
								<th>Exam #</th>
								<th>Type</th>
								<th>Application Opens</th>
								<th>Application Closes</th>
								<th>Last offered</th>
								<th>Active list (names)</th>
								<th>Budgeted positions</th>
								<th>Actions</th>
							</tr>
						</thead>
					</table>
				</div>
			</div>
		</div>

		{{-- Source --}}
		<div class="db-alert db-alert-info mt-4">
			<div class="db-alert-body">
				<i class="bi bi-info-circle"></i> <strong>Data Source:</strong>
				<a href="https://data.cityofnewyork.us/City-Government/Annual-Examination-Schedule-of-Each-Fiscal-Year/4ptz-hmtc" target="_blank" rel="nofollow">DCAS Annual Examination Schedule (4ptz-hmtc)</a>,
				Databook's copy<span id="exams-as-of">{{ !empty($examsNow['as_of']) ? ', as of ' . \App\Custom\ExamsNow::date($examsNow['as_of']) : '' }}</span>. One row per application window.
				<br>Beside each exam, its title on Databook: the last application window before this one, the names on its active eligible lists and its budgeted positions (the newest Position Schedule).
				“None on record” is not “never offered”: DCAS’s published schedule misses fiscal 2025’s exams and most of fiscal 2021’s.
				<br><i class="bi bi-calendar-plus"></i> <a href="{{ $examsIcalUrl }}">Subscribe to the application windows</a> in your calendar app (iCal; the schedule lists no test dates).
			</div>
		</div>

	</div>
</div>

<script>
$(document).ready(function() {
	// Databook's copy of DCAS's exam schedule (GET /get/exams): one row per application
	// window, already deduplicated (modules/examschedule, test_exam_schedule.py).
	var API = {{ Js::from($examsUrl) }};
	var TODAY = new Date().toISOString().substring(0, 10);
	var CURRENT_YEAR = new Date().getFullYear().toString();

	// ⚠ The api already serves ONE row per application window (exam number, open date,
	// close date). Deduplicating on the number alone, as this page did until 2026-10-19,
	// dropped every earlier window of a reused number: 1,183 dated windows of 1,303.
	function dedup(data) { return data; }

	// Format date
	function fmtDate(d) { return DBDate.date(d) || '—'; }
	// A date cell in a DataTable: shown as DBDate.date, sorted by its ISO key.
	function dateCell(v, t) { return t === 'sort' || t === 'type' ? DBDate.order(v) : (v ? escHtml(DBDate.date(v)) : '—'); }

	// Days until date
	function daysUntil(d) {
		if (!d) return null;
		var dt = new Date(d);
		var now = new Date();
		now.setHours(0,0,0,0);
		dt.setHours(0,0,0,0);
		return Math.ceil((dt - now) / (1000 * 60 * 60 * 24));
	}

	// Build NOE PDF URL
	// The api's link (modules/examschedule.noe_url: the fiscal year of the open date).
	// A window DCAS's published schedule leaves out, read from the exam's own notice (modules/noticewindows).
	function fromNotice(r) {
		return (r && r.source === 'dcas-notice')
			? ' <span class="text-muted small" title="DCAS’s published schedule leaves this exam out; its dates are read from its Notice of Examination.">· dates from its notice</span>'
			: '';
	}
	// Only an http(s) address is a link (review 2026-11-20 M18); every use escapes it.
	function noeUrl(r) {
		var u = r && typeof r.noe_url === 'string' ? r.noe_url.trim() : '';
		return /^https?:\/\//i.test(u) ? u : 'https://www.nyc.gov/site/dcas/employment/take-an-exam.page';
	}

	// The notice's details as an AI model read them (GET /get/exams `notice`; null until read).
	// Every string is the model's, so every string is escaped.
	function escHtml(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
	var NOTICE_MARK = (document.getElementById('examNoticeMark') || {}).innerHTML || '';
	var NOTICE_MARK_CHECKED = (document.getElementById('examNoticeMarkChecked') || {}).innerHTML || NOTICE_MARK;
	var NOTICE_MARK_REVIEWED = (document.getElementById('examNoticeMarkReviewed') || {}).innerHTML || NOTICE_MARK;
	var NOTICE_TEXT_MARK = (document.getElementById('examNoticeTextMark') || {}).innerHTML || '';
	var NOTICE_TEXT_API = API.replace(/\/get\/exams.*$/, '/get/exams/notice-text/');
	// The notice's own words (GET /get/exams/notice-text/{sha256}), fetched when opened.
	// Every string is escaped; "[p. 3](file.pdf#page=3)" becomes a link to that page of the notice.
	function noticeTextHtml(text, noe) {
		return String(text || '').split(/\n{2,}/).map(function (para) {
			var s = escHtml(para.replace(/^>\s?/gm, '').replace(/^\[!note\]\s*/, '').replace(/\\([\\`*_{}\[\]()#+\-.!>|$])/g, '$1'));
			s = s.replace(/\[p\. (\d+)\]\([^)]*\)/g, function (m, p) {
				return '<a href="' + escHtml(noe) + '#page=' + p + '" target="_blank" rel="noopener">p.&nbsp;' + p + '</a>';
			});
			return s.trim() ? '<p>' + s + '</p>' : '';
		}).join('');
	}
	document.addEventListener('toggle', function (e) {
		var d = e.target;
		if (!d.classList || !d.classList.contains('exam-notice-text') || !d.open || d.dataset.loaded) return;
		d.dataset.loaded = '1';
		var body = d.querySelector('.exam-notice-text-body');
		fetch(NOTICE_TEXT_API + d.dataset.sha).then(function (res) { return res.ok ? res.json() : null; }).then(function (j) {
			body.innerHTML = j && j.text ? noticeTextHtml(j.text, d.dataset.noe)
				: '<p>The notice\'s text is not available here. Open the notice itself.</p>';
		}).catch(function () { body.innerHTML = '<p>The notice\'s text could not be loaded. Open the notice itself.</p>'; });
	}, true);
	// The title beside each exam (modules/examcontext; an agency user's report, 2026-11-14):
	// its last offering before this window, its active list, its budgeted positions. All
	// title_summary's figures; none for a window with no title code.
	function ctxDate(d) { return DBDate.date(d) || '—'; }
	function num(n) { return (n || 0).toLocaleString('en-US'); }
	function ctxParts(r) {
		var c = r.title_context;
		if (!c) return null;
		return {
			last: c.last_offered ? ctxDate(c.last_offered) : 'none on record',
			list: c.lists ? num(c.list_names) + ' names on ' + num(c.lists) + (c.lists === 1 ? ' list' : ' lists') : 'no active list',
			positions: num(c.positions) + ' budgeted ' + (c.positions === 1 ? 'position' : 'positions'),
		};
	}
	function contextHtml(r) {
		var p = ctxParts(r);
		return p ? '<div class="exam-card-context"><span>Last offered: ' + p.last + '</span><span>Active list: ' + p.list + '</span><span>' + p.positions + '</span></div>' : '';
	}

	function noticeHtml(r) {
		var n = r && r.notice;
		if (!n) return '';
		var prov = n.provenance || {};
		// Never let one notice stop the page drawing (2026-10-28: a string here threw in .map()).
		var reqs = Array.isArray(n.requirements) ? n.requirements : [];
		var bits = [];
		if (n.fee_usd != null) bits.push('Fee $' + Number(n.fee_usd).toFixed(n.fee_usd % 1 ? 2 : 0) + (n.fee_waiver ? ' (waivers available)' : ''));
		if (n.test_kind) bits.push(escHtml(n.test_kind));
		var more = '';
		if (n.job_summary || reqs.length) {
			more = '<details><summary>What the notice asks for</summary>' +
				(n.job_summary ? '<p>' + escHtml(n.job_summary) + '</p>' : '') +
				(reqs.length ? '<ul>' + reqs.map(function (q) { return '<li>' + escHtml(q) + '</li>'; }).join('') + '</ul>' : '') +
				(n.test_date ? '<p>Test: ' + escHtml(n.test_date) + '</p>' : '') +
				'</details>';
		}
		var words = n.text_sha256 && /^[0-9a-f]{64}$/.test(n.text_sha256)
			? '<details class="exam-notice-text" data-sha="' + n.text_sha256 + '" data-noe="' + escHtml(noeUrl(r)) + '">' +
				'<summary>The notice\'s own words</summary> ' + NOTICE_TEXT_MARK +
				'<div class="exam-notice-text-body"><p>Loading…</p></div></details>'
			: '';
		if (!bits.length && !more && !words) return '';
		// The mark travels with ANY model value (the summary and requirements too); a held
		// notice has none, so its card keeps only the notice's own words.
		var line = (bits.length || more) ? '<div class="exam-card-notice-line">' + (prov.tier === 'reviewed' ? NOTICE_MARK_REVIEWED : prov.checked ? NOTICE_MARK_CHECKED : NOTICE_MARK) + ' ' + bits.join(' · ') + '</div>' : '';
		return '<div class="exam-card-notice">' + line + more + words + '</div>';
	}

	// Build Apply URL
	// What the per-exam buttons do, on hover ("NOE" alone was unexplained: report 20, 2026-12-01).
	var NOTICE_TITLE = 'title="Read this exam’s Notice of Examination (NOE): who may apply, the fee, the dates and the test (a PDF on nyc.gov)"';
	var APPLY_TITLE = 'title="Apply on DCAS’s exam site (OASys); it asks you to sign in"';
	function applyUrl(examNo) {
		return 'https://a856-exams.nyc.gov/OASysWeb/login?returnUrl=%2Fexam-application%2F' + encodeURIComponent(examNo || '');
	}

	// Title matching: multi-strategy (exact, startsWith, search fallback)
	// The nzjr-3966 dataset uses 'descr' (truncated ~30 chars) and 'title' (code)
	var titleExact = {};   // descr -> {code, min_rate, max_rate}
	var titleDescrs = [];  // [{descr, code, min_rate, max_rate}] for startsWith matching
	var titleReady = false;

	function cleanExamTitle(examTitle) {
		var clean = (examTitle || '');
		// Strip everything after first newline (some titles have sub-lists)
		clean = clean.split('\n')[0];
		while (/\s*\([^)]*\)\s*$/.test(clean)) {
			clean = clean.replace(/\s*\([^)]*\)\s*$/, '');
		}
		return clean.trim().toUpperCase();
	}

	function findTitleInfo(examTitle) {
		var clean = cleanExamTitle(examTitle);
		if (!clean) return null;
		// Strategy 1: Exact match
		if (titleExact[clean]) return titleExact[clean];
		// Strategy 2: startsWith (handles truncated descriptions)
		for (var i = 0; i < titleDescrs.length; i++) {
			var d = titleDescrs[i];
			if (clean.indexOf(d.descr) === 0 || d.descr.indexOf(clean) === 0) {
				return d;
			}
		}
		return null;
	}

	function titleHrefFor(examTitle) {
		var info = findTitleInfo(examTitle);
		if (info) return '/t/' + encodeURIComponent(info.code);
		var clean = cleanExamTitle(examTitle);
		return '/titles?search=' + encodeURIComponent(clean);
	}

	function salaryFor(examTitle) {
		var info = findTitleInfo(examTitle);
		if (!info || !info.min_rate) return null;
		var min = parseInt(info.min_rate) || 0;
		var max = parseInt(info.max_rate) || 0;
		if (!min && !max) return null;
		if (min && max && min !== max) return '$' + min.toLocaleString() + ' – $' + max.toLocaleString();
		return '$' + (max || min).toLocaleString();
	}

	// Load title codes + salary from civil service titles dataset
	$.getJSON({{ Js::from($titlesUrl) }}, function(resp) {
		// Databook's copy of the civil service titles (nyccivilservicetitles, NYC Open Data nzjr-3966).
		((resp && resp.rows) || []).forEach(function(r) {
			var desc = (r['Title Description'] || '').toUpperCase().trim();
			var code = r['Title Code'] || '';
			if (desc && code) {
				var entry = {code: code, descr: desc, min_rate: r['Minimum Salary Rate'], max_rate: r['Maximum Salary Rate']};
				titleExact[desc] = entry;
				titleDescrs.push(entry);
			}
		});
		titleReady = true;
		// Re-render any already-displayed links & salary
		$('[data-exam-resolve]').each(function() {
			var examTitle = $(this).attr('data-exam-resolve');
			$(this).attr('href', titleHrefFor(examTitle));
		});
		$('[data-salary-resolve]').each(function() {
			var examTitle = $(this).attr('data-salary-resolve');
			var sal = salaryFor(examTitle);
			if (sal) $(this).text(sal).show();
		});
	});

	// ===== LOAD ALL EXAMS =====
	$.getJSON(API, function(resp) {
		var data = dedup((resp && resp.rows) || []);
		if (resp && resp.as_of) $('#exams-as-of').text(', as of ' + fmtDate(resp.as_of + 'T00:00:00'));
		var now = [], future = [], all = [];

		data.forEach(function(r) {
			var start = r.application_period_start;
			var end = r.application_period_end_date;

			// Classify
			if (start && end) {
				var s = start.substring(0, 10);
				var e = end.substring(0, 10);
				if (s <= TODAY && e >= TODAY) {
					now.push(r);
				} else if (s > TODAY) {
					future.push(r);
				}
			}
			all.push(r);
		});

		// Sort
		now.sort(function(a, b) { return (a.application_period_end_date || '').localeCompare(b.application_period_end_date || ''); });
		future.sort(function(a, b) { return (a.application_period_start || '').localeCompare(b.application_period_start || ''); });

		// ===== UNIFIED RENDER =====
		$('#exams-loading').hide();

		var allNowExams = now;
		var allFutureExams = future;
		var currentFilter = 'all';
		var currentSearch = '';

		function applyFilters(items) {
			var filtered = items;
			if (currentFilter === 'open') {
				filtered = filtered.filter(function(r) { return (r.open_competitive_promotion || '').toLowerCase().indexOf('open') >= 0; });
			} else if (currentFilter === 'promo') {
				filtered = filtered.filter(function(r) { return (r.open_competitive_promotion || '').toLowerCase().indexOf('promo') >= 0; });
			}
			if (currentSearch) {
				var q = currentSearch.toLowerCase();
				filtered = filtered.filter(function(r) {
					return ((r.exam_title || '').toLowerCase().indexOf(q) >= 0) ||
						((r.exam_number || '').indexOf(q) >= 0) ||
						((r.open_competitive_promotion || '').toLowerCase().indexOf(q) >= 0);
				});
			}
			return filtered;
		}

		function renderAll() {
			var filteredNow = applyFilters(allNowExams);
			var filteredFuture = applyFilters(allFutureExams);
			var total = filteredNow.length + filteredFuture.length;
			$('#exams-count').text(total);
			$('#no-results').toggle(total === 0);

			// Active cards
			$('#now-count').text(filteredNow.length);
			$('#now-header').toggle(filteredNow.length > 0);
			var html = '';
			filteredNow.forEach(function(r) {
				var days = daysUntil(r.application_period_end_date);
				var daysText = days !== null ? (days === 0 ? 'Last day!' : days + ' days left') : '';
				var titleHref = titleHrefFor(r.exam_title);
				var sal = salaryFor(r.exam_title);
				var esc = escHtml(r.exam_title);   // City text, printed as text (review 2026-11-20 M18)
				var salaryHtml = sal
					? '<div class="exam-card-salary">' + sal + '</div>'
					: '<div class="exam-card-salary" data-salary-resolve="' + esc + '" style="display:none"></div>';

				html += '<div class="db-card is-hoverable">' +
					'<div class="db-card-body">' +
						'<div class="exam-card-badges">' +
							'<span class="db-badge db-badge-success"><span class="db-dot"></span> Accepting</span>' +
							((r.open_competitive_promotion) ? '<span class="db-type-label">' + escHtml(r.open_competitive_promotion) + '</span>' : '') +
						'</div>' +
						'<div class="exam-card-title"><a href="' + titleHref + '" data-exam-resolve="' + esc + '">' + escHtml(r.exam_title || 'Untitled') + '</a></div>' +
						'<div class="exam-card-examno">Exam #' + escHtml(r.exam_number) + '</div>' +
						salaryHtml +
						'<div class="exam-card-deadline"><i class="bi bi-calendar-event"></i> Apply by <strong>' + fmtDate(r.application_period_end_date) + '</strong>' +
							(daysText ? ' · ' + daysText : '') +
						'</div>' +
						contextHtml(r) +
						noticeHtml(r) +
						'<div class="exam-card-foot">' +
							'<a href="' + applyUrl(r.exam_number) + '" target="_blank" class="db-btn db-btn-primary db-btn-sm" ' + APPLY_TITLE + '><i class="bi bi-box-arrow-up-right"></i> Apply</a>' +
							'<a href="' + escHtml(noeUrl(r)) + '" target="_blank" class="db-btn db-btn-outline db-btn-sm" ' + NOTICE_TITLE + '>Notice</a>' +
							'<a href="' + titleHref + '" data-exam-resolve="' + esc + '" class="db-btn db-btn-ghost db-btn-sm" title="This exam’s civil service title on Databook: its pay, positions and past exams">Title</a>' +
						'</div>' +
					'</div>' +
				'</div>';
			});
			$('#now-cards').html(html);

			// Upcoming rows
			$('#future-count').text(filteredFuture.length);
			$('#future-header').toggle(filteredFuture.length > 0);
			var fhtml = '';
			filteredFuture.forEach(function(r) {
				var titleHref = titleHrefFor(r.exam_title);
				var sal = salaryFor(r.exam_title);
				var esc = escHtml(r.exam_title);   // City text, printed as text (review 2026-11-20 M18)
				var salaryBit = sal ? ' · <span class="db-money">' + sal + '</span>' : '';

				fhtml += '<div class="db-list-item">' +
					'<div class="db-list-item-main">' +
						'<div class="db-list-item-title"><a href="' + titleHref + '" data-exam-resolve="' + esc + '">' + escHtml(r.exam_title || 'Untitled') + '</a></div>' +
						'<div class="db-list-item-meta">Exam #' + escHtml(r.exam_number) + ' · ' + escHtml(r.open_competitive_promotion) + salaryBit + '</div>' +
						contextHtml(r) +
					'</div>' +
					'<div class="db-list-item-aside">' + fmtDate(r.application_period_start) + ' – ' + fmtDate(r.application_period_end_date) + '</div>' +
					'<div class="exam-actions">' +
						'<a class="db-btn db-btn-outline db-btn-sm" href="' + escHtml(noeUrl(r)) + '" target="_blank" ' + NOTICE_TITLE + '>Notice</a>' +
						'<a class="db-btn db-btn-primary db-btn-sm" href="' + applyUrl(r.exam_number) + '" target="_blank" ' + APPLY_TITLE + '>Apply</a>' +
					'</div>' +
				'</div>';
			});
			$('#future-list').html(fhtml);
		}

		renderAll();

		// Filter buttons
		$('#exam-filters .db-filter-pill').on('click', function() {
			$('#exam-filters .db-filter-pill').removeClass('is-active').attr('aria-pressed', 'false');
			$(this).addClass('is-active').attr('aria-pressed', 'true');
			currentFilter = $(this).data('filter');
			renderAll();
		});

		// Search
		var searchTimer;
		$('#exam-search').on('input', function() {
			var self = this;
			clearTimeout(searchTimer);
			searchTimer = setTimeout(function() {
				currentSearch = $(self).val().trim();
				renderAll();
			}, 200);
		});

		// Toggle full schedule
		$('#toggle-full-schedule').on('click', function() {
			var section = $('#all-section');
			if (section.is(':visible')) {
				section.slideUp(300);
				$(this).attr('aria-expanded', 'false').html('<i class="bi bi-clock-history"></i> Show the full exam schedule');
			} else {
				section.slideDown(300);
				$(this).attr('aria-expanded', 'true').html('<i class="bi bi-chevron-up"></i> Hide the full exam schedule');
			}
		});

		// ===== RENDER: Full Schedule Table =====
		$('#all-loading').hide();
		$('#all-count').text(all.length);
		$('#all-table-wrapper').show();

		$('#all-table').DataTable({
			data: all,
			deferRender: true,
			pageLength: 25,
			order: [[4, 'desc']],
			columns: [
				{data: function(r) { return escHtml(r.exam_title) + fromNotice(r); }},
				{data: function(r) { return escHtml(r.exam_number); }},
				{data: function(r) { return escHtml(r.open_competitive_promotion); }},
				{data: function(r) { return r.application_period_start || null; }, render: dateCell},
				{data: function(r) { return r.application_period_end_date || null; }, render: dateCell},
				{data: function(r) { return r.title_context && r.title_context.last_offered || null; }, render: dateCell},
				{data: function(r) { return r.title_context ? r.title_context.list_names : null; }, className: 'text-end',
				 render: function(v, t) { return t === 'display' ? (v === null ? '—' : num(v)) : (v === null ? -1 : v); }},
				{data: function(r) { return r.title_context ? r.title_context.positions : null; }, className: 'text-end',
				 render: function(v, t) { return t === 'display' ? (v === null ? '—' : num(v)) : (v === null ? -1 : v); }},
				{data: function(r) {
					return '<a class="db-btn db-btn-outline db-btn-sm" href="' + escHtml(noeUrl(r)) + '" target="_blank" style="margin-right:4px" ' + NOTICE_TITLE + '>Notice</a>' +
						'<a class="db-btn db-btn-primary db-btn-sm" href="' + applyUrl(r.exam_number) + '" target="_blank" ' + APPLY_TITLE + '>Apply</a>';
				}}
			]
		});

	}).fail(function() {
		$('#now-loading, #future-loading, #all-loading').html('<div class="text-danger">Failed to load exam data. Please try again later.</div>');
	});
});
</script>

@endsection
