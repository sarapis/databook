<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\TabTitle;
use App\Custom\WorkspaceNav;
use Illuminate\Http\Request;

/**
 * The central page of each Workspace section (owner, 2026-10-08): Projects (and each
 * project's own page, its Your work), Moderation and Admin. A card per page in the section, with what it is
 * for and its count, built from the SAME menu model as the left menu
 * (WorkspaceNav::build), so the two never list different pages. Each route carries
 * the gate of the pages it lists; a person the model gives no such section to
 * (nothing in it is open to them) gets a 404, never an empty page.
 */
class WorkspaceHub extends Controller
{
    /**
     * One project's YOUR WORK (docs/ONE-MENU-PLAN.md §3): its tasks in a table, filtered by
     * status (owner, 2026-10-08: the default view is the ACTIVE tasks). Its site is managed
     * apart, at Manage site (/my/projects/{slug}/site, ProjectSiteAdmin). 404 for a project
     * none of whose tasks is open to this person, as for an unknown one.
     */
    public function project(Request $request, string $project)
    {
        $p = WorkspaceNav::project(WorkspaceNav::build($request->attributes->get('me')), $project);
        // A project site with no Workspace tasks (civil-service-reform): its editors manage
        // the site, so they land on its tabs rather than on a 404.
        if (!$p && \App\Custom\WorkspaceProjects::manager($request->attributes->get('me'), $project))
            return redirect()->route('my.project.site.home', ['project' => $project]);
        abort_unless($p, 404);
        $status = $request->textQuery('status', 'active');
        if ($status !== 'all' && !isset(WorkspaceNav::STATUSES[$status]))
            $status = 'active';
        $counts = ['all' => count($p['tasks'])];
        foreach (array_keys(WorkspaceNav::STATUSES) as $s)
            $counts[$s] = count(array_filter($p['tasks'], fn ($t) => $t['status'] === $s));
        $rows = $status === 'all' ? $p['tasks'] : array_values(array_filter($p['tasks'], fn ($t) => $t['status'] === $status));
        $me = $request->attributes->get('me');
        return view('workspace.project', ['pagetitle' => TabTitle::project('Tasks', $p['label']), 'project' => $p, 'status' => $status,
                                          'counts' => $counts, 'rows' => $rows,
                                          'siteUrl' => isset(WorkspaceNav::projectSites($me)[$project])
                                              ? route('project-site', ['project' => $project]) : null,
                                          'canEditSite' => \App\Custom\WorkspaceProjects::manager($me, $project),
                                          // How this person may become a Member (docs/ACCESS-MODEL-PLAN.md D7).
                                          'join' => [
                                              'member' => \App\Custom\WorkspaceProjects::member($me, $project),
                                              'policy' => \App\Identity\ProjectMembership::policy($project),
                                              'pending' => $me ? \App\Identity\ProjectMembership::openRequest((int) $me['id'], $project) !== null : false,
                                          ]]);
    }

    /**
     * The project's public site, if one is live (docs/PROJECT-SITES-PLAN.md): a
     * link and a one-line state for the project page. A definite answer (a site,
     * or the api's "none published") is cached for a minute; a FAILED call is not,
     * so a cold api never pins "no site" on the page (the reqOCE + Cache trap).
     */
    public static function projectSite(string $project): ?array
    {
        $key = 'project-site-panel:' . $project;
        $live = \Illuminate\Support\Facades\Cache::get($key);
        if ($live === null) {
            $live = DatabookAPI::reqOCE('/project-sites/' . rawurlencode($project), 2);
            if (is_array($live))
                \Illuminate\Support\Facades\Cache::put($key, $live, 60);
        }
        // ⚠ A PRIVATE site (phase 5) is 404 to the public view: read it as THIS person,
        // and never put that member's view in the shared cache.
        if (!is_array($live) || !isset($live['manifest']['docs']))
            $live = DatabookAPI::siteReq('/project-sites/' . rawurlencode($project), 2);
        if (!is_array($live) || !isset($live['manifest']['docs']))
            return null;
        $docs = array_filter($live['manifest']['docs'], fn ($d) => $d['slug'] !== 'start'
            && ($d['type'] ?? 'doc') === 'doc' && empty($d['partial']));
        return [
            'url'       => route('project-site', ['project' => $project]),
            'version'   => $live['version'] ?? [],
            'documents' => count($docs),
            'sample'    => count($live['sample'] ?? []),
            'open'      => $live['manifest']['counts']['open'] ?? 0,
            // Phase 5: who can read it (fail closed, as the api and the site pages do).
            'private'   => ($live['manifest']['project']['read'] ?? 'public') !== 'public',
            // Tasks (docs/SITE-TASKS-PLAN.md): on or off, the managers' switch.
            'tasks'     => ProjectSite::tasksOn($live),
        ];
    }

    /** For admins: the live version and the newest stored one, for the preview link. */
    public static function projectSiteStatus(string $project): ?array
    {
        [$code, $body] = DatabookAPI::adminReq('/project-sites/' . rawurlencode($project) . '/status', 'get', null, 3);
        if ($code !== 200 || !is_array($body) || !array_key_exists('latest', $body))
            return null;
        return $body;
    }

    /**
     * /review/moderation, the old Moderation section (retired 2026-11-24,
     * docs/WORKSPACE-REGROUP-PLAN.md §2): an admin to Administration's sitewide list, anyone else
     * to their projects, where each project's Moderation task is. A 302: the answer depends on who asks.
     */
    public function moderation(Request $request)
    {
        $me = $request->attributes->get('me');
        return redirect()->route(in_array('admin', $me['roles'] ?? [], true) ? 'admin.moderation' : 'my.tasks', [], 302);
    }

    /**
     * One project's Moderation task: a card per moderation queue of the project, filtered to it. Its Managers see it
     * in the project's own frame, as Manage site and Members (re-review 2026-12-04, N11): the trail Tasks / the
     * project / Moderation and the one tab row, Moderation among its tabs. Anyone else the nav gives it to (identity
     * off) keeps the plain page with the same trail.
     */
    public function projectModeration(Request $request, string $project)
    {
        $me = $request->attributes->get('me');
        $p = WorkspaceNav::project(WorkspaceNav::build($me), $project);
        $task = null;
        foreach ($p['tasks'] ?? [] as $t)
            if ($t['key'] === 'moderation:' . $project)
                $task = $t;
        abort_unless($task, 404);
        // One sentence (N11: the hub's line and this one read as a repeat).
        $intro = 'Check what volunteers contributed to ' . $p['label'] . ' before it counts.';
        $title = TabTitle::project('Moderation', $p['label']);
        if (config('identity.enabled') && \App\Custom\WorkspaceProjects::manager($me, $project))
            return view('workspace.site.moderation', [
                'pagetitle' => $title, 'project' => $project, 'name' => $p['label'], 'tab' => 'moderation',
                'siteUrl' => route('project-site', ['project' => $project]), 'intro' => $intro, 'queues' => $task['queues'],
                // The Updates tab in the shared head, where the site posts them (the live site, cached 60s), as Members.
                'postsOn' => ($live = \App\Http\Middleware\SiteArtifact::live($project)) !== null && ProjectSite::updatesOn($live)['posts'],
            ]);
        return view('workspace.hub', ['pagetitle' => $title, 'hub' => [
            'key' => $task['key'], 'label' => $p['label'],
            'trail' => [['Tasks', route('my.tasks')], [$p['label'], route('my.project', ['project' => $project])], ['Moderation', null]],
            'intro' => $intro,
            'children' => $task['queues'],
        ]]);
    }

    /** Administration's Moderation: every moderation queue of every project, in one list (admins). */
    public function adminModeration(Request $request)
    {
        $link = WorkspaceNav::links(WorkspaceNav::build($request->attributes->get('me')))['moderation'] ?? null;
        abort_unless($link, 404);
        return view('workspace.hub', ['pagetitle' => 'Moderation · Administration', 'hub' => [
            'key' => 'moderation', 'label' => 'Moderation',
            'intro' => 'Everything waiting for moderation, in every project. Each project\'s Managers see their own part in its Moderation task.',
            'children' => $link['queues'],
        ]]);
    }

    /**
     * The Admin home also lists the admin's TO-DOS (owner, 2026-10-08: moved here off
     * /my): people waiting for approval (the menu's own count), open spot checks, and
     * decisions not yet deployed into their seed (the queue pages' export stages,
     * from the api's /review/admin-todos). A to-do that cannot be read is left out.
     */
    public function admin(Request $request)
    {
        $nav = WorkspaceNav::build($request->attributes->get('me'));
        return $this->show($request, 'admin', $nav, ['todos' => self::adminTodos($nav)]);
    }

    /** The admin's to-dos, built once for the Admin home and the Feed's right column (owner,
     *  2026-12-01: an admin's /my shows them, for admins only). $nav: WorkspaceNav::build(me). */
    public static function adminTodos(array $nav): array
    {
        $todos = [];
        $people = WorkspaceNav::links($nav)['people']['count'] ?? null;
        if (is_int($people) && $people > 0)
            $todos[] = ['label' => number_format($people) . ' ' . ($people === 1 ? 'person waits' : 'people wait') . ' for a decision',
                        'href' => route('admin.people', ['show' => 'waiting'])];
        if (config('identity.enabled')) {
            [$s, $b] = DatabookAPI::adminReq('/review/admin-todos', 'get', null, 5);
            $checks = $s === 200 ? ($b['open_checks'] ?? null) : null;
            if (is_int($checks) && $checks > 0)
                $todos[] = ['label' => number_format($checks) . ' spot ' . ($checks === 1 ? 'check' : 'checks') . ' to confirm',
                            'href' => route('review.queue', ['queue' => 'data-answers'])];
            foreach (($s === 200 && is_array($b['export'] ?? null)) ? $b['export'] : [] as $e) {
                $parts = [];
                foreach (is_array($e['stages'] ?? null) ? $e['stages'] : [] as $st)
                    if (($st['stage'] ?? '') !== 'deployed' && is_int($st['count'] ?? null) && $st['count'] > 0)
                        $parts[] = number_format($st['count']) . ' ' . lcfirst((string) $st['label']);
                if ($parts)
                    $todos[] = ['label' => WorkspaceNav::queueLabel((string) $e['queue']) . ' decisions: ' . implode('; ', $parts),
                                'href' => route('review.queue', ['queue' => $e['queue']])];
            }
        }
        return $todos;
    }

    private function show(Request $request, string $key, ?array $nav = null, array $extra = [])
    {
        $hub = WorkspaceNav::hub($nav ?? WorkspaceNav::build($request->attributes->get('me')), $key);
        abort_unless($hub, 404);
        return view('workspace.hub', ['pagetitle' => $hub['label'], 'hub' => $hub] + $extra);
    }
}
