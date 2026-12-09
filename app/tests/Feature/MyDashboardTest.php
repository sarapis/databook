<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /my by project (owner, 2026-10-08): Welcome, Your projects, Do next, Recent
 * activity, from /review/dashboard and the Workspace menu's model. The api is a
 * stub that records each call.
 */
class MyDashboardTest extends TestCase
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
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php',
                  '2026_10_07_000000_create_volunteer_application.php', '2026_11_09_000000_create_person_place_and_volunteer_interest.php', '2026_12_03_000000_create_person_places.php'] as $m)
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
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_STATUS' => (string) $status];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function uris(): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        return array_map(fn ($l) => json_decode($l, true)['uri'],
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => "$name Person", 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => is_array($r) ? $r[0] : $r,
                                          'scope' => is_array($r) ? $r[1] : null, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    /** /review/queues, which the menu (WorkspaceNav) counts from. */
    private const QUEUES = ['queues' => [
        ['queue' => 'program-names', 'kind' => 'data', 'awaiting' => 4],
        ['queue' => 'license-replacements', 'kind' => 'data', 'awaiting' => 12],
        ['queue' => 'org-matching', 'kind' => 'data', 'awaiting' => 0],
        ['queue' => 'contract-annotations', 'kind' => 'moderation', 'awaiting' => 3],
    ]];

    private const ACTIVITY = [
        ['task' => 'queue:org-matching', 'text' => "Matched ROBINSON'S INDUSTRIAL GAS & EQUIPMENT CORP to its PASSPort record",
         'at' => '2026-10-07T15:00:00+00:00', 'status' => 'live'],
        ['task' => 'opportunities', 'text' => 'Corrected the current contract for solicitation <b>Cloud</b>',
         'at' => '2026-10-06T15:00:00+00:00', 'status' => 'waiting'],
        ['task' => 'queue:org-matching', 'text' => 'Recorded DK CONNECTIONS as no match',
         'at' => '2026-10-05T15:00:00+00:00', 'status' => 'not_accepted'],
        ['task' => 'opportunities', 'text' => 'Saved evidence for solicitation Cloud',
         'at' => '2026-10-04T15:00:00+00:00', 'status' => null],
    ];

    /** /review/dashboard as the api serves it (api/tests/test_my_dashboard.py pins the api side). */
    private function payload(array $over = []): array
    {
        $due = now('America/New_York')->addDays(4)->toDateString();   // the page counts in New York's days: UTC's date ran a day ahead 00:00-04:00 UTC, so CI failed then
        return $over + [
            'queues' => [
                ['queue' => 'program-names', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 4,
                 'next' => [['item_id' => 'p1', 'subject' => 'Fair Fares']]],
                ['queue' => 'license-replacements', 'kind' => 'data', 'mode' => 'decide', 'awaiting' => 12, 'next' => []],
                ['queue' => 'org-matching', 'kind' => 'data', 'mode' => 'decide', 'awaiting' => 0, 'next' => []],
                ['queue' => 'contract-annotations', 'kind' => 'moderation', 'mode' => 'decide', 'awaiting' => 3, 'next' => []],
            ],
            'projects' => [
                'digital-services' => ['standing' => 'reviewer', 'moderates' => true, 'moderation' => 3],
                'ops' => ['standing' => 'reviewer', 'moderates' => true, 'moderation' => 0],
            ],
            // The Opportunities task's count: the entries of the one list (docs/OPPORTUNITIES-PLAN.md step 6).
            'tasks' => ['opportunities' => ['count' => 1292, 'unit' => 'entries', 'renewal' => 1236, 'upcoming' => 56,
                                            'planning_window' => 140]],
            'do_next' => [
                ['kind' => 'opportunity', 'task' => 'opportunities', 'entry_kind' => 'upcoming', 'id' => 'E0001234',
                 'title' => '<i>Cloud</i> hosting', 'deadline' => $due, 'deadline_kind' => 'due', 'planning' => false, 'verb' => 'Research'],
                ['kind' => 'opportunity', 'task' => 'opportunities', 'entry_kind' => 'renewal', 'id' => 'CT1-858-20231234567',
                 'title' => 'Microsoft licences', 'deadline' => '2026-12-31', 'deadline_kind' => 'ends', 'planning' => true, 'verb' => 'Research'],
                ['kind' => 'queue', 'task' => 'queue:program-names', 'queue' => 'program-names', 'id' => 'p1',
                 'title' => 'Fair Fares', 'deadline' => null, 'deadline_kind' => null, 'verb' => 'Answer'],
            ],
            'activity' => self::ACTIVITY,
            // All time, by where each stands (modules/mydashboard.contribution_totals).
            'contribution_totals' => ['live' => 14, 'waiting' => 2, 'not_accepted' => 1, 'private' => 0, 'total' => 17],
            'open_checks' => 2,
        ];
    }

    public function test_unknown_or_no_contributions_print_no_count(): void
    {
        // Re-review 2026-12-04, N8: an unreadable count is null (never a 0 that reads as "you sent nothing"), and someone
        // who has sent nothing reads the card's line, not "0 published".
        foreach ([null, ['live' => 0, 'waiting' => 0, 'not_accepted' => 0, 'private' => 0, 'total' => 0]] as $totals) {
            $this->api(['/review/dashboard' => $this->payload(['contribution_totals' => $totals]), '/review/queues' => self::QUEUES,
                        '/admin/vendor-hq' => ['counts' => ['queue' => 0]]]);
            $html = $this->as('Ada', ['admin'])->get('/my')->assertOk()->getContent();
            $this->assertStringContainsString('What you send to Databook, and where each stands.', $html);
            $this->assertStringNotContainsString('0 published', $html);
        }
    }

    public function test_with_identity_off_there_is_no_dashboard(): void
    {
        // CI runs without identity: scripts/frontend-smoke-baseline.tsv records 404.
        config(['identity.enabled' => false]);
        $this->get('/my')->assertNotFound();
    }

    public function test_signed_out_goes_to_sign_in_and_back_here(): void
    {
        $this->get('/my')->assertRedirect('/sign-in?return=%2Fmy');
    }

    /** What a signed-in person follows (routers/follows.py), for the lead sections. */
    private const FOLLOWS = ['follows' => [['id' => 7, 'kind' => 'list_position', 'target' => '8518|70467|72', 'label' => 'Captain, exam 8518 list',
        'url' => 'https://databook.nyc/t/70467/candidates', 'delivery' => 'immediate', 'options' => [], 'params' => ['list_no' => 142.5, 'margin' => 25]]],
        'cadence' => 'weekly', 'cadences' => [], 'deliveries' => [], 'options' => [], 'margins' => [10, 25, 50, 100]];
    private const UPDATES = ['total' => 1, 'unseen' => 1, 'last_seen' => null, 'items' => [['id' => 3, 'follow_id' => 7, 'kind' => 'list_position',
        'label' => 'Captain, exam 8518 list', 'event' => 'certified', 'sentence' => 'Names were certified up to list number 130.1.',
        'personal' => 'It went to within 12.4 of your list number, 142.5.', 'record_url' => 'https://databook.nyc/t/70467/candidates',
        'source_url' => 'https://data.cityofnewyork.us/d/a9md-ynri', 'occurred_on' => '2026-11-02', 'created_at' => '2026-11-09T05:50:00+00:00', 'new' => true]]];

    public function test_someone_without_a_role_sees_what_they_follow_and_is_asked_about_volunteering(): void
    {
        // FOLLOWING-PLAN §6a (owner, 2026-11-08): no more "waiting" page; only a yes is offered the work.
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS]);
        $this->as('Pat', [])->get('/my')->assertOk()
            // The Feed (owner, 2026-12-01; WORKSPACE-PLAN §2): Show and From, the feed, then the volunteer question.
            ->assertSeeInOrder(['Your feed', 'Welcome back, Pat', 'Show', 'All updates', 'New since your last visit', 'Manage what you follow',
                'Names were certified up to list number 130.1.', 'It went to within 12.4 of your list number, 142.5.',
                'Your home'], false)
            // The volunteer question waits for About Me (owner, 2026-12-01; WORKSPACE-PLAN §6).
            ->assertDontSee('Volunteer with Databook')
            ->assertDontSee('An admin will approve your account', false)
            ->assertDontSee('<h2 class="db-my-section">Your projects</h2>', false)->assertDontSee('Do next');
        $this->assertContains('/follows/mine/updates?limit=200&offset=0&mark_seen=1', $this->uris(), 'opening /my marks updates seen');
        $this->assertNotContains('/review/dashboard', $this->uris(), 'no work-queue call for someone without a role');
    }

    public function test_a_yes_goes_to_the_application_and_a_no_is_remembered(): void
    {
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS]);
        $this->as('Pat', [])->post('/my/volunteer-interest', ['interested' => 'yes'])->assertRedirect(route('my.volunteer'));
        // The answer is still kept (About Me will ask it, Phase 2); /my no longer shows the question.
        $this->get('/my')->assertDontSee('Apply to volunteer')->assertDontSee('No thanks');
        $this->post('/my/volunteer-interest', ['interested' => 'no'])->assertRedirect(route('my.dashboard'));
        $this->assertSame(0, (int) DB::connection('accounts')->table('volunteer_interest')->value('interested'));
    }

    public function test_someone_already_working_on_a_project_is_not_asked_to_apply_again(): void
    {
        // Design review 2026-12-03, M20: the banner alone, never the empty application under it.
        $this->as('Pat', [['member', 'project:digital-services']])->get('/my/volunteer')->assertOk()
            ->assertSee('You can already review contracts')->assertDontSee('Apply to volunteer')
            ->assertDontSee('name="first_name"', false);
        $this->as('Newt', [])->get('/my/volunteer')->assertOk()->assertSee('Apply to volunteer');
    }

    public function test_your_place_keeps_only_checked_values_and_links_the_building_and_districts(): void
    {
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS]);
        // Saved on Places, the one editor of the address since the /my form was retired (owner, 2026-12-03).
        $this->as('Pat', [])->post('/my/places', ['label' => '1 CENTRE STREET, Manhattan', 'bin' => '1001389', 'bbl' => '1001210001',
            'cd' => '101', 'cc' => '01', 'sd' => '02', 'person_id' => 99])->assertSessionHas('my_ok');
        $row = (array) DB::connection('accounts')->table('person_places')->first();
        $this->assertSame(['1001389', '1001210001', '101', '1', '2'], [$row['bin'], $row['bbl'], $row['cd'], $row['cc'], $row['sd']]);
        $this->get('/my')->assertSee('1 CENTRE STREET, Manhattan')
            ->assertSee('href="' . url('/building/1001389') . '"', false)->assertSee('href="' . url('/owner/1001210001') . '"', false)
            ->assertSee(route('district', ['type' => 'cc', 'id' => '1', 'dslug' => 'city-council-district-1']), false);
        $this->post('/my/places', ['label' => 'Nowhere', 'bin' => "1'; drop", 'bbl' => 'x'])->assertSessionHas('place_address_error');   // shown under the field (design review m5)
        $this->assertSame(1, DB::connection('accounts')->table('person_places')->count(), 'a bad address saves nothing');
        $this->post('/my/place', ['forget' => '1'])->assertStatus(405);   // the retired /my form's route is gone
    }

    public function test_a_picked_address_takes_its_districts_from_the_building_profile_not_the_browser(): void
    {
        // The browser sends what the address search gave (label, BIN, lot); the districts come from
        // Databook's own building profile (PLUTO), and win over any district the browser sent.
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS,
            '/get/building/3425041' => ['available' => true, 'found' => true, 'bin' => '3425041', 'bbl' => '3001867502',
                'boundaries' => [['type' => 'cd', 'id' => '302'], ['type' => 'cc', 'id' => '33'], ['type' => 'sd', 'id' => '15'],
                                 ['type' => 'pp', 'id' => '78']]]]);
        $this->as('Pat', [])->post('/my/places', ['label' => '509 Pacific Street, Brooklyn', 'bin' => '3425041', 'cc' => '1'])
            ->assertSessionHas('my_ok');
        $row = (array) DB::connection('accounts')->table('person_places')->first();
        $this->assertSame(['3425041', '3001867502', '302', '33', '15'], [$row['bin'], $row['bbl'], $row['cd'], $row['cc'], $row['sd']]);
        $this->assertContains('/get/building/3425041', $this->uris());
    }

    public function test_the_feed_leads_and_the_rail_holds_home_tasks_contributions_and_about_me(): void
    {
        // Owner, 2026-12-01 (WORKSPACE-PLAN §2): the Feed is /my. Design review 2026-12-03 (M1, Board 1): Your home is a
        // card in the right rail, not a full-width band under the feed, and the rail is there for everyone: Tasks, Your
        // home, Your contributions and About Me; Your projects and Do next only for someone who has them.
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $feed = strpos($html, '<div class="db-feed">');
        $rail = strpos($html, '<aside class="db-my-side db-my-rail"');
        $this->assertNotFalse($feed);
        $this->assertNotFalse($rail, 'the rail is there for a reader without projects too (Board 1)');
        $this->assertGreaterThan($rail, strpos($html, '>Your home</h2>'), 'Your home is in the rail');
        $this->assertSame(1, substr_count($html, 'id="your-place"'), 'once');
        $this->assertStringNotContainsString('db-feed-place mt-4', $html, 'no full-width band under the feed');
        $this->assertStringNotContainsString('is-feed-only', $html);
        foreach ([route('my.tasks'), route('my.contributions'), route('my.about')] as $href)
            $this->assertNotFalse(strpos($html, 'href="' . $href . '"', $rail), $href . ' in the rail');
        $this->assertStringNotContainsString('rail-projects', $html, 'no projects card without projects');
        $this->assertStringNotContainsString('rail-next', $html);
    }

    public function test_an_admins_to_dos_head_the_right_column_and_nobody_elses_does(): void
    {
        // Owner, 2026-12-01 (option B): an admin's to-dos in the Feed's right column, admins only.
        $this->api(['/review/dashboard' => $this->payload(), '/review/queues' => self::QUEUES,
                    '/admin/vendor-hq' => ['counts' => ['queue' => 0]], '/review/admin-todos' => ['open_checks' => 3, 'export' => []]]);
        $admin = $this->as('Ada', ['admin'])->get('/my')->assertOk()->getContent();
        $side = strpos($admin, '<aside class="db-my-side db-my-rail"');
        $this->assertNotFalse($side);
        $this->assertGreaterThan($side, strpos($admin, '3 spot checks to confirm'));
        $this->assertLessThan(strpos($admin, 'Your projects'), strpos($admin, '3 spot checks to confirm'), 'to-dos first');
        $vol = $this->as('Vic', ['volunteer'])->get('/my')->assertOk()->getContent();
        $this->assertStringNotContainsString('spot checks to confirm', $vol);
    }

    public function test_the_feed_filters_by_show_from_and_kinds_and_lists_only_kinds_present(): void
    {
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('name="from[]" value="work"', $html, 'From: Work, the group the follows are in');
        $this->assertStringNotContainsString('name="from[]" value="places"', $html, 'only the groups the person has');
        // ONE From filter (2026-12-03): each group lists its kinds of follow, the buttons /my/updates had; Work lists its
        // follows one by one (design review M1, Board 1: "Work → each follow"), by the follow's own name
        $this->assertStringContainsString('name="from[]" value="f7"', $html);
        $this->assertMatchesRegularExpression('#for="feedFromf7">Captain, exam 8518 list <span#', $html);
        $this->assertStringNotContainsString('name="from[]" value="contract"', $html, 'a kind the person does not have is not offered');
        $this->assertStringContainsString('name="kinds[]" value="lists"', $html);
        $this->assertStringNotContainsString('name="kinds[]" value="contracts"', $html, 'only the kinds present');
        // A filter's reload never marks updates seen, so "New since your last visit" keeps them (review 12-02).
        $before = count($this->uris());
        $this->as('Pat', [])->get('/my?show=new')->assertOk()->assertSee('Names were certified up to list number 130.1.');
        $this->assertNotContains('/follows/mine/updates?limit=200&offset=0&mark_seen=1', array_slice($this->uris(), $before));
        $this->assertContains('/follows/mine/updates?limit=200&offset=0', array_slice($this->uris(), $before));
        $none = $this->as('Pat', [])->get('/my?kinds[]=postings')->assertOk()->getContent();
        $this->assertStringContainsString('Nothing matches these filters.', $none);
        // No filter and no updates yet (a new follower, before the morning run) is not "these filters" (fixed 2026-12-03)
        $this->api(['/follows/mine/updates' => ['total' => 0, 'unseen' => 0, 'last_seen' => null, 'items' => []], '/follows/mine' => self::FOLLOWS]);
        $empty = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $this->assertStringNotContainsString('Nothing matches these filters.', $empty);
        $this->assertStringContainsString('Nothing has changed in the last 30 days in what you follow.', $empty);
        $this->assertStringContainsString('href="' . route('my.following') . '"', $html);
    }

    public function test_the_place_box_offers_matches_as_you_type_and_no_longer_needs_geoclient(): void
    {
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        // The address form on /my was retired (owner, 2026-12-03): Places is its one editor, and /my links there.
        $this->assertStringNotContainsString('id="placeAddress"', $html);
        $this->assertStringNotContainsString('action="' . url('/my/place') . '"', $html);
        $this->assertStringContainsString('>Your home</h2>', $html);
        $this->assertStringContainsString('href="' . route('my.places', ['add' => 1]) . '"', $html);
        $this->assertStringNotContainsString('509 Pacific', $html);
    }

    public function test_following_nothing_offers_a_title_search_and_the_most_followed(): void
    {
        $this->api(['/follows/mine/updates' => ['total' => 0, 'unseen' => 0, 'items' => []], '/follows/mine' => ['follows' => []] + self::FOLLOWS,
            '/oce/follows/popular' => ['titles' => [['title_code' => '70210', 'title' => 'Police Officer', 'followers' => 4]]]]);
        $this->as('Pat', [])->get('/my')->assertOk()->assertSee('Find a civil service title', false)
            ->assertSee('Most followed')->assertSee(url('/t/70210'), false)->assertDontSee('4 followers');
    }

    public function test_from_filters_by_a_kind_of_follow_or_a_whole_group(): void
    {
        // /my/updates' kind buttons became From's kinds (owner, 2026-12-03): a kind, or its group, which stands for all of it.
        $f = self::FOLLOWS;
        $f['follows'][] = ['id' => 9, 'kind' => 'council_bill', 'target' => 'Int 0997-2026', 'label' => 'Int 0997-2026', 'url' => 'https://databook.nyc/council',
            'delivery' => 'digest', 'options' => [], 'params' => []];
        $this->api(['/follows/mine/updates' => self::PLACED, '/follows/mine' => $f]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('name="from[]" value="council_bill"', $html, 'any kind the person follows, even with no update yet');
        $this->assertStringContainsString('name="from[]" value="near"', $html);
        $one = $this->as('Pat', [])->get('/my?from[]=list_position')->assertOk()->getContent();
        $this->assertStringContainsString('Names were certified up to list number 130.1.', $one);
        $this->assertStringNotContainsString('DOB issued the first permit', $one);
        $this->assertMatchesRegularExpression('#value="f7" id="feedFromf7" data-feed-in="work"\s+checked#', $one, 'a kind ticks its follows');
        // Work by follow (design review M1): one follow alone
        $byFollow = $this->as('Pat', [])->get('/my?from[]=f4')->assertOk()->getContent();
        $this->assertStringContainsString('Names were certified up to list number 130.1.', $byFollow);
        $this->assertStringNotContainsString('DOB issued the first permit', $byFollow);
        $this->assertMatchesRegularExpression('#value="f4" id="feedFromf4" data-feed-in="work"\s+checked#', $byFollow);
        $this->as('Pat', [])->get('/my?from[]=f999')->assertOk()->assertSee('Names were certified', false); // not theirs: nothing
        $group = $this->as('Pat', [])->get('/my?from[]=places')->assertOk()->getContent();
        $this->assertStringContainsString('DOB issued the first permit', $group, 'a group is all its kinds');
        $this->assertStringNotContainsString('Names were certified', $group);
        $this->assertMatchesRegularExpression('#value="near" id="feedFromnear" data-feed-in="places"\s+checked#', $group, 'the group ticks its kinds');
        $this->as('Pat', [])->get('/my?from[]=nonsense')->assertOk()->assertSee('Names were certified', false);
    }

    /** Two saved places and the follows Places makes for them (MyPlaces::recommended), plus a precinct and a building at no place. */
    private const MY_PLACES = [
        ['id' => 3, 'name' => 'Home', 'label' => '120 Clinton Street', 'bin' => '3002345', 'bbl' => '3002450010', 'cc' => '33', 'cd' => '302', 'sd' => '15', 'is_home' => true],
        ['id' => 8, 'name' => 'Parents', 'label' => '2 Ocean Avenue', 'bin' => '3123456', 'bbl' => '3051230001', 'cc' => '33', 'cd' => '314', 'sd' => '22', 'is_home' => false],
        ['id' => 9, 'name' => 'Office', 'label' => '1 Centre Street', 'bin' => '1001234', 'bbl' => '1001210001', 'cc' => '1', 'cd' => '101', 'sd' => '2', 'is_home' => false],
    ];
    private const PLACE_FOLLOWS = [
        ['id' => 21, 'kind' => 'near', 'target' => '3', 'label' => 'Within ½ mile of Home', 'params' => ['radius' => '0.5']],
        ['id' => 22, 'kind' => 'place_building', 'target' => '3002450010', 'label' => '120 Clinton Street', 'params' => ['bin' => '3002345']],
        ['id' => 23, 'kind' => 'place_district', 'target' => 'cc:33', 'label' => 'Council District 33', 'params' => []],
        ['id' => 24, 'kind' => 'place_district', 'target' => 'cd:314', 'label' => 'Brooklyn Community District 14', 'params' => []],
        ['id' => 25, 'kind' => 'place_district', 'target' => 'pp:84', 'label' => 'Police Precinct 84', 'params' => []],
        ['id' => 26, 'kind' => 'place_building', 'target' => '1000010001', 'label' => '1 Broadway', 'params' => []],
        ['id' => 7, 'kind' => 'list_position', 'target' => '8518|70467|72', 'label' => 'Captain, exam 8518 list', 'params' => []],
    ];

    private static function placeItems(): array
    {
        return [
            self::u(101, 'near_new_buildings', 'A new building at 130 Clinton Street.', '2026-12-01', '2026-12-02T10:00:00+00:00', ['follow_id' => 21, 'kind' => 'near', 'label' => 'Within ½ mile of Home']),
            self::u(102, 'hpd_violation_c', 'A class C violation.', '2026-12-01', '2026-12-02T10:00:00+00:00', ['follow_id' => 22, 'kind' => 'place_building', 'label' => '120 Clinton Street']),
            self::u(103, 'capital_new', 'A new capital project.', '2026-11-30', '2026-12-01T10:00:00+00:00', ['follow_id' => 23]),
            self::u(104, 'capital_new', 'A new capital project in CD 14.', '2026-11-30', '2026-12-01T10:00:00+00:00', ['follow_id' => 24, 'label' => 'Brooklyn Community District 14']),
            self::u(105, 'district_counts', 'Week of November 23, 2026 in Police Precinct 84: 12 NYPD complaints reported.', '2026-11-23', '2026-12-01T10:00:00+00:00', ['follow_id' => 25, 'label' => 'Police Precinct 84']),
            self::u(106, 'dob_permit', 'DOB issued a permit.', '2026-11-29', '2026-12-01T10:00:00+00:00', ['follow_id' => 26, 'kind' => 'place_building', 'label' => '1 Broadway']),
            self::u(107, 'certified', 'Names were certified up to list number 130.1.', '2026-11-28', '2026-12-01T10:00:00+00:00', ['follow_id' => 7, 'kind' => 'list_position', 'label' => 'Captain, exam 8518 list']),
        ];
    }

    public function test_from_lists_each_place_by_name_and_its_follows_roll_up_under_it(): void
    {
        // Owner, 2026-12-04 (Board 1, no radius picker): each place by its name and main address; its districts, building and
        // "near" under it; a district two places share under both; a follow at no place under its kind beneath them.
        $this->assertSame([3], \App\Custom\Feed::placesOf(self::PLACE_FOLLOWS[0], self::MY_PLACES), 'near: the place\'s id');
        $this->assertSame([3], \App\Custom\Feed::placesOf(self::PLACE_FOLLOWS[1], self::MY_PLACES), 'a building: its lot');
        $this->assertSame([3, 8], \App\Custom\Feed::placesOf(self::PLACE_FOLLOWS[2], self::MY_PLACES), 'a shared district: both places');
        $this->assertSame([8], \App\Custom\Feed::placesOf(self::PLACE_FOLLOWS[3], self::MY_PLACES));
        $this->assertSame([], \App\Custom\Feed::placesOf(self::PLACE_FOLLOWS[4], self::MY_PLACES), 'a precinct is no place\'s');
        $this->assertSame([], \App\Custom\Feed::placesOf(self::PLACE_FOLLOWS[5], self::MY_PLACES), 'a building at none of them');

        $feed = \App\Custom\Feed::build(self::placeItems(), self::PLACE_FOLLOWS, [], null, null, self::MY_PLACES);
        $places = $feed['sources']['places'];
        $this->assertSame(['p3', 'p8'], array_keys($places['places']), 'Home first; Office has no follow, so no row');
        $this->assertSame(['label' => 'Home', 'address' => '120 Clinton Street', 'kinds' => ['place_district', 'place_building', 'near'], 'count' => 3], $places['places']['p3']);
        $this->assertSame(['label' => 'Parents', 'address' => '2 Ocean Avenue', 'kinds' => ['place_district'], 'count' => 2], $places['places']['p8']);
        // The follows at no place keep their kind: districts and buildings are split (some at a place), so "other-"
        $this->assertSame(['other-place_district' => ['label' => 'Other districts', 'kind' => 'place_district', 'count' => 1],
                           'other-place_building' => ['label' => 'Other buildings', 'kind' => 'place_building', 'count' => 1]], $places['kinds']);
        $this->assertSame(6, $places['count'], 'the group counts each update once');
        $this->assertSame(['place_district', 'place_building', 'near'], $places['has']);

        // Each count is what ticking it lists, by the filter's own rule
        $listed = fn (array $from) => array_map(fn ($u) => $u['id'],
            \App\Custom\Feed::build(self::placeItems(), self::PLACE_FOLLOWS, ['from' => $from], null, null, self::MY_PLACES)['items']);
        foreach ($places['places'] + $places['kinds'] as $key => $row)
            $this->assertCount($row['count'], $listed([$key]), "$key: its count is its list");
        $this->assertEqualsCanonicalizing([101, 102, 103], $listed(['p3']));
        $this->assertEqualsCanonicalizing([103, 104], $listed(['p8']));
        $this->assertSame([105], $listed(['other-place_district']));
        $this->assertSame([106], $listed(['other-place_building']));
        $this->assertEqualsCanonicalizing([101, 102, 103, 106], $listed(['p3', 'other-place_building']));
        $this->assertEqualsCanonicalizing([101, 102, 103, 104, 105, 106], $listed(['places']), 'the group is still all its kinds');
        $f = \App\Custom\Feed::build(self::placeItems(), self::PLACE_FOLLOWS, ['from' => ['p3']], null, null, self::MY_PLACES);
        $this->assertSame(['p3'], $f['fromValues']);
        // Unknown, someone else's or follow-less place ids, and the rest of a kind that is not split, stand for nothing
        foreach ([['p999'], ['p9'], ['other-near'], ['other-title'], ['pnope']] as $from) {
            $this->assertCount(7, $listed($from), implode(',', $from) . ' is ignored');
            $this->assertSame([], \App\Custom\Feed::build(self::placeItems(), self::PLACE_FOLLOWS, ['from' => $from], null, null, self::MY_PLACES)['fromValues']);
        }
        // The phone sheet counts as the server lists: each update carries its places and whether it is a kind's rest
        $facets = array_column($feed['facets'], null, 'k');
        $byId = array_combine(array_column(self::placeItems(), 'id'), $feed['facets']);
        $this->assertSame([3, 8], $byId[103]['p']);
        $this->assertTrue($byId[105]['o']);
        $this->assertArrayNotHasKey('p', $byId[107]);
        $this->assertArrayNotHasKey('o', $byId[107]);
        $this->assertNotEmpty($facets);

        // A kind with no follow at a place is its own row, by its kind's value, under the rest's name
        $follows = array_values(array_filter(self::PLACE_FOLLOWS, fn ($f) => $f['id'] !== 22));
        $items = array_values(array_filter(self::placeItems(), fn ($u) => $u['id'] !== 102));
        $kinds = \App\Custom\Feed::build($items, $follows, [], null, null, self::MY_PLACES)['sources']['places']['kinds'];
        $this->assertSame(['label' => 'Other buildings', 'kind' => 'place_building', 'count' => 1], $kinds['place_building']);
        // No saved places: Places by kind, as before
        $none = \App\Custom\Feed::build(self::placeItems(), self::PLACE_FOLLOWS, [])['sources']['places'];
        $this->assertArrayNotHasKey('places', $none);
        $this->assertSame(['place_district', 'place_building', 'near'], array_keys($none['kinds']));
        $this->assertSame('Districts', $none['kinds']['place_district']['label']);
    }

    public function test_the_feed_page_lists_places_in_from_and_filters_to_one(): void
    {
        $t = $this->as('Pat', []);
        $pid = DB::connection('accounts')->table('person')->where('email', 'pat@example.org')->value('id');
        $ids = [];
        foreach (self::MY_PLACES as $p)
            $ids[$p['id']] = DB::connection('accounts')->table('person_places')->insertGetId(array_diff_key($p, ['id' => 1])
                + ['person_id' => $pid, 'lat' => 40.69, 'lng' => -73.99, 'created_at' => now(), 'updated_at' => now()]);
        // the follows name the places by the ids the database gave them
        $follows = array_map(fn ($f) => $f['kind'] === 'near' ? ['target' => (string) $ids[(int) $f['target']]] + $f : $f, self::PLACE_FOLLOWS);
        $this->api(['/follows/mine/updates' => ['total' => 7, 'unseen' => 0, 'last_seen' => null, 'items' => self::placeItems()],
            '/follows/mine' => ['follows' => $follows] + self::FOLLOWS]);
        $home = 'p' . $ids[3];
        $html = $t->get('/my')->assertOk()->getContent();
        $form = substr($html, strpos($html, 'id="feedFilters"'), strpos($html, '</form>', strpos($html, 'id="feedFilters"')) - strpos($html, 'id="feedFilters"'));
        // The one form is the wide rail and the phone's sheet (Board 9): both show the places
        $this->assertMatchesRegularExpression('#value="' . $home . '" id="feedFrom' . $home . '" data-feed-in="places"\s*>\s*<label class="form-check-label" for="feedFrom' . $home
            . '">Home <span class="db-feed-placeaddr">· 120 Clinton Street</span> <span class="db-my-muted">3</span>#', $form);
        $this->assertStringContainsString('>Parents <span class="db-feed-placeaddr">· 2 Ocean Avenue</span> <span class="db-my-muted">2</span>', $form);
        $this->assertStringContainsString('for="feedFromother-place_district">Other districts <span class="db-my-muted">1</span>', $form);
        $this->assertStringNotContainsString('Office', $form, 'a place with no follow has no row');
        $this->assertStringNotContainsString('radius', $form, 'no radius picker: the radius is the follow\'s, which Following owns');
        $this->assertLessThan(strpos($form, 'Other districts'), strpos($form, 'Parents'), 'the places, then the rest');
        $one = $t->get('/my?from[]=' . $home)->assertOk()->getContent();
        $this->assertStringContainsString('A new building at 130 Clinton Street.', $one);
        $this->assertStringContainsString('A class C violation.', $one);
        $this->assertStringNotContainsString('A new capital project in CD 14.', $one);
        $this->assertStringNotContainsString('DOB issued a permit.', $one);
        $this->assertMatchesRegularExpression('#<strong>3</strong> updates#', $one, 'the count beside Home is what it lists');
        $this->assertMatchesRegularExpression('#value="' . $home . '" id="feedFrom' . $home . '" data-feed-in="places"\s+checked#', $one);
        $this->assertStringContainsString('<input type="hidden" name="from[]" value="' . $home . '">', $one, 'the Kinds menu keeps the place');
        $this->assertStringContainsString("u.p.some(function (p) { return from.indexOf('p' + p) >= 0; })", $one, 'the sheet counts a place as the server does');
        $this->as('Pat', [])->get('/my?from[]=p999999')->assertOk()->assertSee('DOB issued a permit.', false);
    }

    public function test_every_kind_of_follow_has_a_from_label(): void
    {
        // A kind From cannot name is never offered and never filtered: a new kind must be added to Feed::FOLLOW_LABELS.
        $kinds = array_column(json_decode(file_get_contents(resource_path('data/follow_kinds.json')), true)['kinds'], 'kind');
        $this->assertNotEmpty($kinds);
        $this->assertSame([], array_values(array_diff($kinds, array_keys(\App\Custom\Feed::FOLLOW_LABELS))));
        $this->assertSame([], array_values(array_diff(array_keys(\App\Custom\Feed::FOLLOW_LABELS), $kinds)));
    }

    /** One update as the api sends it, for the design-review tests below. */
    private static function u(int $id, string $event, string $sentence, ?string $on, string $seen, array $more = []): array
    {
        return $more + ['id' => $id, 'follow_id' => 30, 'kind' => 'place_district', 'label' => 'Council District 33', 'event' => $event,
            'sentence' => $sentence, 'personal' => null, 'record_url' => 'https://databook.nyc/r/' . $id, 'source_url' => null,
            'occurred_on' => $on, 'created_at' => $seen, 'point' => null, 'before' => false, 'new' => false];
    }

    public function test_updates_are_filed_by_the_events_own_date_and_an_undated_one_is_older_never_today(): void
    {
        // Design review 2026-12-03 (M2): the api lists by when Databook SAW an update, so a backfill seen today put
        // Nov 19's news under Today, and an undated solicitation too.
        $now = \Illuminate\Support\Carbon::parse('2026-12-03 12:00', 'America/New_York');
        $items = [
            self::u(1, 'capital_phase', 'Old news seen today.', '2026-11-19', '2026-12-03T10:00:00+00:00'),
            self::u(2, 'solicitation_new', 'No date published.', null, '2026-12-03T10:00:00+00:00', ['kind' => 'search', 'follow_id' => 31, 'record_url' => null]),
            self::u(3, 'capital_phase', 'Happened today.', '2026-12-03', '2026-12-03T16:00:00+00:00'),
            self::u(4, 'capital_phase', 'Happened yesterday.', '2026-12-02', '2026-12-03T10:00:00+00:00'),
            self::u(5, 'capital_phase', 'Happened Monday.', '2026-11-30', '2026-12-01T10:00:00+00:00'),
            self::u(6, 'capital_later', 'Due next month, seen Tuesday.', '2027-01-15', '2026-12-01T15:00:00+00:00'),
        ];
        $feed = \App\Custom\Feed::build($items, null, [], $now);
        $ids = array_map(fn ($b) => array_column($b, 'id'), $feed['buckets']);
        $this->assertSame(['Today' => [3], 'Yesterday' => [4], 'This week' => [6, 5], 'Older' => [1, 2]], $ids,
            'by the event\'s date, a future date filed on the day it was seen, the undated last');
        $this->assertSame([3, 4, 6, 5, 1, 2], array_column($feed['items'], 'id'));
        $this->assertSame([1, 2, 3, 4, 5, 6], array_column($feed['items'], 'n'), 'the map numbers what is shown, in its order');
    }

    public function test_a_weeks_counts_roll_up_one_line_per_measure_and_a_count_of_nothing_is_dropped(): void
    {
        // Design review M4: one "This week, rolled up" block per district, a line per measure, no "0 NYPD complaints".
        $now = \Illuminate\Support\Carbon::parse('2026-12-03 12:00', 'America/New_York');
        $items = [
            self::u(1, 'district_counts', 'Week of November 23, 2026 in Council District 33: 406 HPD violations (29 class C, immediately hazardous), 0 DOB complaints, 88 DOB permits issued.', '2026-11-23', '2026-12-01T10:00:00+00:00'),
            self::u(2, 'district_counts', 'Week of November 23, 2026 in Police Precinct 84: 0 NYPD complaints reported.', '2026-11-23', '2026-12-01T10:00:00+00:00', ['follow_id' => 32, 'label' => 'Police Precinct 84']),
            self::u(3, 'org_contracts', 'Week of November 23, 2026 at New York City Department of Transportation: 2 contracts registered ($10,973,912 committed), 1 amended.', '2026-11-23', '2026-12-01T10:00:00+00:00', ['kind' => 'org', 'follow_id' => 33, 'label' => 'Department of Transportation']),
        ];
        $feed = \App\Custom\Feed::build($items, null, [], $now);
        $this->assertSame(['This week, rolled up'], array_keys($feed['buckets']));
        [$cd, $dot] = $feed['buckets']['This week, rolled up'];
        $this->assertSame(['406 HPD violations (29 class C, immediately hazardous)', '88 DOB permits issued'], $cd['lines']);
        $this->assertSame(['2 contracts registered ($10,973,912 committed)', '1 amended'], $dot['lines']);
        $this->assertNotContains(2, array_column($feed['items'], 'id'), 'a week that counted nothing is no update');
        $later = \App\Custom\Feed::build($items, null, [], $now->copy()->addWeeks(3));
        $this->assertSame(['Week of November 23, 2026, rolled up'], array_keys($later['buckets']), 'an older week is named');
    }

    public function test_the_same_bill_or_solicitation_heard_twice_by_one_follow_is_one_update(): void
    {
        // Design review M6: Int 1183 "referred" and "referred again"; one solicitation "open for responses" and "Released".
        $now = \Illuminate\Support\Carbon::parse('2026-12-03 12:00', 'America/New_York');
        $c = ['kind' => 'council_committee', 'follow_id' => 40, 'label' => 'Committee on Technology', 'record_url' => 'https://databook.nyc/council/int-1183-2026'];
        $s = ['kind' => 'search', 'follow_id' => 41, 'label' => 'Cloud hosting', 'record_url' => null];
        $items = [
            self::u(1, 'council_referred', 'Int 1183-2026 was referred again to the committee.', '2026-12-02', '2026-12-02T10:00:00+00:00', $c),
            self::u(2, 'council_referred', 'Int 1183-2026 was referred to the committee.', '2026-12-01', '2026-12-01T10:00:00+00:00', $c),
            self::u(3, 'solicitation_released', 'Solicitation 85826P0012 is now status Released.', null, '2026-12-02T10:00:00+00:00', $s),
            self::u(4, 'solicitation_new', 'Solicitation 85826P0012 is open for responses.', null, '2026-12-01T10:00:00+00:00', $s),
            self::u(5, 'council_referred', 'Int 1183-2026 was referred to the committee.', '2026-12-01', '2026-12-01T10:00:00+00:00', ['follow_id' => 42] + $c),
        ];
        $ids = array_column(\App\Custom\Feed::build($items, null, [], $now)['items'], 'id');
        sort($ids);
        $this->assertSame([1, 3, 5], $ids, 'the newest of each, per follow (another follow still hears it)');
    }

    public function test_every_event_a_follow_can_hear_has_a_kind_so_other_updates_stays_empty(): void
    {
        // Design review M5: council, district, near, school, facility and project events fell under "Other updates".
        // list_position's options (near, past, expiring) are reminders' settings, not events; so is the project's
        // project_data (its data events keep their own kinds: exam_window, org_rules, council_*; PROJECT-NEWS-PLAN.md).
        $kinds = json_decode(file_get_contents(resource_path('data/follow_kinds.json')), true)['kinds'];
        $missing = [];
        foreach ($kinds as $k)
            foreach ($k['options'] ?? [] as $o)
                if ($k['kind'] !== 'list_position' && ($o['key'] ?? $o) !== 'project_data' && \App\Custom\Feed::kindOf((string) ($o['key'] ?? $o)) === \App\Custom\Feed::OTHER)
                    $missing[] = $k['kind'] . ':' . ($o['key'] ?? $o);
        $this->assertSame([], $missing);
        foreach (array_keys(\App\Custom\Feed::KINDS) as $k)
            $this->assertArrayHasKey($k, \App\Custom\Feed::KIND_LOOK, $k . ' has an icon, a noun and a verb');
    }

    public function test_an_update_reads_as_the_board_draws_it_and_the_phone_gets_one_row_and_a_sheet(): void
    {
        // Design review M3, p2, p4, M7, m2 (Boards 0, 1, 8, 9).
        $upd = ['total' => 2, 'unseen' => 1, 'last_seen' => null, 'items' => [
            self::u(1, 'org_rules', 'Department of Transportation: Notice of public hearing on street seats.', '2026-12-02', '2026-12-02T10:00:00+00:00',
                ['kind' => 'notices', 'follow_id' => 50, 'label' => 'Department of Transportation', 'record_url' => null,
                 'source_url' => 'https://a856-cityrecord.nyc.gov/RequestDetail/20261202101', 'new' => true]),
            self::u(2, 'council_referred', 'Int 1183-2026 was referred to the Committee on Technology.', '2026-12-01', '2026-12-01T10:00:00+00:00',
                ['kind' => 'council_bill', 'follow_id' => 51, 'label' => 'Int 1183-2026', 'source_url' => 'https://legistar.council.nyc.gov/x']),
        ]];
        $this->api(['/follows/mine/updates' => $upd, '/follows/mine' => self::FOLLOWS]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $feed = substr($html, strpos($html, '<div class="db-feed-main">'));
        $this->assertStringNotContainsString('>See it<', $feed, 'no generic link (M3)');
        $this->assertStringContainsString('href="https://a856-cityrecord.nyc.gov/RequestDetail/20261202101">Read the notice', $feed, 'a City Record notice links its notice');
        $this->assertStringContainsString('>Notice of public hearing on street seats.<', $feed, 'the sentence does not repeat the name its head shows');
        $this->assertStringContainsString('>See the bill', $feed);
        $this->assertMatchesRegularExpression('#href="https://legistar\.council\.nyc\.gov/x"[^>]*>\s*City source#', $feed);
        $this->assertStringContainsString('bi-newspaper', $feed, 'an icon per kind (p4)');
        $this->assertStringContainsString('bi-bank', $feed);
        $this->assertMatchesRegularExpression('#class="db-feed-manage"[^>]*href="' . preg_quote(route('my.following'), '#') . '"|href="' . preg_quote(route('my.following'), '#') . '"[^>]*class="db-feed-manage"#', $html, 'Manage is a link (p2)');
        // M7: a phone row (All · New · Filter) and the rail as a sheet, so the first update is on the first screen
        $this->assertMatchesRegularExpression('#class="db-feed-phonebar d-md-none"#', $html);
        $this->assertStringContainsString('data-bs-target="#feedSide"', $html);
        $this->assertMatchesRegularExpression('#<aside class="db-feed-side offcanvas-md offcanvas-bottom"[^>]*id="feedSide"#', $html);
        $this->assertLessThan(strpos($html, 'class="db-feed-side'), strpos($html, 'db-feed-phonebar'), 'the row comes before the rail');
    }

    public function test_the_feed_pages_older_updates_and_an_older_page_marks_nothing_seen(): void
    {
        $page = self::PLACED;
        $page['total'] = 450;
        $this->api(['/follows/mine/updates' => $page, '/follows/mine' => self::FOLLOWS]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('page 1 of 3', $html);
        $this->assertStringContainsString('href="' . e(route('my.dashboard', ['page' => 2])) . '">Older</a>', $html);
        $before = count($this->uris());
        $two = $this->as('Pat', [])->get('/my?page=2&from[]=list_position')->assertOk()->getContent();
        $this->assertContains('/follows/mine/updates?limit=200&offset=200', array_slice($this->uris(), $before), 'no mark_seen');
        $this->assertStringContainsString('href="' . e(route('my.dashboard', ['from' => ['list_position'], 'page' => 3])) . '">Older</a>', $two, 'Older keeps the filters');
        $this->assertStringContainsString('href="' . e(route('my.dashboard', ['from' => ['list_position']])) . '">Newer</a>', $two);
        $this->as('Pat', [])->get('/my?page=999')->assertOk();
        $this->assertContains('/follows/mine/updates?limit=200&offset=5000', $this->uris(), 'the api\'s own offset cap');
    }

    public function test_updates_and_its_map_moved_to_the_feed_with_301s(): void
    {
        // Owner, 2026-12-03: "get rid of Updates". Signed in or not, identity on or off: the old addresses only redirect.
        $this->get('/my/updates')->assertStatus(301)->assertRedirect(route('my.dashboard'));
        $this->get('/my/updates?kind=list_position')->assertStatus(301)->assertRedirect(route('my.dashboard', ['from' => ['list_position']]));
        $this->get('/my/updates?kind=bogus')->assertStatus(301)->assertRedirect(route('my.dashboard'));
        $this->get('/my/updates/map?kind=near')->assertStatus(301)
            ->assertRedirect(route('my.map', ['from' => route('my.dashboard', ['from' => ['near']], false), 'fromt' => 'your feed']));
        config(['identity.enabled' => false]);
        $this->get('/my/updates')->assertStatus(301);
        $this->get('/my/updates/map')->assertStatus(301);
        $this->assertFalse(\Illuminate\Support\Facades\Route::has('my.updates'), 'no route by the old name');
        $this->assertFileDoesNotExist(resource_path('views/my/updates.blade.php'));
    }

    /** Two updates, one with a place (a DOB permit), one without (a list position). */
    private const PLACED = ['total' => 2, 'unseen' => 0, 'last_seen' => null, 'items' => [
        ['id' => 71, 'follow_id' => 9, 'kind' => 'near', 'label' => 'Within ½ mile of Home', 'event' => 'dob_permit',
         'sentence' => 'DOB issued the first permit for a new building at 12 Example Street.', 'personal' => '',
         'record_url' => 'https://databook.test/building/1000001', 'source_url' => null, 'occurred_on' => '2026-11-20',
         'created_at' => '2026-12-01T10:00:00+00:00', 'point' => ['lat' => 40.71234, 'lng' => -73.98765], 'new' => false],
        ['id' => 72, 'follow_id' => 4, 'kind' => 'list_position', 'label' => 'Exam 1234', 'event' => 'list_certified',
         'sentence' => 'Names were certified up to list number 130.1.', 'personal' => '', 'record_url' => null,
         'source_url' => null, 'occurred_on' => null, 'created_at' => '2026-11-30T10:00:00+00:00', 'point' => null, 'new' => false],
    ]];

    private function home(string $name, ?string $radius): void
    {
        $id = DB::connection('accounts')->table('person')->where('email', strtolower($name) . '@example.org')->value('id');
        $place = DB::connection('accounts')->table('person_places')->insertGetId(['person_id' => $id, 'name' => 'Home',
            'label' => '27 Example Street, Brooklyn', 'bin' => '3000001', 'bbl' => '3000010001', 'lat' => 40.7001, 'lng' => -73.9501,
            'is_home' => true, 'created_at' => now(), 'updated_at' => now()]);
        if ($radius)
            $this->near = ['follows' => [['id' => 5, 'kind' => 'near', 'target' => (string) $place, 'params' => ['radius' => $radius]]]];
    }

    private array $near = ['follows' => []];

    public function test_the_feed_map_pins_the_updates_with_a_place_and_draws_home_and_its_circle(): void
    {
        $t = $this->as('Pat', []);
        $this->home('Pat', '0.5');
        $this->api(['/follows/mine/updates' => self::PLACED, '/follows/mine/unseen' => ['unseen' => 0], '/follows/mine' => $this->near]);
        $html = $t->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('id="feedMap"', $html);
        $this->assertStringContainsString('1 of 2 shown has a place', $html);
        $this->assertStringContainsString('maplibre-gl', $html);
        $this->assertLessThan(strpos($html, 'class="db-feed-main"'), strpos($html, 'id="feedFilters"'));
        $this->assertGreaterThan(strpos($html, 'class="db-feed-main"'), strpos($html, 'id="feedMap"'), 'the map heads the right column');
        $this->assertStringContainsString('data-feed-update="71"', $html);
        $this->assertStringNotContainsString('data-feed-update="72"', $html, 'an update with no place has no pin');
        $this->assertStringContainsString('data-feed-show="71"', $html);
        $this->assertStringContainsString('"radius":0.5', $html, 'the circle is the near follow\'s own radius');
        preg_match('#data = (\{"pins".*?\});#', $html, $m);
        $this->assertNotEmpty($m, 'the map\'s data');
        $this->assertStringNotContainsString('Example Street', $m[1], 'only Home\'s point is drawn, never its address (the page\'s Your home section is the person\'s own)');
        $this->assertMatchesRegularExpression('#data-feed-show="71"><span class="db-feed-pin db-feed-pin-sm" aria-hidden="true">1</span>#', $html, 'numbered as its pin');
        $this->assertStringContainsString(e(route('my.map', ['from' => '/my', 'fromt' => 'your feed'])), $html);
        // Expand carries the Feed's filters, so the map shows the feed you came from
        $f = $t->get('/my?from[]=near')->assertOk()->getContent();
        $this->assertStringContainsString(e(route('my.map', ['from' => route('my.dashboard', ['from' => ['near']], false), 'fromt' => 'your feed'])), $f);
    }

    public function test_the_feed_has_no_map_when_nothing_has_a_place_and_there_is_no_home(): void
    {
        $items = self::PLACED;
        $items['items'] = [self::PLACED['items'][1]];
        $this->api(['/follows/mine/updates' => $items, '/follows/mine/unseen' => ['unseen' => 0], '/follows/mine' => $this->near]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $this->assertStringNotContainsString('feedMap', $html);
        $this->assertStringNotContainsString('maplibre-gl', $html, 'no map, no MapLibre');
    }

    public function test_home_without_a_near_follow_is_drawn_without_a_circle(): void
    {
        $t = $this->as('Pat', []);
        $this->home('Pat', null);
        $items = self::PLACED;
        $items['items'] = [self::PLACED['items'][1]];
        $this->api(['/follows/mine/updates' => $items, '/follows/mine/unseen' => ['unseen' => 0], '/follows/mine' => $this->near]);
        $html = $t->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('id="feedMap"', $html);
        $this->assertStringContainsString('"radius":null', $html);
        $this->assertStringContainsString('db-my-right has-map', $html, 'a map alone still gets the right column');
    }

    public function test_the_right_column_never_scrolls_inside_itself(): void
    {
        // Owner, 2026-12-04: a second scrollbar beside the page's. A column taller than the window scrolls with the page
        // until its last card shows, then sticks there; the page's script sets that offset from the column's height.
        $css = file_get_contents(public_path('css/databook-components.css'));
        preg_match('/\.db-my-right\.has-map \{[^}]*\}/', $css, $m);
        $this->assertNotEmpty($m, 'the sticky column rule');
        $this->assertStringNotContainsString('overflow', $m[0]);
        $this->assertStringNotContainsString('max-height', $m[0]);
        $this->assertStringContainsString('var(--db-my-right-top', $m[0]);

        $t = $this->as('Pat', []);
        $this->home('Pat', '1');
        $this->api(['/follows/mine/updates' => self::PLACED, '/follows/mine/unseen' => ['unseen' => 0], '/follows/mine' => $this->near]);
        $html = $t->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('db-my-right has-map', $html);
        $this->assertStringContainsString("setProperty('--db-my-right-top'", $html, 'the script that places a tall column');
    }

    public function test_a_phone_has_no_small_map_but_a_map_link_beside_filter(): void
    {
        // Re-review 2026-12-04, N1: below 1200px the small map put the first update 674px down at 375 (Board 8 has none;
        // the phone's map is its own page, Board 10). A "Map" link opens /my/map with the feed's filters.
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertMatchesRegularExpression('/\.db-feed-mapside \{ display: none; \}/', $css, 'no small map below 1200px');
        $this->assertStringNotContainsString('.db-feed-mapside { order: -1', $css, 'never moved above the feed');
        $t = $this->as('Pat', []);
        $this->home('Pat', '0.5');
        $this->api(['/follows/mine/updates' => self::PLACED, '/follows/mine/unseen' => ['unseen' => 0], '/follows/mine' => $this->near]);
        $html = $t->get('/my?from[]=near')->assertOk()->getContent();
        $bar = substr($html, strpos($html, 'class="db-feed-phonebar'), 2000);
        $href = e(route('my.map', ['from' => route('my.dashboard', ['from' => ['near']], false), 'fromt' => 'your feed']));
        $this->assertMatchesRegularExpression('#data-bs-target="\#feedSide".*href="' . preg_quote($href, '#') . '" data-feed-maplink>#s', $bar, 'Map beside Filter, carrying the filters');
        $this->assertMatchesRegularExpression('#<a class="db-feed-linkbtn" href="' . preg_quote($href, '#') . '" data-feed-show="71">#', $html, 'Show on map opens the map page where there is no small map');
        $this->assertStringContainsString("matchMedia('(min-width: 1200px)')", $html, 'the small map is drawn only where it shows');
        // nothing with a place and no Home: no map, no Map link
        $items = self::PLACED;
        $items['items'] = [self::PLACED['items'][1]];
        $this->api(['/follows/mine/updates' => $items, '/follows/mine/unseen' => ['unseen' => 0], '/follows/mine' => ['follows' => []]]);
        $this->assertStringNotContainsString('data-feed-maplink', $this->as('Lee', [])->get('/my')->assertOk()->getContent());
    }

    public function test_a_rolled_up_week_names_its_week_and_says_its_link_in_the_plural(): void
    {
        // Re-review 2026-12-04, N5: "2 contracts registered, 1 amended — See the contract" (Board 1: "the week of November 23").
        $now = \Illuminate\Support\Carbon::parse('2026-12-03 12:00', 'America/New_York');
        $items = [
            self::u(1, 'org_contracts', 'Week of November 23, 2026 at New York City Department of Transportation: 2 contracts registered ($10,973,912 committed), 1 amended.', '2026-11-23', '2026-12-01T10:00:00+00:00', ['kind' => 'org', 'follow_id' => 33, 'label' => 'Department of Transportation']),
            self::u(2, 'org_contracts', 'Week of November 23, 2026 at Department of Parks and Recreation: 1 contract registered ($5,000 committed).', '2026-11-23', '2026-12-01T10:00:00+00:00', ['kind' => 'org', 'follow_id' => 34, 'label' => 'Parks']),
            self::u(3, 'district_counts', 'Week of November 23, 2026 in Council District 33: 48 HPD violations, 61 DOB permits issued.', '2026-11-29', '2026-12-01T10:00:00+00:00'),
        ];
        $feed = \App\Custom\Feed::build($items, null, [], $now);
        $by = array_column($feed['items'], null, 'id');
        $this->assertSame('See the contracts', $by[1]['verb'], 'three contracts');
        $this->assertSame('See the contract', $by[2]['verb'], 'one contract stays singular');
        $this->assertSame('See the district', $by[3]['verb'], "a district's counts link the one district");
        $this->assertSame('the week of November 23', $by[1]['week_label']);
        $old = \App\Custom\Feed::build($items, null, [], $now->copy()->addYear());
        $this->assertSame('the week of November 23, 2026', array_column($old['items'], null, 'id')[1]['week_label'], 'another year names its year');
        $upd = ['total' => 1, 'unseen' => 0, 'last_seen' => null, 'items' => [array_replace($items[0], ['occurred_on' => now()->subDays(3)->toDateString(),
            'sentence' => 'Week of ' . now('America/New_York')->subDays(3)->format('F j, Y') . ' at New York City Department of Transportation: 2 contracts registered ($10,973,912 committed), 1 amended.'])]];
        $this->api(['/follows/mine/updates' => $upd, '/follows/mine' => self::FOLLOWS]);
        $html = $this->as('Pat', [])->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('· the week of ' . now('America/New_York')->subDays(3)->format('F j'), $html);
        $this->assertStringContainsString('>See the contracts <span', $html);
    }

    public function test_from_names_a_follow_apart_from_the_kind_of_update(): void
    {
        // Re-review 2026-12-04, N6: From › More follows › "Contracts 0" beside Kinds › "Contracts 4" read as a contradiction.
        $items = [self::u(1, 'org_contracts', 'Week of November 23, 2026 at Parks: 2 contracts registered ($5,000 committed).', '2026-11-23',
            '2026-12-01T10:00:00+00:00', ['kind' => 'org', 'follow_id' => 34, 'label' => 'Parks'])];
        $follows = [['id' => 40, 'kind' => 'contract', 'label' => 'CT1 841 2024'], ['id' => 41, 'kind' => 'notices', 'label' => 'Street seats'],
                    ['id' => 34, 'kind' => 'org', 'label' => 'Parks']];
        $feed = \App\Custom\Feed::build($items, $follows, []);
        $more = $feed['sources']['more']['kinds'];
        $this->assertSame('Contracts you follow', $more['contract']['label']);
        $this->assertSame('City Record notices you follow', $more['notices']['label']);
        $this->assertSame('Organizations', $more['org']['label'], 'a name no update kind has is kept');
        $this->assertSame('Contracts', $feed['kindsPresent']['contracts']['label']);
        $this->assertSame('Contracts', \App\Custom\Feed::FOLLOW_LABELS['contract'], 'Following keeps its own names');
    }

    public function test_the_phone_sheet_holds_kinds_and_applies_on_show(): void
    {
        // Re-review 2026-12-04, N7 (Board 9): Show, From and Kinds in the sheet, Reset and "Show N updates" at its foot; the
        // sheet applies on Show, a wide screen on each tick; the separate Kinds button is not on a phone.
        $this->api(['/follows/mine/updates' => self::PLACED, '/follows/mine' => $this->near]);
        $html = $this->as('Pat', [])->get('/my?kinds[]=permits')->assertOk()->getContent();
        $form = substr($html, strpos($html, 'id="feedFilters"'), strpos($html, '</form>', strpos($html, 'id="feedFilters"')) - strpos($html, 'id="feedFilters"'));
        $this->assertMatchesRegularExpression('#name="kinds\[\]" value="permits" id="feedSheetKindpermits"\s+checked#', $form, 'Kinds in the sheet, ticked as filtered');
        $this->assertStringContainsString('id="feedSheetKindother"', $form, 'every kind present');
        $this->assertStringNotContainsString('type="hidden" name="kinds[]"', $form, 'the boxes carry Kinds; no hidden copy');
        $this->assertMatchesRegularExpression('#class="db-feed-sheetfoot d-md-none">.*data-feed-clear="all">Reset</a>.*id="feedSheetShow">Show 1 update</button>#s', $form);
        $this->assertStringNotContainsString('onchange="this.form.submit()"', $html, 'the script decides: on a phone nothing reloads until Show');
        $this->assertStringContainsString("function changed() { if (phone.matches) { count(); } else { form.submit(); } }", $html);
        $this->assertMatchesRegularExpression('#<span class="d-none d-md-flex[^"]*">.*class="dropdown db-feed-kindsmenu"#s', $html, 'no Kinds button on a phone');
        $this->assertStringContainsString('Kinds of update', $html);
        preg_match('#var facets = (\[.*?\]);#', $html, $m);
        $facets = json_decode($m[1], true);
        $this->assertSame([['k' => 'near', 'g' => 'places', 'f' => null, 't' => 'permits', 'n' => false],
                           ['k' => 'list_position', 'g' => 'work', 'f' => 4, 't' => 'other', 'n' => false]], $facets, 'what the sheet counts');
    }

    public function test_the_rail_is_board_1_and_a_phone_ends_with_your_workspace(): void
    {
        // Re-review 2026-12-04, N8: a Manager's project links Manage site · Members, a Member's does not; Contributions
        // is a line of counts; About Me · Account · Your AI tools; on a phone, Board 8's short "Your workspace" list.
        $p = $this->payload();
        $p['projects'] = ['digital-services' => ['standing' => 'reviewer', 'moderates' => false, 'moderation' => null],
                          'ops' => ['standing' => 'access', 'moderates' => false, 'moderation' => null]];
        $this->api(['/review/dashboard' => $p, '/review/queues' => self::QUEUES, '/admin/vendor-hq' => ['counts' => ['queue' => 0]],
                    '/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS]);
        $html = $this->as('Rae', ['volunteer', ['manager', 'project:digital-services'], ['member', 'project:ops']])->get('/my')->assertOk()->getContent();
        $ds = substr($html, strpos($html, 'id="project-digital-services"'), 1500);
        $this->assertStringContainsString('href="' . route('my.project.site.home', ['project' => 'digital-services']) . '">Manage site', $ds);
        $this->assertStringContainsString('href="' . route('my.project.members', ['project' => 'digital-services']) . '">Members', $ds);
        $ops = substr($html, strpos($html, 'id="project-ops"'), 1500);
        $this->assertStringNotContainsString('Manage site', substr($ops, 0, strpos($ops, '</li>')), "a Member's project has no manage links");
        $this->assertStringContainsString('14 published · 2 waiting for review · 1 not accepted', $html);
        $this->assertStringNotContainsString('Your last', $html, 'the totals are all time, never the last few actions');
        foreach (['my.about' => 'About Me', 'identity.account' => 'Account', 'my.ai-tools' => 'Your AI tools'] as $r => $label)
            $this->assertStringContainsString('href="' . route($r) . '">' . $label . '</a>', $html);
        $this->assertStringNotContainsString('Your name, how you are credited', $html, 'About Me is links, not a paragraph');
        $ws = substr($html, strpos($html, '<nav class="db-my-workspace d-md-none"'));
        $this->assertNotFalse(strpos($html, '<nav class="db-my-workspace d-md-none"'));
        foreach (['my.tasks', 'my.following', 'my.places', 'my.work', 'my.contributions'] as $r)
            $this->assertStringContainsString('href="' . route($r) . '"', $ws);
        $this->assertStringContainsString('1 thing</span>', $ws, 'what they follow, counted');
        $this->assertSame(5, substr_count($html, 'class="db-my-railcard d-none d-md-block"'), 'the cards are not on a phone');
    }

    public function test_the_map_page_is_the_feed_in_the_maps_frame_private_and_marks_nothing_seen(): void
    {
        $t = $this->as('Pat', []);
        $this->home('Pat', '1');
        $this->api(['/follows/mine/updates' => self::PLACED, '/follows/mine' => $this->near]);
        $res = $t->get('/my/map?from=/my&fromt=your+feed')->assertOk();
        $this->assertStringContainsString('no-store', $res->headers->get('Cache-Control'));
        $this->assertStringContainsString('private', $res->headers->get('Cache-Control'));
        $html = $res->getContent();
        $this->assertStringContainsString('class="db-mapshell"', $html);
        $this->assertStringContainsString('Back to your feed', $html);
        $this->assertStringContainsString('1 of 2 updates have a place', $html);
        $this->assertStringContainsString('data-feed-pick="71"', $html);
        $this->assertMatchesRegularExpression('#no place</span>\s*<span>Names were certified#', $html);
        $this->assertContains('/follows/mine/updates?limit=200&offset=0', $this->uris(), 'it marks nothing seen');
        $this->get('/my/map?from=//evil.test&fromt=x')->assertOk()->assertDontSee('evil.test');
        // It shows the feed it came from: that feed's filters
        $html = $this->get('/my/map?from=' . urlencode('/my?from[]=list_position') . '&fromt=your+feed')->assertOk()->getContent();
        $this->assertStringNotContainsString('data-feed-pick="71"', $html);
        $this->assertStringContainsString('0 of 1 update has a place', $html);
        $html = $this->get('/my/map?from=' . urlencode('/my?kinds[]=postings') . '&fromt=your+feed')->assertOk()->getContent();
        $this->assertStringContainsString('Nothing in your feed matches its filters.', $html);
    }

    public function test_the_map_page_is_closed_signed_out_and_with_identity_off(): void
    {
        $this->get('/my/map')->assertRedirect();
        config(['identity.enabled' => false]);
        $this->get('/my/map')->assertForbidden();
    }

    public function test_a_signed_in_reader_can_turn_the_email_off(): void
    {
        // Review 12-02: "No email" was dropped by the save, which said "Saved." and kept emailing (§3b).
        $this->api(['/follows/mine' => self::FOLLOWS, '/follows/cadence' => ['ok' => true]]);
        $this->as('Pat', [])->post('/my/following', ['back' => 'following', 'cadence' => 'none'])
            ->assertRedirect(route('my.following'))->assertSessionHas('notifications_ok', 'Saved.');
        $log = array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
        $put = array_values(array_filter($log, fn ($c) => $c['uri'] === '/follows/cadence'));
        $this->assertSame('none', $put[0]['body']['cadence'] ?? null);
    }

    public function test_the_following_page_saves_choices_number_and_margin_through_the_one_write_path(): void
    {
        $f = self::FOLLOWS;
        $f['options'] = ['list_position' => [['option' => 'near', 'label' => 'Near'], ['option' => 'past', 'label' => 'Past']]];
        $f['deliveries'] = [['delivery' => 'immediate', 'label' => 'Right away'], ['delivery' => 'digest', 'label' => 'In my digest']];
        $f['cadences'] = [['cadence' => 'weekly', 'label' => 'Weekly, on Monday'], ['cadence' => 'daily', 'label' => 'Daily']];
        $this->api(['/follows/mine' => $f, '/follows/mine/7' => $f, '/follows/cadence' => $f]);
        $this->as('Pat', [])->get('/my/following')->assertOk()->assertSee('Captain, exam 8518 list')->assertSee('value="142.5"', false);
        $this->post('/my/following', ['back' => 'following', 'delivery' => ['7' => 'digest'], 'opt' => ['7' => ['near' => '0', 'past' => '1']],
            'list_no' => ['7' => '150'], 'margin' => ['7' => '50'], 'cadence' => 'daily'])->assertRedirect(route('my.following'));
        $log = array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
        $save = array_values(array_filter($log, fn ($c) => $c['uri'] === '/follows/mine/7'))[0]['body'];
        $this->assertSame(['delivery' => 'digest', 'options' => ['near' => false, 'past' => true], 'params' => ['list_no' => '150', 'margin' => 50]], $save);
    }

    public function test_a_precinct_borough_or_zip_follow_offers_only_the_weekly_count(): void
    {
        // They have no capital projects (api COUNT_ONLY_DISTRICTS): the list showed four capital options that could
        // never fire (2026-12-03). A council district keeps all five.
        $f = self::FOLLOWS;
        $opts = array_map(fn ($k) => ['option' => $k, 'label' => 'Label ' . $k], ['capital_new', 'capital_phase', 'capital_later', 'capital_budget', 'district_counts']);
        $f['options'] = ['place_district' => $opts];
        $f['follows'] = [
            ['id' => 21, 'kind' => 'place_district', 'target' => 'pp:20', 'label' => 'Police Precinct 20', 'url' => 'https://databook.nyc/x', 'delivery' => 'digest', 'options' => [], 'params' => []],
            ['id' => 22, 'kind' => 'place_district', 'target' => 'cc:6', 'label' => 'Council District 6', 'url' => 'https://databook.nyc/y', 'delivery' => 'digest', 'options' => [], 'params' => []]];
        $this->api(['/follows/mine' => $f]);
        $html = $this->as('Pat', [])->get('/my/following')->assertOk()->getContent();
        $this->assertStringContainsString('name="opt[21][district_counts]"', $html);
        $this->assertStringNotContainsString('name="opt[21][capital_new]"', $html);
        $this->assertStringNotContainsString('name="opt[21][capital_budget]"', $html);
        $this->assertStringContainsString('name="opt[22][capital_new]"', $html);
        $this->assertStringContainsString('name="opt[22][district_counts]"', $html);
    }

    public function test_following_is_board_7_a_rail_and_cards_that_each_save_on_their_own(): void
    {
        // Design review 2026-12-03 M8/m7/m13: a rail (From with counts, How you hear), "N follows · newest first",
        // each card its kind, latest change, what it hears about with "· Change", In my email | Feed only and Stop
        // following, each its own form; no Save at the foot of the list; the email Daily / Weekly / Off at the foot.
        $f = self::FOLLOWS;
        $f['cadence'] = 'daily';
        $f['cadences'] = [['cadence' => 'daily', 'label' => 'Daily: api words'], ['cadence' => 'weekly', 'label' => 'Weekly, on Monday'], ['cadence' => 'none', 'label' => 'No email']];
        $f['deliveries'] = [['delivery' => 'digest', 'label' => 'In my email'], ['delivery' => 'none', 'label' => 'Feed only']];
        $f['options'] = ['place_district' => array_map(fn ($k) => ['option' => $k, 'label' => 'Label ' . $k], ['capital_new', 'capital_phase', 'capital_later', 'capital_budget', 'district_counts']),
                         'title' => [['option' => 'exam_window', 'label' => 'An exam window'], ['option' => 'list_new', 'label' => 'A new list']]];
        $f['follows'] = [
            ['id' => 21, 'kind' => 'place_district', 'target' => 'pp:20', 'label' => 'Police Precinct 20', 'url' => 'https://databook.nyc/x', 'delivery' => 'digest', 'options' => [], 'params' => [], 'since' => '2026-11-01T00:00:00+00:00'],
            ['id' => 22, 'kind' => 'place_district', 'target' => 'cc:6', 'label' => 'Council District 6', 'url' => 'https://databook.nyc/y', 'delivery' => 'none', 'options' => ['capital_budget' => false], 'params' => [], 'since' => '2026-11-20T00:00:00+00:00'],
            ['id' => 8, 'kind' => 'title', 'target' => '20215', 'label' => 'Civil Engineer', 'url' => 'https://databook.nyc/t/20215', 'delivery' => 'digest', 'options' => [], 'params' => [], 'since' => '2026-10-01T00:00:00+00:00']];
        $updates = ['total' => 3, 'unseen' => 0, 'last_seen' => null, 'items' => [
            ['id' => 1, 'follow_id' => 21, 'kind' => 'place_district', 'event' => 'district_week', 'occurred_on' => '2026-11-29', 'created_at' => '2026-11-30T05:00:00+00:00'],
            ['id' => 2, 'follow_id' => 21, 'kind' => 'place_district', 'event' => 'district_week', 'occurred_on' => '2026-11-22', 'created_at' => '2026-11-23T05:00:00+00:00'],
            ['id' => 3, 'follow_id' => 8, 'kind' => 'title', 'event' => 'exam_window', 'occurred_on' => null, 'created_at' => '2026-12-01T05:00:00+00:00']]];
        $this->api(['/follows/mine' => $f, '/follows/mine/updates' => $updates]);
        $html = $this->as('Pat', [])->get('/my/following')->assertOk()->getContent();
        $this->assertStringContainsString('class="db-tab is-active" aria-current="page">Following</a>', $html);
        // the rail: every follow, by group and kind, and how each is heard
        $this->assertMatchesRegularExpression('#aria-current="true"\s*>Everything <span class="db-fw-n">3</span>#', $html);
        $this->assertMatchesRegularExpression('#>Places <span class="db-fw-n">2</span>#', $html);
        $this->assertMatchesRegularExpression('#>In my email <span class="db-fw-n">2</span>#', $html);
        $this->assertMatchesRegularExpression('#>Feed only <span class="db-fw-n">1</span>#', $html);
        $this->assertStringContainsString('<strong>3 follows</strong>', $html);
        $this->assertStringContainsString('Find more to follow', $html);
        // newest first, each with its kind and latest change (the event's own date; the created date when it has none)
        $at = fn ($s) => strpos($html, $s);
        $this->assertTrue($at('id="f22"') < $at('id="f21"') && $at('id="f21"') < $at('id="f8"'), 'newest first');
        $this->assertStringContainsString('<span class="db-fw-kind">District</span>', $html);
        $this->assertStringContainsString('Latest change November 29, 2026</span> <span class="db-my-muted">(2 in your Feed)</span>', $html);
        $this->assertStringContainsString('Latest change December 1, 2026', $html);
        $this->assertStringContainsString('No change yet', $html);
        // what each hears about: a precinct's one count says what it counts (m7); a council district 4 of its 5
        $this->assertStringContainsString('Hears about a weekly count of requests to 311, and NYPD complaints each quarter', $html);
        $this->assertStringContainsString('Hears about 4 of its 5 kinds of change', $html);
        $this->assertStringContainsString('<span class="db-fw-change-link">· Change</span>', $html);
        // each card saves on its own: the toggle, Stop following, and its choices; no Save at the foot of the list
        $this->assertMatchesRegularExpression('#<button type="submit" name="delivery\[22\]" value="none" class="db-segmented-item\s+is-active\s*" aria-pressed="true">Feed only</button>#', $html);
        $this->assertMatchesRegularExpression('#name="stop\[21\]" value="1">\s*<button type="submit" class="db-fw-stop" aria-label="Stop following Police Precinct 20">Stop following</button>#', $html);
        $this->assertStringNotContainsString('type="checkbox" name="stop[', $html);
        $this->assertSame(2, substr_count($html, 'name="at" value="21"'), 'its choices and its toggle each come back to the card');
        $this->assertStringNotContainsString('>Save</button>', $html);
        // the one email in the board's words (m13)
        $this->assertMatchesRegularExpression('#value="daily" class="db-segmented-item\s+is-active\s*" aria-pressed="true">Daily</button>#', $html);
        $this->assertStringContainsString('Daily: One email, at most once a day, and none on a day with nothing new.', $html);
        $this->assertStringNotContainsString('Daily: api words', $html);
        $this->assertContains('/follows/mine/updates?limit=200&offset=0', $this->uris(), 'the Feed\'s own read, never marking anything seen');
        // the rail filters
        $html = $this->get('/my/following?hear=none')->assertOk()->getContent();
        $this->assertStringContainsString('<strong>1 follow</strong> of 3', $html);
        $this->assertStringContainsString('id="f22"', $html);
        $this->assertStringNotContainsString('id="f21"', $html);
        $html = $this->get('/my/following?from=work')->assertOk()->getContent();
        $this->assertStringContainsString('id="f8"', $html);
        $this->assertStringNotContainsString('id="f22"', $html);
        $this->assertStringContainsString('<strong>3 follows</strong>', $this->get('/my/following?from=nonsense')->getContent(), 'an unknown filter shows everything');
    }

    public function test_following_counts_what_the_feed_shows_for_each_follow(): void
    {
        // Re-review 2026-12-04 N2: Following counted the api's raw updates (DOT 5, a committee 3) while the Feed, which
        // drops the same bill or solicitation heard twice, said 4 and 2. One figure, one owner: Feed::tidy.
        $c = ['kind' => 'council_committee', 'follow_id' => 40, 'label' => 'Committee on Technology', 'record_url' => 'https://databook.nyc/council/int-1183-2026'];
        $s = ['kind' => 'search', 'follow_id' => 41, 'label' => 'Cloud hosting', 'record_url' => null];
        $items = [
            self::u(1, 'council_referred', 'Int 1183-2026 was referred again to the committee.', '2026-12-02', '2026-12-02T10:00:00+00:00', $c),
            self::u(2, 'council_referred', 'Int 1183-2026 was referred to the committee.', '2026-12-01', '2026-12-01T10:00:00+00:00', $c),
            self::u(3, 'council_hearing', 'Int 1190-2026 had a hearing.', '2026-11-30', '2026-11-30T10:00:00+00:00', ['record_url' => 'https://databook.nyc/council/int-1190-2026'] + $c),
            self::u(4, 'solicitation_released', 'Solicitation 85826P0012 is now status Released.', null, '2026-12-02T10:00:00+00:00', $s),
            self::u(5, 'solicitation_new', 'Solicitation 85826P0012 is open for responses.', null, '2026-12-01T10:00:00+00:00', $s),
            self::u(6, 'solicitation_new', 'Solicitation 85826P0099 is open for responses.', null, '2026-11-28T10:00:00+00:00', $s)];
        $f = self::FOLLOWS;
        $f['follows'] = [
            ['id' => 40, 'kind' => 'council_committee', 'target' => 'x', 'label' => 'Committee on Technology', 'url' => 'https://databook.nyc/c', 'delivery' => 'digest', 'options' => [], 'params' => [], 'since' => '2026-11-01T00:00:00+00:00'],
            ['id' => 41, 'kind' => 'search', 'target' => 'cloud hosting', 'label' => 'Cloud hosting', 'url' => 'https://databook.nyc/s', 'delivery' => 'digest', 'options' => [], 'params' => [], 'since' => '2026-11-02T00:00:00+00:00']];
        $this->api(['/follows/mine' => $f, '/follows/mine/updates' => ['total' => 6, 'unseen' => 0, 'last_seen' => null, 'items' => $items]]);
        $html = $this->as('Pat', [])->get('/my/following')->assertOk()->getContent();
        $feed = \App\Custom\Feed::build($items, $f['follows'], []);
        foreach ([40 => 'council_committee', 41 => 'search'] as $id => $kind) {
            $shown = $feed['sources'][\App\Custom\Feed::groupOf($kind)]['kinds'][$kind]['count'];
            $this->assertSame(2, $shown, "the Feed shows $kind twice, not three times");
            $card = substr($html, strpos($html, 'id="f' . $id . '"'), 1500);
            $this->assertStringContainsString("($shown in your Feed)", $card, "follow $id says what the Feed shows");
        }
    }

    public function test_hears_about_reads_as_english_for_every_kind_and_a_card_names_its_kind_as_the_filter_does(): void
    {
        // Re-review 2026-12-04 N3: the options' labels are checkbox conditions ("A new City job posting matches") and
        // read wrong joined into a sentence; three or more kinds read as a count. N18: a near follow's card said "Area"
        // under the filter "Near a place".
        $offered = fn ($k) => array_map(fn ($o) => ['option' => $o['key'], 'label' => $o['label']], \App\Custom\FollowKinds::get($k)['options']);
        $hears = fn ($k, $opts = [], $t = 'x') => \App\Http\Controllers\MyFollowing::hears(['kind' => $k, 'target' => $t, 'options' => $opts], $offered($k))['summary'];
        $this->assertSame('Hears about new City job postings that match', $hears('job_search'));
        $this->assertSame('Hears about new bills that match, and each step they take', $hears('council_topic'));
        $this->assertSame('Hears about each step of a matching bill', $hears('council_topic', ['council_introduced' => false]));
        $this->assertSame('Hears about 2 of its 3 kinds of change', $hears('council_member'), 'co-sponsored bills are off');
        $this->assertSame('Hears about new solicitations that match, and their release for responses', $hears('search'));
        $this->assertSame('Hears about matching solicitations released for responses', $hears('search', ['solicitation_new' => false]));
        $this->assertSame('Hears about a reminder three days before it closes, and its removal before then', $hears('saved_posting'));
        $this->assertSame('Hears about 4 of its 4 kinds of change', $hears('facility'));
        $this->assertSame('Hears about 2 of its 3 kinds of change', $hears('notices'));
        $this->assertSame('Hears about a weekly count of requests to 311, and NYPD complaints each quarter', $hears('place_district', [], 'pp:20'));
        $this->assertSame('Hears about a weekly count of what the City recorded there, and NYPD complaints each quarter', $hears('place_district', [], 'zipcode:10025'));
        // every kind, every option alone: no checkbox condition leaks into the sentence, and it stays short
        foreach (\App\Custom\FollowKinds::data()['kinds'] as $spec)
            foreach ($spec['options'] ?? [] as $o) {
                $only = [];
                foreach ($spec['options'] as $p)
                    $only[$p['key']] = $p['key'] === $o['key'];
                $said = (string) $hears($spec['kind'], $only);
                $this->assertDoesNotMatchRegularExpression('/\b(matches|is released|is listed|is no longer listed|has a hearing|is published)\b/', $said, $spec['kind'] . ':' . $o['key']);
                $this->assertLessThan(90, mb_strlen($said), $spec['kind'] . ':' . $o['key'] . ' is short');
            }
        // a card's kind is the filter's, in the singular
        foreach (\App\Custom\Feed::FOLLOW_LABELS as $kind => $filter) {
            $card = \App\Http\Controllers\MyFollowing::cardKind($kind);
            $this->assertTrue($card === $filter || $card . 's' === $filter || $card . 'es' === $filter || preg_replace('/y$/', 'ies', $card) === $filter || ($kind === 'notices' && $card === 'City Record search'), "$kind: card \"$card\", filter \"$filter\"");
        }
        $this->assertSame('Near a place', \App\Http\Controllers\MyFollowing::cardKind('near'));
    }

    public function test_a_card_saves_back_to_itself_and_stopping_says_so(): void
    {
        $this->api(['/follows/mine' => self::FOLLOWS, '/follows/mine/7' => ['ok' => true]]);
        $this->as('Pat', [])->post('/my/following', ['back' => 'following', 'at' => '7', 'delivery' => ['7' => 'none']])
            ->assertRedirect(route('my.following') . '#f7')->assertSessionHas('notifications_ok', 'Saved.');
        $this->post('/my/following', ['back' => 'following', 'delivery' => ['7' => 'digest'], 'stop' => ['7' => '1']])
            ->assertRedirect(route('my.following'))->assertSessionHas('notifications_ok', 'Stopped. It no longer reaches your Feed or your email.');
        $this->post('/my/following', ['at' => 'email', 'cadence' => 'weekly'])->assertRedirect(route('my.following') . '#your-email');
        $this->post('/my/following', ['at' => '"><script>', 'delivery' => ['7' => 'none']])->assertRedirect(route('my.following'));
        $log = array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
        $saves = array_column(array_values(array_filter($log, fn ($c) => $c['uri'] === '/follows/mine/7')), 'body');
        $this->assertSame([['delivery' => 'none'], ['stop' => true], ['delivery' => 'none']], $saves, 'a toggle changes only how it is heard');
    }

    public function test_following_is_its_own_page_in_the_workspace_row_and_follows_something_new(): void
    {
        // Owner, 2026-11-21: "a page to view, manage, create and configure the following/alerts feature".
        $f = self::FOLLOWS;
        $f['follows'][] = ['id' => 8, 'kind' => 'title', 'target' => '20215', 'label' => 'Civil Engineer', 'url' => 'https://databook.nyc/t/20215',
            'delivery' => 'digest', 'options' => [], 'params' => []];
        $suggest = ['suggestions' => [
            ['title' => 'CIVIL ENGINEER', 'url' => '/t/20215', 'meta' => 'Civil Service Title · Code 20215', 'type' => 'titles'],
            ['title' => 'Bridge Inspection Services', 'url' => '/procurement/contract/5596678', 'meta' => 'Contract · Sample Co', 'type' => 'contracts',
                'contract_id' => 'CT1-856-20261234567'],
            ['title' => 'Snow Removal (in approval)', 'url' => '/procurement/contract/5596679', 'meta' => 'Contract · Other Co', 'type' => 'contracts', 'contract_id' => null],
            ['title' => 'Department of Bridges', 'url' => '/o/9-bridges', 'meta' => 'Organization', 'type' => 'organizations'],
            ['title' => 'Jane Doe', 'url' => '/people/1', 'meta' => 'Person', 'type' => 'people'],
            ['title' => 'Bridge Builders Inc', 'url' => '/procurement/vendor/1621568', 'meta' => 'NYCHA Vendor', 'type' => 'nycha_vendors'],
            ['title' => 'P.S. 087 William Sherman', 'url' => '/s/M087-ps-087-william-sherman', 'meta' => 'School', 'type' => 'schools', 'dbn' => '03M087'],
            ['title' => 'Bridge Reconstruction', 'url' => '/p/841HBX1086', 'meta' => 'Capital Project · DOT', 'type' => 'projects', 'capital_key' => '841|HBX1086'],
            ['title' => 'Old Bridge Study', 'url' => '/p/841OLD1', 'meta' => 'Capital Project · DOT', 'type' => 'projects', 'capital_key' => null],
            ['title' => 'BRIDGE STREET LIBRARY', 'url' => '/facility/fb34a2830552addb2321b94e0eb9d385', 'meta' => 'Facility · Libraries · Brooklyn',
                'type' => 'facilities', 'lat' => 40.69, 'lng' => -73.98, 'bbl' => '3001867502']]];
        $this->api(['/follows/mine' => $f, '/get/search/suggest' => $suggest]);
        $html = $this->as('Pat', [])->get('/my/following?find=civil')->assertOk()->getContent();
        // Following left the row (owner, 2026-12-01): reached from the Feed, which stays current here
        $this->assertMatchesRegularExpression('#<li class="db-subnav-item is-current">\s*<a href="' . preg_quote(route('my.dashboard'), '#') . '" aria-current="page">Feed#', $html);
        $row = substr($html, strpos($html, 'aria-label="Your workspace"'), 2000);
        $this->assertStringNotContainsString('>Following</a>', substr($row, 0, strpos($row, '</nav>')), 'not in the Workspace row');
        // A search opens on the Find tab (Board 7, "Feed · Following · Find"), labelled as what it finds (m7).
        $this->assertStringContainsString('class="db-tab is-active" aria-current="page">Find</a>', $html);
        $this->assertStringContainsString('<label for="followFind" class="form-label small fw-semibold mb-1">Find something to follow</label>', $html);
        // a title already followed says so; a contract gets a one-click Follow back to this page; a person is not offered
        $this->assertStringContainsString('<i class="bi bi-check2" aria-hidden="true"></i> Following', $html);
        $this->assertStringNotContainsString('name="target" value="20215"', $html);
        // a contract is followed by its contract_id, never the page's row number (every one was refused "not found"
        // until 2026-12-03); one still in approval has no id and is not offered
        $this->assertStringContainsString('name="target" value="CT1-856-20261234567"', $html);
        $this->assertStringNotContainsString('name="target" value="5596678"', $html);
        $this->assertStringNotContainsString('Snow Removal (in approval)', $html);
        $this->assertStringNotContainsString('Jane Doe', $html);
        // an organization, a vendor and a school, each with the fields its own page's Follow posts (added 2026-12-03)
        $this->assertMatchesRegularExpression('#name="kind" value="org">\s*<input type="hidden" name="target" value="9">.*?name="slug" value="bridges"#s', $html);
        $this->assertMatchesRegularExpression('#name="kind" value="vendor">\s*<input type="hidden" name="target" value="1621568">#', $html);
        $this->assertMatchesRegularExpression('#name="kind" value="school">\s*<input type="hidden" name="target" value="03M087">.*?name="code" value="M087">\s*<input type="hidden" name="slug" value="ps-087-william-sherman">#s', $html);
        // a capital project by its spine key (one with none is not offered) and a facility with its point and lot (2026-12-03)
        $this->assertMatchesRegularExpression('#name="kind" value="capital_project">\s*<input type="hidden" name="target" value="841\|HBX1086">#', $html);
        $this->assertStringNotContainsString('Old Bridge Study', $html);
        $this->assertMatchesRegularExpression('#name="kind" value="facility">\s*<input type="hidden" name="target" value="fb34a2830552addb2321b94e0eb9d385">.*?name="lat" value="40.69">\s*<input type="hidden" name="lng" value="-73.98">\s*<input type="hidden" name="bbl" value="3001867502">#s', $html);
        $this->assertStringContainsString('Bridge Street Library', $html, 'a facility named as its page names it');
        $this->assertStringContainsString('>Civil Engineer<', $html, 'a title reads as its follow will be named, not in capitals');
        $this->assertSame('Police Officer (Recurring Night Shift)', \App\Custom\TitleName::readable('POLICE OFFICER (RECURRING NIGHT SHIFT)'));
        $this->assertSame("Supervisor's Helper (EMS) II", \App\Custom\TitleName::readable("SUPERVISOR'S HELPER (EMS) II"));
        $this->assertSame('Computer Specialist (Software)', \App\Custom\TitleName::readable('Computer Specialist (Software)'));
        $this->assertStringContainsString('Alert me to new City solicitations about', $html);
        $this->assertContains('/get/search/suggest', array_map(fn ($u) => parse_url($u, PHP_URL_PATH), $this->uris()));
        // following from here comes back here
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['label' => 'Bridge Inspection Services']]]);
        $this->post('/follow', ['kind' => 'contract', 'target' => 'CT1-856-20261234567', 'back' => 'following'])
            ->assertRedirect(route('my.following') . '#following-list')->assertSessionHas('follow_ok', 'You follow Bridge Inspection Services. Change how you hear, or stop, below.');
        $this->post('/follow', ['kind' => 'search', 'q' => 'snow removal', 'back' => 'following'])->assertRedirect(route('my.following') . '#following-list');
        $body = array_values(array_filter(array_map(fn ($l) => json_decode($l, true), array_filter(explode("\n", (string) file_get_contents($this->log)))),
            fn ($c) => $c['uri'] === '/follows/mine' && ($c['method'] ?? '') === 'POST'));
        $this->assertSame(['q' => 'snow removal'], end($body)['body']['params']);
    }

    public function test_follow_something_new_offers_council_bills_and_committees(): void
    {
        $council = ['bills' => [['file' => 'Int 0994-2024', 'name' => 'Tenant notices of building work.', 'status' => 'Committee',
            'committee' => 'Committee on Housing and Buildings', 'url' => 'https://intro.nyc/0994-2024']],
            'committees' => [['name' => 'Committee on Housing and Buildings', 'bills' => 412]],
            'members' => [['slug' => 'pierina-ana-sanchez', 'name' => 'Pierina Ana Sanchez', 'committees' => 1]]];
        $this->api(['/follows/mine' => self::FOLLOWS, '/get/search/suggest' => ['suggestions' => []], '/oce/follows/council-find' => $council]);
        $html = $this->as('Pat', [])->get('/my/following?find=housing')->assertOk()->getContent();
        $this->assertStringContainsString('name="kind" value="council_bill"', $html);
        $this->assertStringContainsString('name="target" value="Int 0994-2024"', $html);
        $this->assertStringContainsString('name="kind" value="council_committee"', $html);
        $this->assertStringContainsString('Council committee · 412 bills', $html);
        $this->assertStringContainsString('name="kind" value="council_member"', $html);
        $this->assertStringContainsString('name="target" value="pierina-ana-sanchez"', $html);
        $this->assertStringContainsString('Council Member Pierina Ana Sanchez', $html);
        $this->assertStringContainsString('Council member · 1 committee', $html);
        $this->assertStringContainsString('Int 0994-2024: Tenant notices of building work.', $html);
        // The words themselves, as a Council topic and a City Record search (Following plan §7), each carrying them.
        $this->assertStringContainsString('name="kind" value="council_topic"', $html);
        $this->assertStringContainsString('name="kind" value="notices"', $html);
        $this->assertStringContainsString('name="q" value="housing"', $html);
        $this->assertStringContainsString('Council bills about &quot;housing&quot;', $html);
        // A bill number alone is no topic.
        $html = $this->as('Pat', [])->get('/my/following?find=' . rawurlencode('Int 994-2024'))->assertOk()->getContent();
        $this->assertStringNotContainsString('value="council_topic"', $html);
    }

    public function test_the_following_page_says_when_the_search_cannot_be_read(): void
    {
        $this->api(['/follows/mine' => self::FOLLOWS], 200);
        $this->as('Pat', [])->get('/my/following?find=civil')->assertOk()->assertSee('The search could not be read just now.');
    }

    public function test_the_dashboard_is_its_own_icon_left_of_chat_and_folds_from_the_menu(): void
    {
        // Owner, 2026-11-09: the Dashboard moved out of the account menu to its own app-bar icon,
        // left of Chat, badged with the updates not seen; on a phone it folds back into the menu.
        $me = ['id' => 1, 'name' => 'Pat', 'email' => 'p@example.org', 'roles' => [], 'grants' => [], 'approved' => false];
        $dash = ['key' => 'dashboard', 'label' => 'Dashboard', 'href' => route('my.dashboard'), 'icon' => 'speedometer2', 'children' => [], 'count' => 3, 'unit' => null];
        $chat = ['key' => 'chat', 'label' => 'Chat', 'href' => '/ask', 'icon' => 'chat-dots', 'children' => [], 'count' => null, 'unit' => null];
        $bar = ['dashboard' => $dash, 'chat' => $chat, 'moderation' => null, 'admin' => null, 'projects' => 0, 'unseen' => 3];
        $html = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" :bar="$bar" />', ['me' => $me, 'bar' => $bar]);
        $this->assertMatchesRegularExpression('#class="db-appbar-account-row db-appbar-account-fold"[^>]*>\s*<span>Feed</span>#', $html);
        $classic = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" />', ['me' => $me]);
        $this->assertMatchesRegularExpression('#class="db-appbar-account-row"[^>]*>\s*<span>Feed</span>#', $classic,
            'the classic header has no app bar icon: its menu keeps the row');
    }

    public function test_the_app_bar_shows_the_dashboard_icon_before_chat_with_the_unseen_count(): void
    {
        config(['ask.enabled' => true]);
        $this->api(['/follows/mine/updates' => self::UPDATES, '/follows/mine' => self::FOLLOWS, '/follows/mine/unseen' => ['unseen' => 4]]);
        $html = $this->as('Pat', [])->get('/my/following')->assertOk()->getContent();
        $tools = substr($html, strpos($html, 'class="db-appbar-tools"'));
        $dash = strpos($tools, 'href="' . route('my.dashboard') . '" class="db-appbar-tool');
        $chat = strpos($tools, 'aria-label="Chat"');
        $this->assertNotFalse($dash, 'no Dashboard icon in the app bar');
        $this->assertNotFalse($chat, 'non-vacuity: Chat is in the bar');
        $this->assertLessThan($chat, $dash, 'Dashboard sits left of Chat');
        $this->assertStringContainsString('aria-label="Feed: 4 new updates"', $tools);
    }

    public function test_the_account_menu_counts_unseen_updates_and_dots_the_avatar(): void
    {
        $html = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" :bar="$bar" />',
            ['me' => ['id' => 1, 'name' => 'Pat', 'email' => 'p@example.org', 'roles' => [], 'grants' => [], 'approved' => false], 'bar' => ['projects' => 0, 'unseen' => 3]]);
        $this->assertStringContainsString('db-appbar-avatar-dot', $html);
        $this->assertMatchesRegularExpression('#<span>Feed</span>\s*<span class="db-appbar-tool-count"[^>]*>3<#', $html);
        $none = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" :bar="$bar" />',
            ['me' => ['id' => 1, 'name' => 'Pat', 'email' => 'p@example.org', 'roles' => [], 'grants' => [], 'approved' => false], 'bar' => ['projects' => 0, 'unseen' => null]]);
        $this->assertStringNotContainsString('db-appbar-avatar-dot', $none, 'a count that could not be read shows nothing');
    }

    public function test_a_reviewer_sees_welcome_projects_do_next_and_activity_in_that_order(): void
    {
        $this->api(['/review/dashboard' => $this->payload(), '/review/queues' => self::QUEUES,
                    '/admin/vendor-hq' => ['counts' => ['queue' => 31]]]);
        $page = $this->as('Ada', ['admin'])->get('/my')->assertOk();
        $page->assertSeeInOrder(['Your feed', 'Welcome back, Ada', 'Your projects', 'Digital Services', 'Manager',
                'Opportunities', '1,292 entries',
                'Open-source and AI-coding assessments', '12 to judge', 'Tech Vendor HQ map', '31 to confirm',
                'To moderate', '3 waiting',
                'Databook Ops', 'Program names', '4 to classify', 'To moderate', 'Nothing waiting',
                'Do next', 'Your contributions', '14 published · 2 waiting for review · 1 not accepted', 'All your contributions'])
            // the standing pill: a Manager is purple
            ->assertSee('db-badge db-badge-reviewed">Manager', false)
            ->assertSee('href="' . route('my.contributions') . '"', false)
            // nothing else (owner): the old sections are gone from /my
            ->assertDontSee('Admin to-dos')->assertDontSee('Your record')->assertDontSee('Across Databook')
            ->assertDontSee('Your answers waiting for a moderator')->assertDontSee('db-page-lead', false);
        // a done task with nothing waiting is hidden (its name still captions activity)
        $page->assertDontSee('href="' . route('review.queue', ['queue' => 'org-matching']) . '"', false)
            ->assertDontSee('0 to confirm');
        // Start goes to the queue's first item; Open to the project page
        $page->assertSee('href="' . route('review.item', ['queue' => 'program-names', 'item' => 'p1']) . '"', false)
            ->assertSee('href="' . route('my.project', ['project' => 'digital-services']) . '"', false);
        $this->assertNotContains('/review/community', $this->uris(), 'the site-wide band is gone');
    }

    public function test_due_dates_count_in_new_york_time_not_utc(): void
    {
        // 02:00 UTC on Oct 10 is 10 pm Oct 9 in New York: a solicitation due Oct 9
        // is due TODAY there (UTC's date made it "due in -1 days").
        \Illuminate\Support\Carbon::setTestNow(\Illuminate\Support\Carbon::parse('2026-10-10 02:00:00', 'UTC'));
        try {
            $p = $this->payload();
            $p['do_next'][0]['deadline'] = '2026-10-09';
            $p['do_next'][1]['deadline'] = '2026-10-10';
            $p['do_next'][1]['deadline_kind'] = 'due';
            $this->api(['/review/dashboard' => $p, '/review/queues' => self::QUEUES]);
            $this->as('Val', ['volunteer'])->get('/my')->assertOk()
                ->assertSeeInOrder(['Opportunities · due today', 'Opportunities · due tomorrow'], false);
        } finally {
            \Illuminate\Support\Carbon::setTestNow();
        }
    }

    public function test_do_next_rows_link_their_item_and_say_the_deadline(): void
    {
        $this->api(['/review/dashboard' => $this->payload(), '/review/queues' => self::QUEUES]);
        $html = $this->as('Val', ['volunteer'])->get('/my')->assertOk()
            ->assertSeeInOrder(['Do next', '&lt;i&gt;Cloud&lt;/i&gt; hosting', 'Opportunities · due in 4 days', 'Research',
                'Microsoft licences', 'Opportunities · ends December 31, 2026 · planning window', 'Research',
                'Fair Fares', 'Program names', 'Answer'], false)
            ->assertSee('href="' . route('review.opportunity', ['kind' => 'upcoming', 'id' => 'E0001234']) . '"', false)
            ->assertSee('href="' . route('review.opportunity', ['kind' => 'renewal', 'id' => 'CT1-858-20231234567']) . '"', false)
            ->getContent();
        $this->assertStringNotContainsString('<i>Cloud</i>', $html, 'titles are escaped');
    }

    public function test_do_next_shows_three_at_most_and_only_tasks_open_to_the_person(): void
    {
        $more = $this->payload()['do_next'];
        // a fourth, and one on a queue this volunteer does not work
        $more[] = ['kind' => 'opportunity', 'task' => 'opportunities', 'entry_kind' => 'renewal', 'id' => 'CT1-000-1',
                   'title' => 'A fourth', 'deadline' => '2027-01-01', 'deadline_kind' => 'ends', 'verb' => 'Research'];
        array_unshift($more, ['kind' => 'queue', 'task' => 'queue:secret-queue', 'queue' => 'secret-queue', 'id' => 'x',
                              'title' => 'Not yours', 'deadline' => null, 'deadline_kind' => null, 'verb' => 'Decide']);
        $this->api(['/review/dashboard' => $this->payload(['do_next' => $more]), '/review/queues' => self::QUEUES]);
        $this->as('Val', ['volunteer'])->get('/my')->assertOk()
            ->assertDontSee('Not yours')->assertSee('Fair Fares')->assertDontSee('A fourth');
        // the api ranks by deadline and caps (test_my_dashboard.py); the app keeps its order
    }

    public function test_a_site_task_assigned_to_the_person_is_in_do_next_and_counted_in_your_work(): void
    {
        // docs/SITE-TASKS-PLAN.md PR 4: the api applies each site's read rule
        // (routers/site_tasks.assigned_to); the app links the item and counts the project's row.
        $doNext = [['kind' => 'site_task', 'task' => 'site-tasks:digital-services', 'project' => 'digital-services', 'id' => 7,
                    'title' => 'T7 <b>Ask</b> DCAS', 'status' => 'In Progress', 'deadline' => null, 'deadline_kind' => null, 'verb' => 'Open'],
                   ['kind' => 'site_task', 'task' => 'site-tasks:digital-services', 'project' => '../evil', 'id' => 8,
                    'title' => 'Bad project', 'deadline' => null, 'deadline_kind' => null, 'verb' => 'Open']];
        $this->api(['/review/dashboard' => $this->payload(['do_next' => $doNext]), '/review/queues' => self::QUEUES,
                    '/project-sites/_tasks/mine' => ['projects' => ['digital-services' => ['count' => 2, 'tasks' => []]]]]);
        $html = $this->as('Val', [['volunteer', 'project:digital-services']])->get('/my')->assertOk()
            ->assertSeeInOrder(['Do next', 'T7 &lt;b&gt;Ask&lt;/b&gt; DCAS', 'Site tasks assigned to you · In Progress', 'Open'], false)
            ->assertSee('href="' . route('project-site.task', ['project' => 'digital-services', 'number' => 7]) . '"', false)
            ->assertDontSee('Bad project')
            ->getContent();
        $this->assertStringContainsString(route('project-site.tasks', ['project' => 'digital-services', 'mine' => 1]), $html,
            "the project's row links the site's tasks, filtered to theirs");
    }

    public function test_a_volunteer_sees_no_vendor_hq_and_no_moderation(): void
    {
        $p = $this->payload();
        $p['projects'] = ['digital-services' => ['standing' => 'access', 'moderates' => false, 'moderation' => null],
                          'ops' => ['standing' => 'access', 'moderates' => false, 'moderation' => null]];
        $this->api(['/review/dashboard' => $p, '/review/queues' => ['queues' => [
            ['queue' => 'program-names', 'kind' => 'data', 'awaiting' => 4]]]]);
        $this->as('Val', ['volunteer'])->get('/my')->assertOk()
            ->assertSee('db-badge db-badge-neutral">Member', false)
            ->assertDontSee('Tech Vendor HQ map')->assertDontSee('To moderate')
            ->assertDontSee('License replacements');    // folded into the assessments task (step 6)
    }

    public function test_a_project_reviewer_sees_vendor_hq_in_their_project_only(): void
    {
        // #708: a reviewer for Digital Services works its Vendor HQ map.
        $p = $this->payload();
        $p['projects']['ops'] = ['standing' => 'access', 'moderates' => false, 'moderation' => null];
        $this->api(['/review/dashboard' => $p, '/review/queues' => self::QUEUES,
                    '/admin/vendor-hq' => ['counts' => ['queue' => 31]]]);
        $this->as('Rae', ['volunteer', ['reviewer', 'project:digital-services']])->get('/my')->assertOk()
            ->assertSeeInOrder(['Digital Services', 'Manager', 'Tech Vendor HQ map', '31 to confirm', 'To moderate',
                'Databook Ops', 'Member', 'Program names', 'Do next']);
    }

    public function test_a_new_volunteer_is_offered_each_projects_first_task(): void
    {
        $this->api(['/review/dashboard' => $this->payload(['activity' => []]), '/review/queues' => self::QUEUES]);
        $this->as('Nia', ['volunteer'])->get('/my')->assertOk()
            ->assertSeeInOrder(['Welcome back, Nia', 'Pick a project to start. A reviewer checks what you send before it is published.',
                'Digital Services', 'Opportunities', '1,292 entries', 'Start',
                'Databook Ops', 'Program names', '4 to classify', 'Start'], false)
            ->assertDontSee('Research what the City is about to buy or renew in technology')
            ->assertSee('href="' . route('review.opportunities') . '"', false)
            ->assertSee('href="' . route('review.item', ['queue' => 'program-names', 'item' => 'p1']) . '"', false)
            ->assertDontSee('<h2 class="db-my-section">Your projects</h2>', false)->assertDontSee('Do next')->assertDontSee('Recent activity')
            ->assertDontSee('Renewal review')->assertDontSee('Upcoming solicitations');
    }

    public function test_an_api_failure_degrades_quietly(): void
    {
        $this->api([], 500);
        $this->as('Val', ['volunteer'])->get('/my')->assertOk()
            ->assertSee('Some of your numbers could not be loaded just now.')
            ->assertSee('Your projects')->assertSee('Opportunities')     // the menu's projects still list
            ->assertDontSee('Do next')->assertDontSee('Recent activity')->assertDontSee(' 0 ');
    }

    public function test_an_empty_or_partial_payload_degrades_quietly(): void
    {
        // a 200 that is not a dashboard (CI's empty stack can answer {})
        $this->api(['/review/dashboard' => [], '/review/queues' => self::QUEUES]);
        $this->as('Val', ['volunteer'])->get('/my')->assertOk()->assertSee('Some of your numbers could not be loaded just now.');
    }

    public function test_a_part_the_api_could_not_read_shows_no_count_never_zero(): void
    {
        $p = $this->payload(['tasks' => ['opportunities' => null], 'do_next' => [], 'projects' => []]);
        $this->api(['/review/dashboard' => $p, '/review/queues' => self::QUEUES]);
        $this->as('Vic', ['volunteer'])->get('/my')->assertOk()
            ->assertSee('Opportunities')->assertDontSee('0 entries')->assertDontSee('Do next');
    }

    public function test_the_admin_home_holds_the_admin_to_dos(): void
    {
        $new = DB::connection('accounts')->table('person')->insertGetId(['email' => 'new@example.org', 'display_name' => 'New', 'created_at' => now()]);
        DB::connection('accounts')->table('ai_request')->insert(['person_id' => $new, 'reason' => 'research', 'requested_at' => now()]);
        $this->api(['/review/queues' => self::QUEUES, '/admin/vendor-hq' => ['counts' => ['queue' => 0]],
                    '/review/admin-todos' => ['open_checks' => 3, 'export' => [
                        ['queue' => 'org-matching', 'stages' => [['stage' => 'applied', 'label' => 'Applied live', 'count' => 5],
                                                                ['stage' => 'deployed', 'label' => 'Deployed', 'count' => 40]]],
                        ['queue' => 'program-names', 'stages' => null]]]]);
        $this->as('Ada', ['admin'])->get('/admin')->assertOk()
            ->assertSeeInOrder(['To do', '1 person waits for a decision', '3 spot checks to confirm',
                'Organization matching decisions: 5 applied live'])
            ->assertDontSee('40 deployed');
    }

    public function test_a_person_chooses_whether_their_name_is_shown(): void
    {
        $this->as('Val', ['volunteer']);
        $id = (int) DB::connection('accounts')->table('person')->where('email', 'val@example.org')->value('id');
        // The switch moved to About Me (owner, 2026-12-01; MyAboutTest): Account keeps one line linking to it.
        $this->get('/my/account')->assertOk()->assertSee('Public credit')
            ->assertSee('href="' . route('my.about') . '#public-credit"', false)
            ->assertDontSee('action="' . route('identity.credit') . '"', false);
        $this->post('/my/account/credit', ['public' => '1'])->assertRedirect('/my/about');
        $this->assertTrue((bool) DB::connection('accounts')->table('person')->where('id', $id)->value('public_attribution'));
        $this->post('/my/account/credit', [])->assertRedirect('/my/about');
        $this->assertFalse((bool) DB::connection('accounts')->table('person')->where('id', $id)->value('public_attribution'));
    }

    public function test_sign_in_lands_here_and_every_way_in_links_here(): void
    {
        $src = file_get_contents(app_path('Http/Controllers/Identity.php'));
        $this->assertStringContainsString("\$flow['return'] ?? '/my')", $src);
        $this->api(['/review/dashboard' => $this->payload(), '/review/queues' => self::QUEUES]);
        $this->as('Val', ['volunteer'])->get('/my/account')->assertOk()
            ->assertSee('href="http://localhost/my"', false);       // the sidebar's Dashboard link
    }
}
