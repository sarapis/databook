@extends('project-site.layout')
@section('ps-content')
<h1>Get involved</h1>
@if($intro)
    {{-- The project's own words (its partial document `get-involved`). --}}
    <div class="db-prose ps-prose">{!! $intro !!}</div>
    <h2 class="h5 mt-4">Ways in</h2>
@endif
<div class="row mt-3">
    <div class="col-md-4 mb-3">
        <x-db.card class="h-100">
            <div class="db-card-title"><x-db.icon name="person-check" class="me-2" /> Sign in and take a task</div>
            <p class="ps-muted">Join the project from the Workspace to work on its tasks, such as reviewing contracts up for renewal.</p>
            <x-db.button size="sm" href="/my/projects">Open the Workspace</x-db.button>
        </x-db.card>
    </div>
    <div class="col-md-4 mb-3">
        <x-db.card class="h-100">
            <div class="db-card-title"><x-db.icon name="chat-square-text" class="me-2" /> Answer the open questions</div>
            <p class="ps-muted">Anyone signed in to Databook can answer this project's public questions and comment on its documents.</p>
            <x-db.button size="sm" variant="secondary" :href="route('project-site.questions', ['project' => $site['slug']])">See the questions</x-db.button>
        </x-db.card>
    </div>
    <div class="col-md-4 mb-3">
        <x-db.card class="h-100">
            <div class="db-card-title"><x-db.icon name="robot" class="me-2" /> Connect your AI assistant</div>
            <p class="ps-muted">Add this site to Claude (or another assistant) and it can read the documents, see what is waiting on you and,
                with your go-ahead, post your answers. You sign in once with your Databook account; it works for this project only.</p>
            <a class="db-btn db-btn-sm db-btn-secondary" href="#connect">How to connect</a>
        </x-db.card>
    </div>
</div>
{{-- Decision 47: the site's own connector (api routers/site_connector.py). --}}
@php $connector = url('/sites/' . $site['slug'] . '/mcp'); @endphp
<section id="connect" class="mt-4" aria-labelledby="connect-h">
    <h2 class="h5" id="connect-h">Connect your AI assistant</h2>
    <p>This site's connector address:</p>
    <div class="d-flex flex-wrap gap-2 align-items-center mb-3">
        <code class="ps-connector" id="ps-connector">{{ $connector }}</code>
        <button type="button" class="db-btn db-btn-sm db-btn-ghost" data-copy="#ps-connector"><x-db.icon name="clipboard" /> Copy</button>
    </div>
    <ol>
        <li><strong>Claude</strong> (claude.ai or the desktop app): Settings, Connectors, <em>Add custom connector</em>; paste the address.
            Other assistants that speak MCP take the same address.</li>
        <li>Sign in with your Databook account when it asks, and choose <em>Allow</em>. The page says what it may do.</li>
        <li>Ask it to start with this project, for example: <em>"What questions on {{ $site['name'] }} are waiting on me?"</em></li>
    </ol>
    <p class="ps-muted">It reads what the site shows you, and posts an answer in your name only when you ask, published at once like any answer.
        It cannot use another project or anything else in Databook. See or disconnect it under
        <a href="{{ route('my.ai-tools') }}#connections">Your own AI tool</a>.</p>
</section>
<script>
document.querySelectorAll('[data-copy]').forEach(function (b) {
    b.addEventListener('click', function () {
        var t = document.querySelector(b.getAttribute('data-copy'));
        if (t && navigator.clipboard) navigator.clipboard.writeText(t.textContent.trim()).then(function () { b.lastChild.textContent = ' Copied'; });
    });
});
</script>
<p class="ps-muted">Assistants can also read this site directly: <a href="{{ route('project-site.llms', ['project' => $site['slug']]) }}">llms.txt</a>
    and <a href="{{ route('project-site.manifest', ['project' => $site['slug']]) }}">manifest.json</a>.</p>
@endsection
