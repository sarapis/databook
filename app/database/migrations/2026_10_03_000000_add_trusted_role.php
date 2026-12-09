<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * The `trusted` grant: a volunteer whose data-task answers in ONE queue count
 * directly, without moderation (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.1, owner
 * 2026-10-02). On the `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_03_000000_add_trusted_role.php
 *
 * - widens grants_role_check (the list must match App\Identity\People::ROLES and
 *   api/modules/useridentity.ROLES; test_role_lists.py keeps the three in step);
 * - a trusted grant MUST name its queue (decision 4: trust is per queue);
 * - marks `trusted` strong in role_signin (they publish, so Google, GitHub or a
 *   passkey, never the email link alone). Inserted only if absent, so an admin's
 *   later choice on /admin/access is never overwritten by a re-run. Nobody
 *   holds the role yet, so no Authentik group membership needs moving.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() === 'pgsql') {
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
            $db->statement("ALTER TABLE grants ADD CONSTRAINT grants_role_check
                CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review', 'trusted'))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_trusted_names_a_queue');
            $db->statement("ALTER TABLE grants ADD CONSTRAINT grants_trusted_names_a_queue
                CHECK (role <> 'trusted' OR (scope IS NOT NULL AND scope <> ''))");
        }
        if (!$db->table('role_signin')->where('role', 'trusted')->exists())
            $db->table('role_signin')->insert(['role' => 'trusted', 'strong' => true, 'set_at' => now()]);
    }

    public function down(): void
    {
        $db = DB::connection($this->connection);
        $db->table('role_signin')->where('role', 'trusted')->delete();
        if ($db->getDriverName() !== 'pgsql')
            return;
        // ⚠ Fails while any trusted grant row exists (revoked ones too): the
        // constraint is checked against every row. Delete those first, by hand.
        $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_trusted_names_a_queue');
        $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
        $db->statement("ALTER TABLE grants ADD CONSTRAINT grants_role_check
            CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review'))");
    }
};
