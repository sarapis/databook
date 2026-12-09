<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Schema;

/*
 * The accounts schema (docs/VOLUNTEER-ANNOTATION-PLAN.md §4.2), on the
 * `accounts` connection only. Run with:
 *     php artisan migrate --database=accounts --path=database/migrations/2026_10_01_000000_create_accounts_tables.php
 *
 * Departures from the plan's sketch, each deliberate:
 *   - `grants`, not `grant`: GRANT is a reserved word in SQL.
 *   - no `person.approved_at`: approval IS the admin granting `volunteer`
 *     (decision 9), so a second approval field could only ever disagree with it.
 *   - `identity` is keyed on (issuer, subject). This app only ever sees the IdP's
 *     subject; linking Google/GitHub/email to one person happens inside Authentik.
 */
return new class extends Migration
{
    protected $connection = 'accounts';

    public function up(): void
    {
        $schema = Schema::connection($this->connection);

        $schema->create('person', function (Blueprint $t) {
            $t->id();
            $t->string('email', 320);
            $t->string('display_name', 200);
            // Anonymous unless the contributor opts in (decision 10).
            $t->boolean('public_attribution')->default(false);
            // Asked at sign-up (decision 16) and held by the IdP; copied here when
            // the IdP sends them, so an admin can approve from this database.
            $t->string('affiliation', 300)->nullable();
            $t->text('interests')->nullable();
            $t->text('motivation')->nullable();
            $t->timestampTz('created_at')->useCurrent();
            $t->timestampTz('last_sign_in_at')->nullable();
            $t->timestampTz('disabled_at')->nullable();
            $t->index('email');
        });

        $schema->create('identity', function (Blueprint $t) {
            $t->id();
            $t->foreignId('person_id')->constrained('person');
            $t->string('issuer', 300);
            $t->string('subject', 300);
            $t->string('email', 320);
            $t->timestampTz('email_verified_at');
            $t->timestampTz('linked_at')->useCurrent();
            $t->timestampTz('last_seen_at')->nullable();
            $t->unique(['issuer', 'subject']);
        });

        $schema->create('grants', function (Blueprint $t) {
            $t->id();
            $t->foreignId('person_id')->constrained('person');
            $t->string('role', 20);
            // Narrows a reviewer grant to one queue (plan §4.2); NULL = all.
            $t->string('scope', 100)->nullable();
            $t->foreignId('granted_by')->nullable()->constrained('person');
            $t->timestampTz('granted_at')->useCurrent();
            $t->timestampTz('revoked_at')->nullable();
            $t->text('note')->nullable();
            $t->index(['person_id', 'revoked_at']);
        });

        if (DB::connection($this->connection)->getDriverName() === 'pgsql') {
            DB::connection($this->connection)->statement(
                "ALTER TABLE grants ADD CONSTRAINT grants_role_check
                 CHECK (role IN ('volunteer', 'reviewer', 'admin'))");
            // The api reads who someone is and what they may do, nothing else
            // (decision 15). Granted only if the role exists, so a fresh local
            // database without the prod roles still migrates.
            // ⚠ Plus THREE COLUMNS of `identity`: the api resolves a verified
            // token's (issuer, subject) to a person through it. Found end to end
            // 2026-09-30: with SELECT on person and grants only, every signed-in
            // workspace call failed "permission denied for table identity" (the
            // mocked unit tests could not see it). Column-level, so the identity
            // email stays unreadable to the api.
            DB::connection($this->connection)->statement(<<<'SQL'
                DO $$ BEGIN
                  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'databook_api') THEN
                    GRANT SELECT ON person, grants TO databook_api;
                    GRANT SELECT (person_id, issuer, subject) ON identity TO databook_api;
                  END IF;
                END $$
            SQL);
        }
    }

    public function down(): void
    {
        $schema = Schema::connection($this->connection);
        $schema->dropIfExists('grants');
        $schema->dropIfExists('identity');
        $schema->dropIfExists('person');
    }
};
