<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The home page never waits on a slow api or CMS (2026-10-04: a white page
 * while the api warmed after a restart). App\Custom\LastGood: fresh for a
 * while, a 1.5s limit (the two api calls in parallel), then the last good
 * payload; with none kept, the failure is cached for a minute.
 */
class HomeFallbackTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    private const CAPITAL = ['available' => true, 'in_current_plan' => 12929, 'projects' => 17024,
        'money' => ['measures' => [['key' => 'planned_usd', 'value' => 201600000000]]]];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array',
            // The articles come from the CMS: nothing listens here, so they fail at once.
            'services.payload.url' => 'http://127.0.0.1:1']);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        $this->stop();
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function stop(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
            $this->server = null;
        }
    }

    /** A stub api answering $routes by path prefix, after $delayMs. */
    private function api(array $routes, int $delayMs = 0): void
    {
        $this->stop();
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r,
                'API_RECORDER_DELAY_MS' => (string) $delayMs];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(): array
    {
        return array_map(fn ($l) => json_decode($l, true)['uri'],
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    /** GET / and how long it took, in seconds. */
    private function home(): array
    {
        $t = microtime(true);
        $page = $this->get('/')->assertOk();
        return [$page, microtime(true) - $t];
    }

    public function test_a_quick_api_is_used_and_then_cached(): void
    {
        $this->api(['/get/capital/overview' => self::CAPITAL, '/pipeline/globstats' => ['x' => 1]]);
        [$page] = $this->home();
        $page->assertSee('12,929')->assertSee('$201.60B');   // App\Custom\Money::short, the one spelling
        $calls = $this->calls();
        sort($calls);                                           // made in parallel
        $this->assertSame(['/get/capital/overview', '/get/exams/now', '/oce/city-news', '/pipeline/globstats'], $calls,
            'four calls, together: the unused /get/capitalprojects/dates call is gone; the exams band (2026-10-27) and News from the City (2026-12-07) joined');
        $this->home();
        $this->assertCount(4, $this->calls(), 'within 10 minutes the home page makes no api call');
    }

    /** News from the City (docs/PROJECT-NEWS-PLAN.md §7): the api's rows as they come, and nothing when it has none. */
    private function cityNews(string $today): array
    {
        return ['today' => $today, 'days' => 14,
            'groups' => [['key' => 'mayor', 'label' => 'Mayor', 'count' => 1], ['key' => 'agencies', 'label' => 'Agencies', 'count' => 0]],
            'items' => [['title' => 'Mayor Announces Bike Lanes', 'url' => 'https://www.nyc.gov/x', 'date' => $today, 'summary' => null,
                'publisher' => 'Office of the Mayor', 'org_name' => "Mayor's Office", 'org_id' => 170010002, 'group' => 'mayor',
                'source' => 'mayor', 'also' => ['New York City Department of Transportation'], 'all' => true]],
            'week' => ['days' => 7, 'items' => 1, 'newsrooms' => 1, 'of' => 41],
            'meetings' => ['days' => 14, 'count' => 0, 'boards' => 0]];
    }

    public function test_news_from_the_city_prints_the_apis_rows(): void
    {
        $this->api(['/get/capital/overview' => self::CAPITAL, '/oce/city-news' => $this->cityNews(date('Y-m-d'))]);
        [$page] = $this->home();
        $page->assertSee('News from the City')->assertSee('Mayor Announces Bike Lanes')
            ->assertSee('also posted by New York City Department of Transportation')
            ->assertSee('/o/170010002-mayors-office/news', false)
            ->assertDontSee('Agencies <span', false);                  // an empty group gets no chip
    }

    public function test_news_from_the_city_is_left_out_when_the_api_has_none_or_only_old_news(): void
    {
        $this->api(['/get/capital/overview' => self::CAPITAL, '/oce/city-news' => $this->cityNews(date('Y-m-d', strtotime('-5 days')))]);
        [$page] = $this->home();
        $page->assertDontSee('News from the City');
    }

    public function test_the_home_page_leads_with_civil_service_exams(): void
    {
        // owner, 2026-10-27: real readers are civil-service job seekers (Google Analytics).
        \Carbon\Carbon::setTestNow('2026-10-28');
        $this->api(['/get/capital/overview' => self::CAPITAL, '/pipeline/globstats' => ['x' => 1],
            '/get/exams/now' => ['open' => [['title_code' => '53052', 'exam_title' => 'Emergency Medical Specialist Trainee',
                'exam_number' => '7032', 'application_period_start' => '2026-10-07T00:00:00.000',
                'application_period_end_date' => '2026-11-18T00:00:00.000', 'notice' => ['fee_usd' => 68.0]]],
                'ahead' => [['title_code' => '70210', 'exam_title' => 'Police Officer', 'exam_number' => '7300',
                'application_period_start' => '2026-12-02T00:00:00.000', 'application_period_end_date' => '2027-01-06T00:00:00.000']],
                'ahead_total' => 1, 'today' => '2026-10-28']]);
        [$page] = $this->home();
        $html = $page->getContent();
        $band = explode('</section>', explode('class="db-home-cs"', $html)[1])[0];
        $t = preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags($band)));
        $this->assertStringContainsString('Find a title, exam or eligible list', $band);
        $this->assertStringContainsString('Accepting · #7032 Emergency Medical Specialist Trainee Apply by November 18, 2026 · 21 days left · fee $68', $t);
        $this->assertStringContainsString('Opens December 2, 2026 · #7300 Police Officer Applications close January 6, 2027', $t);
        $this->assertStringContainsString('href="' . url('/t/53052') . '"', $band);
        $this->assertLessThan(strpos($html, 'City Briefing'), strpos($html, 'class="db-home-cs"'), 'the band leads the page');
        \Carbon\Carbon::setTestNow();
    }

    public function test_the_exams_fit_one_row_of_four_and_the_fourth_sums_up_the_rest(): void
    {
        // owner, 2026-10-28 (layout A): half the height, so never more than four exam cards.
        \Carbon\Carbon::setTestNow('2026-10-28');
        $w = fn ($n, $t, $s, $e) => ['title_code' => (string) (70000 + $n), 'exam_title' => $t, 'exam_number' => (string) (7000 + $n),
            'application_period_start' => $s . 'T00:00:00.000', 'application_period_end_date' => $e . 'T00:00:00.000'];
        $ahead = [$w(1, 'Police Officer', '2026-11-02', '2026-11-16'), $w(2, 'Cashier', '2026-11-05', '2026-11-25'),
            $w(3, 'Bridge Operator', '2026-11-05', '2026-11-25'), $w(4, 'Administrative Accountant', '2026-11-05', '2026-11-25'),
            $w(5, 'Associate Fingerprint Technician', '2026-11-05', '2026-11-25'), $w(6, 'Addiction Counselor', '2026-11-05', '2026-12-22')];
        $this->api(['/get/capital/overview' => self::CAPITAL, '/pipeline/globstats' => ['x' => 1],
            '/get/exams/now' => ['open' => [$w(31, 'EMT', '2026-10-07', '2026-11-18'), $w(32, 'EMT Trainee', '2026-10-07', '2026-11-18')],
                'ahead' => $ahead, 'ahead_total' => 9, 'today' => '2026-10-28']]);
        $band = explode('</section>', explode('class="db-home-cs"', $this->home()[0]->getContent())[1])[0];
        $t = preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags($band)));
        $this->assertSame(4, substr_count($band, '<a class="db-home-cs-exam'), 'one row of four');
        $this->assertSame(2, substr_count($band, 'is-open"'), 'both accepting exams lead');
        $this->assertStringContainsString('Opens November 2, 2026 · #7001 Police Officer', $t);
        $this->assertStringContainsString('+8 more scheduled Cashier, Bridge Operator, Administrative Accountant…', $t, 'the fourth counts ahead_total, not the payload');
        $this->assertStringContainsString('2 accepting now', $t);
        \Carbon\Carbon::setTestNow();
    }

    public function test_without_the_exams_the_band_keeps_its_search_and_links(): void
    {
        $this->api(['/get/capital/overview' => self::CAPITAL, '/pipeline/globstats' => ['x' => 1]]);
        $band = explode('</section>', explode('class="db-home-cs"', $this->home()[0]->getContent())[1])[0];
        $this->assertStringContainsString('Find a title, exam or eligible list', $band);
        $this->assertStringContainsString('The full exam schedule', $band);
        $this->assertStringContainsString('Where my title leads', $band);
        $this->assertStringNotContainsString('db-home-cs-exam', $band);
    }

    public function test_a_slow_api_serves_the_last_good_payload_without_waiting(): void
    {
        $this->api(['/get/capital/overview' => self::CAPITAL, '/pipeline/globstats' => ['x' => 1]]);
        $this->home();                                         // a good answer is kept
        Cache::forget('lastgood:fresh:home:capital-overview');  // ...and has gone stale
        Cache::forget('lastgood:fresh:home:globstats');
        $this->api(['/get/capital/overview' => self::CAPITAL], 4000);   // the api is warming
        [$page, $took] = $this->home();
        $page->assertSee('12,929');
        $this->assertLessThan(2.5, $took, "one 1.5s limit (the calls run together); took {$took}s");
        [, $again] = $this->home();
        $this->assertLessThan(0.5, $again, 'the next request must not wait on the api again');
    }

    public function test_with_no_last_good_payload_the_page_still_renders_promptly(): void
    {
        $this->api([], 4000);
        [$page, $took] = $this->home();
        $page->assertSee('Projects');
        $this->assertLessThan(2.5, $took, "one 1.5s limit; took {$took}s");
        [, $again] = $this->home();
        $this->assertLessThan(0.5, $again, 'with nothing kept, a failure is cached for a minute');
    }

    // ── the CMS's latest articles (App\Services\PayloadService) ─────────────

    private const POSTS = ['docs' => [['id' => 1, 'slug' => 'kept-article', 'title' => 'A kept article',
        'publishedAt' => '2026-10-01T00:00:00Z', 'meta' => ['description' => 'About the city.']]]];

    public function test_a_slow_cms_serves_the_last_good_articles_without_waiting(): void
    {
        // One stub stands in for both; the api half refuses at once.
        $this->api(['/api/posts' => self::POSTS]);
        config(['services.payload.url' => config('apis.fapi_entry'), 'apis.fapi_entry' => 'http://127.0.0.1:1']);
        $this->home()[0]->assertSee('A kept article');
        Cache::forget('lastgood:fresh:payload:latest:databook:3');      // stale now
        $this->api(['/api/posts' => self::POSTS], 4000);                // the CMS is slow
        config(['services.payload.url' => config('apis.fapi_entry'), 'apis.fapi_entry' => 'http://127.0.0.1:1']);
        [$page, $took] = $this->home();
        $page->assertSee('A kept article');
        $this->assertLessThan(2.5, $took, "the CMS had 1.5s; took {$took}s (it used to be allowed 10s)");
    }

    public function test_a_down_cms_with_nothing_kept_costs_one_short_wait_a_minute(): void
    {
        $this->api([], 4000);
        config(['services.payload.url' => config('apis.fapi_entry'), 'apis.fapi_entry' => 'http://127.0.0.1:1']);
        [, $took] = $this->home();
        $this->assertLessThan(2.5, $took, "took {$took}s");
        [, $again] = $this->home();
        $this->assertLessThan(0.5, $again, 'the failure must be cached briefly, not retried on every request');
    }
}
