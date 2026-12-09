<?php

namespace Tests\Feature;

use App\Http\Controllers\ProjectSite;
use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A project's news on its Home and News page (ProjectSite::newsFor; review of #1646, 2026-12-07): an anonymous read
 * is cached NEWS_TTL seconds, so every Home view does not run the api's 90-day read; a failed read is never stored,
 * so it is never served as news and the next view asks again.
 */
class ProjectNewsCacheTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => false, 'cache.default' => 'array', 'apis.fapi_entry' => 'http://127.0.0.1:1']);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        self::stopStubApi($this->server);
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes): string
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        self::stopStubApi($this->server);
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        return $log;
    }

    private static function newsCalls(string $log): int
    {
        return count(array_filter(file($log, FILE_IGNORE_NEW_LINES) ?: [],
            fn ($l) => str_contains((string) (json_decode($l, true)['uri'] ?? ''), '/news')));
    }

    public function test_an_anonymous_read_is_cached_and_a_failure_is_never_stored(): void
    {
        $site = ['name' => 'Civil Service Reform'];
        // The api failing: no answer, nothing stored, and the next view asks again.
        $log = $this->api(['/project-sites/civil-service-reform/news' => ['__status' => 503, '__body' => ['detail' => 'down']]]);
        $this->assertNull(ProjectSite::newsFor($site, 'civil-service-reform'));
        $first = self::newsCalls($log);
        $this->assertGreaterThan(0, $first);
        $this->assertNull(ProjectSite::newsFor($site, 'civil-service-reform'));
        $this->assertGreaterThan($first, self::newsCalls($log), 'a failure is not cached: the next view asks the api again');

        // The api answering: one read serves the next views.
        $log = $this->api(['/project-sites/civil-service-reform/news' => ['items' => [], 'total' => 0, 'page' => 1, 'pages' => 1, 'days' => 90]]);
        $this->assertSame([], ProjectSite::newsFor($site, 'civil-service-reform')['items']);
        $this->assertSame([], ProjectSite::newsFor($site, 'civil-service-reform')['items']);
        $this->assertSame(1, self::newsCalls($log), 'a valid answer is kept: the second view reads the cache');
        $this->assertSame(300, ProjectSite::NEWS_TTL);
    }
}
