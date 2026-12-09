<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * Your records in City open data (WORKSPACE-PLAN §4): the public rows a person picked as theirs (Civil
 * List, payroll, eligible lists, City Record personnel notices), each kept as its source and its key (the row's published columns,
 * as the api's modules/yourrecords makes them). Private: read only on the person's own Work tab;
 * the keys go to the api only in a POST body, to read those rows back. Never logged.
 */
class YourRecords
{
    public const SOURCES = ['civil_list', 'payroll', 'eligible_list', 'personnel_notice'];
    public const MAX = 100;

    /** [['id'=>…, 'source'=>…, 'key'=>…], …] oldest first, or [] when unread. */
    public static function of(int $personId): array
    {
        try {
            return DB::connection('accounts')->table('person_record')->where('person_id', $personId)->orderBy('id')
                ->get(['id', 'source', 'row_key'])->map(fn ($r) => ['id' => (int) $r->id, 'source' => $r->source, 'key' => $r->row_key])->all();
        } catch (Throwable $e) {
            return [];
        }
    }

    /** A picked row as posted ("source|key"), checked for shape (the api checks the key itself). */
    public static function clean($raw): ?array
    {
        if (!is_string($raw) || strlen($raw) > 640 || !str_contains($raw, '|'))
            return null;
        [$source, $key] = explode('|', $raw, 2);
        $k = json_decode($key, true);
        return in_array($source, self::SOURCES, true) && is_array($k) && $k !== [] && strlen($key) <= 600
            ? ['source' => $source, 'key' => $key] : null;
    }

    /** Keep the picked rows; returns how many were added (duplicates and the cap are skipped). */
    public static function add(int $personId, array $picked): int
    {
        $have = count(self::of($personId));
        $n = 0;
        foreach ($picked as $p) {
            if ($have + $n >= self::MAX)
                break;
            $n += DB::connection('accounts')->table('person_record')->insertOrIgnore(
                ['person_id' => $personId, 'source' => $p['source'], 'row_key' => $p['key'], 'added_at' => now()]);
        }
        return $n;
    }

    public static function remove(int $personId, int $id): void
    {
        DB::connection('accounts')->table('person_record')->where('person_id', $personId)->where('id', $id)->delete();
    }

    /** An account deleted (App\Identity\AccountDeletion): every saved record goes. */
    public static function forgetAll(int $personId): void
    {
        if (DB::connection('accounts')->getSchemaBuilder()->hasTable('person_record'))
            DB::connection('accounts')->table('person_record')->where('person_id', $personId)->delete();
    }
}
