@extends('layouts.workspace')

@section('content')
<x-db.workspace :section="$project" width="820px">
    @include('workspace.site._head')
    @php $kindNow = old('kind', $kind ?? 'document'); @endphp
    <h2 class="h4">{{ $kindNow === 'update' ? 'Write a post' : 'Add a page or decision' }}</h2>
    <p class="db-ws-hub-intro">It starts as a <strong>draft</strong>: saved here, not on the site, until you publish it from its page.</p>
    <form method="post" action="{{ route('my.project.site.document.create', ['project' => $project]) }}">
        @csrf
        <fieldset class="mb-3">
            <legend class="form-label fw-semibold">Kind</legend>
            <div class="form-check"><input class="form-check-input" type="radio" name="kind" id="k-doc" value="document" @checked($kindNow === 'document')>
                <label class="form-check-label" for="k-doc">Page: explains how part of the project works</label></div>
            <div class="form-check"><input class="form-check-input" type="radio" name="kind" id="k-dec" value="decision" @checked($kindNow === 'decision')>
                <label class="form-check-label" for="k-dec">Decision: records what was decided and why, dated today</label></div>
            @if (\App\Http\Controllers\ProjectSiteAdmin::updatesOn($c)['posts'] || $kindNow === 'update')
            <div class="form-check"><input class="form-check-input" type="radio" name="kind" id="k-upd" value="update" @checked($kindNow === 'update')>
                <label class="form-check-label" for="k-upd">Post: news for the project's Updates, dated today (and emailed, if you choose, when published)</label></div>
            @endif
        </fieldset>
        <div class="mb-3">
            <label for="title" class="form-label fw-semibold">Title</label>
            <input id="title" name="title" class="form-control" required value="{{ old('title') }}">
        </div>
        <div class="mb-3">
            <label for="slug" class="form-label fw-semibold">Address</label>
            <div class="input-group"><span class="input-group-text">{{ \App\Custom\ProjectSites::url($project) }}/</span>
                <input id="slug" name="slug" class="form-control font-monospace" required pattern="[a-z0-9][a-z0-9\-]{0,62}" title="Lowercase letters, digits and hyphens, starting with a letter or digit" value="{{ old('slug') }}" aria-describedby="slug-help"></div>
            <div id="slug-help" class="form-text">Lowercase letters, digits and hyphens; it cannot change later. A decision goes under <code>decisions/</code>, a post under <code>updates/</code>, with today's date.</div>
        </div>
        <div class="mb-3">
            <label for="body_md" class="form-label fw-semibold">Text (Markdown)</label>
            <textarea id="body_md" name="body_md" rows="10" class="form-control font-monospace" aria-describedby="body-help">{{ old('body_md', "## First section {#first-section}\n\n") }}</textarea>
            <div id="body-help" class="form-text">Give each section a heading: questions are placed by section.</div>
        </div>
        <button type="submit" class="db-btn db-btn-primary">Save draft</button>
        <a href="{{ route('my.project.site', ['project' => $project, 'tab' => 'pages']) }}" class="db-btn db-btn-ghost">Cancel</a>
    </form>
    <script>
    // Suggest the address from the title, until someone types one.
    (function () {
        var t = document.getElementById('title'), s = document.getElementById('slug'), touched = !!s.value;
        // Say what is allowed, as the help line does, not the browser's "Please match the requested format"
        // (design review 2026-12-03, p5).
        s.addEventListener('invalid', function () {
            s.setCustomValidity(s.validity.valueMissing ? 'Give the page an address.'
                : 'Use only lowercase letters, digits and hyphens, starting with a letter or digit (up to 63).');
        });
        s.addEventListener('input', function () { touched = true; s.setCustomValidity(''); });
        t.addEventListener('input', function () {
            if (!touched) s.value = t.value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 63);
        });
    })();
    </script>
</x-db.workspace>
@endsection
