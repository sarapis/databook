{{-- The About page's band of an org's own news (docs/PROJECT-NEWS-PLAN.md §7): the 3 newest items, and for an org
     that posts meetings (a community board) the next 3 meetings beside them. Only for an org whose news Databook
     reads (Organizations::orgAbout passes $orgNews only then); the full list is the News tab.
     Expects $org, $orgNews (citynews.org_payload, or null when the api could not answer). --}}
@php
    $isBoard = \App\Custom\OrgNews::isBoard($org);
    $tabUrl = \App\Custom\OrgNews::tabUrl($org);
    $ahead = array_slice($orgNews['ahead'] ?? [], 0, 3);
    $recent = array_slice($orgNews['items'] ?? [], 0, 3);
@endphp
<div class="mb-5" id="org-news">
    <x-db.section-head :title="$isBoard ? 'Meetings and documents' : 'Latest news'" :icon="$isBoard ? 'calendar-event' : 'newspaper'"
        :more="$tabUrl" :more-label="$isBoard ? 'All meetings and documents' : 'All news'" />
    @if ($orgNews === null)
        <div class="db-news-empty">This organization&rsquo;s news is briefly unavailable. <a href="{{ $tabUrl }}">Try its {{ \App\Custom\OrgNews::tabLabel($org) }} tab</a>.</div>
    @else
        <div class="row g-3">
            @if ($ahead)
                <div class="col-lg-6">
                    <div class="db-news-sub mt-0">Coming up</div>
                    <div class="db-news-list">
                        @foreach ($ahead as $it) @include('partials.org-news.meeting', ['it' => $it]) @endforeach
                    </div>
                </div>
            @endif
            <div class="{{ $ahead ? 'col-lg-6' : 'col-12' }}">
                @if ($ahead)<div class="db-news-sub mt-0">Recently posted</div>@endif
                <div class="db-news-list">
                    @forelse ($recent as $it)
                        @include('partials.org-news.item', ['it' => $it, 'cut' => 160])
                    @empty
                        <div class="db-news-row"><div class="db-news-meta">Nothing posted in the last {{ $orgNews['days'] }} days</div></div>
                    @endforelse
                </div>
            </div>
        </div>
        <div class="db-news-foot">
            In its own words, from its own website, read {{ \App\Custom\OrgNews::bandCadence($orgNews['sources']) }}.
            Follow this organization to get {{ $isBoard ? 'new meetings and documents' : 'its news' }} in your Databook feed and weekly email.
        </div>
    @endif
</div>
