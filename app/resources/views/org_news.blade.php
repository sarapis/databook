@extends('layout')

@section('head')
	<meta name="description" content="{{ $snippet }}" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
	@include('sub.orgheader', ['active' => $section])

{{--
    The org's News tab, "Meetings" for a community board (docs/PROJECT-NEWS-PLAN.md §7). Every item is the
    api's (/oce/org-news/{id}, citynews.org_payload, passed by Organizations::orgNews): meetings ahead first,
    then the last 90 days by month, in the publisher's own words, each linked to its own page. This view
    formats and computes nothing; no provenance mark (the items are the City's own words). test_org_news.py.
--}}
@php
	$dispName = \App\Custom\OrgName::shown($org);
	$ahead = $news['ahead'] ?? [];
	$items = $news['items'] ?? [];
	$kinds = $news['kinds'] ?? [];
	$total = array_sum($kinds);
	$byMonth = collect($items)->groupBy(fn ($i) => \App\Custom\DateText::month($i['date']));
	$orgslug = \Illuminate\Support\Str::slug($org['name'] ?? '', '-');
@endphp
<div class="inner_container">
<div class="container py-3">
	<div class="row g-4">
		<div class="col-lg-8">
			<h2 class="h4 mb-1">{{ $isBoard ? 'Meetings and documents' : 'News' }}</h2>
			@if ($news === null)
				<div class="db-news-empty mt-3">This organization&rsquo;s news is briefly unavailable. Please try again in a few minutes.</div>
			@else
				<p class="text-muted mb-3">What {{ $dispName }} posts on its own website, in its own words, for the last {{ $news['days'] }} days{{ $ahead ? ' and the month ahead' : '' }}.</p>
				@if (count($kinds) > 1)
					<div class="db-news-chips" role="group" aria-label="Show">
						<button type="button" aria-pressed="true" data-k="">All {{ $total }}</button>
						@foreach (['news' => 'News', 'meeting' => 'Meetings', 'document' => 'Documents'] as $k => $l)
							@if (!empty($kinds[$k]))<button type="button" aria-pressed="false" data-k="{{ $k }}">{{ $l }} {{ $kinds[$k] }}</button>@endif
						@endforeach
					</div>
				@endif
				@if ($ahead)
					<div class="db-news-sub" data-group="meeting">Coming up</div>
					<div class="db-news-list mb-3" data-group="meeting">
						@foreach ($ahead as $it) @include('partials.org-news.meeting', ['it' => $it]) @endforeach
					</div>
				@endif
				@forelse ($byMonth as $month => $rows)
					<div class="db-news-sub">{{ $month }}</div>
					<div class="db-news-list mb-2">
						@foreach ($rows as $it) @include('partials.org-news.item', ['it' => $it, 'cut' => 240]) @endforeach
					</div>
				@empty
					@if (!$ahead)<div class="db-news-empty">Nothing posted in the last {{ $news['days'] }} days.</div>@endif
				@endforelse
			@endif
		</div>
		<div class="col-lg-4">
			@if ($news !== null)
				<div class="db-news-card">
					<h3>Where this comes from</h3>
					<ul>
						@foreach ($news['sources'] as $s)
							<li><a href="{{ $s['page'] }}" rel="nofollow">{{ $s['label'] }}</a>@if ($s['label'] !== $s['how']) <span class="muted">· {{ $s['how'] }}</span>@endif
								<div class="muted">Read {{ \App\Custom\OrgNews::cadence($s['every_hours']) }}@if ($s['last_ok_at']), last {{ \App\Custom\DateText::dateTime(\Carbon\Carbon::parse($s['last_ok_at'])->setTimezone('America/New_York')->format('Y-m-d H:i')) }}@endif
									@if ($s['failing']) · <span class="db-news-cancelled">the last read failed</span>@endif</div></li>
						@endforeach
					</ul>
					<div class="muted mt-2">Each item links to the organization&rsquo;s own page. Databook keeps a copy of every page it reads.</div>
				</div>
			@endif
			<div class="db-news-card">
				<h3><i class="bi bi-bell" aria-hidden="true"></i> Follow {{ $dispName }}</h3>
				<div class="muted">Follow it (above) and new {{ $isBoard ? 'meetings and documents' : 'releases' }} go to your Databook feed and weekly email, with its notices, contracts and jobs.</div>
			</div>
			<div class="db-news-card">
				<h3>Also from {{ $dispName }}</h3>
				<ul>
					<li><a href="{{ route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'notices']) }}">City Record notices</a> <span class="muted">· hearings, rules, awards</span></li>
					@if (!$isBoard)
						<li><a href="{{ route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'procurement-highlights']) }}">Contracts and solicitations</a></li>
					@endif
				</ul>
			</div>
		</div>
	</div>
</div>
</div>
@endsection

@section('scripts')
<script>
(function () {
	var chips = document.querySelectorAll('.db-news-chips button');
	chips.forEach(function (b) { b.addEventListener('click', function () {
		chips.forEach(function (c) { c.setAttribute('aria-pressed', c === b ? 'true' : 'false'); });
		var k = b.dataset.k;
		document.querySelectorAll('.db-news-row[data-k]').forEach(function (r) { r.hidden = !!k && r.dataset.k !== k; });
		// A month (or Coming up) with nothing left to show hides its heading too.
		document.querySelectorAll('.db-news-list').forEach(function (l) {
			var any = l.querySelector('.db-news-row:not([hidden])');
			l.hidden = !any;
			var h = l.previousElementSibling;
			if (h && h.classList.contains('db-news-sub')) h.hidden = !any;
		});
	}); });
})();
</script>
@endsection
