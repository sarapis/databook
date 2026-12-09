<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The public Workspace page, /workspace (App\Http\Controllers\WorkspaceLanding), and
 * a project site's "← Workspace": signed out, the page; signed in, the person's own
 * projects (owner, 2026-10-11).
 */
class WorkspaceLandingTest extends TestCase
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
            'identity.signup_url' => 'https://accounts.test/if/flow/databook-enrollment/',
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

    private function api(array $routes): void
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $env = ['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function as(string $name, array $grants = []): self
    {
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($grants as [$role, $scope])
            DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private function live(): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        $live['manifest']['project']['home'] = 'research.digital-reform';
        $live['manifest']['project']['artifacts'] = [
            ['slug' => 'contracts', 'title' => 'Contracts', 'route' => 'research.digital-reform.contracts']];
        return $live + ['comments' => ['questions' => [], 'documents' => []]];
    }

    public function test_signed_out_the_page_sells_the_workspace_lists_projects_and_offers_both_doors(): void
    {
        $this->api(['/project-sites' => ['projects' => [
            ['project' => 'digital-services', 'name' => 'Digital Services', 'tagline' => 'How the City <b>buys</b>', 'published_at' => '2026-10-11']]]]);
        $this->get('/workspace')->assertOk()
            ->assertSee('Do real research on how New York City works.')
            ->assertSee('href="http://localhost/sites/digital-services"', false)
            ->assertSee('How the City &lt;b&gt;buys&lt;/b&gt;', false)
            ->assertSee('href="https://accounts.test/if/flow/databook-enrollment/"', false)
            ->assertSee('Create your account')
            ->assertSee('href="http://localhost/sign-in?return=%2Fmy%2Fprojects"', false)
            // what needs approval says so
            ->assertSee('Get approved for more.');
    }

    public function test_signed_in_the_page_sends_you_to_your_projects(): void
    {
        $this->as('Pat')->get('/workspace')->assertRedirect(route('my.tasks'));
    }

    public function test_the_way_back_from_a_site_is_the_projects_page_for_everyone(): void
    {
        // "← Projects" (owner, 2026-10-23): the Projects page, signed in or out (it was the
        // Workspace pitch signed out and the person's Workspace projects signed in).
        $this->api(['/project-sites/digital-services' => $this->live()]);
        $this->get('/sites/digital-services/contracts')
            ->assertSee('<a href="http://localhost/sites" class="ps-crumb-root" title="All projects">', false);
        $this->as('Pat')->get('/sites/digital-services/contracts')
            ->assertSee('<a href="http://localhost/sites" class="ps-crumb-root" title="All projects">', false);
    }

    public function test_with_the_api_down_the_page_still_answers(): void
    {
        $this->get('/workspace')->assertOk()->assertSee('could not be loaded');
    }

    public function test_with_identity_off_no_sign_in_door_is_offered(): void
    {
        config(['identity.enabled' => false]);
        $this->get('/workspace')->assertOk()
            ->assertDontSee('href="https://accounts.test/if/flow/databook-enrollment/"', false)
            ->assertDontSee('href="http://localhost/sign-in', false);
    }

    // ── open-source alternatives, evaluated in the Workspace (plan decision 23) ──

    /** /oce/licenses as the api serves it (captured from the local stack, lists trimmed). */
    private function licences(): array
    {
        return json_decode(file_get_contents(base_path('tests/stubs/oce-licenses-open-source.json')), true);
    }

    // Since the Opportunities plan's step 6 the evaluation is the Open-source and AI-coding
    // assessments task, /review/assessments; /review/open-source 301s there.

    public function test_the_open_source_evaluation_is_a_workspace_page_and_signed_out_asks_for_sign_in(): void
    {
        $this->get('/review/open-source')->assertStatus(301)->assertRedirect(route('review.assessments'));
        $this->get('/review/assessments')->assertRedirect(route('identity.signin', ['return' => '/review/assessments']));
    }

    public function test_a_reviewer_is_offered_the_queue_and_anyone_else_how_it_is_decided(): void
    {
        $this->api(['/oce/licenses' => $this->licences(), '/review/queues' => ['queues' => [
            ['queue' => 'license-replacements', 'kind' => 'data', 'mode' => 'decide', 'awaiting' => 9]]]]);
        $this->as('Rev', [['volunteer', null], ['reviewer', 'project:digital-services']])->get('/review/assessments')->assertOk()
            ->assertSee('<h1 style="margin-bottom: var(--db-space-1);">Open-source and AI-coding assessments</h1>', false)
            ->assertSee('href="' . route('review.queue', ['queue' => 'license-replacements']) . '"', false)
            ->assertSee('Dolibarr');
        $this->as('Pat')->get('/review/assessments')->assertOk()
            ->assertSee('Volunteer to judge')->assertSee('Dolibarr')
            ->assertDontSee('href="' . route('review.queue', ['queue' => 'license-replacements']) . '"', false);
    }

    public function test_the_open_source_address_is_the_in_use_list_not_the_evaluation(): void
    {
        // The api refuses every call here; the site's restricted-route list is known (empty),
        // or SiteArtifact fails closed with a 503 (review 2026-11-14 L3).
        Cache::put('site_restricted:digital-services', [], 3600);
        // Since 2026-11-02 (owner): the address shows open source the City RUNS; the
        // evaluation of alternatives stays in the Workspace.
        $this->get('/sites/digital-services/products/open-source')->assertOk()
            ->assertSee('Open source the City runs')
            ->assertDontSee('Volunteer to judge');
    }
}
