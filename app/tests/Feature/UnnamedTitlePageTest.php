<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A title code the City's civil service titles dataset omits still has a page
 * (Titles::rollupRow). Measured 2026-10-26: 782 such codes in the title rollup, the
 * Transit Authority's and CUNY's, up to 4,731 people each (00609); the /titles
 * explorer links every one as "Unnamed in City data", and every page 404ed.
 */
class UnnamedTitlePageTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    /** /get/titles/00609/profile as prod answered it on 2026-10-26 (tests/stubs). */
    private static function profile(): array
    {
        return json_decode(file_get_contents(base_path('tests/stubs/title-00609-profile.json')), true);
    }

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

    /** A stub api answering $routes by path prefix (the longest wins). */
    private function api(array $routes): void
    {
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(): array
    {
        return array_map(fn ($l) => json_decode($l, true)['uri'],
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    public function test_a_code_the_city_omits_renders_from_the_rollup_and_says_why_it_has_no_rate(): void
    {
        $this->api(['/get/titles/00609' => ['rows' => []], '/get/titles/00609/profile' => self::profile()]);
        $page = $this->get('/t/00609/overview')->assertOk();
        $page->assertSee('Title 00609');
        $page->assertSee('Not in the City’s civil service titles dataset', false);
        $page->assertSee('Metropolitan Transportation Authority', false);
        $page->assertDontSee('Minimum Salary Rate');
        // The rollup's own figures render: the Overview reads the same profile.
        $page->assertSee('4,731');
    }

    public function test_a_name_from_another_city_source_is_used_when_the_rollup_has_one(): void
    {
        $profile = self::profile();
        $profile['summary']['title'] = 'TRACK WORKER';
        $this->api(['/get/titles/00609' => ['rows' => []], '/get/titles/00609/profile' => $profile]);
        $html = $this->get('/t/00609/overview')->assertOk()->assertSee('TRACK WORKER')->getContent();
        // The page is named by the source's name, never the "Title 00609" fallback; the <title> says
        // "TRACK WORKER · Title 00609" (the code, as every title tab says it), so read the body only.
        $this->assertStringContainsString('<title>TRACK WORKER · Title 00609 · Databook NYC</title>', $html);
        $this->assertStringNotContainsString('Title 00609', substr($html, (int) strpos($html, '</head>')));
    }

    public function test_a_code_neither_source_knows_is_still_a_404(): void
    {
        $this->api(['/get/titles/99999' => ['rows' => []],
            '/get/titles/99999/profile' => ['available' => false, 'title_code' => '99999', 'summary' => null,
                'agencies' => [], 'spec' => null, 'promotes_to' => [], 'promotes_from' => []]]);
        $this->get('/t/99999/overview')->assertNotFound();
    }

    public function test_a_failed_titles_call_is_never_read_as_a_code_the_city_omits(): void
    {
        // The titles call fails (no `rows`): the page must not render as "not in the City's
        // dataset" from the rollup. It 404s as before, without asking the rollup.
        $this->api(['/get/titles/70112' => ['__status' => 500, '__body' => ['detail' => 'boom']],
            '/get/titles/70112/profile' => self::profile()]);
        $this->get('/t/70112/overview')->assertNotFound();
        $this->assertNotContains('/get/titles/70112/profile', array_map(fn ($u) => parse_url($u, PHP_URL_PATH), $this->calls()));
    }
}
