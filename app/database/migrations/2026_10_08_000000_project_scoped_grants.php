<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * Project-scoped grants (owner, 2026-10-08; App\Custom\WorkspaceProjects,
 * api/modules/workspaceprojects.py). On the `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_10_08_000000_project_scoped_grants.php
 *
 * NO new role: the role list (grants_role_check, People::ROLES, useridentity.ROLES;
 * test_role_lists.py) is unchanged. A project is a SCOPE, `project:<slug>`:
 *   reviewer  @ project = decides every queue and item in the project
 *   trusted   @ project = counts at once on every task in the project
 *   volunteer @ project = ACCESS: works the project's tasks closed to ordinary volunteers
 *
 * This adds the one rule the database can hold about the shape of a scope: only a
 * reviewer or trusted grant names a queue, and a volunteer grant names nothing or a
 * project. (That the project or queue EXISTS is App\Identity\GrantScopes, before
 * the write: the registry lives in the api.) Every grant on prod on 2026-10-08 was
 * scope-less, so the constraint holds for every existing row; it is checked here
 * anyway and the migration fails loudly rather than half-applying.
 *
 * role_signin is unchanged: strong sign-in is per ROLE, so a project-scoped
 * reviewer or trusted grant is strong exactly as a queue-scoped one is.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public const CHECK = "CHECK (scope IS NULL OR (scope <> '' AND (role IN ('reviewer', 'trusted') OR (role = 'volunteer' AND scope LIKE 'project:%'))))";

    public function up(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql')
            return;
        $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_scope_fits_role');
        $db->statement('ALTER TABLE grants ADD CONSTRAINT grants_scope_fits_role ' . self::CHECK);
    }

    public function down(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql')
            return;
        $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_scope_fits_role');
    }
};
