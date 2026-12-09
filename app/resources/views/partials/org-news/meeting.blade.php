{{-- One meeting ahead (partials/org-news/*): a date block, the time beside the kind, the board's own words for the
     name. A cancelled meeting stays listed, marked. Expects $it (citynews.org_payload's item). --}}
@php $d = \Carbon\Carbon::parse($it['date']); @endphp
<div class="db-news-row @if ($it['cancelled']) is-cancelled @endif" data-k="meeting">
    <div class="db-news-date" aria-hidden="true"><div class="m">{{ $d->format('M') }}</div><div class="d">{{ $d->format('j') }}</div><div class="w">{{ $d->format('D') }}</div></div>
    <div>
        <div class="db-news-meta"><i class="bi bi-calendar-event" aria-hidden="true"></i><span class="visually-hidden">{{ \App\Custom\DateText::date($it['date']) }}, </span>Meeting{{ $it['time'] ? ' · ' . $it['time'] : '' }}@if ($it['cancelled']) · <span class="db-news-cancelled">Cancelled</span>@endif</div>
        <h3 class="db-news-title"><a href="{{ $it['url'] }}" rel="nofollow">{{ $it['title'] }}</a></h3>
    </div>
</div>
