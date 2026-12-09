<?php

namespace Tests\Feature;

use App\Console\Commands\IdentityMigrateRoles;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * identity:migrate-roles (docs/ACCESS-MODEL-PLAN.md §6, Phase 4): a dry run writes nothing;
 * --apply gives each person what their legacy rows meant and revokes those rows (never deletes
 * them); a scope-less reviewer waits for the owner's --map (D14); a second run has nothing to do.
 */
class IdentityMigrateRolesTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.authentik_api_token' => 'sync-token',
                'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php',
                  '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php',
                  '2026_11_01_000000_project_admin_role.php', '2026_11_06_000000_only_admins_sign_in_strongly.php',
                  '2026_11_24_000000_access_model_roles.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Http::fake(fn () => Http::response('no Authentik call is expected', 500));
    }

    private function person(string $name, array $grants): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($grants as [$role, $scope])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now(),
                'expires_at' => $role === 'pro' ? now()->addYear() : null, 'source' => $role === 'pro' ? 'complimentary' : null]);
        return $id;
    }

    private function live(int $id): array
    {
        return DB::connection('accounts')->table('grants')->where('person_id', $id)->whereNull('revoked_at')
            ->orderBy('role')->get(['role', 'scope'])->map(fn ($g) => $g->role . ($g->scope ? '@' . $g->scope : ''))->all();
    }

    public function test_a_dry_run_lists_everyone_and_writes_nothing(): void
    {
        $val = $this->person('Val', [['volunteer', 'project:digital-services']]);
        $rev = $this->person('Rita', [['reviewer', null]]);
        $before = DB::connection('accounts')->table('grants')->count();
        $this->artisan('identity:migrate-roles')
            ->expectsOutputToContain('DRY RUN')
            ->expectsOutputToContain("person:$val (Val) holds [volunteer@project:digital-services] → adds [ai, member@project:digital-services]")
            ->expectsOutputToContain("person:$rev (Rita) holds [reviewer]: NEEDS YOUR CHOICE")
            ->expectsOutputToContain('2 people hold legacy grants or an implied ai: 1 need your choice.')
            ->assertSuccessful();
        $this->assertSame($before, DB::connection('accounts')->table('grants')->count());
        $this->assertSame(['volunteer@project:digital-services'], $this->live($val));
    }

    public function test_apply_writes_each_successor_and_revokes_the_legacy_rows(): void
    {
        $val = $this->person('Val', [['volunteer', 'project:digital-services']]);
        $tia = $this->person('Tia', [['trusted', 'project:civil-service-reform']]);
        $ven = $this->person('Ven', [['vendor-review', null]]);
        $vol = $this->person('Vo', [['volunteer', null]]);
        $pa = $this->person('Pia', [['project-admin', 'project:civil-service-reform']]);
        $ada = $this->person('Ada', [['admin', null], ['pro', null]]);
        $rev = $this->person('Rita', [['reviewer', null]]);
        $this->artisan('identity:migrate-roles', ['--apply' => true])->assertSuccessful();

        $this->assertSame(['ai', 'member@project:digital-services'], $this->live($val));
        $this->assertSame(['ai', 'manager@project:civil-service-reform'], $this->live($tia), 'D8');
        $this->assertSame(['manager@project:digital-services'], $this->live($ven));
        $this->assertSame(['ai'], $this->live($vol), 'contributing is open; they keep the chat (D15)');
        $this->assertSame(['ai', 'project-admin@project:civil-service-reform'], $this->live($pa), 'a project admin had /ask');
        $this->assertSame(['admin', 'pro'], $this->live($ada), 'admin and Pro are left as they are');
        $this->assertSame(['reviewer'], $this->live($rev), 'D14: skipped without the owner\'s choice');
        // revoked, never deleted, and marked
        $old = DB::connection('accounts')->table('grants')->where('person_id', $val)->where('role', 'volunteer')->first();
        $this->assertNotNull($old->revoked_at);
        $this->assertStringContainsString('migrated to the access model', $old->note);
        // a second run has nothing to do but the one waiting for a choice
        $before = DB::connection('accounts')->table('grants')->count();
        $this->artisan('identity:migrate-roles', ['--apply' => true])
            ->expectsOutputToContain('1 people hold legacy grants or an implied ai: 0 migrated, 1 need your choice.')->assertSuccessful();
        $this->assertSame($before, DB::connection('accounts')->table('grants')->count());
    }

    public function test_the_owners_choice_migrates_a_scope_less_reviewer(): void
    {
        $rev = $this->person('Rita', [['reviewer', null]]);
        $this->artisan('identity:migrate-roles', ['--apply' => true, '--map' => ["$rev:moderator,manager@ops"]])->assertSuccessful();
        $this->assertSame(['ai', 'manager@project:ops', 'moderator'], $this->live($rev));
        // ...and the choice may leave Moderator out: the reviewer row alone does not imply it then
        $rex = $this->person('Rex', [['reviewer', null]]);
        $this->artisan('identity:migrate-roles', ['--apply' => true, '--map' => ["$rex:manager@digital-services"]])->assertSuccessful();
        $this->assertSame(['ai', 'manager@project:digital-services'], $this->live($rex));
    }

    public function test_a_bad_map_is_refused_before_anything(): void
    {
        $rev = $this->person('Rita', [['reviewer', null]]);
        foreach (["$rev:reviewer", "$rev:manager", "x:moderator", "$rev:admin@ops"] as $bad)
            $this->artisan('identity:migrate-roles', ['--apply' => true, '--map' => [$bad]])->assertFailed();
        $this->assertSame(['reviewer'], $this->live($rev));
    }

    public function test_the_plan_is_what_access_reads(): void
    {
        $g = fn (...$p) => array_map(fn ($x) => ['role' => $x[0], 'scope' => $x[1]], $p);
        $this->assertSame([['ai', null], ['manager', 'project:ops']],
            IdentityMigrateRoles::plan($g(['trusted', 'project:ops'], ['volunteer', 'project:ops']), null));
        $this->assertNull(IdentityMigrateRoles::plan($g(['reviewer', 'program-names']), null));
    }
}
