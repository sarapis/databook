{{-- One item of an org's news (partials/org-news/*): kind and date, the publisher's headline linked to its own
     page, its own summary where it gave one. Expects $it (citynews.org_payload's item) and optional $cut. --}}
@php
    $kindIcon = ['news' => 'newspaper', 'meeting' => 'calendar-event', 'document' => 'file-earmark-text'][$it['kind']] ?? 'newspaper';
    $kindLabel = ['news' => 'News', 'meeting' => 'Meeting', 'document' => 'Document'][$it['kind']] ?? 'News';
@endphp
<div class="db-news-row" data-k="{{ $it['kind'] }}"><div>
    <div class="db-news-meta"><i class="bi bi-{{ $kindIcon }}" aria-hidden="true"></i>{{ $kindLabel }} · {{ \App\Custom\DateText::date($it['date']) }}</div>
    <h3 class="db-news-title"><a href="{{ $it['url'] }}" rel="nofollow">{{ $it['title'] }}</a></h3>
    @if (!empty($it['summary']))<p class="db-news-summary">{{ \Illuminate\Support\Str::limit($it['summary'], $cut ?? 180) }}</p>@endif
</div></div>
