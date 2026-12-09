{{-- The TOP MENU (owner, 2026-11-09; the one laptop menu since 2026-11-13; App\Custom\SiteShell::topMenu): the ONE menu
     tree (App\Custom\SiteNav::menu) across the top instead of the left rail.
       - in the app bar, left of the search: City Government · Projects · Maps · About, plain links to their homes,
         the one this page is in marked (`bar`);
       - under the app bar, a row of the open one's children, ALWAYS shown (owner: "when the user
         hits the home page … they see all of the different sections without having to click"):
         Data's sections, each project, About's pages (`row`). A child with its own pages (a Data
         section) opens them in a drop-down, on hover or keyboard focus. Hovering another item in
         the bar shows ITS row over this one (partials/top-menu-row draws both).
     Laptop width and up; a phone keeps the drawer. The home page opens Data (SiteNav::menu).

     <x-db.top-menu :menu="SiteNav::menu(…)" part="bar|row" /> --}}
@props(['menu', 'part' => 'bar'])
@php
    $tmTrail = $menu['trail'] ?? [];
    $tmOpen = collect($menu['items'])->first(fn ($i) => in_array($i['key'], $tmTrail, true));
@endphp
@if ($part === 'bar')
    {{-- Hovering an item (or focusing into it) shows ITS row, the one a click would open, over
         the page's own row (owner, 2026-11-13); its sections drop their pages down as the row's
         do. Leaving puts the page's row back. A touch screen's first tap opens it (script below). --}}
    <nav class="db-topnav" aria-label="Databook">
        @foreach ($menu['items'] as $tmTop)
            @php $tmTopOn = $tmOpen && $tmOpen['key'] === $tmTop['key']; @endphp
            <div class="db-topnav-item{{ !empty($tmTop['children']) ? ' has-menu' : '' }}">
                <a href="{{ $tmTop['href'] }}" class="db-topnav-link{{ $tmTopOn ? ' is-current' : '' }}"@if ($tmTopOn) aria-current="true"@endif>{{ $tmTop['label'] }}</a>
                @if (!empty($tmTop['children']))
                    <div class="db-subnav db-subnav-peek" role="group" aria-label="{{ $tmTop['label'] }}">
                        @include('partials.top-menu-row', ['tmRowItem' => $tmTop, 'tmTrail' => $tmTrail])
                    </div>
                @endif
            </div>
        @endforeach
    </nav>
    <script>
    (function () {
        var bar = document.currentScript.previousElementSibling;
        // A TOUCH screen has no hover: the first tap on an item with pages opens them, a second
        // tap follows the link; a tap elsewhere or Escape closes them.
        var touch = window.matchMedia('(hover: none)');
        var close = function (except) {
            bar.querySelectorAll('.is-open').forEach(function (el) { if (el !== except && !el.contains(except)) el.classList.remove('is-open'); });
        };
        bar.querySelectorAll('.db-topnav-item.has-menu > a, .db-subnav-peek .db-subnav-item.has-pages > a').forEach(function (a) {
            a.addEventListener('click', function (e) {
                if (!touch.matches) return;
                var el = a.parentNode;
                if (el.classList.contains('is-open')) return;          // second tap: go
                e.preventDefault();
                close(el);
                el.classList.add('is-open');
            });
        });
        document.addEventListener('click', function (e) { if (!bar.contains(e.target)) close(null); });
        document.addEventListener('keydown', function (e) {
            if (e.key !== 'Escape' || !bar.contains(document.activeElement)) return;
            var item = document.activeElement.closest('.db-topnav-item');
            close(null);
            if (item) { item.classList.add('is-shut'); item.querySelector('.db-topnav-link').focus(); }
        });
        bar.querySelectorAll('.db-topnav-item').forEach(function (it) {
            it.addEventListener('mouseleave', function () { it.classList.remove('is-shut'); });
            it.addEventListener('focusout', function (e) { if (!it.contains(e.relatedTarget)) it.classList.remove('is-shut'); });
        });
    })();
    </script>
@elseif ($tmOpen && !empty($tmOpen['children']))
    <nav class="db-subnav" aria-label="{{ $tmOpen['label'] }}">
        @include('partials.top-menu-row', ['tmRowItem' => $tmOpen, 'tmTrail' => $tmTrail])
    </nav>
    <script>
    (function () {
        var row = document.currentScript.previousElementSibling;
        // A TOUCH screen has no hover (owner, 2026-11-09: tablets reached no section's pages): the
        // first tap on a section with pages opens them, a second tap follows the link.
        var touch = window.matchMedia('(hover: none)');
        var close = function (except) {
            row.querySelectorAll('.db-subnav-item.is-open').forEach(function (li) { if (li !== except) li.classList.remove('is-open'); });
        };
        row.querySelectorAll('.db-subnav-item.has-pages > a').forEach(function (a) {
            a.setAttribute('aria-expanded', 'false');
            a.addEventListener('click', function (e) {
                if (!touch.matches) return;
                var li = a.parentNode;
                if (li.classList.contains('is-open')) return;          // second tap: go
                e.preventDefault();
                close(li);
                li.classList.add('is-open');
                a.setAttribute('aria-expanded', 'true');
            });
        });
        document.addEventListener('click', function (e) { if (!row.contains(e.target)) close(null); });
        // Less pinned height (owner, 2026-11-09): the row slides away while scrolling DOWN and
        // comes back on any scroll UP; only the app bar stays pinned.
        var last = window.scrollY;
        window.addEventListener('scroll', function () {
            var y = window.scrollY;
            if (Math.abs(y - last) < 6) return;
            row.classList.toggle('is-tucked', y > last && y > row.offsetHeight * 2);
            if (y > last) close(null);
            last = y;
        }, { passive: true });
    })();
    </script>
@elseif ($tmOpen)
    {{-- An area with no pages of its own (Maps): an EMPTY band the row's height, so its page's
         title starts where every other area's does (owner, 2026-11-13: Map's title sat 46px
         higher than Projects' and About's). The sizing link is invisible and out of the tab order. --}}
    <div class="db-subnav db-subnav-empty" aria-hidden="true">
        <ul class="db-subnav-list"><li class="db-subnav-item"><a tabindex="-1">&nbsp;</a></li></ul>
    </div>
@endif
