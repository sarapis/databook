<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * "Where this came from" (owner, 2026-10-07): the contract page, the vendor page and the
 * tables page show the City file behind their data (App\Custom\SourceFiles,
 * <x-db.source-files>), from the api's read-only /provenance/sources.
 */
class SourceFilesTest extends TestCase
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

    private const SOURCES = ['available' => true, 'sources' => [
        'contracts' => ['kind' => 'file', 'source_url' => 'https://passport.test/c.csv', 'sha256' => 'aaaabbbbccccdddd000000000000000000000000000000000000000000000000',
            'digest' => null, 'pages' => null, 'bytes' => 41000000, 'fetched_at' => '2026-10-07 03:30:05+00', 'downloadable' => true],
        'checkbook_contract_value' => ['kind' => 'pages', 'source_url' => 'https://checkbook.test', 'sha256' => 'mmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmm',
            'digest' => 'dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd', 'pages' => 1600, 'bytes' => 9000, 'fetched_at' => '2026-10-07 09:00:08+00', 'downloadable' => false],
    ]];

    private function contractApi(array $sources): void
    {
        $this->api([
            '/oce/contract/' => ['contract' => ['contract_id' => 'CT1-858-20221111111', 'ctr_id' => '101', 'vendor_name' => 'ACME WEB',
                'agency' => 'DoITT', 'contract_title' => 'Website hosting', 'award_amount' => null, 'current_amount' => 500000,
                'value_source' => 'checkbook', 'pending_amount' => 0], 'spend_timeline' => ['labels' => [], 'values' => []]],
            '/provenance/sources' => $sources,
        ]);
    }

    public function test_the_contract_page_shows_where_its_figures_came_from(): void
    {
        $this->contractApi(self::SOURCES);
        $page = $this->get('/procurement/contract/CT1-858-20221111111');
        $this->assertSame(200, $page->getStatusCode());
        $page->assertSee('Where this came from')->assertSee('PASSPort contracts (MOCS)')->assertSee('Checkbook contract values')
            ->assertSee('aaaabbbbccccdddd', false)->assertSee('/provenance/files/aaaabbbbccccdddd', false)
            ->assertSee('not kept for download here', false)->assertSee('1,600 pages')
            ->assertSee('SHA-256 of the page manifest')->assertSee('9 KB')
            ->assertSee('it changes no amount', false)          // #668's pending wording, rendered
            ->assertDontSee('@if', false)->assertDontSee('@endif', false);      // a glued directive renders as text
        $asked = array_values(array_filter(array_column($this->recorded(), 'uri'), fn ($u) => str_starts_with($u, '/provenance/sources')));
        $this->assertSame(['/provenance/sources?tables=contracts%2Ccheckbook_contract_value'], $asked,
            'a base-less contract names Checkbook\'s value; no payments, so no lake');
    }

    public function test_no_known_source_means_no_panel_never_an_empty_one(): void
    {
        $this->contractApi(['available' => false, 'sources' => []]);
        $page = $this->get('/procurement/contract/CT1-858-20221111111');
        $this->assertSame(200, $page->getStatusCode());
        $page->assertDontSee('Where this came from');
    }

    public function test_the_tables_page_lists_each_tables_last_city_file(): void
    {
        $this->api(['/table-stats' => ['rows' => [
                ['table_name' => 'contracts', 'row_count' => 62776, 'size_bytes' => 1, 'last_ingested' => '2026-10-07', 'status' => 'ok', 'ingestion_status' => 'success', 'source_url' => ''],
                ['table_name' => 'schoolcampus', 'row_count' => 10, 'size_bytes' => 1, 'last_ingested' => '2026-10-01', 'status' => 'ok', 'ingestion_status' => 'success', 'source_url' => 'https://data.cityofnewyork.us/x'],
                ['table_name' => 'contract_timeline', 'row_count' => 10, 'size_bytes' => 1, 'last_ingested' => '2026-10-01', 'status' => 'ok', 'ingestion_status' => 'success', 'source_url' => '']],
                'total_tables' => 3],
            '/provenance/sources' => self::SOURCES]);
        $page = $this->get('/about/tables');
        $this->assertSame(200, $page->getStatusCode());
        $page->assertSee('Last City file')->assertSeeInOrder(['contracts', '2026-10-07', 'aaaabbbbcccc', 'download'], false)
            ->assertSeeInOrder(['schoolcampus', 'not hashed yet'], false)                 // a City dataset, no hash yet
            ->assertSeeInOrder(['contract_timeline', 'no City file recorded'], false);  // built by Databook (2026-10-07)
        $this->assertContains('/provenance/sources?tables=%2A', array_column($this->recorded(), 'uri'));
    }
}
