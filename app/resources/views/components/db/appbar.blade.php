{{-- The ONE app bar (docs/SITE-SHELL-AND-CHAT-PLAN.md §1: "one shell everywhere"), drawn by
     both shells: <x-db.site-shell> on the public pages and <x-db.workspace> on /my, /review
     and /admin. The menu button (it folds the left menu, or opens it as the phone's drawer),
     the brand, the search with its typeahead (a search icon on a phone), then everything
     that depends on who you are (owner, 2026-11-04: the left menu is the same for every
     viewer): Dashboard · Chat · Moderation · Admin as icons, and the account menu, or Sign in.
       - Dashboard: a plain link to /my (signed in; owner, 2026-11-09: its own icon, left of
         Chat), badged with the updates not seen on what they follow;
       - Chat: a plain link to /ask (signed in, the chat enabled);
       - Moderation: ONE badge, the items waiting across its queues, and a dropdown of
         "All review queues" then each queue with its count, busiest first;
       - Admin: a dropdown of its pages, no badge.
     Who sees which, and the counts, are SiteNav::bar's (WorkspaceNav's rules and its one
     cached payload). On a PHONE the four fold into the account menu.

     <x-db.appbar :me="$me" account-active="…" :workspace="true" />

     `accountActive` is the Workspace page's section: it marks the account menu's link or the
     tool the page is under. `workspace` (a Workspace page) keeps Moderation and Admin for
     identity-off basic auth, as the left menu did. `quiet` (an error page) asks the api nothing. --}}
@props(['me' => null, 'accountActive' => '', 'workspace' => false, 'quiet' => false, 'menu' => null])
@php
    $abBar = \App\Custom\SiteNav::bar($me, (bool) $workspace, (bool) $quiet);
    $abOn = function (?array $tool) use ($accountActive) {
        if (!$tool || $accountActive === '')
            return false;
        return $tool['key'] === $accountActive || in_array($accountActive, array_column($tool['children'] ?? [], 'key'), true);
    };
@endphp
@php $abTop = $menu && \App\Custom\SiteShell::topMenu($me, null, $workspace); @endphp
<header class="db-appbar db-site-appbar{{ $abTop ? ' is-topnav' : '' }}">
    <button type="button" class="db-appbar-menu" id="wsMenuToggle" aria-controls="wsRail" aria-expanded="true" aria-label="Collapse menu">
        <i class="bi bi-list" aria-hidden="true"></i>
    </button>
    <x-db.brand extra="db-appbar-brand" />
    {{-- The top menu (SiteShell::topMenu): the one menu tree (SiteNav::menu), left of the search. --}}
    @if ($abTop)
        <x-db.top-menu :menu="$menu" part="bar" />
    @endif
    {{-- The public header's search and its typeahead (sub/search-typeahead keys on
         these ids and on .db-header-search), centred in the bar. --}}
    <form class="db-appbar-search" action="{{ route('search') }}" method="get" role="search">
        <div class="db-header-search">
            <i class="bi bi-search" aria-hidden="true"></i>
            <input type="search" name="q" id="dbHeaderSearchInput" autocomplete="off"
                   value="{{ request()->is('search') ? request()->query('q') : '' }}"
                   placeholder="Search agencies, contracts, people&hellip;" aria-label="Search Databook"
                   role="combobox" aria-expanded="false" aria-autocomplete="list"
                   aria-controls="dbHeaderSearchDD">
            <div class="db-header-search-dd" id="dbHeaderSearchDD" role="listbox" hidden></div>
        </div>
    </form>
    {{-- On a phone the search above is hidden (it lives in the drawer): one tap to the search
         page instead (owner, 2026-10-27: search and Sign in in the phone bar). --}}
    <a href="{{ route('search') }}" class="db-appbar-icon db-appbar-phone-search" aria-label="Search Databook">
        <i class="bi bi-search" aria-hidden="true"></i>
    </a>
    @if ($abBar['dashboard'] || $abBar['chat'] || $abBar['admin'])
        <div class="db-appbar-tools">
            @if ($abBar['dashboard'])
                @php
                    $abDash = $abBar['dashboard'];
                    $abDashName = 'Feed' . ($abDash['count'] ? ': ' . number_format($abDash['count']) . ' new ' . ($abDash['count'] === 1 ? 'update' : 'updates') : '');
                @endphp
                <a href="{{ $abDash['href'] }}" class="db-appbar-tool{{ $abOn($abDash) ? ' is-active' : '' }}"
                   aria-label="{{ $abDashName }}" title="Feed"@if ($abOn($abDash)) aria-current="page"@endif>
                    <i class="bi bi-{{ $abDash['icon'] }}" aria-hidden="true"></i>
                    @if ($abDash['count'])
                        <span class="db-appbar-badge" aria-hidden="true">{{ $abDash['count'] > 99 ? '99+' : number_format($abDash['count']) }}</span>
                    @endif
                </a>
            @endif
            @if ($abBar['chat'])
                <a href="{{ $abBar['chat']['href'] }}" class="db-appbar-tool{{ $abOn($abBar['chat']) ? ' is-active' : '' }}"
                   aria-label="Chat" title="Chat"@if ($abOn($abBar['chat'])) aria-current="page"@endif>
                    <i class="bi bi-{{ $abBar['chat']['icon'] }}" aria-hidden="true"></i>
                </a>
            @endif
            @foreach (['admin' => 'Admin home'] as $abKey => $abHome)
                @php $abTool = $abBar[$abKey]; @endphp
                @continue(!$abTool)
                @php
                    $abCount = $abTool['count'];
                    $abName = $abTool['label'] . ($abCount ? ': ' . number_format($abCount) . ' ' . ($abCount === 1 ? 'item' : 'items') . ' waiting' : '');
                @endphp
                <details class="db-appbar-dd db-appbar-tool-dd" data-tool="{{ $abKey }}">
                    <summary class="db-appbar-tool{{ $abOn($abTool) ? ' is-active' : '' }}" aria-label="{{ $abName }}" title="{{ $abTool['label'] }}">
                        <i class="bi bi-{{ $abTool['icon'] }}" aria-hidden="true"></i>
                        @if ($abCount)
                            <span class="db-appbar-badge" aria-hidden="true">{{ $abCount > 99 ? '99+' : number_format($abCount) }}</span>
                        @endif
                    </summary>
                    <div class="db-appbar-tool-panel">
                        <span class="db-appbar-tool-title">{{ $abTool['label'] }}</span>
                        <a href="{{ $abTool['href'] }}"@if ($accountActive === $abKey) aria-current="page"@endif>{{ $abHome }}</a>
                        @foreach ($abTool['children'] as $abKid)
                            <a href="{{ $abKid['href'] }}"@if ($accountActive === $abKid['key']) aria-current="page"@endif>
                                <span>{{ $abKid['label'] }}</span>
                                @if ($abKid['count'] !== null)
                                    <span class="db-appbar-tool-count{{ $abKid['count'] === 0 ? ' is-zero' : '' }}">{{ number_format($abKid['count']) }}@if ($abKid['unit']) {{ $abKid['unit'] }}@endif</span>
                                @endif
                            </a>
                        @endforeach
                    </div>
                </details>
            @endforeach
        </div>
    @endif
    @if ($me)
        <x-db.account-menu :me="$me" :active="$accountActive" :bar="$abBar" />
    @elseif (config('identity.enabled'))
        {{-- Signed out: the classic header's "Sign in", which lands on /my. --}}
        <a class="db-appbar-signin" href="{{ route('identity.signin') }}">Sign in</a>
    @endif
</header>
