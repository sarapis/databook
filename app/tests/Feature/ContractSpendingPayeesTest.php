<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A contract page's payee list (/procurement/contract/{id}). Checkbook's sub-vendor rows
 * are payments the PRIME reports passing on out of its own City payments (api
 * modules/spendgrain): the page lists them, labelled, and never as City money.
 *
 * On prod the payee list comes from the precomputed `contract_payees` table, whose rows
 * carried `sub_vendor` ('Yes'/'No') but not `is_sub_vendor`, the only key this view read:
 * every sub-vendor rendered as a "Prime", and every prime as "via N/A" (prod, 2026-10-08).
 */
class ContractSpendingPayeesTest extends TestCase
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

    public function test_a_sub_vendor_row_is_labelled_as_reported_by_the_prime_never_as_city_money(): void
    {
        $this->api([
            '/oce/contract/' => [
                'contract' => ['contract_id' => 'CT1-826-20238805276', 'ctr_id' => '4844730',
                               'contract_title' => 'Gowanus canal', 'vendor_name' => 'GOWANUS CANAL CONSTRUCTORS',
                               'agency' => 'DEPARTMENT OF ENVIRONMENTAL PROTECTION',
                               'award_amount' => 356207424.0, 'current_amount' => 356207424.0,
                               'spend_available' => true, 'spent_to_date' => 299900424.29, 'payment_count' => 83],
                'spend_timeline' => ['labels' => ['2024-06'], 'values' => [299900424.29]],
                // The precomputed shape (contract_payees), as prod served it before this change.
                'spend_vendors' => [
                    ['payee' => 'GOWANUS CANAL CONSTRUCTORS', 'sub_vendor' => 'No', 'prime_vendor' => 'N/A',
                     'spent' => 299900424.29, 'payments' => 83],
                    ['payee' => 'KELLER NORTH AMERICA INC', 'sub_vendor' => 'Yes',
                     'prime_vendor' => 'GOWANUS CANAL CONSTRUCTORS', 'spent' => 67107296.11, 'payments' => 33]],
            ],
            '/oce/digital-reform/review/' => [],
        ]);
        $page = $this->get('/procurement/contract/CT1-826-20238805276')->assertOk();
        $page->assertSeeInOrder(['KELLER NORTH AMERICA INC', 'Sub-vendor', 'reported by GOWANUS CANAL CONSTRUCTORS'])
            ->assertSee("Sub-vendor rows are reported paid to sub-vendors by the prime, included in the prime's payments above.", false)
            ->assertDontSee('via N/A');
        $this->assertSame(1, substr_count($page->getContent(), '>Prime</span>'), 'only the prime is badged Prime');
    }
}
