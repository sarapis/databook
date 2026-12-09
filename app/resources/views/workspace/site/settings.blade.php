@extends('layouts.workspace')

@section('content')
{{-- Settings (docs/MANAGE-SITE-REDESIGN-PLAN.md §2): how the site is set up, a Project admin's
     (and a Databook admin's). General · Questions · Data figures · Advanced, one page, each
     part with its own form and its own save, because each is its own api write. --}}
<x-db.workspace :section="$project">
    @include('workspace.site._head')
    @php
        $proj = $c['config']['project'] ?? [];
        $ps = $site ?? null;
        $pst = $siteStatus ?? null;
        $newer = ($pst && !empty($pst['latest']) && empty($pst['latest_is_live'])) ? $pst['latest'] : null;
        $homes = collect($c['pages'])->filter(fn ($p) => !empty($p['route']))->sortBy('position')
            ->mapWithKeys(fn ($p) => [$p['route'] => $p['title'] ?: $p['slug']]);
        $private = ($proj['read'] ?? 'public') === 'private';
        $tasksOn = ($proj['tasks'] ?? null) === 'on';
    @endphp
    <nav class="db-ws-hub-intro" aria-label="Settings">
        <a href="#general">General</a> · <a href="#updates">Updates</a> · <a href="#questions">Questions</a> · <a href="#figures">Data figures</a> · <a href="#advanced">Advanced</a>
    </nav>

    <section class="mt-3" id="general" aria-labelledby="general-h">
        <h2 class="h4" id="general-h">General</h2>
        <form method="post" action="{{ route('my.project.site.settings.save', ['project' => $project]) }}" class="db-settings-form">
            @csrf
            <div class="mb-3">
                <label class="form-label fw-semibold" for="set-name">Site name</label>
                <input id="set-name" name="name" class="form-control" maxlength="80" required value="{{ old('name', $proj['name'] ?? $name) }}">
            </div>
            <div class="mb-3">
                <label class="form-label fw-semibold" for="set-tagline">Tagline</label>
                <textarea id="set-tagline" name="tagline" class="form-control" rows="2" maxlength="300">{{ old('tagline', $proj['tagline'] ?? '') }}</textarea>
                <div class="form-text">One sentence under the name, at the top of every page.</div>
            </div>
            <div class="mb-3">
                <label class="form-label fw-semibold" for="set-home">Home page</label>
                <select id="set-home" name="home" class="form-select">
                    <option value="">The site's own Home page</option>
                    @foreach ($homes as $route => $title)
                        <option value="{{ $route }}" @selected(old('home', $proj['home'] ?? '') === $route)>{{ $title }}</option>
                    @endforeach
                </select>
                <div class="form-text">Where "Home" in the site's menu goes. Only a page in the <a href="{{ route('my.project.site', ['project' => $project, 'tab' => 'menu']) }}">Menu</a> can be Home.</div>
            </div>
            <fieldset class="mb-3">
                <legend class="form-label fw-semibold fs-6">The Tools column</legend>
                @foreach (['open' => 'Starts open', 'closed' => 'Starts closed'] as $v => $l)
                    <div class="form-check">
                        <input class="form-check-input" type="radio" name="tools" id="set-tools-{{ $v }}" value="{{ $v }}" @checked(old('tools', ($proj['tools'] ?? 'open') === 'closed' ? 'closed' : 'open') === $v)>
                        <label class="form-check-label" for="set-tools-{{ $v }}">{{ $l }}</label>
                    </div>
                @endforeach
                <div class="form-text">A reader can still open or close it; this is how it starts.</div>
            </fieldset>
            {{-- D5 (design study 2026-11-21; owner decision 4): review before publishing. --}}
            <fieldset class="mb-3">
                <legend class="form-label fw-semibold fs-6">Publishing</legend>
                @foreach (['on-save' => 'Every save goes live at once', 'manual' => 'Review before publishing: saves wait until a manager publishes'] as $v => $l)
                    <div class="form-check">
                        <input class="form-check-input" type="radio" name="publishing" id="set-pub-{{ $v }}" value="{{ $v }}" @checked(old('publishing', ($proj['publishing'] ?? '') === 'manual' ? 'manual' : 'on-save') === $v)>
                        <label class="form-check-label" for="set-pub-{{ $v }}">{{ $l }}</label>
                    </div>
                @endforeach
                <div class="form-text">When saves wait, each is still checked (figures included), the Dashboard lists what is waiting with
                    Preview and Publish, and a post is emailed when the site is published. Switching back to "at once" publishes what is waiting.</div>
            </fieldset>
            <button type="submit" class="db-btn db-btn-primary">Save changes</button>
        </form>

        <div class="db-settings-row mt-4">
            <div>
                <div class="fw-semibold">Who can read the site</div>
                <div class="small">@if ($private)<x-db.badge tone="warning">Private: members only</x-db.badge>@else<x-db.badge tone="neutral">Public: anyone</x-db.badge>@endif</div>
            </div>
            <form method="POST" action="{{ route('my.project.site.read', ['project' => $project]) }}"
                  onsubmit="return confirm({{ \Illuminate\Support\Js::from($private ? 'Make the site public? Anyone will be able to read it.' : 'Make the site private? Only the project\'s members will be able to read it.') }});">
                @csrf
                <input type="hidden" name="read" value="{{ $private ? 'public' : 'private' }}">
                <button type="submit" class="db-btn db-btn-ghost db-btn-sm">{{ $private ? 'Make it public' : 'Make it private' }}</button>
            </form>
        </div>
        <div class="db-settings-row">
            <div>
                <div class="fw-semibold">Tasks</div>
                <div class="small">@if ($tasksOn)<x-db.badge tone="success">On</x-db.badge> <a href="{{ route('project-site.tasks', ['project' => $project]) }}">open Tasks</a>@else<x-db.badge tone="neutral">Off</x-db.badge> signed-in readers see none (they are kept)@endif</div>
            </div>
            <form method="POST" action="{{ route('my.project.site.tasks', ['project' => $project]) }}">
                @csrf
                <input type="hidden" name="tasks" value="{{ $tasksOn ? 'off' : 'on' }}">
                <button type="submit" class="db-btn db-btn-ghost db-btn-sm">{{ $tasksOn ? 'Turn tasks off' : 'Turn tasks on' }}</button>
            </form>
        </div>
    </section>

    {{-- Updates (docs/PROJECT-UPDATES-PLAN.md §7): three switches, all off by default; the
         subscribers as counts, never addresses (D5); a download only once a Databook admin
         allows it. --}}
    @php
        $u = \App\Http\Controllers\ProjectSiteAdmin::updatesOn($c);
        $isAdmin = \App\Http\Middleware\RequireWorkspaceRole::holds($me['roles'] ?? [], 'admin');
    @endphp
    <section class="mt-5" id="updates" aria-labelledby="updates-h">
        <h2 class="h4" id="updates-h">Updates</h2>
        <p class="ps-muted">Let readers follow the project, post news, and send each post to the followers.</p>
        <form method="post" action="{{ route('my.project.site.settings.updates', ['project' => $project]) }}" class="db-settings-form">
            @csrf
            @foreach (['subscribe' => ['Collect followers', 'A "Follow this project" button on the site. Signed-out readers give an email address and confirm it.'],
                       'posts' => ['Post updates', 'An Updates page on the site, and an Updates tab here to write posts.'],
                       'email' => ['Send posts to followers', 'Publishing a post can also send it to them, once, in their daily email. Needs both of the above.']] as $k => [$l, $help])
                <div class="form-check mb-2">
                    <input class="form-check-input" type="checkbox" name="{{ $k }}" value="1" id="up-{{ $k }}" @checked($u[$k])>
                    <label class="form-check-label fw-semibold" for="up-{{ $k }}">{{ $l }}</label>
                    <div class="form-text mt-0">{{ $help }}</div>
                </div>
            @endforeach
            <button type="submit" class="db-btn db-btn-primary">Save</button>
        </form>
        <div class="db-settings-row mt-3">
            <div>
                <div class="fw-semibold">Followers</div>
                <div class="small">{{ $subCounts['subscribed'] }} following ({{ $subCounts['last_30_days'] }} signed up in the last 30 days)
                    · {{ $subCounts['waiting'] }} waiting to confirm · {{ $subCounts['stopped'] }} stopped</div>
                <div class="ps-muted small">Their addresses are private. A follower who signed up here also gets Databook's occasional newsletter, and can stop either.</div>
            </div>
            @if ($exportAllowed)
                <a href="{{ route('my.project.site.subscribers', ['project' => $project]) }}" class="db-btn db-btn-ghost db-btn-sm" title="The followers who get email"><x-db.icon name="download" /> Download</a>
            @endif
        </div>
        @if ($isAdmin)
            <div class="db-settings-row">
                <div><div class="fw-semibold">Download the followers</div>
                    <div class="small ps-muted">The followers who get email, for this project's Project admins. A Databook admin's switch: off by default. Every download is logged.</div></div>
                <form method="post" action="{{ route('my.project.site.settings.export', ['project' => $project]) }}">
                    @csrf<input type="hidden" name="export" value="{{ $exportAllowed ? '0' : '1' }}">
                    <button type="submit" class="db-btn db-btn-ghost db-btn-sm">{{ $exportAllowed ? 'Turn it off' : 'Allow it' }}</button>
                </form>
            </div>
        @endif
    </section>

    <section class="mt-5" id="questions" aria-labelledby="questions-h">
        <h2 class="h4" id="questions-h">Questions: who they wait on</h2>
        @include('workspace.site._addressees')
    </section>

    <section class="mt-5" id="figures" aria-labelledby="figures-h">
        <h2 class="h4" id="figures-h">Data figures</h2>
        @include('workspace.site._figures')
    </section>

    <section class="mt-5" id="advanced" aria-labelledby="advanced-h">
        <h2 class="h4" id="advanced-h">Advanced</h2>
        <p class="ps-muted">What is live, exactly. Nothing here needs changing day to day.</p>
        <dl class="db-settings-dl">
            <dt>Address</dt><dd><a href="{{ $siteUrl }}">{{ $siteUrl }}</a> <span class="ps-muted small">(a Databook admin changes it: every page moves)</span></dd>
            @if ($ps)
                <dt>Published</dt><dd>{{ substr($ps['version']['published_at'] ?? '', 0, 16) }}</dd>
                <dt>Version</dt><dd><code>{{ substr($ps['version']['sha256'] ?? '', 0, 12) }}</code></dd>
                <dt>Content</dt><dd>{{ $ps['documents'] }} {{ \Illuminate\Support\Str::plural('page', $ps['documents']) }} written here, {{ $ps['open'] }} open {{ \Illuminate\Support\Str::plural('question', $ps['open']) }}
                    @if ($ps['sample']) · <x-db.badge tone="warning">{{ $ps['sample'] }} sample</x-db.badge>@endif</dd>
            @else
                <dt>Published</dt><dd class="ps-muted">No version is live yet.</dd>
            @endif
        </dl>
        @if ($newer)
            <p class="mb-0">A newer version is stored but not live:
                <a href="{{ route('project-site.preview', ['project' => $project, 'version' => $newer['id']]) }}">preview version {{ $newer['id'] }}</a>
                <span class="ps-muted">(commit <code>{{ substr($newer['git_commit'] ?? '', 0, 8) }}</code>)</span></p>
        @endif
    </section>
</x-db.workspace>
@endsection
