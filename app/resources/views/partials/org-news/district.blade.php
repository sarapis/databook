{{-- A community district's board, coming up (docs/PROJECT-NEWS-PLAN.md §7): the board's next meetings as date
     cards, above the district's tabs. Only for a community district whose board posts an events calendar Databook
     reads (App\Custom\OrgNews::boardOf, ::has); the payload is the board's own (/oce/org-news/{id}). Fails soft:
     an api outage removes the band, never the page. Expects $type, $id. --}}
@php
    $dnBoard = $type === 'cd' ? \App\Custom\OrgNews::boardOf($id) : null;
    $dnNews = $dnBoard && \App\Custom\OrgNews::has($dnBoard['id']) ? \App\Custom\OrgNews::get($dnBoard['id']) : null;
    $dnCalendar = $dnNews && collect($dnNews['sources'])->contains(fn ($s) => ($s['kind'] ?? '') === 'meeting');
    $dnAhead = $dnCalendar ? array_slice($dnNews['ahead'], 0, 6) : [];
@endphp
@if ($dnCalendar)
    <div class="container my-3" id="district-board-news">
        <x-db.section-head :title="$dnBoard['shown_name'] . ': coming up'" icon="calendar-event"
            :more="\App\Custom\OrgNews::tabUrl($dnBoard)" more-label="All its meetings and documents">
            <x-slot:aside><span class="briefing-date">From the board&rsquo;s own calendar</span></x-slot:aside>
        </x-db.section-head>
        @if ($dnAhead)
            <div class="db-news-cal">
                @foreach ($dnAhead as $it) @include('partials.org-news.meeting', ['it' => $it]) @endforeach
            </div>
        @else
            <div class="db-news-empty">The board has posted no meetings for the next {{ $dnNews['ahead_days'] }} days.</div>
        @endif
        <div class="db-news-foot"><i class="bi bi-bell" aria-hidden="true"></i>
            <a href="{{ route('orgProfile', ['id' => $dnBoard['id'], 'orgslug' => \Illuminate\Support\Str::slug($dnBoard['name'], '-') ?: 'org']) }}">Follow {{ $dnBoard['shown_name'] }}</a>
            on its page to get new meetings and agendas in your Databook feed and weekly email.</div>
    </div>
@endif
