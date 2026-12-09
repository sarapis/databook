<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * "Download your data" on the Account page (owner, 2026-12-04; Identity::downloadData). The
 * api builds the file from each store's owner and gates it to the token's person
 * (api/tests/test_my_data.py); these pin what the APP offers, asks and hands back.
 */
class DownloadMyDataTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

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

    private function api(array $routes = []): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec')];
        if ($routes)
            $env['API_RECORDER_ROUTES'] = $this->tmp('apiroutes', json_encode($routes));
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function as(string $name, array $roles = []): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    public function test_the_account_page_offers_the_download_and_says_what_is_in_it(): void
    {
        $this->api();
        $page = $this->as('Vol')->get('/my/account')->assertOk();
        $page->assertSee('href="' . route('identity.data') . '"', false)
            ->assertSee('Download your data')
            ->assertSee('One JSON file of your account, what you can do on Databook, what you follow,', false)
            ->assertSee("Nobody else's private details are in it.", false);
        // Delete your account (#1630) sits after it and links here first: download, then delete.
        $page->assertSeeInOrder(['Download your data</a>', 'Delete your account'], false);
    }

    public function test_the_download_is_the_apis_file_as_an_attachment_asked_with_the_persons_own_token(): void
    {
        $file = ['about' => ['site' => 'databook.nyc'], 'account' => ['id' => 1, 'name' => 'Vol'], 'grants' => [],
                 'follows' => ['follows' => [['id' => 3, 'kind' => 'title']], 'cadence' => 'weekly'],
                 'contributions' => ['annotations' => [], 'task_answers' => [], 'site_comments' => [], 'page_reports' => []],
                 'referrals' => [], 'ask_conversations' => [], 'unavailable' => []];
        $this->api(['/my-data/download' => $file]);
        $resp = $this->as('Vol')->get('/my/account/data')->assertOk();
        $this->assertMatchesRegularExpression('/^attachment; filename="databook-my-data-\d{4}-\d{2}-\d{2}\.json"$/',
            $resp->headers->get('Content-Disposition'));
        $this->assertStringContainsString('no-store', $resp->headers->get('Cache-Control'));
        $this->assertStringStartsWith('application/json', $resp->headers->get('Content-Type'));
        // Passed on byte for byte as the api sent it (never decoded and re-encoded).
        $this->assertSame(json_encode($file), $resp->getContent());
        $call = collect($this->recorded())->firstWhere('uri', '/my-data/download');
        $this->assertNotNull($call);
        $this->assertSame('GET', $call['method']);
        $this->assertSame('token-of-Vol', $call['user']);
        $this->assertNull($call['view_as']);
    }

    public function test_a_failed_build_goes_back_to_the_account_page_and_says_so(): void
    {
        $this->api(['/my-data/download' => ['__status' => 503, '__body' => ['detail' => 'down']]]);
        $this->as('Vol')->get('/my/account/data')->assertRedirect(route('identity.account'))
            ->assertSessionHas('account_error');
    }

    public function test_a_second_download_within_the_minute_says_so_on_the_account_page(): void
    {
        $this->api(['/my-data/download' => ['__status' => 429, '__body' => ['detail' => 'too soon']]]);
        $this->as('Vol')->get('/my/account/data')->assertRedirect(route('identity.account'))
            ->assertSessionHas('account_error', 'You can download your data once a minute. Try again shortly.');
        $this->get('/my/account')->assertOk()
            ->assertSee('You can download your data once a minute. Try again shortly.');
    }

    public function test_with_identity_off_it_is_404_and_signed_out_it_sends_you_to_sign_in(): void
    {
        $this->api();
        $this->get('/my/account/data')->assertRedirect();
        $this->assertStringContainsString('sign-in', (string) $this->get('/my/account/data')->headers->get('Location'));
        config(['identity.enabled' => false]);
        $this->get('/my/account/data')->assertNotFound();
        $this->assertEmpty(array_filter(array_column($this->recorded(), 'uri'), fn ($u) => $u === '/my-data/download'));
    }
}
