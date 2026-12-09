<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * The `vendor-review` grant: the vendor HQ review queue at /admin/vendor-hq
 * (owner, 2026-10-02). On the `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --path=database/migrations/2026_10_02_000000_add_vendor_review_role.php
 *
 * Widens grants_role_check, which the first accounts migration created. The role
 * list must match App\Identity\People::ROLES and api/modules/useridentity.ROLES.
 * No Authentik group: like `volunteer`, the grant does not change how its holder
 * may sign in (config identity.privileged_groups).
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        if (DB::connection($this->connection)->getDriverName() !== 'pgsql')
            return;
        DB::connection($this->connection)->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
        DB::connection($this->connection)->statement(
            "ALTER TABLE grants ADD CONSTRAINT grants_role_check
             CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review'))");
    }

    public function down(): void
    {
        if (DB::connection($this->connection)->getDriverName() !== 'pgsql')
            return;
        // ⚠ Fails while any vendor-review grant row exists (revoked ones too):
        // the constraint is checked against every row. Delete those first, by hand.
        DB::connection($this->connection)->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
        DB::connection($this->connection)->statement(
            "ALTER TABLE grants ADD CONSTRAINT grants_role_check
             CHECK (role IN ('volunteer', 'reviewer', 'admin'))");
    }
};
