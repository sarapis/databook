<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Databook Maintenance is Databook Ops (docs/ONE-MENU-PLAN.md §5): the accounts migration
 * moves every grant and invitation naming the old slug, revoked ones too, and nothing else;
 * down() moves them back.
 */
class RenameOpsProjectTest extends TestCase
{
    private const MIGRATION = 'database/migrations/2026_10_29_000000_rename_ops_project.php';

    protected function setUp(): void
    {
        parent::setUp();
        config(['database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_08_000000_project_scoped_grants.php',
                  '2026_10_16_000000_create_invitation.php', '2026_10_16_200000_add_invitation_project.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    private function scopes(): array
    {
        return DB::connection('accounts')->table('grants')->orderBy('id')->pluck('scope')->all();
    }

    public function test_every_grant_and_invitation_naming_the_old_slug_moves_and_down_moves_it_back(): void
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => 'mo@example.org', 'display_name' => 'Mo', 'created_at' => now()]);
        foreach ([['reviewer', 'project:databook-maintenance', null], ['trusted', 'project:databook-maintenance', now()],
                  ['reviewer', 'site-comments#databook-maintenance', null], ['reviewer', 'project:digital-services', null],
                  ['reviewer', 'program-names', null]] as [$role, $scope, $revoked])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope,
                                          'granted_at' => now(), 'revoked_at' => $revoked]);
        $db->table('invitation')->insert(['email' => 'new@example.org', 'token_hash' => str_repeat('a', 64),
            'role' => 'reviewer', 'scope' => 'project:databook-maintenance', 'project' => 'databook-maintenance',
            'created_at' => now()]);
        $before = $this->scopes();

        $up = Artisan::call('migrate', ['--database' => 'accounts', '--path' => self::MIGRATION, '--force' => true]);
        $this->assertSame(0, $up);
        $this->assertSame(['project:ops', 'project:ops', 'site-comments#ops', 'project:digital-services', 'program-names'], $this->scopes());
        $inv = $db->table('invitation')->first();
        $this->assertSame(['project:ops', 'ops'], [$inv->scope, $inv->project]);

        Artisan::call('migrate:rollback', ['--database' => 'accounts', '--path' => self::MIGRATION, '--force' => true]);
        $this->assertSame($before, $this->scopes());
        $this->assertSame('databook-maintenance', $db->table('invitation')->value('project'));
    }
}
