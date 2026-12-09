<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * Project levels (owner, 2026-10-30; docs/SITE-TASKS-PLAN.md "Access, the rest"). On the
 * `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_01_000000_project_admin_role.php
 *
 * - the `project-admin` role: a project's manager who also adds and removes its members
 *   and managers. It ALWAYS names its project (grants_project_admin_names_a_project);
 *   a Databook admin names one on /admin/people. Strong sign-in, fixed
 *   (App\Identity\SigninStrength::FIXED), like reviewer and admin;
 * - which role may carry which scope (grants_scope_fits_role, first set by 2026_10_08):
 *   a project admin and trusted name only a project now, a reviewer still a queue;
 * - trust is per PROJECT only (owner: "pick one"): a trusted grant names a project
 *   (grants_trusted_names_a_queue becomes grants_trusted_names_a_project). On prod on
 *   2026-11-01 the one trusted grant ever written was project-scoped, so the constraint
 *   holds for every existing row; the role list keeps every role it had.
 * The list must match App\Identity\People::ROLES and api/modules/useridentity.ROLES
 * (test_role_lists.py).
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    /** Which role may carry which scope (replaces 2026_10_08's): a reviewer names a project
     *  or a queue; a member (volunteer), trusted and project admin name only a project. */
    public const SCOPE_CHECK = "CHECK (scope IS NULL OR (scope <> '' AND (role = 'reviewer' OR (role IN ('volunteer', 'trusted', 'project-admin') AND scope LIKE 'project:%'))))";

    public function up(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql')
            return;
        $db->transaction(function () use ($db) {
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_role_check
                 CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review', 'trusted', 'pro', 'project-admin'))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_project_admin_names_a_project');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_project_admin_names_a_project
                 CHECK (role <> 'project-admin' OR (scope IS NOT NULL AND scope LIKE 'project:_%'))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_scope_fits_role');
            $db->statement('ALTER TABLE grants ADD CONSTRAINT grants_scope_fits_role ' . self::SCOPE_CHECK);
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_trusted_names_a_queue');
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_trusted_names_a_project');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_trusted_names_a_project
                 CHECK (role <> 'trusted' OR (scope IS NOT NULL AND scope LIKE 'project:_%'))");
        });
    }

    public function down(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql')
            return;
        // ⚠ Fails while any project-admin grant row exists (revoked ones too): the role
        // constraint is checked against every row. Delete those first, by hand.
        $db->transaction(function () use ($db) {
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_trusted_names_a_project');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_trusted_names_a_queue
                 CHECK (role <> 'trusted' OR (scope IS NOT NULL AND scope <> ''))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_project_admin_names_a_project');
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_scope_fits_role');
            $db->statement("ALTER TABLE grants ADD CONSTRAINT grants_scope_fits_role
                CHECK (scope IS NULL OR (scope <> '' AND (role IN ('reviewer', 'trusted') OR (role = 'volunteer' AND scope LIKE 'project:%'))))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_role_check
                 CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review', 'trusted', 'pro'))");
        });
    }
};
