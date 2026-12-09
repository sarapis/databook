{{-- The signed-in person's account menu: ONE owner, used by the Workspace app bar
     (<x-db.workspace>) and the public header (sub/menubar), so the two are the same
     menu by construction (owner, 2026-10-07: "a logged in user's top right menu should
     look like it does on /my"). Initial + name + chevron; the panel holds what is about
     the ACCOUNT (owner, 2026-11-09): who you are, your roles, My Account, Notification
     Settings, Configure AI Tools and Sign Out. Dashboard, My Projects and My Contributions are
     the Workspace row (AI Chat is the app bar's icon, owner 2026-11-21) (<x-db.workspace-row>). In the app bar (`bar`, SiteNav::bar) a
     PHONE also finds Dashboard, AI Chat, Moderation and Administration here, folded out of the
     bar; the classic header passes no `bar`, asks the api nothing, and keeps a Dashboard link.
     A <details> disclosure: it opens without JS.
     <x-db.account-menu :me="$me" active="account" :bar="SiteNav::bar($me)" /> --}}
@props(['me', 'active' => '', 'bar' => null])
@php
    $amWho = $me['name'] ?: $me['email'];
    $amInitial = $amWho !== '' ? mb_strtoupper(mb_substr($amWho, 0, 1)) : '';
    // Standing in words, never the grant strings (design review 2026-12-03, m4; App\Custom\GrantWords).
    $amStanding = \App\Custom\GrantWords::badges($me['labels'] ?? $me['roles'] ?? []);
    // The classic/new layout switch lives on the Account page (owner, 2026-11-09), not here.
@endphp
<details {{ $attributes->merge(['class' => 'db-appbar-dd db-appbar-account']) }}>
    <summary class="db-appbar-account-toggle" aria-label="Your account: {{ $amWho }}">
        <span class="db-appbar-avatar" aria-hidden="true">{{ $amInitial }}@if (is_int($bar['unseen'] ?? null) && $bar['unseen'] > 0)<span class="db-appbar-avatar-dot"></span>@endif</span>
        <span class="db-appbar-account-name">{{ $amWho }}</span>
        <i class="bi bi-chevron-down" aria-hidden="true"></i>
    </summary>
    <div class="db-appbar-account-panel">
        <div class="db-appbar-account-who">
            <span class="db-appbar-account-fullname">{{ $amWho }}</span>
            @if ($amStanding)
                <span class="db-appbar-roles">
                    @foreach ($amStanding as $amRole)
                        <span class="db-ws-role">{{ $amRole }}</span>
                    @endforeach
                </span>
            @endif
        </div>
        {{-- Owner, 2026-11-09: the account menu is about the ACCOUNT. Dashboard, My Projects, My
             Contributions are the Workspace row (<x-db.workspace-row>) on every Workspace
             page; Moderation and Administration keep their own menus in the bar. On a PHONE, where
             the bar's icons fold, Dashboard, Chat, Moderation and Administration are here too. --}}
        @if ($bar)
            <a href="{{ route('my.dashboard') }}" class="db-appbar-account-row db-appbar-account-fold"@if ($active === 'dashboard') aria-current="page"@endif>
                <span>Feed</span>
                @if (is_int($bar['unseen'] ?? null) && $bar['unseen'] > 0)
                    <span class="db-appbar-tool-count" title="New updates on what you follow">{{ number_format($bar['unseen']) }}<span class="visually-hidden"> new updates</span></span>
                @endif
            </a>
        @else
            {{-- The classic header (no app bar, no Workspace row): its one way to the Workspace. --}}
            <a href="{{ route('my.dashboard') }}" class="db-appbar-account-row"@if ($active === 'dashboard') aria-current="page"@endif>
                <span>Feed</span>
            </a>
        @endif
        @if (!empty($bar['chat']))
            <a href="{{ $bar['chat']['href'] }}" class="db-appbar-account-fold"@if ($active === 'chat') aria-current="page"@endif>AI Chat</a>
        @endif
        @if (!empty($bar['admin']))
            <a href="{{ $bar['admin']['href'] }}" class="db-appbar-account-fold"@if ($active === 'admin') aria-current="page"@endif>Administration</a>
        @endif
        <a href="{{ route('identity.account') }}"@if ($active === 'account') aria-current="page"@endif>My account</a>
        <a href="{{ route('my.notifications') }}"@if ($active === 'notifications') aria-current="page"@endif>Notification settings</a>
        <a href="{{ route('my.ai-tools') }}"@if ($active === 'ai-tools') aria-current="page"@endif>AI tools</a>
        <form method="post" action="{{ route('identity.signout') }}">
            @csrf
            <button type="submit">Sign out</button>
        </form>
    </div>
</details>
