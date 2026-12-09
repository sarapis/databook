<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * Managing a project site from the Workspace (docs/PROJECT-SITES-PLAN.md decisions
 * 37-40, step 3; laid out like WordPress since docs/MANAGE-SITE-REDESIGN-PLAN.md):
 * /my/projects/{project}/site opens on its Dashboard; the content tabs (TABS) are a
 * manager's, Members and Settings a Project admin's (SETTINGS_TABS), History everyone's.
 *
 * A pure client of the api's /project-sites/{project}/content endpoints, called as
 * the signed-in person (DatabookAPI::adminReq sends their token). The api decides who
 * is an editor (an admin, or a reviewer scoped `project:<slug>`), checks every rule
 * (api/modules/sitewrite.py) and rebuilds the site on each save; this shows the rows,
 * sends the forms and says what happened. A 403 from the api is a 403 here.
 */
class ProjectSiteAdmin extends Controller
{
    /**
     * The content tabs, as WordPress names them (docs/MANAGE-SITE-REDESIGN-PLAN.md §2): Pages
     * are everything WRITTEN (documents, decisions, About and Get involved, which were tabs
     * and Documents until then); Menu is the site's menu (the old Pages tab) and its topics.
     * The old addresses 301 (routes/web.php).
     */
    public const TABS = [
        'dashboard'    => 'Dashboard',
        'pages'        => 'Pages',
        'questions'    => 'Questions',
        'updates'      => 'Updates',     // only where the site posts them (Settings › Updates; _head)
        'menu'         => 'Menu',
    ];

    /** Whether a site's content says it posts updates / emails them (`project.updates`). */
    public static function updatesOn(array $c): array
    {
        return \App\Http\Controllers\ProjectSite::updatesOn(['manifest' => ['project' => $c['config']['project'] ?? []]]);
    }

    /** How many recent changes the Dashboard lists. */
    public const RECENT = 8;

    /** A revision saved by a job, not a person, named for what it was (design review 2026-12-03, m19: "import"
     *  read as a person). `import` is api/site_content_import.py, the one-time move of each site from git into
     *  the database; a script's own file name (e.g. civil_service_figures.py) is a Databook job. */
    public const SYSTEM_ACTORS = ['import' => 'Databook (moved from git)'];

    public static function actorLabel(string $by, array $names, bool $rawFallback = true): ?string
    {
        // A job first: People::actorNames echoes any actor that is not a person back as itself.
        if (isset(self::SYSTEM_ACTORS[$by]))
            return self::SYSTEM_ACTORS[$by];
        if (preg_match('/\.py$/', $by))
            return 'Databook (an automatic job)';
        if (isset($names[$by]))
            return $names[$by];
        return $rawFallback ? $by : null;
    }

    private static function api(string $project, string $path = ''): string
    {
        return '/project-sites/' . rawurlencode($project) . '/content' . $path;
    }

    /**
     * A document's slug as an api path segment: encoded, its `/` kept (the api's
     * `{slug:path}`), and never a `.`/`..` segment, which curl resolves, so `../` reached
     * another api path (review 2026-11-14 L30). A slug that cannot be one is a 404.
     */
    private static function docPath(string $doc): string
    {
        abort_if($doc === '' || preg_match('#(^|/)\.{0,2}(/|$)#', $doc), 404);
        return '/documents/' . str_replace('%2F', '/', rawurlencode($doc));
    }

    /** The site's rows as the api gives them to an editor; 403/404 otherwise. */
    private function content(string $project): array
    {
        [$code, $body] = DatabookAPI::adminReq(self::api($project), 'get', null, 15);
        abort_if(in_array($code, [401, 403], true), 403);
        abort_unless($code === 200 && is_array($body) && isset($body['documents']), $code === 404 ? 404 : 503);
        return $body;
    }

    /** The api's refusal, in words: a rule's message, the compiler's errors, or a conflict. */
    private static function reason(int $code, $body, string $fallback): string
    {
        $d = is_array($body) ? ($body['detail'] ?? null) : null;
        if (is_array($d) && isset($d['errors']) && is_array($d['errors']))
            return implode(' · ', array_map('strval', $d['errors']));
        if (is_string($d) && $d !== '')
            return $d;
        return $code === 0 ? 'The site could not be reached; nothing was saved.' : $fallback . " ({$code}).";
    }

    private function view(string $view, string $project, array $content, string $tab, array $extra = [])
    {
        $name = $content['config']['project']['name'] ?? $project;
        // "2 hours ago · Pat": who saved each item last, as a name (the api records `person:<id>`).
        $actors = [];
        foreach (['documents', 'questions', 'pages'] as $k)
            foreach ($content[$k] ?? [] as $row)
                if (!empty($row['updated_by']))
                    $actors[] = $row['updated_by'];
        // U2 (re-review 2026-11-23): the waiting edits in the words a manager knows, never `person:12`.
        $waitingEdits = array_values(array_filter($content['unpublished']['edits'] ?? [], 'is_array'));
        foreach ($waitingEdits as $e)
            if (!empty($e['by']))
                $actors[] = $e['by'];
        $content['names'] = $actors ? app(\App\Identity\People::class)->actorNames(array_values(array_unique($actors))) : [];
        if ($waitingEdits) {
            $waitingEdits = self::labelled($content, $project, $waitingEdits);
            foreach ($waitingEdits as &$e)
                $e['by_name'] = ($e['by'] ?? '') !== '' ? self::actorLabel((string) $e['by'], (array) ($content['names'] ?? []), false) : null;
            unset($e);
            $content['unpublished']['edits'] = $waitingEdits;
        }
        return view('workspace.site.' . $view, [
            'pagetitle' => \App\Custom\TabTitle::project(self::TABS[$tab] ?? ['settings' => 'Settings', 'history' => 'History'][$tab] ?? 'Site', $name),
            'project' => $project, 'name' => $name, 'tab' => $tab, 'c' => $content,
            'siteUrl' => route('project-site', ['project' => $project]),
        ] + $extra);
    }

    private function back(string $route, array $params, ?string $notice, ?string $error = null)
    {
        // `_fragment` lands on a part of the page (Settings' sections), never a query string.
        $fragment = $params['_fragment'] ?? null;
        unset($params['_fragment']);
        $r = redirect()->to(route($route, $params) . ($fragment ? '#' . $fragment : ''));
        return $error !== null ? $r->withInput()->with('siteError', $error) : $r->with('siteNotice', $notice);
    }

    /** Save through the api; on success go to $to with $notice, else back with the reason. */
    private function save(string $method, string $path, string $project, array $payload, array $to,
                          string $notice, array $onError)
    {
        [$code, $body] = DatabookAPI::adminReq(self::api($project, $path), $method, $payload, 60);
        abort_if(in_array($code, [401, 403], true), 403);
        if ($code !== 200)
            return $this->back($onError[0], $onError[1], null, self::reason($code, $body, 'Nothing was saved'));
        // Every save rebuilds the site; say whether this item is on it.
        $status = $body['item']['status'] ?? null;
        // D5: a site that reviews before publishing stored the build but did not make it live.
        $waiting = ($body['published']['published'] ?? true) === false;
        if (($body['published_because'] ?? null) === 'hides')
            // D5: a change that hides content went live at once, and with it whatever was waiting.
            return $this->back($to[0], $to[1], $notice . ' It hides content, so it went live at once, with every other change that was waiting.');
        $where = $status === 'draft' ? ' It is a draft: saved here, not on the site.'
               : ($status === 'retired' ? '' : ($waiting ? ' It goes live when a manager publishes the site (Dashboard).' : ' The site is updated.'));
        return $this->back($to[0], $to[1], $notice . $where);
    }

    // ── the tabs ────────────────────────────────────────────────────────────────

    /**
     * Manage site (docs/ONE-MENU-PLAN.md §3), /my/projects/{slug}/site: its Dashboard
     * (docs/MANAGE-SITE-REDESIGN-PLAN.md §2). Same gate as every tab: the api decides who is
     * an editor.
     */
    public function home(string $project)
    {
        return $this->tab($project, 'dashboard');
    }

    /** The site's last saves for the Dashboard and History, each with a name, never `person:<id>`. */
    private function revisions(string $project, array $query = []): array
    {
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/revisions' . ($query ? '?' . http_build_query($query) : '')), 'get', null, 15);
        abort_if(in_array($code, [401, 403], true), 403);
        $revs = $code === 200 ? ($body['revisions'] ?? []) : [];
        $names = app(\App\Identity\People::class)->actorNames(array_values(array_unique(array_filter(array_column($revs, 'by')))));
        foreach ($revs as &$r)
            $r['by_name'] = self::actorLabel((string) ($r['by'] ?? ''), $names);
        return $revs;
    }

    /**
     * What each revision changed, in words a reader knows: a page's or question's title, a
     * menu entry's name, "Site settings", and where to edit it now (null when it is gone).
     * The Dashboard and History both list revisions through this.
     */
    private static function labelled(array $c, string $project, array $revs): array
    {
        $docs = collect($c['documents'] ?? [])->keyBy('slug');
        $qs = collect($c['questions'] ?? [])->keyBy('slug');
        $menu = collect($c['pages'] ?? [])->keyBy('slug');
        foreach ($revs as &$r) {
            $key = (string) ($r['key'] ?? '');
            [$r['label'], $r['href']] = match ($r['kind'] ?? '') {
                'document' => $docs->has($key)
                    ? [$key === 'start' ? 'About' : ($key === 'get-involved' ? 'Get involved' : ($docs[$key]['title'] ?? $key)),
                       route('my.project.site.document', ['project' => $project, 'doc' => $key])]
                    : [$key, null],
                'question' => $qs->has($key)
                    ? ['Q' . $qs[$key]['number'] . ' ' . \Illuminate\Support\Str::limit(strip_tags((string) ($qs[$key]['body_md'] ?? '')), 60),
                       $qs[$key]['status'] !== 'retired' ? route('my.project.site.question', ['project' => $project, 'slug' => $key]) : null]
                    : [$key, null],
                'page' => [$menu[$key]['title'] ?? $key, route('my.project.site', ['project' => $project, 'tab' => 'menu'])],
                default => ['Site settings', null],
            };
        }
        return $revs;
    }

    /**
     * Settings (docs/MANAGE-SITE-REDESIGN-PLAN.md §2, §4): General, Questions, Data figures,
     * Advanced. A Project admin's (or a Databook admin's), like Members; the api refuses
     * anyone else's save, and this page is not offered to them.
     */
    public function settings(Request $request, string $project)
    {
        abort_unless(\App\Custom\WorkspaceProjects::projectAdmin($request->attributes->get('me'), $project), 403);
        $c = $this->content($project);
        $me = $request->attributes->get('me');
        $all = array_merge([], ...array_values(array_map('array_values', $c['addressee_people'] ?? [])));
        $waiting = [];
        foreach (array_keys($c['config']['addressees'] ?? []) as $k)
            $waiting[$k] = count(self::waitingOn($c, $k, $project));
        return $this->view('settings', $project, $c, 'settings', [
            'site' => WorkspaceHub::projectSite($project),
            'siteStatus' => \App\Http\Middleware\RequireWorkspaceRole::holds($me['roles'] ?? [], 'admin')
                ? WorkspaceHub::projectSiteStatus($project) : null,
            'inviteStatus' => app(\App\Identity\Invitations::class)->statusFor($all, $project),
            'waitingCount' => $waiting,
            'subCounts' => self::followerCounts($project),
            'exportAllowed' => app(\App\Identity\Subscriptions::class)->exportAllowed(\App\Identity\Subscriptions::projectList($project)),
        ]);
    }

    /** Settings › General: the name, tagline, Home and whether Tools starts open. */
    public function saveSettings(Request $request, string $project)
    {
        $to = ['my.project.site.settings', ['project' => $project]];
        $payload = [];
        foreach (['name', 'tagline', 'home', 'tools', 'publishing'] as $k)
            if ($request->has($k))
                $payload[$k] = trim($request->textInput($k));
        return $this->save('put', '/settings', $project, $payload, $to, 'Saved the settings.', $to);
    }

    public function tab(string $project, string $tab)
    {
        abort_unless(isset(self::TABS[$tab]), 404);
        $c = $this->content($project);
        $extra = [];
        if ($tab === 'dashboard') {
            // D5: on a site that reviews before publishing, the published posts never emailed, to
            // send with Publish (a Project admin's choice, as on save).
            $extra['unsentPosts'] = [];
            if (($c['publishing'] ?? 'on-save') === 'manual' && self::updatesOn($c)['email']) {
                $posts = app(\App\Custom\ProjectPosts::class);
                foreach (collect($c['documents'] ?? [])->where('kind', 'update')->where('status', 'published') as $d)
                    if (!$posts->sent($project, $d['slug']))
                        $extra['unsentPosts'][] = ['slug' => $d['slug'], 'title' => $d['title'] ?? $d['slug']];
            }
            // Is it live, and what needs doing: drafts, open questions, the last changes.
            $extra['site'] = WorkspaceHub::projectSite($project);
            $extra['recent'] = self::labelled($c, $project, $this->revisions($project, ['limit' => self::RECENT]));
        }
        if ($tab === 'updates') {
            // The posts, and for each whether it was emailed (once, ever: App\Custom\ProjectPosts).
            $posts = app(\App\Custom\ProjectPosts::class);
            $extra['sent'] = [];
            foreach (collect($c['documents'] ?? [])->where('kind', 'update') as $d)
                $extra['sent'][$d['slug']] = $posts->sent($project, $d['slug']);
            $extra['counts'] = self::followerCounts($project);
        }
        if ($tab === 'questions') {
            // Decision 46: each listed address's state (joined, invited, opened) and how many
            // open public questions wait on each addressee, for "Invite to answer".
            $all = array_merge([], ...array_values(array_map('array_values', $c['addressee_people'] ?? [])));
            $extra['inviteStatus'] = app(\App\Identity\Invitations::class)->statusFor($all, $project);
            $extra['waitingCount'] = [];
            foreach (array_keys($c['config']['addressees'] ?? []) as $k)
                $extra['waitingCount'][$k] = count(self::waitingOn($c, $k, $project));
            // Each question's answers, suggestions and waiting tasks, and the suggestions waiting on a
            // manager (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §2 J5, C4). Never fails the tab.
            [$st, $ov] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/questions/overview', 'get', null, 8);
            $extra['overview'] = $st === 200 && is_array($ov) ? $ov : null;
        }
        if ($tab === 'pages') {
            // D4: the site's preview links (never their keys; null when the list is unavailable).
            [$ps, $pb] = DatabookAPI::adminReq(self::api($project, '/previews'), 'get', null, 5);
            $extra['previews'] = $ps === 200 && is_array($pb['previews'] ?? null) ? $pb['previews'] : null;
        }
        if ($tab === 'menu' && config('ask.enabled')) {
            // D2: the manager's own saved artifacts, to add one as a page (null: the list is unavailable).
            $extra['myArtifacts'] = AskArtifacts::fetchAll();
        }
        return $this->view($tab, $project, $c, $tab, $extra);
    }

    /**
     * POST previews (design study 2026-11-21, D4): a preview link of the site's drafts, built as a
     * version that is not live. The link is shown ONCE (the api keeps only its hash).
     */
    public function createPreview(Request $request, string $project)
    {
        $to = ['my.project.site', ['project' => $project, 'tab' => 'pages', '_fragment' => 'previews']];
        $include = array_values(array_filter((array) $request->input('include', []), fn ($v) => is_string($v) && preg_match('#^[a-z0-9][a-z0-9\-/]{0,120}$#', $v)));
        // D5: "Preview the waiting changes" previews the rows as they are, with no draft added.
        $pending = $request->textInput('pending') === '1';
        if (!$include && !$pending)
            return $this->back($to[0], $to[1], null, 'Tick at least one draft to preview.');
        $statuses = [];
        foreach ((array) $request->input('status', []) as $slug => $st)
            if (in_array($slug, $include, true) && in_array($st, ['published', 'members', 'public'], true))
                $statuses[$slug] = $st;
        $audience = $request->textInput('audience') === 'members' ? 'members' : 'public';
        $days = (int) $request->textInput('days', '7');
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/previews'), 'post', [
            'include' => $include, 'statuses' => (object) $statuses, 'audience' => $audience,
            'days' => in_array($days, [1, 7, 30], true) ? $days : 7, 'label' => trim($request->textInput('label', '')) ?: null], 60);
        abort_if(in_array($code, [401, 403], true), 403);
        $token = $code === 200 && is_string($body['token'] ?? null) && preg_match('/^' . SharedArtifacts::TOKEN . '$/', $body['token']) ? $body['token'] : null;
        if (!$token)
            return $this->back($to[0], $to[1], null, self::reason($code, $body, 'No preview was made'));
        // U17: a draft shown as members-only is not in a link for the public: say so, never drop it silently.
        $left = $audience === 'public' ? count(array_filter($statuses, fn ($st) => $st === 'members')) : 0;
        return $this->back($to[0], $to[1], 'Preview link made. Copy it now: it is shown only once.'
                . ($left ? ' ' . $left . ' ' . ($left === 1 ? 'draft set to Members only is' : 'drafts set to Members only are')
                    . ' not in it, because the link is for the public.' : ''))
            ->with('sitePreviewLink', route('shared.preview', ['token' => $token]));
    }

    /**
     * POST publish (design study 2026-11-21, D5): a site that reviews before publishing goes live
     * with everything waiting. Then, for a Project admin, the published posts they ticked are
     * emailed, once each (App\Custom\ProjectPosts), now that readers can open them.
     */
    public function publish(Request $request, string $project)
    {
        $to = ['my.project.site.home', ['project' => $project]];
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/publish'), 'post', null, 120);
        abort_if(in_array($code, [401, 403], true), 403);
        if ($code !== 200)
            return $this->back($to[0], $to[1], null, self::reason($code, $body, 'Nothing was published'));
        $note = ($body['published']['unchanged'] ?? false) ? 'Nothing was waiting: the site is as published.' : 'Published: the site is updated.';
        $ticked = array_values(array_filter((array) $request->input('email_posts', []), 'is_string'));
        $me = $request->attributes->get('me');
        if ($ticked && \App\Custom\WorkspaceProjects::projectAdmin($me, $project)) {
            // One email a day (FOLLOWING-EXPANSION-PLAN §3b): queued for the next daily email, never at once.
            $queued = 0;
            $c = $this->content($project);
            $published = collect($c['documents'] ?? [])->where('kind', 'update')->where('status', 'published')->pluck('slug')->all();
            foreach (array_intersect($ticked, $published) as $slug) {
                try {
                    $queued = max($queued, app(\App\Custom\ProjectPosts::class)->queue($project, $slug, $me));
                } catch (\RuntimeException $e) {
                    return $this->back($to[0], $to[1], null, $note . ' Not emailed: ' . $e->getMessage());
                }
            }
            $note .= ' It goes to ' . $queued . ' ' . \Illuminate\Support\Str::plural('follower', $queued)
                . ' in the next daily email (' . \App\Custom\ProjectPosts::dailyAt() . ' New York time).';
        }
        return $this->back($to[0], $to[1], $note);
    }

    /** POST previews/{id}/revoke (D4). */
    public function revokePreview(string $project, string $id)
    {
        $to = ['my.project.site', ['project' => $project, 'tab' => 'pages', '_fragment' => 'previews']];
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/previews/' . (int) $id . '/revoke'), 'post', null, 10);
        abort_if(in_array($code, [401, 403], true), 403);
        return $code === 200 ? $this->back($to[0], $to[1], 'Preview link revoked. It no longer works.')
            : $this->back($to[0], $to[1], null, self::reason($code, $body, 'It was not revoked'));
    }

    /**
     * POST menu/artifact {artifact_id, slug, title} (design study 2026-11-21, D2): one of the
     * manager's own saved artifacts as a page of the site, a copy of its newest version. It
     * starts as a draft. The same address as an existing artifact page points that page at
     * the newer copy (D3's "Update page"). The api checks the manager, the owner and what the
     * artifact may be on this site.
     */
    public function addArtifactPage(Request $request, string $project)
    {
        $to = ['my.project.site', ['project' => $project, 'tab' => 'menu']];
        $aid = (string) $request->textInput('artifact_id');
        if (!preg_match('/^' . AskArtifacts::ID . '$/', $aid))
            return $this->back($to[0], $to[1], null, 'Choose one of your saved artifacts.');
        $slug = trim($request->textInput('slug'));
        return $this->save('post', '/artifacts', $project, array_filter([
            'artifact_id' => $aid, 'slug' => $slug, 'title' => trim($request->textInput('title')),
        ], fn ($v) => $v !== ''), $to, 'Saved the page /' . $slug . '.', $to);
    }

    // ── pages ───────────────────────────────────────────────────────────────────

    public function savePage(Request $request, string $project, string $slug)
    {
        $payload = array_filter([
            'status' => $request->input('status'),
            'title' => $request->input('title'),
            'position' => $request->has('position') ? (int) $request->input('position') : null,
            'if_updated_at' => $request->input('if_updated_at'),
        ], fn ($v) => $v !== null && $v !== '');
        return $this->save('patch', '/pages/' . rawurlencode($slug), $project, $payload,
                           ['my.project.site', ['project' => $project, 'tab' => 'menu']],
                           'Saved "' . ($request->input('title') ?: $slug) . '" in the menu.',
                           ['my.project.site', ['project' => $project, 'tab' => 'menu']]);
    }

    /**
     * Replace the project's measurements, the figures gate's source (decision 50): a figures
     * export in the collab sites' format, pasted or uploaded. Kept even when a document now
     * states an old number; the site is then not rebuilt until that document is corrected,
     * and this says which.
     */
    public function saveFigures(Request $request, string $project)
    {
        $to = ['my.project.site.settings', ['project' => $project, '_fragment' => 'figures']];
        $raw = $request->hasFile('file') && $request->file('file')->isValid()
            ? (string) file_get_contents($request->file('file')->getRealPath()) : $request->textInput('json');
        $data = json_decode($raw, true);
        if (!is_array($data))
            return $this->back($to[0], $to[1], null, 'That is not JSON: paste or upload a figures export.');
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/figures'), 'put', $data, 60);
        abort_if(in_array($code, [401, 403], true), 403);
        if ($code !== 200)
            return $this->back($to[0], $to[1], null, self::reason($code, $body, 'Nothing was saved'));
        $drift = $body['drift'] ?? [];
        return $drift
            ? $this->back($to[0], $to[1], null, 'Saved ' . (int) $body['figures'] . ' figures, but the site was NOT updated: '
                . 'these documents state other numbers. Correct them, and the next save publishes. · ' . implode(' · ', $drift))
            : $this->back($to[0], $to[1], 'Saved ' . (int) $body['figures'] . ' figures. The site is updated.');
    }

    /**
     * A standalone page (decision 49): upload a self-contained .html file as a new page, or
     * as the new file of an existing one. At most 2 MB; it is shown sandboxed.
     */
    public function uploadPage(Request $request, string $project)
    {
        $to = ['my.project.site', ['project' => $project, 'tab' => 'menu']];
        $file = $request->file('file');
        if (!$file || !$file->isValid())
            return $this->back($to[0], $to[1], null, 'Choose an .html file to upload.');
        if ($file->getSize() > 2 * 1024 * 1024)
            return $this->back($to[0], $to[1], null, 'A standalone page is at most 2 MB.');
        $slug = trim($request->textInput('slug'));
        return $this->save('post', '/files', $project, array_filter([
            'slug' => $slug, 'title' => trim($request->textInput('title')),
            'name' => $file->getClientOriginalName(), 'status' => $request->input('status') ?: null,
            'content_base64' => base64_encode((string) file_get_contents($file->getRealPath())),
        ], fn ($v) => $v !== null && $v !== ''), $to, 'Saved the page /' . $slug . '.', $to);
    }

    // ── documents ───────────────────────────────────────────────────────────────

    public function newDocument(string $project)
    {
        $c = $this->content($project);
        return $this->view('document-new', $project, $c, request('kind') === 'update' ? 'updates' : 'pages',
                           ['kind' => in_array(request('kind'), ['decision', 'update'], true) ? request('kind') : 'document']);
    }

    public function createDocument(Request $request, string $project)
    {
        $kind = in_array($request->input('kind'), ['decision', 'update'], true) ? $request->input('kind') : 'document';
        return $this->save('post', '/documents', $project, [
                'slug' => $request->textInput('slug'), 'title' => $request->textInput('title'),
                'kind' => $kind, 'status' => 'draft', 'body_md' => $request->textInput('body_md', ''),
            ], ['my.project.site', ['project' => $project, 'tab' => $kind === 'update' ? 'updates' : 'pages']],
            'Created the draft "' . $request->input('title') . '".',
            ['my.project.site.document.new', ['project' => $project]]);
    }

    public function editDocument(Request $request, string $project, ?string $doc = null)
    {
        $doc = $doc ?? $request->textQuery('doc');
        $c = $this->content($project);
        $d = collect($c['documents'])->firstWhere('slug', $doc);
        abort_unless($d, 404);
        $tab = ($d['kind'] ?? '') === 'update' ? 'updates' : 'pages';
        $extra = [];
        if ($tab === 'updates') {
            $extra['sent'] = app(\App\Custom\ProjectPosts::class)->sent($project, $doc);
            $extra['subscribers'] = self::followerCounts($project)['by_email'];
            $extra['mayEmail'] = self::updatesOn($c)['email'] && \App\Custom\WorkspaceProjects::projectAdmin($request->attributes->get('me'), $project);
        }
        $here = collect($c['questions'])->filter(fn ($q) => ($q['doc_slug'] ?? null) === $doc && $q['status'] !== 'retired')->values();
        return $this->view('document-edit', $project, $c, $tab, ['d' => $d, 'placed' => $here] + $extra);
    }

    /**
     * The menu's topics (`project.sections`; docs/MANAGE-SITE-REDESIGN-PLAN.md step 2): each a
     * title and the menu's pages (or the site's tools) it lists, in order. The form sends every
     * topic with a position; a topic with no title or no pages ticked is dropped, so removing
     * one is unticking it or emptying its title. The api checks each page is in the menu.
     */
    public function saveTopics(Request $request, string $project)
    {
        $topics = [];
        foreach ((array) $request->input('topics', []) as $t) {
            if (!is_array($t) || !empty($t['remove']))
                continue;
            $title = trim((string) ($t['title'] ?? ''));
            $pages = array_values(array_filter(array_map('strval', (array) ($t['pages'] ?? [])), 'strlen'));
            if ($title === '' || !$pages)
                continue;
            $slug = trim((string) ($t['slug'] ?? '')) ?: \Illuminate\Support\Str::slug($title);
            $topics[] = ['pos' => (float) ($t['position'] ?? count($topics)), 'slug' => $slug, 'title' => $title, 'pages' => $pages];
        }
        usort($topics, fn ($a, $b) => $a['pos'] <=> $b['pos']);
        $to = ['my.project.site', ['project' => $project, 'tab' => 'menu', '_fragment' => 'topics']];
        return $this->save('put', '/sections', $project,
                           ['sections' => array_map(fn ($t) => ['slug' => $t['slug'], 'title' => $t['title'], 'pages' => $t['pages']], $topics)],
                           $to, $topics ? 'Saved the menu\'s topics.' : 'The menu has no topics now: it lists its pages one by one.', $to);
    }

    public function saveDocument(Request $request, string $project)
    {
        $doc = $request->textInput('doc');
        $edit = ['my.project.site.document', ['project' => $project, 'doc' => $doc]];
        if ($request->input('action') === 'delete') {
            [$code, $body] = DatabookAPI::adminReq(self::api($project, self::docPath($doc)), 'delete', null, 60);
            abort_if(in_array($code, [401, 403], true), 403);
            return $code === 200
                ? $this->back('my.project.site', ['project' => $project, 'tab' => 'pages'], 'Deleted the draft.')
                : $this->back($edit[0], $edit[1], null, self::reason($code, $body, 'Not deleted'));
        }
        $payload = ['body_md' => str_replace("\r\n", "\n", $request->textInput('body_md', '')),
                    'if_updated_at' => $request->input('if_updated_at'),
                    'reason' => $request->input('reason') ?: 'edited'];
        if ($request->filled('title'))
            $payload['title'] = $request->textInput('title');
        $status = self::intendedStatus($request, ['published', 'members'], ['published', 'members', 'draft', 'archived']);
        if ($status !== null)
            $payload['status'] = $status;
        if ($request->input('intent') === 'test')
            return $this->testPost($request, $project, $doc, $edit);
        $saved = $this->save('patch', self::docPath($doc), $project, $payload, $edit,
                             'Saved "' . ($payload['title'] ?? $doc) . '".', $edit);
        // A post, published, with "Also email it" ticked: sent once (App\Custom\ProjectPosts),
        // only after the save made it live, and only by a Project admin.
        if ($request->input('email_post') === '1' && !session()->has('siteError'))
            return $this->emailPost($request, $project, $doc, $edit, $saved);
        return $saved;
    }

    /**
     * The status the publish box asked for (<x-site.publish-box>, docs/MANAGE-SITE-REDESIGN-PLAN.md
     * §3): "Save draft" is draft; "Publish" the chosen visibility (the first of $publishAs
     * when none is chosen); "Update" the status picked, if it is one of $statuses. Null leaves
     * the status as it is (an About page, or a form with no intent).
     */
    public static function intendedStatus(Request $request, array $publishAs, array $statuses): ?string
    {
        $intent = $request->textInput('intent');
        if ($intent === 'draft')
            return 'draft';
        if ($intent === 'publish')
            return in_array($request->input('visibility'), $publishAs, true) ? $request->input('visibility') : $publishAs[0];
        $s = $request->textInput('status');
        return in_array($s, $statuses, true) ? $s : null;
    }

    /**
     * Who follows the project (docs/TASKS-PLAN.md §4, Phase 4): counted from the follow store, where
     * a post now goes. `subscribed` is everyone following, `by_email` those a post is emailed to;
     * `last_30_days` stays the sign-up rows' (the store keeps no such window). The sign-up rows
     * answer when the api cannot, so the page never shows a blank.
     */
    private static function followerCounts(string $project): array
    {
        $rows = app(\App\Identity\Subscriptions::class)->counts(\App\Identity\Subscriptions::projectList($project));
        $f = \App\Custom\ProjectPosts::followers($project);
        if ($f === null)
            return $rows + ['by_email' => (int) ($rows['subscribed'] ?? 0)];
        return ['subscribed' => $f['following'], 'by_email' => $f['by_email'], 'waiting' => $f['waiting'],
                'stopped' => $f['stopped'], 'last_30_days' => (int) ($rows['last_30_days'] ?? 0)];
    }

    /** Send a just-published post to its followers, once (the next daily email); says how it went. */
    private function emailPost(Request $request, string $project, string $doc, array $edit, $saved)
    {
        $me = $request->attributes->get('me');
        abort_unless(\App\Custom\WorkspaceProjects::projectAdmin($me, $project), 403);
        $c = $this->content($project);
        if (!self::updatesOn($c)['email'])
            return $this->back($edit[0], $edit[1], null, 'Saved, but not emailed: emailing posts is off (Settings › Updates).');
        // D5: on a site that reviews before publishing, a post is not live after a save, so it is
        // emailed when the site is published (Dashboard › Publish), never before readers can open it.
        if (($c['publishing'] ?? 'on-save') === 'manual')
            return $this->back($edit[0], $edit[1], 'Saved. This site reviews before publishing: email the post when you publish the site (Dashboard).');
        // One email a day (FOLLOWING-EXPANSION-PLAN §3b; owner, 2026-12-01): a post goes into the next
        // daily email, never at once.
        try {
            $n = app(\App\Custom\ProjectPosts::class)->queue($project, $doc, $me);
        } catch (\RuntimeException $e) {
            return $this->back($edit[0], $edit[1], null, 'Saved, but not emailed: ' . $e->getMessage());
        }
        return $this->back($edit[0], $edit[1], 'Published. It goes to ' . $n . ' ' . \Illuminate\Support\Str::plural('follower', $n)
            . ' in the next daily email (' . \App\Custom\ProjectPosts::dailyAt() . ' New York time).');
    }

    /** "Send me a test": the post as the editor has it now (unsaved), to the editor alone. */
    private function testPost(Request $request, string $project, string $doc, array $edit)
    {
        $me = $request->attributes->get('me');
        abort_unless($me && !empty($me['email']), 403);
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/preview'), 'post', [
            'slug' => $doc, 'body_md' => str_replace("\r\n", "\n", $request->textInput('body_md', '')),
            'title' => $request->textInput('title', '')], 60);
        abort_if(in_array($code, [401, 403], true), 403);
        if ($code !== 200 || empty($body['ok']))
            return $this->back($edit[0], $edit[1], null, 'No test sent: ' . self::reason($code, $body, 'the post could not be built'));
        $c = $this->content($project);
        try {
            \Illuminate\Support\Facades\Mail::to((string) $me['email'])->send(new \App\Mail\ProjectPostMail(
                $c['config']['project']['name'] ?? $project, $request->textInput('title', $doc), (string) $body['html'],
                route('project-site.document', ['project' => $project, 'doc' => $doc]), null, true));
        } catch (\Throwable $e) {
            report($e);
            return $this->back($edit[0], $edit[1], null, 'The test could not be sent. Try again shortly.');
        }
        return redirect()->route($edit[0], $edit[1])->withInput()->with('siteNotice', 'Sent a test to ' . $me['email'] . '. Nothing was saved.');
    }

    /** Settings › Updates: the three switches (`project.updates`). */
    public function saveUpdates(Request $request, string $project)
    {
        $to = ['my.project.site.settings', ['project' => $project, '_fragment' => 'updates']];
        $u = [];
        foreach (['subscribe', 'posts', 'email'] as $k)
            if ($request->input($k) === '1')
                $u[$k] = 'on';
        return $this->save('put', '/settings', $project, ['updates' => (object) $u], $to, 'Saved the Updates settings.', $to);
    }

    /** A Databook admin's switch: may this project's admins download its subscribers (D5)? */
    public function setExport(Request $request, string $project)
    {
        $me = $request->attributes->get('me');
        abort_unless(\App\Http\Middleware\RequireWorkspaceRole::holds($me['roles'] ?? [], 'admin'), 403);
        $on = $request->input('export') === '1';
        app(\App\Identity\Subscriptions::class)->setExportAllowed(\App\Identity\Subscriptions::projectList($project), $on);
        return $this->back('my.project.site.settings', ['project' => $project, '_fragment' => 'updates'],
                           $on ? 'Its Project admins can now download the subscribers.' : 'Downloading the subscribers is off.');
    }

    /** The subscribers as CSV, only once a Databook admin allowed it; every download is logged. */
    public function exportSubscribers(Request $request, string $project)
    {
        $me = $request->attributes->get('me');
        abort_unless(\App\Custom\WorkspaceProjects::projectAdmin($me, $project), 403);
        $subs = app(\App\Identity\Subscriptions::class);
        $list = \App\Identity\Subscriptions::projectList($project);
        abort_unless($subs->exportAllowed($list), 403);
        \Illuminate\Support\Facades\Log::info('[subscriptions] export of ' . $list . ' by person ' . ($me['id'] ?? '?'));
        // D5, owner 2026-12-03: the export is the project's FOLLOWERS who get email (subscriptions became follows,
        // #1574), read from the api, which checks the person is this project's Project admin. Never a partial file.
        [$status, $body] = DatabookAPI::adminReq('/restricted/follows/project-export?project=' . rawurlencode($project), 'get', null, 30);
        abort_unless($status === 200 && is_array($body) && is_array($body['emails'] ?? null), $status === 403 ? 403 : 503);
        $csv = "email\n" . implode("\n", array_map(fn ($e) => self::csvCell((string) $e), $body['emails'])) . "\n";
        return response($csv, 200, ['Content-Type' => 'text/csv', 'Cache-Control' => 'private, no-store',
                                    'Content-Disposition' => 'attachment; filename="' . $project . '-subscribers.csv"']);
    }

    /**
     * One quoted CSV cell a spreadsheet reads as TEXT: a value starting with = + - @ or a tab or
     * carriage return (a valid address can, e.g. "=1+2@example.org") gets a leading apostrophe,
     * so it is never run as a formula when a Project admin opens the file (review 2026-11-20 L8).
     */
    public static function csvCell(string $v): string
    {
        if ($v !== '' && str_contains("=+-@\t\r", $v[0]))
            $v = "'" . $v;
        return '"' . str_replace('"', '""', $v) . '"';
    }

    /** JSON for the editor's Preview button: the document as it would render, unsaved. */
    public function preview(Request $request, string $project)
    {
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/preview'), 'post', [
            'slug' => $request->textInput('doc'),
            'body_md' => str_replace("\r\n", "\n", $request->textInput('body_md', '')),
            'title' => $request->textInput('title', ''),
        ], 60);
        abort_if(in_array($code, [401, 403], true), 403);
        return response()->json($code === 200 && is_array($body) ? $body
            : ['ok' => false, 'errors' => [self::reason($code, $body, 'No preview')]])
            ->header('Cache-Control', 'private, no-store');
    }

    // ── questions ───────────────────────────────────────────────────────────────

    public function newQuestion(string $project)
    {
        $c = $this->content($project);
        return $this->view('question-edit', $project, $c, 'questions', ['q' => null]);
    }

    public function editQuestion(string $project, string $slug)
    {
        $c = $this->content($project);
        $q = collect($c['questions'])->firstWhere('slug', $slug);
        abort_unless($q && $q['status'] !== 'retired', 404);
        return $this->view('question-edit', $project, $c, 'questions', ['q' => $q]);
    }

    private static function questionFields(Request $request): array
    {
        $f = [];
        foreach (['body_md', 'why_md', 'audience', 'group', 'asked', 'see'] as $k)
            if ($request->has($k))
                $f[$k] = str_replace("\r\n", "\n", trim($request->textInput($k)));
        $f['see'] = ($f['see'] ?? '') !== '' ? $f['see'] : null;
        // The publish box: a question is published as Open.
        $status = self::intendedStatus($request, ['open'], ['draft', 'open', 'resolved', 'hidden']);
        if ($status !== null)
            $f['status'] = $status;
        // Who it waits on (decision 45): checkboxes, so "none ticked" must still clear it.
        if ($request->has('to_sent'))
            $f['to'] = array_values(array_filter(array_map('strval', (array) $request->input('to', [])), 'strlen'));
        return $f;
    }

    public function createQuestion(Request $request, string $project)
    {
        $f = self::questionFields($request) + ['slug' => $request->textInput('slug')];
        if ($request->filled('doc_slug')) {
            $f['doc_slug'] = $request->textInput('doc_slug');
            $f['section'] = $request->textInput('section');
        }
        return $this->save('post', '/questions', $project, $f,
                           ['my.project.site', ['project' => $project, 'tab' => 'questions']],
                           'Added the question "' . $f['slug'] . '".',
                           ['my.project.site.question.new', ['project' => $project]]);
    }

    public function saveQuestion(Request $request, string $project, string $slug)
    {
        $edit = ['my.project.site.question', ['project' => $project, 'slug' => $slug]];
        if ($request->input('action') === 'retire')
            return $this->save('post', '/questions/' . rawurlencode($slug) . '/retire', $project, [],
                               ['my.project.site', ['project' => $project, 'tab' => 'questions']],
                               'Retired the question; its number stays taken.', $edit);
        $f = self::questionFields($request);
        $f['if_updated_at'] = $request->input('if_updated_at');
        // Placement changes only when the editor changed it: the form carries the place it opened with.
        $doc = $request->textInput('doc_slug', '');
        $sec = $request->textInput('section', '');
        if ($doc !== $request->textInput('was_doc', '') || $sec !== $request->textInput('was_section', ''))
            $f['place'] = $doc === '' ? ['doc_slug' => null] : ['doc_slug' => $doc, 'section' => $sec];
        return $this->save('patch', '/questions/' . rawurlencode($slug), $project, $f, $edit,
                           'Saved the question.', $edit);
    }

    // ── addressees (decision 45) ────────────────────────────────────────────────

    /**
     * Who questions can wait on: each addressee's key, name, what it means and the email
     * addresses of the people it is. The names label the questions on the site; the
     * addresses never leave the Workspace. A blank key row is ignored (the form's spare row).
     */
    /**
     * Make the site public or private (phase 5): its Project admins, either way (owner,
     * 2026-11-02, J1), which the api enforces. Saved like every edit, so the api's private rules refuse
     * the change with their reason (a public question, a framed Databook page, a project
     * missing from the Workspace registry).
     */
    public function setRead(Request $request, string $project)
    {
        $read = $request->input('read') === 'private' ? 'private' : 'public';
        $to = ['my.project.site.settings', ['project' => $project]];
        $said = $read === 'private'
            ? 'The site is private: only the project\'s members can read it.'
            : 'The site is public: anyone can read it.';
        return $this->save('put', '/read', $project, ['read' => $read], $to, $said, $to);
    }

    /** Tasks on or off (docs/SITE-TASKS-PLAN.md; off by default): its Project admins (J2). */
    public function setTasks(Request $request, string $project)
    {
        $on = $request->input('tasks') === 'on';
        $to = ['my.project.site.settings', ['project' => $project]];
        $said = $on ? 'Tasks are on: signed-in readers see them, members comment, managers keep them up to date.'
                    : 'Tasks are off: the site shows none (they are kept, and come back when you turn them on).';
        return $this->save('put', '/tasks', $project, ['tasks' => $on ? 'on' : 'off'], $to, $said, $to);
    }

    public function saveAddressees(Request $request, string $project)
    {
        $rows = [];
        foreach ((array) $request->input('addressees', []) as $a) {
            if (!is_array($a) || trim((string) ($a['key'] ?? '')) === '' || !empty($a['remove']))
                continue;
            $rows[] = ['key' => trim((string) $a['key']), 'name' => trim((string) ($a['name'] ?? '')),
                       'describes' => trim((string) ($a['describes'] ?? '')),
                       'people' => (string) ($a['people'] ?? '')];
        }
        $to = ['my.project.site.settings', ['project' => $project, '_fragment' => 'questions']];
        return $this->save('put', '/addressees', $project, ['addressees' => $rows], $to,
                           'Saved who questions can wait on.', $to);
    }

    /**
     * Invite to answer (decision 46, owner 2026-10-16: option A). Each of an addressee's
     * people with no account gets an invitation naming the project and the questions
     * waiting on that addressee (App\Identity\Invitations::inviteToAnswer); each with an
     * account gets a sign-in link to them. The people and the questions are read from the
     * api as THIS editor, so a non-editor gets its 403.
     */
    public function inviteAddressee(Request $request, string $project, string $key)
    {
        $c = $this->content($project);
        $to = ['my.project.site', ['project' => $project, 'tab' => 'questions']];
        $addressee = $c['config']['addressees'][$key] ?? null;
        $emails = $c['addressee_people'][$key] ?? [];
        if (!is_array($addressee) || !$emails)
            return $this->back($to[0], $to[1], null, 'No one is listed for that addressee yet.');
        $waiting = self::waitingOn($c, $key, $project);
        // An invitation can reach anyone listed, account or not, so it carries PUBLIC questions
        // only; members-only ones reach members by their reminders (phase 5).
        if (!$waiting && (($c['config']['project']['read'] ?? 'public') !== 'public'))
            return $this->back($to[0], $to[1], null, 'This site is private, so its questions are for members only and are never put in an invitation. Make ' . ($addressee['name'] ?? $key) . '\'s people members of the project (an admin grants it), and their weekly reminders will list the questions waiting on them.');
        if (!$waiting)
            return $this->back($to[0], $to[1], null, 'No open public question is waiting on ' . ($addressee['name'] ?? $key) . ': nothing to invite them to.');
        if ($request->filled('email')) {
            $one = mb_strtolower($request->textInput('email'));
            abort_unless(in_array($one, $emails, true), 404);
            $emails = [$one];
        }
        // Decision 48: an address that stopped this project's emails gets no invitation either.
        // If the api cannot say, send nothing rather than risk mailing someone who said stop.
        [$st, $stoppedBody] = DatabookAPI::adminReq('/project-sites/_reminders/stopped/' . rawurlencode($project), 'get', null, 10);
        if ($st !== 200 || !is_array($stoppedBody['stopped'] ?? null))
            return $this->back($to[0], $to[1], null, 'Databook could not check who has stopped these emails, so nothing was sent. Try again shortly.');
        $stopped = array_values(array_intersect($emails, $stoppedBody['stopped']));
        $emails = array_values(array_diff($emails, $stoppedBody['stopped']));
        $emails = array_slice($emails, 0, \App\Identity\Invitations::MAX_PER_SEND);
        $r = app(\App\Identity\Invitations::class)->inviteToAnswer($emails, [
            'project' => $project, 'site' => $c['config']['project']['name'] ?? $project,
            'addressee' => $addressee['name'] ?? $key, 'waiting' => count($waiting), 'questions' => $waiting,
        ], $request->attributes->get('me') ?? []);
        $say = array_filter([
            count($r['sent']) ? count($r['sent']) . ' invited' : null,
            count($r['notified']) ? count($r['notified']) . ' with an account sent a sign-in link' : null,
            count($r['already_invited']) ? count($r['already_invited']) . ' already invited' : null,
            count($r['notified_recently']) ? count($r['notified_recently']) . ' already told today' : null,
            count($r['failed']) ? count($r['failed']) . ' could not be sent' : null,
            count($stopped) ? count($stopped) . ' stopped these emails, so not sent' : null,
        ]);
        return $this->back($to[0], $to[1], ($addressee['name'] ?? $key) . ': ' . (implode(', ', $say) ?: 'nothing sent') . '.');
    }

    /** Approve a suggestion to a City address (C4), or revoke one waiting or held: the api checks the manager. */
    public function decideRecommendation(string $project, string $id, string $action)
    {
        [$code, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/recommendations/' . (int) $id . '/' . $action, 'post', null, 10);
        $to = ['project' => $project, 'tab' => 'questions', '_fragment' => 'suggestions'];
        if ($code !== 200)
            return $this->back('my.project.site', $to, null, is_string($body['detail'] ?? null) ? $body['detail'] : 'It was not saved. Please try again.');
        return $this->back('my.project.site', $to, $action === 'approve' ? 'Approved: it goes out within a few minutes.' : 'Revoked: it will not be sent.');
    }

    /**
     * Approve a held reply (posted under its sender's own person, found or made here, E1) or decline it
     * (QUESTIONS-ANSWER-FLOW-PLAN §10.4); the sender then gets the posted receipt, or one line, only
     * when the api says they may be written to.
     */
    public function decideReply(string $project, string $id, string $action)
    {
        $to = ['project' => $project, 'tab' => 'questions', '_fragment' => 'replies'];
        $payload = [];
        if ($action === 'approve') {
            $ov = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/questions/overview', 'get', null, 8)[1];
            $row = collect(is_array($ov['replies'] ?? null) ? $ov['replies'] : [])->firstWhere('id', (int) $id);
            // ⚠ An unverified sender other than the address we wrote to is never posted (owner, 2026-11-20,
            // review L4): refused BEFORE a person is made for the address it only claims. The api refuses too.
            if ($row && empty($row['approvable']))
                return $this->back('my.project.site', $to, null, 'This reply can only be declined: it was not sent by the person we wrote to, and its sender could not be verified.');
            $person = $row ?app(\App\Identity\People::class)->forReplyAddress((string) $row['from']) : null;
            if (!$person)
                return $this->back('my.project.site', $to, null, 'That reply is not waiting, or its sender cannot be credited.');
            $payload = ['person_id' => (int) $person->id];
        }
        [$code, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/replies/' . (int) $id . '/' . $action, 'post', $payload, 20);
        if ($code !== 200)
            return $this->back('my.project.site', $to, null, is_string($body['detail'] ?? null) ? $body['detail'] : 'It was not saved. Please try again.');
        if (!empty($body['to']))
            app(\App\Custom\InboundReplies::class)->receipt((string) $body['to'], $action === 'approve' ? 'posted' : 'declined',
                ['project' => $project, 'number' => $body['number'] ?? 0, 'site' => $body['site'] ?? '', 'answer' => $row['answer'] ?? null],
                $action === 'approve' ? ['takedown' => route('reply.takedown', ['token' => $body['takedown_token']])] : []);
        return $this->back('my.project.site', $to, $action === 'approve' ? 'Posted, and its sender told.' : 'Declined.');
    }

    /** The open public questions waiting on one addressee, for its invitation: [{number, text, url}]. */
    public static function waitingOn(array $c, string $key, string $project): array
    {
        $out = [];
        foreach (collect($c['questions'] ?? [])->sortBy('number') as $q) {
            $names = preg_split('/[\s,]+/', (string) ($q['to'] ?? ''), -1, PREG_SPLIT_NO_EMPTY);
            if (($q['status'] ?? '') !== 'open' || ($q['audience'] ?? '') !== 'public' || !in_array($key, $names, true))
                continue;
            $text = trim(preg_replace('/\s+/', ' ', strip_tags(preg_replace('/[*_`#>\[\]]|\((https?:)?\/[^)]*\)/', '', (string) ($q['body_md'] ?? '')))));
            $out[] = ['number' => (int) $q['number'], 'text' => \Illuminate\Support\Str::limit($text, 200),
                      'url' => route('project-site.questions', ['project' => $project]) . '#q' . (int) $q['number']];
        }
        return $out;
    }

    // ── history ─────────────────────────────────────────────────────────────────

    /** How many changes a page of History lists. */
    public const HISTORY_PAGE = 50;

    /**
     * History (docs/MANAGE-SITE-REDESIGN-PLAN.md §2, WordPress's Revisions): every save on the
     * site, newest first, with who and when, filtered by what changed and paged back with
     * `before`; or one item's (kind and key), from its editor's History link.
     */
    public function history(Request $request, string $project)
    {
        $c = $this->content($project);
        $kind = in_array($request->query('kind'), ['document', 'question', 'page', 'content'], true) ? $request->query('kind') : null;
        $key = $kind && $kind !== 'content' && is_string($request->query('key')) ? $request->query('key') : null;
        $before = ctype_digit($request->textQuery('before')) ? (int) $request->query('before') : null;
        $revs = self::labelled($c, $project, $this->revisions($project, array_filter(['kind' => $kind, 'key' => $key, 'limit' => self::HISTORY_PAGE + 1, 'before' => $before])));
        $more = count($revs) > self::HISTORY_PAGE;
        return $this->view('history', $project, $c, 'history', [
            'revisions' => array_slice($revs, 0, self::HISTORY_PAGE), 'kind' => $kind, 'key' => $key, 'before' => $before,
            'older' => $more ? $revs[self::HISTORY_PAGE - 1]['id'] : null,
        ]);
    }

    public function restore(Request $request, string $project, string $id)
    {
        $back = ['my.project.site.history', ['project' => $project, 'kind' => $request->input('kind'), 'key' => $request->input('key')]];
        return $this->save('post', '/revisions/' . (int) $id . '/restore', $project, [], $back,
                           'Restored the content of revision ' . (int) $id . ' (its status was left as it is).', $back);
    }
}
