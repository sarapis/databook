@php
    // ---- Top nav (9 items): [label, href, active] -------------------------
    $nav = \App\Custom\SiteNav::headerNav();

    // ---- Submenus: one config replaces the 11 hand-written blocks ----------
    // Each section: 'show' (when this submenu appears), 'title', and 'items' [label, href, active].
    $sections = \App\Custom\SiteNav::sections($siteFrame ?? null);

    // First matching section wins (URL families are mutually exclusive).
    $activeSection = null;
    foreach ($sections as $section) {
        if ($section['show']) { $activeSection = $section; break; }
    }

    // ---- Third bar ---------------------------------------------------------
    // An item carrying children (only Digital Services Analysis today) renders
    // its children as a THIRD horizontal bar below the submenu, not a dropdown.
    // Hoisted out here because that bar must be a SIBLING of .db-submenu: the
    // submenu's inner is overflow-x:auto at a fixed height and would clip it.
    // ⚠ It renders when you are INSIDE the section and not otherwise -- the same
    // rule the Procurement bar itself follows. It used to be openable from a
    // sibling page by a toggle; that toggle is now a link, so there is no state
    // to carry and $barShown is simply "am I in this section".
    $barTitle = null; $barItems = null; $barShown = false;
    foreach (($activeSection['items'] ?? []) as $item) {
        if (!empty($item[3])) {
            $barTitle = $item[0]; $barItems = $item[3]; $barShown = (bool) $item[2];
            break;
        }
    }

    // Breadcrumbs render only when present AND the page has no submenu of its own;
    // or when the page was opened from a project site's menu (?from=, ProjectReturn),
    // where they lead back to that project, submenu or not.
    $fromProject = \App\Custom\ProjectReturn::project();
    $breadcrumbs = \App\Custom\ProjectReturn::crumbs($breadcrumbs ?? null);
    $showBreadcrumbs = \App\Custom\SiteNav::showCrumbs($breadcrumbs);
@endphp

@php
    // Signed in (identity on): a Workspace button beside the brand and the same account
    // menu the Workspace has (<x-db.account-menu>), owner 2026-10-07.
    $hdrMe = config('identity.enabled') ? ($me ?? null) : null;
    $headerClass = 'db-header' . (config('identity.enabled') ? ' has-usermenu' : '') . ($hdrMe ? ' is-signed-in' : '');
@endphp
<div class="{{ $headerClass }}">
    <div class="container db-header-inner">
        <x-db.brand />
        @if ($hdrMe)
            <a href="{{ route('my.dashboard') }}" class="db-header-workspace">Workspace</a>
        @endif
        <button class="db-nav-toggle" id="dbNavToggle" type="button" aria-label="Menu" aria-expanded="false" aria-controls="dbNav"><i class="bi bi-list"></i></button>
        <nav class="db-nav" id="dbNav">
            @foreach ($nav as [$label, $href, $active])
                <a href="{{ $href }}" class="db-nav-link{{ $active ? ' is-active' : '' }}">{{ $label }}</a>
            @endforeach
        </nav>
        {{-- Header search &rarr; internal federated search (/search &rarr; api /get/search).
             Enhanced with typeahead: a dropdown of live suggestions from
             /search/suggest (&rarr; api /get/search/suggest). Submitting still runs
             the full /search page, so it degrades gracefully without JS. --}}
        <form class="db-header-search" action="{{ route('search') }}" method="get" role="search">
            <i class="bi bi-search"></i>
            <input type="search" name="q" id="dbHeaderSearchInput" autocomplete="off"
                   value="{{ request()->is('search') ? request()->query('q') : '' }}"
                   placeholder="Search Databook&hellip;" aria-label="Search Databook"
                   role="combobox" aria-expanded="false" aria-autocomplete="list"
                   aria-controls="dbHeaderSearchDD">
            <div class="db-header-search-dd" id="dbHeaderSearchDD" role="listbox" hidden></div>
        </form>
        {{-- The account (docs/VOLUNTEER-ANNOTATION-PLAN.md §6.2). Nothing renders unless
             identity is on. Signed in: the Workspace's own account menu. Signed out:
             "Sign in", which lands on /my (owner, 2026-10-07: the header's sign-in
             goes to the dashboard; a page that ASKS for sign-in, such as the chat or a
             review link, still returns to itself). --}}
        @if (config('identity.enabled'))
            @if ($hdrMe)
                <x-db.account-menu :me="$hdrMe" class="db-header-account" />
            @else
                <a class="db-usermenu-signin" href="{{ route('identity.signin') }}">Sign in</a>
            @endif
        @endif
    </div>
</div>

@if ($activeSection)
<div class="db-submenu">
    <div class="container db-submenu-inner">
        <span class="db-submenu-title">{{ $activeSection['title'] }}</span>
        <nav class="db-submenu-nav">
            @foreach ($activeSection['items'] as $item)
                @php $label = $item[0]; $href = $item[1]; $active = $item[2]; $children = $item[3] ?? null; @endphp
                @if ($children)
                    {{-- ⚠ A LINK, like every sibling. It navigates to the section's
                         Overview; the bar below then renders because you are IN the
                         section, not because anything was toggled. No caret: a caret
                         advertises a disclosure, and there is none. --}}
                    <div class="db-submenu-analysis">
                        <a href="{{ $href }}"
                           class="db-submenu-link db-analysis-link{{ $active ? ' is-active' : '' }}">{{ $label }}</a>
                    </div>
                @else
                    <a href="{{ $href }}" class="db-submenu-link{{ $active ? ' is-active' : '' }}">{{ $label }}</a>
                @endif
            @endforeach
        </nav>
    </div>
</div>
{{-- Phones (docs/ONE-MENU-PLAN.md step 4): a row wider than the screen opens scrolled to the
     current page (it sat off screen: Organizations › All, Procurement › Contracts) and fades
     at the edge that has more (.is-scroll-left / .is-scroll-right). --}}
<script>
(function () {
	var row = document.currentScript.previousElementSibling.querySelector('.db-submenu-inner');
	if (!row) return;
	var active = row.querySelector('.db-submenu-link.is-active');
	if (active && row.scrollWidth > row.clientWidth) {
		var r = active.getBoundingClientRect(), b = row.getBoundingClientRect();
		if (r.left < b.left || r.right > b.right)
			row.scrollLeft += (r.left + r.width / 2) - (b.left + b.width / 2);
	}
	function edges() {
		var max = row.scrollWidth - row.clientWidth;
		row.classList.toggle('is-scroll-left', row.scrollLeft > 2);
		row.classList.toggle('is-scroll-right', max - row.scrollLeft > 2);
	}
	edges();
	row.addEventListener('scroll', edges, { passive: true });
	window.addEventListener('resize', edges);
})();
</script>
@endif

{{-- ============ THE THIRD BAR ============================================
     The Digital Services Analysis section's own nav. Rendered outside
     .db-submenu (see the @php note above) and sticky under it, so it stays on
     screen while you read a long page. Plain vanilla -- no Bootstrap. --}}
{{-- Ask Databook's launcher: the Digital Services pages and an agency's Digital tab
     (not its host or security sub-pages), only while identity and the chat are on.
     ⚠ The ROUTE's `section`, never `$section`: this file's own nav loop reuses that
     name, so by here it holds the last nav section (the tab showed no launcher). --}}
@if (config('identity.enabled') && config('ask.enabled')
     && ($barShown || (!empty($siteFrame) && request()->routeIs('research.digital-reform*'))
         || (request()->routeIs('orgSection') && request()->route('section') === 'digital')))
    @include('sub.ask-launcher')
@endif

@if ($barShown)
<div class="db-analysis-bar" id="dsAnalysisBar">
    <div class="container db-analysis-bar-inner">
        <span class="db-analysis-bar-title"><i class="bi bi-lightbulb"></i> {{ $barTitle }}</span>
        <nav class="db-analysis-bar-nav">
            @foreach ($barItems as [$cLabel, $cHref, $cActive])
                <a href="{{ $cHref }}" class="{{ $cActive ? 'is-active' : '' }}"
                   @if($cActive) aria-current="page" @endif>{{ $cLabel }}</a>
            @endforeach
        </nav>
    </div>
</div>
@endif

<div class="container">
    @include('partials.page-crumbs', ['pcCrumbs' => $breadcrumbs, 'pcShow' => $showBreadcrumbs, 'pcClass' => ''])
</div>

@include('sub.search-typeahead')
