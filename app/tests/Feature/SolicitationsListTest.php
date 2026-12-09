<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * The public solicitations list (/procurement/solicitations). PASSPort publishes a
 * few rows with no EPIN (4 of 12,397 on prod, 2026-10-08), and the list built every
 * row's link with route('procurement.solicitation'), which throws on an empty EPIN:
 * every page holding such a row was a 500 (seen on prod as ?status=Planned&page=4).
 */
class SolicitationsListTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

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
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function row(string $epin, string $name): array
    {
        return ['EPIN' => $epin, 'Procurement Name' => $name, 'Agency' => 'DEPARTMENT OF FINANCE',
                'RFx Status' => 'Planned', 'Release Date' => '9/1/2026', 'Due Date' => '',
                'Procurement Method' => 'Competitive Sealed Proposal', 'Industry' => 'Goods'];
    }

    public function test_a_row_with_no_epin_renders_unlinked_and_never_takes_the_page_down(): void
    {
        $this->api([
            '/oce/solicitations' => ['data' => [$this->row('83627Y0157', 'SAP maintenance'),
                                                $this->row('', 'A plan PASSPort gave no EPIN'),
                                                $this->row('   ', 'Another, blank')],
                                     'total' => 3, 'page' => 4, 'pages' => 4],
            '/oce/filter-options' => [],
        ]);
        $page = $this->get('/procurement/solicitations?status=Planned&page=4')->assertOk();
        $page->assertSee('href="' . route('procurement.solicitation', ['epin' => '83627Y0157']) . '"', false)
            ->assertSeeInOrder(['A plan PASSPort gave no EPIN', 'Another, blank'])
            ->assertSee('No EPIN');
        $this->assertSame(2, substr_count($page->getContent(), 'No EPIN</span>'), 'each EPIN-less row says so, unlinked');
    }

    public function test_the_spending_explorer_opens_on_the_current_year_and_forwards_an_org(): void
    {
        $this->api([
            '/oce/transactions' => ['data' => [], 'total' => 0, 'total_amount' => 0, 'page' => 1, 'pages' => 1, 'fiscal_years' => [2027, 2026, 2025]],
            '/oce/transactions/facets' => ['agency' => [], 'expense_category' => [], 'industry' => [], 'spending_category' => []],
        ]);
        $this->get('/procurement/transactions/search?agency=Department%20of%20Consumer%20and%20Worker%20Protection&org_id=170010866')->assertOk()
            ->assertSeeInOrder(['<option value="2027"', '<option value="2026"', '<option value="2025"'], false);
        $this->get('/procurement/transactions/search?org_id=1%20OR%201')->assertOk();
        $calls = array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
        $tx = array_values(array_filter($calls, fn ($c) => str_starts_with($c['uri'], '/oce/transactions?')));
        parse_str(parse_url($tx[0]['uri'], PHP_URL_QUERY), $q);
        $this->assertSame('170010866', $q['org_id'] ?? null, 'every Checkbook spelling of the org, not the name alone');
        $this->assertSame((string) \App\Custom\FiscalYear::current(), $q['fiscal_year'] ?? null, 'the current fiscal year, not a literal 2026');
        parse_str(parse_url($tx[1]['uri'], PHP_URL_QUERY), $q2);
        $this->assertArrayNotHasKey('org_id', $q2, 'a non-numeric org_id is dropped');
    }
}
