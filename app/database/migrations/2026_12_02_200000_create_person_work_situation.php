<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * The Work tab's situation (docs/WORKSPACE-PLAN.md §4): which of "I work for the City", "I want to
 * work for the City" and "I do business with the City" a person ticked, the titles they want, and
 * the company they do business as. On the `accounts` connection beside person_work. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_12_02_200000_create_person_work_situation.php
 *
 * Private like person_work: never granted to the api, deleted with the person (ON DELETE CASCADE).
 * The company is a PASSPort supplier id the person picked (never a name match); the link proves and
 * unlocks nothing and never lets the person speak for the company.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('person_work_situation'))
            $schema->create('person_work_situation', function (Blueprint $t) {
                $t->foreignId('person_id')->primary()->constrained('person')->cascadeOnDelete();
                $t->boolean('staff')->default(false);
                $t->boolean('prospective')->default(false);
                $t->boolean('vendor')->default(false);
                $t->text('wanted_titles')->nullable();      // JSON list of up to 10 title codes
                $t->string('vendor_id', 12)->nullable();     // a PASSPort supplier id
                $t->timestampTz('updated_at')->useCurrent();
            });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('person_work_situation');
    }
};
