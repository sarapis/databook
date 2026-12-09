<?php

namespace App\Custom;

/**
 * The /map's tile set as the server sees it (api/modules/maptiles.py builds it monthly; map-tiles/build.sh
 * swaps current.json last). Read here so a page can draw Databook's own basemap from its FIRST line of map
 * code: the Mapbox-era pages create their map and register `map.on('load')` synchronously, so the style must
 * be known before the map exists (2026-11-17, Mapbox GL → MapLibre).
 *
 * Only the two names the basemap needs leave this class, each checked against the shape build.sh writes, so
 * a damaged file can never put anything else into a page. No file, or a bad one: null, and the page falls
 * back to OpenStreetMap's raster tiles (public/js/db-basemap.js), as /map does.
 */
class MapTiles
{
    /** The directory nginx serves at /map-tiles/ (the app mounts the same host folder read-only). */
    public static function dir(): string
    {
        return rtrim(env('MAP_TILES_DIR', '/srv/map-tiles'), '/');
    }

    /** ['basemap' => 'basemap-<stamp>.pmtiles', 'assets' => 'assets-<sha>'], or null. */
    public static function basemap(): ?array
    {
        $fn = self::dir() . '/current.json';
        if (!is_readable($fn))
            return null;
        $t = json_decode((string) @file_get_contents($fn), true);
        if (!is_array($t))
            return null;
        $basemap = $t['basemap'] ?? null;
        $assets = $t['assets'] ?? null;
        if (!is_string($basemap) || !preg_match('/^basemap-[0-9]{12}\.pmtiles$/', $basemap))
            return null;
        if (!is_string($assets) || !preg_match('/^assets-[0-9a-f]{40}$/', $assets))
            return null;
        return ['basemap' => $basemap, 'assets' => $assets];
    }

    /**
     * Each district set's own tile file (map-tiles/build.sh, a file per set with a `labels` layer), so any
     * map draws boundaries as /map does: [code => 'boundary-<code>-<stamp>.pmtiles'] for the codes
     * district_types.json defines, every name checked against build.sh's shape. No file, or none: [], and
     * a map reads the set's whole GeoJSON instead (DBBasemap.boundary, public/js/db-basemap.js).
     */
    public static function boundaries(): array
    {
        $fn = self::dir() . '/current.json';
        if (!is_readable($fn))
            return [];
        $t = json_decode((string) @file_get_contents($fn), true);
        if (!is_array($t) || !is_array($t['boundaries'] ?? null))
            return [];
        $defs = DistrictName::defs();
        $out = [];
        foreach ($t['boundaries'] as $code => $file)
            if (is_string($code) && isset($defs[$code]) && is_string($file)
                && preg_match('/^boundary-' . preg_quote($code, '/') . '-[0-9]{12}\.pmtiles$/', $file))
                $out[$code] = $file;
        return $out;
    }

    /**
     * The Capital Planning map's overlay groups (map-tiles/build.sh; api/modules/maptiles.OVERLAYS): [group =>
     * 'overlay-<group>-<stamp>.pmtiles'], every name checked against build.sh's shape. A group missing this
     * month is simply absent, and the page offers no layer it cannot fill.
     */
    public static function overlays(): array
    {
        $fn = self::dir() . '/current.json';
        if (!is_readable($fn))
            return [];
        $t = json_decode((string) @file_get_contents($fn), true);
        if (!is_array($t) || !is_array($t['overlays'] ?? null))
            return [];
        $out = [];
        foreach ($t['overlays'] as $group => $file)
            if (is_string($group) && preg_match('/^[a-z]+$/', $group) && is_string($file)
                && preg_match('/^overlay-' . $group . '-[0-9]{12}\\.pmtiles$/', $file))
                $out[$group] = $file;
        return $out;
    }

    /**
     * What a map needs to draw any district set (window.DB_BOUNDARIES, sub/maplibre): its plural label,
     * the zoom it is named from (district_types.json `labelzoom`) and its tile file, or null for the
     * GeoJSON fallback.
     */
    public static function boundarySets(): array
    {
        $tiles = self::boundaries();
        $out = [];
        foreach (DistrictName::defs() as $code => $d)
            $out[$code] = ['label' => $d['plural'] ?? $code, 'labelZoom' => $d['labelzoom'] ?? 13,
                'tiles' => $tiles[$code] ?? null];
        return $out;
    }
}
