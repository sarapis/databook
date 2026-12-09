<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * /jobs carries its open postings in the HTML (App\Custom\JobsNow, GET /get/jobs/open; SEO review
 * 2026-12-02): a crawler that runs no script read a spinner and 0 of 1,329 postings. The script
 * removes the plain list when it draws its cards; with the api down the page renders as before.
 */
class JobsNowTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array', 'apis.fapi_entry' => 'http://127.0.0.1:1']);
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

    public function test_the_open_postings_are_in_the_html_linked_to_agency_and_title(): void
    {
        $this->api(['/get/jobs/open' => ['total' => 1329, 'rows' => [
            ['Job ID' => 712345, 'Business Title' => 'Data Engineer', 'Civil Service Title' => 'COMPUTER SYSTEMS MANAGER',
             'title_code' => '10050', 'Agency' => 'OFFICE OF TECHNOLOGY & INNOVATION', 'wegov-org-name' => 'Office of Technology and Innovation',
             'wegov-org-id' => '170010858', 'Salary Range From' => '68214', 'Salary Range To' => '125000', 'Salary Frequency' => 'Annual',
             'Posted as' => 'External & Internal', 'Posting Date' => '11/24/2026', 'Post Until' => ''],
            ['Job ID' => 712346, 'Business Title' => '<b>Clerk</b>', 'Civil Service Title' => 'CLERICAL ASSOCIATE', 'title_code' => '00000',
             'Agency' => 'DEPT OF X', 'wegov-org-name' => null, 'wegov-org-id' => null, 'Salary Range From' => '22.5',
             'Salary Range To' => '22.5', 'Salary Frequency' => 'Hourly', 'Posted as' => 'External', 'Posting Date' => 'bad', 'Post Until' => ''],
        ]]]);
        $html = $this->get('/jobs')->assertOk()->getContent();
        $list = substr($html, strpos($html, 'id="jobs-static"'), strpos($html, 'id="job-cards"') - strpos($html, 'id="jobs-static"'));
        $this->assertStringContainsString('Data Engineer', $list);
        $this->assertStringContainsString('<a href="' . url('/o/170010858-office-of-technology-and-innovation/jobs') . '">Office of Technology and Innovation</a>', $list);
        $this->assertStringContainsString('<a href="' . url('/t/10050/overview') . '">COMPUTER SYSTEMS MANAGER</a>', $list);
        $this->assertStringContainsString('$68,214 – $125,000 a year', $list);
        $this->assertStringContainsString('Posted November 24, 2026', $list);
        $this->assertStringContainsString('https://cityjobs.nyc.gov/jobs?q=712345', $list);
        $this->assertStringContainsString('$22.50 an hour', $list);
        $this->assertStringContainsString('&lt;b&gt;Clerk&lt;/b&gt;', $list, 'City text printed as text');
        $this->assertStringNotContainsString('/t/00000', $list, 'a blank code is no title');
        $this->assertStringContainsString('<strong id="hero-count">1,329</strong>', $html, 'the api\'s count, by the one rule');
        $this->assertStringContainsString("$('#jobs-static').remove();", $html, 'the cards replace the list');
    }

    public function test_with_the_api_down_the_page_renders_as_before(): void
    {
        $html = $this->get('/jobs')->assertOk()->getContent();
        $this->assertStringNotContainsString('id="jobs-static"', $html);
        $this->assertStringContainsString('<strong id="hero-count">&mdash;</strong>', $html);
        $this->assertMatchesRegularExpression('/id="jobs-loading" style="[^"]*muted\);">/', $html, 'the spinner shows');
    }
}
