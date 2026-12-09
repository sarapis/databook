<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

/*
 * Places (docs/WORKSPACE-PLAN.md §3, owner 2026-12-01): several saved addresses per person, each with
 * a name, ONE of them Home (the address used for "Who represents me"). On the `accounts` connection
 * beside the person (App\Identity\Places). Replaces `person_place` (one address), whose rows become
 * each person's Home here; `person_place` is left in place, unread, for one release. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_12_03_000000_create_person_places.php
 *
 * The point (lat, lng) is the building's, from Databook's building profile, kept so a `near` follow
 * can be made from the place (Following plan §6b). Private: never on a page but the person's own
 * /my/places, never in the api (no GRANT); a `near` follow carries a copy of the point in its own
 * private params, blanked when it stops.
 * ⚠ Deleting the person deletes their places (ON DELETE CASCADE), as the privacy note promises.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('person_places')) {
            $schema->create('person_places', function (Blueprint $t) {
                $t->id();
                $t->foreignId('person_id')->constrained('person')->cascadeOnDelete();
                $t->string('name', 40);
                $t->string('label', 200);
                $t->string('bin', 7)->nullable();
                $t->string('bbl', 10)->nullable();
                $t->string('cd', 3)->nullable();
                $t->string('cc', 2)->nullable();
                $t->string('sd', 2)->nullable();
                $t->decimal('lat', 9, 6)->nullable();
                $t->decimal('lng', 9, 6)->nullable();
                $t->boolean('is_home')->default(false);
                $t->timestampTz('created_at')->useCurrent();
                $t->timestampTz('updated_at')->useCurrent();
                $t->index('person_id');
            });
            // One Home per person (Postgres and SQLite both take a partial unique index).
            DB::connection($this->connection)->statement('CREATE UNIQUE INDEX person_places_one_home ON person_places (person_id) WHERE is_home');
        }
        if ($schema->hasTable('person_place'))
            DB::connection($this->connection)->statement(
                "INSERT INTO person_places (person_id, name, label, bin, bbl, cd, cc, sd, is_home, created_at, updated_at) "
                . "SELECT o.person_id, 'Home', o.label, o.bin, o.bbl, o.cd, o.cc, o.sd, true, o.updated_at, o.updated_at FROM person_place o "
                . "WHERE NOT EXISTS (SELECT 1 FROM person_places p WHERE p.person_id = o.person_id)");
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('person_places');
    }
};
