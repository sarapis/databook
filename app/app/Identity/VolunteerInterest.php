<?php

namespace App\Identity;

use Illuminate\Support\Facades\DB;
use Throwable;

/**
 * Whether a signed-in person wants to volunteer (owner, 2026-11-08: "they should indicate their
 * interest in volunteering and if so be offered it"). null = not asked yet; true = offered the
 * application (/my/volunteer); false = "no thanks", remembered, never asked again on /my.
 */
class VolunteerInterest
{
    public static function of(int $personId): ?bool
    {
        try {
            $v = DB::connection('accounts')->table('volunteer_interest')->where('person_id', $personId)->value('interested');
        } catch (Throwable $e) {
            return null;
        }
        return $v === null ? null : (bool) $v;
    }

    public static function set(int $personId, bool $interested): void
    {
        DB::connection('accounts')->table('volunteer_interest')->updateOrInsert(['person_id' => $personId],
            ['interested' => $interested, 'decided_at' => now()]);
    }

    /** An account deleted (App\Identity\AccountDeletion). */
    public static function forget(int $personId): void
    {
        if (DB::connection('accounts')->getSchemaBuilder()->hasTable('volunteer_interest'))
            DB::connection('accounts')->table('volunteer_interest')->where('person_id', $personId)->delete();
    }
}
