<?php

namespace Tests\Feature;

use App\Custom\SecurityLink;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The web-estate security analysis: a page of the Databook Ops site for its Managers /
 * Project admins and admins (owner, 2026-11-24; admins only from 2026-10-07; SecurityAdmin).
 * The api checks the same of the person again
 * (api/tests/test_security_subpage_gate.py); these pin the app's gate, the old
 * addresses, the no-store headers and who is ever given the address.
 */
class SecurityAdminTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        foreach (['2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php',
                  '2026_11_24_000000_access_model_roles.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function tmp(string $prefix, ?string $content = null): string
    {
        $f = tempnam(sys_get_temp_dir(), $prefix);
        if ($content !== null)
            file_put_contents($f, $content);
        return $this->files[] = $f;
    }

    /** A stub api answering by path; every request is recorded. */
    private function api(array $routes = [], int $status = 200): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'), 'API_RECORDER_STATUS' => (string) $status];
        if ($routes)
            $env['API_RECORDER_ROUTES'] = $this->tmp('apiroutes', json_encode($routes));
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private string $log = '';

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private const SEC = [
        '/restricted/web-estate/agencies' => ['available' => true, 'scan' => ['scanned' => '2026-10-03'], 'agencies' => [
            ['org_id' => 170010858, 'org_name' => 'Office of Technology and Innovation', 'hosts' => 41, 'answered' => 39,
             'no_csp' => 30, 'no_hsts' => 12, 'no_xfo' => 25, 'no_security_txt' => 39, 'discloses_server' => 20, 'discloses_version' => 4]]],
        '/restricted/web-estate/agency/' => ['available' => true, 'scan' => ['scanned' => '2026-10-03'],
            'hosts' => [['host' => 'a858-nycnotify.nyc.gov', 'host_kind' => 'city-app', 'http_status' => 200,
                'has_csp' => false, 'has_hsts' => true, 'has_xfo' => null, 'has_security_txt' => false,
                'server' => 'Microsoft-IIS/10.0', 'powered_by' => 'ASP.NET', 'header_details' => [], 'versions' => ['10.0']]],
            'summary' => ['hosts' => 1, 'answered' => 1, 'no_csp' => 1, 'no_hsts' => 0, 'no_xfo' => 0,
                'no_security_txt' => 1, 'discloses_server' => 1, 'discloses_version' => 1]],
        '/get/orgs/profile/' => ['rows' => [['id' => 170010858, 'name' => 'Office of Technology and Innovation']]],
    ];

    /** A person with these [role, scope] grants (scope null = sitewide). */
    private function asGrants(string $name, array $grants): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($grants as [$role, $scope])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    public function test_signed_out_is_sent_to_sign_in_and_only_ops_managers_and_admins_get_in(): void
    {
        // Owner, 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §4): a page of the Databook Ops site,
        // for its Managers / Project admins and admins. Its Members do NOT read it.
        $this->api(self::SEC);
        $this->get('/sites/ops/security')->assertRedirect(route('identity.signin', ['return' => '/sites/ops/security']));
        $refused = ['ops member' => [['member', 'project:ops']], 'DS manager' => [['manager', 'project:digital-services']],
                    'moderator' => [['moderator', null]], 'ai' => [['ai', null]]];
        foreach ($refused as $who => $grants) {
            $this->asGrants("P$who", $grants)->get('/sites/ops/security')->assertNotFound();
            $this->asGrants("Q$who", $grants)->get('/sites/ops/security/170010858')->assertNotFound();
        }
        $this->assertSame([], array_filter(array_column($this->recorded(), 'uri'),
            fn ($u) => str_starts_with($u, '/restricted/web-estate')), 'a refused visitor costs the restricted api nothing');
        foreach (['ops manager' => [['manager', 'project:ops']], 'ops project admin' => [['project-admin', 'project:ops']]] as $who => $grants)
            $this->asGrants("R$who", $grants)->get('/sites/ops/security')->assertOk()->assertSee('Security analysis');
    }

    public function test_an_admin_reads_the_index_and_one_agency_never_cached_and_as_themselves(): void
    {
        $this->api(self::SEC);
        $index = $this->as('Ada', ['admin'])->get('/sites/ops/security')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')->assertHeader('X-Robots-Tag', 'noindex, nofollow');
        $index->assertSee('Security analysis')->assertSee('Restricted.', false)
            ->assertSee('href="' . route('maintenance.security.show', ['id' => 170010858]) . '"', false)
            ->assertSeeInOrder(['Office of Technology and Innovation', '41', '39', '30'])
            ->assertSee('<div class="db-eyebrow">Databook Ops</div>', false);
        $one = $this->as('Ada2', ['admin'])->get('/sites/ops/security/170010858')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private');
        $one->assertSee('Office of Technology and Innovation')->assertSee('a858-nycnotify.nyc.gov')
            ->assertSee('Microsoft-IIS/10.0')->assertSee('versions: 10.0');
        $calls = array_values(array_filter($this->recorded(), fn ($c) => str_starts_with($c['uri'], '/restricted/web-estate')));
        $this->assertSame(['/restricted/web-estate/agencies', '/restricted/web-estate/agency/170010858'], array_column($calls, 'uri'));
        $this->assertSame(['token-of-Ada', 'token-of-Ada2'], array_column($calls, 'user'), 'the api sees the person, not just the app');
    }

    public function test_the_old_addresses_move_to_the_ops_sites_page(): void
    {
        foreach (['digital', 'digital-services'] as $seg)
            $this->get("/o/170010858-office-of-technology-and-innovation/$seg/security")
                ->assertStatus(301)->assertRedirect('/sites/ops/security/170010858');
        $this->get('/admin/security')->assertStatus(301)->assertRedirect('/sites/ops/security');
        $this->get('/admin/security/170010858')->assertStatus(301)->assertRedirect('/sites/ops/security/170010858');
    }

    public function test_only_those_who_may_read_it_are_given_the_address(): void
    {
        $cases = [[null, false], [[], false], [[['member', 'project:ops']], false], [[['manager', 'project:digital-services']], false],
                  [[['manager', 'project:ops']], true], [[['admin', null]], true]];
        foreach ($cases as [$grants, $given]) {
            request()->attributes->set('me', $grants === null ? null
                : ['id' => 1, 'roles' => array_column($grants, 0), 'grants' => array_map(fn ($g) => ['role' => $g[0], 'scope' => $g[1]], $grants)]);
            $this->assertSame($given ? route('maintenance.security.show', ['id' => 170010858]) : null,
                SecurityLink::forAdmin(170010858), json_encode($grants));
        }
        request()->attributes->set('me', ['id' => 1, 'roles' => ['admin'], 'grants' => [['role' => 'admin', 'scope' => null]]]);
        $this->assertNull(SecurityLink::forAdmin('1 OR 1=1'));
        config(['identity.enabled' => false]);
        $this->assertNull(SecurityLink::forAdmin(170010858), 'identity off: there is no one to give it to');
    }
}
