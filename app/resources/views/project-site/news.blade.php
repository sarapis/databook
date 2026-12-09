@extends('project-site.layout')
@section('ps-content')
{{-- News (docs/PROJECT-NEWS-PLAN.md): what this project's site published, and what Databook saw in the City's data on
     the things the project follows (ProjectSite::newsFor; modules/projectfeed). A failed read says so, never "nothing". --}}
<h1>News</h1>
<p class="db-page-lead">What this project published, what Databook saw change in the City's data on what the project follows, and City press releases about it, newest first.@if($news) The last {{ $news['days'] }} days.@endif</p>
@if($news === null)
    <x-db.alert tone="warning">The news could not be read just now. Try again in a few minutes.</x-db.alert>
@else
    @if($news['subjects'] || $news['sources'])
        <details class="ps-news-subjects mb-3">
            <summary>What this feed follows ({{ count($news['subjects']) + count($news['sources']) }})</summary>
            <ul class="mt-2 mb-0">@foreach($news['subjects'] as $s)<li>{{ $s['label'] }} <span class="ps-muted">· {{ \App\Custom\Feed::FOLLOW_LABELS[$s['kind']] ?? $s['kind'] }}</span></li>@endforeach
                @foreach($news['sources'] as $s)<li>@if(!empty($s['home']))<a href="{{ $s['home'] }}" rel="noopener">{{ $s['name'] }}</a>@else{{ $s['name'] }}@endif <span class="ps-muted">· {{ $s['assigned'] ? 'press releases, every one' : 'press releases that name what the project follows' }}</span></li>@endforeach</ul>
            <p class="ps-muted small mt-2 mb-0">Databook checks the City's data each morning and the City's newsrooms every few hours. Following this project (signed in, or by email) puts this news in your Databook email.</p>
        </details>
    @endif
    @if($news['problems'])
        <x-db.alert tone="warning">Shown to this site's managers: {{ count($news['problems']) }} of the news settings in the site's config could not be read: {{ implode('; ', $news['problems']) }}.</x-db.alert>
    @endif
    @forelse($news['items'] as $u)
        @include('project-site._news-item', ['u' => $u])
    @empty
        <x-db.empty>Nothing new in the last {{ $news['days'] }} days.</x-db.empty>
    @endforelse
    @if($news['pages'] > 1)
        <nav class="d-flex gap-2 mt-3" aria-label="Pages of news">
            @if($news['page'] > 1)<a class="db-btn db-btn-outline db-btn-sm" href="{{ route('project-site.news', ['project' => $site['slug'], 'page' => $news['page'] - 1]) }}">Newer</a>@endif
            <span class="ps-muted align-self-center">Page {{ $news['page'] }} of {{ $news['pages'] }}</span>
            @if($news['page'] < $news['pages'])<a class="db-btn db-btn-outline db-btn-sm" href="{{ route('project-site.news', ['project' => $site['slug'], 'page' => $news['page'] + 1]) }}">Older</a>@endif
        </nav>
    @endif
@endif
@endsection
