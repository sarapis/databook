@extends('layout')
{{-- The Calendar (/news/calendar; owner, 2026-12-07): every Council hearing, City Record hearing and community board
     meeting from today to two weeks ahead, each event ONCE (newscalendar.calendar merges a joint Council hearing into
     one row, drops the City Record's copies of Council hearings, folds one body's hearing two agencies filed). A day
     on the front page opens it on that day (?day=YYYY-MM-DD); ?kind=council|city-record|board, ?borough= (boards
     only: a hearing is citywide) and, signed in, ?following=1 narrow it. App\Custom\NewsPage::calendar filters. --}}

@section('head')
	<meta name="description" content="NYC City Council hearings, City Record public hearings and community board meetings for the next two weeks" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container"><div class="container">
	<x-db.page-head title="Calendar">Every City Council hearing, City Record hearing and community board meeting of the next {{ $cityNews['calendar']['days'] ?? 14 }} days, each shown once.</x-db.page-head>
	@if ($model === null)
		@include('news.partials.unavailable')
	@else
		<nav class="db-news-days" aria-label="Days">
			<a class="@if (!$f['day']) is-on @endif" href="{{ \App\Custom\NewsPage::href('news.calendar', $f, ['day' => null]) }}" aria-current="{{ $f['day'] ? 'false' : 'true' }}">All<b>{{ $cityNews['calendar']['days'] ?? 14 }}</b>days</a>
			@foreach ($model['days'] as $day => $n)
				@php $on = $f['day'] === $day; @endphp
				<a class="@if ($on) is-on @elseif (!$n) is-none @endif" href="{{ \App\Custom\NewsPage::href('news.calendar', $f, ['day' => $day]) }}" aria-current="{{ $on ? 'true' : 'false' }}" title="{{ \App\Custom\DateText::date($day) }}">{{ strtoupper(date('D', strtotime($day))) }}<b>{{ date('j', strtotime($day)) }}</b>{{ $n ?: '–' }}</a>
			@endforeach
		</nav>
		<div class="db-news-chips" role="group" aria-label="Kind of event">
			<a class="db-news-chip @if (!$f['kind']) is-on @endif" href="{{ \App\Custom\NewsPage::href('news.calendar', $f, ['kind' => null]) }}">Everything <span class="db-news-count">{{ number_format(array_sum($model['kindCounts'])) }}</span></a>
			@foreach (\App\Custom\NewsPage::EVENT_KINDS as $k => $label)
				@php $on = $f['kind'] === $k; @endphp
				<a class="db-news-chip @if ($on) is-on @endif" aria-pressed="{{ $on ? 'true' : 'false' }}" href="{{ \App\Custom\NewsPage::href('news.calendar', $f, ['kind' => $on ? null : $k]) }}">{{ $label }} <span class="db-news-count">{{ number_format($model['kindCounts'][$k]) }}</span></a>
			@endforeach
			@include('news.partials.following-chip', ['route' => 'news.calendar'])
			<form class="db-news-borough" method="get" action="{{ route('news.calendar') }}">
				@foreach (['day', 'kind', 'following'] as $k)@if ($f[$k])<input type="hidden" name="{{ $k }}" value="{{ $f[$k] }}">@endif @endforeach
				<label class="visually-hidden" for="calBorough">Borough (community boards)</label>
				<select id="calBorough" name="borough" class="form-select" onchange="this.form.submit()">
					<option value="">All boroughs</option>
					@foreach (\App\Custom\NewsPage::BOROUGHS as $b)<option value="{{ $b }}" @selected($f['borough'] === $b)>{{ $b }}</option>@endforeach
				</select>
				<noscript><button class="db-btn db-btn-outline db-btn-sm" type="submit">Show</button></noscript>
			</form>
		</div>
		@include('news.partials.calendar-gaps', ['gaps' => $model['gaps']])
		@forelse ($model['byDay'] as $day => $events)
			<h2 class="db-news-sub">{{ \App\Custom\DateText::date($day) }}</h2>
			<div class="db-news-list mb-2">
				@foreach ($events as $e)
					@include('news.partials.event', ['e' => $e])
				@endforeach
			</div>
		@empty
			<div class="db-news-empty">@if ($f['following'])Nothing from what you follow on these days.@else No hearing or meeting is posted for these filters.@endif</div>
		@endforelse
		@php $cc = $model['counts']['council'] ?? null; $cr = $model['counts']['city_record'] ?? null; @endphp
		@php
			$ccNote = $cc ? ' (' . number_format($cc['listings']) . ' committee listings are ' . number_format($cc['hearings'] + $cc['deferred']) . ' hearings: a joint hearing is one row)' : '';
			$crNote = $cr && $cr['council_dropped'] ? ' (its ' . number_format($cr['council_dropped']) . ' copies of Council hearings left out)' : '';
		@endphp
		<p class="db-news-foot">Council hearings from the Council&rsquo;s Legistar calendar{{ $ccNote }}; public hearings and meetings from <a href="{{ route('noticesSection', ['section' => 'public-hearings']) }}">the City Record</a>{{ $crNote }}; board meetings from the boards that publish a calendar Databook can read. <a href="{{ route('noticesIcalEvents') }}">City Record events as a calendar feed</a>.</p>
	@endif
</div></div>
@endsection
