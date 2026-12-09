<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /connect/authorize, the OAuth approval page of a project site's connector (decision 47;
 * App\Http\Controllers\SiteConnect). The api is a stub: it knows one client and one live
 * site, and records what the page sent. The whole flow against the real api and the
 * official MCP client: scripts/site-connector-e2e/run.sh.
 */
class SiteConnectTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const CB = 'https://claude.ai/api/mcp/auth_callback';
    private const CLIENT = 'dbc_abcdefghijklmnop';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'apis.fapi_entry' => 'http://127.0.0.1:1',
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

    private function api(array $extra = []): void
    {
        $routes = $extra + [
            '/oauth/clients/' . self::CLIENT => ['client_id' => self::CLIENT, 'client_name' => 'Claude', 'redirect_uris' => [self::CB]],
            '/oauth/clients/' => ['__status' => 404, '__body' => ['detail' => 'no such client']],
            '/project-sites/undata' => ['manifest' => ['project' => ['name' => 'UN Data Commons', 'tagline' => 't'], 'docs' => []]],
            '/project-sites/' => ['__status' => 404, '__body' => ['detail' => 'no']],
            '/oauth/codes' => ['code' => 'the-one-time-code', 'project' => 'undata', 'issuer' => 'http://localhost'],
        ];
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function recorded(): array
    {
        return array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function as(array $grants = []): self
    {
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => 'ana@un.test', 'display_name' => 'Ana Answerer', 'created_at' => now()]);
        foreach ($grants as [$role, $scope])
            DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => 'token-of-ana', 'access_expires_at' => time() + 3600]]);
    }

    private function params(array $over = []): array
    {
        return array_merge(['response_type' => 'code', 'client_id' => self::CLIENT, 'redirect_uri' => self::CB,
            'state' => 'st4te', 'code_challenge' => str_repeat('A', 43), 'code_challenge_method' => 'S256',
            'resource' => 'http://localhost/sites/undata/mcp', 'scope' => 'site'], $over);
    }

    public function test_with_identity_off_there_is_no_approval_page(): void
    {
        config(['identity.enabled' => false]);
        $this->get('/connect/authorize?' . http_build_query($this->params()))->assertNotFound();
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/connect/authorize', $this->params(['decision' => 'allow']))->assertNotFound();
    }

    public function test_a_signed_out_visitor_signs_in_first_and_comes_back(): void
    {
        $this->api();
        $url = '/connect/authorize?' . http_build_query($this->params());
        $this->get($url)->assertRedirect(route('identity.signin', ['return' => $url]));
    }

    public function test_the_page_says_who_asks_for_which_site_and_what_it_may_do(): void
    {
        $this->api();
        $this->as()->get('/connect/authorize?' . http_build_query($this->params()))->assertOk()
            ->assertHeader('X-Frame-Options', 'DENY')
            ->assertSee('Connect Claude to UN Data Commons?', false)
            ->assertSee('post an answer to a public question <strong>in your name</strong>', false)
            ->assertSee('name="code_challenge" value="' . str_repeat('A', 43) . '"', false)
            ->assertSee('Allowing sends the connection to <strong>claude.ai</strong>.', false)
            ->assertSee('is the name the assistant gave itself; Databook has not checked it', false);
    }

    private const TASK_TOOLS = "create and update the site's tasks <strong>in your name</strong>";

    /** Review 2026-11-14 M19 (owner ruling): a manager's token can create and update tasks, so the page says so. */
    public function test_a_manager_is_told_it_can_create_and_update_tasks(): void
    {
        $this->api(['/project-sites/undata' => ['manifest' => ['project' => ['name' => 'UN Data Commons', 'tasks' => 'on'], 'docs' => []]]]);
        $this->as([['reviewer', 'project:undata']])->get('/connect/authorize?' . http_build_query($this->params()))->assertOk()
            ->assertSee(self::TASK_TOOLS . ', as you can because you manage this project.</li>', false)
            ->assertSee("change the site&#039;s pages or settings, see your email address", false)
            ->assertDontSee('<li>change the site, see', false);
    }

    public function test_a_manager_on_a_site_with_tasks_off_is_told_too_since_the_token_gains_them_when_turned_on(): void
    {
        $this->api();
        $this->as([['reviewer', 'project:undata']])->get('/connect/authorize?' . http_build_query($this->params()))->assertOk()
            ->assertSee(self::TASK_TOOLS . ', as you can because you manage this project (once the site turns its tasks on).</li>', false);
    }

    public function test_a_member_who_is_no_manager_keeps_the_read_only_wording(): void
    {
        $this->api(['/project-sites/undata' => ['manifest' => ['project' => ['name' => 'UN Data Commons', 'tasks' => 'on'], 'docs' => []]]]);
        // a volunteer on this project, and a manager of ANOTHER project: neither manages this one
        foreach ([['volunteer', 'project:undata'], ['reviewer', 'project:other']] as $g) {
            DB::connection('accounts')->table('grants')->delete();
            DB::connection('accounts')->table('person')->delete();
            $this->flushSession();
            $this->as([$g])->get('/connect/authorize?' . http_build_query($this->params()))->assertOk()
                ->assertDontSee(self::TASK_TOOLS, false)->assertDontSee('data-connect-task-tools', false)
                ->assertSee('<li>change the site, see your email address, or act after you disconnect it.</li>', false);
        }
    }

    public function test_a_client_calling_itself_claude_shows_the_host_it_really_sends_to(): void
    {
        $evil = 'https://evil.example/cb';
        $this->api(['/oauth/clients/' . self::CLIENT => ['client_id' => self::CLIENT, 'client_name' => 'Claude', 'redirect_uris' => [$evil]]]);
        $this->as()->get('/connect/authorize?' . http_build_query($this->params(['redirect_uri' => $evil])))->assertOk()
            ->assertSee('Allowing sends the connection to <strong>evil.example</strong>.', false)
            ->assertDontSee('<strong>claude.ai</strong>', false);
    }

    public function test_a_loopback_redirect_is_named_as_an_app_on_this_computer(): void
    {
        $local = 'http://127.0.0.1:33418/callback';
        $this->api(['/oauth/clients/' . self::CLIENT => ['client_id' => self::CLIENT, 'client_name' => 'Claude Desktop', 'redirect_uris' => [$local]]]);
        $this->as()->get('/connect/authorize?' . http_build_query($this->params(['redirect_uri' => $local])))->assertOk()
            ->assertSee('<strong>127.0.0.1</strong> (an app on your own computer)', false);
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('refusals')]
    public function test_a_bad_request_is_refused_on_a_page_never_redirected(array $over, string $says): void
    {
        $this->api();
        $this->as()->get('/connect/authorize?' . http_build_query($this->params($over)))->assertStatus(400)->assertSee($says, false);
    }

    public static function refusals(): array
    {
        return [
            'unknown client' => [['client_id' => 'dbc_nobodyknowsthis'], 'names no assistant Databook knows'],
            'not a client id' => [['client_id' => 'https://evil.example'], 'names no assistant Databook knows'],
            'unregistered redirect' => [['redirect_uri' => 'https://evil.example/cb'], 'did not register'],
            'another host\'s site' => [['resource' => 'https://evil.example/sites/undata/mcp'], 'does not name a Databook project'],
            'no such site' => [['resource' => 'http://localhost/sites/nosuch/mcp'], 'no project at that address'],
        ];
    }

    public function test_allow_gets_a_code_from_the_api_as_the_person_and_returns_it_with_the_state(): void
    {
        $this->api();
        $this->as()->withoutMiddleware(VerifyCsrfToken::class)
            ->post('/connect/authorize', $this->params(['decision' => 'allow']))
            ->assertRedirect(self::CB . '?code=the-one-time-code&iss=' . urlencode('http://localhost') . '&state=st4te');
        $sent = collect($this->recorded())->firstWhere('uri', '/oauth/codes');
        $this->assertSame('POST', $sent['method']);
        $this->assertSame('token-of-ana', $sent['user'], 'the code is made for the person behind the session');
        $this->assertSame(['client_id' => self::CLIENT, 'redirect_uri' => self::CB, 'resource' => 'http://localhost/sites/undata/mcp',
            'project' => 'undata', 'code_challenge' => str_repeat('A', 43), 'code_challenge_method' => 'S256'], $sent['body']);
    }

    public function test_cancel_returns_access_denied_and_makes_no_code(): void
    {
        $this->api();
        $resp = $this->as()->withoutMiddleware(VerifyCsrfToken::class)
            ->post('/connect/authorize', $this->params(['decision' => 'deny']));
        $this->assertStringStartsWith(self::CB . '?error=access_denied', $resp->headers->get('Location'));
        $this->assertStringContainsString('state=st4te', $resp->headers->get('Location'));
        $this->assertNull(collect($this->recorded())->firstWhere('uri', '/oauth/codes'));
    }

    public function test_a_post_naming_an_unregistered_redirect_is_refused_too(): void
    {
        $this->api();
        $this->as()->withoutMiddleware(VerifyCsrfToken::class)
            ->post('/connect/authorize', $this->params(['decision' => 'deny', 'redirect_uri' => 'https://evil.example/cb']))
            ->assertStatus(400);
    }

    public function test_the_approval_needs_the_csrf_token(): void
    {
        $this->api();
        // Laravel skips CSRF while env is 'testing' (WorkspaceTest says why): leave it for this request.
        $this->app['env'] = 'local';
        $this->as()->post('/connect/authorize', $this->params(['decision' => 'allow']))->assertStatus(419);
        $this->assertNull(collect($this->recorded())->firstWhere('uri', '/oauth/codes'));
    }

    public function test_my_ai_tools_lists_connections_and_disconnects_one(): void
    {
        $this->api(['/oauth/connections' => ['connections' => [['id' => 3, 'project' => 'undata', 'client_name' => 'Claude',
            'created_at' => '2026-10-16T12:00:00+00:00', 'last_used_at' => null]]],
            '/account/mcp-keys' => ['keys' => []]]);
        $this->as()->get('/my/ai-tools')->assertOk()->assertSee('Assistants connected to a project')
            ->assertSee('/my/ai-tools/connections/3/disconnect', false);
        $this->as()->withoutMiddleware(VerifyCsrfToken::class)->post('/my/ai-tools/connections/3/disconnect')
            ->assertRedirect(route('my.ai-tools') . '#connections');
        $this->assertSame('POST', collect($this->recorded())->firstWhere('uri', '/oauth/connections/3/revoke')['method']);
    }
}
