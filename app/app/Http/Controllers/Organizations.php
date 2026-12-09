<?php

namespace App\Http\Controllers;

use Illuminate\Http\Request;
use App\Custom\OrgsDatasets;
use App\Custom\ProjectsDatasets;
use App\Custom\UnDatasets;
use App\Custom\Breadcrumbs;
use App\Custom\CapProjectsBuilder;
use App\Custom\CapProjectsBuilder2024;
use App\Custom\DatabookAPI;
use App\Custom\LastGood;
use App\Custom\Schema;
use App\Custom\OrgChart;
use Illuminate\Support\Str;
use Illuminate\Support\Facades\Cache;


class Organizations extends Controller
{
	/**
	 * Show organizations list.
	 *
	 * @return \Illuminate\View\View
	 */
	public function root()
	{
		// The home page must never wait on a slow api: a white page after every
		// api restart (2026-10-04). Its two api payloads are cached for 10 minutes,
		// fetched TOGETHER with a 1.5s limit (so a busy api costs 1.5s, not 3s),
		// and fall back to the last good one (App\Custom\LastGood). A
		// `/get/capitalprojects/dates` call that used to lead here is gone: the
		// view never read its result, and it cost up to 5s.
		// An `{"error": …}` body (the api's 503 no-store) is never data either.
		$served = fn ($d) => is_array($d) && $d && !isset($d['detail']) && !isset($d['error']) && ($d['available'] ?? true) !== false;
		$api = LastGood::fetchMany([
			'home:capital-overview' => '/get/capital/overview',
			'home:globstats' => '/pipeline/globstats',
			// The civil-service band (owner, 2026-10-27): open exams and the next to open.
			'home:exams-now' => '/get/exams/now',
			// News from the City (docs/PROJECT-NEWS-PLAN.md §7): every newsroom's releases, never a board's.
			'home:city-news' => '/oce/city-news',
		], 600, fn (array $uris) => DatabookAPI::reqOCEMany($uris, 1.5), $served);
		return view('root', [
			'breadcrumbs' => Breadcrumbs::root(),
			// >> THE HOME CAPITAL CARD IS OFF THE RETIRED SERIES (Phase 4).
			// `projects_no`/`orig_cost`/`curr_cost` came from `cached_stats`
			// over `capitalprojectsdollarscomp`, which NYC retired 2023-10-26:
			// the card published 5,128 projects against the spine's 17,024
			// tracked / 12,929 in the current plan. Their three hydration URLs
			// are removed with the tiles - leaving a URL for an id the page no
			// longer renders is how `loadTableStat` throws on every load.
			'capital' => $api['home:capital-overview'],
			'exams' => $api['home:exams-now'] ?? null,
			'cityNews' => \App\Custom\OrgNews::cityNews($api['home:city-news'] ?? null),
			// ⚠⚠ THE OTHER FIVE `pstats-*` URLs AND `tblStatsUrl` ARE GONE TOO, and
			// they were the same defect one step further along: the home page
			// renders NONE of `over_budg_am`, `long_no`, `over_budg_no`,
			// `late_start_no`, `late_end_no`, and never reads `tblStatsUrl` at all.
			// Measured on the rendered page 2026-09-10 — **0 pstats requests, 24 of
			// 24 tiles hydrated, 0 uncaught JS** — because the loop consuming them
			// sits inside a `/* */` block. So it was inert, not broken. Deleting it
			// is still right: this is the section that keeps having to re-establish
			// which surfaces read the retired series, and dead config naming
			// `#over_budg_am` on the front page is the most expensive place to
			// leave that question open.
			'globStats' => $api['home:globstats']
				?: json_decode(file_get_contents(public_path('data/globStats.json')), true),
			####### seo ########
			'pagetitle' => "How NYC government works, from its open data",
			'articles' => (new \App\Services\PayloadService())->getLatestArticles(3, 'Databook'),
		]);
	}


	/**
	 * Show organizations list.
	 *
	 * @return \Illuminate\View\View
	 */
	public function about()
	{
		$ds = new OrgsDatasets();
		return view('about', [
			#'breadcrumbs' => Breadcrumbs::about(),
			####### seo ########
			'pagetitle' => "About",
			'datasets' => $ds->all_data_sources(DatabookAPI::req('/get/datasets/all')),
			'slist' => $ds->list,
			'allDS' => $ds->dd,
		]);
	}


	/**
	 * Show organizations list.
	 *
	 * @return \Illuminate\View\View
	 */
	public function orgsChart($id = null)
	{
		// Built live from /get/orgs/chart in two views — see App\Custom\OrgChart
		// for why this is no longer a static file (it was 5 months stale, and
		// written to a container path nginx never served).
		$view = ($_GET['view'] ?? '') === 'nyc' ? 'nyc' : 'databook';
		$orgs = DatabookAPI::req('/get/orgs/chart');
		$chart = $orgs ? OrgChart::build($orgs, $view) : null;
		$counts = $orgs ? [
			'databook' => OrgChart::countNodes(OrgChart::build($orgs, 'databook')),
			'nyc' => OrgChart::countNodes(OrgChart::build($orgs, 'nyc')),
		] : ['databook' => 0, 'nyc' => 0];

		// Fall back to the last generated file only if the API is unreachable,
		// so a deploy restart shows a stale chart rather than none.
		if (!$chart)
		{
			$chartPath = public_path('data/orgChart.json');
			$chart = is_file($chartPath)
				? json_decode(file_get_contents($chartPath), true) : null;
		}
		return view('orgsChart', [
			'breadcrumbs' => Breadcrumbs::orgsChart(),
			'chart' => $chart,
			'chartView' => $view,
			'chartCounts' => $counts,
			'defType' => $_GET['type'] ?? 'City Agency',
			'defSearch' => $_GET['search'] ?? null,
			'defId' => $id,
			####### seo ########
			'pagetitle' => "NYC agencies and organizations",
		]);
	}


	/**
	 * The Organizations overview, the section's home (owner, 2026-10-29): the four lists,
	 * how many records the two directories hold, and All Organizations by kind. It COMPUTES
	 * NOTHING: /get/orgs/overview counts over the lists' own predicates (orgfilter.overview).
	 * With the api down it still leads to every list, without the counts.
	 */
	public function overview()
	{
		$o = DatabookAPI::reqOCE('/get/orgs/overview');
		return view('orgsOverview', [
			'overview' => is_array($o) && !empty($o['available']) ? $o : ['available' => false, 'groups' => []],
			'breadcrumbs' => Breadcrumbs::orgsHome(),
			'pagetitle' => 'NYC agencies, boards and the groups around them',
		]);
	}


	/**
	 * Show city agencies only.
	 *
	 * @return \Illuminate\View\View
	 */
	public function orgsAgencies()
	{
		return view('orgsAgencies', [
			// /get/orgs/agencies, not /get/orgs/directory: the server owns which
			// types count as a city agency (api/modules/orgfilter.py). The page
			// used to narrow the directory itself with a JS regex on the literal
			// 'City Agency', which silently emptied when the OTI adoption
			// retyped 240 orgs onto OTI's vocabulary.
			'url' => DatabookAPI::url('/get/orgs/agencies'),
			'globStats' => DatabookAPI::reqOCE('/pipeline/globstats') ?: json_decode(file_get_contents(public_path('data/globStats.json')), true),
			'pagetitle' => "NYC City agencies",
		]);
	}


	/**
	 * Show organizations list.
	 *
	 * @return \Illuminate\View\View
	 */
	public function orgsAll($req=null)
	{
		return view('orgsAll', [
			'url' => DatabookAPI::url('/get/orgs/all'),
			'breadcrumbs' => Breadcrumbs::orgsAll(),
			// Strings only: `?type[]=x` was a 500, and each lands in a script (as @json).
			'defType' => is_string(request()->query('type')) ? request()->query('type') : null,
			'defSearch' => $req ?? (is_string(request()->query('search')) ? request()->query('search') : null),
			####### seo ########
			'pagetitle' => "NYC agencies and organizations",
		]);
	}


	/**
	 * Show organization profile - section about.
	 *
	 * @param  int  $id
	 * @return \Illuminate\View\View
	 */
	/**
	 * Fetch an org profile, distinguishing a transient API outage from a genuine
	 * not-found. DatabookAPI::req() returns `false` when the API is unreachable
	 * (e.g. mid-deploy restart) and `[]` when the API is up but the org doesn't
	 * exist. On a transient failure we retry once, then return a 503 (retryable,
	 * auto-refreshing) instead of a hard, cacheable 404. Returns the org row, or
	 * null when the org genuinely isn't found (caller aborts 404).
	 */
	/**
	 * The name to SHOW for an org.
	 *
	 * `display_name` carries NYC's official name from the OTI agency registry
	 * (t3jq-9nkf) wherever it differs from ours. ⚠ Display ONLY — `name` remains
	 * the join key into contracts.agency (see oce.py::_resolve_org_id and
	 * /oce/agency/summary?name=) and the source of every /o/{id}-{slug} URL, so
	 * slugs, canonical links, procurement lookups and cache keys must keep using
	 * $org['name'].
	 */
	protected static function dispName($org)
	{
		return \App\Custom\OrgName::shown($org);
	}

	/**
	 * An org profile's description (SEO review 2026-12-03): its own, led by its name. 244 of the 430
	 * profiles in the sitemap printed `content=""` (no description in the registry), and the five
	 * District Attorneys, the Public Administrators and others shared one word for word, so each
	 * now opens with the org's name, and one with none says what the page holds.
	 */
	public static function orgSnippet($org): string
	{
		$name = self::dispName($org);
		$d = trim((string) preg_replace('~\s+~u', ' ', (string) ($org['description'] ?? '')));
		if ($d === '')
			return "{$name}, New York City: who runs it, how to reach it, and its records in the City's open data.";
		return stripos($d, $name) === false ? \Illuminate\Support\Str::limit("{$name}: {$d}", 300) : \Illuminate\Support\Str::limit($d, 300);
	}

	/** An org tab's own description: which tab, which org, from which City dataset (each tab shared the profile's). */
	public static function tabSnippet($org, string $tab, string $dataset): string
	{
		$name = self::dispName($org);
		return $dataset !== '' && strcasecmp($dataset, $tab) !== 0
			? "{$tab} at {$name}, from the City's {$dataset} data."
			: "{$tab} at {$name}, from New York City's open data.";
	}

	/** OMB's flood-resilience rating of one capital project (routers/mapdata.py /flood/projects/{canon}), or null. */
	protected static function floodRating(string $canonId): ?array
	{
		if ($canonId === '')
			return null;
		$r = DatabookAPI::reqOCE('/get/map/flood/projects/' . rawurlencode($canonId), 2);
		return (is_array($r) && !empty($r['rated']) && !empty($r['ratings'])) ? $r : null;
	}

	protected function fetchOrg($id)
	{
		// ⚠ An org id is digits. Anything else is a malformed URL, not an outage:
		// the api answers it 422, `req` returns false, and this used to show the
		// "briefly unavailable" 503 with Retry-After — to crawlers following
		// relative links like /organization/www.UNDC.org (23 of 179 requests in
		// 24h, measured 2026-09-30). test_org_links.py.
		if (!preg_match('~^[0-9]+$~', (string)$id))
			abort(404);
		// ⚠ Digits are not enough: wegov_orgs.id is a Postgres `integer`, and the
		// api answers an id outside 1..2147483647 with 422 (DATABOOK-API-3F), which
		// would reach the 503 below. No org can have such an id: it is a 404.
		if (strlen((string)$id) > 10 || (int)$id < 1 || (int)$id > 2147483647)
			abort(404);
		$rows = DatabookAPI::req("/get/orgs/profile/{$id}");
		if ($rows === false) {
			usleep(500000); // ride out a micro-blip before giving up
			$rows = DatabookAPI::req("/get/orgs/profile/{$id}");
		}
		if ($rows === false) {
			abort(response()->view('errors.service-unavailable', [], 503, ['Retry-After' => '5']));
		}
		$org = $rows[0] ?? null;
		if ($org)
			$org['civic_vendor'] = self::vendorActivity($id);
		return $org;
	}

	/**
	 * Track B: does this org also hold City contracts as a PASSPort vendor?
	 *
	 * Attached here rather than passed to each view because EVERY org page route
	 * already funnels through fetchOrg() (#135), so the shared header partial can
	 * read it off $org without changing a single view signature.
	 *
	 * Returns null on anything unexpected — an org profile must never fail
	 * because an additive panel could not load.
	 */
	protected static function vendorActivity($id)
	{
		$r = DatabookAPI::reqOCE("/oce/org/vendor-activity?org_id=" . (int)$id, 8);
		if (!is_array($r) || empty($r['linked']))
			return null;
		return $r;
	}

	/**
	 * One NYCHA read: the api's body only when it says whether the dataset is there (`available`),
	 * else `$empty` marked `read_failed` (the page says "could not be loaded"). reqOCE decodes any
	 * status, so an error body (`{"detail": …}`) was truthy, `?:` never fell back, and the page said
	 * "not yet available" or "No contracts match your filters" (review 2026-11-20 M11).
	 */
	private static function nychaRead(string $uri, int $timeout, array $empty): array
	{
		$r = DatabookAPI::reqOCE($uri, $timeout);
		return (is_array($r) && array_key_exists('available', $r)) ? $r : ['read_failed' => true] + $empty;
	}

	/**
	 * The `?offset=` a paged org or title tab was opened at: a non-negative integer,
	 * never the raw query string (it is appended to an api URL).
	 */
	public static function pageOffset(): int
	{
		$o = request()->query('offset');
		return (is_string($o) && ctype_digit($o)) ? min((int)$o, 10000000) : 0;
	}

	public function orgAbout($id, $orgslug = '')
	{
		$org = $this->fetchOrg($id);
		$dispName = self::dispName($org);
		if (!$org)
			return abort(404);
		if (preg_match('~Union|Bargaining Unit~si', $org['type']))
			return redirect(route('orgSection', ['id' => $id, 'orgslug' => Str::slug($org['name'], '-'), 'section' => 'civil-service-titles']));

		$ds = new OrgsDatasets();
		#$details = $ds->getAbout('jobs');
		$details = $ds->get('jobs-about');
		$positionDetails = $ds->get('positions');
		return view('organization', [
			'id' => $id,
			'org' => $org,
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => '',
			'icons' => $ds->socicons,
			'allDS' => $ds->dd,
			'details' => $details,
			'url' => ($details['fapireq'] ?? null)
				? DatabookAPI::url(sprintf($details['fapireq'], $id))
				: DatabookAPI::url("/get/orgs/section/{$id}/{$details['table']}"),
			'positionDataUrl' => DatabookAPI::url("/get/orgs/stats-civillist-aggregated/{$id}"),
			'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null,
			'tableStatUrls' => [
				'reg' => DatabookAPI::url("/get/orgs/stats-reg/{$id}/tablename"),
				'notices' => DatabookAPI::url("/get/orgs/stats-notices/{$id}/sectionTitle"),
				'noticesEvents' => DatabookAPI::url("/get/orgs/stats-events/{$id}"),
			],
			'finStatUrls' => [
				'headcount' => DatabookAPI::url("/get/orgs/stats-headcount/{$id}"),
				'pastheadcount' => DatabookAPI::url("/get/orgs/stats-pastheadcount/{$id}"),
				'as' => DatabookAPI::url("/get/orgs/stats-as/{$id}"),
				'ac' => DatabookAPI::url("/get/orgs/stats-ac/{$id}"),
				'prj' => DatabookAPI::url("/get/orgs/stats-prj/{$id}"),
			],
			'finStatYear' => 2025,
			'breadcrumbs' => Breadcrumbs::org($id, self::dispName($org)),
			// The org's own news band (docs/PROJECT-NEWS-PLAN.md §7): only for an org whose news Databook
			// reads; `orgNews` is null there when the api could not answer (the band says so).
			'hasOrgNews' => $hasNews = \App\Custom\OrgNews::has($id),
			'orgNews' => $hasNews ? \App\Custom\OrgNews::get($id) : null,
			'newsUrl' => DatabookAPI::url("/get/orgs/frontnews/{$id}"),
			'eventsUrl' => DatabookAPI::url("/get/orgs/frontevents/{$id}"),
			'procurementProfileUrl' => '/procurement/agency/' . rawurlencode($org['name']),
			'datasets' => $ds->data_sources(DatabookAPI::req('/get/datasets/all'), $id, $org['name']),

			####### seo ########
			'schema' => Schema::org($org),
			'pagetitle' => $dispName,
			'snippet' => self::orgSnippet($org),
			'canonicalUrl' => route('orgProfile', ['id' => $id, 'orgslug' => Str::slug($org['name'], '-')]),
		]);
	}


	/**
	 * Show organization profile section.
	 *
	 * @param  int  	$id
	 * @param  string  	$section
	 * @return \Illuminate\View\View
	 */
	public function orgSection($id, $orgslug = null, $section = null)
	{
		$org = $this->fetchOrg($id);
		$dispName = self::dispName($org);
		// Check if org exists before accessing its properties
		if (!$org) {
			return abort(404);
		}
		
		if ($section === 'digital') {
			return $this->orgDigitalServices($id, $org);
		}
		if ($section === 'workforce') {
			return $this->orgWorkforce($id, $org);
		}
		if ($section === 'news') {
			return $this->orgNews($id, $org);
		}
		// The budget explorer, the Finances group's first page (2026-10-27).
		if ($section === 'budget') {
			return $this->orgBudget($id, $org);
		}
		// Renamed 2026-10-01 (owner): Digital Services -> Digital.
		if ($section === 'digital-services') {
			$qs = request()->getQueryString();
			return redirect(route('orgSection', ['id' => $id, 'orgslug' => $orgslug ?? Str::slug($org['name'], '-'),
				'section' => 'digital']) . ($qs ? "?{$qs}" : ''), 301);
		}

		// Handle procurement sections specially
		if (str_starts_with($section, 'procurement-')) {
			return $this->orgProcurementSection($id, $org, $section);
		}
		
		$ds = preg_match('~Union|Bargaining Unit~si', $org['type'])
			? new UnDatasets()
			: new OrgsDatasets();
		$details = $ds->get($section);
		// ⚠ A section with a config but NO menu entry is deliberately hidden (OneNYC
		// `indicators` has been commented out of the list since the first commit):
		// 404, never the 500 the breadcrumb lookup below raised on the missing key
		// (prod, 2026-09-29: every /o/{id}/indicators hit, all day).
		if ($details && !isset($ds->list[$section])) {
			return abort(404);
		}
		return $org && $details
			? view('orgsection', [
				'id' => $id,
				'org' => $org,
				'section' => $section,
				'slist' => $ds->list,
				'menu' => $ds->menu,
				'activeDropDown' => $ds->menuActiveDD($section),
				'icons' => $ds->socicons,
				// ⚠ A PAGED tab asks the api for one page from `offset`; the api
				// answers that page with its `total`, and the view says "showing
				// X-Y of M" and links the other pages. Paged: the City Record notice
				// tabs (`paged` in OrgsDatasets; before 2026-10-12 they fetched every
				// row, 47 MB for Sanitation) and every tab on the generic section
				// endpoint (it cut at 10,000 rows silently: Sanitation's Civil List).
				'url' => ($details['fapireq'] ?? null)
					? DatabookAPI::url(sprintf($details['fapireq'], $id)
						. (($details['paged'] ?? false) ? '?offset=' . self::pageOffset() : ''))
					: DatabookAPI::url("/get/orgs/section/{$id}/{$details['table']}?offset=" . self::pageOffset()),
				'paged' => !($details['server'] ?? null)
					&& (bool)(($details['paged'] ?? false) || !($details['fapireq'] ?? null)),
				// SERVER-PAGED tabs (#1142, `server` in OrgsDatasets): the table asks the api for one
				// page at a time, sorted, searched and filtered over every row the org has.
				'serverUrl' => ($details['server'] ?? null)
					? DatabookAPI::url("/get/orgs/section-rows/{$id}/{$details['table']}") : '',
				'valuesUrl' => ($details['server'] ?? null)
					? DatabookAPI::url("/get/orgs/section-values/{$id}/{$details['table']}") : '',
				// ⚠ THE CONTROLLER MUST NAME EVERY KEY THE VIEW READS. #247 shipped a
				// page where the API served three payload keys, the Blade read them and
				// every unit guard passed — but this array never passed them, and
				// `$x ?? []` degraded politely, so the section simply did not render.
				// Only fetching the page found it. `?? ''` here would repeat that, so
				// the key is always present and the view's fetch is a no-op when the
				// section has no table of its own.
				'coverageUrl' => isset($details['table'])
					? DatabookAPI::url("/get/orgs/section-coverage/{$details['table']}")
					: '',
				'contractWorkUrl' => DatabookAPI::url("/get/orgs/contract-work/{$id}"),
				'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null,
				'breadcrumbs' => Breadcrumbs::orgSect($org['id'], self::dispName($org), $section, $ds->list[$section]),
				'details' => $details,
				'map' => $details['map'] ?? null,
				####### seo ########
				#'schema' => Schema::org($org),
				// Each tab names itself (SEO review, 2026-12-01: every tab shared the profile's title).
				'pagetitle' => "{$dispName} · {$ds->list[$section]}",
				'snippet' => self::tabSnippet($org, (string) $ds->list[$section], (string) ($details['fullname'] ?? '')),
				'canonicalUrl' => route('orgProfile', ['id' => $id, 'orgslug' => Str::slug($org['name'], '-')]),
				// orgCharts/payroll: every fiscal year of the org's payroll, summed in SQL
				// (the table is one 10,000-row page) — test_org_people_tabs.py.
				'payrollStatsUrl' => DatabookAPI::url("/get/orgs/stats-payroll/{$id}"),
			])
			: abort(404);
	}


	/**
	 * Show organization procurement section (Highlights, Contracts, Solicitations, Vendors).
	 *
	 * @param  int  	$id
	 * @param  array  	$org
	 * @param  string  	$section
	 * @return \Illuminate\View\View
	 */
	/**
	 * The org's own news (docs/PROJECT-NEWS-PLAN.md §7): "Meetings" for a community board.
	 * Only an org whose news Databook reads has the tab; any other is a 404. The payload is
	 * the api's (App\Custom\OrgNews); a failed read renders the page with a short notice.
	 */
	protected function orgNews($id, $org)
	{
		$has = \App\Custom\OrgNews::has($id);
		if ($has === null) {
			return abort(503);                 // the api could not say: never a 404 for an org that may have news
		}
		if (!$has) {
			return abort(404);
		}
		$orgslug = Str::slug($org['name'], '-');
		$ds = new OrgsDatasets();
		$dispName = self::dispName($org);
		$label = \App\Custom\OrgNews::tabLabel($org);
		return view('org_news', [
			'id' => $id,
			'org' => $org,
			'section' => 'news',
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => '',
			'icons' => $ds->socicons,
			'news' => \App\Custom\OrgNews::get($id),
			'isBoard' => \App\Custom\OrgNews::isBoard($org),
			'breadcrumbs' => Breadcrumbs::orgSect($org['id'], $dispName, 'news', $label),
			'canonicalUrl' => route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'news']),
			'pagetitle' => "{$dispName} · {$label}",
			'snippet' => \App\Custom\OrgNews::isBoard($org)
				? "Upcoming meetings and recent agendas, minutes and notices of {$dispName}, from its own website."
				: "Recent news and press releases from {$dispName}, in its own words, from its own website.",
		]);
	}

	/**
	 * The Workforce tab (People, 2026-10-19; handoff §7 A2): people paid, starts and
	 * separations by fiscal year, the most-held titles, the Civil List by calendar
	 * year and the newest Local Law 18 snapshot. Every figure comes from
	 * /get/orgs/workforce/{id}, which reads what build_org_workforce computed after
	 * load; nothing is computed here. Only an answer is cached: a failed call is
	 * shown as unavailable and asked again (CLAUDE.md, `reqOCE` returns false).
	 */
	protected function orgWorkforce($id, $org)
	{
		$orgslug = Str::slug($org['name'], '-');
		$key = "org-workforce:{$id}";
		$wf = Cache::get($key);
		if (!is_array($wf)) {
			$wf = DatabookAPI::reqOCE("/get/orgs/workforce/{$id}", 10);
			if (is_array($wf) && array_key_exists('available', $wf))
				Cache::put($key, $wf, 3600);
			else
				$wf = null;
		}
		$ds = new OrgsDatasets();
		$dispName = self::dispName($org);
		return view('org_workforce', [
			'id' => $id,
			'org' => $org,
			'orgslug' => $orgslug,
			'section' => 'workforce',
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => '',
			'icons' => $ds->socicons,
			'wf' => $wf,
			// The EEPC reports' own words, fetched by the browser when a reader opens one.
			'eepcTextUrl' => DatabookAPI::url('/get/eepc/report-text/'),
			'breadcrumbs' => Breadcrumbs::orgSect($org['id'], $dispName, 'workforce', 'Workforce'),
			'canonicalUrl' => route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'workforce']),
			'pagetitle' => "{$dispName} · Workforce",
			'snippet' => "People paid, starts and separations, titles and demographics at {$dispName}, from the City's payroll, Civil List and Local Law 18 report.",
		]);
	}

	/**
	 * The budget explorer for this agency (docs/FINANCES-SECTION-PLAN.md §3): the same
	 * partial and payload as /finances/budget/agency/{id} (FinancesController::explorer),
	 * inside the profile frame, as the first page of the Finances tab group.
	 */
	protected function orgBudget($id, $org)
	{
		$orgslug = Str::slug($org['name'], '-');
		// `?vs=` moves to the fragment (performance #1483, FinancesController::vsToFragment).
		if ($r = FinancesController::vsToFragment(request(), route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'budget']))) {
			return $r;
		}
		$ds = new OrgsDatasets();
		$dispName = self::dispName($org);
		$x = FinancesController::explorer((string) $id, request());
		return FinancesController::edgeCache(response()->view('org_budget', array_merge($x, [
			'id' => $id,
			'org' => $org,
			'orgslug' => $orgslug,
			'section' => 'budget',
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => $ds->menuActiveDD('budget'),
			'icons' => $ds->socicons,
			'breadcrumbs' => Breadcrumbs::orgSect($org['id'], $dispName, 'budget', 'Budget'),
			'canonicalUrl' => route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'budget']),
			'pagetitle' => "{$dispName} · Budget",
			'snippet' => "{$dispName}'s expense budget at each stage the City publishes it, with personal services, other than personal services and budgeted positions, over time and against other agencies.",
		])), $x['explorerComplete']);
	}

	/**
	 * Digital Services agency overview (org profile tab, 2026-09-24).
	 * Only orgs in the section's contract scope have one; any other org's URL
	 * redirects to its profile. The web estate block reads the PUBLIC tables
	 * only; the security posture is a separate, password-protected subpage.
	 */
	protected function orgDigitalServices($id, $org)
	{
		$orgslug = Str::slug($org['name'], '-');
		if (!\App\Custom\DigitalServicesScope::has($id)) {
			return redirect()->route('orgProfile', ['id' => $id, 'orgslug' => $orgslug]);
		}
		$ds = new OrgsDatasets();
		$estate = DatabookAPI::reqOCE("/oce/digital-reform/agency/{$id}/web-estate", 15);
		$dispName = self::dispName($org);
		$common = [
			'id' => $id,
			'org' => $org,
			'orgslug' => $orgslug,
			'section' => 'digital',
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => '',
			'icons' => $ds->socicons,
			'estate' => is_array($estate) && ($estate['available'] ?? false) ? $estate : null,
			'spellings' => \App\Custom\DigitalServicesScope::spellings($id),
			'breadcrumbs' => Breadcrumbs::orgSect($org['id'], $dispName, 'digital', 'Digital'),
			'canonicalUrl' => route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'digital']),
		];
		// ⚠ ESTATE-ONLY (owner, 2026-10-01): an org with web-estate hosts and no
		// contract scope gets the Web estate band alone; no band payload is asked for.
		if (!\App\Custom\DigitalServicesScope::hasContracts($id)) {
			return view('org_digital_services', array_merge($common, [
				'estateOnly' => true,
				'pagetitle' => "{$dispName} · Digital",
				'snippet' => "Public websites and web applications of {$dispName}.",
			]));
		}

		// ⚠⚠ THE BANDS ARE THE SECTION PAGES' OWN BANDS, SLICED. Each is built by the
		// same public builder the Overview and its page call, over the same endpoint
		// asked for this org (`org=`), which scopes every figure through one
		// predicate server-side. Nothing here computes a figure.
		$pc = app(ProcurementController::class);
		$shared = $pc->digitalReformViewData(request(), (int) $id);
		$lic = DatabookAPI::reqOCE("/oce/licenses?org={$id}", 30);
		$dataLens = DatabookAPI::reqOCE("/oce/licenses/data?org={$id}", 30);
		$masters = DatabookAPI::reqOCE("/oce/digital-reform/masters?org={$id}", 30);
		$calls = DatabookAPI::reqOCE("/oce/digital-reform/call-centers?org={$id}", 20);
		// Every contract and vendor of this org, for the band tables (`0` = all rows,
		// honoured only for an agency slice). A SEPARATE request from $shared: the
		// Vendors band must keep the default ranking (test_the_vendors_page_leads_…).
		$full = DatabookAPI::reqOCE("/oce/digital-reform/all?org={$id}&contract_limit=0&vendor_limit=0"
			. "&contract_sort=amount&contract_order=desc&vendor_sort=amount&vendor_order=desc", 60);
		$bands = array_merge(
			$shared,
			ProcurementController::agencyBands($shared, $lic, $dataLens, $masters),
			[
				'callCenters' => (is_array($calls) && ($calls['available'] ?? false)) ? $calls : null,
				'licSummary' => is_array($lic) ? ($lic['summary'] ?? null) : null,
				// ⚠ The band's `families` is its top 8; the tile counts them all.
				'familyCount' => is_array($lic) ? count($lic['families'] ?? []) : 0,
				// ⚠ The tables list the SAME rows the bands summarise, from the same
				// org-scoped payloads; nothing is re-derived for them.
				'allContracts' => is_array($full) ? ($full['contracts']['contracts'] ?? []) : [],
				'allVendors' => is_array($full) ? ($full['vendors']['vendors'] ?? []) : [],
				// Ranked as the Products and Data pages rank them (App\Custom\FamilyRank).
				'allFamilies' => is_array($lic) ? \App\Custom\FamilyRank::ranked($lic) : [],
				'dataFamilies' => is_array($dataLens)
					? \App\Custom\FamilyRank::rank($dataLens['content']['rows'] ?? [],
						\App\Custom\FamilyRank::paidLoaded($dataLens['content']['money'] ?? [])) : [],
				'dataTools' => is_array($dataLens) ? ($dataLens['tools']['rows'] ?? []) : [],
				'allMasters' => is_array($masters) ? ($masters['rows'] ?? []) : [],
			]
		);
		return view('org_digital_services', array_merge($bands, $common, [
			'estateOnly' => false,
			'pagetitle' => "{$dispName} · Digital",
			'snippet' => "Digital services contracts, products and web estate for {$dispName}.",
		]));
	}

	/**
	 * One web-estate host, under the org it is attributed to (owner, 2026-10-01).
	 * Reads the PUBLIC web-estate tables only (no version, no raw Server header:
	 * those are the gated posture). A host attributed to another org redirects
	 * there; an unattributed or unknown host is a 404. A component links to its
	 * product family only when the Explorer's own feed maps it, by its own name.
	 */
	public function orgDigitalHost($id, $orgslug, $host)
	{
		if ($host !== strtolower($host)) {   // one URL per host: the canonical is lowercase
			return redirect(route('orgDigitalHost', ['id' => $id, 'orgslug' => $orgslug, 'host' => strtolower($host)]), 301);
		}
		$d = DatabookAPI::reqOCE('/oce/digital-reform/web-estate/host/' . rawurlencode($host), 15);
		if (!is_array($d)) {
			$d = ['available' => false];
		}
		$hostOrg = (int) ($d['host']['org_id'] ?? 0);
		if (($d['available'] ?? false) && (!($d['found'] ?? false) || !$hostOrg)) {
			abort(404);
		}
		if ($hostOrg && $hostOrg !== (int) $id) {
			return redirect(\App\Custom\DigitalServicesScope::hostUrl($hostOrg, $d['org']['name'] ?? '', $host), 301);
		}
		$org = $this->fetchOrg($id);
		if (!$org) {
			abort(404);
		}
		$slugs = self::estateSlugs();
		$ds = new OrgsDatasets();
		$dispName = self::dispName($org);
		$orgslug = Str::slug($org['name'], '-');
		$tabUrl = route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'digital']);
		return view('org_digital_host', [
			'id' => $id,
			'org' => $org,
			'orgslug' => $orgslug,
			'section' => 'digital',
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => '',
			'icons' => $ds->socicons,
			'hostName' => $host,
			'd' => $d,
			'slugs' => $slugs,
			'tabUrl' => $tabUrl,
			'breadcrumbs' => array_merge(Breadcrumbs::orgSect($org['id'], $dispName, 'digital', 'Digital'),
				[[null, $host]]),
			'pagetitle' => "{$host} · {$dispName} · Digital",
			'snippet' => "What {$host} runs, from a passive audit of the City's public web estate.",
			'canonicalUrl' => \App\Custom\DigitalServicesScope::hostUrl($id, $org['name'], $host),
			'backHref' => $tabUrl . '#web-estate',
			'backLabel' => 'Web estate',
		]);
	}

	/**
	 * Every web-estate host's ONE address on the Digital Services site (owner,
	 * 2026-11-03: "a page for every web estate profile"). A host attributed to an org
	 * 301s to its page under that org, which stays canonical; the hosts no org claims
	 * (20 of 243, 2026-11-03) render here, without an org header.
	 */
	public function webEstateHost($host)
	{
		if ($host !== strtolower($host)) {
			return redirect(route('research.digital-reform.web-estate.host', ['host' => strtolower($host)]), 301);
		}
		$d = DatabookAPI::reqOCE('/oce/digital-reform/web-estate/host/' . rawurlencode($host), 15);
		if (!is_array($d)) {
			$d = ['available' => false];
		}
		if (($d['available'] ?? false) && !($d['found'] ?? false)) {
			abort(404);
		}
		if (!empty($d['host']['org_id']) && !empty($d['org']['name'])) {
			return redirect(\App\Custom\DigitalServicesScope::hostUrl($d['host']['org_id'], $d['org']['name'], $host), 301);
		}
		return view('org_digital_host', [
			'standalone' => true,
			'id' => 0,
			'org' => null,
			'orgslug' => '',
			'section' => 'digital',
			'hostName' => $host,
			'd' => $d,
			'slugs' => self::estateSlugs(),
			'tabUrl' => route('research.digital-reform.web-estate'),
			'backHref' => route('research.digital-reform.web-estate'),
			'backLabel' => 'All City sites',
			'pagetitle' => "{$host} · Web estate",
			'snippet' => "What {$host} runs, from a passive audit of the City's public web estate.",
			'canonicalUrl' => route('research.digital-reform.web-estate.host', ['host' => $host]),
		]);
	}

	/** component name -> its licence-family slug, from the Explorer feed. */
	private static function estateSlugs(): array
	{
		$slugs = [];
		foreach ((((new \App\Services\WebEstateService())->feed() ?? [])['components'] ?? []) as $name => $c) {
			if (!empty($c['databook_slug'])) {
				$slugs[$name] = $c['databook_slug'];
			}
		}
		return $slugs;
	}

	/**
	 * The web-estate SECURITY posture for one agency (2026-09-25). Restricted.
	 *
	 * ⚠⚠ nginx basic auth (security.htpasswd) is what gates this page — the app
	 * has no user system — and the api call below carries the server-held editor
	 * token, so anything that reached this method unauthenticated WOULD render the
	 * target list. The route is therefore in both app server blocks'
	 * `location ~* …/digital(-services)?/security` gate, and `/index.php/…` cannot
	 * route around it (RejectFrontControllerPath) — test_security_subpage_gate.py.
	 */
	/**
	 * One org for the admin security page (SecurityAdmin::show), with its display
	 * name; null when there is no such org. The page itself moved into the Workspace
	 * (owner, 2026-10-07): /o/{id}-{slug}/digital/security 301s there.
	 */
	public function fetchOrgForSecurity(int $id): ?array
	{
		$org = $this->fetchOrg($id);
		return $org ? ['id' => $org['id'] ?? $id, 'name' => self::dispName($org)] : null;
	}

	protected function orgProcurementSection($id, $org, $section)
	{
		$dispName = self::dispName($org);
		$ds = new OrgsDatasets();
		
		// Map section to subsection name
		$subsectionMap = [
			'procurement-highlights' => 'highlights',
			'procurement-contracts' => 'contracts',
			'procurement-solicitations' => 'solicitations',
			'procurement-vendors' => 'vendors',
			'procurement-transactions' => 'transactions',
		];
		
		$subsection = $subsectionMap[$section] ?? 'highlights';

		// NYCHA is a separate public authority — its procurement lives in the
		// dedicated /oce/nycha/* domains (Checkbook `_NYCHA` feeds), NOT the City
		// contracts/solicitations/spending tables that the shared agency_body reads
		// (which is why the standard tab is empty for it). Render the NYCHA hub body
		// (explanatory flag + the four domain cards) instead.
		$isNycha = (string) ($org['id'] ?? '') === '170020034'
			|| stripos($org['name'] ?? '', 'housing authority') !== false;
		if ($isNycha) {
			$orgslug = Str::slug($org['name'], '-');
			// Shared org-profile chrome for every NYCHA procurement page (org header
			// + on-page NYCHA tabs). The tabs/cards build orgSection URLs from these.
			$chrome = [
				'id' => $id,
				'org' => $org,
				'section' => $section,
				'subsection' => $subsection,
				'orgslug' => $orgslug,
				'slist' => $ds->list,
				'menu' => $ds->menu,
				'activeDropDown' => 'Procurement',
				'icons' => $ds->socicons,
				'breadcrumbs' => Breadcrumbs::orgSect($org['id'], self::dispName($org), $section, $ds->list[$section] ?? 'Procurement'),
				'canonicalUrl' => route('orgProfile', ['id' => $id, 'orgslug' => $orgslug]),
			];
			// A fiscal year is four digits or none: `?fiscal_year[]=` was a 500 and any other
			// string went unencoded into the api URL below (review 2026-11-14 L29).
			$fy = request()->textInput('fiscal_year');
			$fy = preg_match('/^\d{4}$/', $fy) ? $fy : '';
			$q  = $fy ? "?fiscal_year={$fy}" : '';
			$qc = $fy ? "&fiscal_year={$fy}" : '';
			switch ($section) {
				case 'procurement-nycha-budget':
					$bq = trim(request()->textInput('q', ''));
					$bsort = request()->textInput('sort', 'modified');
					$border = request()->textInput('order', 'desc') === 'asc' ? 'asc' : 'desc';
					$bpage = max(1, (int) request()->input('page', 1));
					$brecUrl = '/oce/nycha/budget/records?limit=25&page=' . $bpage
						. '&sort=' . urlencode($bsort) . '&order=' . $border
						. ($fy ? '&fiscal_year=' . $fy : '') . ($bq !== '' ? '&q=' . urlencode($bq) : '');
					return view('procurement.nycha_budget', $chrome + [
						'pagetitle' => "{$dispName} · Expense budget",
						'snippet' => "NYCHA expense budget — adopted, modified, committed, and actual spending.",
						'summary' => self::nychaRead('/oce/nycha/budget/summary', 60, ['available' => false, 'read_failed' => true, 'latest_year' => null, 'totals' => [], 'by_year' => [], 'by_category' => []]),
						'units'   => self::nychaRead('/oce/nycha/budget/units' . $q, 60, ['available' => false, 'data' => [], 'total' => 0]),
						'records' => self::nychaRead($brecUrl, 60, ['available' => false, 'data' => [], 'total' => 0, 'page' => 1, 'pages' => 1]),
						'recFilters' => ['q' => $bq, 'fiscal_year' => $fy, 'sort' => $bsort, 'order' => $border],
					]);
				case 'procurement-nycha-revenue':
					$vq = trim(request()->textInput('q', ''));
					$vsort = request()->textInput('sort', 'recognized');
					$vorder = request()->textInput('order', 'desc') === 'asc' ? 'asc' : 'desc';
					$vpage = max(1, (int) request()->input('page', 1));
					$vrecUrl = '/oce/nycha/revenue/records?limit=25&page=' . $vpage
						. '&sort=' . urlencode($vsort) . '&order=' . $vorder
						. ($fy ? '&fiscal_year=' . $fy : '') . ($vq !== '' ? '&q=' . urlencode($vq) : '');
					return view('procurement.nycha_revenue', $chrome + [
						'pagetitle' => "{$dispName} · Revenue",
						'snippet' => "NYCHA revenue — adopted, modified, and recognized by funding source.",
						'summary' => self::nychaRead('/oce/nycha/revenue/summary', 60, ['available' => false, 'read_failed' => true, 'latest_year' => null, 'totals' => [], 'by_year' => [], 'by_category' => [], 'by_funding_source' => []]),
						'sources' => self::nychaRead('/oce/nycha/revenue/sources' . $q, 60, ['available' => false, 'data' => [], 'total' => 0]),
						'records' => self::nychaRead($vrecUrl, 60, ['available' => false, 'data' => [], 'total' => 0, 'page' => 1, 'pages' => 1]),
						'recFilters' => ['q' => $vq, 'fiscal_year' => $fy, 'sort' => $vsort, 'order' => $vorder],
					]);
				case 'procurement-nycha-contracts':
					// Record explorer: search/filter/sort/paginate individual contracts.
					$cq    = trim(request()->textInput('q', ''));
					$csort = request()->textInput('sort', 'current');
					$corder = request()->textInput('order', 'desc') === 'asc' ? 'asc' : 'desc';
					$cpage = max(1, (int) request()->input('page', 1));
					$clim  = 25;
					$cUrl  = '/oce/nycha/contracts?limit=' . $clim
						. '&page=' . $cpage . '&sort=' . urlencode($csort) . '&order=' . $corder
						. ($cq !== '' ? '&q=' . urlencode($cq) : '') . $qc;
					return view('procurement.nycha_contracts', $chrome + [
						'pagetitle' => "{$dispName} · Contracts",
						'snippet' => "NYCHA contracts — original, current, and invoiced value by vendor.",
						'summary' => self::nychaRead('/oce/nycha/contracts/summary', 60, ['available' => false, 'read_failed' => true, 'totals' => [], 'by_year' => [], 'top_vendors' => []]),
						'contracts' => self::nychaRead($cUrl, 60, ['available' => false, 'data' => [], 'total' => 0, 'page' => 1, 'pages' => 1]),
						'filters' => ['q' => $cq, 'fiscal_year' => $fy, 'sort' => $csort, 'order' => $corder],
					]);
				case 'procurement-nycha-spending':
					$ssum = self::nychaRead('/oce/nycha/spending/summary', 60, ['available' => false, 'read_failed' => true, 'latest_year' => null, 'totals' => [], 'by_year' => [], 'by_category' => [], 'by_funding_source' => [], 'section_8' => [], 'top_vendors' => []]);
					// Payment (record) explorer: FY-scoped (default latest) so each query
					// prunes to one partition instead of the full 22.56M-row lake.
					$sFy   = $fy ?: ($ssum['latest_year'] ?? null);
					$sq    = trim(request()->textInput('q', ''));
					$scat  = request()->textInput('spending_category', '');
					$ss8   = request()->textInput('section_8', '');
					$ssort = request()->textInput('sort', 'amount');
					$sorder = request()->textInput('order', 'desc') === 'asc' ? 'asc' : 'desc';
					$spage = max(1, (int) request()->input('page', 1));
					$recUrl = '/oce/nycha/spending/records?limit=25&page=' . $spage
						. '&sort=' . urlencode($ssort) . '&order=' . $sorder
						. ($sFy ? '&fiscal_year=' . $sFy : '')
						. ($sq !== '' ? '&q=' . urlencode($sq) : '')
						. ($scat !== '' ? '&spending_category=' . urlencode($scat) : '')
						. (in_array($ss8, ['Y', 'N'], true) ? '&section_8=' . $ss8 : '');
					return view('procurement.nycha_spending', $chrome + [
						'pagetitle' => "{$dispName} · Spending",
						'snippet' => "NYCHA spending — every payment by category, funding source, and development.",
						'summary' => $ssum,
						'developments' => self::nychaRead('/oce/nycha/spending/by-development?sort=spending&limit=50' . ($sFy ? '&fiscal_year=' . $sFy : ''), 60, ['available' => false, 'data' => [], 'total' => 0]),
						'records' => self::nychaRead($recUrl, 60, ['available' => false, 'data' => [], 'total' => 0, 'page' => 1, 'pages' => 1]),
						'recFilters' => ['q' => $sq, 'fiscal_year' => $sFy, 'spending_category' => $scat, 'section_8' => $ss8, 'sort' => $ssort, 'order' => $sorder],
					]);
				case 'procurement-nycha-contract':
					// Individual NYCHA contract profile (detail + actual payments).
					$cpId = trim(request()->textInput('id', ''));
					if ($cpId === '') {
						return redirect(route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'procurement-nycha-contracts']));
					}
					$cp = self::nychaRead('/oce/nycha/contract?id=' . urlencode($cpId), 60, ['available' => false]);
					// A failed read is not "no such contract" (review 2026-11-20 M11).
					if (!empty($cp['read_failed'])) {
						abort(503, 'NYCHA contract could not be loaded');
					}
					if (empty($cp['available'])) {
						abort(404, 'NYCHA contract not found');
					}
					return view('procurement.nycha_contract_profile', $chrome + [
						'pagetitle' => "{$cpId} · NYCHA contract",
						'snippet' => "NYCHA contract {$cpId} — value, vendor, and actual payments (Checkbook NYC).",
						'cp' => $cp,
						'cid' => $cpId,
					]);
				case 'procurement-nycha-vendors':
					// Directory of every NYCHA vendor. Matched vendors link to the
					// City vendor profile; unmatched get a NYCHA-native profile.
					$nvq = trim(request()->textInput('q', ''));
					$nvsort = request()->textInput('sort', 'spending');
					$nvorder = request()->textInput('order', 'desc') === 'asc' ? 'asc' : 'desc';
					$nvpage = max(1, (int) request()->input('page', 1));
					$nvUrl = '/oce/nycha/vendors?limit=25&page=' . $nvpage
						. '&sort=' . urlencode($nvsort) . '&order=' . $nvorder
						. ($nvq !== '' ? '&q=' . urlencode($nvq) : '');
					return view('procurement.nycha_vendors', $chrome + [
						'pagetitle' => "{$dispName} · Vendors",
						'snippet' => "NYCHA vendors — contract and payment activity, linked to City vendor profiles where matched.",
						'vendors' => self::nychaRead($nvUrl, 60, ['available' => false, 'read_failed' => true, 'data' => [], 'total' => 0, 'page' => 1, 'pages' => 1]),
						'filters' => ['q' => $nvq, 'sort' => $nvsort, 'order' => $nvorder],
					]);
				case 'procurement-nycha-vendor':
					// NYCHA-native vendor profile (for vendors with no PASSPort record).
					$vpName = trim(request()->textInput('name', ''));
					if ($vpName === '') {
						return redirect(route('orgSection', ['id' => $id, 'orgslug' => $orgslug, 'section' => 'procurement-nycha-vendors']));
					}
					$vp = self::nychaRead('/oce/nycha/vendor?name=' . urlencode($vpName), 60,
						['available' => false, 'contract_list' => [], 'contracts' => null, 'spending' => null]);
					// Crosswalked vendors have a richer City profile (which now shows
					// NYCHA activity) — send them there instead of the NYCHA-native page.
					if ($vp && !empty($vp['vendor_id'])) {
						return redirect(route('procurement.vendor', ['id' => $vp['vendor_id']]));
					}
					return view('procurement.nycha_vendor_profile', $chrome + [
						'pagetitle' => "{$vpName} · NYCHA vendor",
						'snippet' => "NYCHA vendor {$vpName} — contracts and spending (Checkbook NYC).",
						'vp' => $vp,
						'vname' => $vpName,
					]);
				default: // procurement-highlights (and any other procurement-* for NYCHA) → finances overview
					$councilStat = DatabookAPI::req('/get/orgs/stats-reg/' . $id . '/council_discretionary_public');
					return view('org_procurement_section', $chrome + [
						'isNycha' => true,
						'pagetitle' => "{$dispName} · Finances & procurement",
						'snippet' => "NYCHA finances & procurement — budget, revenue, contracts, spending (Checkbook NYC), and Council discretionary funding.",
						'budget'    => self::nychaRead('/oce/nycha/budget/summary', 30, ['available' => false, 'read_failed' => true, 'totals' => []]),
						'revenue'   => self::nychaRead('/oce/nycha/revenue/summary', 30, ['available' => false, 'read_failed' => true, 'totals' => []]),
						'contracts' => self::nychaRead('/oce/nycha/contracts/summary', 30, ['available' => false, 'read_failed' => true, 'totals' => []]),
						'spending'  => self::nychaRead('/oce/nycha/spending/summary', 30, ['available' => false, 'read_failed' => true, 'totals' => []]),
						'councilCount' => (int) ($councilStat[0]['count'] ?? 0),
					]);
			}
		}

		// Fetch procurement data from OCE API (cached 24h — data refreshes daily).
		// ⚠ A FAILED call is not an answer (review 2026-11-14 M4): Cache::remember kept reqOCE's
		// `false` for 24h, and the page said "no procurement data". Now only an answer is kept
		// (the payload, or the api's "Agency not found"); a failure serves the last good payload,
		// or the 503 page, and is retried after a minute (App\Custom\LastGood).
		$data = \App\Custom\LastGood::fetch("org_procurement_" . md5($org['name']), 86400,
			fn () => DatabookAPI::reqOCE("/oce/agency/procurement?name=" . urlencode($org['name']), 60),
			fn ($v) => is_array($v) && (isset($v['agency']) || ($v['detail'] ?? null) === 'Agency not found'));
		if (!is_array($data))
			\App\Custom\Unavailable::abort(60);
		
		if (!$data || !isset($data['agency'])) {
			// If no procurement data, show empty state
			$data = [
				'agency' => ['name' => $org['name']],
				'stats' => [],
				'monthly_activity' => [],
				'yearly_spending' => [],
				'contracts' => [],
				'solicitations' => [],
				'vendors' => [],
			];
		}
		
		// Transactions are loaded client-side (lazy AJAX) in the view to avoid a slow
		// blocking OCE fetch that could exceed the request timeout (504). The Checkbook
		// query for large agencies is expensive; fetching it in the browser keeps the
		// page responsive. See org_procurement_section.blade.php (transactions subsection).
		$transactions = [];
		
		return view('org_procurement_section', [
			'id' => $id,
			'org' => $org,
			'section' => $section,
			'subsection' => $subsection,
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => 'Procurement',
			'icons' => $ds->socicons,
			'breadcrumbs' => Breadcrumbs::orgSect($org['id'], self::dispName($org), $section, $ds->list[$section] ?? 'Procurement'),
			
			// Procurement data
			'agency' => $data['agency'],
			'stats' => $data['stats'] ?? [],
			'monthly_activity' => $data['monthly_activity'] ?? [],
			'yearly_spending' => $data['yearly_spending'] ?? [],
			'contracts' => $data['contracts'] ?? [],
			'solicitations' => $data['solicitations'] ?? [],
			'vendors' => $data['vendors'] ?? [],
			'transactions' => $transactions,
			
			####### seo ########
			'pagetitle' => "{$dispName} · Procurement",
			'snippet' => "Procurement data for {$dispName} including contracts, solicitations, and vendors.",
			'canonicalUrl' => route('orgProfile', ['id' => $id, 'orgslug' => Str::slug($org['name'], '-')]),
		]);
	}




	/**
	 * Show organization notice subsection.
	 *
	 * @param  int  	$id
	 * @param  string  	$subsection
	 * @return \Illuminate\View\View
	 */
	public function orgNoticesSection($id, $subsection)
	{
		return $this->orgSection($id, "notices/{$subsection}");
	}


	/**
	 * Show organization capital projects section.
	 *
	 * @param  int  	$id
	 * @return \Illuminate\View\View
	 */
	public function orgProjectSection($id, $orgslug = '')
	{
		$section = 'projects';
		$org = $this->fetchOrg($id);
		$dispName = self::dispName($org);
		$ds = new OrgsDatasets();
		$details = $ds->get($section);
		return $org && $details
			? view('orgprojectsection', [
				'id' => $id,
				'org' => $org,
				'section' => $section,
				'slist' => $ds->list,
				'menu' => $ds->menu,
				'activeDropDown' => $ds->menuActiveDD($section),
				'icons' => $ds->socicons,
				// ⚠⚠ NOT the generic `/get/orgs/section/{id}/{tbl}` any more. That
				// endpoint hardcodes the quoted `"wegov-org-id"` column and the spine's
				// is `wegov_org_id`, so it CANNOT serve `capital_projects` — which is
				// why this tab was the last surface still on the retired series.
				'url' => DatabookAPI::url("/get/capital/projects/by-org/{$id}"),
				// ⚠⚠ THE MAP'S OWN SOURCE, SCOPED THE SAME WAY AS THE TABLE. When this
				// tab was repointed at the spine (`94e6379`) its map was left reading
				// `GEO_JSON` off the table — a column the spine does not serve — so it
				// drew **0 features** while the table held 2,798 projects. Measured on
				// the rendered page 2026-09-10 from
				// `map.getSource('route')._data.features.length`, with a clean
				// container, a loaded style and an empty console: the same class as
				// this tab's eight blank tiles, found the same way, one organ over.
				'capGeojsonUrl' => DatabookAPI::url('/get/capital/geojson?' . http_build_query(['org' => $id])),
				// ⚠ The SAME two keys orgsection passes. This method renders a
				// DIFFERENT view (orgprojectsection) for the same kind of section, so
				// adding them to one and not the other is exactly how the first
				// attempt shipped a scope note that never appeared on /projects.
				'coverageUrl' => DatabookAPI::url("/get/orgs/section-coverage/{$details['table']}"),
				'contractWorkUrl' => DatabookAPI::url("/get/orgs/contract-work/{$id}"),
				// Capital projects carried on ANOTHER agency's budget that name this org.
				'altProjectsUrl' => DatabookAPI::url("/get/orgs/capital-projects-via/{$id}"),
				// the "Open in Maps" filter's label on Capital Planning (MapPage::orgCapitalHref)
				'orgName' => $dispName,
				// The CURRENT Capital Commitment Plan. The section's own table is the
				// series NYC retired in Oct 2023; this is what is happening now.
				'currentPlanUrl' => DatabookAPI::url("/get/orgs/current-capital-plan/{$id}"),
				'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null,
				'breadcrumbs' => Breadcrumbs::orgSect($org['id'], self::dispName($org), $section, $ds->list[$section]),
				'details' => $details,
				'map' => true,
				// ⚠⚠ THE EIGHT `pstats-*` HYDRATION URLs ARE GONE, AND THIS TAB'S
				// TILES WERE BLANK BECAUSE OF THEM. They fetched
				// `/get/orgs/pstats-{measure}/{id}/{pubdate}` over
				// `capitalprojectsdollarscomp`, and the only thing that ever called
				// `loadFinStat()` sat inside the `@if ($details['pubDateFilter'])`
				// block — which the spine contract turns OFF, deliberately, because a
				// derived spine has no per-row publication date. So after the tab was
				// repointed at the spine the loop had no caller: **measured on the
				// rendered page 2026-09-10, all eight tiles read `&nbsp;` and ZERO
				// pstats requests were made**, on every org that has spine projects.
				// The table beside them was correct throughout — which is why a row
				// count or a status code could not see this.
				// ⚠ The tiles are SERVER-RENDERED from the spine now, exactly as the
				// district tab's are (`distprojectsection`), so there is nothing left
				// to hydrate and no unit to re-scale.
				'capital' => DatabookAPI::reqOCE("/get/capital/stats/org/{$id}") ?: null,
				// Stats for an org matched by TEXT rather than by org id. Such an org
				// holds NO spine row — so `/get/capital/stats/org/{id}` correctly
				// answers `found: false` for it, and this is the only figure it has.
				'unionStatsUrl' => DatabookAPI::url("/get/orgs/pstats-union/{$id}"),
				####### seo ########
				#'schema' => Schema::org($org),
				// Each tab names itself (SEO review, 2026-12-01: every tab shared the profile's title).
				'pagetitle' => "{$dispName} · {$ds->list[$section]}",
				'snippet' => self::tabSnippet($org, (string) $ds->list[$section], (string) ($details['fullname'] ?? '')),
				'canonicalUrl' => route('orgProfile', ['id' => $id, 'orgslug' => Str::slug($org['name'], '-')]),
			])
			: abort(404);
	}


	/**
	 * Show capital project.
	 *
	 * @param  string  	$prjId
	 * @return \Illuminate\View\View
	 */
	/**
	 * One capital project, from the spine.
	 *
	 * ⚠⚠ TWO LIVE DEFECTS THIS REPLACES, BOTH MEASURED 2026-09-06.
	 *
	 * `/p/111PO111-17` returned **404** — a real project in the current Capital
	 * Commitment Plan. The old action required `fetchOrg()` to succeed, and
	 * **4,568 of 17,024 spine rows carry no `wegov_org_id`** (27%), so a quarter
	 * of the capital programme had no page at all. The org shell is now
	 * conditional: an agency we know gets its profile chrome, and one we do not
	 * still gets a project page.
	 *
	 * `/p/110WLM` returned **200** and showed ONE project — that id is carried by
	 * DCAS (856) and agency 068. A bare FMS id does not identify a project:
	 * 1,160 ids are shared across agencies, covering 2,371 rows. The endpoint
	 * returns the CHOICES and never picks; this renders them.
	 *
	 * ⚠ The canonical id is the agency-concatenated form (`035L103RENO`), which
	 * is what CPDB, Parks and Climate Budgeting all publish and what Databook's
	 * legacy URL already used. A bare id still resolves when it is unique.
	 */
	public function project($prjId, $prjslug = '')
	{
		$section = 'projects';
		$ds = new OrgsDatasets();
		$details = $ds->get($section);

		// ⚠ The agency is a DISAMBIGUATOR, not a filter — it only ever narrows a
		// shared id to one project, and the endpoint refuses to guess without it.
		$agency = trim(request()->textInput('agency', ''));
		$q = $agency === '' ? '' : ('?agency=' . rawurlencode($agency));
		$p = DatabookAPI::reqOCE('/get/capital/project/' . rawurlencode($prjId) . $q, 15);

		// ⚠ `false` means the API could not be reached; `available` false means it
		// answered and has nothing. Collapsing the two turns a deploy restart into
		// "this project does not exist" (the #135 distinction).
		if ($p === false || !is_array($p))
			return response()->view('errors.service-unavailable', [], 503);

		if (empty($p['found'])) {
			if (!empty($p['ambiguous']))
				return view('capitalprojectchoices', [
					'breadcrumbs' => Breadcrumbs::purePrj($prjId, $prjId),
					'prjId' => $prjId,
					'cap' => $p,
					'pagetitle' => "{$prjId} · More than one project",
				]);
			return abort(404);
		}

		$orgId = $p['header']['wegov_org_id'] ?? null;
		// A malformed org id on the PROJECT's data must not 404 the project page
		// (fetchOrg 404s any non-numeric id): the page renders without its org.
		$org = ($orgId && ctype_digit((string)$orgId)) ? $this->fetchOrg($orgId) : null;
		$name = $p['header']['description'] ?: ($p['id']['maprojid'] ?? $prjId);
		$canonId = ($p['id']['agency_key'] ?? '') . ($p['id']['fms_id'] ?? '');

		return view('capitalproject', [
			// ⚠⚠ EVERY KEY THE VIEW READS MUST BE NAMED HERE (#247). A payload the
			// API serves and the Blade reads still arrives as null unless it is
			// listed, and `?? []` in the view makes that silent.
			'cap' => $p,
			'prjId' => $prjId,
			'canonId' => $canonId,
			'geojsonUrl' => DatabookAPI::url('/get/capital/project/' . rawurlencode($canonId) . '/geometry'),
			// OMB's Climate Budgeting flood-resilience rating, when it rates this project (the Flood & resilience map,
			// owner 2026-11-20): one short call; a failure or "not rated" shows nothing, never a guess
			'floodRating' => self::floodRating($canonId),

			// The org shell renders only when we know the agency — see the note
			// above; requiring it 404'd 4,568 projects.
			'id' => $orgId,
			'org' => $org,
			'section' => $section,
			'slist' => $ds->list,
			'menu' => $ds->menu,
			'activeDropDown' => $ds->menuActiveDD($section),
			'icons' => $ds->socicons,
			'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode($details['fullname']))[0] ?? null,
			'breadcrumbs' => $org
				? Breadcrumbs::orgPrj($orgId, self::dispName($org), $section, $ds->list[$section], $canonId, $name)
				: Breadcrumbs::purePrj($canonId, $name),
			'map' => true,
			####### seo ########
			'pagetitle' => "{$name} · Capital project {$canonId}",
			'snippet' => preg_replace('~\s*[\r\n]+\s*~', ' ', "{$canonId} - {$name}"),
			'canonicalUrl' => route('project', ['prjId' => $canonId, 'prjslug' => Str::slug($name, '-')]),
		]);
	}




	/**
	 * Show events ical feed.
	 *
	 * @return \Illuminate\View\View
	 */
	public function ical($id)
	{
		$data = DatabookAPI::req("/get/orgs/icalevents/{$id}");
		// ⚠ A failed call is a 503 a feed reader retries, never an empty feed that reads as
		// "nothing new" (review 2026-11-14 M4); an empty answer is still the empty feed.
		if ($data === false)
			return \App\Custom\Unavailable::feed();
		if (!$data) {
			return response('BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//WeGovNYC//Databook//EN
END:VCALENDAR', 200)
				->header('Content-type', 'text/calendar');
		}
		return response()->view('icalevents', [
			'data' => $data,
			'agencyName' => $data[0]['wegov-org-name'],
			'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode('City Record Online (CROL)'))[0] ?? null,
		])
			->header('Content-type', 'text/calendar');
	}


	/**
	 * Return news rss feed.
	 *
	 * @return \Illuminate\View\View
	 */
	public function rss($id)
	{
		$data = DatabookAPI::req("/get/orgs/rssnews/{$id}");
		// ⚠ A failed call is a 503 a feed reader retries, never an empty feed that reads as
		// "nothing new" (review 2026-11-14 M4); an empty answer is still the empty feed.
		if ($data === false)
			return \App\Custom\Unavailable::feed();
		if (!$data) {
			return response('<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0">
<channel>
 <title>Databook NYC</title>
 <description>No news found</description>
</channel>
</rss>', 200)
				->header('Content-type', 'text/xml; charset=utf-8');
		}
		return response()->view('rss', [
			'data' => $data,
			'agencyName' => $data[0]['wegov-org-name'],
			'dataset' => DatabookAPI::req('/get/datasets/profile/' . rawurlencode('City Record Online (CROL)'))[0] ?? null,
		])
			->header('Content-type', 'text/xml; charset=utf-8');
	}
}
