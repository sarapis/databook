@extends('layouts.workspace')

@section('head')
	<meta name="robots" content="noindex, nofollow" />
@endsection

@php
    // Read by the page only; set here, unconditionally.
    $A = \App\Http\Controllers\AskUsageAdmin::class;
    $rec = (bool) ($m['recorded'] ?? false);
    $cov = $m['coverage'] ?? ['days' => 0, 'ok' => 0, 'partial' => [], 'missing' => []];
    $win = (int) ($m['window_days'] ?? 30);
    $weeks = $m['weeks'] ?? [];
    $peak = max(1, ...array_map(fn ($w) => (int) $w['outside'], $weeks ?: [['outside' => 0]]));
    $clients = $m['clients'] ?? [];
    $outsideClients = array_values(array_filter($clients, fn ($c) => empty($c['own'])));
    $ownClients = array_values(array_filter($clients, fn ($c) => !empty($c['own'])));
    $tools = $m['tools'] ?? [];
    $unused = $m['unused'] ?? [];
    $dayList = fn ($days) => implode(', ', array_map(fn ($d) => $A::when($d), $days));
    $apiRows = ($api['collected'] ?? false) ? ($api['api'] ?? []) : [];
@endphp

@section('content')
{{-- /admin/usage/mcp (UsageAdmin::mcp; was /admin/mcp-usage, #1650): the public MCP server's use and the
     public api's, ADMINS ONLY. The MCP figures are routers/mcp_usage.py's (their one owner), the api's
     routers/usage.py's /api; both from the nightly rollup of the logs (scripts/usage-rollup.sh). --}}
<x-db.workspace section="usage">
    @include('admin.usage.partials.tabs', ['tab' => 'mcp'])
    <div class="mb-3">
        <h1 class="mb-1">MCP &amp; API</h1>
        <p class="db-page-lead">Who calls Databook's public MCP server from their own AI tool, and which tools they call.
            Counted each night from the server's log, by day, tool and kind of client: never what anyone asked.
            Databook's own callers (the daily tool audit, and the Ask Databook chat and its evals) are counted apart.</p>
    </div>

    @if ($m === null)
        <div class="db-alert db-alert-danger" role="alert"><i class="bi bi-exclamation-triangle"></i>
            <div class="db-alert-body">Usage can't be read right now (api status {{ (int) $apiStatus }}).</div></div>
    @elseif (!$rec)
        <div class="db-alert db-alert-info" role="status"><i class="bi bi-info-circle"></i>
            <div class="db-alert-body">Nothing recorded yet: the nightly count (scripts/usage-rollup.sh) has not run on this server.</div></div>
    @else
        @if ($cov['missing'] || $cov['partial'])
            <div class="db-alert db-alert-warning mb-3" role="note"><i class="bi bi-calendar-x"></i>
                <div class="db-alert-body">
                    <strong>{{ (int) $cov['ok'] }} of {{ (int) $cov['days'] }} days in the last {{ $win }} are fully counted.</strong>
                    @if ($cov['missing']) Not counted: {{ $dayList($cov['missing']) }}. @endif
                    @if ($cov['partial']) Counted from part of the day only: {{ $dayList($cov['partial']) }}. @endif
                    A day not counted is unknown, not quiet: read every figure below against this.
                </div></div>
        @else
            <p class="small text-muted mb-3">All {{ (int) $cov['days'] }} of the last {{ $win }} days are fully counted.</p>
        @endif
        @if (empty($m['own_split_from']))
            <p class="small text-muted mb-3">Until the nightly count first names Databook's own AI apart, the chat's and its evals' calls read as "Other client" below and are counted as outside use.</p>
        @elseif (($m['first_day'] ?? '') < $m['own_split_from'])
            <p class="small text-muted mb-3">Before {{ $A::when($m['own_split_from']) }}, the Ask Databook chat's and its evals' calls were counted as "Other client", so weeks before then overstate outside use.</p>
        @endif

        <x-db.stat-grid class="mb-4">
            <x-db.stat :label="'Outside calls, last ' . $win . ' days'" :sub="count($outsideClients) . ' kinds of client'" accent>{{ number_format($m['totals']['outside'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Tools called from outside" :sub="'of ' . (count($tools) + count($unused)) . ' on the server'">{{ count($tools) }}</x-db.stat>
            <x-db.stat :label="'Databook\'s own calls, last ' . $win . ' days'" sub="audit, chat and evals">{{ number_format($m['totals']['own'] ?? 0) }}</x-db.stat>
            <x-db.stat label="Counted since" :sub="'newest ' . $A::when($m['last_day'] ?? null)">{{ $A::when($m['first_day'] ?? null) }}</x-db.stat>
        </x-db.stat-grid>

        <h2 class="h4" id="weeks">By week</h2>
        <div class="table-responsive mb-4">
            <table class="table db-table">
                <thead><tr><th>Week of</th><th class="db-num">Outside calls</th><th style="width:40%"><span class="visually-hidden">Bar</span></th>
                    <th class="db-num text-muted">Databook's own</th><th class="db-num">Days counted</th></tr></thead>
                <tbody>
                @forelse ($weeks as $w)
                    <tr><td>{{ $A::when($w['week']) }}</td>
                        <td class="db-num"><strong>{{ number_format((int) $w['outside']) }}</strong></td>
                        <td><div style="height:10px;border-radius:5px;background:var(--db-primary);width:{{ round(100 * (int) $w['outside'] / $peak, 1) }}%"></div></td>
                        <td class="db-num text-muted">{{ number_format((int) $w['own']) }}</td>
                        <td class="db-num">{{ (int) $w['days'] }} of 7</td></tr>
                @empty
                    <tr><td colspan="5">No calls recorded in the last weeks.</td></tr>
                @endforelse
                </tbody>
            </table>
        </div>

        <h2 class="h4" id="clients">Who calls, last {{ $win }} days</h2>
        <p class="small text-muted mb-2">By kind of client, from the User-Agent each one sends. "Browser-shaped" is not a person: crawlers send browser User-Agents.</p>
        <div class="table-responsive mb-4">
            <table class="table db-table">
                <thead><tr><th>Client</th><th class="db-num">Calls</th><th class="db-num">Tools</th><th class="db-num">Days</th></tr></thead>
                <tbody>
                @forelse ($outsideClients as $c)
                    <tr><td>{{ $c['label'] }} @if ($c['label'] !== $c['client'])<span class="db-mono small text-muted">{{ $c['client'] }}</span>@endif</td>
                        <td class="db-num">{{ number_format((int) $c['calls']) }}</td><td class="db-num">{{ (int) $c['tools'] }}</td><td class="db-num">{{ (int) $c['days'] }}</td></tr>
                @empty
                    <tr><td colspan="4">No outside calls in the last {{ $win }} days.</td></tr>
                @endforelse
                @foreach ($ownClients as $c)
                    <tr class="text-muted"><td>{{ $c['label'] }} <span class="db-badge db-badge-neutral">Databook's own</span></td>
                        <td class="db-num">{{ number_format((int) $c['calls']) }}</td><td class="db-num">{{ (int) $c['tools'] }}</td><td class="db-num">{{ (int) $c['days'] }}</td></tr>
                @endforeach
                </tbody>
            </table>
        </div>

        <h2 class="h4" id="tools">Tools called from outside, last {{ $win }} days</h2>
        <p class="small text-muted mb-2">Sessions are counted per day: one session that calls a tool on two days counts twice. Whether the chat may use a tool is set on
            <a href="{{ route('admin.ask-tools') }}">Ask Databook tools</a>.</p>
        <div class="table-responsive mb-4">
            <table class="table db-table">
                <thead><tr><th>Tool</th><th>Group</th><th class="db-num">Calls</th><th class="db-num">Sessions</th><th class="db-num">Days</th><th>Last called</th></tr></thead>
                <tbody>
                @forelse ($tools as $t)
                    <tr><td><div>{{ $t['title'] }}</div><div class="db-mono small text-muted">{{ $t['name'] }}</div></td>
                        <td>{{ $t['group'] ? ucfirst($t['group']) : 'no longer on the server' }}</td>
                        <td class="db-num">{{ number_format((int) $t['calls']) }}</td><td class="db-num">{{ number_format((int) $t['sessions']) }}</td>
                        <td class="db-num">{{ (int) $t['days'] }}</td><td>{{ $A::when($t['last_day'] ?? null) }}</td></tr>
                @empty
                    <tr><td colspan="6">No tool was called from outside in the last {{ $win }} days.</td></tr>
                @endforelse
                </tbody>
            </table>
        </div>

        @if ($unused)
            <h2 class="h4" id="unused">Not called from outside, last {{ $win }} days</h2>
            <p class="small text-muted mb-2">{{ count($unused) }} {{ count($unused) === 1 ? 'tool' : 'tools' }} on the server that no outside caller used in the window.</p>
            <ul class="small mb-4" style="columns:2 18rem">
                @foreach ($unused as $t)
                    <li>{{ $t['title'] }} <span class="db-mono text-muted">{{ $t['name'] }}</span> <span class="text-muted">· {{ ucfirst($t['group']) }}</span></li>
                @endforeach
            </ul>
        @endif
    @endif

    <h2 class="h4" id="api">The public api, last {{ (int) ($api['window_days'] ?? 30) }} days</h2>
    @if ($api === null)
        <p class="text-muted">The api's counts can't be read right now (api status {{ (int) $apiStatus2 }}).</p>
    @elseif (!($api['collected'] ?? false))
        <p class="text-muted">Nothing recorded yet: the nightly count has not run on this server.</p>
    @else
        <p class="small text-muted mb-2">
            Requests to the api's public paths, grouped, by kind of client; days as above. <strong>Address-days</strong>
            adds up each day's different addresses: one caller on three days counts three.
        </p>
        @if (!$apiRows)
            <p class="text-muted">No request in the window.</p>
        @else
        <div class="table-responsive mb-4">
            <table class="table db-table">
                <thead><tr><th>Path group</th><th>Client</th><th class="db-num">Requests</th><th class="db-num">Address-days</th></tr></thead>
                <tbody>
                @foreach ($apiRows as $a)
                    <tr><td class="db-mono small">{{ $a['path'] }}</td><td class="db-mono small">{{ $a['client'] }}</td>
                        <td class="db-num">{{ number_format((int) $a['requests']) }}</td><td class="db-num">{{ number_format((int) $a['ip_days']) }}</td></tr>
                @endforeach
                </tbody>
            </table>
        </div>
        @endif
    @endif
</x-db.workspace>
@endsection
