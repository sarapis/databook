{{-- The Candidates tab's top (2026-10-26, the title page redesign): one card per active list,
     from the profile's `lists` (build_title_rollups' title_list: one exam number is one list,
     its names summing to the summary's list_eligibles), with the credits its names claim, how
     long it has left, and how far certification has gone (2026-10-27): how many times DCAS has
     certified names from it, the latest, and the highest list number certified.
     The table below pages through every name (#1019). --}}
@php
	$cP = is_array($profile ?? null) && array_key_exists('available', $profile) ? $profile : null;
	$cLists = $cP['lists'] ?? [];
	$cShown = array_slice($cLists ?: [], 0, 6);
	$cDay = fn ($d) => $d ? \App\Custom\DateText::date($d) : '—';
	$cPct = fn ($n, $of) => $of ? ' (' . round(100 * $n / $of) . '%)' : '';
	// How long a list has left (2026-10-27): a list stays in use until its latest
	// anniversary or extension date (title_list.latest_expiry).
	$cLeft = function ($d) {
		if (!$d) return null;
		$end = \Carbon\Carbon::parse($d)->startOfDay(); $now = \Carbon\Carbon::today();
		if ($end->lt($now)) return 'past its expiry date';
		$m = (int) $now->diffInMonths($end);
		return $m >= 1 ? 'about ' . $m . ' ' . ($m == 1 ? 'month' : 'months') . ' left' : 'expires this month';
	};
@endphp
@if ($cShown)
	@include('sub.title-follow-prompt', ['promptSource' => 'candidates', 'followCode' => $titles[0]['Title Code'] ?? ($id ?? ''),
		'promptText' => 'We will tell you when names are certified from these lists, when a new eligible list is established, or when an exam\'s application window is announced. On a list yourself? Track your place on it.'])
	@include('sub.list-track', ['followCode' => $titles[0]['Title Code'] ?? ($id ?? '')])
	<section class="mb-4" id="active-lists">
		<div class="db-list-cards">
			@foreach ($cShown as $l)
				<div class="db-list-card">
					<div class="db-title-figure-label">{{ $l['open_competitive'] ? 'Open competitive' : 'Promotion' }}{{ ($l['list_agencies'] ?? 0) > 1 ? ' · ' . $l['list_agencies'] . ' agencies' : '' }}</div>
					<strong>Exam {{ $l['exam_no'] ?? '—' }} · {{ number_format($l['names']) }} {{ $l['names'] == 1 ? 'name' : 'names' }}</strong>
					<dl>
						@if ($l['published'] ?? null)<dt>Published</dt><dd>{{ $cDay($l['published']) }}</dd>@endif
						<dt>Established</dt><dd>{{ $cDay($l['established']) }}</dd>
						<dt>In use until</dt><dd>{{ $cDay($l['latest_expiry']) }}@if ($cLeft($l['latest_expiry'] ?? null)) <span class="db-title-chart-note">· {{ $cLeft($l['latest_expiry']) }}</span>@endif</dd>
						{{-- How far certification has gone (list_certification via title_list): a
						     certification is DCAS sending an agency names from the list to fill vacancies. --}}
						@if (array_key_exists('certs', $l))
							<dt>Certified</dt>
							<dd>
								@if (($l['certs'] ?? 0) > 0)
									{{ number_format($l['certs']) }} {{ $l['certs'] == 1 ? 'time' : 'times' }}@if ($l['last_certified'] ?? null), latest {{ $cDay($l['last_certified']) }}@endif
								@else
									not yet
								@endif
							</dd>
							@if (!empty($l['reached']))
								<dt>Reached</dt><dd>list number {{ number_format($l['reached']) }}</dd>
							@endif
						@endif
					</dl>
					@if (isset($l['residency']))
						<p class="db-title-chart-note">Credits claimed: residency {{ number_format($l['residency']) }}{{ $cPct($l['residency'], $l['names']) }} · veterans {{ number_format($l['veteran']) }}{{ $cPct($l['veteran'], $l['names']) }} · legacy {{ number_format($l['legacy']) }}{{ $cPct($l['legacy'], $l['names']) }}</p>
					@endif
					{{-- Track my place (FOLLOWING-PLAN §5.3): opens sub/list-track for this list. --}}
					@if ((\App\Custom\DatabookAPI::userToken() !== null || (string) config('services.turnstile.site_key') !== '') && ($l['exam_no'] ?? null))
						<button type="button" class="db-btn db-btn-outline db-btn-sm mt-2" data-bs-toggle="modal" data-bs-target="#listTrackModal"
							data-exam="{{ ctype_digit((string) $l['exam_no']) ? str_pad((string) $l['exam_no'], 4, '0', STR_PAD_LEFT) : strtoupper((string) $l['exam_no']) }}">
							<i class="bi bi-crosshair" aria-hidden="true"></i> Track my place
						</button>
					@endif
				</div>
			@endforeach
		</div>
		@if (count($cLists) > 6)
			<p class="db-title-chart-note mt-2">The six newest of {{ count($cLists) }} active lists; every name on every list is in the table below.</p>
		@endif
	</section>
@endif
