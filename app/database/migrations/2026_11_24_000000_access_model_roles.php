<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Support\Facades\DB;

/*
 * The access model (docs/ACCESS-MODEL-PLAN.md, owner 2026-11-23). On the `accounts`
 * connection only. Run from the NEW image BEFORE `up`:
 *     php artisan migrate --database=accounts --force --path=database/migrations/2026_11_24_000000_access_model_roles.php
 *
 * - grants_role_check gains the site levels `moderator` and `ai` and the project levels
 *   `member` and `manager` (`admin`, `project-admin`, `pro` stay). The legacy roles stay
 *   ALLOWED until identity:migrate-roles has rewritten every live row (plan §6, Phase 4);
 *   App\Identity\Grants refuses to WRITE them from now on.
 * - grants_scope_fits_role: a site level names nothing; member, manager and project-admin
 *   always name a project (grants_project_levels_name_a_project); legacy rows keep their rule.
 * - ai_request: a signed-in person's request for AI access (D19), decided by an admin.
 *   A request is never a grant: the admin's decision calls Grants::grant.
 * - project_join_request: a request to become a Member of a project whose membership
 *   policy is `request` (D7), decided by its Managers or Project admins.
 * - project_membership: each project's membership policy (D7): `open` (a signed-in person
 *   becomes a Member at once), `request` (a Manager approves; the default), `invite`.
 *   Set by the project's Project admins (D18); no row = `request`.
 * The role list must match App\Identity\People::ROLES and api/modules/useridentity.ROLES
 * (test_role_lists.py).
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public const SCOPE_CHECK = "CHECK (scope IS NULL OR (scope <> '' AND (role = 'reviewer' OR (role IN ('volunteer', 'trusted', 'member', 'manager', 'project-admin') AND scope LIKE 'project:%'))))";

    public function up(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql') {
            $this->sqliteTables();          // the tests' sqlite: no constraints to change, only tables
            return;
        }
        $db->transaction(function () use ($db) {
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_role_check
                 CHECK (role IN ('admin', 'moderator', 'ai', 'member', 'manager', 'project-admin', 'pro', 'volunteer', 'reviewer', 'trusted', 'vendor-review'))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_scope_fits_role');
            $db->statement('ALTER TABLE grants ADD CONSTRAINT grants_scope_fits_role ' . self::SCOPE_CHECK);
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_project_levels_name_a_project');
            $db->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_project_levels_name_a_project
                 CHECK (role NOT IN ('member', 'manager') OR (scope IS NOT NULL AND scope LIKE 'project:_%'))");
            $db->statement("CREATE TABLE IF NOT EXISTS ai_request (
                id bigserial PRIMARY KEY,
                person_id bigint NOT NULL REFERENCES person(id),
                reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 1000),
                requested_at timestamptz NOT NULL DEFAULT now(),
                decided_by bigint REFERENCES person(id),
                decided_at timestamptz,
                outcome text CHECK (outcome IN ('granted', 'declined', 'withdrawn')),
                CHECK ((outcome IS NULL) = (decided_at IS NULL)))");
            $db->statement('CREATE UNIQUE INDEX IF NOT EXISTS ai_request_one_open ON ai_request (person_id) WHERE outcome IS NULL');
            $db->statement("CREATE TABLE IF NOT EXISTS project_join_request (
                id bigserial PRIMARY KEY,
                project text NOT NULL CHECK (project ~ '^[a-z0-9][a-z0-9-]{0,63}$'),
                person_id bigint NOT NULL REFERENCES person(id),
                release_version text NOT NULL,
                note text CHECK (note IS NULL OR length(note) <= 1000),
                requested_at timestamptz NOT NULL DEFAULT now(),
                decided_by bigint REFERENCES person(id),
                decided_at timestamptz,
                outcome text CHECK (outcome IN ('approved', 'declined', 'withdrawn')),
                CHECK ((outcome IS NULL) = (decided_at IS NULL)))");
            $db->statement('CREATE UNIQUE INDEX IF NOT EXISTS project_join_request_one_open
                ON project_join_request (project, person_id) WHERE outcome IS NULL');
            $db->statement("CREATE TABLE IF NOT EXISTS project_membership (
                project text PRIMARY KEY CHECK (project ~ '^[a-z0-9][a-z0-9-]{0,63}$'),
                policy text NOT NULL CHECK (policy IN ('open', 'request', 'invite')),
                set_by bigint REFERENCES person(id),
                set_at timestamptz NOT NULL DEFAULT now())");
        });
    }

    private function sqliteTables(): void
    {
        $schema = \Illuminate\Support\Facades\Schema::connection($this->connection);
        if (!$schema->hasTable('ai_request'))
            $schema->create('ai_request', function ($t) {
                $t->id();
                $t->bigInteger('person_id');
                $t->text('reason');
                $t->timestamp('requested_at')->useCurrent();
                $t->bigInteger('decided_by')->nullable();
                $t->timestamp('decided_at')->nullable();
                $t->text('outcome')->nullable();
            });
        if (!$schema->hasTable('project_join_request'))
            $schema->create('project_join_request', function ($t) {
                $t->id();
                $t->text('project');
                $t->bigInteger('person_id');
                $t->text('release_version');
                $t->text('note')->nullable();
                $t->timestamp('requested_at')->useCurrent();
                $t->bigInteger('decided_by')->nullable();
                $t->timestamp('decided_at')->nullable();
                $t->text('outcome')->nullable();
            });
        if (!$schema->hasTable('project_membership'))
            $schema->create('project_membership', function ($t) {
                $t->text('project')->primary();
                $t->text('policy');
                $t->bigInteger('set_by')->nullable();
                $t->timestamp('set_at')->useCurrent();
            });
    }

    public function down(): void
    {
        $db = DB::connection($this->connection);
        if ($db->getDriverName() !== 'pgsql')
            return;
        // ⚠ Fails while any row holds a new role (revoked ones too): revoke and delete them first.
        $db->transaction(function () use ($db) {
            $db->statement('DROP TABLE IF EXISTS project_membership');
            $db->statement('DROP TABLE IF EXISTS project_join_request');
            $db->statement('DROP TABLE IF EXISTS ai_request');
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_project_levels_name_a_project');
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_scope_fits_role');
            $db->statement("ALTER TABLE grants ADD CONSTRAINT grants_scope_fits_role CHECK (scope IS NULL OR (scope <> '' AND (role = 'reviewer' OR (role IN ('volunteer', 'trusted', 'project-admin') AND scope LIKE 'project:%'))))");
            $db->statement('ALTER TABLE grants DROP CONSTRAINT IF EXISTS grants_role_check');
            $db->statement("ALTER TABLE grants ADD CONSTRAINT grants_role_check
                 CHECK (role IN ('volunteer', 'reviewer', 'admin', 'vendor-review', 'trusted', 'pro', 'project-admin'))");
        });
    }
};
