<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A school code no longer in the school register keeps a page that says so (owner, 2026-11-30): 410 with the
 * school's last name, DBN and the last list it was on, never a 404. Only a code Databook never listed is a 404.
 * (api modules/schoolregister `former`, /get/schools/former/{code}.)
 */
class SchoolFormerPageTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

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
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->files[] = $log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->files[] = $r = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    public function test_a_school_closed_in_the_2019_list_says_so_with_410(): void
    {
        $this->api([
            '/get/schools/K019' => ['rows' => []],
            '/get/schools/former/K019' => ['rows' => [['location_code' => 'K019', 'dbn' => '14K019',
                'name' => 'P.S. 019 Roberto Clemente', 'last_listed' => '2019-20', 'source' => 'locations_2019',
                'status_2019' => 'Closed']]],
        ]);
        $r = $this->get('/s/K019-ps-019-roberto-clemente/enrollment');
        $r->assertStatus(410);
        $r->assertSee('P.S. 019 Roberto Clemente');
        $r->assertSee('No longer listed');
        $r->assertSee('14K019');
        $r->assertSee("recorded this school as closed", false);
    }

    public function test_a_school_that_left_a_later_register_is_not_called_closed(): void
    {
        $this->api([
            '/get/schools/M999' => ['rows' => []],
            '/get/schools/former/M999' => ['rows' => [['location_code' => 'M999', 'dbn' => '02M999',
                'name' => 'Example School', 'last_listed' => '2024-25', 'source' => 'register', 'status_2019' => null]]],
        ]);
        $body = $this->get('/s/M999-example-school/enrollment')->assertStatus(410)->getContent();
        $this->assertStringContainsString('2024-25', $body);
        $this->assertStringNotContainsString('as closed', $body);
    }

    public function test_a_code_databook_never_listed_is_a_404(): void
    {
        $this->api([
            '/get/schools/Z000' => ['rows' => []],
            '/get/schools/former/Z000' => ['rows' => []],
        ]);
        $this->get('/s/Z000-nothing/enrollment')->assertNotFound();
    }
}
