@extends('layout')
{{-- All news (/news/all; owner, 2026-12-07): every City newsroom's releases of the last month, newest first, narrowed
     by chips the address carries so a filtered feed can be shared: group (?group=mayor|council|agencies|das|elected,
     where a front-page heading lands), one newsroom (?newsroom=<org id>), kind (release, statement, testimony at a
     hearing, digest) and, signed in, Following (?following=1: what the reader follows). App\Custom\NewsPage::news
     filters /oce/city-news/all; it computes nothing else. --}}

@section('head')
	<meta name="description" content="Every NYC government newsroom's releases of the last month: the Mayor, the City Council, agencies, District Attorneys and other elected officials" />
@endsection

@section('menubar')
	@include('sub.menubar')
@endsection

@section('content')
<div class="inner_container"><div class="container">
	<x-db.page-head title="All news">Every City newsroom&rsquo;s releases of the last {{ $cityNews['days'] ?? 30 }} days, newest first, each as its newsroom published it.</x-db.page-head>
	@if ($model === null)
		@include('news.partials.unavailable')
	@else
		<div class="db-news-chips" role="group" aria-label="Who published">
			<a class="db-news-chip @if (!$f['group']) is-on @endif" aria-pressed="{{ $f['group'] ? 'false' : 'true' }}" href="{{ \App\Custom\NewsPage::href('news.all', $f, ['group' => null, 'newsroom' => null]) }}">All <span class="db-news-count">{{ number_format($model['total']) }}</span></a>
			@foreach ($model['groups'] as $g)
				@php $on = $f['group'] === $g['key']; @endphp
				<a class="db-news-chip @if ($on) is-on @endif" aria-pressed="{{ $on ? 'true' : 'false' }}"
				   href="{{ \App\Custom\NewsPage::href('news.all', $f, ['group' => $on ? null : $g['key'], 'newsroom' => null]) }}">{{ $g['label'] }} <span class="db-news-count">{{ number_format($g['shown']) }}</span>@if ($on) <i class="bi bi-x" aria-label="clear"></i>@endif</a>
			@endforeach
			@include('news.partials.following-chip', ['route' => 'news.all'])
		</div>
		<div class="db-news-grid">
			<aside class="db-news-rail" aria-label="Narrow the feed">
				@if ($model['newsrooms'])
				<h2 class="db-news-rail-h">{{ $f['group'] === 'das' ? 'Office' : 'Newsroom' }}</h2>
				<ul class="db-news-facet">
					@foreach ($model['newsrooms'] as $n)
						@php $on = $n['id'] !== null && $f['newsroom'] === $n['id']; @endphp
						<li>@if ($n['id'])<a class="@if ($on) is-on @endif" href="{{ \App\Custom\NewsPage::href('news.all', $f, ['newsroom' => $on ? null : $n['id']]) }}" aria-current="{{ $on ? 'true' : 'false' }}">{{ $n['name'] }}</a>@else{{ $n['name'] }}@endif <span class="db-news-count">{{ number_format($n['count']) }}</span>
							@if ($on)<x-db.follow kind="org" :target="$n['id']" :params="['slug' => \Illuminate\Support\Str::slug($n['name'], '-')]" source="news-all" class="mt-1" />@endif</li>
					@endforeach
				</ul>
				@endif
				<h2 class="db-news-rail-h">Kind</h2>
				<ul class="db-news-facet">
					@foreach ($model['kindCounts'] as $k => $n)
						@php $on = $f['kind'] === $k; @endphp
						<li><a class="@if ($on) is-on @endif" href="{{ \App\Custom\NewsPage::href('news.all', $f, ['kind' => $on ? null : $k]) }}" aria-current="{{ $on ? 'true' : 'false' }}">{{ $model['kindLabels'][$k] ?? ucfirst($k) }}</a> <span class="db-news-count">{{ number_format($n) }}</span></li>
					@endforeach
				</ul>
				@if ($notRead)
					<div class="db-news-gap"><strong>Not in this feed</strong>
						@foreach ($notRead as $line)<div>{{ $line }}</div>@endforeach
					</div>
				@endif
				<p class="db-news-foot">Follow a newsroom from its page to get its news in <a href="{{ route('news.myfeed') }}">your feed</a>.</p>
			</aside>
			<main aria-label="News">
				<p class="db-news-foot mt-0">{{ number_format(count($model['rows'])) }} {{ count($model['rows']) === 1 ? 'release' : 'releases' }}{{ $f['following'] ? ' from what you follow' : '' }} · <a href="{{ \App\Custom\NewsPage::href('news.all', []) }}">clear all filters</a></p>
				@php $day = null; @endphp
				@forelse ($model['rows'] as $it)
					@if ($it['date'] !== $day)
						@if ($day !== null)</div>@endif
						@php $day = $it['date']; @endphp
						<h2 class="db-news-sub">{{ \App\Custom\DateText::date($day) }}</h2>
						<div class="db-news-list mb-2">
					@endif
					@include('news.partials.release', ['it' => $it, 'kindLabels' => $model['kindLabels']])
				@empty
					<div class="db-news-empty">@if ($f['following'])Nothing from what you follow in the last {{ $cityNews['days'] }} days. <a href="{{ route('my.following', ['tab' => 'find']) }}">Follow an agency or a newsroom</a>.@else No release matches these filters.@endif</div>
				@endforelse
				@if ($day !== null)</div>@endif
				<p class="db-news-foot">From the {{ $cityNews['newsrooms'] }} City newsrooms Databook reads; a release several newsrooms posted is listed once. Community boards&rsquo; meetings are on the <a href="{{ route('news.calendar') }}">Calendar</a>.</p>
			</main>
		</div>
	@endif
</div></div>
@endsection
