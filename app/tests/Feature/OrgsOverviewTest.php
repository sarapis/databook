<?php

namespace Tests\Feature;

use App\Custom\SiteNav;
use Tests\TestCase;

/**
 * The Organizations overview, the section's home (owner, 2026-10-29). It computes
 * nothing (/get/orgs/overview's counts; api/tests/test_orgs_overview.py), leads to the
 * four lists with or without the api, and is what the left menu's Organizations opens.
 */
class OrgsOverviewTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private $server;
    private string $routes = '';

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        if ($this->routes && file_exists($this->routes))
            unlink($this->routes);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->routes = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($this->routes, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => '/dev/null', 'API_RECORDER_ROUTES' => $this->routes]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port", 'cache.default' => 'array']);
    }

    public function test_it_states_the_api_s_counts_and_links_each_kind_to_its_filtered_list(): void
    {
        $this->api(['/get/orgs/overview' => ['available' => true, 'total' => 1234, 'agencies' => 105, 'groups' => [
            ['key' => 'city', 'label' => 'City government', 'count' => 400, 'types' => [['type' => 'Community Board', 'count' => 59]]],
            ['key' => 'other', 'label' => 'Not government', 'count' => 834, 'types' => [['type' => 'Political Club', 'count' => 137]]]]]]);
        $this->get('/organizations')->assertOk()
            ->assertSeeInOrder(['City Agencies', '105', 'City Org Chart', 'All Organizations', '1,234', 'NYCHA'])
            ->assertSeeInOrder(['City government', '400', 'Community Board', '59', 'Not government', '834', 'Political Club', '137'])
            ->assertSee('href="' . e(route('orgsAll', ['type' => 'Political Club'])) . '"', false)
            ->assertSee('href="' . route('orgsAgencies') . '"', false)
            ->assertSee('href="' . route('orgsChart') . '"', false);
    }

    public function test_with_the_api_down_it_still_leads_to_every_list(): void
    {
        // The row scripts/frontend-smoke-baseline.tsv records for /organizations (CI's stack).
        config(['apis.fapi_entry' => 'http://127.0.0.1:9', 'cache.default' => 'array']);
        $this->get('/organizations')->assertOk()
            ->assertSee('The counts by kind are not available right now')
            ->assertSee('href="' . route('orgsAgencies') . '"', false)
            ->assertSee('href="' . route('orgsAll') . '"', false);
    }

    public function test_an_old_filtered_link_still_reaches_the_agencies_list(): void
    {
        $this->get('/organizations?search=parks')->assertRedirect('/organizations/agencies?search=parks');
        $this->get('/organizations/directory')->assertRedirect(route('orgs'));
    }

    public function test_the_left_menu_s_organizations_opens_it_and_keeps_every_list(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:9', 'cache.default' => 'array']);
        $orgs = collect(collect(SiteNav::menu(null, null, true)['items'])->firstWhere('key', 'data')['children'])
            ->firstWhere('key', 'data:organizations');
        $this->assertSame(route('orgs'), $orgs['href']);
        $this->assertSame(['City Agencies', 'City Org Chart', 'All Organizations', 'NYCHA'], array_column($orgs['children'], 'label'));
        // the classic header opens it too (owner, 2026-10-29)
        $this->assertSame(route('orgs'), SiteNav::headerNav()[1][1]);
        $this->assertContains(route('orgs'), \App\Http\Controllers\Sitemap::urls()[0]);
    }
}
