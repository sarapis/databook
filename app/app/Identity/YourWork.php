<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * Your work (docs/WHERE-I-WORK-PLAN.md §2, WORKSPACE-PLAN §4): the job a person says is theirs, a
 * civil service title and an agency, and the salary rate they kept (the picked Civil List row's, or
 * typed). Mirrors YourPlace. Private: only the person's own Work tab reads it (accounts DB, never
 * granted to the api); only the title code and the org id, which are public, are sent to the api.
 * A claim unlocks nothing and proves nothing: anyone may say any job is theirs.
 */
class YourWork
{
    public static function of(int $personId): ?array
    {
        try {
            $r = DB::connection('accounts')->table('person_work')->where('person_id', $personId)->first();
        } catch (Throwable $e) {
            return null;                       // the table is not there yet: no job, never an error
        }
        return $r ? (array) $r : null;
    }

    /** The values as kept, or null when the title or the agency is not a valid key. */
    public static function clean(array $in): ?array
    {
        $code = strtoupper(preg_replace('/[^0-9A-Za-z]/', '', (string) ($in['title_code'] ?? '')));
        $org = (string) ($in['org_id'] ?? '');
        if ($code === '' || strlen($code) > 5 || !preg_match('/^\d{1,10}$/', $org) || (int) $org > 2147483647)
            return null;
        $out = ['title_code' => str_pad($code, 5, '0', STR_PAD_LEFT), 'org_id' => (int) $org,
                'salary_rate' => null, 'rate_year' => null];
        $rate = str_replace([',', '$', ' '], '', (string) ($in['salary_rate'] ?? ''));
        if (empty($in['drop_rate']) && is_numeric($rate) && (float) $rate > 0 && (float) $rate < 10000000) {
            $out['salary_rate'] = round((float) $rate, 2);
            $year = (string) ($in['rate_year'] ?? '');
            $out['rate_year'] = preg_match('/^\d{4}$/', $year) ? $year : 'typed';
        }
        return $out;
    }

    public static function save(int $personId, array $work): void
    {
        DB::connection('accounts')->table('person_work')->updateOrInsert(['person_id' => $personId], $work + ['updated_at' => now()]);
    }

    public static function forget(int $personId): void
    {
        DB::connection('accounts')->table('person_work')->where('person_id', $personId)->delete();
    }

    // ── The situation (WORKSPACE-PLAN §4): staff, prospective, vendor, any combination ─────────

    public const MAX_WANTED = 10;

    /** The situation as kept, with defaults; a saved job alone means "I work for the City". */
    public static function situationOf(int $personId, ?array $job = null): array
    {
        $out = ['staff' => $job !== null, 'prospective' => false, 'vendor' => false, 'wanted_titles' => [], 'vendor_id' => null, 'saved' => false];
        try {
            $r = DB::connection('accounts')->table('person_work_situation')->where('person_id', $personId)->first();
        } catch (Throwable $e) {
            return $out;
        }
        if (!$r)
            return $out;
        $wanted = json_decode((string) $r->wanted_titles, true);
        return ['staff' => (bool) $r->staff, 'prospective' => (bool) $r->prospective, 'vendor' => (bool) $r->vendor,
                'wanted_titles' => is_array($wanted) ? array_values(array_filter($wanted, fn ($c) => is_string($c) && preg_match('/^[0-9A-Z]{5}$/', $c))) : [],
                'vendor_id' => $r->vendor_id ?: null, 'saved' => true];
    }

    /** A title code as kept (padded, upper-case), or null. */
    public static function titleCode($raw): ?string
    {
        $code = strtoupper(preg_replace('/[^0-9A-Za-z]/', '', (string) $raw));
        return $code !== '' && strlen($code) <= 5 ? str_pad($code, 5, '0', STR_PAD_LEFT) : null;
    }

    /** A PASSPort supplier id as kept, or null. */
    public static function vendorId($raw): ?string
    {
        $id = preg_replace('/[^0-9]/', '', (string) $raw);
        return $id !== '' && strlen($id) <= 12 ? $id : null;
    }

    /** Merge `$changes` into the kept situation (only the known keys, each checked). */
    public static function saveSituation(int $personId, array $changes): void
    {
        $cur = self::situationOf($personId);
        foreach (['staff', 'prospective', 'vendor'] as $k)
            if (array_key_exists($k, $changes))
                $cur[$k] = (bool) $changes[$k];
        if (array_key_exists('wanted_titles', $changes))
            $cur['wanted_titles'] = array_slice(array_values(array_unique(array_filter(array_map([self::class, 'titleCode'], (array) $changes['wanted_titles'])))), 0, self::MAX_WANTED);
        if (array_key_exists('vendor_id', $changes))
            $cur['vendor_id'] = $changes['vendor_id'] === null ? null : self::vendorId($changes['vendor_id']);
        DB::connection('accounts')->table('person_work_situation')->updateOrInsert(['person_id' => $personId], [
            'staff' => $cur['staff'], 'prospective' => $cur['prospective'], 'vendor' => $cur['vendor'],
            'wanted_titles' => json_encode($cur['wanted_titles']), 'vendor_id' => $cur['vendor_id'], 'updated_at' => now()]);
    }

    /**
     * Which of the api's pay bands holds the kept rate, or null: the "You" marker is placed HERE, in
     * the app, so the rate never goes to the api (WHERE-I-WORK-PLAN §2). The top band includes its end.
     */
    public static function bandOf(?float $rate, array $bands): ?int
    {
        if ($rate === null || !$bands)
            return null;
        $last = count($bands) - 1;
        foreach ($bands as $i => $b)
            if ($rate >= (float) $b['from'] && ($rate < (float) $b['to'] || ($i === $last && $rate <= (float) $b['to'])))
                return $i;
        return null;
    }

    /** An account deleted (App\Identity\AccountDeletion): the job and the situation both go. */
    public static function forgetAll(int $personId): void
    {
        self::forget($personId);
        if (DB::connection('accounts')->getSchemaBuilder()->hasTable('person_work_situation'))
            DB::connection('accounts')->table('person_work_situation')->where('person_id', $personId)->delete();
    }
}
