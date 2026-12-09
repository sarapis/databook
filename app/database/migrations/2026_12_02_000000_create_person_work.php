<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Where I work (docs/WHERE-I-WORK-PLAN.md §2, WORKSPACE-PLAN §4): the job a signed-in person says is
 * theirs, on the `accounts` connection beside the person, as person_place is. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_12_02_000000_create_person_work.php
 *
 * A title code and an agency, and (unless the person declines it) the exact salary rate of the Civil
 * List row they picked, or one they typed. ⚠ Title + agency + exact rate is close to identifying, so
 * this is personal data: never granted to the api (it reads none of it), in no log, URL, Analytics
 * event or export, and deleted with the person (ON DELETE CASCADE), as the privacy note says.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('person_work'))
            $schema->create('person_work', function (Blueprint $t) {
                $t->foreignId('person_id')->primary()->constrained('person')->cascadeOnDelete();
                $t->string('title_code', 5);
                $t->bigInteger('org_id');
                $t->decimal('salary_rate', 12, 2)->nullable();
                $t->string('rate_year', 6)->nullable();     // the Civil List year it came from, or "typed"
                $t->timestampTz('updated_at')->useCurrent();
            });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('person_work');
    }
};
