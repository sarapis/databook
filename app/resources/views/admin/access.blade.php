@extends('layouts.workspace')

@section('content')
{{-- /admin/access: the access model at a glance (AccessAdmin; docs/ACCESS-MODEL-PLAN.md §4).
     Every review queue with the project whose Managers decide it, and every level with what it
     opens and who holds it. Admin only. Every conditional phrase is precomputed (a directive
     glued to a word character is not compiled). --}}
@php
    $adminNames = implode(', ', array_column($admins, 'name'));
    $adminCount = count($admins);
    $adminNote = $adminCount === 1 ? '1 admin' : $adminCount . ' admins';
    $queueCount = count($queues);
@endphp
<x-db.workspace section="access">

        <div class="mb-4">
            <div class="db-eyebrow">Admin · Access</div>
            <h1 class="mb-1">{{ $queueCount }} review queues</h1>
            <p class="db-page-lead">
                Each queue is decided by the Managers of the project that owns it; admins decide
                every one ({{ $adminNote }}: {{ $adminNames }}). Site levels are granted on
                <a href="{{ route('admin.people') }}">People</a>, project levels on each project's
                Members page.
            </p>
        </div>

        @if ($reviewDown)
            <x-db.alert tone="warning" class="mb-3">The review queues could not be read from the API ({{ $reviewDown }}). Levels and holders below are still current.</x-db.alert>
        @endif

        <h2 class="h4">Queues</h2>
        <div class="db-table-wrap mb-5">
            <table class="db-table">
                <thead>
                    <tr><th>Queue</th><th class="text-end">Awaiting</th><th>Owned by</th><th>Who decides it (besides admins)</th></tr>
                </thead>
                <tbody>
                @foreach ($queues as $q)
                    @php
                        $qAwaiting = $q['awaiting'] === null ? '—' : number_format($q['awaiting']);
                        $qAwaitingOrder = $q['awaiting'] ?? -1;
                        $qOwners = implode(', ', $q['projects']);
                    @endphp
                    <tr>
                        <td>
                            <a href="{{ $q['href'] }}"><strong>{{ $q['name'] }}</strong></a>
                            <div class="small text-muted">{{ $q['question'] }}</div>
                            @if ($q['error'])
                                <div class="small text-danger">Could not be counted: {{ $q['error'] }}</div>
                            @endif
                        </td>
                        <td class="text-end" data-order="{{ $qAwaitingOrder }}">{{ $qAwaiting }}</td>
                        <td class="small">{{ $qOwners }}</td>
                        <td class="small">
                            @forelse ($q['people'] as $p)
                                <div>{{ $p['name'] }}</div>
                            @empty
                                <span class="text-muted">Nobody</span>
                            @endforelse
                        </td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>

        <h2 class="h4">Levels</h2>
        <p class="small mb-3" style="max-width: 48rem;">
            Only admins sign in strongly (Google, GitHub or a passkey; the emailed link and LinkedIn
            are refused). Everyone else may use any sign-in, the email link included.
        </p>
        <div class="db-table-wrap mb-5">
            <table class="db-table">
                <thead>
                    <tr><th>Level</th><th>Opens</th><th class="text-end">Holders</th><th>Sign-in</th></tr>
                </thead>
                <tbody>
                @foreach ($levels as $l)
                    @php
                        $lSignin = $l['strong'] ? 'Strong' : 'Standard';
                        $lBadge = $l['strong'] ? 'db-badge db-badge-success' : 'db-badge';
                    @endphp
                    <tr>
                        <td><strong>{{ $l['label'] }}</strong></td>
                        <td class="small">{{ $l['opens'] }}</td>
                        <td class="text-end">{{ number_format($l['holders']) }}</td>
                        <td><span class="{{ $lBadge }}">{{ $lSignin }}</span></td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>

        @if ($legacy)
            <h2 class="h4">Legacy grants waiting for the migration</h2>
            <p class="small mb-3" style="max-width: 48rem;">
                These read as what they will become until <code>php artisan identity:migrate-roles</code>
                rewrites them (docs/ACCESS-MODEL-PLAN.md §6).
            </p>
            <div class="db-table-wrap">
                <table class="db-table">
                    <thead><tr><th>Person</th><th>Grant</th></tr></thead>
                    <tbody>
                    @foreach ($legacy as $g)
                        @php $gWhere = $g['scope'] ? ' (' . \App\Identity\GrantScopes::describe($g['scope']) . ')' : ''; @endphp
                        <tr><td>{{ $g['name'] }}</td><td>{{ $g['label'] }}{{ $gWhere }}</td></tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif
</x-db.workspace>
@endsection
