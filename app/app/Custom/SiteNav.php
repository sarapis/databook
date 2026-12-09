<?php

namespace App\Custom;

use Illuminate\Support\Facades\Request;

/**
 * The site's navigation: ONE owner (docs/SITE-SHELL-AND-CHAT-PLAN.md §5, C1), and since
 * 2026-10-28 ONE left menu (docs/ONE-MENU-PLAN.md N1, N6): menu() builds it for the
 * signed-in shell (<x-db.site-shell>) and the Workspace (<x-db.workspace>), so the two can
 * never list different pages; since 2026-11-04 it is the same for every viewer, and bar()
 * builds what depends on the person (the app bar's tools, the account menu's counts). The classic layout (signed-out readers, and anyone who steps
 * back) keeps its header for now (owner, 2026-10-29), read from headerNav() and sections(),
 * the same config the menu's Data reads. Its items have the shape components/db/workspace-link draws (key, label, href,
 * icon, count, unit, children). The Data sections and their pages are one config here
 * (dataSections, sections); who may open what in the Workspace is WorkspaceNav's, which
 * bar() reads.
 */
class SiteNav
{
    /**
     * The nine Data sections, ONE list: [key, label, href, blurb, active]. The left menu's
     * Data reads it, as do the classic header, Analytics' content groups and the sitemap, so a
     * section cannot move in one and go stale in another.
     * @return list<array{0: string, 1: string, 2: string, 3: string, 4: bool}>
     */
    /**
     * The TOP MENU's Data row, most read first (owner, 2026-11-09): engaged US reading time in
     * GA4 over 90 days to 2026-11-08 — Jobs 55%, Organizations 18%, Procurement 15%, Capital
     * Projects 8%, People 4%, the rest under 1% each (Finances, new 10-27, near zero). The
     * classic header and the left rail keep dataSections()' order. A section not named here
     * keeps its place after these. News (key `notices`) leads, LEFT of Jobs (owner, 2026-12-08):
     * this order is the signed-in top menu's only; the classic header keeps dataSections()'.
     */
    public const TOP_DATA_ORDER = ['notices', 'jobs', 'organizations', 'procurement', 'projects', 'people',
        'districts', 'schools', 'finances'];

    /** A top-level item's children as the top menu's row shows them: Data's by TOP_DATA_ORDER. */
    public static function topRow(array $item): array
    {
        $kids = $item['children'] ?? [];
        if (($item['key'] ?? null) !== 'data')
            return $kids;
        $rank = array_flip(array_map(fn ($k) => "data:$k", self::TOP_DATA_ORDER));
        $at = array_flip(array_keys($kids));
        uksort($kids, fn ($a, $b) => [$rank[$kids[$a]['key']] ?? PHP_INT_MAX, $at[$a]]
                                  <=> [$rank[$kids[$b]['key']] ?? PHP_INT_MAX, $at[$b]]);
        return array_values($kids);
    }

    public static function dataSections(): array
    {
        return [
            // News replaced the Notices dashboard (owner, 2026-12-07); the key stays `notices` (menu ids, Analytics).
            ['notices',       'News',          route('news'),              'City newsrooms, hearings, board meetings and City Record notices', Request::is('news') || Request::is('news/*') || Request::is('notices*')],
            // Its overview (owner, 2026-10-29), in the classic header as in the left menu.
            ['organizations', 'Organizations', route('orgs'),                    'Agencies, boards and offices',             Request::is('organizations*') || Request::is('organization*') || Request::is('o/*')],
            ['people',        'People',        route('people'),            'City employees and officials',             Request::is('people*')],
            ['jobs',          'Jobs',          '/jobs-dashboard',          'Open jobs and civil service titles',       Request::is('titles*') || Request::is('title*') || Request::is('t/*') || Request::is('jobs*')],
            // "Capital Projects" in every menu (owner, 2026-10-23): "Projects" is the project
            // sites' area (/sites), and the classic header said "Projects" for this one.
            ['projects',      'Capital Projects', route('projects'),          'Capital projects',                         Request::is('capital*') || Request::is('projects*') || Request::is('project*') || Request::is('p/*')],
            ['schools',       'Schools',       route('schools'),           'Public schools',                           Request::is('schools*') || Request::is('s/*')],
            ['districts',     'Districts',     route('districts'),         'Council, community and school districts',  Request::is('districts*') || Request::is('d/*')],
            // City finances, out of Procurement (owner, 2026-10-27; docs/FINANCES-SECTION-PLAN.md),
            // before it: the broad money first, then the contracts.
            ['finances',      'Finances',      route('finances.index'),    'Budget, revenue and payroll',              Request::is('finances*')],
            // Not the Digital Services analysis: it is its project site's now (owner, 2026-10-11).
            ['procurement',   'Procurement',   route('procurement.index'), 'Contracts, vendors and payments',          Request::is('procurement*')],
        ];
    }

    /**
     * Whether a page's breadcrumbs show, ONE rule for the classic header and the shell
     * (they differed: the shell showed every trail, e.g. "Organizations / Directory").
     * They show when present AND the page's section has no page menu of its own (the
     * classic submenu, the shell's rail: either already says where you are), or when the
     * page was opened from a project site (?from=, ProjectReturn), where they lead back.
     */
    public static function showCrumbs(?array $crumbs): bool
    {
        return is_array($crumbs) && count($crumbs) > 0
            && (ProjectReturn::project() || (!Request::is('notices*') && !Request::is('news') && !Request::is('news/*') && !Request::is('organizations*')
                && !Request::is('capital*') && !Request::is('projects*')
                && !Request::is('jobs*') && !Request::is('titles*') && !Request::is('t/*')
                && !Request::is('finances*')));
    }

    /**
     * The trail above a Data page's title (<x-db.page-head>; owner, 2026-10-30): Data, then the
     * page's section unless the page IS that section's home. [[href, label], ...]; [] off Data.
     */
    public static function dataTrail(): array
    {
        $at = self::dataPlace();
        if ($at === null)
            return [];
        if ($at['home'])
            return [[route('root'), self::DATA_LABEL]];
        return [[route('root'), self::DATA_LABEL], [$at['href'], $at['label']], ...($at['sub'] ? [$at['sub']] : [])];
    }

    /**
     * A Data page's tab title, from its page head's title and its section (owner, 2026-10-30):
     * "Budget Lines · Capital Projects"; a section's home names the section and the menu's
     * description of it ("Schools: Public schools"). The PAGE PART only: sub/head adds the site's
     * name (App\Custom\TabTitle::page). Null off Data.
     */
    public static function dataTabTitle(string $title): ?string
    {
        $at = self::dataPlace();
        if ($at === null)
            return null;
        if ($at['home'])
            return strcasecmp($at['desc'], $at['label']) === 0
                ? $at['label'] : "{$at['label']}: {$at['desc']}";
        $title = trim($title);
        // A page that already names its section ("NYC government jobs" in Jobs) says it once; so
        // for the page it sits under ("All Notices" under News › Notices: "All Notices · News").
        $sub = $at['sub'] !== null && stripos($title, $at['sub'][1]) === false ? $at['sub'][1] : null;
        return stripos($title, $at['label']) !== false
            ? $title : TabTitle::parts($title, $sub, $at['label']);
    }

    /** The Data section this request is in: label, description, its home's href and whether this IS it. */
    private static function dataPlace(): ?array
    {
        foreach (self::dataSections() as [$key, $label, $href, $desc, $active]) {
            if (!$active)
                continue;
            $items = self::sections()[$key]['items'] ?? [];
            $home = self::sectionHome($key, $items);
            $open = $home !== null ? $items[$home][1] : $href;
            $isHome = rtrim(parse_url($open, PHP_URL_PATH) ?: '/', '/') === '/' . trim(request()->path(), '/');
            // A page with pages of its own (News › Notices) is one more level: [href, label] or null.
            $sub = null;
            foreach ($items as $i => $page)
                if ($i !== $home && !empty($page[3]) && $page[2] && self::inDataMenu($page)
                        && rtrim((string) parse_url($page[1], PHP_URL_PATH), '/') !== '/' . trim(request()->path(), '/'))
                    $sub = [$page[1], $page[0]];
            return ['label' => $label, 'desc' => $desc, 'href' => $open, 'home' => $isHome, 'sub' => $sub];
        }
        return null;
    }

    /**
     * The classic header's top nav (9 items): [label, href, active]: the Data sections, then About.
     * @return list<array{0: string, 1: string, 2: bool}>
     */
    public static function headerNav(): array
    {
        $nav = array_map(fn ($d) => [$d[1], $d[2], $d[4]], self::dataSections());
        $nav[] = ['About', route('about'), Request::is('about*') || Request::is('mcp*') || Request::is('styleguide*') || Request::is('blog*') || Request::is('articles*')];
        return $nav;
    }

    /**
     * Each section's pages, one config (it replaced the classic header's 11 hand-written
     * submenus): 'show' (when the page is in the section), 'title', and 'items' [label,
     * href, active (, children)]. The left menu lists a section's pages under it, the open
     * section's shown; the classic header shows the open section's as its submenu. ⚠ $siteFrame is the `site-artifact` middleware's, shared with views.
     */
    public static function sections(?array $siteFrame = null): array
    {
        return [
            'notices' => [
                'show'  => Request::is('news') || Request::is('news/*') || Request::is('notices*'),
                'title' => 'News',
                'items' => [
                    // The News section (owner, 2026-12-07): the front page, its views, and the City Record's lists
                    // under Notices (their types a third bar while a list is open, as before as submenu items).
                    ['Front page',           route('news'),                                               Request::is('news')],
                    ['All news',             route('news.all'),                                           Request::is('news/all')],
                    ['Calendar',             route('news.calendar'),                                      Request::is('news/calendar')],
                    // Notices is a page of News (owner, 2026-12-08): in the top menu's News dropdown too,
                    // not only the classic submenu. Its URL stays /notices/{section} (feeds, org tabs link it).
                    ['Notices',              route('noticesSection', ['section' => 'all']),               Request::is('notices*'), [
                        ['All Notices',          route('noticesSection', ['section' => 'all']),               Request::is('notices/all')],
                        ['Events',               route('noticesSection', ['section' => 'events']),            Request::is('notices/events*')],
                        ['Public Hearings',      route('noticesSection', ['section' => 'public-hearings']),   Request::is('notices/public-hearings*')],
                        ['Meetings',             route('noticesSection', ['section' => 'meetings']),          Request::is('notices/meetings*')],
                        ['Contract Awards',      route('noticesSection', ['section' => 'contract-awards']),   Request::is('notices/contract-awards*')],
                        ['Special Materials',    route('noticesSection', ['section' => 'special-materials']), Request::is('notices/special-materials*')],
                        ['Agency Rules',         route('noticesSection', ['section' => 'agency-rules']),      Request::is('notices/agency-rules*')],
                        ['Property Disposition', route('noticesSection', ['section' => 'property-disposition']), Request::is('notices/property-disposition*')],
                        ['Court Notices',        route('noticesSection', ['section' => 'court-notices']),     Request::is('notices/court-notices*')],
                        ['Procurement',          route('noticesSection', ['section' => 'procurement']),       Request::is('notices/procurement*')],
                        ['Change in Personnel',  route('noticesSection', ['section' => 'change-of-personnel']), Request::is('notices/change-of-personnel*')],
                    ]],
                    ['City Council',         route('news.council'),                                       Request::is('news/council')],
                    ['Community boards',     route('news.boards'),                                        Request::is('news/boards')],
                    ['My feed',              route('news.myfeed'),                                        Request::is('news/my-feed')],
                ],
            ],
            'organizations' => [
                'show'  => Request::is('organizations*') && !Request::is('organizations/*/'),
                'title' => 'Organizations',
                'items' => [
                    // /organizations is the section's overview (2026-10-29): the header's Organizations opens it.
                    ['City Agencies',     route('orgsAgencies'),         Request::is('organizations/agencies*')],
                    ['City Org Chart',    route('orgsChart'),            Request::is('organizations/chart*')],
                    ['All Organizations', route('orgsAll'),              Request::is('organizations/all*')],
                    // NYCHA is an organization (its pages are its org profile), not a Procurement
                    // page; City Vendors left this menu, it is Procurement's Vendors (owner, 2026-10-27).
                    ['NYCHA',             route('orgProfile', ['id' => \App\Http\Controllers\NychaController::ORG_ID, 'orgslug' => \App\Http\Controllers\NychaController::ORG_SLUG]),
                                          Request::is('o/' . \App\Http\Controllers\NychaController::ORG_ID . '-*')],
                ],
            ],
            'jobs' => [
                'show'  => Request::is('titles*') || Request::is('title*') || Request::is('t/*') || Request::is('jobs-exams*') || Request::is('titles-overview*') || Request::is('jobs') || Request::is('jobs-dashboard'),
                'title' => 'Jobs',
                'items' => [
                    ['Dashboard', '/jobs-dashboard',  Request::is('jobs-dashboard') || Request::is('titles-overview')],
                    ['Jobs',      '/jobs',            Request::is('jobs')],
                    ['Titles',    route('titles'),    Request::is('titles') && !Request::is('titles/*')],
                    ['Exams',     route('jobsExams'), Request::is('jobs-exams*')],
                ],
            ],
            'projects' => [
                'show'  => Request::is('capital*') || Request::is('projects*'),
                'title' => 'Capital Projects',
                'items' => [
                    // ⚠ "Introduction", first: it was "Capital", last, and a reviewer could not
                    // find the storyscroller behind it (2026-10-22). Its active test read the
                    // retired /projects/capital path, so it never lit on /projects/about.
                    ['Introduction', route('capital'),        Request::is('projects/about*')],
                    ['Projects',     route('projects'),       Request::is('projects') && !Request::is('projects/*')],
                    ['Types',        route('prjTypes'),       Request::is('projects/types*')],
                    ['Categories',   route('prjCategories'),  Request::is('projects/categories*')],
                    ['Budget Lines', route('budgetLines'),    Request::is('projects/budget-lines*')],
                    ['Commitments',  route('prjCommitments'), Request::is('projects/commitments*')],
                ],
            ],
            'districts' => [
                'show'  => Request::is('districts*') || Request::is('d/*'),
                'title' => 'Districts',
                'items' => [
                    // The district-type switcher lives in the submenu (design-handoff2 &sect;08).
                    // /districts defaults to community districts (cd) in the controller.
                    // Boroughs lead (owner, 2026-11-13): types whose `menu` is 0 come before the four originals.
                    ...self::districtTypeItems(true),
                    ['Community Districts', route('districtsPresetType', ['type' => 'cd']),  Request::is('districts') || Request::is('districts/cd') || Request::is('d/cd-*')],
                    ['City Council',        route('districtsPresetType', ['type' => 'cc']),  Request::is('districts/cc') || Request::is('d/cc-*')],
                    ['Neighborhoods (NTA)', route('districtsPresetType', ['type' => 'nta']), Request::is('districts/nta') || Request::is('d/nta-*')],
                    ['School Districts',    route('districtsPresetType', ['type' => 'sd']),  Request::is('districts/sd') || Request::is('d/sd-*')],
                    // The other boundary sets with pages and data (owner, 2026-11-12), in their definition's
                    // `menu` order (district_types.json): Police Precincts, Fire Battalions, …
                    ...self::districtTypeItems(false),
                ],
            ],
            'finances' => [
                'show'  => Request::is('finances*'),
                'title' => 'Finances',
                'items' => [
                    ['Overview', route('finances.index'),   Request::is('finances') && !Request::is('finances/*')],
                    ['Budget',   route('finances.budget'),  Request::is('finances/budget*')],
                    ['Revenue',  route('finances.revenue'), Request::is('finances/revenue*')],
                    ['Payroll',  route('finances.payroll'), Request::is('finances/payroll*')],
                ],
            ],
            'procurement' => [
                // The Digital Services pages are their project site's artifacts since 2026-10-11:
                // inside the site frame ($siteFrame, the site-artifact middleware) the frame's own
                // artifact nav replaces this bar; unframed (nothing published, the api down) they
                // keep it, so they are never left without a section nav.
                'show'  => Request::is('procurement*') || (empty($siteFrame) && request()->routeIs('research.digital-reform*')),
                'title' => 'Procurement',
                'items' => [
                    ['Dashboard',     route('procurement.index'),         Request::is('procurement') && !Request::is('procurement/*')],
                    ['Solicitations', route('procurement.solicitations'), Request::is('procurement/solicitations*')],
                    ['Contracts',     route('procurement.contracts'),     Request::is('procurement/contract*')],
                    ['Vendors',       route('procurement.vendors'),       Request::is('procurement/vendor*')],
                    ['Transactions',  route('procurement.transactions'),  Request::is('procurement/transaction*')],
                    ['Agencies',      route('procurement.agencies'),      Request::is('procurement/agencies*') || Request::is('procurement/agency*')],
                    // Orange = Analysis product (analyst/AI-enriched, not raw official data).
                    ['Digital Services Analysis', route('research.digital-reform'), Request::is('sites/digital-services*'), [
                        // Five-page reorg 2026-08-21 (docs/DIGITAL-REFORM-REORG-PLAN.md),
                        // plus Data (2026-09-14, DIGITAL-SERVICES-SECTION-PLAN.md §5c) —
                        // sited after Products because it reads the same curated layers.
                        // ⚠ CALL CENTERS IS DELIBERATELY NOT LISTED (owner, 2026-09-16)
                        // — "take it out of the submenu for now and let's return to
                        // it later". The ROUTE AND PAGE STAY LIVE so the work is not
                        // lost; it is unlinked, not deleted.
                        // ⚠ "Master Agreements" -> "Agreements" the same day, and the
                        // URL moved with the label (/master-agreements 302s). A label
                        // and a path that disagree is how a section ends up with two
                        // names for one page.
                        // Vendors last by owner decision. Old /expiring and /licenses*
                        // URLs 302 in routes/web.php, so the Request::is patterns here
                        // only ever see the new paths.
                        // The site's own order and names (projects/digital-services/site.config.yml):
                        // Home, then Story, as the frame's tabs read when the site is published.
                        ['Home',              route('research.digital-reform'),                   Request::is('sites/digital-services')],
                        ['Story',             route('research.digital-reform.story'),             Request::is('sites/digital-services/story')],
                        ['Contracts',         route('research.digital-reform.contracts'),         Request::is('sites/digital-services/contracts', 'sites/digital-services/contracts/*')],
                        ['Products',          route('research.digital-reform.products'),          Request::is('sites/digital-services/products*')],
                        ['Data',              route('research.digital-reform.data'),              Request::is('sites/digital-services/data')],
                        ['Master agreements', route('research.digital-reform.agreements'),        Request::is('sites/digital-services/master-agreements')],
                        // Opportunities (docs/OPPORTUNITIES-PLAN.md step 3): the public list of
                        // upcoming solicitations and renewals, and its entry pages.
                        ['Opportunities',     route('research.digital-reform.opportunities'),     Request::is('sites/digital-services/opportunities*')],
                        // Agencies sits BEFORE Vendors: Vendors last is the owner decision above.
                        ['Agencies',          route('research.digital-reform.agencies'),          Request::is('sites/digital-services/agencies')],
                        ['Vendors',           route('research.digital-reform.vendors'),           Request::is('sites/digital-services/vendors')],
                    ]],
                ],
            ],
            'about' => [
                'show'  => Request::is('about*') || Request::is('mcp*') || Request::is('blog*') || Request::is('articles*'),
                'title' => 'About',
                'items' => [
                    ['The Project',     route('about'),       Request::is('about') && !Request::is('about/*')],
                    // Help is the Ops site's (docs/HELP-PLAN.md D1, owner 2026-11-24).
                    ['Help',            route('help'),        false],
                    ['Sources and methods', route('about.methods'), Request::is('about/methods')],
                    ['Database Tables', route('about.tables'), Request::is('about/tables')],
                    ['Ingestion Log',   route('about.log'),   Request::is('about/log')],
                    ['MCP',             route('mcp'),         Request::is('mcp*')],
                    // The Styleguide is the Ops site's since 2026-11-09 (owner).
                    ['Blog',            route('blog'),        Request::is('blog*') || Request::is('articles*')],
                ],
            ],
        ];
    }


    /**
     * The Districts submenu's other types: [label, href, active], by DistrictName::defs()'s `menu`.
     * `menu` 0 leads the submenu, before the four original types (Boroughs; owner, 2026-11-13);
     * 1 and up follow them; null is not listed.
     */
    private static function districtTypeItems(bool $lead): array
    {
        $types = array_filter(DistrictName::defs(), fn ($d) => isset($d['menu']) && ($d['menu'] === 0) === $lead);
        uasort($types, fn ($a, $b) => $a['menu'] <=> $b['menu']);
        $out = [];
        foreach ($types as $code => $d)
            $out[] = [$d['plural'], route('districtsPresetType', ['type' => $code]), Request::is("districts/{$code}") || Request::is("d/{$code}-*")];
        return $out;
    }

    // ── the one left menu ────────────────────────────────────────────────────

    /** The menu's name for the Data area (owner, 2026-11-13; it was "Data"). One owner: the menu, the trail. */
    public const DATA_LABEL = 'City Government';

    /** Each Data section's icon (collapsed, the menu shows the top level's icons only). */
    private const ICONS = ['notices' => 'newspaper', 'organizations' => 'building', 'people' => 'people',
        'jobs' => 'briefcase', 'projects' => 'cone-striped', 'schools' => 'mortarboard',
        'districts' => 'map', 'finances' => 'bank', 'procurement' => 'receipt'];

    /** Databook's Google Analytics web stream (GA4 property 285203392). ⚠ The stream's display
     *  name is still "databook.wegov.nyc"; it is the one whose tag Google serves. The databook.nyc
     *  stream's ID (G-NRF1THLSQJ) answers 404 at googletagmanager.com, so from #1051 (10-27) to
     *  2026-11-18 the site sent GA nothing. Check `curl -sI …/gtag/js?id=<id>` is 200 before changing it. */
    public const GA_MEASUREMENT_ID = 'G-W87EE6PCQC';

    /** The page's section for Analytics' content_group: the Data section (by its menu
     *  label), Home, Search, or the area (Projects, About, Workspace). One name per section,
     *  so a report by content group is a report by section without regexes over paths. */
    public static function contentGroup(): string
    {
        if (Request::is('/'))
            return 'Home';
        if (Request::is('search*'))
            return 'Search';
        $area = self::area();
        if ($area !== 'data')
            return ucfirst($area);
        foreach (self::dataSections() as $d)
            if ($d[4])
                return $d[1];
        return 'Other';
    }

    /** Which part of the menu the current page belongs to. Project sites (/sites/…, the
     *  Digital Services pages among them) are Projects; About's pages and the Glossary are
     *  About; /map is the Map; a signed-in person's own pages are the Workspace (Analytics'
     *  name for them); everything else is Data. */
    public static function area(): string
    {
        if (Request::is('sites/*') || Request::is('sites') || request()->routeIs('research.digital-reform*'))
            return 'projects';
        if (Request::is('about*') || Request::is('mcp*') || Request::is('styleguide*') || Request::is('blog*')
            || Request::is('articles*') || Request::is('glossary*'))
            return 'about';
        if (Request::is('maps', 'maps/*'))   // the overview and every other map (/map until 2026-11-18)
            return 'map';
        if (Request::is('my*') || Request::is('review*') || Request::is('admin*') || Request::is('ask*') || Request::is('chat*'))
            return 'workspace';
        return 'data';
    }

    /**
     * Where the Projects item and a project site's "← Projects" crumb lead, one owner. /sites for everyone (owner, 2026-10-23). $me stays in
     * the signature for the callers.
     */
    public static function projectsHome(?array $me): string
    {
        return route('sites');
    }

    /** About's pages, then the Glossary: [label, href, active]. */
    public static function aboutLinks(): array
    {
        $about = self::sections()['about']['items'];
        $about[] = ['Glossary', route('glossary'), Request::is('glossary*')];
        return array_map(fn ($i) => ['label' => $i[0], 'href' => $i[1], 'active' => (bool) $i[2]], $about);
    }

    /**
     * THE left menu (docs/ONE-MENU-PLAN.md §2; owner, 2026-10-28), one builder for the
     * signed-in shell (<x-db.site-shell>) and the Workspace (<x-db.workspace>). Since
     * 2026-11-04 (owner, from the mockup) it is THE SAME FOR EVERY VIEWER, signed in or out,
     * whatever their grants: Data › its nine sections, the open one's pages · Projects › each
     * public project site · About › its pages and the Glossary. It takes no person, so it
     * cannot vary by one (OneMenuTest::test_the_left_menu_is_the_same_for_every_viewer).
     * What depends on who you are lives top right (bar()): Chat, Moderation and Admin in the
     * app bar; your dashboard, your projects (a member's Your work and Manage site) and
     * Data health is a members-only page of the Databook Ops site.
     * A parent opens (shows its children) only while the page is inside it; the homepage
     * opens Data (N11). ONE rule for every parent (owner, 2026-10-29): it opens its own home
     * and lights itself there, and no child repeats that home (Projects had "All projects",
     * About "The Project"; the classic header's submenus keep theirs) — OneMenuTest.
     *
     * @param  string|null  $active  a Workspace page's `section` (<x-db.workspace>); null
     *                               reads the current request (a public page)
     * @param  bool  $quiet  an error page's menu (the layout's $exception): it asks the api
     *                       nothing, so a refused request never reaches it
     * @return array{items: list<array>, trail: list<string>}  items in the shape
     *         components/db/workspace-link draws (key, label, href, icon, count, unit, children)
     */
    public static function menu(?array $siteFrame = null, ?string $active = null, bool $quiet = false): array
    {
        $items = [];
        // City Government, Projects, Maps, About (owner, 2026-11-13): "Data" named the format,
        // the other three what they hold. The key stays 'data' (routes, Analytics, the trail).
        // bi-bank, not bi-database: the icon names what the area holds, as the label does.
        $items[] = self::link('data', self::DATA_LABEL, route('root'), 'bank', self::dataChildren($siteFrame));
        $items[] = self::link('projects', 'Projects', self::projectsHome(null), 'kanban', self::projectChildren($quiet,
            // Unframed (nothing published, the api down) the Digital Services pages have no
            // frame tabs: their own pages list under the project, so they are never without a nav.
            empty($siteFrame) && request()->routeIs('research.digital-reform*') ? self::dsPages() : []));
        // The city map (owner, 2026-11-12; handoffs/MAP-NAV-OPTIONS-2026-11.md): signed in only for
        // now, which this menu already is (only the signed-in shell and the Workspace draw it; the
        // classic header, headerNav(), does not list it), and /map itself is `workspace:person`.
        // Districts stays a City Government section, unchanged (owner). "Maps" (owner, 2026-11-13).
        // Maps opens the overview (/map); each other map is its child (owner, 2026-11-18).
        // What's here is the default map: Maps opens it and it leads the row (owner, 2026-11-19).
        $items[] = self::link('map', 'Maps', route('map'), 'geo-alt', [
            self::link('map.here', "What's here", route('map')),
            self::link('map.capital', 'Capital Planning', route('map.capital')),
            self::link('map.facilities', 'City Facilities', route('map.facilities')),
            self::link('map.council', 'City Council', route('map.council')),
            self::link('map.housing', 'Housing & Development', route('map.housing')),
            self::link('map.lots', 'Buildings & Lots', route('map.lots')),
            self::link('map.schools', 'Schools', route('map.schools')),
            self::link('map.safety', 'Public Safety', route('map.safety')),
            self::link('map.flood', 'Flood & Resilience', route('map.flood')),
        ]);
        $items[] = self::link('about', 'About', route('about'), 'info-circle', self::aboutChildren());

        $key = $active !== null ? self::workspaceKey($active, $items) : self::currentKey($items, $siteFrame);
        return ['items' => $items, 'trail' => $key ? self::trail($items, $key) : []];
    }

    /**
     * The app bar's per-person tools and the account menu's counts (owner, 2026-11-04): what
     * the left menu no longer holds because it depends on who you are. ONE call to
     * WorkspaceNav::build (its counts are WorkspaceNav::counts': one payload, cached per
     * person), so a page asks the api nothing new. Signed out on a public page it asks
     * nothing at all.
     *   - chat: the Chat link (signed in, the chat enabled), as the left menu had it;
     *   - admin: ['href', 'label', 'icon', 'count', 'children'] with the same rules as
     *     WorkspaceNav (the pages' gates); Admin carries no count (its Moderation page does);
     *
     * @param  bool  $workspace  a Workspace page: with identity off (basic auth decides) every
     *                           visitor there gets Admin, as before
     */
    public static function bar(?array $me, bool $workspace = false, bool $quiet = false): array
    {
        $me = config('identity.enabled') ? $me : null;
        $out = ['dashboard' => null, 'chat' => null, 'admin' => null, 'unseen' => null];
        if (!$me && !$workspace)
            return $out;
        $ws = WorkspaceNav::build($me, $quiet);
        $wsItems = array_column($ws['items'], null, 'key');
        if ($me && config('ask.enabled'))
            $out['chat'] = self::link('chat', 'Chat', route('ask'), 'chat-dots');
        // Moderation is no tool of its own since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §2):
        // each project's is a task of it, the sitewide list one of Administration's pages.
        if (isset($wsItems['admin'])) {
            $kids = array_map(fn ($c) => self::link($c['key'], $c['label'], $c['href'], $c['icon'], null, $c['count'], $c['unit']),
                $wsItems['admin']['children']);
            $out['admin'] = self::link('admin', $wsItems['admin']['label'], $wsItems['admin']['href'], $wsItems['admin']['icon'], $kids);
        }
        if ($me) {
            $out['unseen'] = self::unseen($me, $quiet);
            // Its own icon, left of Chat (owner, 2026-11-09), badged with the updates not seen.
            $out['dashboard'] = self::link('dashboard', 'Feed', route('my.dashboard'), 'speedometer2', null,
                is_int($out['unseen']) && $out['unseen'] > 0 ? $out['unseen'] : null);
        }
        return $out;
    }

    public const UNSEEN_TTL = 60;

    /** How many updates on what the person follows they have not seen (FOLLOWING-PLAN §6a), for
     *  "Your dashboard (n)" and the avatar's dot. Cached per person a minute (a failure 15s), like
     *  the menu's other counts; null when it could not be read, which shows nothing, never "0".
     *  Opening /my forgets it (self::forgetUnseen). A quiet page reads the cache only. */
    public static function unseen(array $me, bool $quiet = false): ?int
    {
        // A view's count is the ADMIN's (their token): its own entry (review 2026-11-20 L29).
        $key = 'follows-unseen:' . (int) $me['id'] . WorkspaceNav::viewedBy($me);
        $hit = \Illuminate\Support\Facades\Cache::get($key);
        if (is_array($hit))
            return $hit['n'];
        if ($quiet)
            return null;
        [$status, $body] = DatabookAPI::adminReq('/follows/mine/unseen', 'get', null, 2);
        $n = $status === 200 && is_int($body['unseen'] ?? null) ? $body['unseen'] : null;
        \Illuminate\Support\Facades\Cache::put($key, ['n' => $n], $n === null ? 15 : self::UNSEEN_TTL);
        return $n;
    }

    public static function forgetUnseen(array $me): void
    {
        \Illuminate\Support\Facades\Cache::forget('follows-unseen:' . (int) $me['id'] . WorkspaceNav::viewedBy($me));
    }

    /**
     * A section's own home in the left menu: its overview page, by its label among the
     * section's pages (owner, 2026-10-29). The section's item opens it and lights there, and
     * it is not listed again under it. Capital Projects' is its Introduction, not the Projects
     * list its header link opens. Organizations' overview is its own href (dataSections), not
     * one of its listed pages, so every list stays. Districts has no
     * overview: every list stays and its item opens the first. The classic header's
     * submenus keep their items either way.
     */
    private const SECTION_HOME = ['notices' => 'Front page', 'jobs' => 'Dashboard', 'projects' => 'Introduction',
        'finances' => 'Overview', 'procurement' => 'Dashboard'];

    /** The index of a section's home among its pages (sections()), or null. */
    private static function sectionHome(string $key, array $pages): ?int
    {
        foreach ($pages as $i => $page)
            if ($page[0] === (self::SECTION_HOME[$key] ?? null))
                return $i;
        return null;
    }

    /** Whether a section's page is listed under it in the menu: every page but the Digital Services
     *  analysis, which is its project site's (Projects), not Procurement's. */
    private static function inDataMenu(array $page): bool
    {
        return $page[1] !== route('research.digital-reform');
    }

    /** Data's nine sections, each with its pages; the Digital Services analysis is a project, not here. */
    private static function dataChildren(?array $siteFrame): array
    {
        $sections = self::sections($siteFrame);
        $out = [];
        foreach (self::dataSections() as [$key, $label, $href]) {
            $items = $sections[$key]['items'] ?? [];
            $home = self::sectionHome($key, $items);
            $pages = [];
            // A page with pages of its own is listed by its own link (News › Notices; its types are
            // the page's third bar). The Digital Services analysis is not: it is a project.
            foreach ($items as $i => $page)
                if ($i !== $home && self::inDataMenu($page))
                    $pages[] = self::link("data:$key:$i", $page[0], $page[1]);
            $open = $home !== null ? $items[$home][1] : $href;
            $out[] = self::link("data:$key", $label, $open, self::ICONS[$key], $pages ?: null);
        }
        return $out;
    }

    /**
     * Each live PUBLIC project site (WorkspaceNav::projectSites with no person: the shared,
     * cached public list), the same for every viewer. A private site and a member's own
     * links (Your work, Manage site) are reached from the Dashboard's project cards
     * and the site's own band (owner, 2026-11-04). Databook Ops is a project like any
     * other, at /sites/ops (owner, 2026-10-30; docs/ONE-MENU-PLAN.md §4); About is
     * Databook's own pages.
     */
    private static function projectChildren(bool $quiet, array $dsPages = []): array
    {
        $listed = [];
        foreach (WorkspaceNav::projectSites(null, $quiet) as $slug => $site)
            $listed[$slug] = $site['name'];
        // An unframed Digital Services page is its project's, listed or not (the list unread).
        if ($dsPages)
            $listed += [WorkspaceNav::DS_PROJECT => 'Digital Services'];

        $out = [];
        foreach ($listed as $slug => $name)
            // Digital Services looks like every other project (owner, 2026-10-30): no orange, no own icon.
            $out[] = self::link("site:$slug", $name, route('project-site', ['project' => $slug]), 'journal-text',
                $slug === WorkspaceNav::DS_PROJECT && $dsPages ? $dsPages : null);
        return $out;
    }

    /** The Digital Services analysis's own pages (Procurement's section config), for when it is unframed. */
    private static function dsPages(): array
    {
        foreach (self::sections()['procurement']['items'] as $item)
            if (!empty($item[3]))
                return array_map(fn ($p) => self::link('ds:' . $p[1], $p[0], $p[1]), $item[3]);
        return [];
    }

    /** About's pages and the Glossary (Data health is a members-only page of the Ops site since 2026-11-04). */
    private static function aboutChildren(): array
    {
        $out = [];
        foreach (self::aboutLinks() as $i => $l)
            if ($l['href'] !== route('about'))     // About's home is the About item itself
                $out[] = self::link($l['label'] === 'Glossary' ? 'glossary' : "about:$i", $l['label'], $l['href']);
        return $out;
    }

    /** The current public page's key: the deepest item whose page this is. */
    private static function currentKey(array $items, ?array $siteFrame): ?string
    {
        if (Request::is('/'))
            return 'data';                     // the homepage opens Data (N11)
        $area = self::area();
        if ($area === 'projects') {
            $slug = is_string($siteFrame['slug'] ?? null) ? $siteFrame['slug']
                : (request()->routeIs('research.digital-reform*') ? WorkspaceNav::DS_PROJECT
                : (is_string(request()->route('project')) ? request()->route('project') : null));
            if ($slug === null)
                return 'projects';
            foreach (self::sections()['procurement']['items'] as $item)
                foreach (empty($siteFrame) ? ($item[3] ?? []) : [] as $p)
                    if ($p[2] && self::has($items, 'ds:' . $p[1]))
                        return 'ds:' . $p[1];
            return self::has($items, "site:$slug") ? "site:$slug" : 'projects';
        }
        if ($area === 'about') {
            if (Request::is('glossary*'))
                return 'glossary';
            foreach (self::aboutLinks() as $i => $l)
                if ($l['active'] && self::has($items, "about:$i"))
                    return "about:$i";
            return 'about';
        }
        if ($area === 'workspace')
            return null;
        if ($area === 'map')    // a map of its own lights its item; the overview, Maps
            return collect(['map.capital', 'map.facilities', 'map.council', 'map.housing', 'map.lots', 'map.schools', 'map.safety', 'map.flood'])->first(fn ($m) => request()->routeIs($m) && self::has($items, $m))
                ?? (request()->routeIs('map') && self::has($items, 'map.here') ? 'map.here' : 'map');
        // The item whose link this page is lights: a section on its own landing page (its
        // home, or /districts), a page under it otherwise.
        $sections = self::sections();
        $here = url()->current();
        $dataSections = array_column(array_column($items, null, 'key')['data']['children'] ?? [], null, 'key');
        foreach (self::dataSections() as [$key, , , , $on]) {
            $section = $dataSections["data:$key"] ?? null;
            if ($on && $section && $section['href'] === $here
                    && !in_array($here, array_column($section['children'] ?? [], 'href'), true))
                return "data:$key";
            foreach (($sections[$key]['items'] ?? []) as $i => $page)
                if ($page[2] && self::inDataMenu($page))
                    return self::has($items, "data:$key:$i") ? "data:$key:$i" : "data:$key";
            if ($on)
                return "data:$key";
        }
        return 'data';
    }

    /**
     * A Workspace page's `section` as a left-menu key. The Glossary is About's. A project's
     * pages (its Your work `project:{slug}`, its Manage site `{slug}`, a TASK in it) light the
     * project's public site when it is listed, else Projects. Everything else (the dashboard, Chat,
     * Moderation, Admin, the account menu's pages) is top right and marks
     * nothing here: the app bar or the account menu marks it.
     */
    private static function workspaceKey(string $section, array $items): ?string
    {
        if ($section === 'glossary')
            return 'glossary';
        $project = str_starts_with($section, 'project:') ? substr($section, 8)
            : (WorkspaceProjects::isProject($section) ? $section : null);
        if ($project === null)
            foreach (WorkspaceProjects::definitions() as $slug => $def)
                foreach ($def[3] ?? [] as $t)
                    if (($t['key'] ?? null) === $section)
                        $project ??= $slug;
        if ($project === null)
            return null;
        return self::has($items, "site:$project") ? "site:$project" : 'projects';
    }

    /**
     * A Workspace page's `section` as the left menu reads it: a TASK this person works (an
     * unassigned data queue, All queues) becomes `project:{slug}` of the project it is listed
     * under for them (WorkspaceNav, the same grouping /my/projects shows), so the page lights
     * its project; anything else is unchanged. Only the page's place depends on the person,
     * never which items the menu lists. A moderation queue is in no project: it lights nothing.
     */
    public static function workspaceSection(?array $me, string $section): string
    {
        if ($section === '' || str_starts_with($section, 'project:') || WorkspaceProjects::isProject($section))
            return $section;
        foreach ((WorkspaceNav::hub(WorkspaceNav::build(config('identity.enabled') ? $me : null), 'projects')['children'] ?? []) as $p)
            foreach ($p['tasks'] ?? [] as $t)
                if ($t['key'] === $section)
                    return 'project:' . $p['slug'];
        return $section;
    }

    /** The keys from the top of the menu down to `$key`, or []: the menu opens exactly these. */
    public static function trail(array $items, string $key): array
    {
        foreach ($items as $item) {
            if ($item['key'] === $key)
                return [$key];
            $below = self::trail($item['children'] ?? [], $key);
            if ($below)
                return [$item['key'], ...$below];
        }
        return [];
    }

    private static function has(array $items, string $key): bool
    {
        return self::trail($items, $key) !== [];
    }

    /** One menu item, in the shape components/db/workspace-link draws. */
    private static function link(string $key, string $label, string $href, ?string $icon = null, ?array $children = null,
                                 ?int $count = null, ?string $unit = null): array
    {
        return ['key' => $key, 'label' => $label, 'href' => $href, 'icon' => $icon ?? 'dot',
                'count' => $count, 'unit' => $unit, 'children' => $children];
    }
}
