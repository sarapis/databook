<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /my/work, the Work tab's staff part, Where I work (docs/WHERE-I-WORK-PLAN.md; WORKSPACE-PLAN §4):
 * a person says which job is theirs (the Civil List finder, or a title and an agency) and the page
 * shows its context. Private like /my/place. A pure client of the api's GET /get/work/{title}/{org}
 * and POST /work/find (api/tests/test_where_i_work.py pins the api side); the api is a stub that
 * records each call, so the tests can check what the app SENT: never the rate, never a name in a URL.
 */
class MyWorkTest extends TestCase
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
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php',
                  '2026_10_07_000000_create_volunteer_application.php', '2026_11_09_000000_create_person_place_and_volunteer_interest.php', '2026_12_03_000000_create_person_places.php',
                  '2026_12_02_000000_create_person_work.php', '2026_12_02_200000_create_person_work_situation.php',
                  '2026_12_02_300000_create_person_record.php'] as $m)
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

    private function api(array $routes, int $status = 200): void
    {
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_STATUS' => (string) $status]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        return array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function workCalls(): array
    {
        return array_values(array_filter($this->calls(), fn ($c) => str_starts_with($c['uri'], '/get/work') || str_starts_with($c['uri'], '/work/')));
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

    private function saved(int $id, array $over = []): void
    {
        DB::connection('accounts')->table('person_work')->insert($over + ['person_id' => $id, 'title_code' => '13632',
            'org_id' => 170010069, 'salary_rate' => 112345.00, 'rate_year' => '2025', 'updated_at' => now()]);
    }

    private const AGENCIES = ['rows' => [['org_id' => 170010069, 'agency' => 'Department of Social Services', 'people' => 11867, 'titles' => 400],
                                         ['org_id' => 170010056, 'agency' => 'Police Department', 'people' => 53384, 'titles' => 300]]];

    /** GET /get/work/13632/170010069 as the api serves it (routers/work.py), every part read. */
    private const WORK = [
        'available' => true, 'title_code' => '13632', 'org_id' => '170010069',
        'job' => ['available' => true,
            'title' => ['name' => 'COMPUTER SPECIALIST (SOFTWARE)', 'union' => 'District Council 37', 'levels' => 4, 'band' => [106071, 159151]],
            'city' => ['people' => 1185, 'agencies' => 44, 'positions' => 1051, 'provisionals' => 12, 'cl_year' => 2025,
                       'ps_publication' => '2026-05-12', 'prov_date' => '2026-08-31'],
            'here' => ['people' => 263, 'positions' => 244, 'positions_mean' => 120716.59, 'provisionals' => 1, 'open_postings' => 1],
            'pay_city' => ['available' => true, 'year' => '2025', 'yearly' => ['count' => 1183, 'median' => 123259],
                'bands' => [['from' => 92460, 'to' => 100288, 'people' => 9], ['from' => 100288, 'to' => 108116, 'people' => 11],
                            ['from' => 108116, 'to' => 115944, 'people' => 391], ['from' => 115944, 'to' => 186398, 'people' => 772]]]],
        'career' => ['available' => true, 'promotes_to' => [], 'promotes_from' => [],
            'spec' => ['lines_of_promotion' => 'From: Computer Associate To: Computer Systems Manager (M 10050)', 'effective_date' => '2015-05-20', 'source_file' => '13632.pdf'],
            'exams' => ['next_open' => null, 'next_close' => null, 'last_close' => '2025-01-28', 'windows_5y' => 1, 'promotion_windows_5y' => 1],
            'lists' => ['active' => 2, 'eligibles' => 958, 'newest_established' => '2025-05-28'],
            'time_to_list' => ['median_days' => 120, 'joined' => 3, 'closed_windows' => 3]],
        'agency' => ['org_id' => '170010069', 'name' => 'Department of Social Services', 'type' => 'Mayoral Agency', 'head' => null, 'head_read' => true,
            'budget' => ['available' => true, 'fiscal_year' => 2026, 'source' => 'NYC OMB, Expense Budget',
                'stages' => ['Preliminary' => ['total' => 11468645663, 'positions' => 12043, 'published' => '20250115'],
                             'Executive' => ['total' => 11739718873, 'positions' => 12306, 'published' => '20250501'],
                             'Adopted' => ['total' => 11974308439, 'positions' => 12329, 'published' => '20250630']]],
            'headcount' => ['omb_adopted_positions' => ['fiscal_year' => 2026, 'positions' => 12329],
                            'civil_list' => ['year' => 2025, 'people' => 11867],
                            'payroll' => ['fiscal_year' => 2026, 'people' => 12134, 'overtime' => 80211645.54, 'gross' => 772659520.53],
                            'workforce_read' => true]],
        'systems' => ['licences' => ['available' => true, 'contracts' => 76, 'publishers' => 56, 'vendors' => 47],
                      'web_estate' => ['available' => true, 'hosts' => 12, 'scanned' => '2026-11-01']],
    ];

    public function test_signed_out_it_asks_you_to_sign_in_and_with_identity_off_it_is_closed(): void
    {
        $this->get('/my/work')->assertRedirect(route('identity.signin', ['return' => '/my/work']));
        config(['identity.enabled' => false]);
        $this->get('/my/work')->assertForbidden();
    }

    public function test_with_nothing_saved_it_asks_which_situations_fit_and_reads_nothing(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES]);
        $pat = $this->person('Pat');
        $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('I work for the City')->assertSee('I want to work for the City')->assertSee('I do business with the City')
            ->assertSee('Nothing ticked yet')->assertDontSee('Find yourself on the Civil List')->assertDontSee('id="joining"', false);
        $this->assertSame([], $this->workCalls());
    }

    public function test_with_no_job_saved_staff_get_the_finder_and_the_fallback_and_read_no_job(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work/situation', ['staff' => '1'])->assertRedirect(route('my.work'));
        $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('Find yourself on the Civil List')->assertSee('Or choose your title')
            ->assertSee('Department of Social Services')->assertSee('The name you type is used for this search only')
            ->assertDontSee('id="job"', false);
        $this->assertSame([], $this->workCalls(), 'no job, no call');
    }

    public function test_the_finder_posts_the_name_in_a_body_and_shows_the_rows_to_pick(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES, '/work/find' => ['year' => '2025', 'more' => false, 'rows' => [
            ['name' => 'J R SMITH', 'title_code' => '13632', 'title' => 'COMPUTER SPECIALIST (SOFTWARE)', 'rate' => 112345.0, 'pay_class' => 'ANNUAL'],
            ['name' => 'K SMITH', 'title_code' => '10251', 'title' => 'CLERICAL ASSOCIATE', 'rate' => 41000.0, 'pay_class' => 'ANNUAL']]]]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work/find', ['last_name' => 'Smith', 'org_id' => '170010069'])->assertOk()
            ->assertSee('J R SMITH')->assertSee('$112,345')->assertSee('Which row is yours?')
            ->assertSee("Don't keep my pay", false)->assertSee('data-title="13632"', false);
        $find = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/work/find'));
        $this->assertCount(1, $find);
        $this->assertSame('POST', $find[0]['method']);
        $this->assertSame(['last_name' => 'Smith', 'org_id' => '170010069'], $find[0]['body']);
        $this->assertSame("token-$pat", $find[0]['user'], 'the finder is the signed-in person\'s');
        foreach ($this->calls() as $c)
            $this->assertStringNotContainsStringIgnoringCase('smith', $c['uri'], 'never a name in a URL');
        $this->assertSame(0, DB::connection('accounts')->table('person_work')->count(), 'searching keeps nothing');
    }

    public function test_the_finder_is_rate_limited_per_person(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES, '/work/find' => ['year' => '2025', 'more' => false, 'rows' => []]]);
        $pat = $this->person('Pat');
        for ($i = 0; $i < \App\Http\Controllers\MyWork::FINDS_PER_MINUTE; $i++)
            $this->as($pat)->post('/my/work/find', ['last_name' => 'Smith', 'org_id' => '170010069'])->assertOk();
        $this->as($pat)->post('/my/work/find', ['last_name' => 'Smith', 'org_id' => '170010069'])->assertOk()->assertSee('Too many searches');
        $this->assertCount(\App\Http\Controllers\MyWork::FINDS_PER_MINUTE, array_filter($this->calls(), fn ($c) => $c['uri'] === '/work/find'));
    }

    public function test_picking_a_row_keeps_the_title_agency_and_rate_unless_declined(): void
    {
        $this->api(['/get/titles/13632/profile' => ['available' => true, 'summary' => ['title' => 'X']]]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work', ['title_code' => '13632', 'org_id' => '170010069', 'salary_rate' => '112345', 'rate_year' => '2025', 'row' => '0'])
            ->assertRedirect(route('my.work'));
        $row = (array) DB::connection('accounts')->table('person_work')->where('person_id', $pat)->first();
        $this->assertSame(['13632', 170010069, 112345.0, '2025'], [$row['title_code'], (int) $row['org_id'], (float) $row['salary_rate'], $row['rate_year']]);
        $this->assertArrayNotHasKey('name', $row);
        // Declined: the rate is not kept.
        $this->as($pat)->post('/my/work', ['title_code' => '13632', 'org_id' => '170010069', 'salary_rate' => '112345', 'rate_year' => '2025', 'drop_rate' => '1']);
        $row = (array) DB::connection('accounts')->table('person_work')->where('person_id', $pat)->first();
        $this->assertNull($row['salary_rate']);
        $this->assertNull($row['rate_year']);
        // A title the City does not publish is refused.
        $this->api(['/get/titles/99999/profile' => ['available' => false, 'title_code' => '99999', 'summary' => null]]);
        $this->as($pat)->post('/my/work', ['title_code' => '99999', 'org_id' => '170010069'])->assertSessionHas('work_error');
    }

    public function test_the_five_sections_from_the_api_with_your_rate_marked_here_never_sent(): void
    {
        $this->api(['/get/work/13632/170010069' => self::WORK, '/get/titles/agencies' => self::AGENCIES]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $res = $this->as($pat)->get('/my/work')->assertOk();
        $this->assertStringContainsString('no-store', $res->headers->get('Cache-Control'));
        $calls = $this->workCalls();
        $this->assertSame(['/get/work/13632/170010069'], array_column($calls, 'uri'), 'one call, by public keys');
        foreach ($this->calls() as $c)
            $this->assertStringNotContainsString('112345', $c['uri'] . $c['raw'], 'the rate never leaves the app');
        $html = $res->getContent();
        $at = fn ($s) => strpos($html, $s);
        // Board 6 (design review 2026-12-03, m16): the follow band leads, then the sections; the rail names them.
        $order = ['Hear when things change for your work', '>My job</h2>', '>My career</h2>', '>My agency</h2>', '>The systems I use</h2>'];
        $this->assertStringContainsString('<aside class="db-work-rail">', $html);
        $this->assertStringNotContainsString('>Following</h2>', $html, 'no Following section at the bottom any more');
        foreach ($order as $i => $h) {
            $this->assertNotFalse($at($h), $h);
            if ($i)
                $this->assertTrue($at($order[$i - 1]) < $at($h), "the owner's order: $h");
        }
        $res->assertSee('Computer Specialist (Software)')->assertSee('at Department of Social Services')
            // You: the rate is in the third band ($108,116–115,944).
            ->assertSee('db-work-band is-you', false)->assertSee('Your rate ($112,345) is marked')
            // The spec's own words, marked machine-read, since no ladder edge is confirmed.
            ->assertSee('From: Computer Associate To: Computer Systems Manager')->assertSee('Machine-read from the specification')
            ->assertSee('typically 120 days')
            // Three headcounts with three meanings, never one.
            ->assertSee('12,329')->assertSee('11,867')->assertSee('12,134')->assertSee('Three sources count different things')
            ->assertSee('No head on record')
            ->assertSee('What your agency pays for, not what you use.')->assertSee('76 licence contracts from 56 publishers')
            ->assertSee('href="' . url('/o/170010069-department-of-social-services/digital') . '"', false)
            // Following: one click each, back to this page.
            ->assertSee('name="back" value="work"', false)->assertSee('name="kind" value="org"', false);
        $this->assertSame(1, substr_count($html, 'class="db-work-band is-you"'));
        // Your own agency is one click from where you read about it (owner, 2026-12-03), before the systems section.
        $this->assertTrue($at('>My agency</h2>') < $at('Follow your agency</button>') && $at('Follow your agency</button>') < $at('>The systems I use</h2>'));
        $this->assertSame(1, substr_count($html, 'name="kind" value="org"'), 'your agency is offered once, in My agency (owner, 2026-12-04)');
    }

    public function test_without_a_kept_rate_nothing_is_marked(): void
    {
        $this->api(['/get/work/13632/170010069' => self::WORK]);
        $pat = $this->person('Pat');
        $this->saved($pat, ['salary_rate' => null, 'rate_year' => null]);
        $this->as($pat)->get('/my/work')->assertOk()->assertDontSee('is-you', false)->assertSee('You chose not to keep your pay');
    }

    public function test_each_part_says_when_it_could_not_be_read_never_zero(): void
    {
        $w = self::WORK;
        $w['job']['pay_city'] = ['available' => false, 'reason' => 'not read'];
        $w['job']['here'] = null;
        $w['career']['spec'] = null;
        $w['career']['lists'] = ['available' => false, 'reason' => 'not read'];
        $w['agency']['budget'] = ['available' => false, 'reason' => 'not read'];
        $w['agency']['headcount'] = ['omb_adopted_positions' => null, 'civil_list' => null, 'payroll' => null, 'workforce_read' => false];
        $w['systems'] = ['licences' => ['available' => false], 'web_estate' => ['available' => false]];
        $this->api(['/get/work/13632/170010069' => $w]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('Pay could not be read just now.')
            ->assertSee("Your agency does not appear in this title's newest Civil List or Position Schedule.", false)
            ->assertSee('No specification for this title is on file')
            ->assertSee('The eligible lists could not be read just now.')
            ->assertSee('The budget could not be read just now.')
            ->assertSee('The Civil List and payroll counts could not be read just now.')
            ->assertSee('Software licences could not be read just now.')->assertSee('The web estate could not be read just now.')
            ->assertDontSee('$0');
    }

    public function test_the_api_down_still_names_the_job_and_links_its_pages(): void
    {
        $this->api([], 503);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my/work')->assertOk()->assertSee('The details for your job could not be loaded just now.')
            ->assertSee('href="' . url('/t/13632') . '"', false)->assertDontSee('id="career"', false);
    }

    public function test_it_shows_only_your_own_job_and_removing_it_deletes_it(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES]);
        $pat = $this->person('Pat');
        $sam = $this->person('Sam');
        $this->saved($sam);
        $this->as($pat)->get('/my/work')->assertOk()->assertSee('Nothing ticked yet');
        $this->assertSame([], $this->workCalls());
        $this->as($sam)->post('/my/work/forget')->assertRedirect(route('my.work'));
        $this->assertSame(0, DB::connection('accounts')->table('person_work')->count());
    }

    public function test_the_finder_sends_a_first_initial_only_when_given(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES, '/work/find' => ['year' => '2025', 'more' => false, 'rows' => []]]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work/find', ['last_name' => 'Smith', 'org_id' => '170010069', 'first_initial' => 'jx'])->assertOk();
        $this->as($pat)->post('/my/work/find', ['last_name' => 'Smith', 'org_id' => '170010069'])->assertOk();
        $bodies = array_column(array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/work/find')), 'body');
        $this->assertSame([['last_name' => 'Smith', 'org_id' => '170010069', 'first_initial' => 'j'],
                           ['last_name' => 'Smith', 'org_id' => '170010069']], $bodies);
    }

    public function test_joining_the_city_lists_the_wanted_titles_with_their_own_figures(): void
    {
        $this->api(['/get/titles/70210/profile' => ['available' => true, 'summary' => ['title' => 'POLICE OFFICER', 'next_exam_open' => '2026-11-02',
                        'next_exam_close' => '2026-11-16', 'open_postings' => 3, 'lists' => 30, 'salaried_min_pay' => 55942, 'salaried_max_pay' => 115016]],
                    '/get/titles/10251/profile' => ['available' => true, 'summary' => ['title' => 'CLERICAL ASSOCIATE', 'last_exam_close' => '2023-06-27',
                        'open_postings' => 0, 'lists' => 3]],
                    '/get/titles/99999/profile' => ['available' => false, 'summary' => null]]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work/titles', ['title_code' => '70210'])->assertRedirect(route('my.work') . '#joining');
        $this->as($pat)->post('/my/work/titles', ['title_code' => '10251']);
        $this->as($pat)->post('/my/work/titles', ['title_code' => '99999'])->assertSessionHas('work_error');
        $sit = \App\Identity\YourWork::situationOf($pat);
        $this->assertTrue($sit['prospective'], 'adding a title ticks "I want to work for the City"');
        $this->assertSame(['70210', '10251'], $sit['wanted_titles']);
        $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('Joining the City')->assertSee('Police Officer')->assertSee('Exam window on DCAS\'s schedule: November 2, 2026 to November 16, 2026', false)
            ->assertSee('3 jobs posted now')->assertSee('$56K–$115K', false)
            ->assertSee('Clerical Associate')->assertSee('the last window closed June 27, 2023')->assertSee('0 jobs posted now')
            ->assertSee('name="target" value="70210"', false);
        $this->as($pat)->post('/my/work/titles/remove', ['title_code' => '70210']);
        $this->assertSame(['10251'], \App\Identity\YourWork::situationOf($pat)['wanted_titles']);
    }

    public function test_doing_business_picks_a_company_by_its_supplier_id_never_by_name(): void
    {
        $this->api(['/oce/vendors' => ['data' => [['PASSPort Supplier-ID' => '1621568', 'Vendor Name' => 'ACCENTURE LLP', 'PASSPort Vendor Status' => 'Filed',
                        'Business Category' => 'Commercial Services', 'total_ceiling' => 169877000]]],
                    '/oce/vendor/1621568' => ['vendor' => ['name' => 'ACCENTURE LLP', 'status' => 'Filed', 'business_category' => 'Commercial Services', 'certification_type' => '']]]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work/vendor/find', ['q' => 'accenture'])->assertOk()
            ->assertSee('Accenture LLP')->assertDontSee('ACCENTURE LLP')->assertSee('PASSPort 1621568')->assertSee('This is my company')
            ->assertDontSee('169,877,000')->assertDontSee('ceiling');
        $this->as($pat)->post('/my/work/vendor', ['vendor_id' => '1621568'])->assertRedirect(route('my.work') . '#business');
        $sit = \App\Identity\YourWork::situationOf($pat);
        $this->assertTrue($sit['vendor']);
        $this->assertSame('1621568', $sit['vendor_id']);
        $this->as($pat)->get('/my/work')->assertOk()->assertSee('Doing business with the City')
            ->assertSee('href="' . route('procurement.vendor', ['id' => '1621568']) . '"', false)
            ->assertSee('name="kind" value="vendor"', false)->assertSee('Not my company? Unlink it');
        $this->as($pat)->post('/my/work/vendor/forget');
        $this->assertNull(\App\Identity\YourWork::situationOf($pat)['vendor_id']);
    }

    public function test_the_situation_is_any_combination_and_private_to_the_person(): void
    {
        $this->api([]);
        $pat = $this->person('Pat');
        $sam = $this->person('Sam');
        $this->as($pat)->post('/my/work/situation', ['prospective' => '1', 'vendor' => '1']);
        $this->assertSame([false, true, true], array_values(array_intersect_key(\App\Identity\YourWork::situationOf($pat), array_flip(['staff', 'prospective', 'vendor']))));
        $this->as($sam)->get('/my/work')->assertOk()->assertSee('Nothing ticked yet');
    }

    public function test_the_row_has_a_work_tab_and_the_privacy_note_says_what_is_kept(): void
    {
        $this->assertMatchesRegularExpression('#href="' . preg_quote(route('my.work'), '#') . '" aria-current="page">Work</a>#',
            \Illuminate\Support\Facades\Blade::render('<x-db.workspace-row section="work" />'));
        $md = file_get_contents(resource_path('legal/privacy.md'));
        $this->assertStringContainsString('**Your work.**', $md);
        $this->assertStringContainsString('not kept or logged', $md);
    }

    // ── Your records in City open data ─────────────────────────────────────────────────────

    private const PAY_KEY = '{"fiscal_year":"2025","payroll_number":"069","first":"PAT","last":"SMITH","start_date":"01/02/2019","title":"COMPUTER SPECIALIST (SOFTWARE)"}';
    private const CL_KEY = '{"year":"2025","agency_code":"069","name":"P SMITH","title_code":"13632","rate":"112345"}';

    private function staff(int $id): void
    {
        DB::connection('accounts')->table('person_work_situation')->insert(['person_id' => $id, 'staff' => true, 'prospective' => false,
            'vendor' => false, 'wanted_titles' => '[]', 'updated_at' => now()]);
    }

    private function recordsFound(): array
    {
        $pay = ['source' => 'payroll', 'key' => self::PAY_KEY, 'fiscal_year' => '2025', 'agency' => 'Department of Social Services', 'first' => 'PAT', 'mi' => null,
                'last' => 'SMITH', 'title' => 'COMPUTER SPECIALIST (SOFTWARE)', 'start_date' => '01/02/2019', 'base_salary' => 112345.0, 'overtime' => 2500.0];
        $notice = ['source' => 'personnel_notice', 'key' => '{"request_id":"176586","name":"SMITH,PAT"}', 'published' => '2024-03-01',
                   'agency' => 'Department of Social Services', 'name' => 'SMITH,PAT', 'reason' => 'PROMOTED', 'title_code' => '13632',
                   'effective' => '02/18/2024', 'salary' => 112345.0, 'provisional' => 'No'];
        return ['civil_list' => ['available' => false], 'eligible_list' => ['available' => true, 'rows' => [], 'more' => false],
                'payroll' => ['available' => true, 'rows' => [$pay], 'more' => false],
                'personnel_notice' => ['available' => true, 'rows' => [$notice], 'more' => false]];
    }

    public function test_finding_your_records_posts_the_names_in_a_body_and_says_they_are_already_public(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES, '/work/records/find' => $this->recordsFound()]);
        $pat = $this->person('Pat');
        $this->staff($pat);
        $this->as($pat)->post('/my/work/records/find', ['first_name' => 'Pat', 'last_name' => 'Smith'])->assertOk()
            ->assertSee('Everything here is already public')->assertSee('Your records in City open data')
            ->assertSee('PAT SMITH')->assertSee('$2,500.00')->assertSee('These are mine')
            ->assertSee('City Record personnel notices')->assertSee('SMITH,PAT')->assertSee('PROMOTED')
            ->assertSee('personnel_notice|{&quot;request_id&quot;:&quot;176586&quot;', false)
            ->assertSee('This source could not be searched just now.')->assertSee('No rows with that name.')
            ->assertSee('value="payroll|' . e(self::PAY_KEY) . '"', false);
        $find = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/work/records/find'));
        $this->assertCount(1, $find);
        $this->assertSame('POST', $find[0]['method']);
        $this->assertSame(['first_name' => 'Pat', 'last_name' => 'Smith'], $find[0]['body']);
        $this->assertSame("token-$pat", $find[0]['user']);
        foreach ($this->calls() as $c)
            $this->assertStringNotContainsStringIgnoringCase('smith', $c['uri'], 'never a name in a URL');
        $this->assertSame(0, DB::connection('accounts')->table('person_record')->count(), 'searching keeps nothing');
        // Both names are needed; nothing is sent without them.
        $this->as($pat)->post('/my/work/records/find', ['last_name' => 'Smith'])->assertOk()->assertSee('Type your first and last name');
        $this->assertCount(1, array_filter($this->calls(), fn ($c) => $c['uri'] === '/work/records/find'));
    }

    public function test_picked_rows_are_kept_once_read_back_by_key_in_a_body_and_each_unlinks(): void
    {
        $pay = $this->recordsFound()['payroll']['rows'][0];
        $this->api(['/get/titles/agencies' => self::AGENCIES, '/work/records/read' => ['rows' => [$pay], 'unread' => ['civil_list'], 'sources' => []]]);
        $pat = $this->person('Pat');
        $this->staff($pat);
        $this->as($pat)->post('/my/work/records', ['rows' => ['payroll|' . self::PAY_KEY, 'civil_list|' . self::CL_KEY, 'payroll|' . self::PAY_KEY,
                                                             'nope|{"a":"b"}', 'payroll|not json', 'no bar']])
            ->assertRedirect(route('my.work') . '#records')->assertSessionHas('work_ok', 'Linked 2 records. Only you see them.');
        $this->assertSame(2, DB::connection('accounts')->table('person_record')->where('person_id', $pat)->count(), 'duplicates and junk are dropped');
        $this->as($pat)->get('/my/work')->assertOk()->assertSee('Not you? Unlink')->assertSee('$112,345.00')
            ->assertSee('1 linked record no longer appears');
        $read = array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/work/records/read'));
        $this->assertCount(1, $read);
        $this->assertSame('POST', $read[0]['method']);
        $this->assertSame([['source' => 'payroll', 'key' => self::PAY_KEY], ['source' => 'civil_list', 'key' => self::CL_KEY]], $read[0]['body']['keys']);
        // Another person cannot unlink Pat's row; Pat can.
        $id = (int) DB::connection('accounts')->table('person_record')->where('person_id', $pat)->where('source', 'payroll')->value('id');
        $sam = $this->person('Sam');
        $this->as($sam)->post('/my/work/records/forget', ['id' => $id]);
        $this->assertSame(2, DB::connection('accounts')->table('person_record')->where('person_id', $pat)->count());
        $this->as($pat)->post('/my/work/records/forget', ['id' => $id])->assertRedirect(route('my.work') . '#records');
        $this->assertSame(1, DB::connection('accounts')->table('person_record')->where('person_id', $pat)->count());
    }

    public function test_records_are_read_only_for_staff_and_the_cap_holds(): void
    {
        $this->api(['/get/titles/agencies' => self::AGENCIES, '/work/records/read' => ['rows' => [], 'unread' => [], 'sources' => []]]);
        $pat = $this->person('Pat');
        \App\Identity\YourRecords::add($pat, [['source' => 'payroll', 'key' => self::PAY_KEY]]);
        $this->as($pat)->get('/my/work')->assertOk()->assertDontSee('Your records in City open data');
        $this->assertSame([], array_values(array_filter($this->calls(), fn ($c) => $c['uri'] === '/work/records/read')), 'not staff: nothing read');
        $picked = array_map(fn ($i) => ['source' => 'payroll', 'key' => '{"n":"' . $i . '"}'], range(1, \App\Identity\YourRecords::MAX + 5));
        \App\Identity\YourRecords::add($pat, $picked);
        $this->assertSame(\App\Identity\YourRecords::MAX, DB::connection('accounts')->table('person_record')->where('person_id', $pat)->count());
    }

    public function test_the_privacy_note_covers_your_records(): void
    {
        $md = file_get_contents(resource_path('legal/privacy.md'));
        $this->assertStringContainsString('**Your records.**', $md);
    }

    // ── Pay at your agency and payroll by title (#1525, #1531) ────────────────────────────────

    private const SPREAD_HERE = ['title_code' => '13632', 'org_id' => 170010069, 'year' => '2025', 'available' => true, 'people' => 263,
        'yearly' => ['count' => 263, 'min' => 95000, 'max' => 150000, 'median' => 121000, 'at_max' => null], 'other' => ['count' => 0],
        'bands' => [['from' => 95000, 'to' => 110000, 'people' => 40], ['from' => 110000, 'to' => 125000, 'people' => 150], ['from' => 125000, 'to' => 150000, 'people' => 73]],
        'merged' => true];
    private const PAYROLL_HERE = ['title_code' => '13632', 'org_id' => '170010069', 'in_review' => 0, 'available' => true,
        'as_of' => ['fiscal_year' => '2026', 'civil_list_year' => '2025', 'built_at' => '2026-12-02'], 'people' => 258,
        'median_annual_base' => 123208.0, 'annual_records' => 250, 'regular' => 30100000.0, 'overtime' => 920000.0, 'other' => 1180000.0,
        'total_pay' => 32200000.0, 'strings' => 1, 'coverage' => ['civil_list_people' => 263, 'covered_people' => 231, 'share' => 0.878]];

    public function test_pay_at_your_agency_and_payroll_come_in_one_burst_by_public_keys_with_you_marked_here(): void
    {
        $this->api(['/get/work/13632/170010069' => self::WORK, '/get/titles/agencies' => self::AGENCIES,
                    '/get/titles/13632/pay-spread' => self::SPREAD_HERE, '/get/titles/13632/payroll' => self::PAYROLL_HERE]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $html = $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('What people in this title are paid at your agency')
            ->assertSee('Bands holding fewer than 5 people are joined')
            ->assertSee('What was paid in this title, from payroll')->assertSee('Payroll lists title names, not codes')
            ->assertSee('$920K')->assertSee('$32.2M')->assertSee('fiscal year 2026')
            ->getContent();
        $uris = array_column($this->calls(), 'uri');
        foreach (['/get/titles/13632/pay-spread?org=170010069', '/get/titles/13632/payroll?org=170010069', '/get/titles/13632/payroll'] as $u)
            $this->assertContains($u, $uris);
        foreach ($this->calls() as $c)
            $this->assertStringNotContainsString('112345', $c['uri'] . $c['raw'], 'the rate never leaves the app');
        // The rate ($112,345) is in the City-wide third band and the agency's second: marked in both.
        $this->assertSame(2, substr_count($html, 'class="db-work-band is-you"'));
        // The City-wide payroll call got an agency's answer (the stub matches by path): refused, not shown as City-wide.
        $this->assertStringNotContainsString('<th scope="row">City-wide</th>', $html);
        $this->assertStringContainsString('<th scope="row">At your agency</th>', $html);
        $this->assertStringNotContainsString('123,208', $html, 'no payroll median: pay can have two peaks');
    }

    public function test_an_answer_for_another_scope_is_never_shown_as_your_agencys(): void
    {
        $city = ['available' => true, 'title_code' => '13632', 'year' => '2025', 'bands' => []];
        $x = \App\Http\Controllers\MyWork::extras(['spread_here' => $city, 'payroll_city' => false,
            'payroll_here' => ['detail' => 'Unknown table']], '13632', '170010069');
        $this->assertSame(['spread_here' => null, 'payroll_city' => null, 'payroll_here' => null], $x,
            'an api that ignores org= answers City-wide; an error or a 404 body is no answer');
        $x = \App\Http\Controllers\MyWork::extras(['spread_here' => self::SPREAD_HERE + [], 'payroll_city' => ['available' => false, 'title_code' => '13632', 'reason' => 'no confirmed payroll title', 'in_review' => 2],
            'payroll_here' => ['available' => false, 'title_code' => '99999', 'org_id' => '170010069']], '13632', '170010069');
        $this->assertNotNull($x['spread_here']);
        $this->assertSame(2, $x['payroll_city']['in_review']);
        $this->assertNull($x['payroll_here'], 'another title is no answer');
    }

    public function test_each_new_part_says_why_it_shows_no_figures(): void
    {
        $this->api(['/get/work/13632/170010069' => self::WORK, '/get/titles/agencies' => self::AGENCIES,
                    '/get/titles/13632/pay-spread' => ['title_code' => '13632', 'org_id' => 170010069, 'year' => '2025', 'available' => false, 'reason' => 'fewer than 10 people'],
                    '/get/titles/13632/payroll' => ['__status' => 404, '__body' => ['detail' => 'Unknown table']]]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('Too few people hold this title at your agency to show their pay')
            ->assertSee('Payroll for this title could not be read just now.');
    }

    // ── The ladder (#1528, #1540) ─────────────────────────────────────────────────────────────

    public function test_the_ladder_shows_where_your_title_leads_and_where_each_step_came_from(): void
    {
        $work = self::WORK;
        $work['title_code'] = '70210';
        $work['job']['title']['name'] = 'POLICE OFFICER';
        $work['career']['promotes_to'] = [['title_code' => '70235', 'title' => 'SERGEANT (POLICE)', 'people' => 4064, 'next_exam_close' => '2026-10-27',
            'source' => 'notice', 'source_url' => 'https://a856-exams.nyc.gov/OASysWeb/noe/20222538000.pdf']];
        $work['career']['promotes_from'] = [['title_code' => '71012', 'title' => 'SCHOOL SAFETY AGENT', 'people' => 4000, 'source' => 'spec', 'source_url' => null]];
        $this->api(['/get/work/70210/170010056' => $work, '/get/titles/agencies' => self::AGENCIES]);
        $pat = $this->person('Pat');
        $this->saved($pat, ['title_code' => '70210', 'org_id' => 170010056, 'salary_rate' => null, 'rate_year' => null]);
        $html = $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('Promotion steps for your title')
            ->assertSee('href="' . url('/t/70235') . '"', false)->assertSee('Sergeant (Police)')->assertSee('4,064 people')
            ->assertSee('promotion exam window closes October 27, 2026')
            ->assertSee('href="' . url('/t/71012') . '"', false)
            ->assertSee('class="db-work-ladder-step is-you">Police Officer', false)
            // Both sources are named in the mark, the notice linked.
            ->assertSee('Read by Databook from the titles\' specifications', false)
            ->assertSee('href="https://a856-exams.nyc.gov/OASysWeb/noe/20222538000.pdf"', false)
            ->getContent();
        $this->assertStringNotContainsString('db-work-spec', $html, 'a ladder on record replaces the spec\'s raw text');
    }

    public function test_a_ladder_of_spec_lines_alone_names_no_notice(): void
    {
        $work = self::WORK;
        $work['career']['promotes_to'] = [['title_code' => '10050', 'title' => 'COMPUTER SYSTEMS MANAGER', 'people' => 900, 'source' => 'spec', 'source_url' => null]];
        $this->api(['/get/work/13632/170010069' => $work, '/get/titles/agencies' => self::AGENCIES]);
        $pat = $this->person('Pat');
        $this->saved($pat);
        $this->as($pat)->get('/my/work')->assertOk()->assertSee('Computer Systems Manager')
            ->assertSee('No title is on record as leading here.')->assertDontSee('promotion exam notices');
    }

    // ── Design review 2026-12-03 (M15–M19) ───────────────────────────────────────────────────

    public function test_the_finders_rows_read_as_titles_with_their_pay_unit_and_the_name_stays_in_the_box(): void
    {
        $this->api(['/get/titles/agencies' => ['rows' => [['org_id' => 3, 'agency' => 'Community Board # 10'], ['org_id' => 2, 'agency' => 'Community Board # 2'],
                                                          ['org_id' => 1, 'agency' => 'Community Board # 1']]],
                    '/work/find' => ['year' => '2025', 'more' => false, 'rows' => [
            ['name' => 'J SMITH', 'title_code' => '31626', 'title' => 'HIGHWAYS AND SEWERS INSPECTOR', 'rate' => 74580.0, 'pay_class' => 'A'],
            ['name' => 'K SMITH', 'title_code' => '91915', 'title' => 'ASSOCIATE INSPECTOR (HIGHWAYS', 'rate' => 442.0, 'pay_class' => 'K']]]]);
        $pat = $this->person('Pat');
        $page = $this->as($pat)->post('/my/work/find', ['last_name' => 'Smith', 'org_id' => '1'])->assertOk()
            ->assertSee('Highways and Sewers Inspector')->assertSee('$74,580 a year')
            ->assertSee('Associate Inspector (Highways…)')->assertSee('$442 a day')
            ->assertDontSee('HIGHWAYS AND SEWERS INSPECTOR')->assertDontSee('· k')
            ->assertSee('name="last_name" maxlength="40" required autocomplete="off" value="Smith"', false)
            ->assertSee('db-work-pick-bar', false)
            ->assertSeeInOrder(['Community Board # 1<', 'Community Board # 2<', 'Community Board # 10<'], false);
        $this->assertSame(0, DB::connection('accounts')->table('person_work')->count(), 'still keeps nothing');
    }

    public function test_joining_sums_its_titles_and_offers_the_titles_you_already_follow(): void
    {
        $this->api(['/get/titles/70210/profile' => ['available' => true, 'summary' => ['title' => 'POLICE OFFICER', 'next_exam_open' => '2030-11-02',
                        'next_exam_close' => '2030-11-16', 'open_postings' => 3, 'lists' => 30]],
                    '/get/titles/10251/profile' => ['available' => true, 'summary' => ['title' => 'CLERICAL ASSOCIATE', 'open_postings' => null, 'lists' => 3]],
                    '/follows/mine' => ['follows' => [['id' => 1, 'kind' => 'title', 'target' => '91212', 'label' => 'BRIDGE OPERATOR']]]]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work/titles', ['title_code' => '70210']);
        $this->as($pat)->post('/my/work/titles', ['title_code' => '10251']);
        $this->as($pat)->get('/my/work')->assertOk()
            ->assertSeeInOrder(['Exams on the schedule', '1', 'Jobs posted now', '3', 'Active lists', '33', 'Your titles'])
            ->assertSee('0 jobs posted now')->assertDontSee('— jobs posted now')
            ->assertSee('You already follow')->assertSee('Bridge Operator')->assertSee('name="title_code" value="91212"', false);
    }

    public function test_doing_business_shows_the_companys_contracts_by_latest_end_date_and_never_a_sum(): void
    {
        $contracts = [['contract_id' => 'CT1-1', 'contract_title' => 'OLDEST', 'agency' => 'DOT', 'end_date' => '12/31/2019', 'value' => 5],
                      ['contract_id' => 'CT1-2', 'contract_title' => 'LATEST', 'agency' => 'DEPARTMENT OF INFORMATION TECHNOLOGY AND TELECOMMUNICATIONS', 'end_date' => '01/31/2027', 'value' => 9],
                      ['contract_id' => 'CT1-3', 'contract_title' => 'MIDDLE', 'agency' => 'HRA', 'end_date' => '06/30/2026', 'value' => 7],
                      ['contract_id' => 'CT1-4', 'contract_title' => 'SECOND', 'agency' => 'DOE', 'end_date' => '12/31/2026', 'value' => 8]];
        $this->api(['/oce/vendor/1621568' => ['vendor' => ['name' => 'ACCENTURE LLP', 'status' => 'Filed', 'business_category' => 'Commercial Services',
                        'certification_type' => ''], 'contracts' => $contracts, 'sbs' => ['certification' => 'MBE']]]);
        $pat = $this->person('Pat');
        $this->as($pat)->post('/my/work/vendor', ['vendor_id' => '1621568'])->assertSessionHas('work_ok');
        $page = $this->as($pat)->get('/my/work')->assertOk()
            ->assertSee('Accenture LLP')->assertSee('Certified by SBS: MBE')->assertSee('4 contracts on record')
            ->assertSeeInOrder(['LATEST', 'SECOND', 'MIDDLE'])->assertDontSee('OLDEST')
            ->assertSee('href="' . url('/procurement/contract/CT1-2') . '"', false)
            // The agency in words and the end as a date, never PASSPort's capitals or MM/DD/YYYY (re-review 2026-12-04, N4).
            ->assertSee('Department of Information Technology and Telecommunications · ends January 31, 2027')
            ->assertSee('HRA · ends June 30, 2026')
            ->assertDontSee('DEPARTMENT OF INFORMATION')->assertDontSee('01/31/2027');
        // A count and links only: no money summed here (one owner of the vendor's figures, its page).
        $page->assertDontSee('$29')->assertDontSee('Total');
    }

    public function test_the_agency_list_sorts_a_curly_apostrophe_with_the_straight_one_and_keeps_the_names(): void
    {
        $this->api(['/get/titles/agencies' => ['rows' => [
            ['org_id' => 1, 'agency' => "Mayor's Office of Management and Budget"],
            ['org_id' => 2, 'agency' => "Mayor\u{2019}s Office of Contract Services"],
            ['org_id' => 3, 'agency' => 'Mayoral Fellows'],
            ['org_id' => 4, 'agency' => 'Bronx Community Board # 10'],
            ['org_id' => 5, 'agency' => 'Bronx Community Board # 2']]]]);
        $names = array_column(\App\Http\Controllers\MyWork::agencies(), 'agency');
        // re-review 2026-12-04, N17: "Mayor’s Office of Contract Services" sits among the other "Mayor's Office of …";
        // the name itself is shown as published (its curly apostrophe kept).
        $this->assertSame(['Bronx Community Board # 2', 'Bronx Community Board # 10', "Mayor\u{2019}s Office of Contract Services",
            "Mayor's Office of Management and Budget", 'Mayoral Fellows'], $names);
    }

    public function test_with_nothing_ticked_work_names_the_work_follows_the_feed_counts(): void
    {
        $this->api(['/follows/mine' => ['follows' => [['id' => 1, 'kind' => 'title', 'target' => '70210', 'label' => 'POLICE OFFICER']]]]);
        $pat = $this->person('Pat');
        $this->as($pat)->get('/my/work')->assertOk()->assertSee('Already following for your work')->assertSee('Police Officer')
            ->assertDontSee('Nothing ticked yet')->assertSee('Your job, your pay, your career and your agency.');
        $this->as($pat)->post('/my/work/situation', [])->assertSessionHas('work_ok', 'Saved. Only you see it.');
    }

    public function test_display_case_lowers_the_joining_words_keeps_acronyms_and_shows_a_cut_title_as_cut(): void
    {
        $t = fn ($s) => \App\Custom\DisplayCase::title($s);
        $this->assertSame('Highways and Sewers Inspector', $t('Highways And Sewers Inspector'));
        $this->assertSame('City Planner II', $t('CITY PLANNER II'));
        $this->assertSame('Department of IT and Telecommunications', $t('DEPARTMENT OF IT AND TELECOMMUNICATIONS'));
        $this->assertSame('Associate Inspector (Highways…)', $t('ASSOCIATE INSPECTOR (HIGHWAYS'));
        $this->assertSame("O'Brien Plumbing LLC", $t("O'BRIEN PLUMBING LLC"));
        $this->assertSame('$38.50 an hour', \App\Custom\DisplayCase::rate(38.5, 'X'));
        $this->assertSame('$1,200 · pay class 7', \App\Custom\DisplayCase::rate(1200, '7'));
    }
}
