@extends('layout')

@section('head')
	<meta name="description" content="{{ $snippet }}" />
	<style>
		/* Overview tab: four headline figures, then one panel per question, each drawn from a tab's
		   figures (2026-10-26, the title page redesign; Overview A). db-* tokens only. */
		.title-ov-note { font-size: var(--db-text-sm); color: var(--db-text-muted); }
		.title-ov-table td.num, .title-ov-table th.num { text-align: right; font-variant-numeric: tabular-nums; }
		/* The strip holds 4 or 5 figures (Paid only when the Civil List has pay): one row whatever the
		   count. A 4-column grid put the fifth alone on a second row (owner, 2026-11-17). */
		.tov-strip { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); border: 1px solid var(--db-border); border-radius: var(--db-radius-lg); overflow: hidden; margin-bottom: var(--db-space-3); }
		.tov-strip > div { padding: var(--db-space-2) var(--db-space-3); border-right: 1px solid var(--db-border); display: flex; flex-direction: column; gap: 2px; min-width: 0; }
		.tov-strip > div:last-child { border-right: 0; }
		.tov-label { font-size: var(--db-text-3xs); font-weight: var(--db-weight-semibold); letter-spacing: .05em; text-transform: uppercase; color: var(--db-text-muted); }
		.tov-value { font-size: var(--db-text-2xl); font-weight: var(--db-weight-bold); color: var(--db-primary); line-height: 1.15; }
		.tov-value.is-none { color: var(--db-gray-600); }
		.tov-sub { font-size: var(--db-text-2xs); color: var(--db-text-muted); }
		.tov-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--db-space-3); margin-bottom: var(--db-space-5); }
		/* 6 or 7 panels: an odd last one (The work) takes the full row rather than half of it. */
		.tov-grid > .tov-panel:last-child:nth-child(odd) { grid-column: 1 / -1; }
		.tov-panel { border: 1px solid var(--db-border); border-radius: var(--db-radius-lg); padding: var(--db-space-3); display: flex; flex-direction: column; gap: var(--db-space-15); min-width: 0; }
		.tov-head { display: flex; justify-content: space-between; align-items: baseline; gap: var(--db-space-1); flex-wrap: wrap; }
		.tov-head h2 { font-size: var(--db-text-lg); color: var(--db-primary); margin: 0; }
		.tov-from { font-size: var(--db-text-2xs); color: var(--db-text-muted); }
		.tov-lead { font-size: var(--db-text-base); line-height: 1.5; margin: 0; }
		.tov-detail { font-size: var(--db-text-sm); color: var(--db-gray-700); line-height: 1.5; margin: 0; }
		.tov-grow { margin: 0; padding-left: 1.2em; display: flex; flex-direction: column; gap: var(--db-space-15); }
		.tov-grow .tov-label { display: block; }
		.tov-links { display: flex; gap: var(--db-space-2); flex-wrap: wrap; font-size: var(--db-text-xs); font-weight: var(--db-weight-semibold); margin-top: auto; }
		.tov-rows { display: flex; flex-direction: column; gap: var(--db-space-1); }
		.tov-row { display: grid; grid-template-columns: minmax(0, 11rem) minmax(0, 1fr) auto; gap: var(--db-space-15); align-items: center; font-size: var(--db-text-xs); }
		.tov-row .tov-num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
		.tov-track { position: relative; height: 10px; background: var(--db-gray-100); border-radius: 3px; }
		.tov-track > span { position: absolute; top: 0; bottom: 0; background: var(--db-accent); border-radius: 3px; min-width: 4px; }
		.tov-track > i { position: absolute; top: -4px; bottom: -4px; width: 2px; background: var(--db-primary); }
		.tov-bar { display: block; height: 10px; background: var(--db-accent); border-radius: 2px; min-width: 2px; }
		.tov-bar.is-other { background: var(--db-gray-400); }
		.tov-spark { width: 100%; height: 72px; display: block; }
		.tov-ladder { display: flex; align-items: stretch; gap: var(--db-space-1); flex-wrap: wrap; }
		.tov-step { border: 1px solid var(--db-border); border-radius: var(--db-radius); padding: var(--db-space-1) var(--db-space-15); display: flex; flex-direction: column; gap: 2px; font-size: var(--db-text-xs); flex: 1 1 10rem; min-width: 0; }
		.tov-step.is-this { background: var(--db-primary); border-color: var(--db-primary); color: var(--db-text-on-navy); }
		.tov-step.is-none { border-style: dashed; color: var(--db-text-muted); }
		.tov-step strong { font-size: var(--db-text-sm); }
		.tov-arrow { align-self: center; color: var(--db-gray-500); }
		.tov-quote { border-left: 3px solid var(--db-border-strong); padding: var(--db-space-1) var(--db-space-15); background: var(--db-gray-050); font-size: var(--db-text-sm); margin: 0; }
		.tov-doc { display: flex; gap: var(--db-space-2); align-items: center; border: 1px solid var(--db-border); border-radius: var(--db-radius); padding: var(--db-space-15); background: var(--db-navy-050); text-decoration: none; color: var(--db-text); }
		.tov-doc .bi { font-size: 28px; color: var(--db-primary); }
		.tov-doc.is-empty { background: var(--db-gray-100); color: var(--db-gray-600); }
		.tov-doc.is-empty .bi { color: var(--db-gray-500); }
		@media (max-width: 900px) {
			.tov-grid { grid-template-columns: minmax(0, 1fr); }
			.tov-strip { grid-auto-flow: row; grid-template-columns: repeat(2, minmax(0, 1fr)); }
			.tov-strip > div:last-child:nth-child(odd) { grid-column: 1 / -1; border-top: 1px solid var(--db-border); }
			.tov-strip > div:nth-child(even) { border-right: 0; }
			.tov-strip > div:nth-child(-n+2) { border-bottom: 1px solid var(--db-border); }
			.tov-row { grid-template-columns: minmax(0, 7rem) minmax(0, 1fr) auto; }
		}
	</style>
	{{-- schema.org Occupation (App\Custom\Schema::occupation): the title and the City's salary band. --}}
	@php $occupationLd = \App\Custom\Schema::occupation(is_array($profile ?? null) ? ($profile['summary'] ?? null) : null, (string) $id, route('titleSection', ['id' => $id, 'section' => 'overview'])); @endphp
	@if ($occupationLd)
	<script type="application/ld+json">@json($occupationLd)</script>
	@endif
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	@include('sub.titleheader', ['active' => $section])

	{{-- Every figure here comes from ONE owner, the rollups build_title_rollups writes
	     (/get/titles/{id}/profile; docs/TITLE-EXPLORER-PLAN.md step 3, test_title_overview.py),
	     and the rates from the City's titles dataset (App\Custom\TitleRates). Each source is at
	     its newest period, and the payload names it: no view types a figure. The panels follow
	     the design canvas's data audit (2026-10-26): each says what is missing rather than hide. --}}
	@php
		$p = $profile ?? null;
		// ⚠ reqOCE decodes an error body too ({"detail": ...} on a 500): a payload without the
		// profile's own `available` key is a failed call, never "no figures yet".
		if (is_array($p) && !array_key_exists('available', $p))
			$p = false;
		$s = is_array($p) ? ($p['summary'] ?? null) : null;
		// Fields a newer rollup adds read as absent until build_title_rollups has run, never a 500.
		if ($s) { $s += array_fill_keys(['exam_windows_5y', 'promo_windows_5y', 'list_life_days', 'lists_terminated', 'certs_5y', 'cert_names_5y', 'cert_vacancies_5y', 'names_per_vacancy', 'eligibles_per_vacancy', 'ever_examined', 'salaried', 'postings_seen', 'last_posting_closed', 'jobs_seen_since',
			'salaried_mean_pay', 'salaried_outside_band', 'salaried_min_pay', 'salaried_max_pay', 'levels', 'band_min', 'band_max', 'promotes_to', 'promotes_to_examined'], null); }
		$rows = is_array($p) ? ($p['agencies'] ?? []) : [];
		$spec = is_array($p) ? ($p['spec'] ?? null) : null;
		$up = is_array($p) ? ($p['promotes_to'] ?? null) : null;
		$from = is_array($p) ? ($p['promotes_from'] ?? null) : null;
		$lists = is_array($p) ? ($p['lists'] ?? null) : null;
		$cut = fn ($t, $n = 600) => $t && mb_strlen($t) > $n ? rtrim(mb_substr($t, 0, $n)) . '…' : $t;
		$day = fn ($d) => $d ? \App\Custom\DateText::date($d) : null;
		$month = fn ($d) => $d ? \App\Custom\DateText::month($d) : null;
		$n = fn ($v) => $v === null ? '—' : number_format($v);
		$short = fn ($v) => \App\Custom\Money::short($v);
		$usd = fn ($v) => '$' . number_format($v, $v < \App\Custom\TitleRates::YEARLY_MIN ? 2 : 0);
		$plural = fn ($k, $one, $many) => $k == 1 ? $one : $many;
		$tab = fn ($sect) => route('titleSection', ['id' => $id, 'section' => $sect]);
		$shown = 15;
		// The DCAS report and the Civil List are a year apart: a share over 100% (0527A: 379 vs 353) says nothing.
		$share = ($s && $s['people'] && $s['provisionals'] !== null && $s['provisionals'] <= $s['people']) ? round(100 * $s['provisionals'] / $s['people'], 1) : null;
		$today = date('Y-m-d');
		$rates = \App\Custom\TitleRates::of(($cityListed ?? true) ? $titles : []);
		$span = ($rates['low'] !== null) ? $rates['high'] - $rates['low'] : 0;

		// Getting in: the newest five lists on one time axis (title_list), today marked.
		$listRows = is_array($lists) ? array_slice($lists, 0, 5) : [];
		$axis = null;
		if ($listRows) {
			$ts = array_filter(array_merge([strtotime($today)], array_map(fn ($l) => $l['established'] ? strtotime($l['established']) : null, $listRows),
				array_map(fn ($l) => $l['latest_expiry'] ? strtotime($l['latest_expiry']) : null, $listRows)));
			$axis = [min($ts), max($ts)];
		}
		$at = fn ($d) => ($axis && $axis[1] > $axis[0]) ? round((strtotime($d) - $axis[0]) / ($axis[1] - $axis[0]) * 100, 1) : 0;

		// Who does it: the trend (people each calendar year) and the agencies, largest first.
		$series = is_array($peopleByYear ?? null) ? array_values(array_filter($peopleByYear, fn ($r) => isset($r['year'], $r['employees']))) : [];
		$spark = null;
		if (count($series) > 1) {
			$vals = array_map(fn ($r) => (int)$r['employees'], $series);
			$spark = ['points' => \App\Custom\LineChart::points($vals), 'first' => $series[0], 'last' => end($series), 'peak' => max($vals)];
		}
		$byPeople = array_values(array_filter($rows, fn ($r) => $r['people']));
		usort($byPeople, fn ($a, $b) => $b['people'] <=> $a['people']);
		$top = count($byPeople) > 5 ? array_slice($byPeople, 0, 5) : $byPeople;
		$rest = count($byPeople) > 5 ? array_sum(array_column(array_slice($byPeople, 5), 'people')) : 0;
		$barMax = max(array_merge([1, $rest], array_column($top, 'people')));
		$topShare = ($s && $s['people'] && count($byPeople) > 5) ? round(100 * array_sum(array_column($top, 'people')) / $s['people']) : null;

		// Openings now: the agencies with postings open, most first.
		$hiring = array_values(array_filter($rows, fn ($r) => $r['open_postings']));
		usort($hiring, fn ($a, $b) => $b['open_postings'] <=> $a['open_postings']);

		// Where it leads: the spec's own words say "From: None" for an entry title.
		$entry = $spec && preg_match('/^\s*From:\s*None\b/i', (string)($spec['lines_of_promotion'] ?? ''));
	@endphp

	<div class="inner_container">
		<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-5);">
		@if ($p === false)
			<div class="db-alert db-alert-warning"><div class="db-alert-body">This title’s figures across the City could not be loaded just now.</div></div>
		@elseif (!$s)
			<div class="db-alert db-alert-info"><div class="db-alert-body">No figures across the City are available for this title yet.</div></div>
		@else
			<h2 class="visually-hidden">This title across the City</h2>
			<div class="tov-strip" id="title-at-a-glance">
				<div data-db-item="figure:title-{{ $s['title_code'] }}.people">
					<span class="tov-label">People</span>
					<span class="tov-value @if (!$s['people']) is-none @endif">{{ $s['people'] ? $n($s['people']) : 'None' }}</span>
					<span class="tov-sub">Civil List {{ $s['cl_year'] }}@if ($s['people_agencies']) · {{ $s['people_agencies'] }} {{ $plural($s['people_agencies'], 'agency', 'agencies') }}@endif</span>
				</div>
				{{-- Two pay figures, each saying which it is (Civil Service Reform T7, 2026-11-02): the band
				     the City publishes for the title, and the range its people are actually paid. --}}
				<div data-db-item="figure:title-{{ $s['title_code'] }}.pay">
					<span class="tov-label">Pay band</span>
					@if ($rates['low'] !== null)
						<span class="tov-value">{{ $rates['low'] == $rates['high'] ? $short($rates['high']) : $short($rates['low']) . '–' . $short($rates['high']) }}</span>
						<span class="tov-sub">published, {{ count($rates['ranges']) > 1 ? count($rates['ranges']) . ($rates['shape'] == 'fixed' ? ' fixed rates' : ' ranges') . ', a year' : 'a year' }}</span>
					@elseif ($rates['other'])
						<span class="tov-value">{{ $usd($rates['other']['high']) }}</span>
						<span class="tov-sub">an hour or a day (unit unpublished)</span>
					@else
						<span class="tov-value is-none">None</span>
						<span class="tov-sub">no rate published</span>
					@endif
				</div>
				@if ($s['salaried_min_pay'] !== null)
					<div data-db-item="figure:title-{{ $s['title_code'] }}.paid">
						{{-- The period in the label (an agency user, 2026-11-14): actual pay, not the published band. --}}
						<span class="tov-label">Paid in {{ $s['cl_year'] }}</span>
						<span class="tov-value">{{ $s['salaried_min_pay'] == $s['salaried_max_pay'] ? $short((float)$s['salaried_max_pay']) : $short((float)$s['salaried_min_pay']) . '–' . $short((float)$s['salaried_max_pay']) }}</span>
						<span class="tov-sub">a year, people in the title, Civil List {{ $s['cl_year'] }}</span>
					</div>
				@endif
				<div data-db-item="figure:title-{{ $s['title_code'] }}.list">
					<span class="tov-label">Eligible list</span>
					@if ($s['lists'])
						<span class="tov-value">{{ $s['list_latest_expiry'] ? 'Until ' . $month($s['list_latest_expiry']) : $n($s['lists']) . ' ' . $plural($s['lists'], 'list', 'lists') }}</span>
						<span class="tov-sub">{{ $n($s['list_eligibles']) }} names · {{ $n($s['lists']) }} {{ $plural($s['lists'], 'list', 'lists') }}</span>
					@else
						<span class="tov-value is-none">None</span>
						<span class="tov-sub">no active list on record</span>
					@endif
				</div>
				<div data-db-item="figure:title-{{ $s['title_code'] }}.postings">
					<span class="tov-label">Open postings</span>
					<span class="tov-value @if (!$s['open_postings']) is-none @endif">{{ $s['open_postings'] ? $n($s['open_postings']) : 'None' }}</span>
					<span class="tov-sub">NYC Jobs as published {{ $day($s['jobs_as_of']) }}</span>
				</div>
			</div>

			<div class="tov-grid">

				{{-- Getting in (Exams, Candidates). Never examined is the common case (80% of titles):
				     it says so, and never guesses the class. Past windows are only those LINKED to this
				     title: DCAS's schedule names title codes only from 2025. --}}
				<section class="tov-panel" id="getting-in">
					<div class="tov-head"><h2>Getting in</h2><span class="tov-from">from Exams and Candidates</span></div>
					@if (!$s['ever_examined'] && !$s['lists'])
						<p class="tov-lead">Databook has <strong>no exam window, eligible list or certification</strong> on record for this title.</p>
						<p class="tov-detail">It doesn’t say why: DCAS doesn’t publish which titles are filled by exam.</p>
					@else
						<p class="tov-lead">
							@if ($s['lists'])
								{{ $n($s['list_eligibles']) }} people who passed are on {{ $s['lists'] == 1 ? 'its active list' : $n($s['lists']) . ' active lists' }}@if ($s['list_latest_expiry']), in use until {{ $day($s['list_latest_expiry']) }}@endif.
							@else
								No eligible list is active now.
							@endif
							@if ($s['next_exam_close'])
								The next exam takes applications {{ $s['next_exam_open'] && $s['next_exam_open'] > $today ? 'from ' . $day($s['next_exam_open']) . ' ' : '' }}until {{ $day($s['next_exam_close']) }}.
							@else
								No new exam is scheduled.@if ($s['last_exam_close']) The last closed {{ $day($s['last_exam_close']) }}.@endif
							@endif
						</p>
						@if ($listRows)
							<div class="tov-rows" role="img" aria-label="Active lists on a time line, today marked: {{ implode('; ', array_map(fn ($l) => 'exam ' . ($l['exam_no'] ?? '?') . ', ' . ($l['established'] ? 'established ' . $day($l['established']) : 'no date') . ($l['latest_expiry'] ? ', until ' . $day($l['latest_expiry']) : '') . ', ' . number_format($l['names']) . ' names', $listRows)) }}">
								@foreach ($listRows as $l)
									<div class="tov-row">
										<span>Exam {{ $l['exam_no'] ?? '—' }} · {{ $l['open_competitive'] ? 'open' : 'promotional' }}</span>
										<span class="tov-track">@if ($l['established'] && $l['latest_expiry'])<span style="left: {{ $at($l['established']) }}%; width: {{ max(0, $at($l['latest_expiry']) - $at($l['established'])) }}%"></span>@endif<i style="left: {{ $at($today) }}%"></i></span>
										<span class="tov-num">{{ number_format($l['names']) }}</span>
									</div>
								@endforeach
							</div>
							<p class="tov-detail">Each bar runs from a list’s establishment to its expiry; the line is today.@if (count($lists) > 5) {{ count($lists) - 5 }} more {{ $plural(count($lists) - 5, 'list', 'lists') }} on the Candidates tab.@endif</p>
						@endif
						{{-- A div, not a p: the mark's panel holds paragraphs, and a p inside a p ends it. --}}
						<div class="tov-detail">
							@if ($s['ttl_median_days'] !== null)
								{{ $n($s['ttl_median_days']) }} days from applications closing to a list (median over {{ $s['ttl_windows'] }} of {{ $s['ttl_closed_windows'] }} closed {{ $plural($s['ttl_closed_windows'], 'window', 'windows') }})
								<x-db.provenance-mark tier="derived">
									<p class="mb-1">Days from an exam's application close to the earliest eligible list established on that exam number, from DCAS's exam schedule and the City's active and terminated lists. The median is over the closed windows that reached a list.</p>
									<p class="mb-0">Method: <a href="{{ url('/sites/civil-service-reform/time-to-hire') }}">Time to hire</a>.</p>
								</x-db.provenance-mark>.
							@endif
							{{-- One window per (title, opened, closed): a promotion exam given with its
							     open-competitive twin is one window; the promotional ones are flagged. --}}
							@if ($s['exam_windows_5y'])
								{{ $n($s['exam_windows_5y']) . ' exam ' . $plural($s['exam_windows_5y'], 'window', 'windows') . ' linked to this title in 5 years' . ($s['promo_windows_5y'] ? ', of which ' . $n($s['promo_windows_5y']) . ' with a promotion exam (a twin counts once)' : '') }}.
							@endif
							@if ($s['list_life_days'] !== null)
								A list lasts {{ $n($s['list_life_days']) }} days (median over {{ $s['lists_terminated'] }} ended).
							@endif
						</div>
						@if ($s['certs_5y'])
							{{-- Our vacancy: one an agency named when it asked DCAS for names (a certification
							     request), neither a posting while a list was active nor a hire (not published). --}}
							<p class="tov-detail">In 5 years agencies asked for names {{ $n($s['certs_5y']) }} {{ $plural($s['certs_5y'], 'time', 'times') }}: {{ $n($s['cert_names_5y']) }} names for {{ $n($s['cert_vacancies_5y']) }} vacancies ({{ $s['names_per_vacancy'] ?? '—' }} per vacancy).@if ($s['eligibles_per_vacancy'] !== null) {{ $s['eligibles_per_vacancy'] }} people on active lists per vacancy named in certification requests (not postings, not hires).@endif</p>
						@endif
					@endif
					<div class="tov-links"><a href="{{ $tab('exams') }}">Exams →</a><a href="{{ $tab('candidates') }}">Candidates →</a></div>
				</section>

				{{-- Who does it (Employees, Positions). One agency: a sentence. Up to five: all as bars.
				     More: the largest five and the rest together. --}}
				<section class="tov-panel" id="who-does-it">
					<div class="tov-head"><h2>Who does it</h2><span class="tov-from">from Employees and Positions</span></div>
					<p class="tov-lead">
						@if ($s['people'])
							<strong>{{ $n($s['people']) }} {{ $plural($s['people'], 'person', 'people') }}</strong> {{ 'on the ' . $s['cl_year'] . ' Civil List' . (($s['people_agencies'] == 1 && $byPeople) ? ', all at ' . $byPeople[0]['agency'] : ($s['people_agencies'] > 1 ? ', at ' . $n($s['people_agencies']) . ' agencies' : '')) }}.
						@else
							Nobody holds this title on the {{ $s['cl_year'] }} Civil List.
						@endif
						@if ($s['positions'])
							{{ $n($s['positions']) }} full-time {{ $plural($s['positions'], 'position is', 'positions are') }} budgeted ({{ $day($s['ps_publication']) }}).
						@else
							The Position Schedule budgets no position in it.
						@endif
					</p>
					@if ($spark)
						<svg class="tov-spark" viewBox="0 0 480 72" preserveAspectRatio="none" role="img" aria-label="People in the title each calendar year, {{ $spark['first']['year'] }} to {{ $spark['last']['year'] }}: {{ number_format($spark['first']['employees']) }} to {{ number_format($spark['last']['employees']) }}">
							<polyline fill="none" style="stroke: var(--db-accent)" stroke-width="2.5" stroke-linejoin="round" vector-effect="non-scaling-stroke" points="{{ $spark['points'] }}"></polyline>
						</svg>
						<p class="tov-detail">{{ number_format($spark['first']['employees']) }} in {{ $spark['first']['year'] }}, {{ number_format($spark['last']['employees']) }} in {{ $spark['last']['year'] }}@if ($spark['peak'] > $spark['last']['employees'] && $spark['peak'] > $spark['first']['employees']); the most was {{ number_format($spark['peak']) }}@endif.</p>
					@endif
					@if (count($byPeople) > 1)
						<div class="tov-rows">
							@foreach ($top as $r)
								<div class="tov-row"><span>{{ $r['agency'] }}</span><span><span class="tov-bar" style="width: {{ round(100 * $r['people'] / $barMax, 1) }}%"></span></span><span class="tov-num">{{ number_format($r['people']) }}</span></div>
							@endforeach
							@if ($rest)
								<div class="tov-row"><span>{{ count($byPeople) - 5 }} other {{ $plural(count($byPeople) - 5, 'agency', 'agencies') }}</span><span><span class="tov-bar is-other" style="width: {{ round(100 * $rest / $barMax, 1) }}%"></span></span><span class="tov-num">{{ number_format($rest) }}</span></div>
							@endif
						</div>
						@if ($topShare !== null)<p class="tov-detail">The largest five hold {{ $topShare }}%.</p>@endif
					@endif
					<div class="tov-links"><a href="{{ $tab('employees') }}">Employees →</a><a href="{{ $tab('positions') }}">Positions →</a><a href="#who-uses-it">Every agency ↓</a></div>
				</section>

				{{-- Pay (the titles dataset's rates; Positions' budgeted mean). A yearly figure and an
				     hourly or daily one are never on one axis (App\Custom\TitleRates). --}}
				<section class="tov-panel" id="pay">
					<div class="tov-head"><h2>Pay</h2><span class="tov-from">from the City’s titles dataset and Positions</span></div>
					@if ($rates['shape'] == 'none')
						<p class="tov-lead">The City’s titles dataset publishes no salary rate for this code.</p>
					@elseif ($rates['shape'] == 'other')
						<p class="tov-lead">The City lists <strong>{{ $usd($rates['other']['low']) }}@if ($rates['other']['high'] != $rates['other']['low'])–{{ $usd($rates['other']['high']) }}@endif</strong> an hour or a day: its data doesn’t name the unit.</p>
					@else
						<p class="tov-lead">
							@if ($rates['shape'] == 'range')
								The salary rate runs <strong>{{ $usd($rates['low']) }} to {{ $usd($rates['high']) }}</strong> a year.
							@elseif ($rates['shape'] == 'fixed')
								{{ count($rates['ranges']) == 1 ? 'A fixed rate of' : count($rates['ranges']) . ' fixed rates,' }} <strong>{{ count($rates['ranges']) == 1 ? $usd($rates['low']) : $usd($rates['low']) . ' to ' . $usd($rates['high']) }}</strong> a year.
							@else
								The City lists <strong>{{ count($rates['ranges']) }} ranges</strong>, {{ $usd($rates['low']) }} to {{ $usd($rates['high']) }} a year.
							@endif
							@if ($rates['other']) Also {{ $usd($rates['other']['low']) }}@if ($rates['other']['high'] != $rates['other']['low'])–{{ $usd($rates['other']['high']) }}@endif an hour or a day (unit unpublished).@endif
						</p>
						@php $mean = $s['positions_mean'] !== null ? (float)$s['positions_mean'] : null; @endphp
						<div class="tov-rows">
							@foreach ($rates['ranges'] as $r)
								<div class="tov-row">
									<span>{{ $r['levels'] ? 'Level ' . implode(', ', $r['levels']) : '' }}{{ $r['levels'] && $r['hours'] ? ' · ' : '' }}{{ $r['hours'] ? \App\Custom\TitleRates::hoursText($r['hours']) . ' h' : '' }}</span>
									<span class="tov-track"><span style="left: {{ $r['left'] }}%; width: {{ $r['width'] }}%"></span>@if ($mean !== null && $span > 0 && $mean >= $rates['low'] && $mean <= $rates['high'])<i style="left: {{ round(($mean - $rates['low']) / $span * 100, 1) }}%"></i>@endif</span>
									<span class="tov-num">{{ $r['min'] == $r['max'] ? $usd($r['max']) : $usd($r['min']) . '–' . $usd($r['max']) }}</span>
								</div>
							@endforeach
						</div>
						@if ($rates['unpublished'])<p class="tov-detail">{{ $rates['unpublished'] }} {{ $plural($rates['unpublished'], 'line publishes', 'lines publish') }} no rate.</p>@endif
					@endif
					<p class="tov-detail">
						@if ($s['positions_mean'] !== null)
							Budgeted positions average {{ $usd((float)$s['positions_mean']) }} across {{ $n($s['positions_agencies']) }} {{ $plural($s['positions_agencies'], 'agency', 'agencies') }} {{ '(budgeted, not pay received)' . (($rates['low'] !== null && $span > 0 && $s['positions_mean'] >= $rates['low'] && $s['positions_mean'] <= $rates['high']) ? ': the line on the bars' : '') }}.
						@else
							No position is budgeted, so there is no budgeted mean.
						@endif
						{{-- The Civil List's salaried mean, BESIDE the budgeted one (owner D21, 2026-10-23). --}}
						{{-- Only rates within the published band count toward it (agency user's answer, 2026-10-31). --}}
						@if ($s['salaried_mean_pay'] !== null)
							@php $outside = (int) ($s['salaried_outside_band'] ?? 0); @endphp
							Salaried staff on the {{ $s['cl_year'] }} Civil List average {{ $usd((float)$s['salaried_mean_pay']) }} a year at their listed rate (everyone on a yearly rate within the published band, part-time included; not budgeted){{ $outside > 0 ? '; ' . $n($outside) . ' ' . $plural($outside, 'rate', 'rates') . ' outside the band ' . $plural($outside, 'is', 'are') . ' left out of the average' : '' }}.
							@if ($s['salaried_min_pay'] !== null && $s['salaried_min_pay'] != $s['salaried_max_pay'])
								They are paid from {{ $usd((float)$s['salaried_min_pay']) }} to {{ $usd((float)$s['salaried_max_pay']) }}, every yearly rate counted.
							@endif
						@elseif ((int) ($s['salaried_outside_band'] ?? 0) > 0)
							{{-- Every rate is outside the band (129 titles on 2026-11-02, mostly a band the City has not updated): said, never a silent gap. --}}
							@php $paidClause = $s['salaried_min_pay'] !== null ? ', paid from ' . $usd((float)$s['salaried_min_pay']) . ' to ' . $usd((float)$s['salaried_max_pay']) : ''; @endphp
							No salaried rate on the {{ $s['cl_year'] }} Civil List is within the published band, so there is no average:
							all {{ $n((int) $s['salaried_outside_band']) }} {{ $plural((int) $s['salaried_outside_band'], 'is', 'are') }} outside it{{ $paidClause }}.
						@endif
						@if ($s['people'] && $s['salaried'] !== null && $s['salaried'] < $s['people'])
							@if ($s['salaried'] == 0)
								All {{ $n($s['people']) }} {{ $plural($s['people'], 'person is', 'people are') }} on an hourly or daily rate.
							@else
								{{ $n($s['salaried']) }} of the {{ $n($s['people']) }} people are on a yearly rate; {{ $n($s['people'] - $s['salaried']) }} on an hourly or daily one.
							@endif
						@endif
					</p>
					<div class="tov-links"><a href="{{ $tab('positions') }}">Positions →</a><a href="{{ $tab('employees') }}">Salaries on the Civil List →</a></div>
				</section>

				{{-- Room to grow: the agency users' three tests of promotion potential, in their order
				     (2026-10-23): a pay band wide enough for raises, a title with levels, and promotion
				     paths reachable by exam. Each says its source; none is judged "wide" or "often"
				     until the agency users say where those lines are. --}}
				<section class="tov-panel" id="room-to-grow">
					<div class="tov-head"><h2>Room to grow</h2><span class="tov-from">from the City’s titles dataset, the Specification and Exams</span></div>
					<ol class="tov-grow">
						<li><span class="tov-label">Pay band</span>
							@if ($s['band_min'] !== null && $s['band_max'] !== null && $s['band_max'] > $s['band_min'])
								<strong>{{ $usd((float)$s['band_min']) }} to {{ $usd((float)$s['band_max']) }}</strong> a year{{ $s['levels'] > 1 ? ' across its levels' : '' }}.
							@elseif ($s['band_min'] !== null)
								One yearly rate, <strong>{{ $usd((float)$s['band_min']) }}</strong>: no band to rise through.
							@else
								The City’s titles dataset publishes no yearly rate for it.
							@endif
							<span class="tov-detail d-block">The lowest and highest yearly rate in the City’s titles dataset.</span></li>
						<li><span class="tov-label">Levels</span>
							@if ($s['levels'] && $s['levels'] > 1)
								<strong>{{ $n($s['levels']) }} assignment levels</strong>.
							@elseif ($s['levels'])
								One level.
							@else
								No level listed.
							@endif
							<span class="tov-detail d-block">Assignment levels in the City’s titles dataset.</span></li>
						<li><span class="tov-label">Promotion by exam</span>
							@if ($s['promotes_to'])
								Promotes to <strong>{{ $n($s['promotes_to']) }} {{ $plural($s['promotes_to'], 'title', 'titles') }}</strong>; {{ $s['promotes_to_examined'] ? $n($s['promotes_to_examined']) . ' of them had a promotion exam in the last five years' : 'none of them had a promotion exam in the last five years' }}.
							@elseif ($spec && preg_match('/\(\s*[0-9A-Z]{5}\s*\)/', (string) ($spec['lines_of_promotion'] ?? '')))
								{{-- The spec names titles by code, but not in a form read with certainty: say so,
								     never "none" beside Where it leads' list of them (owner, 2026-11-17: Firefighter). --}}
								Not read with certainty: its specification names titles, shown under Where it leads.
							@elseif ($spec)
								No line of promotion read from its specification.
							@else
								No specification on record, so no line of promotion.
							@endif
							<span class="tov-detail d-block">Promotions Databook reads from the specification, only where unambiguous <x-db.provenance-mark tier="derived"><p class="mb-0">Read by Databook from the specification’s lines of promotion, and only where the reading is unambiguous (see Where it leads). Exam windows from DCAS’s schedule, a promotion exam given with its open-competitive twin counted once.</p></x-db.provenance-mark>; exams from DCAS’s schedule.</span></li>
					</ol>
					<div class="tov-links">@if ($s['promotes_to'])<a href="#where-it-leads">Where it leads ↓</a>@endif<a href="{{ $tab('exams') }}">Exams →</a></div>
				</section>

				{{-- Openings now (Job Opportunities, Provisionals). With nothing open, the last posting
				     Databook saw (job_posting_seen keeps them from jobs_seen_since). --}}
				<section class="tov-panel" id="openings-now">
					<div class="tov-head"><h2>Openings now</h2><span class="tov-from">from Job Opportunities and Provisionals</span></div>
					@if ($s['open_postings'])
						<p class="tov-lead"><strong>{{ $n($s['open_postings']) }} {{ $plural($s['open_postings'], 'posting', 'postings') }}</strong> {{ 'open on NYC Jobs as published ' . $day($s['jobs_as_of']) . ($hiring ? ': ' . implode(', ', array_map(fn ($r) => $r['agency'] . ' ' . number_format($r['open_postings']), array_slice($hiring, 0, 3))) . (count($hiring) > 3 ? ' and ' . (count($hiring) - 3) . ' more ' . $plural(count($hiring) - 3, 'agency', 'agencies') : '') : '') }}.</p>
					@else
						<p class="tov-lead">No posting is open on NYC Jobs as published {{ $day($s['jobs_as_of']) }}.
							@if ($s['last_posting_closed'])
								The last of the {{ $n($s['postings_seen']) }} Databook has seen since {{ $day($s['jobs_seen_since']) }} closed {{ $day($s['last_posting_closed']) }}.
							@elseif ($s['jobs_seen_since'])
								@if ($s['postings_seen']) Databook has seen {{ $n($s['postings_seen']) }} since {{ $day($s['jobs_seen_since']) }}. @else Databook has seen none since {{ $day($s['jobs_seen_since']) }}. @endif
							@endif
						</p>
					@endif
					<p class="tov-detail">
						@if ($s['provisionals'])
							{{ $n($s['provisionals']) }} {{ $plural($s['provisionals'], 'person serves', 'people serve') }} provisionally, appointed without its exam {{ '(DCAS report ' . $day($s['prov_date']) . ($share !== null ? ', ' . $share . '% of the Civil List count' : '') . ')' }}.
						@else
							No one serves provisionally (DCAS report {{ $day($s['prov_date']) }}).
						@endif
					</p>
					<div class="tov-links"><a href="{{ $tab('jobs') }}">Job Opportunities →</a><a href="{{ $tab('provisionals') }}">Provisionals →</a></div>
				</section>

				{{-- Where it leads: the ladder Databook reads from the spec's Lines of Promotion,
				     shown only where the reading is unambiguous (marked); the spec's own words
				     beside it; with no spec, the panel is left out. --}}
				@if ($spec)
				<section class="tov-panel" id="where-it-leads">
					<div class="tov-head"><h2>Where it leads</h2><span class="tov-from">from the Specification</span></div>
					@if ($up || $from)
						<h3 class="tov-label mb-0">Lines of promotion <x-db.provenance-mark tier="derived"><p class="mb-0">Read by Databook from the specification’s “Lines of Promotion”, and shown only where the reading is unambiguous: the text the City released interleaves the spec’s two columns, so a line with several titles on one side is left out rather than guessed. The specification itself is the authority.</p></x-db.provenance-mark></h3>
						<div class="tov-ladder">
							@if ($from)
								@foreach ($from as $e)<a class="tov-step" href="{{ route('titleSection', ['id' => $e['title_code'], 'section' => 'overview']) }}"><span class="tov-from">Promotes from</span><strong>{{ $e['title'] }}</strong>@if ($e['people'])<span>{{ $n($e['people']) }} people</span>@endif</a>@endforeach
							@else
								<div class="tov-step is-none"><span>Promotes from</span><span>{{ $entry ? 'None: an entry title' : 'None read' }}</span></div>
							@endif
							<i class="bi bi-arrow-right tov-arrow" aria-hidden="true"></i>
							<div class="tov-step is-this"><span>This title</span><strong>{{ $titles[0]['Title Description'] }}</strong>@if ($s['people'])<span>{{ $n($s['people']) }} people</span>@endif</div>
							@if ($up)
								<i class="bi bi-arrow-right tov-arrow" aria-hidden="true"></i>
								@foreach ($up as $e)<a class="tov-step" href="{{ route('titleSection', ['id' => $e['title_code'], 'section' => 'overview']) }}"><span class="tov-from">Promotes to</span><strong>{{ $e['title'] }}</strong><span>{{ $e['people'] ? $n($e['people']) . ' people' : '' }}{{ $e['people'] && $e['positions_mean'] ? ' · ' : '' }}{{ $e['positions_mean'] ? $usd((float)$e['positions_mean']) . ' budgeted mean' : '' }}@if ($e['open_postings']) · {{ $n($e['open_postings']) }} open {{ $plural($e['open_postings'], 'posting', 'postings') }}@endif</span></a>@endforeach
							@endif
						</div>
					@elseif ($spec['lines_of_promotion'])
						<p class="tov-detail">Databook couldn’t read these lines of promotion unambiguously, so they are shown as the specification states them.</p>
					@else
						<p class="tov-lead">The specification states no lines of promotion.</p>
					@endif
					@if ($spec['lines_of_promotion'])
						<blockquote class="tov-quote"><span class="tov-from">As the specification states it:</span> <br>{{ $cut($spec['lines_of_promotion'], 300) }}</blockquote>
					@endif
					<div class="tov-links">@if ($up)<a href="{{ route('jobsFromTitle', ['code' => $id]) }}">Openings and exams on this path →</a>@endif<a href="{{ $tab('description') }}">The specification →</a></div>
				</section>
				@endif

				{{-- The work: the spec's own words and a card to the document (the Specification tab).
				     Most titles have no specification on record (1,950 of 2,645): it says so. --}}
				<section class="tov-panel" id="title-spec">
					<div class="tov-head"><h2>The work</h2><span class="tov-from">From the title specification</span></div>
					@if ($spec)
						@if ($spec['duties'])<p class="tov-lead">{{ $cut($spec['duties'], 320) }}</p>@endif
						@if ($spec['qualifications'])<p class="tov-detail"><strong>To qualify:</strong> {{ $cut($spec['qualifications'], 280) }}</p>@endif
						<a class="tov-doc" href="{{ route('titleSection', ['id' => $id, 'section' => 'description']) }}">
							<i class="bi bi-file-earmark-text" aria-hidden="true"></i>
							<span><strong>DCAS’s title specification</strong><br><span class="tov-from">{{ $spec['effective_date'] ? 'effective ' . $day($spec['effective_date']) : 'date not stated' }}@if ($spec['pages']) · {{ $spec['pages'] }} {{ $plural((int)$spec['pages'], 'page', 'pages') }}@endif @if ($spec['managerial']) · Managerial Service @endif · read the full specification</span></span>
						</a>
					@else
						<p class="tov-lead" id="no-spec">{{ \App\Custom\TitleTabCounts::NO_SPEC }} Its duties and qualifications aren’t on record here.</p>
						<a class="tov-doc is-empty" href="{{ $tab('description') }}" title="{{ \App\Custom\TitleTabCounts::NO_SPEC }}"><i class="bi bi-file-earmark" aria-hidden="true"></i><span>Look it up in the title viewer<br><span class="tov-from">the Specification tab</span></span></a>
					@endif
				</section>

			</div>

			<section class="mb-4" id="who-uses-it">
				<h2 class="h4 mb-1">Who uses it</h2>
				<p class="title-ov-note mb-2">Each agency’s people on the {{ $s['cl_year'] }} Civil List, its budgeted positions in the
					{{ $day($s['ps_publication']) }} Position Schedule with their budgeted mean pay (full-time positions; budgeted, not pay received), provisionals on {{ $day($s['prov_date']) }} and postings open on NYC Jobs as published {{ $day($s['jobs_as_of']) }}.
					An agency is one organisation, however each dataset spells it.
					<a href="{{ route('titlesCompare', ['codes' => $s['title_code']]) }}">Compare with other titles</a></p>
				@if (!$rows)
					<p class="mb-0">No agency has people, positions, provisionals or postings in this title.</p>
				@else
				<div class="table-responsive">
					<table class="table db-table title-ov-table">
						<thead><tr><th>Agency</th><th class="num">People</th><th class="num">Budgeted positions</th><th class="num">Budgeted mean pay</th><th class="num">Provisional</th><th class="num">Open postings</th></tr></thead>
						<tbody>
						@foreach ($rows as $i => $r)
							<tr @if ($i >= $shown) class="title-ov-more d-none" @endif>
								<td>@if ($r['org_id'])<a href="/o/{{ $r['org_id'] }}-{{ Str::slug($r['agency'] ?? '', '-') }}/workforce">{{ $r['agency'] }}</a>@else{{ $r['agency'] }}@endif</td>
								<td class="num">{{ $n($r['people']) }}</td>
								<td class="num">{{ $n($r['positions']) }}</td>
								<td class="num">{{ $r['positions_mean'] !== null ? '$' . number_format((float) $r['positions_mean']) : '—' }}</td>
								<td class="num">{{ $n($r['provisionals']) }}</td>
								<td class="num">{{ $n($r['open_postings']) }}</td>
							</tr>
						@endforeach
						</tbody>
					</table>
				</div>
				@if (count($rows) > $shown)
					<button type="button" class="db-btn db-btn-outline db-btn-sm" id="title-ov-all"
						onclick="document.querySelectorAll('.title-ov-more').forEach(function (e) { e.classList.remove('d-none') }); this.remove();">Show all {{ count($rows) }} agencies</button>
				@endif
				@endif
			</section>
		@endif
		</div>
	</div>
@endsection
