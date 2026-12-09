<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * Contract and vendor pages name themselves and describe themselves (SEO review, 2026-12-01):
 * a contract's tab read only its id ("CT1-… - Procurement"), and neither page had a description.
 */
class ProcurementPageSeoTest extends TestCase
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

    private static function pageHead(string $html): array
    {
        preg_match('#<title>(.*?)</title>#s', $html, $t);
        preg_match_all('#<meta name="description" content="([^"]*)"#', $html, $d);
        return [html_entity_decode(trim($t[1] ?? '')), array_map('html_entity_decode', $d[1])];
    }

    public function test_a_contract_page_names_its_title_and_id_and_describes_itself_once(): void
    {
        $this->api(['/oce/contract/' => ['contract' => ['contract_id' => 'CT1-856-20238800377', 'ctr_id' => '5820807',
            'contract_title' => 'Network maintenance', 'vendor_name' => 'ACME NETWORKS INC',
            'agency' => 'OFFICE OF TECHNOLOGY AND INNOVATION', 'award_amount' => 1200000.0, 'current_amount' => 1200000.0]],
            '/oce/digital-reform/review/' => [], '/oce/review-priority/' => ['available' => false]]);
        [$title, $desc] = self::pageHead($this->get('/procurement/contract/5820807')->assertOk()->getContent());
        $this->assertSame('Network maintenance · Contract CT1-856-20238800377', $title);
        $this->assertSame(['New York City contract CT1-856-20238800377 with ACME NETWORKS INC, OFFICE OF TECHNOLOGY AND INNOVATION: its value, term and payments, from PASSPort and Checkbook NYC.'], $desc);
    }

    public function test_a_vendor_page_names_itself_and_describes_itself_once(): void
    {
        $this->api(['/oce/vendor/' => ['vendor' => ['name' => 'CAC INDUSTRIES INC', 'passport_supplier_id' => '1622801', 'status' => 'Active', 'fms_vendor_code' => null, 'duns_number' => null, 'certification_type' => null, 'ethnicity' => null, 'business_category' => null, 'corporate_structure' => null], 'contracts' => []]]);
        [$title, $desc] = self::pageHead($this->get('/procurement/vendor/1622801')->assertOk()->getContent());
        $this->assertSame('CAC INDUSTRIES INC · Vendor · Databook NYC', $title);
        $this->assertCount(1, $desc);
        $this->assertStringStartsWith('CAC INDUSTRIES INC: its contracts with New York City agencies', $desc[0]);
    }

    public function test_no_page_title_carries_the_old_wegovnyc_brand(): void
    {
        foreach (['Http/Controllers/Organizations.php', 'Http/Controllers/Districts.php', 'Http/Controllers/Projects.php', 'Http/Controllers/Articles.php'] as $f)
            $this->assertStringNotContainsString('WeGovNYC Databook', file_get_contents(app_path($f)), $f);
    }
}
