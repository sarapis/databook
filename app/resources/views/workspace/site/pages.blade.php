@extends('layouts.workspace')

@section('content')
{{-- PAGES (docs/MANAGE-SITE-REDESIGN-PLAN.md §2; the Documents tab until then): everything
     WRITTEN on the site. About and Get involved are pinned at the top (every site has them,
     always published), then the documents and the decisions, filtered like WordPress's lists. --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    @php
        $docs = collect($c['documents'] ?? []);
        $pinned = collect(['start', 'get-involved'])->map(fn ($s) => $docs->firstWhere('slug', $s))->filter()->values();
        $rest = $docs->reject(fn ($d) => in_array($d['slug'], ['start', 'get-involved'], true));
        $show = in_array(request('show'), ['published', 'draft', 'members', 'archived'], true) ? request('show') : 'all';
        $filters = ['all' => ['All', $rest->where('status', '!=', 'archived')->count()],
                    'published' => ['Published', $rest->where('status', 'published')->count()],
                    'draft' => ['Drafts', $rest->where('status', 'draft')->count()],
                    'members' => ['Members only', $rest->where('status', 'members')->count()],
                    'archived' => ['Archived', $rest->where('status', 'archived')->count()]];
        $rows = $show === 'all' ? $rest->where('status', '!=', 'archived') : $rest->where('status', $show);
        $placed = collect($c['questions'] ?? [])->where('status', '!=', 'retired')->groupBy('doc_slug')->map->count();
        $byKind = ['document' => 'Pages', 'decision' => 'Decisions'];
        $edit = fn ($d) => route('my.project.site.document', ['project' => $project, 'doc' => $d['slug']]);
    @endphp
    <p class="db-ws-hub-intro mb-1">Everything written on the site. Open a page to edit it; each has its own address and history.</p>
    @include('workspace.site._statuses-help')
    <div class="d-flex flex-wrap align-items-center gap-2 mb-3">
        <a href="{{ route('my.project.site.document.new', ['project' => $project]) }}" class="db-btn db-btn-primary"><x-db.icon name="plus-lg" /> Add a page or decision</a>
    </div>

    @if ($pinned->isNotEmpty())
    <h2 class="h6 text-uppercase ps-muted mt-2">On every site</h2>
    <x-db.table-wrap>
        <table class="table db-table">
            <thead><tr><th scope="col">Title</th><th scope="col">Address</th><th scope="col">Last saved</th></tr></thead>
            <tbody>
            @foreach ($pinned as $d)
                <tr>
                    <td><a href="{{ $edit($d) }}" class="fw-semibold">{{ $d['slug'] === 'start' ? 'About' : 'Get involved' }}</a>
                        <div class="ps-muted small">{{ $d['slug'] === 'start' ? 'What the project is: the About page.' : 'How to take part.' }}</div></td>
                    <td class="small"><a href="{{ route($d['slug'] === 'start' ? 'project-site.about' : 'project-site.get-involved', ['project' => $project]) }}" target="_blank" rel="noopener">{{ preg_replace('#^https?://#', '', route($d['slug'] === 'start' ? 'project-site.about' : 'project-site.get-involved', ['project' => $project])) }}</a></td>
                    <td class="text-nowrap ps-muted small">@include('workspace.site._saved', ['row' => $d])</td>
                </tr>
            @endforeach
            </tbody>
        </table>
    </x-db.table-wrap>
    @endif

    @include('workspace.site._filters', ['route' => 'my.project.site', 'params' => ['project' => $project, 'tab' => 'pages']])
    @foreach ($byKind as $kind => $heading)
        @php
            $list = $rows->where('kind', $kind);
            $list = $kind === 'decision' ? $list->sortByDesc(fn ($d) => $d['date'] ?? '') : $list->sortBy(fn ($d) => $d['nav'] ?? 0);
        @endphp
        @continue($list->isEmpty() && $kind === 'decision')
        <h2 class="h5 mt-3">{{ $heading }} <span class="ps-muted">{{ $list->count() }}</span></h2>
        @if ($list->isEmpty())
            <p class="ps-muted">None{{ $show === 'all' ? '' : ' with this status' }}.</p>
        @else
        <x-db.table-wrap>
            <table class="table db-table">
                <thead><tr><th scope="col">Title</th><th scope="col">Status</th><th scope="col" class="text-end">Questions</th>@if ($kind === 'decision')<th scope="col">Date</th>@endif<th scope="col">Last saved</th></tr></thead>
                <tbody>
                @foreach ($list as $d)
                    <tr>
                        <td><a href="{{ $edit($d) }}" class="fw-semibold">{{ $d['title'] ?? $d['slug'] }}</a>
                            <div class="ps-muted small">{{ preg_replace('#^https?://#', '', route('project-site.document', ['project' => $project, 'doc' => $d['slug']])) }}</div></td>
                        <td>@include('workspace.site._status', ['s' => $d['status']])</td>
                        <td class="text-end">{{ $placed[$d['slug']] ?? 0 }}</td>
                        @if ($kind === 'decision')<td class="text-nowrap">{{ \App\Custom\DateText::date($d['date'] ?? null) ?? '' }}</td>@endif
                        <td class="text-nowrap ps-muted small">@include('workspace.site._saved', ['row' => $d])</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </x-db.table-wrap>
        @endif
    @endforeach

    {{-- D4 (design study 2026-11-21): a preview link of the drafts, for someone to look before they go
         live. Built as a version that is not live; the link shows only what the audience chosen would. --}}
    @php
        $pvDrafts = collect($c['documents'] ?? [])->where('status', 'draft')->whereNotIn('kind', ['update'])
            ->map(fn ($d) => ['slug' => $d['slug'], 'title' => $d['title'] ?? $d['slug'], 'what' => 'document'])
            ->concat(collect($c['pages'] ?? [])->where('status', 'draft')
                ->map(fn ($p) => ['slug' => $p['slug'], 'title' => $p['title'] ?? $p['slug'], 'what' => 'page']))->values();
    @endphp
    @if (in_array($show, ['all', 'draft'], true))
    <section class="mt-4" id="previews" aria-labelledby="previews-h">
        <h2 class="h5" id="previews-h">Preview your drafts</h2>
        <p class="ps-muted">Make a link to the site with these drafts in it, as they would be published, for someone to look at
            before they go live. Nothing changes on the live site. As the public: the link shows only what anyone will see.
            As members: whoever opens it must be signed in and a member of this project.</p>
        @if (session('sitePreviewLink'))
            <div class="db-alert db-alert-info db-art-share-link" role="status"><i class="bi bi-link-45deg" aria-hidden="true"></i>
                <div class="db-alert-body"><label for="sitePvLink">The preview link (shown only once)</label>
                    <input id="sitePvLink" type="text" readonly value="{{ session('sitePreviewLink') }}" onfocus="this.select()">
                    {{-- U15: the same Copy button the artifact page has. --}}
                    <button type="button" class="db-btn db-btn-sm db-btn-outline" data-copy="#sitePvLink"
                            onclick="var i=document.querySelector(this.dataset.copy);i.select();navigator.clipboard&&navigator.clipboard.writeText(i.value);this.textContent='Copied';">Copy</button></div></div>
        @endif
        @if ($pvDrafts->isEmpty())
            <p class="ps-muted">There are no drafts to preview.</p>
        @else
            <form method="post" action="{{ route('my.project.site.previews', ['project' => $project]) }}">
                @csrf
                <table class="table db-table">
                    <thead><tr><th scope="col">Include</th><th scope="col">Draft</th><th scope="col">Published as</th></tr></thead>
                    <tbody>
                    @foreach ($pvDrafts as $dr)
                        <tr>
                            <td><input type="checkbox" name="include[]" value="{{ $dr['slug'] }}" checked aria-label="Include {{ $dr['title'] }}"></td>
                            <td>{{ $dr['title'] }} <span class="ps-muted small">{{ $dr['what'] }}</span></td>
                            <td><select name="status[{{ $dr['slug'] }}]" class="form-select form-select-sm" aria-label="{{ $dr['title'] }} shown as">
                                <option value="{{ $dr['what'] === 'page' ? 'public' : 'published' }}">Published</option>
                                <option value="members">Members only</option></select></td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
                <div class="row g-2 align-items-end">
                    <div class="col-md-3"><label class="form-label small" for="pv-aud">Who will open this link?</label>
                        <select id="pv-aud" name="audience" class="form-select form-select-sm" aria-describedby="pv-aud-hint"><option value="public">Anyone (sees what the public will)</option><option value="members">A member of this project</option></select></div>
                    <div class="col-md-2"><label class="form-label small" for="pv-days">Expires after</label>
                        <select id="pv-days" name="days" class="form-select form-select-sm"><option value="1">1 day</option><option value="7" selected>7 days</option><option value="30">30 days</option></select></div>
                    <div class="col-md-4"><label class="form-label small" for="pv-label">Label (optional)</label>
                        <input id="pv-label" name="label" maxlength="120" class="form-control form-control-sm" placeholder="For the editor"></div>
                    <div class="col-md-3"><button type="submit" class="db-btn db-btn-primary db-btn-sm w-100">Create preview link</button></div>
                </div>
                <p class="ps-muted small mt-1" id="pv-aud-hint">"Published as" is how a draft would go live. A link anyone can open leaves out the drafts published as Members only.</p>
            </form>
        @endif
        @if (!empty($previews))
            <ul class="db-art-previews mt-2">
                @foreach ($previews as $pv)
                    @php
                        $pvState = !empty($pv['revoked']) ? 'Revoked' : (!empty($pv['expired']) ? 'Expired' : 'Expires ' . (\App\Custom\SharedPage::date($pv['expires_at'] ?? null) ?? ''));
                        $pvSeen = ($pv['audience'] ?? '') === 'members' ? 'members' : 'the public';
                        $pvOpened = !empty($pv['last_opened_at']) ? 'opened ' . (int) ($pv['opens'] ?? 0) . '×' : 'not opened yet';
                    @endphp
                    <li><span>{{ $pv['label'] ?: 'Preview' }} · as {{ $pvSeen }} · {{ $pvState }} · {{ $pvOpened }}</span>
                        @if (empty($pv['revoked']) && empty($pv['expired']))
                            <form method="post" action="{{ route('my.project.site.preview.revoke', ['project' => $project, 'id' => (int) $pv['id']]) }}"
                                  data-confirm="Revoke {{ $pv['label'] ? '“' . $pv['label'] . '”' : 'this preview link' }}? Whoever has it can no longer open it." onsubmit="return confirm(this.dataset.confirm);">
                                @csrf<button type="submit" class="db-btn db-btn-ghost db-btn-sm">Revoke</button></form>
                        @endif</li>
                @endforeach
            </ul>
        @endif
    </section>
    @endif
</x-db.workspace>
@endsection
