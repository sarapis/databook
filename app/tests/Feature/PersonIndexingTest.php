<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * Search engines list only public people (owner, 2026-12-04): the Green Book and elected
 * officials, both read from the data. The api decides (modules/personindex → `db-indexable`);
 * the page only obeys. Everyone else is noindex, with a generic title and description, so a
 * name search does not turn up their pay.
 */
class PersonIndexingTest extends TestCase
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

    private function api(array $routes): void
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private static function payroll(string $title, ?bool $indexable): array
    {
        // /get/people/pr716080476 as prod answered it on 2026-12-04, its title swapped per test.
        $row = ['Fiscal Year' => '2026', 'Payroll Number' => '2', 'Agency Name' => '', 'Last Name' => 'ADAMS',
                'First Name' => 'ERIC', 'Mid Init' => 'L', 'Agency Start Date' => '01/01/2022',
                'Work Location Borough' => 'MANHATTAN', 'Title Description' => $title,
                'Leave Status as of June 30' => 'CEASED', 'Base Salary' => '258750.00', 'Pay Basis' => 'per Annum',
                'Regular Hours' => '1001', 'Regular Gross Paid' => '141922.35', 'OT Hours' => '0',
                'Total OT Paid' => '0.00', 'Total Other Pay' => '0.00',
                'wegov-org-name' => "Mayor's Office", 'wegov-org-id' => '170010002'];
        if ($indexable !== null)
            $row['db-indexable'] = $indexable;
        return ['rows' => [$row]];
    }

    private function headOf(string $html): string
    {
        return substr($html, 0, (int) strpos($html, '</head>'));
    }

    public function test_an_elected_official_is_indexed_and_named(): void
    {
        $this->api(['/get/people/pr716080476' => self::payroll('MAYOR', true), '/get/datasets/profile' => ['rows' => []]]);
        $head = $this->headOf($this->get('/people/pr716080476-eric-l-adams')->assertOk()->getContent());
        $this->assertStringNotContainsString('noindex', $head);
        $this->assertStringContainsString('<title>ERIC L ADAMS · MAYOR · Databook NYC</title>', $head);
        $this->assertMatchesRegularExpression('#<meta name="description" content="ERIC L ADAMS, MAYOR at Mayor&\#039;s Office#', $head);
        $this->assertStringContainsString('"@type":"Person","name":"ERIC L ADAMS"', $head);
    }

    public function test_anyone_else_is_noindex_with_a_generic_title_and_no_name_in_the_head(): void
    {
        foreach ([false, null] as $flag) {   // null: an api that has not said is treated as private
            Cache::flush();
            $this->api(['/get/people/pr716080476' => self::payroll('CLERICAL ASSOCIATE', $flag), '/get/datasets/profile' => ['rows' => []]]);
            $head = $this->headOf($this->get('/people/pr716080476-eric-l-adams')->assertOk()->getContent());
            $this->assertStringContainsString('<meta name="robots" content="noindex,follow">', $head);
            $this->assertStringContainsString('<title>People · Databook NYC</title>', $head);
            $this->assertStringNotContainsString('ADAMS', $head, 'no name in the title, description, share card or JSON-LD');
            proc_terminate($this->server); proc_close($this->server); $this->server = null;
        }
    }

    public function test_a_name_search_results_page_is_never_indexed(): void
    {
        $this->assertStringContainsString('<meta name="robots" content="noindex,follow">',
            $this->headOf($this->get('/people/search/adams/all')->assertOk()->getContent()));
    }
}
