<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;

/**
 * Ask Databook (docs/ASK-DATABOOK-PLAN.md, PR 3): the chat page, the one-time
 * ticket each question needs, and publishing one's own answer.
 *
 * The page talks to two places. This app, as the signed-in person: a ticket
 * (api routers/ask.py checks the person, the rollout role and today's quota).
 * Then the chat service directly, through nginx's `location = /chat/run`, with
 * that ticket in X-Ask-Ticket: the answer streams from there, never through
 * php-fpm (a 30-60 s stream would hold a worker per question).
 *
 * The page and the ticket 404 while identity or the chat (config/ask.php,
 * ASK_ENABLED) is off. Publishing needs identity only: a private answer outlives
 * the switch.
 */
class Ask extends Controller
{
	/**
	 * The chat page's one-line description of what it answers: ONE owner for both
	 * views (ask.show, ask.signed-out). Since #1617 (2026-12-05) the chat offers every
	 * Databook MCP tool an admin has not switched off (agent/scope.py), so the page names
	 * every area; ASK_SCOPE is retired.
	 */
	public static function lede(): string
	{
		return "Questions about New York City government: how it buys things and runs technology, its civil "
			. "service, budget, capital projects, the City Council, City Record notices, agencies and who leads "
			. "them, and buildings, schools and districts, plus open-source alternatives. Answers come from "
			. "Databook's data and the government open-source catalogue (govoss.cat), and every figure in an "
			. "answer is checked against what those sources returned.";
	}

    /**
     * GET /chat (a new conversation) and GET /chat/c/{conversation} (a saved one).
     *
     * Phase B of the Workspace redesign (owner, 2026-10-06): the chat is a page
     * of the Workspace (the shell's Chat), with the person's saved conversations
     * beside it; conversations are kept until the person deletes them. Signed
     * out, the "Sign in to ask" page stays on the public layout (owner,
     * 2026-10-05: the squirrel's link explains before it sends anyone to sign in).
     */
    public function show(Request $request, ?string $conversation = null)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        $me = $request->attributes->get('me');
        $signInHref = route('identity.signin', ['return' => $request->getRequestUri()]);
        if (!$me)
            return response(view('ask.signed-out', [
                'signInHref' => $signInHref,
                // An approved person's (volunteer tier's) limit: api routers/ask.py
                // TIER_DEFAULTS (owner, 2026-10-11); trusted people and admins get more.
                'daily' => 200,
                'pagetitle' => 'Ask Databook',
            ]))->header('Cache-Control', 'private, no-store');

        [$status, $body] = DatabookAPI::adminReq('/ask/quota', 'get', null, 5);
        $quota = $status === 200 && is_array($body) && isset($body['allowed']) ? $body : null;
        $conversations = null;
        $open = null;
        $artifacts = null;
        $rated = [];
        // The one-chat view (docs/ONE-CHAT-PLAN.md S0): Basic AI view opens /chat on the person's
        // Databook chats as ONE conversation. A chat's own page, a project chat and the review
        // dossiers' links keep the list view, which is also everyone's when the api can't say.
        $stream = null;
        if ($quota && $quota['allowed'] && $conversation === null && self::streamable($request)
            && self::aiView() === 'basic')
            $stream = self::stream();
        if ($stream !== null)
            return response(view('ask.show', self::streamPayload($request, $me, $quota, $stream, $signInHref)))
                ->header('Cache-Control', 'private, no-store');
        if ($quota && $quota['allowed']) {
            [$s, $b] = DatabookAPI::adminReq('/ask/conversations', 'get', null, 5);
            $conversations = $s === 200 && is_array($b['conversations'] ?? null) ? $b['conversations'] : null;
            // Saved artifacts (A4): the list column's link, "Saved · Open" on a reload, and
            // the Delete confirm's "its N saved artifacts stay".
            $artifacts = AskArtifacts::fetchAll();
            // Ratings (docs/ASK-FEEDBACK-PLAN.md F2): which answers of this chat the person rated.
            $rated = $conversation !== null ? AskFeedback::ratedTurns(AskFeedback::fetchMine(), $conversation) : [];
            if ($conversation !== null) {
                [$s, $b] = DatabookAPI::adminReq('/ask/conversations/' . $conversation, 'get', null, 5);
                // Someone else's conversation, or one deleted: the same 404 the api gives.
                abort_if($s === 404, 404);
                $open = $s === 200 && is_array($b['transcript'] ?? null) ? $b : false;
            }
        }
        // Project chats (docs/SITE-SHELL-AND-CHAT-PLAN.md §8 F): the projects this person may
        // chat about (the api's one list), the chats filed under each, and the rest by day.
        $projects = $quota && is_array($quota['projects'] ?? null) ? self::projects($quota['projects']) : [];
        [$plain, $byProject] = self::splitByProject($conversations ?? [], $projects);
        $start = $request->query('project');
        $view = view('ask.show', [
            'me' => $me,
            'quota' => $quota,
            'conversations' => $conversations,
            'groups' => self::groupByDay($plain),
            'byProject' => $byProject,
            'projects' => $projects,
            'startProject' => is_string($start) && isset($projects[$start]) ? $start : null,
            'open' => $open,
            'current' => $conversation,
            'arts' => AskArtifacts::forChat($artifacts, $conversation),
            'rated' => $rated,
            'agency' => self::agency($request->query('agency')),
            // From a contract's review page (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md, PR 1): the
            // question goes in the box, unsent, and the page says which contract it is about.
            'prefill' => self::prefill($request->query('q')),
            'contract' => self::contractId($request->query('contract')),
            // ...or from an upcoming solicitation's brief (PR 3a): the same, naming its EPIN.
            'solicitation' => self::epin($request->query('solicitation')),
            'reviewQuestion' => self::questionId($request->query('qid')),
            'signInHref' => $signInHref,
            'greeting' => self::greeting($me),
            'pagetitle' => ($open ? $open['title'] . ' | ' : '') . 'Ask Databook',
        ]);
        // One person's page (their quota and conversations): never stored.
        return response($view)->header('Cache-Control', 'private, no-store');
    }

    /** Basic or Advanced AI view (owner, decision 2): the api's answer, Advanced when it has none. */
    public static function aiView(): string
    {
        [$s, $b] = DatabookAPI::adminReq('/ask/view', 'get', null, 5);
        return $s === 200 && is_array($b) && ($b['view'] ?? null) === 'basic' ? 'basic' : 'advanced';
    }

    /** /chat with none of the list view's own starts: a project, a contract or solicitation dossier. */
    public static function streamable(Request $request): bool
    {
        foreach (['project', 'contract', 'solicitation', 'qid'] as $k)
            if ($request->query($k) !== null)
                return false;
        return true;
    }

    /**
     * The person's Databook topics, oldest first, each with what its chat saved and how its
     * answers were rated (each topic is its own chat underneath). null: the api did not answer,
     * so the page falls back to the list view rather than show an empty conversation.
     */
    public static function stream(): ?array
    {
        [$s, $b] = DatabookAPI::adminReq('/ask/stream', 'get', null, 5);
        if ($s !== 200 || !is_array($b['topics'] ?? null))
            return null;
        $all = AskArtifacts::fetchAll();
        $mine = AskFeedback::fetchMine();
        $topics = [];
        foreach ($b['topics'] as $t) {
            if (!is_array($t) || !is_string($t['id'] ?? null) || !preg_match('/^[A-Za-z0-9_-]{8,64}$/', $t['id']))
                continue;
            $topics[] = ['id' => $t['id'], 'title' => (string) ($t['title'] ?? ''),
                         'created_at' => (string) ($t['created_at'] ?? ''),
                         'transcript' => is_array($t['transcript'] ?? null) ? $t['transcript'] : [],
                         'saved' => (object) AskArtifacts::forChat($all, $t['id'])['saved'],
                         'rated' => (object) AskFeedback::ratedTurns($mine, $t['id'])];
        }
        return ['topics' => $topics, 'more' => !empty($b['more']), 'artifacts' => $all === null ? null : count($all)];
    }

    private static function streamPayload(Request $request, array $me, array $quota, array $stream, string $signInHref): array
    {
        return [
            'me' => $me, 'quota' => $quota, 'conversations' => null, 'groups' => [], 'byProject' => [],
            'projects' => [], 'startProject' => null, 'open' => null, 'current' => null,
            'arts' => ['count' => $stream['artifacts'], 'byConversation' => [], 'saved' => []], 'rated' => [],
            'agency' => self::agency($request->query('agency')), 'prefill' => self::prefill($request->query('q')),
            'contract' => null, 'solicitation' => null, 'reviewQuestion' => null,
            'signInHref' => $signInHref, 'greeting' => self::greeting($me),
            'stream' => $stream, 'pagetitle' => 'Ask Databook',
        ];
    }

    /** POST /chat/stream/{conversation}/join: "Same topic as before", as the person (JSON for js/ask.js). */
    public function joinTopic(Request $request, string $conversation)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        abort_unless($request->attributes->get('me'), 401);
        [$status, $body] = DatabookAPI::adminReq('/ask/stream/' . $conversation . '/join', 'post', null, 15);
        if ($status === 200)
            return response()->json(['joined_into' => $body['joined_into'] ?? null]);
        if ($status === 404)
            return response()->json(['detail' => 'That topic is no longer here.'], 404);
        if ($status === 409)
            return response()->json(['detail' => is_string($body['detail'] ?? null) ? $body['detail']
                : 'These two topics cannot be put together.'], 409);
        return response()->json(['detail' => 'That could not be done just now. Try again shortly.'], 503);
    }

    /** POST /my/account/ask/view: Basic or Advanced AI view (owner, decision 2). */
    public function setView(Request $request)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        abort_unless($request->attributes->get('me'), 401);
        $view = $request->textInput('view', '');
        abort_unless(in_array($view, ['basic', 'advanced'], true), 422);
        [$status] = DatabookAPI::adminReq('/ask/view', 'post', ['view' => $view], 10);
        return redirect(route('identity.account') . '#ai-view')->with($status === 200 ? 'account_ok' : 'account_error',
            $status === 200 ? ($view === 'basic' ? 'Ask Databook now opens as one conversation (Basic AI view).'
                                                 : 'Ask Databook now opens with your list of chats (Advanced AI view).')
                            : "Your AI view couldn't be changed just now. Try again shortly.");
    }

    /**
     * /chat and /ask/... (the chat's address until 2026-11-24): the same page under /chat, with its
     * query string. GET and HEAD are 301s; anything else is a 308, so a form or a script on a page
     * loaded before the move still reaches its handler with its method and body.
     */
    public function moved(Request $request, ?string $path = null)
    {
        $to = '/chat' . ($path !== null && $path !== '' ? '/' . $path : '');
        $query = $request->getQueryString();
        return redirect($to . ($query ? '?' . $query : ''), $request->isMethod('GET') || $request->isMethod('HEAD') ? 301 : 308);
    }

    /** POST /chat/c/{conversation}/delete: the person deletes one of their conversations. */
    public function deleteConversation(Request $request, string $conversation)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        abort_unless($request->attributes->get('me'), 401);
        [$status, $body] = DatabookAPI::adminReq('/ask/conversations/' . $conversation . '/delete', 'post', null, 15);
        abort_if($status === 404, 404);
        if ($status !== 200)
            return redirect()->route('ask.conversation', ['conversation' => $conversation])
                ->with('askError', "That conversation could not be deleted just now. Try again shortly.");
        // Its saved artifacts stay (owner, 2026-11-21): say so, with where they are.
        $kept = is_array($body) ? (int) ($body['artifacts_kept'] ?? 0) : 0;
        return redirect()->route('ask')->with('askStatus', 'Conversation deleted.'
            . ($kept === 0 ? '' : ($kept === 1 ? ' Its saved artifact stays in Artifacts.' : " Its {$kept} saved artifacts stay in Artifacts.")));
    }

    /** slug => name, from the api's list (each a plain slug: it is echoed into URLs and forms). */
    public static function projects(array $list): array
    {
        $out = [];
        foreach ($list as $p)
            if (is_array($p) && is_string($p['slug'] ?? null) && preg_match('/^[a-z0-9][a-z0-9-]{0,63}$/', $p['slug']))
                $out[$p['slug']] = (string) ($p['name'] ?? $p['slug']);
        return $out;
    }

    /**
     * [chats with no project, [['slug', 'name', 'items'], …]]: a chat is in one place
     * (owner, 2026-10-21). Projects in the person's own order, then any project they no
     * longer belong to (named by its slug), each newest first.
     */
    public static function splitByProject(array $conversations, array $projects): array
    {
        $plain = [];
        $groups = [];
        foreach ($conversations as $c) {
            $p = $c['project'] ?? null;
            if (!is_string($p) || $p === '')
                $plain[] = $c;
            else
                $groups[$p][] = $c;
        }
        $ordered = [];
        foreach (array_merge(array_keys($projects), array_keys($groups)) as $slug)
            if (isset($groups[$slug]) && !isset($ordered[$slug]))
                $ordered[$slug] = ['slug' => $slug, 'name' => $projects[$slug] ?? $slug, 'items' => $groups[$slug]];
        return [$plain, array_values($ordered)];
    }

    /** POST /chat/c/{conversation}/move (project, or empty for No project), as the person. */
    public function moveConversation(Request $request, string $conversation)
    {
        $project = $request->textInput('project', '');
        abort_unless($project === '' || preg_match('/^[a-z0-9][a-z0-9-]{0,63}$/', $project), 422);
        return $this->conversationAction($request, $conversation, 'move', ['project' => $project === '' ? null : $project],
            'Conversation moved.', "That conversation could not be moved just now. Try again shortly.");
    }

    /**
     * The chat list's menu (docs/SITE-SHELL-AND-CHAT-PLAN.md §6 D, owner 2026-10-21):
     * POST /chat/c/{conversation}/rename (title), /archive and /unarchive, as the person.
     * Each returns to the page it came from, or the chat.
     */
    public function renameConversation(Request $request, string $conversation)
    {
        $title = trim(preg_replace('/\s+/', ' ', $request->textInput('title', '')));
        abort_if($title === '', 422);
        return $this->conversationAction($request, $conversation, 'rename', ['title' => mb_substr($title, 0, 120)],
            'Conversation renamed.', "That conversation could not be renamed just now. Try again shortly.");
    }

    public function archiveConversation(Request $request, string $conversation)
    {
        // Archiving the chat you are in leaves for a new one: it is no longer in the list.
        $back = url()->previous() === route('ask.conversation', ['conversation' => $conversation]) ? route('ask') : null;
        return $this->conversationAction($request, $conversation, 'archive', null,
            'Conversation archived. Find it under Archived chats.', "That conversation could not be archived just now. Try again shortly.", $back);
    }

    public function unarchiveConversation(Request $request, string $conversation)
    {
        return $this->conversationAction($request, $conversation, 'unarchive', null,
            'Conversation back in your list.', "That conversation could not be restored just now. Try again shortly.");
    }

    private function conversationAction(Request $request, string $conversation, string $action, ?array $payload,
                                        string $ok, string $fail, ?string $to = null)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        abort_unless($request->attributes->get('me'), 401);
        [$status] = DatabookAPI::adminReq('/ask/conversations/' . $conversation . '/' . $action, 'post', $payload, 15);
        // Someone else's conversation, or one deleted: the same 404 the api gives.
        abort_if($status === 404, 404);
        $back = url()->previous();
        $to ??= str_starts_with($back, url('/chat')) ? $back : route('ask');
        return redirect($to)->with($status === 200 ? 'askStatus' : 'askError', $status === 200 ? $ok : $fail);
    }

    /** GET /chat/archived: the person's archived conversations, each with Unarchive. */
    public function archived(Request $request)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => $request->getRequestUri()]);
        [$s, $b] = DatabookAPI::adminReq('/ask/conversations?archived=1', 'get', null, 5);
        $conversations = $s === 200 && is_array($b['conversations'] ?? null) ? $b['conversations'] : null;
        return response(view('ask.archived', [
            'me' => $me,
            'conversations' => $conversations,
            'arts' => AskArtifacts::forChat($conversations === null ? null : AskArtifacts::fetchAll(), null),
            'pagetitle' => 'Archived chats',
        ]))->header('Cache-Control', 'private, no-store');
    }

    /** "Good evening, Pat": the empty chat's one line, by the time of day in New York. */
    public static function greeting(?array $me, ?\DateTimeImmutable $now = null): string
    {
        $hour = (int) ($now ?? new \DateTimeImmutable('now', new \DateTimeZone('America/New_York')))
            ->setTimezone(new \DateTimeZone('America/New_York'))->format('G');
        $part = $hour < 5 ? 'evening' : ($hour < 12 ? 'morning' : ($hour < 17 ? 'afternoon' : 'evening'));
        $name = trim((string) ($me['name'] ?? ''));
        $first = $name !== '' ? preg_split('/\s+/', $name)[0] : '';
        return 'Good ' . $part . ($first !== '' ? ', ' . $first : '');
    }

    /**
     * Conversations under Today / Yesterday / Previous 7 days / Older, by when
     * each was last used, in New York time (the day the quota uses).
     * @return list<array{label: string, items: list<array>}>
     */
    public static function groupByDay(array $conversations, ?\DateTimeImmutable $now = null): array
    {
        $tz = new \DateTimeZone('America/New_York');
        $today = ($now ?? new \DateTimeImmutable('now', $tz))->setTimezone($tz)->setTime(0, 0);
        $groups = [];
        foreach ($conversations as $c) {
            try {
                $day = (new \DateTimeImmutable((string) ($c['updated_at'] ?? '')))->setTimezone($tz)->setTime(0, 0);
                $ago = (int) $day->diff($today)->format('%r%a');
            } catch (\Exception $e) {
                $ago = 999;
            }
            $label = $ago <= 0 ? 'Today' : ($ago === 1 ? 'Yesterday' : ($ago <= 7 ? 'Previous 7 days' : 'Older'));
            $groups[$label][] = $c;
        }
        $out = [];
        foreach (['Today', 'Yesterday', 'Previous 7 days', 'Older'] as $label)
            if (isset($groups[$label]))
                $out[] = ['label' => $label, 'items' => $groups[$label]];
        return $out;
    }

    public function ticket(Request $request)
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
        if (!$request->attributes->get('me'))
            return response()->json(['code' => 'signin', 'detail' => 'Sign in to ask.'], 401);
        // A new chat's project (§8 F): passed on as asked; the api checks it is one of theirs.
        $project = $request->input('project');
        $payload = is_string($project) && preg_match('/^[a-z0-9][a-z0-9-]{0,63}$/', $project) ? ['project' => $project] : null;
        // An artifact's own chat (design study 2026-11-21, B2b): passed on as asked; the api
        // checks it is the person's own, and its charge (not the browser) picks the engine.
        $artifact = $request->input('artifact');
        if (is_string($artifact) && preg_match('/^' . AskArtifacts::ID . '$/', $artifact))
            $payload = ['artifact' => $artifact];
        // The one-chat view (S0): the question names no chat; the api picks its topic. A request,
        // like the project: the api refuses it with a project or an artifact.
        elseif ($request->boolean('fresh'))
            $payload = ['fresh' => true];
        elseif ($request->boolean('stream'))
            $payload = ['stream' => true];
        [$status, $body] = DatabookAPI::adminReq('/ask/ticket', 'post', $payload, 10);
        if ($status === 200 && is_array($body) && !empty($body['ticket']))
            return response()->json($body)->header('Cache-Control', 'no-store');
        // The api's own refusals pass through with their reason: not open to this
        // account yet (403), today's questions used up or the site's limit (429).
        if (in_array($status, [403, 404, 422, 429], true) && is_array($body) && is_string($body['detail'] ?? null))
            return response()->json([
                'code' => $body['code'] ?? ($status === 403 ? 'not_open' : 'refused'),
                'detail' => $body['detail'] ?? 'You cannot ask right now.',
            ], $status);
        return response()->json(['code' => 'unavailable',
            'detail' => "Ask Databook can't be reached right now. Try again shortly."], 503);
    }

    public function publish(Request $request, $id)
    {
        abort_unless(config('identity.enabled'), 404);
        abort_unless($request->attributes->get('me'), 401);
        [$status] = DatabookAPI::adminReq('/ask/answers/' . (int) $id . '/publish', 'post', null, 10);
        // Someone else's answer, or no such answer: the same 404 the api gives.
        abort_if($status === 404, 404);
        abort_unless($status === 200, 503);
        return redirect()->route('answers.show', ['id' => (int) $id])->with('status', 'published');
    }

    /** POST /my/account/ask/forget: delete the signed-in person's own Ask history. */
    public function forgetMine(Request $request)
    {
        abort_unless(config('identity.enabled'), 404);
        abort_unless($request->attributes->get('me'), 401);
        [$status, $body] = DatabookAPI::adminReq('/ask/forget', 'post', null, 15);
        if ($status !== 200 || !is_array($body))
            return redirect()->route('identity.account')
                ->with('account_error', "Your Ask Databook history couldn't be deleted just now. Try again shortly.");
        $n = (int) ($body['deleted'] ?? 0);
        $msg = $n === 1 ? 'Deleted 1 private Ask Databook answer.' : "Deleted {$n} private Ask Databook answers.";
        if (($c = (int) ($body['conversations'] ?? 0)) > 0)
            $msg = ($c === 1 ? 'Deleted 1 conversation' : "Deleted {$c} conversations") . ' and ' . lcfirst(substr($msg, 8));
        if (($u = (int) ($body['unlinked'] ?? 0)) > 0)
            $msg .= " {$u} published " . ($u === 1 ? 'answer stays' : 'answers stay') . ' published, no longer linked to you.';
        if (($k = (int) ($body['kept_as_evidence'] ?? 0)) > 0)
            $msg .= " {$k} " . ($k === 1 ? 'answer you saved as evidence for a contract review was' : 'answers you saved as evidence for contract reviews were') . ' kept.';
        return redirect()->route('identity.account')->with('account_ok', $msg);
    }

    /**
     * The agency a launcher came from (?agency=), for its example questions. Only a
     * plain name passes: it is echoed into the page as text and into a question.
     */
    /** A question to put in the box, unsent: plain text the textarea escapes, capped
     *  at the box's own limit. */
    public static function prefill($value): ?string
    {
        if (!is_string($value))
            return null;
        $value = trim(preg_replace('/\s+/', ' ', $value));
        return $value === '' ? null : mb_substr($value, 0, 1000);
    }

    /** A review question's id (a flag key, every-…, ai-N), or null. */
    public static function questionId($value): ?string
    {
        return is_string($value) && preg_match('/^[a-z0-9_-]{1,60}$/', $value) ? $value : null;
    }

    /** An EPIN as the solicitation brief names it, or null. */
    public static function epin($value): ?string
    {
        return is_string($value) && preg_match('/^[0-9A-Za-z]{6,20}$/', $value) ? $value : null;
    }

    /** A contract id as the review page names it, or null. */
    public static function contractId($value): ?string
    {
        return is_string($value) && preg_match('/^[A-Za-z0-9]{2,8}-[A-Za-z0-9-]{3,40}$/', $value) ? $value : null;
    }

    public static function agency($value): ?string
    {
        if (!is_string($value))
            return null;
        $value = trim(preg_replace('/\s+/', ' ', $value));
        if ($value === '' || mb_strlen($value) > 120)
            return null;
        return preg_match("/^[\\p{L}\\p{N} .,'&()\\/-]+$/u", $value) ? $value : null;
    }
}
