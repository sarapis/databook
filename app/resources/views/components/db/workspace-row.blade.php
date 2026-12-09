{{-- The Workspace row (owner, 2026-11-09): under the app bar on every Workspace page (/my, /ask,
     /review, /admin), in either layout. Dashboard (with the updates not seen on what you follow),
     Places (/my/places, WORKSPACE-PLAN §3; was Where I Live), Work (/my/work, WORKSPACE-PLAN §4), Tasks (/my/tasks, TASKS-PLAN §3: was My Projects and My Questions),
     Contributions (AI Chat is the app bar's Chat icon only, owner 2026-11-21); the account menu keeps the account's own pages.
     `section` is <x-db.workspace>'s: it marks the current one.
     On an Administration page the row is Administration's own pages instead (owner, 2026-11-25):
     `tabs` is WorkspaceNav::tabs()'s answer for that section, so the row and the menu never drift.

     <x-db.workspace-row :section="$wsActive" :unseen="$bar['unseen'] ?? null" :tasks="\App\Custom\TasksCount::waiting($me)" />
     <x-db.workspace-row :tabs="$wsTabs" /> --}}
@props(['section' => '', 'unseen' => null, 'tasks' => null, 'tabs' => null])
@php
    $wrNav = $tabs ? $tabs['label'] : 'Your workspace';
    // Feed replaces Dashboard, and Following leaves the row: it is reached from the Feed's "Manage what
    // you follow" (owner, 2026-12-01; WORKSPACE-PLAN §8); while on it, Feed stays current.
    $wrNew = ['New updates on what you follow', 'new updates'];
    $wrItems = [['dashboard', 'Feed', route('my.dashboard'), $section === 'dashboard', is_int($unseen) && $unseen > 0 ? $unseen : null, $wrNew],
                ['place', 'Places', route('my.places'), $section === 'place', null, null],
                ['work', 'Work', route('my.work'), $section === 'work', null, null],
                // Tasks (owner, 2026-12-03; docs/TASKS-PLAN.md §3) replaced My Projects and My Questions. Its count is
                // what /my/tasks lists under Waiting on you (TasksCount; owner, 2026-12-04, design review m1). It is
                // current on /my/tasks only: a project's own pages sit under the app bar's Projects (owner, 2026-12-04, m10).
                ['tasks', 'Tasks', route('my.tasks'), $section === 'tasks', is_int($tasks) && $tasks > 0 ? $tasks : null, ['Tasks waiting on you', 'waiting on you']],
                // "Contributions", as every board names it (design review 2026-12-03, m1).
                ['contributions', 'Contributions', route('my.contributions'), $section === 'contributions', null, null],
                // About Me ends the row (owner, 2026-12-01; WORKSPACE-PLAN §6): the person's own details, all private.
                ['about-me', 'About Me', route('my.about'), $section === 'about-me', null, null]];
    if ($tabs)
        $wrItems = array_map(fn ($t) => [$t['key'], $t['label'], $t['href'], $t['current'], is_int($t['count']) && $t['count'] > 0 ? $t['count'] : null, null], $tabs['tabs']);
@endphp
<nav class="db-subnav db-wsrow" aria-label="{{ $wrNav }}">
    <ul class="db-subnav-list">
        @foreach ($wrItems as [$wrKey, $wrLabel, $wrHref, $wrOn, $wrCount, $wrSays])
            <li class="db-subnav-item{{ $wrOn ? ' is-current' : '' }}">
                <a href="{{ $wrHref }}"@if ($wrOn) aria-current="page"@endif>{{ $wrLabel }}@if ($wrCount)<span class="db-wsrow-count"@if ($wrSays) title="{{ $wrSays[0] }}"@endif>{{ number_format($wrCount) }}@if ($wrSays)<span class="visually-hidden"> {{ $wrSays[1] }}</span>@endif</span>@endif</a>
            </li>
        @endforeach
    </ul>
</nav>
{{-- Phones (design review 2026-12-03, m9): the row and the page's scrolling tab strips show no scrollbar;
     each opens scrolled to its current item and fades at the edge that has more (.has-more-left /
     .has-more-right), as the site's menu row does (sub/menubar). --}}
<script>
(function () {
	var nav = document.currentScript.previousElementSibling;
	function wire(row, current) {
		if (!row || row.dataset.dbFade) return;
		row.dataset.dbFade = '1';
		var on = current && row.querySelector(current);
		if (on && row.scrollWidth > row.clientWidth) {
			var r = on.getBoundingClientRect(), b = row.getBoundingClientRect();
			if (r.left < b.left || r.right > b.right) row.scrollLeft += (r.left + r.width / 2) - (b.left + b.width / 2);
		}
		function edges() {
			var max = row.scrollWidth - row.clientWidth;
			row.classList.toggle('has-more-left', row.scrollLeft > 2);
			row.classList.toggle('has-more-right', max - row.scrollLeft > 2);
		}
		edges();
		row.addEventListener('scroll', edges, { passive: true });
		window.addEventListener('resize', edges);
	}
	wire(nav && nav.querySelector('.db-subnav-list'), '.is-current');
	function tabs() { document.querySelectorAll('.db-tabs-wrap.is-scroll, .db-segmented.is-nav').forEach(function (w) { wire(w, '.is-active'); }); }
	if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', tabs); else tabs();
})();
</script>
