{{-- News from the City, on the home page (docs/PROJECT-NEWS-PLAN.md §7): every City newsroom's releases of the last
     two weeks, never a community board's (boards post most of the volume; their meetings are counted in one line and
     live on each board's profile and its district's page). The api picks the rows (citynews.city_payload: "All" is the
     newest few, at most two from one newsroom; each chip its group's newest few; a release several newsrooms posted
     is one row, "also posted by" the others), so this view computes nothing. Each release links to its publisher's
     page, in the publisher's own words: City data, no provenance mark.
     Expects $cityNews (the payload, or null when the api has none: the section is then left out). --}}
@if ($cityNews && $cityNews['items'])
    <div class="db-citynews mb-4" id="city-news">
        <x-db.section-head title="News from the City" icon="newspaper">
            <x-slot:aside><span class="briefing-date">This week: {{ $cityNews['week']['items'] }} releases from {{ $cityNews['week']['newsrooms'] }} of {{ $cityNews['week']['of'] }} City newsrooms</span></x-slot:aside>
        </x-db.section-head>
        <div class="db-news-chips" role="group" aria-label="Show news from">
            <button type="button" aria-pressed="true" data-grp="">All</button>
            @foreach ($cityNews['groups'] as $g)
                @if ($g['count'])<button type="button" aria-pressed="false" data-grp="{{ $g['key'] }}">{{ $g['label'] }} <span class="opacity-75">{{ number_format($g['count']) }}</span></button>@endif
            @endforeach
        </div>
        <div class="db-citynews-grid" id="cityNewsGrid">
            @foreach ($cityNews['items'] as $it)
                <article class="db-citynews-row" data-grp="{{ $it['group'] }}" data-all="{{ $it['all'] ? 1 : 0 }}" @unless ($it['all']) hidden @endunless>
                    <div class="db-news-meta">
                        @if ($it['org_id'])<a href="{{ route('orgSection', ['id' => $it['org_id'], 'orgslug' => \Illuminate\Support\Str::slug($it['org_name'], '-') ?: 'org', 'section' => 'news']) }}">{{ $it['publisher'] }}</a>@else{{ $it['publisher'] }}@endif
                        · {{ \App\Custom\DateText::date($it['date']) }}
                        @if ($it['also'])<span class="db-citynews-also"> · also posted by {{ implode(', ', $it['also']) }}</span>@endif
                    </div>
                    <h3 class="db-news-title"><a href="{{ $it['url'] }}" rel="nofollow">{{ $it['title'] }}</a></h3>
                    @if ($it['summary'])<p class="db-news-summary db-citynews-summary">{{ $it['summary'] }}</p>@endif
                </article>
            @endforeach
        </div>
        <div class="db-news-foot d-flex flex-wrap justify-content-between gap-2">
            <span>Each release comes from the city. We have not changed its headline, date or summary.</span>
            <span><a href="{{ route('orgsAgencies') }}"><i class="bi bi-bell" aria-hidden="true"></i> Follow an agency&rsquo;s news</a> on its page · <a href="{{ route('news') }}">All City news <i class="bi bi-arrow-right" aria-hidden="true"></i></a></span>
        </div>
    </div>
    <script>
    (function () {
        var chips = document.querySelectorAll('#city-news .db-news-chips button'), rows = document.querySelectorAll('#cityNewsGrid .db-citynews-row');
        chips.forEach(function (b) { b.addEventListener('click', function () {
            chips.forEach(function (c) { c.setAttribute('aria-pressed', c === b ? 'true' : 'false'); });
            rows.forEach(function (r) { r.hidden = b.dataset.grp ? r.dataset.grp !== b.dataset.grp : r.dataset.all !== '1'; });
        }); });
    })();
    </script>
@endif
