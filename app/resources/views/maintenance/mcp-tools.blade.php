@extends('layout')

@section('menubar')
@include('sub.menubar')
@endsection

@section('content')
{{-- Databook Ops › MCP tools (docs/PROJECT-SITE-DATABOOK-MAINTENANCE.md P3).
     The list is the MCP server's own registry and which live chat sections offer each
     tool; every count is the api's (modules/chattools). Nothing is counted here.
     ⚠ No defect list (owner, 2026-10-13: fix the defects, do not publish the list). --}}
<div class="container" style="padding-top: var(--db-space-3); padding-bottom: var(--db-space-5);">
    <div class="db-eyebrow">Databook Ops</div>
    <h1 class="mb-1">MCP tools</h1>
    <p class="db-page-lead">Every tool Databook's MCP server serves: what it is for and which sections of Ask Databook
        offer it. Anyone can call these tools from their own AI assistant
        (<a href="{{ route('mcp') }}">how to connect</a>).</p>

    @if (!$available)
        <x-db.alert tone="warning">The tool list could not be read just now. Try again in a few minutes.</x-db.alert>
    @else
        <x-db.stat-grid class="mt-3">
            <x-db.stat label="Tools" sub="on the MCP server">{{ number_format(count($tools)) }}</x-db.stat>
            <x-db.stat label="Offered to the chat" sub="by a live section" accent>{{ number_format($offeredCount) }}</x-db.stat>
        </x-db.stat-grid>

        <h2 class="h4 mt-4">Every tool</h2>
        <x-db.table-wrap>
            <table class="table db-table">
                <thead>
                    <tr>
                        <th scope="col">Tool</th>
                        <th scope="col">Offered in the chat</th>
                    </tr>
                </thead>
                <tbody>
                    @foreach ($tools as $t)
                        <tr id="tool-{{ $t['name'] }}">
                            <td><code>{{ $t['name'] }}</code><div class="db-meta">{{ $t['purpose'] }}</div></td>
                            <td>@if ($t['sections']) {{ implode(', ', $t['sections']) }} @else <span class="db-meta">not offered</span> @endif</td>
                        </tr>
                    @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
        <p class="db-meta">The list is read from the MCP server's own code, so a tool added or retired shows here at the
            next deploy. "Offered in the chat" names the live sections of Ask Databook that give the tool to the model; see
            <a href="{{ route('maintenance.chat-sections') }}">Chat sections</a>.</p>
    @endif
</div>
@endsection
