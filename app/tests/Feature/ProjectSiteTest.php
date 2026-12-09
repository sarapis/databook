<?php

namespace Tests\Feature;

use Illuminate\Http\Request;
use Tests\TestCase;

/**
 * Project sites at /sites/{project} (App\Http\Controllers\ProjectSite;
 * docs/PROJECT-SITES-PLAN.md). The api is a stub answering with a REAL live
 * payload (tests/stubs/project-site-live.json, captured from api/routers/
 * project_sites.py for projects/digital-services), so the page renders what the
 * api actually serves.
 *
 * ⚠ The frontend smoke skips routes with parameters, so CI's empty stack never
 * requests these pages: the unavailable paths are covered here instead (#448
 * shipped a 500 that only the empty stack saw).
 */
class ProjectSiteTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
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
        $this->apiLog = $log;
    }

    private string $apiLog = '';

    /** What the app sent the stub api: one entry per request. */
    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->apiLog)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function live(): array
    {
        return json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
    }

    /**
     * Review 2026-11-14 M4: a failed call is "briefly unavailable", never "not found" (every
     * /sites page read 404 during an api restart), and never stored by a cache.
     */
    public function test_every_page_is_a_503_not_a_404_or_a_500_when_the_api_is_down(): void
    {
        foreach (['', '/questions', '/decisions', '/activity', '/artifacts', '/get-involved', '/summary', '/about', '/start',
                  '/manifest.json', '/llms.txt', '/overview', '/overview.md'] as $path) {
            $r = $this->get('/sites/sample-site' . $path);
            $this->assertSame(503, $r->getStatusCode(), $path);
            $this->assertStringContainsString('no-store', (string) $r->headers->get('Cache-Control'), $path);
        }
    }

    public function test_a_project_with_nothing_published_is_a_404(): void
    {
        $this->api(['/project-sites/' => ['__status' => 404, '__body' => ['detail' => 'this project has no published version']]]);
        $this->get('/sites/sample-site')->assertStatus(404);
        $this->get('/sites/sample-site/overview.md')->assertStatus(404);
    }

    public function test_the_home_page_renders_the_live_version_with_its_sample_notice_and_noindex(): void
    {
        $this->api(['/project-sites/sample-site' => $this->live()]);
        $this->get('/sites/sample-site')
            ->assertOk()
            ->assertSee('Digital Services')
            ->assertSee('Sample content.', false)
            ->assertSee('<meta name="robots" content="noindex, nofollow" />', false)
            ->assertSee('/sites/sample-site/questions', false)
            // Documents counts what the list shows: not Start here, not decisions.
            ->assertSee('3 documents, 5 open questions, 2 decisions.', false);
    }

    public function test_home_leads_with_abouts_findings_and_without_them_is_as_before(): void
    {
        // Civil Service Reform (owner, 2026-10-23): a reader sees what the project found first.
        $live = $this->live();
        $live['fragments']['start'] = '<h1>About</h1><h2 id="where">Where things are</h2><p>W</p>'
            . '<h2 id="found">What it has found so far</h2><ul><li><strong>Half of time to hire</strong> <a href="/sites/sample-site/time-to-hire/">x</a></li></ul>'
            . '<h2 id="method">How the analysis is built</h2><p>M</p>';
        $this->api(['/project-sites/sample-site' => $live]);
        $html = $this->get('/sites/sample-site')->assertOk()->getContent();
        $this->assertStringContainsString('<section class="ps-found', $html);
        $this->assertStringContainsString('<strong>Half of time to hire</strong>', $html);
        $this->assertStringNotContainsString('<p>M</p>', $html, 'only the found section, not the rest of About');
        $this->assertLessThan(strpos($html, 'class="ps-home-cards'), strpos($html, 'class="ps-found'), 'findings come before the cards');
        $this->assertNull(\App\Http\Controllers\ProjectSite::foundSection('<h2 id="where">W</h2><p>x</p>'));
        $this->assertSame('<p>last</p>', \App\Http\Controllers\ProjectSite::foundSection('<h2 id="found">F</h2><p>last</p>'));
        // Re-review 2026-11-23 S3: an artifact under the heading never reaches Home as braces.
        $this->assertSame('<p>last</p>', \App\Http\Controllers\ProjectSite::foundSection("<h2 id=\"found\">F</h2><p>last</p>\n<p>{{artifact:vendors}}</p>\n"));
    }

    public function test_a_planned_home_shows_the_documents_marked_figures_who_it_is_for_and_what_it_recommends(): void
    {
        // Civil Service Reform (owner, 2026-10-27): project.home_plan plans Home (ProjectSite::homePlan).
        $live = $this->live();
        unset($live['manifest']['project']['home']);
        $live['manifest']['project']['artifacts'] = [
            ['slug' => 'reviewing-renewals', 'title' => 'Renewals', 'route' => 'project-site.document'],
            ['slug' => 'explorer', 'title' => 'Titles explorer', 'route' => 'titles'],
        ];
        $live['manifest']['figures'] = [
            ['doc' => 'time-to-hire', 'key' => 'time_to_hire.median_days', 'text' => '350'],
            ['doc' => 'start', 'key' => 'provisionals.long_pct', 'text' => '47.5'],
        ];
        $live['manifest']['project']['home_plan'] = [
            'figures' => [
                ['key' => 'time_to_hire.median_days', 'suffix' => ' days', 'label' => 'median to a list', 'page' => 'reviewing-renewals'],
                ['key' => 'provisionals.long_pct', 'suffix' => '%', 'label' => 'served more than two years', 'page' => 'questions'],
                ['key' => 'nobody.marks.this', 'label' => 'a figure no document states'],
            ],
            'audiences' => [['who' => 'Agency HR', 'pages' => ['explorer', 'nope']], ['who' => 'Nobody', 'pages' => ['nope']]],
            'preview' => 'reviewing-renewals',
        ];
        $live['fragments']['reviewing-renewals'] = '<h1>Recs</h1><p>Three changes would let the City measure it.</p>'
            . '<h2 id="data">Data DCAS could publish</h2><p>x</p><h2 id="rules">Publishing rules</h2><p>y</p>';
        $this->api(['/project-sites/sample-site' => $live]);
        $html = $this->get('/sites/sample-site')->assertOk()->getContent();

        preg_match('#<section class="ps-figures.*?</section>#s', $html, $band);
        $this->assertNotEmpty($band, 'no figure band');
        $this->assertStringContainsString('<div class="ps-figure-value">350 days</div>', $band[0]);
        $this->assertStringContainsString('<div class="ps-figure-value">47.5%</div>', $band[0]);
        $this->assertStringContainsString('href="http://localhost/sites/sample-site/questions"', $band[0]);
        $this->assertStringNotContainsString('a figure no document states', $html, 'a figure no document marks is left out, never typed');
        // Start here: links resolved from the menu, Databook pages leading back; an audience with none is dropped.
        $this->assertStringContainsString('href="http://localhost/titles?from=sample-site#explorer"', $html);
        $this->assertStringNotContainsString('>Nobody<', $html);
        // The recommendations: the document's own lead and sections.
        $this->assertStringContainsString('<p>Three changes would let the City measure it.</p>', $html);
        $this->assertStringContainsString('href="http://localhost/sites/sample-site/reviewing-renewals#rules">Publishing rules</a>', $html);
        // The cards and the documents list the menu already carries are gone.
        $this->assertStringNotContainsString('ps-home-cards', $html);
        $this->assertStringContainsString('Answer the open questions', $html);
    }

    public function test_the_questions_filter_reads_questions_for_and_each_question_who_it_is_for(): void
    {
        // Owner, 2026-10-27: "Waiting on:" read as if the page were held up; the filter names who a question is for.
        $live = $this->live();
        $live['manifest']['addressees'] = ['dcas' => ['name' => 'DCAS staff'], 'council' => ['name' => 'City Council staff']];
        $live['manifest']['questions'][0]['to'] = ['dcas', 'council'];
        $this->api(['/project-sites/sample-site' => $live]);
        $html = $this->get('/sites/sample-site/questions')->assertOk()->getContent();

        preg_match('#<nav class="ps-q-filter.*?</nav>#s', $html, $nav);
        $this->assertNotEmpty($nav, 'no filter');
        $this->assertStringContainsString('aria-label="Who the questions are for"', $nav[0]);
        $this->assertStringContainsString('<span class="ps-muted">Questions for:</span>', $nav[0]);
        $this->assertMatchesRegularExpression('#aria-current="page">All</a>#', $nav[0]);
        $this->assertStringContainsString('DCAS staff (1)', $nav[0]);
        $this->assertStringContainsString('<span class="ps-muted small">For DCAS staff, City Council staff</span>', $html);
        $this->assertStringNotContainsString('Waiting on', $html);
    }

    public function test_a_sample_document_says_so_and_carries_only_public_questions(): void
    {
        $this->api(['/project-sites/sample-site' => $this->live()]);
        $page = $this->get('/sites/sample-site/reviewing-renewals')->assertOk();
        $page->assertSee('Sample content.', false)
             ->assertSee('What evidence should count')
             ->assertDontSee('Should project reviewers see who wrote')
             ->assertSee('<title>Reviewing a contract up for renewal · Digital Services</title>', false);
    }

    public function test_a_decision_whose_slug_has_a_slash_renders(): void
    {
        $this->api(['/project-sites/sample-site' => $this->live()]);
        $this->get('/sites/sample-site/decisions/2026-10-10-sample-content')
            ->assertOk()->assertSee('Decision · October 10, 2026', false);
    }

    public function test_an_unknown_document_is_a_404(): void
    {
        $this->api(['/project-sites/sample-site' => $this->live()]);
        $this->get('/sites/sample-site/no-such-document')->assertStatus(404);
    }

    public function test_get_involved_and_llms_txt_give_the_sites_own_connector(): void
    {
        // Decision 47: each site's connector is /sites/<slug>/mcp; nothing else said how to find it.
        $this->api(['/project-sites/sample-site' => $this->live()]);
        $this->get('/sites/sample-site/get-involved')->assertOk()
            ->assertSee('<code class="ps-connector" id="ps-connector">' . url('/sites/sample-site/mcp') . '</code>', false)
            ->assertSee('Add custom connector', false)
            ->assertDontSee('A personal key, from your account', false);
        $this->get('/sites/sample-site/llms.txt')->assertOk()
            ->assertSee(url('/sites/sample-site/mcp') . ' (OAuth sign-in with a Databook account; this project only)', false);
    }

    private function withStandalone(string $html): array
    {
        $live = $this->live();
        $live['manifest']['project']['artifacts'] = [['slug' => 'demo', 'title' => 'Demo',
            'file' => ['sha256' => hash('sha256', $html), 'name' => 'demo.html', 'size' => strlen($html)]]];
        return $live;
    }

    public function test_a_standalone_page_is_in_the_menu_and_shows_its_file_in_a_sandbox(): void
    {
        // Decision 49: the project's own HTML, inside the site frame, sandboxed.
        $html = '<!doctype html><html><body>demo</body></html>';
        $sha = hash('sha256', $html);
        $this->api(['/project-sites/sample-site' => $this->withStandalone($html)]);
        $this->get('/sites/sample-site/demo')->assertOk()
            ->assertSee('href="' . route('project-site.document', ['project' => 'sample-site', 'doc' => 'demo']) . '"', false)
            ->assertSee('src="' . route('project-site.file', ['project' => 'sample-site', 'sha' => $sha]) . '"', false)
            ->assertSee('sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox allow-forms allow-modals"', false)
            ->assertDontSee('allow-same-origin', false);
    }

    public function test_the_file_is_served_with_a_sandbox_policy_and_only_if_it_hashes_to_its_name(): void
    {
        $html = '<!doctype html><html><body>demo</body></html>';
        $sha = hash('sha256', $html);
        $this->api(['/project-sites/sample-site/files/' . $sha => ['sha256' => $sha, 'content_base64' => base64_encode($html)],
                    '/project-sites/sample-site/files/' . str_repeat('a', 64) => ['sha256' => str_repeat('a', 64), 'content_base64' => base64_encode($html)]]);
        $r = $this->get('/sites/sample-site/files/' . $sha)->assertOk();
        $this->assertSame($html, $r->getContent());
        $this->assertStringStartsWith('sandbox allow-scripts', $r->headers->get('Content-Security-Policy'));
        $this->assertStringNotContainsString('allow-same-origin', $r->headers->get('Content-Security-Policy'));
        $this->assertSame('nosniff', $r->headers->get('X-Content-Type-Options'));
        // Bytes that do not hash to the address asked for are never served.
        $this->get('/sites/sample-site/files/' . str_repeat('a', 64))->assertNotFound();
        $this->get('/sites/sample-site/files/not-a-hash')->assertNotFound();
    }

    public function test_llms_txt_names_the_sample_documents(): void
    {
        $this->api(['/project-sites/sample-site' => $this->live()]);
        $this->get('/sites/sample-site/llms.txt')
            ->assertOk()
            ->assertHeader('Content-Type', 'text/plain; charset=utf-8')
            ->assertSee('SAMPLE CONTENT', false)
            ->assertSee('/sites/sample-site/overview.md', false);
    }

    /** /p/ is capital projects. A /p/{project} route registered first captured them. */
    public function test_capital_project_urls_are_never_routed_to_project_sites(): void
    {
        foreach (['/p/850', '/p/850-some-slug', '/p/HL-DN609_some-slug', '/p/digital-services'] as $uri) {
            $route = app('router')->getRoutes()->match(Request::create($uri));
            $this->assertStringNotContainsString('ProjectSite', (string) $route->getActionName(), "$uri reached ProjectSite");
        }
    }

    /** `{doc}` allows slashes, so it would take `preview/3` as a document. */
    public function test_a_preview_path_reaches_the_preview_never_a_document(): void
    {
        foreach (['/sites/sample-site/preview/3' => 'preview', '/sites/sample-site/preview/3/overview' => 'preview',
                  '/sites/sample-site/overview' => 'document'] as $uri => $method) {
            $route = app('router')->getRoutes()->match(Request::create($uri));
            $this->assertStringEndsWith('@' . $method, (string) $route->getActionName(), $uri);
        }
        // U11 (review 2026-11-22): a signed-in person in the app; the api checks they manage the site.
        $this->assertContains('workspace:person', app('router')->getRoutes()->getByName('project-site.preview')->gatherMiddleware());
        $this->assertContains('workspace:person', app('router')->getRoutes()->getByName('project-site.preview-document')->gatherMiddleware());
    }

    // ── an artifact page (design study 2026-11-21, D2) ────────────────────────────────────────

    private function withArtifactPage(string $status = 'public'): array
    {
        $live = $this->live();
        $live['manifest']['project']['artifacts'] = [['slug' => 'vendors', 'title' => 'Largest <i>vendors</i>',
            'artifact' => ['sha256' => str_repeat('b', 64), 'kind' => 'table', 'artifact_id' => 'Ab3dEf6hIj9kLm2n', 'version' => 3, 'restricted' => false]]
            + ($status !== 'public' ? ['status' => $status] : [])];
        return $live;
    }

    public function test_an_artifact_page_is_in_the_menu_and_drawn_from_its_body_as_data(): void
    {
        $body = ['sha256' => str_repeat('b', 64), 'slug' => 'vendors', 'page' => ['kind' => 'table', 'title' => 'Sample', 'byline' => 'A Databook reader',
            'version' => 3, 'version_date' => '2026-11-21T15:00:00+00:00', 'caption' => 'Sample figures', 'filtered' => false, 'rows_saved' => 1,
            'rows_matching' => 1, 'as_of' => null, 'table' => ['kind' => 'table', 'id' => 'sp1', 'title' => 'Sample',
            'columns' => [['key' => 'v', 'label' => 'Vendor', 'format' => 'text']], 'rows' => [['v' => '<script>x</script>']]]]];
        $this->api(['/project-sites/sample-site' => $this->withArtifactPage(),
                    '/project-sites/sample-site/artifacts/' . str_repeat('b', 64) => $body]);
        $html = $this->get('/sites/sample-site/vendors')->assertOk()->getContent();
        $this->assertStringContainsString('href="' . route('project-site.document', ['project' => 'sample-site', 'doc' => 'vendors']) . '"', $html);
        $this->assertStringContainsString('Largest &lt;i&gt;vendors&lt;/i&gt;', $html);
        $this->assertStringContainsString('Made by A Databook reader with Ask Databook · version of November 21, 2026', $html);
        $this->assertStringContainsString('<script type="application/json">', $html, 'the table travels as data');
        $this->assertStringNotContainsString('<script>x</script>', $html, 'a cell is never markup');

        $list = $this->get('/sites/sample-site/artifacts')->assertOk()->getContent();
        $this->assertStringContainsString('Table · version 3', $list);
        $this->assertStringNotContainsString('No artifacts yet', $list);
    }

    public function test_an_artifact_page_the_viewer_may_not_see_is_a_404(): void
    {
        $this->api(['/project-sites/sample-site' => $this->withArtifactPage(),
                    '/project-sites/sample-site/artifacts/' . str_repeat('b', 64) => ['__status' => 404, '__body' => ['detail' => 'no such artifact page']]]);
        $this->get('/sites/sample-site/vendors')->assertNotFound();
    }

    public function test_a_manager_who_did_not_make_an_artifact_page_copies_it_and_its_maker_opens_it(): void
    {
        $sha = str_repeat('b', 64);
        $page = ['kind' => 'table', 'title' => 'Sample', 'byline' => 'A Databook reader', 'version' => 3, 'version_date' => null,
            'caption' => null, 'filtered' => false, 'rows_saved' => 1, 'rows_matching' => 1, 'as_of' => null,
            'table' => ['kind' => 'table', 'id' => 'sp1', 'title' => 'S', 'columns' => [['key' => 'v', 'label' => 'V', 'format' => 'text']], 'rows' => [['v' => 'x']]]];
        $live = $this->withArtifactPage();
        $live['viewer'] = ['member' => true, 'manager' => true];
        $this->api(['/project-sites/sample-site' => $live,
                    '/project-sites/sample-site/artifacts/' . $sha => ['sha256' => $sha, 'page' => $page, 'mine' => false, 'artifact_id' => null]]);
        $html = $this->get('/sites/sample-site/vendors')->assertOk()->getContent();
        $this->assertStringContainsString('Make a copy to edit', $html);
        $this->assertStringContainsString('action="' . route('project-site.artifact.copy', ['project' => 'sample-site', 'sha' => $sha]) . '"', $html);

        $this->api(['/project-sites/sample-site' => $live,
                    '/project-sites/sample-site/artifacts/' . $sha => ['sha256' => $sha, 'page' => $page, 'mine' => true, 'artifact_id' => 'Ab3dEf6hIj9kLm2n']]);
        $html = $this->get('/sites/sample-site/vendors')->assertOk()->getContent();
        $this->assertStringContainsString('href="' . route('ask.artifact', ['artifact' => 'Ab3dEf6hIj9kLm2n']) . '"', $html);
        $this->assertStringNotContainsString('Make a copy to edit', $html);

        $live['viewer'] = ['member' => true, 'manager' => false];
        $this->api(['/project-sites/sample-site' => $live,
                    '/project-sites/sample-site/artifacts/' . $sha => ['sha256' => $sha, 'page' => $page, 'mine' => false]]);
        $this->assertStringNotContainsString('Make a copy to edit', $this->get('/sites/sample-site/vendors')->assertOk()->getContent());
    }

    // ── D4: a site's preview link at /preview/{token} ─────────────────────────────────────────

    public function test_a_site_preview_link_draws_the_drafts_as_its_audience_sees_them_inside_the_link(): void
    {
        $token = 'Pr3vi3wT0k3nSampleOnly0aaaaaaaaaaaaaaaaaaaa';
        $site = $this->withArtifactPage('draft');
        // U20: an uploaded page has no preview read: the preview lists it nowhere.
        $site['manifest']['project']['artifacts'][] = ['slug' => 'demo-upload', 'title' => 'Sample upload',
            'file' => ['sha256' => str_repeat('d', 64), 'name' => 'demo.html', 'size' => 10]];
        $site['preview'] = ['id' => 77, 'sha256' => str_repeat('c', 64), 'git_commit' => 'database@x preview', 'token' => true,
                            'audience' => 'public', 'expires_at' => '2026-11-30T15:00:00+00:00', 'project' => 'sample-site'];
        $this->api(['/ask/shared/preview' => ['__status' => 404, '__body' => ['detail' => 'not found']],
                    '/project-sites/_preview' => $site]);
        $r = $this->get('/preview/' . $token)->assertOk();
        $html = $r->getContent();
        $this->assertStringContainsString('as the public will see it · this link expires November 30, 2026', $html);
        $this->assertStringContainsString('href="' . route('shared.preview.doc', ['token' => $token, 'doc' => 'overview']) . '"', $html,
            'its documents stay inside the link');
        $this->assertStringContainsString('Pages: <a href="' . route('shared.preview.doc', ['token' => $token, 'doc' => 'vendors']) . '">', $html,
            'a previewed page can be reached from the preview');
        $this->assertStringNotContainsString('demo-upload', $html, 'an uploaded page is not offered (it would 404)');
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
        $this->assertStringContainsString('no-transform', $r->headers->get('Cache-Control'), 'the edge injects nothing');
        $this->assertSame('noindex, nofollow', $r->headers->get('X-Robots-Tag'));
        $this->assertSame('no-referrer', $r->headers->get('Referrer-Policy'));
        $sent = collect($this->recorded())->firstWhere('uri', '/project-sites/_preview');
        $this->assertSame(['token' => $token], $sent['body'], 'the key travels in the body');

        $this->api(['/ask/shared/preview' => ['__status' => 404, '__body' => []], '/project-sites/_preview' => ['__status' => 401, '__body' => ['detail' => 'signin']]]);
        // Review 2026-11-22 U9: a page that says why, with a Sign in button, never a silent redirect.
        $this->get('/preview/' . $token)->assertStatus(401)->assertSee('Sign in to see this page')
            ->assertSee('members of the project')->assertSee(e(route('identity.signin', ['return' => '/preview/' . $token])), false);
        $this->api(['/ask/shared/preview' => ['__status' => 404, '__body' => []], '/project-sites/_preview' => ['__status' => 404, '__body' => []]]);
        $this->get('/preview/' . $token)->assertNotFound();
        $this->get('/preview/' . $token . '/overview')->assertNotFound();
    }

    public function test_an_artifact_placed_in_a_document_is_drawn_there_and_left_out_when_it_cannot_be(): void
    {
        // E1: `{{artifact:<slug>}}` in a document becomes that artifact page's content.
        $site = $this->withArtifactPage();
        $doc = collect($site['manifest']['docs'])->first(fn ($d) => empty($d['partial']) && ($d['slug'] ?? '') !== 'start' && isset($site['fragments'][$d['slug']]));
        $site['fragments'][$doc['slug']] .= "\n<p>{{artifact:vendors}}</p>\n<p>{{artifact:not-a-page}}</p>\n";
        $body = ['sha256' => str_repeat('b', 64), 'page' => ['kind' => 'table', 'title' => 'S', 'byline' => 'A Databook reader',
            'version' => 3, 'version_date' => null, 'caption' => 'Placed here', 'filtered' => false, 'rows_saved' => 1, 'rows_matching' => 1,
            'as_of' => null, 'table' => ['kind' => 'table', 'id' => 'sp1', 'title' => 'S',
            'columns' => [['key' => 'v', 'label' => 'Vendor', 'format' => 'text']], 'rows' => [['v' => 'Sample Carting']]]]];
        $this->api(['/project-sites/sample-site' => $site, '/project-sites/sample-site/artifacts/' . str_repeat('b', 64) => $body]);
        $html = $this->get('/sites/sample-site/' . $doc['slug'])->assertOk()->getContent();
        $this->assertStringContainsString('class="ps-artifact-inline"', $html);
        $this->assertStringContainsString('Placed here', $html);
        $this->assertStringContainsString('Table from Ask Databook · A Databook reader', $html);
        $this->assertStringNotContainsString('{{artifact:', $html, 'never raw braces');

        $this->api(['/project-sites/sample-site' => $site,
                    '/project-sites/sample-site/artifacts/' . str_repeat('b', 64) => ['__status' => 404, '__body' => []]]);
        $html = $this->get('/sites/sample-site/' . $doc['slug'])->assertOk()->getContent();
        $this->assertStringNotContainsString('ps-artifact-inline', $html);
        $this->assertStringNotContainsString('{{artifact:', $html);
    }

    public function test_a_document_placed_inline_keeps_its_ai_mark_and_its_own_sources_and_no_page_shows_braces(): void
    {
        // Review 2026-11-22 C13: an inline DOCUMENT lost its Sources and AI mark, and its marks
        // linked to #src-n anchors that were not there. S13: About and Get involved showed braces.
        $site = $this->withArtifactPage();
        $doc = collect($site['manifest']['docs'])->first(fn ($d) => empty($d['partial']) && ($d['slug'] ?? '') !== 'start' && isset($site['fragments'][$d['slug']]));
        $site['fragments'][$doc['slug']] .= "\n<p>{{artifact:vendors}}</p>\n";
        $site['fragments']['start'] = ($site['fragments']['start'] ?? '') . "\n<p>{{artifact:vendors}}</p>\n";
        $body = ['sha256' => str_repeat('b', 64), 'page' => ['kind' => 'doc', 'title' => 'S', 'byline' => 'A Databook reader',
            'version' => 2, 'version_date' => null, 'body_md' => 'Sample Carting was paid the most.[^1]', 'tables' => [],
            'sources' => [['n' => 1, 'title' => 'Sample spending', 'link' => 'https://databook.nyc/sample']], 'human_edited' => false]];
        $this->api(['/project-sites/sample-site' => $site, '/project-sites/sample-site/artifacts/' . str_repeat('b', 64) => $body]);
        $html = $this->get('/sites/sample-site/' . $doc['slug'])->assertOk()->getContent();
        $this->assertStringContainsString('db-analysis-tag', $html, 'the AI mark');
        $this->assertStringContainsString('href="#art-vendors-src-1"', $html, 'its mark links its own source');
        $this->assertStringContainsString('id="art-vendors-src-1"', $html);
        $this->assertStringNotContainsString('href="#src-1"', $html);
        $this->assertStringContainsString('Sample spending', $html);
        $about = $this->get('/sites/sample-site/about')->assertOk()->getContent();
        $this->assertStringNotContainsString('{{artifact:', $about, 'About draws it too');
        $this->assertStringContainsString('ps-artifact-inline', $about);
    }
}
