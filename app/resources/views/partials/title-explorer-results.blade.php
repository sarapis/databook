{{-- Titles filtered by how the City uses them: the results of /get/titles/analysis
     (modules/titleanalysis, the ONE query; test_title_analysis.py), shared by /titles
     and the Civil Service Reform site's Low-paying titles Page. Passed in: $result
     (payload | false), $filters, $routeName (where sort and page links point), $csvUrl,
     $limit. Every figure is the payload's; the view computes none. --}}
@php
	$tot = is_array($result) ? ($result['totals'] ?? null) : null;
	$rows = is_array($result) ? ($result['rows'] ?? []) : [];
	$tops = is_array($result) ? ($result['agencies'] ?? []) : [];
	$n = fn ($v) => $v === null ? '—' : number_format($v);
	$usd = fn ($v) => $v === null ? '—' : '$' . number_format((float) $v);
	// The titles dataset's annual band: its lowest and highest rate, as published (no width typed here).
	$band = fn ($r) => ($r['band_min'] ?? null) === null ? '—'
		: ($r['band_min'] == $r['band_max'] ? $usd($r['band_max']) : $usd($r['band_min']) . '–' . $usd($r['band_max']));
	$day = fn ($d) => $d ? \App\Custom\DateText::date($d) : null;
	$back = \App\Custom\ProjectReturn::query();   // ?from= survives sort and paging
	$link = fn (array $over) => route($routeName, array_merge($filters, $back, $over));
	$sortLink = function ($key) use ($filters, $link) {
		$dir = (($filters['sort'] ?? 'people') === $key && ($filters['dir'] ?? 'desc') !== 'asc') ? 'asc' : 'desc';
		return $link(['sort' => $key, 'dir' => $dir, 'offset' => 0]);
	};
	$offset = (int) ($filters['offset'] ?? 0);
	// A count links to the title's tab that lists what it counts (an agency user, 2026-11-14);
	// "—" and 0 stay plain text: there is nothing there to open.
	$tab = fn ($r, $section, $v) => $v ? '<a href="' . e(route('titleSection', ['id' => $r['title_code'], 'section' => $section])) . '">' . e(number_format($v)) . '</a>' : e($n($v));
	// What size counts (modules/titleanalysis.STAFF): the payload's `people` totals follow it.
	$all = ($filters['staff'] ?? 'salaried') === 'all';
	$sizeKey = $all ? 'people' : 'salaried';
	$who = $all ? 'people' : 'salaried staff';
	// [sort key, label, numeric, folds]. A folding column hides when the table does not
	// fit its box (beside the signed-in site shell's rail and a project's Tools, 846px at
	// 1400px wide, against ~1,105px for all fifteen): its value moves into the row's
	// expandable detail (db-tables.js foldColumns). The six that never fold are the
	// owner's choice, 2026-10-23.
	$cols = [
		// Mean salary sits beside the count it is the mean of (an agency user, 2026-11-14).
		['code', 'Code', false, false], ['title', 'Title', false, false], ['people', $all ? 'People' : 'Salaried staff', true, false],
		['salary', 'Mean salary (Civil List, salaried)', true, true], [null, 'Share', true, true],
		['agencies', 'Agencies', true, true], ['positions', 'Budgeted positions', true, false], ['pay', 'Budgeted mean pay', true, false],
		['band', 'Pay band', true, true], ['levels', 'Levels', true, true],
		['provisionals', 'Provisional', true, true], ['open_postings', 'Open postings', true, false], ['lists', 'Active lists', true, true],
		['time_to_list', 'Days to a list', true, true], ['exams_5y', 'Exam windows, 5 yrs', true, true],
		['promo_5y', 'Of which promotion', true, true], ['placed_5y', 'Names placed on lists, 5 yrs', true, true],
		['list_life', 'List life (days)', true, true], ['names_per_vacancy', 'Names certified per vacancy', true, true],
		['passed_per_vacancy', 'Passed per vacancy', true, true],
	];
@endphp

@if ($result === false)
	<div class="db-alert db-alert-warning"><div class="db-alert-body">The titles could not be loaded just now.</div></div>
@elseif (is_array($result) && is_string($result['detail'] ?? null))
	<div class="db-alert db-alert-warning"><div class="db-alert-body">That filter is not accepted: {{ $result['detail'] }}.</div></div>
@elseif (!$tot)
	<div class="db-alert db-alert-info"><div class="db-alert-body">No title figures are available yet.</div></div>
@else
	<p class="mb-2" id="te-summary">
		<strong>{{ $n($tot['titles']) }} {{ $tot['titles'] == 1 ? 'title' : 'titles' }}</strong>,
		held by <strong>{{ $n($tot['people']) }}</strong> {{ $who }} on the {{ $tot['cl_year'] }} Civil List
		@if ($tot['share_of_people_pct'] !== null)({{ $tot['share_of_people_pct'] }}% of {{ $all ? 'everyone' : 'all salaried staff' }} on it)@endif,
		with {{ $n($tot['positions']) }} budgeted positions in the {{ $day($tot['ps_publication']) }} Position Schedule.
		@if (($filters['min_pay'] ?? null) || ($filters['max_pay'] ?? null))
			Pay filters leave out titles with no budgeted positions.
		@endif
	</p>
	@if ($tops)
		<p class="small db-muted mb-3" id="te-agencies">Most of these {{ $who }} work at:
			@foreach ($tops as $a)
				@if ($a['org_id'])<a href="/o/{{ $a['org_id'] }}-{{ Str::slug($a['agency'] ?? '', '-') }}/workforce">{{ $a['agency'] }}</a>@else{{ $a['agency'] }}@endif
				({{ $n($a['people']) }})@if (!$loop->last),@endif
			@endforeach
		</p>
	@endif

	<form method="get" action="{{ route('titlesCompare') }}" id="te-compare-form">
	@foreach ($back as $k => $v)<input type="hidden" name="{{ $k }}" value="{{ $v }}">@endforeach
	<div class="d-flex flex-wrap gap-2 align-items-center mb-2">
		<button type="submit" class="db-btn db-btn-outline db-btn-sm">Compare selected</button>
		<span class="small db-muted">Tick two to four titles.</span>
		<a class="db-btn db-btn-ghost db-btn-sm" href="{{ $csvUrl }}"><i class="bi bi-download"></i> Download CSV</a>
	</div>
	<div class="table-responsive">
		<table class="table db-table db-table-condensed" id="te-table" data-db-fold>
			<thead><tr><th scope="col"><span class="visually-hidden">Compare</span></th>
				@foreach ($cols as [$key, $label, $num, $fold])
					<th scope="col" class="{{ $num ? 'text-end' : '' }}{{ $fold ? ' db-fold' : '' }}">
						@if ($key)<a href="{{ $sortLink($key) }}">{{ $label }}</a>@else{{ $label }}@endif
						@if ($key && ($filters['sort'] ?? 'people') === $key)<i class="bi bi-caret-{{ ($filters['dir'] ?? 'desc') === 'asc' ? 'up' : 'down' }}-fill"></i>@endif
					</th>
				@endforeach
			</tr></thead>
			<tbody>
			@forelse ($rows as $r)
				<tr data-db-item="title:{{ $r['title_code'] }}" data-db-item-label="Row {{ $r['title_code'] }} · {{ $r['title'] ?: 'Unnamed in City data' }} in the titles explorer">
					<td><input type="checkbox" name="codes[]" value="{{ $r['title_code'] }}" aria-label="Compare {{ $r['title'] }}"></td>
					<td class="cs-code">{{ $r['title_code'] }}</td>
					<td>@if ($r['title'])<a href="{{ route('titleSection', ['id' => $r['title_code'], 'section' => 'overview']) }}">{{ $r['title'] }}</a>
						@else<a href="{{ route('titleSection', ['id' => $r['title_code'], 'section' => 'overview']) }}">Unnamed in City data</a>@if ($r['held_at'] ?? null)<span class="small db-muted"> · held at {{ $r['held_at'] }}</span>@endif
						@endif
						@if (!$r['in_titles_dataset'])<span class="small db-muted"> · not in the City’s titles list</span>@endif</td>
					<td class="text-end">{!! $tab($r, 'employees', $r[$sizeKey] ?? null) !!}</td>
					<td class="text-end db-fold" data-order="{{ $r['salaried_mean_pay'] ?? '' }}">{{ $usd($r['salaried_mean_pay'] ?? null) }}</td>
					<td class="text-end db-fold">{{ $r['share_of_people_pct'] !== null ? $r['share_of_people_pct'] . '%' : '—' }}</td>
					<td class="text-end db-fold">{{ $n($r['agencies']) }}</td>
					<td class="text-end">{!! $tab($r, 'positions', $r['positions']) !!}</td>
					<td class="text-end">{{ $usd($r['positions_mean']) }}</td>
					<td class="text-end db-fold">{{ $band($r) }}</td>
					{{-- One level is no levels to rise through: shown as "—" (an agency user, 2026-11-14). --}}
					<td class="text-end db-fold">{{ ($r['levels'] ?? null) > 1 ? $n($r['levels']) : '—' }}</td>
					<td class="text-end db-fold">{!! $tab($r, 'provisionals', $r['provisionals']) !!}</td>
					<td class="text-end">{!! $tab($r, 'jobs', $r['open_postings']) !!}</td>
					<td class="text-end db-fold">{!! $tab($r, 'candidates', $r['lists']) !!}</td>
					<td class="text-end db-fold">{{ $n($r['ttl_median_days']) }}</td>
					<td class="text-end db-fold">{!! $tab($r, 'exams', $r['exam_windows_5y'] ?? null) !!}</td>
					<td class="text-end db-fold">{{ $n($r['promo_windows_5y'] ?? null) }}</td>
					<td class="text-end db-fold">{!! $tab($r, 'candidates', $r['list_names_5y'] ?? null) !!}</td>
					<td class="text-end db-fold">{{ $n($r['list_life_days'] ?? null) }}</td>
					<td class="text-end db-fold">{{ $r['names_per_vacancy'] ?? '—' }}</td>
					<td class="text-end db-fold">{{ $r['eligibles_per_vacancy'] ?? '—' }}</td>
				</tr>
			@empty
				<tr><td colspan="21">No titles match these filters.</td></tr>
			@endforelse
			</tbody>
		</table>
	</div>
	</form>
	<div class="d-flex gap-2 align-items-center mt-2">
		@if ($offset > 0)<a class="db-btn db-btn-outline db-btn-sm" href="{{ $link(['offset' => max(0, $offset - $limit)]) }}">Previous</a>@endif
		<span class="small db-muted">{{ $n(min($tot['titles'], $offset + 1)) }}–{{ $n(min($tot['titles'], $offset + count($rows))) }} of {{ $n($tot['titles']) }}</span>
		@if ($offset + count($rows) < $tot['titles'])<a class="db-btn db-btn-outline db-btn-sm" href="{{ $link(['offset' => $offset + $limit]) }}">Next</a>@endif
	</div>
	<p class="small db-muted mt-3 mb-0">@if ($all)People: everyone on the {{ $tot['cl_year'] }} Civil List who held the title during the year, part-time, hourly and per-session staff included.
		@else Salaried staff: people on the {{ $tot['cl_year'] }} Civil List paid an annual rate; hourly, daily and per-session staff are left out (choose “Everyone” to count them). The Civil List does not say who is full-time.
		@endif
		The Civil List names everyone who held the title at any time during {{ $tot['cl_year'] }}, so people who left during the year and the people hired to replace them are both counted: a title’s count can be well above its budgeted positions, which are a count of positions on one date.
		@php $shareBase = ($filters['listed'] ?? '1') !== '0' ? ' in titles on the City’s titles list' : ''; @endphp
		Share: the titles’ {{ $who }} over all {{ $who }} on the same Civil List{{ $shareBase }}.
		@if (($filters['listed'] ?? '1') !== '0')Only titles in the City’s titles list are shown: untick it to add the Transit Authority’s, CUNY’s and the Department of Education’s own codes.@endif
		Unnamed in City data: a code no City dataset names (most are the Transit Authority’s and CUNY’s own titles), shown with the organisation that holds it most.
		Budgeted positions and budgeted mean pay: full-time positions in the {{ $day($tot['ps_publication']) }} Position Schedule, weighted by positions across agencies; budgeted pay, not pay received.
		Mean salary: the mean annual rate of the title’s salaried staff on the {{ $tot['cl_year'] }} Civil List, everyone who held it that year on a yearly rate within its published pay band (part-time annual staff included; rates outside the band are left out); pay at the Civil List’s rate, beside the budgeted figure, not instead of it.
		Pay band: the lowest and highest yearly rate the City’s titles dataset publishes for the title, across its levels (sorted by its width). Levels: its assignment levels in that dataset; “—” for a title with one level or none.
		Provisionals: DCAS’s report of {{ $day($tot['prov_date']) }}. Open postings: NYC Jobs as published {{ $day($tot['jobs_as_of']) }}.
		Exam windows: application periods that closed in the last five years or are open now, where DCAS’s schedule or the list names the title; a promotion exam given with its open-competitive twin (same title, same dates) is one window, and an exam postponed or canceled is none.
		Of which promotion: those windows that had a promotion exam, alone or beside its twin.
		Names placed on lists: the names on every list for the title established in the last five years, still active or since ended; names, not people (one person on an open-competitive and a promotion list is two), and an active list holds the names on it now.
		List life: the median days from a list’s establishment to its termination. Names certified per vacancy: names DCAS sent agencies from the title’s lists in five years, over the vacancies they asked to fill (not hires: appointments are not published).
		Passed per vacancy: the people on the title’s active lists (they passed its exam) over those same vacancies. A vacancy here is one an agency named when it asked DCAS for names (a certification request): it is neither a job posting while a list was active nor a hire, because hires are not published.
		Days to a list: the median from application close to an established list <x-db.provenance-mark tier="derived"><p class="mb-0">Days from an exam's application close to the earliest eligible list established on that exam number. Method: <a href="{{ url('/sites/civil-service-reform/time-to-hire') }}">Time to hire</a>.</p></x-db.provenance-mark>.</p>
@endif
