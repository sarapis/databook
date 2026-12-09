@extends('layout')
{{-- City Council (/news/council; owner, 2026-12-07): the Council's own releases, its hearings ahead (each once:
     newscalendar merges a joint hearing into one row naming every committee) and the bills introduced this week
     (datanews, from council_bills). A news view: the Council's hearings archive is /council, a member's page their
     profile; this page links to them, never repeats them. --}}

@section('head')
	<meta name="description" content="NYC City Council news: the Council's releases, its hearings over the next two weeks and the bills introduced this week" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container"><div class="container">
	<x-db.page-head title="City Council">The Council&rsquo;s releases, its hearings ahead and the bills introduced this week. Past hearings and their transcripts are on <a href="{{ route('council') }}">Council hearings</a>.</x-db.page-head>
	@if ($model === null)
		@include('news.partials.unavailable')
	@else
	<div class="row g-4">
		<div class="col-lg-7">
			<x-db.section-head title="Hearings ahead" icon="calendar-event" :more="route('news.calendar', ['kind' => 'council'])" more-label="On the calendar" />
			@include('news.partials.calendar-gaps', ['gaps' => $model['gaps']])
			@php $cc = $model['councilCounts']; @endphp
			@if ($cc)<p class="db-news-foot mt-0">{{ number_format($cc['hearings']) }} {{ $cc['hearings'] === 1 ? 'hearing' : 'hearings' }} in the next {{ $cityNews['calendar']['days'] ?? 14 }} days ({{ number_format($cc['listings']) }} committee listings; a joint hearing is one row){{ $cc['deferred'] ? ', ' . number_format($cc['deferred']) . ' deferred' : '' }}.</p>@endif
			@php $day = null; @endphp
			@forelse ($model['hearings'] as $e)
				@if ($e['date'] !== $day)
					@if ($day !== null)</div>@endif
					@php $day = $e['date']; @endphp
					<h3 class="db-news-sub">{{ \App\Custom\DateText::date($day) }}</h3>
					<div class="db-news-list mb-2">
				@endif
				@include('news.partials.event', ['e' => $e])
			@empty
				<div class="db-news-empty">The Council has posted no hearing for the next {{ $cityNews['calendar']['days'] ?? 14 }} days.</div>
			@endforelse
			@if ($day !== null)</div>@endif
		</div>
		<div class="col-lg-5">
			<x-db.section-head title="From the Council’s newsroom" icon="newspaper" :more="route('news.all', ['group' => 'council'])" more-label="All Council news" />
			<div class="db-news-list mb-4">
				@forelse (array_slice($model['releases'], 0, 8) as $it)
					@include('news.partials.release', ['it' => $it, 'summary' => false])
				@empty
					<div class="db-news-empty">No Council release in the last {{ $cityNews['days'] }} days.</div>
				@endforelse
			</div>
			<x-db.section-head title="Bills introduced this week" icon="file-earmark-text" />
			@if ($model['bills'] === null)
				<div class="db-news-empty">This week&rsquo;s bills are briefly unavailable.</div>
			@else
				<p class="db-news-foot mt-0">{{ number_format($model['bills']['introduced']) }} {{ $model['bills']['introduced'] === 1 ? 'bill' : 'bills' }} introduced in the last 7 days.</p>
				<div class="db-news-list">
					@forelse ($model['bills']['newest'] as $b)
						@php $billHref = \App\Custom\NewsPage::billHref($b['file']); @endphp
						<div class="db-news-row"><div>
							<div class="db-news-meta">{{ $b['file'] }} · {{ \App\Custom\DateText::date($b['introduced']) }}</div>
							<h3 class="db-news-title db-news-title-sm">@if ($billHref)<a href="{{ $billHref }}" rel="nofollow">{{ $b['name'] }}</a>@else{{ $b['name'] }}@endif</h3>
						</div></div>
					@empty
						<div class="db-news-empty">No bill was introduced in the last 7 days.</div>
					@endforelse
				</div>
			@endif
		</div>
	</div>
	@endif
</div></div>
@endsection
