<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

/*
 * View as (owner, 2026-11-13; App\Identity\ViewAs): an admin sees Databook as one person
 * sees it, read-only. Every view is one row here: who looked, as whom, when it started and
 * how it ended. On the `accounts` connection beside the people it names. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_13_000000_create_view_as_log.php
 *
 * The api reads none of it (no GRANT). Rows are kept when a person is deleted: an audit
 * trail that forgets who looked would not be one, so the ids are not foreign keys.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);
        if (!$schema->hasTable('view_as_log'))
            $schema->create('view_as_log', function (Blueprint $t) {
                $t->id();
                $t->bigInteger('admin_person_id')->index();
                $t->bigInteger('target_person_id');
                // The viewed person's roles when the view started, e.g. "volunteer" or "" for none.
                $t->string('target_roles', 200)->default('');
                $t->timestampTz('started_at')->useCurrent();
                $t->timestampTz('ended_at')->nullable();
                // stopped | expired | signed_out | signed_in | no_longer_admin | target_unavailable | replaced
                $t->string('end_reason', 40)->nullable();
            });
    }

    public function down(): void
    {
        Schema::connection($this->connection)->dropIfExists('view_as_log');
    }
};
