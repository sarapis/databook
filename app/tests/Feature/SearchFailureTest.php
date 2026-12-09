<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * Review M11 (owner, 2026-11-15): a failed search is not "No results". The api answers a search
 * whose queries failed with nothing found as a 503 (`incomplete`, no groups) and a partial one as a
 * 200 `incomplete` (api/tests/test_search_failures.py); an api that does not answer is reqOCE's
 * false. /search says which, and neither it nor /search/suggest is kept (`no-store`).
 */
class SearchFailureTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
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
        $rt = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($rt, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $rt]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private const GROUP = ['type' => 'organizations', 'label' => 'Organizations', 'count' => 1,
        'results' => [['title' => 'Department of Health', 'url' => '/o/1-department-of-health', 'meta' => 'City Agency']]];

    public function test_a_failed_search_says_it_could_not_run_not_no_results(): void
    {
        $this->api(['/get/search' => ['__status' => 503, '__body' =>
            ['query' => 'garcia', 'total' => 0, 'groups' => [], 'exact' => [], 'incomplete' => true]]]);
        $r = $this->get('/search?q=garcia');
        $r->assertOk();
        $r->assertSee('Search could not run just now');
        $r->assertDontSee('No results for');
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
    }

    public function test_an_api_that_does_not_answer_is_not_no_results(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        $r = $this->get('/search?q=garcia');
        $r->assertOk();
        $r->assertSee('Search could not run just now');
        $r->assertDontSee('No results for');
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
    }

    public function test_a_partial_search_shows_its_results_and_says_some_may_be_missing(): void
    {
        $this->api(['/get/search' => ['query' => 'health', 'total' => 1, 'groups' => [self::GROUP],
            'exact' => [], 'incomplete' => true]]);
        $r = $this->get('/search?q=health');
        $r->assertOk();
        $r->assertSee('Department of Health');
        $r->assertSee('could not be searched just now');
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
    }

    public function test_an_answered_search_has_no_warning(): void
    {
        $this->api(['/get/search' => ['query' => 'health', 'total' => 1, 'groups' => [self::GROUP],
            'exact' => [], 'incomplete' => false]]);
        $r = $this->get('/search?q=health');
        $r->assertOk();
        $r->assertSee('Department of Health');
        $r->assertDontSee('could not be searched just now');
        $r->assertDontSee('Search could not run just now');
        $this->assertStringNotContainsString('no-store', (string) $r->headers->get('Cache-Control'));
    }

    public function test_no_matches_is_still_no_results(): void
    {
        $this->api(['/get/search' => ['query' => 'zzqx', 'total' => 0, 'groups' => [], 'exact' => [],
            'incomplete' => false]]);
        $r = $this->get('/search?q=zzqx');
        $r->assertOk();
        $r->assertSee('No results for');
        $r->assertDontSee('Search could not run just now');
    }

    public function test_a_failed_typeahead_is_not_kept_by_the_browser(): void
    {
        $this->api(['/get/search/suggest' => ['__status' => 503, '__body' =>
            ['query' => 'garcia', 'suggestions' => [], 'incomplete' => true]]]);
        $r = $this->get('/search/suggest?q=garcia');
        $r->assertOk();
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
    }

    public function test_an_answered_typeahead_is_kept_thirty_seconds(): void
    {
        $this->api(['/get/search/suggest' => ['query' => 'health', 'suggestions' => [], 'incomplete' => false]]);
        $r = $this->get('/search/suggest?q=health');
        $this->assertStringContainsString('max-age=30', $r->headers->get('Cache-Control'));
    }
}
