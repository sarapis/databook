<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * One person per email address (review 2026-11-20 L26). `person.email` had a plain index, so two
 * first sign-ins for one address (or a sign-in racing an answer by reply) could each find nobody
 * and each insert a person; App\Identity\People::holderOf now inserts ON CONFLICT DO NOTHING
 * against this index and reads the one holder back. On the `accounts` connection. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_20_000000_person_email_unique.php
 *
 * ⚠ REFUSES, loudly, while two people already hold one address (case-insensitively): building the
 *   index would fail on them anyway, and which person keeps the address is an admin's call (their
 *   grants, identities and contributions follow the person). The error names the person ids; merge
 *   or re-address them, then run it again. It names ids, never addresses.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $db = DB::connection($this->connection);
        $dupes = $db->table('person')->selectRaw('lower(email) AS e, count(*) AS n, min(id) AS first_id, max(id) AS last_id')
            ->groupByRaw('lower(email)')->havingRaw('count(*) > 1')->limit(20)->get();
        if ($dupes->isNotEmpty())
            throw new RuntimeException('person_email_unique: ' . $dupes->count() . ' address(es) are held by more than one person '
                . '(person ids ' . $dupes->map(fn ($d) => "{$d->first_id}..{$d->last_id} ({$d->n})")->implode(', ')
                . '). Merge or re-address them, then run this migration again.');
        $db->statement('CREATE UNIQUE INDEX IF NOT EXISTS person_email_lower_unique ON person (lower(email))');
    }

    public function down(): void
    {
        DB::connection($this->connection)->statement('DROP INDEX IF EXISTS person_email_lower_unique');
    }
};
