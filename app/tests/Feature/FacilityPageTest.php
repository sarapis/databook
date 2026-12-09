<?php

namespace Tests\Feature;

use Tests\TestCase;

/**
 * /facility/{uid} (Facility::show; routers/facilities.py; Following plan §6d): one Facilities Database row, its
 * building, the capital projects mapped at it, and Follow. The api is a stub that records each call.
 */
class FacilityPageTest extends TestCase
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

    private function api(array $routes, int $status = 200): void
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_STATUS' => (string) $status]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private const FAC = ['available' => true, 'near_metres' => 121, 'facility' => [
        'uid' => 'abc123def456', 'facname' => 'PS 321 WILLIAM PENN', 'facdomain' => 'EDUCATION, CHILD WELFARE, AND YOUTH',
        'facgroup' => 'SCHOOLS (K-12)', 'facsubgrp' => 'PUBLIC K-12 SCHOOLS', 'factype' => 'ELEMENTARY SCHOOL - PUBLIC',
        'address' => '180 7 AVENUE', 'city' => 'BROOKLYN', 'boro' => 'BROOKLYN', 'zipcode' => '11215',
        'latitude' => 40.6707, 'longitude' => -73.9787, 'bin' => '3025000', 'bbl' => '3010850001', 'cd' => '306', 'council' => '39',
        'schooldist' => '15', 'policeprct' => '78', 'capacity' => '1400', 'captype' => 'SEATS', 'optype' => 'PUBLIC',
        'opname' => 'NYC DEPARTMENT OF EDUCATION', 'overlevel' => 'CITY', 'overagency' => 'NYC DEPARTMENT OF EDUCATION',
        'overabbrev' => 'NYCDOE', 'datasource' => 'DOE_LCGMS', 'org_id' => '1234', 'org_name' => 'Department of Education'],
        'capital' => [['agency_key' => 'SCA', 'fms_id' => 'E1234', 'description' => 'Roof replacement', 'agency_name' => 'School Construction Authority',
            'current_phase' => 'Construction', 'forecast_completion' => '2027-06-30', 'metres' => 14]]];

    public function test_the_page_states_the_record_its_building_and_the_capital_work_at_it(): void
    {
        config(['services.turnstile.site_key' => 'site-key']);
        $this->api(['/get/facility/abc123def456' => self::FAC]);
        $html = $this->get('/facility/abc123def456')->assertOk()->assertSee('PS 321 William Penn')
            ->assertSee('180 7 Avenue, Brooklyn')->assertSee('BIN 3025000', false)
            ->assertSee(route('building', ['bin' => '3025000']), false)
            ->assertSee('Roof replacement')->assertSee('mapped 14 m away')->assertSee('within about 121 metres')
            ->assertSee('1,400 seats')->assertSee('not whether the facility is open today')
            ->assertSee(route('orgProfile', ['id' => '1234', 'orgslug' => 'department-of-education']), false)
            ->getContent();
        $this->assertStringContainsString('name="kind" value="facility"', $html);
        $this->assertStringContainsString('name="bbl" value="3010850001"', $html);
        $this->assertStringContainsString('id="facilityMap"', $html);
    }

    public function test_an_unknown_facility_is_404_and_an_unreadable_one_503_never_not_found(): void
    {
        $this->api(['/get/facility/' => ['available' => false, 'reason' => 'Unknown facility.']], 404);
        $this->get('/facility/zzz999zzz')->assertNotFound();
        $this->api(['/get/facility/' => ['available' => false, 'reason' => 'This facility could not be read just now.']], 503);
        $this->get('/facility/abc123def456')->assertStatus(503)->assertSee('could not be read just now');
        $this->get("/facility/a'b")->assertNotFound();
    }

    public function test_capital_work_unreadable_is_said_and_the_record_still_shows(): void
    {
        $this->api(['/get/facility/abc123def456' => ['capital' => null] + self::FAC]);
        $this->get('/facility/abc123def456')->assertOk()->assertSee('PS 321 William Penn')->assertSee('Capital projects could not be read just now.');
    }
}
