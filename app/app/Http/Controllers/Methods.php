<?php

namespace App\Http\Controllers;

use App\Custom\DatabookAPI;
use App\Custom\MethodsCatalog;
use App\Custom\SourceFiles;
use Illuminate\Support\Facades\Cache;

/**
 * Sources and methods (/about/methods, owner 2026-10-27): where every section's data comes
 * from, how fresh it is and what it cannot tell you. The words are App\Custom\MethodsCatalog;
 * every date and dataset id is read live: the registry (/get/datasets/all, the City's own
 * date included) and the source files (/provenance/sources) for what is not on Open Data.
 * Procurement's detailed account stays at /procurement/data-sources, linked from here.
 */
class Methods extends Controller
{
    public const TTL = 600;
    public const FAIL_TTL = 60;

    public function show()
    {
        $registry = self::registry();
        // "*" is every recorded file (copies included, which a named request refuses), the
        // same cached call as Database tables; lake domains are only ever named.
        $files = SourceFiles::for(['*']) + SourceFiles::for(MethodsCatalog::lakeDomains());
        $sections = [];
        foreach (MethodsCatalog::SECTIONS as $key => $s) {
            $s['key'] = $key;
            $s['datasets'] = MethodsCatalog::datasets($s, $registry, $files);
            $sections[] = $s;
        }
        return view('about.methods', [
            'pagetitle' => 'Sources and methods', 'metaDescription' => 'Every dataset Databook reads from New York City: who publishes it, how often it is refreshed, and how Databook loads and checks it.', 
            'sections'  => $sections,
            'available' => (bool) $registry,
        ]);
    }

    /** table_name => registry row; [] when the api is down (cached a minute, not ten). */
    private static function registry(): array
    {
        $hit = Cache::get('methods:registry:v1');
        if (is_array($hit))
            return $hit;
        $rows = DatabookAPI::req('/get/datasets/all');
        $out = [];
        foreach (is_array($rows) ? $rows : [] as $r)
            if (is_array($r) && !empty($r['Label']))
                $out[$r['Label']] = $r;
        Cache::put('methods:registry:v1', $out, $out ? self::TTL : self::FAIL_TTL);
        return $out;
    }
}
