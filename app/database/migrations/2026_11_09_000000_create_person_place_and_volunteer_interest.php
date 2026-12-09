<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Two small private things a signed-in person tells Databook (docs/FOLLOWING-PLAN.md §6a, owner
 * 2026-11-08), on the `accounts` connection beside the person they belong to. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_09_000000_create_person_place_and_volunteer_interest.php
 *
 * - person_place: Your place. One saved address, with the building (BIN), the lot (BBL) and the
 *   community, council and school districts it is in, so /my links to them. The address is private:
 *   never on a page but the person's own /my, never in the api (no GRANT: the api reads none of it).
 * - volunteer_interest: whether the person wants to volunteer. Only those who say yes are offered
 *   volunteer work (they then apply at /my/volunteer); "no thanks" is remembered.
 * ⚠ Deleting the person deletes both (ON DELETE CASCADE), as the privacy note promises.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('person_place'))
            $schema->create('person_place', function (Blueprint $t) {
                $t->foreignId('person_id')->primary()->constrained('person')->cascadeOnDelete();
                $t->string('label', 200);
                $t->string('bin', 7)->nullable();
                $t->string('bbl', 10)->nullable();
                $t->string('cd', 3)->nullable();
                $t->string('cc', 2)->nullable();
                $t->string('sd', 2)->nullable();
                $t->timestampTz('updated_at')->useCurrent();
            });
        if (!$schema->hasTable('volunteer_interest'))
            $schema->create('volunteer_interest', function (Blueprint $t) {
                $t->foreignId('person_id')->primary()->constrained('person')->cascadeOnDelete();
                $t->boolean('interested');
                $t->timestampTz('decided_at')->useCurrent();
            });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('person_place');
        Schema::connection($this->connection)->dropIfExists('volunteer_interest');
    }
};
