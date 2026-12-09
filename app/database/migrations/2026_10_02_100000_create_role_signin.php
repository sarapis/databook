<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Which roles must sign in strongly (no email link), as an admin set it on
 * /admin/access (owner, 2026-10-02). On the `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --path=database/migrations/2026_10_02_100000_create_role_signin.php
 *
 * Reviewer and admin are strong by decision 17 and are NOT rows here: they can
 * never be weakened (App\Identity\SigninStrength::FIXED). A role with no row is
 * standard. Only the app reads this table, so the api gets no grant on it.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        Schema::connection($this->connection)->create('role_signin', function (Blueprint $t) {
            $t->string('role', 20)->primary();
            $t->boolean('strong');
            $t->foreignId('set_by')->nullable()->constrained('person');
            $t->timestampTz('set_at')->useCurrent();
        });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('role_signin');
    }
};
