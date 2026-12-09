@extends('layouts.workspace')

@section('content')
{{-- /admin/people: everyone who has signed up, with filters (owner, 2026-11-24):
     accounts, followers (an email address and a confirmed follow, no account), and
     the people waiting on a decision. Grants and revokes roles (docs/ACCESS-MODEL-PLAN.md).
     PeopleAdmin refuses anyone without the admin grant. Every conditional phrase is
     precomputed in the block below (a directive glued to a word character is
     not compiled). --}}
@php
    $okMsg = session('people_ok');
    $errMsg = session('people_error');
    $roleLabels = \App\Http\Controllers\PeopleAdmin::ROLE_LABELS;
    $filterLabels = ['all' => 'Everyone', 'accounts' => 'Signed up', 'followers' => 'Followers', 'waiting' => 'Waiting for a decision'];
    $showFollowersOnly = in_array($show, ['all', 'followers'], true);
    $peopleCount = count($people);
@endphp
<x-db.workspace section="people">


        <div class="mb-4">
            <div class="d-flex justify-content-between align-items-start flex-wrap gap-2">
                <div>
                    <div class="db-eyebrow">People</div>
                    <h1 class="mb-1">{{ number_format($counts['all']) }} people</h1>
                </div>
                {{-- Invitations have their own page (owner, 2026-10-16). --}}
                <x-db.button :href="route('admin.people.invitePage')"><i class="bi bi-envelope-plus me-1" aria-hidden="true"></i>Invite people</x-db.button>
            </div>
            <p class="db-page-lead">
                Everyone who has given Databook their email address.
                <strong>Signed up</strong>: has an account and their own /my pages, which grants no role.
                <strong>Followers</strong>: get updates on something they follow (each follow says
                whether they confirmed it). Since 25 November 2026 confirming a follow makes an
                account, marked "From following" until its first sign-in, and the followers from
                before were given one too. Followers without an account are those whose follow is
                not confirmed yet. <strong>Waiting for a decision</strong>: asked
                for AI access, sent a volunteer application or asked to join a project.
            </p>
            <p class="small text-muted mb-0">
                <strong>Site levels</strong> (Databook admin, Moderator, AI) name no project.
                <strong>Project levels</strong> (Member, Manager, Project admin) always name one:
                a Member works its tasks, a Manager also reviews them and decides its queues, a
                Project admin also runs its people and settings (docs/ACCESS-MODEL-PLAN.md).
                A Databook admin must sign in with Google, GitHub or a passkey. Roles marked
                (legacy) are rewritten by the migration and cannot be granted.
            </p>
        </div>

        {{-- The filters: links, so each view has its own address and works without JS. --}}
        <nav class="d-flex flex-wrap gap-2 mb-3" aria-label="Show">
            @foreach ($filterLabels as $fk => $fl)
                @php $fActive = $show === $fk; @endphp
                <a href="{{ route('admin.people', $fk === 'all' ? [] : ['show' => $fk]) }}"
                   class="db-btn db-btn-sm {{ $fActive ? 'db-btn-primary' : 'db-btn-outline' }}"
                   @if ($fActive) aria-current="page" @endif>{{ $fl }} <span class="db-badge ms-1">{{ number_format($counts[$fk]) }}</span></a>
            @endforeach
        </nav>
        @if (!$followersReadable)
            <x-db.alert tone="warning" class="mb-3">Followers could not be read just now, so none are shown or counted.</x-db.alert>
        @endif

        {{-- Who follows what, in brief (owner, 2026-12-07); the full counts are their own page. --}}
        @if ($overview)
            @php
                $ovR = $overview['readers'] ?? [];
                $ovT = $overview['totals'] ?? [];
            @endphp
            <div class="db-card mb-3"><div class="db-card-body py-2 d-flex flex-wrap align-items-center gap-3 small">
                <span><strong>{{ number_format((int) ($ovR['readers'] ?? 0)) }}</strong> readers follow
                    <strong>{{ number_format((int) ($ovT['active'] ?? 0)) }}</strong> things
                    <span class="text-muted">(+{{ number_format((int) ($ovT['started_7d'] ?? 0)) }} in 7 days)</span></span>
                @if ($followerAccounts)
                    <span>{{ number_format($followerAccounts['signed_in']) }} signed in · {{ number_format($followerAccounts['never_signed_in']) }} never signed in · {{ number_format($followerAccounts['no_account']) }} no account</span>
                @endif
                <span>{{ number_format((int) ($ovR['daily'] ?? 0)) }} daily · {{ number_format((int) ($ovR['weekly'] ?? 0)) }} weekly email</span>
                <a class="ms-auto" href="{{ route('admin.usage.following') }}">Who follows what <i class="bi bi-arrow-right" aria-hidden="true"></i></a>
            </div></div>
        @endif

        @if ($okMsg)
            <x-db.alert tone="success" class="mb-3">{{ $okMsg }}</x-db.alert>
        @endif
        @if ($errMsg)
            <x-db.alert tone="danger" class="mb-3">{{ $errMsg }}</x-db.alert>
        @endif

        @if (($aiRequests ?? []) && in_array($show, ['all', 'waiting'], true))
            {{-- Requests for AI access (docs/ACCESS-MODEL-PLAN.md D19): a request is never a grant. --}}
            <h2 class="h5">AI access requests</h2>
            <div class="db-table-wrap mb-4">
                <table class="db-table">
                    <thead><tr><th>Person</th><th>Why</th><th>Asked</th><th></th></tr></thead>
                    <tbody>
                    @foreach ($aiRequests as $ar)
                        <tr>
                            <td>{{ $ar->display_name }}<div class="small text-muted">{{ $ar->email }}</div></td>
                            <td class="small">{{ $ar->reason }}</td>
                            <td class="small">{{ \App\Custom\DateText::date((string) $ar->requested_at) }}</td>
                            <td class="d-flex gap-1">
                                <form method="post" action="{{ route('admin.ai-requests.decide', ['id' => $ar->id, 'verdict' => 'grant']) }}">@csrf
                                    <button type="submit" class="db-btn db-btn-primary db-btn-sm">Grant AI</button></form>
                                <form method="post" action="{{ route('admin.ai-requests.decide', ['id' => $ar->id, 'verdict' => 'decline']) }}">@csrf
                                    <button type="submit" class="db-btn db-btn-sm">Decline</button></form>
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif

        @if ($showFollowersOnly && $peopleCount)
            <h2 class="h5">With an account</h2>
        @endif
        @if (!$peopleCount)
            <p class="text-muted">No one here.</p>
        @else
        <div class="db-table-wrap mb-4">
            <table class="db-table">
                <thead>
                    <tr><th>Person</th><th>Signed up</th><th>About them</th><th>Roles</th><th>Grant</th></tr>
                </thead>
                <tbody>
                @foreach ($people as $p)
                    @php
                        $isMe = $me && $me['id'] === $p->id;
                        // The sign-up answers (decision 16), labelled; escaped by {{ }}.
                        $about = array_filter([
                            'Affiliation' => $p->affiliation,
                            'Knows about' => $p->interests,
                            'Why' => $p->motivation,
                        ]);
                        $rowClass = $p->disabled_at ? 'text-muted' : '';
                    @endphp
                    <tr class="{{ $rowClass }}" id="person-{{ (int) $p->id }}">
                        <td>
                            <strong>{{ $p->display_name }}</strong>
                            @if ($isMe) <span class="db-badge">you</span> @endif
                            <div class="small">{{ $p->email }}</div>
                            @if ($p->disabled_at) <div class="small">Disabled</div> @endif
                            {{-- Made when a follow by email was confirmed (docs/FOLLOW-ACCOUNTS-PLAN.md): no sign-in, no name, no role yet. --}}
                            @if (($p->made_by ?? null) === 'follow' && empty($p->last_sign_in_at))
                                <div class="small text-muted">From following, not signed in yet</div>
                            @endif
                            @foreach ($p->waiting as $w)
                                <div class="mt-1"><span class="db-badge db-badge-warning">Waiting: {{ $w['what'] }}</span>
                                    @if ($w['project'])
                                        <a class="small" href="{{ route('my.project.members', ['project' => $w['project']]) }}">decide</a>
                                    @endif
                                </div>
                            @endforeach
                            @if ($p->following)
                                @php $pf = $p->following; @endphp
                                <div class="small mt-1"><span class="db-badge">Follows {{ $pf['active'] }}</span>
                                    @if ($pf['waiting']) <span class="text-muted">· {{ $pf['waiting'] }} not confirmed</span> @endif
                                </div>
                                @include('admin.partials.person-follows', ['pf' => $pf, 'kindNames' => $kindNames])
                            @endif
                        </td>
                        <td class="small" data-order="{{ $p->created_at }}">{{ \App\Custom\DateText::date((string) $p->created_at) }}</td>
                        <td class="small" style="max-width: 28rem;">
                            @forelse ($about as $label => $answer)
                                <div><span class="text-muted">{{ $label }}:</span> {{ $answer }}</div>
                            @empty
                                @if (empty($p->application)) <span class="text-muted">No answers</span> @endif
                            @endforelse
                            {{-- The volunteer application (/my/volunteer, owner 2026-10-07): names, why, release. --}}
                            @if (!empty($p->application))
                                @php $va = $p->application; @endphp
                                <div class="mt-1 p-2 border rounded">
                                    @php
                                        $vaWaiting = \App\Http\Controllers\PeopleAdmin::applicationWaiting($p);
                                        $vaState = match (true) {
                                            $va->status === 'approved' => 'approved',
                                            $va->status === 'closed' => 'closed',
                                            $vaWaiting => 'waiting',
                                            default => 'not needed: already holds a role',
                                        };
                                    @endphp
                                    <div><span class="db-badge {{ $vaWaiting ? 'db-badge-warning' : ($va->status === 'approved' ? 'db-badge-success' : '') }}">Volunteer application: {{ $vaState }}</span></div>
                                    <div><span class="text-muted">Name:</span> {{ $va->first_name }} {{ $va->last_name }}</div>
                                    <div><span class="text-muted">Why:</span> {{ $va->reason }}</div>
                                    <div class="text-muted">Release {{ $va->release_version }} accepted {{ \App\Custom\DateText::dateTime(\Illuminate\Support\Carbon::parse((string) $va->release_accepted_at)) }}</div>
                                    @if ($va->status === 'pending')
                                        {{-- Close without granting anything; granting Member approves it instead. --}}
                                        <form method="post" action="{{ route('admin.people.closeApplication', ['id' => $p->id]) }}" class="mt-1">
                                            @csrf
                                            <button type="submit" class="db-btn db-btn-sm" title="Close this application without granting anything">Close application</button>
                                        </form>
                                    @endif
                                </div>
                            @endif
                        </td>
                        <td>
                            @forelse ($p->grants as $g)
                                @php $label = ($roleLabels[$g->role] ?? $g->role) . ($g->scope ? ' (' . \App\Identity\GrantScopes::describe($g->scope) . ')' : ''); @endphp
                                <form method="post" action="{{ route('admin.people.revoke', ['grant' => $g->id]) }}" class="d-inline">
                                    @csrf
                                    <span class="db-badge">{{ $label }}</span>
                                    {{-- No JS confirm: it would put a user-supplied name in a JS
                                         string inside an attribute, and a revoke is undone by
                                         granting again. --}}
                                    <button type="submit" class="db-btn db-btn-sm" title="Revoke {{ $label }}">Revoke</button>
                                </form>
                            @empty
                                <span class="small text-muted">No roles</span>
                            @endforelse
                            {{-- The track record, beside the grants it informs (a column of
                                 its own pushed the Grant form out of the table). Per queue:
                                 answered, accepted / rejected / waiting, counted as a trusted
                                 volunteer, spot checks (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.5). --}}
                            <div class="small mt-2">
                            <div class="db-eyebrow">Track record</div>
                            @if ($track === null)
                                <span class="text-muted">unavailable</span>
                            @else
                                @forelse (($track[(string) $p->id] ?? []) as $tq => $t)
                                    @php
                                        $tParts = [$t['answers'] . ' answered'];
                                        if ($t['accepted']) $tParts[] = $t['accepted'] . ' accepted';
                                        if ($t['rejected']) $tParts[] = $t['rejected'] . ' rejected';
                                        if ($t['waiting']) $tParts[] = $t['waiting'] . ' waiting';
                                        if ($t['counted']) $tParts[] = $t['counted'] . ' counted (trusted)';
                                        if ($t['checks_passed'] || $t['checks_failed'])
                                            $tParts[] = 'checks ' . $t['checks_passed'] . ' passed, ' . $t['checks_failed'] . ' failed';
                                    @endphp
                                    <div><span class="db-mono">{{ $tq }}</span>: {{ implode(' · ', $tParts) }}</div>
                                @empty
                                    <span class="text-muted">No tasks yet</span>
                                @endforelse
                            @endif
                            </div>
                        </td>
                        <td>
                            @if (!$p->disabled_at)
                                <form method="post" action="{{ route('admin.people.grant', ['id' => $p->id]) }}" class="d-flex gap-1 flex-wrap">
                                    @csrf
                                    <select name="role" class="form-select form-select-sm" style="width: auto;" aria-label="Role">
                                        @foreach ($roles as $r)
                                            <option value="{{ $r }}">{{ $roleLabels[$r] }}</option>
                                        @endforeach
                                    </select>
                                    {{-- Scope: none for a site level, a PROJECT for a project level. A choice,
                                         never free text: GrantScopes checks the pair before anything is written. --}}
                                    <select name="scope" class="form-select form-select-sm" style="width: auto;" aria-label="Project, for a project level"
                                            title="Site levels name no project; Member, Manager and Project admin name one.">
                                        <option value="">Whole site (site levels)</option>
                                        <optgroup label="A project (project levels)">
                                            @foreach ($scopeOptions['projects'] as $sv => $sl)
                                                <option value="{{ $sv }}">Project: {{ $sl }}</option>
                                            @endforeach
                                        </optgroup>
                                    </select>
                                    <button type="submit" class="db-btn db-btn-primary db-btn-sm">Grant</button>
                                </form>
                            @endif
                            @if (config('ask.enabled'))
                                {{-- An account-deletion request: delete their Ask records first (privacy page). --}}
                                <form method="post" action="{{ route('admin.people.forgetAsk', ['id' => $p->id]) }}" class="mt-1"
                                      onsubmit="return confirm('Delete this person\'s private Ask Databook answers?');">
                                    @csrf
                                    <button type="submit" class="db-btn db-btn-sm db-btn-outline">Delete Ask records</button>
                                </form>
                                {{-- Gemini 3.8 Flash in the chat (owner, 2026-10-11): the default is
                                     DeepSeek V4 Flash; an admin chooses either. The api enforces it. --}}
                                @php
                                    $isAdminRow = $p->grants->contains(fn ($g) => $g->role === 'admin');
                                    $hasGemini = is_array($modelGrants)
                                        && collect($modelGrants[(string) $p->id] ?? [])->contains(fn ($g) => ($g['model'] ?? null) === 'gemini');
                                @endphp
                                <div class="small mt-1">
                                    @if ($isAdminRow)
                                        <span class="text-muted">Chat model: may choose Gemini 3.8 Flash (admin)</span>
                                    @elseif ($modelGrants === null)
                                        <span class="text-muted">Chat model grants unavailable</span>
                                    @elseif (!$p->disabled_at)
                                        <form method="post" action="{{ route('admin.people.askModel', ['id' => $p->id]) }}" class="d-inline">
                                            @csrf
                                            <input type="hidden" name="model" value="gemini">
                                            <input type="hidden" name="action" value="{{ $hasGemini ? 'revoke' : 'grant' }}">
                                            @if ($hasGemini)
                                                <span class="db-badge">Gemini 3.8 Flash in chat</span>
                                                <button type="submit" class="db-btn db-btn-sm">Take away Gemini</button>
                                            @else
                                                <button type="submit" class="db-btn db-btn-sm db-btn-outline">Allow Gemini 3.8 Flash in chat</button>
                                            @endif
                                        </form>
                                    @endif
                                </div>
                            @endif
                        </td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>
        @endif

        @if ($showFollowersOnly && $followersOnly)
            {{-- Followers with no account: an address confirmed (or not yet) for updates. Nothing to grant. --}}
            <h2 class="h5">Followers without an account</h2>
            <div class="db-table-wrap">
                <table class="db-table">
                    <thead><tr><th>Email</th><th>First asked</th><th>Last asked</th><th>Follows</th></tr></thead>
                    <tbody>
                    @foreach ($followersOnly as $f)
                        <tr>
                            <td>{{ $f['email'] }}
                                <div class="small text-muted">{{ $f['active'] }} following{{ $f['waiting'] ? ' · ' . $f['waiting'] . ' not confirmed' : '' }}{{ $f['stopped'] ? ' · ' . $f['stopped'] . ' stopped' : '' }}</div>
                            </td>
                            <td class="small" data-order="{{ $f['first_at'] }}">{{ \App\Custom\DateText::date((string) $f['first_at']) }}</td>
                            <td class="small" data-order="{{ $f['last_at'] }}">{{ \App\Custom\DateText::date((string) $f['last_at']) }}</td>
                            <td class="small">
                                @include('admin.partials.person-follows', ['pf' => $f, 'kindNames' => $kindNames])
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @elseif ($show === 'followers' && $followersReadable && !$followersOnly)
            <p class="text-muted">No followers without an account.</p>
        @endif
</x-db.workspace>
@endsection
