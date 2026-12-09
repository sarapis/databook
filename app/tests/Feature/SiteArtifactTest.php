<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A project site's ARTIFACTS (docs/PROJECT-SITES-PLAN.md decisions 20-25): the
 * Digital Services pages, moved to /sites/digital-services, render inside the
 * site's frame when its live version lists them (App\Http\Middleware\SiteArtifact,
 * project-site/_frame), and exactly as before when it does not. The live payload is
 * the real one (tests/stubs/project-site-live.json) with `artifacts` and `home` set
 * as projects/digital-services/site.config.yml sets them; every other api call the
 * pages make answers {} (the empty stack CI's smoke sees).
 */
class SiteArtifactTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $env = ['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function live(?array $artifacts = null): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        $live['manifest']['project']['home'] = 'research.digital-reform';
        $live['manifest']['project']['tools'] = 'closed';
        $live['manifest']['project']['artifacts'] = $artifacts ?? [
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
            ['slug' => 'products', 'title' => 'Products', 'route' => 'research.digital-reform.products'],
            ['slug' => 'vendors', 'title' => 'Vendors', 'route' => 'research.digital-reform.vendors'],
        ];
        return $live + ['comments' => ['questions' => [], 'documents' => []]];
    }

    public function test_an_artifact_renders_inside_its_site_with_itself_active(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/contracts')->assertOk()->getContent();
        $this->assertStringContainsString('class="ps-artifacts"', $html);
        $this->assertMatchesRegularExpression('#href="http://localhost/sites/digital-services/contracts" class="ps-artifact-link is-active"#', $html);
        $this->assertStringContainsString('id="psTools"', $html);
        $this->assertStringContainsString('href="http://localhost/sites/digital-services/questions" class="ps-tools-link', $html);
        // the frame's nav replaces the section's own bar: no second artifact nav
        $this->assertStringNotContainsString('db-submenu-title">Procurement', $html);
    }

    public function test_a_page_below_an_artifact_is_in_that_artifact(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/products/axon')->getContent();
        $this->assertMatchesRegularExpression('#/sites/digital-services/products" class="ps-artifact-link is-active"#', $html);
    }

    public function test_home_is_the_overview_followed_by_the_sites_own_cards(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#href="http://localhost/sites/digital-services" class="ps-artifact-link is-active"[^>]*>Home#', $html);
        $this->assertStringContainsString('class="ps-home-cards', $html);
        $this->assertStringContainsString('About this project', $html);
        $this->assertLessThan(strpos($html, 'class="ps-home-cards'), strpos($html, 'class="ps-main"'),
            'the site cards follow the Overview');
    }

    public function test_a_home_that_is_an_artifact_carries_the_updates_band_after_its_cards(): void
    {
        // docs/PROJECT-UPDATES-PLAN.md §6: the latest post and "Keep me updated" on Home, also
        // where Home is an artifact page (Digital Services' Overview); nowhere else.
        $live = $this->live();
        $live['manifest']['project']['updates'] = ['subscribe' => 'on', 'posts' => 'on'];
        $live['manifest']['docs'][] = ['slug' => 'updates/2026-11-01-first', 'title' => 'Our first update', 'type' => 'update', 'date' => '2026-11-01'];
        $live['manifest']['docs'][] = ['slug' => 'updates/2026-11-02-second', 'title' => 'Our second update', 'type' => 'update', 'date' => '2026-11-02'];
        $this->api(['/project-sites/digital-services' => $live]);
        $html = $this->get('/sites/digital-services')->assertOk()->getContent();
        $this->assertStringContainsString('Our second update', $html, 'the newest post');
        $this->assertStringNotContainsString('Our first update', $html);
        $this->assertStringContainsString('id="keep-updated"', $html);
        $this->assertLessThan(strpos($html, 'class="ps-home-updates'), strpos($html, 'class="ps-home-cards'), 'after the cards');
        $this->assertStringNotContainsString('class="ps-home-updates', $this->get('/sites/digital-services/contracts')->getContent());

        unset($live['manifest']['project']['updates']);
        Cache::flush();
        $this->api(['/project-sites/digital-services' => $live]);
        $this->assertStringNotContainsString('class="ps-home-updates', $this->get('/sites/digital-services')->getContent(),
            'switched off, no band');
    }

    public function test_activity_lists_posts_only_where_the_project_posts_them(): void
    {
        $live = $this->live();
        $live['manifest']['docs'][] = ['slug' => 'updates/2026-11-02-hello', 'title' => 'Hello, readers', 'type' => 'update', 'date' => '2026-11-02'];
        $this->api(['/project-sites/digital-services' => $live]);
        $off = $this->get('/sites/digital-services/activity')->assertOk()->getContent();
        $this->assertStringNotContainsString('Hello, readers', $off);
        $this->assertDoesNotMatchRegularExpression('#ps-filter-link[^"]*"[^>]*>Posts <#', $off);
        $this->get('/sites/digital-services/activity?type=posts')->assertStatus(301);

        $live['manifest']['project']['updates'] = ['posts' => 'on'];
        Cache::flush();
        $this->api(['/project-sites/digital-services' => $live]);
        $on = $this->get('/sites/digital-services/activity?type=posts')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#is-active" aria-current="true">Posts <span class="ps-filter-n">1</span>#', $on);
        $this->assertMatchesRegularExpression('#ps-event-posts.*?href="http://localhost/sites/digital-services/updates/2026-11-02-hello"[^>]*>Hello, readers#s', $on);
    }

    public function test_with_nothing_published_the_pages_render_as_before(): void
    {
        $this->api(['/project-sites/' => ['__status' => 404, '__body' => ['detail' => 'this project has no published version']]]);
        $html = $this->get('/sites/digital-services/contracts')->assertOk()->getContent();
        $this->assertStringNotContainsString('class="ps-artifacts"', $html);
        // ...and keep the section's own nav and its way back, so they are never left without one
        $this->assertStringContainsString('db-submenu-title">Procurement', $html);
        $this->assertStringContainsString('<i class="bi bi-arrow-left"></i> Digital Services</a>', $html);
    }

    public function test_with_the_api_down_the_pages_render_and_the_failure_is_not_remembered(): void
    {
        // apis.fapi_entry points at a closed port (setUp); the restricted list a public view
        // carried is kept, so the page knows it is open to everyone.
        Cache::put('site_restricted:digital-services', [], 3600);
        $this->get('/sites/digital-services/contracts')->assertOk();
        $this->assertNull(Cache::get('site_frame:digital-services'), 'a failed fetch was cached');
    }

    /** Review 2026-11-14 L3: a cold cache and the api down opened every restricted page. */
    public function test_with_the_api_down_and_no_restricted_list_kept_it_fails_closed(): void
    {
        $this->get('/sites/digital-services/contracts')->assertStatus(503)
            ->assertHeader('Retry-After', '5')->assertSee('Just a moment', false);
        $this->assertStringContainsString('no-store', $this->get('/sites/digital-services/contracts')->headers->get('Cache-Control'));
        // ...and the kept list still closes a restricted page, as before
        Cache::put('site_restricted:digital-services', ['research.digital-reform.contracts'], 3600);
        $this->get('/sites/digital-services/contracts')->assertNotFound();
    }

    public function test_an_answer_with_no_live_version_is_not_a_failure(): void
    {
        $this->api(['/project-sites/' => ['__status' => 404, '__body' => ['detail' => 'this project has no published version']]]);
        $this->get('/sites/digital-services/contracts')->assertOk();
    }

    public function test_an_artifact_naming_a_route_the_app_lacks_is_skipped_not_a_500(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live([
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
            ['slug' => 'future', 'title' => 'Future', 'route' => 'no.such.route'],
        ])]);
        $html = $this->get('/sites/digital-services/contracts')->assertOk()->getContent();
        $this->assertStringContainsString('>Contracts</a>', $html);
        $this->assertStringNotContainsString('>Future</a>', $html);
    }

    public function test_the_sites_own_pages_carry_the_artifacts_and_the_sidebar(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/questions')->assertOk()->getContent();
        $this->assertStringContainsString('class="ps-artifacts"', $html);
        $this->assertMatchesRegularExpression('#/sites/digital-services/questions" class="ps-tools-link is-active"#', $html);
        $this->assertStringNotContainsString('ps-artifact-link is-active', $html, 'no artifact is active on a site page');
    }

    public function test_the_old_addresses_move_with_their_path_and_query(): void
    {
        $this->get('/research/digital-reform')->assertStatus(301)->assertRedirect('/sites/digital-services');
        $this->get('/research/digital-reform/products/axon?x=1')->assertStatus(301)
            ->assertRedirect('/sites/digital-services/products/axon?x=1');
    }

    public function test_home_leads_the_top_menu_and_the_name_leads_home(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/vendors')->getContent();
        preg_match_all('#class="ps-artifact-link[^"]*"[^>]*>([^<]+)</a>#', $html, $m);
        $this->assertSame(['Home', 'Contracts', 'Products', 'Vendors'], $m[1]);
        $this->assertStringContainsString('<a href="http://localhost/sites/digital-services" class="ps-title">', $html);
    }

    public function test_the_tools_hold_the_sites_pages_never_home_or_artifacts(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/contracts')->getContent();
        $tools = substr($html, strpos($html, 'id="psTools"'));
        $tools = substr($tools, 0, strpos($tools, '</aside>'));
        preg_match_all('#<span class="ps-tools-label">([^<]+)</span></a>#', $tools, $m);
        $this->assertSame(['About', 'Activity', 'Questions', 'Get involved'], $m[1],
            'one list, in order (owner, 2026-10-13): Decisions are a type of Activity');
        $this->assertStringContainsString('href="http://localhost/sites/digital-services/about"', $tools);
        $this->assertStringNotContainsString('/summary"', $tools);
        $this->assertStringNotContainsString('/start"', $tools);
        $this->assertStringNotContainsString('>Home', $tools);
        $this->assertStringNotContainsString('/artifacts', $tools);
        $this->assertStringContainsString('<span class="ps-tools-label ps-tools-heading">Tools</span>', $tools);
        $this->assertStringContainsString('id="psToolsToggle"', $tools, 'the toggle lives in the rail');
    }

    public function test_a_phone_has_no_tools_column_and_opens_the_tools_from_the_band(): void
    {
        // Owner, 2026-11-01: closed, the 48px icon column still cost a phone's page a column.
        // Rendered at 375/390/430px by scripts/headless/verify_site_mobile.py.
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/contracts')->getContent();
        $head = substr($html, strpos($html, '<header class="ps-head">'));
        $head = substr($head, 0, strpos($head, '</header>'));
        $this->assertStringContainsString('id="psToolsOpen" aria-controls="psTools" aria-expanded="false"', $head, 'the Tools button sits in the band');
        $css = file_get_contents(public_path('css/databook-components.css'));
        $phone = substr($css, strpos($css, '@media (max-width: 991.98px) {', strpos($css, '.ps-tools-open { display: none; }')));
        $phone = substr($phone, 0, strpos($phone, "\n}\n"));
        $this->assertStringContainsString('.ps-body { grid-template-columns: minmax(0, 1fr);', $phone, 'one column: the page takes the full width');
        $this->assertStringContainsString('.ps-tools { display: contents; }', $phone);
        $this->assertMatchesRegularExpression('#\.ps-tools-inner \{ position: fixed;[^}]*visibility: hidden;#', $phone, 'closed, the drawer is out of view and out of the tab order');
    }

    public function test_on_an_artifact_the_tools_start_as_the_project_says(): void
    {
        $live = $this->live();
        $this->api(['/project-sites/digital-services' => $live]);
        $this->assertStringContainsString('data-tools="closed" data-tools-default="closed"',
            $this->get('/sites/digital-services/contracts')->getContent());
        Cache::flush();
        proc_terminate($this->server); proc_close($this->server); $this->server = null;
        $live['manifest']['project']['tools'] = 'open';
        $this->api(['/project-sites/digital-services' => $live]);
        $this->assertStringContainsString('data-tools="open" data-tools-default="open"',
            $this->get('/sites/digital-services/contracts')->getContent());
    }

    public function test_the_breadcrumb_is_projects_then_the_site_then_the_page(): void
    {
        // "← Projects / the site / the page" (owner, 2026-10-23), signed in or out: ← Projects
        // leads to the Projects page, the site's name to its Home, the page is the last step.
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/contracts')->getContent();
        $this->assertMatchesRegularExpression('#<nav class="ps-crumbs" aria-label="Breadcrumb">\s*'
            . '<a href="http://localhost/sites" class="ps-crumb-root" title="All projects"><span aria-hidden="true">&larr;</span> Projects</a>\s*'
            . '<span class="ps-crumb-sep" aria-hidden="true">/</span>\s*'
            . '<a href="http://localhost/sites/digital-services" class="ps-crumb-site">Digital Services</a>\s*'
            . '<span class="ps-crumb-sep" aria-hidden="true">/</span>\s*'
            . '<span class="ps-crumb-here" aria-current="page">Contracts</span>\s*</nav>#', $html);
        $this->assertStringNotContainsString('Project site</span>', $html, 'the trail says it is a project site');
        $this->assertStringNotContainsString('> Workspace</a>', $html);
        // the site's name stays the band's heading, under the trail (and a phone's Tools button)
        $this->assertMatchesRegularExpression('#</nav>\s*<button[^>]*id="psToolsOpen".*?</button>\s*</div>\s*<a href="http://localhost/sites/digital-services" class="ps-title">Digital Services</a>#s', $html);
        $this->assertStringNotContainsString('<i class="bi bi-arrow-left"></i> Digital Services</a>', $html);
    }

    public function test_a_page_below_a_tab_ends_its_breadcrumb_on_that_tab_as_a_link(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/products/axon')->getContent();
        $this->assertMatchesRegularExpression('#class="ps-crumb-site">Digital Services</a>\s*<span class="ps-crumb-sep" aria-hidden="true">/</span>\s*'
            . '<a href="http://localhost/sites/digital-services/products" class="ps-crumb-tab">Products</a>\s*</nav>#', $html);
        $this->assertStringNotContainsString('ps-crumb-here', $html, 'not "you are on Products": you are below it');
    }

    public function test_the_header_is_an_orange_band_with_the_projects_name_large(): void
    {
        // The owner's header of 2026-10-13: a full-width band in the Analysis wash, edged in
        // orange; the name under the eyebrow; the current page a white pill; no underline on
        // the way back. (Rendered and measured: scripts/headless/verify_project_site_frame.py.)
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertMatchesRegularExpression('#\.ps-head \{[^}]*background: var\(--db-brand-wash\);[^}]*border-bottom: 2px solid var\(--db-brand\);#', $css);
        $this->assertMatchesRegularExpression('#\.ps-head \.ps-title \{[^}]*display: block;[^}]*font-size: var\(--db-text-2xl\);#', $css);
        $this->assertMatchesRegularExpression('#\.ps-crumbs \.ps-crumb-root, [^{]*\{[^}]*text-decoration: none;#', $css);
        $this->assertMatchesRegularExpression('#\.ps-artifact-link\.is-active \{[^}]*background: var\(--db-bg\);[^}]*border-color: var\(--db-brand\);#', $css);
    }

    public function test_sites_is_the_projects_page_for_everyone(): void
    {
        // The Projects area's own page (owner, 2026-10-23); it 301'd to /workspace before.
        $docs = [['slug' => 'start', 'type' => 'doc', 'partial' => false, 'status' => null],
                 ['slug' => 'time-to-hire', 'type' => 'doc', 'partial' => false, 'status' => null],
                 ['slug' => 'recommendations', 'type' => 'doc', 'partial' => false, 'status' => null],
                 ['slug' => 'old', 'type' => 'doc', 'partial' => false, 'status' => 'archived'],
                 ['slug' => 'get-involved', 'type' => 'doc', 'partial' => true, 'status' => null],
                 ['slug' => 'decisions/2026-10-13-a', 'type' => 'decision', 'partial' => false, 'status' => null]];
        $this->api(['/project-sites' => ['projects' => [
            ['project' => 'digital-services', 'name' => 'Digital Services', 'tagline' => 'How the City buys technology',
             'published_at' => '2026-10-22 14:03:00+00', 'open_questions' => 1, 'docs' => $docs],
            ['project' => 'civil-service-reform', 'name' => 'Civil Service Reform', 'tagline' => 'Hiring <b>x</b>',
             'published_at' => '2026-10-23 09:00:00+00', 'open_questions' => 17, 'docs' => $docs,
             'figure' => ['value' => '350', 'suffix' => ' days', 'label' => 'median <wait>']]]]]);
        $page = $this->get('/sites')->assertOk();
        // Each card's figures, by the rules each site's own Home uses: documents without About,
        // partials, decisions or archived ones (ProjectSite::documents); its open questions.
        $page->assertSee('2 documents · 17 open questions · updated October 23, 2026', false)
            ->assertSee('2 documents · 1 open question · updated October 22, 2026', false)
            ->assertDontSee('db-eyebrow">Projects', false);           // the heading says it once
        $html = $page->getContent();
        // Digital Services' card looks like every other (owner, 2026-10-30): no Analysis badge, no orange edge.
        $this->assertStringNotContainsString('db-analysis-badge', $html);
        $this->assertStringNotContainsString('is-analysis', $html);
        $page->assertSeeInOrder(['<h1 class="db-page-head-title">Projects</h1>', 'Digital Services', 'Civil Service Reform'], false)
            ->assertSee('href="' . route('project-site', ['project' => 'digital-services']) . '"', false)
            ->assertSee('Hiring &lt;b&gt;x&lt;/b&gt;', false)                 // the api's text, escaped
            ->assertSee('href="' . route('workspace') . '"', false)          // signed out: the way into the Workspace
            ->assertDontSee('Members only');
        // Each card is the one project card, edged alike; a card leads with the figure the api
        // sent (its Home's first, never typed here), escaped; a card the api sent none has none.
        $this->assertSame(2, substr_count($html, 'db-project-card"'));
        $page->assertSeeInOrder(['Civil Service Reform', '350 days', 'median &lt;wait&gt;', '2 documents · 17 open questions'], false);
        $this->assertSame(1, substr_count($html, 'db-project-card-value'));
        // Under the cards, to everyone: the open questions summed over the listed sites, and the way in.
        $page->assertSee('18 open questions across the projects')->assertSee('Open the Workspace');
        $this->assertSame(route('sites'), \App\Custom\SiteNav::projectsHome(null));
    }

    public function test_a_project_whose_home_is_its_own_page_leads_with_that_pages_figure(): void
    {
        // Owner, 2026-11-05: Digital Services leads with its renewal queue, Ops with its evals,
        // each read from the endpoint its Home reads (no document marks them), never typed.
        $site = fn ($slug) => ['project' => $slug, 'name' => ucfirst($slug), 'tagline' => '', 'docs' => []];
        $this->api(['/project-sites' => ['projects' => [$site('digital-services'), $site('ops'), $site('other')]],
            '/oce/digital-reform/all' => ['expiring' => ['summary' => ['count' => 1242, 'committed_count' => 1173],
                                                         'scope' => ['horizon' => '2031-01-01']]],
            '/oce/evals/public' => ['runs' => [['summary' => ['right' => 57, 'failed' => 3, 'right_share' => 0.95]],
                                               ['summary' => ['right_share' => 0.5]]], 'test_questions' => 60]]);
        $page = $this->get('/sites')->assertOk();
        $page->assertSeeInOrder(['Digital-services', '1,242', 'technology contracts expire before 2031'], false)
            ->assertSeeInOrder(['Ops', '95.0%', 'of judged test questions answered right, latest run'], false);
        // A project the rule names no page for has no figure: two figures for three cards.
        $this->assertSame(2, substr_count($page->getContent(), 'db-project-card-value'));
    }

    public function test_a_home_pages_figure_the_endpoint_cannot_give_is_left_out(): void
    {
        $site = fn ($slug) => ['project' => $slug, 'name' => $slug, 'tagline' => '', 'docs' => []];
        $this->api(['/project-sites' => ['projects' => [$site('digital-services'), $site('ops')]],
            '/oce/digital-reform/all' => ['expiring' => ['summary' => ['count' => 0]]],
            '/oce/evals/public' => ['runs' => []]]);
        $html = $this->get('/sites')->assertOk()->getContent();
        $this->assertStringNotContainsString('db-project-card-value', $html);    // never a zero
    }

    public function test_sites_says_so_when_the_api_cannot_answer(): void
    {
        $this->get('/sites')->assertOk()->assertSee('The projects could not be loaded just now.');
    }

    public function test_every_page_of_the_site_has_one_layout(): void
    {
        // Owner, 2026-10-13: Home, the analysis pages and the site's own pages share one
        // layout. The tools start as the project says on EVERY page (Digital Services:
        // closed); each site page has its name as an h1; no page is wrapped in a second
        // container; the band carries no tagline, so it is one height everywhere.
        $this->api(['/project-sites/digital-services' => $this->live()]);   // project: tools closed
        $pages = ['/questions' => 'Questions', '/activity' => 'Activity', '/get-involved' => 'Get involved'];
        foreach ($pages as $path => $title) {
            $html = $this->get('/sites/digital-services' . $path)->getContent();
            $this->assertStringContainsString('data-tools="closed" data-tools-default="closed"', $html, $path);
            $this->assertMatchesRegularExpression('#<div class="ps-main">.*?<h1>' . preg_quote($title, '#') . '</h1>#s', $html, $path);
            $this->assertStringContainsString('<span class="ps-crumb-here" aria-current="page">' . $title . '</span>', $html, $path);
            $this->assertStringNotContainsString('localStorage', $html, 'the toggle lasts for the page; nothing is remembered');
            $site = strpos($html, 'id="psSite"');
            $this->assertDoesNotMatchRegularExpression('#<div class="container">\s*$#', substr($html, 0, strrpos(substr($html, 0, $site), '<')), $path . ': no second container around the frame');
        }
        $this->assertStringNotContainsString('class="db-page-lead mb-0">How the City', $this->get('/sites/digital-services/contracts')->getContent());
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString('.ps-main > :first-child { margin-top: 0 !important; }', $css);
        $this->assertStringContainsString('.ps-main .inner_container > .container:first-child { padding-top: 0 !important; }', $css);
    }

    public function test_on_home_the_breadcrumb_ends_with_the_project(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services')->getContent();
        $this->assertStringContainsString('<span class="ps-crumb-site" aria-current="page">Digital Services</span>', $html);
        $this->assertStringNotContainsString('ps-crumb-here', $html);
    }

    /**
     * Where `.ps-main` closes, and every closing tag that does not match what it closes.
     * Block tags only, scripts and comments removed: enough to see an artifact's view close
     * one </div> more than it opened, which ends the frame's column early and drops what
     * follows (Home's cards) into the 48px Tools column. A browser repairs it silently.
     */
    private function mainColumn(string $html): array
    {
        $html = preg_replace(['#<script\b.*?</script>#s', '#<style\b.*?</style>#s', '#<!--.*?-->#s'], '', $html);
        $start = strpos($html, 'class="ps-main"');
        $this->assertNotFalse($start, 'the page is framed');
        $start = strrpos(substr($html, 0, $start), '<');
        preg_match_all('#<(/?)(div|section|main|article|aside|nav|header|footer|form|ul|ol|table)\b[^>]*>#i',
            $html, $m, PREG_SET_ORDER | PREG_OFFSET_CAPTURE, $start);
        $stack = [];
        $bad = [];
        foreach ($m as $tag) {
            $name = strtolower($tag[2][0]);
            if ($tag[1][0] === '') { $stack[] = $name; continue; }
            $open = array_pop($stack);
            if ($open !== $name)
                $bad[] = "</$name> closes <$open> at byte {$tag[0][1]}";
            if (!$stack)
                return [$html, $tag[0][1], $bad];
        }
        $this->fail('.ps-main never closes');
    }

    public function test_every_framed_page_closes_exactly_what_it_opens(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live([
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
            ['slug' => 'products', 'title' => 'Products', 'route' => 'research.digital-reform.products'],
            ['slug' => 'data', 'title' => 'Data', 'route' => 'research.digital-reform.data'],
            ['slug' => 'agreements', 'title' => 'Agreements', 'route' => 'research.digital-reform.agreements'],
            ['slug' => 'agencies', 'title' => 'Agencies', 'route' => 'research.digital-reform.agencies'],
            ['slug' => 'vendors', 'title' => 'Vendors', 'route' => 'research.digital-reform.vendors'],
        ])]);
        foreach (['', '/contracts', '/products', '/data', '/master-agreements', '/agencies', '/vendors', '/questions'] as $p) {
            [, , $bad] = $this->mainColumn($this->get('/sites/digital-services' . $p)->getContent());
            $this->assertSame([], $bad, "/sites/digital-services$p");
        }
    }

    public function test_homes_cards_sit_inside_the_main_column(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        [$html, $closes] = $this->mainColumn($this->get('/sites/digital-services')->getContent());
        $cards = strpos($html, 'class="ps-home-cards');
        $this->assertNotFalse($cards);
        $this->assertLessThan($closes, $cards, 'the cards are inside .ps-main, not after it closes');
    }

    public function test_the_frame_clips_the_storyboard_without_breaking_its_sticky_stage(): void
    {
        // overflow:hidden makes the storyboard a scroll container: its last beat's sticky
        // stage then never pins, leaving ~4.5 screens of empty navy (verified headless,
        // scripts/headless/verify_project_site_frame.py).
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertMatchesRegularExpression('#\.ps-main \[data-ds-full\][^{]*\{[^}]*overflow:\s*clip;#', $css);
        $this->assertDoesNotMatchRegularExpression('#\.ps-main \[data-ds-full\][^{]*\{[^}]*overflow:\s*(hidden|auto|scroll)#', $css);
    }

    public function test_the_tools_labels_wait_for_the_box_to_widen(): void
    {
        // The column widens over .18s; labels shown at once were cut off ("Get involver").
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertMatchesRegularExpression('#\.ps-tools-label \{ transition: opacity [^;]*\.1[0-9]s; \}#', $css);
        $this->assertStringContainsString('@starting-style { .ps-site[data-tools="open"] .ps-tools-label { opacity: 0; } }', $css);
    }

    public function test_every_titled_link_in_the_frame_takes_the_link_cursor(): void
    {
        // sub/head's inline `[title] {cursor: help}` loads after the stylesheet: the tools'
        // links, then "← Workspace" (2026-10-13), showed a question mark. One rule for all.
        $this->assertStringContainsString('[title] {cursor: help;}', file_get_contents(resource_path('views/sub/head.blade.php')),
            'if the site-wide rule goes, this guard can go too');
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString("\n.ps-site a[title], .ps-site button[title] { cursor: pointer; }", $css);
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $this->assertStringContainsString('class="ps-crumb-root" title="All projects"',
            $this->get('/sites/digital-services/questions')->getContent(), 'the way back is a titled link inside .ps-site');
    }

    public function test_about_is_the_readme_with_where_things_stand(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/about')->assertOk()->getContent();
        $this->assertStringContainsString('How this site works', $html, 'the README is the page');
        $this->assertStringContainsString('<section id="status"', $html);
        $this->assertStringContainsString('Open questions', $html);
        $this->assertMatchesRegularExpression('#/sites/digital-services/about" class="ps-tools-link is-active"#', $html);
        $this->assertStringContainsString('<span class="ps-crumb-here" aria-current="page">', $html);
    }

    public function test_every_document_page_has_the_rail_with_its_documents(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        foreach (['/sites/digital-services/about', '/sites/digital-services/reviewing-renewals'] as $url) {
            $html = $this->get($url)->assertOk()->getContent();
            $this->assertStringContainsString('<aside class="ps-rail"', $html, $url);
            $this->assertStringContainsString('<section id="status" class="ps-rail-card"', $html, $url);
        }
        // The page you are on is named, not linked.
        $this->assertStringContainsString('<span class="is-current" aria-current="page">',
            $this->get('/sites/digital-services/reviewing-renewals')->getContent());
    }

    public function test_help_and_info_move_to_about(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $this->get('/sites/digital-services/start')->assertStatus(301)->assertRedirect('/sites/digital-services/about');
        $this->get('/sites/digital-services/summary')->assertStatus(301)->assertRedirect('/sites/digital-services/about');
    }

    public function test_a_retired_document_moves_where_the_project_says(): void
    {
        $live = $this->live();
        $live['manifest']['project']['moved'] = ['what-it-was' => 'about', 'bad' => 'https://evil.example'];
        $this->api(['/project-sites/digital-services' => $live]);
        $this->get('/sites/digital-services/what-it-was')->assertStatus(301)->assertRedirect('/sites/digital-services/about');
        $this->get('/sites/digital-services/bad')->assertStatus(404);
        $this->get('/sites/digital-services/never-was')->assertStatus(404);
    }

    public function test_get_involved_leads_with_the_projects_own_words(): void
    {
        $live = $this->live();
        $live['manifest']['docs'][] = ['slug' => 'get-involved', 'title' => 'Get involved', 'partial' => true, 'type' => 'doc'];
        $live['fragments']['get-involved'] = '<p>Review a contract before it renews.</p>';
        $this->api(['/project-sites/digital-services' => $live]);
        $html = $this->get('/sites/digital-services/get-involved')->assertOk()->getContent();
        $this->assertLessThan(strpos($html, 'Ways in'), strpos($html, 'Review a contract before it renews.'));
        // a partial is never a page, and never listed as a document
        $this->assertStringNotContainsString('/sites/digital-services/get-involved">Get involved</a></li>',
            $this->get('/sites/digital-services/about')->getContent());
    }

    public function test_question_topics_take_the_names_and_order_the_project_gives(): void
    {
        $live = $this->live();
        $groups = array_values(array_unique(array_map(fn ($q) => $q['group'] ?? 'general', $live['manifest']['questions'])));
        $this->assertGreaterThan(1, count($groups), 'the stub has questions in more than one topic');
        $named = array_reverse($groups);
        // A LIST, as site.config.yml gives it: the api's jsonb reorders a map's keys.
        $live['manifest']['project']['groups'] = array_map(fn ($g) => ['key' => $g, 'label' => "Topic $g named"], $named);
        $this->api(['/project-sites/digital-services' => $live]);
        $html = $this->get('/sites/digital-services/questions')->assertOk()->getContent();
        preg_match_all('#<h2 class="h5 mt-4">([^<]+)</h2>#', $html, $m);
        $this->assertSame(array_map(fn ($g) => "Topic $g named", $named), $m[1]);
    }

    public function test_a_topic_map_still_names_its_topics(): void
    {
        $live = $this->live();
        $g = $live['manifest']['questions'][0]['group'] ?? 'general';
        $live['manifest']['project']['groups'] = [$g => 'A named topic'];
        $this->api(['/project-sites/digital-services' => $live]);
        $this->assertStringContainsString('<h2 class="h5 mt-4">A named topic</h2>',
            $this->get('/sites/digital-services/questions')->getContent());
    }

    public function test_activity_lists_every_type_and_filters_by_one(): void
    {
        // Owner, 2026-10-13: Decisions folded into Activity, one of its types. The site's
        // decisions about itself carry "About this site"; answers and comments are listed,
        // escaped and credited; each round of questions with its count; the live version.
        $live = $this->live();
        $decisions = array_values(array_filter($live['manifest']['docs'], fn ($d) => ($d['type'] ?? '') === 'decision'));
        $this->assertNotEmpty($decisions);
        $live['manifest']['project']['site_decisions'] = [$decisions[0]['slug']];
        $live['manifest']['project']['artifacts'] = [['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts']];
        $live['comments'] = ['questions' => [], 'documents' => [],
            'artifacts' => ['contracts' => [['id' => 1, 'body' => '<b>Useful</b> queue.', 'credit' => 'Val Volunteer', 'date' => '2026-10-13']]]];
        $this->api(['/project-sites/digital-services' => $live]);
        $all = $this->get('/sites/digital-services/activity')->assertOk()->getContent();
        foreach (['Decisions', 'Questions', 'Answers and comments', 'Site updates'] as $label)
            $this->assertMatchesRegularExpression('#class="ps-filter-link[^"]*"[^>]*>' . preg_quote($label, '#') . ' <span class="ps-filter-n">#', $all, $label);
        $this->assertStringContainsString('A comment on Contracts', $all);
        $this->assertStringContainsString('Val Volunteer: &lt;b&gt;Useful&lt;/b&gt; queue.', $all);
        $this->assertStringContainsString('questions asked:', $all);
        $this->assertStringContainsString('This version of the site was published', $all);

        $only = $this->get('/sites/digital-services/activity?type=decisions')->assertOk()->getContent();
        $this->assertStringNotContainsString('A comment on Contracts', $only);
        $this->assertStringNotContainsString('questions asked:', $only);
        $this->assertStringContainsString('/sites/digital-services/' . $decisions[0]['slug'] . '"', $only);
        $this->assertMatchesRegularExpression('#ps-event-decisions.*?About this site#s', $only, 'a decision about the site says so');
        $this->assertMatchesRegularExpression('#class="ps-filter-link is-active" aria-current="true">Decisions#', $only);
    }

    public function test_site_updates_list_each_day_once_with_the_live_one_tagged(): void
    {
        // The api's `publications` (newest first): each DAY's publishes are one Site update,
        // naming its newest version; only the live version says "This version" and carries
        // the Live badge.
        $live = $this->live();
        $id = $live['version']['id'];
        $live['publications'] = [
            ['version_id' => $id, 'sha256' => $live['version']['sha256'], 'git_commit' => '4ca21984aaaa', 'published_at' => '2026-10-13 01:46:00+00:00'],
            ['version_id' => $id - 1, 'sha256' => str_repeat('b', 64), 'git_commit' => 'dd3196b7bbbb', 'published_at' => '2026-10-13 01:35:26+00:00'],
            ['version_id' => $id - 2, 'sha256' => str_repeat('c', 64), 'git_commit' => '2dbe4206cccc', 'published_at' => '2026-10-12 03:43:58+00:00'],
            // published before, rolled away from, then published again: only the newest is live
            ['version_id' => $id, 'sha256' => $live['version']['sha256'], 'git_commit' => '4ca21984aaaa', 'published_at' => '2026-10-11 14:58:25+00:00'],
        ];
        $this->api(['/project-sites/digital-services' => $live]);
        $html = $this->get('/sites/digital-services/activity?type=updates')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#is-active" aria-current="true">Site updates <span class="ps-filter-n">3</span>#', $html);
        $this->assertSame(1, substr_count($html, 'This version of the site was published, the last of 2 updates that day'));
        $this->assertSame(2, substr_count($html, 'An earlier version of the site was published'));
        $this->assertSame(1, substr_count($html, '>Live</span>'));
        $this->assertMatchesRegularExpression('#October 13, 2026</span>\s*<span[^>]*>Live</span>\s*</div>\s*<span class="ps-event-title">This version#', $html);
        $this->assertStringNotContainsString('Version bbbbbbbbbbbb', $html, 'a day names only its newest version');
        $this->assertStringContainsString('Version cccccccccccc · commit 2dbe4206', $html);
        $this->assertStringContainsString('October 11, 2026', $html);
    }

    public function test_a_day_of_saves_is_one_row_however_many_there_were(): void
    {
        // Every Workspace save publishes. Forty saves before the live day are one row,
        // counted, not forty.
        $live = $this->live();
        $id = $live['version']['id'];
        $pubs = [['version_id' => $id, 'sha256' => $live['version']['sha256'], 'git_commit' => 'rows', 'published_at' => '2026-10-15 09:00:00+00:00']];
        for ($i = 0; $i < 40; $i++)
            $pubs[] = ['version_id' => $id - 1 - $i, 'sha256' => str_pad(dechex($i), 64, 'd'), 'git_commit' => 'rows',
                       'published_at' => sprintf('2026-10-14 %02d:%02d:00+00:00', 20 - intdiv($i, 4), 50 - ($i % 4) * 10)];
        $live['publications'] = $pubs;
        $this->api(['/project-sites/digital-services' => $live]);
        $html = $this->get('/sites/digital-services/activity?type=updates')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#Site updates <span class="ps-filter-n">2</span>#', $html);
        $this->assertSame(1, substr_count($html, '40 earlier versions of the site were published'));
        $this->assertStringContainsString('The newest: Version 0ddddddddddd', $html);
        $this->assertSame(1, substr_count($html, 'This version of the site was published'));
    }

    public function test_without_a_publish_history_the_live_version_is_the_one_update(): void
    {
        // An api from before the history: the live version is the one update, as before.
        $live = $this->live();
        unset($live['publications']);
        $this->api(['/project-sites/digital-services' => $live]);
        $html = $this->get('/sites/digital-services/activity?type=updates')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#Site updates <span class="ps-filter-n">1</span>#', $html);
        $this->assertStringContainsString('This version of the site was published', $html);
    }

    public function test_the_decisions_page_moved_into_activity(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $this->get('/sites/digital-services/decisions')->assertStatus(301)->assertRedirect('/sites/digital-services/activity?type=decisions');
        $this->get('/sites/digital-services/activity?type=nonsense')->assertStatus(301)->assertRedirect('/sites/digital-services/activity');
        $live = $this->live();
        $d = collect($live['manifest']['docs'])->firstWhere('type', 'decision');
        $html = $this->get('/sites/digital-services/' . $d['slug'])->getContent();
        $this->assertMatchesRegularExpression('#/sites/digital-services/activity" class="ps-tools-link is-active"#', $html, 'a decision document is in Activity');
    }

    public function test_in_the_site_the_analysis_note_leads_to_abouts_method(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services')->getContent();
        $this->assertStringContainsString('class="db-analysis-tag"', $html, 'Home carries the compact note, not the banner');
        $this->assertStringNotContainsString('class="db-analysis-banner"', $html);
        $this->assertStringContainsString('href="http://localhost/sites/digital-services/about#method"', $html);
    }

    public function test_the_story_is_its_own_page_and_home_goes_straight_to_the_figures(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live([
            ['slug' => 'story', 'title' => 'Story', 'route' => 'research.digital-reform.story'],
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
        ])]);
        $story = $this->get('/sites/digital-services/story')->assertOk()->getContent();
        $this->assertStringContainsString('id="dsStoryboard"', $story);
        $this->assertMatchesRegularExpression('#/sites/digital-services/story" class="ps-artifact-link is-active"#', $story);
        $this->assertStringContainsString('Where to go next', $story);
        $this->assertStringNotContainsString('data-ds-skip', $story, 'nothing to collapse it out of the way of');

        $home = $this->get('/sites/digital-services')->assertOk()->getContent();
        $this->assertStringNotContainsString('id="dsStoryboard"', $home);
        $this->assertMatchesRegularExpression('#<h1 class="ds-home-question">What does the City actually get when it buys technology\?</h1>#', $home);
        $this->assertStringContainsString('href="http://localhost/sites/digital-services/story"', $home);
    }

    public function test_agreements_moved_back_to_master_agreements(): void
    {
        Cache::put('site_restricted:digital-services', [], 3600);   // the api is down (setUp): a known list
        $this->get('/sites/digital-services/agreements?page=2')->assertStatus(301)
            ->assertRedirect('/sites/digital-services/master-agreements?page=2');
    }

    public function test_each_analysis_page_lists_its_questions_under_its_own_title(): void
    {
        // 2026-10-13: the box sat above the page and pushed the title down on only the pages
        // it appeared on. Every Digital Services view includes it right after its h1.
        foreach (['digital-reform', 'digital-reform-story', 'digital-reform-expiring', 'digital-reform-licenses', 'digital-reform-data',
                  'digital-reform-agreements', 'digital-reform-agencies', 'digital-reform-vendors'] as $v) {
            $src = file_get_contents(resource_path("views/procurement/$v.blade.php"));
            $this->assertMatchesRegularExpression("#<h1[^>]*>[^<]*</h1>\\n\\s*@include\\('project-site\\._citing'\\)#", $src, $v);
        }
        $this->assertStringNotContainsString('class="ps-citing"', file_get_contents(resource_path('views/project-site/_frame.blade.php')));
    }

    public function test_in_a_project_site_the_header_does_not_mark_procurement(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $html = $this->get('/sites/digital-services/contracts')->getContent();
        $this->assertDoesNotMatchRegularExpression('#<a href="http://localhost/procurement" class="db-nav-link[^"]*is-active#', $html);
    }

    // ── The menu by the reader's question (Civil Service Reform, owner 2026-10-23) ──

    /** A live Civil Service Reform version with these menu pages (and Digital Services' stub docs). */
    private function csr(array $artifacts, array $fragments = []): array
    {
        $live = $this->live($artifacts);
        unset($live['manifest']['project']['home']);
        $live['manifest']['project']['tools'] = 'open';
        $live['manifest']['project']['id'] = 'civil-service-reform';
        $live['fragments'] = $fragments + $live['fragments'];
        return $live;
    }

    public function test_a_document_can_be_a_menu_page_and_a_missing_one_is_skipped(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live([
            ['slug' => 'reviewing-renewals', 'title' => 'Renewals', 'route' => 'project-site.document'],
            ['slug' => 'no-such-doc', 'title' => 'Ghost', 'route' => 'project-site.document'],
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
        ])]);
        $html = $this->get('/sites/digital-services/contracts')->assertOk()->getContent();
        $this->assertStringContainsString('<a href="http://localhost/sites/digital-services/reviewing-renewals" class="ps-artifact-link">Renewals</a>', $html);
        $this->assertStringNotContainsString('Ghost', $html, 'a menu page naming no document is skipped, never a 500');
    }

    public function test_pages_outside_the_site_are_one_use_the_data_menu_marked_as_leaving(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live([
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts'],
            ['slug' => 'explorer', 'title' => 'Titles explorer', 'route' => 'titles'],
            ['slug' => 'jobs', 'title' => 'Jobs', 'route' => 'jobs'],
        ])]);
        $html = $this->get('/sites/digital-services/contracts')->assertOk()->getContent();
        preg_match('#<nav class="ps-artifacts".*?</nav>#s', $html, $pills);
        $this->assertStringContainsString('>Contracts</a>', $pills[0]);
        $this->assertStringNotContainsString('Titles explorer', $pills[0], 'a Databook page is not a tab of the site');
        preg_match('#<details class="ps-artifact-data">.*?</details>#s', $html, $menu);
        $this->assertNotEmpty($menu, 'no Use the data menu');
        $this->assertStringContainsString('Use the data', $menu[0]);
        // ?from= leads back (ProjectReturn), then the anchor: the explorer, not the titles index
        $this->assertStringContainsString('href="http://localhost/titles?from=digital-services#explorer"', $menu[0]);
        $this->assertStringContainsString('href="http://localhost/jobs?from=digital-services"', $menu[0]);
        $this->assertStringContainsString('bi-box-arrow-up-right', $menu[0]);
    }

    public function test_a_site_whose_pages_are_all_its_own_has_no_use_the_data_menu(): void
    {
        // ⚠ One stub per test: a second $this->api() leaves the first server running.
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $this->assertStringNotContainsString('ps-artifact-data', $this->get('/sites/digital-services/contracts')->getContent());
    }

    public function test_the_get_involved_card_says_what_this_sites_page_offers(): void
    {
        $live = $this->live();      // Home is the Overview, followed by the site's own cards
        $live['fragments']['get-involved'] = '<p>Intro</p><h2 id="a">Answer a question</h2><p>x</p><h2>Correct the analysis</h2>';
        $this->api(['/project-sites/digital-services' => $live]);
        $html = $this->get('/sites/digital-services')->assertOk()->getContent();
        $this->assertStringContainsString('Answer a question, correct the analysis, or connect your AI assistant.', $html);
        $this->assertStringNotContainsString('review a contract', $html, "one site's wording on every site");
        $this->assertSame(['A', 'B', 'C'], \App\Http\Controllers\ProjectSite::involvedWays('<h2>A</h2><h2>B</h2><h2>C</h2><h2>D</h2>'));
        $this->assertSame([], \App\Http\Controllers\ProjectSite::involvedWays(null));
    }

    public function test_specifications_and_low_pay_are_titles_sub_pages_and_their_old_addresses_301(): void
    {
        $this->api(['/project-sites/civil-service-reform' => $this->csr([
            ['slug' => 'titles', 'title' => 'Titles', 'route' => 'civil-service.titles'],
            ['slug' => 'exams-offered', 'title' => 'Exams and lists', 'route' => 'civil-service.exams'],
        ])]);
        foreach (['/sites/civil-service-reform/titles/specifications', '/sites/civil-service-reform/titles/low-pay'] as $path) {
            $html = $this->get($path)->assertOk()->getContent();
            $this->assertMatchesRegularExpression('#/sites/civil-service-reform/titles" class="ps-artifact-link is-active"#', $html, "$path: Titles is not marked");
            $this->assertStringContainsString('cs-titles-nav', $html, "$path: no way between the Titles pages");
        }
        $this->get('/sites/civil-service-reform/descriptions')->assertStatus(301)
            ->assertRedirect(route('civil-service.descriptions'));
        $this->get('/sites/civil-service-reform/low-pay?max_pay=50000&min_people=10')->assertStatus(301)
            ->assertRedirect(route('civil-service.low-pay', ['max_pay' => 50000, 'min_people' => 10]));
    }

    // ── The menu as topics (project.sections; Civil Service Reform, owner 2026-10-27) ──

    public function test_topics_group_the_menu_and_put_databook_pages_in_the_topic_they_serve(): void
    {
        $live = $this->csr([
            ['slug' => 'exams-offered', 'title' => 'How often exams are offered', 'route' => 'civil-service.exams'],
            ['slug' => 'exams', 'title' => 'Exam schedule', 'route' => 'jobsExams'],
            ['slug' => 'titles', 'title' => 'How the City uses its titles', 'route' => 'civil-service.titles'],
            ['slug' => 'specifications', 'title' => 'Specifications', 'route' => 'civil-service.descriptions'],
            ['slug' => 'explorer', 'title' => 'Titles explorer', 'route' => 'titles'],
            ['slug' => 'jobs', 'title' => 'Jobs', 'route' => 'jobs'],
        ]);
        $live['manifest']['project']['sections'] = [
            ['slug' => 'exams', 'title' => 'Exams', 'pages' => ['exams-offered', 'exams']],
            ['slug' => 'titles', 'title' => 'Titles', 'pages' => ['titles', 'specifications', 'explorer', 'ghost']],
            ['slug' => 'employees', 'title' => 'For City employees', 'pages' => ['exams', 'jobs']],
            ['slug' => 'help', 'title' => 'Help us', 'pages' => ['get-involved']],
        ];
        $this->api(['/project-sites/civil-service-reform' => $live]);
        $html = $this->get('/sites/civil-service-reform/titles/specifications')->assertOk()->getContent();

        // One layer (owner, 2026-10-29): each topic a dropdown of its pages, no second row.
        preg_match('#<nav class="ps-topics".*?</nav>#s', $html, $nav);
        $this->assertNotEmpty($nav, 'no topics menu');
        $this->assertStringNotContainsString('ps-subnav', $html, 'the second row is gone');
        preg_match_all('#<details class="ps-artifact-data ps-topic">.*?</details>#s', $nav[0], $menus);
        $bySummary = [];
        foreach ($menus[0] as $m) { preg_match('#<summary[^>]*>([^<]+)#', $m, $t); $bySummary[trim($t[1])] = $m; }
        $this->assertSame(['Exams', 'Titles', 'For City employees'], array_keys($bySummary));

        // The topic you are in is marked, and in its menu the page you are on.
        $titles = $bySummary['Titles'];
        $this->assertStringContainsString('<summary class="ps-artifact-link is-active">Titles', $titles);
        $this->assertMatchesRegularExpression('#class="ps-artifact-data-item is-active" aria-current="page">Specifications</a>#', $titles);
        $this->assertStringContainsString('href="http://localhost/sites/civil-service-reform/titles" class="ps-artifact-data-item">How the City uses its titles</a>', $titles);
        $this->assertStringNotContainsString('ghost', $titles, 'a slug the site does not list is skipped, never a 500');
        $this->assertStringNotContainsString('is-active', $bySummary['Exams']);

        // A Databook page leads back (?from=) and opens in a new tab: its breadcrumbs do not return here.
        $this->assertStringContainsString('href="http://localhost/titles?from=civil-service-reform#explorer" class="ps-artifact-data-item" target="_blank" rel="noopener"', $titles);
        $this->assertStringContainsString('bi-box-arrow-up-right', $titles);
        // The site's own pages first; Databook's after a rule and a note.
        $this->assertMatchesRegularExpression('#Specifications</a>\s*<p class="ps-artifact-data-note ps-artifact-data-note--after">On Databook, outside this site</p>\s*<a href="http://localhost/titles\?#', $titles);
        $this->assertMatchesRegularExpression('#href="http://localhost/jobs-exams\?from=civil-service-reform"[^>]*target="_blank" rel="noopener"#', $bySummary['Exams']);
        $this->assertStringContainsString('href="http://localhost/sites/civil-service-reform/exams" class="ps-artifact-data-item">How often exams are offered</a>', $bySummary['Exams']);
        preg_match_all('#<a [^>]*class="ps-artifact-data-item[^"]*"[^>]*>#', $nav[0], $links);
        foreach ($links[0] as $l)
            $this->assertSame(str_contains($l, '/sites/civil-service-reform/') ? 0 : 1, substr_count($l, 'target="_blank"'), "a site page stays in the tab, a Databook page opens a new one: $l");

        // A topic of Databook pages only says so; a topic of one page (a tool) is a plain link.
        $this->assertStringContainsString('On Databook, outside this site', $bySummary['For City employees']);
        $this->assertStringContainsString('href="http://localhost/jobs?from=civil-service-reform" class="ps-artifact-data-item" target="_blank"', $bySummary['For City employees']);
        $this->assertStringContainsString('href="http://localhost/sites/civil-service-reform/get-involved" class="ps-artifact-link">Help us</a>', $nav[0]);
        $this->assertStringNotContainsString('Use the data', $html, 'every Databook page sits in a topic');
        $this->assertStringNotContainsString('cs-titles-nav', $html, 'the frame draws the Titles menu; the page does not repeat it');
    }

    public function test_a_topic_with_one_page_is_a_plain_link(): void
    {
        $live = $this->csr([['slug' => 'exams-offered', 'title' => 'Exams and lists', 'route' => 'civil-service.exams']]);
        $live['manifest']['project']['sections'] = [['slug' => 'exams', 'title' => 'Exams', 'pages' => ['exams-offered']]];
        $this->api(['/project-sites/civil-service-reform' => $live]);
        $html = $this->get('/sites/civil-service-reform/exams')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#/sites/civil-service-reform/exams" class="ps-artifact-link is-active"[^>]*>Exams</a>#', $html);
        $this->assertStringNotContainsString('ps-subnav', $html);
    }

    public function test_the_exams_page_lists_promotion_exams_given_on_their_own_dates(): void
    {
        // Civil Service Reform T3 (agency user's answer, 2026-10-31): the list, escaped, each
        // title linking its Exams tab; a failed call says so, never "none".
        $csr = $this->csr([['slug' => 'exams-offered', 'title' => 'How often exams are offered', 'route' => 'civil-service.exams']]);
        $this->api(['/project-sites/civil-service-reform' => $csr,
                    '/get/titles/promotion-alone' => ['available' => true, 'since' => '2021-11-02', 'windows' => [
                        ['title_code' => '12749', 'title' => 'ADMIN <STAFF> ANALYST', 'opened' => '2024-03-06', 'closed' => '2024-03-26',
                         'exam_keys' => ['4011', '4012']]]]]);
        $html = $this->get('/sites/civil-service-reform/exams')->assertOk()->getContent();
        $this->assertStringContainsString('id="promotion-alone"', $html);
        $this->assertStringContainsString('1 application window since', $html);
        $this->assertStringContainsString('ADMIN &lt;STAFF&gt; ANALYST', $html);
        $this->assertStringContainsString('/t/12749/exams', $html);
        $this->assertStringContainsString('March 6, 2024 – March 26, 2024', $html);
        $this->assertStringContainsString('4011, 4012', $html);

        $this->api(['/project-sites/civil-service-reform' => $csr, '/get/titles/promotion-alone' => ['__status' => 500, '__body' => []]]);
        $this->get('/sites/civil-service-reform/exams')->assertOk()->assertSee('This list could not be loaded just now.');
    }
}
