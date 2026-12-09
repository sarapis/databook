<?php
namespace App\Http\Controllers;

use Illuminate\Http\Request;
use App\Custom\TitlesDatasets;
use App\Custom\Breadcrumbs;
use App\Custom\DatabookAPI;


class Titles extends Controller
{

    /**
     * Show districts main view.
     *
     * @return \Illuminate\View\View
     */
    /** The explorer's filters a URL may carry (modules/titleanalysis.parse validates them). */
    const FILTERS = ['q', 'duties', 'agency', 'not_at_agency', 'union', 'staff', 'min_people', 'max_people', 'min_pay', 'max_pay',
                     'min_salary', 'max_salary',
                     'min_agencies', 'single_agency', 'has_postings', 'has_list', 'no_exam_5y', 'examined', 'listed', 'sort', 'dir', 'offset'];

    /**
     * Titles filtered by how the City uses them: ONE api query (/get/titles/analysis,
     * modules/titleanalysis) behind /titles and the reform site's Low-paying titles Page
     * (test_title_analysis.py). Returns [filters, payload|false, query string for links].
     */
    public static function explore(array $defaults = [], int $limit = 50): array
    {
        $f = $defaults;
        foreach (self::FILTERS as $k) {
            $v = request()->query($k);
            if (is_string($v) && trim($v) !== '') {
                $f[$k] = trim($v);
            } elseif ($v !== null && is_string($v)) {
                unset($f[$k]);            // an emptied field clears its default
            }
        }
        if (isset($f['q'])) { $f['q'] = mb_substr($f['q'], 0, 80); }
        $qs = http_build_query($f);
        $payload = DatabookAPI::reqOCE('/get/titles/analysis?' . http_build_query($f + ['limit' => $limit]), 8);
        return [$f, $payload, $qs];
    }

    public function main()
    {
        $ds = new TitlesDatasets();
        $data = self::dashboard();
        // Back-compat: the old directory's ?search= is the explorer's q.
        if (request()->query('search') && !request()->query('q')) {
            request()->query->set('q', request()->query('search'));
        }
        // Only titles in the City's titles list by default (the agency users, 2026-10-27; ?listed=0 for the rest).
        [$filters, $result, $qs] = self::explore(['listed' => '1']);
        // The tiles state the explorer's DEFAULT scope (titles in the City's list), never a
        // reader's filtered view, and never the Position Schedule's every code: "291,717
        // scheduled positions" sat above the explorer's 161,149 (option from the 2026-11-17
        // review, entry 5; the 130,568 between them are DOE, CUNY and Transit codes).
        $scope = $filters === ['listed' => '1'] ? $result
            : DatabookAPI::reqOCE('/get/titles/analysis?' . http_build_query(['listed' => '1', 'limit' => 1]), 8);

        return view('titles', [
                    'scopeTotals' => is_array($scope) ? ($scope['totals'] ?? null) : null,
                    'breadcrumbs' => Breadcrumbs::titles(),
                    'slist' => $ds->list,
                    'data' => $data,
                    'filters' => $filters,
                    'result' => $result,
                    'qs' => $qs,
                    'agencyOptions' => (DatabookAPI::reqOCE('/get/titles/agencies', 5) ?: [])['rows'] ?? [],
                    'csvUrl' => DatabookAPI::url('/get/titles/analysis?' . http_build_query($filters + ['format' => 'csv'])),
                   ####### seo ########
                    'pagetitle' => 'NYC civil service titles',
                ]);
    }

    /**
     * The Civil Service Reform site's "Low-paying titles" Page (docs/TITLE-EXPLORER-PLAN.md
     * §9b): an agency user's question answered in public, on their own defaults (more
     * than 100 people, budgeted mean pay under $60,000), which a reader can change.
     */
    public function lowPay()
    {
        [$filters, $result, $qs] = self::explore(['min_people' => '100', 'max_pay' => '60000', 'listed' => '1', 'sort' => 'people'], 200);
        return view('civil-service.low-pay', [
            'filters' => $filters,
            'result' => $result,
            'qs' => $qs,
            'csvUrl' => DatabookAPI::url('/get/titles/analysis?' . http_build_query($filters + ['format' => 'csv'])),
            'explorerUrl' => route('titles', $filters) . '#explorer',
            'pagetitle' => 'Low-paying civil service titles · Civil Service Reform',
        ]);
    }
	
    /**
     * The titles analysis api/generate_dashboard.py writes after every ingest of the
     * titles or the position schedule: the shared volume on the box, the repo root
     * locally. Null when neither exists (the pages say so rather than fail).
     */
    public static function dashboard(): ?array
    {
        foreach (['/var/shared/dashboard_data.json', base_path('../dashboard_data.json')] as $p) {
            if (file_exists($p)) {
                $d = json_decode(file_get_contents($p), true);
                return is_array($d) ? $d : null;
            }
        }
        return null;
    }

    /**
     * The Civil Service Reform project site's analysis of the title system
     * (owner, 2026-10-13: the City's titles stay on /titles; Databook's analysis of
     * them is the project's). /title-stats, the first version of this page, 301s here.
     */
    public function systemAnalysis()
    {
        return view('civil-service.titles', [
            'a' => (self::dashboard() ?? [])['analysis'] ?? null,
            'pagetitle' => 'How the City uses its civil service titles',
        ]);
    }

    /** The project site's analysis of DCAS's title specifications. */
    public function descriptionsAnalysis()
    {
        return view('civil-service.descriptions', [
            'a' => (self::dashboard() ?? [])['analysis'] ?? null,
            'pagetitle' => 'Title specifications · Civil Service Reform',
        ]);
    }

    /**
     * Two to four titles side by side (docs/TITLE-EXPLORER-PLAN.md wireframe 3): the
     * Overview's figures from the rollups (/get/titles/{id}/profile) plus each title's
     * band and union, and the agencies that use more than one of them. Codes are
     * validated and padded here; at most four (test_title_overview.py).
     */
    public function compare()
    {
        $in = request()->query('codes', '');
        $raw = preg_split('/[\s,]+/', is_array($in) ? implode(',', $in) : (string) $in, -1, PREG_SPLIT_NO_EMPTY);
        $codes = [];
        foreach ($raw as $c) {
            $c = strtoupper(trim($c));
            if (preg_match('/^[0-9A-Z]{1,5}$/', $c) && preg_match('/[0-9]/', $c)) {
                $codes[str_pad($c, 5, '0', STR_PAD_LEFT)] = true;
            }
        }
        $codes = array_slice(array_keys($codes), 0, 4);
        $uris = [];
        foreach ($codes as $c) {
            $uris["p:$c"] = "/get/titles/{$c}/profile";
            $uris["t:$c"] = "/get/titles/{$c}";
        }
        $got = $uris ? DatabookAPI::reqOCEMany($uris, 5) : [];
        $titles = [];
        foreach ($codes as $c) {
            $bands = is_array($got["t:$c"] ?? null) ? ($got["t:$c"]['rows'] ?? []) : [];
            usort($bands, fn ($a, $b) => [$a['Assignment Level'] ?? '', (float) ($a['Minimum Salary Rate'] ?? 0)]
                <=> [$b['Assignment Level'] ?? '', (float) ($b['Minimum Salary Rate'] ?? 0)]);
            $titles[$c] = ['profile' => $got["p:$c"] ?? false, 'bands' => $bands];
        }
        return view('titles_compare', [
            'codes' => $codes,
            'titles' => $titles,
            'breadcrumbs' => array_merge(Breadcrumbs::titles(), [[null, 'Compare']]),
            'pagetitle' => 'Compare civil service titles',
            'metaDescription' => 'Compare New York City civil service titles side by side: how many people hold each, pay, open jobs and exams.',
        ]);
    }

    /**
     * The Civil Service Reform site's "How often the City offers exams" Page
     * (docs/TITLE-EXPLORER-PLAN.md §9b, S2): for titles held by more than 100 people, exam
     * windows in five years, list life, names certified per vacancy and time to list; the
     * explorer's own query, so the two never disagree.
     */
    public function examsAnalysis()
    {
        // Examined titles by default (the agency users, 2026-10-23): only the competitive class
        // is examined, and the City does not publish class, so a title the City has never
        // examined is left out rather than counted as "no exam in 5 years".
        [$filters, $result, $qs] = self::explore(['min_people' => '100', 'listed' => '1', 'examined' => '1', 'sort' => 'exams_5y', 'dir' => 'asc'], 200);
        return view('civil-service.exams', [
            'filters' => $filters,
            'result' => $result,
            'qs' => $qs,
            'csvUrl' => DatabookAPI::url('/get/titles/analysis?' . http_build_query($filters + ['format' => 'csv'])),
            'explorerUrl' => route('titles', $filters) . '#explorer',
            // Promotion exams given on their own dates (Civil Service Reform T3): false when the call failed.
            'promotionAlone' => DatabookAPI::reqOCE('/get/titles/promotion-alone', 10),
            'pagetitle' => 'How often the City offers exams · Civil Service Reform',
        ]);
    }

    /**
     * "From my title" (docs/TITLE-EXPLORER-PLAN.md §8 item 5): for a City employee, the
     * titles their title promotes to (build_title_specs: unambiguous lines only), each
     * with open postings, the next exam window and active lists, and the agencies that
     * employ the most people in their own title. A title picker, never a person lookup.
     * ?code= a title code; ?q= words, which list matching titles to choose from.
     */
    public function fromMyTitle()
    {
        $code = strtoupper(trim(request()->textQuery('code', '')));
        $q = mb_substr(trim(request()->textQuery('q', '')), 0, 80);
        if (!$code && preg_match('/^[0-9A-Za-z]{4,5}$/', $q) && preg_match('/[0-9]/', $q)) {
            $code = strtoupper($q);
        }
        $profile = null;
        $matches = null;
        if ($code && preg_match('/^[0-9A-Z]{1,5}$/', $code)) {
            $code = str_pad($code, 5, '0', STR_PAD_LEFT);
            $profile = DatabookAPI::reqOCE("/get/titles/{$code}/profile", 5);
        } elseif ($q !== '') {
            $matches = DatabookAPI::reqOCE('/get/titles/analysis?' . http_build_query(['q' => $q, 'limit' => 20]), 5);
        }
        return view('jobs_from_title', [
            'code' => $code ?: null,
            'q' => $q,
            'profile' => $profile,
            'matches' => $matches,
            'breadcrumbs' => [[route('jobs'), 'NYC Jobs'], [null, 'From my title']],
            'pagetitle' => 'Where your civil service title leads · Jobs',
        ]);
    }

    public function section($id, $slug, $section)
    {
		$ds = new TitlesDatasets();
		$titles = DatabookAPI::req("/get/titles/" . rawurlencode((string) $id));
		// ⚠ A code the City's titles dataset omits (782 in the rollup on 2026-10-26: the
		// Transit Authority's and CUNY's, up to 4,731 people each) still has a page: the
		// explorer links every one, and they all 404ed. Its row comes from the rollup
		// (build_title_rollups), which has no rate, hours or union to show
		// (UnnamedTitlePageTest). A code neither source knows is still a 404, and a
		// FAILED call (false, not []) is never read as "the City doesn't list it".
		// The rollup's profile, once per page: the Overview's figures, every tab's count
		// (TitleTabCounts) and the row for a code the City omits. false = the call failed.
		// Not asked when the titles call failed: that page is a 404 either way.
		$profile = $titles === false ? false
			: DatabookAPI::reqOCE('/get/titles/' . rawurlencode((string)$id) . '/profile', 5);
		$cityListed = (bool)$titles;
		if ($titles === [])
			$titles = self::rollupRow($profile);
		$details = $ds->get($section);
		$views = ['description' => 'titledescsection', 'exams' => 'titleexams', 'overview' => 'titleoverview'];
		return $titles && ($details || isset($views[$section]))
			? view($views[$section] ?? 'titlesection', [
					'id' => $id,
					'section' => $section,
					'titles' => $titles,
					'cityListed' => $cityListed,
					'slist' => $ds->list,
					'menu' => $ds->menu,
					'breadcrumbs' => Breadcrumbs::titleSect($titles[0]['Title Code'], $titles[0]['Title Description'], $section, $ds->list[$section]),
					// ⚠ One PAGE from `?offset=`, and the total (test_title_tabs_are_paged.py): the
					// Candidates tab showed 10,000 of a list's 31,309 names as if they were all.
					'url' => $details ? DatabookAPI::url("/get/titles/" . rawurlencode((string) $id) . "/{$details['table']}?offset=" . Organizations::pageOffset()) : null,
					'paged' => (bool)$details,
					'dataset' => $details ? (DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null) : null,
					'salaryStatsUrl' => DatabookAPI::url("/get/titles/" . rawurlencode((string) $id) . "/stats-civillist_salaries_by_year"),
					'positionsStatsUrl' => DatabookAPI::url("/get/titles/" . rawurlencode((string) $id) . "/stats-positionschedule_positions_by_agency"),
					'examsUrl' => DatabookAPI::url('/get/exams'),
					// The Exams tab's time to list (build_time_to_list; test_time_to_list.py).
					// false = the call failed, which the view says; null = not this tab.
					'timeToList' => $section == 'exams' ? DatabookAPI::reqOCE("/get/titles/" . rawurlencode((string) $id) . "/time-to-list", 5) : null,
					// Track my place (sub/list-track): which agencies each list was certified to.
					// false = the call failed (the form offers "any agency" only).
					'listAgencies' => $section == 'candidates' ? DatabookAPI::reqOCE('/oce/follows/list-agencies?' . http_build_query(['title' => $id]), 4) : null,
					// The Overview tab: the title across the City, from the rollups (build_title_rollups,
					// test_title_overview.py). false = the call failed, which the view says.
					'profile' => $profile,
					// The Overview's Who does it trend: people each calendar year (the same series
					// the Employees tab's chart draws). false = the call failed.
					'peopleByYear' => in_array($section, ['overview', 'employees']) ? DatabookAPI::req("/get/titles/" . rawurlencode((string) $id) . "/stats-civillist_salaries_by_year") : null,
					// The Positions and Employees tabs' visuals (the rollup's rules, one query each).
					// false = the call failed, which the tab says.
					'positionsHistory' => $section == 'positions' ? DatabookAPI::reqOCE("/get/titles/" . rawurlencode((string) $id) . "/positions-history", 8) : null,
					'paySpread' => $section == 'employees' ? DatabookAPI::reqOCE("/get/titles/" . rawurlencode((string) $id) . "/pay-spread", 8) : null,
					'details' => $details,
				   ####### seo ########
					'pagetitle' => self::tabTitle((string) $titles[0]['Title Description'], (string) $titles[0]['Title Code'], $section, $ds->list[$section] ?? ''),
					'snippet' => self::tabSnippet((string) $titles[0]['Title Description'], (string) $titles[0]['Title Code'], $section),
				])
			: abort(404);
        }
    
    /**
     * Each tab's own <title> and description (SEO review, 2026-12-01). Every tab of a title read
     * the title name plus the site's name and one generic description, so a
     * search result could not tell the Candidates tab (a top landing page) from the Overview.
     * Words only: no figure (a description outlives the data). Tests\Feature\TitleTabSeoTest.
     */
    public const TAB_SNIPPETS = [
        'overview' => 'NYC civil service title %2$s, %1$s: how many people hold it, its budgeted positions and pay, open jobs, exams and eligible lists, from City data.',
        'description' => "The City's specification for the civil service title %1\$s (%2\$s): its duties, qualifications and pay.",
        'positions' => 'Budgeted %1$s (%2$s) positions at each NYC agency, from the City\'s Position Schedule.',
        'jobs' => 'Open NYC government job postings in the civil service title %1$s (%2$s).',
        'exams' => 'Civil service exams for %1$s (%2$s): application windows, past exams, and the time from exam to eligible list.',
        'employees' => 'People in the civil service title %1$s (%2$s) on the City\'s payroll, by agency and pay.',
        'candidates' => 'Eligible lists for %1$s (%2$s): the lists from each exam, and how far down each one the City has certified names.',
        'provisionals' => 'Provisional employees in %1$s (%2$s), appointed without passing its exam, by agency.',
    ];

    public static function tabTitle(string $name, string $code, string $section, string $label): string
    {
        return $section === 'overview' || $label === ''
            // "Title 70150", as the tabs say it (SEO review 2026-12-03): "Civil service title" put 1,690 of
            // the 1,863 Overviews past 60 characters; the description and the page say "civil service".
            ? "{$name} · Title {$code}"
            : "{$name} · {$label} · Title {$code}";
    }

    public static function tabSnippet(string $name, string $code, string $section): string
    {
        return sprintf(self::TAB_SNIPPETS[$section] ?? self::TAB_SNIPPETS['overview'], $name, $code);
    }

    /**
     * The title page's one row for a code the City's titles dataset omits, from the
     * rollup's profile: its name where any City source gives one, else "Title 00609",
     * and the organisation that holds it most. Null when the rollup has no such title.
     */
    private static function rollupRow($profile): ?array
    {
        $s = is_array($profile) ? ($profile['summary'] ?? null) : null;
        if (!$s)
            return null;
        return [[
            'Title Code' => $s['title_code'],
            'Title Description' => $s['title'] ?: "Title {$s['title_code']}",
            'held_at' => $s['held_at'] ?? null,
            'wegov-org-name' => null,
            'wegov-org-id' => null,
        ]];
    }

    public function sectionShort($id, $section)
    {
        return $this->section($id, null, $section);
    }
}
