<?php

namespace Tests\Feature;

use App\Custom\SiteNav;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The ONE left menu (docs/ONE-MENU-PLAN.md §2; App\Custom\SiteNav::menu) is the SAME for
 * every viewer (owner, 2026-11-04; labels and order 2026-11-13): City Government · Projects (each public site) · Maps · About. What depends
 * on who you are is top right (SiteNav::bar): Chat, Moderation and Admin in the app bar, your
 * dashboard, your projects and Data health in the account menu, and a member's Your work in
 * the project site's band.
 */
class OneMenuTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private $server;
    private string $routes = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.issuer' => 'https://accounts.test/', 'cache.default' => 'array',
                'ask.enabled' => true, 'site.shell' => 'off',
                'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        (new \ReflectionProperty(\App\Custom\WorkspaceNav::class, 'sitesMemo'))->setValue(null, []);
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php',
                  '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        $this->routes = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($this->routes, json_encode([
            // the public list never names a private site (WorkspaceNav::projectSites)
            '/project-sites' => ['projects' => [
                ['project' => 'digital-services', 'name' => 'Digital Services', 'tagline' => 'How the City buys technology'],
                ['project' => 'civil-service-reform', 'name' => 'Civil Service Reform', 'tagline' => 'Hiring'],
                ['project' => 'ops', 'name' => 'Databook Ops', 'tagline' => 'Ops']]],
            // read as a member: the private site's manifest
            '/project-sites/secret-site' => ['manifest' => ['docs' => [], 'project' => ['name' => 'Secret site', 'tagline' => '']]],
            '/review/queues' => ['queues' => []],
            '/admin/vendor-hq' => ['counts' => ['queue' => 0], 'queue' => []],
        ]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => '/dev/null', 'API_RECORDER_ROUTES' => $this->routes]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        if ($this->routes && file_exists($this->routes))
            unlink($this->routes);
        parent::tearDown();
    }

    private static int $ids = 100;

    /** A signed-in person as LoadIdentity gives them: [role, scope] grants. */
    private static function me(array $grants): array
    {
        return ['id' => ++self::$ids, 'name' => 'P', 'email' => 'p@example.org',
                'roles' => array_values(array_unique(array_column($grants, 0))),
                'grants' => array_map(fn ($g) => ['role' => $g[0], 'scope' => $g[1]], $grants)];
    }

    private static function item(array $items, string $key): ?array
    {
        foreach ($items as $i) {
            if ($i['key'] === $key)
                return $i;
            $hit = self::item($i['children'] ?? [], $key);
            if ($hit)
                return $hit;
        }
        return null;
    }

    private static function labels(?array $items): array
    {
        return array_column($items ?? [], 'label');
    }

    /** Every kind of viewer the menu could once tell apart. */
    private function viewers(): array
    {
        $admin = self::me([['admin', null]]);
        DB::connection('accounts')->table('person')->insert(['id' => $admin['id'], 'email' => 'adm' . $admin['id'] . '@example.org',
            'display_name' => 'A', 'created_at' => now()]);
        return ['signed out' => null, 'volunteer' => self::me([['volunteer', null]]),
                'member' => self::me([['volunteer', null], ['volunteer', 'project:civil-service-reform']]),
                'manager' => self::me([['reviewer', 'project:civil-service-reform']]),
                'private member' => self::me([['volunteer', 'project:secret-site']]),
                'reviewer' => self::me([['reviewer', null]]), 'admin' => $admin];
    }

    public function test_the_left_menu_is_the_same_for_every_viewer(): void
    {
        // Structural: the builder takes no person, so nothing in it can depend on one.
        $params = array_map(fn ($p) => $p->getName(), (new \ReflectionMethod(SiteNav::class, 'menu'))->getParameters());
        $this->assertSame(['siteFrame', 'active', 'quiet'], $params);
        $this->assertSame(['City Government', 'Projects', 'Maps', 'About'], self::labels(SiteNav::menu()['items']));
        // Rendered: the same rail, item for item, for each viewer, on a public page and a
        // Workspace page (Data health is signed-in only; /glossary is About's)
        config(['site.shell' => 'signed_in']);
        $rails = [];
        foreach ($this->viewers() as $who => $me) {
            if ($me !== null && !DB::connection('accounts')->table('person')->where('id', $me['id'])->exists())
                DB::connection('accounts')->table('person')->insert(['id' => $me['id'], 'email' => "p{$me['id']}@example.org",
                    'display_name' => 'P', 'created_at' => now()]);
            foreach ($me['grants'] ?? [] as $g)
                DB::connection('accounts')->table('grants')->insert(['person_id' => $me['id'], 'role' => $g['role'],
                    'scope' => $g['scope'], 'granted_at' => now()]);
            $req = $me === null ? $this : $this->withSession(['identity' => ['person_id' => $me['id'],
                'access_token' => "token-{$me['id']}", 'access_expires_at' => time() + 3600]]);
            $html = $req->get('/glossary')->assertOk()->getContent();
            if ($me === null) {
                $this->assertStringNotContainsString('id="wsRail"', $html, 'signed out keeps the classic header (next PR)');
                continue;
            }
            preg_match_all('#data-label="([^"]+)"#', self::withoutFolded(substr($html, strpos($html, 'id="wsRail"'),
                strpos($html, '</nav>', strpos($html, 'id="wsRail"')) - strpos($html, 'id="wsRail"')), true), $m);
            $rails[$who] = $m[1];
        }
        $this->assertCount(6, $rails);
        $first = reset($rails);
        // (a parent's toggle button carries its label too)
        $this->assertSame(['City Government', 'Projects', 'Maps', 'About'], array_values(array_unique(array_intersect($first, ['City Government', 'Projects', 'Maps', 'About', 'Dashboard', 'Chat', 'Moderation', 'Admin']))));
        foreach ($rails as $who => $labels)
            $this->assertSame($first, $labels, "$who sees a different left menu");
        foreach (['Dashboard', 'Chat', 'Moderation', 'Admin', 'Your work', 'Manage site', 'View site', 'Data health', 'Secret site'] as $gone)
            $this->assertNotContains($gone, $first, "$gone is top right now");
    }

    /**
     * Map (owner, 2026-11-12): signed in only "at this time". The left menu is drawn only for the
     * signed-in, so the item lives there; the classic header (signed out, or stepped back) never
     * lists it, /map sends a signed-out reader to sign in, and on /map the item lights.
     */
    public function test_map_is_a_top_item_for_the_signed_in_only(): void
    {
        $this->assertSame(route('map'), self::item(SiteNav::menu()['items'], 'map')['href']);
        foreach (['Map', 'Maps'] as $mapLabel)
            $this->assertNotContains($mapLabel, array_column(SiteNav::headerNav(), 0), 'the classic header never lists the map');
        $this->assertContains('Districts', array_column(SiteNav::headerNav(), 0), 'Districts stays as it is');
        $this->get('/maps')->assertRedirect();
        $this->assertStringContainsString('/sign-in', $this->get('/maps')->headers->get('Location'));
        $this->assertStringNotContainsString('href="' . route('map') . '"', $this->get('/glossary')->assertOk()->getContent(),
            'a signed-out page links no map');
        // /map was the address until 2026-11-18: an old link keeps its layers and focus, permanently
        $old = $this->get('/map?layers=cd,capital&focus=cd:101')->assertStatus(301)->headers->get('Location');
        $this->assertStringStartsWith(route('map') . '?', $old);
        $this->assertStringContainsString('layers=cd', $old);
        $this->assertStringContainsString('focus=cd', $old);
        $this->get('/map')->assertStatus(301)->assertRedirect(route('map'));
        \Illuminate\Support\Facades\Request::swap(\Illuminate\Http\Request::create('/maps'));
        $this->assertSame(['map'], SiteNav::menu()['trail']);
        $this->assertSame('Map', SiteNav::contentGroup());
    }

    public function test_signed_out_the_menu_lists_the_public_projects_and_opens_data_at_home(): void
    {
        $menu = SiteNav::menu();
        $projects = self::item($menu['items'], 'projects');
        // Ops is a project like every other, at /sites/ops (owner, 2026-10-30)
        $this->assertSame(['Digital Services', 'Civil Service Reform', 'Databook Ops'], self::labels($projects['children']));
        $this->assertSame(route('project-site', ['project' => 'ops']), self::item($menu['items'], 'site:ops')['href']);
        foreach ($projects['children'] as $p)
            $this->assertNull($p['children'], $p['label']);
        $this->assertNotContains('Data health', self::labels(self::item($menu['items'], 'about')['children']));
        $this->assertSame(['data'], $menu['trail'], 'the homepage opens Data (N11)');
        $this->assertCount(9, self::item($menu['items'], 'data')['children']);
        $this->assertNull(self::item($menu['items'], 'site:secret-site'), 'a private site is never in the shared menu');
    }

    public function test_the_bar_holds_chat_moderation_and_admin_by_the_same_rules(): void
    {
        $this->assertSame(['dashboard' => null, 'chat' => null, 'admin' => null, 'unseen' => null], SiteNav::bar(null));
        $v = SiteNav::bar(self::me([['volunteer', null]]));
        $this->assertSame(route('ask'), $v['chat']['href']);
        $this->assertNull($v['admin']);
        config(['ask.enabled' => false]);
        $this->assertNull(SiteNav::bar(self::me([['volunteer', null]]))['chat']);
        config(['ask.enabled' => true]);
        $admin = $this->viewers()['admin'];
        $a = SiteNav::bar($admin);
        $this->assertSame(route('admin.home'), $a['admin']['href']);
        // Shared artifacts is Improve Databook AI's (admins only) since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §1)
        // Administration is people and access, and every moderation queue (2026-11-24, docs/WORKSPACE-REGROUP-PLAN.md §3)
        $this->assertSame(['People', 'Access', 'View as', 'Moderation', 'Emails', 'Usage', 'Ask Databook tools'], self::labels($a['admin']['children']));
        $ai = \App\Custom\WorkspaceNav::project(\App\Custom\WorkspaceNav::build($admin), 'databook-ai');
        // Help stays Databook Ops' (owner, 2026-11-25: it covers the whole of Databook, not only the chat)
        $this->assertSame(['evals', 'shared-artifacts'], array_values(array_filter(array_column($ai['tasks'], 'key'),
            fn ($k) => !str_starts_with($k, 'moderation:'))));
        $this->assertNull($a['admin']['count'], 'Admin carries no badge');
        // No projects count (owner, 2026-11-09): "Your projects" left the account menu.
        $this->assertArrayNotHasKey('projects', $a);
        // A member's private site is among the projects the Dashboard's cards are built from.
        $member = self::me([['volunteer', 'project:secret-site']]);
        $slugs = array_column(\App\Custom\WorkspaceNav::hub(\App\Custom\WorkspaceNav::build($member), 'projects')['children'] ?? [], 'slug');
        $this->assertContains('secret-site', $slugs, 'a private site is listed for its member');
    }

    public function test_each_project_moderates_its_own_part_and_administration_lists_every_queue(): void
    {
        // Owner, 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §2): no Moderation section. Each
        // project's moderation queues are its Moderation task, counted from the api's
        // `by_project`; Administration's Moderation is every queue (admins).
        $routes = json_decode(file_get_contents($this->routes), true);
        $routes['/review/queues'] = ['queues' => [
            ['queue' => 'site-comments', 'kind' => 'moderation', 'awaiting' => 2, 'by_project' => ['ops' => 2]],
            ['queue' => 'page-reports', 'kind' => 'moderation', 'awaiting' => 9, 'by_project' => ['digital-services' => 4, 'ops' => 5]],
            ['queue' => 'contract-annotations', 'kind' => 'moderation', 'awaiting' => 0, 'by_project' => []],
            ['queue' => 'program-names', 'kind' => 'data', 'awaiting' => 40]]];
        file_put_contents($this->routes, json_encode($routes));
        $me = self::me([['reviewer', null]]);       // a legacy scope-less reviewer: every project's Manager
        $this->assertNull(SiteNav::bar($me)['moderation'] ?? null, 'no Moderation tool in the bar');
        $nav = \App\Custom\WorkspaceNav::build($me);
        $task = fn (string $slug, ?array $n = null) => array_values(array_filter(\App\Custom\WorkspaceNav::project($n ?? $nav, $slug)['tasks'] ?? [],
            fn ($t) => $t['key'] === "moderation:$slug"))[0] ?? null;
        $ds = $task('digital-services');
        $this->assertSame(4, $ds['count'], "Digital Services' part only");
        $this->assertSame(['Project comments', 'Reports of a problem', 'Contract notes', 'Opinions'], self::labels($ds['queues']));
        $this->assertSame(route('review.queue', ['queue' => 'page-reports', 'project' => 'digital-services']), $ds['queues'][1]['href']);
        $this->assertSame(7, $task('ops')['count']);
        $this->assertNotContains('Contract notes', self::labels($task('ops')['queues']), 'contract notes are never in Ops');
        // a reviewer is no admin: no sitewide list
        $this->assertNull(SiteNav::bar($me)['admin']);
        // one queue unread: no count on the projects it touches, never a guess
        $routes['/review/queues']['queues'][1]['awaiting'] = null;
        file_put_contents($this->routes, json_encode($routes));
        \Illuminate\Support\Facades\Cache::flush();
        $nav = \App\Custom\WorkspaceNav::build($me);
        $this->assertNull($task('digital-services', $nav)['count']);
        // Administration: every queue, unfiltered, with its split by project
        $routes['/review/queues']['queues'][1]['awaiting'] = 9;
        file_put_contents($this->routes, json_encode($routes));
        \Illuminate\Support\Facades\Cache::flush();
        $admin = $this->viewers()['admin'];
        $mod = array_values(array_filter(SiteNav::bar($admin)['admin']['children'], fn ($c) => $c['key'] === 'moderation'))[0];
        $this->assertSame(route('admin.moderation'), $mod['href']);
        $this->assertSame(11, $mod['count']);
        $all = \App\Custom\WorkspaceNav::links(\App\Custom\WorkspaceNav::build($admin))['moderation']['queues'];
        $this->assertSame(route('review.queue', ['queue' => 'page-reports']), $all[1]['href']);
        $this->assertSame('Digital Services 4 · Databook Ops 5', $all[1]['meta']);
        // a queue a task folds (Ask Databook feedback, admins only) is in the sitewide list too
        $routes['/review/queues']['queues'][] = ['queue' => 'ask-feedback', 'kind' => 'moderation', 'awaiting' => 5, 'by_project' => ['databook-ai' => 5]];
        file_put_contents($this->routes, json_encode($routes));
        \Illuminate\Support\Facades\Cache::flush();
        $nav = \App\Custom\WorkspaceNav::build($admin);
        $this->assertContains('queue:ask-feedback', array_column(\App\Custom\WorkspaceNav::links($nav)['moderation']['queues'], 'key'));
        $this->assertSame(16, \App\Custom\WorkspaceNav::links($nav)['moderation']['count']);
        $this->assertNotContains('queue:ask-feedback', array_column($task('databook-ai', $nav)['queues'], 'key'),
            'never in a project Moderation: it is its own task');
        $this->assertSame(5, array_column(\App\Custom\WorkspaceNav::project($nav, 'databook-ai')['tasks'], 'count', 'key')['ask-feedback']);
    }

    public function test_the_app_bar_orders_search_chat_moderation_admin_account(): void
    {
        $admin = $this->viewers()['admin'];
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.appbar :me="$me" />', ['me' => $admin]);
        $at = fn ($needle) => strpos($out, $needle);
        $order = [$at('class="db-appbar-search"'), $at('aria-label="Chat"'),
                  $at('data-tool="admin"'), $at('class="db-appbar-dd db-appbar-account"')];
        $this->assertFalse($at('data-tool="moderation"'), 'no Moderation tool since 2026-11-24');
        $this->assertNotContains(false, $order);
        $sorted = $order;
        sort($sorted);
        $this->assertSame($sorted, $order);
        $this->assertStringContainsString('<a href="' . route('admin.home') . '">Admin home</a>', $out);
        // the phone's folded copies, in the account menu
        foreach (['AI Chat', 'Administration'] as $label)
            $this->assertMatchesRegularExpression('#class="db-appbar-account-fold"[^>]*>' . $label . '</a>#', $out);
        // signed out: Search and Sign in only
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.appbar :me="$me" />', ['me' => null]);
        $this->assertStringNotContainsString('db-appbar-tools', $out);
        $this->assertStringContainsString('class="db-appbar-signin"', $out);
        // a volunteer: Chat only
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.appbar :me="$me" />', ['me' => self::me([['volunteer', null]])]);
        $this->assertStringContainsString('aria-label="Chat"', $out);
        $this->assertStringNotContainsString('data-tool=', $out);
    }

    public function test_a_workspace_page_marks_its_place_in_the_one_menu(): void
    {
        $this->assertSame(['projects', 'site:civil-service-reform'], SiteNav::menu(null, 'project:civil-service-reform')['trail']);
        $this->assertSame(['projects', 'site:civil-service-reform'], SiteNav::menu(null, 'civil-service-reform')['trail']);
        $this->assertSame(['projects', 'site:digital-services'], SiteNav::menu(null, 'opportunities')['trail'], 'a task lights its project');
        $this->assertSame(['about', 'glossary'], SiteNav::menu(null, 'glossary')['trail']);
        foreach (['dashboard', 'data-health', 'moderation', 'admin', 'people', 'chat', 'ai-tools', 'projects'] as $topRight)
            $this->assertSame([], SiteNav::menu(null, $topRight)['trail'], "$topRight is marked top right");
        // the account menu marks its own; the Workspace row marks its (owner, 2026-11-09)
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" active="notifications" />', ['me' => self::me([['volunteer', null]])]);
        $this->assertStringContainsString('href="' . route('my.notifications') . '" aria-current="page">Notification settings</a>', $out);
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.workspace-row section="contributions" />');
        $this->assertStringContainsString('href="' . route('my.contributions') . '" aria-current="page">Contributions</a>', $out);
    }

    public function test_every_parent_is_its_own_home_and_no_child_repeats_it(): void
    {
        // ONE rule (owner, 2026-10-29): Projects listed "All projects" and About "The Project",
        // their own pages again, so clicking either lit a child while Data lit itself.
        foreach (SiteNav::menu()['items'] as $parent)
            foreach ($parent['children'] ?? [] as $child) {
                // the ONE exception (owner, 2026-11-19): What's here is the default map and leads the Maps row,
                // so Maps opens it and its own item names it beside the other maps
                if ($parent['key'] === 'map' && $child['key'] === 'map.here')
                    continue;
                $this->assertNotSame($parent['href'], $child['href'], "{$parent['label']} › {$child['label']} repeats its parent's page");
            }
        // rendered, signed in: each parent's own page lights the parent
        config(['site.shell' => 'signed_in']);
        $id = DB::connection('accounts')->table('person')->insertGetId(['email' => 'w@example.org', 'display_name' => 'W', 'created_at' => now()]);
        DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => 'volunteer', 'granted_at' => now()]);
        $as = fn () => $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
        foreach (['/sites' => 'Projects', '/about' => 'About'] as $path => $label) {
            $html = $as()->get($path)->assertOk()->getContent();
            $this->assertStringContainsString('aria-current="page" data-label="' . $label . '"', $html, $path);
            $this->assertSame(1, substr_count($html, 'aria-current="page"'), "$path lights one item");
        }
    }

    /** The menu's trail with the request at $path (what a page's menu reads). */
    private function trailAt(string $path): array
    {
        $r = \Illuminate\Http\Request::create('http://localhost' . $path);
        $this->app->instance('request', $r);
        \Illuminate\Support\Facades\Request::clearResolvedInstance('request');
        app('url')->setRequest($r);
        return SiteNav::menu()['trail'];
    }

    public function test_notices_is_a_page_of_news_in_the_menu_and_the_digital_services_analysis_is_not_procurements(): void
    {
        // Owner, 2026-12-08: Notices sits in News's dropdown (it was only in the classic submenu: a page
        // with pages of its own was left out of the top menu). Its types stay the page's third bar.
        $sections = array_column(self::item(SiteNav::menu()['items'], 'data')['children'], null, 'label');
        $this->assertSame(['All news', 'Calendar', 'Notices', 'City Council', 'Community boards', 'My feed'],
            self::labels($sections['News']['children']));
        $this->assertSame(route('noticesSection', ['section' => 'all']), array_column($sections['News']['children'], 'href', 'label')['Notices']);
        $this->assertNotContains('Public Hearings', self::labels($sections['News']['children']), 'the types are not dropdown items');
        // the one other page with pages of its own is a project's, never listed under Procurement
        $this->assertNotContains('Digital Services Analysis', self::labels($sections['Procurement']['children']));
    }

    public function test_a_notice_list_names_news_and_notices_in_its_trail_and_tab_title(): void
    {
        $this->trailAt('/notices/public-hearings');
        $this->assertSame([[route('root'), SiteNav::DATA_LABEL], [route('news'), 'News'],
            [route('noticesSection', ['section' => 'all']), 'Notices']], SiteNav::dataTrail());
        $this->assertSame('Public Hearings · Notices · News', SiteNav::dataTabTitle('Public Hearings'));
        // on Notices itself the trail stops at News, and a title that names Notices says it once
        $this->trailAt('/notices/all');
        $this->assertSame([[route('root'), SiteNav::DATA_LABEL], [route('news'), 'News']], SiteNav::dataTrail());
        $this->assertSame('All Notices · News', SiteNav::dataTabTitle('All Notices'));
        // a page with no page between it and its section is unchanged
        $this->trailAt('/finances/budget');
        $this->assertSame([[route('root'), SiteNav::DATA_LABEL], [route('finances.index'), 'Finances']], SiteNav::dataTrail());
    }

    public function test_a_data_section_with_an_overview_opens_it_and_lists_only_the_other_pages(): void
    {
        $sections = array_column(self::item(SiteNav::menu()['items'], 'data')['children'], null, 'label');
        foreach (['News' => route('news'), 'Jobs' => '/jobs-dashboard', 'Capital Projects' => route('capital'),
                  'Finances' => route('finances.index'), 'Procurement' => route('procurement.index')] as $label => $home) {
            $this->assertSame($home, $sections[$label]['href'], "$label opens its overview");
            $this->assertNotContains($sections[$label]['href'], array_column($sections[$label]['children'], 'href'), "$label lists its overview again");
        }
        // Capital Projects: the Introduction is its home, the Projects list a page under it
        $this->assertSame(['Projects', 'Types', 'Categories', 'Budget Lines', 'Commitments'], self::labels($sections['Capital Projects']['children']));
        // no overview: every list stays, the section opens the first
        $this->assertSame(['City Agencies', 'City Org Chart', 'All Organizations', 'NYCHA'], self::labels($sections['Organizations']['children']));
        // Boroughs first (owner, 2026-11-13), the four original types, then the other sets (owner, 2026-11-12).
        $districts = self::labels($sections['Districts']['children']);
        $this->assertSame(14, count($districts));
        $this->assertSame(['Boroughs', 'Community Districts', 'City Council', 'Neighborhoods (NTA)', 'School Districts', 'Police Precincts'], array_slice($districts, 0, 6));
        // no section shares its landing page with a page under it (Organizations' is its overview, 2026-10-29)
        foreach ($sections as $label => $sec)
            $this->assertNotContains($sec['href'], array_column($sec['children'] ?? [], 'href'), $label);
    }

    public function test_a_section_lights_on_its_own_landing_page_and_a_page_under_it_elsewhere(): void
    {
        foreach (['/jobs-dashboard' => ['data', 'data:jobs'], '/projects/about' => ['data', 'data:projects'],
                  '/finances' => ['data', 'data:finances'], '/procurement' => ['data', 'data:procurement'],
                  '/districts' => ['data', 'data:districts'], '/news' => ['data', 'data:notices'],
                  // Notices is a page of News (2026-12-08): each of its lists lights it
                  '/notices/all' => ['data', 'data:notices', 'data:notices:3'],
                  '/notices/public-hearings' => ['data', 'data:notices', 'data:notices:3'],
                  '/projects' => ['data', 'data:projects', 'data:projects:1'],
                  '/finances/budget' => ['data', 'data:finances', 'data:finances:1'],
                  '/districts/cc' => ['data', 'data:districts', 'data:districts:2'],
                  '/districts/bb' => ['data', 'data:districts', 'data:districts:0'],
                  '/organizations' => ['data', 'data:organizations'],
                  '/organizations/agencies' => ['data', 'data:organizations', 'data:organizations:0']] as $path => $trail)
            $this->assertSame($trail, $this->trailAt($path), $path);
    }

    public function test_the_account_menu_is_the_account_and_the_workspace_row_is_the_work(): void
    {
        // Owner, 2026-11-09: the right-hand menu is My Account, Notification Settings, Configure AI
        // Tools, Sign Out; Dashboard, My Projects, My Contributions and AI Chat are the Workspace row.
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" :bar="$bar" />',
            ['me' => self::me([['volunteer', null]]) + ['name' => 'Val'], 'bar' => ['unseen' => null]]);
        // Sentence case (design review 2026-12-03, m4).
        $this->assertMatchesRegularExpression('#>My account</a>\s*<a href="' . preg_quote(route('my.notifications'), '#') . '"[^>]*>Notification settings</a>\s*<a href="'
            . preg_quote(route('my.ai-tools'), '#') . '"[^>]*>AI tools</a>.*?>Sign out</button>#s', $out);
        foreach (['Contributions</a>', 'Your projects', 'Your AI tool', 'href="' . route('my.tasks') . '"'] as $gone)
            $this->assertStringNotContainsString($gone, $out, $gone);
        $this->assertMatchesRegularExpression('#class="db-appbar-account-row db-appbar-account-fold"#', $out, 'Dashboard only on a phone, folded from the bar');
        // the classic header has no app bar and no Workspace row: it keeps a Dashboard link
        $classic = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" />', ['me' => self::me([])]);
        $this->assertMatchesRegularExpression('#class="db-appbar-account-row">\s*<span>Feed</span>#', $classic);
        $this->assertStringNotContainsString('db-appbar-tool-count', $classic, 'no bar passed: no count, nothing asked');
        // the Workspace row
        config(['ask.enabled' => true]);
        $row = \Illuminate\Support\Facades\Blade::render('<x-db.workspace-row section="project:digital-services" :unseen="2" />');
        // AI Chat left the row (owner, 2026-11-21): it is the app bar's Chat icon only; Following joined it
        // Feed replaced Dashboard and Following left the row (owner, 2026-12-01; WORKSPACE-PLAN §8)
        $this->assertSame(['Feed', 'Places', 'Work', 'Tasks', 'Contributions', 'About Me'],
            array_map('trim', array_map('strip_tags', (preg_match_all('#<a href="[^"]*"[^>]*>(.*?)</a>#s', $row, $m) ? array_map(fn ($x) => preg_replace('#<span class="db-wsrow-count".*$#s', '', $x), $m[1]) : []))));
        // A project's pages sit under the app bar's Projects; the row marks Tasks on /my/tasks only (owner, 2026-12-04, m10).
        $this->assertStringNotContainsString('aria-current', $row, 'a project page marks nothing in the row');
        $tasksRow = \Illuminate\Support\Facades\Blade::render('<x-db.workspace-row section="tasks" :tasks="3" />');
        $this->assertStringContainsString('href="' . route('my.tasks') . '" aria-current="page">Tasks<span class="db-wsrow-count" title="Tasks waiting on you">3', $tasksRow);
        $this->assertStringContainsString('class="db-wsrow-count"', $row);
        // Places (was Where I Live), right after the Feed, marked on its own page (owner, 2026-11-09)
        $this->assertMatchesRegularExpression('#href="' . preg_quote(route('my.places'), '#') . '" aria-current="page">Places</a>#',
            \Illuminate\Support\Facades\Blade::render('<x-db.workspace-row section="place" />'));
        $this->assertStringContainsString('<x-db.workspace section="place"', file_get_contents(resource_path('views/my/place.blade.php')));
    }
}
