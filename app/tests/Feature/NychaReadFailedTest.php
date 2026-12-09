<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * Owner, 2026-11-16: on the NYCHA pages, a failed read is not a missing dataset. A dataset that is
 * not ingested yet still reads "not yet available"; a read that FAILED (the api's 503 marked
 * `read_failed`, api/routers/nycha.py `_not_ready`) or an api that did not answer (reqOCE's false)
 * reads "could not be loaded just now". api/tests/test_review_lows_api_routers.py pins the api side.
 */
class NychaReadFailedTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private string $routes = '';

    private const ORG = ['/get/orgs/profile/' => ['rows' => [['id' => 170020034,
        'name' => 'New York City Housing Authority', 'type' => 'Public Authority']]]];
    private const EMPTY_SUMMARY = ['available' => false, 'latest_year' => null, 'totals' => [],
        'by_year' => [], 'by_category' => []];

    protected function setUp(): void
    {
        parent::setUp();
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        if ($this->server)
            self::stopStubApi($this->server);
        if ($this->routes && file_exists($this->routes))
            unlink($this->routes);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->routes = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($this->routes, json_encode(self::ORG + $routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => '/dev/null', 'API_RECORDER_ROUTES' => $this->routes]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    public function test_a_dataset_not_ingested_yet_still_reads_not_yet_available(): void
    {
        $this->api(['/oce/nycha/budget/summary' => self::EMPTY_SUMMARY]);
        $r = $this->get('/o/170020034-nycha/procurement-nycha-budget');
        $r->assertOk();
        $r->assertSee('NYCHA budget data not yet available');
        $r->assertDontSee('could not be loaded');
    }

    public function test_a_failed_read_says_it_could_not_be_loaded(): void
    {
        $this->api(['/oce/nycha/budget/summary' => ['__status' => 503,
            '__body' => self::EMPTY_SUMMARY + ['read_failed' => true]]]);
        $r = $this->get('/o/170020034-nycha/procurement-nycha-budget');
        $r->assertOk();
        $r->assertSee('NYCHA budget data could not be loaded just now');
        $r->assertDontSee('not yet available');
    }

    public function test_an_api_that_does_not_answer_says_it_could_not_be_loaded(): void
    {
        // No route for the summary: the stub answers `{}`, which reqOCE's caller reads as a failure.
        $this->api([]);
        $r = $this->get('/o/170020034-nycha/procurement-nycha-spending');
        $r->assertOk();
        $r->assertSee('NYCHA spending data could not be loaded just now');
    }

    /** Review 2026-11-20 M11: an api error body (`{"detail": …}`) is truthy; it is a failed read, not "not there". */
    public function test_an_api_error_body_is_a_failed_read_not_a_missing_dataset(): void
    {
        $this->api(['/oce/nycha/contracts/summary' => ['__status' => 500, '__body' => ['detail' => 'boom']]]);
        $r = $this->get('/o/170020034-nycha/procurement-nycha-contracts');
        $r->assertOk();
        $r->assertSee('NYCHA contract data could not be loaded just now');
        $r->assertDontSee('not yet available');
    }

    /** Review 2026-11-20 M11: a list that failed is not "No contracts match your filters". */
    public function test_a_failed_list_says_it_could_not_be_loaded_not_that_nothing_matched(): void
    {
        $this->api([
            '/oce/nycha/contracts/summary' => ['available' => true, 'totals' => [], 'by_year' => [], 'top_vendors' => []],
            '/oce/nycha/contracts' => ['__status' => 503, '__body' => ['available' => false, 'read_failed' => true,
                'data' => [], 'total' => 0, 'page' => 1, 'pages' => 1]],
        ]);
        $r = $this->get('/o/170020034-nycha/procurement-nycha-contracts');
        $r->assertOk();
        $r->assertSee('The contracts could not be loaded just now');
        $r->assertDontSee('No contracts match your filters');
    }

    /** Review 2026-11-20 M11: a contract in a lake that failed to read is not a 404. */
    public function test_a_contract_that_could_not_be_read_is_a_503_not_a_404(): void
    {
        $this->api(['/oce/nycha/contract' => ['__status' => 503, '__body' => ['available' => false, 'read_failed' => true]]]);
        $this->get('/o/170020034-nycha/procurement-nycha-contract?id=C1')->assertStatus(503);
    }

    public function test_each_card_on_the_procurement_tab_says_which(): void
    {
        $this->api([
            '/oce/nycha/budget/summary' => self::EMPTY_SUMMARY,
            '/oce/nycha/revenue/summary' => ['__status' => 503, '__body' => self::EMPTY_SUMMARY + ['read_failed' => true]],
            '/oce/nycha/contracts/summary' => self::EMPTY_SUMMARY,
            '/oce/nycha/spending/summary' => self::EMPTY_SUMMARY,
        ]);
        $html = $this->get('/o/170020034-nycha/procurement-highlights')->getContent();
        // Budget, contracts and spending, plus the Council Discretionary card (no council data stubbed).
        $this->assertSame(4, substr_count($html, '>not yet available<'));
        $this->assertSame(1, substr_count($html, '>could not be loaded just now<'));
    }
}
