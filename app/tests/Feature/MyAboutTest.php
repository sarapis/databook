<?php

namespace Tests\Feature;

use App\Identity\AboutMe;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Blade;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /my/about, About Me (docs/WORKSPACE-PLAN.md §6, owner 2026-12-01): the person's name, Public credit
 * (moved here from /my/account), a one-line Home summary linking to Where I Live, and What you know:
 * topics, languages and the consent switch, OFF until the person turns it on. All private
 * (App\Identity\AboutMe, accounts DB `person_about`, never granted to the api).
 */
class MyAboutTest extends TestCase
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
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php',
                  '2026_10_07_000000_create_volunteer_application.php', '2026_11_09_000000_create_person_place_and_volunteer_interest.php', '2026_12_03_000000_create_person_places.php',
                  '2026_12_02_100000_create_person_about.php', '2026_12_02_000000_create_person_work.php',
                  '2026_12_02_200000_create_person_work_situation.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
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

    /** The api as the stub recorder (tests/stubs/api-recorder.php) serves it; returns the call log's path. */
    private function api(array $routes): string
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_STATUS' => '200']);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        return $log;
    }

    /** A person who saved a job, two wanted titles and a company on Work. */
    private function worker(): int
    {
        $id = $this->person('Pat');
        \App\Identity\YourWork::save($id, ['title_code' => '22122', 'org_id' => 170010841, 'salary_rate' => 81234.5, 'rate_year' => '2025']);
        \App\Identity\YourWork::saveSituation($id, ['staff' => true, 'prospective' => true, 'vendor' => true,
            'wanted_titles' => ['91628', '70210'], 'vendor_id' => '1621568']);
        return $id;
    }

    private function person(string $name): int
    {
        return DB::connection('accounts')->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => "$name Person", 'created_at' => now()]);
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
    }

    public function test_signed_out_it_sends_you_to_sign_in_and_with_identity_off_it_is_closed(): void
    {
        $this->get('/my/about')->assertRedirect();
        $this->assertFalse($this->post('/my/about', ['topics' => ['budget']])->isSuccessful());
        $this->assertSame(0, DB::connection('accounts')->table('person_about')->count());
        // CI's smoke runs with identity off: the baseline records this 403 (scripts/frontend-smoke-baseline.tsv).
        config(['identity.enabled' => false]);
        $this->get('/my/about')->assertForbidden();
    }

    public function test_the_page_shows_the_name_credit_home_and_what_you_know_with_consent_off(): void
    {
        $id = $this->person('Val');
        $html = $this->as($id)->get('/my/about')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')
            ->assertSee('<h1 class="db-my-welcome">About Me</h1>', false)
            ->assertSee('name="display_name" maxlength="80" required autocomplete="name"', false)->assertSee('value="Val Person"', false)
            ->assertSee('Public credit')
            ->assertSee('action="' . route('my.about.save') . '"', false)
            ->assertSee('Show my display name on what I contribute')
            ->assertSee('No address saved.')
            ->assertSee('href="' . route('my.places') . '"', false)
            ->assertSee('Send me questions I could help answer')->assertSee('href="' . route('my.tasks') . '"', false)
            ->assertDontSee('googletagmanager.com', false)
            ->getContent();
        // Board 3: Home and Work rows, each edited on its own tab; never "coming soon". One Save.
        $this->assertStringContainsString('Where you live and work', $html);
        $this->assertStringContainsString('href="' . route('my.work') . '"', $html);
        $this->assertDoesNotMatchRegularExpression('#[Cc]oming soon#', $html);
        $this->assertSame(1, substr_count($html, '>Save</button>'), 'one Save for the page');
        // Account has no download or delete, so About Me no longer says it does (M14).
        $this->assertStringNotContainsString('deleting your account', $html);
        // Every topic and language is offered, none ticked, and the consent switch is OFF.
        foreach (AboutMe::TOPICS + AboutMe::LANGUAGES as $label)
            $this->assertStringContainsString('>' . e($label) . '</label>', $html, $label);
        $this->assertSame(0, preg_match('#name="(topics|languages)\[\]" value="[^"]*" id="[^"]*" checked#', $html));
        $this->assertMatchesRegularExpression('#id="refer-consent"\s*>#', $html, 'the consent switch is off by default');
        // The row marks About Me, last.
        $this->assertMatchesRegularExpression('#href="' . preg_quote(route('my.about'), '#') . '" aria-current="page">About Me</a>#', $html);
    }

    public function test_the_work_line_names_the_job_the_wanted_title_and_the_company(): void
    {
        $log = $this->api([
            '/get/titles/22122/profile' => ['summary' => ['title' => 'HIGHWAYS AND SEWERS INSPECTOR']],
            '/get/titles/91628/profile' => ['summary' => ['title' => 'BRIDGE OPERATOR']],
            '/get/titles/agencies' => ['rows' => [['org_id' => 170010841, 'agency' => 'Department of Transportation']]],
            '/oce/vendor/1621568' => ['vendor' => ['name' => 'ACCENTURE LLP']]]);
        // re-review 2026-12-04, N13 (Board 3: "Staff at the Department of Transportation · Want to join as a Police Officer").
        $this->as($this->worker())->get('/my/about')->assertOk()
            ->assertSee('Highways and Sewers Inspector at the Department of Transportation · Wants to join as a Bridge Operator (+1 more) · Does business as Accenture LLP')
            ->assertDontSee('your job is saved')->assertDontSee('(2 titles)');
        // Only codes and the supplier id went to the api: never the rate, never the person.
        $sent = (string) file_get_contents($log);
        $this->assertStringNotContainsString('81234', $sent);
        $this->assertStringNotContainsString('Pat', $sent);
    }

    public function test_a_part_the_api_cannot_name_keeps_the_plain_wording(): void
    {
        // The api is unreachable (setUp points it at port 1): every part falls back, and the page still opens.
        $this->as($this->worker())->get('/my/about')->assertOk()
            ->assertSee('Works for the City; your job is saved · Wants to join (2 titles) · Does business with the City');
        // The title is read but not the agency: the job is named without one.
        $this->api(['/get/titles/22122/profile' => ['summary' => ['title' => 'HIGHWAYS AND SEWERS INSPECTOR']]]);
        Cache::flush();
        $this->as($this->worker2())->get('/my/about')->assertOk()
            ->assertSee('Works for the City as a Highways and Sewers Inspector')->assertDontSee(' at the ');
    }

    private function worker2(): int
    {
        $id = $this->person('Lee');
        \App\Identity\YourWork::save($id, ['title_code' => '22122', 'org_id' => 170010841, 'salary_rate' => null, 'rate_year' => null]);
        return $id;
    }

    public function test_the_credit_switch_lives_here_and_posts_back_here(): void
    {
        $id = $this->person('Val');
        $this->as($id)->get('/my/about')->assertOk()->assertDontSee('id="public-credit-switch" checked', false);
        $this->as($id)->post('/my/account/credit', ['public' => '1'])->assertRedirect('/my/about');
        $this->assertTrue((bool) DB::connection('accounts')->table('person')->where('id', $id)->value('public_attribution'));
        $this->as($id)->get('/my/about')->assertSee('id="public-credit-switch" checked', false);
        $this->as($id)->get('/my/account')->assertOk()
            ->assertDontSee('action="' . route('identity.credit') . '"', false)
            ->assertSee('href="' . route('my.about') . '#public-credit"', false);
    }

    public function test_the_one_form_saves_the_display_name_and_credit_and_refuses_an_empty_name(): void
    {
        $id = $this->person('Val');
        $db = DB::connection('accounts')->table('person');
        $this->as($id)->post('/my/about', ['display_name' => '  Val   Rivera ', 'public' => '1', 'about_present' => '1', 'topics' => ['budget']])
            ->assertRedirect('/my/about');
        $this->assertSame('Val Rivera', $db->where('id', $id)->value('display_name'));
        $this->assertTrue((bool) DB::connection('accounts')->table('person')->where('id', $id)->value('public_attribution'));
        $this->assertSame(['budget'], AboutMe::of($id)['topics']);
        $this->as($id)->get('/my/about')->assertSee('value="Val Rivera"', false);
        // Credit off is an untick on the same form; an empty name is refused and changes nothing.
        $this->as($id)->post('/my/about', ['display_name' => 'Val Rivera', 'about_present' => '1']);
        $this->assertFalse((bool) DB::connection('accounts')->table('person')->where('id', $id)->value('public_attribution'));
        $this->as($id)->post('/my/about', ['display_name' => '   ', 'public' => '1'])->assertSessionHas('about_error');
        $this->assertSame('Val Rivera', DB::connection('accounts')->table('person')->where('id', $id)->value('display_name'));
        $this->assertFalse((bool) DB::connection('accounts')->table('person')->where('id', $id)->value('public_attribution'));
        // A POST of What you know alone (the old page) leaves the name and credit as they were.
        $this->as($id)->post('/my/about', ['topics' => ['schools']]);
        $this->assertSame('Val Rivera', DB::connection('accounts')->table('person')->where('id', $id)->value('display_name'));
        $this->assertSame(['schools'], AboutMe::of($id)['topics']);
    }

    public function test_what_you_know_is_saved_cleaned_and_consent_stays_off_unless_ticked(): void
    {
        $id = $this->person('Val');
        $this->as($id)->post('/my/about', ['topics' => ['schools', 'budget', 'not-a-topic', ['x']], 'languages' => ['es', 'xx']])
            ->assertRedirect('/my/about');
        $row = DB::connection('accounts')->table('person_about')->where('person_id', $id)->first();
        $this->assertFalse((bool) $row->refer_consent, 'no box ticked: consent stays off');
        $about = AboutMe::of($id);
        $this->assertSame(['budget', 'schools'], $about['topics'], 'only known keys, in the list order');
        $this->assertSame(['es'], $about['languages']);
        $html = $this->as($id)->get('/my/about')->assertOk()
            ->assertSee('We will not use it to send you questions unless you turn that on.')->getContent();
        $this->assertMatchesRegularExpression('#id="topic-budget" checked#', $html);
        $this->assertMatchesRegularExpression('#id="language-es" checked#', $html);
        $this->assertDoesNotMatchRegularExpression('#id="topic-housing" checked#', $html);

        $this->as($id)->post('/my/about', ['topics' => ['budget'], 'refer_consent' => '1'])->assertRedirect('/my/about');
        $this->assertTrue(AboutMe::of($id)['refer_consent']);
        $this->assertSame([], AboutMe::of($id)['languages'], 'an unticked list is saved empty');
        $this->as($id)->get('/my/about')->assertSee('id="refer-consent" checked', false);
        // Turning it off again is saved too.
        $this->as($id)->post('/my/about', ['topics' => ['budget']]);
        $this->assertFalse(AboutMe::of($id)['refer_consent']);
        $this->assertSame(1, DB::connection('accounts')->table('person_about')->count(), 'one row per person');
    }

    public function test_home_is_a_one_line_summary_linking_to_where_i_live(): void
    {
        $id = $this->person('Val');
        DB::connection('accounts')->table('person_places')->insert(['person_id' => $id, 'name' => 'Home', 'is_home' => true, 'label' => '509 Pacific Street, Brooklyn',
            'bin' => '3425041', 'bbl' => '3001867502', 'cd' => '302', 'cc' => '33', 'sd' => '15', 'updated_at' => now()]);
        $this->as($id)->get('/my/about')->assertOk()
            ->assertSeeInOrder(['Home', '509 Pacific Street, Brooklyn', 'Brooklyn Community District 2', 'Council District 33', 'School District 15',
                'Edit on Places'])
            ->assertDontSee('No address saved.');
    }

    public function test_deleting_the_person_deletes_what_they_told_us(): void
    {
        $id = $this->person('Val');
        AboutMe::save($id, ['topics' => ['budget'], 'languages' => ['en'], 'refer_consent' => true]);
        $db = DB::connection('accounts');
        if ($db->getDriverName() === 'sqlite')
            $db->statement('PRAGMA foreign_keys = ON');
        $db->table('person')->where('id', $id)->delete();
        $this->assertSame(0, $db->table('person_about')->count());
    }

    public function test_the_defaults_when_nothing_is_saved_and_the_api_never_reads_it(): void
    {
        $this->assertSame(['topics' => [], 'languages' => [], 'refer_consent' => false, 'updated_at' => null], AboutMe::of(999));
        // No GRANT on person_about to the api's role, in any migration (the api must not read it).
        foreach (glob(database_path('migrations/*.php')) as $f)
            $this->assertDoesNotMatchRegularExpression('/GRANT[^;]*person_about/i', file_get_contents($f), basename($f));
    }

    public function test_the_row_ends_with_about_me(): void
    {
        $row = Blade::render('<x-db.workspace-row section="dashboard" />');
        preg_match_all('#<a href="[^"]*"[^>]*>(.*?)</a>#s', $row, $m);
        $labels = array_map(fn ($x) => trim(strip_tags(preg_replace('#<span class="db-wsrow-count".*$#s', '', $x))), $m[1]);
        $this->assertSame('About Me', end($labels));
        $this->assertStringContainsString('<x-db.workspace section="about-me"', file_get_contents(resource_path('views/my/about.blade.php')));
    }
}
