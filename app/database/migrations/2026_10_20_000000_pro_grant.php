<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

/*
 * The `pro` grant: a year of Databook Pro (docs/PRODUCT-TIERS-PLAN.md §5.1, owner
 * 2026-10-19). On the `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_20_000000_pro_grant.php
 *
 * Two columns, and the role:
 *   expires_at  when the year ends; a grant past it grants NOTHING, at any door
 *               (App\Identity\People::live, api/modules/useridentity.LIVE_GRANT;
 *               test_pro_grant.py, test_pro_grant_pg.py);
 *   source      gift (the payment webhook, later), complimentary (an admin's hand
 *               grant until checkout exists), enterprise (a client's people).
 * Only pro carries either, and pro always carries both: every other role keeps its
 * meaning (never lapses). Every grant on prod on 2026-10-19 was a non-pro role with
 * neither, so the constraint holds for every existing row.
 *
 * The api reads `grants` through a TABLE-level SELECT (2026_10_01), which covers new
 * columns: no grant migration is needed. No Authentik group: like `volunteer`, Pro
 * does not change how its holder signs in.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql') {
            // The columns on any driver (the app's tests run the accounts tables on
            // SQLite); the constraints are Postgres's, as in 2026_10_01.
            Schema::connection($this->connection)->table('grants', function (Blueprint $t) {
                $t->timestampTz('expires_at')->nullable();
                $t->string('source', 20)->nullable();
            });
            return;
        }
        $db->transaction(function () use ($db) {
            $db->statement('ALTER TABLE grants ADD COLUMN IF NOT EXISTS expires_at timestamptz');
            $db->statement('ALTER TABLE grants ADD COLUMN IF NOT EXISTS source varchar(20)');
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_role_check
                 CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review', 'trusted', 'pro'))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_pro_term');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_pro_term
                 CHECK ((role = 'pro' AND expires_at IS NOT NULL AND source IS NOT NULL AND source IN ('gift', 'complimentary', 'enterprise')) OR (role <> 'pro' AND expires_at IS NULL AND source IS NULL))");
        });
    }

    public function down(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql') {
            Schema::connection($this->connection)->table('grants', function (Blueprint $t) {
                $t->dropColumn(['expires_at', 'source']);
            });
            return;
        }
        // ⚠ Fails while any pro grant row exists (revoked or expired ones too): the
        // role constraint is checked against every row. Delete those first, by hand.
        $db->transaction(function () use ($db) {
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_pro_term');
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_role_check
                 CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review', 'trusted'))");
            $db->statement('ALTER TABLE grants DROP COLUMN IF EXISTS source');
            $db->statement('ALTER TABLE grants DROP COLUMN IF EXISTS expires_at');
        });
    }
};
