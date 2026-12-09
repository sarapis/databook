<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * Public credit on by default (owner, 2026-11-16; was decision 10, anonymous unless opted in): a
 * person made from now on is credited by their name unless they turn it off on /my/account.
 * EXISTING people keep what they have: flipping them would name people on work they published
 * believing it anonymous. On the `accounts` connection. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_16_000000_public_credit_on_by_default.php
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        Schema::connection($this->connection)->table('person', function (Blueprint $t) {
            $t->boolean('public_attribution')->default(true)->change();
        });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->table('person', function (Blueprint $t) {
            $t->boolean('public_attribution')->default(false)->change();
        });
    }
};
