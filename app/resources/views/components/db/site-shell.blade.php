{{-- The ONE site shell (docs/SITE-SHELL-AND-CHAT-PLAN.md §5, C1): every public page,
     for signed-in people in the trial (App\Custom\SiteShell; layout.blade.php branches).

     <x-db.site-shell :me="$me" :breadcrumbs="$breadcrumbs ?? null" :launcher="…"> …page… </x-db.site-shell>

     Built from <x-db.workspace>'s markup and classes, so the two are one design:
     - the APP BAR, <x-db.appbar> (the Workspace draws the same one): the menu button, the
       brand, search, the person's own tools (Chat, Moderation, Admin) and the account menu;
     - the ONE left menu, <x-db.left-menu> (App\Custom\SiteNav::menu; docs/ONE-MENU-PLAN.md):
       City Government · Projects · Maps · About, the same for every viewer, the part this page is in opened. The menu button folds it to icons (remembered per browser, the Workspace's
       own `db-ws-rail` key); on a PHONE it is the drawer;
     - the site footer at the foot.
     The page's own content is unchanged; the view's `menubar` section is not drawn. `quiet`
     (an error page) builds the menu without asking the api anything. --}}
@props(['me' => null, 'breadcrumbs' => null, 'launcher' => false, 'siteFrame' => null, 'quiet' => false])
@php
    // Led by the project site the page was opened from, if any (ProjectReturn).
    $breadcrumbs = \App\Custom\ProjectReturn::crumbs(is_array($breadcrumbs) ? $breadcrumbs : null);
    $ssCrumbs = \App\Custom\SiteNav::showCrumbs(is_array($breadcrumbs) ? $breadcrumbs : null) ? $breadcrumbs : null;
@endphp
<a class="db-skip-link" href="#wsMain">Skip to content</a>
@php $ssMenu = \App\Custom\SiteNav::menu($siteFrame, null, $quiet); @endphp
<x-db.appbar :me="$me" :quiet="$quiet" :menu="$ssMenu" />
@if (\App\Custom\SiteShell::topMenu($me))
    <x-db.top-menu :menu="$ssMenu" part="row" />
@endif

<div class="db-ws db-site-shell{{ \App\Custom\SiteShell::topMenu($me) ? ' is-topnav' : '' }}">
    <x-db.left-menu :menu="$ssMenu" />

    <main class="db-ws-main" id="wsMain" tabindex="-1">
        @include('partials.page-crumbs', ['pcCrumbs' => $breadcrumbs, 'pcShow' => (bool) $ssCrumbs, 'pcClass' => ' db-site-crumbs'])
        <div class="db-ws-content db-site-content">
            {{ $slot }}
        </div>
        <x-db.site-footer />
    </main>
</div>

@if ($launcher)
    @include('sub.ask-launcher')
@endif
@include('sub.search-typeahead')
@include('components.db.shell-script')
