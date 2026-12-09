{{-- A project site's frame (docs/PROJECT-SITES-PLAN.md decisions 20-25; the owner's
     layout of 2026-10-11), around EITHER a site page (project-site/layout, yielding
     `ps-content`) OR one of the project's artifacts, a Databook page the base layout
     wraps (yielding `content`; the `site-artifact` middleware set $siteFrame). One
     frame, so the two cannot drift. Included with: f (ProjectSite::frame), yieldName,
     sideActive (the site page this is, if any).
       - the site's name, and across the top HOME then the project's ARTIFACTS: what
         the project made. Both the name and Home lead to Home;
       - a breadcrumb (Workspace / the project / this page) above the top menu;
       - TOOLS (the site's own pages, one list: ProjectSite::TOOLS), a grey box on the
         left under the top menu: open on the site's pages, icons only on an artifact
         unless the project says otherwise; the toggle lasts for the page. A phone has
         no Tools column: a Tools button in the band opens the box OVER the page, on a backdrop;
       - on Home, when Home is an artifact (Digital Services' Overview), the site's
         own cards after it. --}}
@php
    // Tasks only where the site has them, signed in (ProjectSite::toolsFor); decided here, per
    // request: an artifact's frame is cached for every reader (SiteArtifact).
    $tools = \App\Http\Controllers\ProjectSite::toolsFor(!empty($f['tasksEnabled']), (bool) \App\Custom\DatabookAPI::userToken(), !empty($f['updates']['posts']), !empty($f['newsOn']));
    $preview = $f['preview'] ?? null;
    $slug = $f['slug'];
    $homeHref = $f['artifacts'][0]['href'] ?? route('project-site', ['project' => $slug]);
    $anySample = !empty($f['sample']);
    // Where the tools start: as the project says (`project.tools`; Digital Services: closed,
    // so the tables keep their width), on EVERY page of the site (owner, 2026-10-13: one
    // layout for Home, the analysis pages and the site's own pages; until then the site's
    // own pages always opened them, which moved their content 164px right). The toggle
    // lasts for this page.
    $toolsDefault = $f['tools'] ?? 'open';
    // The way back (js/db-project-trail.js): a page of this site remembers itself in the tab, with
    // the paths of the Databook pages its "Use the data" menu opens, so a page under one of them
    // leads its breadcrumbs with the project however the reader got there. A preview never does.
    $trailData = collect($f['artifacts'] ?? [])->filter(fn ($a) => !empty($a['external']))
        ->map(fn ($a) => rtrim((string) parse_url($a['href'], PHP_URL_PATH), '/'))->filter()->unique()->values()->all();
    // ...and the page's own name, for "Back to <page>" ('' on Home, where the project's name says it).
    $trailArt = collect($f['artifacts'] ?? [])->firstWhere('slug', $f['active'] ?? null);
    $trailHere = (string) ($f['here'] ?? (($trailArt && $trailArt['slug'] !== 'home' && empty($trailArt['external'])) ? $trailArt['title'] : ''));
@endphp
<div class="ps-site" id="psSite" data-project="{{ $slug }}" data-tools="{{ $preview ? 'closed' : $toolsDefault }}" data-tools-default="{{ $toolsDefault }}"
     @unless($preview) data-trail-name="{{ $f['name'] }}" data-trail-data="{{ json_encode($trailData, JSON_UNESCAPED_SLASHES) }}" data-trail-here="{{ \Illuminate\Support\Str::limit($trailHere, 60) }}" @endunless>
    <header class="ps-head">
        {{-- Where you are: "← Projects / the site / the page" (owner, 2026-10-23), the same in the
             classic layout and the shell. ← Projects leads to the Projects page (/sites,
             SiteNav::projectsHome), the site's name to its Home, and the last step is this page.
             A page BELOW a tab (a product under Products) ends on that tab, as a link back to it.
             The site's name stays large under the trail, as the band's heading. --}}
        @php
            $activeArtifact = collect($f['artifacts'] ?? [])->firstWhere('slug', $f['active'] ?? null);
            $tab = ($activeArtifact && $activeArtifact['slug'] !== 'home' && empty($activeArtifact['external'])) ? $activeArtifact : null;
            if (!empty($f['here']))                    // a site page (About, Questions, a document): its own name
                $trail = [[null, $f['here']]];
            elseif ($tab && ($f['exact'] ?? false))    // a tab's own page
                $trail = [[null, $tab['title']]];
            elseif ($tab)                              // a page below a tab: the tab leads back to it
                $trail = [[$tab['href'], $tab['title']]];
            else                                       // Home: the site is where you are
                $trail = [];
        @endphp
        <div class="ps-head-top">
        <nav class="ps-crumbs" aria-label="Breadcrumb">
            <a href="{{ \App\Custom\SiteNav::projectsHome($me ?? null) }}" class="ps-crumb-root" title="All projects"><span aria-hidden="true">&larr;</span> Projects</a>
            <span class="ps-crumb-sep" aria-hidden="true">/</span>
            @if($trail)
            <a href="{{ $homeHref }}" class="ps-crumb-site">{{ $f['name'] }}</a>
            @else
            <span class="ps-crumb-site" aria-current="page">{{ $f['name'] }}</span>
            @endif
            @foreach($trail as [$tHref, $tLabel])
            <span class="ps-crumb-sep" aria-hidden="true">/</span>
            @if($tHref)
            <a href="{{ $tHref }}" class="ps-crumb-tab">{{ $tLabel }}</a>
            @else
            <span class="ps-crumb-here" aria-current="page">{{ \Illuminate\Support\Str::limit($tLabel, 60) }}</span>
            @endif
            @endforeach
        </nav>
        @if(!$preview && config('identity.enabled') && \App\Custom\WorkspaceProjects::member($me ?? null, $slug))
        {{-- A member's way to their work on this project (owner, 2026-11-04: the left menu no
             longer lists it, being the same for every viewer). Decided per request, never cached
             with the frame. --}}
        <a href="{{ route('my.project', ['project' => $slug]) }}" class="ps-your-work"><i class="bi bi-person-workspace" aria-hidden="true"></i> Your work</a>
        @endif
        @unless($preview)
        {{-- A phone has no Tools column (owner, 2026-11-01: it cost the page a column even
             closed): this button opens the same box as a drawer over the page. --}}
        <button type="button" class="ps-tools-open" id="psToolsOpen" aria-controls="psTools" aria-expanded="false">
            <i class="bi bi-layout-sidebar" aria-hidden="true"></i> Tools
        </button>
        @endunless
        </div>
        <a href="{{ $homeHref }}" class="ps-title">{{ $f['name'] }}</a>
        @if($preview && is_string($preview['token'] ?? null))
        {{-- D4: a manager's preview link of the site's drafts. --}}
        @php
            $pvUntil = \App\Custom\SharedPage::date($preview['expires_at'] ?? null);
            $pvText = 'Preview of ' . $f['name'] . ' · not published' . (($preview['audience'] ?? '') === 'members' ? ' · for the project\'s members' : ' · as the public will see it')
                . ($pvUntil ? ' · this link expires ' . $pvUntil : '');
        @endphp
        <x-db.alert tone="info" icon="eye" class="mt-2">
            <strong>{{ $pvText }}</strong>.
            <a href="{{ route('shared.preview', ['token' => $preview['token']]) }}">Preview home</a>
            {{-- The site's menu is not drawn in a preview: its pages are listed here, so a previewed
                 page (a draft artifact page, an uploaded page) can be reached (live check 2026-11-23). --}}
            @php $pvPages = collect($f['artifacts'] ?? [])->filter(fn ($a) => str_contains((string) ($a['href'] ?? ''), '/preview/'))->values(); @endphp
            @if ($pvPages->isNotEmpty())
                · Pages: @foreach ($pvPages as $pvP)<a href="{{ $pvP['href'] }}">{{ $pvP['title'] }}</a>@if (!$loop->last), @endif @endforeach
            @endif
        </x-db.alert>
        @elseif($preview)
        <x-db.alert tone="info" icon="eye" class="mt-2">
            <strong>Preview of version {{ $preview['id'] }}</strong>
            (<code>{{ substr($preview['sha256'] ?? '', 0, 12) }}</code>, commit <code>{{ substr($preview['git_commit'] ?? '', 0, 8) }}</code>).
            Only this site's managers can see it, and it may not be live.
            <a href="{{ route('project-site.preview', ['project' => $slug, 'version' => $preview['id']]) }}">Preview home</a> ·
            <a href="{{ route('my.project', ['project' => $slug]) }}">Back to the project</a>
        </x-db.alert>
        @else
        @php
            // The site's own pages are tabs; Databook pages it links (outside /sites/{project}/:
            // ProjectSite::frame's `external`) are gathered in ONE "Use the data" menu, marked as
            // leaving the site. Each gets ?from= so it can lead back (App\Custom\ProjectReturn),
            // then its anchor (ProjectSite::ANCHORS: Titles explorer opens at the explorer).
            $hrefOf = function ($a) use ($slug) {
                $h = $a['href'];
                if (!empty($a['external']))
                    $h .= (str_contains($h, '?') ? '&' : '?') . 'from=' . urlencode($slug);
                return $h . (!empty($a['anchor']) ? '#' . $a['anchor'] : '');
            };
            // Decision 38: an archived page leaves the menu (shown only while you are on it).
            $shownArts = collect($f['artifacts'])->filter(fn ($a) => ($a['status'] ?? 'public') !== 'archived' || ($f['active'] ?? null) === $a['slug']);
            $ownArts = $shownArts->reject(fn ($a) => !empty($a['external']));
            $dataArts = $shownArts->filter(fn ($a) => !empty($a['external']));
        @endphp
        @php
            $sideActive = $sideActive ?? null;
            // SECTIONS (ProjectSite::frame `sections`): the menu as topics, each a dropdown of its
            // pages (owner, 2026-10-29: one layer, not a second row); a topic with one page is a
            // plain link to it. A Databook page is marked as leaving the site and opens in a new
            // tab, since its breadcrumbs do not lead back here. Pages no topic names keep their
            // place (own pages as pills, Databook pages in "Use the data").
            $secs = collect($f['sections'] ?? [])->map(function ($sec) use ($shownArts, $f, $sideActive) {
                $shown = $shownArts->keyBy('slug');
                $sec['items'] = collect($sec['items'])->filter(fn ($i) => !empty($i['tool']) || $shown->has($i['slug']))->values()->all();
                $sec['own'] = collect($sec['items'])->first(fn ($i) => empty($i['external']));
                $sec['active'] = collect($sec['items'])->contains(fn ($i) => empty($i['external'])
                    && ($i['slug'] === ($f['active'] ?? null) || (!empty($i['tool']) && $i['slug'] === ($sideActive ?? null))));
                return $sec;
            })->filter(fn ($sec) => $sec['items'])->values();
            $inSec = $secs->flatMap(fn ($sec) => collect($sec['items'])->pluck('slug'))->unique()->all();
            $isHere = fn ($a) => ($a['slug'] === ($f['active'] ?? null) && empty($a['external'])) || (!empty($a['tool']) && $a['slug'] === ($sideActive ?? null));
        @endphp
        @if($secs->isNotEmpty())
        {{-- One row, wrapping on a phone (never scrolling sideways: that would clip an open menu). --}}
        <nav class="ps-topics" aria-label="{{ $f['name'] }}: Home and the project's topics">
            @foreach($ownArts->reject(fn ($a) => in_array($a['slug'], $inSec, true)) as $a)
                <a href="{{ $hrefOf($a) }}" class="ps-artifact-link{{ ($f['active'] ?? null) === $a['slug'] ? ' is-active' : '' }}"@if(($f['active'] ?? null) === $a['slug']) aria-current="page"@endif>{{ $a['title'] }}</a>
                @if($a['slug'] === 'home')
                    @foreach($secs as $sec)
                        @if($sec['own'] && count($sec['items']) === 1)
                            <a href="{{ $hrefOf($sec['own']) }}" class="ps-artifact-link{{ $sec['active'] ? ' is-active' : '' }}"@if($sec['active']) aria-current="page"@endif>{{ $sec['title'] }}</a>
                        @else
                            <details class="ps-artifact-data ps-topic">
                                <summary class="ps-artifact-link{{ $sec['active'] ? ' is-active' : '' }}">{{ $sec['title'] }} <i class="bi bi-chevron-down" aria-hidden="true"></i></summary>
                                <div class="ps-artifact-data-panel">
                                    {{-- The site's own pages first; then Databook's, after a rule and a note. --}}
                                    @foreach(collect($sec['items'])->reject(fn ($i) => !empty($i['external'])) as $a2)
                                        <a href="{{ $hrefOf($a2) }}" class="ps-artifact-data-item{{ $isHere($a2) ? ' is-active' : '' }}"@if($isHere($a2)) aria-current="page"@endif>{{ $a2['title'] }}</a>
                                    @endforeach
                                    @php $ext = collect($sec['items'])->filter(fn ($i) => !empty($i['external'])); @endphp
                                    @if($ext->isNotEmpty())
                                        <p class="ps-artifact-data-note{{ $sec['own'] ? ' ps-artifact-data-note--after' : '' }}">On Databook, outside this site</p>
                                        @foreach($ext as $a2)
                                            <a href="{{ $hrefOf($a2) }}" class="ps-artifact-data-item" target="_blank" rel="noopener" title="On Databook, outside this site: opens in a new tab">{{ $a2['title'] }} <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a>
                                        @endforeach
                                    @endif
                                </div>
                            </details>
                        @endif
                    @endforeach
                @endif
            @endforeach
            @php $loose = $dataArts->reject(fn ($a) => in_array($a['slug'], $inSec, true)); @endphp
            @if($loose->isNotEmpty())
                <details class="ps-artifact-data ps-topic">
                    <summary class="ps-artifact-link">Use the data <i class="bi bi-chevron-down" aria-hidden="true"></i></summary>
                    <div class="ps-artifact-data-panel">
                        <p class="ps-artifact-data-note">Databook pages, outside this site</p>
                        @foreach($loose as $a)
                            <a href="{{ $hrefOf($a) }}" class="ps-artifact-data-item" target="_blank" rel="noopener">{{ $a['title'] }} <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a>
                        @endforeach
                    </div>
                </details>
            @endif
        </nav>
        @else
        {{-- The menu sits BESIDE the pills, not inside them: on a phone the pills scroll
             sideways, which would clip a dropdown opened inside the scrolling row. --}}
        <div class="ps-artifacts-bar">
        <nav class="ps-artifacts" aria-label="{{ $f['name'] }}: Home and what the project made">
            @foreach($ownArts as $a)
                {{-- a members-only or draft page reaches this list only for a viewer allowed it. --}}
                <a href="{{ $hrefOf($a) }}" class="ps-artifact-link{{ ($f['active'] ?? null) === $a['slug'] ? ' is-active' : '' }}"@if(($f['active'] ?? null) === $a['slug']) aria-current="page"@endif>{{ $a['title'] }}@if(($a['status'] ?? 'public') === 'members') <i class="bi bi-lock" title="Members only" aria-label="Members only"></i>@elseif(($a['status'] ?? 'public') === 'draft') <i class="bi bi-pencil" title="Draft" aria-label="Draft"></i>@endif</a>
            @endforeach
        </nav>
            @if($dataArts->isNotEmpty())
                <details class="ps-artifact-data">
                    <summary class="ps-artifact-link">Use the data <i class="bi bi-chevron-down" aria-hidden="true"></i></summary>
                    <div class="ps-artifact-data-panel">
                        <p class="ps-artifact-data-note">Databook pages, outside this site</p>
                        @foreach($dataArts as $a)
                            <a href="{{ $hrefOf($a) }}" class="ps-artifact-data-item">{{ $a['title'] }} <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i></a>
                        @endforeach
                    </div>
                </details>
            @endif
        </div>
        @endif
        @endif
    </header>

    <div class="ps-body">
        @unless($preview)
        <div class="ps-tools-backdrop" id="psToolsBackdrop" hidden></div>
        <aside class="ps-tools" id="psTools" aria-label="Tools">
            <div class="ps-tools-inner">
                <button type="button" class="ps-tools-toggle" id="psToolsToggle" aria-controls="psTools"
                        aria-expanded="{{ $toolsDefault === 'open' ? 'true' : 'false' }}" title="Show or hide the tools' names">
                    <span class="ps-tools-label ps-tools-heading">Tools</span>
                    <i class="bi bi-chevron-right ps-tools-chev ps-tools-chev-open" aria-hidden="true"></i><i class="bi bi-chevron-left ps-tools-chev ps-tools-chev-close" aria-hidden="true"></i>
                </button>
                @foreach($tools as $key => $tool)
                    <a href="{{ \App\Http\Controllers\ProjectSite::toolUrl($slug, $tool) }}" class="ps-tools-link{{ $sideActive === $key ? ' is-active' : '' }}" title="{{ $tool[0] }}"@if($sideActive === $key) aria-current="page"@endif><i class="bi bi-{{ $tool[1] }}" aria-hidden="true"></i><span class="ps-tools-label">{{ $tool[0] }}</span></a>
                @endforeach
                @if(!empty($f['updates']['subscribe']))
                    {{-- "Keep me updated" (docs/PROJECT-UPDATES-PLAN.md §6): the project collects subscribers. --}}
                    <a href="{{ route('project-site.subscribe.form', ['project' => $slug]) }}" class="ps-tools-link{{ $sideActive === 'subscribe' ? ' is-active' : '' }}" title="Follow this project"><i class="bi bi-envelope-paper" aria-hidden="true"></i><span class="ps-tools-label">Follow this project</span></a>
                @endif
                @if($f['canEdit'] ?? false)
                    {{-- For the site's editors (the api says who): its management pages in the Workspace. --}}
                    <a href="{{ route('my.project.site.home', ['project' => $slug]) }}" class="ps-tools-link" title="Manage this site"><i class="bi bi-pencil-square" aria-hidden="true"></i><span class="ps-tools-label">Manage this site</span></a>
                @endif
            </div>
        </aside>
        @endunless
        <div class="ps-main">
            @if(!empty($f['viewAs']) && !$preview)
                @include('project-site._view-as-bar', ['va' => $f['viewAs']])
            @endif
            @if($anySample && ($f['isHome'] ?? false))
                <x-db.alert tone="warning" icon="cone-striped">
                    <strong>Sample content.</strong> Some documents here were written to build this site and are not findings.
                    Each one says so at the top.
                </x-db.alert>
            @endif
            @php
                // Decision 22: on an artifact's own page (not a page below it), comments on it.
                // The questions citing it sit under the page's own h1 (project-site._citing),
                // so every page's title starts at the same height.
                $onArtifact = $yieldName === 'content' && ($f['exact'] ?? false) && !empty($f['active']) && !$preview;
                $artifactHere = $onArtifact ? collect($f['artifacts'])->firstWhere('slug', $f['active']) : null;
                $artifactBack = $artifactHere ? (parse_url($artifactHere['href'], PHP_URL_PATH) ?: \App\Custom\ProjectSites::url($slug)) . '#comments' : null;
            @endphp
            @if($yieldName === 'content' && ($f['exact'] ?? false))
                @include('project-site._status-banner', ['status' => $f['pageStatus'] ?? 'public', 'what' => 'page'])
            @endif
            @yield($yieldName)
            @if(($f['isHome'] ?? false) && ($f['homeIsArtifact'] ?? false) && $yieldName === 'content')
                @include('project-site._home-cards', ['f' => $f])
                @include('project-site._home-news', ['f' => $f])
                @include('project-site._home-updates', ['f' => $f])
            @endif
            @if($onArtifact && $artifactHere)
                <section id="comments" class="ps-artifact-comments mt-4">
                    <h2 class="h5">Comments on this page</h2>
                    @include('project-site._comments', ['site' => ['slug' => $slug, 'preview' => null], 'kind' => 'artifact',
                        'target' => $f['active'], 'items' => $f['artifactComments'] ?? [], 'back' => $artifactBack, 'me' => $me ?? null])
                </section>
            @endif
        </div>
    </div>

    @unless($preview)
    <footer class="ps-foot">
        @if(!empty($f['version']['sha256']))
            Published version <code title="{{ $f['version']['sha256'] }}">{{ substr($f['version']['sha256'], 0, 12) }}</code>
            @if(!empty($f['version']['git_commit'])) from commit <code>{{ substr($f['version']['git_commit'], 0, 8) }}</code>@endif
            @if(!empty($f['version']['published_at'])) · {{ \App\Custom\DateText::date(substr($f['version']['published_at'], 0, 10)) }}@endif ·
        @endif
        {{-- The tools again, for a reader without JavaScript (the drawer's toggle needs it). --}}
        @foreach($tools as $key => $tool)<a href="{{ \App\Http\Controllers\ProjectSite::toolUrl($slug, $tool) }}">{{ $tool[0] }}</a> · @endforeach
        <a href="{{ route('project-site.manifest', ['project' => $slug]) }}">manifest.json</a> ·
        <a href="{{ route('project-site.llms', ['project' => $slug]) }}">llms.txt</a>
    </footer>
    @endunless
</div>
@unless($preview)
<script>
// The tools: each page starts from its own rule (data-tools-default: open on the site's
// pages, the project's choice on an artifact); the toggle lasts for this page. A phone has
// no column: the band's Tools button opens the box as a drawer over the page, and the box's
// own toggle, Escape or the backdrop closes it, back to that button.
(function () {
    var site = document.getElementById('psSite'), btn = document.getElementById('psToolsToggle');
    if (!site || !btn) return;
    var narrow = window.matchMedia('(max-width: 991.98px)');
    var backdrop = document.getElementById('psToolsBackdrop'), opener = document.getElementById('psToolsOpen');
    function set(state) {
        site.dataset.tools = state;
        btn.setAttribute('aria-expanded', state === 'open' ? 'true' : 'false');
        if (opener) opener.setAttribute('aria-expanded', state === 'open' && narrow.matches ? 'true' : 'false');
        if (backdrop) backdrop.hidden = !(state === 'open' && narrow.matches);
    }
    function closeDrawer() { set('closed'); if (opener) opener.focus(); }
    set(narrow.matches ? 'closed' : site.dataset.toolsDefault);
    btn.addEventListener('click', function () {
        if (narrow.matches && site.dataset.tools === 'open') closeDrawer();
        else set(site.dataset.tools === 'open' ? 'closed' : 'open');
    });
    if (opener) opener.addEventListener('click', function () { set('open'); btn.focus(); });
    if (backdrop) backdrop.addEventListener('click', closeDrawer);
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && site.dataset.tools === 'open' && narrow.matches) closeDrawer();
    });
    narrow.addEventListener('change', function () { set(narrow.matches ? 'closed' : site.dataset.toolsDefault); });
})();
// The topic menus (<details>, so they open without this): one open at a time, closed by a click
// elsewhere or Escape, and a menu near the window's right edge opens leftwards, never past it.
(function () {
    var menus = document.querySelectorAll('.ps-topics details.ps-topic');
    menus.forEach(function (d) {
        d.addEventListener('toggle', function () {
            if (!d.open) return;
            menus.forEach(function (o) { if (o !== d) o.open = false; });
            var p = d.lastElementChild;   // the panel, after the summary
            d.classList.remove('is-flipped');
            if (p && p.getBoundingClientRect().right > document.documentElement.clientWidth - 8) d.classList.add('is-flipped');
        });
    });
    document.addEventListener('click', function (e) {
        menus.forEach(function (d) { if (d.open && !d.contains(e.target)) d.open = false; });
    });
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') return;
        menus.forEach(function (d) { if (d.open) { d.open = false; d.querySelector('summary').focus(); } });
    });
})();
</script>
@endunless
{{-- The site's public assistant (owner, 2026-10-28): the corner chat, on every page of a public
     site (its own pages and its artifacts alike). Never on a preview or a private site. --}}
@if(!$preview && empty($f['private']) && \App\Http\Controllers\SiteAssistant::enabled())
    @include('project-site._assistant', ['f' => $f])
@endif
