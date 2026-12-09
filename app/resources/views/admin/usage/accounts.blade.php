@extends('layouts.workspace')

@section('content')
{{-- /admin/usage/accounts (UsageAdmin::accountsPage): accounts counted from the accounts database
     (UsageAdmin::accountStats). Counts only; who each person is lives on /admin/people. --}}
@php
    $n = fn ($v) => number_format((int) $v);
    $weeks = $a['weeks'] ?? [];
    $maxWeek = max(1, ...array_map(fn ($w) => (int) $w['n'], $weeks ?: [['n' => 1]]));
    $live = $a ? (int) $a['total'] - (int) $a['disabled'] : 0;
    $totalSub = $a ? $n($a['never_signed_in']) . ' never signed in · ' . $n($a['disabled']) . ' disabled' : '';
    $newSub = $a ? $n($a['new_7d']) . ' in the last 7' : '';
    $signedSub = $a ? $n($a['signed_in_7d']) . ' in the last 7' : '';
    $seenSub = $a ? $n($a['seen_7d']) . ' in the last 7' : '';
    $followSub = 'for an address that followed signed out';
@endphp
<x-db.workspace section="usage">
    @include('admin.usage.partials.tabs', ['tab' => 'accounts'])
    <h1 class="mb-1">Accounts</h1>
    <p class="db-page-lead mb-3">Sign-ups, sign-ins and roles. Who each person is, and their roles, is on <a href="{{ route('admin.people') }}">People</a>.</p>

    @if (!$a)
        <x-db.alert tone="danger" class="mb-3">The accounts database can't be read right now.</x-db.alert>
    @else
        <x-db.stat-grid class="mb-3">
            <x-db.stat label="Accounts" :sub="$totalSub" accent>{{ $n($live) }}</x-db.stat>
            <x-db.stat label="New, last 30 days" :sub="$newSub">{{ $n($a['new_30d']) }}</x-db.stat>
            <x-db.stat label="Signed in, last 30 days" :sub="$signedSub">{{ $n($a['signed_in_30d']) }}</x-db.stat>
            <x-db.stat label="Seen, last 30 days" :sub="$seenSub">{{ $n($a['seen_30d']) }}</x-db.stat>
            <x-db.stat label="Made by a follow" :sub="$followSub">{{ $n($a['from_follow']) }}</x-db.stat>
        </x-db.stat-grid>
        <p class="small text-muted mb-4">
            <strong>Signed in</strong> is the last time a person signed in. <strong>Seen</strong> is the
            last time any of their sign-in methods was used, a session renewed included. An account
            <strong>made by a follow</strong> was made for an email address that followed something signed out;
            its owner may never have signed in.
        </p>

        <div class="row g-4 mb-4">
            <div class="col-lg-7">
                <h2 class="h5">New accounts, week by week</h2>
                <p class="small text-muted mb-2">Weeks start on Monday. Disabled accounts are left out.</p>
                <x-db.table-wrap>
                    <table class="db-table">
                        <thead><tr><th>Week of</th><th>New accounts</th><th class="text-end">Made by a follow</th></tr></thead>
                        <tbody>
                        @foreach (array_reverse($weeks) as $w)
                            <tr>
                                <td class="small text-nowrap">{{ \App\Custom\DateText::date($w['week']) }}</td>
                                <td>@include('admin.usage.partials.bar', ['value' => $w['n'], 'max' => $maxWeek])</td>
                                <td class="text-end">{{ $n($w['from_follow']) }}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </div>
            <div class="col-lg-5">
                <h2 class="h5">Roles held</h2>
                <p class="small text-muted mb-2">People holding each role now, on any project. A person with two roles counts in both.</p>
                <x-db.table-wrap>
                    <table class="db-table">
                        <tbody>
                        @forelse ($a['roles'] as $role => $people)
                            <tr><td>{{ $roleLabels[$role] ?? $role }}</td><td class="text-end">{{ $n($people) }}</td></tr>
                        @empty
                            <tr><td class="text-muted">Nobody holds a role.</td></tr>
                        @endforelse
                        </tbody>
                    </table>
                </x-db.table-wrap>
            </div>
        </div>
    @endif
</x-db.workspace>
@endsection
