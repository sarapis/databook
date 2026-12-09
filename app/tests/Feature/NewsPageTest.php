<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The News section (owner, 2026-12-07; App\Http\Controllers\News, App\Custom\NewsPage): the front page (/news)
 * replaced the Notices dashboard in the main menu, so it carries everything the dashboard showed (the City Record's
 * newest notices and events, their feeds, the chart, each notice type's list) beside the lead story, a column per
 * group whose heading opens All news with that group chosen, and this week's hearings and meetings, each day opening
 * the Calendar on it. All news, the Calendar, City Council and Community boards read the same payload
 * (/oce/city-news/all); My feed explains the Feed to a reader who is not signed in and sends a signed-in one to /my.
 * The api down, every page still renders and says what is missing.
 */
class NewsPageTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array']);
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
        $port = $this->startStubApi(['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $r, 'API_RECORDER_DELAY_MS' => '0']);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private const ITEM = ['title' => 'Mayor Announces Bike Lanes', 'url' => 'https://www.nyc.gov/x', 'date' => '2026-12-04', 'summary' => 'Word for word.',
        'publisher' => 'Office of the Mayor', 'org_name' => "Mayor's Office", 'org_id' => 170010002, 'group' => 'mayor',
        'source' => 'mayor', 'also' => ['New York City Department of Transportation'], 'kind' => 'release'];
    private const DA = ['title' => 'Your Weekly Update – December 4, 2026', 'url' => 'https://queensda.org/w', 'date' => '2026-12-04', 'summary' => null,
        'publisher' => "Queens District Attorney's Office", 'org_name' => 'District Attorney - Queens', 'org_id' => 170010904, 'group' => 'das',
        'source' => 'queensda', 'also' => [], 'kind' => 'digest'];
    private const HEARING = ['kind' => 'council', 'date' => '2026-12-10', 'time' => '10:00 am', 'title' => 'Youth Workforce Development',
        'who' => 'Joint hearing: Children and Youth; Civil Service and Labor', 'committees' => ['Children and Youth', 'Civil Service and Labor'],
        'bodies' => ['Committee on Children and Youth', 'Committee on Civil Service and Labor'], 'borough' => null, 'joint' => true,
        'deferred' => false, 'cancelled' => false, 'url' => 'https://legistar.council.nyc.gov/e/1', 'also' => []];
    private const MEETING = ['kind' => 'board', 'date' => '2026-12-08', 'time' => '6:30 pm', 'title' => 'Full Board',
        'who' => 'Manhattan Community Board 2', 'committees' => [], 'bodies' => [], 'borough' => 'Manhattan', 'joint' => false,
        'deferred' => false, 'cancelled' => false, 'url' => 'https://cb.example/full-board', 'also' => [], 'org_id' => 170010342];

    private static function city(): array
    {
        return ['today' => '2026-12-07', 'days' => 30, 'meeting_days' => 14, 'newsrooms' => 41,
            'groups' => [['key' => 'mayor', 'label' => 'Mayor', 'count' => 1], ['key' => 'das', 'label' => 'District Attorneys', 'count' => 1]],
            'kinds' => [['key' => 'release', 'label' => 'Releases', 'count' => 1], ['key' => 'statement', 'label' => 'Statements', 'count' => 0],
                        ['key' => 'testimony', 'label' => 'Testimony at hearings', 'count' => 0], ['key' => 'digest', 'label' => 'Digests and newsletters', 'count' => 1]],
            'items' => [self::ITEM, self::DA],
            'meetings' => [['title' => 'Full Board', 'time' => '6:30 pm', 'cancelled' => false, 'url' => 'https://cb.example/full-board',
                'date' => '2026-12-08', 'board' => 'Manhattan Community Board 2', 'board_name' => 'Manhattan Community Board # 2', 'org_id' => 170010342]],
            'front' => ['lead_days' => 4, 'lead' => self::ITEM, 'top' => [], 'columns' => ['mayor' => [self::ITEM], 'das' => []]],
            'calendar' => ['days' => 14, 'items' => [self::MEETING, self::HEARING],
                'counts' => ['council' => ['listings' => 2, 'hearings' => 1, 'deferred' => 0],
                             'city_record' => ['notices' => 0, 'council_dropped' => 0, 'merged' => 0, 'not_events' => 0],
                             'boards' => 1, 'per_day' => ['2026-12-08' => 1, '2026-12-10' => 1]]]];
    }

    private const NOTICE = ['RequestID' => '20261204001', 'SectionName' => 'Public Hearings', 'StartDate' => '12/04/2026',
        'EventDate' => '12/10/2026', 'TypeOfNoticeDescription' => 'Notice of Public Hearing', 'ShortTitle' => 'Zoning hearing',
        'wegov-org-name' => 'Department of City Planning'];

    public function test_the_front_page_leads_and_links_each_group_and_day_and_keeps_everything_notices_showed(): void
    {
        $this->api(['/oce/city-news/all' => self::city(), '/get/notices/frontnews' => ['rows' => [self::NOTICE]],
            '/get/notices/frontevents' => ['rows' => [self::NOTICE]], '/get/notices/last30daysstats' => ['rows' => []]]);
        $page = $this->get('/news')->assertOk();
        $page->assertSee('Mayor Announces Bike Lanes')->assertSee('also posted by New York City Department of Transportation')
            ->assertSee('/o/170010002-mayors-office/news', false)
            // each group's heading opens All news with that group chosen; each day opens the Calendar on it
            ->assertSee(route('news.all', ['group' => 'mayor']), false)->assertSee(route('news.all', ['group' => 'das']), false)
            ->assertSee(route('news.calendar', ['day' => '2026-12-08']), false)
            ->assertSee('Youth Workforce Development')->assertSee('1 Council hearings (2 committee listings, joint hearings shown once)', false)
            ->assertDontSee('In the data');                                            // no data-week payload: no band, never zeros
        // the Notices dashboard's content: its notices and events, feeds, chart, and every notice type's list
        $page->assertSee('https://a856-cityrecord.nyc.gov/RequestDetail/20261204001', false)->assertSee('Zoning hearing')
            ->assertSee(route('noticesRSSNews'), false)->assertSee(route('noticesIcalEvents'), false)
            ->assertSee('id="noticesChart"', false);
        foreach ((new \App\Custom\CROLDatasets())->list as $sect => $_)
            $page->assertSee(route('noticesSection', ['section' => $sect]), false);
        // the one menu: News with its views, the City Record's lists under Notices
        foreach (['news', 'news.all', 'news.calendar', 'news.council', 'news.boards', 'news.myfeed'] as $r)
            $page->assertSee('href="' . route($r) . '"', false);
    }

    public function test_in_the_data_shows_committed_money_and_a_masters_registered_amount_apart(): void
    {
        $week = ['from' => '2026-12-01', 'to' => '2026-12-07', 'days' => 7,
            'contracts' => ['committed_count' => 48, 'committed' => 61000000, 'committed_agencies' => 20, 'masters' => 3,
                            'masters_registered_amount' => 900000000, 'amended' => 12, 'largest' => []],
            'lists' => ['established' => 2, 'names' => 1204, 'largest' => [['title' => 'College Aide', 'title_code' => '10209', 'exam_no' => '5014', 'names' => 1204, 'established' => '2026-12-06']]],
            'exams' => ['open' => 9, 'closing_first' => []], 'bills' => ['introduced' => 5, 'newest' => [['file' => 'Int 1221-2026', 'name' => 'Job training', 'introduced' => '2026-12-03']]]];
        $this->api(['/oce/city-news/all' => self::city(), '/oce/city-news/data-week' => $week]);
        $this->get('/news')->assertOk()->assertSee('In the data')
            ->assertSee('registered, $61.0M committed, by 20 agencies; 3 master agreements registered for $900.0M; 12 amended', false)
            ->assertSee('the largest College Aide')->assertSee('newest Int 1221-2026')
            ->assertSee(route('procurement.contracts'), false);
    }

    public function test_all_news_filters_by_group_newsroom_and_kind_in_the_address(): void
    {
        $this->api(['/oce/city-news/all' => self::city()]);
        $this->get('/news/all')->assertOk()->assertSee('Mayor Announces Bike Lanes')->assertSee('Your Weekly Update');
        $this->get('/news/all?group=das')->assertOk()->assertDontSee('Mayor Announces Bike Lanes')->assertSee('Your Weekly Update')
            ->assertSee('Staten Island District Attorney: its news page lists newspaper clippings', false)   // what this group is missing
            ->assertSee('aria-pressed="true"', false);
        $this->get('/news/all?kind=digest')->assertOk()->assertDontSee('Mayor Announces Bike Lanes')->assertSee('Your Weekly Update');
        $this->get('/news/all?newsroom=170010002')->assertOk()->assertSee('Mayor Announces Bike Lanes')->assertDontSee('Your Weekly Update');
        $this->get('/news/all?group=nonsense&kind=x')->assertOk()->assertSee('Mayor Announces Bike Lanes')->assertSee('Your Weekly Update');
        // signed out, Following is offered (to My feed) and never applied
        $this->get('/news/all?following=1')->assertOk()->assertSee('Mayor Announces Bike Lanes')->assertSee(route('news.myfeed'), false);
    }

    public function test_the_calendar_opens_on_a_day_and_narrows_by_kind_and_borough(): void
    {
        $this->api(['/oce/city-news/all' => self::city()]);
        $this->get('/news/calendar')->assertOk()->assertSee('Full Board')->assertSee('Youth Workforce Development')
            ->assertSee('Joint hearing: Children and Youth; Civil Service and Labor');
        $this->get('/news/calendar?day=2026-12-10')->assertOk()->assertDontSee('Full Board')->assertSee('Youth Workforce Development');
        $this->get('/news/calendar?kind=board')->assertOk()->assertSee('Full Board')->assertDontSee('Youth Workforce Development');
        // a borough narrows boards only: a Council hearing is citywide
        $this->get('/news/calendar?borough=Queens')->assertOk()->assertDontSee('Full Board')->assertSee('Youth Workforce Development');
    }

    public function test_a_calendar_part_the_api_could_not_read_is_said_never_shown_as_an_empty_day(): void
    {
        $city = self::city();
        $this->api(['/oce/city-news/all' => $city]);
        foreach (['/news', '/news/calendar', '/news/council'] as $u)              // read in full: no note
            $this->get($u)->assertOk()->assertDontSee('could not be read just now');
        $city['calendar']['unavailable'] = ['council'];
        $city['calendar']['items'] = [self::MEETING];
        Cache::flush();
        $this->api(['/oce/city-news/all' => $city]);
        foreach (['/news', '/news/calendar', '/news/council'] as $u)
            $this->get($u)->assertOk()->assertSee('City Council hearings could not be read just now')->assertDontSee('City Record hearings could not');
        $city['calendar']['unavailable'] = ['city-record'];
        Cache::flush();
        $this->api(['/oce/city-news/all' => $city]);
        $this->get('/news/calendar')->assertOk()->assertSee('City Record hearings could not be read just now');
        $this->get('/news/council')->assertOk()->assertDontSee('could not be read just now');   // the Council page shows no City Record part
    }

    public function test_council_and_boards_are_news_views_of_the_same_payload(): void
    {
        $this->api(['/oce/city-news/all' => self::city()]);
        $this->get('/news/council')->assertOk()->assertSee('Youth Workforce Development')->assertSee(route('council'), false)
            ->assertDontSee('Full Board')->assertSee('briefly unavailable');            // no data-week: the bills say so
        $this->get('/news/boards')->assertOk()->assertSee('Manhattan Community Board 2')->assertSee('Full Board')
            ->assertSee('/o/170010342-manhattan-community-board-2/news', false)->assertDontSee('Youth Workforce Development');
        $this->get('/news/boards?borough=Bronx')->assertOk()->assertDontSee('https://cb.example/full-board', false);
    }

    public function test_my_feed_explains_the_feed_and_offers_an_account_signed_out(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        $this->get('/news/my-feed')->assertOk()->assertSee('Create your free account')
            ->assertSee(route('identity.signup', ['return' => '/my/welcome']), false)
            ->assertSee(route('identity.signin', ['return' => '/my']), false);
    }

    public function test_signed_in_my_feed_is_their_feed_and_following_narrows_news_to_what_they_follow(): void
    {
        config(['identity.enabled' => true, 'identity.issuer' => 'https://accounts.example.test/application/o/databook/',
                'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        // Every migration the sign-in reads (grants' scope and roles among them): on Postgres a missing column fails
        // the identity lookup CLOSED and the reader is signed out, which sqlite never showed.
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php',
                  '2026_11_06_000000_only_admins_sign_in_strongly.php', '2026_11_01_000000_project_admin_role.php',
                  '2026_11_24_000000_access_model_roles.php', '2026_11_13_000000_create_view_as_log.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => 'reader@example.org', 'display_name' => 'Reader', 'created_at' => now()]);
        $this->withSession(['identity' => ['person_id' => $id, 'access_token' => 'token-of-reader', 'access_expires_at' => time() + 3600]]);
        $this->api(['/oce/city-news/all' => self::city(), '/follows/mine' => ['follows' => [
            ['kind' => 'org', 'target' => '170010342'], ['kind' => 'council_committee', 'target' => 'Committee on Children and Youth']]]]);

        $this->get('/news/my-feed')->assertRedirect('/my');
        $this->get('/news/all?following=1')->assertOk()->assertSee('Nothing from what you follow')   // they follow no newsroom
            ->assertDontSee('Mayor Announces Bike Lanes')->assertHeader('Cache-Control', 'no-store, private');
        $this->get('/news/calendar?following=1')->assertOk()->assertSee('Full Board')                 // a board they follow
            ->assertSee('Youth Workforce Development');                                               // a committee they follow
        $this->get('/news')->assertOk()->assertSee('From what you follow: 0 releases this week, 2 hearings and meetings ahead.', false);
    }

    public function test_the_api_down_the_city_record_part_still_renders(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        $this->get('/news')->assertOk()->assertSee('briefly unavailable')->assertSee('City Record notices')
            ->assertSee(route('noticesSection', ['section' => 'public-hearings']), false);
        foreach (['/news/all', '/news/calendar', '/news/council', '/news/boards'] as $u)
            $this->get($u)->assertOk()->assertSee('briefly unavailable');
    }

    public function test_notices_moved_to_news_and_its_lists_stay(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        $this->get('/notices')->assertStatus(301)->assertRedirect(route('news'));
        $this->get('/notices/public-hearings')->assertOk()
            ->assertSee('<title>Public Hearings · Notices · News · Databook NYC</title>', false);   // a page of News › Notices (2026-12-08)
    }
}
