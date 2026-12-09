<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md, owner 2026-11-25). `person.made_by`
 * says why a person exists before their first sign-in: 'follow' for one made when a follow by email
 * was confirmed (App\Identity\People::forFollowAddress). NULL for everyone else (a sign-in, a reply
 * address, every person made before this). Only the app reads and writes it (a 'follow' person is
 * an account holder for Databook Updates, source `follower`, and /admin/people marks it), so the api
 * needs no new grant. On the `accounts` connection. Run from the NEW image, before `up`:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_25_000000_person_made_by.php
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        if (!Schema::connection($this->connection)->hasColumn('person', 'made_by'))
            Schema::connection($this->connection)->table('person', function (Blueprint $t) {
                $t->string('made_by', 20)->nullable();
            });
    }

    public function down(): void
    {
        if (Schema::connection($this->connection)->hasColumn('person', 'made_by'))
            Schema::connection($this->connection)->table('person', function (Blueprint $t) {
                $t->dropColumn('made_by');
            });
    }
};
