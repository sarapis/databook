<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\WorkspaceNav;
use App\Custom\WorkspaceProjects;
use App\Http\Middleware\RequireWorkspaceRole;
use Carbon\Carbon;
use Illuminate\Http\Request;

/**
 * /my: where a signed-in person lands, BY PROJECT (owner, 2026-10-08), in this
 * order and nothing else:
 *   1. "Welcome, {first name}";
 *   2. Your projects: a card per project with a task open to them (the Workspace
 *      menu's own model, WorkspaceNav, so #708's project grants apply), their
 *      standing in it, one row per ACTIVE task with its count and a Start button,
 *      and, where they moderate, what waits for moderation there;
 *   3. Do next: three items, ranked by deadline (the api ranks them);
 *   4. Recent activity: their own last five actions, each with its status.
 * Someone with no activity yet gets one card per project with its purpose and a
 * Start button to its good first task, and no Do next or activity.
 *
 * A PURE CLIENT of the api's /review/dashboard: every count, ranking and status is
 * computed there; this only labels and links them. Task NAMES are the menu's. Any
 * part the api could not read is left out quietly, never shown as zero.
 * Since 2026-11-09 (FOLLOWING-PLAN §6a) every signed-in person first sees what changed on what
 * they follow, what they follow, and Your place; someone with no role is asked whether they want
 * to volunteer (only a yes is offered the application) instead of a "waiting" page.
 *
 * Moved off /my (owner): admin to-dos are on the Admin home (/admin); the record
 * table, the site-wide band and the separate moderation list are gone (My
 * contributions keeps every answer and contribution with its status).
 */
class MyDashboard extends Controller
{
    public const TIMEOUT = 8;
    public const DO_NEXT_CAP = 3;

    /** How a queue's waiting items are counted on its row (owner's mock). */
    private const QUEUE_UNITS = [
        'license-replacements' => 'to judge',
        'program-names' => 'to classify',
        'org-matching' => 'to confirm',
    ];

    // The project ladder (docs/ACCESS-MODEL-PLAN.md §4.2), as api/modules/mydashboard.standing names it.
    private const STANDINGS = ['project-admin' => 'Project admin', 'reviewer' => 'Manager', 'access' => 'Member'];

    private const STATUSES = ['live' => ['Live', 'success'], 'waiting' => ['Waiting for review', 'neutral'],
                              'not_accepted' => ['Not accepted', 'warning']];

    public function show(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => '/my']);
        $firstName = trim((string) strtok((string) $me['name'], ' ')) ?: (string) $me['name'];
        // Everyone signed in, approved or not (FOLLOWING-PLAN §6a, owner 2026-11-08): what changed on
        // what they follow, what they follow, Your place, and, for someone not volunteering yet,
        // whether they would like to.
        \App\Custom\SiteNav::forgetUnseen($me);
        $common = ['me' => $me, 'firstName' => $firstName, 'pagetitle' => 'Feed'] + self::following($me, $request);
        // The volunteer question waits for About Me (owner, 2026-12-01; WORKSPACE-PLAN §6): not on /my.
        if (!$me['approved'])
            return view('my.dashboard', $common + ['pending' => true, 'volunteer' => null, 'adminTodos' => []]);

        // The api answers for someone who may work the queues; a person who only
        // reviews Vendor HQ gets their projects (and counts) from the menu alone.
        $data = null;
        if (RequireWorkspaceRole::holds($me['roles'], 'volunteer')) {
            [$status, $body] = DatabookAPI::adminReq('/review/dashboard', 'get', null, self::TIMEOUT);
            $data = $status === 200 && is_array($body) && is_array($body['queues'] ?? null) ? $body : null;
        }
        $nav = WorkspaceNav::build($me);
        $links = WorkspaceNav::links($nav);
        $projects = WorkspaceNav::hub($nav, 'projects')['children'] ?? [];
        $activity = self::activity($data, $links);
        // An admin's to-dos head the right column, for admins only (owner, 2026-12-01).
        $adminTodos = in_array('admin', (array) $me['roles'], true) ? WorkspaceHub::adminTodos($nav) : [];
        $newcomer = $data !== null && $activity === [];
        return view('my.dashboard', $common + [
            'pending' => false,
            'volunteer' => null,
            'unavailable' => $data === null && RequireWorkspaceRole::holds($me['roles'], 'volunteer'),
            'newcomer' => $newcomer,
            'cards' => $newcomer ? self::starts($projects, $data, $me) : self::cards($projects, $data, $me),
            'doNext' => $newcomer ? [] : self::doNext($data, $links),
            'activity' => $activity,
            'contributionTotals' => \App\Custom\ContributionTotals::parts($data['contribution_totals'] ?? null),
            // The Workspace row's Tasks count, from its one owner (TasksCount), so the two agree.
            'tasksWaiting' => \App\Custom\TasksCount::waiting($me),
            'adminTodos' => $adminTodos,
        ]);
    }

    /** Your projects, Do next, Recent activity (and an admin's to-dos) beside the Feed, only for someone
     *  who has them: the owner chose this (option B, 2026-12-01). false = the Feed alone. */
    public const FEED_CARDS = true;

    /** The Feed's filters from a query (its own, or the Feed address the map page came from): show, from, kinds. */
    public static function feedQuery(array $q): array
    {
        return ['show' => is_string($q['show'] ?? null) ? $q['show'] : 'all',
            'from' => array_values(array_filter((array) ($q['from'] ?? []), 'is_string')),
            'kinds' => array_values(array_filter((array) ($q['kinds'] ?? []), 'is_string'))];
    }

    /**
     * /my/map, "Your feed on the map" (WORKSPACE-PLAN §2, behind the Feed map's Expand; it was /my/updates/map): the
     * Feed in the public Maps frame (<x-db.map-shell>), every update with a place as a pin, Home and its near-me
     * circle, the updates as a compact list, the selected one in the info panel. Expand passes the Feed's own address
     * as `from` (the frame's "Back to your feed"), and the map shows that feed: its filters and its page. Reads the
     * same endpoint as the Feed and marks nothing seen. Private, no-store.
     */
    public function map(Request $request)
    {
        $back = $request->query('from');
        $q = [];
        if (is_string($back) && preg_match('#^/my(\?|$)#', $back))
            parse_str((string) parse_url($back, PHP_URL_QUERY), $q);
        $page = max(1, min(\App\Custom\Feed::MAX_PAGE, (int) ($q['page'] ?? 1)));
        [$status, $body] = DatabookAPI::adminReq('/follows/mine/updates?' . http_build_query(['limit' => \App\Custom\FeedMap::MAP_MAX,
            'offset' => ($page - 1) * \App\Custom\Feed::PAGE]), 'get', null, self::TIMEOUT);
        // The follows and places too, so a feed filtered to a place (`from[]=p3`) maps what it lists.
        [$fs, $fb] = DatabookAPI::adminReq('/follows/mine', 'get', null, self::TIMEOUT);
        $follows = $fs === 200 && is_array($fb['follows'] ?? null) ? $fb['follows'] : null;
        $feed = $status === 200 && is_array($body['items'] ?? null)
            ? \App\Custom\Feed::build($body['items'], $follows, self::feedQuery($q) + ['page' => $page], null, is_numeric($body['total'] ?? null) ? (int) $body['total'] : null,
                self::places($request)) : null;
        return response()->view('my.map', ['pagetitle' => 'Your feed on the map', 'feed' => $feed,
            'map' => \App\Custom\FeedMap::of($request, $feed['items'] ?? [], true)])
            ->header('Cache-Control', 'no-store, private');
    }

    /** The person's saved places, for From's Places by place (Feed::build); none while an admin views as them (the places
     *  are private to the person: review 2026-11-14 M2). */
    private static function places(Request $request): array
    {
        $me = $request->attributes->get('me');
        return $me && !\App\Identity\ViewAs::active($request) ? \App\Identity\Places::all((int) $me['id']) : [];
    }

    /** /my/updates was the Feed's second page until 2026-12-03 (owner: "get rid of Updates"): 301 to the Feed, its
     *  follow-kind button (?kind=) carried over as the Feed's From filter. */
    public function updatesMoved(Request $request)
    {
        $kind = $request->textQuery('kind', '');
        return redirect()->to(route('my.dashboard', isset(\App\Custom\Feed::FOLLOW_LABELS[$kind]) ? ['from' => [$kind]] : []), 301);
    }

    /** /my/updates/map moved to /my/map with the Feed (2026-12-03): 301, its kind carried into the Feed address it shows. */
    public function updatesMapMoved(Request $request)
    {
        $kind = $request->textQuery('kind', '');
        $feed = route('my.dashboard', isset(\App\Custom\Feed::FOLLOW_LABELS[$kind]) ? ['from' => [$kind]] : [], false);
        return redirect()->to(route('my.map', ['from' => $feed, 'fromt' => 'your feed']), 301);
    }

    /** What changed and what they follow (routers/follows.py), Your place (App\Identity\YourPlace),
     *  and, when they follow nothing, the most-followed titles. A part the api could not read is
     *  null, which the view says, never shown as "nothing". Opening /my marks updates seen. */
    private static function following(array $me, ?Request $request = null): array
    {
        $viewing = \App\Identity\ViewAs::active();
        // A view marks nothing seen (review 2026-11-14 M1); the api skips it too, on the marker header.
        // Opening the Feed marks updates seen, but never a filter's reload of it (review 12-02: every
        // filter is a GET of /my, so "New since your last visit" was always empty by the first click),
        // nor an Older page (the first page, opened to reach it, already did).
        $page = max(1, min(\App\Custom\Feed::MAX_PAGE, (int) $request?->query('page', 1)));
        $filtering = $request !== null && ($request->query('show') !== null || $request->query('from') !== null || $request->query('kinds') !== null || $page > 1);
        [$us, $ub] = DatabookAPI::adminReq('/follows/mine/updates?' . http_build_query(['limit' => \App\Custom\Feed::PAGE,
            'offset' => ($page - 1) * \App\Custom\Feed::PAGE] + ($viewing || $filtering ? [] : ['mark_seen' => 1])), 'get', null, self::TIMEOUT);
        [$fs, $fb] = DatabookAPI::adminReq('/follows/mine', 'get', null, self::TIMEOUT);
        $follows = $fs === 200 && is_array($fb['follows'] ?? null) ? $fb['follows'] : null;
        $popular = null;
        if ($follows === []) {
            $pop = DatabookAPI::reqOCE('/oce/follows/popular?limit=5', 4);
            $popular = is_array($pop['titles'] ?? null) ? $pop['titles'] : [];
        }
        // The saved address is private to the person (YourPlace): a view never opens it (review 2026-11-14 M2).
        $place = $viewing ? null : \App\Identity\YourPlace::of((int) $me['id']);
        $feed = $us === 200 && is_array($ub['items'] ?? null) ? \App\Custom\Feed::build($ub['items'], $follows,
            self::feedQuery($request ? $request->query() : []) + ['page' => $page], null, is_numeric($ub['total'] ?? null) ? (int) $ub['total'] : null,
            $viewing ? [] : \App\Identity\Places::all((int) $me['id'])) : null;
        return [
            'placeHidden' => $viewing,
            'updates' => $us === 200 && is_array($ub['items'] ?? null) ? $ub : null,
            'feed' => $feed,
            // The small map beside the Feed (WORKSPACE-PLAN §2), for the updates shown: only when one has a place or
            // the person has a Home with a point. It was /my/updates' alone until 2026-12-03.
            'map' => $feed !== null && $request !== null ? \App\Custom\FeedMap::of($request, $feed['items']) : null,
            'follows' => $follows,
            'popular' => $popular,
            'place' => $place,
            'placeLinks' => $place ? \App\Identity\YourPlace::links($place) : [],
        ];
    }

    /** Someone with no role yet: applied (waiting), asked to be offered (apply), said no, or not asked. */
    private static function volunteerState(int $personId): string
    {
        if (VolunteerApply::forPerson($personId))
            return 'applied';
        $i = \App\Identity\VolunteerInterest::of($personId);
        return $i === null ? 'ask' : ($i ? 'interested' : 'declined');
    }

    /** POST /my/volunteer-interest: yes goes to the application; no is remembered. */
    public function volunteerInterest(Request $request)
    {
        $me = $request->attributes->get('me');
        abort_unless($me, 403);
        $yes = $request->input('interested') === 'yes';
        \App\Identity\VolunteerInterest::set((int) $me['id'], $yes);
        return $yes ? redirect()->route('my.volunteer')
            : redirect()->route('my.dashboard')->with('my_ok', 'Got it. If you change your mind, you can apply to volunteer from your account page.');
    }

    /** One card per project: standing, its active tasks, and what waits for moderation; a Manager's card links the
     *  project's Manage site and Members (Board 1; re-review 2026-12-04, N8). */
    private static function cards(array $projects, ?array $data, ?array $me = null): array
    {
        $out = [];
        foreach ($projects as $p) {
            $slug = $p['slug'];
            $proj = is_array($data['projects'][$slug] ?? null) ? $data['projects'][$slug] : [];
            // The project's Moderation task is the card's own "To moderate" line, not a task row.
            $rows = array_map(fn ($t) => self::taskRow($t, $data),
                array_values(array_filter($p['children'], fn ($t) => !str_starts_with($t['key'], 'moderation:'))));
            $moderation = null;
            if (!empty($proj['moderates'])) {
                $n = $proj['moderation'] ?? null;
                $moderation = ['href' => route('my.project.moderation', ['project' => $slug]),
                               'text' => is_int($n) ? ($n > 0 ? number_format($n) . ' waiting' : 'Nothing waiting') : null];
            }
            $out[] = ['slug' => $slug, 'label' => $p['label'], 'href' => $p['href'],
                      'standing' => self::STANDINGS[$proj['standing'] ?? ''] ?? null,
                      'manage' => self::manageLinks($me, $slug), 'rows' => $rows, 'moderation' => $moderation];
        }
        return $out;
    }

    /** One card per project for someone who has not started: its first task (its purpose stays on the project's own
     *  page: the rail names the project, Board 1; N8). */
    private static function starts(array $projects, ?array $data, ?array $me = null): array
    {
        $starts = WorkspaceProjects::starts();
        $out = [];
        foreach ($projects as $p) {
            $want = $starts[$p['slug']]['first_task'] ?? null;
            $first = null;
            foreach ($p['children'] as $t)
                if ($t['key'] === $want)
                    $first = $t;
            $first ??= $p['children'][0] ?? null;            // the good first task is not open to them
            $out[] = ['slug' => $p['slug'], 'label' => $p['label'], 'href' => $p['href'],
                      'manage' => self::manageLinks($me, $p['slug']),
                      'start' => $first ? self::taskRow($first, $data) : null];
        }
        return $out;
    }

    /** Manage site · Members, for a project's Managers only (WorkspaceProjects::manager, as Tasks decides it). */
    private static function manageLinks(?array $me, string $slug): array
    {
        if (!$me || !WorkspaceProjects::manager($me, $slug))
            return [];
        return [['label' => 'Manage site', 'href' => route('my.project.site.home', ['project' => $slug])],
                ['label' => 'Members', 'href' => route('my.project.members', ['project' => $slug])]];
    }

    /** A task's row: its name, its count in words, and where Start goes. */
    private static function taskRow(array $t, ?array $data): array
    {
        $key = $t['key'];
        $count = null;
        $start = $t['href'];
        if ($key === 'opportunities') {
            // The entries of the one list the task and the public page read (the api counts them).
            $c = $data['tasks'][$key] ?? null;
            if (is_array($c) && is_int($c['count'] ?? null))
                $count = number_format($c['count']) . ' ' . $c['unit'];
        } elseif ($key === 'assessments') {
            // The data queues the task folds (WorkspaceProjects::taskOf), summed; Start opens
            // the first item waiting in the first of them that has one.
            $parts = [];
            foreach ($data['queues'] ?? [] as $q) {
                if (WorkspaceProjects::taskOf((string) ($q['queue'] ?? '')) !== 'assessments')
                    continue;
                $parts[] = is_int($q['awaiting'] ?? null) ? $q['awaiting'] : null;
                if ($start === $t['href'] && !empty($q['next'][0]['item_id']))
                    $start = route('review.item', ['queue' => $q['queue'], 'item' => $q['next'][0]['item_id']]);
            }
            $n = $parts && !in_array(null, $parts, true) ? array_sum($parts) : $t['count'];
            if (is_int($n))
                $count = number_format($n) . ' to judge';
        } elseif (str_starts_with($key, 'queue:')) {
            $queue = substr($key, 6);
            $row = null;
            foreach ($data['queues'] ?? [] as $q)
                if (($q['queue'] ?? null) === $queue)
                    $row = $q;
            $n = is_int($row['awaiting'] ?? null) ? $row['awaiting'] : $t['count'];
            if (is_int($n))
                $count = number_format($n) . ' ' . (self::QUEUE_UNITS[$queue] ?? 'to decide');
            if (!empty($row['next'][0]['item_id']))
                $start = route('review.item', ['queue' => $queue, 'item' => $row['next'][0]['item_id']]);
        } elseif ($key === 'vendor-hq') {
            if (is_int($t['count']))
                $count = number_format($t['count']) . ' to confirm';
        } elseif (is_int($t['count'])) {
            $count = number_format($t['count']) . ' waiting';
        }
        return ['key' => $key, 'label' => $t['label'], 'count' => $count, 'start' => $start];
    }

    /** The api's ranked items, linked and captioned; only tasks open to this person. */
    private static function doNext(?array $data, array $links): array
    {
        $out = [];
        // New York's date (the deadlines are the City's); the box runs on UTC (owner, 2026-10-09).
        $today = Carbon::today('America/New_York');
        foreach (is_array($data['do_next'] ?? null) ? $data['do_next'] : [] as $i) {
            $task = $links[$i['task'] ?? ''] ?? null;
            if (!$task)
                continue;
            $href = match ($i['kind'] ?? '') {
                // An Opportunities entry: its Workspace dossier (plan §4.4).
                'opportunity' => \App\Custom\OpportunityPage::valid((string) ($i['entry_kind'] ?? ''), (string) $i['id'])
                    ? route('review.opportunity', ['kind' => $i['entry_kind'], 'id' => $i['id']]) : null,
                'queue' => route('review.item', ['queue' => $i['queue'], 'item' => $i['id']]),
                // A site task assigned to them (docs/SITE-TASKS-PLAN.md PR 4): its page on the site.
                'site_task' => preg_match('/^[a-z0-9][a-z0-9\-]*$/', (string) ($i['project'] ?? '')) && is_int($i['id'] ?? null)
                    ? route('project-site.task', ['project' => $i['project'], 'number' => $i['id']]) : null,
                default => null,
            };
            if ($href === null)
                continue;
            $when = '';
            if (!empty($i['deadline'])) {
                $d = Carbon::parse($i['deadline'], 'America/New_York');
                $days = (int) $today->diffInDays($d, false);
                $when = match ($i['deadline_kind'] ?? '') {
                    'due' => $days <= 0 ? 'due today' : ($days === 1 ? 'due tomorrow' : "due in $days days"),
                    'planned' => 'planned for ' . \App\Custom\DateText::date($d),
                    default => 'ends ' . \App\Custom\DateText::date($d),
                };
                if (!empty($i['planning']))
                    $when .= ' · planning window';
            }
            if (($i['kind'] ?? '') === 'site_task' && !empty($i['status']))
                $when = (string) $i['status'];
            $out[] = ['title' => (string) $i['title'], 'href' => $href,
                      'meta' => $task['label'] . ($when !== '' ? ' · ' . $when : ''), 'verb' => (string) ($i['verb'] ?? 'Start')];
        }
        return array_slice($out, 0, self::DO_NEXT_CAP);       // the api ranks and caps; a longer list never shows
    }

    /** The person's last actions, captioned with the task's menu name; [] when none (or none readable). */
    private static function activity(?array $data, array $links): array
    {
        $out = [];
        foreach (is_array($data['activity'] ?? null) ? $data['activity'] : [] as $a) {
            $key = (string) ($a['task'] ?? '');
            $label = $links[$key]['label'] ?? (str_starts_with($key, 'queue:') ? WorkspaceNav::queueLabel(substr($key, 6)) : '');
            $status = self::STATUSES[$a['status'] ?? ''] ?? null;
            $out[] = ['text' => (string) $a['text'],
                      'meta' => trim($label . ' · ' . \App\Custom\DateText::date($a['at']), ' ·'),
                      'status' => $status ? ['label' => $status[0], 'tone' => $status[1]] : null];
        }
        return $out;
    }
}
