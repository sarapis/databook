<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * One email a day (docs/FOLLOWING-EXPANSION-PLAN.md §3b; owner, 2026-12-01): a project's post goes
 * into its followers' next daily email, never at once. `email_send.status` says where a post is:
 * 'queued' (taken at publish, waiting for the daily run), 'sending', 'sent', or 'withdrawn' (no
 * longer public when the run came). Rows from before are 'sent'. Only the app reads it
 * (App\Custom\ProjectPosts), so the api needs no grant. On the `accounts` connection. Run from the
 * NEW image, before `up`:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_12_02_000000_email_send_status.php
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        if (!Schema::connection($this->connection)->hasColumn('email_send', 'status'))
            Schema::connection($this->connection)->table('email_send', function (Blueprint $t) {
                $t->string('status', 12)->default('sent');
            });
    }

    public function down(): void
    {
        if (Schema::connection($this->connection)->hasColumn('email_send', 'status'))
            Schema::connection($this->connection)->table('email_send', function (Blueprint $t) {
                $t->dropColumn('status');
            });
    }
};
