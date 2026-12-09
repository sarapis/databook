@extends('layouts.workspace')

@section('content')
{{-- /admin/view-as (App\Http\Controllers\ViewAs; App\Identity\ViewAs): pick a person and
     see Databook as they see it, read-only, for up to an hour; below, every view so far.
     Admin only. Conditional phrases are precomputed (a directive glued to a word
     character is not compiled). --}}
@php
    $errMsg = session('view_as_error');
    $reasons = ['stopped' => 'Stopped', 'expired' => 'Hour ran out', 'signed_out' => 'Signed out',
        'signed_in' => 'Signed in again', 'no_longer_admin' => 'No longer admin',
        'target_unavailable' => 'Account changed'];
    $countNote = count($people) === 1 ? '1 account' : count($people) . ' accounts';
@endphp
<x-db.workspace section="view-as">

        <div class="mb-4">
            <div class="db-eyebrow">Admin · View as</div>
            <h1 class="mb-1">View as</h1>
            <p class="db-page-lead">
                See Databook exactly as one person sees it: their menus, Workspace pages and buttons,
                and the pages that refuse them. It is read-only (nothing can be changed while you look),
                lasts up to {{ $minutes }} minutes, and every view is recorded below.
            </p>
            <p class="small text-muted mb-0">
                Data the api returns is still read as you: lists that are "yours" (follows, chats) show
                your own, and a private project site shows as the public sees it.
            </p>
        </div>

        @if ($errMsg)
            <x-db.alert tone="danger" class="mb-3">{{ $errMsg }}</x-db.alert>
        @endif

        <form method="get" action="{{ route('admin.view-as') }}" class="d-flex gap-2 mb-3" role="search" style="max-width: 520px;">
            <label for="view-as-q" class="visually-hidden">Find a person</label>
            <input id="view-as-q" type="search" name="q" value="{{ $q }}" class="form-control"
                placeholder="Find a person by name or email" autocomplete="off">
            <button type="submit" class="db-btn db-btn-outline"><i class="bi bi-search me-1"></i>Find</button>
        </form>

        <div class="db-table-wrap mb-5">
            <table class="db-table">
                <caption class="visually-hidden">People to view as ({{ $countNote }})</caption>
                <thead>
                    <tr><th>Person</th><th>Grants</th><th class="text-end">View as</th></tr>
                </thead>
                <tbody>
                @forelse ($people as $p)
                    <tr>
                        <td><strong>{{ $p['name'] }}</strong><div class="small text-muted">{{ $p['email'] }}</div></td>
                        <td>{{ $p['about'] }}</td>
                        <td class="text-end">
                            @if ($p['why_not'])
                                <span class="db-badge" title="Admins see everything already; a turned-off account sees nothing.">{{ $p['why_not'] }}</span>
                            @else
                                <form method="post" action="{{ route('admin.view-as.start') }}" class="d-inline">
                                    @csrf
                                    <input type="hidden" name="person_id" value="{{ $p['id'] }}">
                                    <button type="submit" class="db-btn db-btn-sm db-btn-primary" aria-label="View as {{ $p['name'] }}">
                                        <i class="bi bi-eye me-1"></i>View as
                                    </button>
                                </form>
                            @endif
                        </td>
                    </tr>
                @empty
                    <tr><td colspan="3" class="text-muted">No account matches “{{ $q }}”.</td></tr>
                @endforelse
                </tbody>
            </table>
        </div>

        <h2 class="h4">Views so far</h2>
        @if (!$recent)
            <p class="text-muted">No one has viewed as anyone yet.</p>
        @else
            <div class="db-table-wrap">
                <table class="db-table">
                    <thead>
                        <tr><th>Who looked</th><th>As</th><th>Their grants then</th><th>Started</th><th>Ended</th></tr>
                    </thead>
                    <tbody>
                    @foreach ($recent as $r)
                        @php
                            $rRoles = $r['target_roles'] !== '' ? str_replace(',', ', ', $r['target_roles']) : 'none';
                            $rStart = \App\Custom\DateText::dateTime($r['started_at']);
                            $rEnd = $r['ended_at'] ? \Illuminate\Support\Carbon::parse($r['ended_at'])->timezone('America/New_York')->format('g:i a')
                                . ' · ' . ($reasons[$r['end_reason']] ?? $r['end_reason']) : 'In progress';
                        @endphp
                        <tr>
                            <td>{{ $r['admin'] }}</td>
                            <td>{{ $r['target'] }}</td>
                            <td>{{ $rRoles }}</td>
                            <td>{{ $rStart }}</td>
                            <td>{{ $rEnd }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif

</x-db.workspace>
@endsection
