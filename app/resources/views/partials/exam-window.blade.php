{{-- One exam window as plain HTML, the server's copy of what jobs_exams' script draws
     (App\Custom\ExamsNow; SEO review 2026-12-01). $r: a /get/exams row; $card: accepting now. --}}
@php
	$exTitle = \App\Custom\ExamsNow::titleUrl($r);
	$exApply = 'https://a856-exams.nyc.gov/OASysWeb/login?returnUrl=%2Fexam-application%2F' . rawurlencode((string) ($r['exam_number'] ?? ''));
	$exCtx = is_array($r['title_context'] ?? null) ? $r['title_context'] : null;
	$exName = (string) (($r['exam_title'] ?? '') ?: 'Untitled');
@endphp
@if ($card)
<div class="db-card">
	<div class="db-card-body">
		<div class="exam-card-badges">
			<span class="db-badge db-badge-success"><span class="db-dot"></span> Accepting</span>
			@if (!empty($r['open_competitive_promotion']))<span class="db-type-label">{{ $r['open_competitive_promotion'] }}</span>@endif
		</div>
		<div class="exam-card-title">@if ($exTitle)<a href="{{ $exTitle }}">{{ $exName }}</a>@else{{ $exName }}@endif</div>
		<div class="exam-card-examno">Exam #{{ $r['exam_number'] ?? '' }}</div>
		<div class="exam-card-deadline"><i class="bi bi-calendar-event"></i> Apply by <strong>{{ \App\Custom\ExamsNow::date($r['application_period_end_date'] ?? null) }}</strong></div>
@else
<div class="db-list-item">
	<div class="db-list-item-main">
		<div class="db-list-item-title">@if ($exTitle)<a href="{{ $exTitle }}">{{ $exName }}</a>@else{{ $exName }}@endif</div>
		<div class="db-list-item-meta">Exam #{{ $r['exam_number'] ?? '' }} · {{ $r['open_competitive_promotion'] ?? '' }}</div>
@endif
		@if ($exCtx)
		<div class="exam-card-context">
			<span>Last offered: {{ !empty($exCtx['last_offered']) ? \App\Custom\ExamsNow::date($exCtx['last_offered']) : 'none on record' }}</span>
			<span>Active list: {{ !empty($exCtx['lists']) ? number_format((int) ($exCtx['list_names'] ?? 0)) . ' names on ' . number_format((int) $exCtx['lists']) . ((int) $exCtx['lists'] === 1 ? ' list' : ' lists') : 'no active list' }}</span>
			<span>{{ number_format((int) ($exCtx['positions'] ?? 0)) }} budgeted {{ (int) ($exCtx['positions'] ?? 0) === 1 ? 'position' : 'positions' }}</span>
		</div>
		@endif
@if ($card)
		<div class="exam-card-foot">
			<a href="{{ $exApply }}" target="_blank" class="db-btn db-btn-primary db-btn-sm" title="Apply on DCAS’s exam site (OASys); it asks you to sign in"><i class="bi bi-box-arrow-up-right"></i> Apply</a>
			<a href="{{ \App\Custom\ExamsNow::noticeUrl($r) }}" target="_blank" class="db-btn db-btn-outline db-btn-sm" title="Read this exam’s Notice of Examination (NOE): who may apply, the fee, the dates and the test (a PDF on nyc.gov)">Notice</a>
		</div>
	</div>
</div>
@else
	</div>
	<div class="db-list-item-aside">{{ \App\Custom\ExamsNow::date($r['application_period_start'] ?? null) }} – {{ \App\Custom\ExamsNow::date($r['application_period_end_date'] ?? null) }}</div>
	<div class="exam-actions">
		<a class="db-btn db-btn-outline db-btn-sm" href="{{ \App\Custom\ExamsNow::noticeUrl($r) }}" target="_blank" title="Read this exam’s Notice of Examination (NOE): who may apply, the fee, the dates and the test (a PDF on nyc.gov)">Notice</a>
		<a class="db-btn db-btn-primary db-btn-sm" href="{{ $exApply }}" target="_blank" title="Apply on DCAS’s exam site (OASys); it asks you to sign in">Apply</a>
	</div>
</div>
@endif
