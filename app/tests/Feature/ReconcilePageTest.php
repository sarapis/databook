<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * What doesn't reconcile, /sites/digital-services/reconcile (owner, 2026-10-16): master
 * agreements whose City records disagree. Two City figures side by side, Calculated.
 */
class ReconcilePageTest extends TestCase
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

    private function tmp(string $prefix, ?string $content = null): string
    {
        $f = tempnam(sys_get_temp_dir(), $prefix);
        if ($content !== null)
            file_put_contents($f, $content);
        return $this->files[] = $f;
    }

    private function api(array $routes): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'), 'API_RECORDER_STATUS' => '200',
                'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    public function test_only_spending_with_no_order_is_listed_and_requirements_estimates_never_are(): void
    {
        $this->api(['/oce/licenses/reconcile' => ['available' => true, 'masters_checked' => 1157,
            'counts' => ['no_orders' => 1],
            'partly_traced' => ['count' => 56, 'gap' => 2889357069.96, 'threshold_pct' => 80],
            'as_of' => ['checkbook_from' => '2026-10-18', 'checkbook_to' => '2026-10-18',
                        'orders_lake' => '2026-10-15', 'orders_computed' => '2026-10-18'],
            'items' => [
                ['kind' => 'no_orders', 'contract_id' => 'MMA1-017-20228806189', 'normalized_contract_id' => 'MMA101720228806189',
                 'vendor_name' => 'Dataminr, Inc.', 'agency' => 'NYPD', 'cb_spent' => 786225.0]]]]);
        $page = $this->get('/sites/digital-services/reconcile')->assertOk();
        $page->assertSee("What doesn't reconcile", false)
             ->assertSee('/sites/digital-services/master-agreements/MMA101720228806189', false)
             // Audit M8: every registered master on the list, not the Products page's 346.
             ->assertSee('Checked: all 1,157 registered technology master agreements', false)
             ->assertSee('56 more agreements have orders traced whose City payments account for less than 80%', false)
             // Audit M9: the figures' dates.
             ->assertSee("Checkbook NYC's figures as checked on October 18, 2026.")
             ->assertSee('City payment records as of October 15, 2026, summed October 18, 2026.', false)
             ->assertSee('an estimate of need, not a cap')
             ->assertDontSee('Spent more than the registered amount');
    }

    public function test_an_empty_list_says_what_nothing_means(): void
    {
        $this->api(['/oce/licenses/reconcile' => ['available' => true, 'masters_checked' => 346, 'counts' => [], 'items' => []]]);
        $this->get('/sites/digital-services/reconcile')->assertOk()
             ->assertSee('Nothing to list right now', false)
             ->assertSee('has at least one order traced to it', false)
             ->assertDontSee('more agreements have orders traced', false);
    }

    public function test_an_unavailable_comparison_says_so_and_lists_nothing(): void
    {
        $this->api(['/oce/licenses/reconcile' => ['available' => false, 'reason' => 'the master-order map has not loaded']]);
        $this->get('/sites/digital-services/reconcile')->assertOk()
             ->assertSee('This comparison is not available right now.')
             ->assertDontSee('Spending with no orders traced to it');
    }
}
