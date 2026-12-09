@extends('layouts.workspace')

@section('content')
{{-- /admin/usage (UsageAdmin::index): one tile per area, each from that area's own source and
     linking to its page. Admins only; counts only, never a person. --}}
@php
    $n = fn ($v) => number_format((int) $v);
    $mcpOk = $mcp && ($mcp['recorded'] ?? false);
    $trafficOk = $traffic && ($traffic['collected'] ?? false);
    $fr = $follow['readers'] ?? [];
    $ft = $follow['totals'] ?? [];
    $askValue = $ask ? $n($ask['questions_7d'] ?? 0) : null;
    $askSub = $ask ? $n($ask['questions_30d'] ?? 0) . ' in 30 days · $' . number_format((float) ($ask['cost_30d'] ?? 0), 2) : null;
    $followSub = $follow ? $n($ft['active'] ?? 0) . ' active follows · +' . $n($ft['started_7d'] ?? 0) . ' this week' : null;
    $mcpSub = $mcpOk ? count($mcp['tools'] ?? []) . (count($mcp['tools'] ?? []) === 1 ? ' tool' : ' tools') . ' called · our own left out' : null;
    $trafficSub = $trafficOk ? $n($traffic['totals']['crawler']) . ' crawler requests' : null;
    $accSub = $accounts ? $n($accounts['new_7d']) . ' new · ' . $n($accounts['signed_in_7d']) . ' signed in, 7 days' : null;
    $contribSub = $contrib ? $n($contrib['last_week']) . ' last week' : null;
    $emailsSent = $emails ? (int) ($emails['digest'] ?? 0) + (int) ($emails['welcome'] ?? 0) + (int) ($emails['confirm_requested'] ?? 0) : null;
    $emailsSub = $emails ? $n($emails['digest'] ?? 0) . ' digests · ' . $n($emails['confirm_requested'] ?? 0) . ' confirmations' : null;
    $mcpState = !$mcp ? 'unreadable' : ($mcpOk ? null : 'not collected');
    $trafficState = !$traffic ? 'unreadable' : ($trafficOk ? null : 'not collected');
    $gaOk = $ga && ($ga['collected'] ?? false);
    $gaState = !$ga ? 'unreadable' : ($gaOk ? null : 'not collected');
    $gaSub = $gaOk ? $n($ga['users']['us'] ?? 0) . ' US users · ' . $n($ga['users']['all'] ?? 0) . ' in all, mostly bots' : null;
    $tiles = [];
    if ($askOn)
        $tiles[] = ['Ask Databook', 'chat-dots', route('admin.ask-usage'), 'Questions, last 7 days', $askValue, $askSub, $ask ? null : 'unreadable'];
    $tiles[] = ['Following', 'bell', route('admin.usage.following'), 'Readers', $follow ? $n($fr['readers'] ?? 0) : null, $followSub, $follow ? null : 'unreadable'];
    $tiles[] = ['MCP & API', 'plug', route('admin.usage.mcp'), 'Outside tool calls, last ' . (int) ($mcp['window_days'] ?? 30) . ' days', $mcpOk ? $n($mcp['totals']['outside'] ?? 0) : null, $mcpSub, $mcpState];
    $tiles[] = ['Traffic', 'globe', route('admin.usage.traffic'), 'Reader requests, last 7 days', $trafficOk ? $n($traffic['totals']['reader']) : null, $trafficSub, $trafficState];
    $tiles[] = ['Analytics', 'bar-chart', route('admin.usage.analytics'), 'US readers (engaged sessions), last 7 days', $gaOk ? $n($ga['totals']['readers']) : null, $gaSub, $gaState];
    $tiles[] = ['Accounts', 'person', route('admin.usage.accounts'), 'Accounts', $accounts ? $n($accounts['total'] - $accounts['disabled']) : null, $accSub, $accounts ? null : 'unreadable'];
    $tiles[] = ['Contributions', 'pencil-square', route('admin.usage.contributions'), 'This week', $contrib ? $n($contrib['this_week']) : null, $contribSub, $contrib ? null : 'unreadable'];
    $tiles[] = ['Emails', 'envelope', route('admin.emails'), 'Follow emails, last 7 days', $emails ? $n($emailsSent) : null, $emailsSub, $emails ? null : 'unreadable'];
@endphp
<x-db.workspace section="usage">
    @include('admin.usage.partials.tabs', ['tab' => 'overview'])
    <h1 class="mb-1">Usage</h1>
    <p class="db-page-lead mb-3">How Databook is used, area by area. Counts only: open an area for its detail.</p>

    <div class="row g-3 mb-4">
        @foreach ($tiles as [$title, $icon, $href, $label, $value, $sub, $state])
            <div class="col-sm-6 col-xl-4">
                <a href="{{ $href }}" class="text-reset text-decoration-none d-block h-100">
                    <x-db.card class="h-100">
                        <div class="d-flex align-items-center gap-2 mb-2">
                            <i class="bi bi-{{ $icon }}" aria-hidden="true"></i>
                            <h2 class="h6 mb-0">{{ $title }}</h2>
                            <i class="bi bi-arrow-right ms-auto text-muted" aria-hidden="true"></i>
                        </div>
                        @if ($state)
                            <p class="small text-muted mb-0">{{ $state === 'not collected' ? 'Not collected on this server yet.' : "Can't be read right now." }}</p>
                        @else
                            <div class="small text-muted">{{ $label }}</div>
                            <div class="fs-3 fw-semibold">{{ $value }}</div>
                            <div class="small text-muted">{{ $sub }}</div>
                        @endif
                    </x-db.card>
                </a>
            </div>
        @endforeach
    </div>
    <p class="small text-muted">
        MCP and Traffic read the nightly rollups of the server's logs, so they stop at yesterday.
        A Traffic "reader" is any request that does not name itself a crawler: most are still automated.
        Analytics counts people: a reader there is a session from the United States that Google counts as engaged.
    </p>
</x-db.workspace>
@endsection
