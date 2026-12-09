@extends('layouts.workspace')

@section('content')
{{-- /admin/usage/following: who follows what, counted (owner, 2026-12-07). Counts and the
     follows' own labels from the api (/restricted/follows/overview, a signed-in admin's); the
     split by account from the accounts database (PeopleAdmin::followerAccounts). No address is
     on this page: who each person follows is on /admin/people. PeopleAdmin refuses anyone
     without the admin grant. Every conditional phrase is precomputed in the block below. --}}
@php
    $o = $overview;
    $kinds = $o['kinds'] ?? [];
    $t = $o['totals'] ?? [];
    $rd = $o['readers'] ?? [];
    $weeks = $o['weeks'] ?? [];
    $fa = $followerAccounts;
    $n = fn ($v) => number_format((int) $v);
    $maxActive = max(1, ...array_map(fn ($w) => (int) $w['active'], $weeks ?: [['active' => 1]]));
    $ranked = array_values(array_filter($kinds, fn ($k) => $k['ranked'] && $k['top']));
    $unranked = array_values(array_filter($kinds, fn ($k) => !$k['ranked']));
    $unrankedNames = implode(', ', array_map(fn ($k) => $k['name'], $unranked));
    $readersSub = isset($rd['waiting_only']) && $rd['waiting_only'] ? $n($rd['waiting_only']) . ' more waiting to confirm' : 'with a confirmed follow';
    $activeSub = '+' . $n($t['started_7d'] ?? 0) . ' started, ' . $n($t['stopped_7d'] ?? 0) . ' stopped in 7 days';
@endphp
<x-db.workspace section="usage">
        @include('admin.usage.partials.tabs', ['tab' => 'following'])
        <div class="mb-4">
            <h1 class="mb-1">Who follows what</h1>
            <p class="db-page-lead">
                Everything people follow on Databook, counted. A <strong>reader</strong> is an email
                address with at least one confirmed follow. A follow is <strong>active</strong> once
                confirmed (a follow made signed in is confirmed at once) and until it is stopped.
                To see what one person follows, open them on <a href="{{ route('admin.people', ['show' => 'followers']) }}">People › Followers</a>.
            </p>
        </div>

        @if (!$o)
            <x-db.alert tone="warning" class="mb-3">The follow counts could not be read just now.</x-db.alert>
        @else

        <x-db.stat-grid class="mb-4">
            <x-db.stat label="Readers" :sub="$readersSub" accent>{{ $n($rd['readers'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Active follows" :sub="$activeSub">{{ $n($t['active'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Email" :sub="$n($rd['weekly'] ?? 0) . ' weekly · ' . $n($rd['no_email'] ?? 0) . ' no email'">{{ $n($rd['daily'] ?? 0) }} daily</x-db.stat>
            @if ($fa)
                <x-db.stat label="Readers with an account" :sub="$n($fa['never_signed_in']) . ' never signed in · ' . $n($fa['no_account']) . ' no account'">{{ $n($fa['signed_in']) }} signed in</x-db.stat>
            @endif
        </x-db.stat-grid>
        @if (!$fa)
            <p class="small text-muted">Readers by account could not be read just now.</p>
        @endif

        <h2 class="h5">By kind</h2>
        <p class="small text-muted mb-2">
            <strong>Readers</strong> and <strong>targets</strong> (the different things followed) are
            each kind's own: a reader who follows two kinds counts in both. <strong>By email</strong>
            was asked for signed out and confirmed from the email; <strong>feed only</strong> sends no
            email; <strong>last 7 days</strong> is follows started and stopped. Requests never confirmed are deleted after {{ (int) ($o['unconfirmed_days'] ?? 7) }} days, so
            <strong>not confirmed</strong> is only the last ones.
        </p>
        <div class="db-table-wrap mb-4">
            <table class="db-table">
                <thead>
                    <tr><th>Kind</th><th class="text-end">Active</th><th class="text-end">Readers</th><th class="text-end">Targets</th>
                        <th class="text-end">By email</th><th class="text-end">Signed in</th><th class="text-end">Feed only</th>
                        <th class="text-end">Not confirmed</th><th class="text-end">Stopped</th>
                        <th class="text-end">Last 7 days</th></tr>
                </thead>
                <tbody>
                @foreach ($kinds as $k)
                    <tr>
                        <td>{{ $k['name'] }}</td>
                        <td class="text-end"><strong>{{ $n($k['active']) }}</strong></td>
                        <td class="text-end">{{ $n($k['readers']) }}</td>
                        <td class="text-end">{{ $n($k['targets']) }}</td>
                        <td class="text-end">{{ $n($k['by_email']) }}</td>
                        <td class="text-end">{{ $n($k['signed_in']) }}</td>
                        <td class="text-end">{{ $n($k['feed_only']) }}</td>
                        <td class="text-end">{{ $n($k['waiting']) }}</td>
                        <td class="text-end">{{ $n($k['stopped']) }}</td>
                        <td class="text-end text-nowrap">+{{ $n($k['started_7d']) }} <span class="text-muted">−{{ $n($k['stopped_7d']) }}</span></td>
                    </tr>
                @endforeach
                    <tr class="fw-bold"><td>All kinds</td><td class="text-end">{{ $n($t['active'] ?? 0) }}</td><td class="text-end">{{ $n($rd['readers'] ?? 0) }}</td><td></td>
                        <td class="text-end">{{ $n($t['by_email'] ?? 0) }}</td><td class="text-end">{{ $n($t['signed_in'] ?? 0) }}</td>
                        <td class="text-end">{{ $n($t['feed_only'] ?? 0) }}</td><td class="text-end">{{ $n($t['waiting'] ?? 0) }}</td>
                        <td class="text-end">{{ $n($t['stopped'] ?? 0) }}</td>
                        <td class="text-end text-nowrap">+{{ $n($t['started_7d'] ?? 0) }} <span class="text-muted">−{{ $n($t['stopped_7d'] ?? 0) }}</span></td></tr>
                </tbody>
            </table>
        </div>

        <div class="row g-4 mb-4">
            <div class="col-lg-7">
                <h2 class="h5">Week by week</h2>
                <p class="small text-muted mb-2">
                    Weeks start on Monday (UTC). <strong>Active</strong> is at the week's end.
                    <strong>New readers</strong> are addresses whose first confirmed follow fell that week;
                    a reader who has since stopped everything is no longer counted (a stop deletes the address).
                </p>
                <div class="db-table-wrap">
                    <table class="db-table">
                        <thead><tr><th>Week of</th><th class="text-end">Started</th><th class="text-end">Stopped</th>
                            <th class="text-end">New readers</th><th>Active at its end</th></tr></thead>
                        <tbody>
                        @foreach ($weeks as $w)
                            @php $pct = round(100 * (int) $w['active'] / $maxActive, 1); @endphp
                            <tr>
                                <td class="small">{{ \App\Custom\DateText::date($w['week']) }}</td>
                                <td class="text-end">{{ $n($w['started']) }}</td>
                                <td class="text-end">{{ $n($w['stopped']) }}</td>
                                <td class="text-end">{{ $n($w['new_readers']) }}</td>
                                <td style="min-width: 10rem;">
                                    <div class="d-flex align-items-center gap-2">
                                        <div class="flex-grow-1" aria-hidden="true" style="background: var(--db-bg-tertiary); height: .5rem; border-radius: .25rem;">
                                            <div style="width: {{ $pct }}%; height: 100%; border-radius: .25rem; background: var(--db-primary);"></div>
                                        </div>
                                        <span class="small">{{ $n($w['active']) }}</span>
                                    </div>
                                </td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
            </div>
            <div class="col-lg-5">
                <h2 class="h5">How much each reader follows</h2>
                <div class="db-table-wrap">
                    <table class="db-table">
                        <tbody>
                            <tr><td>One follow</td><td class="text-end">{{ $n($rd['one_follow'] ?? 0) }}</td></tr>
                            <tr><td>Two to five</td><td class="text-end">{{ $n($rd['two_to_five'] ?? 0) }}</td></tr>
                            <tr><td>More than five</td><td class="text-end">{{ $n($rd['over_five'] ?? 0) }}</td></tr>
                            <tr><td>More than one kind</td><td class="text-end">{{ $n($rd['several_kinds'] ?? 0) }}</td></tr>
                            <tr><td>The most one reader follows</td><td class="text-end">{{ $n($rd['most_follows'] ?? 0) }}</td></tr>
                        </tbody>
                    </table>
                </div>
            </div>
        </div>

        <h2 class="h5">Most followed</h2>
        <p class="small text-muted mb-2">
            The {{ (int) ($o['top_n'] ?? 10) }} most-followed of each kind, by readers.
            @if ($unrankedNames)
                {{ $unrankedNames }} is counted above but never ranked: each one is a person's own place.
            @endif
        </p>
        @if (!$ranked)
            <p class="text-muted">Nothing is followed yet.</p>
        @else
        <div class="row g-3 mb-4">
            @foreach ($ranked as $k)
                <div class="col-md-6 col-xl-4">
                    <x-db.card>
                        <h3 class="h6 mb-2">{{ $k['name'] }} <span class="text-muted small">· {{ $n($k['targets']) }} followed</span></h3>
                        <ol class="small mb-0 ps-3">
                            @foreach ($k['top'] as $tt)
                                <li class="d-flex justify-content-between gap-2"><span>{{ $tt['label'] }}</span><span class="text-muted text-nowrap">{{ $n($tt['followers']) }}</span></li>
                            @endforeach
                        </ol>
                    </x-db.card>
                </div>
            @endforeach
        </div>
        @endif
        @endif

</x-db.workspace>
@endsection
