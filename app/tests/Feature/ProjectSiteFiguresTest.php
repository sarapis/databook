<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Settings › Data figures (decision 50, the Figures tab until docs/MANAGE-SITE-REDESIGN-PLAN.md;
 * ProjectSiteAdmin::saveFigures): the measurements the figures gate checks documents against,
 * replaced by a collab-style export. A Project admin's. The api is a stub.
 */
class ProjectSiteFiguresTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array',
                'database.connections.accounts' => self::accountsConnection()]);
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

    private function api(array $routes): void
    {
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function editor(): self
    {
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => 'ed@databook.test', 'display_name' => 'Ed', 'created_at' => now()]);
        DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => 'project-admin', 'scope' => 'project:undata', 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => 'token-of-ed', 'access_expires_at' => time() + 3600]]);
    }

    private function content(): array
    {
        return ['project' => 'undata', 'config' => ['project' => ['name' => 'UN Data Commons']], 'documents' => [], 'pages' => [],
                'questions' => [], 'figures' => ['figures' => ['corpus.variables' => 6025, 'corpus.peer_groups' => 1916],
                'generated_from' => 'probe/cache', 'generated_at' => '2026-09-18', 'updated_at' => '2026-10-16 12:00', 'updated_by' => 'person:1'],
                'figures_used' => [['doc' => 'finding-platform-probe', 'key' => 'corpus.variables', 'text' => '6,025'],
                                   ['doc' => 'summary', 'key' => 'corpus.invented', 'text' => '12']]];
    }

    public function test_the_old_tab_moved_into_settings(): void
    {
        $this->api([]);
        $this->editor()->get('/my/projects/undata/site/figures')
            ->assertStatus(301)->assertRedirect('/my/projects/undata/site/settings#figures');
    }

    public function test_settings_lists_the_measurements_where_each_is_stated_and_what_is_unmeasured(): void
    {
        $this->api(['/project-sites/undata/content' => $this->content()]);
        $this->editor()->get('/my/projects/undata/site/settings')->assertOk()
            ->assertSee('2 figures, measured from <code>probe/cache</code> on 2026-09-18', false)
            ->assertSee('<td><code>corpus.variables</code></td><td>6025</td>', false)
            ->assertSee('finding-platform-probe')
            ->assertSee('Stated but not measured: <code>corpus.invented</code>', false);
    }

    public function test_saving_measurements_that_old_prose_contradicts_says_which_documents_to_correct(): void
    {
        $this->api(['/project-sites/undata/content/figures' => ['ok' => true, 'figures' => 2, 'published' => null,
            'drift' => ['finding-platform-probe says "6,025" for "corpus.variables" and the measurement is "6100"']]]);
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)
            ->post('/my/projects/undata/site/figures', ['json' => '{"figures": {"corpus.variables": 6100, "corpus.peer_groups": 1916}}'])
            ->assertRedirect('/my/projects/undata/site/settings#figures')
            ->assertSessionHas('siteError', fn ($m) => str_contains($m, 'the site was NOT updated') && str_contains($m, 'measurement is "6100"'));
        $sent = json_decode(collect(explode("\n", trim(file_get_contents($this->log))))->last(), true);
        $this->assertSame(['figures' => ['corpus.variables' => 6100, 'corpus.peer_groups' => 1916]], $sent['body']);
    }

    public function test_text_that_is_not_json_is_refused_before_the_api(): void
    {
        $this->api([]);
        $this->editor()->withoutMiddleware(VerifyCsrfToken::class)
            ->post('/my/projects/undata/site/figures', ['json' => 'figures: 12'])
            ->assertSessionHas('siteError', 'That is not JSON: paste or upload a figures export.');
        $this->assertSame('', trim((string) file_get_contents($this->log)));
    }
}
