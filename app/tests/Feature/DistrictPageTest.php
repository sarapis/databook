<?php

namespace Tests\Feature;

use App\Custom\DistrictName;
use Tests\TestCase;

/**
 * A page for each of the 12 boundary sets the original /districts pages never had (owner, 2026-11-12;
 * App\Http\Controllers\DistrictPage). It renders from the set's own file with the api down (its parts
 * load after the page), keys on the one definition's id, and keeps election districts and tracts out
 * of search. The four original types keep their pages.
 */
class DistrictPageTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        // ⚠ The FILE store, as prod's (CACHE_DRIVER=file): the array store would hold every one of the
        // 5,838 election districts in memory, which a real store never does.
        config(['cache.default' => 'file', 'apis.fapi_entry' => 'http://127.0.0.1:9']);
    }

    public function test_a_new_type_renders_its_name_shape_overlaps_and_census_from_its_own_file(): void
    {
        $html = $this->get('/d/pp-75_police-precinct-75')->assertOk()->getContent();
        $this->assertStringContainsString('<h1 class="db-profile-title">Police Precinct 75</h1>', $html);
        $this->assertStringContainsString('id="distOverlaps"', $html);
        $this->assertStringContainsString('get\\/district-data\\/pp\\/75\\/census', $html);
        $this->assertStringContainsString('"type":"', $html, 'the shape is in the page');
        $this->assertStringNotContainsString('noindex', $html);
    }

    public function test_a_precinct_page_offers_its_weekly_count_and_no_capital_options(): void
    {
        // Following plan §6a: a borough, a precinct or a ZIP code is followed for its count line alone.
        config(['services.turnstile.site_key' => 'site-key']);
        $html = $this->get('/d/pp-75_police-precinct-75')->assertOk()->getContent();
        $this->assertStringContainsString('data-follow-kind="place_district"', $html);
        $this->assertStringContainsString('name="target" value="pp:75"', $html);
        $this->assertStringContainsString('type="checkbox" name="opt[district_counts]"', $html);
        $this->assertStringNotContainsString('type="checkbox" name="opt[capital_new]"', $html);
        $this->assertStringContainsString('<input type="hidden" name="opt[capital_new]" value="0">', $html);
        $this->assertStringContainsString('/feeds/district/pp-75.atom', $html);
        // A type with no counted copy offers no follow at all.
        $this->assertStringNotContainsString('data-follow-kind', $this->get('/d/fb-46_fire-battalion-46')->getContent());
    }

    public function test_every_new_type_has_a_page_by_its_definitions_id(): void
    {
        $ids = ['bb' => '3', 'pp' => '75', 'fb' => '46', 'dsny' => '311', 'hc' => '37', 'sa' => '54', 'ss' => '17',
                'nycongress' => '9', 'ed' => '23002', 'bid' => 'kingsbridge-bid', 'zipcode' => '11213', 'ct' => '36047009401'];
        foreach (array_diff(DistrictName::PAGES, DistrictName::LEGACY) as $type) {
            $this->assertArrayHasKey($type, $ids, "$type: add an id here");
            $href = DistrictName::href($type, $ids[$type]);
            $this->get(parse_url($href, PHP_URL_PATH))->assertOk();
        }
        $this->assertStringContainsString('<h1 class="db-profile-title">Brooklyn</h1>', $this->get(parse_url(DistrictName::href('bb', '3'), PHP_URL_PATH))->getContent());
        $this->assertStringContainsString('Census tract 94.01 (Brooklyn)', $this->get(parse_url(DistrictName::href('ct', '36047009401'), PHP_URL_PATH))->getContent());
    }

    public function test_election_districts_and_tracts_stay_out_of_search_and_unknown_ids_404(): void
    {
        $this->assertStringContainsString('noindex', $this->get('/d/ed-23002_election-district-23002')->getContent());
        $this->assertStringContainsString('noindex', $this->get('/d/ct-36047009401_x')->getContent());
        $this->get('/d/pp-9999_x')->assertNotFound();
        $this->get('/d/xx-1_x')->assertNotFound();
        // the original pages keep their own route and controller
        $this->get('/d/cd-101_community-district-101')->assertRedirect();
        $this->assertStringContainsString('/d/cd-101_', DistrictName::href('cd', '101'));
        $this->assertNull(DistrictName::href('fc', 'E007'), 'a fire company has no page');
    }

    public function test_a_real_community_district_names_its_borough_and_any_other_code_its_number(): void
    {
        // Owner, 2026-12-03: "Manhattan Community District 7", the district page's own title and every label of it.
        $this->assertSame('Manhattan Community District 7', DistrictName::name('cd', '107'));
        $this->assertSame('Staten Island Community District 3', DistrictName::name('cd', '503'));
        $this->assertSame('Brooklyn Community District 18', DistrictName::label('cd', '318'), 'its borough said once');
        foreach (['213', '100', '164', '504'] as $c)
            $this->assertSame('Community District ' . $c, DistrictName::name('cd', $c), "$c: never a parse of the first digit");
        $this->assertSame('City Council District 22', DistrictName::name('cc', '22'));
        $this->assertSame('Bronx Community District 12', DistrictName::shapeName('cd', ['nameCol' => '212']));
    }

    public function test_the_districts_submenu_lists_the_types_with_data_and_each_has_an_index(): void
    {
        $html = $this->get('/districts/pp')->assertOk()->getContent();
        $this->assertStringContainsString('>Police Precinct 75</a>', $html);
        $this->assertStringContainsString(DistrictName::href('pp', '75', 'Police Precinct 75'), $html);
        $labels = array_column(\App\Custom\SiteNav::sections()['districts']['items'], 0);
        // Boroughs lead (owner, 2026-11-13), then the four original types, then the other sets.
        $this->assertSame(['Boroughs', 'Community Districts', 'City Council', 'Neighborhoods (NTA)', 'School Districts',
            'Police Precincts', 'Fire Battalions', 'Sanitation Districts', 'Health Center Districts',
            'State Assembly Districts', 'State Senate Districts', 'Congressional Districts', 'ZIP Codes',
            'Business Improvement Districts'], $labels);
        $this->assertNotContains('Election Districts', $labels, 'thousands of thin pages: reached from overlaps');
        // the four original types keep their map presets
        $this->get('/districts/cd')->assertOk();
        $this->get('/districts/xx')->assertNotFound();
    }
}
