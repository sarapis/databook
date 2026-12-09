{{-- The home page's civil-service band (owner, 2026-10-27): Google Analytics shows civil-service
     titles and exams are about 60% of what real readers read. A search that leads with titles
     (exam codes go straight to their title), the exams accepting applications now, the next to
     open, and the way into each. From /get/exams/now (Organizations::root, LastGood-cached);
     without it the band keeps its search and links.
     Layout A (owner, 2026-10-28: half the height, cards with icons): ONE row of four exam cards —
     those accepting first (amber edge), then the next to open, the fourth summing up what did not
     fit — and one row of four link cards. --}}
@php
	$hcs = is_array($exams ?? null) ? $exams : null;
	$hcsDay = fn ($d) => $d ? \App\Custom\DateText::date(substr((string) $d, 0, 10)) : null;
	$hcsLeft = function ($d) {
		if (!$d) return null;
		$n = (int) \Carbon\Carbon::today()->diffInDays(\Carbon\Carbon::parse(substr((string) $d, 0, 10)), false);
		return $n <= 0 ? 'last day' : ($n == 1 ? '1 day left' : $n . ' days left');
	};
	$hcsHref = fn ($r) => !empty($r['title_code']) ? url('/t/' . trim($r['title_code'])) : route('jobsExams');
	$hcsFee = fn ($r) => isset($r['notice']['fee_usd']) ? '$' . rtrim(rtrim(number_format((float) $r['notice']['fee_usd'], 2), '0'), '.') : null;
	$hcsOpen = $hcs['open'] ?? [];
	$hcsAhead = $hcs['ahead'] ?? [];
	$hcsAheadTotal = max((int) ($hcs['ahead_total'] ?? 0), count($hcsAhead));
	// Four slots. Accepting exams first; past three, the fourth counts the rest. Then the next
	// to open; if more are scheduled than fit, the fourth names what is still to come.
	$hcsCards = [];
	if (count($hcsOpen) > 4) {
		foreach (array_slice($hcsOpen, 0, 3) as $r) $hcsCards[] = ['open', $r];
		$hcsCards[] = ['more-open', count($hcsOpen) - 3];
	} else {
		foreach ($hcsOpen as $r) $hcsCards[] = ['open', $r];
		$room = 4 - count($hcsCards);
		if ($room > 0 && $hcsAheadTotal > $room) {
			foreach (array_slice($hcsAhead, 0, $room - 1) as $r) $hcsCards[] = ['ahead', $r];
			$rest = array_slice($hcsAhead, $room - 1);
			$hcsCards[] = ['more-ahead', $hcsAheadTotal - ($room - 1), array_slice(array_column($rest, 'exam_title'), 0, 3)];
		} elseif ($room > 0) {
			foreach (array_slice($hcsAhead, 0, $room) as $r) $hcsCards[] = ['ahead', $r];
		}
	}
@endphp
<section class="db-home-cs" aria-labelledby="homeCsTitle">
	<div class="db-home-cs-head">
		<h2 id="homeCsTitle"><i class="bi bi-briefcase" aria-hidden="true"></i> Civil service jobs and exams</h2>
		<form class="db-home-cs-search" action="{{ route('search') }}" method="get" role="search">
			<i class="bi bi-search" aria-hidden="true"></i>
			<input type="search" name="q" aria-label="Find a civil service title, exam or eligible list"
			       placeholder="Find a title, exam or eligible list (e.g. Police Officer, 70210)">
		</form>
	</div>
	@if ($hcs)
		<h3 class="visually-hidden">Exams accepting applications now, and opening next</h3>
		@if (!$hcsCards)
			<p class="db-home-cs-none">No exam is taking applications today, and none is scheduled to open yet.</p>
		@else
			<div class="db-home-cs-exams">
				@foreach ($hcsCards as $c)
					@if ($c[0] === 'open')
						@php $r = $c[1]; $fee = $hcsFee($r); @endphp
						<a class="db-home-cs-exam is-open" href="{{ $hcsHref($r) }}">
							<span class="db-home-cs-state">Accepting · #{{ $r['exam_number'] ?? $r['exam_key'] ?? '' }}</span>
							<strong>{{ $r['exam_title'] ?? 'Exam' }}</strong>
							<span>Apply by {{ $hcsDay($r['application_period_end_date'] ?? null) }} · <em>{{ $hcsLeft($r['application_period_end_date'] ?? null) }}</em>@if ($fee) · fee {{ $fee }}@endif</span>
						</a>
					@elseif ($c[0] === 'ahead')
						@php $r = $c[1]; @endphp
						<a class="db-home-cs-exam" href="{{ $hcsHref($r) }}">
							<span class="db-home-cs-state">Opens {{ $hcsDay($r['application_period_start'] ?? null) }} · #{{ $r['exam_number'] ?? $r['exam_key'] ?? '' }}</span>
							<strong>{{ $r['exam_title'] ?? 'Exam' }}</strong>
							<span>Applications close {{ $hcsDay($r['application_period_end_date'] ?? null) }}</span>
						</a>
					@elseif ($c[0] === 'more-open')
						<a class="db-home-cs-exam is-open is-more" href="{{ route('jobsExams') }}">
							<span class="db-home-cs-state">Accepting now</span>
							<strong>+{{ $c[1] }} more {{ $c[1] == 1 ? 'exam' : 'exams' }}</strong>
							<span>See every open exam →</span>
						</a>
					@else
						<a class="db-home-cs-exam is-more" href="{{ route('jobsExams') }}">
							<span class="db-home-cs-state">Opening next</span>
							<strong>+{{ $c[1] }} more scheduled</strong>
							<span class="db-home-cs-clamp">{{ implode(', ', $c[2]) }}{{ $c[1] > count($c[2]) ? '…' : '' }}</span>
						</a>
					@endif
				@endforeach
			</div>
		@endif
	@endif
	{{-- "may lag": DCAS does not update its schedule in real time (an agency user, 2026-11-14); the
	     band's cards keep their fixed layout, so the caveat rides on the schedule link. --}}
	<nav class="db-home-cs-links" aria-label="Civil service">
		<a href="{{ route('jobsExams') }}"><i class="bi bi-calendar-event" aria-hidden="true"></i><span title="From DCAS's exam schedule on NYC Open Data, which DCAS does not update in real time">The full exam schedule<small>@if ($hcs && $hcsOpen){{ count($hcsOpen) }} accepting now · Open Data, may lag @else every exam · Open Data, may lag @endif</small></span></a>
		<a href="{{ route('titles') }}"><i class="bi bi-person-badge" aria-hidden="true"></i><span>Every civil service title<small>pay, lists and paths</small></span></a>
		<a href="{{ route('jobs') }}"><i class="bi bi-briefcase" aria-hidden="true"></i><span>Open City jobs<small>current postings</small></span></a>
		<a href="{{ route('jobsFromTitle') }}"><i class="bi bi-signpost-split" aria-hidden="true"></i><span>Where my title leads<small>for City employees</small></span></a>
	</nav>
</section>
