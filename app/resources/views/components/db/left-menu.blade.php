{{-- THE left menu (docs/ONE-MENU-PLAN.md §2), drawn by the signed-in shell
     (<x-db.site-shell>) and the Workspace (<x-db.workspace>); the classic layout keeps its
     header for now (owner, 2026-10-29). Its items and which ones are open come from ONE builder,
     App\Custom\SiteNav::menu: City Government · Projects · Maps · About (owner, 2026-11-13), the same
     for every viewer (owner, 2026-11-04; what depends on who you are is top right). On a phone it is the drawer, led by the brand and a search.

     <x-db.left-menu :menu="SiteNav::menu(…)"> optional drawer-only extras </x-db.left-menu> --}}
@props(['menu'])
@php
    $lmTrail = $menu['trail'];
    $lmCurrent = $lmTrail ? end($lmTrail) : null;
@endphp
<nav class="db-ws-rail" id="wsRail" aria-label="Databook">
    {{-- The phone drawer's own parts: hidden beside a laptop-width page, where the
         app bar already carries them. --}}
    <div class="db-ws-drawer-only db-ws-drawer-head">
        <x-db.brand />
        <button type="button" class="db-ws-drawer-close" id="wsDrawerClose" aria-label="Close menu">
            <i class="bi bi-x-lg" aria-hidden="true"></i>
        </button>
    </div>
    <form class="db-ws-drawer-only db-ws-drawer-search" action="{{ route('search') }}" method="get" role="search">
        <i class="bi bi-search" aria-hidden="true"></i>
        <input type="search" name="q" placeholder="Search Databook&hellip;" aria-label="Search Databook">
    </form>
    <ul class="db-ws-menu">
        @foreach ($menu['items'] as $lmItem)
            @include('components.db.workspace-link', ['wsLink' => $lmItem, 'wsDepth' => 0, 'wsTrail' => $lmTrail, 'wsCurrent' => $lmCurrent])
        @endforeach
    </ul>
    {{ $slot }}
</nav>
<button type="button" class="db-ws-backdrop" id="wsBackdrop" aria-label="Close menu" tabindex="-1" hidden></button>
