@extends('layouts.workspace')
{{-- The tab names the page as the Workspace does (design review 2026-12-03, m3; TabTitle adds the site). --}}
@php $pagetitle = 'AI tools'; @endphp

@section('content')
{{-- /my/ai-tools — "Your own AI tool" (AiTools): Databook's public MCP from the
     person's own client, on their own model and credits, and their personal keys.
     ⚠ A new key renders ONCE, in the response to the POST that made it (no-store). --}}
@php
    $cmd = 'claude mcp add --transport http databook-nyc ' . $endpoint;
    $keyCmd = $cmd . ' --header "Authorization: Bearer ' . ($newKey['key'] ?? 'dbk_…') . '"';
    $active = is_array($keys) ? array_values(array_filter($keys, fn ($k) => empty($k['revoked_at']))) : [];
    $revoked = is_array($keys) ? array_values(array_filter($keys, fn ($k) => !empty($k['revoked_at']))) : [];
@endphp
<style>
    .ai-cmd { position: relative; background: var(--db-bg-secondary); border: 1px solid var(--db-border);
              border-radius: var(--db-radius); padding: 12px 84px 12px 14px; font-family: var(--db-font-mono);
              font-size: var(--db-text-sm); white-space: pre-wrap; word-break: break-all; margin: 0; }
    .ai-cmd-copy { position: absolute; top: 8px; right: 8px; }
</style>
<x-db.workspace section="ai-tools" width="960px">
        {{-- No eyebrow on a Workspace page; the H1 is the account menu's name for it (design review 2026-12-03, m2). --}}
        <h1 class="db-my-welcome">AI tools</h1>
        <p class="db-page-lead">Databook's data is open to any AI tool that speaks MCP: Claude Code, Claude Desktop, Cursor, or
            your own script. It runs on your model and your credits, with all 52 of Databook's data tools.
            No account is needed to connect; a personal key raises the limit and lets you file your answers here,
            with the City files they rest on.</p>

        @if (session('ai_tools_notice'))
            <x-db.alert tone="info" class="mt-3">{{ session('ai_tools_notice') }}</x-db.alert>
        @endif
        @if ($error)
            <x-db.alert tone="danger" class="mt-3">{{ $error }}</x-db.alert>
        @endif
        @if ($newKey)
            <div class="db-card mt-3" id="new-key"><div class="db-card-body">
                <h2 class="h5">Your new key: &ldquo;{{ $newKey['label'] }}&rdquo;</h2>
                <p class="mb-2"><strong>Copy it now. It is shown only this once</strong>; Databook keeps only a fingerprint of it.
                    If you lose it, revoke it below and create another.</p>
                <pre class="ai-cmd" id="ai-new-key">{{ $newKey['key'] }}<button type="button" class="db-btn db-btn-outline db-btn-sm ai-cmd-copy" data-copy="ai-new-key">Copy</button></pre>
                <p class="mt-3 mb-2">In Claude Code:</p>
                <pre class="ai-cmd" id="ai-new-cmd">{{ $keyCmd }}<button type="button" class="db-btn db-btn-outline db-btn-sm ai-cmd-copy" data-copy="ai-new-cmd">Copy</button></pre>
            </div></div>
        @endif

        <div class="db-card mt-3"><div class="db-card-body">
            <h2 class="h5">1. Connect</h2>
            <p class="mb-2"><strong>Claude Code</strong>, or any client with a command line:</p>
            <pre class="ai-cmd" id="ai-cmd">{{ $cmd }}<button type="button" class="db-btn db-btn-outline db-btn-sm ai-cmd-copy" data-copy="ai-cmd">Copy</button></pre>
            <p class="mt-3 mb-0"><strong>claude.ai or Claude Desktop</strong>: Settings &rarr; Connectors &rarr; Add custom connector, URL
                <code>{{ $endpoint }}</code>, OAuth fields left empty. Every client is listed on <a href="{{ url('/mcp') }}">the MCP page</a>.</p>
        </div></div>

        <div class="db-card mt-3"><div class="db-card-body">
            <h2 class="h5">2. Ask the way Ask Databook does</h2>
            <p class="mb-2">The server offers the chat's rules as a prompt: stay on how the City buys technology, never compute a figure
                the tools did not print, keep committed money and registered amounts apart, say whether a contract is running or ended,
                link the record. In Claude Code, start with:</p>
            <pre class="ai-cmd" id="ai-prompt">/mcp__databook-nyc__ask_databook<button type="button" class="db-btn db-btn-outline db-btn-sm ai-cmd-copy" data-copy="ai-prompt">Copy</button></pre>
            <p class="mt-3 mb-2">What differs from the <a href="{{ route('ask') }}">chat here</a>:</p>
            <div class="table-responsive">
                <table class="db-table mb-0">
                    <thead><tr><th></th><th>Ask Databook</th><th>Your own tool</th></tr></thead>
                    <tbody>
                        <tr><th scope="row">Data and tools</th><td>The Digital Services tools and govoss.cat</td><td>Every Databook MCP tool (add govoss.cat yourself)</td></tr>
                        <tr><th scope="row">Model and cost</th><td>Databook's, free to you</td><td>Yours</td></tr>
                        <tr><th scope="row">Figures checked</th><td>Every answer: a sentence with a figure no source returned is removed before you see it</td><td>Only an answer you file, after your tool has shown it to you</td></tr>
                        <tr><th scope="row">Answers kept</th><td>Saved conversations; answers filed with their City files</td><td>Answers you file, with their City files (below); no saved conversations</td></tr>
                        <tr><th scope="row">Tables and charts</th><td>Shown beside the answer</td><td>Returned as data; shown if your client supports it</td></tr>
                    </tbody>
                </table>
            </div>
        </div></div>

        <div class="db-card mt-3"><div class="db-card-body">
            <h2 class="h5">3. Limits and personal keys</h2>
            <p class="mb-2">Without a key: <strong>{{ $anonPerMin }} requests a minute</strong> per address. A question takes a few.
                With a key: <strong>{{ $keyPerMin }} a minute</strong> for that key, wherever you use it. Past the limit the server
                answers &ldquo;429&rdquo; for a moment. A claude.ai or Claude Desktop connector cannot send a key, so it uses the open limit.</p>

            @if (!$mayKey)
                <x-db.alert tone="info" class="mb-0">Keys are for approved accounts. Yours is waiting for approval; you can connect
                    without a key in the meantime.</x-db.alert>
            @elseif ($keys === null)
                <x-db.alert tone="warning" class="mb-0">Your keys could not be loaded just now. Please try again shortly.</x-db.alert>
            @else
                @if ($active)
                    <div class="table-responsive">
                        <table class="db-table mb-3">
                            <thead><tr><th>Name</th><th>Starts with</th><th class="d-none d-sm-table-cell">Created</th><th></th></tr></thead>
                            <tbody>
                            @foreach ($active as $k)
                                <tr>
                                    <td>{{ $k['label'] }}</td>
                                    <td class="font-monospace">{{ $k['shown'] }}&hellip;</td>
                                    <td class="text-nowrap d-none d-sm-table-cell">{{ \App\Custom\DateText::date((string) $k['created_at']) }}</td>
                                    <td class="text-end">
                                        <form method="post" action="{{ route('my.ai-tools.revoke', ['key' => $k['id']]) }}"
                                              onsubmit="return confirm('Revoke this key? Tools using it stop working.');">
                                            @csrf
                                            <button type="submit" class="db-btn db-btn-outline db-btn-sm">Revoke</button>
                                        </form>
                                    </td>
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </div>
                @else
                    <p class="text-muted">You have no keys.</p>
                @endif
                @if (count($active) < $maxActive)
                    <form method="post" action="{{ route('my.ai-tools.create') }}" class="d-flex flex-wrap gap-2 align-items-end">
                        @csrf
                        <div>
                            <label for="ai-key-label" class="form-label mb-1">Name it (where you will use it)</label>
                            <input id="ai-key-label" name="label" maxlength="80" class="form-control" placeholder="My laptop">
                        </div>
                        <button type="submit" class="db-btn db-btn-primary">Create a key</button>
                    </form>
                @else
                    <p class="mb-0 text-muted">You hold {{ $maxActive }} keys, the most at once. Revoke one to create another.</p>
                @endif
                @if ($revoked)
                    <p class="small text-muted mt-3 mb-0">Revoked: @foreach ($revoked as $k){{ $k['label'] }} ({{ $k['shown'] }}&hellip;)@if (!$loop->last), @endif @endforeach</p>
                @endif
            @endif
        </div></div>

        <div class="db-card mt-3" id="filed"><div class="db-card-body">
            <h2 class="h5">4. File your answers, with their sources</h2>
            <p class="mb-2">When your tool has answered, it can file the answer here with the <code>file_answer</code> tool
                (the prompt above asks it to). Databook then:</p>
            <ul class="mb-2">
                <li>checks every figure against what Databook's tools returned in that session, and removes a sentence
                    carrying one none returned (figures from other servers, such as govoss.cat, cannot be checked, so they go too);</li>
                <li>keeps the City files behind the tools your tool used;</li>
                <li>gives you a page for the answer, private to you until you publish it.</li>
            </ul>
            <p class="mb-3 text-muted small">Filing needs your key on the connection, and allows {{ $dailyAnswers }} answers a day.
                The record is what your tool filed: check that it matches what it showed you.</p>
            @if ($mayKey && is_array($filed))
                @if ($filed)
                    <p class="small text-muted mb-2">{{ $filedToday }} of {{ $dailyAnswers }} filed today.</p>
                    <div class="table-responsive">
                        <table class="db-table mb-0">
                            <thead><tr><th>Question</th><th class="d-none d-sm-table-cell">Filed</th><th>Status</th></tr></thead>
                            <tbody>
                            @foreach ($filed as $a)
                                <tr>
                                    <td><a href="{{ route('answers.show', ['id' => $a['id']]) }}">{{ \Illuminate\Support\Str::limit($a['question'], 90) }}</a>
                                        @if ($a['removed'] > 0)<div class="small text-muted">{{ $a['removed'] }} sentence(s) removed by the check</div>@endif
                                    </td>
                                    <td class="text-nowrap d-none d-sm-table-cell">{{ \App\Custom\DateText::date((string) $a['created_at']) }}</td>
                                    <td>{{ $a['visibility'] === 'public' ? 'Published' : 'Private' }}</td>
                                </tr>
                            @endforeach
                            </tbody>
                        </table>
                    </div>
                @else
                    <p class="mb-0 text-muted">Nothing filed yet.</p>
                @endif
            @elseif ($mayKey)
                <x-db.alert tone="warning" class="mb-0">Your filed answers could not be loaded just now.</x-db.alert>
            @endif
        </div></div>

        <div class="db-card mt-3" id="connections"><div class="db-card-body">
            <h2 class="h5">Assistants connected to a project</h2>
            <p class="mb-2">A project has its own connector at its address plus <code>/mcp</code>, for example
                <code>{{ url('/sites/digital-services/mcp') }}</code>. Add it to claude.ai (Settings, Connectors, Add custom connector)
                or another client, sign in here, and the assistant can read that project and answer its questions as you.</p>
            @if ($connections === null)
                <x-db.alert tone="warning" class="mb-0">Your connections could not be loaded just now.</x-db.alert>
            @elseif ($connections)
                <div class="table-responsive">
                    <table class="db-table mb-0">
                        <thead><tr><th>Assistant</th><th>Project</th><th class="d-none d-sm-table-cell">Last used</th><th></th></tr></thead>
                        <tbody>
                        @foreach ($connections as $c)
                            <tr>
                                <td>{{ $c['client_name'] }}</td>
                                <td><a href="{{ route('project-site', ['project' => $c['project']]) }}">{{ $c['project'] }}</a></td>
                                <td class="text-nowrap d-none d-sm-table-cell">{{ \App\Custom\DateText::date((string) ($c['last_used_at'] ?? $c['created_at'])) }}</td>
                                <td>
                                    <form method="post" action="{{ route('my.ai-tools.disconnect', ['id' => $c['id']]) }}">
                                        @csrf
                                        <button type="submit" class="db-btn db-btn-ghost db-btn-sm">Disconnect</button>
                                    </form>
                                </td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
            @else
                <p class="mb-0 text-muted">None connected.</p>
            @endif
        </div></div>
</x-db.workspace>
@endsection

@section('scripts')
<script>
document.querySelectorAll('[data-copy]').forEach(function (b) {
    b.addEventListener('click', function () {
        var pre = document.getElementById(b.getAttribute('data-copy'));
        var text = pre.firstChild ? pre.firstChild.textContent.trim() : '';
        navigator.clipboard.writeText(text).then(function () { b.textContent = 'Copied'; setTimeout(function () { b.textContent = 'Copy'; }, 1500); });
    });
});
</script>
@endsection
