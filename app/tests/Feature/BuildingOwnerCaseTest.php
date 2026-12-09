<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * /building and /owner name a building and its owner in normal case (owner, 2026-12-04): "121 CENTRAL PARK WEST"
 * reads "121 Central Park West" and "THE HENDRIK CONDOMINIUM" reads "The Hendrik Condominium", as /my/places
 * shows them (App\Custom\DisplayCase, the one rule; app/tests/fixtures/display-case.json). Display only: the
 * links still carry the BIN and BBL. The api is a stub that answers the City's capitals.
 */
class BuildingOwnerCaseTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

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

    private function api(array $routes): void
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private const LANDLORD = ['corp' => 'THE HENDRIK CONDOMINIUM', 'head_officer' => 'BENJAMIN DOLLER',
        'business_address' => '909 THIRD AVENUE, New York NY 10022', 'registrations' => 2];
    private const CORPORATE = ['entity_name' => "MCDONALD'S CORPORATION", 'entity_type' => 'DOMESTIC BUSINESS CORPORATION',
        'filing_date' => '04/06/1961', 'dos_id' => '136908', 'ceo_name' => "O'BRIEN, TIMOTHY", 'registered_agent' => 'A TO Z REALTY CORP'];

    public function test_the_building_page_names_the_building_and_its_owner_in_normal_case(): void
    {
        $this->api(['/get/building/1028637' => [
            'available' => true, 'found' => true, 'bin' => '1028637', 'bbl' => '1011250025', 'borough' => 'MN',
            'address' => '121 CENTRAL PARK WEST', 'lat' => 40.7766, 'lng' => -73.9762,
            'assessment' => ['owner' => 'THE DAKOTA INC.', 'owner_type' => 'Private'],
            'owner' => ['landlord' => self::LANDLORD, 'corporate' => self::CORPORATE, 'vendor' => null,
                'portfolio' => ['building_count' => 2, 'units_total' => 90, 'units_known' => 2, 'units_capped' => false, 'more' => 0,
                    'buildings' => [['bbl' => '1011250025', 'address' => '121 CENTRAL PARK WEST', 'bin' => '1028637', 'units' => 83, 'open_violations' => 0],
                                    ['bbl' => '1019410029', 'address' => '2300 ADAM C POWELL BLVD', 'bin' => '1058892', 'units' => 8, 'open_violations' => 8]]]],
        ]]);
        $html = $this->get('/building/1028637')->assertOk()->getContent();
        foreach (['121 Central Park West', 'The Dakota Inc.', 'The Hendrik Condominium', 'Benjamin Doller',
                  '909 Third Avenue, New York NY 10022', "McDonald&#039;s Corporation", "O&#039;Brien, Timothy", 'A to Z Realty Corp',
                  '2300 Adam C Powell Blvd', 'BIN 1058892 · BBL 1019410029', route('building', ['bin' => '1058892'])] as $s)
            $this->assertStringContainsString($s, $html, $s);
        $this->assertStringContainsString('<title>121 Central Park West · Building ·', $html);
        foreach (['121 CENTRAL PARK WEST', 'THE HENDRIK CONDOMINIUM', 'BENJAMIN DOLLER', '909 THIRD AVENUE', 'ADAM C POWELL BLVD'] as $s)
            $this->assertStringNotContainsString($s, $html, "$s is shown in the City's capitals");
    }

    public function test_the_owner_page_names_the_owner_and_its_buildings_in_normal_case(): void
    {
        $this->api(['/get/owner/1011250025' => [
            'available' => true, 'found' => true, 'landlord' => self::LANDLORD, 'corporate' => self::CORPORATE, 'vendor' => null,
            'totals' => ['buildings' => 2, 'units' => 91, 'units_known' => 2, 'open_violations' => 8, 'total_violations' => 9, 'evictions' => 0],
            'buildings' => [['bbl' => '1011250025', 'address' => '121 CENTRAL PARK WEST', 'bin' => '1028637', 'units' => 83, 'open_violations' => 0, 'lat' => 40.7766, 'lng' => -73.9762],
                            ['bbl' => '3024790028', 'address' => '433 MCGUINNESS BOULEVARD', 'bin' => '3412926', 'units' => 8, 'open_violations' => 8, 'lat' => 40.73, 'lng' => -73.95]],
            'trend' => null, 'trend_deferred' => false, 'lots_available' => true,
        ]]);
        $html = $this->get('/owner/1011250025')->assertOk()->getContent();
        foreach (['The Hendrik Condominium', 'Head officer Benjamin Doller', '909 Third Avenue, New York NY 10022',
                  "McDonald&#039;s Corporation", '121 Central Park West', '433 McGuinness Boulevard',
                  'BIN 3412926 · BBL 3024790028', route('building', ['bin' => '3412926'])] as $s)
            $this->assertStringContainsString($s, $html, $s);
        $this->assertStringContainsString('<title>The Hendrik Condominium · Owner portfolio ·', $html);
        foreach (['THE HENDRIK CONDOMINIUM', 'BENJAMIN DOLLER', '909 THIRD AVENUE', 'MCGUINNESS BOULEVARD', '121 CENTRAL PARK WEST'] as $s)
            $this->assertStringNotContainsString($s, $html, "$s is shown in the City's capitals");
    }
}
