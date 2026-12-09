@extends('layouts.workspace')

@section('content')
{{-- MENU (docs/MANAGE-SITE-REDESIGN-PLAN.md §2; the Pages tab until then, WordPress's Appearance ›
     Menus): the pages across the top of the site after Home (Databook pages, and standalone
     .html pages), then its TOPICS (`project.sections`), then adding a standalone page. Status,
     title and order are set here; adding a Databook page is code (its route), not this. --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    <p class="db-ws-hub-intro mb-1">The pages across the top of the site, after Home, and the topics they are grouped in.
        A Databook page is built in code; ask on the project if one is needed. A standalone page (a self-contained .html file:
        a demo, a deck) can be added <a href="#standalone-h">below</a>. Home itself is chosen in Settings.</p>
    @include('workspace.site._statuses-help')
    @php $pages = collect($c['pages'])->sortBy('position')->values(); @endphp
    @if ($pages->isEmpty())
        <p class="db-ws-hub-intro">This site has no pages besides its own (Home, About, Questions, Get involved).</p>
    @else
    <x-db.table-wrap>
        <table class="table db-table">
            <thead><tr><th scope="col">Order</th><th scope="col">Title</th><th scope="col">Address</th><th scope="col">Status</th><th scope="col"></th></tr></thead>
            <tbody>
            @foreach ($pages as $i => $p)
                @php $form = 'page-' . $p['slug']; @endphp
                <tr id="row-{{ $p['slug'] }}">
                    <td class="text-nowrap">
                        @foreach ([[-1, 'arrow-up', 'Move up'], [1, 'arrow-down', 'Move down']] as [$d, $icon, $label])
                            @php $to = $i + $d; @endphp
                            @if ($to >= 0 && $to < $pages->count())
                            <form method="post" action="{{ route('my.project.site.page.save', ['project' => $project, 'slug' => $p['slug']]) }}" class="d-inline">
                                @csrf
                                <input type="hidden" name="position" value="{{ $to }}">
                                <input type="hidden" name="title" value="{{ $p['title'] }}">
                                <button type="submit" class="db-btn db-btn-ghost db-btn-sm db-btn-icon" title="{{ $label }}" aria-label="{{ $label }}: {{ $p['title'] }}"><x-db.icon :name="$icon" /></button>
                            </form>
                            @endif
                        @endforeach
                    </td>
                    <td><input form="{{ $form }}" name="title" class="form-control form-control-sm" value="{{ $p['title'] }}" aria-label="Title of {{ $p['slug'] }}" required></td>
                    <td class="small"><a href="{{ url('/sites/' . $project . '/' . $p['slug']) }}" target="_blank" rel="noopener">{{ preg_replace('#^https?://#', '', url('/sites/' . $project . '/' . $p['slug'])) }}</a>
                        @if (!empty($p['file']))<div class="ps-muted small">{{ $p['file']['name'] }} · <code>{{ substr($p['file']['sha256'], 0, 12) }}</code></div>@endif
                        @if (!empty($p['artifact']))
                            {{-- D2: a copy of one version of a saved artifact; D3: a newer one of the manager's own. --}}
                            @php
                                $artMine = collect($myArtifacts ?? [])->firstWhere('id', $p['artifact']['artifact_id'] ?? null);
                                $artNewer = $artMine && (int) ($artMine['head_version'] ?? 0) > (int) ($p['artifact']['version'] ?? 0);
                                $artChip = (($p['artifact']['kind'] ?? '') === 'doc' ? 'Document' : 'Table') . ' artifact · version ' . (int) ($p['artifact']['version'] ?? 0)
                                    . (!empty($p['artifact']['restricted']) ? ' · members-only material' : '');
                            @endphp
                            <div class="ps-muted small">{{ $artChip }}</div>
                            @php
                                // U10: a copy this manager made of this page (ProjectSite::copyArtifact), offered by name.
                                $myCopyId = session('site_copies.' . $project . '.' . $p['slug']);
                                $myCopy = $myCopyId && $myCopyId !== ($p['artifact']['artifact_id'] ?? null) ? collect($myArtifacts ?? [])->firstWhere('id', $myCopyId) : null;
                            @endphp
                            @if ($myCopy)
                                <form method="post" action="{{ route('my.project.site.page.artifact', ['project' => $project]) }}" class="mt-1">
                                    @csrf
                                    <input type="hidden" name="artifact_id" value="{{ $myCopy['id'] }}">
                                    <input type="hidden" name="slug" value="{{ $p['slug'] }}">
                                    <button type="submit" class="db-btn db-btn-outline db-btn-sm">Replace with your copy ({{ $myCopy['title'] }}, version {{ (int) ($myCopy['head_version'] ?? 1) }}) · stays {{ ['draft' => 'a draft', 'public' => 'published', 'members' => 'members only', 'archived' => 'archived'][$p['status'] ?? 'public'] ?? 'as it is' }}</button>
                                </form>
                            @endif
                            @if ($artNewer)
                                <form method="post" action="{{ route('my.project.site.page.artifact', ['project' => $project]) }}" class="mt-1">
                                    @csrf
                                    <input type="hidden" name="artifact_id" value="{{ $artMine['id'] }}">
                                    <input type="hidden" name="slug" value="{{ $p['slug'] }}">
                                    <button type="submit" class="db-btn db-btn-outline db-btn-sm">A newer version exists ({{ (int) $artMine['head_version'] }}): Update page</button>
                                </form>
                            @endif
                        @endif</td>
                    <td>
                        <select form="{{ $form }}" name="status" class="form-select form-select-sm" aria-label="Status of {{ $p['title'] }}">
                            @foreach (['draft' => 'Draft', 'public' => 'Published', 'members' => 'Members only', 'archived' => 'Archived'] as $v => $l)
                                <option value="{{ $v }}" @selected($p['status'] === $v)>{{ $l }}</option>
                            @endforeach
                        </select>
                    </td>
                    <td class="text-nowrap">
                        <form method="post" id="{{ $form }}" action="{{ route('my.project.site.page.save', ['project' => $project, 'slug' => $p['slug']]) }}">
                            @csrf
                            <input type="hidden" name="if_updated_at" value="{{ $p['updated_at'] ?? '' }}">
                            <button type="submit" class="db-btn db-btn-primary db-btn-sm">Save</button>
                            <a href="{{ route('my.project.site.history', ['project' => $project, 'kind' => 'page', 'key' => $p['slug']]) }}" class="db-btn db-btn-ghost db-btn-sm">History</a>
                        </form>
                    </td>
                </tr>
            @endforeach
            </tbody>
        </table>
    </x-db.table-wrap>
    @endif

    {{-- TOPICS (`project.sections`): the menu as a few topics, each listing some of the menu's
         pages or the site's tools. With none, the menu lists its pages one by one. --}}
    @php
        $topics = collect($c['config']['project']['sections'] ?? [])->filter(fn ($t) => is_array($t))->values();
        $choices = $pages->mapWithKeys(fn ($p) => [$p['slug'] => $p['title']])
            ->merge(collect(\App\Http\Controllers\ProjectSite::TOOLS)->map(fn ($t) => $t[0] . ' (tool)'));
        $topicRows = $topics->push(['slug' => '', 'title' => '', 'pages' => []]);
    @endphp
    <section class="mt-4" id="topics" aria-labelledby="topics-h">
        <h2 class="h5" id="topics-h">Topics</h2>
        <p class="ps-muted">Group the menu into a few topics: each opens a row of the pages ticked under it, in this order.
            @if ($topics->isEmpty()) This site has none, so its menu lists its pages one by one. @endif
            To remove a topic, tick Remove. The last row adds one.</p>
        <form method="post" action="{{ route('my.project.site.topics', ['project' => $project]) }}">
            @csrf
            @foreach ($topicRows as $i => $t)
                <fieldset class="db-topic-row">
                    <legend class="visually-hidden">{{ $t['title'] !== '' ? 'Topic: ' . $t['title'] : 'A new topic' }}</legend>
                    <div class="row g-2 align-items-end">
                        <div class="col-2 col-md-1"><label class="form-label small" for="tp-{{ $i }}-pos">Order</label>
                            <input id="tp-{{ $i }}-pos" name="topics[{{ $i }}][position]" type="number" step="1" class="form-control form-control-sm" value="{{ $i + 1 }}"></div>
                        <div class="col-10 col-md-5"><label class="form-label small" for="tp-{{ $i }}-title">{{ $t['title'] !== '' ? 'Title' : 'New topic' }}</label>
                            <input id="tp-{{ $i }}-title" name="topics[{{ $i }}][title]" class="form-control form-control-sm" value="{{ $t['title'] }}" maxlength="60"></div>
                        <input type="hidden" name="topics[{{ $i }}][slug]" value="{{ $t['slug'] }}">
                        @if ($t['title'] !== '')
                            <div class="col-md-2"><div class="form-check"><input class="form-check-input" type="checkbox" name="topics[{{ $i }}][remove]" value="1" id="tp-{{ $i }}-rm"><label class="form-check-label small" for="tp-{{ $i }}-rm">Remove</label></div></div>
                        @endif
                    </div>
                    <div class="db-topic-pages">
                        {{-- Its own pages first, in its order, so saving keeps that order; then the rest. --}}
                        @php $mine = collect($t['pages'] ?? [])->filter(fn ($p) => $choices->has($p)); @endphp
                        @foreach ($mine->mapWithKeys(fn ($p) => [$p => $choices[$p]])->union($choices) as $slug => $label)
                            <div class="form-check form-check-inline">
                                <input class="form-check-input" type="checkbox" name="topics[{{ $i }}][pages][]" value="{{ $slug }}" id="tp-{{ $i }}-{{ $slug }}" @checked(in_array($slug, $t['pages'] ?? [], true))>
                                <label class="form-check-label small" for="tp-{{ $i }}-{{ $slug }}">{{ $label }}</label>
                            </div>
                        @endforeach
                    </div>
                </fieldset>
            @endforeach
            <button type="submit" class="db-btn db-btn-primary">Save the topics</button>
        </form>
        <p class="ps-muted small mt-1">A topic keeps the order of its pages; a page you tick goes at its end.</p>
    </section>

    {{-- Decision 49: a standalone page, the project's own self-contained HTML, shown in the
         site frame and served sandboxed (it cannot act as the viewer). --}}
    <section class="mt-4" aria-labelledby="standalone-h">
        <h2 class="h5" id="standalone-h">Add or replace a standalone page</h2>
        <p class="ps-muted">One self-contained .html file (its styles and scripts inside it), at most 2 MB. It shows inside the
            site's frame, in a sandbox: its scripts run, but it cannot read anyone's Databook session. Using the address of an
            existing standalone page replaces its file; the old one stays with the versions that showed it.</p>
        <form method="post" action="{{ route('my.project.site.page.upload', ['project' => $project]) }}" enctype="multipart/form-data" class="row g-2 align-items-end">
            @csrf
            <div class="col-md-3"><label class="form-label small" for="sp-slug">Address</label>
                <div class="input-group input-group-sm"><span class="input-group-text">/</span>
                <input id="sp-slug" name="slug" class="form-control font-monospace" required pattern="[a-z0-9][a-z0-9\-]{0,62}" placeholder="demo"></div></div>
            <div class="col-md-3"><label class="form-label small" for="sp-title">Title</label>
                <input id="sp-title" name="title" class="form-control form-control-sm" placeholder="Demo"></div>
            <div class="col-md-4"><label class="form-label small" for="sp-file">File</label>
                <input id="sp-file" type="file" name="file" accept=".html,.htm,text/html" class="form-control form-control-sm" required></div>
            <div class="col-md-2"><button type="submit" class="db-btn db-btn-primary db-btn-sm w-100">Upload</button></div>
        </form>
        <p class="ps-muted small mt-1">A new page starts as a draft: set it Published above when it is ready.</p>
    </section>

    @if (isset($myArtifacts))
    {{-- D2 (design study 2026-11-21): one of your saved Ask Databook artifacts as a page. The site keeps
         its own copy of the version you add, so later edits, or deleting the artifact, never change it. --}}
    <section class="mt-4" aria-labelledby="artifact-h">
        <h2 class="h5" id="artifact-h">Add an artifact as a page</h2>
        <p class="ps-muted">A table or document you saved from Ask Databook, shown in the site's frame. The site keeps a copy of its
            newest version: your later edits change nothing here until you update the page. One that holds this project's
            members-only material can only be members-only or a draft on a public site.</p>
        @if ($myArtifacts === null)
            <p class="ps-muted">Your artifacts can't be listed right now.</p>
        @elseif (!$myArtifacts)
            <p class="ps-muted">You have no saved artifacts. In Ask Databook, press Save on a table or Save as document under an answer.</p>
        @else
            <form method="post" action="{{ route('my.project.site.page.artifact', ['project' => $project]) }}" class="row g-2 align-items-end">
                @csrf
                <div class="col-md-4"><label class="form-label small" for="ap-artifact">Artifact</label>
                    <select id="ap-artifact" name="artifact_id" class="form-select form-select-sm" required>
                        @foreach ($myArtifacts as $a)
                            @php
                                $apLabel = $a['title'] . ' · ' . (($a['kind'] ?? '') === 'doc' ? 'document' : 'table') . ' · version ' . (int) ($a['head_version'] ?? 1)
                                    . (!empty($a['restricted']) ? ' · members-only material' : '');
                            @endphp
                            <option value="{{ $a['id'] }}">{{ $apLabel }}</option>
                        @endforeach
                    </select></div>
                <div class="col-md-3"><label class="form-label small" for="ap-slug">Address</label>
                    <div class="input-group input-group-sm"><span class="input-group-text">/</span>
                    <input id="ap-slug" name="slug" class="form-control font-monospace" required pattern="[a-z0-9][a-z0-9\-]{0,62}" placeholder="vendors-table" aria-describedby="ap-slug-hint"></div>
                    <span class="ps-muted small" id="ap-slug-hint">Lowercase letters, digits and dashes.</span></div>
                <div class="col-md-3"><label class="form-label small" for="ap-title">Title</label>
                    <input id="ap-title" name="title" class="form-control form-control-sm" required maxlength="200" placeholder="Largest vendors"></div>
                <div class="col-md-2"><button type="submit" class="db-btn db-btn-primary db-btn-sm w-100">Add or replace</button></div>
            </form>
            <p class="ps-muted small mt-1">A new address adds a draft page. A page's own address replaces that page and keeps its status (a published page changes for readers at once).</p>
        @endif
    </section>
    @endif
</x-db.workspace>
@endsection
