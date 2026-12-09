{{-- The Workspace shell: every /my, /review and /admin page, on layouts/workspace.

     <x-db.workspace section="review"> …page… </x-db.workspace>
     <x-db.workspace section="account" width="720px"> …page… </x-db.workspace>

     Phase A of the Workspace redesign (owner, 2026-10-06, from the approved mock), its
     menus replaced by the site's (owner, 2026-10-23 and 2026-10-28):
     - the APP BAR across the top is <x-db.appbar>, the same one the public pages' site
       shell draws: the menu button, the brand, search and the account menu (who you are,
       your roles, Contributions, Your AI tool, Account, Sign out). Always, whatever the
       site shell's trial says: these pages have no classic layout to step back to;
     - the ONE left menu, <x-db.left-menu> (App\Custom\SiteNav::menu;
       docs/ONE-MENU-PLAN.md), the same one every page draws and every viewer gets: Data ·
       Projects · About (owner, 2026-11-04). There is no Workspace menu (N2): a project's
       tasks are its "Your work", reached from the Dashboard's project cards. The menu button collapses it to an icon
       rail of the top level (remembered in this browser);
     - on a PHONE (below 992px) the menu is a drawer. Every target in it is at least 44px.
     Navy, never orange: orange means Analysis (Digital Services alone takes it).

     Who sees which link, and the counts, are App\Custom\WorkspaceNav's (one owner, the
     same rules as the pages' gates); SiteNav::menu arranges them. `section` marks the
     current page: a menu key (dashboard | chat | moderation | admin | their pages |
     glossary), `project:{slug}` (a project's Your work), a project's slug (its
     Manage site), a task's key (opportunities | assessments | review | vendor-hq | …,
     marking the Your work of its project), or account | ai-tools | contributions (the
     account menu's links). On a queue or item page the queue in the URL is marked. `width`
     caps the page's own column; `flush` drops the page's padding (the chat runs
     edge to edge). A `drawer` slot adds a page's own section to the phone drawer,
     after the menu (the chat's Conversations, as in the mock).
     `rail="icons"` opens the page with the menu folded to its icons (the chat, owner
     2026-10-21, where its own list sits beside it). It does not change what the browser
     remembers for the other pages: only the menu button does. --}}
@props(['section' => '', 'width' => null, 'flush' => false, 'drawer' => null, 'rail' => null])
@php
    $wsMe = config('identity.enabled') ? ($me ?? null) : null;
    $wsQueue = request()->route('queue');
    // A queue folded into a task (the assessments task's three) marks that task.
    $wsActive = ($section === 'review' && is_string($wsQueue) && $wsQueue !== '')
        ? \App\Custom\WorkspaceProjects::taskOf($wsQueue) : $section;
    // A queue opened on one project's items (`?project=`, its Moderation task; docs/WORKSPACE-REGROUP-PLAN.md §2) marks that task.
    $wsProject = $section === 'review' ? request()->query('project') : null;
    if (is_string($wsProject) && \App\Custom\WorkspaceProjects::isProject($wsProject))
        $wsActive = 'moderation:' . $wsProject;
    // The ONE left menu (SiteNav::menu), opened down to the current page.
    $wsMenu = \App\Custom\SiteNav::menu(null, \App\Custom\SiteNav::workspaceSection($wsMe, $wsActive));
    // The section's tab row (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §5): its sibling
    // pages, from the menu's own model (WorkspaceNav, its counts cached per person), so the two
    // never drift. Not on the chat, which runs edge to edge.
    $wsTabs = ($wsMe && $section !== 'chat')
        ? \App\Custom\WorkspaceNav::tabs(\App\Custom\WorkspaceNav::build($wsMe), $wsActive, $wsMe) : null;
    // Administration's pages take the Workspace row's place on its pages (owner, 2026-11-25), not a second row.
    $wsAdminRow = $wsTabs && ($wsTabs['section'] ?? null) === 'admin';
    $wsContentStyle = $width ? 'max-width: ' . $width . ';' : '';
@endphp
@if ($rail === 'icons')
    {{-- Before the rail paints: folded on this page, whatever was remembered. --}}
    <script data-rail="icons">document.documentElement.classList.add('db-ws-rail-collapsed');</script>
@endif
<x-db.appbar :me="$wsMe" :account-active="$wsActive" :workspace="true" :menu="$wsMenu" />
{{-- Every Workspace page: Dashboard · My Projects · My Contributions (owner, 2026-11-09). --}}
{{-- Not on the chat (owner, 2026-11-21): AI Chat is a main-menu item with nothing under it. --}}
{{-- Nor on the welcome step (design review 2026-12-03, m17): it is a signup step, before the workspace. --}}
@if ($wsMe && !in_array($section, ['chat', 'welcome'], true))
    @if ($wsAdminRow)
        <x-db.workspace-row :tabs="$wsTabs" />
    @else
        <x-db.workspace-row :section="$wsActive" :unseen="\App\Custom\SiteNav::unseen($wsMe, true)" :tasks="\App\Custom\TasksCount::waiting($wsMe)" />
    @endif
@endif

<div class="db-ws{{ \App\Custom\SiteShell::topMenu($wsMe, null, true) ? ' is-topnav' : '' }}">
    <x-db.left-menu :menu="$wsMenu">
        @if ($drawer && $drawer->isNotEmpty())
            <div class="db-ws-drawer-only db-ws-group db-ws-drawer-page">{{ $drawer }}</div>
        @endif
    </x-db.left-menu>

    <main class="db-ws-main{{ $flush ? ' is-flush' : '' }}" id="wsMain" tabindex="-1">
        <div class="db-ws-content" @if ($wsContentStyle) style="{{ $wsContentStyle }}" @endif>
            @if ($wsTabs && !$wsAdminRow && count($wsTabs['tabs']) > 1)
                <nav class="db-ws-tabs" aria-label="{{ $wsTabs['label'] }}">
                    <ul class="db-ws-tabs-list">
                        @foreach ($wsTabs['tabs'] as $wsTab)
                            <li class="db-ws-tab{{ $wsTab['current'] ? ' is-current' : '' }}">
                                <a href="{{ $wsTab['href'] }}"@if ($wsTab['current']) aria-current="page"@endif>{{ $wsTab['label'] }}@if (is_int($wsTab['count']) && $wsTab['count'] > 0)<span class="db-ws-tab-count">{{ number_format($wsTab['count']) }}</span>@endif</a>
                            </li>
                        @endforeach
                    </ul>
                </nav>
            @endif
            {{ $slot }}
        </div>
        <p class="db-ws-footnote">Databook is a nonprofit project of <a href="https://sarapis.org" target="_blank" rel="noopener">Sarapis</a> and is not affiliated with NYC government.</p>
    </main>
</div>

@include('sub.search-typeahead')
@include('components.db.shell-script')
