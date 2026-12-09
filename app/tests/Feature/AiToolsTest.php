<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /my/ai-tools, "Your own AI tool" (AiTools): connecting one's own AI tool to the
 * public MCP, and personal MCP keys. The api owns the keys and checks every grant
 * itself (api/tests/test_mcp_access.py); these pin what the APP offers, sends and
 * renders, and that a new key is shown once and kept nowhere.
 */
class AiToolsTest extends TestCase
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
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_20_000000_pro_grant.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_01_000000_project_admin_role.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_24_000000_access_model_roles.php', '--force' => true]);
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

    private const KEYS = ['/account/mcp-keys' => ['max_active' => 5, 'keys' => [
        ['id' => 3, 'label' => 'Laptop', 'shown' => 'dbk_AbCdEfGh', 'created_at' => '2026-10-06 12:00:00+00', 'revoked_at' => null],
        ['id' => 2, 'label' => 'Old script', 'shown' => 'dbk_ZyXwVuTs', 'created_at' => '2026-10-01 12:00:00+00', 'revoked_at' => '2026-10-02'],
    ]]];

    private function keyCalls(): array
    {
        return array_values(array_filter($this->recorded(), fn ($c) => str_starts_with($c['uri'], '/account/mcp-keys')));
    }

    public function test_identity_off_nothing_exists(): void
    {
        config(['identity.enabled' => false]);
        $this->get('/my/ai-tools')->assertNotFound();      // like /my: the smoke baseline pins this 404
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/my/ai-tools/keys')->assertNotFound();
    }

    public function test_signed_out_is_sent_to_sign_in(): void
    {
        $this->get('/my/ai-tools')->assertRedirect(route('identity.signin', ['return' => '/my/ai-tools']));
    }

    public function test_any_signed_in_person_reads_how_to_connect_and_may_hold_keys(): void
    {
        // docs/ACCESS-MODEL-PLAN.md D16: the MCP is public; a key only names the caller and
        // raises the rate limit, so it needs a signed-in person and no grant.
        $this->api(self::KEYS);
        $this->as('Pat', [])->get('/my/ai-tools')->assertOk()
            ->assertSee('claude mcp add --transport http databook-nyc https://api.databook.nyc/mcp', false)
            ->assertSee('Create a key')->assertDontSee('waiting for approval');
        $this->assertNotSame([], $this->keyCalls(), 'their keys are read');
    }

    public function test_an_approved_person_sees_their_keys_never_a_secret_and_the_menu_link(): void
    {
        $this->api(self::KEYS);
        $page = $this->as('Vol', ['volunteer'])->get('/my/ai-tools')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private');
        $page->assertSeeInOrder(['Laptop', 'dbk_AbCdEfGh', 'Revoke', 'Create a key', 'Revoked: Old script'], false)
            ->assertSee('action="' . route('my.ai-tools.revoke', ['key' => 3]) . '"', false)
            ->assertDontSee('id="new-key"', false)
            // the account menu's own link (one menu: Resources is gone, docs/ONE-MENU-PLAN.md)
            ->assertSee('href="' . route('my.ai-tools') . '" aria-current="page">AI tools</a>', false)
            ->assertDontSee('data-label="Resources"', false)
            // The account menu's name for it, with no eyebrow (design review 2026-12-03, m2).
            ->assertSee('<h1 class="db-my-welcome">AI tools</h1>', false)->assertDontSee('<div class="db-eyebrow">', false)
            ->assertSee('<title>AI tools · Databook</title>', false);
        $call = $this->keyCalls()[0];
        $this->assertSame(['GET', '/account/mcp-keys', 'token-of-Vol'], [$call['method'], $call['uri'], $call['user']]);
    }

    public function test_a_new_key_is_shown_once_in_the_response_and_kept_nowhere(): void
    {
        $secret = 'dbk_' . str_repeat('k', 43);
        $this->api(['/account/mcp-keys' => ['key' => $secret, 'id' => 9, 'label' => 'My laptop',
            'shown' => substr($secret, 0, 12), 'created_at' => 'now', 'revoked_at' => null]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $res = $this->as('Vol', ['volunteer'])->post('/my/ai-tools/keys', ['label' => 'My laptop'])->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')
            ->assertSee('id="new-key"', false)->assertSee($secret)
            ->assertSee('--header &quot;Authorization: Bearer ' . $secret . '&quot;', false)
            ->assertSee('shown only this once', false);
        $this->assertStringNotContainsString($secret, json_encode(session()->all()), 'never in the session');
        $post = $this->keyCalls()[0];
        $this->assertSame(['POST', ['label' => 'My laptop'], 'token-of-Vol'], [$post['method'], $post['body'], $post['user']]);
    }

    public function test_the_apis_limit_reason_is_shown(): void
    {
        $this->api(['/account/mcp-keys' => ['__status' => 409, '__body' => ['code' => 'too_many',
            'detail' => 'You can hold 5 keys. Revoke one first.']]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Vol', ['volunteer'])->post('/my/ai-tools/keys', [])->assertOk()
            ->assertSee('You can hold 5 keys. Revoke one first.')->assertDontSee('id="new-key"', false);
    }

    public function test_revoking_goes_to_the_api_as_the_person(): void
    {
        $this->api(['/account/mcp-keys/3/revoke' => ['id' => 3, 'revoked' => true]]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Vol', ['volunteer'])->post('/my/ai-tools/keys/3/revoke')
            ->assertRedirect(route('my.ai-tools'))->assertSessionHas('ai_tools_notice');
        $call = $this->keyCalls()[0];
        $this->assertSame(['POST', '/account/mcp-keys/3/revoke', 'token-of-Vol'], [$call['method'], $call['uri'], $call['user']]);
        $this->as('Vol2', ['volunteer'])->post('/my/ai-tools/keys/abc/revoke')->assertNotFound();
    }

    // ── answers filed from their own AI tool (file_answer) ─────────────────

    public function test_the_page_lists_the_answers_they_filed_and_todays_count(): void
    {
        $this->api(self::KEYS + ['/account/mcp-keys/answers' => ['today' => 3, 'daily_limit' => 100, 'answers' => [
            ['id' => 9001, 'created_at' => '2026-10-07 01:00:00+00', 'question' => 'How much does the City commit to Oracle?',
             'visibility' => 'private', 'key' => 'dbk_AbCdEfGh', 'removed' => 2],
            ['id' => 9000, 'created_at' => '2026-10-06 01:00:00+00', 'question' => 'Which agencies use Esri?',
             'visibility' => 'public', 'key' => 'dbk_AbCdEfGh', 'removed' => 0],
        ]]]);
        $this->as('Vol', ['volunteer'])->get('/my/ai-tools')->assertOk()
            ->assertSee('4. File your answers, with their sources')
            ->assertSee('3 of 100 filed today')
            ->assertSeeInOrder(['href="' . route('answers.show', ['id' => 9001]) . '"', 'How much does the City commit to Oracle?',
                '2 sentence(s) removed by the check', 'Private', 'Which agencies use Esri?', 'Published'], false);
        $this->assertSame(['/account/mcp-keys', '/account/mcp-keys/answers'],
            array_column($this->keyCalls(), 'uri'), 'keys, then the filed answers, as the person');
    }


    private function answer(array $over = []): array
    {
        return $over + ['id' => 9001, 'created_at' => '2026-10-07T01:00:00+00:00', 'question' => 'How much is committed?',
            'answer' => 'The City has committed $7,180.8M.', 'model' => 'claude-test', 'tools' => [], 'evidence' => [],
            'visibility' => 'private', 'mine' => true, 'source' => 'own-ai-tool',
            'removed' => [['That is 61% of the total.', ['61%']]]];
    }

    public function test_an_answer_from_someones_own_ai_tool_says_so_and_its_owner_sees_what_was_removed(): void
    {
        $this->api(['/ask/answers/9001' => $this->answer()]);
        $this->as('Vol', ['volunteer'])->get('/answers/9001')->assertOk()
            ->assertSee("filed from the asker's own AI tool", false)
            ->assertSee("Written by the asker's own AI tool through Databook's MCP server, not by Databook.", false)
            ->assertSee('1 sentence(s) removed by the figure check')
            ->assertSee('That is 61% of the total.')->assertSee('not found: 61%')
            ->assertDontSee('Civic-AI answer #9001');
    }

    public function test_a_published_one_read_by_someone_else_keeps_the_label_but_not_the_removed_list(): void
    {
        $this->api(['/ask/answers/9001' => $this->answer(['visibility' => 'public', 'mine' => false])]);
        $this->as('Other', ['volunteer'])->get('/answers/9001')->assertOk()
            ->assertSee("Written by the asker's own AI tool", false)
            ->assertDontSee('removed by the figure check')->assertDontSee('That is 61% of the total.');
    }

    public function test_a_chat_answer_keeps_its_civic_ai_label(): void
    {
        $this->api(['/ask/answers/9001' => $this->answer(['source' => 'databook', 'removed' => []])]);
        $this->as('Vol', ['volunteer'])->get('/answers/9001')->assertOk()
            ->assertSee('Civic-AI answer #9001')->assertDontSee("own AI tool", false);
    }
}
