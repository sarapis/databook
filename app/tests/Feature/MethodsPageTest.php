<?php

namespace Tests\Feature;

use App\Custom\MethodsCatalog;
use App\Custom\SiteNav;
use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * Sources and methods (/about/methods, owner 2026-10-27; the launch on the new design waits
 * for it). The words are App\Custom\MethodsCatalog; every date and dataset id is read live.
 */
class MethodsPageTest extends TestCase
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

    public function test_every_data_section_of_the_site_has_its_methods(): void
    {
        $keys = array_keys(MethodsCatalog::SECTIONS);
        foreach (SiteNav::dataSections() as $d)
            $this->assertContains($d[0], $keys, "the {$d[1]} section has no entry on Sources and methods");
        foreach (MethodsCatalog::SECTIONS as $key => $s) {
            $this->assertNotEmpty($s['title'] ?? '', $key);
            $this->assertNotEmpty($s['summary'] ?? '', $key);
            $this->assertNotEmpty($s['refresh'] ?? '', "$key: how it is refreshed");
            $this->assertNotEmpty(($s['tables'] ?? []) + ($s['files'] ?? []), "$key: the data it reads");
            foreach ($s['files'] ?? [] as $k => $f)
                $this->assertNotEmpty($f['name'] ?? '', "$key/$k") || $this->assertNotEmpty($f['publisher'] ?? '', "$key/$k");
        }
    }

    public function test_it_renders_every_section_when_the_api_cannot_answer(): void
    {
        $body = $this->get('/about/methods')->assertOk()->getContent();
        $this->assertStringContainsString('<title>Sources and methods · Databook NYC</title>', $body);
        foreach (MethodsCatalog::SECTIONS as $key => $s)
            $this->assertStringContainsString('id="' . $key . '"', $body, $key);
        $this->assertStringContainsString('The list of datasets is unavailable right now.', $body);
        // A failed registry is kept a minute, never the ten a good one is.
        $this->assertSame([], Cache::get('methods:registry:v1'));
    }

    public function test_each_dataset_shows_the_citys_date_and_flags_one_the_city_stopped_updating(): void
    {
        $this->api([
            '/get/datasets/all' => ['rows' => [
                ['Label' => 'crol', 'Name' => 'City Record Online', 'Status' => 'Active', 'Dataset ID' => 'dg92-zbpx',
                 'Citation URL' => 'https://data.cityofnewyork.us/City-Government/City-Record-Online/dg92-zbpx',
                 'Source Updated' => date('Y-m-d'), 'Last Updated' => date('m/d/Y') . ' 03:00'],
                ['Label' => 'attendance', 'Name' => 'School Attendance', 'Status' => 'Active', 'Dataset ID' => 'gqq2-hgxd',
                 'Citation URL' => 'https://data.cityofnewyork.us/d/gqq2-hgxd', 'Source Updated' => '2019-09-11',
                 'Last Updated' => '10/06/2026 22:29'],
                ['Label' => 'nycjobs', 'Name' => 'A dataset that was switched off', 'Status' => 'Develop'],
            ]],
            '/provenance/sources' => ['available' => true, 'sources' => [
                'contracts' => ['kind' => 'file', 'fetched_at' => '2026-10-27 03:30:05+00:00'],
            ]],
        ]);
        $body = $this->get('/about/methods')->assertOk()->getContent();
        $this->assertStringContainsString('City Record Online', $body);
        $this->assertStringContainsString('<code>dg92-zbpx</code>', $body);
        $this->assertStringContainsString('September 11, 2019', $body);
        $this->assertSame(1, substr_count($body, 'not updated in over a year'), 'only the dataset the City stopped updating');
        $this->assertStringNotContainsString('A dataset that was switched off', $body, 'an inactive dataset is not a source');
        // A source outside Open Data shows when Databook fetched it.
        $this->assertStringContainsString('October 27, 2026', $body);
        $this->assertStringNotContainsString('The list of datasets is unavailable right now.', $body);
    }

    public function test_the_about_menu_and_the_footer_link_it(): void
    {
        $about = array_column(SiteNav::aboutLinks(), 'href', 'label');
        $this->assertSame(route('about.methods'), $about['Sources and methods'] ?? null);
        $this->assertStringContainsString('href="' . route('about.methods') . '"', $this->get('/glossary')->getContent());
    }
}
