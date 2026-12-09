<?php

namespace App\Http\Controllers;

use Illuminate\Http\Request;
use App\Custom\DatabookAPI;

use App\Custom\Breadcrumbs;

class ProcurementController extends Controller
{
    /** The Vendors page's "where vendors are headquartered" payload. Named, because
     *  a vendor HQ review decision (VendorHqReview::decide) forgets it so the map
     *  reflects the decision on the next view rather than in 6 hours. */
    public const VENDOR_LOCATIONS_CACHE_KEY = 'digital_reform_vendor_locations_v1';

    /* ─────────────────────────────────────────────────────────────────────────
       The Digital Services section's table standard: 10 rows a page, sortable.
       Owned HERE rather than left to the API's own defaults, because it is a
       PRESENTATION decision and the controller is what renders the presentation
       — and because naming it once stops the three server-paginated tables
       drifting apart again (they were 25/25/25 with no constant anywhere).

       ⚠ THE ALL-TECHNOLOGY INDEX IS DELIBERATELY NOT 10, and the reason is not
       taste. It pages over 4,393 contracts, so 10 a page turns 176 crawlable
       URLs into 440 — on the exact path that 504'd the whole site for four days
       in August (a distributed crawler holding every php-fpm worker) and that
       still carries a 1r/s nginx cap. The shared cache made each page cheap, so
       this is a margin rather than a fix; 25 keeps the margin. Owner decision
       2026-09-15.
       ───────────────────────────────────────────────────────────────────────── */
    private const SECTION_PAGE = 10;
    // ⚠ 10 since 2026-09-23, like every other table in the section (owner). It
    // was held at 25 because a smaller page multiplies the URLs a crawler can walk
    // on the path that 504'd the site; the nginx referer bounce (#427) now sends
    // referer-less query URLs on this page to the bare page before PHP runs.
    private const ALL_CONTRACTS_PAGE = 10;
    // Rows-per-page choices the Renewal Review Queue offers. ⚠ A closed list,
    // never a free integer: every value is a distinct cache key, and a free
    // parameter is a crawler-minted cache entry per number.
    private const QUEUE_PAGE_SIZES = [10, 25, 50, 100];
    // The export fetches the whole filtered queue in one request; the API caps
    // a page at this size, which comfortably exceeds the ~650-row window.
    private const QUEUE_EXPORT_LIMIT = 1000;

    // ⚠ ONE vocabulary for the review flags, read by the Contracts page's flag
    // mix AND the Renewal Review Queue. Two copies of this list is how a flag
    // gets renamed on one page and not the other.
    private const QUEUE_FLAGS = [
        'build_your_own'       => ['label' => 'Build-your-own candidate',               'cls' => 'db-badge-info',    'icon' => 'bi-robot'],
        // The lever a non-software-licence purchase actually has: asking "could we
        // build this?" of hosting or a support tier answers "no" and hides the money.
        'class_lever'          => ['label' => 'Different lever (price, tier, content)', 'cls' => 'db-badge-info',    'icon' => 'bi-tags'],
        'underused'            => ['label' => 'Underused (shelfware)',                  'cls' => 'db-badge-danger',  'icon' => 'bi-box-seam'],
        // Sole source or negotiated acquisition only (owner, 2026-09-24) — see
        // NONCOMPETITIVE_REVIEW_METHODS in routers/oce.py. The key is unchanged so
        // shared `expiring_flag=non_competitive` links keep working.
        'non_competitive'      => ['label' => 'Sole source or negotiated',              'cls' => 'db-badge-warning', 'icon' => 'bi-shield-exclamation'],
        'renewal_chain'        => ['label' => 'Renewal chain',                          'cls' => 'db-badge-warning', 'icon' => 'bi-arrow-repeat'],
        'scope_growth'         => ['label' => 'Scope grew over award',                  'cls' => 'db-badge-neutral', 'icon' => 'bi-graph-up-arrow'],
        'high_value_near_term' => ['label' => 'High value, near-term',                  'cls' => 'db-badge-danger',  'icon' => 'bi-cash-stack'],
        'vendor_lock_in'       => ['label' => 'Vendor lock-in',                         'cls' => 'db-badge-neutral', 'icon' => 'bi-link-45deg'],
    ];

    // Every query parameter that belongs to the queue. A Contracts-page URL
    // carrying one of these is an old queue link and is sent to the queue.
    /** Seconds /procurement waits for /oce/dashboard/stats (index()). */
    public const STATS_WAIT = 10;

    private const QUEUE_PARAMS = ['expiring_flag', 'expiring_year', 'expiring_agency', 'expiring_method',
        'expiring_min', 'expiring_sort', 'expiring_order', 'expiring_page', 'expiring_category',
        'expiring_license', 'expiring_buildbuy', 'expiring_shownontech', 'expiring_product',
        'expiring_limit'];

    public function index(Request $request)
    {
        // ⚠ STATS_WAIT seconds, never the 90 this waited until 2026-10-19. The api serves
        // the dashboard from a cache it pre-warms at startup (0.005 s warm, measured on
        // prod); only a cold miss is slow, and the api finishes and caches it even when
        // this page has stopped waiting, so the next visitor gets the figures. Waiting 90 s
        // held a visitor that long and timed the page out under the CI smoke's 40 s cap
        // (`000` for /procurement on main, 2026-10-19) — test_procurement_stats_timeout.py.
        $stats = DatabookAPI::reqOCE('/oce/dashboard/stats', self::STATS_WAIT);
        // A failed or slow call is NOT a zero: the tiles say the figures are unavailable
        // rather than "0 contracts".
        $statsUnavailable = !$stats || !is_array($stats);

        // Graceful fallback if API times out or fails
        if ($statsUnavailable) {
            $stats = [
                'contracts' => 0, 'vendors' => 0, 'solicitations' => 0,
                'agencies' => 0, 'spending' => 0, 'awarded' => 0,
                'charts' => ['time' => ['labels' => [], 'values' => []],
                             'agencies' => ['labels' => [], 'values' => []],
                             'vendors' => ['labels' => [], 'values' => []],
                             'industries' => ['labels' => [], 'values' => []],
                             'methods' => ['labels' => [], 'values' => []]],
            ];
        }
        
        // Capital mini-dashboard aggregates — precomputed homepage stats (NYC
        // Capital Projects Database), the same source /projects/capital uses. Fast
        // (cached); falls back to the bundled globStats.json if the API is down.
        $globStats = DatabookAPI::reqOCE('/pipeline/globstats', 15);
        if (!$globStats || !is_array($globStats)) {
            $fallback = public_path('data/globStats.json');
            $globStats = file_exists($fallback) ? (json_decode(file_get_contents($fallback), true) ?: []) : [];
        }

        // Actual capital spending (Checkbook 'Capital Contracts' payments) by fiscal
        // year — last 10 complete FYs — for the capital spending chart. Cached +
        // pre-warmed on the API side; empty-safe if unavailable.

        return view('procurement.index', [
            'pagetitle' => "Procurement",
            'breadcrumbs' => Breadcrumbs::procurement(),
            'stats' => $stats,
            'statsUnavailable' => $statsUnavailable,
            'globStats' => $globStats,
            // ⚠⚠ EVERY KEY THE VIEW READS MUST BE NAMED HERE — this controller
            // passes an explicit array, so a payload the API serves and the
            // Blade reads still arrives as null unless it is listed, and
            // `?? []` makes that silent. That is #247.
        ]);
    }

    public function vendors(Request $request)
    {
        $page = $this->_page($request, 'page');
        $q = $request->input('q', '');
        // Default to highest total-awarded first so the landing surfaces real
        // contracting vendors, not the many $0 registered suppliers.
        $sort = $request->input('sort', 'amount');
        $order = $request->input('order', 'desc');
        $category = $request->input('category', '');
        $mwbe = $request->input('mwbe', '');
        
        // Pass empty strings to clear filters if not set
        $data = DatabookAPI::reqOCE("/oce/vendors?page={$page}&q=" . urlencode($q) . "&sort={$sort}&order={$order}&category=" . urlencode($category) . "&mwbe=" . urlencode($mwbe), 30);
        $data = $data ?: ['data' => [], 'total' => 0, 'page' => 1, 'pages' => 1, 'categories' => [], 'mwbe_options' => []];
        
        return view('procurement.vendors', [
            'pagetitle' => "Vendors · Procurement",
            'breadcrumbs' => Breadcrumbs::procurementVendors(),
            'data' => $data,
            'q' => $q,
            'sort' => $sort,
            'order' => $order,
            'category' => $category,
            'mwbe' => $mwbe,
        ]);
    }

    public function vendorProfile($id)
    {
        $data = DatabookAPI::reqOCE("/oce/vendor/{$id}", 30);
        
        if (!$data || !isset($data['vendor'])) {
            abort(404, 'Vendor not found');
        }
        
        return view('procurement.vendor_profile', [
            'pagetitle' => ($data['vendor']['name'] ?? 'Vendor') . " · Vendor",
            // SEO review 2026-12-01: vendor and contract pages had no description (sub/head prints it).
            'metaDescription' => ($data['vendor']['name'] ?? 'This vendor') . ': its contracts with New York City agencies and what the City has paid on them, from PASSPort and Checkbook NYC.',
            'vendor' => $data['vendor'],
            'contracts' => $data['contracts'] ?? [],
            'spend' => $data['spend'] ?? null,   // Checkbook actuals across this vendor's contracts
            // "Where this came from": the vendor and contract files, and the lake for payments.
            'sources' => \App\Custom\SourceFiles::for(array_merge(['vendors', 'contracts'],
                !empty($data['spend']['available']) ? ['lake:spending'] : [])),
            'sbs' => $data['sbs'] ?? null,       // SBS certified-business profile (null when unmatched)
            'passport' => $data['passport'] ?? null, // PASSPort sub-tables: ownership, MOCS ratings, entity record
            'doingBusiness' => $data['doing_business'] ?? null, // MOCS Doing Business Database (LL34)
            'dos' => $data['dos'] ?? null,        // NY DOS legal-entity record (null when unmatched)
            'relatedNotices' => $data['related_notices'] ?? [],
            'nycha' => $data['nycha'] ?? null,
            // Track B: orgs in the civic register that ARE this vendor. A list,
            // because several register rows can legitimately share one vendor —
            // United Federation of Teachers is the union plus two bargaining units.
            'civicOrgs' => $data['civic_orgs'] ?? [],
            // License product families this vendor supplies.
            'software' => $data['software'] ?? [],
            'breadcrumbs' => Breadcrumbs::procurementVendor($id, $data['vendor']['name'] ?? 'Vendor')
        ]);
    }

    public function agencies(Request $request)
    {
        $page = $this->_page($request, 'page');
        $q = $request->input('q', '');
        $sort = $request->input('sort', 'amount');
        $order = $request->input('order', 'desc');
        
        $data = DatabookAPI::reqOCE("/oce/agencies?page={$page}&q=" . urlencode($q) . "&sort={$sort}&order={$order}&limit=50", 30);
        $data = $data ?: ['data' => [], 'total' => 0, 'page' => 1, 'pages' => 1];
        
        return view('procurement.agencies', [
            'pagetitle' => "Agencies · Procurement",
            'breadcrumbs' => Breadcrumbs::procurementAgencies(),
            'data' => $data ?? [],
            'q' => $q,
            'sort' => $sort,
            'order' => $order,
        ]);
    }

    public function contracts(Request $request)
    {
        [$sort, $order] = array_pad(explode('-', $request->input('sort', 'amount-desc'), 2), 2, 'desc');
        if (!in_array($sort, ['amount', 'date', 'vendor', 'agency'], true)) { $sort = 'amount'; }
        $order = $order === 'asc' ? 'asc' : 'desc';

        $filters = [
            'q'                => trim($request->textInput('q')),
            'agency'           => $request->input('agency', ''),
            'status'           => $request->input('status', ''),
            'method'           => $request->input('method', ''),
            'industry'         => $request->input('industry', ''),
            'expense_category' => $request->input('expense_category', ''),
            'min_amount'       => $request->input('min_amount', ''),
            'max_amount'       => $request->input('max_amount', ''),
        ];
        $active = array_filter($filters, fn($v) => $v !== '' && $v !== null);

        $query = http_build_query($active + [
            'page' => (int) $request->input('page', 1), 'sort' => $sort, 'order' => $order,
        ]);
        $data = DatabookAPI::reqOCE("/oce/contracts?{$query}", 30)
            ?: ['data' => [], 'total' => 0, 'page' => 1, 'pages' => 1];
        $filterOptions = DatabookAPI::reqOCE("/oce/filter-options", 10);

        $apiBase = rtrim(config('apis.fapi_public_entry', 'https://api.databook.nyc'), '/');
        $exportUrl = $apiBase . "/oce/contracts/export?" . http_build_query($active + ['sort' => $sort, 'order' => $order]);

        return view('procurement.contracts', [
            'pagetitle'     => "Contracts · Procurement",
            'breadcrumbs'   => Breadcrumbs::procurementContracts(),
            'data'          => $data,
            'filters'       => $filters,
            'sortKey'       => "{$sort}-{$order}",
            'filterOptions' => $filterOptions['contracts'] ?? [],
            'exportUrl'     => $exportUrl,
        ]);
    }

    public function solicitations(Request $request)
    {
        $page = $this->_page($request, 'page');
        $q = $request->input('q', '');
        $status = $request->input('status', '');
        $method = $request->input('method', '');
        $industry = $request->input('industry', '');
        
        $queryParams = http_build_query([
            'page' => $page,
            'q' => $q,
            'status' => $status,
            'method' => $method,
            'industry' => $industry
        ]);
        
        $data = DatabookAPI::reqOCE("/oce/solicitations?{$queryParams}", 30);
        $data = $data ?: ['data' => [], 'total' => 0, 'page' => 1, 'pages' => 1];
        $filterOptions = DatabookAPI::reqOCE("/oce/filter-options", 10);
        
        return view('procurement.solicitations', [
            'pagetitle' => "Solicitations · Procurement",
            'breadcrumbs' => Breadcrumbs::procurementSolicitations(),
            'data' => $data,
            'q' => $q,
            'status' => $status,
            'method' => $method,
            'industry' => $industry,
            'filterOptions' => $filterOptions['solicitations'] ?? [],
        ]);
    }

    public function contractProfile($id)
    {
        $data = DatabookAPI::reqOCE("/oce/contract/{$id}", 30);
        
        if (!$data || !isset($data['contract'])) {
            abort(404, 'Contract not found');
        }
        
        // The community review (docs/RENEWAL-REVIEW-RESEARCH-PLAN.md PR 5): accepted reviews
        // only, totals from 3 people. A failed call shows nothing, never an empty "0 reviews".
        $community = null;
        if (!empty($data['contract']['contract_id'])) {
            $cr = DatabookAPI::reqOCE('/oce/digital-reform/review/' . rawurlencode($data['contract']['contract_id']) . '/community', 5);
            $community = is_array($cr) && (!empty($cr['summary']) || !empty($cr['published'])) ? $cr : null;
        }
        return view('procurement.contract_profile', [
            'pagetitle' => trim(($data['contract']['contract_title'] ?? '') . ' · Contract ' . ($data['contract']['contract_id'] ?? ''), ' ·'),
            'metaDescription' => 'New York City contract ' . ($data['contract']['contract_id'] ?? '')
                . (!empty($data['contract']['vendor_name']) ? ' with ' . $data['contract']['vendor_name'] : '')
                . (!empty($data['contract']['agency']) ? ', ' . $data['contract']['agency'] : '')
                . ': its value, term and payments, from PASSPort and Checkbook NYC.',
            'community' => $community,
            'contract' => $data['contract'],
            'vendor' => $data['vendor'] ?? null,
            'solicitation' => $data['solicitation'] ?? null,
            'relatedNotices' => $data['related_notices'] ?? [],
            'spendTimeline' => $data['spend_timeline'] ?? ['labels' => [], 'values' => []],
            'spendVendors' => $data['spend_vendors'] ?? [],
            'evaluations' => $data['evaluations'] ?? [],           // MOCS agency ratings for this contract
            'evaluationsAsOf' => $data['evaluations_as_of'] ?? '',
            // ⚠ This array NAMES each key, so a new payload key does not reach the
            // view unless it is added here. That is the #247 defect exactly: the
            // Overview served `composition` and `pipeline`, the Blade read them,
            // every unit guard passed, and the page rendered without them because
            // the controller never passed them through.
            'relatedContracts' => $data['related_contracts'] ?? [],
            // The curated program this contract belongs to, or null. Named
            // here for the same #247 reason as the line above.
            'program' => $data['program'] ?? null,
            // "Where this came from": the contracts file, Checkbook's value for a base-less
            // contract, and the spending lake when the page shows payments.
            'sources' => \App\Custom\SourceFiles::for(array_merge(['contracts'],
                ($data['contract']['value_source'] ?? null) === 'checkbook' ? ['checkbook_contract_value'] : [],
                !empty(($data['spend_timeline'] ?? [])['values'] ?? []) ? ['lake:spending'] : [])),
            'breadcrumbs' => Breadcrumbs::procurementContract($id, $data['contract']['contract_id'] ?? 'Contract'),
            // Review priority (owner, 2026-10-19): this contract's rating on the public list, the
            // context people added and accepted, and reports that discuss it. Named here for the
            // #247 reason above. Optional: the page renders the same without it.
            'review' => self::reviewFor($data['contract']['contract_id'] ?? null),
            // "Share more information about this contract" (owner, 2026-10-21): the form posts
            // back under the contract as THIS URL names it (ContractShare). Named for #247.
            'shareRef' => (string) $id,
        ]);
    }

    /** /oce/review-priority/contract/{id}, or null when unavailable or the contract has no id. */
    private static function reviewFor(?string $contractId): ?array
    {
        if (!$contractId)
            return null;
        $r = DatabookAPI::reqOCE('/oce/review-priority/contract/' . rawurlencode($contractId), 10);
        return (is_array($r) && ($r['available'] ?? false)) ? $r : null;
    }

    /** A solicitation's own name: PASSPort's `procurement_name` without its leading "EPIN-". */
    private static function solicitationName(array $s): ?string
    {
        $n = trim((string) ($s['procurement_name'] ?? $s['title'] ?? ''));
        $epin = (string) ($s['epin'] ?? '');
        if ($epin !== '' && str_starts_with($n, $epin))
            $n = ltrim(substr($n, strlen($epin)), " -–:");
        return $n !== '' ? $n : null;
    }

    public function solicitationProfile($epin)
    {
        $data = DatabookAPI::reqOCE("/oce/solicitation/{$epin}", 30);
        
        if (!$data || !isset($data['solicitation'])) {
            abort(404, 'Solicitation not found');
        }
        
        return view('procurement.solicitation_profile', [
            // The api names it `procurement_name`, "EPIN-Name" (SEO review 2026-12-03: the tab read only the EPIN).
            'pagetitle' => \App\Custom\TabTitle::parts(self::solicitationName($data['solicitation']), 'Solicitation ' . ($data['solicitation']['epin'] ?? '')),
            'metaDescription' => (($solName = self::solicitationName($data['solicitation'])) !== null ? $solName . ': a' : 'A')   // no name: a capital, not ": a …"
                . ' New York City solicitation (' . ($data['solicitation']['epin'] ?? '') . ')'
                . (!empty($data['solicitation']['agency']) ? ' from ' . \Illuminate\Support\Str::title(strtolower($data['solicitation']['agency'])) : '')
                . (!empty($data['solicitation']['procurement_method']) ? ', ' . strtolower($data['solicitation']['procurement_method']) : '') . ', from PASSPort.',
            'solicitation' => $data['solicitation'],
            'contracts' => $data['contracts'] ?? [],
            'relatedNotices' => $data['related_notices'] ?? [],
            'stats' => $data['stats'] ?? [],
            'breadcrumbs' => Breadcrumbs::procurementSolicitation($epin, $data['solicitation']['procurement_name'] ?? 'Solicitation')
        ]);
    }

    /**
     * A pagination parameter, floored at 1.
     *
     * ⚠ Returns an int, not a string: the value reaches the forwarded query
     * string AND the cache key, so `'1'` and `1` and `'01'` would otherwise mint
     * three cache entries for one page.
     */
    private function _page(Request $request, string $key): int
    {
        return max(1, (int) $request->input($key, 1));
    }

    public function digitalReform(Request $request)
    {
        return view('procurement.digital-reform',
            ['pagetitle' => "Digital Services", 'metaDescription' => 'What New York City spends on technology: its digital service contracts, software, data purchases, master agreements and the vendors behind them.', ] + $this->_overviewViewData($request));
    }

    /**
     * The story (owner, 2026-10-12): the storyboard that used to open Home, on a page of
     * its own. The SAME view data as Home, from the same helper, so a figure the story
     * states can never disagree with the band it introduces.
     */
    public function digitalReformStory(Request $request)
    {
        return view('procurement.digital-reform-story',
            ['pagetitle' => "The story · Digital Services", 'metaDescription' => 'How New York City buys technology, told from its own contract records: where the money goes, who supplies it, and what comes up for renewal.', ] + $this->_overviewViewData($request));
    }

    /** Home's and the story's view data: the Overview's payload, its bands and the story's figures. */
    private function _overviewViewData(Request $request): array
    {
        // ⚠ These are the SAME dollar figures highlighted (is-accent) on the
        // Master Agreements and Products pages — not part of
        // digitalReformViewData()'s shared payload, since each of those pages
        // calls its own endpoint. Pulled here, cached like the shared payload,
        // so the card can never show a number that disagrees with the page it
        // links to (docs/DIGITAL-REFORM-REORG-PLAN.md).
        $maCeiling = self::_rememberValid('digital_reform_ma_ceiling', 86400, function () {
            $ma = DatabookAPI::reqOCE('/oce/digital-reform/masters', 15);
            // ⚠ `{"available": false}` is an array too: it would have cached a $0 ceiling.
            return self::_served($ma) && isset($ma['total_ceiling']) ? (float) $ma['total_ceiling'] : null;
        }, function ($v) { return $v !== null; });
        // ⚠⚠ THE SINGLE-FIGURE LENS CARD AND THE LICENCE-TOTAL SCALAR WERE
        // REMOVED WITH THE CARDS THEY FED (2026-09-16). `$dataLens` and
        // `$licTotalValue` each held one number for one numbered lens card; the
        // bands that replaced those cards read `$dataBlocks` and `$prodBlocks`,
        // which are supersets. Leaving the old keys would have left two cache
        // entries nothing reads — the "built and wired into nothing" defect this
        // repo has now found three times. Verified dead in BOTH directions
        // first: 0 references in the Overview AND 0 in the storyboard, which is
        // the check that matters because `$licStory`, `$maStory` and
        // `$maCeiling` ARE read there and look equally orphaned from the
        // Overview alone.

        // ⚠⚠ THE STORYBOARD USED TO TYPE THESE, AND THEY HAD DRIFTED. Its beat 05
        // read "$1.37B across 948 contracts covering 431 different products. Ten
        // products account for 79% of the money" — the figures from BEFORE #239's
        // full-population reclassification. Measured against the live endpoint
        // 2026-09-14: $1.77B, 1,601 contracts, 814 families, top-10 63.4%. Every
        // one understated, the product count by 47%.
        // ⚠ A NEW CACHE KEY, not the one beside it: `digital_reform_licenses_total_value`
        // stores a FLOAT, and reusing it for an array would let a warm cache hand
        // this code a number where it expects a map. A stale entry must not be
        // readable as the new shape.
        // v2: adds the reviewed open-source match total and the catalogue size (beat 09).
        // v3: adds beat 09's QGIS row (govoss.cat adopter count, licence, confidence),
        // which the beat typed as "69 ... the highest count" when it was 55 and fifth.
        // v4: the QGIS row, the FY-paid top-10 share AND `committed_contracts`, the
        // count of the set `committed` covers (three audit fixes of 2026-10-20, one shape).
        $licStory = self::_rememberValid('digital_reform_licenses_story_v5', 86400, function () {
            $lic = DatabookAPI::reqOCE('/oce/licenses', 15);
            if (!self::_served($lic) || !isset($lic['summary'], $lic['families'])) { return null; }
            $sum  = $lic['summary'] ?? [];
            $fams = $lic['families'] ?? [];
            $total = (float) ($sum['total_value'] ?? 0);
            $families = (int) ($sum['families'] ?? 0);
            // ⚠ The top-10 share is only computable when the served list is the
            // WHOLE list. If the payload ever starts capping `families`, a "top 10
            // of what we were sent" share is a different claim wearing the same
            // words — so it returns null and the page says nothing rather than
            // something plausible.
            // ⭐ On what Products ranks by (App\Custom\FamilyRank): FY paid once loaded,
            // the api's own `concentration_paid` (the Products strip's figure), else
            // committed. By committed this read 50% while Products said 66.9% (2026-10-20).
            $share = null;
            $sharePaid = \App\Custom\FamilyRank::paidRanked($lic) && isset($lic['concentration_paid']['top10']);
            if ($sharePaid) {
                $share = (float) $lic['concentration_paid']['top10'];
            } elseif ($total > 0 && $families > 0 && count($fams) === $families) {
                $top = array_slice(\App\Custom\FamilyRank::rank($fams, false), 0, 10);
                $share = 100.0 * array_sum(array_column($top, 'value')) / $total;
            }
            // ⚠ The storyboard names Esri ArcGIS as its worked consolidation
            // example, and its figures were typed: "24 contracts" against a
            // measured 23 on 2026-09-14. The family is looked up from the SAME
            // cached pull rather than re-fetched, and by KEY rather than by rank
            // — it is the example the copy names, not "the largest family"
            // (that is Microsoft), so a rank-based lookup would quietly swap the
            // subject of the sentence.
            $arc = null;
            foreach ($fams as $f) {
                if (($f['key'] ?? '') === 'Esri ArcGIS') { $arc = $f; break; }
            }
            // Beat 09's substitute, by the same KEY rule: the reviewed ArcGIS → QGIS row.
            // Its adopter count is govoss.cat's live figure, never a typed one.
            $qgis = null;
            foreach (($lic['oss']['curated'] ?? []) as $c) {
                if (($c['family'] ?? '') === 'Esri ArcGIS' && ($c['candidate'] ?? '') === 'QGIS') { $qgis = $c; break; }
            }
            // ⚠⚠ `committed` is COMMITTED money: 0 on a master agreement. The count
            // printed beside it must be the same set, ordinary contracts only — the
            // Story read "$1.4B across 2,155 contracts" with 346 masters in the 2,155
            // and none of their money in the $1.4B (audit H7, 2026-10-20). A payload
            // without the masters count yields no count, never the blended one.
            $nMasters = $sum['money']['masters'] ?? null;
            if ($nMasters === null) { return null; }
            return [
                'contracts'   => (int) ($sum['contracts'] ?? 0),
                'committed_contracts' => (int) ($sum['contracts'] ?? 0) - (int) $nMasters,
                'families'    => $families,
                'committed'   => $total,   // committed money: 0 on a master (licences' `value`)
                'top10_share' => $share,
                'top10_paid'  => $sharePaid,
                'top10_fy'    => $lic['summary']['money']['last_fy'] ?? null,
                // v5: how old the FY-paid order money is (App\Custom\MasterFigures).
                'as_of'       => $lic['as_of'] ?? [],
                // Beat 09 typed "1,995" and "$19.06M" (an August run over the
                // UNREVIEWED auto matches). Owner, 2026-10-02: reviewed strong
                // matches only, served by /oce/licenses `oss.reviewed_strong`.
                'oss_strong'  => isset($lic['oss']['reviewed_strong']['value'])
                    ? (float) $lic['oss']['reviewed_strong']['value'] : null,
                'oss_strong_families' => (int) ($lic['oss']['reviewed_strong']['families'] ?? 0),
                'catalogue_entries' => isset($lic['catalogue']['entries'])
                    ? (int) $lic['catalogue']['entries'] : null,
                'arcgis'      => $arc ? [
                    'value'     => (float) ($arc['value'] ?? 0),
                    'contracts' => (int) ($arc['contracts'] ?? 0),
                    'agencies'  => (int) ($arc['agencies'] ?? 0),
                ] : null,
                'qgis'        => $qgis ? [
                    'adopters'   => isset($qgis['gov_adopters']) ? (int) $qgis['gov_adopters'] : null,
                    'licence'    => (string) ($qgis['licence'] ?? ''),
                    'confidence' => (string) ($qgis['confidence'] ?? ''),
                ] : null,
            ];
        }, function ($v) { return $v !== null; });

        // ⚠⚠ THE STORYBOARD SAID "Only 22 of the City's 186 master agreements show
        // any payment under their own id at all". 22 is the number carrying a
        // Checkbook spend RECORD; the number showing an actual payment is 8.
        // Measured on the live endpoint 2026-09-14, and CLAUDE.md records the same
        // split. The sentence understated its own finding by conflating the two,
        // so both are served and the copy names each for what it is.
        // ⚠ Own cache key, not the float one beside it, for the reason given above.
        // ⚠⚠ v3 (audit M1/M2/H2/H3, 2026-10-20): `with_payment` read "show any payment under
        // their own id" off `spent`, which is Checkbook's spent-to-date for the agreement (the
        // sum of its orders), not a payment under its own id — 0 masters carry one. Now the
        // served Checkbook counts, named for what they are, the two universes (H2), and the
        // served worked example (the ELA's own row, never typed).
        $maStory = self::_rememberValid('digital_reform_masters_story_v3', 86400, function () {
            $ma = DatabookAPI::reqOCE('/oce/digital-reform/masters', 15);
            if (!self::_served($ma) || !isset($ma['rows'], $ma['checkbook'])) { return null; }
            return [
                'count'          => (int) ($ma['count'] ?? 0),
                'passport_count' => (int) ($ma['passport_count'] ?? 0),
                'checkbook_only' => (int) ($ma['checkbook_only'] ?? 0),
                'ceiling'        => (float) ($ma['total_ceiling'] ?? 0),
                'cb_with_spending' => (int) ($ma['checkbook']['with_spending'] ?? 0),
                'cb_spent_total' => (float) ($ma['checkbook']['spent_total'] ?? 0),
                'as_of'          => $ma['as_of'] ?? [],
                'example'        => self::_maWorkedExample($ma),
            ];
        }, function ($v) { return $v !== null; });

        // ⚠⚠ THE SECTION BLOCKS. Each one is built from the endpoint of the page
        // it links to, never recomputed here — the Overview owns no figure of
        // its own, which is what stops a block and its page disagreeing
        // (docs/DIGITAL-REFORM-REORG-PLAN.md). The only thing done here is the
        // presentational FOLD to five slices plus a disclosed remainder.
        // ⚠ Its own cache key per shape, never shared with the narrow scalar
        // entries above: a warm cache handing this code a float where it
        // expects a map is the trap those comments already name.
        $prodBlocks = self::_rememberValid('digital_reform_ov_products_v3', 86400, function () {
            $lic = DatabookAPI::reqOCE('/oce/licenses', 15);
            if (!self::_served($lic) || !isset($lic['families'])) { return null; }
            // ⚠ ONE fold, shared with the Products page, which leads with these
            // same three views (2026-09-23).
            return self::_productsBookBlocks($lic);
        }, function ($v) { return $v !== null; });

        $dataBlocks = self::_rememberValid('digital_reform_ov_data_v3', 86400, function () {
            $d = DatabookAPI::reqOCE('/oce/licenses/data', 15);
            return self::_dataBookBlocks(is_array($d) ? $d : []);
        }, function ($v) { return $v !== null; });

        // ⚠ KEY BUMPED TO _v2 WITH THE SHAPE. A 24h `Cache::remember` under the
        // old key would serve the old shape to the new markup for a day — the
        // band would read "not available" on a working stack, which is the most
        // confusing possible way to ship a redesign.
        $agrBlocks = self::_rememberValid('digital_reform_ov_agreements_v2', 86400, function () {
            $ma = DatabookAPI::reqOCE('/oce/digital-reform/masters', 15);
            return self::_agreementsBookBlocks(is_array($ma) ? $ma : []);
        }, function ($v) { return $v !== null; });

        // The two Contracts-band pies, folded from keys the shared payload
        // already carries — so they need no extra request and cannot disagree
        // with the composition figures the Contracts page publishes.
        $shared = $this->digitalReformViewData($request);

        return array_merge(
            $shared,
            self::_vendorsBookBlocks($shared),
            ['maCeiling' => $maCeiling, 'licStory' => $licStory,
             'maStory' => $maStory,
             'prodBlocks' => $prodBlocks, 'dataBlocks' => $dataBlocks, 'agrBlocks' => $agrBlocks],
            // ⚠ The Contracts band's pies come from the SAME helper the Contracts
            // page calls. The band is a preview of that page, so ONE owner: two
            // folds of one list is how a band and its page came to disagree.
            self::_contractsBookSlices($shared)
        );
    }


    /**
     * The Vendors book — vendors by the route carrying most of their value, and
     * the largest by awarded value. ONE builder for the Overview's Vendors band
     * AND the Vendors page, which leads with it (2026-09-23).
     *
     * ⚠ `$shared` must be the DEFAULT view (sorted by value, unfiltered, page 1):
     * the list is headed "Largest", and a reader's own sort or search on the
     * Vendors page would otherwise put arbitrary vendors under that heading.
     */
    private static function _vendorsBookBlocks(array $shared): array
    {
        return [
            // ⚠⚠ THE WEDGE IS `vendors`, NOT `value` — the owner's call, and the two
            // give different charts: by count the head is small-purchase (242
            // vendors), by money it is Renewal ($2.7B) with small-purchase sixth.
            // `_slices` is told which measure to fold on, so the chart and its
            // legend cannot disagree about what a slice means.
            // ⚠ "Not recorded" is greyed as an ABSTENTION. It is not a procurement
            // route, and colouring it as one would put a hue on "we do not know".
            'vm'       => $shared['vendor_methods'] ?? [],
            'vmSlices' => self::_slices($shared['vendor_methods']['items'] ?? [],
                                        'method', 'vendors', ['Not recorded']),
            // ⚠ RANKED BY COMMITTED money (never adding a master agreement's
            // registered amount, which is shown apart), not by payments: a
            // master-heavy vendor files its drawdowns under other contract ids.
            'vendTop'   => array_slice($shared['vendors']['vendors'] ?? [], 0, 8),
            'vendTotal' => (int) ($shared['vendors']['total'] ?? 0),
        ];
    }

    /** Bubble points for the Products page's fragmentation map. */
    private static function _fragPoints(array $caps, string $measure = 'value'): array
    {
        $caps = array_values(array_filter($caps, function ($r) { return ($r['key'] ?? '') !== 'other'; }));
        $maxV = 1.0;
        foreach ($caps as $r) { $maxV = max($maxV, (float) ($r[$measure] ?? 0)); }
        $out = ['many' => [], 'other' => []];
        foreach ($caps as $r) {
            $pt = ['x' => (int) ($r['products'] ?? 0), 'y' => (int) ($r['agencies'] ?? 0),
                   // Area, not radius, carries value: r grows with the square root.
                   'r' => round(4 + 22 * sqrt(((float) ($r[$measure] ?? 0)) / $maxV), 2),
                   'row' => ['key' => $r['key'] ?? '', 'label' => $r['label'] ?? ($r['key'] ?? ''),
                             'products' => (int) ($r['products'] ?? 0), 'agencies' => (int) ($r['agencies'] ?? 0),
                             'contracts' => (int) ($r['contracts'] ?? 0), 'value' => (float) ($r['value'] ?? 0),
                             'paid_last_fy' => isset($r['paid_last_fy']) ? (float) $r['paid_last_fy'] : null]];
            $out[!empty($r['fragmented']) ? 'many' : 'other'][] = $pt;
        }
        return $out;
    }

    /**
     * The Products "book": value by function, the largest families, value by
     * procurement route. ONE fold for the Overview's Products band AND the
     * Products page, which leads with the same three views — so the band can
     * never preview something the page does not show.
     */
    /**
     * The Agreements book — vendors holding the most running headroom, the
     * agreements running out soonest, ceiling running in each year. ONE builder
     * for the Overview's Agreements band AND the Agreements page, which leads
     * with it (2026-09-23). Null when the endpoint did not answer.
     */
    private static function _agreementsBookBlocks(array $ma): ?array
    {
        if (!($ma['available'] ?? false)) { return null; }
        // ⚠⚠ EVERY FIGURE HERE IS SERVED, NOT COMPUTED. "The Overview
        // computes nothing" — the active split, the vendor ranking, the
        // soonest list and the year series all come from the endpoint the
        // Agreements page reads, so the two cannot disagree.
        return [
            'vendors_active' => array_slice($ma['by_vendor_active'] ?? [], 0, 6),
            'vendors_active_n' => count($ma['by_vendor_active'] ?? []),
            'soonest'  => array_slice($ma['soonest'] ?? [], 0, 6),
            'by_year'  => $ma['ceiling_by_year'] ?? [],
            'active'   => $ma['active'] ?? ['count' => 0, 'ceiling' => 0],
            // Served (a parsed end date before today), never count - active (audit M3).
            'ended'    => (int) ($ma['ended'] ?? 0),
            'count'    => (int) ($ma['count'] ?? 0),
            // The two universes, so a master count says which (audit H2/M12).
            'passport_count' => (int) ($ma['passport_count'] ?? 0),
            'checkbook_only' => (int) ($ma['checkbook_only'] ?? 0),
            'ceiling'  => (float) ($ma['total_ceiling'] ?? 0),
            'vendors'  => (int) ($ma['vendors'] ?? 0),
            'agencies' => (int) ($ma['agencies'] ?? 0),
            // How old Checkbook's figures and the order totals are; the band prints it (audit M9).
            'as_of'    => $ma['as_of'] ?? [],
            // Agreements with any Checkbook figure ($0 included): the year card names it.
            'tracked'  => (int) ($ma['checkbook']['tracked'] ?? 0),
        ];
    }

    /**
     * The Agreements page's own two pies: ceiling by HOLDING agency, and ceiling
     * still running against ceiling on agreements that have ended.
     *
     * ⚠ Grouped on the RESOLVED org id where there is one, so an organisation
     * published under two spellings (DCAS, MOCJ) is one wedge, as on
     * /procurement/agencies; an unresolved name stands alone and never merges.
     * ⚠ Ceilings, never spend, and a pie of ceilings is part-to-whole of the
     * ceiling on the books — the only total these figures have.
     */
    private static function _agreementsSlices(array $ma): array
    {
        $by = [];
        foreach (($ma['rows'] ?? []) as $r) {
            $k = !empty($r['org_id']) ? 'org:' . $r['org_id'] : 'name:' . ($r['agency'] ?? '');
            if (!isset($by[$k])) {
                $by[$k] = ['label' => (string) ($r['agency'] ?? ''), 'value' => 0.0, 'top' => 0.0,
                           'slug' => (string) ($r['org_id'] ?? '')];
            }
            $c = (float) ($r['ceiling'] ?? 0);
            $by[$k]['value'] += $c;
            // The label is the spelling carrying the most ceiling.
            if ($c > $by[$k]['top']) { $by[$k]['top'] = $c; $by[$k]['label'] = (string) ($r['agency'] ?? ''); }
        }
        $total  = (float) ($ma['total_ceiling'] ?? 0);
        $active = (float) ($ma['active']['ceiling'] ?? 0);
        // The largest holder and its share, for the chart note: one agency holds
        // nearly all of it, and a pie alone leaves the reader to estimate how much.
        $topAg = null;
        foreach ($by as $g) { if ($topAg === null || $g['value'] > $topAg['value']) { $topAg = $g; } }
        return [
            'top_agency' => $topAg ? $topAg['label'] : '',
            'top_share'  => ($topAg && $total > 0) ? round(100 * $topAg['value'] / $total) : null,
            'agency' => self::_slices(array_values($by), 'label', 'value', [], 'slug'),
            // Ended is derived by SUBTRACTION from the served total, never a second
            // predicate, so the two wedges close on the ceiling tile by construction.
            'status' => self::_slices([
                ['label' => 'Still running', 'value' => $active],
                ['label' => 'Ended', 'value' => max(0.0, $total - $active)],
            ], 'label', 'value'),
            'active_n' => (int) ($ma['active']['count'] ?? 0),
        ];
    }

    /**
     * The Data book — value by kind, the largest data products, data spend by
     * agency. ONE builder for the Overview's Data band AND the Data page, which
     * leads with it (2026-09-23). Null when the lens did not answer.
     *
     * ⚠ The CONTENT half only, like every figure in the band: the lens's two
     * halves overlap by design and a block spanning both would be the one sum
     * the Data page exists to refuse.
     */
    private static function _dataBookBlocks(array $d): ?array
    {
        if (!($d['available'] ?? false)) { return null; }
        $c = $d['content'] ?? [];
        // ⭐ Ranked and shared on FY paid once loaded (App\Custom\FamilyRank), as the
        // Products page is: by committed INRIX read "largest" and DOE, which buys
        // through master agreements, read $0.
        $paid = \App\Custom\FamilyRank::paidLoaded($c['money'] ?? []);
        $by = \App\Custom\FamilyRank::measure($paid);
        return [
            'paid'     => $paid,
            'fy'       => $c['money']['last_fy'] ?? null,
            'as_of'    => $d['as_of'] ?? [],   // how old the order money is (MasterFigures)
            'paid_total' => (float) ($c['money']['paid_last_fy'] ?? 0),
            // ⚠ BOTH abstentions take the neutral, and they stay APART:
            // "classified, function not identifiable" and "never classified"
            // are different claims, which is why the endpoint keeps two keys.
            // ⚠ Same capability vocabulary as Products, so the same route —
            // but the NEVER-TAGGED rows carry an empty key and have no page,
            // so they must not produce a link. `_slices` emits '' there and
            // the view skips it.
            'kind'     => self::_slices($c['by_kind'] ?? [], 'label', $by,
                                       ['Function not identified', 'Not yet tagged'], 'key'),
            'agency'   => self::_slices($c['by_agency'] ?? [], 'key', $by,
                                        ['Agency not recorded'], 'org_id'),
            'products' => array_slice(\App\Custom\FamilyRank::rank($c['rows'] ?? [], $paid), 0, 8),
            'value'    => (float) ($c['value'] ?? 0),
            'contracts'=> (int) ($c['contracts'] ?? 0),
            'families' => (int) ($c['families'] ?? 0),
        ];
    }

    /**
     * The tools half as a chart: per data-work function, the value bought as a
     * tool and the value bought as data, as two stacked series. Built HERE so
     * the chart script derives nothing.
     *
     * ⚠ Stacking is a WITHIN-ROW sum — each bar is the row total the Products
     * function table publishes. Nothing here adds ACROSS rows or across halves.
     */
    private static function _dataToolSplit(array $d): array
    {
        $rows = array_values(array_filter($d['tools']['rows'] ?? [], function ($r) {
            return ((float) ($r['value'] ?? 0)) > 0;
        }));
        return [
            'labels'  => array_map(function ($r) { return (string) ($r['label'] ?? ''); }, $rows),
            'keys'    => array_map(function ($r) { return (string) ($r['key'] ?? ''); }, $rows),
            'tool'    => array_map(function ($r) { return (float) ($r['tool_value'] ?? 0); }, $rows),
            'content' => array_map(function ($r) { return (float) ($r['content_value'] ?? 0); }, $rows),
        ];
    }

    /** An org's display name (the profile's own rule), or '' when unknown. */
    private static function _orgLabel(int $org): string
    {
        $o = (DatabookAPI::req("/get/orgs/profile/{$org}") ?: [])[0] ?? [];
        return \App\Custom\OrgName::shown($o);
    }

    /**
     * Every purchase kind as a bar, largest first, never folded. Shaped like a
     * `_slices` block (`items` with label / slug / grey) so the link rule stays
     * with its one owner, SliceLinks; each item also carries its value, contract
     * count and share of the whole. "Not yet classified" is the classifier's
     * abstention: `grey`, so it takes the neutral and never becomes a link.
     */
    private static function _kindBars(array $rows, string $measure = 'value'): array
    {
        $unclassified = \App\Custom\PurchaseClass::label('(unclassified)');
        $items = [];
        foreach ($rows as $r) {
            $v = (float) ($r[$measure] ?? 0);
            if ($v <= 0) { continue; }
            $label = \App\Custom\PurchaseClass::label((string) ($r['key'] ?? ''));
            $items[] = ['label' => $label, 'value' => $v, 'contracts' => (int) ($r['contracts'] ?? 0),
                        'slug' => (string) ($r['key'] ?? ''), 'grey' => $label === $unclassified];
        }
        usort($items, function ($a, $b) { return $b['value'] <=> $a['value']; });
        $total = array_sum(array_column($items, 'value'));
        foreach ($items as &$it) {
            $it['share'] = $total > 0 ? round(100 * $it['value'] / $total, 1) : 0.0;
        }
        unset($it);
        return ['items' => $items, 'total' => $total,
                'max' => $items ? $items[0]['value'] : 0.0];
    }

    private static function _productsBookBlocks(array $lic): array
    {
        // ⭐ Every pie, bar and list here measures what the families are RANKED by
        // (App\Custom\FamilyRank): FY paid once loaded. By committed the function pie
        // left out Office productivity (52.3% of FY2026 paid, 0.8% of committed) and
        // the route pie showed the master-agreement routes at $0.
        $paid = \App\Custom\FamilyRank::paidRanked($lic);
        $by = \App\Custom\FamilyRank::measure($paid);
        return [
            'paid'      => $paid,
            'fy'        => $lic['summary']['money']['last_fy'] ?? null,
            'as_of'     => $lic['as_of'] ?? [],   // how old the master figures are (MasterFigures)
            // "Function not identified" is the classifier's abstention, so it
            // takes the neutral wherever it ranks — it is not a function.
            // ⚠ `key` carries the slug for both of these — the capability
            // route is `[a-z0-9-]+` and by_capability keys already match it.
            // Verified 2026-09-16 that every head key resolves 200; a link
            // landing on a 404 is worse than plain text, and this repo has
            // shipped that three times.
            'functions' => self::_slices($lic['by_capability'] ?? [], 'label', $by,
                                         ['Function not identified'], 'key'),
            'route'     => self::_slices($lic['by_method'] ?? [], 'key', $by, [], 'key'),
            // ⚠⚠ THE FUNCTION VIEW DOES NOT COVER EVERYTHING, AND THE PAGE HAS
            // TO SAY SO. Measured 2026-09-16: `by_capability` carries 1,432 of
            // 1,601 contracts and $1,734.0M of $1,770.4M — 169 contracts /
            // $36.5M have NO capability row at all. That is a different
            // absence from the "Function not identified" row inside the chart
            // ($137M), which is a contract classified and found unidentifiable.
            // Never-classified and classified-as-unidentifiable are different
            // claims; folding them together reports an unanswered question as
            // an answered one. Served, never typed, so it moves with the data.
            // ⚠ A COVERAGE statement, so committed by design and labelled so: which
            // contracts carry a function at all. The wedges are on `$by`.
            'fn_value'  => array_sum(array_map(function ($r) { return (float) ($r['value'] ?? 0); },
                                               $lic['by_capability'] ?? [])),
            'fn_contracts' => array_sum(array_map(function ($r) { return (int) ($r['contracts'] ?? 0); },
                                                  $lic['by_capability'] ?? [])),
            // A LIST, not a pie: 814 families is far past the point where a
            // part-to-whole reads, and the top one alone is 36% of the money.
            // ⚠ Ranked as the Products table is (App\Custom\FamilyRank): FY paid once
            // loaded. The api's committed order put NICE first and left Microsoft out.
            'families'  => array_slice(\App\Custom\FamilyRank::ranked($lic), 0, 8),
            'families_paid' => \App\Custom\FamilyRank::paidRanked($lic),
            'families_fy'   => $lic['summary']['money']['last_fy'] ?? null,
            // Value by KIND of purchase (the class lens), for the Products page's
            // middle chart. Labels from the one owner; "Not yet classified" is an
            // abstention and takes the neutral.
            // Value by KIND of purchase (the class lens), for the Products page's
            // middle chart — BARS since 2026-09-25 (Products gap #1), so EVERY kind
            // shows: the pie folded 8 kinds to top 5 + "others", hiding cloud
            // infrastructure, OSS support and professional services, and one kind
            // is 58% of the value. See _kindBars.
            'kinds'     => self::_kindBars($lic['by_class'] ?? [], $by),
            'summary'   => $lic['summary'] ?? [],
            'totals'    => $lic['totals'] ?? [],
        ];
    }

    /**
     * The "whole book" pies — value by agency and value by type — shared by the
     * Overview's Contracts band and the Contracts page, which leads with them.
     *
     * ⚠ Folded from keys the shared payload already carries, so neither page
     * needs an extra request and the two cannot fold one list two ways.
     */
    private static function _contractsBookSlices(array $shared): array
    {
        $agRows = [];
        $agC = $shared['charts']['agencies'] ?? [];
        foreach (($agC['labels'] ?? []) as $i => $lab) {
            // ⚠ `slug` carries the ORG ID here, not a url slug — `_slices` is
            // generic about what it forwards and the view decides the target.
            $agRows[] = ['label' => $lab, 'value' => (float) ($agC['values'][$i] ?? 0),
                         'slug'  => (string) ($agC['org_ids'][$i] ?? '')];
        }
        // ⚠ "Type" is the COMPOSITION SEGMENT — one bucket per contract, so these
        // sum to the universe. NOT function_category (46 buckets) and not
        // contract kind; this section has shipped two things under one name.
        $segRows = [];
        foreach (($shared['composition']['segments'] ?? []) as $sg) {
            $segRows[] = ['label' => $sg['segment'] ?? '', 'value' => (float) ($sg['value'] ?? 0),
                          'slug'  => $sg['slug'] ?? ''];
        }
        return [
            'ovAgencySlices' => self::_slices($agRows, 'label', 'value', [], 'slug'),
            'ovTypeSlices'   => self::_slices($segRows, 'label', 'value', [], 'slug'),
        ];
    }

    /**
     * Fold a served, value-sorted list into a part-to-whole slice set.
     *
     * ⚠⚠ THE CAP IS FIVE BECAUSE THE PALETTE IS FIVE. `DBChart.slice` carries
     * exactly five validated hues — no ordering of the ten brand hues passes
     * the CVD/contrast checks at six — so a sixth category is the REMAINDER,
     * in gray, never a generated colour.
     *
     * ⚠ THE REMAINDER IS DISCLOSED, NOT DROPPED. `other_count` is returned so
     * the caller can name how many rows it folds, and the slices always sum to
     * the list's own total — which is what lets the pie reconcile against the
     * figure the linked page publishes. A capped list presented as a whole is
     * the defect this section already paid for on `by_vendor` (25 of 408 under
     * a heading implying all of them).
     *
     * ⚠ ONE OWNER for every pie on the Overview. Five folds written five times
     * is five chances for one of them to drop its remainder silently.
     *
     * @param  array  $rows    served rows, already sorted by value descending
     * @param  string $labelK  key holding the display label
     * @param  string $valueK  key holding the value
     * @param  array  $greyKeys labels that mean "not identified" and must take
     *                          the neutral rather than a categorical hue
     */
    private static function _slices(array $rows, string $labelK, string $valueK,
                                   array $greyKeys = [], string $slugK = '')
    {
        $clean = [];
        foreach ($rows as $r) {
            $v = (float) ($r[$valueK] ?? 0);
            if ($v <= 0) { continue; }                 // a zero slice draws nothing
            $clean[] = ['label' => (string) ($r[$labelK] ?? ''), 'value' => $v,
                        'slug'  => $slugK === '' ? '' : (string) ($r[$slugK] ?? '')];
        }
        usort($clean, function ($a, $b) { return $b['value'] <=> $a['value']; });
        $total = 0.0;
        // ⚠⚠ THE ABSTENTION'S SHARE IS COUNTED HERE, OVER THE UNFOLDED ROWS, and the
        // page prints it: a grey row that ranks sixth or lower is inside "N others"
        // after the fold, so a share summed from `values` misses it (audit 2026-10-20,
        // H12: "55% carries no identified kind", truly 57% with "Not yet tagged"
        // folded away). Numerator and denominator are the same set — test_slice_shares.py.
        $greyValue = 0.0;
        foreach ($clean as $c) {
            $total += $c['value'];
            if (in_array($c['label'], $greyKeys, true)) { $greyValue += $c['value']; }
        }

        $head = array_slice($clean, 0, 5);
        $tail = array_slice($clean, 5);
        $tailValue = 0.0;
        foreach ($tail as $t) { $tailValue += $t['value']; }

        $labels = [];
        $values = [];
        $colors = [];
        // ⚠ THE DRILL-DOWN LIVES HERE, and it is a LIST of real links rendered
        // beside the chart rather than a click handler on the canvas. A canvas
        // onClick is invisible to the keyboard and to a screen reader, and this
        // is the only route from the Overview to a segment-filtered contract
        // list — `techsegments.resolve_slug` and the `contract_segment`
        // parameter have no other consumer, so losing it would leave a whole
        // filter built and wired to nothing.
        $items = [];
        foreach ($head as $i => $c) {
            $labels[] = $c['label'];
            $values[] = $c['value'];
            // A row that means "we do not know" keeps the neutral wherever it ranks.
            // ⚠ 'UNKNOWN' (an abstention) and 'OTHER' (the fold) are separate
            // markers, because they are separate claims — one grey for both put
            // two meanings on one wedge colour.
            $grey = in_array($c['label'], $greyKeys, true);
            $colors[] = $grey ? 'UNKNOWN' : $i;
            // ⚠⚠ `color` RIDES ON THE ITEM because the items ARE the legend now.
            // The canvas legend is off (it duplicated these entries as dead
            // text), so each entry paints its own swatch — from `DBChart.slice`
            // via the SAME resolver the arcs use, never a second colour list.
            $items[] = ['label' => $c['label'], 'value' => $c['value'],
                        'slug' => $c['slug'], 'grey' => $grey,
                        'color' => $grey ? 'UNKNOWN' : $i];
        }
        if ($tailValue > 0) {
            $labels[] = count($tail) . ' others';
            $values[] = $tailValue;
            $colors[] = 'OTHER';   // the fold, not an abstention
            // ⚠⚠ THE FOLD IS AN ITEM TOO, and it has to be. With the canvas
            // legend off, an arc that appears in no item is an arc with NO
            // legend entry — and the always-present legend is the SECONDARY
            // ENCODING the dataviz validator's colour-vision check requires, not
            // decoration. It carries no slug, so it renders as text: a fold is
            // not somewhere you can go.
            $items[] = ['label' => count($tail) . ' others', 'value' => $tailValue,
                        'slug' => '', 'grey' => true, 'color' => 'OTHER'];
        }
        return [
            'labels'      => $labels,
            'values'      => $values,
            'colors'      => $colors,          // int = slice index | 'OTHER' fold | 'UNKNOWN'
            'items'       => $items,          // head slices, with slugs where they exist
            'other_count' => count($tail),
            'total'       => $total,
            'shown'       => count($head),
            'rows'        => count($clean),
            'grey_value'  => $greyValue,      // every abstention row, folded or not
            'grey_share'  => $total > 0 ? 100 * $greyValue / $total : 0.0,
        ];
    }

    /**
     * Dedicated page for the Renewal Review Queue (contracts expiring before 2030).
     */
    public function digitalReformExpiring(Request $request)
    {
        // ⚠ The Renewal Review Queue moved to its own page (2026-09-23). A
        // Contracts URL carrying a queue parameter is an old queue link — shared
        // in email, linked from the Products pages — so it is sent there with
        // its query string rather than landing on a page that ignores it.
        if (count(array_intersect(array_keys($request->query()), self::QUEUE_PARAMS)) > 0) {
            return redirect(\App\Custom\WorkspaceMoves::renewals($request->query()));
        }
        $shared = $this->digitalReformViewData($request);
        return view('procurement.digital-reform-expiring', array_merge(
            ['pagetitle' => "Contracts · Digital Services", 'metaDescription' => "New York City's digital service contracts: what each buys, its vendor, value and term, and which are coming up for renewal.", ],
            $shared,
            // The page leads with the same "whole book" the Overview's band
            // previews, folded by the same helper.
            self::_contractsBookSlices($shared)
        ));
    }

    /** POST /review/renewals/{contract}/evidence: save one of the person's own Ask answers
     *  as evidence for a question (from the chat page, as JSON). */
    public function digitalReformReviewEvidence(Request $request, string $contract)
    {
        $payload = ['record_id' => (int) $request->input('record_id'), 'question_id' => $request->textInput('question_id')];
        [$s, $b] = DatabookAPI::adminReq('/contract-review/' . rawurlencode($contract) . '/evidence', 'post', $payload, 15);
        return response()->json(is_array($b) ? $b : ['detail' => 'unavailable'], $s ?: 503);
    }

    /** POST /review/renewals/{contract}/evidence/{evidence}/remove (a form on the contract page). */
    public function digitalReformReviewEvidenceRemove(Request $request, string $contract, string $evidence)
    {
        [$s] = DatabookAPI::adminReq('/contract-review/' . rawurlencode($contract) . '/evidence/' . (int) $evidence . '/remove', 'post', null, 15);
        return redirect(\App\Custom\WorkspaceMoves::renewal($contract))
            ->with($s === 200 ? 'review_ok' : 'review_error', $s === 200 ? 'Removed from your evidence.' : "That couldn't be removed just now.");
    }

    /** POST /review/renewals/{contract}/feedback: "Not useful" (from the chat page, as JSON). */
    public function digitalReformReviewFeedback(Request $request, string $contract)
    {
        $payload = ['question_id' => $request->textInput('question_id'), 'useful' => false];
        if ($request->filled('record_id'))
            $payload['record_id'] = (int) $request->input('record_id');
        [$s, $b] = DatabookAPI::adminReq('/contract-review/' . rawurlencode($contract) . '/feedback', 'post', $payload, 10);
        return response()->json(is_array($b) ? $b : ['detail' => 'unavailable'], $s ?: 503);
    }

    /**
     * Bumped by every decision on volunteer contributions (Review::decide), so the
     * Digital Services payloads, cached here for 24h, are fetched again: an
     * accepted category changes scope, filters and totals.
     */
    public static function annotationGeneration(): int
    {
        return (int) \Illuminate\Support\Facades\Cache::get('digital_reform_generation', 0);
    }

    /**
     * The filtered queue as CSV — every matching row, not the visible page.
     *
     * ⚠ Not cached here: it is one request a reviewer makes on purpose, and a
     * cached export keyed on every filter is the cache-minting shape #321 found.
     * The API caps the page at QUEUE_EXPORT_LIMIT; the count it reports is
     * compared with the rows received, and a short export says so in its last
     * line rather than passing as complete.
     */
    public function digitalReformReviewExport(Request $request)
    {
        $qs = [];
        foreach (self::QUEUE_PARAMS as $k) {
            if (!in_array($k, ['expiring_page', 'expiring_limit'], true) && $request->filled($k)) {
                $qs[$k] = $request->textInput($k);
            }
        }
        $qs['expiring_page'] = 1;
        $qs['expiring_limit'] = self::QUEUE_EXPORT_LIMIT;
        // Keep the other blocks small: only the queue is wanted.
        $qs['vendor_limit'] = 1;
        $qs['contract_limit'] = 1;
        $all = DatabookAPI::reqOCE('/oce/digital-reform/all?' . http_build_query($qs), 60);
        $exp = is_array($all) ? ($all['expiring'] ?? null) : null;
        if (!is_array($exp)) {
            abort(503, 'The queue is unavailable right now.');
        }
        $rows = $exp['contracts'] ?? [];
        $total = (int) ($exp['total'] ?? count($rows));
        $flagLabels = array_map(function ($f) { return $f['label']; }, self::QUEUE_FLAGS);

        $cols = ['contract_id', 'vendor_name', 'agency', 'contract_title', 'start_date', 'end_date',
                 'days_to_expiry', 'award_amount', 'current_amount', 'value', 'amount_kind',
                 'procurement_method', 'function_category', 'is_license', 'license_family',
                 'purchase_class', 'build_vs_buy', 'spent', 'utilization', 'epin', 'review_flags'];
        return response()->streamDownload(function () use ($rows, $cols, $total, $flagLabels) {
            $out = fopen('php://output', 'w');
            fputcsv($out, $cols);
            foreach ($rows as $r) {
                $flags = array_map(function ($f) use ($flagLabels) {
                    return $flagLabels[$f['key'] ?? ''] ?? ($f['label'] ?? '');
                }, $r['flags'] ?? []);
                $line = [];
                foreach ($cols as $c) {
                    if ($c === 'review_flags') { $line[] = implode('; ', $flags); continue; }
                    $v = $r[$c] ?? '';
                    $line[] = is_bool($v) ? ($v ? 'yes' : 'no') : (is_array($v) ? '' : $v);
                }
                fputcsv($out, $line);
            }
            // ⚠ A truncated export must not read as complete.
            if (count($rows) < $total) {
                fputcsv($out, ['NOTE: ' . count($rows) . ' of ' . $total
                    . ' matching contracts exported; narrow the filters for the rest.']);
            }
            fclose($out);
        }, 'renewal-review-queue.csv', ['Content-Type' => 'text/csv; charset=UTF-8']);
    }

    /**
     * Section search (reorg Phase 6) — JSON for the Overview's search box.
     *
     * ⚠ A thin proxy on purpose: the browser must not call the API host directly
     * (that is a different origin and the app's FAPI credential never reaches the
     * client), and the scoped endpoint is cheap enough to hit per keystroke-batch.
     */
    public function digitalReformSearch(Request $request)
    {
        $q = trim($request->textInput('q', ''));
        if ($q === '' || mb_strlen($q) < 2) {
            return response()->json(['query' => $q, 'groups' => [], 'total' => 0]);
        }
        $res = DatabookAPI::reqOCE('/oce/digital-reform/search?q=' . urlencode($q), 8);
        if (!is_array($res)) {
            // ⚠ 200 with an explicit flag, never a 500: a search box that errors
            // out is worse than one that says it is unavailable.
            return response()->json(['query' => $q, 'groups' => [], 'total' => 0,
                                     'unavailable' => true]);
        }
        return response()->json($res);
    }

    /**
     * Vendors of the technology universe (reorg Phase 1). The table moved here
     * from the Overview's tabs; it reads the same shared payload, so the figures
     * cannot diverge from the Overview's tiles.
     */
    public function digitalReformVendors(Request $request)
    {
        $shared = $this->digitalReformViewData($request);
        // The band always shows the DEFAULT ranking, whatever the table below is
        // sorted or searched by. With no vendor parameters that is this same
        // payload; otherwise it is the bare page's, which is the same cache entry
        // a visit with no query string uses.
        $default = true;
        foreach (['vendor_q', 'vendor_page', 'vendor_sort', 'vendor_order'] as $k) {
            if ($request->filled($k)) { $default = false; }
        }
        $bandShared = $default ? $shared : $this->digitalReformViewData(Request::create($request->url()));
        // Where the vendors are headquartered (owner, 2026-09-30): its own small
        // endpoint, cached like the section's other payloads; a failure is kept 60s.
        // A review decision at /admin/vendor-hq forgets it (VENDOR_LOCATIONS_CACHE_KEY).
        $vendorLoc = self::_rememberValid(self::VENDOR_LOCATIONS_CACHE_KEY, 21600, function () {
            $v = DatabookAPI::reqOCE('/oce/digital-reform/vendor-locations', 20);
            return self::_served($v) && isset($v['states'], $v['countries']) ? $v : null;
        }, function ($v) { return $v !== null; });
        return view('procurement.digital-reform-vendors', array_merge(
            ['pagetitle' => "Vendors · Digital Services", 'metaDescription' => "The companies that supply New York City's technology: their contracts, agencies and the software they license to the City.", 'vendorLoc' => $vendorLoc,
             'licBy' => self::_licensesBy()],
            $shared,
            self::_vendorsBookBlocks($bandShared)
        ));
    }

    /**
     * "What data does the City buy?" — the section plan's §5c Phase A lens.
     *
     * Its own small endpoint, like Master Agreements, because the Products
     * payload carries nothing at this grain. ⚠ The page shows TWO halves that
     * OVERLAP by $23.2M — imagery filed under GIS is both data the City buys and
     * a row in the GIS total — so the view must never add them, and the API
     * deliberately serves no key that does.
     */
    public function digitalReformData(Request $request)
    {
        $d = DatabookAPI::reqOCE('/oce/licenses/data', 15);
        if (!is_array($d)) {
            $d = ['available' => false];
        }
        return view('procurement.digital-reform-data', [
            'pagetitle' => 'What data the City buys · Digital Services', 'metaDescription' => 'The data New York City buys from vendors: subscriptions, feeds and research services, by agency and contract.', 
            'd'         => $d,
            // The same three views the Overview's Data band previews.
            'dataBlocks' => self::_dataBookBlocks($d),
            'toolSplit'  => self::_dataToolSplit($d),
        ]);
    }

    /**
     * The call-center lens: what the City buys when it buys a phone line, and
     * where this section's own technology boundary falls across it.
     *
     * ⚠⚠ THE OUTSIDE HALF IS NOT TECHNOLOGY SPENDING and must never be added to
     * any figure on the rest of the section. It is money the classification has
     * deliberately excluded; the lens shows it so the boundary is legible, not
     * so it can be counted back in.
     */
    /**
     * Agencies: every org in the section's contract scope, ranked by value, each
     * row linking to that org's Digital Services tab. ⚠ Every figure is read from
     * the org's OWN slice API-side (/oce/digital-reform/agencies), so a row and
     * the tab it links to cannot disagree. A cold build runs in the background
     * and serves `pending`; that answer is never cached here.
     */
    public function digitalReformAgencies(Request $request)
    {
        $d = DatabookAPI::reqOCE('/oce/digital-reform/agencies', 15);
        if (!is_array($d)) {
            $d = ['available' => false];
        }
        return view('procurement.digital-reform-agencies', [
            'pagetitle' => 'Agencies · Digital Services', 'metaDescription' => "Each New York City agency's technology spending: its digital service contracts, software products and vendors.", 
            'd'         => $d,
            'licBy'     => self::_licensesBy(),
        ]);
    }

    public function digitalReformCallCenters(Request $request)
    {
        $d = DatabookAPI::reqOCE('/oce/digital-reform/call-centers', 15);
        if (!is_array($d)) {
            $d = ['available' => false];
        }
        return view('procurement.digital-reform-call-centers', [
            'pagetitle' => 'What the City buys when it buys a phone line',
            'metaDescription' => "New York City's contracts for services the public reaches by telephone, and where the Digital Services boundary falls across them.",
            'd'         => $d,
        ]);
    }

    /**
     * Master Agreements: registered MA/MMA instruments in the technology
     * universe. Reads its own small endpoint (cached API-side) — deliberately
     * NOT digitalReformViewData, whose payload carries nothing at master grain.
     * ⚠ Every figure on this page is a CEILING; the view must never present one
     * as spend (modules/contractkind is the API-side owner of that split).
     */
    public function digitalReformMasterAgreements(Request $request)
    {
        $ma = DatabookAPI::reqOCE('/oce/digital-reform/masters', 15);
        if (!is_array($ma)) {
            $ma = ['available' => false];
        }
        // ⚠ AGREEMENTS IN THE PIPELINE moved here from the Contracts page
        // (2026-09-23): agreements PASSPort has not registered yet. Read from the
        // section's shared payload, never a second query — `pipelinevehicles` is
        // the one owner of that figure. With no query string this is the same
        // cache entry the bare Contracts page uses.
        $pipe = $this->digitalReformViewData($request)['pipeline'] ?? [];

        // For each pending agreement, the REGISTERED masters held by the same
        // vendor at the same agency. ⚠ A FACT, not a succession claim: the page
        // says "registered with the same vendor and agency", because nothing in
        // PASSPort links a pending agreement to the one it may replace (measured:
        // 0 of 2,427 unregistered EPINs match a registered master's EPIN).
        $regBy = [];
        foreach (($ma['rows'] ?? []) as $r) {
            $regBy[($r['vendor_name'] ?? '') . '|' . ($r['agency'] ?? '')][] = $r;
        }
        // ⚠ A pending agreement whose START DATE passed more than TWO YEARS ago is
        // flagged, not hidden: T-Mobile's $244.2M telecom agreement has read
        // "In Progress" since 01/01/2017. The threshold is stated on the page.
        // ⚠⚠ Two years, not one, and measured: registering after the start date is
        // routine in NYC, and at one year 35 of the 58 rows shown carried the
        // badge — a flag on 60% of rows marks nothing.
        $staleBefore = \Carbon\Carbon::today()->subYears(2);
        $rows = [];
        foreach (($pipe['rows'] ?? []) as $p) {
            $reg = $regBy[($p['vendor_name'] ?? '') . '|' . ($p['agency'] ?? '')] ?? [];
            usort($reg, function ($a, $b) {
                return strcmp(self::_mdyKey($b['end_date'] ?? ''), self::_mdyKey($a['end_date'] ?? ''));
            });
            $start = \DateTime::createFromFormat('m/d/Y', (string) ($p['start_date'] ?? ''));
            $p['registered'] = array_slice($reg, 0, 3);
            $p['registered_n'] = count($reg);
            $p['stale'] = $start !== false && $start < $staleBefore;
            $rows[] = $p;
        }
        $pipe['rows'] = $rows;
        $pipe['stale_n'] = count(array_filter($rows, function ($r) { return $r['stale']; }));
        $pipe['matched_n'] = count(array_filter($rows, function ($r) { return $r['registered_n'] > 0; }));

        // Requirements contracts whose spending ran past their registered estimate: information,
        // never a finding (2026-10-18). Its own section; unavailable hides only that section.
        $reqEst = DatabookAPI::reqOCE('/oce/licenses/requirements-estimates?limit=25', 15);
        if (!is_array($reqEst)) {
            $reqEst = ['available' => false];
        }

        return view('procurement.digital-reform-agreements', [
            'pagetitle' => 'Master agreements · Digital Services', 'metaDescription' => "New York City's technology master agreements: the registered amount of each, the orders placed under it and what was paid.", 
            'ma'        => $ma,
            'pipe'      => $pipe,
            'reqEst'    => $reqEst,
            // The same three views the Overview's Agreements band previews.
            'agrBlocks' => self::_agreementsBookBlocks($ma),
            'agrSlices' => self::_agreementsSlices($ma),
            'maExample' => self::_maWorkedExample($ma),
        ]);
    }

    /**
     * The worked example the Story's beat 07 and the Master agreements page both teach
     * with: the Citywide Microsoft ELA, found by its contract id (the example the copy
     * names, as beat 09 finds Esri ArcGIS by key, never by rank). Its figures are the
     * masters payload's own; both pages typed them ("$573.8M", "$0", "Dell $1.86B across
     * 29,822 ids") and they had drifted: the ELA has orders traced to it since #832.
     * Null when the row is absent — the copy then drops the figures, never guesses.
     */
    const MA_WORKED_EXAMPLE_ID = 'MA1-858-20268802305';

    public static function _maWorkedExample($ma): ?array
    {
        foreach ((is_array($ma) ? ($ma['rows'] ?? []) : []) as $r) {
            if (($r['contract_id'] ?? '') !== self::MA_WORKED_EXAMPLE_ID) { continue; }
            return [
                'name'       => 'Citywide Microsoft ELA',
                'registered' => (float) ($r['ceiling'] ?? 0),
                'own_paid'   => isset($r['spent']) ? (float) $r['spent'] : null,
                'orders_paid'=> isset($r['paid_orders']) ? (float) $r['paid_orders'] : null,
                'href'       => route('research.digital-reform.agreement', ['id' => $r['contract_id']]),
            ];
        }
        return null;
    }

    /**
     * One master agreement (2026-10-16): its record, and what was bought under it by
     * fiscal year, by ordering agency and by order, from the orders traced to it through
     * Checkbook's parent_contract_id (/oce/licenses/master-orders). Nothing is computed
     * here: the api's figures, as the Products page states them.
     *
     * ⚠ Only the Products page's masters are traced. Any other technology master (the
     * Master agreements list holds all of them) shows its record and "not tracked here",
     * never $0. An id that is neither is a 404.
     */
    public function digitalReformMasterAgreement(Request $request, string $id)
    {
        $key = \App\Custom\MasterAgreementPage::key($id);
        if (!\App\Custom\MasterAgreementPage::isMaster($key)) {
            abort(404);
        }
        if ($id !== $key) {
            return redirect()->route('research.digital-reform.agreement', ['id' => $key], 301);
        }
        $data = self::_rememberValid('ds_master_page:' . $key, 600, function () use ($key) {
            $mo = DatabookAPI::reqOCE('/oce/licenses/master-orders?master=' . urlencode($key) . '&limit=25', 15);
            $ma = DatabookAPI::reqOCE('/oce/digital-reform/masters', 15);
            if (!is_array($mo) && !is_array($ma)) {
                return ['available' => false];
            }
            $rec = null;
            foreach ((is_array($ma) ? ($ma['rows'] ?? []) : []) as $r) {
                if (\App\Custom\MasterAgreementPage::key($r['contract_id'] ?? '') === $key) {
                    $rec = $r;
                    break;
                }
            }
            $m = is_array($mo) ? (($mo['masters'] ?? [])[0] ?? null) : null;
            return ['available' => true, 'record' => $rec, 'master' => $m,
                    'as_of' => is_array($mo) ? ($mo['as_of'] ?? []) : [],
                    'paid_loaded' => is_array($mo) ? (bool) ($mo['paid_loaded'] ?? false) : false,
                    'orders_api' => is_array($mo)];
        }, function ($v) {
            return ($v['available'] ?? false) && ($v['orders_api'] ?? false) && ($v['paid_loaded'] ?? false);
        });
        if (($data['available'] ?? false) && $data['record'] === null && $data['master'] === null) {
            abort(404);
        }
        $m = $data['master'] ?? null;
        $rec = $data['record'] ?? null;
        $maTitle = trim((string) ($m['title'] ?? ($rec['title'] ?? '')));
        $maVendor = trim((string) ($m['vendor_name'] ?? ($rec['vendor_name'] ?? '')));
        return view('procurement.digital-reform-master-agreement', [
            'pagetitle' => \App\Custom\TabTitle::parts($maTitle !== '' ? $maTitle : null, 'Master agreement ' . $key),
            'metaDescription' => 'New York City master agreement ' . $key . ($maTitle !== '' ? ", {$maTitle}" : '') . ($maVendor !== '' ? ", with {$maVendor}" : '')
                . ': its registered amount, the orders placed under it and what the City paid.',
            'key'       => $key,
            'available' => (bool) ($data['available'] ?? false),
            'master'    => $m,
            'record'    => $rec,
            'paidLoaded' => (bool) ($data['paid_loaded'] ?? false),
            'asOf'      => $data['as_of'] ?? [],
        ]);
    }

    /**
     * What doesn't reconcile (owner, 2026-10-16): master agreements whose City records
     * disagree, from /oce/licenses/reconcile. Public, no reviewer sign-off per item, because
     * every item is two City figures side by side (Calculated), never a conclusion.
     */
    public function digitalReformReconcile(Request $request)
    {
        $rc = self::_rememberValid('ds_reconcile', 600, function () {
            $r = DatabookAPI::reqOCE('/oce/licenses/reconcile', 15);
            return is_array($r) ? $r : ['available' => false];
        }, function ($v) {
            return (bool) ($v['available'] ?? false);
        });
        return view('procurement.digital-reform-reconcile', [
            'pagetitle' => "What doesn't reconcile · Digital Services",
            'rc'        => $rc,
        ]);
    }

    /** MM/DD/YYYY -> YYYYMMDD for ordering; '' when unparseable. */
    private static function _mdyKey(string $d): string
    {
        return preg_match('#^(\d{2})/(\d{2})/(\d{4})$#', $d, $m) ? $m[3] . $m[1] . $m[2] : '';
    }

    /**
     * Software Licenses (UNLISTED — not in the nav, noindex).
     *
     * ⚠ Everything on this page is AI-derived: is_license agreed only 92%
     * between two models on a 40-contract sample and no row is human-curated,
     * which is why it ships behind the Analysis identity and unpublished.
     *
     * Longer timeout than the 5s default because the payload aggregates ~950
     * contracts; the API caches it 6h, so only the first call after a restart
     * is slow. A failure degrades to the unavailable state rather than 500ing.
     */
    public function digitalReformLicenses(Request $request)
    {
        $family = trim($request->textInput('family', ''));
        $agency = trim($request->textInput('agency', ''));
        // ⚠ The purchase class is the page's headline lens and was the one table
        // with no drill-down: families and functions both clicked through while
        // classes dead-ended. Resolved server-side by the API through
        // modules/licenseclass, never re-derived here.
        $class  = trim($request->textInput('class', ''));
        // ⚠ The route pie's drill-down (2026-09-25): the API keys `method` exactly
        // as the pie groups it, so a slice and its list count the same contracts.
        // `org` keeps an agency tab's slice on that agency.
        $method = trim($request->textInput('method', ''));
        $org    = (int) $request->input('org', 0);

        $lic = DatabookAPI::reqOCE('/oce/licenses', 15);
        if (!is_array($lic)) {
            $lic = ['available' => false, 'reason' => 'the API could not be reached'];
        }

        $drill = null;
        if ($family !== '' || $agency !== '' || $class !== '' || $method !== '') {
            $q = '/oce/licenses/contracts?limit=300&family=' . urlencode($family)
               . '&agency=' . urlencode($agency)
               . '&class=' . urlencode($class)
               . '&method=' . urlencode($method)
               . ($org > 0 ? '&org=' . $org : '');
            $drill = DatabookAPI::reqOCE($q, 15);
            if (!is_array($drill)) {
                $drill = null;
            }
        }

        return view('procurement.digital-reform-licenses', [
            'pagetitle' => 'Software products · Digital Services', 'metaDescription' => 'The software New York City pays for, by product and publisher, with the contracts and agencies that buy it.', 
            'lic'       => $lic,
            // The fragmentation map's points: distinct products (x) against buying
            // agencies (y), area by value. Built HERE so the chart script derives
            // nothing. ⚠ `other` is the classifier's abstention, not a function.
            'fragPoints' => self::_fragPoints($lic['by_capability'] ?? [],
                \App\Custom\FamilyRank::measure(\App\Custom\FamilyRank::paidRanked($lic))),
            // The same three views the Overview's Products band previews.
            'prodBlocks' => ($lic['available'] ?? true) !== false && isset($lic['families'])
                ? self::_productsBookBlocks($lic) : null,
            // Owner: on THIS page the book's middle card was value by kind
            // (2026-09-23) and is now the How-it-is-bought table (2026-09-30); the
            // Overview's band keeps the largest-families list, the agency tab the kind bars.
            'prodMiddle' => 'routes',
            'family'    => $family,
            'agencySel' => $agency,
            'classSel'  => $class,
            'methodSel' => $method,
            // The agency a tab's link scoped the drill to, by its CURRENT name: its
            // first published spelling can be a legacy one (OTI's is DoITT's).
            'orgSel'    => $org > 0 ? self::_orgLabel($org) : '',
            'drill'     => $drill,
        ]);
    }

    /**
     * One software FUNCTION: which products do this job, in which agencies.
     *
     * The click the consolidation view was missing - naming a function as
     * fragmented and then dead-ending is worse than not naming it.
     */
    /**
     * Open source the City runs: Databook's own list, from what the monthly web-estate
     * scan saw running. Renders an unavailable state rather than 500ing when the
     * estate is not loaded (CI's empty stack).
     */
    public function digitalReformOpenSource(Request $request)
    {
        $oss = DatabookAPI::reqOCE('/oce/digital-reform/open-source', 15);
        if (!is_array($oss)) {
            $oss = ['available' => false];
        }

        return view('procurement.digital-reform-open-source-in-use', [
            'pagetitle' => 'Open source the City runs',
            'oss'       => $oss,
        ]);
    }

    /**
     * The web estate: every City site the monthly scan covers, each linked to its own
     * page. Renders an unavailable state rather than 500ing when the estate is not
     * loaded (CI's empty stack).
     */
    public function digitalReformWebEstate(Request $request)
    {
        $we = DatabookAPI::reqOCE('/oce/digital-reform/web-estate', 15);
        if (!is_array($we)) {
            $we = ['available' => false];
        }

        return view('procurement.digital-reform-web-estate', [
            'pagetitle' => 'City websites · Digital Services',
            'metaDescription' => 'Every New York City government website the monthly scan covers, with the agency it belongs to and the software it was seen running.',
            'we'        => $we,
        ]);
    }

    public function digitalReformLicenseCapability(Request $request, $cap)
    {
        $data = DatabookAPI::reqOCE('/oce/licenses/capability/' . urlencode($cap), 15);
        if (!is_array($data) || !($data['available'] ?? false)) {
            abort(404, 'Software function not found');
        }

        return view('procurement.digital-reform-license-capability', [
            'pagetitle' => \App\Custom\TabTitle::parts($data['label'] ?? $cap, 'Software by function'),
            'metaDescription' => 'The ' . ($data['label'] ?? $cap) . " software New York City pays for: products, publishers, agencies and contracts.",
            'cap'       => $data,
        ]);
    }

    /**
     * One license product family, at its own URL.
     *
     * 404s on an unknown slug rather than rendering an empty shell, so a stale
     * or mistyped link is unambiguous.
     */
    public function digitalReformLicenseFamily(Request $request, $slug)
    {
        $fam = DatabookAPI::reqOCE('/oce/licenses/family/' . urlencode($slug), 15);
        // A spelling folded into another family keeps its old URL (familyslug.moved_to).
        $moved = is_array($fam) ? ($fam['moved_to'] ?? '') : '';
        if (is_string($moved) && preg_match('/^[a-z0-9-]+$/', $moved)) {
            return redirect()->route('research.digital-reform.product-family',
                array_merge(['slug' => $moved], $request->query()), 301);
        }
        if (!is_array($fam) || !($fam['available'] ?? false)) {
            abort(404, 'Publisher not found');
        }

        // ⚠⚠ THE COMPANY FACTS ARE HYDRATED, NOT RETYPED INTO THE SEED. Where the
        // maker is a registered City vendor we already hold its address, revenue
        // band, ticker and LL34 principal officers on its vendor profile, so the
        // card reads them from there and cannot drift from the page it links to.
        // The seed carries only what PASSPort does not know: who the maker IS,
        // its parent, what it used to be called, and why that matters.
        // ⚠ Fails soft to null -- a company card must never take the page down,
        // and `reqOCE` returns false on a timeout.
        $makerVendor = null;
        $mvId = $fam['maker']['maker_vendor_id'] ?? '';
        if ($mvId !== '') {
            $v = DatabookAPI::reqOCE('/oce/vendor/' . urlencode($mvId), 10);
            $makerVendor = is_array($v) ? $v : null;
        }

        return view('procurement.digital-reform-license-family', [
            'pagetitle' => ($fam['family'] ?? 'Publisher') . ' licenses · Digital Services',
            'metaDescription' => ($fam['family'] ?? 'This publisher') . "'s software licensed by New York City: its products, the agencies that use them, and the contracts and payments behind them.",
            'fam'       => $fam,
            // ⚠ NAMED HERE OR IT NEVER ARRIVES. This controller lists every
            // view-data key explicitly, so a key the Blade reads and this array
            // omits degrades silently to nothing (#247).
            'makerVendor' => $makerVendor,
            // ⚠ An independent audit's observations, fetched server-side and
            // failing soft to null. Most families get null, correctly.
            'webEstate' => (new \App\Services\WebEstateService())
                ->forSlug($fam['slug'] ?? $slug),
        ]);
    }

    /**
     * Shared loader for both Digital Services pages: reads all filter params,
     * calls the combined API (cached 24h), and returns the full view-data array.
     * The two pages each render the slice they need.
     */
    /**
     * The five section bands for ONE agency (the Digital Services tab on an org
     * profile). ⚠ It calls the SAME private builders the Overview and each
     * section page call, over payloads the caller fetched with `org=`, so a band
     * on the tab and the band on its page are one computation. It builds nothing
     * itself.
     */
    public static function agencyBands(array $shared, $lic, $dataLens, $masters): array
    {
        return array_merge(
            self::_vendorsBookBlocks($shared),
            self::_contractsBookSlices($shared),
            [
                'prodBlocks' => (is_array($lic) && ($lic['available'] ?? true)) ? self::_productsBookBlocks($lic) : null,
                'dataBlocks' => self::_dataBookBlocks(is_array($dataLens) ? $dataLens : []),
                'agrBlocks'  => self::_agreementsBookBlocks(is_array($masters) ? $masters : []),
            ]
        );
    }

    /**
     * `Cache::remember` that keeps a payload for `$ttl` ONLY when `$valid` accepts
     * it; anything else (a failed call, an error body, an "unavailable" answer)
     * is kept for {`$failTtl`} seconds at most.
     *
     * ⚠⚠ WHY. `DatabookAPI::reqOCE` returns `false` when the call fails, and
     * `Cache::remember` stores `false` (it only ever skips `null`). On 2026-09-24
     * the deploy cleared the cache while the api was still warming at 100% CPU;
     * the first visitor's `/all` came back failed and was cached for 24h: the
     * Overview drew 5 of 7 charts and the Vendors page lost its pie until a
     * second `cache:clear`. A short fail TTL instead of none: a warming api is not
     * then hit by every request, and the page heals within a minute of it
     * answering.
     */
    private static function _rememberValid(string $key, int $ttl, callable $fetch, callable $valid, int $failTtl = 60)
    {
        $hit = \Illuminate\Support\Facades\Cache::get($key);
        if ($hit !== null) {
            return $hit;
        }
        $value = $fetch();
        if ($value !== null) {
            \Illuminate\Support\Facades\Cache::put($key, $value, $valid($value) ? $ttl : $failTtl);
        }
        return $value;
    }

    /**
     * Licences by agency and by vendor (procurement.partials.licenses-by), shown on the
     * Agencies and Vendors pages since 2026-10-12 (owner). They count LICENCES only, from
     * the Products payload, so each page states that scope beside its own all-technology
     * figures. [] when the api has not served them: the section then says so.
     */
    private static function _licensesBy(): array
    {
        return self::_rememberValid('digital_reform_licenses_by_v3', 21600, function () {
            $lic = DatabookAPI::reqOCE('/oce/licenses', 15);
            if (!(self::_served($lic) && isset($lic['by_agency'], $lic['by_vendor']))) { return null; }
            // ⭐ Ranked by FY paid once loaded (App\Custom\FamilyRank): by committed DOE
            // read $0 and came last, and Dell, the Microsoft reseller, 17th.
            $paid = \App\Custom\FamilyRank::paidRanked($lic);
            return ['by_agency' => \App\Custom\FamilyRank::rank($lic['by_agency'], $paid),
                    'by_vendor' => \App\Custom\FamilyRank::rank($lic['by_vendor'], $paid),
                    'paid' => $paid, 'fy' => $lic['summary']['money']['last_fy'] ?? null,
                    'totals' => $lic['totals'] ?? [],
                    // v3: how old the Paid-through-masters figures are.
                    'as_of' => $lic['as_of'] ?? []];
        }, function ($v) { return $v !== null; }) ?? [];
    }

    /** A payload the api actually served: a JSON object that is not "unavailable". */
    private static function _served($d): bool
    {
        return is_array($d) && ($d['available'] ?? true) !== false && !isset($d['detail']);
    }

    public function digitalReformViewData(Request $request, int $org = 0)
    {
        // ⚠⚠ CLAMPED, AND THE REASON IS A CRAWLER TRAP WE GENERATE OURSELVES.
        // These were raw `$request->input(...)`, so `contract_page=-42` flowed
        // straight through — into the forwarded query string, into the API, and
        // into `$cacheKey = 'digital_reform_' . md5($qs)` with a 24h TTL.
        //
        // The negative values are NOT external fuzzing. The pagination markup put
        // `disabled` on the <li> while leaving a real href on the <a> inside, so
        // "Previous" from page 1 linked to page 0, from 0 to -1, and so on with no
        // floor. A crawler following links walks infinitely downward, and every
        // step mints a distinct 24-hour cache entry holding a full API payload.
        //
        // Measured on prod 2026-08-29, over ONE 10-minute window:
        //     955 requests to this page from 265 distinct IPs
        //     453 of them carrying a negative page number
        //     Laravel file cache: 1.2 GB across 10,851 entries
        //
        // `_page` clamps the floor at 1. The ceiling cannot be clamped here — the
        // page count is only known after the API call — but a page beyond the end
        // returns an empty list, which is bounded; a page below 1 was not.
        $vendorPage = $this->_page($request, 'vendor_page');
        $vendorSort = $request->input('vendor_sort', 'amount');
        $vendorOrder = $request->input('vendor_order', 'desc');
        $vendorQ = trim($request->textInput('vendor_q', ''));

        $contractPage = $this->_page($request, 'contract_page');
        $contractSort = $request->input('contract_sort', 'date');
        $contractOrder = $request->input('contract_order', 'desc');
        $contractQ = trim($request->textInput('contract_q', ''));
        $contractMethod = trim($request->textInput('contract_method', ''));
        $contractAgency = trim($request->textInput('contract_agency', ''));

        $expiringPage = $this->_page($request, 'expiring_page');
        $expiringLimit = (int) $request->input('expiring_limit', self::SECTION_PAGE);
        if (!in_array($expiringLimit, self::QUEUE_PAGE_SIZES, true)) {
            $expiringLimit = self::SECTION_PAGE;
        }
        $expiringSort = $request->input('expiring_sort', 'date');
        $expiringOrder = $request->input('expiring_order', 'asc');
        $expiringYear = trim($request->textInput('expiring_year', ''));
        $expiringAgency = trim($request->textInput('expiring_agency', ''));
        $expiringMethod = trim($request->textInput('expiring_method', ''));
        $expiringMin = (float) $request->input('expiring_min', 0);
        $expiringFlag = trim($request->textInput('expiring_flag', ''));
        $expiringCategory = trim($request->textInput('expiring_category', ''));
        $expiringLicense = trim($request->textInput('expiring_license', ''));
        $expiringBuildbuy = trim($request->textInput('expiring_buildbuy', ''));
        $expiringShowNonTech = trim($request->textInput('expiring_shownontech', ''));
        // Deep-link target from the (unlisted) Licenses page: a product FAMILY name.
        $expiringProduct = trim($request->textInput('expiring_product', ''));
        // Which composition segment the contracts table is drilled into (a slug from
        // modules/techsegments; the API resolves it and returns the resolved name).
        $contractSegment = trim($request->textInput('contract_segment', ''));

        // Single combined API call with Laravel file cache (24h). Cache key + the
        // forwarded query string both include every filter so results stay correct.
        $qs = http_build_query([
            'vendor_page' => $vendorPage, 'vendor_sort' => $vendorSort, 'vendor_order' => $vendorOrder,
            'vendor_q' => $vendorQ, 'vendor_limit' => self::SECTION_PAGE,
            'contract_page' => $contractPage, 'contract_sort' => $contractSort, 'contract_order' => $contractOrder,
            'contract_q' => $contractQ, 'contract_method' => $contractMethod,
            'contract_agency' => $contractAgency,
            'contract_limit' => self::ALL_CONTRACTS_PAGE,
            'expiring_page' => $expiringPage, 'expiring_sort' => $expiringSort, 'expiring_order' => $expiringOrder,
            'expiring_limit' => $expiringLimit,
            'expiring_year' => $expiringYear, 'expiring_agency' => $expiringAgency,
            'expiring_method' => $expiringMethod, 'expiring_min' => $expiringMin, 'expiring_flag' => $expiringFlag,
            'expiring_category' => $expiringCategory, 'expiring_license' => $expiringLicense,
            'expiring_buildbuy' => $expiringBuildbuy, 'expiring_shownontech' => $expiringShowNonTech,
            'expiring_product' => $expiringProduct,
            // The composition bar's drill-down. ⚠ Part of the cache key too, or every
            // segment would serve whichever segment was requested first.
            'contract_segment' => $contractSegment,
        ] + ($org ? ['org' => $org] : []));
        // ⚠ `org` (the agency tab's slice) is added ONLY when set, so the city's
        // query string, and therefore its cache key, is byte-identical to before.
        $cacheKey = 'digital_reform_' . md5($qs);
        // A decision on a volunteer contribution moves to a fresh key. Generation 0
        // (nothing decided yet) keeps the key byte-identical to before.
        if ($gen = self::annotationGeneration())
            $cacheKey .= ':g' . $gen;
        // ⚠ Kept for 24h only when it carries `stats` AND `composition`: a failed
        // call, an error body or the empty-scope shell is re-fetched within a minute.
        $allData = self::_rememberValid($cacheKey, 86400, function () use ($qs) {
            return DatabookAPI::reqOCE("/oce/digital-reform/all?{$qs}", 30);
        }, function ($d) {
            return is_array($d) && isset($d['stats'], $d['composition']);
        });

        $stats = $allData['stats'] ?? [];
        $charts = $allData['charts'] ?? [];
        $vendors = $allData['vendors'] ?? [];
        $contracts = $allData['contracts'] ?? [];
        $expiring = $allData['expiring'] ?? [];
        $contractOptions = $allData['contract_options'] ?? ['methods' => [], 'agencies' => []];

        return [
            'expiringProduct' => $expiringProduct,
            'stats' => $stats,
            'charts' => $charts,
            'vendors' => $vendors,
            'contracts' => $contracts,
            'expiring' => $expiring,
            'contractOptions' => $contractOptions,
            // ⚠⚠ THE CONTROLLER IS THE SEAM, AND FORGETTING IT IS SILENT. The API
            // served `composition`, `pipeline` and `scope`; this array did not pass
            // them, so the Overview rendered with no composition bar and no pipeline
            // block and threw no error — `$composition ?? []` degrades politely.
            // Every guard passed, because they scan the template and the API, not the
            // wiring between them. Only rendering the page found it.
            // Same lesson as the org chart: selecting a value proves nothing about
            // surfacing it.
            'composition' => $allData['composition'] ?? [],
            'pipeline' => $allData['pipeline'] ?? [],
            // Phase 2: the renewal calendar over the whole universe. ⚠ Named in
            // this array or the Contracts page reads it as empty and renders the
            // section as nothing, silently — the #247 seam.
            'calendar' => $allData['calendar'] ?? [],
            // Committed money by start year, with master ceilings kept separate.
            // ⚠ Named here or the Overview's chart renders as nothing, silently —
            // the #247 seam again, and the per-view guard checks this array.
            'awardByStartYear' => $allData['award_by_start_year'] ?? [],
            // Vendors by the procurement route carrying most of their value.
            // ⚠⚠ THE #247 SEAM CAUGHT ME THREE LINES BELOW ITS OWN WARNING. The
            // api served `vendor_methods`, the controller read
            // `$shared['vendor_methods']`, and this array did not name it — so
            // `_slices` folded an empty list, the band's `@if` was false and the
            // pie simply was not there. No error, no failing test: the guard
            // reads the VIEW's keys, and this one is consumed in the controller.
            'vendor_methods' => $allData['vendor_methods'] ?? [],
            'scope' => $allData['scope'] ?? [],
            'contractSegment' => $contractSegment,
            'vendorPage' => $vendorPage,
            'vendorSort' => $vendorSort,
            'vendorOrder' => $vendorOrder,
            'vendorQ' => $vendorQ,
            'contractPage' => $contractPage,
            'contractSort' => $contractSort,
            'contractOrder' => $contractOrder,
            'contractQ' => $contractQ,
            'contractMethod' => $contractMethod,
            'contractAgency' => $contractAgency,
            'expiringPage' => $expiringPage,
            'expiringSort' => $expiringSort,
            'expiringOrder' => $expiringOrder,
            'expiringYear' => $expiringYear,
            'expiringAgency' => $expiringAgency,
            'expiringMethod' => $expiringMethod,
            'expiringMin' => $expiringMin,
            'expiringFlag' => $expiringFlag,
            'expiringCategory' => $expiringCategory,
            'expiringLicense' => $expiringLicense,
            'expiringBuildbuy' => $expiringBuildbuy,
            'expiringShowNonTech' => $expiringShowNonTech,
            'expiringLimit' => $expiringLimit,
            'queuePageSizes' => self::QUEUE_PAGE_SIZES,
            'queueFlags' => self::QUEUE_FLAGS,
        ];
    }

    public function orgProcurement(Request $request, $name = null)
    {
        $agencyName = $name ?? $request->input('name');
        if (!$agencyName) {
            abort(400, 'Agency name required');
        }
        
        $data = DatabookAPI::reqOCE("/oce/agency/procurement?name=" . urlencode($agencyName), 30);

        if (!$data || !isset($data['agency'])) {
            abort(404, 'Agency not found');
        }

        // Agency-profile unification: when this agency resolves to an org record,
        // send users to the single canonical profile (org profile's procurement
        // section) instead of this standalone page. Unmatched agencies (org_id
        // null) fall through and render the standalone page as the fallback.
        // 302 (not 301) during rollout so the crosswalk stays tunable without
        // poisoning browser caches.
        $orgId = $data['agency']['org_id'] ?? null;
        if ($orgId) {
            return redirect()->route('orgSection', [
                'id'      => $orgId,
                'orgslug' => \Illuminate\Support\Str::slug($data['agency']['name'] ?? $agencyName, '-'),
                'section' => 'procurement-highlights',
            ], 302);
        }

        return view('procurement.org_procurement', [
            'pagetitle' => ($data['agency']['name'] ?? 'Agency') . " · Procurement",
            'agency' => $data['agency'],
            'stats' => $data['stats'] ?? [],
            'monthly_activity' => $data['monthly_activity'] ?? [],
            'yearly_spending' => $data['yearly_spending'] ?? [],
            'contracts' => $data['contracts'] ?? [],
            'solicitations' => $data['solicitations'] ?? [],
            'vendors' => $data['vendors'] ?? [],
            'breadcrumbs' => Breadcrumbs::procurementAgency($data['agency']['name'] ?? $agencyName)
        ]);
    }

    /**
     * Spending dashboard — stat tiles, Top-5 ranked cards, and charts.
     */
    public function transactions(Request $request)
    {
        // The dashboard's heavy widgets (totals, Top-N, charts, sub-vendor, M/WBE)
        // are lazy-loaded client-side from the API so a cold/slow Parquet scan never
        // blocks the page render. Controller just passes the fiscal year.
        $fy = (int) $request->input('fiscal_year', \App\Custom\FiscalYear::current());

        return view('procurement.transactions', [
            'pagetitle' => "Spending · Procurement",
            'breadcrumbs' => Breadcrumbs::procurementTransactions(),
            'fiscal_year' => $fy,
        ]);
    }

    /**
     * Transaction explorer — faceted filters, expandable results table, pagination.
     */
    public function transactionsSearch(Request $request)
    {
        // Sort select encodes column + direction as "col-dir" (e.g. "amount-desc").
        [$sort, $order] = array_pad(explode('-', $request->input('sort', 'amount-desc'), 2), 2, 'desc');
        $allowedSort = ['amount', 'date', 'agency', 'vendor'];
        if (!in_array($sort, $allowedSort, true)) { $sort = 'amount'; }
        $order = $order === 'asc' ? 'asc' : 'desc';

        $filters = [
            'q'                 => trim($request->textInput('q')),
            'fiscal_year'       => $request->input('fiscal_year', \App\Custom\FiscalYear::current()),
            'agency'            => $request->input('agency', ''),
            // Every Checkbook spelling of one org (the agency tab's link): the api resolves it.
            'org_id'            => ctype_digit($request->textInput('org_id', '')) ? $request->textInput('org_id') : '',
            'expense_category'  => $request->input('expense_category', ''),
            'spending_category' => $request->input('spending_category', ''),
            'industry'          => $request->input('industry', ''),
            'sub_vendor'        => $request->input('sub_vendor', ''),
            'mwbe_category'     => $request->input('mwbe_category', ''),
            'woman_owned'       => $request->input('woman_owned', ''),
            'emerging'          => $request->input('emerging', ''),
            'min_amount'        => $request->input('min_amount', ''),
            'max_amount'        => $request->input('max_amount', ''),
            'date_from'         => $request->input('date_from', ''),
            'date_to'           => $request->input('date_to', ''),
        ];
        $active = array_filter($filters, fn($v) => $v !== '' && $v !== null);

        $query = http_build_query($active + [
            'page'  => (int) $request->input('page', 1),
            'sort'  => $sort,
            'order' => $order,
        ]);
        $data = DatabookAPI::reqOCE("/oce/transactions?{$query}", 30)
            ?: ['data' => [], 'total' => 0, 'total_amount' => 0, 'page' => 1, 'pages' => 1, 'fiscal_years' => []];

        $fy = (int) $filters['fiscal_year'];
        // Contextual facets: pass every active filter so each dimension narrows to the rest.
        // ⚠ 20s, not 300s: nginx gives up on the whole page at 120s, so a slow facet scan
        // turned the page into a 504 (2026-10-18). The api stops its own scan at 25s;
        // past 20s the rail renders without options and the results still show.
        $facets = DatabookAPI::reqOCE("/oce/transactions/facets?" . http_build_query($active), 20)
            ?: ['agency' => [], 'expense_category' => [], 'industry' => [], 'spending_category' => []];

        // CSV export streams from the public API directly (browser download), current filters minus paging.
        $apiBase = rtrim(config('apis.fapi_public_entry', 'https://api.databook.nyc'), '/');
        $exportUrl = $apiBase . "/oce/transactions/export?" . http_build_query($active + ['sort' => $sort, 'order' => $order]);

        return view('procurement.transactions_search', [
            'pagetitle'  => "Transactions · Spending",
            'metaDescription' => "Search every payment New York City made, from Checkbook NYC: by agency, vendor, contract, category and date.",
            'data'       => $data,
            'facets'     => $facets,
            'filters'    => $filters,
            'sortKey'    => "{$sort}-{$order}",
            'exportUrl'  => $exportUrl,
        ]);
    }

    /**
     * Display the data sources page documenting all OCE datasets.
     */
    public function dataSources()
    {
        return view('procurement.data_sources', [
            'pagetitle' => "How the procurement section is built", 'metaDescription' => "Where Databook's procurement data comes from: PASSPort, Checkbook NYC and the City Record, how each is loaded, and what it cannot show.", 
        ]);
    }

    /**
     * The guide for AI agents (2026-10-18): how to answer procurement questions with Databook's
     * MCP server and API. ONE text, byte-pinned to api/seed/agent-guide-procurement.md, which the
     * MCP server also offers as a resource (test_agent_guide.py).
     */
    public function dataSourcesForAgents()
    {
        return response(file_get_contents(resource_path('data/agent-guide-procurement.md')), 200, [
            'Content-Type'  => 'text/markdown; charset=utf-8',
            'Cache-Control' => 'public, max-age=3600',
        ]);
    }
}

