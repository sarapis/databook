<?php

namespace Tests\Unit;

use App\Custom\MapTiles;
use Tests\TestCase;

/**
 * App\Custom\MapTiles hands the MapLibre pages the basemap's two file names from the tile set's
 * current.json, and nothing else: a missing or damaged file means OpenStreetMap's tiles, never a broken
 * page or a stray string in one.
 */
class MapTilesTest extends TestCase
{
    private string $dir;

    protected function setUp(): void
    {
        parent::setUp();
        $this->dir = sys_get_temp_dir() . '/maptiles-' . bin2hex(random_bytes(4));
        mkdir($this->dir);
        putenv("MAP_TILES_DIR={$this->dir}");
        $_ENV['MAP_TILES_DIR'] = $_SERVER['MAP_TILES_DIR'] = $this->dir;
    }

    protected function tearDown(): void
    {
        @unlink("{$this->dir}/current.json");
        @rmdir($this->dir);
        putenv('MAP_TILES_DIR');
        unset($_ENV['MAP_TILES_DIR'], $_SERVER['MAP_TILES_DIR']);
        parent::tearDown();
    }

    private function current(array $t): void
    {
        file_put_contents("{$this->dir}/current.json", json_encode($t));
    }

    public function test_it_reads_the_basemap_and_assets_and_nothing_else(): void
    {
        $this->current(['stamp' => '202611121936', 'basemap' => 'basemap-202611121936.pmtiles',
            'assets' => 'assets-' . str_repeat('a', 40), 'buildings' => 'buildings-202611121936.pmtiles']);
        $this->assertSame(['basemap' => 'basemap-202611121936.pmtiles', 'assets' => 'assets-' . str_repeat('a', 40)],
            MapTiles::basemap());
    }

    public function test_no_file_means_the_fallback(): void
    {
        $this->assertNull(MapTiles::basemap());
    }

    public function test_a_damaged_file_means_the_fallback(): void
    {
        file_put_contents("{$this->dir}/current.json", '{"basemap":');
        $this->assertNull(MapTiles::basemap());
    }

    public function test_a_name_of_any_other_shape_never_reaches_a_page(): void
    {
        foreach ([
            ['basemap' => '../../etc/passwd', 'assets' => 'assets-' . str_repeat('a', 40)],
            ['basemap' => 'basemap-202611121936.pmtiles', 'assets' => '"></script><script>alert(1)</script>'],
            ['basemap' => 'basemap-202611121936.pmtiles'],
        ] as $t) {
            $this->current($t);
            $this->assertNull(MapTiles::basemap(), json_encode($t));
        }
    }

    public function test_each_boundary_set_s_tile_file_reaches_a_map_and_nothing_else(): void
    {
        $this->current(['basemap' => 'basemap-202611181748.pmtiles', 'assets' => 'assets-' . str_repeat('a', 40),
            'boundaries' => ['sd' => 'boundary-sd-202611181748.pmtiles', 'cd' => 'boundary-cd-202611181748.pmtiles',
                'zz' => 'boundary-zz-202611181748.pmtiles',           // not a district type
                'pp' => 'boundary-cd-202611181748.pmtiles',           // another set's file
                'ed' => '../../etc/passwd', 'nta' => ['x']]]);
        $this->assertSame(['sd' => 'boundary-sd-202611181748.pmtiles', 'cd' => 'boundary-cd-202611181748.pmtiles'],
            MapTiles::boundaries());
        $sets = MapTiles::boundarySets();
        $this->assertCount(16, $sets, 'every district type, tiled or not');
        $this->assertSame('boundary-sd-202611181748.pmtiles', $sets['sd']['tiles']);
        $this->assertNull($sets['pp']['tiles'], 'no valid file: the GeoJSON fallback');
        $this->assertSame(11, $sets['sd']['labelZoom']);
    }

    public function test_no_tile_set_means_every_boundary_falls_back_to_its_file(): void
    {
        $this->assertSame([], MapTiles::boundaries());
        $this->assertNull(MapTiles::boundarySets()['cd']['tiles']);
    }

    public function test_an_overlay_group_s_tile_file_reaches_a_map_and_nothing_else(): void
    {
        $this->current(['basemap' => 'basemap-202611181748.pmtiles', 'assets' => 'assets-' . str_repeat('a', 40),
            'overlays' => ['zoning' => 'overlay-zoning-202611182200.pmtiles', 'flood' => 'overlay-flood-202611182200.pmtiles',
                'housing' => 'overlay-zoning-202611182200.pmtiles',      // another group's file
                'Bad' => 'overlay-Bad-202611182200.pmtiles', 'admin' => '../x.pmtiles']]);
        $this->assertSame(['zoning' => 'overlay-zoning-202611182200.pmtiles', 'flood' => 'overlay-flood-202611182200.pmtiles'],
            MapTiles::overlays());
    }

    public function test_no_overlays_built_means_none_offered(): void
    {
        $this->assertSame([], MapTiles::overlays());
        $this->current(['basemap' => 'basemap-202611181748.pmtiles', 'assets' => 'assets-' . str_repeat('a', 40)]);
        $this->assertSame([], MapTiles::overlays());
    }
}
