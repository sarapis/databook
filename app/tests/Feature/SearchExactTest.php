<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * /search with a contract number, PIN or title code (2026-10-27): one exact page, and the
 * search goes straight to it; none, or several, and the results page renders as before.
 */
class SearchExactTest extends TestCase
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

    public function test_one_exact_page_is_a_redirect(): void
    {
        $this->api(['/get/search' => ['query' => 'CT182620228805328', 'total' => 0, 'groups' => [],
            'exact' => [['url' => '/procurement/contract/5604827', 'title' => 'Shelter services']]]]);
        $this->get('/search?q=CT182620228805328')->assertRedirect('/procurement/contract/5604827');
    }

    public function test_no_exact_page_or_an_outside_url_renders_the_results(): void
    {
        $this->api(['/get/search' => ['query' => 'health', 'total' => 0, 'groups' => [],
            'exact' => [['url' => 'https://example.com/x', 'title' => 'Elsewhere']]]]);
        $this->get('/search?q=health')->assertOk();
    }
}
