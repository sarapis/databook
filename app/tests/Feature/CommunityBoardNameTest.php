<?php

namespace Tests\Feature;

use App\Custom\OrgChart;
use App\Custom\OrgName;
use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A community board is shown as "Manhattan Community Board 8", never the City's published
 * "Manhattan Community Board # 8" (owner, 2026-12-04). `name` keeps the "#" (a join key);
 * `display_name` is what every page prints, through App\Custom\OrgName (the api's twin is
 * modules/orgname.py; api/tests/test_org_shown_name.py guards the source).
 */
class CommunityBoardNameTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    private const BOARD = ['id' => 170010348, 'name' => 'Manhattan Community Board # 8',
        'display_name' => 'Manhattan Community Board 8', 'type' => 'Community Board', 'parent_id' => null];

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

    private function page(string $path, array $routes): string
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port", 'apis.fapi_public_entry' => 'https://api.example.test']);
        return $this->get($path)->assertOk()->getContent();
    }

    public function test_the_boards_page_titles_and_heads_itself_with_the_shown_name(): void
    {
        $html = $this->page('/o/170010348-manhattan-community-board-8/workforce', [
            '/get/orgs/profile/170010348' => ['rows' => [self::BOARD]],
            '/get/orgs/workforce/170010348' => ['available' => true, 'fiscal_years' => [], 'titles' => [], 'civil_list' => [],
                'demographics' => null, 'civil_service_titles' => null, 'eepc_audits' => null],
        ]);
        $this->assertMatchesRegularExpression('~<title>[^<]*Manhattan Community Board 8 · Workforce ·~u', $html);
        $this->assertMatchesRegularExpression('~<h1 class="db-profile-title"[^>]*>Manhattan Community Board 8</h1>~', $html);
        $this->assertStringNotContainsString('Community Board #', $html, 'the published "#" form is never printed');
        $this->assertStringNotContainsString('Also known as', $html, 'a name differing only by "#" is not repeated');
        // the URL stays on `name`, the join key
        $this->assertStringContainsString('/o/170010348-manhattan-community-board-8', $html);
    }

    public function test_the_rule(): void
    {
        $this->assertSame('Manhattan Community Board 8', OrgName::shown(self::BOARD));
        $this->assertSame('Manhattan Community Board # 8', OrgName::shown(['name' => 'Manhattan Community Board # 8', 'display_name' => ' ']));
        $this->assertSame('Served', OrgName::shown(self::BOARD + ['shown_name' => 'Served']));
        $this->assertSame('', OrgName::shown(null));
        $this->assertNull(OrgName::filedAs(self::BOARD));
        $this->assertSame('Department of Education',
            OrgName::filedAs(['name' => 'Department of Education', 'display_name' => 'NYC Public Schools']));
    }

    public function test_the_org_chart_labels_the_board_with_its_shown_name(): void
    {
        $tree = OrgChart::build([
            ['id' => OrgChart::ROOT_ID, 'name' => 'The People of the City of New York', 'parent_org_id' => null, 'datasets_count' => 1],
            ['id' => 170010348, 'name' => 'Manhattan Community Board # 8', 'display_name' => 'Manhattan Community Board 8',
                'type' => 'Community Board', 'parent_org_id' => OrgChart::ROOT_ID, 'datasets_count' => 3],
        ]);
        $json = json_encode($tree);
        $this->assertStringContainsString('Manhattan Community Board 8', $json);
        $this->assertStringNotContainsString('Community Board #', $json);
    }
}
