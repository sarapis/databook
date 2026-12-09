<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The Positions and Employees tabs' visuals (2026-10-26, the title page redesign): drawn on
 * the server from /positions-history and /pay-spread, failures said, hourly or daily rates
 * never on the yearly axis. Figures are Sanitation Worker's (70112) on prod.
 */
class TitleTabVisualsTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array']);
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

    private function page(string $tab, array $routes): string
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes + [
            '/get/titles/70112' => ['rows' => [['Title Code' => '70112', 'Title Description' => 'SANITATION WORKER', 'Standard Hours' => '40.00',
                'Assignment Level' => '00', 'Minimum Salary Rate' => '47752.00', 'Maximum Salary Rate' => '95316.00',
                'wegov-org-name' => null, 'wegov-org-id' => null]]],
            '/get/titles/70112/profile' => ['available' => true, 'summary' => null],
        ]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        return $this->get("/t/70112/$tab")->assertOk()->getContent();
    }

    private static function text(string $html): string
    {
        $html = preg_replace('#<(style|script)\b.*?</\1>#s', '', $html);
        return trim(preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags($html))));
    }

    public function test_the_positions_tab_draws_every_publication_and_where_the_newest_sit(): void
    {
        $html = $this->page('positions', ['/get/titles/70112/positions-history' => ['available' => true, 'title_code' => '70112',
            'publications' => [['publication' => '20200630', 'positions' => 6637, 'mean' => 67523],
                               ['publication' => '20260217', 'positions' => 7198, 'mean' => 74128],
                               ['publication' => '20260512', 'positions' => 6970, 'mean' => 79187]],
            'newest' => ['publication' => '20260512', 'rows' => [
                ['agency' => 'DEPARTMENT OF SANITATION', 'ua_code' => '102', 'ua_name' => 'CLEANING & COLLECTION', 'positions' => 6606, 'min' => 47752, 'mean' => 79051, 'max' => 95316, 'org_id' => 170010827, 'org_name' => 'Department of Sanitation'],
                ['agency' => 'DEPARTMENT OF SANITATION', 'ua_code' => '103', 'ua_name' => 'WASTE DISPOSAL', 'positions' => 264, 'min' => 47752, 'mean' => 84071, 'max' => 95316, 'org_id' => 170010827, 'org_name' => 'Department of Sanitation'],
                ['agency' => 'DEPARTMENT OF SANITATION', 'ua_code' => '101', 'ua_name' => 'EXECUTIVE ADMINISTRATIVE', 'positions' => 100, 'min' => 52332, 'mean' => 75267, 'max' => 95316, 'org_id' => 170010827, 'org_name' => 'Department of Sanitation']]]]]);
        $t = self::text($html);
        $this->assertStringContainsString('6,637 on June 30, 2020, 6,970 on May 12, 2026; the most was 7,198. 3 publications.', $t);
        $this->assertStringContainsString('$67,523 on June 30, 2020, $79,187 on May 12, 2026', $t);
        $this->assertStringContainsString('Where the positions sit, May 12, 2026', $t);
        // The units' positions-weighted mean is the rollup's positions_mean ($79,187).
        $this->assertMatchesRegularExpression('/Total\s*6,970\s*\$79,187/', $t);
        // The share of all positions is written beside each bar; the bar is drawn against the
        // largest unit, so it is never a sliver (owner, 2026-11-17).
        $this->assertStringContainsString('94.8%</span>', $html, 'the unit\'s share is not written');
        $this->assertStringContainsString('style="width: 80%"', $html, 'the largest unit\'s bar is not the longest');
    }

    public function test_the_employees_tab_draws_people_by_year_and_bands_only_yearly_rates(): void
    {
        $bands = [];
        foreach ([665, 1107, 716, 772, 0, 0, 0, 1, 0, 0, 0, 4392] as $i => $n)
            $bands[] = ['from' => 44821 + $i * 3939, 'to' => 44821 + ($i + 1) * 3939, 'people' => $n];
        $html = $this->page('employees', [
            '/get/titles/70112/stats-civillist_salaries_by_year' => ['rows' => [['year' => '2014', 'employees' => 6361], ['year' => '2025', 'employees' => 7653]]],
            '/get/titles/70112/pay-spread' => ['available' => true, 'year' => '2025', 'people' => 7655,
                'yearly' => ['count' => 7653, 'min' => 44821, 'max' => 92093, 'median' => 92093, 'at_max' => 4392],
                'other' => ['count' => 2, 'min' => 17, 'max' => 18, 'median' => 18], 'bands' => $bands]]);
        $t = self::text($html);
        $this->assertStringContainsString('6,361 in 2014, 7,653 in 2025.', $t);
        $this->assertStringContainsString('7,653 on a yearly rate, median $92,093; 4,392 (57%) at $92,093, the highest on the list.', $t);
        $this->assertStringContainsString('2 people are on an hourly or daily rate: $17.00–$18.00', $t);
        $this->assertSame(12, substr_count(explode('db-title-bands-axis', explode('class="db-title-bands"', $html)[1])[0], '<span'));
        $this->assertStringNotContainsString('salariesChart', $html, 'the old Chart.js card is back');
    }

    public function test_failed_calls_are_said_and_draw_nothing(): void
    {
        $html = $this->page('positions', ['/get/titles/70112/positions-history' => ['__status' => 500, '__body' => ['detail' => 'boom']]]);
        $this->assertStringContainsString('could not be loaded just now; the table below still lists them', $html);
        $this->assertStringNotContainsString('Where the positions sit', $html);
    }

    public function test_a_failed_pay_spread_is_said(): void
    {
        $html = $this->page('employees', ['/get/titles/70112/pay-spread' => ['__status' => 500, '__body' => ['detail' => 'boom']]]);
        $this->assertStringContainsString('pay spread could not be loaded just now', $html);
    }

    public function test_a_title_nobody_holds_draws_no_pay_spread(): void
    {
        $html = $this->page('employees', ['/get/titles/70112/pay-spread' => ['available' => true, 'year' => '2025', 'people' => 0,
            'yearly' => ['count' => 0], 'other' => ['count' => 0], 'bands' => []]]);
        $this->assertStringNotContainsString('What they are paid', $html);
        $this->assertStringNotContainsString('could not be loaded', $html);
    }
}
