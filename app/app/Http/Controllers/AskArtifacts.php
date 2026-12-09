<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;
use Illuminate\Support\Str;

/**
 * The chat's saved artifacts (design study 2026-11-21, Hub f20b70c9, step A4): Save from
 * the chat, the Artifacts list (/chat/artifacts) and one artifact's page
 * (/chat/artifacts/{id}). The api (routers/ask_artifacts.py) keeps them and answers only
 * for their owner: someone else's artifact is the same 404 as a missing one.
 *
 * ⚠ Save names a conversation, a turn and an item, nothing more: the api copies the table
 * or answer from the person's own stored chat, never from what the browser sends.
 * ⚠ A table is drawn by js/db-artifact.js from its DATA (<x-db.artifact>); a document's
 * text is the model's, rendered with its HTML escaped (self::markdown).
 *
 * The page's controls change a table's view (B1); its own chat (B2b, js/ask-artifact-chat.js)
 * asks the chat service for a change through a ticket naming the artifact. Preview (C1)
 * shows the owner the shared page's template; Share (C2) makes a link to ONE pinned version
 * (the api checks it and keeps only the link's hash; the link is shown once). Every page
 * here is private and no-store; the shared page itself is SharedArtifacts.
 */
class AskArtifacts extends Controller
{
    /** An artifact id (api askartifacts.ID_PATTERN): checked before it reaches the api. */
    public const ID = '[A-Za-z0-9_-]{16}';

    private function on(): void
    {
        abort_unless(config('identity.enabled') && config('ask.enabled'), 404);
    }

    private function page($view)
    {
        return response($view)->header('Cache-Control', 'private, no-store');
    }

    /** The person's artifacts (newest first), or null when the api cannot say. */
    public static function fetchAll(): ?array
    {
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts', 'get', null, 5);
        return $s === 200 && is_array($b['artifacts'] ?? null) ? array_values(array_filter($b['artifacts'], 'is_array')) : null;
    }

    /**
     * What the chat page needs from the person's artifacts: how many there are (the list
     * column's link), what each conversation has saved (its Delete confirm says they stay),
     * and the open conversation's saved items ("turn:item" => id, so a reload still reads
     * "Saved · Open").
     */
    public static function forChat(?array $all, ?string $conversation): array
    {
        $byConv = [];
        $saved = [];
        foreach ($all ?? [] as $a) {
            $c = $a['origin_conversation'] ?? null;
            if (!is_string($c))
                continue;
            $byConv[$c] = ($byConv[$c] ?? 0) + 1;
            if ($c === $conversation && isset($a['origin_turn'], $a['origin_item']) && is_string($a['id'] ?? null))
                $saved[(int) $a['origin_turn'] . ':' . $a['origin_item']] = $a['id'];
        }
        return ['count' => $all === null ? null : count($all), 'byConversation' => $byConv, 'saved' => $saved];
    }

    /** The Delete confirm for one conversation: says how many of its artifacts stay. */
    public static function deleteConfirm(int $kept): string
    {
        $stay = $kept === 0 ? '' : ($kept === 1 ? ' Its saved artifact stays in Artifacts.'
            : " Its {$kept} saved artifacts stay in Artifacts.");
        return 'Delete this conversation and its private answers?' . $stay . ' This cannot be undone.';
    }

    /** GET /chat/artifacts[?kind=table|doc] */
    public function index(Request $request)
    {
        $this->on();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => $request->getRequestUri()]);
        $kind = in_array($request->query('kind'), ['table', 'doc'], true) ? $request->query('kind') : null;
        $all = self::fetchAll();
        $counts = ['all' => 0, 'table' => 0, 'doc' => 0];
        foreach ($all ?? [] as $a) {
            $counts['all']++;
            if (isset($counts[$a['kind'] ?? '']))
                $counts[$a['kind']]++;
        }
        $shown = $all === null ? null : array_values(array_filter($all, fn ($a) => $kind === null || ($a['kind'] ?? '') === $kind));
        return $this->page(view('ask.artifacts', [
            'me' => $me,
            'artifacts' => $shown,
            'counts' => $counts,
            'kind' => $kind,
            'pagetitle' => 'Artifacts | Ask Databook',
        ]));
    }

    /** POST /chat/artifacts {conversation_id, turn, item} (from js/ask.js): JSON back. */
    public function save(Request $request)
    {
        $this->on();
        if (!$request->attributes->get('me'))
            return response()->json(['detail' => 'Sign in to save.'], 401);
        $cid = $request->input('conversation_id');
        $turn = $request->input('turn');
        $item = $request->input('item');
        if (!is_string($cid) || !preg_match('/^[A-Za-z0-9_-]{8,64}$/', $cid)
            || !is_int($turn) || $turn < 1 || $turn > 1000000
            || !is_string($item) || !preg_match('/^[A-Za-z0-9_.:-]{1,80}$/', $item))
            return response()->json(['detail' => 'That cannot be saved.'], 422);
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts', 'post',
            ['conversation_id' => $cid, 'turn' => $turn, 'item' => $item], 15);
        $id = is_array($b) ? ($b['artifact']['id'] ?? null) : null;
        if (in_array($s, [200, 201], true) && is_string($id) && preg_match('/^' . self::ID . '$/', $id))
            return response()->json(['id' => $id, 'created' => $s === 201,
                'url' => route('ask.artifact', ['artifact' => $id])])->header('Cache-Control', 'no-store');
        // The api's own refusals pass through with their words (gone, not in this answer, the limit).
        if (in_array($s, [404, 422, 429], true) && is_string($b['detail'] ?? null))
            return response()->json(['detail' => $b['detail']], $s);
        return response()->json(['detail' => 'Could not save just now. Try again shortly.'], 503);
    }

    /** GET /chat/artifacts/{artifact}[?version=n] */
    public function show(Request $request, string $artifact)
    {
        $this->on();
        $me = $request->attributes->get('me');
        if (!$me)
            return redirect()->route('identity.signin', ['return' => $request->getRequestUri()]);
        $v = $request->query('version');
        $version = is_string($v) && preg_match('/^[1-9][0-9]{0,5}$/', $v) ? (int) $v : null;
        $data = $this->read($artifact, $version);
        return $this->page(view('ask.artifact', $this->viewData($me, $data) + ['previews' => $this->previews($artifact)]));
    }

    /**
     * GET /chat/artifacts/{artifact}/preview[?version=n] (C1): the artifact exactly as a shared
     * page would show it (the api's public_page, through layouts/shared and SharedPage's
     * headers), to its owner only. Nothing is shared.
     */
    public function preview(Request $request, string $artifact)
    {
        $this->on();
        if (!$request->attributes->get('me'))
            return redirect()->route('identity.signin', ['return' => $request->getRequestUri()]);
        $v = $request->query('version');
        $q = is_string($v) && preg_match('/^[1-9][0-9]{0,5}$/', $v) ? '?version=' . (int) $v : '';
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/preview' . $q, 'get', null, 10);
        abort_if($s === 404, 404);
        $page = $s === 200 ? \App\Custom\SharedPage::fromApi($b['page'] ?? null) : null;
        abort_unless($page, 503);
        // U14: which version this is, and which one the link's viewers see, never "nothing is shared".
        $shared = is_int($b['viewers_see'] ?? null);
        $seen = (int) ($b['viewers_see'] ?? 0);
        $bar = 'Preview of version ' . (int) ($page['version'] ?? 0) . ', as others would see it. Only you can see this preview.'
            . (($b['restricted'] ?? false) === true ? ' It holds a project\'s members-only material, so it can never get a public link.'
               : ($shared ? ($seen === (int) ($page['version'] ?? 0) ? ' Viewers of its link see this version.' : ' Viewers of its link see version ' . $seen . '.')
                          : ' It is not shared.'));
        return \App\Custom\SharedPage::respond(view('shared.artifact', [
            'page' => $page, 'bar' => $bar, 'barLink' => ['href' => route('ask.artifact', ['artifact' => $artifact]), 'text' => 'Back to your artifact'],
            'pagetitle' => 'Preview: ' . $page['title']]));
    }

    /**
     * POST /chat/artifacts/{artifact}/share {level, new_link?} (C2). A new link's key comes back
     * ONCE (the api keeps only its hash): it is shown once, on the next page, to be copied.
     */
    public function share(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        $level = in_array($request->textInput('level'), ['link', 'public'], true) ? $request->textInput('level') : null;
        if ($level === null)
            return $this->back($artifact, 'askError', 'Choose who can open the link.');
        $payload = ['level' => $level, 'new_link' => $request->textInput('new_link') === '1'];
        // E5: "Always show the newest version" (the panel sends it with each level change).
        if ($request->has('latest_set'))
            $payload['latest'] = $request->textInput('latest') === '1';
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/share', 'post', $payload, 15);
        abort_if($s === 404, 404);
        if ($s === 200) {
            $token = is_string($b['token'] ?? null) && preg_match('/^' . SharedArtifacts::TOKEN . '$/', $b['token']) ? $b['token'] : null;
            $who = $level === 'public' ? 'Anyone with the link' : 'Signed-in Databook users with the link';
            // U1: narrowing to signed-in users stops every embed (only a link for anyone can be one).
            $embedsStopped = $level === 'link' && $request->textInput('had_embeds') === '1'
                ? ' Only a link for anyone can be embedded, so the other sites no longer show it.' : '';
            $r = $this->back($artifact, 'askStatus', $token ? "Shared. $who can open it. Copy the link now: it is shown only once."
                : "$who can open it now." . $embedsStopped);
            return $token ? $r->with('shareLink', route('shared.artifact', ['token' => $token])) : $r;
        }
        if (in_array($s, [409, 422, 429], true) && is_string($b['detail'] ?? null))
            return $this->back($artifact, 'askError', $b['detail']);
        return $this->back($artifact, 'askError', 'It could not be shared just now. Try again shortly.');
    }

    /** POST /chat/artifacts/{artifact}/share/embed {origins: one site per line} (E2); empty stops it. */
    public function shareEmbed(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        $origins = array_values(array_filter(array_map('trim', preg_split('/[\r\n,]+/', (string) $request->textInput('origins', '')))));
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/share/embed', 'post', ['origins' => $origins], 15);
        abort_if($s === 404, 404);
        // U5: the link shown once on the last page comes back with the form, so the embed code
        // can carry it; only a link of this site's shape is ever shown again.
        $link = (string) $request->textInput('link', '');
        // ⚠ url() drops a trailing slash: the separator is spelled here (live check 2026-11-23: the
        // check expected …/artifactKEY, so a real link was never carried back).
        $link = preg_match('#^' . preg_quote(url('/artifact'), '#') . '/' . SharedArtifacts::TOKEN . '$#', $link) ? $link : null;
        if ($s === 200) {
            $r = $this->back($artifact, 'askStatus', $origins ? 'It can now be embedded on ' . implode(', ', $b['embed_origins'] ?? $origins) . '.'
                : 'Embedding stopped: no other site can show it.');
            return $link ? $r->with('shareLink', $link) : $r;
        }
        if ($link)
            session()->flash('shareLink', $link);
        session()->flash('embedOrigins', implode("\n", $origins));        // A10: what was typed comes back
        // A5 (re-review 2026-11-23): the error goes beside the field, in the panel that stays open.
        if (in_array($s, [409, 422], true) && is_string($b['detail'] ?? null))
            return $this->back($artifact, 'embedError', $b['detail']);
        return $this->back($artifact, 'embedError', 'It could not be saved just now. Try again shortly.');
    }

    /** POST /chat/artifacts/{artifact}/share/update: viewers see the newest version (checked again). */
    public function shareUpdate(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/share/update', 'post', null, 15);
        abort_if($s === 404, 404);
        if ($s === 200)
            return $this->back($artifact, 'askStatus', 'Viewers of the link now see version ' . (int) ($b['shared_version'] ?? 0) . '.');
        if (in_array($s, [409, 422], true) && is_string($b['detail'] ?? null))
            return $this->back($artifact, 'askError', $b['detail']);
        return $this->back($artifact, 'askError', 'It could not be updated just now. Try again shortly.');
    }

    /** POST /chat/artifacts/{artifact}/share/stop: the link is dead for good. */
    public function shareStop(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$s] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/share/stop', 'post', null, 15);
        abort_if($s === 404, 404);
        return $s === 200 ? $this->back($artifact, 'askStatus', 'Sharing stopped. The link no longer works, and never will again.')
            : $this->back($artifact, 'askError', 'Sharing could not be stopped just now. Try again shortly.');
    }

    /**
     * POST /chat/artifacts/{artifact}/previews {days, label} (C3): a preview link to the newest
     * version, shown ONCE (the api keeps only its hash).
     */
    public function createPreview(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        $days = (int) $request->textInput('days', '7');
        if (!in_array($days, [1, 7, 30], true))
            return $this->back($artifact, 'askError', 'A preview link lasts 1, 7 or 30 days.');
        $label = trim((string) $request->textInput('label', ''));
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/previews', 'post',
            ['days' => $days, 'label' => $label === '' ? null : mb_substr($label, 0, 120)], 15);
        abort_if($s === 404, 404);
        $token = $s === 200 && is_string($b['token'] ?? null) && preg_match('/^' . SharedArtifacts::TOKEN . '$/', $b['token']) ? $b['token'] : null;
        if ($token)
            return $this->back($artifact, 'askStatus', 'Preview link made. Copy it now: it is shown only once.')
                ->with('previewLink', route('shared.preview', ['token' => $token]));
        if (in_array($s, [422, 429], true) && is_string($b['detail'] ?? null))
            return $this->back($artifact, 'askError', $b['detail']);
        return $this->back($artifact, 'askError', 'The preview link could not be made just now. Try again shortly.');
    }

    /** POST /chat/artifacts/{artifact}/previews/{preview}/revoke: dead at once. */
    public function revokePreview(Request $request, string $artifact, string $preview)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$s] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/previews/' . (int) $preview . '/revoke', 'post', null, 15);
        abort_if($s === 404, 404);
        return $s === 200 ? $this->back($artifact, 'askStatus', 'Preview link revoked. It no longer works.')
            : $this->back($artifact, 'askError', 'It could not be revoked just now. Try again shortly.');
    }

    /** The artifact's preview links for its Share panel, or null when the api cannot say. */
    private function previews(string $artifact): ?array
    {
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/previews', 'get', null, 5);
        return $s === 200 && is_array($b['previews'] ?? null) ? array_values(array_filter($b['previews'], 'is_array')) : null;
    }

    /** The api's answer for one artifact, or a 404 / 503 page. */
    private function read(string $artifact, ?int $version): array
    {
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . ($version ? '?version=' . $version : ''), 'get', null, 10);
        abort_if($s === 404, 404);
        abort_unless($s === 200 && is_array($b['artifact'] ?? null) && is_array($b['version'] ?? null), 503);
        return $b;
    }

    private function viewData(array $me, array $b): array
    {
        $a = $b['artifact'];
        $content = is_array($b['version']['content'] ?? null) ? $b['version']['content'] : [];
        $isDoc = ($a['kind'] ?? '') === 'doc';
        return [
            'me' => $me,
            'artifact' => $a,
            'version' => $b['version'],
            'versions' => array_values(array_filter($b['versions'] ?? [], 'is_array')),
            'chatTitle' => is_string($b['chat_title'] ?? null) ? $b['chat_title'] : null,
            'table' => !$isDoc ? self::shownTable($content) : null,
            'tableView' => !$isDoc ? self::viewInfo($content) : null,
            'asOf' => is_string($content['as_of'] ?? null) ? $content['as_of'] : null,
            'rerunnable' => !$isDoc && ($content['rerunnable'] ?? false) === true,
            'body' => $isDoc ? self::markdown((string) ($content['body_md'] ?? '')) : null,
            'bodyMd' => $isDoc ? (string) ($content['body_md'] ?? '') : null,
            'humanEdited' => $isDoc && ($content['human_edited'] ?? false) === true,
            'draft' => null,
            'docTables' => $isDoc ? array_values(array_filter(array_map(
                fn ($t) => is_array($t) && self::shownTable($t) ? ['table' => self::shownTable($t), 'info' => self::viewInfo($t)] : null,
                is_array($content['tables'] ?? null) ? $content['tables'] : []))) : [],
            'sources' => $isDoc ? self::sources($content['sources'] ?? []) : [],
            'removed' => $isDoc ? array_values(array_filter(array_map(fn ($r) => is_array($r) ? ($r['sentence'] ?? null) : null,
                is_array($content['removed'] ?? null) ? $content['removed'] : []), 'is_string')) : [],
            // Its own chat: tables (B2b) and documents (B4).
            'chatOn' => self::mayAsk() !== false,    // U3: not for a person Ask is closed to; unknown keeps it (C5)
            'thread' => array_values(array_filter($b['thread']['turns'] ?? [], fn ($t) => is_array($t) && isset($t['question']))),
            'threadId' => is_string($b['thread']['id'] ?? null) ? $b['thread']['id'] : null,
            'pagetitle' => ($a['title'] ?? 'Artifact') . ' | Artifacts',
        ];
    }

    /**
     * The table to draw: the api's `shown` (the saved data through its view, checked again
     * by the api), or the saved data itself when there is none.
     */
    public static function shownTable(array $entry): ?array
    {
        $shown = $entry['shown']['table'] ?? null;
        if (is_array($shown))
            return $shown;
        return is_array($entry['data'] ?? null) ? $entry['data'] : null;
    }

    /**
     * What the view controls need about one table (step B1): its saved columns, the view
     * as it stands, and how many saved rows a filter leaves.
     */
    public static function viewInfo(array $entry): array
    {
        $data = is_array($entry['data'] ?? null) ? $entry['data'] : [];
        $view = is_array($entry['shown']['view'] ?? null) ? $entry['shown']['view'] : [];
        $cols = array_values(array_filter($data['columns'] ?? [], fn ($c) => is_array($c) && is_string($c['key'] ?? null)));
        return [
            'id' => is_string($data['id'] ?? null) ? $data['id'] : null,
            'columns' => $cols,
            'numeric' => array_values(array_filter($cols, fn ($c) => in_array($c['format'] ?? '', ['money', 'number'], true))),
            'view' => $view,
            'savedChart' => is_array($data['chart'] ?? null),
            'savedTitle' => (string) ($data['title'] ?? ''),
            'caption' => is_string($entry['shown']['caption'] ?? null) ? $entry['shown']['caption'] : null,
            'rowsSaved' => (int) ($entry['shown']['rows_saved'] ?? count($data['rows'] ?? [])),
            'rowsMatching' => (int) ($entry['shown']['rows_matching'] ?? count($data['rows'] ?? [])),
        ];
    }

    /**
     * POST /chat/artifacts/{artifact}/view: the page's controls (step B1, no model). The form
     * changes what it shows (title, caption, columns, sort, one filter, rows, chart); the rest
     * of the view as it stands is kept. The api validates the whole view and writes a new
     * version only if the artifact is still at the version the page showed.
     */
    public function setView(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        $base = $request->input('base_version');
        abort_unless(is_string($base) && preg_match('/^[1-9][0-9]{0,5}$/', $base), 422);
        $tableId = $request->input('table_id');
        $tableId = is_string($tableId) && preg_match('/^[A-Za-z0-9_.:-]{1,80}$/', $tableId) ? $tableId : null;
        $b = $this->read($artifact, null);
        $content = is_array($b['version']['content'] ?? null) ? $b['version']['content'] : [];
        $entry = ($b['artifact']['kind'] ?? '') === 'doc'
            ? collect($content['tables'] ?? [])->first(fn ($t) => is_array($t) && ($t['data']['id'] ?? null) === $tableId)
            : $content;
        abort_unless(is_array($entry) && is_array($entry['data'] ?? null), 404);
        $info = self::viewInfo($entry);
        $keys = array_map(fn ($c) => $c['key'], $info['columns']);
        $view = $info['view'];

        foreach (['title', 'caption'] as $f) {
            $v = trim(preg_replace('/\s+/', ' ', (string) $request->textInput($f, '')));
            if ($v === '' || ($f === 'title' && $v === $info['savedTitle']))
                unset($view[$f]);
            else
                $view[$f] = mb_substr($v, 0, $f === 'title' ? 200 : 500);
        }
        $picked = array_values(array_intersect($view['columns'] ?? $keys, (array) $request->input('cols', [])));
        foreach (array_intersect($keys, (array) $request->input('cols', [])) as $k)
            if (!in_array($k, $picked, true))
                $picked[] = $k;                  // newly shown: after the ones already in order
        if (!$picked)
            return $this->back($artifact, 'askError', 'Keep at least one column.');
        $view['columns'] = $picked;
        $sort = $request->textInput('sort', '');
        if (preg_match('/^(.+):(asc|desc)$/', $sort, $m) && in_array($m[1], $keys, true))
            $view['sort'] = ['key' => $m[1], 'dir' => $m[2]];
        else
            unset($view['sort']);
        $filters = array_values($view['filters'] ?? []);
        $fk = $request->textInput('filter_key', '');
        $fv = trim((string) $request->textInput('filter_value', ''));
        if ($fk !== '' && $fv !== '' && in_array($fk, $keys, true))
            $filters[0] = ['key' => $fk, 'op' => $request->textInput('filter_op', 'contains'), 'value' => $fv];
        else
            array_shift($filters);
        if ($filters)
            $view['filters'] = array_values($filters);
        else
            unset($view['filters']);
        $limit = $request->textInput('limit', '');
        if (preg_match('/^[1-9][0-9]?$/', $limit))
            $view['limit'] = (int) $limit;
        else
            unset($view['limit']);
        $chart = $request->textInput('chart', 'keep');
        if ($chart === 'none')
            $view['chart'] = null;
        elseif (preg_match('/^(bar|column):(.+)$/', $chart, $m) && in_array($m[2], $keys, true)) {
            $label = collect($picked)->first(fn ($k) => $k !== $m[2]
                && !in_array(collect($info['columns'])->firstWhere('key', $k)['format'] ?? '', ['money', 'number'], true));
            if (!$label)
                return $this->back($artifact, 'askError', 'A chart needs a column of names to label it: show one.');
            $view['chart'] = ['kind' => $m[1], 'label' => $label, 'value' => $m[2]];
        } else
            unset($view['chart']);

        $payload = ['base_version' => (int) $base, 'view' => (object) $view];
        if ($tableId !== null && ($b['artifact']['kind'] ?? '') === 'doc')
            $payload['table_id'] = $tableId;
        [$s, $r] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/view', 'post', $payload, 15);
        abort_if($s === 404, 404);
        if ($s === 200)
            return $this->back($artifact, 'askStatus', ($r['changed'] ?? false)
                ? 'Version ' . (int) ($r['artifact']['head_version'] ?? 0) . ': ' . (string) ($r['note'] ?? 'View changed') . '.'
                : 'Nothing changed.');
        if (in_array($s, [409, 422], true) && is_string($r['detail'] ?? null))
            return $this->back($artifact, 'askError', $r['detail']);
        return $this->back($artifact, 'askError', 'That change could not be saved just now. Try again shortly.');
    }

    /**
     * POST /chat/artifacts/{artifact}/rerun (step B3, no model): the table's recorded lookup run
     * again for today's data, as a new version. Only the version the page showed is sent; the
     * api runs the lookup, checks what comes back and refuses past 20 a day.
     */
    public function rerun(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        $base = $request->input('base_version');
        abort_unless(is_string($base) && preg_match('/^[1-9][0-9]{0,5}$/', $base), 422);
        [$s, $r] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/rerun', 'post', ['base_version' => (int) $base], 45);
        abort_if($s === 404, 404);
        if ($s === 200 && is_int($r['version'] ?? null))
            return $this->back($artifact, 'askStatus', 'Version ' . $r['version'] . ': ' . (string) ($r['note'] ?? 'Ran the lookup again') . '.');
        if (in_array($s, [409, 422, 429, 502], true) && is_string($r['detail'] ?? null))
            return $this->back($artifact, 'askError', $r['detail']);
        return $this->back($artifact, 'askError', 'The lookup could not be run again just now. Nothing was changed.');
    }

    /**
     * POST /chat/artifacts/{artifact}/text (step B5): a document's text as its owner typed it.
     * "Preview" draws the draft with the page's own renderer (HTML escaped) and saves nothing;
     * "Save" sends it to the api as a new version, marked as edited by its author.
     */
    public function text(Request $request, string $artifact)
    {
        $this->on();
        $me = $request->attributes->get('me');
        abort_unless($me, 401);
        $base = $request->input('base_version');
        $md = $request->input('body_md') ?? '';           // blank arrives as null (ConvertEmptyStringsToNull)
        abort_unless(is_string($base) && preg_match('/^[1-9][0-9]{0,5}$/', $base) && is_string($md), 422);
        $md = str_replace("\r\n", "\n", $md);
        if (trim($md) === '')
            return $this->back($artifact, 'askError', 'The text is empty.');
        if (mb_strlen($md) > 60000)
            return $this->back($artifact, 'askError', 'The text is too long: keep it under 60,000 characters.');
        if ($request->input('action') === 'preview') {
            $b = $this->read($artifact, null);
            abort_unless(($b['artifact']['kind'] ?? '') === 'doc', 404);
            $data = $this->viewData($me, $b);
            $data['body'] = self::markdown($md);
            $data['bodyMd'] = $md;
            $data['draft'] = (int) $base;
            return $this->page(view('ask.artifact', $data));
        }
        [$s, $r] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/text', 'post', ['base_version' => (int) $base, 'body_md' => $md], 15);
        abort_if($s === 404, 404);
        if ($s === 200)
            return $this->back($artifact, 'askStatus', ($r['changed'] ?? false)
                ? 'Version ' . (int) ($r['artifact']['head_version'] ?? 0) . ': your text is saved.' : 'Nothing changed.');
        // U8: on any failure the page comes back WITH the draft, never the stored text.
        $b = $this->read($artifact, null);
        abort_unless(($b['artifact']['kind'] ?? '') === 'doc', 404);
        $head = (int) ($b['artifact']['head_version'] ?? $base);
        // Re-review 2026-11-23 U1: a clash (409) means a newer version was made meanwhile. The draft is
        // kept and now rests on THAT version, so the next Save works; never "reload", which drops it.
        $why = $s === 409 ? 'Version ' . $head . ' was made while you typed. Your text is still below: saving it makes it the newest version.'
            : (in_array($s, [422], true) && is_string($r['detail'] ?? null) ? $r['detail']
               : 'Your text could not be saved just now. It is still below: try again shortly.');
        session()->now('askError', $why);
        $data = $this->viewData($me, $b);
        $data['body'] = self::markdown($md);
        $data['bodyMd'] = $md;
        $data['draft'] = $s === 409 ? $head : (int) $base;
        return $this->page(view('ask.artifact', $data + ['previews' => $this->previews($artifact)]));
    }

    /** POST /chat/artifacts/{artifact}/versions/{n}/restore: version n becomes the newest. */
    public function restore(Request $request, string $artifact, string $n)
    {
        return $this->act($artifact, 'versions/' . (int) $n . '/restore', null,
            'Version ' . (int) $n . ' restored as the newest version.', 'That version could not be restored just now. Try again shortly.');
    }

    /**
     * Is Ask Databook open to the signed-in person (the api's `ai` grant)? true, false, or
     * null when it could not be checked (re-review 2026-11-23 C5: a slow or failed check is not
     * "not open to you"). Asked once per request. Review 2026-11-22 U3: nothing is offered that
     * would then refuse them.
     */
    public static function mayAsk(): ?bool
    {
        if (!request()->attributes->get('me'))
            return false;
        if (request()->attributes->has('askAllowed'))
            return request()->attributes->get('askAllowed');
        [$s, $b] = DatabookAPI::adminReq('/ask/quota', 'get', null, 5);
        $v = $s === 200 && is_array($b) && is_bool($b['allowed'] ?? null) ? $b['allowed'] : null;
        request()->attributes->set('askAllowed', $v);
        return $v;
    }

    private function back(string $artifact, string $key, string $message)
    {
        return redirect()->route('ask.artifact', ['artifact' => $artifact])->with($key, $message);
    }

    /**
     * A document's text (the model's): Markdown with any HTML in it ESCAPED and unsafe
     * links dropped, then its citation marks [^n] as links to the numbered sources below.
     */
    public static function markdown(string $md): string
    {
        // One renderer with the shared page (App\Custom\SharedPage): escaped HTML, outside links
        // marked, citation marks only in text (review 2026-11-23 L3, L4).
        return \App\Custom\SharedPage::markdown($md, null);
    }

    /** A document's numbered sources: title, kind, and a link only when it is https. */
    public static function sources($raw): array
    {
        return \App\Custom\SharedPage::sources($raw);         // one rule (Q3)
    }

    /** GET /chat/artifacts/{artifact}/download: a document as Markdown (tables download as CSV on the page). */
    public function download(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        $b = $this->read($artifact, null);
        abort_unless(($b['artifact']['kind'] ?? '') === 'doc', 404);
        $c = $b['version']['content'];
        $text = '# ' . $b['artifact']['title'] . "\n\n" . (string) ($c['body_md'] ?? '') . "\n";
        $src = self::sources($c['sources'] ?? []);
        if ($src) {
            $text .= "\n## Sources\n\n";
            foreach ($src as $s)
                $text .= $s['n'] . '. ' . $s['title'] . ($s['link'] ? ' <' . $s['link'] . '>' : '') . "\n";
        }
        $name = trim(preg_replace('/[^a-z0-9]+/', '-', strtolower($b['artifact']['title'])), '-') ?: 'document';
        return response($text, 200, [
            'Content-Type' => 'text/markdown; charset=utf-8',
            'Content-Disposition' => 'attachment; filename="' . substr($name, 0, 60) . '.md"',
            'Cache-Control' => 'private, no-store',
            'X-Content-Type-Options' => 'nosniff',
        ]);
    }

    public function rename(Request $request, string $artifact)
    {
        $title = trim(preg_replace('/\s+/', ' ', $request->textInput('title', '')));
        abort_if($title === '', 422);
        return $this->act($artifact, 'rename', ['title' => mb_substr($title, 0, 200)],
            'Renamed.', 'That artifact could not be renamed just now. Try again shortly.');
    }

    public function copy(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$s, $b] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/copy', 'post', null, 15);
        abort_if($s === 404, 404);
        $id = is_array($b) ? ($b['artifact']['id'] ?? null) : null;
        if ($s === 201 && is_string($id) && preg_match('/^' . self::ID . '$/', $id))
            return redirect()->route('ask.artifact', ['artifact' => $id])->with('askStatus', 'This is your copy.');
        return redirect()->route('ask.artifact', ['artifact' => $artifact])
            ->with('askError', $s === 429 && is_string($b['detail'] ?? null) ? $b['detail'] : 'A copy could not be made just now. Try again shortly.');
    }

    public function delete(Request $request, string $artifact)
    {
        $this->on();
        abort_unless($request->attributes->get('me'), 401);
        [$s] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/delete', 'post', null, 15);
        abort_if($s === 404, 404);
        if ($s !== 200)
            return redirect()->route('ask.artifact', ['artifact' => $artifact])
                ->with('askError', 'That artifact could not be deleted just now. Try again shortly.');
        return redirect()->route('ask.artifacts')->with('askStatus', 'Artifact deleted.');
    }

    private function act(string $artifact, string $action, ?array $payload, string $ok, string $fail)
    {
        $this->on();
        abort_unless(request()->attributes->get('me'), 401);
        [$s] = DatabookAPI::adminReq('/ask/artifacts/' . $artifact . '/' . $action, 'post', $payload, 15);
        abort_if($s === 404, 404);
        return redirect()->route('ask.artifact', ['artifact' => $artifact])
            ->with($s === 200 ? 'askStatus' : 'askError', $s === 200 ? $ok : $fail);
    }
}
