<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Your records in City open data (docs/WORKSPACE-PLAN.md §4, owner 2026-12-01): the rows of the Civil
 * List, payroll and the eligible lists that a person picked as theirs, kept as each row's own
 * published columns (the datasets have no row id). On the `accounts` connection. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_12_02_300000_create_person_record.php
 *
 * ⚠ These keys carry the person's published name, so this is personal data held to WHERE-I-WORK-PLAN
 * §2's rules, more strictly: never granted to the api or the MCP, in no log, URL, Analytics event or
 * export, never shown to anyone else, deleted with the person (ON DELETE CASCADE). A link proves and
 * unlocks nothing: anyone may pick any public row.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('person_record'))
            $schema->create('person_record', function (Blueprint $t) {
                $t->id();
                $t->foreignId('person_id')->constrained('person')->cascadeOnDelete();
                $t->string('source', 20);                  // civil_list | payroll | eligible_list
                $t->string('row_key', 600);                // the row's key columns as compact JSON
                $t->timestampTz('added_at')->useCurrent();
                $t->unique(['person_id', 'source', 'row_key']);
            });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('person_record');
    }
};
