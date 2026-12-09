<?php

namespace Tests\Feature;

use App\Http\Controllers\ProcurementController;
use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /admin/vendor-hq: the vendor HQ review queue (VendorHqReview), on the
 * `vendor-review` grant (RequireWorkspaceRole). The api checks the same grant
 * on every call (api/tests/test_vendor_hq_review.py); these pin what the APP
 * renders and sends, and that a decision forgets the Vendors page's cached map.
 */
class VendorHqReviewTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    /** @var resource|null */
    private $server;
    private string $log = '';
    private string $body = '';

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
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ([$this->log, $this->body] as $f)
            if ($f && file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(?array $answer = null, int $status = 200): void
    {
        $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_STATUS' => (string) $status];
        if ($answer !== null) {
            $this->body = tempnam(sys_get_temp_dir(), 'apibody');
            file_put_contents($this->body, json_encode($answer));
            $env['API_RECORDER_BODY'] = $this->body;
        }
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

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

    /** One flagged vendor, shaped as api/routers/vendor_hq_review.py serves it. */
    private function queue(): array
    {
        $item = [
            'key' => '1871820', 'vendor_id' => '1871820', 'vendor_name' => 'Tyler <Technologies> Inc',
            'contracts' => 3, 'committed' => 12500000.0, 'ceiling' => 0.0,
            'resolved' => ['source' => 'researched', 'city' => 'Plano', 'state' => 'Texas',
                'country' => 'United States', 'parent_country' => 'United States'],
            'flags' => ['state differs from PASSPort (Texas vs Maine)'],
            'research' => ['company_city' => 'Plano', 'company_state' => 'Texas', 'company_country' => 'United States',
                'is_subsidiary' => false, 'parent_name' => null, 'parent_city' => null,
                'parent_country' => 'United States', 'confidence' => 'medium', 'note' => 'HQ moved in 2008.',
                'sources' => [['title' => 'Tyler 10-K', 'uri' => 'https://www.sec.gov/tyler']],
                'checked_at' => '2026-09-30 12:00:00+00'],
            'passport' => ['company_city' => 'Yarmouth', 'company_state' => 'Maine',
                'company_country' => 'United States', 'parent_country' => 'United States'],
            'passport_raw' => ['city' => 'Yarmouth', 'state' => 'Maine', 'country' => 'UNITED STATES'],
            'curated' => null, 'review' => null,
        ];
        return ['available' => true, 'queue' => [$item], 'curated' => [], 'decided' => [],
            'counts' => ['queue' => 1, 'curated' => 0, 'decided' => 0], 'vendors' => 954,
            'vocabulary' => ['states' => ['Maine', 'Texas'], 'countries' => ['Ireland', 'United States'],
                'decisions' => ['research', 'passport', 'custom', 'undetermined']]];
    }

    // ── who may open it ────────────────────────────────────────────────────

    public function test_without_the_grant_it_is_403_and_nothing_reaches_the_api(): void
    {
        $this->api($this->queue());
        $this->as('Pending', [])->get('/admin/vendor-hq')->assertForbidden();
        $this->as('Vol', ['volunteer'])->get('/admin/vendor-hq')->assertForbidden();
        $this->as('Rev', ['reviewer'])->get('/admin/vendor-hq')->assertForbidden();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Rev2', ['reviewer'])->postJson('/admin/vendor-hq/1871820/decision', ['decision' => 'research'])
            ->assertForbidden();
        $this->assertSame([], $this->recorded());
    }

    public function test_signed_out_goes_to_sign_in(): void
    {
        $this->api($this->queue());
        $this->get('/admin/vendor-hq')->assertRedirect('/sign-in?return=%2Fadmin%2Fvendor-hq');
        $this->withoutMiddleware(VerifyCsrfToken::class)
            ->postJson('/admin/vendor-hq/1871820/decision', ['decision' => 'research'])->assertStatus(401);
        $this->assertSame([], $this->recorded());
    }

    public function test_the_grant_opens_the_page_with_the_evidence(): void
    {
        $this->api($this->queue());
        $res = $this->as('Vera', ['vendor-review'])->get('/admin/vendor-hq');
        $res->assertOk()
            ->assertSee('1 vendor to review')
            ->assertSee('Tyler &lt;Technologies&gt; Inc', false)        // escaped
            ->assertDontSee('Tyler <Technologies> Inc', false)
            ->assertSee('state differs from PASSPort (Texas vs Maine)')
            ->assertSee('HQ moved in 2008.')
            ->assertSee('href="https://www.sec.gov/tyler"', false)
            ->assertSee('Yarmouth, Maine, UNITED STATES')
            ->assertSee('$12.5M committed')
            ->assertSee('within about 10 minutes')
            ->assertSee('data-label="Projects" aria-expanded="true"', false);   // the one menu: a task is its project's
        // a vendor reviewer is not an admin: the admin-only tabs stay hidden
        $res->assertDontSee('href="' . route('admin.people') . '"', false);
        $calls = $this->recorded();
        $this->assertSame('/admin/vendor-hq', $calls[0]['uri']);
        $this->assertSame('token-of-Vera', $calls[0]['user'], 'the person must reach the api, which checks the grant again');
    }

    public function test_an_admin_also_passes(): void
    {
        $this->api($this->queue());
        $this->as('Ada', ['admin'])->get('/admin/vendor-hq')->assertOk()->assertSee('1 vendor to review');
    }

    public function test_the_api_refusing_the_person_renders_a_403_not_an_outage(): void
    {
        $this->api(['detail' => 'this needs the vendor-review role'], 403);
        $this->as('Vera', ['vendor-review'])->get('/admin/vendor-hq')->assertForbidden()
            ->assertSee('Your account does not have the role this needs');
    }

    public function test_managers_of_digital_services_work_it_and_the_old_grant_is_never_written(): void
    {
        // D11 (docs/ACCESS-MODEL-PLAN.md): Vendor HQ is a Digital Services queue. An admin makes a
        // Manager of Digital Services, which opens it; the vendor-review role is never granted again.
        $db = DB::connection('accounts');
        $target = $db->table('person')->insertGetId(['email' => 'v@example.org', 'display_name' => 'V', 'created_at' => now()]);
        $this->as('Ada', ['admin'])->get('/admin/people')->assertOk()
            ->assertDontSee('<option value="vendor-review">', false);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Ada2', ['admin'])->post("/admin/people/$target/grants", ['role' => 'vendor-review'])
            ->assertSessionHas('people_error', fn ($m) => str_contains($m, 'vendor-review is retired'));
        $this->as('Ada3', ['admin'])->post("/admin/people/$target/grants", ['role' => 'manager', 'scope' => 'project:digital-services'])
            ->assertSessionHas('people_ok');
        $roles = \App\Identity\Access::of([['role' => 'manager', 'scope' => 'project:digital-services']])->roles();
        $this->assertTrue(\App\Http\Middleware\RequireWorkspaceRole::holds($roles, 'vendor-review'));
        $this->assertFalse(\App\Http\Middleware\RequireWorkspaceRole::holds(
            \App\Identity\Access::of([['role' => 'manager', 'scope' => 'project:ops']])->roles(), 'vendor-review'));
    }

    // ── deciding ───────────────────────────────────────────────────────────

    public function test_a_post_without_a_csrf_token_is_refused(): void
    {
        $this->api(['ok' => true]);
        // ⚠ VerifyCsrfToken passes everything while env is 'testing'.
        $this->app['env'] = 'local';
        $this->as('Vera', ['vendor-review'])->post('/admin/vendor-hq/1871820/decision', ['decision' => 'research'])
            ->assertStatus(419);
        $this->assertSame([], $this->recorded());
    }

    public function test_a_decision_is_proxied_without_the_browsers_actor_and_forgets_the_cached_map(): void
    {
        $this->api(['ok' => true, 'key' => '1871820']);
        Cache::put(ProcurementController::VENDOR_LOCATIONS_CACHE_KEY, ['states' => []], 3600);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Vera', ['vendor-review'])
            ->postJson('/admin/vendor-hq/name:ACMECORP/decision', ['decision' => 'undetermined', 'note' => 'n', 'actor' => 'mallory'])
            ->assertOk();
        $calls = $this->recorded();
        $this->assertCount(1, $calls);
        $this->assertSame('POST', $calls[0]['method']);
        $this->assertSame('/admin/vendor-hq/name%3AACMECORP/decision', $calls[0]['uri']);
        $this->assertArrayNotHasKey('actor', $calls[0]['body'], 'a browser-sent actor reached the audit trail');
        $this->assertSame('token-of-Vera', $calls[0]['user']);
        $this->assertNull(Cache::get(ProcurementController::VENDOR_LOCATIONS_CACHE_KEY),
            'the Vendors page would keep showing the old map for 6 hours');
    }

    public function test_a_refused_decision_keeps_the_cache_and_returns_the_reason(): void
    {
        $this->api(['detail' => 'company_country is not a country'], 400);
        Cache::put(ProcurementController::VENDOR_LOCATIONS_CACHE_KEY, ['states' => []], 3600);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Vera', ['vendor-review'])
            ->postJson('/admin/vendor-hq/1871820/decision', ['decision' => 'custom'])
            ->assertStatus(400)->assertJson(['detail' => 'company_country is not a country']);
        $this->assertNotNull(Cache::get(ProcurementController::VENDOR_LOCATIONS_CACHE_KEY));
    }

    public function test_a_key_that_is_not_the_apis_shape_never_routes(): void
    {
        $this->api(['ok' => true]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Vera', ['vendor-review'])->postJson('/admin/vendor-hq/name:acme/decision', [])->assertNotFound();
        $this->as('Vera2', ['vendor-review'])->postJson('/admin/vendor-hq/..%2Forgs/decision', [])->assertNotFound();
        $this->assertSame([], $this->recorded());
    }
}
