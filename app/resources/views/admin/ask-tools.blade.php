@extends('layouts.workspace')

@section('head')
	<meta name="robots" content="noindex, nofollow" />
@endsection

@php
    // Read by the page only; set here, unconditionally.
    $groups = is_array($t['groups'] ?? null) ? $t['groups'] : [];
    $run = is_array($t['eval_run'] ?? null) ? $t['eval_run'] : null;
    $evalOk = (bool) ($t['eval_available'] ?? false);
    $when = fn ($v) => \App\Http\Controllers\AskUsageAdmin::when($v);
    // Outside use (routers/mcp_usage.py): null before the nightly count has run, false when unreadable.
    $usage = $t['usage'] ?? null;
    $usageOk = is_array($usage);
    $usageCov = $usageOk ? ($usage['coverage'] ?? []) : [];
    $offCount = 0;
    foreach ($groups as $g)
        foreach ($g['tools'] ?? [] as $row)
            if (!empty($row['off']))
                $offCount++;
@endphp

@section('content')
{{-- /admin/ask/tools (AskToolsAdmin, #1617): which Databook MCP tools Ask Databook may use, ADMINS ONLY.
     Every tool is on unless switched off here; tools that write or name employees are never offered.
     Every value is the api's (routers/ask_tools.py, /restricted/ask-tools). --}}
<x-db.workspace section="ask-tools">
    <div class="mb-3">
        <div class="db-eyebrow">Admin</div>
        <h1 class="mb-1">Ask Databook tools</h1>
        <p class="db-page-lead">Every Databook MCP tool is in the chat unless you switch it off here. Each says when the
            chat should use it, and how it did in the newest eval run. A switch takes effect within a few minutes, with no deploy.</p>
        <p class="db-page-lead">These switches cover the Ask Databook chat in the Workspace and the short chat on public pages, nothing else.
            A project site's assistant and the AI helpers (such as the job finder) choose their own tools and do not read them.</p>
    </div>

    @if (session('toolOk'))
        <div class="db-alert db-alert-success mb-3" role="status"><i class="bi bi-check-circle"></i><div class="db-alert-body">{{ session('toolOk') }}</div></div>
    @endif
    @if (session('toolError'))
        <div class="db-alert db-alert-danger mb-3" role="alert"><i class="bi bi-exclamation-triangle"></i><div class="db-alert-body">{{ session('toolError') }}</div></div>
    @endif

    @if ($t === null)
        <div class="db-alert db-alert-danger" role="alert"><i class="bi bi-exclamation-triangle"></i>
            <div class="db-alert-body">The tools can't be read right now. Try again in a few minutes.</div></div>
    @else
        <p class="small text-muted mb-3">
            @if ($run)
                Eval check: <strong>{{ $run['label'] ?? 'run' }}</strong>{{ !empty($run['run_on']) ? ', ' . $when($run['run_on']) : '' }}{{ !empty($run['agent_model']) ? ' (' . $run['agent_model'] . ')' : '' }}:
                the questions in that run that called each tool, and how many it got right. A check, not a gate: nothing waits on it.
            @elseif ($evalOk)
                No eval run is recorded yet, so every tool reads "unmeasured".
            @else
                The eval check can't be read right now; the switches still work.
            @endif
            @if ($offCount) {{ $offCount === 1 ? 'One tool is' : $offCount . ' tools are' }} switched off. @endif
        </p>
        <p class="small text-muted mb-3">
            @if ($usageOk)
                Outside use: calls to the public MCP server from people's own AI tools over the last {{ (int) $usage['window_days'] }} days, not counting Databook's own audit, chat and evals
                ({{ (int) ($usageCov['ok'] ?? 0) }} of {{ (int) ($usageCov['days'] ?? 0) }} days fully counted). Who calls, by week:
                <a href="{{ route('admin.usage.mcp') }}">MCP usage</a>.
            @elseif ($usage === false)
                Outside use can't be read right now.
            @else
                Outside use is not recorded on this server yet.
            @endif
        </p>

        @foreach ($groups as $g)
            <h2 class="h5 mt-4 mb-1" id="group-{{ $g['name'] }}">{{ ucfirst($g['name']) }}</h2>
            @if (!empty($g['summary']))<p class="small text-muted mb-2">{{ $g['summary'] }}</p>@endif
            <div class="table-responsive mb-2">
                <table class="table db-table align-middle">
                    <thead><tr><th>Tool</th><th>When the chat uses it</th><th>Eval check</th><th class="db-num">Outside use</th><th>In the chat</th></tr></thead>
                    <tbody>
                    @foreach ($g['tools'] ?? [] as $row)
                        @php $e = $row['eval'] ?? null; $o = $row['off'] ?? null; @endphp
                        <tr id="tool-{{ $row['name'] }}">
                            <td><div>{{ $row['title'] ?? $row['name'] }}</div><div class="db-mono small text-muted">{{ $row['name'] }}</div></td>
                            <td class="small">{{ $row['use_when'] ?? '' }}</td>
                            <td class="small text-nowrap">
                                @if (!$evalOk) <span class="text-muted">not read</span>
                                @elseif (!$e) <span class="db-badge db-badge-neutral">unmeasured</span>
                                @else
                                    {{ (int) $e['right'] }} right of {{ (int) $e['questions'] }}
                                    @if ((int) $e['failed'] > 0)<span class="db-badge db-badge-warning">{{ (int) $e['failed'] }} failed</span>@endif
                                @endif
                            </td>
                            <td class="small db-num text-nowrap">
                                @php $use = $row['outside'] ?? null; @endphp
                                @if (!$usageOk) <span class="text-muted">not read</span>
                                @elseif ((int) ($use['calls'] ?? 0) === 0) <span class="db-badge db-badge-neutral">none</span>
                                @else {{ number_format((int) $use['calls']) }} {{ (int) $use['calls'] === 1 ? 'call' : 'calls' }}
                                    <div class="text-muted">on {{ (int) $use['days'] }} {{ (int) $use['days'] === 1 ? 'day' : 'days' }}</div>
                                @endif
                            </td>
                            <td class="small" style="min-width: 16rem">
                                @if (!empty($row['floor']))
                                    <span class="db-badge db-badge-neutral">never offered</span>
                                    <div class="text-muted">It {{ $row['floor'] }}: no switch.</div>
                                @elseif ($o)
                                    <span class="db-badge db-badge-danger">off</span>
                                    <div class="text-muted">{{ $o['by_name'] ?: 'person ' . (int) $o['by'] }}, {{ $when($o['at']) }}: {{ $o['why'] }}</div>
                                    <form method="post" action="{{ route('admin.ask-tools.on', ['tool' => $row['name']]) }}" class="mt-1">
                                        @csrf
                                        <button type="submit" class="btn btn-sm btn-outline-primary">Switch on</button>
                                    </form>
                                @else
                                    <span class="db-badge db-badge-success">on</span>
                                    <form method="post" action="{{ route('admin.ask-tools.off', ['tool' => $row['name']]) }}" class="d-flex gap-1 mt-1">
                                        @csrf
                                        <label class="visually-hidden" for="why-{{ $row['name'] }}">Why switch {{ $row['name'] }} off</label>
                                        <input id="why-{{ $row['name'] }}" name="why" class="form-control form-control-sm" required minlength="3" maxlength="500" placeholder="Why switch it off">
                                        <button type="submit" class="btn btn-sm btn-outline-danger">Switch off</button>
                                    </form>
                                @endif
                            </td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endforeach

        @if (!empty($t['gone']))
            <h2 class="h5 mt-4">Switched off, no longer on the server</h2>
            <ul class="small">
                @foreach ($t['gone'] as $gone)
                    <li id="tool-{{ $gone['name'] }}"><span class="db-mono">{{ $gone['name'] }}</span>: {{ $gone['why'] }}
                        <form method="post" action="{{ route('admin.ask-tools.on', ['tool' => $gone['name']]) }}" class="d-inline">@csrf
                            <button type="submit" class="btn btn-link btn-sm p-0">Remove</button></form></li>
                @endforeach
            </ul>
        @endif
    @endif
</x-db.workspace>
@endsection
