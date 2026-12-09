<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A FAILED api call is answered "briefly unavailable" (503, no-store), never as "no data"
 * and never remembered as an answer (review 2026-11-14 M4, L4; App\Custom\Unavailable).
 * An empty ANSWER still renders as empty.
 */
class ApiFailureAnswersTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private string $routes = '';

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
        if ($this->routes && file_exists($this->routes))
            unlink($this->routes);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        if ($this->routes === '') {
            $this->routes = tempnam(sys_get_temp_dir(), 'apiroutes');
            file_put_contents($this->routes, json_encode($routes));
            $port = $this->startStubApi(['API_RECORDER_LOG' => '/dev/null', 'API_RECORDER_ROUTES' => $this->routes]);
            config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        }
        file_put_contents($this->routes, json_encode($routes));   // the stub reads it on every request
    }

    private function assertUnavailable($response): void
    {
        $response->assertStatus(503);
        $this->assertStringContainsString('no-store', (string) $response->headers->get('Cache-Control'));
        $this->assertNotNull($response->headers->get('Retry-After'));
    }

    public function test_the_feeds_are_a_503_when_the_api_is_down_and_empty_when_it_answers_nothing(): void
    {
        foreach (['/notices/events.ics', '/notices/news.rss', '/organizations/170010056/events.ics', '/organizations/170010056/news.rss'] as $feed)
            $this->assertUnavailable($this->get($feed));
        $this->api(['/get/' => ['rows' => []]]);
        $this->get('/notices/news.rss')->assertOk()->assertSee('<rss', false);
        $this->get('/notices/events.ics')->assertOk()->assertSee('BEGIN:VCALENDAR', false);
        $this->get('/organizations/170010056/news.rss')->assertOk()->assertSee('No news found');
        $this->get('/organizations/170010056/events.ics')->assertOk()->assertSee('BEGIN:VCALENDAR', false);
    }

    public function test_the_about_log_and_tables_are_a_503_not_a_500_when_the_api_is_down(): void
    {
        $this->assertUnavailable($this->get('/about/log'));
        $this->assertUnavailable($this->get('/about/tables'));
    }

    public function test_a_failed_procurement_call_is_a_503_and_is_not_remembered_for_a_day(): void
    {
        $org = ['rows' => [['id' => 170010056, 'name' => 'Police Department', 'type' => 'Mayoral Agency', 'description' => '', 'url' => '']]];
        // A body that is not a payload (as a proxy's error page is).
        $this->api(['/get/orgs/profile/' => $org, '/oce/agency/procurement' => 'upstream timed out']);
        $this->assertUnavailable($this->get('/o/170010056-police-department/procurement-highlights'));
        // The api answers; within the retry minute the failure stands, after it the page renders.
        $this->api(['/get/orgs/profile/' => $org, '/oce/agency/procurement' => ['agency' => ['name' => 'Police Department'],
            'stats' => [], 'monthly_activity' => [], 'yearly_spending' => [], 'contracts' => [], 'solicitations' => [], 'vendors' => []]]);
        $this->travel(2)->minutes();
        $this->get('/o/170010056-police-department/procurement-highlights')->assertOk();
    }
}
