<?php

namespace App\Http\Controllers;

use App\Custom\Curl2;
use App\Custom\DatabookAPI;
use App\Custom\Feed;
use Illuminate\Http\Request;

/**
 * Project sites at /sites/{project} (docs/PROJECT-SITES-PLAN.md; not /p/, which is capital projects). The api stores the
 * compiled versions and owns every rule about them (api/modules/projectsites.py):
 * what a viewer may see, which documents are sample content, where links point.
 * This renders the live version in Databook's design and decides nothing.
 *
 * ⚠ Public pages. Nothing here is cached: a failed call must not be remembered
 * (the reqOCE + Cache::remember trap), and a publish or an answer must show on the
 * next load. Answering and commenting (phase 2) is `comment`, a pure client of the
 * api's POST /project-sites/{project}/comments, which checks the target, the
 * person, a suspension and the daily limit itself.
 */
class ProjectSite extends Controller
{
    /** The live version as this viewer may see it; a 404 page when the api says there is none. */
    protected function site(string $project, bool $asViewer = true): array
    {
        // As THIS viewer (members and editors see more; decisions 38-39), except for the
        // machine-readable copies (manifest.json, llms.txt), which are always the public view.
        $uri = '/project-sites/' . rawurlencode($project);
        $site = $asViewer ? DatabookAPI::siteReq($uri, 5) : DatabookAPI::reqOCE($uri, 5);
        self::unavailableIfFailed($site);
        if (!is_array($site) || !isset($site['manifest']['docs'])) {
            // Viewing a PRIVATE site as the public (D1): the public gets a 404, so say so and
            // offer the way back, or a manager is stuck behind their own choice.
            if (DatabookAPI::siteViewAs($project) === 'public')
                abort(response()->view('project-site.view-as-private', ['project' => $project,
                    'pagetitle' => 'Viewing as the public'], 404)->header('Cache-Control', 'private, no-store'));
            abort(404);
        }
        return self::shapeSite($site, $project);
    }

    /**
     * POST /sites/{project}/artifact-copy/{sha} (D3): a manager who did not make this artifact
     * page copies it into their own Artifacts, to edit there and then update the page with.
     */
    public function copyArtifact(Request $request, string $project, string $sha)
    {
        abort_unless($request->attributes->get('me'), 403);
        [$s, $b] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/artifacts/' . $sha . '/copy', 'post', null, 15);
        abort_if(in_array($s, [401, 403], true), 403);
        abort_if($s === 404, 404);
        $id = $s === 200 && is_string($b['artifact']['id'] ?? null) && preg_match('/^' . AskArtifacts::ID . '$/', $b['artifact']['id'])
            ? $b['artifact']['id'] : null;
        if ($id) {
            // U10: remember which page this copy is for, so that page's row in Manage site > Menu
            // offers "Replace with your copy" (a copy has a new id, so nothing else ties them).
            $slug = (string) $request->textInput('slug', '');
            if (preg_match('/^[a-z0-9][a-z0-9\-]{0,62}$/', $slug))
                $request->session()->put('site_copies.' . $project . '.' . $slug, $id);
            return redirect()->route('ask.artifact', ['artifact' => $id])
                ->with('askStatus', 'Copied into your Artifacts. Change it here, then in Manage site > Menu that page\'s row offers "Replace with your copy".');
        }
        $why = is_array($b['detail'] ?? null) ? ($b['detail']['errors'][0] ?? null) : ($b['detail'] ?? null);
        return back()->with('psError', is_string($why) ? $why : 'It could not be copied just now. Try again shortly.');
    }

    /**
     * POST /sites/{project}/view-as {as: manager|member|public} (D1): what a manager sees this
     * site's pages as, until they change it. Kept in the session; the api only narrows.
     */
    public function viewAs(Request $request, string $project)
    {
        abort_unless($request->attributes->get('me'), 403);
        $as = $request->textInput('as');
        if (in_array($as, ['member', 'public'], true))
            $request->session()->put('site_view_as.' . $project, $as);
        else
            $request->session()->forget('site_view_as.' . $project);
        $back = (string) $request->textInput('back', '');
        $path = \App\Custom\ProjectSites::url($project);
        return redirect()->to(str_starts_with($back, $path) && !str_contains($back, '//') ? $back : $path);
    }

    /**
     * ⚠ A FAILED call (reqOCE's `false`: unreachable, timed out, not JSON) is the 503 page,
     * never "not found": during an api restart every /sites page read 404, and a crawler
     * drops a 404 (review 2026-11-14 M4). Only an ANSWER without a version is a 404. Never
     * cached: Unavailable sends `no-store`.
     */
    private static function unavailableIfFailed($answer): void
    {
        if ($answer === false)
            \App\Custom\Unavailable::abort();
    }

    public static function shapeSite(array $site, string $project): array
    {
        $site['slug'] = $project;
        $site['name'] = $site['manifest']['project']['name'] ?? $project;
        $site['tagline'] = $site['manifest']['project']['tagline'] ?? '';
        $site['docsBySlug'] = [];
        foreach ($site['manifest']['docs'] as $d) {
            $site['docsBySlug'][$d['slug']] = $d;
        }
        $site['preview'] = $site['preview'] ?? null;
        // ⚠ A PRIVATE site (phase 5): its members' only, and the api has already refused
        // everyone else. Fail closed, as the api does: anything but "public" is private.
        $site['private'] = ($site['manifest']['project']['read'] ?? 'public') !== 'public';
        return $site;
    }

    /**
     * The site frame for one request (project-site/_frame): the project's name, its
     * ARTIFACTS across the top (manifest `project.artifacts`, each a Databook route,
     * plus `project.home`, the route that serves the site's Home; decisions 20-25),
     * and which one this request is on. Null when the project lists no artifacts:
     * a page in its artifact space then renders as it always did.
     *
     * An artifact naming a route this app does not have is skipped, never a 500:
     * the manifest is content, published on its own clock.
     */
    /**
     * The site's TOOLS (the rail, project-site/_frame): its own pages, one list, in
     * order. key => [label, icon, route, the document it opens or null]. About is the
     * project's README ("start") with where things stand; it replaced Help (the README)
     * and Info (the summary page), which said the same things twice (owner, 2026-10-12).
     * Decisions are a type of Activity since 2026-10-13 (owner), not a tool of their own.
     * Tasks (docs/SITE-TASKS-PLAN.md) shows only where the site turned them on and to a
     * signed-in reader (toolsFor): signed out there are no tasks.
     */
    public const TOOLS = [
        'about'        => ['About', 'info-circle', 'project-site.about', null],
        // News (docs/PROJECT-NEWS-PLAN.md): only where the project names what it follows (`project.feed`).
        'news'         => ['News', 'newspaper', 'project-site.news', null],
        'activity'     => ['Activity', 'activity', 'project-site.activity', null],
        'questions'    => ['Questions', 'question-circle', 'project-site.questions', null],
        'tasks'        => ['Tasks', 'check2-square', 'project-site.tasks', null],
        'get-involved' => ['Get involved', 'people', 'project-site.get-involved', null],
        // The project's posts (docs/PROJECT-UPDATES-PLAN.md §7): only where it posts them.
        'updates'      => ['Updates', 'megaphone', 'project-site.updates', null],
    ];

    /** Whether a site turned its Tasks on (`project.tasks`, Manage site; off by default). */
    public static function tasksOn(array $site): bool
    {
        return in_array(strtolower((string) ($site['manifest']['project']['tasks'] ?? '')), ['on', 'true', '1', 'yes'], true);
    }

    /**
     * A site's Updates switches (`project.updates`, Settings › Updates; all off by default,
     * docs/PROJECT-UPDATES-PLAN.md §7): [subscribe, posts, email] => bool.
     */
    public static function updatesOn(array $site): array
    {
        $u = $site['manifest']['project']['updates'] ?? [];
        $on = fn ($k) => is_array($u) && in_array(strtolower((string) ($u[$k] ?? '')), ['on', 'true', '1', 'yes'], true);
        return ['subscribe' => $on('subscribe'), 'posts' => $on('posts'), 'email' => $on('email')];
    }

    /** The tools this reader sees: every one, but Tasks only on a site that has them, signed in, Updates only where it
     *  posts, and News only where the project names what it follows. */
    public static function toolsFor(bool $tasksEnabled, bool $signedIn, bool $posts = false, bool $news = false): array
    {
        return array_filter(self::TOOLS, fn ($k) => ($k !== 'tasks' || ($tasksEnabled && $signedIn)) && ($k !== 'updates' || $posts)
                            && ($k !== 'news' || $news), ARRAY_FILTER_USE_KEY);
    }

    /** Whether a site has a news feed: its config names at least one subject (`project.feed.subjects`). */
    public static function newsOn(array $site): bool
    {
        $feed = $site['manifest']['project']['feed'] ?? null;
        foreach (['subjects', 'sources'] as $k)
            if (is_array($feed[$k] ?? null) && $feed[$k] !== [])
                return true;
        return false;
    }

    /** How many news items Home's band shows. */
    public const NEWS_ON_HOME = 5;

    /**
     * A site's news (docs/PROJECT-NEWS-PLAN.md) as this viewer may see it: the api's items (modules/projectfeed, the
     * /my Feed's item shape) drawn by the Feed's own rules (App\Custom\Feed::tidy), and, to a signed-in reader of a
     * site with tasks, each task Done in the tasks they may read (SiteTasks::activityRows: the one read rule), title
     * only, never its closing note (the digest's rule). Null when the api could not answer: the page says so, never an
     * empty feed (a failure is not "no news").
     */
    public static function newsFor(array $site, string $project, int $page = 1): ?array
    {
        $body = self::newsBody($project, max(1, $page));
        if ($body === null)
            return null;
        $items = $body['items'];
        if ($page === 1 && self::tasksOn($site) && DatabookAPI::userToken()) {
            foreach (SiteTasks::activityRows($project) as $t) {
                if (!str_contains((string) ($t['title'] ?? ''), ' Done: '))
                    continue;
                $items[] = ['id' => 't' . md5((string) $t['href']), 'follow_id' => null, 'kind' => 'project',
                            'label' => $site['name'] ?? $project, 'event' => 'project_task_done',
                            'sentence' => 'Task done: ' . \Illuminate\Support\Str::after((string) $t['title'], ' Done: '),
                            'personal' => null, 'record_url' => $t['href'], 'source_url' => null,
                            'occurred_on' => $t['date'], 'created_at' => $t['date'] . 'T12:00:00+00:00', 'point' => null,
                            'before' => false, 'provenance' => 'project'];
            }
            usort($items, fn ($a, $b) => strcmp((string) $b['created_at'], (string) $a['created_at']));
        }
        return ['items' => Feed::tidy($items), 'total' => (int) ($body['total'] ?? count($items)), 'page' => (int) ($body['page'] ?? 1),
                'pages' => (int) ($body['pages'] ?? 1), 'days' => (int) ($body['days'] ?? 90),
                'subjects' => is_array($body['subjects'] ?? null) ? $body['subjects'] : [],
                'sources' => is_array($body['sources'] ?? null) ? $body['sources'] : [],
                'problems' => is_array($body['problems'] ?? null) ? $body['problems'] : []];
    }

    /** How long an anonymous reader's copy of a project's news is kept (review of #1646: every Home view read it). */
    public const NEWS_TTL = 300;

    /**
     * The api's news body, or null when it could not answer. An ANONYMOUS read is cached NEWS_TTL seconds, the
     * answer only when it is valid (an items list): a failure is never stored, so it is never served as news
     * (the `_rememberValid` rule). A signed-in reader's read is never cached: a private site answers members only.
     */
    private static function newsBody(string $project, int $page): ?array
    {
        $fetch = function () use ($project, $page) {
            $b = DatabookAPI::siteReq('/project-sites/' . rawurlencode($project) . '/news?page=' . $page, 5);
            return is_array($b) && is_array($b['items'] ?? null) ? $b : null;
        };
        if (DatabookAPI::userToken())
            return $fetch();
        $key = 'project_news_v1:' . $project . ':' . $page;
        $hit = \Illuminate\Support\Facades\Cache::get($key);
        if (is_array($hit))
            return $hit;
        $body = $fetch();
        if ($body !== null)
            \Illuminate\Support\Facades\Cache::put($key, $body, self::NEWS_TTL);
        return $body;
    }

    /** GET /sites/{project}/news: the feed page, PAGE items a page (the api's). */
    public function news(Request $request, string $project)
    {
        $site = $this->site($project);
        abort_unless(self::newsOn($site), 404);
        $page = max(1, min(20, (int) $request->textQuery('page', '1')));
        return $this->page('news', $site, 'news', ['news' => self::newsFor($site, $project, $page)], 'News');
    }

    /**
     * The section a Databook page should open at when a site's menu links it (a route has
     * one page; the menu wants one part of it): /titles is the titles index, and its
     * explorer is what Civil Service Reform's "Titles explorer" means.
     */
    public const ANCHORS = ['titles' => 'explorer'];

    /**
     * The ways in a site's own Get involved page names: the `##` headings of its content
     * (Digital Services: "Answer a question", "Review a contract before it renews"; Civil
     * Service Reform: "Answer a question", "Correct the analysis"). The Home card says
     * those, never one site's wording for every site. At most three.
     */
    public static function involvedWays(?string $html): array
    {
        if (!$html || !preg_match_all('#<h2[^>]*>(.*?)</h2>#si', $html, $m))
            return [];
        $ways = array_values(array_filter(array_map(
            fn ($h) => trim(html_entity_decode(strip_tags($h), ENT_QUOTES | ENT_HTML5)), $m[1])));
        return array_slice($ways, 0, 3);
    }

    /** One tool's URL in this project. */
    public static function toolUrl(string $project, array $tool): string
    {
        return route($tool[2], array_filter(['project' => $project, 'doc' => $tool[3]]));
    }

    /**
     * The site frame for one request (project-site/_frame; decisions 20-25 and the
     * owner's 2026-10-11 layout): across the top, HOME then the project's ARTIFACTS
     * (manifest `project.artifacts`, each a Databook route; `project.home` names the
     * route that serves Home, else the site's own Home page); the TOOLS drawer, open
     * or closed by default per `project.tools`. Null when `$requireArtifacts` and the
     * project lists none: a page in its artifact space then renders as it always did.
     *
     * An artifact naming a route this app does not have is skipped, never a 500:
     * the manifest is content, published on its own clock.
     */
    public static function frame(array $site, string $project, ?Request $request = null, bool $requireArtifacts = true): ?array
    {
        $proj = $site['manifest']['project'] ?? [];
        $listed = is_array($proj['artifacts'] ?? null) ? $proj['artifacts'] : [];
        $artifacts = [];
        foreach ($listed as $a) {
            // Decision 49: a standalone page (a file, by hash), and D2 an artifact page (a saved
            // chat artifact's copy, by hash): both served at /sites/{p}/{slug}.
            if (is_array($a) && (is_array($a['file'] ?? null) || is_array($a['artifact'] ?? null)) && is_string($a['slug'] ?? null)) {
                $artifacts[] = ['slug' => $a['slug'], 'title' => (string) ($a['title'] ?? $a['slug']),
                                'href' => is_string($site['preview']['token'] ?? null)
                                    ? route('shared.preview.doc', ['token' => $site['preview']['token'], 'doc' => $a['slug']])
                                    : route('project-site.document', ['project' => $project, 'doc' => $a['slug']]),
                                'status' => (string) ($a['status'] ?? 'public')];
                continue;
            }
            if (!is_array($a) || !is_string($a['route'] ?? null) || !\Illuminate\Support\Facades\Route::has($a['route']))
                continue;
            // One of the site's own documents in the menu (its slug IS the document's;
            // projectsites.DOCUMENT_ROUTE): Civil Service Reform's Time to hire. Skipped,
            // never a 500, when the live version has no such document. ⚠ From the manifest's
            // docs, never the fragments: SiteArtifact hands the frame a copy without them.
            if ($a['route'] === 'project-site.document') {
                $doc = (string) ($a['slug'] ?? '');
                $known = collect($site['manifest']['docs'] ?? [])->first(fn ($d) => ($d['slug'] ?? null) === $doc && empty($d['partial']));
                if ($doc === '' || !$known)
                    continue;
                $artifacts[] = ['slug' => $doc, 'title' => (string) ($a['title'] ?? $doc),
                                'href' => route('project-site.document', ['project' => $project, 'doc' => $doc]),
                                'status' => (string) ($a['status'] ?? 'public')];
                continue;
            }
            // `status` (decision 38): members-only and draft pages reach this list only for
            // a viewer the api lets see them; an archived page stays openable but leaves
            // the menu (the view shows it only while you are on it).
            $artifacts[] = ['slug' => (string) ($a['slug'] ?? ''), 'title' => (string) ($a['title'] ?? $a['slug'] ?? ''),
                            'href' => route($a['route']), 'status' => (string) ($a['status'] ?? 'public'),
                            'anchor' => self::ANCHORS[$a['route']] ?? null];
        }
        if (!$artifacts && $requireArtifacts)
            return null;
        $home = is_string($proj['home'] ?? null) && \Illuminate\Support\Facades\Route::has($proj['home'])
            ? route($proj['home']) : route('project-site', ['project' => $project]);
        // Home is always first: the top menu is everything the project made, starting there.
        array_unshift($artifacts, ['slug' => 'home', 'title' => 'Home', 'href' => $home, 'status' => 'public']);
        // A page outside /sites/<project>/ is one of Databook's own (the City's data stays on
        // Databook: Civil Service Reform's decision of 2026-10-13). The frame gathers those
        // under one "Use the data" menu, marked as leaving the site, instead of tabs that look
        // like the site's own and then drop the reader on an unframed page.
        $own = route('project-site', ['project' => $project]);
        foreach ($artifacts as &$a)
            $a['external'] = $a['slug'] !== 'home' && $a['href'] !== $own && !str_starts_with($a['href'], $own . '/');
        unset($a);
        // SECTIONS (`project.sections`, Civil Service Reform since 2026-10-27): the menu as a few
        // topics, each a list of the site's pages (by slug) and, optionally, its tools
        // (ProjectSite::TOOLS keys: a reserved address cannot be a page). A topic with a page
        // of the site's own opens there and shows its items as a row under the menu; a topic
        // of Databook pages only is a menu of its own. A project with no sections (Digital
        // Services) keeps the flat menu exactly as before. A slug the site doesn't list is
        // skipped, never a 500: the config is content, published on its own clock.
        $sections = [];
        $bySlug = [];
        foreach ($artifacts as $a)
            $bySlug[$a['slug']] = $a;
        foreach (is_array($proj['sections'] ?? null) ? $proj['sections'] : [] as $sec) {
            if (!is_array($sec) || !is_string($sec['title'] ?? null) || trim($sec['title']) === '')
                continue;
            $items = [];
            foreach (is_array($sec['pages'] ?? null) ? $sec['pages'] : [] as $p) {
                if (!is_string($p) || $p === 'home')
                    continue;
                if (isset($bySlug[$p]))
                    $items[] = $bySlug[$p];
                elseif (isset(self::TOOLS[$p]) && ($p !== 'tasks' || self::tasksOn($site)) && ($p !== 'updates' || self::updatesOn($site)['posts'])
                        && ($p !== 'news' || self::newsOn($site)))
                    $items[] = ['slug' => $p, 'title' => self::TOOLS[$p][0], 'href' => self::toolUrl($project, self::TOOLS[$p]),
                                'status' => 'public', 'external' => false, 'tool' => true];
            }
            if ($items)
                $sections[] = ['slug' => (string) ($sec['slug'] ?? \Illuminate\Support\Str::slug($sec['title'])),
                               'title' => trim($sec['title']), 'items' => $items];
        }
        // The item this request is in: the longest href whose path prefixes the
        // request's (a product family page is in Products); Home only on exactly its path.
        $active = null;
        $exact = false;     // the request IS the artifact's own page, not a page below it
        $activePath = null;
        if ($request) {
            $path = '/' . ltrim($request->path(), '/');
            $best = -1;
            foreach ($artifacts as $a) {
                $ap = rtrim(parse_url($a['href'], PHP_URL_PATH) ?: '/', '/') ?: '/';
                $hit = $a['slug'] === 'home' ? $path === $ap : ($path === $ap || str_starts_with($path, $ap . '/'));
                if ($hit && strlen($ap) > $best) { $best = strlen($ap); $active = $a['slug']; $exact = $path === $ap; $activePath = $ap; }
            }
        }
        // Decision 22: on an artifact's own page, the public questions that cite it (a
        // `see` reference whose URL is this page) and the comments on it.
        $citing = [];
        if ($exact && $activePath) {
            foreach ($site['manifest']['questions'] ?? [] as $q) {
                if (!empty($q['hidden']) || ($q['audience'] ?? '') !== 'public')
                    continue;
                foreach ($q['see'] ?? [] as $ref) {
                    $rp = rtrim((string) parse_url((string) ($ref['url'] ?? ''), PHP_URL_PATH), '/') ?: '/';
                    if (($ref['url'] ?? '') !== '' && $rp === $activePath) { $citing[] = $q; break; }
                }
            }
        }
        $shaped = self::shapeSite($site, $project);
        return ['slug' => $project, 'name' => $shaped['name'], 'tagline' => $shaped['tagline'],
                // SiteArtifact's copy carries the ways, read before it drops the fragments.
                'involvedWays' => $site['involvedWays'] ?? self::involvedWays($site['fragments']['get-involved'] ?? null),
                'artifacts' => $artifacts, 'sections' => $sections, 'active' => $active, 'isHome' => $active === 'home',
                'homeIsArtifact' => is_string($proj['home'] ?? null),
                'tools' => ($proj['tools'] ?? 'open') === 'closed' ? 'closed' : 'open',
                'tasksEnabled' => self::tasksOn($site),
                'updates' => self::updatesOn($site),
                'latestPost' => self::updatesOn($site)['posts'] ? (self::posts($site)[0] ?? null) : null,
                'newsOn' => self::newsOn($site),
                // Home's news band (project-site/_home-news): read only on Home, never on every page of the frame.
                'news' => $active === 'home' && self::newsOn($site) ? self::newsFor($site, $project) : null,
                'documents' => self::documents($shaped), 'decisions' => self::decisions($shaped),
                'noindex' => $site['noindex'] ?? true, 'version' => $site['version'] ?? null,
                'sample' => $site['sample'] ?? [], 'preview' => $site['preview'] ?? null,
                'private' => !empty($site['private']),
                'counts' => $site['manifest']['counts'] ?? [],
                'exact' => $exact, 'citing' => $citing,
                'pageStatus' => $active ? (collect($artifacts)->firstWhere('slug', $active)['status'] ?? 'public') : 'public',
                'canEdit' => (bool) ($site['viewer']['manager'] ?? false),
                // D1: a manager's "View as" bar (the api reports what the viewer really is).
                'viewAs' => !empty($site['viewer']['real_manager'])
                    ? ['as' => $site['viewer']['as'] ?? null, 'project' => $project] : null,
                // Open public questions addressed to this viewer and not yet answered by
                // them (decision 45; the api decides, by the person's email).
                'waiting' => count($site['waiting']['questions'] ?? []),
                'artifactComments' => $exact && $active ? ($site['comments']['artifacts'][$active] ?? []) : []];
    }

    /**
     * E1 (design study 2026-11-21): each `{{artifact:<slug>}}` paragraph in a document's HTML
     * becomes that artifact page's content, drawn by the shared page's parts from its body
     * ($fetch: sha256 -> SharedPage::fromApi or null). The api has already removed the ones this
     * viewer may not see; one that cannot be drawn now is left out, never shown as raw braces.
     */
    /** `{{artifact:<slug>}}` as the compiler leaves it in a fragment (the api's ARTIFACT_INLINE). */
    public const ARTIFACT_INLINE = '#<p>\{\{artifact:([a-z0-9][a-z0-9\-]*)\}\}</p>\n?#';

    /**
     * THE one step that turns a site fragment into what a reader is shown (review 2026-11-22
     * Q1, S13): every surface that draws a document, About, Get involved, an admin's version
     * preview or a token preview goes through it, so no placeholder reaches a reader as raw
     * braces. $fetch(sha) returns the artifact as this reader may see it (SharedPage::fromApi)
     * or null; by default the live site's artifact as THIS viewer (siteReq).
     */
    public static function fragment(?string $html, array $site, ?callable $fetch = null): string
    {
        if (!is_string($html) || $html === '')
            return (string) $html;
        $project = (string) ($site['slug'] ?? '');
        return self::inlineArtifacts($html, $site, $fetch ?? function (string $sha) use ($project) {
            $b = DatabookAPI::siteReq('/project-sites/' . rawurlencode($project) . '/artifacts/' . $sha, 10);
            return is_array($b) ? \App\Custom\SharedPage::fromApi($b['page'] ?? null) : null;
        });
    }

    /**
     * A fragment for an email or a lead (S13): an inline artifact becomes a plain link to its
     * page, which the reader opens with their own access. Only the slug and the page's title
     * leave; never the artifact itself.
     */
    public static function fragmentAsLinks(?string $html, array $site): string
    {
        if (!is_string($html))
            return '';
        $pages = collect($site['manifest']['project']['artifacts'] ?? [])
            ->filter(fn ($a) => is_array($a) && is_array($a['artifact'] ?? null))->keyBy('slug');
        return preg_replace_callback(self::ARTIFACT_INLINE, function ($m) use ($pages, $site) {
            $page = $pages->get($m[1]);
            if (!$page)
                return '';
            return '<p><a href="' . e(url(\App\Custom\ProjectSites::url((string) ($site['slug'] ?? ''), $m[1]))) . '">'
                . e((string) ($page['title'] ?? $m[1])) . '</a> (a table or document on the project site)</p>' . "\n";
        }, $html);
    }

    public static function inlineArtifacts(string $html, array $site, callable $fetch): string
    {
        $pages = collect($site['manifest']['project']['artifacts'] ?? [])
            ->filter(fn ($a) => is_array($a) && is_array($a['artifact'] ?? null))->keyBy('slug');
        return preg_replace_callback(self::ARTIFACT_INLINE, function ($m) use ($pages, $fetch, $site) {
            $page = $pages->get($m[1]);
            $sha = (string) ($page['artifact']['sha256'] ?? '');
            $shown = $page && preg_match('/^[0-9a-f]{64}$/', $sha) ? $fetch($sha) : null;
            if (!$shown)
                return '';
            return view('project-site._artifact-inline', ['shown' => $shown, 'pageItem' => $page, 'site' => $site])->render();
        }, $html);
    }

    /** A document's URL: inside the preview when this is one, else on the live site. */
    public static function docUrl(array $site, string $doc): string
    {
        // D4: a preview link's pages stay inside /preview/{token}.
        if (is_string($site['preview']['token'] ?? null))
            return route('shared.preview.doc', ['token' => $site['preview']['token'], 'doc' => $doc]);
        return $site['preview']
            ? route('project-site.preview-document', ['project' => $site['slug'], 'version' => $site['preview']['id'], 'doc' => $doc])
            : route('project-site.document', ['project' => $site['slug'], 'doc' => $doc]);
    }

    /**
     * GET /preview/{token}[/{doc}] for a SITE (design study 2026-11-21, D4; SharedArtifacts::preview
     * hands over a key that is not an artifact's): a manager's preview of the site's drafts, drawn
     * as its audience sees it (the api decides: members, or any private site, need a signed-in
     * member). Links stay inside the preview. A key's page: never stored, indexed or referred on.
     */
    public function tokenPreview(Request $request, string $token, ?string $doc = null)
    {
        [$code, $body] = DatabookAPI::keyReq('/project-sites/_preview', ['token' => $token], 10);
        if ($code === 401)
            return \App\Http\Controllers\SharedArtifacts::signinNeeded($request, true);
        if ($code === 404)
            return \App\Custom\SharedPage::respond(view('shared.gone', ['pagetitle' => 'Not found']), 404);
        abort_unless($code === 200 && is_array($body) && isset($body['manifest']['docs'], $body['preview']['project']), 503);
        $project = (string) $body['preview']['project'];
        $site = self::shapeSite(array_merge(self::withoutUploads($body), ['preview' => array_merge($body['preview'], ['token' => $token])]), $project);
        $r = $this->storedVersionPage($site, $doc, function (string $sha) use ($token) {
            [$c2, $b2] = DatabookAPI::keyReq('/project-sites/_preview/artifact', ['token' => $token, 'sha' => $sha], 10);
            return $c2 === 200 && is_array($b2) ? \App\Custom\SharedPage::fromApi($b2['page'] ?? null) : null;
        });
        // no-transform: Cloudflare would inject its scripts into a key's page (as on /artifact/, #1423).
        return $r->header('Cache-Control', 'private, no-store, no-transform')->header('X-Robots-Tag', 'noindex, nofollow')
                 ->header('Referrer-Policy', 'no-referrer');
    }

    /**
     * A stored version that may not be live, for this site's managers (the api checks they manage
     * it; U11). Its home or one document.
     */
    public function preview(string $project, string $version, ?string $doc = null)
    {
        // U11: a manager's private preview follows their View as (DatabookAPI::siteViewAs), which
        // only narrows it.
        $as = DatabookAPI::siteViewAs($project);
        [$code, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/versions/' . (int) $version
            . ($as ? '?as=' . $as : ''), 'get', null, 10);
        abort_if($code === 403 || $code === 401, 403);
        abort_unless($code === 200 && is_array($body) && isset($body['manifest']['docs']), 404);
        $site = self::shapeSite(self::withoutUploads($body) + ['preview' => $body['version']], $project);
        // Re-review 2026-11-23 C1: THIS version's artifacts, read through the same manager gate (a new
        // or changed artifact is exactly what the review step is for; the live read never has it).
        return $this->storedVersionPage($site, $doc, function (string $sha) use ($project, $version, $as) {
            [$c2, $b2] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/versions/' . (int) $version
                . '/artifacts/' . $sha . ($as ? '?as=' . $as : ''), 'get', null, 10);
            return $c2 === 200 && is_array($b2) ? \App\Custom\SharedPage::fromApi($b2['page'] ?? null) : null;
        });
    }

    /** U20: an uploaded page has no preview read, so neither preview lists one (a link that always 404s). */
    private static function withoutUploads(array $body): array
    {
        if (is_array($body['manifest']['project']['artifacts'] ?? null))
            $body['manifest']['project']['artifacts'] = array_values(array_filter($body['manifest']['project']['artifacts'],
                fn ($a) => !(is_array($a) && is_array($a['file'] ?? null))));
        return $body;
    }

    /**
     * A stored, not-live version's home, document or artifact page (re-review 2026-11-23 Q2: the
     * key preview and the managers' private preview were two paths, and the newer had no artifact
     * read). $fetch(sha) reads one of the version's artifact bodies the way its preview may.
     */
    private function storedVersionPage(array $site, ?string $doc, callable $fetch)
    {
        if ($doc === null)
            return $this->page('home', $site, 'home', ['documents' => self::documents($site), 'decisions' => self::decisions($site)], 'Preview');
        if ($d = $site['docsBySlug'][$doc] ?? null) {
            abort_unless(empty($d['partial']) && isset($site['fragments'][$doc]), 404);
            return $this->page('document', $site, 'doc', ['doc' => $d, 'html' => self::fragment($site['fragments'][$doc], $site, $fetch),
                                                           'comments' => []], 'Preview · ' . ($d['title'] ?? $doc));
        }
        $page = collect($site['manifest']['project']['artifacts'] ?? [])
            ->first(fn ($a) => is_array($a) && ($a['slug'] ?? null) === $doc && is_array($a['artifact'] ?? null));
        abort_unless($page && preg_match('/^[0-9a-f]{64}$/', (string) ($page['artifact']['sha256'] ?? '')), 404);
        $shown = $fetch($page['artifact']['sha256']);
        abort_unless($shown, 404);
        return $this->page('artifact', $site, $doc, ['pageItem' => $page, 'shown' => $shown, 'mineId' => null], 'Preview · ' . ($page['title'] ?? $doc));
    }

    protected function page(string $view, array $site, string $active, array $extra = [], ?string $title = null)
    {
        $pagetitle = ($title ? $title . ' · ' : '') . $site['name'];
        // The same frame the project's artifacts render in (project-site/_frame).
        $frame = self::frame($site, $site['slug'], request(), false);
        if ($frame)
            $frame['here'] = $title;   // the breadcrumb's last step: this page's own name
        $response = response()->view('project-site.' . $view,
            ['site' => $site, 'active' => $active, 'pagetitle' => $pagetitle, 'frame' => $frame] + $extra);
        // Rendered for one signed-in viewer, who may be a member: never stored by a cache
        // anyone else could be served from (decision 39). A private site's every page is
        // members' text, so it is never stored and never indexed, whoever asked.
        if (!empty($site['private'])) {
            return $response->header('Cache-Control', 'private, no-store')->header('X-Robots-Tag', 'noindex, nofollow');
        }
        return DatabookAPI::userToken() ? $response->header('Cache-Control', 'private, no-store') : $response;
    }

    /** Documents that are neither the orientation page nor a decision nor a partial. */
    /** The site's documents as its Home lists and counts them; the Projects page counts by it too. */
    public static function documents(array $site): array
    {
        // An archived document still opens (with a banner) but leaves the lists (decision 38).
        return array_values(array_filter($site['manifest']['docs'], fn ($d) =>
            $d['slug'] !== 'start' && ($d['type'] ?? 'doc') === 'doc' && empty($d['partial'])
            && ($d['status'] ?? '') !== 'archived'));
    }

    /** The project's posts (`type: update`), newest first; an archived one leaves the list. */
    public static function posts(array $site): array
    {
        $out = array_values(array_filter($site['manifest']['docs'], fn ($d) => ($d['type'] ?? '') === 'update'
            && ($d['status'] ?? '') !== 'archived'));
        usort($out, fn ($a, $b) => strcmp($b['date'] ?? '', $a['date'] ?? ''));
        return $out;
    }

    /**
     * Updates (docs/PROJECT-UPDATES-PLAN.md §7): the project's posts, newest first, each with
     * its lead paragraph, and "Keep me updated". A 404 where the project posts none.
     */
    public function updatesPage(string $project)
    {
        $site = $this->site($project);
        abort_unless(self::updatesOn($site)['posts'], 404);
        $posts = array_map(fn ($d) => $d + ['lead' => self::lead($site['fragments'][$d['slug']] ?? null)], self::posts($site));
        return $this->page('updates', $site, 'updates', ['posts' => $posts,
            'subscribed' => app(\App\Identity\Subscriptions::class)->isSubscribed(request()->attributes->get('me'), $project)], 'Updates');
    }

    /** A post's first paragraph, as text: what the list and the Home band show of it. */
    public static function lead(?string $html): ?string
    {
        // An inline artifact is never a post's lead (S13): its placeholder is not words.
        if (!is_string($html) || !preg_match('#<p[^>]*>(.*?)</p>#s', preg_replace(self::ARTIFACT_INLINE, '', $html), $m))
            return null;
        $text = trim(html_entity_decode(strip_tags($m[1])));
        return $text === '' ? null : \Illuminate\Support\Str::limit($text, 280);
    }

    private static function decisions(array $site): array
    {
        $out = array_values(array_filter($site['manifest']['docs'], fn ($d) => ($d['type'] ?? '') === 'decision'
            && ($d['status'] ?? '') !== 'archived'));
        usort($out, fn ($a, $b) => strcmp($b['date'] ?? '', $a['date'] ?? ''));
        return $out;
    }

    /**
     * The right-hand rail on every document page and About (owner, 2026-10-14): the
     * site's documents, a link to its decisions, and where things stand, counted from
     * the version this viewer is served (the api already removed what they may not see).
     */
    private static function rail(array $site): array
    {
        return ['documents' => self::documents($site), 'decisions' => count(self::decisions($site)),
                'counts' => $site['manifest']['counts'] ?? []];
    }

    public function home(string $project)
    {
        $site = $this->site($project);
        return $this->page('home', $site, 'home', ['documents' => self::documents($site),
                                                    'decisions' => self::decisions($site),
                                                    'found' => self::foundSection($site['fragments']['start'] ?? null),
                                                    'taskNotices' => SiteTasks::notices($site, $project)]);
    }

    /**
     * Home as the project's config plans it (`project.home_plan`; not `project.home`, which names
     * the route that serves Home, as Digital Services' does; Civil Service Reform, owner
     * 2026-10-27), or null: then Home is as before. Three parts, each from content, none typed:
     *   - FIGURES: each names a key; its value is the text a document MARKS for that key
     *     (`<i data-figure>`, manifest.figures), which the figures gate checked against the
     *     project's measurement when it was published. A key no document states is left out.
     *   - AUDIENCES ("Start here"): who, and the pages (menu slugs or tools) that serve them.
     *   - PREVIEW: a document's lead paragraph and its sections, from its compiled fragment.
     * A page the site doesn't list is skipped, never a 500: the config is content.
     */
    public static function homePlan(array $site, ?array $frame): ?array
    {
        $cfg = $site['manifest']['project']['home_plan'] ?? null;
        if (!is_array($cfg) || !$frame)
            return null;
        $slug = $frame['slug'];
        $arts = [];
        foreach ($frame['artifacts'] ?? [] as $a)
            if ($a['slug'] !== 'home' && ($a['status'] ?? 'public') !== 'archived')
                $arts[$a['slug']] = $a;
        $resolve = function ($p) use ($arts, $slug) {
            if (!is_string($p))
                return null;
            if (isset($arts[$p])) {
                $a = $arts[$p];
                $href = $a['href'];
                if (!empty($a['external']))
                    $href .= (str_contains($href, '?') ? '&' : '?') . 'from=' . urlencode($slug);
                return ['title' => $a['title'], 'external' => !empty($a['external']),
                        'href' => $href . (!empty($a['anchor']) ? '#' . $a['anchor'] : '')];
            }
            if (isset(self::TOOLS[$p]))
                return ['title' => self::TOOLS[$p][0], 'href' => self::toolUrl($slug, self::TOOLS[$p]), 'external' => false];
            return null;
        };
        $marked = [];
        foreach ($site['manifest']['figures'] ?? [] as $f)
            if (is_array($f) && is_string($f['key'] ?? null) && isset($f['text']) && !isset($marked[$f['key']]))
                $marked[$f['key']] = $f;
        $figures = [];
        foreach (is_array($cfg['figures'] ?? null) ? $cfg['figures'] : [] as $c) {
            $m = is_array($c) ? ($marked[$c['key'] ?? ''] ?? null) : null;
            if (!$m)
                continue;
            $figures[] = ['value' => (string) $m['text'], 'suffix' => (string) ($c['suffix'] ?? ''),
                          'label' => (string) ($c['label'] ?? ''), 'link' => $resolve($c['page'] ?? null)];
        }
        $audiences = [];
        foreach (is_array($cfg['audiences'] ?? null) ? $cfg['audiences'] : [] as $c) {
            $links = is_array($c) ? array_values(array_filter(array_map($resolve, (array) ($c['pages'] ?? [])))) : [];
            if ($links && is_string($c['who'] ?? null))
                $audiences[] = ['who' => $c['who'], 'links' => $links];
        }
        $preview = null;
        $p = $cfg['preview'] ?? null;
        if (is_string($p) && !empty($site['fragments'][$p]) && ($link = $resolve($p))) {
            $html = preg_replace(self::ARTIFACT_INLINE, '', (string) $site['fragments'][$p]);
            preg_match('#<p\b[^>]*>.*?</p>#s', $html, $lead);
            preg_match_all('#<h2\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</h2>#s', $html, $hs, PREG_SET_ORDER);
            $preview = ['title' => $link['title'], 'href' => $link['href'], 'lead' => $lead[0] ?? null,
                        'sections' => array_map(fn ($h) => ['title' => trim(html_entity_decode(strip_tags($h[2]))),
                                                            'href' => $link['href'] . '#' . $h[1]], $hs)];
        }
        return ['figures' => $figures, 'audiences' => $audiences, 'preview' => $preview,
                'open' => (int) ($site['manifest']['counts']['open'] ?? 0)];
    }

    /**
     * About's "What it has found so far" (`## … {#found}`), for Home to lead with: a reader
     * landing on a site should see what it found before how it works (Civil Service
     * Reform, owner 2026-10-23). ONE source, the About page's own section, so the two
     * never say different things. Null when About has none: Home is then as before.
     * The fragment is the compiler's own HTML, rendered as About renders it.
     */
    public static function foundSection(?string $aboutHtml): ?string
    {
        if (!$aboutHtml || !preg_match('#<h2\b[^>]*\bid="found"[^>]*>.*?</h2>(.*?)(?=<h2\b|\z)#s', $aboutHtml, $m))
            return null;
        // An artifact placed under the heading is About's to draw, never raw braces on Home (re-review
        // 2026-11-23 S3): Home's band is words only.
        $body = trim(preg_replace(self::ARTIFACT_INLINE, '', $m[1]));
        return $body === '' ? null : $body;
    }

    public function document(string $project, string $doc)
    {
        $site = $this->site($project);
        $d = $site['docsBySlug'][$doc] ?? null;
        if (!$d) {
            // A standalone page (decision 49): the project's own HTML, inside the site frame.
            $page = collect($site['manifest']['project']['artifacts'] ?? [])
                ->first(fn ($a) => is_array($a) && ($a['slug'] ?? null) === $doc && is_array($a['file'] ?? null));
            if ($page)
                return $this->page('standalone', $site, $doc, ['pageItem' => $page], $page['title'] ?? $doc);
            // D2: a saved chat artifact's copy, drawn by the shared page's own parts from its body,
            // which the api serves only when a page this viewer may see names it.
            $page = collect($site['manifest']['project']['artifacts'] ?? [])
                ->first(fn ($a) => is_array($a) && ($a['slug'] ?? null) === $doc && is_array($a['artifact'] ?? null));
            if ($page && preg_match('/^[0-9a-f]{64}$/', (string) ($page['artifact']['sha256'] ?? ''))) {
                $body = DatabookAPI::siteReq('/project-sites/' . rawurlencode($project) . '/artifacts/' . $page['artifact']['sha256'], 10);
                self::unavailableIfFailed($body);
                $shown = is_array($body) ? \App\Custom\SharedPage::fromApi($body['page'] ?? null) : null;
                abort_unless($shown, 404);
                return $this->page('artifact', $site, $doc, ['pageItem' => $page, 'shown' => $shown,
                    // D3: its maker edits it in Ask Databook; any other manager makes a copy to edit.
                    'mineId' => ($body['mine'] ?? false) === true && is_string($body['artifact_id'] ?? null) ? $body['artifact_id'] : null],
                    $page['title'] ?? $doc);
            }
        }
        if (!$d || !empty($d['partial']) || !isset($site['fragments'][$doc])) {
            // A document the project retired or renamed: `project.moved` maps its old
            // slug to the page that replaced it (a document, or a site page such as about).
            $to = $site['manifest']['project']['moved'][$doc] ?? null;
            if (is_string($to) && preg_match('#^[a-z0-9][a-z0-9\-/]*$#', $to))
                return redirect(\App\Custom\ProjectSites::url($project, $to), 301);
            abort(404);
        }
        if ($doc === 'start')       // the README is About now
            return redirect()->route('project-site.about', ['project' => $project], 301);
        $active = ($d['type'] ?? '') === 'decision' ? 'activity' : 'doc';     // a decision is Activity
        // E1: an artifact placed in the document, drawn from its page's body (gated as the page is).
        $html = self::fragment($site['fragments'][$doc], $site);
        return $this->page('document', $site, $active, ['doc' => $d, 'html' => $html,
                                                       'comments' => $site['comments']['documents'][$doc] ?? [],
                                                       'rail' => self::rail($site)],
                           $d['title'] ?? null);
    }

    /**
     * About: the project's README (the compiler's `start`), then where things stand,
     * counted from the published version. One page for what the project is, how it
     * works, its limits and how the site works.
     */
    public function about(string $project)
    {
        $site = $this->site($project);
        $d = $site['docsBySlug']['start'] ?? null;
        abort_unless($d && isset($site['fragments']['start']), 404);
        return $this->page('document', $site, 'about', ['doc' => $d, 'html' => self::fragment($site['fragments']['start'], $site),
                                                       'comments' => $site['comments']['documents']['start'] ?? [],
                                                       'rail' => self::rail($site)],
                           $d['title'] ?? 'About');
    }

    /**
     * Question topics, in the order and with the names `project.groups` gives, as a
     * LIST of {key, label}: ⚠ the api stores the manifest as jsonb, which reorders an
     * object's keys (shortest first), so a {key: label} map loses the project's order.
     * A map is still read (names kept, order not). A topic it does not name keeps its
     * key, capitalised, after them.
     */
    public static function groupLabels(array $site): array
    {
        $g = $site['manifest']['project']['groups'] ?? [];
        if (!is_array($g))
            return [];
        $out = [];
        foreach ($g as $k => $v) {
            if (is_array($v) && is_string($v['key'] ?? null) && is_string($v['label'] ?? null))
                $out[$v['key']] = $v['label'];
            elseif (is_string($k) && is_string($v))
                $out[$k] = $v;
        }
        return $out;
    }

    /**
     * Every question, by topic. Addressing (decision 45) narrows it: `?to=<addressee>`
     * keeps the open questions waiting on one addressee, `?waiting=1` the ones waiting on
     * this viewer. A question names its addressees whatever the filter.
     */
    public function questions(Request $request, string $project)
    {
        $site = $this->site($project);
        $labels = self::groupLabels($site);
        $addressees = is_array($site['manifest']['addressees'] ?? null) ? $site['manifest']['addressees'] : [];
        $to = $request->textQuery('to', '');
        $to = isset($addressees[$to]) ? $to : '';
        $mine = $request->boolean('waiting') ? ($site['waiting']['questions'] ?? []) : null;
        $waitingOn = [];
        $groups = array_fill_keys(array_keys($labels), []);
        foreach ($site['manifest']['questions'] as $q) {
            if (!empty($q['hidden'])) continue;
            $names = is_array($q['to'] ?? null) ? $q['to'] : [];
            if (empty($q['resolved']))
                foreach ($names as $n) $waitingOn[$n] = ($waitingOn[$n] ?? 0) + 1;
            if ($to !== '' && (!in_array($to, $names, true) || !empty($q['resolved']))) continue;
            if ($mine !== null && !in_array($q['slug'] ?? '', $mine, true)) continue;
            $groups[$q['group'] ?? 'other'][] = $q;
        }
        $groups = array_filter($groups);
        return $this->page('questions', $site, 'questions',
                           ['groups' => $groups, 'labels' => $labels, 'addressees' => $addressees,
                            'waitingOn' => $waitingOn, 'to' => $to, 'mine' => $mine,
                            'waitingCount' => count($site['waiting']['questions'] ?? []),
                            'answers' => $site['comments']['questions'] ?? [],
                            'tasksOn' => self::tasksOn($site),
                            'taskNotices' => SiteTasks::notices($site, $project),
                            'taskRefs' => SiteTasks::refs($site, $project)], 'Questions');
    }

    /**
     * One question's own page (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §3): the question, where it
     * stands, the tasks it led to, its answers and the answer form. It reads the same manifest
     * as the list, as this viewer may see it, so a question the list would not show (hidden,
     * or members-only for a non-member) is a 404 here too. `Q24` redirects to `24`.
     */
    public function question(Request $request, string $project, string $number)
    {
        if (!ctype_digit($number))
            return redirect()->route('project-site.question', ['project' => $project, 'number' => (int) substr($number, 1)], 301);
        $site = $this->site($project);
        $q = collect($site['manifest']['questions'] ?? [])
            ->first(fn ($q) => empty($q['hidden']) && (int) ($q['number'] ?? 0) === (int) $number);
        abort_unless(is_array($q), 404);
        $addressees = is_array($site['manifest']['addressees'] ?? null) ? $site['manifest']['addressees'] : [];
        $slug = $q['slug'] ?? \Illuminate\Support\Str::after($q['id'] ?? '', ':');
        $answers = $site['comments']['questions'][$slug] ?? [];
        $taskRefs = SiteTasks::refs($site, $project);
        $tasks = $taskRefs['questions'][$slug] ?? [];
        // The resolve prompt (CONTRIBUTION-LOOP-PLAN §3): every task from or waiting on it is closed and it is open.
        $linked = array_merge($tasks, $taskRefs['waiting'][$slug] ?? []);
        $readyToResolve = $linked && empty($q['resolved'])
            && !array_filter($linked, fn ($t) => !in_array($t['status'] ?? '', ['done', 'dropped'], true));
        // Who suggested this reader for it (§8 step 4): its welcome line. Signed in only; never fails the page.
        $suggestedBy = [];
        // D1: while a manager views the site as a member or the public, the reads that are THEIRS
        // (who suggested them, the private answers they may read) are left out, so the page shows
        // what that reader sees (review 2026-11-23, finding 6).
        $viewingAs = DatabookAPI::siteViewAs($project) !== null;
        if (DatabookAPI::userToken() && !$viewingAs) {
            [$st, $arr] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/questions/' . (int) $q['number'] . '/arrival', 'get', null, 4);
            if ($st === 200 && is_array($arr['suggested_by'] ?? null))
                $suggestedBy = array_values(array_filter($arr['suggested_by'], 'is_array'));
        }
        // Private answers (§9 R2): every one for the project's managers, the reader's own for them; and
        // whether this reader may send one (members, and people suggested for it). Never fails the page.
        $privateAnswers = ['answers' => [], 'may_send' => false];
        if (DatabookAPI::userToken() && !$viewingAs) {
            [$st, $pa] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/questions/' . (int) $q['number'] . '/private-answers', 'get', null, 4);
            if ($st === 200 && is_array($pa))
                $privateAnswers = ['answers' => array_values(array_filter(is_array($pa['answers'] ?? null) ? $pa['answers'] : [], 'is_array')),
                                   'may_send' => !empty($pa['may_send'])];
        }
        // After answering (§8 step 5, R6): at most two more open questions for the same people.
        $more = [];
        if (session('site_comment_ok') && !empty($q['to']) && is_array($q['to'])) {
            foreach ($site['manifest']['questions'] ?? [] as $o) {
                if (count($more) >= 2) break;
                if (!empty($o['hidden']) || !empty($o['resolved']) || (int) ($o['number'] ?? 0) === (int) $q['number']) continue;
                if (array_intersect(is_array($o['to'] ?? null) ? $o['to'] : [], $q['to'])) $more[] = $o;
            }
        }
        return $this->page('question', $site, 'questions', [
            'readyToResolve' => $readyToResolve, 'linkedTasks' => $linked, 'suggestedBy' => $suggestedBy, 'moreQuestions' => $more,
            'privateAnswers' => $privateAnswers,
            // Signed in by a suggestion email's button (§8.1): "Signed in as … Not you?" (§10.4).
            'arrivedAs' => AnswerLink::arrivedBy(request(), \App\Custom\ProjectSites::url(rawurlencode($project), 'questions/' . (int) $q['number'])) !== null
                ? (string) (request()->attributes->get('me')['name'] ?? '') : null,
            'waiting' => $taskRefs['waiting'][$slug] ?? [], 'affects' => $taskRefs['affects'][$slug] ?? [],
            'q' => $q, 'qslug' => $slug, 'addressees' => $addressees, 'answers' => $answers,
            'groupLabel' => self::groupLabels($site)[$q['group'] ?? 'other'] ?? null,
            'chain' => self::questionChain($q, count($answers), $tasks),
            'tasks' => $tasks, 'taskRefs' => $taskRefs,
            'tasksOn' => self::tasksOn($site),
            'taskNotices' => SiteTasks::notices($site, $project, $slug),
        ], 'Q' . (int) $q['number']);
    }

    /**
     * Where a question stands (docs/CONTRIBUTION-LOOP-PLAN.md §3): Open → Answered (n) →
     * Being acted on (its open tasks) → Resolved, each step reached or not. Read from what
     * the page already has: its answers, the tasks this viewer may see, the resolved slot.
     */
    public static function questionChain(array $q, int $answers, array $tasks): array
    {
        $open = array_values(array_filter($tasks, fn ($t) => !in_array($t['status'] ?? '', ['done', 'dropped'], true)));
        return [
            ['label' => 'Open', 'reached' => true],
            ['label' => $answers ? 'Answered (' . $answers . ')' : 'No answers yet', 'reached' => $answers > 0],
            ['label' => $open ? 'Being acted on: ' . implode(', ', array_map(fn ($t) => 'T' . (int) $t['number'], $open))
                              : ($tasks ? 'Acted on' : 'Not acted on yet'),
             'reached' => (bool) $tasks],
            ['label' => !empty($q['resolution']['text']) ? 'Resolved: ' . \Illuminate\Support\Str::limit($q['resolution']['text'], 80) : 'Resolved',
             'reached' => !empty($q['resolved'])],
        ];
    }

    /** The Decisions page is Activity's Decisions (owner, 2026-10-13). */
    public function decisionsPage(string $project)
    {
        $this->site($project);      // a 404 when there is no site, as before
        return redirect()->route('project-site.activity', ['project' => $project, 'type' => 'decisions'], 301);
    }

    /** Activity's types, in the filter's order: key => label. */
    public const ACTIVITY_TYPES = [
        'decisions' => 'Decisions',
        'questions' => 'Questions',
        'posts'     => 'Posts',
        'comments'  => 'Answers and comments',
        'tasks'     => 'Tasks',
        'updates'   => 'Site updates',
    ];

    /**
     * Activity (owner, 2026-10-13): everything that happened on the site, newest first,
     * filterable by type (?type=). Decisions (each decision document; those about the
     * website tagged so), Questions (each round asked, with how many of its questions are
     * on the site), Posts (each published update, where the project posts them), Answers
     * and comments (each published one, credited, on its question,
     * document or artifact) and Site updates (each day's publishes as one row, newest first;
     * the live one tagged).
     */
    public static function activityEvents(array $site): array
    {
        $proj = $site['manifest']['project'] ?? [];
        $slug = $site['slug'];
        $root = \App\Custom\ProjectSites::url($slug);
        $events = [];
        $siteOnes = is_array($proj['site_decisions'] ?? null) ? $proj['site_decisions'] : [];
        foreach (self::decisions($site) as $d) {
            $events[] = ['type' => 'decisions', 'date' => (string) ($d['date'] ?? ''), 'title' => (string) ($d['title'] ?? $d['slug']),
                         'href' => route('project-site.document', ['project' => $slug, 'doc' => $d['slug']]),
                         'tag' => in_array($d['slug'], $siteOnes, true) ? 'About this site' : null, 'meta' => null];
        }
        if (self::updatesOn($site)['posts']) {
            // The same posts the Updates page lists (ProjectSite::posts): what this viewer's version holds.
            foreach (self::posts($site) as $d) {
                $events[] = ['type' => 'posts', 'date' => (string) ($d['date'] ?? ''), 'title' => (string) ($d['title'] ?? $d['slug']),
                             'href' => route('project-site.document', ['project' => $slug, 'doc' => $d['slug']]),
                             'tag' => null, 'meta' => null];
            }
        }
        $perRound = [];
        foreach ($site['manifest']['questions'] ?? [] as $q) {
            if (empty($q['hidden']) && isset($q['asked']))
                $perRound[$q['asked']] = ($perRound[$q['asked']] ?? 0) + 1;
        }
        foreach ($site['manifest']['asked_rounds'] ?? [] as $key => $r) {
            $n = $perRound[$key] ?? 0;
            if ($n === 0) continue;     // every question of that round was retired
            $events[] = ['type' => 'questions', 'date' => substr((string) ($r['opened'] ?? ''), 0, 10),
                         'title' => $n . ' ' . \Illuminate\Support\Str::plural('question', $n) . ' asked: ' . ($r['label'] ?? $key),
                         'href' => route('project-site.questions', ['project' => $slug]), 'tag' => null, 'meta' => null];
        }
        $artifactTitles = ['home' => 'Home'];
        foreach ($proj['artifacts'] ?? [] as $a)
            if (is_array($a) && isset($a['slug'])) $artifactTitles[$a['slug']] = $a['title'] ?? $a['slug'];
        $numbers = [];
        foreach ($site['manifest']['questions'] ?? [] as $q)
            $numbers[$q['slug'] ?? \Illuminate\Support\Str::after($q['id'] ?? '', ':')] = $q['number'] ?? null;
        foreach (['questions' => 'question', 'documents' => 'document', 'artifacts' => 'artifact'] as $bucket => $kind) {
            foreach (($site['comments'][$bucket] ?? []) as $target => $items) {
                if ($kind === 'question') {
                    $on = isset($numbers[$target]) ? 'Q' . $numbers[$target] : $target;
                    $href = route('project-site.questions', ['project' => $slug]) . (isset($numbers[$target]) ? '#q' . $numbers[$target] : '');
                } elseif ($kind === 'document') {
                    $on = $target === 'start' ? 'About' : ($site['docsBySlug'][$target]['title'] ?? $target);
                    $href = \App\Custom\ProjectSites::url($slug, ($target === 'start' ? 'about' : $target) . '#comments');
                } else {
                    $on = $artifactTitles[$target] ?? $target;
                    $href = $root . ($target === 'home' ? '' : '/' . $target) . '#comments';
                }
                foreach ($items as $c) {
                    $events[] = ['type' => 'comments', 'date' => (string) ($c['date'] ?? ''),
                                 'title' => ($kind === 'question' ? 'An answer to ' : 'A comment on ') . $on,
                                 'href' => $href, 'tag' => null,
                                 'meta' => ($c['credit'] ?? 'a Databook User') . ': ' . \Illuminate\Support\Str::limit((string) ($c['body'] ?? ''), 140)];
                }
            }
        }
        // Every publish, newest first (the api's `publications`); an api without the
        // history still sends the live version, which is then the one update listed.
        $published = is_array($site['publications'] ?? null) ? $site['publications'] : [];
        if (!$published && !empty($site['version']['published_at']))
            $published = [['version_id' => $site['version']['id'] ?? null, 'sha256' => $site['version']['sha256'] ?? null,
                           'git_commit' => $site['version']['git_commit'] ?? null,
                           'published_at' => $site['version']['published_at']]];
        // Live = the NEWEST publish, if it is the live version: after a rollback the same
        // version appears twice, and only its latest publish is the one now live.
        // One row per DAY: every Workspace save publishes, so an editor's afternoon would
        // otherwise be a screenful of rows. The row names that day's newest version.
        $liveId = $site['version']['id'] ?? null;
        $first = true;
        $days = [];
        foreach ($published as $p) {
            if (!is_array($p) || empty($p['published_at'])) continue;
            $isLive = $first && $liveId !== null && ($p['version_id'] ?? null) === $liveId;
            $first = false;
            $day = substr((string) $p['published_at'], 0, 10);
            if (isset($days[$day])) { $days[$day]['n']++; continue; }
            $days[$day] = ['newest' => $p, 'live' => $isLive, 'n' => 1];
        }
        foreach ($days as $day => $g) {
            $p = $g['newest'];
            $n = $g['n'];
            $meta = array_filter([
                !empty($p['sha256']) ? 'Version ' . substr((string) $p['sha256'], 0, 12) : null,
                !empty($p['git_commit']) ? 'commit ' . substr((string) $p['git_commit'], 0, 8) : null,
            ]);
            if ($g['live'])
                $title = 'This version of the site was published' . ($n > 1 ? ", the last of {$n} updates that day" : '');
            else
                $title = $n > 1 ? "{$n} earlier versions of the site were published" : 'An earlier version of the site was published';
            $events[] = ['type' => 'updates', 'date' => $day, 'title' => $title, 'href' => null,
                         'tag' => $g['live'] ? 'Live' : null,
                         'meta' => $meta ? ($n > 1 ? 'The newest: ' : '') . implode(' · ', $meta) : null];
        }
        usort($events, fn ($a, $b) => strcmp($b['date'], $a['date']));
        return $events;
    }

    public function activity(Request $request, string $project)
    {
        $site = $this->site($project);
        // Tasks (docs/SITE-TASKS-PLAN.md): a type only where the site has them and to a
        // signed-in reader, holding only the tasks the api's one read rule lets them see.
        $withTasks = self::tasksOn($site) && DatabookAPI::userToken();
        $types = array_diff_key(self::ACTIVITY_TYPES, array_filter(['tasks' => !$withTasks, 'posts' => !self::updatesOn($site)['posts']]));
        $type = $request->textQuery('type', '');
        if ($type !== '' && !isset($types[$type]))
            return redirect()->route('project-site.activity', ['project' => $project], 301);
        $all = self::activityEvents($site);
        if ($withTasks) {
            foreach (SiteTasks::activityRows($project) as $e)
                $all[] = $e;
            usort($all, fn ($a, $b) => strcmp($b['date'], $a['date']));
        }
        $counts = array_count_values(array_column($all, 'type'));
        $events = $type === '' ? $all : array_values(array_filter($all, fn ($e) => $e['type'] === $type));
        return $this->page('activity', $site, 'activity', ['events' => $events, 'type' => $type, 'counts' => $counts,
                                                         'total' => count($all), 'types' => $types], 'Activity');
    }

    public function artifacts(string $project)
    {
        // D2: the site's artifact pages this viewer may see (the api has already removed the
        // members-only and draft ones they may not), in menu order.
        $site = $this->site($project);
        $items = collect($site['manifest']['project']['artifacts'] ?? [])
            ->filter(fn ($a) => is_array($a) && is_array($a['artifact'] ?? null) && is_string($a['slug'] ?? null))
            ->map(fn ($a) => ['slug' => $a['slug'], 'title' => (string) ($a['title'] ?? $a['slug']),
                              'kind' => ($a['artifact']['kind'] ?? '') === 'doc' ? 'Document' : 'Table',
                              'version' => (int) ($a['artifact']['version'] ?? 0),
                              'status' => (string) ($a['status'] ?? 'public'),
                              'href' => route('project-site.document', ['project' => $project, 'doc' => $a['slug']])])
            ->values()->all();
        return $this->page('artifacts', $site, 'artifacts', ['items' => $items], 'Artifacts');
    }

    /**
     * Get involved: the project's own words first (a PARTIAL document named
     * `get-involved`, so it is edited in markdown and has no page of its own), then
     * the ways in every project shares.
     */
    public function involved(string $project)
    {
        $site = $this->site($project);
        return $this->page('involved', $site, 'get-involved',
                           ['intro' => isset($site['fragments']['get-involved']) ? self::fragment($site['fragments']['get-involved'], $site) : null], 'Get involved');
    }

    /**
     * A standalone page's HTML (decision 49), served SANDBOXED: `Content-Security-Policy:
     * sandbox` gives it an opaque origin, so its scripts run but can never read this
     * site's cookies or storage, nor act as the person viewing it. The api returns it only
     * if a page of the live version this viewer may see names this hash.
     */
    public function file(string $project, string $sha)
    {
        $body = DatabookAPI::siteReq('/project-sites/' . rawurlencode($project) . '/files/' . $sha, 10);
        self::unavailableIfFailed($body);
        abort_unless(is_array($body) && is_string($body['content_base64'] ?? null), 404);
        $html = base64_decode($body['content_base64'], true);
        abort_unless($html !== false && hash('sha256', $html) === $sha, 404);
        return response($html, 200, [
            'Content-Type' => 'text/html; charset=utf-8',
            'Content-Security-Policy' => "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms allow-modals; frame-ancestors 'self'",
            'X-Content-Type-Options' => 'nosniff',
            'Referrer-Policy' => 'no-referrer',
            'Cache-Control' => (DatabookAPI::userToken() || !empty($body['private'])) ? 'private, no-store' : 'public, max-age=3600',
        ]);
    }

    /** The old summary page ("Info") is About now. */
    public function summary(string $project)
    {
        $this->site($project);      // a 404 when there is no site, as before
        return redirect()->route('project-site.about', ['project' => $project], 301);
    }

    /**
     * POST /sites/{project}/comments: an answer to a public question or a comment on a
     * document, as the signed-in person (workspace:person). Back to where it was
     * written, the api's own reason on a refusal ("a reviewer has suspended your
     * commenting", the daily limit), the text kept so nothing typed is lost.
     */
    public function comment(Request $request, string $project)
    {
        abort_unless(config('identity.enabled'), 404);
        $kind = $request->textInput('target_kind', '');
        $target = trim($request->textInput('target_id', ''));
        $back = $this->backTo($request, $project);
        if (!in_array($kind, ['question', 'document', 'artifact'], true) || $target === '')
            return redirect($back)->with('site_comment_error', 'Choose what you are answering.');
        [$status, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/comments', 'post', [
            'target_kind' => $kind,
            'target_id'   => $target,
            'body'        => $request->textInput('body', ''),
        // "Send privately to the project team" (§9 R2): an answer only; the api decides who may.
        ] + ($kind === 'question' && $request->boolean('private') ? ['private' => true] : []), 10);
        $here = ['site_comment_target' => $kind . ':' . $target];
        // An artifact page's frame (with its comments) is cached a minute
        // (SiteArtifact::live): drop it, or the comment just posted is not there.
        \Illuminate\Support\Facades\Cache::forget(\App\Http\Middleware\SiteArtifact::cacheKey($project));
        if ($status !== 200) {
            $why = is_array($body) && is_string($body['detail'] ?? null)
                ? $body['detail'] : 'It was not saved. Please try again.';
            return redirect($back)->with($here + ['site_comment_error' => $why])->withInput($request->only('body'));
        }
        return redirect($back)->with($here + ['site_comment_ok' => $kind !== 'question' ? 'Thanks. Your comment is up.'
            : (!empty($body['comment']['private']) ? 'Thanks. Your answer went privately to the project team: only its managers read it.'
                : 'Thanks. Your answer is up.')]);
    }

    /**
     * Suggest someone to answer a public question (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §2 J3). The api
     * checks everything and answers ONE thing whatever happened, which is all this says; only the
     * reader's own limit (429) or a mistyped address is said otherwise.
     */
    public function recommend(Request $request, string $project, string $number)
    {
        [$code, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/questions/' . (int) $number . '/recommendations',
            'post', ['email' => $request->textInput('email', ''), 'name' => $request->textInput('name', ''),
                     'note' => $request->textInput('note', '')], 10);
        $back = redirect()->to(route('project-site.question', ['project' => $project, 'number' => (int) $number]) . '#recommend');
        if ($code !== 200) {
            $why = in_array($code, [422, 429], true) && is_string($body['detail'] ?? null) ? $body['detail'] : 'It was not sent. Please try again.';
            return $back->with('recommend_error', $why)->withInput($request->only(['email', 'name', 'note']));
        }
        return $back->with('recommend_ok', is_string($body['message'] ?? null) ? $body['message'] : 'Thanks.');
    }

    /**
     * Resolve a question, or change its resolution (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.3): the
     * text and the answers and tasks it cites, as the manager's form sends them. The api checks
     * the manager and every citation; its reason is shown when it refuses.
     */
    public function resolve(Request $request, string $project, string $number)
    {
        $cites = [];
        foreach ((array) $request->input('cite_answers', []) as $id)
            if (is_string($id) && ctype_digit($id)) $cites[] = ['kind' => 'answer', 'ref' => (int) $id];
        foreach ((array) $request->input('cite_tasks', []) as $n)
            if (is_string($n) && ctype_digit($n)) $cites[] = ['kind' => 'task', 'ref' => (int) $n];
        [$code, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/questions/' . (int) $number . '/resolution',
            'post', ['text' => $request->textInput('resolution', ''), 'cites' => $cites], 10);
        return $this->afterResolution($project, $number, $code, $body,
            ($body['first'] ?? false) ? 'Resolved. Everyone who answered will hear what was decided.' : 'The resolution is changed.');
    }

    /** Reopen a resolved question: its resolution goes, its history stays. */
    public function reopen(string $project, string $number)
    {
        [$code, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/questions/' . (int) $number . '/resolution',
            'delete', null, 10);
        return $this->afterResolution($project, $number, $code, $body, 'Reopened.');
    }

    private function afterResolution(string $project, string $number, int $code, $body, string $ok)
    {
        \Illuminate\Support\Facades\Cache::forget(\App\Http\Middleware\SiteArtifact::cacheKey($project));
        $back = redirect()->route('project-site.question', ['project' => $project, 'number' => (int) $number]);
        if ($code !== 200) {
            $why = is_array($body) && is_string($body['detail'] ?? null) ? $body['detail'] : 'It was not saved. Please try again.';
            return $back->with('resolution_error', $why)->withInput();
        }
        return $back->with('resolution_ok', $ok);
    }

    /** This project's own pages, never anywhere else. */
    private function backTo(Request $request, string $project): string
    {
        $back = $request->textInput('return', '');
        $root = \App\Custom\ProjectSites::url($project);
        return ($back === $root || str_starts_with($back, $root . '/') || str_starts_with($back, $root . '#'))
            && !str_contains($back, '//') && !preg_match('/[\r\n\\\\]/', $back)
            ? $back : route('project-site', ['project' => $project]);
    }

    /** One document's markdown, members-only questions removed by the api. */
    public function markdown(string $project, string $doc)
    {
        $body = Curl2::exec(config('apis.fapi_entry') . '/project-sites/' . rawurlencode($project)
            . '/source/' . str_replace('%2F', '/', rawurlencode($doc)), 'get', [
                CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . config('apis.fapi_key'), 'Accept: text/markdown'],
                CURLOPT_TIMEOUT => 5, CURLOPT_CONNECTTIMEOUT => 3,
            ]);
        // The api answers a missing project or document with JSON `{"detail": ...}`.
        $missing = fn ($b) => !is_string($b) || $b === '' || str_starts_with(ltrim($b), '{"detail"');
        self::unavailableIfFailed($body);   // Curl2::exec is false on a failed call
        if (!$missing($body)) {
            return response($body, 200)->header('Content-Type', 'text/markdown; charset=utf-8');
        }
        // ⚠ A PRIVATE site (phase 5), or a members-only document: the public copy is 404, so
        // ask again as THIS viewer. What a member reads is never cached or indexed.
        $token = DatabookAPI::viewerToken();
        abort_unless($token, 404);
        $body = Curl2::exec(config('apis.fapi_entry') . '/project-sites/' . rawurlencode($project)
            . '/source/' . str_replace('%2F', '/', rawurlencode($doc)), 'get', [
                CURLOPT_HTTPHEADER => ['Authorization: Bearer ' . config('apis.fapi_key'), 'Accept: text/markdown',
                                       'X-Databook-User: ' . $token],
                CURLOPT_TIMEOUT => 5, CURLOPT_CONNECTTIMEOUT => 3,
            ]);
        self::unavailableIfFailed($body);
        abort_if($missing($body), 404);
        return self::membersOnly(response($body, 200)->header('Content-Type', 'text/markdown; charset=utf-8'));
    }

    /**
     * The machine-readable copies (manifest.json, llms.txt) are the PUBLIC view of a public
     * site, exactly as before. A PRIVATE site (phase 5) has no public view: its members get
     * their own, never cached or indexed; everyone else gets 404, as for no site.
     */
    private function machineCopy(string $project): array
    {
        $uri = '/project-sites/' . rawurlencode($project);
        $site = DatabookAPI::reqOCE($uri, 5);
        self::unavailableIfFailed($site);
        if (!is_array($site) || !isset($site['manifest']['docs'])) {
            $site = DatabookAPI::userToken() ? DatabookAPI::siteReq($uri, 5) : null;
            self::unavailableIfFailed($site);
        }
        abort_unless(is_array($site) && isset($site['manifest']['docs']), 404);
        return self::shapeSite($site, $project);
    }

    /** A response holding members' text: never stored by a shared cache, never indexed. */
    private static function membersOnly($response)
    {
        return $response->header('Cache-Control', 'private, no-store')->header('X-Robots-Tag', 'noindex, nofollow');
    }

    /** The manifest as this viewer may see it, plus the version it came from. */
    public function manifest(string $project)
    {
        $site = $this->machineCopy($project);
        $response = response()->json(['version' => $site['version'] ?? null, 'noindex' => $site['noindex'] ?? true,
                                      'sample' => $site['sample'] ?? []] + $site['manifest']);
        return $site['private'] ? self::membersOnly($response) : $response;
    }

    /** /sites/{project}/llms.txt: what this site is, for an AI assistant, and where to read it. */
    public function llms(string $project)
    {
        $site = $this->machineCopy($project);
        $response = response()->view('project-site.llms', ['site' => $site, 'documents' => self::documents($site),
                                                           'decisions' => self::decisions($site)])
            ->header('Content-Type', 'text/plain; charset=utf-8');
        return $site['private'] ? self::membersOnly($response) : $response;
    }
}
