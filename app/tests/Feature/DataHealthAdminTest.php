<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Data health (/sites/ops/data-health), a MEMBERS-ONLY page of the Databook Ops site
 * (owner, 2026-11-04), and its check buttons (DataHealthAdmin).
 *
 * Ops members read the page; the buttons render only for a signed-in admin, and the
 * POSTs they make are refused for anyone else before anything reaches the api.
 * What an admin's click sends is pinned against the recorder stub: the person's
 * token, to /admin/pipeline/*, and the api's refusal (409) comes back as itself.
 */
class DataHealthAdminTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    /** @var resource|null */
    private $server;
    private array $tmp = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_20_000000_pro_grant.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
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

    private function api(int $status = 200): void
    {
        $routes = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($routes, json_encode([
            '/pipeline/health' => ['summary' => ['checked_at' => null],
                'datasets' => [['table_name' => 'contracts', 'status' => 'active']]],
            '/admin/pipeline/check' => $status === 409
                ? ['result' => 'Busy', 'error' => 'a full data check is already running; try again when it finishes']
                : ['result' => 'OK', 'message' => 'Data check started in background.'],
        ]));
        $log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->tmp = [$routes, $log];
        $env = ['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $routes, 'API_RECORDER_STATUS' => (string) $status];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    /** Every POST the app sent the api. */
    private function posts(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->tmp[1])));
        return array_values(array_filter(array_map(fn ($l) => json_decode($l, true), $lines),
            fn ($e) => $e['method'] === 'POST'));
    }

    /** A person signed in, with these roles; a role given as [role, scope] is scoped. */
    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => is_array($r) ? $r[0] : $r,
                'scope' => is_array($r) ? $r[1] : null, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    // ── the page: Ops members only ─────────────────────────────────────────

    public function test_the_page_is_the_ops_sites_and_for_its_members_only(): void
    {
        // Off the public site (owner, 2026-10-07: our own gaps are fixed, not published); on the
        // Ops site, members only (owner, 2026-11-04). Both old addresses 301 to it, query kept.
        $this->api();
        $this->assertSame(url('/sites/ops/data-health'), route('maintenance.data-health'));
        $this->get('/about/data')->assertStatus(301)->assertRedirect('/sites/ops/data-health');
        $this->get('/review/data-health?x=1')->assertStatus(301)->assertRedirect('/sites/ops/data-health?x=1');
        $this->get('/sites/ops/data-health')->assertRedirect(route('identity.signin', ['return' => '/sites/ops/data-health']));
        // signed in but not an Ops member: as a members-only page is to them, not there
        foreach (['volunteer', 'reviewer', 'vendor-review', ['volunteer', 'project:digital-services']] as $i => $r)
            $this->as("N$i", [$r])->get('/sites/ops/data-health')->assertNotFound();
        $this->as('Pending', [])->get('/sites/ops/data-health')->assertNotFound();
        // an Ops member reads it, without the buttons, never cached, never counted by Analytics
        foreach ([['volunteer', 'project:ops'], ['reviewer', 'project:ops']] as $i => $r)
            $this->as("M$i", [$r])->get('/sites/ops/data-health')->assertOk()->assertSee('contracts')
                ->assertSee('Databook Ops · members only')
                ->assertHeader('Cache-Control', 'no-store, private')
                ->assertDontSee('googletagmanager', false)
                ->assertDontSee('Run Data Check')->assertDontSee('js-check-dataset')->assertDontSee('dhCsrf');
        // identity off: refused, as the Workspace is, even with a Basic credential (PHP fills
        // PHP_AUTH_USER from any `Authorization: Basic` header; review 2026-11-14 L30)
        config(['identity.enabled' => false]);
        $this->get('/sites/ops/data-health')->assertForbidden();
        $this->withServerVariables(['PHP_AUTH_USER' => 'ops'])->get('/sites/ops/data-health')->assertForbidden();
        $this->withHeaders(['Authorization' => 'Basic ' . base64_encode('ops:anything')])
            ->get('/sites/ops/data-health')->assertForbidden();
    }

    public function test_an_admin_sees_both_buttons(): void
    {
        $this->api();
        $this->as('Ada', ['admin'])->get('/sites/ops/data-health')->assertOk()
            ->assertSee('Run Data Check')->assertSee('data-table="contracts"', false)
            ->assertSee('dhCsrf', false)->assertSee('admin\\/data-health\\/check', false);
    }

    // ── who may press them ─────────────────────────────────────────────────

    public function test_nobody_else_reaches_the_api(): void
    {
        $this->api();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->postJson('/admin/data-health/check')->assertStatus(401);
        foreach (['volunteer', 'reviewer', 'vendor-review'] as $r) {
            $this->as("P$r", [$r])->postJson('/admin/data-health/check')->assertForbidden();
            $this->as("Q$r", [$r])->postJson('/admin/data-health/check/contracts')->assertForbidden();
        }
        $this->assertSame([], $this->posts());
    }

    // (CSRF: Laravel skips VerifyCsrfToken under unit tests, so a 419 cannot be
    // observed here; it is checked on prod after deploy.)

    public function test_off_identity_it_is_refused_even_with_a_basic_credential(): void
    {
        $this->api();
        config(['identity.enabled' => false]);
        $this->withoutMiddleware(VerifyCsrfToken::class)->withServerVariables(['PHP_AUTH_USER' => 'ops'])
            ->postJson('/admin/data-health/check')->assertForbidden();
        $this->assertSame([], $this->posts());
    }

    // ── what a click sends ─────────────────────────────────────────────────

    public function test_an_admin_click_sends_the_person_to_the_admin_route(): void
    {
        $this->api();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Ada', ['admin'])->postJson('/admin/data-health/check')->assertOk()->assertJson(['result' => 'OK']);
        $this->as('Ada2', ['admin'])->postJson('/admin/data-health/check/contracts')->assertOk();
        $sent = $this->posts();
        $this->assertSame(['/admin/pipeline/check', '/admin/pipeline/check/contracts'], array_column($sent, 'uri'));
        $this->assertSame(['token-of-Ada', 'token-of-Ada2'], array_column($sent, 'user'));
    }

    public function test_the_apis_refusal_comes_back_as_itself(): void
    {
        $this->api(409);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Ada', ['admin'])->postJson('/admin/data-health/check')->assertStatus(409)
            ->assertJsonFragment(['result' => 'Busy']);
    }

    public function test_only_a_table_name_reaches_the_api(): void
    {
        $this->api();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        foreach (['Contracts', '1abc', 'a-b', 'x%2F..%2Fcheck'] as $bad)
            $this->as('Ada' . md5($bad), ['admin'])->postJson("/admin/data-health/check/$bad")->assertNotFound();
        $this->assertSame([], $this->posts());
    }
}
