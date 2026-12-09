<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\OpportunityDossier;
use App\Custom\OpportunityPage;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;

/**
 * The Workspace's Opportunities task (docs/OPPORTUNITIES-PLAN.md §4.4, step 6). It replaced
 * Renewal review and Upcoming solicitations:
 *   - ONE QUEUE of the entries, the planning window first (decision 6 to 12 months away,
 *     owner §6.1), then every other entry by decision date (`sort=workspace`);
 *   - ONE DOSSIER per entry: the entry as the public list serves it, the research the old
 *     tasks stored (OpportunityDossier, the one reader of those stores), and what people
 *     added;
 *   - ONE FORM: the entry's "Add to this entry" (OpportunitiesController::addForm), the
 *     contribution flow every signed-in person uses.
 *
 * ⚠ The list is `/oce/opportunities` ONLY, the very list the public page and the MCP read
 * (modules/opportunities.py owns every rule), so the Workspace's counts are the list's
 * (test_opportunities_workspace.py; site_consistency's the_workspace_counts_the_list).
 */
class OpportunitiesWorkspace extends Controller
{
    public const LIMIT = 50;

    /** The queue's filters: the page's name => the api's. The old Renewal Review Queue's
     *  links arrive with flag / year / agency / product / license (WorkspaceMoves). */
    private const FILTERS = ['kind' => 'kind', 'org' => 'org', 'agency' => 'agency', 'flag' => 'flag',
                             'year' => 'year', 'product' => 'product', 'license' => 'license_only', 'page' => 'page'];

    /** The reader's choices, cleaned (nothing else reaches the api). */
    public static function choices(Request $request): array
    {
        $f = [];
        $kind = $request->textQuery('kind', '');
        if (in_array($kind, OpportunityPage::KINDS, true)) $f['kind'] = $kind;
        $org = (int) $request->query('org', 0);
        if ($org > 0) $f['org'] = $org;
        foreach (['agency' => 120, 'product' => 160] as $k => $max) {
            $v = trim($request->textQuery($k, ''));
            if ($v !== '' && mb_strlen($v) <= $max && !preg_match('/[\x00-\x1f]/', $v)) $f[$k] = $v;
        }
        $flag = $request->textQuery('flag', '');
        if (preg_match('/^[a-z_]{2,40}$/', $flag)) $f['flag'] = $flag;
        $year = (int) $request->query('year', 0);
        if ($year >= 2000 && $year <= 2100) $f['year'] = $year;
        if ($request->query('license') === '1') $f['license'] = '1';
        $page = max(1, min(100, (int) $request->query('page', 1)));
        if ($page > 1) $f['page'] = $page;
        return $f;
    }

    public static function apiQuery(array $f): string
    {
        $q = ['limit' => self::LIMIT, 'sort' => 'workspace'];
        foreach ($f as $k => $v)
            $q[self::FILTERS[$k]] = $v;
        ksort($q);
        return http_build_query($q);
    }

    public function index(Request $request)
    {
        $f = self::choices($request);
        $qs = self::apiQuery($f);
        $data = self::remember('ws_opportunities:' . md5($qs), 300, function () use ($qs) {
            $r = DatabookAPI::reqOCE('/oce/opportunities?' . $qs, 20);
            return is_array($r) ? $r : ['available' => false];
        });
        return view('review.opportunities', [
            'pagetitle' => 'Opportunities - Workspace',
            'data'      => $data,
            'available' => (bool) ($data['available'] ?? false),
            'filters'   => $f,
        ]);
    }

    public function show(Request $request, string $kind, string $id)
    {
        if (!OpportunityPage::valid($kind, $id))
            abort(404);
        $data = DatabookAPI::reqOCE('/oce/opportunities/' . $kind . '/' . rawurlencode($id), 20);
        if (!is_array($data) || !($data['available'] ?? false))
            abort(503, 'The opportunities list is unavailable right now.');
        // Not in today's list (a contract that left the queue, a solicitation released
        // long ago): 404, as the old dossiers did for a contract out of the queue.
        abort_unless($data['found'] ?? false, 404);
        $me = $request->attributes->get('me');
        $rec = OpportunityDossier::records($kind, $id, $me);
        $e = $data['entry'] ?? [];
        return view('review.opportunity', [
            'pagetitle' => ($e['title'] ?? $id) . ' - Opportunities - Workspace',
            'kind'      => $kind,
            'id'        => $id,
            'entry'     => $e,
            'brief'     => $data['brief'] ?? null,
            'contrib'   => $data['contributions'] ?? [],
            'asOf'      => $data['as_of'] ?? null,
            'rec'       => $rec,
            'askOn'     => config('identity.enabled') && config('ask.enabled') && VolunteerApply::isVolunteer($me),
            'volunteerState' => OpportunityDossier::volunteerState($me),
        ]);
    }

    /** Cache::remember that keeps a FAILED answer only 60s (test_ds_cache_failures.py). */
    private static function remember(string $key, int $ttl, callable $fetch)
    {
        $hit = Cache::get($key);
        if ($hit !== null)
            return $hit;
        $value = $fetch();
        Cache::put($key, $value, ($value['available'] ?? false) ? $ttl : 60);
        return $value;
    }
}
