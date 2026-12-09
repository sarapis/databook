@extends('project-site.layout')
@section('ps-content')
{{-- The tagline left the frame's band (2026-10-13: every page's band is the same height);
     a Home the site serves itself says it here. --}}
@if(!empty($site['tagline']) && empty($site['preview']))<p class="db-page-lead">{{ $site['tagline'] }}</p>@endif
@include('project-site._task-notices', ['notices' => $taskNotices ?? null])
@if(!empty($site['preview']))
<h2 class="h4 mt-2">Documents</h2>
<ul class="ps-list">
    @foreach($documents as $d)
        <li>
            <a href="{{ \App\Http\Controllers\ProjectSite::docUrl($site, $d['slug']) }}">{{ $d['title'] }}</a>
            @if(!empty($d['sample']))<x-db.badge tone="warning">Sample</x-db.badge>@endif
        </li>
    @endforeach
</ul>
<h2 class="h5 mt-4">Also in this version</h2>
<ul class="ps-list">
    <li><a href="{{ \App\Http\Controllers\ProjectSite::docUrl($site, 'start') }}">Help</a></li>
    @foreach($decisions as $d)
        <li><a href="{{ \App\Http\Controllers\ProjectSite::docUrl($site, $d['slug']) }}">{{ $d['title'] }}</a> <span class="ps-muted">{{ \App\Custom\DateText::date($d['date'] ?? null) ?? '' }}</span></li>
    @endforeach
</ul>
@else
@php $plan = \App\Http\Controllers\ProjectSite::homePlan($site, $frame ?? null); @endphp
@if($plan)
{{-- Home as the project plans it (project.home_plan; ProjectSite::homePlan): what it measured, who
     it is for, what it found, what it recommends, and how to help. Every figure is the text a
     document marks for it, checked against the project's measurements when it was published. --}}
@if(($frame['waiting'] ?? 0) > 0)
    <x-db.card hoverable :href="route('project-site.questions', ['project' => $frame['slug'], 'waiting' => 1])" class="mb-3 ps-waiting">
        <div class="db-card-title"><x-db.icon name="question-circle" class="me-2" /> {{ $frame['waiting'] }} {{ \Illuminate\Support\Str::plural('question', $frame['waiting']) }} waiting on you</div>
        <p class="mb-0 ps-muted">Asked of a group you are in, and not answered by you since.</p>
    </x-db.card>
@endif
@if($plan['figures'])
    <section class="ps-figures mt-3" aria-label="In figures">
        @foreach($plan['figures'] as $fig)
            <div class="ps-figure">
                <div class="ps-figure-value">{{ $fig['value'] }}{{ $fig['suffix'] }}</div>
                <div class="ps-figure-label">{{ $fig['label'] }}</div>
                @if($fig['link'])<a class="ps-figure-link" href="{{ $fig['link']['href'] }}">{{ $fig['link']['title'] }} <span aria-hidden="true">&rarr;</span></a>@endif
            </div>
        @endforeach
    </section>
    <p class="ps-muted small mt-1 mb-0">Each figure is stated in one of this site's documents and checked against the City's data when the site is published.</p>
@endif
@if($plan['audiences'])
    <section class="ps-start mt-4" aria-labelledby="ps-start-h">
        <h2 class="h4" id="ps-start-h">Start here</h2>
        <div class="ps-start-grid">
            @foreach($plan['audiences'] as $aud)
                <div class="ps-start-card">
                    <h3 class="ps-start-who">{{ $aud['who'] }}</h3>
                    <ul class="ps-start-links">
                        @foreach($aud['links'] as $l)
                            <li><a href="{{ $l['href'] }}">{{ $l['title'] }}</a>@if($l['external']) <i class="bi bi-box-arrow-up-right" aria-hidden="true" title="On Databook, outside this site"></i>@endif</li>
                        @endforeach
                    </ul>
                </div>
            @endforeach
        </div>
    </section>
@endif
@if(!empty($found))
    <section class="ps-found mt-4" aria-labelledby="ps-found-h">
        <h2 class="h4" id="ps-found-h">What it has found so far</h2>
        <div class="db-prose ps-prose">{!! $found !!}</div>
        <p class="small mb-0"><a href="{{ route('project-site.about', ['project' => $frame['slug']]) }}#method">How the analysis is built, and what it cannot tell you</a></p>
    </section>
@endif
@if($plan['preview'])
    <section class="ps-preview mt-4" aria-labelledby="ps-preview-h">
        <h2 class="h4" id="ps-preview-h">What it recommends</h2>
        @if($plan['preview']['lead'])<div class="db-prose ps-prose">{!! $plan['preview']['lead'] !!}</div>@endif
        @if($plan['preview']['sections'])
            <ul class="ps-preview-sections">
                @foreach($plan['preview']['sections'] as $sec)<li><a href="{{ $sec['href'] }}">{{ $sec['title'] }}</a></li>@endforeach
            </ul>
        @endif
        <a href="{{ $plan['preview']['href'] }}">All of {{ $plan['preview']['title'] }} <span aria-hidden="true">&rarr;</span></a>
    </section>
@endif
<section class="ps-help mt-4" aria-labelledby="ps-help-h">
    <h2 class="h4" id="ps-help-h">Help answer</h2>
    <p class="mb-2">{{ $plan['open'] }} open {{ \Illuminate\Support\Str::plural('question', $plan['open']) }} need people who know the system: HR staff, employees, researchers and advocates.</p>
    <div class="d-flex flex-wrap gap-2">
        <x-db.button :href="route('project-site.questions', ['project' => $frame['slug']])">Answer the open questions</x-db.button>
        <x-db.button variant="outline" :href="route('project-site.get-involved', ['project' => $frame['slug']])">Get involved</x-db.button>
    </div>
</section>
@else
{{-- The site's own cards (project-site/_home-cards); a project whose Home is an
     artifact shows them after it instead (decision 25). --}}
@if(!empty($found))
    {{-- About's "What it has found so far" (ProjectSite::foundSection), so Home says what
         the project found before how it works. --}}
    <section class="ps-found mt-3" aria-labelledby="ps-found-h">
        <h2 class="h4" id="ps-found-h">What it has found so far</h2>
        <div class="db-prose ps-prose">{!! $found !!}</div>
        <p class="small mb-0"><a href="{{ route('project-site.about', ['project' => $frame['slug']]) }}#method">How the analysis is built, and what it cannot tell you</a></p>
    </section>
@endif
@include('project-site._home-cards', ['f' => $frame])
@endif
@endif
@include('project-site._home-news', ['f' => $frame])
@include('project-site._home-updates', ['f' => $frame])
@endsection
