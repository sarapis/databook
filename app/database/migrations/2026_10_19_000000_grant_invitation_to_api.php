<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * Reminders (PROJECT-SITES-PLAN decision 48) send only to an address with an account OR
 * one invited to answer on that project: the api reads which (routers/site_reminders.py).
 * THREE COLUMNS, as `identity` is granted (2026_10_01): the token hash, the message and
 * who invited stay unreadable to the api. Found end to end in the identity harness
 * (2026-10-16): "permission denied for table invitation", which mocked tests cannot see.
 * Postgres only, and only if the role exists. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_19_000000_grant_invitation_to_api.php
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        if (DB::connection($this->connection)->getDriverName() !== 'pgsql')
            return;
        DB::connection($this->connection)->statement(<<<'SQL'
            DO $$ BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'databook_api') THEN
                GRANT SELECT (email, project, revoked_at) ON invitation TO databook_api;
              END IF;
            END $$
        SQL);
    }

    public function down(): void
    {
        if (DB::connection($this->connection)->getDriverName() !== 'pgsql')
            return;
        DB::connection($this->connection)->statement(<<<'SQL'
            DO $$ BEGIN
              IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'databook_api') THEN
                REVOKE SELECT (email, project, revoked_at) ON invitation FROM databook_api;
              END IF;
            END $$
        SQL);
    }
};
