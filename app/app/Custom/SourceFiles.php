<?php

namespace App\Custom;

use Illuminate\Support\Facades\Cache;

/**
 * Where a page's data came from (owner, 2026-10-07): the City file each table was last
 * loaded from, its fetch time, SHA-256 and City URL, and whether the exact bytes are
 * downloadable here (pinned files only). Read from the api's public, read-only
 * /provenance/sources; drawn by <x-db.source-files>.
 *
 * Cached 10 minutes per set of tables (a failure only 60 s, and as an empty array, so a
 * page renders without the panel rather than with a wrong one). Arrays only: L13's
 * unserialization hardening refuses objects in the cache.
 */
class SourceFiles
{
    public const TTL = 600;
    public const FAIL_TTL = 60;

    /** @param list<string> $tables table names, or "lake:<domain>"; ["*"] for every table */
    public static function for(array $tables): array
    {
        $tables = array_values(array_unique(array_filter(array_map('strval', $tables))));
        if (!$tables)
            return [];
        $key = 'source-files:v1:' . implode(',', $tables);
        $hit = Cache::get($key);
        if (is_array($hit))
            return $hit;
        $r = DatabookAPI::reqOCE('/provenance/sources?tables=' . rawurlencode(implode(',', $tables)), 3);
        $ok = is_array($r) && ($r['available'] ?? false) && is_array($r['sources'] ?? null);
        $out = $ok ? $r['sources'] : [];
        Cache::put($key, $out, $ok ? self::TTL : self::FAIL_TTL);
        return $out;
    }

    /** What people call each source, where its table name says nothing. */
    public const LABELS = [
        'contracts' => 'PASSPort contracts (MOCS)',
        'vendors' => 'PASSPort vendors (MOCS)',
        'solicitations' => 'PASSPort solicitations (MOCS)',
        'checkbook_contract_value' => 'Checkbook contract values',
        'lake:spending' => 'Checkbook NYC spending',
    ];

    public static function label(string $table): string
    {
        return self::LABELS[$table] ?? $table;
    }
}
