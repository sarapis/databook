{{-- One calendar event (newscalendar.calendar's item): its time, what kind it is, its title to the source, who holds
     it (a joint Council hearing names every committee; a board links to its profile), and whether it is deferred or
     cancelled. Pass `e`. --}}
@php
    $kindLabel = ['council' => 'Council hearing', 'city-record' => 'City Record', 'board' => 'Board meeting'][$e['kind']] ?? '';
    $whoHref = $e['kind'] === 'board' ? \App\Custom\NewsPage::orgHref($e['org_id'] ?? null, $e['who']) : null;
@endphp
<div class="db-news-event @if ($e['deferred'] || $e['cancelled']) is-cancelled @endif">
    <div class="db-news-event-time">{{ $e['time'] ?: 'All day' }}</div>
    <div>
        <div class="db-news-meta"><span class="db-news-kind is-{{ $e['kind'] }}">{{ $kindLabel }}</span>
            @if ($whoHref)<a href="{{ $whoHref }}">{{ $e['who'] }}</a>@else{{ $e['who'] }}@endif
            @if (!empty($e['also']))<span class="db-citynews-also"> · also filed by {{ implode(', ', $e['also']) }}</span>@endif
            @if ($e['deferred']) · <span class="db-news-cancelled">Deferred</span>@elseif ($e['cancelled']) · <span class="db-news-cancelled">Cancelled</span>@endif
        </div>
        <h3 class="db-news-title db-news-title-sm">@if ($e['url'])<a href="{{ $e['url'] }}" rel="nofollow">{{ $e['title'] }}</a>@else{{ $e['title'] }}@endif</h3>
    </div>
</div>
