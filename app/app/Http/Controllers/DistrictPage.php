<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\DistDatasets;
use App\Custom\DistrictName;
use Illuminate\Support\Facades\Cache;

/**
 * A district page for the 12 boundary sets the original /districts pages never had (owner, 2026-11-12;
 * Phase 3 of docs/MAP-CONVERGENCE-PLAN.md; handoffs/MAP1-PARITY-2026-11.md item 4): boroughs, police
 * precincts, fire battalions, sanitation, health center, State Assembly and Senate, congressional,
 * election districts, business improvement districts, ZIP codes and census tracts.
 *
 * In Databook's frame, never the legacy /districts view (the four original types keep theirs, which the
 * owner asked to keep as it is). The page: the shape on a map, "View on the city map", the districts it
 * overlaps (both shares) and its census figures. Every part loads after the page and says when it could
 * not be read. Election districts and tracts are `noindex` and out of the sitemap (the plan's terms:
 * thousands of thin pages, reached from overlaps and search, not crawled).
 */
class DistrictPage extends Controller
{
    public function show($type, $id, $dslug = null)
    {
        $def = DistrictName::defs()[$type] ?? null;
        abort_unless($def && ($def['page'] ?? null) === 'new', 404);
        $shape = self::shape($type, $id);
        abort_unless($shape, 404);
        $name = DistrictName::shapeName($type, $shape['props']);
        return response()->view('district', [
            'pagetitle' => $name . ' · ' . $def['plural'],
            'metaDescription' => "{$name}, New York City: what the City records for it, from budget requests and Council funding to capital projects, facilities and schools.",
            'type' => $type,
            'id' => $id,
            'def' => $def,
            'name' => $name,
            'borough' => $shape['props']['borough'] ?? null,
            'geometry' => $shape['geometry'],
            'noindex' => !($def['index'] ?? true),
            'censusUrl' => DatabookAPI::url('/get/district-data/' . rawurlencode($type) . '/' . rawurlencode($id) . '/census'),
            // The NYC Open Data tabs this type has (api/modules/opendata.py; none for some types: the card hides).
            'dataUrl' => DatabookAPI::url('/get/district-data/' . rawurlencode($type) . '/' . rawurlencode($id) . '/opendata'),
            'columnLabels' => self::columnLabels(),
        ]);
    }

    /**
     * Each tab's column headings, [key => [field => heading]], from the one registry that names them
     * (DistDatasets::OPEN_DATA `cols`): "Offence", never the source's field name "ofns_desc".
     */
    public static function columnLabels(): array
    {
        $out = [];
        foreach (DistDatasets::OPEN_DATA as $key => $s)
            foreach ($s['cols'] as $c)
                $out[$key][$c[1]] = $c[0];
        return $out;
    }

    /**
     * A type's index (/districts/{type}; the Districts submenu, owner 2026-11-12): every district of the
     * set, by name, each linking to its page, and all of them on a map (the set's own file, drawn in the
     * browser). The list is read from the file once per release and cached.
     */
    public function index($type)
    {
        $def = DistrictName::defs()[$type] ?? null;
        abort_unless($def && ($def['page'] ?? null) === 'new', 404);
        $list = self::all($type);
        abort_unless($list, 404);
        return response()->view('district-index', [
            'pagetitle' => $def['plural'] . ' · Districts',
            'type' => $type,
            'def' => $def,
            'districts' => $list,
            'noindex' => !($def['index'] ?? true),
        ]);
    }

    /** [[id, name, href], ...] for every district of a set, in natural order of name. */
    public static function all(string $type): array
    {
        $fn = public_path("data/{$type}.geojson");
        if (!is_file($fn))
            return [];
        return Cache::rememberForever("dindex:{$type}:" . filemtime($fn), function () use ($fn, $type) {
            $prop = DistrictName::defs()[$type]['id'] ?? 'nameCol';
            $out = [];
            foreach (self::features($fn) as $f) {
                $sid = trim((string) ($f['properties'][$prop] ?? ''));
                if ($sid === '' || isset($out[$sid]))
                    continue;
                $name = DistrictName::shapeName($type, $f['properties']);
                $out[$sid] = [$sid, $name, DistrictName::href($type, $sid, $name)];
            }
            $out = array_values($out);
            usort($out, fn ($a, $b) => strnatcasecmp($a[1], $b[1]));
            return $out;
        });
    }

    /**
     * One district's shape and properties from its boundary file (app/public/data/<type>.geojson),
     * features with the same id merged (a ZIP code split in the file is one ZIP code). The file is
     * parsed once per release (its mtime) and every district cached on its own, so a page reads one
     * small entry, never the 10 MB election-district file.
     */
    public static function shape(string $type, string $id): ?array
    {
        $fn = public_path("data/{$type}.geojson");
        if (!is_file($fn))
            return null;
        $ver = filemtime($fn);
        $key = fn ($i) => "dshape:{$type}:{$ver}:" . md5($i);
        $hit = Cache::get($key($id));
        if ($hit !== null || Cache::has("dshape-built:{$type}:{$ver}"))
            return $hit ?: null;
        $prop = DistrictName::defs()[$type]['id'] ?? 'nameCol';
        // Each district is cached as it is read (only the ids are held), so memory stays one feature;
        // an id seen again (a ZIP code split across features) is merged through the cache.
        $seen = [];
        foreach (self::features($fn) as $f) {
            $sid = trim((string) ($f['properties'][$prop] ?? ''));
            if ($sid === '' || empty($f['geometry']))
                continue;
            if (isset($seen[$sid])) {
                $prev = Cache::get($key($sid));
                $geoms = ($prev['geometry']['type'] ?? null) === 'GeometryCollection' ? $prev['geometry']['geometries'] : [$prev['geometry']];
                $geoms[] = $f['geometry'];
                Cache::forever($key($sid), ['props' => $prev['props'], 'geometry' => ['type' => 'GeometryCollection', 'geometries' => $geoms]]);
            } else {
                Cache::forever($key($sid), ['props' => $f['properties'], 'geometry' => $f['geometry']]);
                $seen[$sid] = true;
            }
        }
        Cache::forever("dshape-built:{$type}:{$ver}", true);
        return Cache::get($key($id)) ?: null;
    }

    /**
     * A GeoJSON FeatureCollection's features ONE AT A TIME. ⚠ json_decode of the whole election-district
     * file (9.8 MB of text) needs more than PHP's 128 MB memory limit, measured 2026-11-12; this walks the
     * text once (braces outside strings) and decodes each feature alone. The four files are laid out
     * differently (one feature per line, all on one line, spaced), so it reads structure, not lines.
     */
    public static function features(string $fn): \Generator
    {
        $s = file_get_contents($fn);
        $at = strpos($s, '"features"');
        $at = $at === false ? false : strpos($s, '[', $at);
        if ($at === false)
            return;
        $n = strlen($s);
        $depth = 0;
        $start = null;
        $inStr = false;
        for ($i = $at + 1; $i < $n; $i++) {
            $c = $s[$i];
            if ($inStr) {
                if ($c === '\\') $i++;
                elseif ($c === '"') $inStr = false;
                continue;
            }
            if ($c === '"') { $inStr = true; continue; }
            if ($c === '{') { if ($depth++ === 0) $start = $i; continue; }
            if ($c === '}' && --$depth === 0) {
                $f = json_decode(substr($s, $start, $i - $start + 1), true);
                if (is_array($f))
                    yield $f;
                continue;
            }
            if ($c === ']' && $depth === 0)
                return;
        }
    }
}
