@extends('layouts.workspace')
{{-- The tab names the page as the Workspace does (design review 2026-12-03, m3; TabTitle adds the site). --}}
@php $pagetitle = 'My account'; @endphp

@section('content')
{{-- /my/account — the signed-in person's own page (docs/VOLUNTEER-ANNOTATION-PLAN.md
     §4.1, decision 9). A person with no grant is "pending approval": they can see
     this page and nothing else. Every conditional phrase is precomputed in the
     block below (a Blade directive glued to a word character is not compiled). --}}
@php
    // Databook admins cannot sign in by email link (owner, 2026-11-06: only site admins
    // need a passkey), so a passkey is how they get back in; everyone may add one.
    $isPrivileged = in_array('admin', $me['roles'], true);
    $passkeyHref = rtrim(config('identity.issuer'), '/') . '/if/flow/databook-passkey-setup/';
    // Connecting a provider: a provider sign-in never links an account by itself
    // (deploy/authentik/blueprints/databook-social.yaml), so a SIGNED-IN person
    // starts the provider's sign-in at the IdP, which links it to them. Never via
    // Authentik's own settings page: Databook people are external users and it
    // refuses them (it sends them back here, which made the old button a no-op).
    $sourceSlugs = ['Google' => 'google', 'GitHub' => 'github', 'LinkedIn' => 'linkedin'];
    // How they can sign in, as Authentik reported it at their last sign-in
    // (null = not reported: an older sign-in). Refresh re-reads it with no prompt.
    $signIn = $me['sign_in'] ?? null;
    $providers = $signIn['providers'] ?? [];
    $passkeys = $signIn === null ? null : (int) ($signIn['passkeys'] ?? 0);
    $providerList = implode(', ', $providers);
    // An admin gets back in with a passkey, Google or GitHub.
    $privilegedWayIn = array_values(array_intersect($providers, ['Google', 'GitHub']));
    // ...so LinkedIn is not offered to them: it could never sign them in.
    $connectable = [];
    foreach ($sourceSlugs as $pname => $slug)
        if (!in_array($pname, $providers, true) && !($isPrivileged && $pname === 'LinkedIn'))
            $connectable[$pname] = rtrim(config('identity.issuer'), '/') . '/source/oauth/login/' . $slug . '/';
    $refreshHref = route('identity.signin', ['return' => '/my/account']);
    // Connected providers this page can disconnect (slug => name).
    $disconnectable = array_filter(\App\Identity\SigninMethods::PROVIDERS, fn ($n) => in_array($n, $providers, true));
    $passkeyWord = $passkeys === 1 ? 'passkey' : 'passkeys';
    // What the person may do, in words (design review 2026-12-03, m4: it read "pro · manager (Project: …)").
    $grantRows = \App\Custom\GrantWords::lines($me['grants']);
@endphp
<x-db.workspace section="account" width="720px">
        {{-- One rule for every Workspace page (design review 2026-12-03, m2): no eyebrow, and the H1 is the page's
             name as the account menu calls it. --}}
        <h1 class="db-my-welcome">My account</h1>
        <p class="db-page-lead"><strong>{{ $me['name'] }}</strong> · {{ $me['email'] }}</p>
        @if (session('account_ok'))
            <x-db.alert tone="success" class="mt-3">{{ session('account_ok') }}</x-db.alert>
        @endif
        @if (session('account_error'))
            <x-db.alert tone="danger" class="mt-3">{{ session('account_error') }}</x-db.alert>
        @endif

        <div class="db-card mt-4">
            @if ($me['approved'] && $grantRows)
                <div class="db-annotate-state d-block text-start">
                    <span class="db-my-muted d-block mb-1">What you can do on Databook</span>
                    <ul class="mb-0 ps-3">@foreach ($grantRows as $gr)<li>{{ $gr }}</li>@endforeach</ul>
                </div>
            @elseif ($me['approved'])
                <div class="db-annotate-state">You can follow, contribute and answer questions anywhere on Databook.</div>
            @else
                <div class="db-annotate-state">
                    <i class="bi bi-hourglass-split"></i>
                    Thanks for signing up. An admin will approve your account as a volunteer,
                    and we&rsquo;ll email you when you can start.
                </div>
            @endif
        </div>

        <div class="db-card mt-3" style="padding: var(--db-space-2) var(--db-space-3);">
            <strong>Passkey</strong>
            @if ($passkeys !== null && $passkeys > 0)
                <p class="mb-2"><i class="bi bi-check2-circle" style="color: var(--db-success);" aria-hidden="true"></i>
                    You have {{ $passkeys }} {{ $passkeyWord }} on this account.</p>
                <a class="db-btn db-btn-sm db-btn-outline" href="{{ $passkeyHref }}">Add another passkey</a>
            @elseif ($isPrivileged && $privilegedWayIn)
                <p class="mb-2">As a Databook admin you sign in with a passkey, Google or GitHub,
                    not an email link. You can get back in with {{ implode(' or ', $privilegedWayIn) }};
                    a passkey is a second way in.</p>
                <a class="db-btn db-btn-sm db-btn-outline" href="{{ $passkeyHref }}">Add a passkey</a>
            @elseif ($isPrivileged)
                <p class="mb-2">As a Databook admin you sign in with a passkey (or Google or
                    GitHub), not an email link. Add one now, before you sign out.</p>
                <a class="db-btn db-btn-sm db-btn-primary" href="{{ $passkeyHref }}">Add a passkey</a>
            @else
                <p class="mb-2">Sign in with your fingerprint, face or device PIN instead of waiting for an email.</p>
                <a class="db-btn db-btn-sm db-btn-primary" href="{{ $passkeyHref }}">Add a passkey</a>
            @endif
        </div>

        <div class="db-card mt-3" style="padding: var(--db-space-2) var(--db-space-3);">
            <strong>Google, GitHub or LinkedIn</strong>
            @if ($providers)
                <p class="mb-2"><i class="bi bi-check2-circle" style="color: var(--db-success);" aria-hidden="true"></i>
                    Connected: {{ $providerList }}. You can sign in with it.</p>
                {{-- Disconnect: one form per connected provider. The app removes the
                     connection itself (App\Identity\SigninMethods) and refuses one that
                     would leave this person no way to sign in. --}}
                <div class="d-flex flex-wrap gap-2 mb-2">
                    @foreach ($disconnectable as $pslug => $pname)
                        <form method="post" action="{{ route('identity.disconnect') }}" class="d-inline">
                            @csrf
                            <input type="hidden" name="provider" value="{{ $pslug }}">
                            <button type="submit" class="db-btn db-btn-sm db-btn-ghost">Disconnect {{ $pname }}</button>
                        </form>
                    @endforeach
                </div>
            @else
                <p class="mb-2">Connect one to sign in with it next time. We never connect one for you
                    because an email address matches: you do it here, while signed in.</p>
            @endif
            @if ($connectable)
                <div class="d-flex flex-wrap gap-2">
                    @foreach ($connectable as $pname => $href)
                        <a class="db-btn db-btn-sm db-btn-outline" href="{{ $href }}">Connect {{ $pname }}</a>
                    @endforeach
                </div>
            @endif
        </div>

        {{-- The one-click sign-in links in suggestions to answer a question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md
             §8.1): each signs this account in for 14 days, so a forwarded email signs in whoever clicks it
             (an accepted risk, R4). Listed here, each with a Revoke (§8). Shown only when there are some,
             or when the api could not say. --}}
        @if ($answerLinks === null || $answerLinks)
            <div class="db-card mt-3" id="sign-in-links" style="padding: var(--db-space-2) var(--db-space-3);">
                <strong>Sign-in links in your email</strong>
                @if ($answerLinks === null)
                    <p class="db-signin-fine mb-0 mt-1">We could not check your sign-in links just now. Reload the page to try again.</p>
                @else
                    <p class="db-signin-fine mb-2 mt-1">Each email suggesting a question for you carries a button that signs you in,
                        for 14 days. If you forwarded one, whoever clicks it is signed in as you. Revoke any you did not expect.</p>
                    <ul class="list-unstyled mb-0">
                        @foreach ($answerLinks as $al)
                            <li class="d-flex flex-wrap align-items-center gap-2 mb-1">
                                <a href="{{ $al['url'] }}">{{ $al['label'] }}</a>
                                @if ($al['expires_at'])
                                    <span class="db-signin-fine">until {{ \App\Custom\DateText::date($al['expires_at']) }}</span>
                                @endif
                                <form method="post" action="{{ route('identity.answer-link.revoke', ['id' => $al['id']]) }}" class="d-inline ms-auto">
                                    @csrf
                                    <button type="submit" class="db-btn db-btn-sm db-btn-ghost">Revoke</button>
                                </form>
                            </li>
                        @endforeach
                    </ul>
                @endif
            </div>
        @endif

        {{-- Public credit moved to About Me (owner, 2026-12-01; docs/WORKSPACE-PLAN.md §6): one line here. --}}
        <div class="db-card mt-3" style="padding: var(--db-space-2) var(--db-space-3);">
            <strong>Public credit</strong>
            <p class="db-signin-fine mb-0 mt-1">Whether your name is shown on your accepted work is on
                <a href="{{ route('my.about') }}#public-credit">About Me</a>.</p>
        </div>

        {{-- The site shell's trial (App\Custom\SiteShell): someone it is offered to steps back to the
             classic layout, and forward again, here (owner, 2026-11-09: off the account menu). Only
             the public pages change; this page and the rest of the Workspace keep the new one. --}}
        @if (\App\Custom\SiteShell::eligible($me))
            @php
                $acShellOn = \App\Custom\SiteShell::on($me);
                $acNow = $acShellOn ? 'new' : 'classic';
                // One new layout: the top menu (owner, 2026-11-13: the left menu is retired).
                $acLayouts = ['new' => ['New layout', 'City Government, Projects, Maps and About across the top, each opening its pages as you point at it.'],
                              'classic' => ['Classic layout', 'The original header, menu across the top. Only the public pages change; this page keeps the new layout.']];
            @endphp
            <div class="db-card mt-3" id="layout" style="padding: var(--db-space-2) var(--db-space-3);">
                <strong>Layout</strong>
                <form method="post" action="{{ route('site-layout') }}" class="mt-1">
                    @csrf
                    @foreach ($acLayouts as $acKey => [$acLabel, $acHint])
                        <div class="form-check mb-1">
                            <input class="form-check-input" type="radio" name="layout" value="{{ $acKey }}" id="layout-{{ $acKey }}" @checked($acNow === $acKey)>
                            <label class="form-check-label" for="layout-{{ $acKey }}">{{ $acLabel }}
                                <span class="db-signin-fine d-block">{{ $acHint }}</span></label>
                        </div>
                    @endforeach
                    <button type="submit" class="db-btn db-btn-sm db-btn-outline mt-1">Use this layout</button>
                </form>
            </div>
        @endif

        {{-- Email lists (docs/PROJECT-UPDATES-PLAN.md §6) are on Notifications, with every other email. --}}
        <div class="db-card mt-3" id="email" style="padding: var(--db-space-2) var(--db-space-3);">
            <strong>Email</strong>
            <p class="db-signin-fine mb-0 mt-1">Databook's newsletter, each project's updates and every other email Databook sends you
                are in <a href="{{ route('my.notifications') }}#lists">Notifications</a>.</p>
        </div>

        @if (config('ask.enabled'))
            {{-- Basic or Advanced AI view (docs/ONE-CHAT-PLAN.md, owner decision 2): how Ask Databook opens. --}}
            @php
                $aiViewNow = \App\Http\Controllers\Ask::aiView();
                $aiViews = ['basic' => ['Basic AI view', 'One conversation. Ask anything; Databook keeps track of topics for you. Press Start fresh to change the subject.'],
                            'advanced' => ['Advanced AI view', 'A list of separate chats, each started with New chat, with a model and a project to choose.']];
            @endphp
            <div class="db-card mt-3" id="ai-view" style="padding: var(--db-space-2) var(--db-space-3);">
                <strong>Ask Databook view</strong>
                <form method="post" action="{{ route('ask.view') }}" class="mt-1">
                    @csrf
                    @foreach ($aiViews as $avKey => [$avLabel, $avHint])
                        <div class="form-check mb-1">
                            <input class="form-check-input" type="radio" name="view" value="{{ $avKey }}" id="ai-view-{{ $avKey }}" @checked($aiViewNow === $avKey)>
                            <label class="form-check-label" for="ai-view-{{ $avKey }}">{{ $avLabel }}
                                <span class="db-signin-fine d-block">{{ $avHint }}</span></label>
                        </div>
                    @endforeach
                    <button type="submit" class="db-btn db-btn-sm db-btn-outline mt-1">Use this view</button>
                </form>
            </div>
            {{-- Ask Databook (docs/ASK-DATABOOK-PLAN.md): a person deletes their own history. --}}
            <div class="db-card mt-3" style="padding: var(--db-space-2) var(--db-space-3);">
                <strong>Ask Databook</strong>
                <p class="db-signin-fine mb-2">Your conversations are kept until you delete them, and private to you
                    unless you published an answer. Deleting your history removes every conversation and private
                    answer, except answers you saved as evidence for a contract review, which stay with that
                    review until you remove them from it; published ones stay published, no longer linked to you.
                    Today's question count is kept.
                    To delete one conversation, open it in <a href="{{ route('ask') }}">Chat</a>.</p>
                <form method="post" action="{{ route('ask.forget') }}"
                      onsubmit="return confirm('Delete all your Ask Databook conversations and private answers? This cannot be undone.');">
                    @csrf
                    <button type="submit" class="db-btn db-btn-sm db-btn-outline">Delete my Ask Databook history</button>
                </form>
            </div>
        @endif

        {{-- Download your data (owner, 2026-12-04): the api builds the file from each store's owner
             (api/routers/my_data.py). --}}
        <div class="db-card mt-3" id="your-data" style="padding: var(--db-space-2) var(--db-space-3);">
            <strong>Your data</strong>
            <p class="db-signin-fine mb-2 mt-1">One JSON file of your account, what you can do on Databook, what you follow,
                everything you contributed (notes, answers, comments and reports), the people you suggested for a question
                and your Ask Databook conversations. Nobody else's private details are in it.</p>
            <a class="db-btn db-btn-sm db-btn-outline" href="{{ route('identity.data') }}">
                <i class="bi bi-download" aria-hidden="true"></i> Download your data</a>
        </div>

        {{-- Delete your account (owner, 2026-12-04; App\Identity\AccountDeletion). Never while an admin
             views as someone, and never the last site admin's: both say why instead of the form. --}}
        @php
            $deleteRefusal = app(\App\Identity\AccountDeletion::class)->refusal($me);
            $downloadHref = \Illuminate\Support\Facades\Route::has('identity.data') ? route('identity.data') : null;
        @endphp
        <div class="db-card mt-3" id="delete-account" style="padding: var(--db-space-2) var(--db-space-3);">
            <strong>Delete your account</strong>
            <p class="db-signin-fine mb-1 mt-1">Deleting your account removes your name and email address, what you follow,
                your email subscriptions, your Ask Databook conversations, your AI tool keys, everything you saved about yourself
                (About me, work, places, records), anything you sent that is waiting for review or was not published,
                the people you suggested for a question, and what you may do on Databook.</p>
            <p class="db-signin-fine mb-2">What you contributed that is already published stays on Databook,
                credited to &ldquo;{{ \App\Identity\AccountDeletion::CREDIT }}&rdquo;. Reports you sent about a page stay
                for the team, no longer linked to you. This cannot be undone.
                @if ($downloadHref)
                    <a href="{{ $downloadHref }}">Download your data</a> first if you want a copy.
                @endif
                Last, you confirm at accounts.databook.nyc to remove your sign-in account there too.</p>
            @if ($deleteRefusal)
                <p class="db-signin-fine mb-0">{{ $deleteRefusal }}</p>
            @else
                <form method="post" action="{{ route('identity.delete') }}" class="d-flex flex-wrap align-items-end gap-2">
                    @csrf
                    <div>
                        <label for="delete-confirm" class="form-label db-signin-fine mb-1">Type {{ \App\Identity\AccountDeletion::CONFIRM_WORD }} to confirm</label>
                        <input type="text" id="delete-confirm" name="confirm" class="form-control form-control-sm" autocomplete="off"
                               required pattern="{{ \App\Identity\AccountDeletion::CONFIRM_WORD }}" style="max-width: 12rem;">
                    </div>
                    <button type="submit" class="db-btn db-btn-sm db-btn-outline">Delete my account</button>
                </form>
            @endif
        </div>

        <p class="db-signin-fine mt-3">
            You sign in at <strong>accounts.databook.nyc</strong>, which manages your sign-in
            methods. Signing out here signs you out of every Databook site.
            @if ($signIn !== null)
                These show your sign-in methods as of when you signed in; after adding one,
                <a href="{{ $refreshHref }}">refresh</a>.
            @endif
        </p>
        <form method="post" action="{{ route('identity.signout') }}" class="mt-2">
            @csrf
            <button type="submit" class="db-btn db-btn-sm">Sign out</button>
        </form>
</x-db.workspace>
{{-- Connecting a provider ends on Authentik's settings page, which sends Databook
     people back here with its "#/settings" fragment. The list above is as of the
     last sign-in, so re-read it (no prompt: the IdP session is live). --}}
<script>
    if (location.hash.indexOf('#/settings') === 0)
        location.replace(@json($refreshHref));
</script>
@endsection
