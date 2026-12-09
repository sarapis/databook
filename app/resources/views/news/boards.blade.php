@extends('layout')
{{-- Community boards (/news/boards; owner, 2026-12-07): every board meeting of the next two weeks from the boards
     whose own calendars Databook reads, by borough and board, each board linking to its profile's Meetings tab
     (agendas and minutes). ?borough= narrows it. App\Custom\NewsPage::boards groups the calendar's board items. --}}

@section('head')
	<meta name="description" content="NYC community board meetings for the next two weeks, by borough and board" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container"><div class="container">
	<x-db.page-head title="Community boards">Every community board meeting of the next {{ $cityNews['calendar']['days'] ?? 14 }} days that a board has posted on a calendar Databook can read. Each board&rsquo;s page has its agendas and minutes; <a href="{{ url('/districts/cd') }}">find your community district</a>.</x-db.page-head>
	@if ($model === null)
		@include('news.partials.unavailable')
	@else
		<div class="db-news-chips" role="group" aria-label="Borough">
			<a class="db-news-chip @if (!$borough) is-on @endif" href="{{ route('news.boards') }}">All boroughs <span class="db-news-count">{{ number_format(array_sum($model['boroughCounts'])) }}</span></a>
			@foreach ($model['boroughCounts'] as $b => $n)
				<a class="db-news-chip @if ($borough === $b) is-on @endif" aria-pressed="{{ $borough === $b ? 'true' : 'false' }}" href="{{ route('news.boards', $borough === $b ? [] : ['borough' => $b]) }}">{{ $b }} <span class="db-news-count">{{ number_format($n) }}</span></a>
			@endforeach
		</div>
		@forelse ($model['byBorough'] as $b => $boards)
			<x-db.section-head :title="$b" icon="geo-alt" />
			<div class="db-news-boards mb-4">
				@foreach ($boards as $name => $board)
					@php $href = \App\Custom\NewsPage::orgHref($board['org_id'], $name); @endphp
					<div class="db-news-card">
						<h3>@if ($href)<a href="{{ $href }}">{{ $name }}</a>@else{{ $name }}@endif</h3>
						<ul>
							@foreach ($board['meetings'] as $m)
								<li class="@if ($m['cancelled']) is-cancelled @endif"><span class="muted">{{ \App\Custom\DateText::monthDay($m['date']) }}{{ $m['time'] ? ' · ' . $m['time'] : '' }}</span><br>
									@if ($m['url'])<a href="{{ $m['url'] }}" rel="nofollow">{{ $m['title'] }}</a>@else{{ $m['title'] }}@endif
									@if ($m['cancelled']) · <span class="db-news-cancelled">Cancelled</span>@endif</li>
							@endforeach
						</ul>
					</div>
				@endforeach
			</div>
		@empty
			<div class="db-news-empty">No board in {{ $borough ?: 'the City' }} has posted a meeting for the next {{ $cityNews['calendar']['days'] ?? 14 }} days on a calendar Databook can read.</div>
		@endforelse
		<p class="db-news-foot">Most boards post their meetings only on their own sites or in the City Record; Databook reads the boards whose calendars it can parse, so a board missing here may still be meeting. The City Record&rsquo;s board hearings are on the <a href="{{ route('news.calendar', ['kind' => 'city-record']) }}">Calendar</a>.</p>
	@endif
</div></div>
@endsection
