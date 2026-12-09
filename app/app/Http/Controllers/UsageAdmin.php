<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Identity\People;
use Carbon\CarbonImmutable;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;
use Throwable;

/**
 * /admin/usage: how Databook is used, in one section (owner, 2026-12-07). Admins only.
 *
 *   /admin/usage                 one tile per area, each linking to its page
 *   /admin/usage/ask             Ask Databook (AskUsageAdmin; was /admin/ask-usage)
 *   /admin/usage/following       who follows what (PeopleAdmin::following; was /admin/people/following)
 *   /admin/usage/mcp             the public MCP's tool calls (routers/mcp_usage.py; was /admin/mcp-usage) and the
 *                                public api's requests (scripts/usage-rollup.sh)
 *   /admin/usage/traffic         page requests, readers and crawlers apart (scripts/timing-rollup.sh)
 *   /admin/usage/analytics       Google Analytics: US readers, sections, channels, pages, events (build_ga_usage.py)
 *   /admin/usage/accounts        sign-ups, sign-ins and roles (the accounts database, read here)
 *   /admin/usage/contributions   what people send in, week by week (each store's own count, via the api)
 * The follow emails' counts stay on /admin/emails, beside their previews; the overview links there.
 *
 * ⚠ THE LOCK is `workspace:admin` on every route (test_every_admin_route_is_gated_by_the_admin_grant_in_the_app),
 * and the api checks the person's admin grant again (routers/usage.py). Every page is private, no-store.
 */
class UsageAdmin extends Controller
{
    public const HEADERS = ['Cache-Control' => 'private, no-store', 'X-Robots-Tag' => 'noindex, nofollow'];

    /** The section's pages, in menu order: key => [label, route name, icon, group]. A rule is drawn
     *  between groups (AI · readers · people). Ask only while the chat is on. */
    public static function tabs(): array
    {
        $t = ['overview' => ['Overview', 'admin.usage', 'grid', 'usage']];
        if (config('ask.enabled'))
            $t['ask'] = ['Ask Databook', 'admin.ask-usage', 'chat-dots', 'ai'];
        return $t + ['mcp' => ['MCP & API', 'admin.usage.mcp', 'plug', 'ai'],
            'analytics' => ['Analytics', 'admin.usage.analytics', 'bar-chart', 'readers'],
            'traffic' => ['Traffic', 'admin.usage.traffic', 'globe', 'readers'],
            'following' => ['Following', 'admin.usage.following', 'bell', 'people'],
            'accounts' => ['Accounts', 'admin.usage.accounts', 'person', 'people'],
            'contributions' => ['Contributions', 'admin.usage.contributions', 'pencil-square', 'people']];
    }

    /** The overview's api calls together wait at most this many seconds: each gets what is left. */
    public const OVERVIEW_BUDGET = 20;

    /** GET /admin/usage */
    public function index()
    {
        // Seven calls in a row: one budget for them all (review 2026-12-07), so a slow api costs the
        // page OVERVIEW_BUDGET seconds, not the sum of every timeout. A call with no time left is not
        // made, and its tile says it can't be read.
        $until = microtime(true) + self::OVERVIEW_BUDGET;
        $get = function (string $uri, int $timeout) use ($until): array {
            $left = (int) floor($until - microtime(true));
            return $left < 1 ? [0, null] : DatabookAPI::adminReq($uri, 'get', null, min($timeout, $left));
        };
        $ask = null;
        if (config('ask.enabled')) {
            [$s, $b] = $get('/restricted/ask-usage', 10);
            $ask = $s === 200 && is_array($b['real_use'] ?? null) ? $b['real_use'] : null;
        }
        [$ms, $mb] = $get('/restricted/mcp-usage', 10);
        [$ts, $tb] = $get('/restricted/usage/traffic?days=7', 10);
        [$cs, $cb] = $get('/restricted/usage/contributions?weeks=2', 10);
        [$es, $eb] = $get('/restricted/follows/stats', 10);
        [$gs, $gb] = $get('/restricted/usage/analytics?days=7', 10);
        return response()->view('admin.usage.index', [
            'pagetitle' => 'Usage | Admin',
            'ask' => $ask,
            'askOn' => (bool) config('ask.enabled'),
            'follow' => PeopleAdmin::followingOverview(),
            'mcp' => $ms === 200 && is_array($mb) && array_key_exists('recorded', $mb) ? $mb : null,
            'traffic' => $ts === 200 && is_array($tb) ? $tb : null,
            'contrib' => $cs === 200 && is_array($cb['stores'] ?? null) ? self::contributionTotals($cb) : null,
            'emails' => $es === 200 && is_array($eb['emails']['7'] ?? null) ? $eb['emails']['7'] : null,
            'accounts' => self::accounts(),
            'ga' => $gs === 200 && is_array($gb) && array_key_exists('collected', $gb) ? $gb : null,
        ])->withHeaders(self::HEADERS);
    }

    /** GET /admin/usage/mcp (was /admin/mcp-usage): the MCP figures are routers/mcp_usage.py's, the public api's ours. */
    public function mcp()
    {
        [$s, $b] = DatabookAPI::adminReq('/restricted/mcp-usage', 'get', null, 20);
        [$as, $ab] = DatabookAPI::adminReq('/restricted/usage/api?days=30', 'get', null, 15);
        return response()->view('admin.usage.mcp', [
            'pagetitle' => 'MCP & API usage | Admin',
            'm' => $s === 200 && is_array($b) && array_key_exists('recorded', $b) ? $b : null, 'apiStatus' => $s,
            'api' => $as === 200 && is_array($ab) && array_key_exists('collected', $ab) ? $ab : null, 'apiStatus2' => $as,
        ])->withHeaders(self::HEADERS);
    }

    /** GET /admin/usage/traffic */
    public function traffic()
    {
        $days = self::days();
        [$s, $b] = DatabookAPI::adminReq('/restricted/usage/traffic?days=' . $days, 'get', null, 15);
        return response()->view('admin.usage.traffic', [
            'pagetitle' => 'Traffic | Admin', 'days' => $days,
            'u' => $s === 200 && is_array($b) ? $b : null, 'apiStatus' => $s, 'apiDetail' => is_array($b) ? ($b['detail'] ?? null) : null,
        ])->withHeaders(self::HEADERS);
    }

    /** GET /admin/usage/analytics */
    public function analytics()
    {
        $days = self::days();
        [$s, $b] = DatabookAPI::adminReq('/restricted/usage/analytics?days=' . $days, 'get', null, 15);
        return response()->view('admin.usage.analytics', [
            'pagetitle' => 'Analytics | Admin', 'days' => $days,
            'u' => $s === 200 && is_array($b) && array_key_exists('collected', $b) ? $b : null, 'apiStatus' => $s,
            'apiDetail' => is_array($b) ? ($b['detail'] ?? null) : null,
        ])->withHeaders(self::HEADERS);
    }

    /** GET /admin/usage/contributions */
    public function contributions()
    {
        [$s, $b] = DatabookAPI::adminReq('/restricted/usage/contributions?weeks=12', 'get', null, 15);
        return response()->view('admin.usage.contributions', [
            'pagetitle' => 'Contributions | Admin',
            'u' => $s === 200 && is_array($b['stores'] ?? null) ? $b : null, 'apiStatus' => $s,
        ])->withHeaders(self::HEADERS);
    }

    /** GET /admin/usage/accounts */
    public function accountsPage()
    {
        return response()->view('admin.usage.accounts', [
            'pagetitle' => 'Accounts | Admin',
            'a' => self::accounts(),
            'roleLabels' => PeopleAdmin::ROLE_LABELS,
        ])->withHeaders(self::HEADERS);
    }

    /** The window a page shows, from ?days= (7, 30 or 90; 30 by default). */
    public const WINDOWS = [7, 30, 90];

    private static function days(): int
    {
        $d = (int) request()->query('days', 30);
        return in_array($d, self::WINDOWS, true) ? $d : 30;
    }

    /** The contribution stores' labels, in the page's order (the api's keys: routers/usage.CONTRIBUTION_STORES). */
    public const STORES = [
        'annotations' => 'Corrections, notes and opinions on records',
        'task_answers' => 'Answers to data tasks',
        'site_comments' => 'Answers and comments on project sites',
        'page_reports' => 'Reports and suggestions on pages',
    ];

    /** The same, short, for a column heading. */
    public const STORES_SHORT = ['annotations' => 'On records', 'task_answers' => 'Data tasks',
        'site_comments' => 'Project sites', 'page_reports' => 'Page reports'];

    /** This week's and last week's contributions, every store summed (a store not created yet is null: none). */
    public static function contributionTotals(array $body): array
    {
        $now = $last = 0;
        foreach ($body['stores'] as $store) {
            $w = array_values($store['weeks'] ?? []);
            $n = count($w);
            $now += $n ? (int) ($w[$n - 1]['n'] ?? 0) : 0;
            $last += $n > 1 ? (int) ($w[$n - 2]['n'] ?? 0) : 0;
        }
        return ['this_week' => $now, 'last_week' => $last];
    }

    /** Sign-ups per week, the last this many weeks. */
    public const ACCOUNT_WEEKS = 12;

    /**
     * Accounts, counted from the accounts database (the app's: the api reads only what it is granted).
     * Null when it cannot be read, so a page says so instead of zeros.
     */
    public static function accounts(?CarbonImmutable $now = null): ?array
    {
        try {
            $db = DB::connection('accounts');
            $cols = ['id', 'created_at', 'last_sign_in_at', 'disabled_at'];
            if (Schema::connection('accounts')->hasColumn('person', 'made_by'))
                $cols[] = 'made_by';
            $people = $db->table('person')->get($cols)->all();
            $seen = $db->table('identity')->selectRaw('person_id, max(last_seen_at) AS seen')->groupBy('person_id')
                ->pluck('seen', 'person_id')->all();
            $grants = People::live($db->table('grants'))->get(['person_id', 'role'])->all();
        } catch (Throwable $e) {
            report($e);
            return null;
        }
        return self::accountStats($people, $seen, $grants, $now ?? CarbonImmutable::now());
    }

    /** The counts (pure, so a test can drive it): people rows, last-seen by person, live grants. */
    public static function accountStats(array $people, array $seen, array $grants, CarbonImmutable $now): array
    {
        $since = fn (int $days) => $now->subDays($days);
        $at = fn ($v) => $v ? CarbonImmutable::parse($v) : null;
        $monday = $now->startOfWeek();
        $weeks = [];
        for ($i = self::ACCOUNT_WEEKS - 1; $i >= 0; $i--)
            $weeks[$monday->subWeeks($i)->toDateString()] = ['week' => $monday->subWeeks($i)->toDateString(), 'n' => 0, 'from_follow' => 0];
        $out = ['total' => 0, 'disabled' => 0, 'from_follow' => 0, 'signed_in_ever' => 0, 'never_signed_in' => 0,
            'new_7d' => 0, 'new_30d' => 0, 'signed_in_7d' => 0, 'signed_in_30d' => 0, 'seen_7d' => 0, 'seen_30d' => 0];
        foreach ($people as $p) {
            $out['total']++;
            if ($p->disabled_at) {
                $out['disabled']++;
                continue;
            }
            $made = $at($p->created_at);
            $follow = ($p->made_by ?? null) === 'follow';
            $out['from_follow'] += $follow ? 1 : 0;
            $signed = $at($p->last_sign_in_at);
            $out[$signed ? 'signed_in_ever' : 'never_signed_in']++;
            foreach ([7, 30] as $d) {
                if ($made && $made >= $since($d))
                    $out["new_{$d}d"]++;
                if ($signed && $signed >= $since($d))
                    $out["signed_in_{$d}d"]++;
                if (($s = $at($seen[$p->id] ?? null)) && $s >= $since($d))
                    $out["seen_{$d}d"]++;
            }
            if ($made && isset($weeks[$wk = $made->startOfWeek()->toDateString()])) {
                $weeks[$wk]['n']++;
                $weeks[$wk]['from_follow'] += $follow ? 1 : 0;
            }
        }
        $roles = [];
        foreach ($grants as $g)
            $roles[$g->role][(int) $g->person_id] = true;
        $roles = array_map('count', $roles);
        arsort($roles);
        return $out + ['weeks' => array_values($weeks), 'roles' => $roles];
    }
}
