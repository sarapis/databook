@extends('layout')

@section('head')
	<meta name="robots" content="noindex" />
	<style>
		/* Titles side by side. db-* design system; only page glue here. */
		/* A fixed label column that wraps: unwrapped, its longest note took half the table and
		   squeezed the titles (owner, 2026-11-17). */
		.tc-table th[scope=row] { font-weight: var(--db-weight-medium); color: var(--db-text-muted); width: 16rem; min-width: 12rem; }
		.tc-table td { font-variant-numeric: tabular-nums; vertical-align: top; }
		.tc-note { font-size: var(--db-text-sm); color: var(--db-text-muted); }
		.tc-flag { color: var(--db-warning-fg); font-size: var(--db-text-sm); }
	</style>
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	{{-- Every figure is the Overview's, from the rollups (/get/titles/{id}/profile,
	     build_title_rollups); bands and union from the City's titles dataset. No view
	     types a figure (test_title_overview.py). --}}
	@php
		$n = fn ($v) => $v === null ? '—' : number_format($v);
		$day = fn ($d) => $d ? \App\Custom\DateText::date($d) : null;
		// Fields a newer rollup adds read as absent until build_title_rollups has run, never a 500.
		$sum = function ($c) use ($titles) {
			$s = is_array($titles[$c]['profile'] ?? null) ? ($titles[$c]['profile']['summary'] ?? null) : null;
			return $s ? $s + array_fill_keys(['exam_windows_5y', 'promo_windows_5y', 'list_life_days', 'lists_terminated', 'certs_5y', 'cert_names_5y', 'cert_vacancies_5y', 'names_per_vacancy', 'eligibles_per_vacancy'], null) : null;
		};
		$spec = fn ($c) => is_array($titles[$c]['profile'] ?? null) ? ($titles[$c]['profile']['spec'] ?? null) : null;
		$ups = fn ($c) => is_array($titles[$c]['profile'] ?? null) ? ($titles[$c]['profile']['promotes_to'] ?? []) : [];
		$cut = fn ($t, $n = 320) => $t && mb_strlen($t) > $n ? rtrim(mb_substr($t, 0, $n)) . '…' : $t;
		$back = \App\Custom\ProjectReturn::query();   // ?from= survives adding and removing titles
		$href = fn ($keep) => route('titlesCompare', ['codes' => implode(',', $keep)] + $back);
		$first = null;
		foreach ($codes as $c) { if ($sum($c)) { $first = $sum($c); break; } }
		$unions = array_values(array_unique(array_filter(array_map(fn ($c) => ($titles[$c]['bands'][0]['Union Description'] ?? null), $codes))));
		// Agencies that use more than one of these titles: people per title.
		$byAgency = [];
		foreach ($codes as $c) {
			foreach ((is_array($titles[$c]['profile'] ?? null) ? ($titles[$c]['profile']['agencies'] ?? []) : []) as $r) {
				$k = $r['org_id'] ? 'org:' . $r['org_id'] : 'name:' . $r['agency'];
				$byAgency[$k]['agency'] = $r['agency'];
				$byAgency[$k]['org_id'] = $r['org_id'];
				$byAgency[$k]['by'][$c] = $r;
			}
		}
		$shared = array_filter($byAgency, fn ($a) => count($a['by']) > 1);
		uasort($shared, fn ($a, $b) => array_sum(array_map(fn ($r) => $r['people'] ?? 0, $b['by'])) <=> array_sum(array_map(fn ($r) => $r['people'] ?? 0, $a['by'])));
	@endphp

	<div class="inner_container">
		<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-5);">
			<h1 class="h3 mb-2">Compare civil service titles</h1>
			<form method="get" action="{{ route('titlesCompare') }}" class="d-flex flex-wrap gap-2 align-items-center mb-3">
				@foreach ($back as $k => $v)<input type="hidden" name="{{ $k }}" value="{{ $v }}">@endforeach
				@if ($codes)<input type="hidden" name="codes" value="{{ implode(',', $codes) }}" id="tc-codes">@endif
				<label for="tc-add" class="tc-note mb-0">{{ $codes ? 'Add a title code' : 'Title codes, separated by commas' }}</label>
				<input type="text" id="tc-add" class="form-control form-control-sm" style="max-width: 14rem" maxlength="40"
					placeholder="e.g. 10251" @if (count($codes) >= 4) disabled @endif
					oninput="var h=document.getElementById('tc-codes'); if(h){ h.value={{ json_encode(implode(',', $codes)) }} + (this.value ? ',' + this.value : '') } else { this.name='codes' }">
				<button type="submit" class="db-btn db-btn-primary db-btn-sm" @if (count($codes) >= 4) disabled @endif>Compare</button>
				<span class="tc-note">Up to four. Find titles on <a href="{{ route('titles', $back) }}">Titles</a>.</span>
			</form>

			@if (!$codes)
				<p>Pick two to four titles to see them side by side: who uses each, how many people and positions, provisionals, lists, exams and openings.</p>
			@else
			<div class="table-responsive mb-2">
				<table class="table db-table tc-table">
					<thead><tr><th scope="col"></th>
						@foreach ($codes as $c)
							@php $s = $sum($c); $b = $titles[$c]['bands']; @endphp
							<th scope="col">
								@if ($b)<a href="{{ route('titleSection', ['id' => $c, 'section' => 'overview']) }}">{{ $b[0]['Title Description'] }}</a>@else{{ $s['title'] ?? $c }}@endif
								<div class="tc-note">{{ $c }} · <a href="{{ $href(array_values(array_diff($codes, [$c]))) }}" aria-label="Remove {{ $c }}">remove</a></div>
							</th>
						@endforeach
					</tr></thead>
					<tbody>
						<tr><th scope="row">Union</th>
							@foreach ($codes as $c)<td>{{ $titles[$c]['bands'][0]['Union Description'] ?? '—' }}</td>@endforeach</tr>
						<tr><th scope="row">Salary band (City)</th>
							@foreach ($codes as $c)<td>
								@forelse ($titles[$c]['bands'] as $band)
									{{-- "Level 1", and a rate below a yearly figure is hourly or daily (TitleRates::YEARLY_MIN): the
								     dataset never names that unit, so it is said, not guessed. --}}
									@php $yearly = (float) $band['Maximum Salary Rate'] >= \App\Custom\TitleRates::YEARLY_MIN; @endphp
									<div>Level {{ $band['Assignment Level'] }}: ${{ number_format((float) $band['Minimum Salary Rate']) }}–${{ number_format((float) $band['Maximum Salary Rate']) }} {{ $yearly ? 'a year' : 'an hour or day' }}</div>
								@empty — @endforelse
							</td>@endforeach</tr>
						@foreach ([
							['People', 'people', 'Civil List ' . ($first['cl_year'] ?? '')],
							['Agencies with people', 'people_agencies', null],
							['Budgeted positions', 'positions', $first ? 'Position Schedule ' . $day($first['ps_publication']) : null],
							['Agencies with positions', 'positions_agencies', null],
							['Provisional', 'provisionals', $first ? 'DCAS report ' . $day($first['prov_date']) : null],
							['Open postings', 'open_postings', $first ? 'NYC Jobs as published ' . $day($first['jobs_as_of']) : null],
							['Active eligible lists', 'lists', null],
							['Names on active lists', 'list_eligibles', null],
							['Exam windows, last 5 years', 'exam_windows_5y', 'a promotion exam with its open-competitive twin counts once'],
							['of which with a promotion exam', 'promo_windows_5y', null],
							['How long a list lasts (median days)', 'list_life_days', null],
						] as [$label, $f, $when])
							<tr><th scope="row">{{ $label }}@if ($when)<div class="tc-note">{{ $when }}</div>@endif</th>
								@foreach ($codes as $c)<td>{{ ($s = $sum($c)) ? $n($s[$f]) : '—' }}</td>@endforeach</tr>
						@endforeach
						<tr><th scope="row">Application close to a list <x-db.provenance-mark tier="derived">
						<p class="mb-1">Days from an exam's application close to the earliest eligible list established on that exam number, from DCAS's exam schedule and the City's active and terminated lists. The median is over the closed windows that reached a list.</p>
						<p class="mb-0">Method: <a href="{{ url('/sites/civil-service-reform/time-to-hire') }}">Time to hire</a>.</p>
					</x-db.provenance-mark></th>
							@foreach ($codes as $c)@php $s = $sum($c); @endphp
								<td>@if ($s && $s['ttl_median_days'] !== null){{ $n($s['ttl_median_days']) }} days<div class="tc-note">median, {{ $s['ttl_windows'] }} of {{ $s['ttl_closed_windows'] }} windows</div>@else — @endif</td>
							@endforeach</tr>
						<tr><th scope="row">Names certified per vacancy<div class="tc-note">5 years; not hires</div></th>
							@foreach ($codes as $c)<td>{{ ($s = $sum($c)) ? ($s['names_per_vacancy'] ?? '—') : '—' }}</td>@endforeach</tr>
						<tr><th scope="row">Passed per vacancy<div class="tc-note">on active lists, over vacancies named in certification requests (5 years); not postings, not hires</div></th>
							@foreach ($codes as $c)<td>{{ ($s = $sum($c)) ? ($s['eligibles_per_vacancy'] ?? '—') : '—' }}</td>@endforeach</tr>
						<tr><th scope="row">Exam window</th>
							@foreach ($codes as $c)@php $s = $sum($c); @endphp
								<td>@if ($s && $s['next_exam_close'])Applications close {{ $day($s['next_exam_close']) }}@elseif ($s && $s['last_exam_close'])Last closed {{ $day($s['last_exam_close']) }}@else — @endif</td>
							@endforeach</tr>
						{{-- From each title's DCAS specification (build_title_specs). --}}
						<tr><th scope="row">Duties<div class="tc-note">from the specification</div></th>
							@foreach ($codes as $c)<td class="small">{{ $cut(($spec($c) ?? [])['duties'] ?? null) ?? '—' }}</td>@endforeach</tr>
						<tr><th scope="row">Qualification requirements</th>
							@foreach ($codes as $c)<td class="small">{{ $cut(($spec($c) ?? [])['qualifications'] ?? null) ?? '—' }}</td>@endforeach</tr>
						<tr><th scope="row">Promotes to <x-db.provenance-mark tier="derived"><p class="mb-0">Read by Databook from each specification’s “Lines of Promotion”, only where the reading is unambiguous.</p></x-db.provenance-mark></th>
							@foreach ($codes as $c)<td class="small">@forelse ($ups($c) as $e)<a href="{{ route('titleSection', ['id' => $e['title_code'], 'section' => 'overview']) }}">{{ $e['title'] }}</a>@if (!$loop->last), @endif @empty — @endforelse</td>@endforeach</tr>
					</tbody>
				</table>
			</div>
			@foreach ($codes as $c)
				@if ($titles[$c]['profile'] === false)<p class="tc-flag mb-1">{{ $c }}: this title’s figures could not be loaded just now.</p>
				@elseif (!$sum($c))<p class="tc-flag mb-1">{{ $c }}: no figures for this code.</p>@endif
			@endforeach
			@if (count($unions) > 1)<p class="tc-flag mb-1">These titles are in different unions.</p>@endif

			@if (count($codes) > 1)
			<section class="mt-4" id="tc-shared">
				<h2 class="h5 mb-1">Agencies that use more than one of these titles</h2>
				<p class="tc-note mb-2">People on the {{ $first['cl_year'] ?? '' }} Civil List in each title, at each agency.</p>
				@if (!$shared)
					<p class="mb-0">No agency uses more than one of them.</p>
				@else
				<div class="table-responsive">
					<table class="table db-table tc-table">
						<thead><tr><th scope="col">Agency</th>@foreach ($codes as $c)<th scope="col" class="text-end">{{ $c }}</th>@endforeach</tr></thead>
						<tbody>
						@foreach ($shared as $a)
							<tr><td>@if ($a['org_id'])<a href="/o/{{ $a['org_id'] }}-{{ Str::slug($a['agency'] ?? '', '-') }}/workforce">{{ $a['agency'] }}</a>@else{{ $a['agency'] }}@endif</td>
								@foreach ($codes as $c)<td class="text-end">{{ isset($a['by'][$c]) ? $n($a['by'][$c]['people']) : '—' }}</td>@endforeach</tr>
						@endforeach
						</tbody>
					</table>
				</div>
				@endif
			</section>
			@endif
			@endif
		</div>
	</div>
@endsection
