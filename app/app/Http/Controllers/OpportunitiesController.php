<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\OpportunityPage;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;

/**
 * Opportunities (docs/OPPORTUNITIES-PLAN.md §4.1, §5 step 3): ONE public list of upcoming
 * technology solicitations and contracts up for renewal, and one page per entry. A
 * Digital Services site artifact like the section's other pages.
 *
 * ⚠ Reads `/oce/opportunities` ONLY (the list and `/{kind}/{id}`): api/modules/
 * opportunities.py owns every rule (filters, ranking, the 1-10 rating, the link). This
 * controller forwards the reader's choices and renders; it computes nothing.
 *
 * The list opens on the soonest UPCOMING decisions (owner, 2026-10-21): a decision date
 * today or later, soonest first, renewals and solicitations both. Overdue entries (a
 * renewal pending, a planned date passed) are a filter of their own; so is the planning
 * window (decision 6 to 12 months away), no longer a view. Sorts: decision date, value,
 * opportunity rating (`sort=score`, the name shared links already carry).
 *
 * Who is viewing is decided HERE, from the session (LoadIdentity's `me`), and changes
 * only where a link points: a signed-in person's contract links open the Workspace
 * dossier (/review/opportunities/...), a signed-out reader's the public contract page.
 */
class OpportunitiesController extends Controller
{
    /** Query parameters the page accepts, and the api parameter each becomes. */
    private const FILTERS = [
        'kind' => 'kind', 'org' => 'org', 'purchase' => 'purchase_kind', 'oss' => 'has_oss',
        // The page's name for the AI-coding filter (the api's `ai_coding`).
        'build_ai' => 'ai_coding', 'value_min' => 'value_min', 'within' => 'months_max',
        'page' => 'page',
    ];
    /** When the decision falls: the page's word -> the api's `when` ('' = every entry). */
    public const WHENS = ['ahead' => 'ahead', 'planning' => 'planning_window', 'overdue' => 'overdue', 'any' => ''];
    /** The sorts: the page's word -> the api's `sort`. Decision date is the default. */
    public const SORTS = ['decision' => 'soonest', 'value' => 'value', 'score' => 'score'];
    public const WITHIN = [3, 6, 12, 24];
    public const LIMIT = 50;

    /** The reader's choices, cleaned: every filter at a value the page offers. */
    public static function choices(Request $request): array
    {
        $f = [];
        // The old views (links shared before 2026-10-21): `view=planning` was the planning
        // window, `view=score` the score sort; both land on the same entries now.
        $view = $request->textQuery('view', '');
        $when = $request->textQuery('when', $view === 'planning' ? 'planning' : '');
        $f['when'] = array_key_exists($when, self::WHENS) ? $when : 'ahead';
        $sort = $request->textQuery('sort', $view === 'score' ? 'score' : '');
        $f['sort'] = array_key_exists($sort, self::SORTS) ? $sort : 'decision';
        $kind = $request->textQuery('kind', '');
        if (in_array($kind, ['renewal', 'upcoming'], true)) $f['kind'] = $kind;
        $org = (int) $request->query('org', 0);
        if ($org > 0) $f['org'] = $org;
        $purchase = trim($request->textQuery('purchase', ''));
        if ($purchase !== '' && preg_match('/^[a-z0-9\-]{1,40}$/', $purchase)) $f['purchase'] = $purchase;
        if ($request->query('oss') === '1') $f['oss'] = '1';
        if ($request->query('build_ai') === '1') $f['build_ai'] = '1';
        $vmin = (int) $request->query('value_min', 0);
        if (in_array($vmin, [100000, 1000000, 10000000], true)) $f['value_min'] = $vmin;
        // "Within N months" narrows the decisions AHEAD; it means nothing beside overdue.
        $within = (int) $request->query('within', 0);
        if (in_array($within, self::WITHIN, true) && $f['when'] === 'ahead') $f['within'] = $within;
        $page = max(1, min(100, (int) $request->query('page', 1)));
        if ($page > 1) $f['page'] = $page;
        return $f;
    }

    /** The api query string for these choices. */
    public static function apiQuery(array $f): string
    {
        $q = ['limit' => self::LIMIT, 'sort' => self::SORTS[$f['sort'] ?? 'decision']];
        $when = self::WHENS[$f['when'] ?? 'ahead'];
        if ($when !== '') $q['when'] = $when;
        foreach ($f as $k => $v) {
            if (isset(self::FILTERS[$k])) $q[self::FILTERS[$k]] = $v;
        }
        ksort($q);
        return http_build_query($q);
    }

    /** Whether a person is signed in, from the session this request already loaded. */
    public static function signedIn(Request $request): bool
    {
        return (bool) $request->attributes->get('me');
    }

    public function index(Request $request)
    {
        $f = self::choices($request);
        $qs = self::apiQuery($f);
        $data = self::remember('ds_opportunities:' . md5($qs), 600, function () use ($qs) {
            $r = DatabookAPI::reqOCE('/oce/opportunities?' . $qs, 20);
            return is_array($r) ? $r : ['available' => false];
        });
        return view('procurement.digital-reform-opportunities', [
            'pagetitle' => 'Opportunities · Digital Services', 'metaDescription' => 'Places where New York City could spend less or serve people better on technology, each rated and sourced from its contract records.', 
            'data'      => $data,
            'available' => (bool) ($data['available'] ?? false),
            'filters'   => $f,
            'signedIn'  => self::signedIn($request),
            'buildAiCount' => (int) (($data['counts'] ?? [])['with_ai_coding'] ?? 0),
        ]);
    }

    public function show(Request $request, string $kind, string $id)
    {
        if (!OpportunityPage::valid($kind, $id)) {
            abort(404);
        }
        $data = self::remember('ds_opportunity:' . $kind . ':' . $id, 600, function () use ($kind, $id) {
            $r = DatabookAPI::reqOCE('/oce/opportunities/' . $kind . '/' . rawurlencode($id), 20);
            return is_array($r) ? $r : ['available' => false];
        });
        if (($data['available'] ?? false) && !($data['found'] ?? false)) {
            abort(404);
        }
        $e = $data['entry'] ?? [];
        return view('procurement.digital-reform-opportunity', [
            'pagetitle' => ($e['title'] ?? $id) . ' · Opportunities',
            'metaDescription' => ($e['title'] ?? $id) . ': an opportunity in how New York City buys technology, rated and sourced from its contract records.',
            'available' => (bool) ($data['available'] ?? false),
            'kind'      => $kind,
            'id'        => $id,
            'entry'     => $e,
            'brief'     => $data['brief'] ?? null,
            'contrib'   => $data['contributions'] ?? [],
            'contributors' => $data['contributors'] ?? [],
            'roles'     => ($data['rules'] ?? [])['roles'] ?? [],
            'threshold' => (float) (($data['rules'] ?? [])['link_threshold'] ?? 0.75),
            'asOf'      => $data['as_of'] ?? null,
            'signedIn'  => self::signedIn($request),
        ]);
    }

    /** The contribution form fields each action sends to the api (nothing else is forwarded). */
    private const SENDS = [
        'evidence' => ['body', 'source_url'],
        'correct'  => ['field', 'value', 'body', 'source_url'],
        'review'   => ['body', 'source_url'],
        'context'  => ['role', 'body', 'source_url'],
        'suggest'  => ['candidate', 'url', 'confidence', 'licence', 'why'],
        'assess'   => ['assessment', 'note', 'source_url'],
    ];

    /**
     * "Add to this entry" (plan step 4): the form, for ANY signed-in person (owner ruling
     * 3). The api says what they may add here and whether each part publishes at once
     * (trusted) or waits for a reviewer.
     */
    public function addForm(Request $request, string $kind, string $id)
    {
        abort_unless(config('identity.enabled'), 404);
        if (!OpportunityPage::valid($kind, $id)) {
            abort(404);
        }
        [$status, $opt] = DatabookAPI::adminReq('/opportunity-contribute/' . $kind . '/' . rawurlencode($id), 'get', null, 20);
        if ($status === 404) {
            abort(404);
        }
        return view('procurement.digital-reform-opportunity-add', [
            'pagetitle' => 'Add to this entry · Opportunities',
            'kind'      => $kind,
            'id'        => $id,
            'available' => $status === 200 && is_array($opt),
            'opt'       => is_array($opt) ? $opt : [],
        ]);
    }

    public function addStore(Request $request, string $kind, string $id)
    {
        abort_unless(config('identity.enabled'), 404);
        if (!OpportunityPage::valid($kind, $id)) {
            abort(404);
        }
        $action = $request->textInput('action', '');
        $back = route('research.digital-reform.opportunity.add', ['kind' => $kind, 'id' => $id]) . '#add-' . $action;
        if (!array_key_exists($action, self::SENDS)) {
            return redirect($back)->with('add_error', 'Choose what you are adding.');
        }
        $payload = ['action' => $action];
        foreach (self::SENDS[$action] as $k) {
            $payload[$k] = $request->textInput($k, '');
        }
        [$status, $body] = DatabookAPI::adminReq('/opportunity-contribute/' . $kind . '/' . rawurlencode($id), 'post', $payload, 20);
        if ($status !== 200) {
            $why = is_array($body) && is_string($body['detail'] ?? null)
                ? $body['detail'] : 'Your contribution was not saved. Please try again.';
            return redirect($back)->with('add_error', $why)->with('add_action', $action)->withInput();
        }
        Cache::forget('ds_opportunity:' . $kind . ':' . $id);
        $msg = ($action === 'context')
            ? 'Thank you. A reviewer will read it; once accepted it is shown on the entry with the role you chose, never your name.'
            : Contribute::sentMessage($body, 'it is listed on My contributions.');
        return redirect($back)->with('add_ok', $msg)->with('add_action', $action);
    }

    /**
     * Cache::remember that keeps a FAILED answer only 60s (the Digital Services rule:
     * reqOCE returns false on a failure and Cache::remember would keep it for the full
     * TTL; test_ds_cache_failures.py).
     */
    private static function remember(string $key, int $ttl, callable $fetch)
    {
        $hit = Cache::get($key);
        if ($hit !== null) {
            return $hit;
        }
        $value = $fetch();
        Cache::put($key, $value, ($value['available'] ?? false) ? $ttl : 60);
        return $value;
    }
}
