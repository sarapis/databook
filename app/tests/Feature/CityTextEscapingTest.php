<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * Register and City text is printed as TEXT (review 2026-11-14 M17): a field holding markup
 * is shown, never run, and a stored link is only ever an http(s) one.
 */
class CityTextEscapingTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private string $routes = '';

    protected function tearDown(): void
    {
        if ($this->server)
            self::stopStubApi($this->server);
        if ($this->routes && file_exists($this->routes))
            unlink($this->routes);
        parent::tearDown();
    }

    public function test_an_orgs_description_and_link_cannot_carry_script(): void
    {
        $this->routes = tempnam(sys_get_temp_dir(), 'apiroutes');
        // Every field the profile row carries (api /get/orgs/profile), empty but these two.
        $keys = ['id', 'name', 'type', 'url', 'airtable_id', 'communityDistrictId', 'cityCouncilDistrictId', 'description', 'tags',
                 'logo', 'logo_file', 'datasets_count', 'alternate_name', 'last_updated', 'id_nyc_1', 'id_nyc_1_label', 'id_nyc_2',
                 'id_nyc_2_label', 'email', 'internal_notes', 'twitter', 'facebook', 'main_phone', 'main_address', 'main_fax', 'charter',
                 'code', 'rules', 'legislation', 'communitydistrict', 'communitydistrictname', 'citycouncildistrict',
                 'citycouncildistrictname', 'borough', 'laws', 'checkbook', 'contact_page', 'capital_code', 'group', 'news', 'rss',
                 '_uid', 'nyc_record_id', 'retired_at', 'merged_into', 'display_name', 'in_org_chart', 'is_chart_node',
                 'parent_org_id', 'parent_id', 'parent_name', 'parent_type', 'joint_parents', 'address', 'address_source'];
        $row = array_fill_keys($keys, null);
        $row = ['id' => 170010056, 'name' => 'Police Department', 'type' => 'Mayoral Agency',
                'description' => "First line <img src=x onerror=alert(1)>\nSecond line", 'url' => 'javascript:alert(1)'] + $row;
        file_put_contents($this->routes, json_encode(['/get/orgs/profile/' => ['rows' => [$row]]]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => '/dev/null', 'API_RECORDER_ROUTES' => $this->routes]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port", 'cache.default' => 'array']);
        Cache::flush();
        $html = $this->get('/organization/170010056')->assertOk()->getContent();
        $this->assertStringContainsString('First line &lt;img src=x onerror=alert(1)&gt;<br />', $html);
        $this->assertStringNotContainsString('<img src=x onerror', $html);
        $this->assertStringNotContainsString('href="javascript:', $html);
        $this->assertStringNotContainsString('Official source', $html, 'a link that is not http(s) is not offered');
        // The JSON-LD block is JSON (Js::from printed `JSON.parse('…')` into it, which no crawler reads).
        $this->assertSame(1, preg_match('#<script type="application/ld\+json">(.*?)</script>#s', $html, $m));
        $ld = json_decode($m[1], true);
        $this->assertSame('Police Department', $ld['name'] ?? null);
        $this->assertStringNotContainsString('<img', $m[1], 'JSON in a script carries no raw tag');
    }

    /** review 2026-11-20 M18: the org chart's node markup carries the registry's name as text. */
    public function test_an_org_chart_name_is_text_in_the_node_markup(): void
    {
        $chart = \App\Custom\OrgChart::build([
            ['id' => '170000000', 'name' => 'The People of the City of New York', 'type' => 'Classification',
             'parent_org_id' => null, 'datasets_count' => 1],
            ['id' => '170010056', 'name' => 'Police Department', 'display_name' => 'Police <img src=x onerror=alert(1)>',
             'type' => 'Mayoral Agency', 'parent_org_id' => '170000000', 'datasets_count' => 3],
        ]);
        $html = view('sub.orgnode', ['node' => $chart, 'depth' => 0])->render();
        $this->assertStringContainsString('<a href="/organization/170010056">Police &lt;img src=x onerror=alert(1)&gt;</a>', $html);
        $this->assertStringNotContainsString('<img src=x', $html);
    }

    /** review 2026-11-20 M18: a title card prints the title's description and code as text
     *  (two real titles carry `<` and `>`: "…TED < 11/", "…>20 HR PT"). */
    public function test_a_title_card_prints_its_description_as_text(): void
    {
        $html = view('titles_overview', [
            'pagetitle' => 'Jobs dashboard', 'breadcrumbs' => [[null, 'Jobs Dashboard']],
            'jobsUrl' => '/x', 'examsUrl' => '/x', 'titlesUrl' => '/x',
            'data' => ['top_lists' => ['agencies' => [[
                'Title Code' => '70467<b>', 'Title Description' => 'CAPTAIN (CORRECTION) TED < 11/<script>x</script>',
                'Minimum Salary' => 1, 'Maximum Salary' => 2, 'Total Positions using this Title' => 3]]]],
        ])->render();
        $this->assertStringContainsString('CAPTAIN (CORRECTION) TED &lt; 11/&lt;script&gt;x&lt;/script&gt;</div>', $html);
        $this->assertStringContainsString('70467&lt;b&gt;</div>', $html);
        $this->assertStringNotContainsString('<script>x</script>', $html);
    }
}
