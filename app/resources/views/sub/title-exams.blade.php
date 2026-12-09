{{-- The Exams tab's top (2026-10-26, the title page redesign): the newest fact, each exam on
     one time line from its application window to the list it made and that list's expiry,
     and three figures. Windows: /get/titles/{id}/time-to-list (build_time_to_list); active
     lists: the profile's `lists` (build_title_rollups' title_list); figures: title_summary.
     A canceled or postponed window is drawn hollow and never counted (#1015). --}}
@php
	$exLead = \App\Custom\TitleTabLead::of('exams', $profile ?? null);
	$exP = is_array($profile ?? null) && array_key_exists('available', $profile) ? $profile : null;
	$exS = $exP['summary'] ?? null;
	$exWindows = (is_array($timeToList ?? null) && ($timeToList['available'] ?? false)) ? ($timeToList['windows'] ?? []) : [];
	$exNever = fn ($k) => in_array(strtolower(trim((string)$k)), ['postponed', 'canceled', 'cancelled']);
	$exKey = fn ($k) => ltrim(trim((string)$k), '0');
	// One row per exam number: its window (if linked) and its active list (if any).
	$exRows = [];
	foreach ($exWindows as $w)
		$exRows[$exKey($w['exam_key'])] ??= ['exam' => $w['exam_key'], 'kind' => $w['kind'], 'closed' => $w['closed'], 'opened' => $w['opened'],
			'established' => $w['established'], 'expiry' => null, 'names' => $w['candidates'], 'open' => $w['open'] ?? false];
	foreach (($exP['lists'] ?? []) ?: [] as $l) {
		$k = $exKey($l['exam_no']);
		if (isset($exRows[$k])) {
			$exRows[$k]['expiry'] = $l['latest_expiry'];
			$exRows[$k]['established'] ??= $l['established'];
			$exRows[$k]['names'] = $l['names'];
		} else
			$exRows[$k] = ['exam' => $l['exam_no'], 'kind' => $l['open_competitive'] ? 'Open Competitive' : 'Promotion', 'closed' => null, 'opened' => null,
				'established' => $l['established'], 'expiry' => $l['latest_expiry'], 'names' => $l['names'], 'open' => false];
	}
	$exToday = date('Y-m-d');
	// A list usually follows within a year (the exam-no-list review queue's rule,
	// reviewqueue.ExamNoListQueue): a younger window is pending, never "no list found".
	$exYearAgo = date('Y-m-d', strtotime('-365 days'));
	// The next two windows still ahead, then the most recent exams: a title examined every few
	// months (Police Officer: 8 windows ahead) must not push its active lists off the line.
	$exAhead = array_filter($exRows, fn ($r) => $r['closed'] && substr($r['closed'], 0, 10) >= $exToday && !$r['established']);
	$exPast = array_diff_key($exRows, $exAhead);
	uasort($exAhead, fn ($a, $b) => strcmp((string)$a['closed'], (string)$b['closed']));
	uasort($exPast, fn ($a, $b) => strcmp((string)($b['established'] ?? $b['closed']), (string)($a['established'] ?? $a['closed'])));
	$exAll = count($exRows);
	$exAheadShown = array_slice(array_values($exAhead), 0, 2);
	$exRows = array_merge(array_reverse($exAheadShown), array_slice(array_values($exPast), 0, 8 - count($exAheadShown)));
	$exDates = [$exToday];
	foreach ($exRows as $r)
		foreach (['closed', 'established', 'expiry'] as $f)
			if (!empty($r[$f])) $exDates[] = substr($r[$f], 0, 10);
	if (!empty($exS['next_exam_close'])) $exDates[] = $exS['next_exam_close'];
	[$exLo, $exHi] = [strtotime(min($exDates)), strtotime(max($exDates))];
	$exAt = fn ($d) => $exHi > $exLo ? round((strtotime(substr($d, 0, 10)) - $exLo) / ($exHi - $exLo) * 100, 1) : 50;
	$exDay = fn ($d) => $d ? \App\Custom\DateText::date($d) : null;
	$exN = fn ($v) => $v === null ? '—' : number_format($v);
@endphp
@if ($exLead)
	<p class="db-tab-lead">{{ $exLead }}</p>
@endif
@if ($exRows)
	<section class="mb-4" id="exam-timeline">
		<h2 class="h6 mb-2">Each exam, from its application window to the list it made</h2>
		<div class="db-exam-rows" role="img" aria-label="{{ implode('; ', array_map(fn ($r) => 'exam ' . $r['exam'] . ($exNever($r['kind']) ? ', ' . strtolower($r['kind']) . ', never given' : '') . ($r['closed'] ? ', applications closed ' . $exDay($r['closed']) : '') . ($r['established'] ? ', list ' . $exDay($r['established']) : '') . ($r['expiry'] ? ' until ' . $exDay($r['expiry']) : ''), $exRows)) }}">
			@foreach ($exRows as $r)
				<div class="db-exam-row">
					<span>Exam {{ $r['exam'] }} · {{ $exNever($r['kind']) ? strtolower($r['kind']) : (stripos((string)$r['kind'], 'prom') !== false ? 'promotion' : 'open competitive') }}</span>
					<span class="db-exam-track">
						@if ($r['closed'] && $r['established'] && !$exNever($r['kind']))<i class="db-exam-gap" style="left: {{ $exAt($r['closed']) }}%; width: {{ max(0, $exAt($r['established']) - $exAt($r['closed'])) }}%"></i>@endif
						@if ($r['established'])<b class="db-exam-list" style="left: {{ $exAt($r['established']) }}%; width: {{ $r['expiry'] ? max(0.5, $exAt($r['expiry']) - $exAt($r['established'])) : 0.5 }}%"></b>@endif
						@if ($r['closed'])<em class="db-exam-window @if ($exNever($r['kind'])) is-never @endif" style="left: {{ $exAt($r['closed']) }}%"></em>@endif
						<s class="db-exam-today" style="left: {{ $exAt($exToday) }}%"></s>
					</span>
					<span class="db-exam-num">{{ $exNever($r['kind']) ? 'never given'
						: ($r['open'] ? (($r['opened'] && substr($r['opened'], 0, 10) > $exToday) ? 'opens ' . $exDay($r['opened']) : 'open until ' . $exDay($r['closed']))
						: ($r['names'] !== null ? number_format($r['names']) . ' names'
						: ($r['closed'] && substr($r['closed'], 0, 10) > $exYearAgo ? 'no list yet' : 'no list found'))) }}</span>
				</div>
			@endforeach
		</div>
		<p class="db-title-chart-note mt-2">A dot is an application window’s close; the dashed line, the time to its list; the bar, the list until it expires; the upright line is today.
			@if ($exAll > count($exRows)) {{ count($exAheadShown) ? 'The next ' . (count($exAheadShown) == 1 ? 'window' : 'two windows') . ' ahead and the most recent exams' : 'The eight most recent' }} of {{ $exAll }}; every window is in the table below.@endif
			Windows before 2025 show only when their exam number made a list: DCAS’s schedule names title codes from 2025.</p>
	</section>
@endif
@if ($exS && (($exS['ttl_median_days'] ?? null) !== null || ($exS['certs_5y'] ?? null) || ($exS['list_life_days'] ?? null) !== null))
	<div class="db-title-figures mb-4">
		<div class="db-title-figure">
			<span class="db-title-figure-label">Applications to a list</span>
			<strong>{{ ($exS['ttl_median_days'] ?? null) !== null ? $exN($exS['ttl_median_days']) . ' days' : '—' }}</strong>
			<span>{{ ($exS['ttl_windows'] ?? 0) ? 'median over ' . $exS['ttl_windows'] . ' of ' . $exS['ttl_closed_windows'] . ' closed windows' : 'no closed window reached a list' }}</span>
		</div>
		<div class="db-title-figure">
			<span class="db-title-figure-label">Names asked for, 5 years</span>
			<strong>{{ $exN($exS['cert_names_5y'] ?? null) }}</strong>
			<span>{{ ($exS['certs_5y'] ?? 0) ? $exN($exS['certs_5y']) . ' certifications for ' . $exN($exS['cert_vacancies_5y']) . ' vacancies: ' . ($exS['names_per_vacancy'] ?? '—') . ' per vacancy' : 'no certification in 5 years' }}</span>
		</div>
		<div class="db-title-figure">
			<span class="db-title-figure-label">How long a list lasts</span>
			<strong>{{ ($exS['list_life_days'] ?? null) !== null ? $exN($exS['list_life_days']) . ' days' : '—' }}</strong>
			<span>{{ ($exS['lists_terminated'] ?? 0) ? 'median over ' . $exS['lists_terminated'] . ' ended ' . ($exS['lists_terminated'] == 1 ? 'list' : 'lists') : 'no ended list on record' }}</span>
		</div>
	</div>
@endif
