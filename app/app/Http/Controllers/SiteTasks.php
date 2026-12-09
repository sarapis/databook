<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * A project site's Tasks (docs/SITE-TASKS-PLAN.md PR 2): the list, one task, and a new task,
 * in the site's own frame. A PURE CONSUMER of the api (routers/site_tasks.py), which holds
 * the one read rule and the one write path: this decides only what to OFFER (a form to a
 * manager, a comment box to a member) and the api checks every read and save again.
 * Signed in only (the route's workspace:person); a site whose tasks are off is a 404; a
 * private site's non-member gets the same 404 as no site.
 */
class SiteTasks extends ProjectSite
{
    public const STATUS_TONES = ['idea' => 'neutral', 'open' => 'info', 'in_progress' => 'warning',
                                 'review' => 'warning', 'done' => 'success', 'dropped' => 'neutral'];

    private static function api(string $project, string $path = ''): string
    {
        return '/project-sites/' . rawurlencode($project) . '/tasks' . $path;
    }

    /** The api's answer, or the page the status means. */
    private static function read(string $uri): array
    {
        [$code, $body] = DatabookAPI::adminReq($uri, 'get', null, 10);
        abort_if($code === 401, 403);
        abort_if($code === 403, 403);
        abort_unless($code === 200 && is_array($body), $code === 404 ? 404 : 503);
        return $body;
    }

    /** Activity's Tasks rows, for ProjectSite::activity. [] when the api cannot say. */
    public static function activityRows(string $project): array
    {
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/activity'), 'get', null, 5);
        if ($code !== 200 || !is_array($body['events'] ?? null))
            return [];
        $out = [];
        foreach ($body['events'] as $e) {
            $src = $e['source'] ?? [];
            $out[] = ['type' => 'tasks', 'date' => substr((string) ($e['at'] ?? ''), 0, 10),
                      'title' => ($e['label'] ?? '') . ': ' . ($e['title'] ?? ''),
                      'href' => route('project-site.task', ['project' => $project, 'number' => (int) $e['number']]),
                      'tag' => null,
                      'meta' => $e['note'] ?? (($e['what'] ?? '') === 'made' && !empty($src['label']) ? 'From ' . $src['label'] : null)];
        }
        return $out;
    }

    /**
     * In-site notices (PR 5; docs/CONTRIBUTION-LOOP-PLAN.md §4): {assigned: n, made: [...],
     * done: [...]} for a signed-in reader of a site with tasks on, else null. `made` and
     * `done` come from the one notice store. Never fails a page: an unreadable answer is no notice.
     */
    public static function notices(array $site, string $project, ?string $question = null): ?array
    {
        if (!self::tasksOn($site) || !DatabookAPI::userToken())
            return null;
        // On a question's own page, `question` marks its resolution notice read.
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/notices') . ($question ? '?' . http_build_query(['question' => $question]) : ''),
                                               'get', null, 4);
        if ($code !== 200 || !is_array($body) || !is_int($body['assigned'] ?? null))
            return null;
        return ['assigned' => $body['assigned'], 'made' => is_array($body['made'] ?? null) ? $body['made'] : [],
                'done' => is_array($body['done'] ?? null) ? $body['done'] : [],
                // a question a task of theirs waits on was answered or resolved (QUESTIONS-ANSWER-FLOW-PLAN §4.6)
                'moved' => is_array($body['moved'] ?? null) ? array_values(array_filter($body['moved'], 'is_array')) : [],
                // a question they answered was resolved (§4.3)
                'resolved' => is_array($body['resolved'] ?? null) ? array_values(array_filter($body['resolved'], 'is_array')) : [],
                // someone they suggested answered (R3)
                'suggested' => is_array($body['suggested'] ?? null) ? array_values(array_filter($body['suggested'], 'is_array')) : []];
    }

    /**
     * The tasks each question and each answer led to (docs/CONTRIBUTION-LOOP-PLAN.md §3):
     * ['questions' => slug => [ref, ...], 'answers' => answer id => [ref, ...], 'linked' => bool].
     * A ref is a number and a status (and a title, signed in). Signed out the api gives only
     * the tasks a non-member could read, and the page links none of them (owner, 2026-11-02).
     * Empty when tasks are off or the api cannot say: never fails a page.
     */
    public static function refs(array $site, string $project): array
    {
        $none = ['questions' => [], 'answers' => [], 'waiting' => [], 'affects' => [], 'linked' => false];
        if (!self::tasksOn($site))
            return $none;
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/refs'), 'get', null, 4);
        if ($code !== 200 || !is_array($body))
            return $none;
        $clean = fn ($m) => is_array($m) ? array_filter($m, 'is_array') : [];
        // `waiting`: the tasks that wait on each question; `affects`: the public pages each question's
        // tasks will change (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §4.1–4.2; the api allows each page).
        return ['questions' => $clean($body['questions'] ?? null), 'answers' => $clean($body['answers'] ?? null),
                'waiting' => $clean($body['waiting'] ?? null), 'affects' => $clean($body['affects'] ?? null),
                'linked' => ($body['signed_in'] ?? false) === true && DatabookAPI::userToken() !== null];
    }

    /** A path on this site (the api's `href`s are relative to the site's root). */
    public static function siteHref(string $project, ?string $rel): ?string
    {
        if ($rel === null || $rel === '')
            return null;
        if (str_starts_with($rel, 'https://'))
            return $rel;
        return \App\Custom\ProjectSites::url($project) . $rel;
    }

    public function index(Request $request, string $project)
    {
        $site = $this->site($project);
        abort_unless(self::tasksOn($site), 404);
        $status = $request->textQuery('status', 'active');
        $status = in_array($status, ['active', 'all', 'idea', 'open', 'in_progress', 'review', 'done', 'dropped'], true) ? $status : 'active';
        $q = array_filter(['status' => $status === 'all' ? null : $status,
                           'mine' => $request->boolean('mine') ? 'true' : null,
                           'question' => $request->textQuery('question', '') ?: null]);
        $body = self::read(self::api($project) . ($q ? '?' . http_build_query($q) : ''));
        return $this->page('tasks', $site, 'tasks', ['tasks' => $body['tasks'] ?? [], 'viewer' => $body['viewer'] ?? [],
                                                      'taskNotices' => self::notices($site, $project),
                                                      'status' => $status, 'mine' => $request->boolean('mine'),
                                                      'question' => $q['question'] ?? null], 'Tasks');
    }

    public function show(string $project, string $number)
    {
        $site = $this->site($project);
        abort_unless(self::tasksOn($site), 404);
        $n = self::number($number);
        $body = self::read(self::api($project, '/' . $n));
        $viewer = $body['viewer'] ?? [];
        $assignees = !empty($viewer['manager']) ? self::assignees($project) : null;
        $task = $body['task'];
        return $this->page('task', $site, 'tasks', ['task' => $task, 'viewer' => $viewer, 'assignees' => $assignees,
                                                     'statuses' => $body['statuses'] ?? []],
                           'T' . $task['number'] . ' ' . $task['title']);
    }

    public function create(Request $request, string $project)
    {
        $site = $this->site($project);
        abort_unless(self::tasksOn($site), 404);
        $assignees = self::assignees($project);
        abort_if($assignees === null, 403);
        $kind = $request->textQuery('source', 'request');
        return $this->page('task-new', $site, 'tasks', ['assignees' => $assignees,
                                                         'source' => in_array($kind, ['question', 'answer', 'decision', 'comment', 'request', 'external'], true) ? $kind : 'request',
                                                         'ref' => $request->textQuery('ref', '')], 'New task');
    }

    /** People and groups a task may be assigned to; null when this viewer is no manager. */
    private static function assignees(string $project): ?array
    {
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/assignees'), 'get', null, 5);
        return $code === 200 && is_array($body) ? $body : null;
    }

    private static function number(string $raw): int
    {
        abort_unless(preg_match('/^[Tt]?([1-9][0-9]{0,6})$/', $raw, $m), 404);
        return (int) $m[1];
    }

    private static function why($body, string $fallback): string
    {
        if (is_array($body) && is_string($body['detail'] ?? null))
            return $body['detail'];
        return $fallback;
    }

    private static function links(?string $raw): array
    {
        return array_values(array_filter(array_map('trim', preg_split('/[\s,]+/', (string) $raw) ?: [])));
    }

    public function store(Request $request, string $project)
    {
        [$code, $body] = DatabookAPI::adminReq(self::api($project), 'post', [
            'title' => $request->textInput('title', ''),
            'body' => $request->textInput('body', ''),
            'status' => $request->textInput('status', 'open'),
            'assignee' => $request->textInput('assignee', '') ?: null,
            'source' => ['kind' => $request->textInput('source', 'request'), 'ref' => $request->textInput('ref', '')],
            'links' => self::links($request->input('links')),
        ], 15);
        if ($code !== 200)
            return redirect()->route('project-site.task.new', ['project' => $project])
                ->with('task_error', self::why($body, 'The task was not saved. Please try again.'))->withInput();
        return redirect()->route('project-site.task', ['project' => $project, 'number' => (int) $body['task']['number']])
            ->with('task_ok', 'Task T' . (int) $body['task']['number'] . ' made.');
    }

    public function update(Request $request, string $project, string $number)
    {
        $n = self::number($number);
        $payload = ['base_updated_at' => $request->textInput('base_updated_at', '')];
        foreach (['title', 'body', 'status', 'note', 'outcome', 'outcome_url'] as $k)
            if ($request->has($k))
                $payload[$k] = $request->textInput($k);
        if ($request->has('assignee'))
            $payload['assignee'] = $request->textInput('assignee') ?: null;
        if ($add = self::links($request->input('add_links')))
            $payload['add_links'] = $add;
        if ($remove = $request->input('remove_link'))
            $payload['remove_links'] = [(string) $remove];
        if (($ref = trim($request->textInput('add_source_ref', ''))) !== '') {
            $kind = $request->textInput('add_source_kind', 'answer');
            // "A question it waits on" is a question source with the role waits_on (QUESTIONS-ANSWER-FLOW-PLAN §4.1).
            $payload['add_sources'] = [$kind === 'waits_on' ? ['kind' => 'question', 'ref' => $ref, 'role' => 'waits_on']
                                                            : ['kind' => $kind, 'ref' => $ref]];
        }
        if (ctype_digit($request->textInput('remove_source', '')))
            $payload['remove_sources'] = [['id' => (int) $request->input('remove_source')]];
        if ($request->boolean('confirm_narrow'))
            $payload['confirm_narrow'] = true;
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/' . $n), 'patch', $payload, 15);
        $back = redirect()->route('project-site.task', ['project' => $project, 'number' => $n]);
        if ($code !== 200)
            return $back->with('task_error', self::why($body, 'The change was not saved. Please try again.'))->withInput();
        return $back->with('task_ok', 'Saved.');
    }

    public function addComment(Request $request, string $project, string $number)
    {
        $n = self::number($number);
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/' . $n . '/comments'), 'post',
                                               ['body' => $request->textInput('body', '')], 10);
        $back = redirect()->to(route('project-site.task', ['project' => $project, 'number' => $n]) . '#comments');
        if ($code !== 200)
            return $back->with('task_error', self::why($body, 'Your comment was not saved. Please try again.'))->withInput();
        return $back->with('task_ok', 'Your comment is up.');
    }

    public function hideComment(string $project, string $number, string $id)
    {
        $n = self::number($number);
        abort_unless(ctype_digit($id), 404);
        [$code, $body] = DatabookAPI::adminReq(self::api($project, '/' . $n . '/comments/' . $id . '/hide'), 'post', null, 10);
        return redirect()->to(route('project-site.task', ['project' => $project, 'number' => $n]) . '#comments')
            ->with($code === 200 ? 'task_ok' : 'task_error', $code === 200 ? 'The comment is hidden.' : self::why($body, 'It was not hidden.'));
    }
}
