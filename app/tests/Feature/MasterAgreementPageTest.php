<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The master agreement page, /sites/digital-services/master-agreements/{id} (2026-10-16):
 * what was bought under one master agreement, by fiscal year, ordering agency and order,
 * from the orders traced to it through Checkbook (api /oce/licenses/master-orders).
 * The payloads are shaped like prod's for Mythics' citywide Oracle master.
 */
class MasterAgreementPageTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    private const ID = 'MA185820171202597';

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

    private static function listRow(array $over = []): array
    {
        return array_merge(['contract_id' => 'MA1-858-20171202597', 'ctr_id' => '', 'kind' => 'MA',
            'vendor_name' => 'MYTHICS LLC', 'vendor_id' => null, 'agency' => 'DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES',
            'org_id' => null, 'title' => 'CITYWIDE ORACLE SOFTWARE AND HARDWARE MAINTENANCE RENEWALS',
            'end_date' => '06/30/2027', 'ceiling' => 87500000.0, 'spent' => 148805532.0, 'source' => 'checkbook'], $over);
    }

    private static function master(array $over = []): array
    {
        return array_merge(['contract_id' => 'MA1-858-20171202597', 'normalized_contract_id' => self::ID,
            'title' => 'CITYWIDE ORACLE SOFTWARE AND HARDWARE MAINTENANCE RENEWALS', 'vendor_name' => 'MYTHICS LLC',
            'vendor_id' => null, 'agency' => 'DEPARTMENT OF CITYWIDE ADMINISTRATIVE SERVICES',
            'start_date' => '07/01/2017', 'end_date' => '06/30/2027', 'authorized_limit' => 87500000.0,
            'limit_source' => 'checkbook', 'source' => 'checkbook', 'family' => 'Oracle Database', 'slug' => 'oracle-database',
            'status' => 'measured', 'paid_orders' => 131200000.0, 'paid_own' => 0.0, 'cb_spent' => 148805532.0,
            'orders_total' => 308,
            'orders' => [['order_id' => 'DO105720220000976', 'agency' => 'Fire Department', 'payee' => 'MYTHICS LLC', 'paid' => 8120167.0],
                         ['order_id' => 'DO112720260000527', 'agency' => 'Financial Information Services Agency', 'payee' => 'MYTHICS INC', 'paid' => 5559697.8]],
            'payees' => [['payee' => 'MYTHICS INC', 'orders' => 200, 'paid' => 103870000.0], ['payee' => 'MYTHICS LLC', 'orders' => 65, 'paid' => 30930000.0]],
            'by_agency' => [['agency' => 'Financial Information Services Agency', 'orders' => 30, 'paid' => 50590000.0],
                            ['agency' => 'Fire Department', 'orders' => 10, 'paid' => 22490000.0]],
            'by_year' => [['fy' => 2025, 'paid' => 12300000.0], ['fy' => 2026, 'paid' => 14100000.0]],
            'contract_type' => 'DOITT-REQUIREMENTSCONTRACT(RC)', 'requirements' => true, 'registered_amount' => 87500000.0], $over);
    }

    public function test_a_traced_master_shows_its_three_figures_years_agencies_and_orders(): void
    {
        $this->api([
            '/oce/licenses/master-orders' => ['available' => true, 'paid_loaded' => true, 'masters' => [self::master()],
                'as_of' => ['checkbook_from' => '2026-10-18', 'checkbook_to' => '2026-10-18',
                            'orders_lake' => '2026-10-15', 'orders_computed' => '2026-10-18']],
            '/oce/digital-reform/masters' => ['available' => true, 'rows' => [self::listRow()]],
        ]);
        $page = $this->get('/sites/digital-services/master-agreements/' . self::ID)->assertOk();
        // Audit M9: both batch figures carry their dates.
        $page->assertSee("Checkbook NYC's figures as checked on October 18, 2026. Payments through orders: City payment records as of October 15, 2026");
        $page->assertSee('Master agreement MA1-858-20171202597')
             ->assertSeeInOrder(['Registered amount', '$87.5M', 'Paid through its orders', '$131.2M',
                                 'Checkbook: spent to date', '$148.8M'])
             ->assertSee('(per Checkbook; PASSPort lists $0)')
             ->assertSee('Measured: its 308 traced orders account for 18% of the $148.8M', false)
             ->assertSee('Financial Information Services Agency')
             ->assertSee('DO105720220000976')
             ->assertSee('The 2 largest of 308 orders.')
             ->assertSeeInOrder(['Who was paid', 'MYTHICS INC', '$103.9M', 'MYTHICS LLC', '$30.9M'])
             ->assertSee('Paid to')
             ->assertSee('"label":"FY2025"', false)
             ->assertSee('Checkbook only')
             ->assertSee('This is a requirements contract: its registered amount is the agency&#039;s estimate of what it will order, not a cap.', false)
             ->assertSee('1.7 times its registered estimate of $87.5M')
             ->assertSee('a requirements contract: an estimate of need, not a cap')
             ->assertSee('/sites/digital-services/products/oracle-database', false);
        // Never a sum of the limit and money paid ($87.5M + $131.2M = $218.7M).
        $page->assertDontSee('$218.7M');
    }

    public function test_a_master_that_is_not_traced_reads_not_tracked_here_never_zero(): void
    {
        $this->api([
            '/oce/licenses/master-orders' => ['available' => true, 'paid_loaded' => true, 'masters' => []],
            '/oce/digital-reform/masters' => ['available' => true, 'rows' => [self::listRow(['source' => 'passport', 'ctr_id' => '123456'])]],
        ]);
        $page = $this->get('/sites/digital-services/master-agreements/' . self::ID)->assertOk();
        $page->assertSee('not tracked here')
             ->assertSee('only the licence agreements on the Products page are traced')
             ->assertSee('/procurement/contract/123456', false)
             ->assertDontSee('Paid by fiscal year');
    }

    public function test_a_partly_traced_master_states_its_gap(): void
    {
        $this->api([
            '/oce/licenses/master-orders' => ['available' => true, 'paid_loaded' => true, 'masters' => [self::master([
                'status' => 'partial', 'paid_orders' => 64540000.0,
                'by_year' => [['fy' => 2026, 'paid' => 64540000.0]]])]],
            '/oce/digital-reform/masters' => ['available' => true, 'rows' => [self::listRow()]],
        ]);
        $this->get('/sites/digital-services/master-agreements/' . self::ID)->assertOk()
             ->assertSee('Partly traced: its orders account for $64.5M of the $148.8M', false)
             ->assertSee('about $84.3M is not yet traced', false);
    }

    public function test_an_unknown_or_non_master_id_is_a_404_and_another_spelling_301s(): void
    {
        $this->api([
            '/oce/licenses/master-orders' => ['available' => true, 'paid_loaded' => true, 'masters' => []],
            '/oce/digital-reform/masters' => ['available' => true, 'rows' => [self::listRow()]],
        ]);
        $this->get('/sites/digital-services/master-agreements/MA199999999999999')->assertNotFound();
        $this->get('/sites/digital-services/master-agreements/CT185820171202597')->assertNotFound();
        $this->get('/sites/digital-services/master-agreements/ma1-858-20171202597')
             ->assertStatus(301)->assertRedirect('/sites/digital-services/master-agreements/' . self::ID);
    }
}
