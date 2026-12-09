@extends('layout')

{{-- "From my title" (docs/TITLE-EXPLORER-PLAN.md §8 item 5): where a civil service title
     leads, for City employees. Every figure is the title profile's (/get/titles/{id}/profile:
     build_title_rollups + build_title_specs); the view computes none. A title picker, never
     a person lookup (test_title_specs.py). --}}

@section('head')
	<meta name="description" content="Where a New York City civil service title leads: the titles it promotes to, their openings, exams and lists." />
	<meta name="robots" content="noindex" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
@php
	$p = is_array($profile ?? null) ? $profile : null;
	$s = $p['summary'] ?? null;
	$up = $p['promotes_to'] ?? [];
	$from = $p['promotes_from'] ?? [];
	$agencies = array_slice($p['agencies'] ?? [], 0, 8);
	$n = fn ($v) => $v === null ? '—' : number_format($v);
	$day = fn ($d) => $d ? \App\Custom\DateText::date($d) : null;
	$mrows = is_array($matches ?? null) ? ($matches['rows'] ?? []) : [];
@endphp
<div class="inner_container">
	<div class="container" style="padding-top: var(--db-space-4); padding-bottom: var(--db-space-5);">
		<h1 class="h3 mb-2">Where your title leads</h1>
		<form method="get" action="{{ route('jobsFromTitle') }}" class="d-flex flex-wrap gap-2 align-items-end mb-4">
			<div><label class="form-label small mb-1" for="fmt-q2">Your civil service title or its code</label>
				<input class="form-control form-control-sm" id="fmt-q2" name="q" value="{{ $q ?: $code }}" maxlength="80" style="min-width: 22rem"></div>
			<button type="submit" class="db-btn db-btn-primary db-btn-sm">Show my paths</button>
		</form>

		@if ($matches !== null && !$code)
			@if ($matches === false)
				<div class="db-alert db-alert-warning"><div class="db-alert-body">Titles could not be searched just now.</div></div>
			@elseif (!$mrows)
				<p>No title matches “{{ $q }}”. Try fewer words, or the code on your paystub or in NYCAPS.</p>
			@else
				<p class="mb-1">Which is yours?</p>
				<ul>@foreach ($mrows as $r)<li><a href="{{ route('jobsFromTitle', ['code' => $r['title_code']]) }}">{{ $r['title'] ?? $r['title_code'] }}</a> <span class="small db-muted">{{ $r['title_code'] }} · {{ $n($r['people']) }} people</span></li>@endforeach</ul>
			@endif
		@elseif ($code)
			@if ($profile === false)
				<div class="db-alert db-alert-warning"><div class="db-alert-body">This title could not be loaded just now.</div></div>
			@elseif (!$s)
				<p>No title {{ $code }} is in Databook’s title figures.</p>
			@else
				<h2 class="h4 mb-1"><a href="{{ route('titleSection', ['id' => $code, 'section' => 'overview']) }}">{{ $s['title'] ?? $code }}</a> <span class="small db-muted">{{ $code }}</span></h2>
				<p class="small db-muted mb-3">{{ $n($s['people']) }} people held it on the {{ $s['cl_year'] }} Civil List, in {{ $n($s['people_agencies']) }} {{ $s['people_agencies'] == 1 ? 'agency' : 'agencies' }}.
					@if ($s['next_exam_close']) Its next exam window closes {{ $day($s['next_exam_close']) }}.@endif</p>

				<section class="mb-4" id="promotes-to">
					<h3 class="h5 mb-1">Titles it promotes to <x-db.provenance-mark tier="derived"><p class="mb-0">Read by Databook from the title specification’s “Lines of Promotion”, only where the reading is unambiguous; the specification and DCAS’s exam notices are the authority on who may sit a promotion exam.</p></x-db.provenance-mark></h3>
					@if (!$up)
						<p class="mb-0">The released specification names no promotion title for it that Databook can read with certainty.
							<a href="{{ route('titleSection', ['id' => $code, 'section' => 'description']) }}">Read the specification</a>.</p>
					@else
						<div class="table-responsive">
							<table class="table db-table">
								<thead><tr><th>Title</th><th class="text-end">People in it</th><th class="text-end">Open postings</th><th>Next exam window closes</th><th class="text-end">Active lists</th><th class="text-end">Budgeted mean pay</th></tr></thead>
								<tbody>
								@foreach ($up as $e)
									<tr><td><a href="{{ route('titleSection', ['id' => $e['title_code'], 'section' => 'overview']) }}">{{ $e['title'] }}</a> ·
											<a class="small" href="{{ route('jobsFromTitle', ['code' => $e['title_code']]) }}">its paths</a></td>
										<td class="text-end">{{ $n($e['people']) }}</td>
										<td class="text-end">@if ($e['open_postings'])<a href="{{ route('titleSection', ['id' => $e['title_code'], 'section' => 'jobs']) }}">{{ $n($e['open_postings']) }}</a>@else — @endif</td>
										<td>{{ $day($e['next_exam_close']) ?? '—' }}</td>
										<td class="text-end">{{ $n($e['lists']) }}</td>
										<td class="text-end">{{ $e['positions_mean'] !== null ? '$' . number_format((float) $e['positions_mean']) : '—' }}</td></tr>
								@endforeach
								</tbody>
							</table>
						</div>
						<p class="small db-muted mb-0">Budgeted mean pay is the Position Schedule’s for full-time positions: budgeted, not pay received.</p>
					@endif
				</section>

				@if ($from)
					<section class="mb-4"><h3 class="h5 mb-1">Titles that promote to it</h3>
						<p class="mb-0">@foreach ($from as $e)<a href="{{ route('jobsFromTitle', ['code' => $e['title_code']]) }}">{{ $e['title'] }}</a>@if (!$loop->last), @endif @endforeach</p></section>
				@endif

				@if ($agencies)
					<section class="mb-2" id="lateral"><h3 class="h5 mb-1">The same title at other agencies</h3>
						<p class="small db-muted mb-2">Where the most people hold your title, and where it is posted now.</p>
						<ul class="mb-0">@foreach ($agencies as $a)
							<li>@if ($a['org_id'])<a href="/o/{{ $a['org_id'] }}-{{ Str::slug($a['agency'] ?? '', '-') }}/workforce">{{ $a['agency'] }}</a>@else{{ $a['agency'] }}@endif:
								{{ $n($a['people']) }} people{{ $a['open_postings'] ? ', ' . $n($a['open_postings']) . ' open ' . ($a['open_postings'] == 1 ? 'posting' : 'postings') : '' }}</li>
						@endforeach</ul>
					</section>
				@endif
			@endif
		@else
			<p>Type your title or its code. Databook shows the titles it can lead to, which of them are hiring and testing now, and the agencies that use your title.</p>
		@endif
	</div>
</div>
@endsection
