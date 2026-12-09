<?php

namespace App\Http\Controllers;

use Illuminate\Http\Request;
use Illuminate\Support\Str;
use App\Custom\DatabookAPI;
use App\Custom\Breadcrumbs;

/**
 * The Finances section (owner, 2026-10-27; docs/FINANCES-SECTION-PLAN.md): Budget,
 * Revenue and Payroll, out of Procurement, with an overview and the budget explorer.
 *
 * ONE OWNER PER FIGURE, so this controller computes nothing:
 *  - the budget at each stage (Preliminary, Executive, Adopted), PS and OTPS apart,
 *    positions: OMB's Expense Budget, /oce/budget/stages (build_budget_stages.py);
 *  - how a year went (adopted, modified, committed, spent): Checkbook NYC,
 *    /oce/budget/summary and /oce/budget/agencies;
 *  - revenue: Checkbook NYC, /oce/revenue/*;
 *  - payroll: NYC Open Data Citywide Payroll, /oce/payroll/* (owner, 2026-10-27:
 *    Checkbook files uniformed overtime under "other").
 * Each overview band is the partial its page leads with (finances/partials/*-book),
 * fed by the same helper, so the overview and the page cannot disagree
 * (site_consistency: the_finances_overview_states_each_pages_lead).
 */
class FinancesController extends Controller
{
    private const EMPTY_SUMMARY = ['available' => false, 'latest_year' => null, 'fiscal_year' => null,
        'totals' => [], 'by_year' => [], 'partial' => [], 'by_category' => []];
    private const EMPTY_LIST = ['available' => false, 'data' => [], 'total' => 0, 'page' => 1, 'pages' => 1];

    private static function fy(Request $request): ?int
    {
        $fy = $request->input('fiscal_year');
        return ($fy !== null && ctype_digit((string) $fy)) ? (int) $fy : null;
    }

    private static function q(?int $fy, array $more = []): string
    {
        $p = array_filter(array_merge(['fiscal_year' => $fy], $more), fn ($v) => $v !== null && $v !== '');
        return $p ? '?' . http_build_query($p) : '';
    }

    /** The budget band: OMB's stages citywide for the year, and Checkbook's account of it. */
    private function budgetBook(?int $fy): array
    {
        $stagesRaw = DatabookAPI::reqOCE('/oce/budget/stages' . self::q($fy), 60);
        $stages = $stagesRaw ?: ['available' => false];
        // Checkbook's year follows OMB's, so the band is ONE year.
        $year = $fy ?? ($stages['fiscal_year'] ?? null);
        $summaryRaw = DatabookAPI::reqOCE('/oce/budget/summary' . self::q($year), 60);
        $summary = $summaryRaw ?: self::EMPTY_SUMMARY;
        return ['stages' => $stages, 'summary' => $summary, 'budgetComplete' => $stagesRaw && $summaryRaw];
    }

    private function revenueBook(?int $fy): array
    {
        return ['revenue' => DatabookAPI::reqOCE('/oce/revenue/summary' . self::q($fy), 60) ?: self::EMPTY_SUMMARY];
    }

    private function payrollBook(?int $fy): array
    {
        return ['payroll' => DatabookAPI::reqOCE('/oce/payroll/summary' . self::q($fy), 60) ?: self::EMPTY_SUMMARY];
    }

    public function index(Request $request)
    {
        // The overview is the last FULL year, fixed (owner, 2026-10-27): no picker.
        return view('finances.index', array_merge(
            $this->budgetBook(null), $this->revenueBook(null), $this->payrollBook(null), [
            'pagetitle' => 'City finances',
            'breadcrumbs' => Breadcrumbs::finances(),
        ]));
    }

    public function budget(Request $request)
    {
        $fy = self::fy($request);
        $book = $this->budgetBook($fy);
        $year = $book['stages']['fiscal_year'] ?? $fy;
        $checkbookRaw = DatabookAPI::reqOCE('/oce/budget/agencies' . self::q($year, ['limit' => 200]), 60);
        return self::edgeCache(response()->view('finances.budget', array_merge($book, [
            'checkbookAgencies' => $checkbookRaw ?: self::EMPTY_LIST,
            'pagetitle' => 'Expense budget · Finances',
            'breadcrumbs' => Breadcrumbs::financesPage('finances.budget', 'Expense budget'),
        ])), $book['budgetComplete'] && $checkbookRaw);
    }

    /**
     * How long nginx's budget page cache may keep this response (security.conf,
     * $budget_cache_skip; it caches only signed-out pages). A page built from every api
     * answer keeps an hour: the figures change only with OMB's publications and the
     * nightly builds. A page built while any call FAILED (the api restarting at a deploy
     * or at 04:00) is never stored, so a degraded page cannot stick for an hour.
     * nginx reads X-Accel-Expires and never passes it on. Performance #1483.
     */
    public static function edgeCache($response, bool $complete)
    {
        return $response->header('X-Accel-Expires', $complete ? '3600' : '0');
    }

    /** The explorer's payload for one organisation, shared with the org profile tab. */
    public static function explorer(string $orgId, Request $request): array
    {
        $fy = self::fy($request);
        $vs = collect(explode(',', $request->textInput('vs', '')))
            ->map(fn ($v) => trim($v))->filter(fn ($v) => ctype_digit($v))->take(12)->implode(',');
        // The reader's choices, every one in the URL so a view can be shared: a mission
        // group to compare with (T12), fringe in PS (T9), constant dollars (T10), the plan
        // shown (T8) and the tab (T13). The api validates group and real; the view, plan and tab.
        $group = mb_substr(trim($request->textInput('group', '')), 0, 60) ?: null;
        $fringe = $request->boolean('fringe');
        $real = in_array($request->input('real'), ['nyc_cpi', 'us_cpi', 'sl_deflator'], true) ? $request->input('real') : null;
        $agencyRaw = DatabookAPI::reqOCE("/oce/budget/stages/org/{$orgId}" . self::q($fy, ['vs' => $vs, 'group' => $vs ? null : $group,
                'fringe' => $fringe ? 'true' : null, 'real' => $real]), 60);
        $agency = $agencyRaw ?: ['available' => false];
        $year = $agency['fiscal_year'] ?? $fy;
        $checkbookRaw = DatabookAPI::reqOCE('/oce/budget/agencies' . self::q($year, ['limit' => 200]), 60);
        $checkbook = $checkbookRaw ?: self::EMPTY_LIST;
        $mine = collect($checkbook['data'] ?? [])->first(fn ($r) => (string) ($r['org_id'] ?? '') === $orgId);
        $allRaw = DatabookAPI::reqOCE('/oce/budget/stages' . self::q($year), 60);
        $all = $allRaw ?: ['available' => false];
        // The pickers name each unit as its own page does, grouped by kind
        // (ombbudget.kind), leaving out units with nothing at any stage.
        $choices = collect($all['agencies'] ?? [])->filter(fn ($a) => !empty($a['org_id']) && !($a['empty'] ?? false))
            ->map(fn ($a) => ['org_id' => $a['org_id'], 'kind' => $a['kind'] ?? 'agency',
                              'name' => $a['name'] ?? Str::title(Str::lower($a['agency_name']))])
            ->sortBy('name', SORT_NATURAL | SORT_FLAG_CASE)->values()->all();
        // ⚠ `vs` is NOT link state (performance #1483): a comparison set lives in the URL
        // FRAGMENT (#vs=…), which browsers never send, and the page fetches it from the compare
        // endpoint. In the query it was the axis a crawler walked: 288,389 distinct budget URLs
        // from 281,374 IPs on 2026-11-29, 83% of them unique. See vsToFragment().
        $state = array_filter(['fiscal_year' => $agency['fiscal_year'] ?? $fy,
            'group' => $vs ? null : ($agency['group'] ?? null), 'fringe' => $fringe ? 1 : null, 'real' => $real,
            'show' => $request->input('show') === 'per_position' ? 'per_position' : null,
            'tab' => in_array($request->input('tab'), ['plans', 'funding'], true) ? $request->input('tab') : null,
            'plan' => in_array($request->input('plan'), ['Preliminary', 'Executive', 'Adopted', 'November', 'January'], true)
                ? $request->input('plan') : null], fn ($v) => $v !== null && $v !== '');
        return ['agency' => $agency, 'checkbookRow' => $mine, 'checkbookYear' => $checkbook['fiscal_year'] ?? $year,
                'agencyChoices' => $choices, 'vs' => $vs, 'explorerState' => $state,
                // Every api call answered: the page may be cached (edgeCache).
                'explorerComplete' => (bool) ($agencyRaw && $checkbookRaw && $allRaw)];
    }

    /**
     * A page URL carrying `?vs=` (an old shared link, or a crawler replaying one) goes to the
     * same page without it and the set after `#`, where the page script applies it. Browsers
     * keep a Location's fragment, so a reader lands on the same comparison; a crawler gets one
     * URL per page instead of one per comparison set. Only digits and commas pass.
     */
    public static function vsToFragment(Request $request, string $pageUrl): ?\Illuminate\Http\RedirectResponse
    {
        if (!$request->query->has('vs')) {
            return null;
        }
        $vs = implode(',', array_filter(array_map('trim', explode(',', $request->textQuery('vs', ''))), 'ctype_digit'));
        $rest = array_filter($request->query->all(), fn ($v, $k) => $k !== 'vs' && is_string($v) && $v !== '', ARRAY_FILTER_USE_BOTH);
        return redirect()->to($pageUrl . ($rest ? '?' . http_build_query($rest) : '') . ($vs !== '' ? '#vs=' . $vs : ''), 302)
            ->header('Cache-Control', 'no-store');
    }

    public function budgetAgency(Request $request, string $id)
    {
        if ($r = self::vsToFragment($request, route('finances.budget.agency', ['id' => $id]))) {
            return $r;
        }
        $x = self::explorer($id, $request);
        $label = $x['agency']['name'] ?? Str::title(Str::lower($x['agency']['agency_name'] ?? 'Agency'));
        return self::edgeCache(response()->view('finances.budget-agency', array_merge($x, [
            'orgId' => $id,
            'pagetitle' => "{$label} · Expense budget",
            'metaDescription' => "{$label}'s expense budget at each stage the City publishes it, and what it spent, from the Office of Management and Budget.",
            'breadcrumbs' => Breadcrumbs::financesAgency($id, $label),
        ])), $x['explorerComplete']);
    }

    /**
     * The comparison for one `vs` set, fetched by the explorer's script (never linked, so a
     * crawler that does not run scripts never finds it; robots.txt and noindex say the same).
     * It renders the agency page; the script takes only the two comparison bands from it.
     */
    public function budgetAgencyCompare(Request $request, string $id)
    {
        $x = self::explorer($id, $request);
        $label = $x['agency']['name'] ?? Str::title(Str::lower($x['agency']['agency_name'] ?? 'Agency'));
        return response()->view('finances.budget-agency', array_merge($x, [
            'orgId' => $id,
            'pagetitle' => "{$label} · Expense budget",
            'metaDescription' => "{$label}'s expense budget at each stage the City publishes it, and what it spent, from the Office of Management and Budget.",
            'breadcrumbs' => Breadcrumbs::financesAgency($id, $label),
        ]))->header('X-Robots-Tag', 'noindex, nofollow')->header('Cache-Control', 'private, no-store')
            ->header('X-Accel-Expires', '0');   // nginx ignores Cache-Control here; this it reads
    }

    /** Every stage, every year, for one agency: the explorer's table as CSV. */
    public function budgetAgencyCsv(Request $request, string $id)
    {
        $a = DatabookAPI::reqOCE("/oce/budget/stages/org/{$id}", 60) ?: [];
        abort_unless($a['available'] ?? false, 404);
        $name = Str::slug($a['agency_name'] ?? $id);
        return response()->streamDownload(function () use ($a) {
            $out = fopen('php://output', 'w');
            fputcsv($out, ['agency', 'fiscal_year', 'stage', 'publication_date', 'ps', 'otps', 'total', 'positions', 'source']);
            foreach ($a['by_year'] ?? [] as $y) {
                foreach (['Preliminary', 'Executive', 'Adopted'] as $st) {
                    if ($s = $y['stages'][$st] ?? null)
                        fputcsv($out, [$a['agency_name'], $y['fiscal_year'], $st, $s['publication_date'],
                            $s['ps'], $s['otps'], $s['total'], $s['positions'], $a['source'] ?? '']);
                }
            }
            fclose($out);
        }, "{$name}-expense-budget-by-stage.csv", ['Content-Type' => 'text/csv']);
    }

    public function revenue(Request $request)
    {
        $fy = self::fy($request);
        $book = $this->revenueBook($fy);
        $year = $book['revenue']['fiscal_year'] ?? $fy;
        return view('finances.revenue', array_merge($book, [
            'agencies' => DatabookAPI::reqOCE('/oce/revenue/agencies' . self::q($year, ['limit' => 200]), 60) ?: self::EMPTY_LIST,
            'pagetitle' => 'Revenue · Finances',
            'breadcrumbs' => Breadcrumbs::financesPage('finances.revenue', 'Revenue'),
        ]));
    }

    public function payroll(Request $request)
    {
        $fy = self::fy($request);
        $book = $this->payrollBook($fy);
        $year = $book['payroll']['fiscal_year'] ?? $book['payroll']['latest_year'] ?? $fy;
        // The pay-by-title explorer (filters kept in the query string, as before).
        $q      = trim($request->textInput('q', ''));
        $agency = trim($request->textInput('agency', ''));
        $sort   = $request->textInput('sort', 'total_pay');
        $order  = $request->input('order', 'desc') === 'asc' ? 'asc' : 'desc';
        $page   = max(1, (int) $request->input('page', 1));
        $records = DatabookAPI::reqOCE('/oce/payroll/records' . self::q($year, [
            'limit' => 25, 'page' => $page, 'sort' => $sort, 'order' => $order, 'q' => $q, 'agency' => $agency]), 60)
            ?: self::EMPTY_LIST;
        return view('finances.payroll', array_merge($book, [
            'agencies' => DatabookAPI::reqOCE('/oce/payroll/agencies' . self::q($year, ['limit' => 200]), 60) ?: self::EMPTY_LIST,
            'records' => $records,
            'recFilters' => ['q' => $q, 'agency' => $agency, 'fiscal_year' => $fy, 'sort' => $sort, 'order' => $order],
            'pagetitle' => 'Payroll · Finances',
            'breadcrumbs' => Breadcrumbs::financesPage('finances.payroll', 'Payroll'),
        ]));
    }
}
