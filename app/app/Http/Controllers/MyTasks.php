<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\ProjectSites;
use App\Custom\TasksCount;
use App\Custom\WorkspaceNav;
use App\Custom\WorkspaceProjects;
use App\Identity\ProjectMembership;
use Illuminate\Http\Request;

/**
 * /my/tasks, "Tasks" (docs/TASKS-PLAN.md §3; owner, 2026-12-03: "All as recommended"): everything waiting
 * on the person, across projects, in one list. It replaced My Projects and My Questions (their old
 * addresses 301 here through WorkspaceMoves).
 *
 * ⚠ A READER ONLY. Every row comes through its source's OWN per-person read, which owns who may see it:
 * - questions referred to them: `/project-sites/_my/suggested-questions` (their own address only);
 * - site tasks assigned to them: `/project-sites/_tasks/mine` (each site's one read rule, sitetasks.readable);
 * - work queues: the menu's model (WorkspaceNav, over `/review/queues` and Access.decides), ONE row per queue
 *   with its count, because queue items are assigned to no one (decision 1);
 * - for a project's Managers, its open join requests (ProjectMembership::requests, a count → Members), and its
 *   suggestions waiting for an OK or held (`/project-sites/_my/waiting-suggestions`, counts → Manage site › Questions;
 *   owner, 2026-12-03).
 * It writes nothing, holds no SQL and adds no store — test_tasks_page.py pins that. Invitations stay as they
 * are: applied at sign-in, never a task (decision 2).
 */
class MyTasks extends Controller
{
    // Design review 2026-12-03 (M10): the page opens on what waits on the person; "Questions you referred" is its own
    // list (the board's), apart from the questions referred to them. Board 2's rail (design review, second pass):
    // In progress is a site task being worked or in review; Done is a referred question answered, declined or
    // resolved, or a site task closed as done in the last 30 days (owner, 2026-12-04; `_tasks/closed?days=30`).
    public const SHOWS = ['waiting' => 'Waiting on you', 'progress' => 'In progress', 'open' => 'Open to anyone on the project',
                          'done' => 'Done', 'all' => 'Everything',
                          'referred' => 'Questions referred to you', 'sent' => 'Questions you referred'];
    /** The kinds a row can be, in the rail's order. */
    public const KINDS = ['question' => 'Questions', 'task' => 'Site tasks', 'suggestions' => 'Suggestions to approve',
                          'join' => 'Requests to join', 'queue' => 'Work queues'];
    /** No task carries a due date, so the board's "Soonest first" is what has waited longest; then newest, or by project. */
    public const SORTS = ['waiting' => 'Waiting longest first', 'newest' => 'Newest first', 'project' => 'By project'];

    public function show(Request $request)
    {
        $me = $request->attributes->get('me');
        $show = $request->textQuery('show', '');
        $show = isset(self::SHOWS[$show]) ? $show : '';
        $kind = $request->textQuery('kind', '');
        $kind = isset(self::KINDS[$kind]) ? $kind : '';
        $sort = $request->textQuery('sort', 'waiting');
        $sort = isset(self::SORTS[$sort]) ? $sort : 'waiting';
        $nav = WorkspaceNav::build($me);
        $projects = WorkspaceNav::hub($nav, 'projects')['children'] ?? [];
        $labels = array_column($projects, 'label', 'slug');
        $only = $request->textQuery('project', '');
        $only = isset($labels[$only]) ? $only : '';

        $built = self::rows($me, $nav);
        TasksCount::put($me, $built['waiting']);
        ['rows' => $rows, 'questions' => $questions, 'referrals' => $referrals] = $built;
        // A row is in a list by whom it waits on; Open also holds every row open to anyone (a queue waiting on you too).
        $listed = fn (array $r, string $show) => $show === 'all' ? $r['who'] !== 'done'
            : ($show === 'open' ? $r['who'] === 'open' || !empty($r['open']) : $r['who'] === $show);
        $in = fn (string $show) => count(array_filter($rows, fn ($r) => $listed($r, $show)));
        // Everything is what is still to do; Done is its own list.
        $counts = ['waiting' => $in('waiting'), 'progress' => $in('progress'), 'open' => $in('open'), 'done' => $in('done'),
                   'all' => $in('all'),
                   'referred' => is_array($questions) ? count($questions) : null,
                   'sent' => is_array($referrals) ? count($referrals) : null];
        // Opens on what waits on the person; with nothing waiting, on everything (the board's default, M10).
        if ($show === '')
            $show = $counts['waiting'] > 0 || $counts['all'] === 0 ? 'waiting' : 'all';
        $inShow = array_values(array_filter($rows, fn ($r) => $listed($r, $show) && ($only === '' || $r['project'] === $only)));
        // The rail's Kinds: only those this list holds, each with its count.
        $kinds = [];
        foreach (self::KINDS as $k => $l)
            if ($n = count(array_filter($inShow, fn ($r) => $r['type'] === $k)))
                $kinds[$k] = [$l, $n];
        $shown = self::sorted(array_values(array_filter($inShow, fn ($r) => $kind === '' || $r['type'] === $kind)), $sort);
        return response()->view('my.tasks', [
            'pagetitle' => 'Tasks', 'show' => $show, 'only' => $only, 'labels' => $labels, 'rows' => $shown,
            'kind' => $kind, 'kinds' => $kinds, 'sort' => $sort,
            'counts' => $counts, 'questions' => $questions, 'referrals' => $referrals,
            'unread' => $built['unread'], 'doneUnread' => $built['doneUnread'], 'projects' => $projects, 'me' => $me,
        ])->header('Cache-Control', 'no-store, private');
    }


    /**
     * Every row, and whether a read failed: the page's list and the count beside "Tasks" (TasksCount) are this one
     * computation, so the two never disagree. `$count` skips the reads only the page shows (the questions they
     * referred, and Done's closed site tasks).
     */
    public static function rows(?array $me, array $nav, bool $count = false): array
    {
        $projects = WorkspaceNav::hub($nav, 'projects')['children'] ?? [];
        $labels = array_column($projects, 'label', 'slug');
        // The count rides on every Workspace page: its reads get the menu's short timeout, the page's its own.
        $timeout = $count ? WorkspaceNav::TIMEOUT : 10;
        [$questions, $referrals] = $count ? [self::referred($timeout, false)[0], null] : self::referred($timeout);
        $rows = [];
        // Questions referred to them: still open is waiting on them; answered, declined or resolved is done.
        foreach ($questions ?? [] as $q) {
            $done = ($q['status'] ?? 'open') !== 'open' || !empty($q['resolution']);
            $rows[] = ['who' => $done ? 'done' : 'waiting', 'type' => 'question', 'kind' => 'Answer a question · Q' . (int) $q['number'],
                       'project' => (string) $q['project'], 'site' => $q['site'] ?? ($labels[$q['project']] ?? $q['project']),
                       'label' => self::questionText($q), 'why' => $done ? self::doneLine($q) : self::referredLine($q),
                       'date' => $q['sent_at'] ?? null, 'href' => $q['url'], 'action' => $done ? 'See it' : 'Answer'];
        }
        // Site tasks assigned to them or a group they are in: an open one waits on them, one being worked or in
        // review is in progress.
        [$ts, $tb] = DatabookAPI::adminReq('/project-sites/_tasks/mine', 'get', null, $timeout);
        $tasksRead = $ts === 200 && is_array($tb['projects'] ?? null);
        foreach ($tasksRead ? $tb['projects'] : [] as $slug => $p)
            foreach ((array) ($p['tasks'] ?? []) as $t)
                if (is_array($t) && isset($t['number'])) {
                    $working = in_array($t['status'] ?? '', ['in_progress', 'review'], true);
                    $rows[] = ['who' => $working ? 'progress' : 'waiting', 'type' => 'task', 'kind' => 'Task · ' . ($t['ref'] ?? 'T' . (int) $t['number']),
                               'project' => (string) $slug, 'site' => $labels[$slug] ?? ($t['site'] ?? $slug), 'label' => (string) ($t['title'] ?? ''),
                               'why' => implode(' · ', array_filter([
                                   ($t['assignee']['kind'] ?? '') === 'group' ? 'Assigned to ' . ($t['assignee']['name'] ?? 'your group') : 'Assigned to you',
                                   $t['status_label'] ?? null,
                                   !empty($t['updated_at']) ? 'updated ' . \Illuminate\Support\Carbon::parse($t['updated_at'])->diffForHumans() : null])),
                               'date' => $t['updated_at'] ?? null,
                               'href' => route('project-site.task', ['project' => $slug, 'number' => (int) $t['number']]), 'action' => 'Open'];
                }
        // Site tasks closed as done in the last 30 days (owner, 2026-12-04): Done lists them, through
        // `_tasks/closed` (the open read's one rule). Only the page reads them; the count needs what is still to do.
        $closedRead = true;
        if (!$count) {
            [$cs, $cb] = DatabookAPI::adminReq('/project-sites/_tasks/closed?days=30', 'get', null, $timeout);
            $closedRead = $cs === 200 && is_array($cb['projects'] ?? null);
            foreach ($closedRead ? $cb['projects'] : [] as $slug => $p)
                foreach ((array) ($p['tasks'] ?? []) as $t)
                    if (is_array($t) && isset($t['number']))
                        $rows[] = ['who' => 'done', 'type' => 'task', 'kind' => 'Task · ' . ($t['ref'] ?? 'T' . (int) $t['number']),
                                   'project' => (string) $slug, 'site' => $labels[$slug] ?? ($t['site'] ?? $slug), 'label' => (string) ($t['title'] ?? ''),
                                   'why' => implode(' · ', array_filter([
                                       ($t['assignee']['kind'] ?? '') === 'group' ? 'Assigned to ' . ($t['assignee']['name'] ?? 'your group') : 'Assigned to you',
                                       !empty($t['closed_at']) ? 'done ' . \Illuminate\Support\Carbon::parse($t['closed_at'])->diffForHumans() : 'Done'])),
                                   'date' => $t['closed_at'] ?? null,
                                   'href' => route('project-site.task', ['project' => $slug, 'number' => (int) $t['number']]), 'action' => 'See it'];
        }
        // Suggestions waiting on a project's Managers (a City address needing an OK) or held: the api answers only for
        // the projects this person manages.
        [$ws, $wb] = DatabookAPI::adminReq('/project-sites/_my/waiting-suggestions', 'get', null, $timeout);
        $waitingRead = $ws === 200 && is_array($wb['projects'] ?? null);
        foreach ($waitingRead ? $wb['projects'] : [] as $slug => $c) {
            $q = (int) ($c['queued'] ?? 0);
            $h = (int) ($c['held'] ?? 0);
            if ($q + $h === 0)
                continue;
            $parts = array_filter([$q ? $q . ' ' . ($q === 1 ? 'suggestion needs' : 'suggestions need') . ' your OK' : null,
                                   $h ? $h . ' ' . ($h === 1 ? 'suggestion' : 'suggestions') . ' held' : null]);
            $rows[] = ['who' => 'waiting', 'type' => 'suggestions', 'kind' => 'Suggestions', 'project' => (string) $slug, 'site' => $labels[$slug] ?? $slug,
                       'label' => implode(' · ', $parts), 'why' => 'You manage this project', 'date' => null,
                       'href' => route('my.project.site', ['project' => $slug, 'tab' => 'questions']) . '#suggestions',
                       'action' => 'Review', 'count' => $q + $h];
        }
        foreach ($projects as $p) {
            $slug = (string) $p['slug'];
            // Its Managers decide who joins (ProjectMembership): a count, to Members.
            if ($me && WorkspaceProjects::manager($me, $slug) && ($n = count(ProjectMembership::requests($slug))) > 0)
                $rows[] = ['who' => 'waiting', 'type' => 'join', 'kind' => 'Requests to join', 'project' => $slug, 'site' => $p['label'],
                           'label' => $n . ' ' . ($n === 1 ? 'person asks' : 'people ask') . ' to join', 'why' => 'You manage this project', 'date' => null,
                           'href' => route('my.project.members', ['project' => $slug]), 'action' => 'Decide', 'count' => $n];
            // One row per work queue (decision 1), as the menu has it; its own site-task row is listed above, task by task.
            // A queue with nothing waiting is not a task (design review M10). One with items waiting is the person's to
            // work, so it waits on them (Board 2 lists "Work queue · Opportunities" under Waiting on you) and is also
            // open to anyone on the project who decides it, since no item is assigned; one whose count is unknown is
            // only open (re-review N10).
            foreach ($p['children'] ?? [] as $task)
                if (!str_starts_with((string) $task['key'], 'site-tasks:') && ($task['count'] ?? null) !== 0) {
                    $n = is_int($task['count'] ?? null) ? $task['count'] : null;
                    $rows[] = ['who' => $n ? 'waiting' : 'open', 'open' => true, 'type' => 'queue', 'kind' => 'Work queue', 'project' => $slug,
                               'site' => $p['label'], 'label' => $task['label'],
                               'why' => $n ? number_format($n) . ' waiting · open to anyone on the project who decides it' : 'Open to anyone on the project',
                               'date' => null, 'href' => $task['href'], 'action' => 'Open the queue', 'count' => $n];
                }
        }
        $waiting = count(array_filter($rows, fn ($r) => $r['who'] === 'waiting'));
        // What waits on them is known only if every read it counts answered. Done's own read failing is said on Done.
        $known = $tasksRead && $waitingRead && $questions !== null;
        return ['rows' => $rows, 'questions' => $questions, 'referrals' => $referrals,
                'unread' => !$known, 'doneUnread' => !$closedRead, 'waiting' => $known ? $waiting : null];
    }

    /** Rows in the chosen order; a row with no date (a count, a queue) keeps its place, after the dated ones. */
    public static function sorted(array $rows, string $sort): array
    {
        foreach ($rows as $i => &$r)
            $r['_i'] = $i;
        unset($r);
        $ts = fn ($r) => !empty($r['date']) ? strtotime((string) $r['date']) : null;
        usort($rows, function ($a, $b) use ($sort, $ts) {
            if ($sort === 'project' && ($c = strnatcasecmp((string) $a['site'], (string) $b['site'])) !== 0)
                return $c;
            [$x, $y] = [$ts($a), $ts($b)];
            if ($sort !== 'project' && $x !== $y) {
                if ($x === null || $y === null)
                    return $x === null ? 1 : -1;
                return $sort === 'newest' ? $y <=> $x : $x <=> $y;
            }
            return $a['_i'] <=> $b['_i'];
        });
        return array_map(function ($r) { unset($r['_i']); return $r; }, $rows);
    }

    /** Where a done question stands: resolved, answered or declined, and its answers. */
    public static function doneLine(array $q): string
    {
        $n = (int) ($q['answers'] ?? 0);
        return implode(' · ', array_filter([
            !empty($q['resolution']) ? 'Resolved' : null,
            ($q['status'] ?? '') === 'answered' ? 'You answered' : (($q['status'] ?? '') === 'declined' ? 'You said not for you' : null),
            $n === 1 ? '1 answer' : $n . ' answers',
        ]));
    }

    /** A question as its text, never its number alone: the public page's own words, tags stripped, one line. */
    public static function questionText(array $q): string
    {
        $t = trim(preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags((string) ($q['html'] ?? '')), ENT_QUOTES | ENT_HTML5, 'UTF-8')));
        return $t !== '' ? \Illuminate\Support\Str::limit($t, 160, '…') : 'Question ' . (int) ($q['number'] ?? 0);
    }

    /** The api's words for a referrer who chose not to be named (site_questions.py): never a name to print. */
    public const UNNAMED = ['a Databook User', 'Someone we asked', 'Someone we asked first'];

    /**
     * "Referred to you by Ana, who thought you'd know · asked 3 days ago · 1 answer so far" (Board 2): who, when, and
     * where the question stands. A referrer who chose not to be named is "someone on the project" (re-review N9: the
     * api's "Someone we asked" read as a name), and one who passed it on is "someone the project asked".
     */
    public static function referredLine(array $q): string
    {
        $r = $q['referrers'][0] ?? [];
        $by = trim((string) ($r['by'] ?? ''));
        $by = $by !== '' && !in_array($by, self::UNNAMED, true) ? $by : null;
        $n = (int) ($q['answers'] ?? 0);
        return implode(' · ', array_filter([
            (!empty($r['passed_on']) ? 'Passed on to you by ' . ($by ?? 'someone the project asked')
                                     : 'Referred to you by ' . ($by ?? 'someone on the project')) . ", who thought you'd know",
            !empty($q['sent_at']) ? 'asked ' . \Illuminate\Support\Carbon::parse($q['sent_at'])->diffForHumans() : null,
            $n === 1 ? '1 answer so far' : $n . ' answers so far',
        ]));
    }

    /** A project's role as the access model names it (App\Identity\Access): Project admin, Manager or Member. */
    public static function role(?array $me, string $project): ?string
    {
        if ($me === null)
            return null;
        $a = \App\Identity\Access::of($me['grants'] ?? null);
        return $a->projectAdmin($project) ? 'Project admin' : ($a->manager($project) ? 'Manager' : ($a->member($project) ? 'Member' : null));
    }

    /** The questions referred to this person and the people they suggested: was My Questions (owner, 2026-11-16). */
    private static function referred(int $timeout, bool $sent = true): array
    {
        [$status, $body] = DatabookAPI::adminReq('/project-sites/_my/suggested-questions', 'get', null, $timeout);
        $questions = null;
        if ($status === 200 && is_array($body['questions'] ?? null)) {
            $questions = [];
            foreach ($body['questions'] as $q) {
                if (!is_array($q) || !isset($q['project'], $q['number']))
                    continue;
                $q['url'] = ProjectSites::url(rawurlencode((string) $q['project']), 'questions/' . (int) $q['number']);
                $q['referrers'] = array_values(array_filter((array) ($q['referrers'] ?? []), 'is_array'));
                $q['moves'] = array_values(array_filter((array) ($q['moves'] ?? []), 'is_array'));
                $questions[] = $q;
            }
        }
        if (!$sent)
            return [$questions, null];
        // Whom they suggested, for which question, and whether it led to a published answer; nothing else.
        [$rs, $rb] = DatabookAPI::adminReq('/project-sites/_my/referrals', 'get', null, $timeout);
        $referrals = null;
        if ($rs === 200 && is_array($rb['referrals'] ?? null)) {
            $referrals = [];
            foreach ($rb['referrals'] as $r) {
                if (!is_array($r) || !isset($r['project'], $r['number']))
                    continue;
                $r['url'] = ProjectSites::url(rawurlencode((string) $r['project']), 'questions/' . (int) $r['number'])
                    . (!empty($r['answer_id']) ? '#c' . (int) $r['answer_id'] : '');
                $referrals[] = $r;
            }
        }
        return [$questions, $referrals];
    }
}
