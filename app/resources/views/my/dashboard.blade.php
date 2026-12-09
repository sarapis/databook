@extends('layouts.workspace')

@section('content')
{{-- /my, the Feed (owner, 2026-12-01; docs/WORKSPACE-PLAN.md §2, FOLLOWING-EXPANSION-PLAN §11 Phase 1
     step 5; canvas boards 0 and 0b): the Feed replaces the Dashboard. Your projects, Do next and Recent
     activity sit in a right column, ONLY for someone who has them (owner, 2026-12-01: option B), with an
     admin's to-dos at its top for admins only. The volunteer question waits for About Me (Phase 2).
     Places is its own tab. Every row is built by MyDashboard from the api. The small map (WORKSPACE-PLAN §2; it was
     /my/updates' until 2026-12-03) heads the right column when an update shown has a place or the person has a Home
     with a point: numbered pins, Home and its near circle; hovering or tabbing to an update lights its pin, a pin
     scrolls to its update, Expand opens /my/map with this feed's filters. The column sticks while the feed scrolls.
     Below 1200px there is no small map (re-review 2026-12-04, N1: it pushed the first update 674px down at 375): a
     "Map" link beside Filter opens /my/map, Board 10's page.
     Design review 2026-12-03 (M1, Board 1): the right column is the board's rail for everyone: the map, Tasks, Your
     projects (compact: no big Start cards), Do next, Your home (it was a full-width band under the feed), Your
     contributions and About Me; three columns from 1200px. The H1 is the board's "Your feed" (m2).
     Re-review 2026-12-04 (N8): Your projects is a name, a standing and, for a Manager, Manage site · Members; Your
     contributions is a line of counts; About Me is a line of three links; on a phone the cards give way to Board 8's
     short "Your workspace" list. --}}
<x-db.workspace section="dashboard" width="1240px">
    <h1 class="db-my-welcome mb-0">Your feed</h1>
    <p class="db-my-muted mb-3">Welcome back, {{ $firstName }}</p>

    @if (session('my_ok'))<x-db.alert tone="success" class="mt-3">{{ session('my_ok') }}</x-db.alert>@endif
    @if (session('my_error'))<x-db.alert tone="danger" class="mt-3">{{ session('my_error') }}</x-db.alert>@endif

    @php
        $pending = $pending ?? false;
        $cardsOn = !$pending && \App\Http\Controllers\MyDashboard::FEED_CARDS;
        $cards = $cardsOn ? ($cards ?? []) : [];
        $doNext = $cardsOn ? ($doNext ?? []) : [];
        $activity = $cardsOn ? ($activity ?? []) : [];
        $contributionTotals = $cardsOn ? ($contributionTotals ?? null) : null;
        $followCount = is_array($follows ?? null) ? count($follows) : null;
        $tasksWaiting = $tasksWaiting ?? null;
        $tasksLine = $tasksWaiting === null ? 'What is waiting on you'
            : ($tasksWaiting === 0 ? 'Nothing waiting on you' : number_format($tasksWaiting) . ' ' . ($tasksWaiting === 1 ? 'task' : 'tasks') . ' waiting on you');
    @endphp
    @php $mapFeedUrl = $feed ? route('my.dashboard', array_filter(['show' => $feed['show'], 'from' => $feed['fromValues'], 'kinds' => $feed['kinds'],
        'page' => $feed['page']], fn ($v) => $v !== [] && $v !== 'all' && $v !== 1), false) : '/my'; @endphp
    <div class="db-my-layout">
    <div class="db-my-main">
    @include('my.partials.feed')
    {{-- The volunteer question waits for About Me (owner, 2026-12-01; WORKSPACE-PLAN §6). --}}
    </div>
    <div class="db-my-right{{ $map ? ' has-map' : '' }}">
    @if ($map)
        <section class="db-feed-mapside" aria-label="Your updates on the map">
            <div class="db-feed-mapcard">
                <div class="db-feed-map" id="feedMap" role="region" aria-label="Map of the updates shown{{ $map['home'] ? ' and ' . $map['home']['name'] : '' }}"></div>
                <div class="db-feed-mapfoot">
                    <span class="db-my-muted">{{ count($map['pins']) }} of {{ $map['total'] }} shown {{ count($map['pins']) === 1 ? 'has' : 'have' }} a place</span>
                    <a class="db-btn db-btn-outline db-btn-sm" href="{{ route('my.map', ['from' => $mapFeedUrl, 'fromt' => 'your feed']) }}"><i class="bi bi-arrows-fullscreen" aria-hidden="true"></i> Expand</a>
                </div>
            </div>
        </section>
    @endif
    <aside class="db-my-side db-my-rail" aria-label="Your work on Databook">
        @if (!empty($adminTodos))
            {{-- An admin's to-dos (WorkspaceHub::adminTodos), admins only (owner, 2026-12-01). --}}
            <section class="db-my-railcard" aria-labelledby="rail-todo">
                <h2 id="rail-todo">To do</h2>
                <ul>@foreach ($adminTodos as $t)<li><a href="{{ $t['href'] }}">{{ $t['label'] }}</a></li>@endforeach</ul>
            </section>
        @endif
        @if (!empty($unavailable))
            <p class="db-my-muted mb-0">Some of your numbers could not be loaded just now.</p>
        @endif
        {{-- Tasks (Board 1, "5 tasks waiting on you"; owner, 2026-12-04): the count the Workspace row shows, from its one
             owner, TasksCount (what /my/tasks lists under Waiting on you). Unknown, it says where to look instead. --}}
        <section class="db-my-railcard d-none d-md-block" aria-labelledby="rail-tasks">
            <h2 id="rail-tasks">Tasks</h2>
            <p><a href="{{ route('my.tasks') }}">{{ $tasksLine }} <span aria-hidden="true">&rarr;</span></a></p>
        </section>
        @if ($cards)
            {{-- Your projects (Board 1): each project, the person's standing, its tasks with their counts, and for a Manager
                 Manage site · Members. A newcomer gets each project's first task instead (its purpose is on its page). --}}
            <section class="db-my-railcard d-none d-md-block" aria-labelledby="rail-projects">
                <h2 id="rail-projects">Your projects</h2>
                @if (!empty($newcomer))<p class="db-my-muted">Pick a project to start. A reviewer checks what you send before it is published.</p>@endif
                <ul>
                    @foreach ($cards as $c)
                        <li id="project-{{ $c['slug'] }}">
                            <a class="fw-semibold" href="{{ $c['href'] }}">{{ $c['label'] }}</a>
                            @if (!empty($c['standing']))<x-db.badge :tone="in_array($c['standing'], ['Manager', 'Project admin'], true) ? 'reviewed' : 'neutral'">{{ $c['standing'] }}</x-db.badge>@endif
                            @if (!empty($c['manage']))
                                <span class="d-block">@foreach ($c['manage'] as $i => $m)@if ($i > 0) <span aria-hidden="true">·</span> @endif<a href="{{ $m['href'] }}">{{ $m['label'] }}<span class="visually-hidden">, {{ $c['label'] }}</span></a>@endforeach</span>
                            @endif
                            @foreach (!empty($newcomer) ? array_filter([$c['start'] ?? null]) : ($c['rows'] ?? []) as $r)
                                <span class="d-block">{{ $r['label'] }}@if ($r['count'] !== null) <span class="db-my-muted">· {{ $r['count'] }}</span>@endif
                                    · <a href="{{ $r['start'] }}">Start<span class="visually-hidden"> {{ $r['label'] }}</span></a></span>
                            @endforeach
                            @if (!empty($c['moderation']))
                                <span class="d-block"><a href="{{ $c['moderation']['href'] }}">To moderate</a>@if ($c['moderation']['text'] !== null) <span class="db-my-muted">· {{ $c['moderation']['text'] }}</span>@endif</span>
                            @endif
                        </li>
                    @endforeach
                </ul>
            </section>
        @endif
        @if ($doNext)
            <section class="db-my-railcard d-none d-md-block" aria-labelledby="rail-next">
                <h2 id="rail-next">Do next</h2>
                <ul>
                    @foreach ($doNext as $n)
                        <li><a href="{{ $n['href'] }}">{{ $n['title'] }}</a> <span class="db-my-muted d-block">{{ $n['meta'] }}
                            · <a href="{{ $n['href'] }}" aria-label="{{ $n['verb'] }}: {{ $n['title'] }}">{{ $n['verb'] }}</a></span></li>
                    @endforeach
                </ul>
            </section>
        @endif
        {{-- Your home (it was a full-width band under the feed until the design review, M1). --}}
        <section class="db-my-railcard db-feed-place d-none d-md-block" aria-labelledby="your-place">
            @include('my.partials.where-i-live')
        </section>
        {{-- Your contributions in counts, all time (Board 1): the api's one count, the line the Contributions page
             also prints (App\Custom\ContributionTotals). --}}
        <section class="db-my-railcard d-none d-md-block" aria-labelledby="rail-contributions">
            <h2 id="rail-contributions">Your contributions</h2>
            @if ($contributionTotals)
                <p>{{ implode(' · ', $contributionTotals) }}</p>
            @else
                <p class="db-my-muted">What you send to Databook, and where each stands.</p>
            @endif
            <p><a href="{{ route('my.contributions') }}">All your contributions <span aria-hidden="true">&rarr;</span></a></p>
        </section>
        {{-- About Me · Account · Your AI tools (Board 1): the three pages about the person, one line of links. --}}
        <nav class="db-my-railcard d-none d-md-block" aria-label="About you">
            <p><a href="{{ route('my.about') }}">About Me</a> <span aria-hidden="true">·</span>
                <a href="{{ route('identity.account') }}">Account</a> <span aria-hidden="true">·</span>
                <a href="{{ route('my.ai-tools') }}">Your AI tools</a></p>
        </nav>
        {{-- A phone (Board 8): the cards give way to a short list of the workspace's pages, each with a line on what is there. --}}
        <nav class="db-my-workspace d-md-none" aria-labelledby="rail-workspace">
            <h2 id="rail-workspace" class="db-my-section">Your workspace</h2>
            <ul class="db-my-card db-my-list">
                <li class="db-my-row"><a href="{{ route('my.tasks') }}">Tasks</a> <span class="db-my-muted d-block">{{ $tasksLine }}</span></li>
                <li class="db-my-row"><a href="{{ route('my.following') }}">Manage what you follow</a>@if ($followCount !== null) <span class="db-my-muted d-block">{{ number_format($followCount) }} {{ $followCount === 1 ? 'thing' : 'things' }}</span>@endif</li>
                <li class="db-my-row"><a href="{{ route('my.places') }}">Places</a> <span class="db-my-muted d-block">Your home and the places you follow</span></li>
                <li class="db-my-row"><a href="{{ route('my.work') }}">Work</a> <span class="db-my-muted d-block">Your job, the titles you want, your business</span></li>
                <li class="db-my-row"><a href="{{ route('my.contributions') }}">Contributions</a>@if ($contributionTotals) <span class="db-my-muted d-block">{{ implode(' · ', $contributionTotals) }}</span>@endif</li>
                <li class="db-my-row"><span><a href="{{ route('my.about') }}">About Me</a> <span aria-hidden="true">·</span> <a href="{{ route('identity.account') }}">Account</a> <span aria-hidden="true">·</span> <a href="{{ route('my.ai-tools') }}">Your AI tools</a></span></li>
            </ul>
        </nav>
    </aside>
    </div>
    </div>
</x-db.workspace>
@endsection

@section('scripts')
<script>
// From (Feed::build): a group's box ticks or unticks all its kinds; unticking a kind unticks its group. On a wide screen
// each change reloads; in the phone's sheet (Board 9; re-review 2026-12-04, N7) nothing reloads until "Show N updates",
// which counts what the ticks would show of this page's updates (Feed::build's facets, read by the server's own rules).
document.addEventListener('DOMContentLoaded', function () {
    var form = document.getElementById('feedFilters');
    if (!form) { return; }
    var phone = window.matchMedia('(max-width: 767.98px)');
    var facets = @json($feed['facets'] ?? []);
    var showBtn = document.getElementById('feedSheetShow');
    function ticked(name) {
        return Array.prototype.map.call(form.querySelectorAll('input[name="' + name + '"]:checked'), function (i) { return i.value; });
    }
    function count() {
        if (!showBtn) { return; }
        var show = (form.querySelector('input[name="show"]:checked') || {}).value || 'all', from = ticked('from[]'), kinds = ticked('kinds[]');
        var n = facets.filter(function (u) {
            if (show === 'new' && !u.n) { return false; }
            if (from.length && from.indexOf(u.k) === -1 && !(u.g && from.indexOf(u.g) >= 0) && !(u.f && from.indexOf('f' + u.f) >= 0)
                && !(u.p && u.p.some(function (p) { return from.indexOf('p' + p) >= 0; })) && !(u.o && from.indexOf('other-' + u.k) >= 0)) { return false; }
            return !kinds.length || kinds.indexOf(u.t) >= 0;
        }).length;
        showBtn.textContent = 'Show ' + n.toLocaleString('en-US') + (n === 1 ? ' update' : ' updates');
    }
    function changed() { if (phone.matches) { count(); } else { form.submit(); } }
    form.querySelectorAll('[data-feed-group]').forEach(function (g) {
        var kids = form.querySelectorAll('[data-feed-in="' + g.getAttribute('data-feed-group') + '"]');
        var some = Array.prototype.some.call(kids, function (k) { return k.checked; });
        if (!g.checked && some) { g.indeterminate = true; }
        g.addEventListener('change', function () { kids.forEach(function (k) { k.checked = g.checked; }); changed(); });
        kids.forEach(function (k) { k.addEventListener('change', function () { if (!k.checked) { g.checked = false; } changed(); }); });
    });
    form.querySelectorAll('input[name="show"]').forEach(function (r) { r.addEventListener('change', changed); });
    form.querySelectorAll('input[name="kinds[]"]').forEach(function (k) { k.addEventListener('change', count); });
    // Clear (the sheet's Kinds) and Reset (every filter) change the ticks; the sheet still applies them only on Show.
    form.querySelectorAll('[data-feed-clear]').forEach(function (b) {
        b.addEventListener('click', function (e) {
            e.preventDefault();
            var all = b.getAttribute('data-feed-clear') === 'all';
            form.querySelectorAll(all ? 'input[name="from[]"], input[name="kinds[]"]' : 'input[name="kinds[]"]').forEach(function (i) { i.checked = false; i.indeterminate = false; });
            if (all) { var a = document.getElementById('feedShowAll'); if (a) { a.checked = true; } }
            count();
        });
    });
});
</script>
@if ($map)
<script>
// The right column sticks under the header when it fits the window. Taller, it would hide its last cards, so it
// sticks with its bottom at the window's bottom instead: top = window height − column height − the gap (CSS above).
document.addEventListener('DOMContentLoaded', function () {
    var col = document.querySelector('.db-my-right.has-map');
    if (!col) { return; }
    function place() {
        col.style.removeProperty('--db-my-right-top');
        var top = parseFloat(getComputedStyle(col).top), gap = 24, h = col.offsetHeight;
        if (!isNaN(top) && top + h + gap > window.innerHeight) {
            col.style.setProperty('--db-my-right-top', Math.round(window.innerHeight - h - gap) + 'px');
        }
    }
    place();
    window.addEventListener('resize', place);
    if (window.ResizeObserver) { new ResizeObserver(place).observe(col); }
});
</script>
<script src="{{ asset('js/db-feed-map.js') }}?v={{ filemtime(public_path('js/db-feed-map.js')) }}"></script>
<script>
document.addEventListener('DOMContentLoaded', function () {
    var el = document.getElementById('feedMap'), data = @json($map);
    if (!el || !window.DBBasemap || !window.DBFeedMap) { return; }
    // The small map shows from 1200px (N1), so it is drawn the first time it shows, never behind a phone's feed.
    var wide = window.matchMedia('(min-width: 1200px)'), fm = null, started = false;
    function start() {
        if (started || !wide.matches) { return; }
        started = true;
        DBBasemap.small(el, { center: [-73.94, 40.71], zoom: 10 }, function (m) {
            fm = DBFeedMap.draw(m, data, { onPick: function (id) {
                var row = document.getElementById('u' + id);
                if (row) { row.scrollIntoView({ block: 'center', behavior: 'smooth' }); row.focus({ preventScroll: true }); }
                fm.light(id);
            } });
        });
    }
    start();
    if (wide.addEventListener) { wide.addEventListener('change', start); }
    document.querySelectorAll('[data-feed-update]').forEach(function (row) {
        var id = +row.getAttribute('data-feed-update');
        var on = function () { if (fm) { fm.light(id); } };
        row.addEventListener('mouseenter', on);
        row.addEventListener('focusin', on);
    });
    // "Show on map" links /my/map; beside the small map it flies to the pin instead.
    document.querySelectorAll('[data-feed-show]').forEach(function (b) {
        b.addEventListener('click', function (e) {
            if (!fm || !wide.matches) { return; }
            e.preventDefault();
            fm.show(+b.getAttribute('data-feed-show'));
        });
    });
});
</script>
@endif
@endsection
