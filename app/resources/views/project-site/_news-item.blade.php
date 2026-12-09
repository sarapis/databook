{{-- One news item (docs/PROJECT-NEWS-PLAN.md): the /my Feed's item (App\Custom\Feed::tidy) drawn for a project site.
     Its mark comes from the payload's `provenance` (modules/follows.event_provenance), never from the view:
       project  the project's own site (a post, decision, question, page, task): "This project", no data mark;
       city     one City record as the City published it: no mark (City-published data takes none), its City source;
       derived  Databook counted City records: the Calculated mark.
     A City newsroom item (event city_news, modules/citynews) is City-published too: its headline, its publisher, and
     the publisher's OWN summary, word for word, linking the release. --}}
@php
    $day = $u['occurred_on'] ?? null;
    $seen = substr((string) ($u['created_at'] ?? ''), 0, 10);
    // A date ahead (an exam's application window) is the record's own date; the line still sorts by when Databook saw it.
    $when = $day ?: $seen;
@endphp
<div class="ps-event ps-news-item" data-news-kind="{{ $u['feed_kind'] }}" data-news-provenance="{{ $u['provenance'] ?? 'city' }}">
    <div class="ps-event-head">
        <span class="ps-event-type"><i class="bi {{ $u['icon'] }}" aria-hidden="true"></i> {{ ucfirst($u['noun']) }}</span>
        @if($when)<span class="ps-muted">{{ \App\Custom\DateText::date($when) }}</span>@endif
        @if(($u['provenance'] ?? '') === 'project')
            <x-db.badge>This project</x-db.badge>
        @elseif(($u['provenance'] ?? '') === 'derived')
            <x-db.provenance-mark tier="derived" compact><p class="mb-0">Added up by Databook from the City's records{{ !empty($u['source_url']) ? ', from the source linked here' : '' }}. Each record counted is the City's, as published.</p></x-db.provenance-mark>
        @endif
        @if(!empty($u['label']) && ($u['provenance'] ?? '') !== 'project')<span class="ps-muted">· {{ $u['label'] }}</span>@endif
    </div>
    @if(!empty($u['week']))
        <ul class="ps-news-lines mb-1">@foreach($u['lines'] as $line)<li>{{ $line }}</li>@endforeach</ul>
    @else
        <p class="ps-news-text mb-1">{{ $u['text'] }}</p>
    @endif
    @if(!empty($u['summary']))<p class="ps-news-summary ps-muted small mb-1">{{ $u['summary'] }}</p>@endif
    @if($u['href'] || !empty($u['source_url']))
        <p class="ps-event-meta mb-0">
            @if($u['href'])<a href="{{ $u['href'] }}">{{ $u['verb'] }} <span aria-hidden="true">&rarr;</span></a>@endif
            @if(!empty($u['source_url']) && $u['source_url'] !== $u['href'])<a class="ps-muted ms-2" href="{{ $u['source_url'] }}" rel="noopener">City source</a>@endif
        </p>
    @endif
</div>
