{{-- The head of every Manage site page (ProjectSiteAdmin; docs/MANAGE-SITE-REDESIGN-PLAN.md §2):
     where you are, the site's sections as a menu (not status pills), a link to the live site,
     and what the last save did. The content tabs and Members are every manager's; Settings a
     Project admin's (ProjectMembers, ProjectSiteAdmin::settings); History everyone's. The
     project's tasks are its Your work, apart (/my/projects/{slug}). --}}
@php
    $isProjectAdmin = \App\Custom\WorkspaceProjects::projectAdmin($me ?? null, $project);
    $siteTabs = [];
    // A page without the site's content (Members) passes $postsOn, read from the live site.
    $posts = isset($c) ? \App\Http\Controllers\ProjectSiteAdmin::updatesOn($c)['posts'] : !empty($postsOn);
    foreach (\App\Http\Controllers\ProjectSiteAdmin::TABS as $key => $label)
        if ($key !== 'updates' || $posts || $tab === 'updates')
            $siteTabs[] = [$key, $label, route('my.project.site', ['project' => $project, 'tab' => $key])];
    // Members: every Manager reads it and decides join requests (ProjectMembers::index), so every Manager has its tab
    // (design review 2026-12-03, m19); Settings stays a Project admin's.
    $siteTabs[] = ['members', 'Members', route('my.project.members', ['project' => $project])];
    // Moderation (re-review 2026-12-04, N11): the project's Moderation task where this person has it (its Managers,
    // while the project has a moderation queue), read from the nav the menu is built from, so the two never differ.
    // Its count is the items waiting; none when unknown or zero.
    $modTask = collect(\App\Custom\WorkspaceNav::project(\App\Custom\WorkspaceNav::build($me ?? null), $project)['tasks'] ?? [])
        ->firstWhere('key', 'moderation:' . $project);
    if ($modTask)
        $siteTabs[] = ['moderation', 'Moderation', $modTask['href'],
                       is_int($modTask['count'] ?? null) && $modTask['count'] > 0 ? $modTask['count'] : null];
    if ($isProjectAdmin)
        $siteTabs[] = ['settings', 'Settings', route('my.project.site.settings', ['project' => $project])];
    $siteTabs[] = ['history', 'History', route('my.project.site.history', ['project' => $project])];
    $here = collect($siteTabs)->firstWhere(0, $tab)[1] ?? null;
@endphp
{{-- One heading for every page of a project (design review m19): the trail (Tasks / the project's Your work /
     Manage site / this tab), then the project's name. The shell draws no project row over these pages
     (WorkspaceNav::tabs), so this tab row is the one navigation row of the project. Moderation is a task of the
     project, not a part of its site: its trail is Tasks / the project / Moderation (N11). --}}
<div class="db-eyebrow"><a href="{{ route('my.tasks') }}">Tasks</a>
    / <a href="{{ route('my.project', ['project' => $project]) }}">{{ $name }}</a>
    / @if ($tab === 'moderation')Moderation @elseif ($tab === 'dashboard')Manage site @else<a href="{{ route('my.project.site.home', ['project' => $project]) }}">Manage site</a>@if ($here) / {{ $here }}@endif @endif</div>
<div class="d-flex flex-wrap align-items-baseline gap-3 mb-1">
    <h1 class="mb-0">{{ $name }}</h1>
    <a href="{{ $siteUrl }}" class="db-btn db-btn-ghost db-btn-sm" target="_blank" rel="noopener"><x-db.icon name="box-arrow-up-right" /> View the site</a>
</div>
<x-db.tabs :scroll="true" class="mb-3" aria-label="Manage site: {{ $name }}">
    @foreach ($siteTabs as $st)
        @php [$key, $label, $href] = $st; $stCount = $st[3] ?? null; @endphp
        <x-db.tab :href="$href" :active="$tab === $key" :aria-current="$tab === $key ? 'page' : null">{{ $label }}@if ($stCount)<span class="db-tab-count">{{ number_format($stCount) }}<span class="visually-hidden"> waiting</span></span>@endif</x-db.tab>
    @endforeach
</x-db.tabs>
@if (isset($c) && ($c['publishing'] ?? 'on-save') === 'manual' && !empty($c['unpublished']['pending']))
    {{-- D5 (design study 2026-11-21): this site reviews before publishing, and saved edits are waiting.
         Every tab says so, so no editor mistakes what they see here for what readers see. --}}
    @php
        $upN = (int) ($c['unpublished']['changes'] ?? 0);
        $upSince = \App\Custom\SharedPage::date($c['unpublished']['since'] ?? null);
        $upText = ($upN ? $upN . ' unpublished ' . \Illuminate\Support\Str::plural('change', $upN) : 'Unpublished changes')
            . ($upSince ? ' since ' . $upSince : '') . '. Readers still see the site as last published.';
    @endphp
    <div class="db-alert db-alert-warning" role="status" id="unpublished"><i class="bi bi-hourglass-split" aria-hidden="true"></i>
        <div class="db-alert-body">
            <strong>{{ $upText }}</strong>
            @if ($tab === 'dashboard')
                {{-- U11: what is waiting, by page, before anyone publishes it. --}}
                @php
                    $upEdits = array_values(array_filter($c['unpublished']['edits'] ?? [], 'is_array'));
                    $upKinds = ['document' => 'Page', 'page' => 'Menu', 'question' => 'Question', 'content' => 'Site settings'];
                @endphp
                @if ($upEdits)
                    <ul class="small mb-1 mt-1">
                        @foreach ($upEdits as $e)
                            <li>{{ $upKinds[$e['kind'] ?? ''] ?? 'Change' }}: @if (!empty($e['href']))<a href="{{ $e['href'] }}">{{ $e['label'] ?? $e['key'] }}</a>@else{{ $e['label'] ?? ($e['key'] ?? '') }}@endif · {{ \App\Custom\SharedPage::date($e['at'] ?? null) }}{{ !empty($e['by_name']) ? ' · ' . $e['by_name'] : '' }}</li>
                        @endforeach
                    </ul>
                @endif
                <div class="d-flex flex-wrap gap-2 mt-2 align-items-start">
                    @if (!empty($c['unpublished']['version_id']))
                        {{-- Private, no link key: only this site's managers can open it. View as on its pages
                             shows it as a member or as the public. --}}
                        <a class="db-btn db-btn-outline db-btn-sm" href="{{ route('project-site.preview', ['project' => $project, 'version' => (int) $c['unpublished']['version_id']]) }}">
                            <i class="bi bi-eye" aria-hidden="true"></i> Preview the waiting changes</a>
                    @endif
                    <form method="post" action="{{ route('my.project.site.publish', ['project' => $project]) }}"
                          data-confirm="Publish {{ $upN ? $upN . ' ' . \Illuminate\Support\Str::plural('change', $upN) : 'the waiting changes' }}? Readers see them at once." onsubmit="var n = this.querySelectorAll('input[name=&quot;email_posts[]&quot;]:checked').length; return confirm(this.dataset.confirm + (n ? ' ' + n + (n === 1 ? ' post is' : ' posts are') + ' then sent to followers.' : ''));">
                        @csrf
                        @if (!empty($unsentPosts) && $isProjectAdmin)
                            <fieldset class="mb-1"><legend class="small mb-0">Also send these posts to followers:</legend>
                                @foreach ($unsentPosts as $up)
                                    <label class="small d-block"><input type="checkbox" name="email_posts[]" value="{{ $up['slug'] }}"> {{ $up['title'] }}</label>
                                @endforeach
                            </fieldset>
                        @endif
                        <button type="submit" class="db-btn db-btn-primary db-btn-sm"><i class="bi bi-upload" aria-hidden="true"></i> Publish</button>
                    </form>
                </div>
            @else
                <a href="{{ route('my.project.site.home', ['project' => $project]) }}#unpublished">Preview or publish them on the Dashboard</a>.
            @endif
        </div></div>
@endif
@if (session('siteNotice'))
    <x-db.alert tone="success" icon="check-circle" class="mb-3">{{ session('siteNotice') }}</x-db.alert>
@endif
@if (session('siteError'))
    <x-db.alert tone="danger" icon="exclamation-triangle" class="mb-3"><strong>Not saved.</strong> {{ session('siteError') }}</x-db.alert>
@endif
