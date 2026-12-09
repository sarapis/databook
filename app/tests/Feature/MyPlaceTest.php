<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /my/places, Places (WORKSPACE-PLAN §3, owner 2026-12-01; was /my/place, Where I live, 2026-11-09):
 * several saved places, one Home, each from a resident's point of view, in the owner's order (My home,
 * Who represents me, What's happening near me, My services), with the follows Databook recommends for it.
 * Private like /my. A pure client of the api's GET /get/place/{bin} (api/tests/test_your_place.py pins
 * the api side); the api is a stub that records each call.
 */
class MyPlaceTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php',
                  '2026_10_07_000000_create_volunteer_application.php', '2026_11_09_000000_create_person_place_and_volunteer_interest.php', '2026_12_03_000000_create_person_places.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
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

    private function api(array $routes, int $status = 200): void
    {
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_STATUS' => (string) $status]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    /** What this page asked the api for (the layout's own unread count is not the page's). */
    private function placeCalls(): array
    {
        return array_values(array_filter($this->uris(), fn ($u) => str_starts_with($u, '/get/place')));
    }

    private function uris(): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        return array_map(fn ($l) => json_decode($l, true)['uri'],
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function person(string $name): int
    {
        return DB::connection('accounts')->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => "$name Person", 'created_at' => now()]);
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
    }

    private function saved(int $id, array $over = []): void
    {
        DB::connection('accounts')->table('person_places')->insert($over + ['person_id' => $id, 'name' => 'Home', 'is_home' => true, 'label' => '509 Pacific Street, Brooklyn',
            'bin' => '3425041', 'bbl' => '3001867502', 'cd' => '302', 'cc' => '33', 'sd' => '15', 'updated_at' => now()]);
    }

    /** GET /get/place/3425041 as the api serves it (routers/place.py), every part read. */
    private const PLACE = [
        'available' => true, 'bin' => '3425041',
        'districts' => ['available' => true, 'cd' => '302', 'cc' => '33', 'sd' => '15', 'zipcode' => '11217', 'police' => '84',
            'fire_company' => 'E226', 'health' => '38', 'sanitation' => '2', 'assembly' => '52', 'state_senate' => '26', 'congressional' => '10'],
        'home' => ['available' => true, 'found' => true, 'address' => '509 PACIFIC STREET', 'bbl' => '3001867502', 'year_built' => 2019,
            'floors' => 7.0, 'units' => 38.0, 'housing_reason' => null,
            'housing' => ['open_violations' => 3, 'total_violations' => 41, 'complaints' => 17, 'evictions' => 2, 'rent_stabilized' => true, 'is_nycha' => false],
            'owner' => ['registered' => 'THE HENDRIK CONDOMINIUM', 'head_officer' => 'JOHN ROUSE', 'on_tax_roll' => 'UNAVAILABLE OWNER',
                        'buildings' => 17, 'units' => 540]],
        'representatives' => [
            'council' => ['district' => '33', 'member' => ['name' => 'Lincoln Restler', 'term_end' => '2029-12-31', 'slug' => 'lincoln-restler'],
                          'member_read' => true, 'org' => ['id' => 170014033, 'name' => 'City Council District 33', 'url' => 'https://council.nyc.gov/district-33', 'meeting' => null],
                          'url' => 'https://council.nyc.gov/district-33/'],
            'community_board' => ['district' => '302', 'name_parts' => ['Brooklyn', '2'],
                                  'org' => ['id' => 170010472, 'name' => 'Brooklyn Community Board # 2', 'url' => 'https://www1.nyc.gov/site/brooklyncb2/index.page',
                                            'meeting' => 'Second Wednesday, 6:00pm']],
            'state_federal' => [
                ['office' => 'State Assembly', 'district' => '52', 'url' => 'https://nyassembly.gov/mem/?ad=052'],
                ['office' => 'State Senate', 'district' => '26', 'url' => 'https://www.nysenate.gov/district/26'],
                ['office' => 'U.S. House of Representatives', 'district' => '10', 'url' => 'https://ziplook.house.gov/htbin/findrep_house?ZIP=11217'],
            ],
        ],
        'nearby' => [
            'capital' => [
                'cd' => ['available' => true, 'projects' => 260, 'in_construction' => 13, 'completed' => 23, 'late_forecast' => 44],
                'cc' => ['available' => true, 'projects' => 103, 'in_construction' => 9, 'completed' => 11, 'late_forecast' => 20],
                'active' => ['available' => true, 'count' => 18, 'rows' => [
                    ['id' => '846P-BK2', 'description' => 'Brooklyn Bridge Park <b>Pier 2</b>', 'agency' => 'Department of Parks and Recreation',
                     'phase' => 'Construction', 'planned_total_usd' => 12500000.0, 'forecast_completion' => '2027-06-30']]],
            ],
            'hearings' => ['available' => true, 'days' => 60, 'events' => [
                ['date' => '2026-11-20', 'when' => 'Fri Nov 20, 2026, 10:00 AM ET', 'committee' => 'Committee on Finance', 'location' => '250 Broadway',
                 'event_id' => '22900', 'url' => 'https://legistar.council.nyc.gov/x', 'items' => ['Atlantic Yards B: Block 1, Brooklyn, Community District 2, Council District 33.'],
                 'more_items' => 0]]],
            'discretionary' => ['available' => true, 'fiscal_year' => '2027', 'awards' => 387, 'organizations' => 140, 'amount' => 31304216.0,
                'top' => [['organization' => 'BRIC Arts Media', 'ein' => '1', 'awards' => 4, 'amount' => 900000.0, 'sources' => 'Local; Cultural']]],
        ],
        'services' => ['police' => ['precinct' => '84', 'url' => 'https://www.nyc.gov/site/nypd/bureaus/patrol/precincts/84th-precinct.page'],
            'fire_company' => 'Engine 226', 'fire_company_code' => 'E226', 'sanitation' => ['district' => 'BK02', 'name' => 'Brooklyn 2'],
            'health' => '38', 'zipcode' => '11217',
            'schools' => [['name' => 'Zoned elementary school', 'label' => 'P.S. 38 The Pacific', 'school_code' => 'K038', 'school_slug' => 'k038']]],
        // The council outline could not be read (Open Data down): only the community district's.
        'map' => ['point' => ['lat' => 40.6849, 'lng' => -73.9807], 'outlines' => [
            ['type' => 'cd', 'label' => 'Community District 302',
             'geometry' => ['type' => 'Polygon', 'coordinates' => [[[-73.99, 40.68], [-73.97, 40.68], [-73.97, 40.69], [-73.99, 40.68]]]]]]],
    ];

    public function test_signed_out_it_asks_you_to_sign_in_and_with_identity_off_it_is_closed(): void
    {
        $this->get('/my/places')->assertRedirect(route('identity.signin', ['return' => '/my/places']));
        $this->get('/my/place')->assertRedirect('/my/places')->assertStatus(301);
        config(['identity.enabled' => false]);
        $this->get('/my/places')->assertForbidden();
    }

    public function test_with_no_address_saved_it_asks_for_one_and_reads_nothing(): void
    {
        $this->api([]);
        $this->as($this->person('Pat'))->get('/my/places')->assertOk()
            ->assertSee('Add your first place')->assertSee('action="' . route('my.places.store') . '"', false)
            ->assertDontSee('id="represent"', false);
        $this->assertSame([], $this->placeCalls(), 'no address, no call');
    }

    public function test_the_four_sections_in_the_owners_order_from_the_api_and_private(): void
    {
        $this->api(['/get/place/3425041' => self::PLACE]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $res = $this->as($pat)->get('/my/places')->assertOk();
        $this->assertStringContainsString('no-store', $res->headers->get('Cache-Control'));
        $this->assertStringContainsString('private', $res->headers->get('Cache-Control'));
        $this->assertSame(['/get/place/3425041'], $this->placeCalls(), 'one call, by the BIN; the address never leaves the app');
        $html = $res->getContent();
        $at = fn ($s) => strpos($html, $s);
        foreach (['id="home"', 'id="represent"', 'id="nearby"', 'id="services"'] as $i => $id)
            $this->assertNotFalse($at($id), $id);
        $this->assertTrue($at('>My home</h2>') < $at('>Who represents me</h2>') && $at('>Who represents me</h2>') < $at(">What's happening near me</h2>")
            && $at(">What's happening near me</h2>") < $at('>My services</h2>'), "the owner's order");

        $res->assertSee('509 Pacific Street, Brooklyn')
            // My home: the building's own figures and labels, its record and its owner's portfolio.
            ->assertSee('Open HPD violations')->assertSee('41 recorded in total')->assertSee('Likely rent stabilized')
            ->assertSee('THE HENDRIK CONDOMINIUM')->assertSee('href="' . url('/building/3425041') . '"', false)
            ->assertSee('href="' . url('/owner/3001867502') . '"', false)->assertSee('17 buildings in this owner portfolio')
            // Who represents me.
            ->assertSee('Lincoln Restler')->assertSee('City Council, District 33')->assertSee('Board meeting: Second Wednesday, 6:00pm')
            ->assertSee('href="' . route('orgProfile', ['id' => 170010472, 'orgslug' => 'brooklyn-community-board-2']) . '"', false)
            ->assertSee('https://nyassembly.gov/mem/?ad=052', false)->assertSee('District 26')
            // What's happening near me: escaped text, the district pages' own tabs.
            ->assertSee('Atlantic Yards B')->assertSee('Brooklyn Bridge Park &lt;b&gt;Pier 2&lt;/b&gt;', false)
            ->assertSee(route('districtsPreset', ['type' => 'cd', 'id' => '302', 'dslug' => 'community-district-302', 'section' => 'projects']), false)
            ->assertSee(route('districtsPreset', ['type' => 'cc', 'id' => '33', 'dslug' => 'city-council-district-33', 'section' => 'city-council-discretionary']), false)
            ->assertSee('$31.3M in all')->assertSee('$12.5M planned')
            // My services.
            ->assertSee('Precinct 84')->assertSee('84th-precinct.page', false)->assertSee('Brooklyn 2')->assertSee('Engine 226')
            ->assertSee('href="' . url('/s/K038-k038/enrollment') . '"', false)->assertSee('P.S. 38 The Pacific')
            ->assertSee('forecast to finish June 2027')->assertDontSee('2027-06-30');
        // The map: the building, its community district outline, and the council one said unread.
        $this->assertNotFalse($at('id="placeMap"'));
        $this->assertTrue($at('id="placeMap"') < $at('>My home</h2>'), 'the map leads the page');
        $res->assertSee('maplibre-gl/4.7.1/maplibre-gl.min.js', false)->assertSee('db-place-swatch-cd', false)
            ->assertSee('Council District 33: outline could not be read just now')
            ->assertSee('"lat":40.6849', false);
        $this->assertStringNotContainsString('#162e51', $html, 'the map\'s colours are the tokens, never typed');
        // A sum or a text match is Databook's: it carries the Calculated mark with its panel.
        $this->assertStringContainsString("Found by Databook in the Council's own agenda text", $html);
        $this->assertStringContainsString("Added up by Databook from the Council's discretionary funding disclosure", $html);
        $this->assertGreaterThanOrEqual(2, substr_count($html, 'Calculated by Databook from City data'));
    }

    public function test_the_building_is_named_by_its_main_address_and_a_passed_forecast_says_so(): void
    {
        // Design review 2026-12-03, M13: one address leads (the building's main one, BIN · BBL beneath), the
        // address the person saved is named when it is another entrance, and a past forecast is marked.
        $p = self::PLACE;
        $p['home']['address'] = '505 PACIFIC STREET';
        $p['nearby']['capital']['active']['rows'][0]['forecast_completion'] = '09/08/2024';
        $this->api(['/get/place/3425041' => $p]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my/places')->assertOk()
            ->assertSee('<span class="db-place">505 Pacific Street <span class="db-place-ids">BIN 3425041 · BBL 3001867502</span></span>', false)
            ->assertSee("This is the building's main address. You saved it as 509 Pacific Street, Brooklyn.", false)
            ->assertSee('forecast to finish September 2024 (that date has passed)')->assertDontSee('09/08/2024');
        $p['home']['address'] = '509 PACIFIC STREET';
        $this->api(['/get/place/3425041' => $p]);
        $this->as($pat)->get('/my/places')->assertOk()->assertDontSee("This is the building's main address", false);
    }

    public function test_each_section_says_when_its_source_could_not_be_read_never_zero(): void
    {
        $p = self::PLACE;
        $p['home'] = ['available' => false, 'reason' => 'the building and lot data is not loaded yet'];
        $p['representatives']['council']['member'] = null;
        $p['representatives']['council']['member_read'] = false;
        $p['representatives']['community_board']['org'] = null;
        $p['representatives']['state_federal'] = array_map(fn ($s) => ['district' => null, 'url' => null] + $s, $p['representatives']['state_federal']);
        $p['nearby'] = ['capital' => ['cd' => ['available' => false], 'cc' => ['available' => false], 'active' => ['available' => false]],
                        'hearings' => ['available' => false, 'days' => 60, 'events' => []], 'discretionary' => ['available' => false]];
        $p['services']['schools'] = [];
        $p['map'] = ['point' => null, 'outlines' => []];                // no location: no map, no MapLibre
        $this->api(['/get/place/3425041' => $p]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my/places')->assertOk()
            ->assertSee("Your building's record could not be read just now.", false)
            ->assertSee("The Council's member list could not be read just now.", false)
            ->assertSee("The board's record could not be read just now.", false)
            ->assertSee('This district could not be read just now (NYC Open Data).')
            ->assertSee("The Council's hearing calendar could not be read just now.", false)
            ->assertSee("The district's project list could not be read just now.", false)
            ->assertSee("The Council's funding records could not be read just now.", false)
            ->assertSee('No zoned school was found')
            ->assertDontSee('id="placeMap"', false)->assertDontSee('maplibre-gl.min.js', false)
            ->assertDontSee('0 projects')->assertDontSee('$0');
    }

    public function test_the_api_down_still_shows_the_address_and_its_district_links(): void
    {
        $this->api([], 503);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my/places')->assertOk()
            ->assertSee('The details for your address could not be loaded just now.')
            ->assertSee('href="' . url('/building/3425041') . '"', false)
            ->assertSee(route('district', ['type' => 'cc', 'id' => '33', 'dslug' => 'city-council-district-33']), false)
            ->assertDontSee('id="represent"', false)->assertDontSee('href="#represent"', false);
        // A place with no building (a lot only): no call, the districts alone.
        DB::connection('accounts')->table('person_places')->update(['bin' => null]);
        $this->log = '';
        $this->as($pat)->get('/my/places')->assertOk()->assertSee('We could not find a building for this address');
    }

    public function test_it_shows_only_your_own_address(): void
    {
        $this->api(['/get/place/' => self::PLACE]);
        $pat = $this->person('Pat');
        $sam = $this->person('Sam');
        $this->saved($sam, ['label' => '1 Centre Street, Manhattan', 'bin' => '1001389']);
        $this->as($pat)->get('/my/places')->assertOk()->assertDontSee('1 Centre Street')->assertSee('Add your first place');
        $sams = (int) DB::connection('accounts')->table('person_places')->value('id');
        $this->as($pat)->get('/my/places/' . $sams)->assertNotFound();
        $this->assertSame([], $this->placeCalls());
    }

    public function test_the_dashboard_card_stays_a_summary_that_links_to_the_page(): void
    {
        $this->api(['/follows/mine/updates' => ['items' => [], 'unseen' => 0], '/follows/mine' => ['follows' => []],
                    '/oce/follows/popular' => ['titles' => []]]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my')->assertOk()
            ->assertSee('href="' . route('my.places') . '"', false)->assertSee('Everything about your places');
        $this->assertNotContains('/get/place/3425041', $this->uris(), 'the Dashboard reads none of it');
    }
    private function posts(string $path): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        $out = [];
        foreach (array_filter(explode("\n", (string) file_get_contents($this->log))) as $l) {
            $e = json_decode($l, true);
            if ($e['method'] === 'POST' && $e['uri'] === $path)
                $out[] = $e;
        }
        return $out;
    }

    public function test_where_i_live_becomes_your_home_and_old_rows_move_once(): void
    {
        // The migration made each person_place row that person's Home, once.
        $pat = $this->person('Pat');
        DB::connection('accounts')->table('person_places')->delete();
        DB::connection('accounts')->table('person_place')->insert(['person_id' => $pat, 'label' => '509 Pacific Street, Brooklyn',
            'bin' => '3425041', 'bbl' => '3001867502', 'cd' => '302', 'cc' => '33', 'sd' => '15', 'updated_at' => now()]);
        foreach ([1, 2] as $run)
            (require base_path('database/migrations/2026_12_03_000000_create_person_places.php'))->up();
        $rows = DB::connection('accounts')->table('person_places')->get();
        $this->assertCount(1, $rows);
        $this->assertSame(['Home', true, '3425041'], [$rows[0]->name, (bool) $rows[0]->is_home, $rows[0]->bin]);
    }

    public function test_several_places_one_home_and_each_says_whose_it_is(): void
    {
        $this->api(['/get/place/' => self::PLACE, '/follows/mine' => ['ok' => true, 'follows' => []],
                    '/get/building/1001389' => ['available' => true, 'found' => true, 'bin' => '1001389', 'bbl' => '1001210001',
                        'lat' => 40.7128, 'lng' => -74.0021, 'boundaries' => [['type' => 'cd', 'id' => '101'], ['type' => 'cc', 'id' => '1']]]]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->post('/my/places', ['name' => '  Mom\'s   place ', 'label' => '1 Centre Street, Manhattan', 'bin' => '1001389', 'bbl' => '1001210001'])
            ->assertSessionHas('my_ok');
        $mom = DB::connection('accounts')->table('person_places')->where('is_home', false)->first();
        $this->assertSame(["Mom's place", '101', '1', '40.712800'], [$mom->name, $mom->cd, $mom->cc, number_format((float) $mom->lat, 6, '.', '')]);

        $html = $this->as($pat)->get('/my/places/' . $mom->id)->assertOk()
            ->assertSee('Who represents this place')->assertDontSee('>Who represents me</h2>', false)
            ->assertSee('Make this my home')->getContent();
        $this->assertTrue(strpos($html, '>Home<') !== false, 'the sidebar marks Home');
        $this->assertMatchesRegularExpression('#<a href="' . preg_quote(route('my.places.show', ['place' => $mom->id]), '#') . '"\s+aria-current="page"\s*>#', $html,
            'the place shown is current in the sidebar');

        $this->as($pat)->post('/my/places/' . $mom->id, ['action' => 'home'])->assertSessionHas('my_ok');
        $this->assertSame($mom->id, DB::connection('accounts')->table('person_places')->where('is_home', true)->value('id'));
        $this->assertSame(1, DB::connection('accounts')->table('person_places')->where('is_home', true)->count(), 'one Home');

        $this->as($pat)->post('/my/places/' . $mom->id, ['action' => 'remove'])->assertRedirect(route('my.places'));
        $this->assertSame(1, DB::connection('accounts')->table('person_places')->where('is_home', true)->count(), 'the other place is Home now');
        $this->as($pat)->post('/my/places/' . $mom->id, ['action' => 'rename', 'name' => 'x'])->assertNotFound();
    }

    public function test_the_band_recommends_follows_ticked_and_follows_them_in_one_click(): void
    {
        $this->api(['/get/place/' => self::PLACE, '/follows/mine' => ['ok' => true, 'follows' => []]]);
        $pat = $this->person('Pat');
        $this->saved($pat, ['lat' => 40.6849, 'lng' => -73.9807]);
        $id = (int) DB::connection('accounts')->table('person_places')->value('id');
        $html = $this->as($pat)->get('/my/places')->assertOk()->assertSee('Follow these')->getContent();
        foreach (['building' => true, 'cc' => true, 'cd' => true, 'near' => true, 'sd' => false] as $k => $ticked) {
            $this->assertMatchesRegularExpression('#value="' . $k . '" id="rec-' . $k . '"\s*' . ($ticked ? 'checked' : '>') . '#', $html, $k);
        }
        $this->assertStringContainsString('Brooklyn Community District 2', $html);
        $this->assertStringContainsString('Within ½ mile of Home', $html);

        $this->as($pat)->post('/my/places/' . $id . '/follow', ['follow' => ['building', 'cc', 'near', 'bogus']])->assertSessionHas('my_ok');
        $sent = array_map(fn ($e) => json_decode($e['raw'], true), $this->posts('/follows/mine'));
        $this->assertSame([['place_building', '3001867502'], ['place_district', 'cc:33'], ['near', (string) $id]],
            array_map(fn ($b) => [$b['kind'], $b['target']], $sent));
        $this->assertSame(['digest'], array_values(array_unique(array_column($sent, 'delivery'))), 'the daily email (§3b)');
        $this->assertSame(['lat' => 40.6849, 'lng' => -73.9807, 'radius' => '0.5', 'name' => 'Home'], $sent[2]['params']);
        $this->assertSame(['bin' => '3425041'], $sent[0]['params']);
    }

    public function test_each_follow_is_offered_once_at_a_time_and_the_strips_fade_only_where_there_is_more(): void
    {
        // Design review 2026-12-04, N15: the band and a section's chip offered the same follow (School District 3 twice).
        // Every unfollowed chip carries its key; the band's script hides the chips it lists and hands them back on "Not now".
        $this->api(['/get/place/' => self::PLACE, '/follows/mine' => ['ok' => true, 'follows' => []]]);
        $pat = $this->person('Pat');
        $this->saved($pat, ['lat' => 40.6849, 'lng' => -73.9807]);
        $html = $this->as($pat)->get('/my/places')->assertOk()->assertSee('Follow these')->getContent();
        foreach (['building', 'cc', 'cd', 'near', 'sd'] as $k) {
            $this->assertStringContainsString('value="' . $k . '" id="rec-' . $k . '"', $html, "the band offers $k");
            $this->assertStringContainsString('data-rec="' . $k . '"', $html, "the $k chip carries its key");
        }
        $this->assertStringContainsString("document.querySelectorAll('.db-place-chips [data-rec]')", $html, 'the band hides the chips it lists');
        $this->assertStringContainsString('var hide = function () { band.hidden = true; chips(true); };', $html, '"Not now" gives them back');
        // .d-inline is !important, so the hidden attribute alone left the chip showing: the script must override it.
        $this->assertStringContainsString("f.style.setProperty('display', 'none', 'important')", $html, 'the chip is hidden over .d-inline');

        // N16: the phone strips fade only the side that has more, by the workspace row's classes; no fixed fade.
        $this->assertStringContainsString("document.querySelectorAll('.db-places-list, .db-places-toc')", $html);
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringNotContainsString('.db-places-toc { -webkit-mask-image', $css, 'no fade that stays on at the end');
        $this->assertStringContainsString('.db-places-toc.has-more-right, .db-places-list.has-more-right {', $css);
    }

    public function test_the_place_header_and_its_actions_follow_board_5(): void
    {
        // Design review 2026-12-03, m5 + p6: "Home" once, BIN · BBL under the address, Rename · Change address · Remove in
        // view, the board's band title, "your building" in lower case, Board 5's close; a refused address stays by its field.
        $this->api(['/get/place/' => self::PLACE, '/follows/mine' => ['ok' => true, 'follows' => [['id' => 1, 'kind' => 'place_building', 'target' => '3001867502']]]]);
        $pat = $this->person('Pat');
        $this->saved($pat, ['lat' => 40.6849, 'lng' => -73.9807]);
        $html = $this->as($pat)->get('/my/places')->assertOk()
            ->assertSee('<p class="db-place-ids mb-1">BIN 3425041 · BBL 3001867502</p>', false)
            ->assertSeeInOrder(['<summary>Rename</summary>', '<summary>Change address</summary>', '<summary>Remove</summary>'], false)
            ->assertSee('Hear when things change here')->assertDontSee('Follow what changes')
            ->assertSee('Following your building, 509 Pacific Street, Brooklyn')->assertDontSee('Following Your building')
            ->assertSee('href="' . route('my.dashboard', ['from' => ['places']]) . '"', false)
            ->assertSee('is set on <a href="' . route('my.following') . '">Following</a>', false)
            ->getContent();
        $this->assertStringNotContainsString('db-badge-info ms-1">Home</span>', $html, 'a place named Home carries no second Home badge');
        $this->assertStringNotContainsString('Rename, change the address', $html);

        $this->as($pat)->post('/my/places', ['name' => 'Work', 'label' => 'x'])->assertRedirect(route('my.places', ['add' => 1]));
        $add = $this->as($pat)->withSession(['place_address_error' => 'We could not find that address in New York City. Start typing it and pick it from the list.'])
            ->get('/my/places?add=1')->assertOk()->getContent();
        $this->assertMatchesRegularExpression('#<title>Add a place · Places#', $add, 'the tab says what the page is');
        $this->assertMatchesRegularExpression('#aria-describedby="addError"\s+aria-invalid="true"#', $add, 'the field is marked invalid');
        $this->assertTrue(strpos($add, 'id="addError"') < strpos($add, 'id="addSave"'), 'the error sits under the field, above Save');
    }

    public function test_the_band_shrinks_to_a_line_once_everything_is_followed_and_moving_stops_near(): void
    {
        $pat = $this->person('Pat');
        $this->saved($pat, ['lat' => 40.6849, 'lng' => -73.9807]);
        $id = (int) DB::connection('accounts')->table('person_places')->value('id');
        $follows = [['id' => 1, 'kind' => 'place_building', 'target' => '3001867502'], ['id' => 2, 'kind' => 'place_district', 'target' => 'cc:33'],
                    ['id' => 3, 'kind' => 'place_district', 'target' => 'cd:302'], ['id' => 4, 'kind' => 'near', 'target' => (string) $id],
                    ['id' => 5, 'kind' => 'place_district', 'target' => 'sd:15']];
        $this->api(['/get/place/' => self::PLACE, '/follows/mine' => ['ok' => true, 'follows' => $follows],
                    '/get/building/' => ['available' => true, 'found' => false]]);
        $this->as($pat)->get('/my/places')->assertOk()->assertSee('You follow 5 things here')->assertDontSee('Follow these')
            ->assertSee('Following Council District 33');
        $this->as($pat)->post('/my/places/' . $id, ['action' => 'address', 'label' => '1 Centre Street, Manhattan', 'bin' => '1001389', 'bbl' => '1001210001'])
            ->assertSessionHas('my_ok');
        $this->assertCount(1, $this->posts('/follows/mine/4'), 'the old point\'s near follow is stopped');
        $row = DB::connection('accounts')->table('person_places')->first();
        $this->assertSame(['1001389', null, null], [$row->bin, $row->cc, $row->lat], 'nothing of the old address stays');
    }
}
