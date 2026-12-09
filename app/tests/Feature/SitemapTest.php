<?php

namespace Tests\Feature;

use App\Http\Controllers\Sitemap;
use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * /sitemap.xml (App\Http\Controllers\Sitemap). Until 2026-10-27 its route was commented out
 * and robots.txt pointed crawlers at sitemaps on the old databook.wegov.nyc host, which
 * redirected here and 404'd.
 */
class SitemapTest extends TestCase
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
        // WorkspaceNav memoises the project sites per process; another test's answer
        // must not stand in for this one's.
        (new \ReflectionProperty(\App\Custom\WorkspaceNav::class, 'sitesMemo'))->setValue(null, []);
    }

    protected function tearDown(): void
    {
        if ($this->server)
            self::stopStubApi($this->server);
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->files[] = $log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->files[] = $r = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    public function test_it_lists_the_menu_pages_and_never_fails_when_the_api_cannot_answer(): void
    {
        $res = $this->get('/sitemap.xml')->assertOk();
        $this->assertStringStartsWith('application/xml', $res->headers->get('Content-Type'));
        $xml = simplexml_load_string($res->getContent());
        $this->assertNotFalse($xml, 'the sitemap is well-formed XML');
        $locs = [];
        foreach ($xml->url as $u)
            $locs[] = (string) $u->loc;
        foreach (['/', '/news', '/procurement', '/titles', '/glossary', '/sites', '/procurement/data-sources'] as $path)
            $this->assertContains(url($path), $locs, $path);
        $this->assertSame($locs, array_values(array_unique($locs)), 'no URL twice');
        $this->assertNotContains(url('/help'), $locs, '/help only 301s');
        $this->assertNotContains(url('/notices'), $locs, '/notices only 301s, to /news (2026-12-07)');
        $this->assertContains(url('/sites/ops/help'), $locs, 'its page is listed');
        foreach ($locs as $l)
            $this->assertStringStartsWith(url('/'), $l, 'only this site\'s own pages');
        // A sitemap missing the orgs is cached briefly, never for the day.
        $this->assertNotNull(Cache::get('sitemap:urls'));
    }

    public function test_it_lists_every_organization_and_every_public_project_site(): void
    {
        $this->api([
            '/get/orgs/directory' => ['rows' => [
                ['id' => 170010841, 'name' => 'Department of Transportation'],
                ['id' => 1, 'name' => ''],
            ]],
            '/project-sites' => ['projects' => [['project' => 'civil-service-reform', 'name' => 'Civil Service Reform']]],
        ]);
        $body = $this->get('/sitemap.xml')->assertOk()->getContent();
        $this->assertStringContainsString('<loc>' . url('/o/170010841-department-of-transportation') . '</loc>', $body);
        $this->assertStringNotContainsString(url('/o/1-') . '<', $body, 'an organization with no name has no page to list');
        $this->assertStringContainsString('<loc>' . url('/sites/civil-service-reform') . '</loc>', $body);
    }

    public function test_it_lists_every_title_s_overview_and_leaves_them_out_when_the_api_cannot_answer(): void
    {
        // Jobs is 55% of readers' time (GA, 2026-11-19 to 11-30) and no title page was listed.
        $this->api(['/get/titles/analysis' => ['available' => true, 'rows' => [
            ['title_code' => '70210', 'title' => 'POLICE OFFICER'], ['title_code' => '3008G', 'title' => 'A'],
            ['title_code' => '../x', 'title' => 'not a code'],
        ]]]);
        $body = $this->get('/sitemap.xml')->assertOk()->getContent();
        $this->assertStringContainsString('<loc>' . url('/t/70210/overview') . '</loc>', $body, 'the page itself: /t/{code} only redirects');
        $this->assertStringContainsString('<loc>' . url('/t/3008G/overview') . '</loc>', $body);
        $this->assertStringNotContainsString('../x', $body);

        Cache::flush();
        $this->api(['/get/titles/analysis' => ['available' => false]]);
        $body = $this->get('/sitemap.xml')->assertOk()->getContent();
        $this->assertStringNotContainsString(url('/t/70210'), $body);
        $this->assertStringContainsString('<loc>' . url('/titles') . '</loc>', $body, 'the rest of the sitemap stands');
    }

    public function test_it_lists_only_the_largest_registered_contracts_capped_and_asks_for_no_more(): void
    {
        // Owner, 2026-12-02: a very conservative limit (contract pages share record_render's cap of 8).
        $log = null;
        $rows = array_map(fn ($i) => ['ctr_id' => (string) (5000000 + $i), 'current_amount' => 1e9 - $i], range(1, Sitemap::CONTRACTS_MAX + 5));
        $rows[] = ['ctr_id' => '../x'];
        $this->files[] = $log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->files[] = $r = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode(['/oce/contracts' => ['data' => $rows, 'total' => 41105]]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $body = $this->get('/sitemap.xml')->assertOk()->getContent();
        $this->assertSame(Sitemap::CONTRACTS_MAX, substr_count($body, '<loc>' . url('/procurement/contract') . '/'), 'never more than the cap');
        $this->assertStringContainsString('<loc>' . url('/procurement/contract/5000001') . '</loc>', $body);
        $this->assertStringNotContainsString('../x', $body);
        $this->assertLessThanOrEqual(500, Sitemap::CONTRACTS_MAX, 'raise it only after a week of record_render 429s');
        $calls = array_values(array_filter(array_map(fn ($l) => json_decode($l, true)['uri'] ?? '', file($log)), fn ($u) => str_starts_with($u, '/oce/contracts')));
        parse_str(parse_url($calls[0], PHP_URL_QUERY), $q);
        $this->assertSame(['status' => 'Registered', 'sort' => 'amount', 'order' => 'desc', 'limit' => (string) Sitemap::CONTRACTS_MAX, 'page' => '1'], $q);
        $this->assertStringNotContainsString('<loc>' . url('/procurement/vendor') . '/', $body, 'no vendor pages yet');
    }

    public function test_robots_names_only_this_sitemap(): void
    {
        $robots = file_get_contents(public_path('robots.txt'));
        preg_match_all('/^Sitemap:\s*(\S+)/mi', $robots, $m);
        $this->assertSame(['https://databook.nyc/sitemap.xml'], $m[1]);
    }
}
