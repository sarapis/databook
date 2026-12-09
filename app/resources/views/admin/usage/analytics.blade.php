@extends('layouts.workspace')

@section('content')
{{-- /admin/usage/analytics (UsageAdmin::analytics): Google Analytics, as build_ga_usage.py fetched it
     nightly into Postgres (api /restricted/usage/analytics, modules/ga4usage). The api never calls Google
     per request. A reader is a session from the United States that GA counts as engaged: raw traffic is
     mostly bots. Counts only. --}}
@php
    $n = fn ($v) => number_format((int) $v);
    $ok = $u && ($u['collected'] ?? false);
    $tot = $ok ? $u['totals'] : [];
    $users = $ok ? ($u['users'] ?? null) : null;
    $dayRows = $ok ? $u['days'] : [];
    $maxDay = max(1, ...array_map(fn ($d) => (int) $d['readers'], $dayRows ?: [['readers' => 1]]));
    $sections = $ok ? $u['sections'] : [];
    $maxHours = max(0.1, ...array_map(fn ($x) => (float) $x['hours'], $sections ?: [['hours' => 0.1]]));
    $channels = $ok ? $u['channels'] : [];
    $pages = $ok ? $u['pages'] : [];
    $events = $ok ? $u['events'] : [];
    $gaps = $ok ? ($u['coverage']['tag_broken'] ?? []) : [];
    $gapSet = array_flip($gaps);
    $usersValue = $users && $users['us'] !== null ? $n($users['us']) : '–';
    $usersSub = $users && $users['all'] !== null ? $n($users['all']) . ' in all, bots included' : 'for 7, 30 or 90 days only';
    $readersSub = $ok ? $n($tot['us_sessions']) . ' US sessions in all' : '';
    $hoursSub = 'time on the page, US';
    $viewsSub = 'US page views';
    $fetched = $ok && $u['fetched_at'] ? \App\Custom\DateText::dateTime($u['fetched_at']) : null;
    $gapText = $gaps ? \App\Custom\DateText::date($gaps[0]) . ' to ' . \App\Custom\DateText::date($gaps[count($gaps) - 1]) : '';
@endphp
<x-db.workspace section="usage">
    @include('admin.usage.partials.tabs', ['tab' => 'analytics'])
    <h1 class="mb-1">Analytics</h1>
    <p class="db-page-lead mb-3">Google Analytics, fetched each night. Unlike the server's logs it can tell people from bots, roughly.</p>
    @include('admin.usage.partials.window', ['days' => $days, 'routeName' => 'admin.usage.analytics'])

    @if ($u === null)
        <x-db.alert tone="danger" class="mb-3">
            These figures can't be read right now (api status {{ (int) $apiStatus }}).
            @if ($apiDetail && is_string($apiDetail))<div class="small mt-1">{{ $apiDetail }}</div>@endif
        </x-db.alert>
    @elseif (!$ok)
        <x-db.alert tone="info" class="mb-3">Not collected on this server yet: <code>build_ga_usage.py</code> has never written its tables here.</x-db.alert>
    @else
        @include('admin.usage.partials.coverage', ['cov' => $u['coverage'], 'what' => 'The nightly fetch'])
        @if ($gaps)
            <x-db.alert tone="warning" icon="exclamation-triangle" class="mb-3">
                The site's analytics tag was broken from {{ $gapText }} ({{ count($gaps) }} {{ count($gaps) === 1 ? 'day' : 'days' }} in this window):
                those days are missing data, not quiet ones. Totals below are short by them.
            </x-db.alert>
        @endif

        <x-db.stat-grid class="mb-3">
            <x-db.stat label="Readers" :sub="$readersSub" accent>{{ $n($tot['readers']) }}</x-db.stat>
            <x-db.stat label="US users" :sub="$usersSub">{{ $usersValue }}</x-db.stat>
            <x-db.stat label="Reading hours" :sub="$hoursSub">{{ number_format((float) $tot['hours'], 1) }}</x-db.stat>
            <x-db.stat label="Page views" :sub="$viewsSub">{{ $n($tot['views']) }}</x-db.stat>
        </x-db.stat-grid>
        <p class="small text-muted mb-4">
            A <strong>reader</strong> is a session from the United States that Google counts as engaged (ten
            seconds or more, two pages, or a key event). Raw traffic is mostly bots that Google does not
            filter, so every figure here but "in all" is the United States only. Users are counted over the
            whole window, never added up day by day. One stream of the property ({{ $u['stream_id'] }}) is
            counted, so no hit counts twice.
            @if ($fetched) Fetched {{ $fetched }}. @endif
        </p>

        <div class="row g-4 mb-4">
            <div class="col-lg-6">
                <h2 class="h5">Day by day</h2>
                <x-db.table-wrap>
                    <table class="db-table">
                        <thead><tr><th>Day</th><th>Readers</th><th class="text-end">Hours</th><th class="text-end">All sessions</th></tr></thead>
                        <tbody>
                        @foreach (array_reverse($dayRows) as $d)
                            <tr @class(['text-muted' => isset($gapSet[$d['day']])])>
                                <td class="small text-nowrap">{{ \App\Custom\DateText::date($d['day']) }}@if (isset($gapSet[$d['day']])) <span class="small">(tag broken)</span>@endif</td>
                                <td>@include('admin.usage.partials.bar', ['value' => $d['readers'], 'max' => $maxDay])</td>
                                <td class="text-end">{{ number_format((float) $d['hours'], 1) }}</td>
                                <td class="text-end text-muted">{{ $n($d['all_sessions']) }}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </div>
            <div class="col-lg-6">
                <h2 class="h5">What they read</h2>
                <p class="small text-muted mb-2">By section of the site, ranked by reading time. A reader who reads two sections counts in both.</p>
                <x-db.table-wrap class="mb-4">
                    <table class="db-table">
                        <thead><tr><th>Section</th><th>Reading hours</th><th class="text-end">Readers</th><th class="text-end">Views</th></tr></thead>
                        <tbody>
                        @forelse ($sections as $x)
                            <tr>
                                <td>{{ $x['section'] }}</td>
                                <td>
                                    <div class="d-flex align-items-center gap-2">
                                        <div class="flex-grow-1" aria-hidden="true" style="background: var(--db-bg-tertiary); height: .5rem; border-radius: .25rem; min-width: 6rem;">
                                            <div style="width: {{ round(100 * $x['hours'] / $maxHours, 1) }}%; height: 100%; border-radius: .25rem; background: var(--db-primary);"></div>
                                        </div>
                                        <span class="small text-nowrap">{{ number_format((float) $x['hours'], 1) }}</span>
                                    </div>
                                </td>
                                <td class="text-end">{{ $n($x['readers']) }}</td>
                                <td class="text-end">{{ $n($x['views']) }}</td>
                            </tr>
                        @empty
                            <tr><td colspan="4" class="text-muted">None in this window.</td></tr>
                        @endforelse
                        </tbody>
                    </table>
                </x-db.table-wrap>

                <h2 class="h5">How they came</h2>
                <p class="small text-muted mb-2">Google's channel for each session. "AI Assistant" is a visit from a chat assistant's answer.</p>
                <x-db.table-wrap>
                    <table class="db-table">
                        <thead><tr><th>Channel</th><th class="text-end">Readers</th><th class="text-end">US sessions</th></tr></thead>
                        <tbody>
                        @forelse ($channels as $c)
                            <tr><td>{{ $c['channel'] }}</td><td class="text-end">{{ $n($c['readers']) }}</td><td class="text-end text-muted">{{ $n($c['sessions']) }}</td></tr>
                        @empty
                            <tr><td colspan="3" class="text-muted">None in this window.</td></tr>
                        @endforelse
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </div>
        </div>

        <div class="row g-4 mb-4">
            <div class="col-lg-7">
                <h2 class="h5">Most viewed pages</h2>
                <p class="small text-muted mb-2">By US page views. Each day keeps its most-viewed pages; the rest of a day's views are counted in the totals only.</p>
                <x-db.table-wrap>
                    <table class="db-table">
                        <thead><tr><th>Page</th><th class="text-end">Views</th><th class="text-end">Hours</th></tr></thead>
                        <tbody>
                        @forelse ($pages as $p)
                            <tr><td class="small"><a href="{{ $p['path'] }}" class="db-mono">{{ $p['path'] }}</a></td>
                                <td class="text-end">{{ $n($p['views']) }}</td><td class="text-end">{{ number_format((float) $p['hours'], 1) }}</td></tr>
                        @empty
                            <tr><td colspan="3" class="text-muted">None in this window.</td></tr>
                        @endforelse
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </div>
            <div class="col-lg-5">
                <h2 class="h5">What they did</h2>
                <p class="small text-muted mb-2">The site's own events, United States. Follows and sign-ups are counted exactly on <a href="{{ route('admin.usage.following') }}">Following</a> and <a href="{{ route('admin.usage.accounts') }}">Accounts</a>; these are Google's view of them.</p>
                <x-db.table-wrap>
                    <table class="db-table">
                        <tbody>
                        @foreach ($events as $e)
                            <tr><td>{{ $e['label'] }} <span class="db-mono small text-muted">{{ $e['event'] }}</span></td><td class="text-end">{{ $n($e['count']) }}</td></tr>
                        @endforeach
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </div>
        </div>
    @endif
</x-db.workspace>
@endsection
