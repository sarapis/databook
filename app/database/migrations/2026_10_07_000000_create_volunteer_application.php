<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * A person's application to volunteer (owner, 2026-10-07): first and last name, why
 * they want to help, and the contributor release they accepted (App\Identity\
 * VolunteerRelease), with its version and when. On the `accounts` connection only,
 * beside the person it belongs to. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_07_000000_create_volunteer_application.php
 *
 * ⚠ Its own table, not person.motivation: the person row's sign-up answers are
 *   refreshed from the identity provider at every sign-in, and a blank claim clears
 *   them (App\Identity\People::profile), which would erase an application.
 * ⚠ One row per person (a second submission updates it). Deleting the person
 *   deletes it (ON DELETE CASCADE): the privacy note promises an account's name and
 *   sign-up answers go with it.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if ($schema->hasTable('volunteer_application'))
            return;
        $schema->create('volunteer_application', function (Blueprint $t) {
            $t->id();
            $t->foreignId('person_id')->unique()->constrained('person')->cascadeOnDelete();
            $t->string('first_name', 100);
            $t->string('last_name', 100);
            $t->text('reason');
            $t->string('release_version', 20);
            $t->timestampTz('release_accepted_at');
            $t->string('status', 20)->default('pending');   // pending | approved
            $t->timestampTz('created_at')->useCurrent();
            $t->timestampTz('updated_at')->useCurrent();
            $t->timestampTz('decided_at')->nullable();
        });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('volunteer_application');
    }
};
