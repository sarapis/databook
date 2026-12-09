<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;

/**
 * /facility/{uid}: one facility from City Planning's Facilities Database (docs/FOLLOWING-EXPANSION-PLAN.md §6d,
 * Phase 5; routers/facilities.py): what it is, who runs and oversees it, its building, the capital projects mapped
 * at it, and Follow. Public data, a public page. A failed read is "unavailable" (503), never "not found".
 */
class Facility extends Controller
{
    public function show(string $uid)
    {
        $r = DatabookAPI::reqOCE('/get/facility/' . rawurlencode($uid), 15);
        if (is_array($r) && !($r['available'] ?? false) && ($r['reason'] ?? '') === 'Unknown facility.')
            abort(404);
        $f = is_array($r) && ($r['available'] ?? false) ? ($r['facility'] ?? null) : null;
        $name = $f ? self::title((string) ($f['facname'] ?? '')) : 'Facility';
        return response()->view('facility', [
            'pagetitle' => $name . ' · Facility',
            'uid' => $uid,
            'f' => $f,
            'name' => $name,
            'capital' => $f ? ($r['capital'] ?? null) : null,
            'nearMetres' => (int) ($r['near_metres'] ?? 120),
            'map' => $f && is_numeric($f['latitude'] ?? null) && is_numeric($f['longitude'] ?? null)
                ? ['lat' => (float) $f['latitude'], 'lng' => (float) $f['longitude']] : null,
        ], $f ? 200 : 503);
    }

    /** The words FacDB's capitals keep: the api's twin is modules/follows.FACILITY_ACRONYMS. */
    private const ACRONYMS = ['NYC', 'NYPL', 'BPL', 'QPL', 'NYPD', 'FDNY', 'DSNY', 'NYCHA', 'CUNY', 'SUNY', 'YMCA', 'YWCA', 'HHC', 'DOE', 'ACS',
        'DHS', 'HRA', 'DFTA', 'PAL', 'PS', 'IS', 'MS', 'HS', 'JHS', 'CBO', 'SCA', 'DOT', 'DEP', 'DCP'];

    private static function acronym(string $w): bool
    {
        $core = preg_replace('/[^A-Z]/', '', $w);
        return $core !== '' && (in_array($core, self::ACRONYMS, true) || strlen($core) <= 2 || !preg_match('/[AEIOU]/', $core));
    }

    /** FacDB writes names in capitals; read them in title case, keeping short all-capital words (PS, NYPL, DSNY). */
    public static function title(string $s): string
    {
        $s = trim(preg_replace('/\s+/', ' ', $s));
        if ($s === '' || $s !== mb_strtoupper($s))
            return $s;
        return implode(' ', array_map(fn ($w) => self::acronym($w) ? $w : mb_convert_case(mb_strtolower($w), MB_CASE_TITLE), explode(' ', $s)));
    }
}
