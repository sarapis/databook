<?php

namespace Tests\Feature;

use App\Custom\DatabookAPI;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * A manager's "View as: Manager · Member · Public" on a project site's pages (design study
 * 2026-11-21, D1). The api narrows (api/tests/test_site_view_as.py); here: who sees the bar,
 * that the choice reaches the api as ?as= only on the site's own pages, and the way back
 * from a private site the public cannot see. Fictional data only.
 */
class SiteViewAsTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const SITE = '/sites/digital-services';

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

    private function tmp(string $prefix, ?string $content = null): string
    {
        $f = tempnam(sys_get_temp_dir(), $prefix);
        if ($content !== null)
            file_put_contents($f, $content);
        return $this->files[] = $f;
    }

    private function api(array $routes): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'), 'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    /** The site calls the app made: [uri, user]. */
    private function siteCalls(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_values(array_map(fn ($c) => [$c['uri'], $c['user']],
            array_filter(array_map(fn ($l) => json_decode($l, true), $lines), fn ($c) => str_starts_with($c['uri'], '/project-sites/'))));
    }

    private function as(string $name, array $session = []): self
    {
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]] + $session);
    }

    private function live(array $viewer): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        return ['viewer' => $viewer] + $live + ['comments' => ['questions' => [], 'documents' => []]];
    }

    public function test_only_a_real_manager_sees_the_bar(): void
    {
        $this->api(['/project-sites/digital-services' => $this->live(['member' => true, 'manager' => true, 'as' => null,
            'real_member' => true, 'real_manager' => true])]);
        $html = $this->as('Manny')->get(self::SITE . '/questions')->assertOk()->getContent();
        $this->assertStringContainsString('aria-label="View as"', $html);
        $this->assertMatchesRegularExpression('#is-on"\s*aria-pressed="true">Manager</button>#', $html);

        $this->api(['/project-sites/digital-services' => $this->live(['member' => true, 'manager' => false, 'as' => null,
            'real_member' => true, 'real_manager' => false])]);
        $this->assertStringNotContainsString('aria-label="View as"', $this->as('Mem')->get(self::SITE . '/questions')->getContent());
    }

    public function test_the_choice_reaches_the_api_as_a_narrowing_and_the_bar_says_so(): void
    {
        $this->as('Manny')->post(self::SITE . '/view-as', ['as' => 'public', 'back' => self::SITE . '/questions'])
            ->assertRedirect(self::SITE . '/questions')->assertSessionHas('site_view_as.digital-services', 'public');
        $this->as('Manny')->post(self::SITE . '/view-as', ['as' => 'public', 'back' => 'https://example.org/x'])
            ->assertRedirect(self::SITE);
        $this->as('Manny')->post(self::SITE . '/view-as', ['as' => 'manager'])->assertSessionMissing('site_view_as.digital-services');

        $this->api(['/project-sites/digital-services' => $this->live(['member' => false, 'manager' => false, 'as' => 'public',
            'real_member' => true, 'real_manager' => true])]);
        $html = $this->as('Manny', ['site_view_as' => ['digital-services' => 'public']])->get(self::SITE . '/questions')->assertOk()->getContent();
        $this->assertContains(['/project-sites/digital-services?as=public', 'token-of-Manny'], $this->siteCalls());
        $this->assertStringContainsString('You are seeing this site as the public sees it', $html);
        $this->assertMatchesRegularExpression('#is-on"\s*aria-pressed="true">Public</button>#', $html);
        $this->flushSession();
        $this->post(self::SITE . '/view-as', ['as' => 'public'])->assertForbidden();
    }

    public function test_the_choice_applies_only_on_the_sites_own_pages(): void
    {
        foreach (['/my/projects' => null, '/ask' => null, '/sites/digital-services/questions' => 'member', '/sites/digital-services' => 'member'] as $path => $want) {
            $req = Request::create($path);
            $req->setLaravelSession($s = app('session')->driver());
            $s->put('site_view_as', ['digital-services' => 'member']);
            app()->instance('request', $req);
            $this->assertSame($want, DatabookAPI::siteViewAs('digital-services'), $path);
        }
    }

    public function test_viewing_a_private_site_as_the_public_says_so_and_offers_the_way_back(): void
    {
        $this->api(['/project-sites/digital-services' => ['__status' => 404, '__body' => ['detail' => 'no such site']]]);
        $r = $this->as('Manny', ['site_view_as' => ['digital-services' => 'public']])->get(self::SITE . '/questions');
        $r->assertNotFound()->assertSee('This site is private, so the public sees a "not found" page here.', false)
            ->assertSee('Back to your own view');
        $this->assertStringContainsString('no-store', $r->headers->get('Cache-Control'));
    }
}
