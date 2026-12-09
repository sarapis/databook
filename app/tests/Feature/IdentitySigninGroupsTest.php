<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * identity:signin-groups, the catch-up for owner 2026-11-06 ("only site admins should need
 * a passkey"): it takes someone out of a strong group only when none of their live grants
 * needs it (an admin keeps databook-admins), never adds, and a dry run writes nothing.
 */
class IdentitySigninGroupsTest extends TestCase
{
    private const ISS = 'https://accounts.test/';

    private array $calls = [];
    /** Authentik user pk => the groups they are in. */
    private array $members = [];
    /** subject uuid => Authentik user pk. */
    private array $pks = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.internal_base' => null,
            'identity.authentik_api_token' => 'sync-token',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_08_000000_project_scoped_grants.php',
                  '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Http::fake(function ($request) {
            $url = $request->url();
            $path = preg_replace('#^https://accounts\.test/api/v3#', '', $url);
            $this->calls[] = $request->method() . ' ' . $path;
            if (preg_match('#/core/users/\?uuid=([0-9a-f-]+)#', $url, $m))
                return Http::response(['results' => [['pk' => $this->pks[$m[1]]]]]);
            if (preg_match('#/core/users/(\d+)/$#', $url, $m))
                return Http::response(['groups_obj' => array_map(fn ($g) => ['name' => $g], $this->members[(int) $m[1]] ?? [])]);
            if (preg_match('#/core/groups/\?name=([a-z-]+)#', $url, $m))
                return Http::response(['results' => [['pk' => $m[1]]]]);
            if (preg_match('#/core/groups/([a-z-]+)/remove_user/#', $url, $m))
                return Http::response('', 204);
            return Http::response('not faked', 500);
        });
    }

    /** A person with these [role, scope] grants, in these Authentik groups. */
    private function person(string $name, int $pk, array $grants, array $groups): int
    {
        $db = DB::connection('accounts');
        $uuid = sprintf('%08d-0000-4000-8000-000000000000', $pk);
        $this->pks[$uuid] = $pk;
        $this->members[$pk] = $groups;
        $id = $db->table('person')->insertGetId(['email' => "$name@example.org", 'display_name' => $name, 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => $uuid,
            'email' => "$name@example.org", 'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        foreach ($grants as [$role, $scope])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $id;
    }

    private function removals(): array
    {
        return array_values(array_filter($this->calls, fn ($c) => str_contains($c, '/remove_user/')));
    }

    public function test_it_takes_out_everyone_but_admins_and_never_adds(): void
    {
        $this->person('pam', 11, [['project-admin', 'project:digital-services']], ['databook-strong-signin']);
        $this->person('max', 12, [['reviewer', 'project:digital-services']], ['databook-reviewers']);
        $this->person('tia', 13, [['trusted', 'project:ops']], ['databook-strong-signin']);
        $this->person('ada', 14, [['admin', null], ['reviewer', null]], ['databook-admins', 'databook-reviewers']);
        $this->person('vic', 15, [['volunteer', null]], []);

        $this->assertSame(0, Artisan::call('identity:signin-groups'));
        $this->assertSame([], $this->removals(), 'a dry run writes nothing');
        $this->assertStringContainsString('would remove 4 group memberships; 1 still strong', Artisan::output());

        $this->assertSame(0, Artisan::call('identity:signin-groups', ['--apply' => true]));
        $this->assertEqualsCanonicalizing([
            'POST /core/groups/databook-strong-signin/remove_user/',   // Pam
            'POST /core/groups/databook-reviewers/remove_user/',       // Max
            'POST /core/groups/databook-strong-signin/remove_user/',   // Tia
            'POST /core/groups/databook-reviewers/remove_user/',       // Ada (keeps databook-admins)
        ], $this->removals());
        $this->assertNotContains('POST /core/groups/databook-admins/remove_user/', $this->calls, 'an admin stays strong');
        $this->assertSame([], array_filter($this->calls, fn ($c) => str_contains($c, '/add_user/')), 'it never adds');
    }
}
