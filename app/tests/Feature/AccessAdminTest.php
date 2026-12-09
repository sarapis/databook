<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * /admin/access (AccessAdmin; docs/ACCESS-MODEL-PLAN.md §4): every queue with the project whose
 * Managers decide it and who they are, every level with what it opens and its holders, and the
 * legacy grants waiting for identity:migrate-roles. Only admins sign in strongly (D13): there is
 * no switch, and no other level touches an Authentik group. Authentik is faked with Http::fake;
 * the api with the recorder stub (tests/stubs/api-recorder.php).
 */
class AccessAdminTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    private array $fail = [];
    private array $calls = [];
    /** @var resource|null */
    private $server;
    private array $tmp = [];
    private int $subjects = 0;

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
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);

        // Authentik: user N's uuid ends in N; their pk is N.
        Http::fake(function ($request) {
            $url = $request->url();
            $this->calls[] = $request->method() . ' ' . preg_replace('#^https://accounts\.test/api/v3#', '', $url)
                . ($request->method() === 'POST' ? ' pk=' . $request['pk'] : '');
            foreach ($this->fail as $f)
                if (str_contains($url . ' pk=' . ($request->method() === 'POST' ? $request['pk'] : ''), $f))
                    return Http::response('nope', 500);
            if (preg_match('#/core/users/\?uuid=[0-9a-f-]+?0*([1-9][0-9]*)$#', urldecode($url), $m))
                return Http::response(['results' => [['pk' => (int) $m[1]]]]);
            if (preg_match('#/core/groups/\?name=([a-z-]+)#', $url, $m))
                return Http::response(['results' => [['pk' => 'pk-' . $m[1]]]]);
            if (str_contains($url, '/add_user/') || str_contains($url, '/remove_user/'))
                return Http::response('', 204);
            return Http::response('not faked', 500);
        });
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ($this->tmp as $f)
            @unlink($f);
        parent::tearDown();
    }

    // ── helpers ────────────────────────────────────────────────────────────

    private function person(string $name, array $roles = [], ?string $scope = null): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS,
            'subject' => sprintf('00000000-0000-4000-8000-%012d', $id), 'email' => strtolower($name) . '@example.org',
            'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        foreach ($roles as $r) {
            [$role, $sc] = array_pad(explode('@', $r, 2), 2, null);      // "manager@project:ops"
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $sc ?? ($role === 'reviewer' ? $scope : null),
                'granted_at' => now()]);
        }
        return $id;
    }

    private function asPerson(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id",
            'access_expires_at' => time() + 3600]]);
    }

    private function api(array $routes): void
    {
        $f = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($f, json_encode($routes));
        $log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->tmp = [$f, $log];
        $env = ['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $f];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    // ── who may reach it ───────────────────────────────────────────────────

    public function test_it_is_refused_while_identity_is_off_whatever_basic_header_arrives(): void
    {
        // review 2026-11-14 L30: the workspace gate refuses outright with identity off
        config(['identity.enabled' => false]);
        $this->withServerVariables(['PHP_AUTH_USER' => 'ops'])->get('/admin/access')->assertForbidden();
    }

    public function test_only_an_admin_may_open_it_and_there_is_nothing_to_switch(): void
    {
        $this->get('/admin/access')->assertRedirect('/sign-in?return=%2Fadmin%2Faccess');
        foreach (['moderator', 'ai', 'manager@project:ops', 'project-admin@project:ops', 'reviewer'] as $r) {
            $p = $this->person('P' . strtok($r, '@'), [$r]);
            $this->asPerson($p)->get('/admin/access')->assertForbidden();
        }
        $admin = $this->person('Ada', ['admin']);
        $this->withoutMiddleware(VerifyCsrfToken::class)->asPerson($admin)
            ->post('/admin/access/roles/moderator/signin', ['strong' => '1'])->assertNotFound();   // the switch is gone
        $this->assertSame([], $this->calls);
    }

    // ── what it shows ──────────────────────────────────────────────────────

    public function test_each_queue_names_its_project_and_who_decides_it(): void
    {
        $this->api([
            '/review/queues' => ['queues' => [
                ['queue' => 'program-names', 'question' => 'Is this the program?', 'awaiting' => 12],
                ['queue' => 'license-replacements', 'question' => 'Can it replace?', 'awaiting' => 3],
            ]],
            '/admin/vendor-hq' => ['queue' => [['key' => '1'], ['key' => '2']]],
        ]);
        $admin = $this->person('Ada', ['admin']);
        $this->person('Mona', ['manager@project:ops']);
        $this->person('Dex', ['project-admin@project:digital-services']);
        $this->person('Rita', ['reviewer']);                 // legacy: decides every queue until migrated
        $this->person('Mel', ['member@project:ops', 'moderator', 'ai']);
        $html = $this->asPerson($admin)->get('/admin/access')->assertOk()
            ->assertSee('3 review queues')->assertSee('1 admin: Ada')->getContent();
        $row = function ($q) use ($html) {
            $at = strpos($html, ">$q</strong>");
            return substr($html, $at, strpos($html, '</tr>', $at) - $at);
        };
        $this->assertStringContainsString('Databook Ops', $row('program-names'));
        $this->assertStringContainsString('Mona', $row('program-names'));
        $this->assertStringNotContainsString('Dex', $row('program-names'), 'a Manager of another project');
        $this->assertStringContainsString('Dex', $row('license-replacements'));
        $this->assertStringContainsString('Dex', $row('vendor-hq'), 'D11: Vendor HQ is Digital Services\'');
        $this->assertStringContainsString('>2<', $row('vendor-hq'));
        $this->assertStringContainsString('Rita', $row('program-names'));
        foreach (['program-names', 'license-replacements', 'vendor-hq'] as $q)
            $this->assertStringNotContainsString('Mel', $row($q), 'a Member, Moderator or AI holder decides no queue');
        $this->assertStringNotContainsString('Make strong', $html);
        $this->assertSame(1, substr_count($html, 'db-badge db-badge-success">Strong'), 'admin alone signs in strongly');
        $this->assertStringContainsString('Legacy grants waiting for the migration', $html);
        $this->assertStringContainsString('Reviewer (legacy)', $html);
    }

    public function test_an_unreachable_api_still_shows_the_levels_and_says_so(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        $admin = $this->person('Ada', ['admin']);
        $this->asPerson($admin)->get('/admin/access')->assertOk()
            ->assertSee('could not be read from the API')->assertSee('Could not be counted')
            ->assertSee('Project admin')->assertDontSee('Legacy grants waiting');
    }

    public function test_no_level_but_admin_touches_an_authentik_group(): void
    {
        $admin = $this->person('Ada', ['admin']);
        $val = $this->person('Val');
        foreach ([['moderator', ''], ['ai', ''], ['manager', 'project:ops'], ['project-admin', 'project:ops'], ['member', 'project:ops']] as [$r, $sc])
            $this->withoutMiddleware(VerifyCsrfToken::class)->asPerson($admin)
                ->post("/admin/people/$val/grants", ['role' => $r, 'scope' => $sc])->assertSessionHas('people_ok');
        $this->assertSame([], array_values(array_filter($this->calls, fn ($c) => str_contains($c, '/add_user/'))));
        $this->assertFalse(app(\App\Identity\SigninStrength::class)->personIsStrong($val));
        $this->assertTrue(app(\App\Identity\SigninStrength::class)->personIsStrong($admin));
    }
}
