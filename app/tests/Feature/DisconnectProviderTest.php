<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * POST /my/account/disconnect (App\Identity\SigninMethods, Hub task 3617788a).
 * Authentik's API is faked: $this->ak holds what it would answer. The property
 * under test is the GUARD: a disconnect never leaves someone unable to sign in,
 * and only ever touches the signed-in person's own connection.
 */
class DisconnectProviderTest extends TestCase
{
    private const ISS = 'https://accounts.test/';
    private const UUID = '0b5c4b1e-6a53-4c63-9d2f-7c0d1f0a9e11';
    private const USER_PK = 42;

    /** What the fake Authentik holds for user 42. */
    private array $ak = ['connections' => [], 'passkeys' => 0, 'email' => 'val@example.org'];
    private array $deleted = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.internal_base' => null,
            'identity.authentik_api_token' => 'sync-token',
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php', '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);

        Http::fake(function ($request) {
            $url = $request->url();
            $path = parse_url($url, PHP_URL_PATH);
            parse_str((string) parse_url($url, PHP_URL_QUERY), $q);
            if ($path === '/api/v3/core/users/' && ($q['uuid'] ?? null) === self::UUID)
                return Http::response(['results' => [['pk' => self::USER_PK]]]);
            if ($path === '/api/v3/core/users/' . self::USER_PK . '/')
                return Http::response(['pk' => self::USER_PK, 'email' => $this->ak['email']]);
            if ($path === '/api/v3/sources/user_connections/oauth/' && $request->method() === 'GET') {
                $rows = [];
                foreach ($this->ak['connections'] as $pk => [$slug, $user])
                    $rows[] = ['pk' => $pk, 'user' => $user, 'source_obj' => ['slug' => $slug]];
                return Http::response(['results' => $rows]);
            }
            if (preg_match('#^/api/v3/sources/user_connections/oauth/(\d+)/$#', $path, $m) && $request->method() === 'DELETE') {
                $this->deleted[] = (int) $m[1];
                unset($this->ak['connections'][(int) $m[1]]);
                return Http::response('', 204);
            }
            if ($path === '/api/v3/authenticators/admin/all/')
                return Http::response(array_fill(0, $this->ak['passkeys'],
                    ['type' => 'authentik_stages_authenticator_webauthn.webauthndevice']));
            return Http::response('not faked: ' . $request->method() . ' ' . $url, 500);
        });
    }

    /** A signed-in person with these roles; their connections are user 42's. */
    private function as(array $roles, array $providers): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => 'val@example.org', 'display_name' => 'Val', 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => self::UUID,
            'email' => 'val@example.org', 'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        foreach ($roles as $r) {
            [$role, $scope] = array_pad(explode('@', $r, 2), 2, null);   // 'reviewer@project:x'
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        }
        return $this->withSession(['identity' => ['person_id' => $id, 'access_expires_at' => time() + 3600,
            'sign_in' => ['providers' => $providers, 'passkeys' => $this->ak['passkeys']]]]);
    }

    private function disconnect(string $slug)
    {
        return $this->post('/my/account/disconnect', ['provider' => $slug]);
    }

    public function test_a_volunteer_disconnects_one_and_the_page_shows_it_gone(): void
    {
        $this->ak['connections'] = [7 => ['google', self::USER_PK], 8 => ['github', self::USER_PK]];
        $this->as(['volunteer'], ['Google', 'GitHub'])->disconnect('github')
            ->assertRedirect('/my/account')->assertSessionHas('account_ok', 'Disconnected GitHub.');
        $this->assertSame([8], $this->deleted);
        $this->assertSame(['providers' => ['Google'], 'passkeys' => 0], session('identity.sign_in'));
        $this->get('/my/account')->assertSee('Connected: Google.', false)
            ->assertSee('>Disconnect Google<', false)->assertDontSee('>Disconnect GitHub<', false);
    }

    public function test_a_volunteers_last_provider_goes_when_the_email_link_still_works(): void
    {
        $this->ak['connections'] = [7 => ['linkedin', self::USER_PK]];
        $this->as(['volunteer'], ['LinkedIn'])->disconnect('linkedin')->assertSessionHas('account_ok');
        $this->assertSame([7], $this->deleted);
    }

    public function test_the_only_way_in_is_never_removed(): void
    {
        // No email on the Authentik account, no passkey, one provider.
        $this->ak['email'] = '';
        $this->ak['connections'] = [7 => ['google', self::USER_PK]];
        $this->as(['volunteer'], ['Google'])->disconnect('google')
            ->assertSessionHas('account_error', 'This is your only way to sign in. Add a passkey or connect another provider first.');
        $this->assertSame([], $this->deleted);
    }

    public function test_an_admin_keeps_a_strong_way_in(): void
    {
        // Only site admins need strong sign-in (owner, 2026-11-06): no email link for
        // them, and LinkedIn cannot sign them in.
        $this->ak['connections'] = [7 => ['google', self::USER_PK], 9 => ['linkedin', self::USER_PK]];
        $this->as(['admin'], ['Google', 'LinkedIn'])->disconnect('google')
            ->assertSessionHas('account_error');
        $this->assertSame([], $this->deleted, 'email and LinkedIn are not a way in for an admin');
    }

    public function test_an_admin_with_a_passkey_may_disconnect_google(): void
    {
        $this->ak['connections'] = [7 => ['google', self::USER_PK]];
        $this->ak['passkeys'] = 1;
        $this->as(['admin'], ['Google'])->disconnect('google')->assertSessionHas('account_ok');
        $this->assertSame([7], $this->deleted);
    }

    public function test_everyone_but_an_admin_may_rely_on_the_email_link(): void
    {
        // Owner, 2026-11-06: "only site admins should need a passkey". Reviewers of any
        // scope, project admins and trusted volunteers keep the email on their account
        // as a way in.
        foreach (['reviewer', 'reviewer@project:digital-services', 'project-admin@project:digital-services',
                  'trusted@project:digital-services'] as $grant) {
            $this->deleted = [];
            DB::connection('accounts')->table('grants')->delete();
            DB::connection('accounts')->table('identity')->delete();
            DB::connection('accounts')->table('person')->delete();
            $this->ak['connections'] = [7 => ['google', self::USER_PK]];
            $this->as([$grant], ['Google'])->disconnect('google')->assertSessionHas('account_ok');
            $this->assertSame([7], $this->deleted, "$grant keeps the email link");
        }
        // ...but the same person with an admin grant beside it stays strong.
        DB::connection('accounts')->table('grants')->delete();
        DB::connection('accounts')->table('identity')->delete();
        DB::connection('accounts')->table('person')->delete();
        $this->deleted = [];
        $this->ak['connections'] = [7 => ['google', self::USER_PK]];
        $this->as(['reviewer@project:digital-services', 'admin'], ['Google'])->disconnect('google')
            ->assertSessionHas('account_error');
        $this->assertSame([], $this->deleted);
    }

    public function test_only_the_persons_own_connection_is_ever_deleted(): void
    {
        // Whatever the API's filter returns, someone else's row is never touched.
        $this->ak['connections'] = [99 => ['github', 1234]];
        $this->as(['volunteer'], ['GitHub'])->disconnect('github')
            ->assertSessionHas('account_error', 'GitHub is not connected to your account.');
        $this->assertSame([], $this->deleted);
    }

    public function test_an_unknown_provider_and_a_signed_out_post_do_nothing(): void
    {
        $this->as(['volunteer'], [])->disconnect('facebook')->assertSessionHas('account_error');
        $this->flushSession();
        $this->disconnect('google')->assertRedirect();
        $this->assertSame([], $this->deleted);
    }

    public function test_an_authentik_failure_is_reported_not_swallowed(): void
    {
        config(['identity.authentik_api_token' => '']);
        $this->as(['volunteer'], ['Google'])->disconnect('google')
            ->assertSessionHas('account_error', 'That did not work just now. Please try again shortly.');
    }
}
