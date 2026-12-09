<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * "Add to this entry" (docs/OPPORTUNITIES-PLAN.md step 4): any signed-in person, one form
 * per kind of contribution, each forwarded to /opportunity-contribute with exactly its
 * own fields. The api decides moderation and trust (test_opportunity_contributions.py);
 * this pins what the APP offers, sends and says.
 */
class OpportunityAddTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const PAGE = '/sites/digital-services/opportunities/upcoming/85827Y1387/add';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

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
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_20_000000_pro_grant.php', '--force' => true]);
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

    private function api(array $routes): void
    {
        $this->log = $this->tmp('apirec');
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_STATUS' => '200',
                'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function sent(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_values(array_filter(array_map(fn ($l) => json_decode($l, true), array_values($lines)),
            fn ($r) => str_starts_with($r['uri'], '/opportunity-contribute')));
    }

    private function as(string $name): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private static function opts(array $over = []): array
    {
        return array_replace([
            'entry' => ['kind' => 'upcoming', 'id' => '85827Y1387', 'title' => '85827Y1387-FIGMA FY27 RENEWAL',
                        'product' => ['product_line' => 'Figma', 'publisher' => 'Figma', 'status' => 'line'],
                        'ai_proposal' => ['verdict' => 'possible', 'kind' => 'build-fresh', 'tier' => 'ai',
                                          'model' => 'gemini-3.5-flash-lite', 'evidence' => 'e']],
            'fields' => ['current_contract', 'category'], 'categories' => ['Website/CMS'],
            'not_digital' => 'not-digital', 'new_purchase' => 'none',
            'roles' => ['vendor', 'agency', 'researcher', 'other'],
            'assessments' => ['strong: build fresh', 'no: not an AI-coding opportunity'],
            'can_suggest' => true, 'can_assess' => true,
            'trusted' => ['facts' => false, 'review' => true, 'context' => false, 'suggest' => false, 'assess' => false],
        ], $over);
    }

    public function test_a_signed_out_visitor_is_sent_to_sign_in_and_the_entry_offers_the_link(): void
    {
        $this->api(['/oce/opportunities/upcoming/85827Y1387' => ['available' => true, 'found' => true,
            'entry' => OpportunitiesPageTest::upcoming(), 'contributions' => ['available' => true]]]);
        $this->get('/sites/digital-services/opportunities/upcoming/85827Y1387')->assertOk()
             ->assertSee(self::PAGE, false)->assertSee('Add to this entry');
        $r = $this->get(self::PAGE);
        $this->assertTrue($r->isRedirect() || $r->status() === 403, 'the form needs a signed-in person');
        $this->assertSame([], $this->sent());
    }

    public function test_every_part_is_offered_with_whether_it_waits_for_a_reviewer(): void
    {
        $this->api(['/opportunity-contribute/upcoming/85827Y1387' => self::opts()]);
        $this->as('Ana')->get(self::PAGE)->assertOk()
             ->assertSee('Save evidence')->assertSee('Suggest an open-source replacement')
             ->assertSee('Give an AI-coding assessment')->assertSee('Possible opportunity')
             ->assertSee('db-prov--ai', false)
             ->assertSee('Correct a fact')->assertSee('The contract this solicitation replaces')
             ->assertSee('Write a short review')->assertSee('Add context')
             ->assertSee('Agency staff (unofficial)')
             ->assertSee('You are trusted here: it publishes at once')     // the review
             ->assertSee('A reviewer checks it before it appears')         // everything else
             ->assertSee('never your name');
        $this->assertSame('token-of-Ana', $this->sent()[0]['user'], 'the api acts as the person');
    }

    public function test_a_product_with_no_known_line_takes_no_suggestion_and_no_proposal_no_assessment(): void
    {
        $this->api(['/opportunity-contribute/upcoming/85827Y1387' => self::opts(['can_suggest' => false, 'can_assess' => false])]);
        $this->as('Ana')->get(self::PAGE)->assertOk()
             ->assertSee('a suggestion has nowhere to be filed')
             ->assertSee('There is no AI-coding proposal for this product to confirm or correct yet.')
             ->assertDontSee('name="candidate"', false);
    }

    public function test_each_form_sends_only_its_own_fields_and_the_api_says_whether_it_published(): void
    {
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->api(['/opportunity-contribute/upcoming/85827Y1387' => ['ok' => true,
            'submission' => ['status' => 'pending', 'trusted' => false]]]);
        $this->as('Ana')->post(self::PAGE, ['action' => 'context', 'role' => 'agency',
            'body' => 'The team uses it for prototypes only.', 'candidate' => 'smuggled', 'source_url' => ''])
             ->assertRedirect()->assertSessionHas('add_ok');
        $this->as('Ana')->post(self::PAGE, ['action' => 'suggest', 'candidate' => 'Penpot',
            'url' => 'https://penpot.app', 'confidence' => 'strong', 'role' => 'smuggled']);
        $this->as('Ana')->post(self::PAGE, ['action' => 'nonsense'])->assertSessionHas('add_error');
        $s = $this->sent();
        $this->assertCount(2, $s, 'an unknown action never reaches the api');
        $this->assertSame(['action' => 'context', 'role' => 'agency', 'body' => 'The team uses it for prototypes only.',
                           'source_url' => ''], $s[0]['body']);
        $this->assertSame('suggest', $s[1]['body']['action']);
        $this->assertArrayNotHasKey('role', $s[1]['body']);
        $this->assertSame('POST', $s[1]['method']);
    }

    public function test_the_apis_reason_is_shown_when_it_refuses(): void
    {
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->api(['/opportunity-contribute/upcoming/85827Y1387' => ['__status' => 400,
            '__body' => ['detail' => 'a suggestion needs its source: an http(s) link']]]);
        $this->as('Ana')->post(self::PAGE, ['action' => 'suggest', 'candidate' => 'X', 'url' => 'ftp://x'])
             ->assertSessionHas('add_error', 'a suggestion needs its source: an http(s) link');
    }
}
