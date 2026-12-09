<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * About Me (docs/WORKSPACE-PLAN.md §6, owner 2026-12-01), on the `accounts` connection beside the
 * person it belongs to (App\Identity\AboutMe). Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_12_02_100000_create_person_about.php
 *
 * - person_about: the topics and languages a person says they know (keys from AboutMe::TOPICS and
 *   ::LANGUAGES, as JSON lists) and `refer_consent`, OFF until they turn it on: without it nothing
 *   here is used to send them a question. Private: never on a page but the person's own /my/about,
 *   never in the api (no GRANT: the api reads none of it).
 * ⚠ Deleting the person deletes it (ON DELETE CASCADE), as the privacy note promises.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('person_about'))
            $schema->create('person_about', function (Blueprint $t) {
                $t->foreignId('person_id')->primary()->constrained('person')->cascadeOnDelete();
                $t->jsonb('topics')->default('[]');
                $t->jsonb('languages')->default('[]');
                $t->boolean('refer_consent')->default(false);
                $t->timestampTz('updated_at')->useCurrent();
            });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('person_about');
    }
};
