<?php

namespace App\Custom;

use App\Http\Middleware\RequireWorkspaceRole;
use App\Identity\People;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Log;
use Throwable;

/**
 * What a signed-in person may open in the Workspace, for the app bar's tools and the
 * account menu (App\Custom\SiteNav::bar reads it; the left menu is the same for every
 * viewer since 2026-11-04 and reads only projectSites' public list) and the central pages of
 * its sections (WorkspaceHub): the items, their children, icons, descriptions and counts,
 * for one person. ONE owner, so the menu, the central pages and the pages' gates agree on
 * who may open what (RequireWorkspaceRole, PeopleAdmin::refuse).
 *
 * Its model (owner, 2026-10-08), in this order: Dashboard · Projects · Chat ·
 * Contributions · Moderation · Admin. Projects, Moderation and Admin are PARENTS: each
 * opens its own central page (a card per child). The menu shows Moderation and Admin as
 * they are; a project's tasks as its "Your work" (for its members); Contributions is the
 * account menu's. Resources is gone (2026-10-28): the glossary and Data health are About's,
 * Your own AI tool the account menu's.
 *   - Projects: the data TASKS, grouped into projects (WorkspaceProjects, one data file shared with the api; owner, 2026-10-08).
 *     Each project is a child of Projects with its own page, a table of its tasks
 *     with their status (active or done); while the person is in a project, its
 *     ACTIVE tasks show beneath it. The tasks: Opportunities and the Open-source and
 *     AI-coding assessments (which folds the data queues it governs); each other data
 *     queue the person works, with how many items await judgement; Vendor HQ.
 *   - Moderation: no section since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md): each
 *     project's moderation queues are its Moderation task.
 *   - Admin: people, with how many wait for a decision; access; view as; every moderation
 *     queue in one list (admins). The org register and security are Databook Ops' (2026-11-24).
 *
 * ⚠ Counts are a CONVENIENCE, never a gate, and never a guess:
 *   - fetched only for a signed-in person (identity on), with a 3 s timeout;
 *   - cached per person for 60 s (a failure for 15 s, so a slow api is not asked
 *     on every page); a decision forgets the person's entry (forget());
 *   - a count that could not be read is null and renders as NOTHING, never "0".
 * Arrays only in the cache: L13's unserialization hardening refuses objects
 * (test_l13_unserialization.py).
 */
class WorkspaceNav
{
    public const TTL = 60;
    public const FAIL_TTL = 15;
    public const TIMEOUT = 3;

    /** The three parents: label, icon, the central page's one-line introduction. */
    public const HUBS = [
        'projects' => ['Projects', 'kanban', "Work on Databook's data. Each project groups its site and the work queues that serve it."],
        // Not a section since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §2): Administration's
        // sitewide page and each project's Moderation task use its label and introduction.
        'moderation' => ['Moderation', 'shield-check', 'Check what volunteers contributed before it counts.'],
        'admin' => ['Administration', 'key',  // key, not gear; Administration, not Admin (owner, 2026-11-09)
                     'People and access, and everything waiting for moderation.'],
    ];

    /**
     * The projects and their tasks (owner, 2026-10-08), in order, come from
     * WorkspaceProjects::definitions(): ONE data file the api reads too, because a
     * project is also a PERMISSION scope (a grant scoped `project:<slug>`). A task is
     * a menu link key (below), with its status: `active` (work to do; the project
     * table's default view) or `done`.
     *
     * ⚠ A data queue no project names lands in WorkspaceProjects::unassigned(),
     * active, so a new queue is never invisible (owner, 2026-10-08). The api puts it
     * in the same project for permissions.
     */
    /** The Digital Services project's slug: its page is /my/projects/{this}. Named once (not an org URL). */
    public const DS_PROJECT = 'digital-services';

    /** Improve Databook AI (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §1). */
    public const AI_PROJECT = 'databook-ai';

    public const STATUSES = ['active' => 'Active', 'done' => 'Done'];

    /** What each child page is for, on its section's central page. A queue without one gets the generic line. */
    private const BLURBS = [
        'opportunities' => 'Technology contracts up for renewal and upcoming solicitations, in one queue: the planning window first, then by decision date. Research each and add what you find.',
        'assessments' => 'Judge, per product line or publisher, what could replace licensed software: an open-source project, or software a small City team could build with AI coding.',
        'review' => 'Every review queue open to you, in one list.',
        'vendor-hq' => 'Confirm where tech vendors are headquartered, for the map.',
        'evals' => 'How the Ask Databook chat scores on its test questions, run by run.',
        'queue:org-matching' => "Match the same organization across the City's records to its PASSPort vendor: NYCHA's vendors and the org register so far.",
        'queue:nycha-vendors' => "Match NYCHA's vendors to their City (PASSPort) records.",
        'queue:program-names' => 'Classify the program names contracts are filed under.',
        'queue:org-names' => "Match the names the City's datasets use for organizations to the org register. Each answer becomes one of the org's names, in every dataset.",
        'queue:org-vendors' => 'Match organizations in the register to the vendors they are.',
        'queue:tech-scope-cases' => "Decide whether a contract the classifier's rules cannot place is technology, under the owner's rulings. Largest first.",
        'queue:publisher-cases' => 'Name the company that publishes a product line, keep a line that bundles two makers as its own, or mark a generic name. Largest first.',
        'queue:contract-annotations' => "Volunteers' corrections and notes on Renewal Review contracts.",
        'queue:data-answers' => "Volunteers' answers to data tasks.",
        'queue:contract-reviews' => "Volunteers' reviews of Renewal Review contracts.",
        'queue:site-comments' => 'Answers and comments on projects, already published: keep or hide them.',
        'queue:page-reports' => "Readers' reports of a problem with a page, and messages from contract pages: mark each fixed, not a problem, or spam. Private: never shown on the site.",
        'opinions' => "Volunteers' opinions on contracts, to keep or void.",
        'people' => 'Everyone who has signed up or follows something, and their roles.',
        'access' => 'Who holds which role, and what each role may do.',
        'view-as' => 'See Databook as one person sees it: their menus, pages and buttons. Read-only, recorded.',
        'ask-tools' => "Which Databook tools the chat may use: every one is on unless an admin switches it off. Each shows when to use it and how it did in the last eval. Admins only.",
        'usage' => "How Databook is used: the chat, following, the MCP server and api, page traffic, accounts and contributions. Counts only. Admins only.",
        'shared-artifacts' => 'Tables and documents people shared from Ask Databook by link: see each, take one down. Admins only.',
        'ask-feedback' => "People's ratings of the chat's answers, and the themes drawn from them. The project's Managers only: a rating carries the answer it rated.",
        'orgs' => "The register of City organizations: add, edit, retire, with every edit logged and revertible. Ops Managers edit it.",
        'security' => "The City web estate's security posture. Ops Managers and admins only.",
        'people-finding' => "Who might answer the Civil Service Reform site's questions, from public records. Admins only.",
        'cs-questions' => "The Civil Service Reform site's open questions addressed to you.",
        'queue:exam-no-list' => 'Closed exam application windows that never reached a list: record why.',
        'queue:title-no-spec' => 'Titles in use with no released specification: record whether one exists.',
        'queue:title-ladder' => "Specifications whose lines of promotion Databook could not read with certainty: read them.",
        'queue:exam-notices' => "Exam notices as an AI model read them: confirm each value against the notice, or hold them.",
    ];

    /**
     * @param  array|null  $me  the signed-in person (LoadIdentity), or null on the
     *                          legacy basic-auth path (identity off)
     * @param  bool  $quiet  ask the api NOTHING (an error page's menu: a refusal must not
     *                       reach the api, ReviewGateTest): no counts, and only the project
     *                       sites already in the shared cache
     * @return array{items: list<array>}  top-level items; a parent carries `children`
     */
    public static function build(?array $me, bool $quiet = false): array
    {
        $identity = (bool) config('identity.enabled');
        $roles = $me['roles'] ?? [];
        $isAdmin = in_array('admin', $roles, true);
        // Identity off = nginx basic auth decides, as before: every link shows.
        $mayReview = !$identity || $isAdmin || RequireWorkspaceRole::holds($roles, 'reviewer');
        $mayVendorHq = !$identity || RequireWorkspaceRole::holds($roles, 'vendor-review');
        $mayAdmin = !$identity || $isAdmin;
        // A volunteer ANSWERS the data queues open to them
        // (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2); /review/queues lists only
        // those, counting what they have not answered yet.
        $mayAnswer = $identity && RequireWorkspaceRole::holds($roles, 'volunteer');
        $counts = (!$quiet && $identity && $me && ($mayReview || $mayAnswer || $mayVendorHq || $mayAdmin))
            ? self::counts($me, $mayReview || $mayAnswer, $mayVendorHq, $mayAdmin) : [];
        $signedIn = $identity && $me;

        // Tasks (owner, 2026-10-02): DATA tasks, which more people are qualified to
        // do; MODERATION (checking what others contributed) is an admin-like job.
        // A queue's kind is the registry's (reviewqueue.Queue.kind, served by
        // /review/queues), never guessed here; one without a kind counts as data.
        $tasks = [];
        $modQueues = [];      // the moderation queues this person decides (the api's rows), per project
        $everyMod = [];       // ...and every one of them, folded or not (Administration's list)
        // The Digital Services tasks (docs/OPPORTUNITIES-PLAN.md §4.4, step 6): every signed-in
        // person. Opportunities replaced Renewal review and Upcoming solicitations; the
        // assessments task replaced Open-source alternatives and License replacements, and
        // FOLDS the data queues it governs (below): its count is theirs.
        $assessIdx = null;
        if ($signedIn) {
            $tasks[] = self::link('opportunities', 'Opportunities', route('review.opportunities'), icon: 'binoculars');
            $assessIdx = count($tasks);
            $tasks[] = self::link('assessments', 'Open-source and AI-coding assessments', route('review.assessments'), icon: 'arrow-repeat');
        }
        $folded = [];
        if ($mayReview && !is_array($counts['queues'] ?? null)) {
            // The queue list could not be read (or identity is off, so there is
            // no person to count for): keep ONE way to the queues rather than none.
            $tasks[] = self::link('review', 'All queues', route('review'), icon: 'list-check');
        }
        if ($mayReview || $mayAnswer) {
            foreach ($counts['queues'] ?? [] as $q) {
                // Defence in depth: the api lists a volunteer only the data queues
                // open to them; a moderation queue is never offered without the
                // reviewer role, whatever a response says.
                if ($q['kind'] === 'moderation' && !$mayReview)
                    continue;
                // A data queue a task folds (WorkspaceProjects::taskOf) is counted on that
                // task, never listed as its own.
                // Every moderation queue is in Administration's sitewide list, a folded one too.
                if ($q['kind'] === 'moderation')
                    $everyMod[] = $q;
                $owner = WorkspaceProjects::taskOf($q['queue']);
                // A moderation queue a task folds (Ask Databook feedback) is that task's too.
                if (!str_starts_with($owner, 'queue:')
                        && ($q['kind'] === 'data' || WorkspaceProjects::foldsModeration($owner))) {
                    $folded[$owner][] = $q['awaiting'];
                    continue;
                }
                if ($q['kind'] === 'moderation') {
                    $modQueues[] = $q;          // each project's Moderation task, below
                    continue;
                }
                $tasks[] = self::link('queue:' . $q['queue'], self::queueLabel($q['queue']),
                    route('review.queue', ['queue' => $q['queue']]), $q['awaiting'], icon: 'check2-square');
            }
        }
        // The folded queues' waiting items, summed onto their task: unknown when any one is.
        if ($assessIdx !== null && isset($folded['assessments']))
            $tasks[$assessIdx]['count'] = in_array(null, $folded['assessments'], true)
                ? null : array_sum($folded['assessments']);
        // Ask Databook feedback (Improve Databook AI; docs/WORKSPACE-REGROUP-PLAN.md §1): its two
        // queues are its MANAGERS' and admins' (routers/review.py MANAGERS_ONLY; owner, 2026-11-25),
        // so the api lists them to those alone and the task shows only when it did.
        if (isset($folded['ask-feedback']))
            $tasks[] = self::link('ask-feedback', 'Ask Databook feedback',
                route('review.queue', ['queue' => 'ask-feedback']),
                in_array(null, $folded['ask-feedback'], true) ? null : array_sum($folded['ask-feedback']), icon: 'hand-thumbs-up');
        // Ask Databook eval runs (owner, 2026-10-09): reviewers of the `evals` unit
        // (Improve Databook AI since 2026-11-24) and admins, the api's own rule (routers/evals.py).
        if ($mayReview && (!$identity || WorkspaceProjects::reviews((array) ($me['grants'] ?? []), 'evals')))
            $tasks[] = self::link('evals', 'Ask Databook evals', route('review.evals'), icon: 'clipboard-data');
        // People's shared chat tables and documents, to take one down: ADMINS ONLY (the route is
        // workspace:admin), a task of Improve Databook AI since 2026-11-24 (was Administration's).
        if ($identity && $isAdmin && config('ask.enabled'))
            $tasks[] = self::link('shared-artifacts', 'Shared artifacts', route('admin.shared-artifacts'), icon: 'link-45deg');
        // The org register and Security analysis: pages of the Databook Ops site since 2026-11-24
        // (docs/WORKSPACE-REGROUP-PLAN.md §4). The register for Ops MEMBERS (its Managers edit it),
        // the security posture (a target list) for its MANAGERS; admins are both. The pages and
        // the api check the same again.
        if ($identity && $me && WorkspaceProjects::member($me, ProjectSites::OPS))
            $tasks[] = self::link('orgs', 'Org register', route('maintenance.org-register'), icon: 'building');
        if ($identity && $me && WorkspaceProjects::manager($me, ProjectSites::OPS))
            $tasks[] = self::link('security', 'Security analysis', route('maintenance.security'), icon: 'shield-lock');
        // Who might answer the Civil Service Reform site's questions (owner, 2026-10-20):
        // a private list of candidates, ADMINS ONLY (the route and the api check again).
        if ($identity && $isAdmin)
            $tasks[] = self::link('people-finding', 'People finding',
                route('admin.people-finding', ['project' => 'civil-service-reform']), icon: 'person-lines-fill');
        // The Civil Service Reform site's questions addressed to this person (owner,
        // 2026-10-20): every signed-in person, as the site's own ?waiting=1 is.
        if ($signedIn)
            $tasks[] = self::link('cs-questions', 'Questions waiting on you',
                route('project-site.questions', ['project' => 'civil-service-reform']) . '?waiting=1', icon: 'question-circle');
        if ($mayVendorHq)
            $tasks[] = self::link('vendor-hq', 'Vendor HQ', route('admin.vendor-hq'), $counts['vendor_hq'] ?? null, icon: 'shop');
        // Opinions are on Renewal Review contracts: whoever reviews contract notes, or the
        // project that governs `opinions` (WorkspaceProjects; the api's rule is the same).
        // A reviewer limited to another queue or project would only meet a 403 there.
        $opinions = $mayReview && (!$identity || WorkspaceProjects::reviews((array) ($me['grants'] ?? []), 'opinions', 'contract-annotations'));
        // MODERATION (owner, 2026-11-24; docs/WORKSPACE-REGROUP-PLAN.md §2): no section of its
        // own any more. Each project's moderation queues are its Moderation task; every queue
        // in one list is Administration's (admins).
        foreach (self::moderationByProject($modQueues, $opinions, $identity ? (array) ($me['grants'] ?? []) : null) as $slug => $queues) {
            $tasks[] = self::link('moderation:' . $slug, 'Moderation', route('my.project.moderation', ['project' => $slug]),
                    self::waiting($queues), icon: 'shield-check') + ['queues' => $queues];
        }

        $items = [];
        if ($signedIn)
            $items[] = self::link('dashboard', 'Feed', route('my.dashboard'), icon: 'house');
        // The central pages need a person (workspace:person and up); with identity
        // off there is none, so a parent then opens its first child instead.
        $projects = self::projects($tasks, self::projectSites($me, $quiet),
                                   is_array($counts['site_tasks'] ?? null) ? $counts['site_tasks'] : []);
        if ($projects)
            $items[] = self::parent('projects', $signedIn ? route('my.tasks') : $projects[0]['href'], $projects);
        if ($signedIn) {
            // Chat is a menu item of the Workspace (owner, 2026-10-06). The page
            // itself says whether the chat is open to this account yet (the `ai` grant).
            if (config('ask.enabled'))
                $items[] = self::link('chat', 'Chat', route('ask'), icon: 'chat-dots');
            // Everything a person sent, reports of a problem included: every signed-in person.
            $items[] = self::link('contributions', 'Contributions', route('my.contributions'), icon: 'pencil-square');
        }
        if ($mayAdmin) {
            $admin = [];
            if ($identity)
                $admin[] = self::link('people', 'People', route('admin.people'), $counts['people_waiting'] ?? null, 'waiting', 'people');
            if ($identity)
                $admin[] = self::link('access', 'Access', route('admin.access'), icon: 'person-lock');   // Admin itself is the key
            if ($identity)
                $admin[] = self::link('view-as', 'View as', route('admin.view-as'), icon: 'eye');   // App\Identity\ViewAs
            // Every moderation queue, every project, in one list (owner, 2026-11-24): admins only.
            $all = self::allModeration($everyMod, $opinions);
            $admin[] = self::link('moderation', 'Moderation', route('admin.moderation'), self::waiting($all), icon: 'shield-check')
                + ['queues' => $all];
            // The follow emails: previews, Resend tags, counts (FollowEmailsAdmin): admins only.
            $admin[] = self::link('emails', 'Emails', route('admin.emails'), icon: 'envelope');
            // How Databook is used, one section (owner, 2026-12-07; UsageAdmin): Ask, following, MCP,
            // traffic, accounts, contributions. Admins only (the routes are workspace:admin; the api checks again).
            if ($identity)
                $admin[] = self::link('usage', 'Usage', route('admin.usage'), icon: 'graph-up');
            // Which MCP tools the chat may use (#1617): every one on unless an admin switches it off.
            if ($identity && config('ask.enabled'))
                $admin[] = self::link('ask-tools', 'Ask Databook tools', route('admin.ask-tools'), icon: 'toggles');
            $items[] = self::parent('admin', $signedIn ? route('admin.home') : $admin[0]['href'], $admin);
        }
        return ['items' => $items];
    }

    /**
     * Each project's moderation queues for this person, slug => queue links (each opening the
     * queue filtered to the project, `?project=`), in the data file's project order. A queue is
     * in project P when its items can be there (WorkspaceProjects::projectsTouching) AND either
     * the api counted waiting items of it there (`by_project`: it only counts what this person
     * decides) or this person decides it there (App\Identity\Access::decides): a project's
     * Moderation shows with nothing waiting, for those who would decide it. Opinions (Digital
     * Services' contracts) carries no count. `$grants` null = identity off: every project.
     */
    private static function moderationByProject(array $queues, bool $opinions, ?array $grants): array
    {
        $access = $grants === null ? null : \App\Identity\Access::of($grants);
        $out = [];
        foreach ($queues as $q)
            foreach (WorkspaceProjects::projectsTouching($q['queue']) as $slug) {
                $by = $q['by_project'] ?? null;
                if (!(is_array($by) && isset($by[$slug])) && $access !== null && !$access->decides($q['queue'], $slug))
                    continue;
                $out[$slug][] = self::link('queue:' . $q['queue'], self::queueLabel($q['queue']),
                    route('review.queue', ['queue' => $q['queue'], 'project' => $slug]),
                    $q['awaiting'] === null || !is_array($by) ? null : (int) ($by[$slug] ?? 0), icon: 'shield-check');
            }
        if ($opinions)
            $out[WorkspaceProjects::projectOf('opinions')][] = self::link('opinions', 'Opinions', route('review.opinions'), icon: 'chat-quote');
        $ordered = [];
        foreach (array_keys(WorkspaceProjects::definitions()) as $slug)
            if (isset($out[$slug]))
                $ordered[$slug] = $out[$slug];
        return $ordered;
    }

    /** The items waiting across moderation queue links: null (shows nothing) when any one is unknown
     *  or there is none to count; Opinions carries no count and is not one of them. */
    private static function waiting(array $queues): ?int
    {
        $n = array_column(array_filter($queues, fn ($q) => $q['key'] !== 'opinions'), 'count');
        return ($n && !in_array(null, $n, true)) ? array_sum($n) : null;
    }

    /** Every moderation queue unfiltered (Administration's sitewide list), its split by project as `meta`. */
    private static function allModeration(array $queues, bool $opinions): array
    {
        $labels = WorkspaceProjects::labels();
        $out = [];
        foreach ($queues as $q) {
            $link = self::link('queue:' . $q['queue'], self::queueLabel($q['queue']),
                route('review.queue', ['queue' => $q['queue']]), $q['awaiting'], icon: 'shield-check');
            $split = [];
            foreach (is_array($q['by_project'] ?? null) ? $q['by_project'] : [] as $slug => $n)
                if ($n > 0)
                    $split[] = ($labels[$slug] ?? $slug) . ' ' . number_format($n);
            if ($split)
                $link['meta'] = implode(' · ', $split);
            $out[] = $link;
        }
        if ($opinions)
            $out[] = self::link('opinions', 'Opinions', route('review.opinions'), icon: 'chat-quote');
        return $out;
    }

    /**
     * The person's task links grouped into PROJECTS: one menu link per project with at
     * least one task open to them OR a project site they may read (owner, 2026-10-19:
     * "all project sites should appear in the Workspace list even if they don't have
     * tasks"), its tasks (every status) under `tasks` and its ACTIVE ones as its menu
     * `children`. A site with no project in the data file (civil-service-reform) is
     * listed after them, named as its site names itself.
     *
     * @param  array  $sites  slug => ['name', 'tagline'] from self::projectSites()
     */
    private static function projects(array $tasks, array $sites = [], array $siteTasks = []): array
    {
        $byKey = [];
        foreach ($tasks as $t)
            $byKey[$t['key']] = $t;
        $claimed = [];
        $out = [];
        $unassigned = WorkspaceProjects::unassigned();
        $defs = WorkspaceProjects::definitions();
        foreach ($sites as $slug => $site)
            if (!isset($defs[$slug]))
                $defs[$slug] = [$site['name'], 'window', $site['tagline'], []];
        // ⚠ Every project's keys, BEFORE the loop: a task of a project listed after the
        // unassigned one (Improve Databook AI after Databook Ops) is claimed, not dumped there.
        foreach ($defs as $slug => [, , , $taskDefs]) {
            foreach ($taskDefs as $d)
                $claimed[] = $d['key'];
            $claimed[] = 'moderation:' . $slug;     // each project's own Moderation (moderationByProject)
        }
        foreach ($defs as $slug => [$label, $icon, $intro, $taskDefs]) {
            $rows = [];
            foreach ($taskDefs as $d) {
                $task = $byKey[$d['key']] ?? null;
                if (!$task)
                    continue;                       // not open to this person
                if (isset($d['label']))
                    $task['label'] = $d['label'];
                // ⚠ "done" is authored, but a queue can fill again (org-matching: each crosswalk
                // rebuild can surface a new candidate). Work waiting is never hidden behind the
                // Done tab: a done task with items waiting is shown active until they are gone.
                $status = $d['status'] === 'done' && is_int($task['count'] ?? null) && $task['count'] > 0
                    ? 'active' : $d['status'];
                $rows[] = $task + ['status' => $status];
            }
            // Its Moderation task, last but for the unassigned ones and site tasks.
            if (isset($byKey['moderation:' . $slug]))
                $rows[] = $byKey['moderation:' . $slug] + ['status' => 'active'];
            if ($slug === $unassigned)
                foreach ($tasks as $t)
                    if (!in_array($t['key'], $claimed, true))
                        $rows[] = $t + ['status' => 'active'];
            // The site's tasks assigned to this person (docs/SITE-TASKS-PLAN.md PR 4): a row of
            // its own, counted in Your work, only while there are some.
            if (($siteTasks[$slug] ?? 0) > 0)
                $rows[] = self::link('site-tasks:' . $slug, 'Site tasks assigned to you',
                    route('project-site.tasks', ['project' => $slug, 'mine' => 1]), $siteTasks[$slug], icon: 'check2-square')
                    + ['status' => 'active'];
            $hasSite = isset($sites[$slug]);
            if (!$rows && !$hasSite)
                continue;
            $active = array_values(array_filter($rows, fn ($r) => $r['status'] === 'active'));
            $known = array_filter(array_column($active, 'count'), 'is_int');
            $link = self::link('project:' . $slug, $label, route('my.project', ['project' => $slug]), icon: $icon);
            $link['blurb'] = $intro;
            $link['meta'] = $rows
                ? count($active) . ' active ' . (count($active) === 1 ? 'work queue' : 'work queues')
                    . ($known && array_sum($known) > 0 ? ', ' . number_format(array_sum($known)) . ' items waiting' : '')
                : 'Project, no work queues open to you';
            $out[] = $link + ['children' => $active, 'tasks' => $rows, 'intro' => $intro, 'slug' => $slug,
                              'site_only' => !$rows];
        }
        return $out;
    }

    /** Per request: the menu is built more than once on some pages. */
    private static array $sitesMemo = [];

    /**
     * The project sites this person may read, slug => ['name', 'tagline']: every live
     * PUBLIC site (GET /project-sites, which never names a private one; shared cache,
     * 60 s, a failure 15 s) plus a PRIVATE site the person is a member of through a
     * grant scoped `project:<slug>` (read as them, never cached in the shared cache).
     * ⚠ An admin holds no scoped grant, so a private site with no project in the data
     * file is not listed for them here; its page is still /my/projects/{slug}.
     * A list that could not be read lists no sites, never fails the menu. `$quiet` asks the
     * api nothing (an error page's menu): the shared cache's public sites, or none.
     * Public: the shell's Projects menu and rail read it too (SiteNav).
     */
    public static function projectSites(?array $me, bool $quiet = false): array
    {
        $memo = 'm:' . ($me['id'] ?? '-');
        if (isset(self::$sitesMemo[$memo]))
            return self::$sitesMemo[$memo];
        $public = Cache::get('workspace-nav:sites');
        if ($quiet)
            return is_array($public) ? $public : [];      // never memoised: a later call may ask
        if (!is_array($public)) {
            $public = [];
            try {
                $list = DatabookAPI::reqOCE('/project-sites', 2);
                $ok = is_array($list) && is_array($list['projects'] ?? null);
                foreach ($ok ? $list['projects'] : [] as $p)
                    if (is_string($p['project'] ?? null) && $p['project'] !== '')
                        $public[$p['project']] = ['name' => (string) ($p['name'] ?? $p['project']),
                                                  'tagline' => (string) ($p['tagline'] ?? '')];
                Cache::put('workspace-nav:sites', $public, $ok ? self::TTL : self::FAIL_TTL);
            } catch (Throwable $e) {
                Log::warning('workspace nav: project sites unreadable: ' . $e->getMessage());
            }
        }
        $out = $public;
        foreach ((array) ($me['grants'] ?? []) as $g) {
            $slug = WorkspaceProjects::scopeProject($g['scope'] ?? null);
            if (!$slug || isset($out[$slug]) || WorkspaceProjects::isProject($slug))
                continue;
            $live = DatabookAPI::siteReq('/project-sites/' . rawurlencode($slug), 2);
            $proj = is_array($live) && isset($live['manifest']['docs']) ? ($live['manifest']['project'] ?? []) : null;
            if (is_array($proj))
                $out[$slug] = ['name' => (string) ($proj['name'] ?? $slug), 'tagline' => (string) ($proj['tagline'] ?? '')];
        }
        return self::$sitesMemo[$memo] = $out;
    }

    /**
     * The keys from the top of the menu down to `$active` (a parent, a project or a
     * task), or []: the menu opens exactly these.
     */
    public static function trail(array $nav, string $active): array
    {
        $find = function (array $items, array $path) use (&$find, $active) {
            foreach ($items as $item) {
                $here = [...$path, $item['key']];
                if ($item['key'] === $active)
                    return $here;
                // A project's done tasks are not in the menu, but their pages are in it.
                $hit = $find($item['tasks'] ?? $item['children'] ?? [], $here);
                if ($hit)
                    return $hit;
            }
            return [];
        };
        return $find($nav['items'], []);
    }

    /** The top-level parent whose section `$active` is in, or null. */
    public static function openParent(array $nav, string $active): ?string
    {
        $trail = self::trail($nav, $active);
        if (!$trail)
            return null;
        // a page in a section, or a section's own central page; never a plain top-level link
        return (count($trail) > 1 || isset(self::HUBS[$trail[0]])) ? $trail[0] : null;
    }

    /**
     * The TAB ROW of the section a Workspace page is in (owner, 2026-11-24;
     * docs/WORKSPACE-REGROUP-PLAN.md §5): its sibling pages, from THIS menu model, so the tabs
     * and the menu can never list different pages. null on a page in no section (Dashboard, an
     * account page, Projects' own index).
     *   - a project: Your work, then each task open to this person (the active ones, and the
     *     current page's own if it is done), then Manage site for its Managers;
     *   - Administration: its home, then each of its pages.
     * `$active` is the page's section key as <x-db.workspace> resolves it (a task key, a
     * `project:<slug>`, a project slug for Manage site, a hub key).
     *
     * @return array{label: string, tabs: list<array{key: string, label: string, href: string, count: ?int, current: bool}>}|null
     */
    public static function tabs(array $nav, string $active, ?array $me = null): ?array
    {
        if ($active === 'opinions')                     // listed in its project's Moderation
            $active = 'moderation:' . WorkspaceProjects::projectOf('opinions');
        $site = WorkspaceProjects::isProject($active) ? $active : null;     // Manage site
        $trail = self::trail($nav, $site !== null ? 'project:' . $site : $active);
        $tab = fn (array $l, bool $on, ?string $label = null) => ['key' => $l['key'], 'label' => $label ?? $l['label'],
            'href' => $l['href'], 'count' => $l['count'] ?? null, 'current' => $on];
        if (($trail[0] ?? null) === 'admin') {
            $admin = self::hub($nav, 'admin');
            $tabs = [['key' => 'admin', 'label' => 'Admin home', 'href' => $admin['href'], 'count' => null, 'current' => $active === 'admin']];
            foreach ($admin['children'] as $c)
                $tabs[] = $tab($c, $c['key'] === $active);
            return ['label' => $admin['label'], 'tabs' => $tabs, 'section' => 'admin'];
        }
        if (($trail[0] ?? null) !== 'projects' || count($trail) < 2)
            return null;
        // Manage site's pages draw their own one row of tabs, under a trail back to the project's Your work
        // (workspace/site/_head): no project row over them, so a manager sees one navigation row, not two
        // (design review 2026-12-03, m19).
        if ($site !== null)
            return null;
        $project = self::project($nav, substr($trail[1], strlen('project:')));
        if (!$project)
            return null;
        $tabs = [$tab($project, $site === null && count($trail) === 2, 'Your work')];
        $listed = array_column($project['children'], 'key');
        foreach ($project['tasks'] as $t)
            if (in_array($t['key'], $listed, true) || $t['key'] === ($trail[2] ?? null))
                $tabs[] = $tab($t, $t['key'] === ($trail[2] ?? null));
        if ($me && WorkspaceProjects::manager($me, $project['slug']))
            $tabs[] = ['key' => $project['slug'], 'label' => 'Manage site', 'count' => null, 'current' => $site !== null,
                       'href' => route('my.project.site.home', ['project' => $project['slug']])];
        return ['label' => $project['label'], 'tabs' => $tabs, 'section' => 'project'];
    }

    /** One project, for its page; null when none of its tasks is open to this person. */
    public static function project(array $nav, string $slug): ?array
    {
        $hub = self::hub($nav, 'projects');
        foreach ($hub['children'] ?? [] as $p)
            if (($p['slug'] ?? null) === $slug)
                return $p;
        return null;
    }

    /** Every link in the menu, top level and children, by key (e.g. for a count the menu already read). */
    public static function links(array $nav): array
    {
        $out = [];
        foreach ($nav['items'] as $item) {
            $out[$item['key']] = $item;
            foreach ($item['children'] ?? [] as $child) {
                $out[$child['key']] = $child;
                foreach ([...($child['tasks'] ?? []), ...($child['children'] ?? [])] as $task)
                    $out[$task['key']] = $task;
            }
        }
        return $out;
    }

    /** One parent of the menu (with its children), for its central page; null when this person has none. */
    public static function hub(array $nav, string $key): ?array
    {
        foreach ($nav['items'] as $item)
            if ($item['key'] === $key && isset($item['children']))
                return $item;
        return null;
    }

    /** Drop this person's cached counts (after a review, Vendor HQ or grant decision). */
    public static function forget(?array $me): void
    {
        if ($me && isset($me['id']))
            Cache::forget(self::key($me));
    }

    /** Queue names as people read them; anything new falls back to its slug, sentence-cased. */
    private const QUEUE_LABELS = [
        'nycha-vendors' => 'NYCHA vendors',
        'program-names' => 'Program names',
        'org-vendors' => 'Org vendors',
        'org-matching' => 'Organization matching',
        'org-names' => 'Organization names',
        'license-replacements' => 'License replacements',
        'tech-scope-cases' => 'Technology scope cases',
        'publisher-cases' => 'Publisher cases',
        'assessment-rehome' => 'Assessments to re-home',
        'ai-coding' => 'AI-coding assessments',
        'contract-annotations' => 'Contract notes',
        'site-comments' => 'Project comments',
        'page-reports' => 'Reports of a problem',
        'exam-no-list' => 'Exam windows with no list',
        'title-no-spec' => 'Titles with no specification',
        'title-ladder' => 'Promotion lines to read',
        'exam-notices' => 'Exam notices to confirm',
    ];

    public static function queueLabel(string $queue): string
    {
        return self::QUEUE_LABELS[$queue] ?? ucfirst(str_replace('-', ' ', $queue));
    }

    /** `icon` is a Bootstrap Icons name (bi-*): the collapsed menu shows only it. */
    private static function link(string $key, string $label, string $href, ?int $count = null, string $unit = '',
                                 string $icon = 'circle'): array
    {
        $blurb = self::BLURBS[$key] ?? (str_starts_with($key, 'queue:') ? 'Items waiting for a decision in this queue.'
            : (str_starts_with($key, 'moderation:') ? "Check what volunteers contributed to this project before it counts: its comments, reports of a problem and answers."
            : (str_starts_with($key, 'site-tasks:') ? "Tasks on this project's site assigned to you, or to a group you are in." : '')));
        return ['key' => $key, 'label' => $label, 'href' => $href, 'count' => $count, 'unit' => $unit, 'icon' => $icon,
                'blurb' => $blurb];
    }

    /** A parent: opens its central page (`$href`) and, while active, its children. */
    private static function parent(string $key, string $href, array $children): array
    {
        [$label, $icon, $intro] = self::HUBS[$key];
        return self::link($key, $label, $href, icon: $icon) + ['children' => $children, 'intro' => $intro];
    }

    /**
     * ⚠ The person's GRANTS are part of the key, not only their id: a grant
     * changes which counts exist. Keyed on the id alone, a person who opened a
     * page before being made admin kept their empty, pre-grant counts for the
     * full TTL (measured in the harness, 2026-10-02).
     */
    private static function key(array $me): string
    {
        $grants = array_map(fn ($g) => [($g['role'] ?? '') , ($g['scope'] ?? '')], (array) ($me['grants'] ?? []));
        sort($grants);
        return 'workspace-nav:v5:person:' . $me['id'] . ':' . substr(sha1(json_encode([$me['roles'] ?? [], $grants])), 0, 12)
            . self::viewedBy($me);
    }

    /**
     * ⚠ A VIEW HAS ITS OWN CACHE ENTRY (review 2026-11-20 L29). While an admin views as a
     * person, `me` is the person's but every api call carries the ADMIN's token (App\Identity\ViewAs),
     * so the counts are the admin's ("Your work", the queues the admin's grant sees). Stored under
     * the person's own key, the person saw the admin's counts for a minute after the view.
     */
    public static function viewedBy(array $me): string
    {
        $by = $me['viewing_as']['by']['id'] ?? null;
        return $by === null ? '' : ':viewed-by:' . (int) $by;
    }

    private static function counts(array $me, bool $mayReview, bool $mayVendorHq, bool $mayAdmin): array
    {
        $key = self::key($me);
        $hit = Cache::get($key);
        if (is_array($hit))
            return $hit;
        $out = ['queues' => null, 'vendor_hq' => null, 'people_waiting' => null, 'site_tasks' => null];
        $failed = false;
        // Site tasks assigned to this person (docs/SITE-TASKS-PLAN.md PR 4), per project, each
        // through its site's one read rule (routers/site_tasks.assigned_to): Your work's count.
        [$s, $b] = DatabookAPI::adminReq('/project-sites/_tasks/mine', 'get', null, self::TIMEOUT);
        if ($s === 200 && is_array($b['projects'] ?? null))
            $out['site_tasks'] = array_map(fn ($p) => (int) ($p['count'] ?? 0), $b['projects']);
        else
            $failed = true;
        if ($mayReview) {
            [$s, $b] = DatabookAPI::adminReq('/review/queues', 'get', null, self::TIMEOUT);
            if ($s === 200 && is_array($b['queues'] ?? null))
                $out['queues'] = array_values(array_map(fn ($q) => [
                    'queue' => (string) $q['queue'],
                    'kind' => ($q['kind'] ?? 'data') === 'moderation' ? 'moderation' : 'data',
                    'awaiting' => is_int($q['awaiting'] ?? null) ? $q['awaiting'] : null,
                    // a moderation queue's waiting items per project (each project's Moderation task)
                    'by_project' => is_array($q['by_project'] ?? null)
                        ? array_map('intval', array_filter($q['by_project'], 'is_int')) : null,
                ], $b['queues']));
            else
                $failed = true;
        }
        if ($mayVendorHq) {
            [$s, $b] = DatabookAPI::adminReq('/admin/vendor-hq', 'get', null, self::TIMEOUT);
            if ($s === 200 && is_int($b['counts']['queue'] ?? null))
                $out['vendor_hq'] = $b['counts']['queue'];
            else
                $failed = true;
        }
        if ($mayAdmin) {
            try {
                // The same rule as /admin/people's "Waiting for a decision"
                // (PeopleAdmin::everyone): not disabled, and an open AI request,
                // a pending volunteer application from someone no grant settles, or an open request to
                // join a project. Signing up alone waits for nothing (D1).
                $out['people_waiting'] = (int) DB::connection('accounts')->table('person as p')
                    ->whereNull('p.disabled_at')
                    ->where(fn ($w) => $w
                        ->whereExists(fn ($q) => $q->select(DB::raw(1))->from('ai_request as r')
                            ->whereColumn('r.person_id', 'p.id')->whereNull('r.outcome'))
                        ->orWhereExists(fn ($q) => $q->select(DB::raw(1))->from('volunteer_application as v')
                            ->whereColumn('v.person_id', 'p.id')->where('v.status', 'pending')
                            ->whereNotExists(fn ($g) => \App\Identity\People::live($g->select(DB::raw(1))->from('grants as g')
                                ->whereColumn('g.person_id', 'p.id')
                                ->whereIn('g.role', \App\Http\Controllers\PeopleAdmin::SETTLES_APPLICATION), 'g')))
                        ->orWhereExists(fn ($q) => $q->select(DB::raw(1))->from('project_join_request as j')
                            ->whereColumn('j.person_id', 'p.id')->whereNull('j.outcome')))
                    ->count();
            } catch (Throwable $e) {
                Log::warning('[workspace-nav] people count unavailable: ' . $e->getMessage());
                $failed = true;
            }
        }
        Cache::put($key, $out, $failed ? self::FAIL_TTL : self::TTL);
        return $out;
    }
}
