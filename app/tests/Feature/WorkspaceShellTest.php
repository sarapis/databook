<?php

namespace Tests\Feature;

use App\Custom\WorkspaceNav;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The signed-in Workspace shell (<x-db.workspace> on layouts/workspace): the app bar with
 * its account menu, and the ONE left menu every page draws (App\Custom\SiteNav::menu,
 * docs/ONE-MENU-PLAN.md) with the Workspace's counts (App\Custom\WorkspaceNav; owner
 * 2026-10-02; full width, phase A of the Workspace redesign, 2026-10-06).
 *
 * /my/account is the page under test: it makes no api call of its own, so every
 * call the stub records is the sidebar's.
 */
class WorkspaceShellTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    private $server;
    private string $log = '';
    private string $body = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        // WorkspaceNav memoises each person's sites for the request; one test process serves
        // many tests (and person ids restart at 1), so start from none.
        (new \ReflectionProperty(WorkspaceNav::class, 'sitesMemo'))->setValue(null, []);
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php', '2026_10_07_000000_create_volunteer_application.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ([$this->log, $this->body, $this->routes] as $f)
            if ($f && file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private string $routes = '';

    /** The recording stub api, answering every call with `$answer`, or a path in
     *  `$routes` (longest prefix wins) with its own answer. */
    private function api(array $answer, array $routes = []): void
    {
        $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->body = tempnam(sys_get_temp_dir(), 'apibody');
        file_put_contents($this->body, json_encode($answer));
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_STATUS' => '200', 'API_RECORDER_BODY' => $this->body];
        if ($routes) {
            $this->routes = tempnam(sys_get_temp_dir(), 'apiroutes');
            file_put_contents($this->routes, json_encode($routes));
            $env['API_RECORDER_ROUTES'] = $this->routes;
        }
        $port = null;
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    /** The menu's calls to the api. Not /my/account's own list of sign-in links (Identity::answerLinks), read on each view. */
    private function calls(): int
    {
        return count(array_filter($this->uris(), fn ($u) => $u !== '/project-sites/_my/sign-in-links'));
    }

    /** The paths the stub api was asked for, in order. */
    private function uris(): array
    {
        return array_map(fn ($l) => parse_url(json_decode($l, true)['uri'], PHP_URL_PATH),
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    /** A person with these roles, signed in. Returns their id. */
    private function person(string $name, array $roles): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $id;
    }

    public function test_the_people_count_skips_an_application_a_grant_settles_or_an_admin_closed(): void
    {
        // The same rule as /admin/people's "Waiting for a decision" (PeopleAdmin::applicationWaiting).
        $admin = $this->person('Ada', ['admin']);
        $new = $this->person('Newcomer', []);
        $db = DB::connection('accounts');
        foreach ([$admin, $new] as $id)
            $db->table('volunteer_application')->insert(['person_id' => $id, 'first_name' => 'A', 'last_name' => 'B',
                'reason' => 'test', 'release_version' => 'v1', 'release_accepted_at' => now(), 'status' => 'pending']);
        $count = function () use ($admin) {
            \Illuminate\Support\Facades\Cache::flush();
            preg_match('#People.*?<span class="db-appbar-tool-count[^"]*">(\d+) waiting</span>#s',
                $this->signedInAs($admin)->get('/admin')->assertOk()->getContent(), $m);
            return (int) ($m[1] ?? -1);
        };
        $this->assertSame(1, $count(), "the admin's own application is settled by the admin grant; the newcomer's waits");
        $db->table('grants')->insert(['person_id' => $new, 'role' => 'member', 'scope' => 'project:ops', 'granted_at' => now()]);
        $this->assertSame(0, $count(), 'a Member grant settles it');
        $db->table('grants')->where('person_id', $new)->update(['revoked_at' => now()]);
        $this->assertSame(1, $count(), 'a revoked grant settles nothing');
        $db->table('volunteer_application')->where('person_id', $new)->update(['status' => 'closed']);
        $this->assertSame(0, $count(), 'a closed application waits for nothing');
    }

    private function signedInAs(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id",
            'access_expires_at' => time() + 3600]]);
    }

    private const ANSWER = [
        // /review/queues
        // org-matching merges NYCHA vendors and Org vendors (reviewqueue.OrgMatchingQueue),
        // which /review/queues no longer lists.
        'queues' => [['queue' => 'program-names', 'kind' => 'data', 'awaiting' => 122],
                     ['queue' => 'org-matching', 'kind' => 'data', 'awaiting' => 0],
                     ['queue' => 'contract-annotations', 'kind' => 'moderation', 'awaiting' => 3],
                     ['queue' => 'a-new-queue', 'awaiting' => 1]],          // no kind: counts as data
        // /get/glossary/review (the review terms on /glossary)
        'terms' => [['term' => 'Seed', 'definition' => 'Where decisions land.', 'group' => 'How a review works']],
        // /admin/vendor-hq
        'counts' => ['queue' => 31, 'curated' => 14, 'decided' => 4],
        // /project-sites/_tasks/mine (site tasks assigned to the person; none) and /project-sites (no public site)
        'projects' => [],
    ];

    /** The top-level items of the menu, in order, by their labels. */
    private function topLevel(string $html): array
    {
        $html = self::withoutFolded(self::shownMenu($html), true);
        preg_match_all('#<li class="db-ws-item[^"]*">\s*<a class="db-ws-link[^"]*" href="[^"]*"[^>]*data-label="([^"]+)"#', $html, $m);
        return $m[1];
    }

    public function test_an_admin_gets_the_account_menu_and_every_section_with_its_counts(): void
    {
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        // waiting for a decision: an open AI request (counts are cached per person)
        DB::connection('accounts')->table('ai_request')->insert(['person_id' => $this->person('Newcomer', []), 'reason' => 'research', 'requested_at' => now()]);
        $page = $this->signedInAs($admin)->get('/my/account')->assertOk();

        $page->assertSee('class="db-appbar-dd db-appbar-account"', false)->assertSee('Ada')
            // Standing in words, never the grant string (design review 2026-12-03, m4).
            ->assertSee('<span class="db-ws-role">Databook admin</span>', false)->assertDontSee('<span class="db-ws-role">admin</span>', false)
            ->assertSee('action="' . route('identity.signout') . '"', false);
        // The one menu's top level (docs/ONE-MENU-PLAN.md §2): everyone's (owner, 2026-11-04);
        // Admin is the app bar's (Moderation one of its pages since 2026-11-24), and the chat is off in this test
        $this->assertSame(['City Government', 'Projects', 'Maps', 'About'], $this->topLevel($page->getContent()));
        $page->assertSee('data-tool="admin"', false)->assertDontSee('data-tool="moderation"', false)->assertDontSee('aria-label="Chat"', false);
        // /my/account is in no section: every parent is closed, so no child shows
        $shown = self::shownMenu($page->getContent());
        $this->assertStringNotContainsString('db-ws-children', $shown);
        $this->assertStringNotContainsString('Program names', $shown);
        $page->assertDontSee('aria-expanded="true">', false)      // no section open (the app bar's button is not a section)
            // Account lives in the account menu now; on its page that link is the current one
            ->assertSee('href="' . route('identity.account') . '" aria-current="page">My account</a>', false)
            ;
        // …and no menu link is (the account menu's Account is the current page).
        $this->assertSame([], $this->activeLinks($page->getContent()));

        // Your projects is the account menu's (owner, 2026-11-04): an admin is a member of
        // each project; a project's Your work is its tasks. Databook Ops is one of them.
        $projects = $this->signedInAs($admin)->get('/my/tasks')->assertOk()
            ->assertDontSee('<span>Your projects</span>', false);    // off the account menu (owner, 2026-11-09)
        $this->assertSame([], $this->activeLinks($projects->getContent()), 'the left menu marks nothing on Your projects');
        $this->assertStringNotContainsString('Contract notes', self::shownMenu($projects->getContent()));
        $this->signedInAs($admin)->get('/my/projects/digital-services')->assertOk()
            ->assertSeeInOrder(['data-label="Projects" aria-expanded="true"',
                'Opportunities', 'Open-source and AI-coding assessments', 'Tech Vendor HQ map', '<td class="text-end">31</td>'], false);
        $this->signedInAs($admin)->get('/my/projects/ops')->assertOk()
            ->assertSeeInOrder(['data-label="Projects" aria-expanded="true"',
                'Program names', '<td class="text-end">122</td>',
                'A new queue'], false)        // a queue no project names lands here, active
            ->assertDontSeeText('All queues');  // every queue is linked directly
        // Admin: the app bar's tool, its pages and counts in its dropdown. Moderation is one of
        // them since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §2): every queue, every project.
        $this->signedInAs($admin)->get('/review/moderation')->assertStatus(302)->assertRedirect(route('admin.moderation'));
        $this->signedInAs($admin)->get('/admin/moderation')->assertOk()
            ->assertDontSee('data-tool="moderation"', false)
            ->assertSeeInOrder(['data-tool="admin"', 'href="' . route('admin.moderation') . '" aria-current="page">', '<span>Moderation</span>', '<span class="db-appbar-tool-count">3</span>'], false)
            ->assertSeeInOrder(['db-ws-hub-grid', 'Contract notes', '<span class="db-ws-hub-count">3</span>', 'Opinions'], false);
        $this->signedInAs($admin)->get('/admin')->assertOk()
            ->assertSee('<summary class="db-appbar-tool is-active" aria-label="Administration" title="Administration">', false)
            ->assertSeeInOrder(['data-tool="admin"', 'aria-current="page">Admin home</a>', 'People',
                '<span class="db-appbar-tool-count">1 waiting</span>', 'Access', 'View as', 'Moderation'], false)
            ->assertDontSee('<span>Org register</span>', false);     // Databook Ops' since 2026-11-24
    }

    public function test_every_page_in_a_section_carries_its_siblings_as_tabs_from_the_menus_own_model(): void
    {
        // Owner, 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §5): a tab row of the section's pages,
        // drawn from WorkspaceNav (the same model as the menu), so the two never drift.
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        $tabs = function (string $html): array {
            if (!preg_match('#<nav class="db-ws-tabs" aria-label="([^"]+)">(.*?)</nav>#s', $html, $m))
                return [];
            preg_match_all('#<li class="db-ws-tab( is-current)?">\s*<a href="([^"]+)"[^>]*>([^<]+)#', $m[2], $t, PREG_SET_ORDER);
            return [$m[1], array_map(fn ($x) => ($x[1] ? '*' : '') . trim($x[3]), $t)];
        };
        // Administration: its home and each of its pages, the current one marked, IN the Workspace
        // row's place (owner, 2026-11-25): no Dashboard · Following · Where I Live row there, no second row
        $row = function (string $html): array {
            if (!preg_match('#<nav class="db-subnav db-wsrow" aria-label="([^"]+)">(.*?)</nav>#s', $html, $m))
                return [];
            preg_match_all('#<li class="db-subnav-item( is-current)?">\s*<a href="([^"]+)"[^>]*>([^<]+)#', $m[2], $t, PREG_SET_ORDER);
            return [$m[1], array_map(fn ($x) => ($x[1] ? '*' : '') . trim($x[3]), $t)];
        };
        foreach (['/admin/people' => ['Admin home', '*People', 'Access', 'View as', 'Moderation', 'Emails', 'Usage'],
                  '/admin' => ['*Admin home', 'People', 'Access', 'View as', 'Moderation', 'Emails', 'Usage']] as $url => $want) {
            $html = $this->signedInAs($admin)->get($url)->assertOk()->getContent();
            $this->assertSame(['Administration', $want], $row($html), $url);
            $this->assertSame([], $tabs($html), $url . ': one row, not two');
            $this->assertStringNotContainsString('>Where I Live<', $html, $url);
        }
        // every other Workspace page keeps the Workspace row
        $this->assertSame('Your workspace', $row($this->signedInAs($admin)->get('/my/projects/ops')->assertOk()->getContent())[0]);
        // a project: Your work, its active tasks, Manage site for a Manager (an admin is one)
        [$label, $ops] = $tabs($this->signedInAs($admin)->get('/my/projects/ops')->assertOk()->getContent());
        $this->assertSame('Databook Ops', $label);
        $this->assertSame(['*Your work', 'Program names', 'Org register', 'Security analysis', 'A new queue', 'Manage site'], $ops);
        // the same tabs on a task's page, that task current; they are the menu's children, in its order
        $nav = WorkspaceNav::build(['id' => $admin, 'roles' => ['admin'], 'grants' => [['role' => 'admin', 'scope' => null]]]);
        $this->assertSame(array_column(WorkspaceNav::project($nav, 'ops')['children'], 'label'),
            array_slice(array_map(fn ($l) => ltrim($l, '*'), $ops), 1, -1), 'the tabs are the menu model, never a copy');
        // a project's Moderation, for its Managers (an admin is one): Manage site's frame and its one tab row, Moderation
        // current there; no project row over it (re-review 2026-12-04, N11)
        $mod = $this->signedInAs($admin)->get('/my/projects/digital-services/moderation')->assertOk()->getContent();
        $this->assertSame([], $tabs($mod), 'one navigation row, not two');
        $this->assertMatchesRegularExpression('#<a href="' . preg_quote(route('my.project.moderation', ['project' => 'digital-services']), '#')
            . '" class="db-tab is-active" aria-current="page">Moderation#', $mod);
        // a page in no section has none
        $this->assertSame([], $tabs($this->signedInAs($admin)->get('/my/account')->assertOk()->getContent()));
        // one scrolling row on a phone
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertMatchesRegularExpression('#@media \(max-width: 991\.98px\) \{\s*\.db-ws-tabs-list \{ flex-wrap: nowrap; overflow-x: auto;#', $css);
    }

    public function test_a_sections_central_page_is_a_card_per_page_with_what_it_is_for_and_its_count(): void
    {
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        // waiting for a decision: an open AI request (counts are cached per person)
        DB::connection('accounts')->table('ai_request')->insert(['person_id' => $this->person('Newcomer', []), 'reason' => 'research', 'requested_at' => now()]);
        // Tasks (docs/TASKS-PLAN.md §3) took My Projects' cards: "Your projects", below the list.
        $this->signedInAs($admin)->get('/my/projects')->assertStatus(301)->assertRedirect(route('my.tasks'));
        $html = $this->signedInAs($admin)->get('/my/tasks')->assertOk()
            ->assertSee('<h1 class="db-my-welcome">Tasks</h1>', false)
            ->assertDontSee('<span>Your projects</span>', false)
            ->getContent();
        // In the rail since the design review (Board 2, M10): name, role, what waits, and a Manager's pages.
        $cards = substr($html, strpos($html, 'id="projects"'), strpos($html, 'class="db-tasks-main"') - strpos($html, 'id="projects"'));
        $this->assertStringContainsString('href="' . route('my.project', ['project' => 'digital-services']) . '"', $cards);
        $this->assertStringContainsString('href="' . route('my.project.members', ['project' => 'digital-services']) . '">Members</a>', $cards);
        $this->assertStringContainsString('Find more projects', $cards);
        $this->assertStringContainsString('4 active work queues, 31 items waiting', $cards);        // Opportunities, the assessments task, Tech Vendor HQ map (Opportunities plan step 6), Moderation (2026-11-24; contract notes unread per project: no count)
        $this->assertStringContainsString('4 active work queues, 123 items waiting', $cards);       // Program names 122, A new queue 1, Org register, Security analysis (2026-11-24; evals moved to Improve Databook AI)
        // Improve Databook AI (docs/WORKSPACE-REGROUP-PLAN.md §1): its own card
        $this->assertStringContainsString('href="' . route('my.project', ['project' => 'databook-ai']) . '"', $cards);

        $this->signedInAs($admin)->get('/admin')->assertOk()
            ->assertSee('<span class="db-ws-hub-count">1 waiting</span>', false)
            ->assertSee('Everyone who has signed up or follows something, and their roles.');
        // Resources is gone (docs/ONE-MENU-PLAN.md §3): its address moves through WorkspaceMoves
        $this->signedInAs($admin)->get('/my/resources')->assertStatus(301)->assertRedirect(route('glossary') . '#reviewing');
    }

    public function test_a_page_in_a_section_opens_only_that_section(): void
    {
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        config(['site.shell' => 'signed_in']);    // /glossary is a site page: the shell draws its menu
        $html = $this->rail($this->signedInAs($admin)->get('/glossary')->assertOk()->getContent());
        // the glossary is About's
        $this->assertStringContainsString('data-label="About" aria-expanded="true"', $html);
        $this->assertSame(1, substr_count($html, 'aria-expanded="true"'), 'one section open');
        $this->assertSame(1, substr_count($html, 'class="db-ws-children"'));
        $this->assertStringContainsString('class="db-ws-link db-ws-child db-ws-depth-1 is-active" href="' . route('glossary') . '" aria-current="page"', $html);
        foreach (['City Government', 'Projects'] as $closed)
            $this->assertStringContainsString('data-label="' . $closed . '" aria-expanded="false"', $html, $closed);
        $this->assertStringNotContainsString('Contract notes', $html, "a closed section's children are folded");
    }

    public function test_a_collapsed_menus_tooltips_keep_the_link_cursor(): void
    {
        // Collapsed, the menu gives each link its name as a `title`; sub/head's inline
        // `[title] {cursor: help}` loads after the stylesheet, so every icon showed a
        // question mark (owner, 2026-10-13). One rule outweighs it for the whole menu.
        $this->assertStringContainsString('[title] {cursor: help;}', file_get_contents(resource_path('views/sub/head.blade.php')),
            'if the site-wide rule goes, this guard can go too');
        $this->assertStringContainsString("links[i].setAttribute('title', links[i].getAttribute('data-label'))",
            file_get_contents(resource_path('views/components/db/shell-script.blade.php')), 'the menu still titles its links when collapsed');
        $this->assertStringContainsString("@include('components.db.shell-script')",
            file_get_contents(resource_path('views/components/db/workspace.blade.php')), 'both shells share one script');
        $this->assertStringContainsString("\n.db-ws a[title], .db-ws button[title] { cursor: pointer; }",
            file_get_contents(public_path('css/databook-components.css')));
    }

    public function test_the_app_bars_titled_icons_keep_the_link_cursor(): void
    {
        // The app bar sits outside .db-ws, and its icons (Dashboard, Chat, and the Moderation and
        // Admin <summary>s) are titled: each showed the question mark too (owner, 2026-11-09).
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString("\n.db-appbar a[title], .db-appbar button[title], .db-appbar summary[title], .db-appbar summary { cursor: pointer; }", $css);
        $bar = file_get_contents(resource_path('views/components/db/appbar.blade.php'));
        $this->assertStringContainsString('<header class="db-appbar', $bar, 'the rule is scoped to the bar these icons live in');
        $this->assertMatchesRegularExpression('#<summary class="db-appbar-tool[^"]*"[^>]*title=#', $bar, 'non-vacuity: a titled summary');
    }

    /** The left menu alone (the app bar's button has its own aria-expanded). */
    private function rail(string $html): string
    {
        return self::shownMenu($html);
    }

    /** The hrefs of every `db-ws-link is-active` in the rail. */
    private function activeLinks(string $html): array
    {
        $rail = substr($html, strpos($html, 'id="wsRail"'));
        preg_match_all('#class="db-ws-link[^"]*\bis-active\b[^"]*" href="([^"]+)"#', substr($rail, 0, strpos($rail, '</nav>')), $m);
        return $m[1];
    }

    public function test_the_app_bar_has_no_menus_and_there_is_no_workspace_area(): void
    {
        // One left menu (docs/ONE-MENU-PLAN.md N1, N2): the app bar keeps the menu button, the
        // brand, search and the account; no Data · Projects · Workspace · About, and no Workspace
        // anywhere in the menu. The phone drawer is the same menu.
        $this->api(self::ANSWER);
        $ada = $this->person('Ada', ['admin']);
        config(['site.shell' => 'signed_in']);    // so a site page (/glossary) is drawn in the shell too
        foreach (['/my', '/my/account', '/glossary', '/admin'] as $path) {
            $html = $this->signedInAs($ada)->get($path)->assertOk()->getContent();
            $this->assertStringNotContainsString('db-appbar-link', $html, $path);
            $this->assertStringNotContainsString('db-site-drawer-areas', $html, $path);
            $this->assertStringNotContainsString('data-label="Workspace"', $html, $path);
            $this->assertStringContainsString('<nav class="db-ws-rail" id="wsRail" aria-label="Databook">', $html, $path);
        }
    }

    public function test_the_workspace_and_a_public_page_draw_the_same_app_bar(): void
    {
        $this->api(self::ANSWER);
        config(['site.shell' => 'signed_in']);
        $ada = $this->person('Ada', ['admin']);
        // the whole bar, its tools and account menu included; the token differs per response,
        // and the account menu marks the Workspace page it is on
        // (and the top menu marks the area the page is in, and the page in its drop-down: About and
        // the Glossary for /glossary, nothing for /my)
        $bar = fn (string $html) => preg_replace(['/<input type="hidden" name="_token"[^>]*>/', '/ aria-current="(page|true)"/', '/ is-(active|current)/', '/ class="is-current"/'], ['', '', '', ' class=""'],
            substr($html, $a = strpos($html, '<header class="db-appbar db-site-appbar is-topnav">'), strpos($html, '</header>', $a) - $a));
        $this->assertNotFalse(strpos($this->signedInAs($ada)->get('/my')->getContent(), '<header class="db-appbar db-site-appbar is-topnav">'),
            'the Workspace draws the top menu (owner, 2026-11-13: the left menu is retired)');
        $ws = $bar($this->signedInAs($ada)->get('/my')->assertOk()->getContent());
        $site = $bar($this->signedInAs($ada)->get('/glossary')->assertOk()->getContent());
        $this->assertStringContainsString('id="wsMenuToggle"', $ws);
        $this->assertSame($site, $ws, 'one bar');
    }

    public function test_tasks_lists_no_work_queue_with_nothing_waiting(): void
    {
        // Design review 2026-12-03, M10: "Moderation 0 waiting" was a row. A queue with none waiting is not a task;
        // one whose count is unknown still is.
        $answer = self::ANSWER;
        $answer['queues'][0]['awaiting'] = 0;       // Program names
        $this->api($answer);
        $admin = $this->person('Ada', ['admin']);
        $html = $this->signedInAs($admin)->get('/my/tasks?show=open')->assertOk()
            ->assertSee('<span class="db-tasks-card-why">1 waiting · open to anyone on the project who decides it</span>', false)->getContent();
        $this->assertStringNotContainsString('<span class="db-tasks-card-why">0 waiting', $html);
        $this->assertStringNotContainsString('>Program names</a>', substr($html, strpos($html, 'class="db-tasks-main"')));
    }

    public function test_a_work_queue_with_items_waiting_is_a_task_waiting_on_the_person(): void
    {
        // Re-review N10 (Board 2: "Work queue · Opportunities" among the tasks waiting on you, "Work queues" under Kinds):
        // a queue the person decides with items waiting is one row on the list the page opens on; it is still listed
        // under Open to anyone, and one whose count is unknown is only there.
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        $html = $this->signedInAs($admin)->get('/my/tasks')->assertOk()
            ->assertSee('<option value="waiting" selected>Waiting on you', false)
            ->assertSeeInOrder(['Kinds', 'Work queues<span class="db-tasks-rail-n">'], false)
            ->assertSeeInOrder(['Work queue · Databook Ops', '>Program names</a>', '122 waiting · open to anyone on the project who decides it',
                                'Open the queue'], false)
            ->getContent();
        $main = substr($html, strpos($html, 'class="db-tasks-main"'));
        $this->assertStringNotContainsString('<span class="db-tasks-card-why">Open to anyone on the project</span>', $main, 'an unknown count is not waiting');
        $open = $this->signedInAs($admin)->get('/my/tasks?show=open')->assertOk()->getContent();
        $this->assertStringContainsString('>Program names</a>', $open);
        $this->assertStringContainsString('<span class="db-tasks-card-why">Open to anyone on the project</span>', $open);
        // Re-review N9: each project's role as the access model names it (an admin is a project admin of every one).
        $rail = substr($html, strpos($html, 'id="projects"'), strpos($html, 'class="db-tasks-main"') - strpos($html, 'id="projects"'));
        $this->assertStringContainsString('Project admin', $rail);
        $this->assertSame(['Project admin', 'Manager', 'Member', null], array_map(fn ($g) => \App\Http\Controllers\MyTasks::role(['grants' => $g], 'digital-services'), [
            [['role' => 'project-admin', 'scope' => 'project:digital-services']], [['role' => 'manager', 'scope' => 'project:digital-services']],
            [['role' => 'member', 'scope' => 'project:digital-services']], []]));
    }

    public function test_the_central_pages_are_gated_like_the_pages_they_list(): void
    {
        $this->api(self::ANSWER);
        foreach (['/my/tasks', '/my/projects/digital-services', '/my/projects/digital-services/site', '/review/moderation', '/admin'] as $path)
            $this->get($path)->assertRedirect(route('identity.signin', ['return' => $path]));    // signed out
        $none = $this->person('Pending', []);
        $this->signedInAs($none)->get('/my/tasks')->assertOk();                                // every signed-in person
        $this->signedInAs($none)->get('/my/projects/digital-services')->assertOk()->assertSee('Opportunities');
        // D10: the queues open to contributors are open to everyone signed in, so Ops' are listed;
        // an unknown project is not there
        $this->signedInAs($none)->get('/my/projects/ops')->assertOk()->assertSee('Program names');
        $this->signedInAs($none)->get('/my/projects/no-such-project')->assertNotFound();
        // /review/moderation, the retired section (2026-11-24): never read as a queue named "moderation"
        $this->signedInAs($none)->get('/review/moderation')->assertStatus(302)->assertRedirect(route('my.tasks'));
        $this->signedInAs($none)->get('/my/projects/digital-services/moderation')->assertNotFound();
        $this->signedInAs($none)->get('/admin')->assertForbidden();
        $rev = $this->person('Rev', ['reviewer']);
        $this->signedInAs($rev)->get('/review/moderation')->assertStatus(302)->assertRedirect(route('my.tasks'));
        // a project's Moderation: its own queues, each opened on the project's items
        $this->signedInAs($rev)->get('/my/projects/digital-services/moderation')->assertOk()
            // Headed like the project's other pages (design review m19): the trail, then the project's name. A scope-less
            // legacy reviewer decides every queue but manages no site, so keeps the plain page (no Manage site tabs).
            ->assertSee('<h1 class="mb-1">Digital Services</h1>', false)
            ->assertSeeInOrder(['<div class="db-eyebrow">', '>Tasks</a>', '>Digital Services</a>', 'Moderation', '</div>'], false)
            ->assertSee('href="' . route('review.queue', ['queue' => 'contract-annotations', 'project' => 'digital-services']) . '"', false);
        $this->signedInAs($rev)->get('/my/projects/no-such-project/moderation')->assertNotFound();
        $this->signedInAs($rev)->get('/admin/moderation')->assertForbidden();
        $this->signedInAs($rev)->get('/admin')->assertForbidden();
    }

    public function test_with_identity_off_the_central_pages_are_refused(): void
    {
        // The smoke baseline's rows for /my/tasks (CI's stack runs with identity off):
        // workspace:person without a basic-auth user is a 403. /my/resources, /my/projects and /my/questions only move.
        config(['identity.enabled' => false]);
        foreach (['/my/tasks', '/review/moderation', '/admin'] as $path)
            $this->get($path)->assertForbidden();
        foreach (['/my/resources', '/my/projects', '/my/questions'] as $path)
            $this->get($path)->assertStatus(301);
    }

    public function test_a_projects_page_tables_its_tasks_filtered_by_status_active_by_default(): void
    {
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        $url = route('my.project', ['project' => 'ops']);
        $page = $this->signedInAs($admin)->get($url)->assertOk();
        // One heading for a project's pages and the Tasks page's own tabs (design review 2026-12-03, m10).
        $page->assertSee('<h1 class="mb-1">Databook Ops</h1>', false)
            ->assertSeeInOrder(['<div class="db-eyebrow">', '>Tasks</a>', 'Databook Ops / Your work'], false)
            ->assertSee('class="db-tab is-active" aria-current="page">Active <span class="db-tab-count">4</span>', false)   // evals left, Org register and Security analysis came (2026-11-24)
            ->assertSee('>Done <span class="db-tab-count">1</span>', false)
            ->assertSee('>All <span class="db-tab-count">5</span>', false)
            ->assertSeeInOrder(['Program names', 'Active', '122', 'A new queue'], false)
            ->assertDontSee('>Organization matching</a>', false);           // done: not in the default view
        $done = $this->signedInAs($admin)->get($url . '?status=done')->assertOk();
        $done->assertSeeInOrder(['>Organization matching</a>', 'db-ws-status is-done', '<td class="text-end">0</td>'], false);
        $table = substr($done->getContent(), strpos($done->getContent(), 'db-ws-task-table'));
        $this->assertStringNotContainsString('Program names', $table, 'an active task is not in the Done view');
        $this->signedInAs($admin)->get($url . '?status=all')->assertOk()
            ->assertSeeInOrder(['>Organization matching</a>', 'Program names', 'A new queue'], false);
        $this->signedInAs($admin)->get($url . '?status=nonsense')->assertOk()
            ->assertSee('class="db-tab is-active" aria-current="page">Active', false);
    }

    public function test_a_done_task_with_items_waiting_again_is_shown_active_never_hidden(): void
    {
        // Prod 2026-10-08: org-matching is authored "done", the 06:46 crosswalk rebuild put
        // two NYCHA candidates in it, and the project page's default (Active) view hid them.
        $answer = self::ANSWER;
        $answer['queues'][1]['awaiting'] = 2;
        $this->api($answer);
        $admin = $this->person('Ada', ['admin']);
        $url = route('my.project', ['project' => 'ops']);
        $this->signedInAs($admin)->get($url)->assertOk()
            ->assertSee('aria-current="page">Active <span class="db-tab-count">5</span>', false)   // evals left, Org register and Security analysis came (2026-11-24)
            ->assertSee('>Done <span class="db-tab-count">0</span>', false)
            ->assertSeeInOrder(['>Organization matching</a>', 'db-ws-status is-active', '<td class="text-end">2</td>'], false);
        // and the menu lists it under the project again
        $nav = \App\Custom\WorkspaceNav::build(['id' => $admin, 'roles' => ['admin'], 'grants' => [['role' => 'admin', 'scope' => null]]]);
        $p = \App\Custom\WorkspaceNav::project($nav, 'ops');
        $this->assertContains('queue:org-matching', array_column($p['children'], 'key'));
    }

    public function test_a_tasks_page_opens_projects_its_project_and_marks_its_work(): void
    {
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        $html = $this->signedInAs($admin)->get('/admin/vendor-hq')->assertOk()->getContent();
        $menu = self::shownMenu($html);
        // the one menu lists no task: a task's page marks the project it is in (its public site;
        // this stub publishes none, so Projects)
        $this->assertStringContainsString('class="db-ws-link is-active db-ws-parent" href="' . route('sites') . '" aria-current="page" data-label="Projects" aria-expanded="true"', $menu);
        $this->assertStringNotContainsString('data-label="Your work"', $menu);
        $this->assertStringNotContainsString('data-label="Tech Vendor HQ map"', $menu);
        // a DONE task is not in the menu, but its own page still opens its project
        $this->signedInAs($admin)->get('/my/account')->assertOk();      // fills the per-person counts
        $this->assertSame(['projects', 'project:ops', 'queue:org-matching'],
            \App\Custom\WorkspaceNav::trail(\App\Custom\WorkspaceNav::build(['id' => $admin, 'roles' => ['admin'], 'grants' => [['role' => 'admin', 'scope' => null]]]), 'queue:org-matching'));
    }

    public function test_counts_are_cached_per_person_and_a_decision_forgets_them(): void
    {
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        $this->signedInAs($admin)->get('/my/account')->assertOk();
        $first = $this->calls();
        $this->assertSame(8, $first, 'the public project sites (shared cache), then one call for the site tasks assigned to them (docs/SITE-TASKS-PLAN.md PR 4), one for the queues, one for Vendor HQ (contract messages are a queue since 2026-10-30), one for the unseen follow updates (SiteNav::unseen, FOLLOWING-PLAN §6a), and three for the row\'s Tasks count (TasksCount: the questions referred to them, their open site tasks, the suggestions waiting on a Manager; owner, 2026-12-04)');

        $this->signedInAs($admin)->get('/my/account')->assertOk();
        $this->assertSame($first, $this->calls(), 'the second page must be served from the cache');

        // the shape LoadIdentity builds, which the controllers pass
        WorkspaceNav::forget(['id' => $admin, 'roles' => ['admin'], 'grants' => [['role' => 'admin', 'scope' => null]]]);
        $this->signedInAs($admin)->get('/my/account')->assertOk();
        $this->assertSame($first + 3, $this->calls(), 'after a decision the counts are read again (site tasks, the queues, Vendor HQ)');
    }

    public function test_a_grant_shows_its_counts_at_once_not_after_the_cache_expires(): void
    {
        // Measured in the harness: a person who opened a page BEFORE being made
        // admin kept their pre-grant counts for the full TTL, because the cache
        // was keyed on the person's id alone. (A person with no role at all now
        // fetches nothing, so the case that still bites is one role -> another.)
        $this->api(self::ANSWER);
        $id = $this->person('Newly', ['ai']);                 // no project level: no Vendor HQ
        $this->signedInAs($id)->get('/my/projects/digital-services')->assertOk()->assertDontSee('Tech Vendor HQ map');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => 'admin', 'granted_at' => now()]);
        $this->signedInAs($id)->get('/my/projects/ops')->assertOk()
            ->assertSeeInOrder(['Program names', '<td class="text-end">122</td>'], false);
        $this->signedInAs($id)->get('/my/projects/digital-services')->assertOk()
            ->assertSeeInOrder(['Tech Vendor HQ map', '<td class="text-end">31</td>'], false);
    }

    public function test_a_volunteer_gets_data_tasks_but_never_a_moderation_queue(): void
    {
        // A volunteer ANSWERS the data queues open to them
        // (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.2). The stub lists a moderation
        // queue too: the menu must not offer it to someone without the
        // reviewer role, whatever a response says.
        $this->api(self::ANSWER);
        $vol = $this->person('Val', ['volunteer']);
        $page = $this->signedInAs($vol)->get('/my/account')->assertOk();
        $page->assertSee('class="db-appbar-dd db-appbar-account"', false)->assertDontSee('<span class="db-ws-role">', false);   // a legacy volunteer row reads as `ai`: the Chat icon, never a badge (m4)
        $this->assertSame(['City Government', 'Projects', 'Maps', 'About'], $this->topLevel($page->getContent()));
        $page->assertDontSee('data-tool="moderation"', false);
        $this->signedInAs($vol)->get('/my/projects/ops')->assertOk()
            // not an Ops member, and no Ops site in this stub: the page belongs to Projects
            ->assertSeeInOrder(['data-label="Projects" aria-expanded="true"', 'Program names'], false)
            ->assertDontSee('Contract notes');
        $this->signedInAs($vol)->get('/my/projects/digital-services')->assertOk()
            ->assertSee('Opportunities')->assertDontSee('Tech Vendor HQ map');
        $this->signedInAs($vol)->get('/review/moderation')->assertRedirect(route('my.tasks'));
        $this->signedInAs($vol)->get('/my/projects/digital-services/moderation')->assertNotFound();
        $this->signedInAs($vol)->get('/admin')->assertForbidden();
        // The project page also reads its public site (WorkspaceHub::projectSite), so
        // count the QUEUE calls: those are what is cached across the pages.
        $this->assertSame(1, count(array_filter($this->uris(), fn ($u) => str_starts_with($u, '/review/queues'))),
            'one call: the queues open to them (cached across the pages)');
    }

    public function test_the_review_glossary_is_a_section_of_the_one_glossary_open_to_everyone(): void
    {
        // One glossary (docs/ONE-MENU-PLAN.md step 3): the review terms are /glossary's, served
        // by the api, and the old address 301s to them whoever asks.
        $this->api(self::ANSWER);
        $this->get('/review/glossary')->assertStatus(301)->assertRedirect(route('glossary') . '#reviewing');
        $this->get('/glossary')->assertOk()
            ->assertSeeInOrder(['Reviewing in the Workspace', 'How a review works', 'Seed', 'Where decisions land.'])
            ->assertSee('href="#reviewing"', false);
        $id = $this->person('P0', []);
        $this->signedInAs($id)->get('/review/glossary')->assertStatus(301)->assertRedirect(route('glossary') . '#reviewing');
        $this->assertContains('/get/glossary/review', $this->uris());
    }

    public function test_a_count_that_cannot_be_read_renders_nothing_never_zero(): void
    {
        config(['apis.fapi_entry' => 'http://127.0.0.1:9']);   // refuses every connection
        $admin = $this->person('Ada', ['admin']);
        $this->signedInAs($admin)->get('/my/projects/digital-services')->assertOk()->assertSee('Tech Vendor HQ map');
        $tasks = $this->signedInAs($admin)->get('/my/projects/ops')->assertOk();
        $tasks->assertDontSeeText('Program names')
            // the queue list is unreadable: ONE way to the queues remains
            ->assertSee('href="' . route('review') . '"', false)->assertSeeText('All queues');
        // the unreadable counts render nothing, not "0", in the menu or the table (Admin's
        // folded People count is the accounts database's own, readable: not in the shown page)
        $this->assertSame(0, substr_count(self::withoutFolded($tasks->getContent()), 'class="db-ws-count'), 'an unreadable count must render nothing');
        $this->assertStringNotContainsString('data-label="Your work"><', $tasks->getContent());
        $this->assertStringNotContainsString('<td class="text-end">0</td>', $tasks->getContent());
        // the people count is local (accounts database) and still shows
        $admin = $this->signedInAs($admin)->get('/admin')->assertOk();
        $admin->assertSeeInOrder(['People', '<span class="db-appbar-tool-count is-zero">0 waiting</span>'], false)
            // unread queue counts: Administration's Moderation carries no count, never 0
            ->assertDontSee('<span>Moderation</span>' . "\n" . '                                    <span class="db-appbar-tool-count', false);
        $this->assertSame(WorkspaceNav::FAIL_TTL, 15, 'a failure is cached only briefly');
    }

    public function test_with_identity_off_the_workspace_does_not_open_and_public_pages_show_no_tools(): void
    {
        // The legacy basic-auth path is gone (review 2026-11-14 L30): identity off, a Basic
        // credential opens nothing. A public page never shows the tools: no one is signed in.
        config(['identity.enabled' => false]);
        $this->withServerVariables(['PHP_AUTH_USER' => 'devin'])->get('/sites/ops/org-register?q=zzzz')->assertForbidden();
        $this->assertStringNotContainsString('data-tool=', $this->get('/glossary')->getContent());
    }

    public function test_the_workspace_is_full_width_with_no_public_header_or_footer(): void
    {
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        foreach (['/my/account', '/admin'] as $path) {
            $html = $this->signedInAs($admin)->get($path)->assertOk()->getContent();
            $this->assertStringContainsString('<header class="db-appbar db-site-appbar is-topnav">', $html, $path);
            $this->assertStringContainsString('<nav class="db-ws-rail" id="wsRail" aria-label="Databook">', $html, $path);
            $this->assertStringContainsString('<main class="db-ws-main" id="wsMain"', $html, $path);
            // the public chrome is the public pages': none of it here
            foreach (['db-header-inner', 'class="db-submenu', 'class="db-footer', 'id="disclaimer-bar"', '<main class="container">'] as $public)
                $this->assertStringNotContainsString($public, $html, "$path still renders $public");
            $this->assertSame(1, substr_count($html, '<header class="db-appbar'), "$path: one app bar");
            // one copy of the head: the site's stylesheets and no analytics
            $this->assertStringContainsString('css/databook-components.css', $html);
            $this->assertStringNotContainsString('googletagmanager', $html);
        }
    }

    public function test_chat_is_an_app_bar_link_while_the_chat_is_on(): void
    {
        $this->api(self::ANSWER);
        $vol = $this->person('Val', ['volunteer']);
        config(['ask.enabled' => true]);
        $page = $this->signedInAs($vol)->get('/my/account')->assertOk();
        $this->assertSame(['City Government', 'Projects', 'Maps', 'About'], $this->topLevel($page->getContent()));
        $page->assertSee('href="' . route('ask') . '" class="db-appbar-tool"', false);
        config(['ask.enabled' => false]);
        $this->signedInAs($vol)->get('/my/account')->assertOk()
            ->assertDontSee('href="' . route('ask') . '"', false);
    }

    public function test_every_top_level_item_carries_an_icon_for_the_collapsed_rail(): void
    {
        // The collapsed rail is the top level only (children and chevrons hidden), so
        // every top-level item needs an icon; a child is never shown there.
        $this->api(self::ANSWER);
        $admin = $this->person('Ada', ['admin']);
        $raw = $this->signedInAs($admin)->get('/my/account')->assertOk()->getContent();
        $html = self::withoutFolded(self::shownMenu($raw), true);
        preg_match_all('#<li class="db-ws-item[^"]*">\s*<a class="db-ws-link[^"]*" href="[^"]*"[^>]*data-label="([^"]+)"[^>]*>\s*<i class="bi bi-([\w-]+)"#', $html, $m);
        $this->assertSame($this->topLevel($raw), $m[1], 'every top-level item has an icon');
        $this->assertSame(['City Government', 'Projects', 'Maps', 'About'], $m[1]);
        $this->assertNotContains('circle', $m[2], 'a link fell back to the placeholder icon: ' . json_encode(array_combine($m[1], $m[2])));
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString('.db-ws-rail-collapsed .db-ws-children, .db-ws-rail-collapsed .db-ws-toggle { display: none; }', $css);
        // the collapsed state is restored before the first paint
        $this->assertStringContainsString("localStorage.getItem('db-ws-rail')", $raw);
    }

    // ── the public header, signed in (owner, 2026-10-07) ────────────────────

    private function accountPanel(string $html): string
    {
        $this->assertSame(1, preg_match('#<div class="db-appbar-account-panel">.*?</details>#s', $html, $m), 'no account menu');
        // the token differs per response; /my/account marks its own link as the current page.
        // The app bar's copy adds the phone's folded tools and the Your projects count
        // (SiteNav::bar); the classic header asks the api nothing for them.
        // Your dashboard folds there too (owner, 2026-11-09: in the app bar it is its own icon).
        $m[0] = preg_replace(['/ db-appbar-account-fold(?=")/', '/<input type="hidden" name="_token"[^>]*>/', '/ aria-current="page"/',
            '#<a href="[^"]*" class="db-appbar-account-fold[^"]*">.*?</a>#s', '#<span class="db-appbar-tool-count"[^>]*>\d+.*?</span>#s'], '', $m[0]);
        return preg_replace('/\s+/', ' ', $m[0]);
    }

    public function test_signed_in_the_public_header_has_the_workspace_button_and_the_workspace_account_menu(): void
    {
        $this->api(self::ANSWER);
        $ada = $this->person('Ada Admin', ['admin']);
        $public = $this->signedInAs($ada)->get('/about')->assertOk();
        $public->assertSee('class="db-header has-usermenu is-signed-in"', false)
            ->assertSeeInOrder(['class="db-brand db-brand-lockup">',
                '<a href="' . route('my.dashboard') . '" class="db-header-workspace">Workspace</a>'], false)
            ->assertSee('class="db-appbar-dd db-appbar-account db-header-account"', false)
            ->assertSee('<span class="db-appbar-avatar" aria-hidden="true">A</span>', false)
            ->assertDontSee('db-usermenu-panel', false)          // the old menu is gone
            ->assertDontSee('>My contributions</a>', false);     // its links live in the Workspace
        $mine = $this->signedInAs($ada)->get('/my/account')->assertOk();
        $this->assertSame($this->accountPanel($mine->getContent()), $this->accountPanel($public->getContent()),
            'the public header carries the very same account menu as /my');
    }

    public function test_signed_out_the_header_sign_in_goes_to_the_dashboard_not_back_to_the_page(): void
    {
        $page = $this->get('/about')->assertOk();
        $page->assertSee('<a class="db-usermenu-signin" href="' . route('identity.signin') . '">Sign in</a>', false)
            ->assertDontSee('db-header-workspace', false)->assertDontSee('is-signed-in', false);
        // The one other sign-in link is "Report a problem"'s, which DOES return to this page
        // (sub/report-problem: the report is about it); nothing else asks to come back.
        $this->assertSame([e(route('identity.signin', ['return' => '/about#report']))],
            array_values(array_unique(array_filter(
                preg_match_all('/href="([^"]*return=[^"]*)"/', $page->getContent(), $m) ? $m[1] : []))));
        // a page that ASKS for sign-in still returns to itself
        $this->get('/my/account')->assertRedirect(route('identity.signin', ['return' => '/my/account']));
    }

    public function test_identity_off_the_header_has_no_account_and_no_workspace_button(): void
    {
        config(['identity.enabled' => false]);
        $this->get('/about')->assertOk()->assertDontSee('db-header-workspace', false)
            ->assertDontSee('db-appbar-account', false)->assertDontSee('Sign in</a>', false);
    }

    private const SITE_STATUS = ['project' => 'digital-services',
        'live' => ['id' => 4, 'sha256' => 'c274fd42ea22817b78bfe4368dd4857ab4fc0c8cb8c7eda461810284d4a0b4ea', 'git_commit' => '5826c541aaaa', 'stored_at' => '2026-10-11', 'published_at' => '2026-10-11'],
        'latest' => ['id' => 5, 'sha256' => 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', 'git_commit' => 'abcdef1234', 'stored_at' => '2026-10-11'],
        'latest_is_live' => false, 'versions' => 5];

    private function liveSite(): array
    {
        return json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
    }

    private const SITE_CONTENT = ['documents' => [], 'pages' => [], 'config' => ['project' => ['name' => 'Digital Services']]];

    public function test_manage_site_shows_its_live_site_and_an_admin_a_newer_version_to_preview(): void
    {
        // Split from the project's tasks (docs/ONE-MENU-PLAN.md §3): /my/projects/{slug}/site.
        $this->api(self::ANSWER, ['/project-sites/digital-services' => $this->liveSite(),
                                  '/project-sites/digital-services/content' => self::SITE_CONTENT,
                                  '/project-sites/digital-services/status' => self::SITE_STATUS]);
        $admin = $this->person('Ada', ['admin']);
        $this->signedInAs($admin)->get('/my/projects/digital-services')->assertOk()->assertDontSee('3 documents, 5 open questions')
            ->assertSee('href="' . route('my.project.site.home', ['project' => 'digital-services']) . '"', false);
        // It opens on its Dashboard (docs/MANAGE-SITE-REDESIGN-PLAN.md): the live site and who reads it.
        $site = $this->signedInAs($admin)->get('/my/projects/digital-services/site')->assertOk()
            ->assertDontSee('data-label="Manage site"', false)
            ->assertSee('aria-current="page">Dashboard</a>', false);
        // Manage site's own tabs hold no Tasks tab (the Workspace row's Tasks is the person's, /my/tasks).
        $tabs = substr($site->getContent(), strpos($site->getContent(), 'aria-label="Manage site:'));
        $this->assertStringNotContainsString('>Tasks</a>', substr($tabs, 0, strpos($tabs, '</nav>') ?: strlen($tabs)));
        $site->assertSee('Your site')
            ->assertSee('href="' . route('project-site', ['project' => 'digital-services']) . '"', false)
            ->assertSee('Public: anyone can read it');
        // Settings › Advanced: what is live exactly, and for an admin a newer stored version.
        $this->signedInAs($admin)->get('/my/projects/digital-services/site/settings')->assertOk()
            ->assertSee('3 pages written here, 5 open questions')
            ->assertSee('3 sample')
            ->assertSee('href="' . route('project-site.preview', ['project' => 'digital-services', 'version' => 5]) . '"', false);
    }

    public function test_a_volunteers_work_links_the_site_but_never_manage_site_and_the_status_is_not_asked(): void
    {
        $this->api(self::ANSWER, ['/project-sites' => ['projects' => [['project' => 'digital-services', 'name' => 'Digital Services', 'tagline' => '']]],
                                  '/project-sites/digital-services' => $this->liveSite(),
                                  '/project-sites/digital-services/status' => self::SITE_STATUS]);
        $vol = $this->person('Val', ['volunteer']);
        $this->signedInAs($vol)->get('/my/projects/digital-services')->assertOk()
            ->assertSee('View site')->assertDontSee('Manage site')->assertDontSee('preview version');
        $this->assertNotContains('/project-sites/digital-services/status', $this->uris());
    }

    public function test_a_member_finds_your_work_in_the_sites_band_and_no_one_else_does(): void
    {
        // The left menu no longer lists a member's Your work (owner, 2026-11-04): the site's
        // band offers it to its members, decided per request.
        $this->api(self::ANSWER, ['/project-sites/sample-site' => $this->liveSite()]);
        $link = 'href="' . route('my.project', ['project' => 'sample-site']) . '" class="ps-your-work"';
        $this->get('/sites/sample-site')->assertOk()->assertDontSee($link, false);
        $this->signedInAs($this->person('Val', ['volunteer']))->get('/sites/sample-site')->assertOk()->assertDontSee($link, false);
        $mem = $this->person('Mem', []);
        DB::connection('accounts')->table('grants')->insert(['person_id' => $mem, 'role' => 'volunteer',
            'scope' => 'project:sample-site', 'granted_at' => now()]);
        $this->signedInAs($mem)->get('/sites/sample-site')->assertOk()->assertSee($link, false);
        $this->signedInAs($this->person('Ada', ['admin']))->get('/sites/sample-site')->assertOk()->assertSee($link, false);
    }

    public function test_a_project_with_no_site_shows_no_panel(): void
    {
        $this->api(self::ANSWER, ['/project-sites/digital-services/content' => self::SITE_CONTENT]);  // no manifest
        $admin = $this->person('Ada', ['admin']);
        $this->signedInAs($admin)->get('/my/projects/digital-services/site')->assertOk()->assertSee('Not live yet.');
    }

    public function test_a_preview_is_for_the_sites_managers_only(): void
    {
        // Review 2026-11-22 U11: the site's managers too (the api decides who manages it).
        $preview = $this->liveSite();
        $preview['version'] = ['id' => 5, 'sha256' => str_repeat('b', 64), 'git_commit' => 'abcdef1234', 'published_at' => null];
        $this->api(self::ANSWER, ['/project-sites/digital-services/versions/5' => ['__status' => 403, '__body' => ['detail' => 'managers only']]]);
        $this->get('/sites/digital-services/preview/5')->assertRedirect();
        $this->signedInAs($this->person('Val', ['volunteer']))->get('/sites/digital-services/preview/5')->assertForbidden();
        $this->api(self::ANSWER, ['/project-sites/digital-services/versions/5' => $preview]);
        $admin = $this->person('Ada', ['admin']);
        $this->signedInAs($admin)->get('/sites/digital-services/preview/5')->assertOk()
            ->assertSee('Preview of version 5')
            ->assertSee('<meta name="robots" content="noindex, nofollow" />', false)
            ->assertSee('href="' . route('project-site.preview-document', ['project' => 'digital-services', 'version' => 5, 'doc' => 'overview']) . '"', false);
        $this->signedInAs($admin)->get('/sites/digital-services/preview/5/reviewing-renewals')->assertOk()
            ->assertSee('Preview of version 5')->assertDontSee('This page as markdown');
    }

    public function test_the_private_preview_draws_the_versions_own_artifacts(): void
    {
        // Re-review 2026-11-23 C1: the managers' preview read artifacts from the LIVE site, so a new
        // or changed one was missing from "Preview the waiting changes" (and its page was a 404).
        $sha = str_repeat('e', 64);
        $preview = $this->liveSite();
        $preview['version'] = ['id' => 5, 'sha256' => str_repeat('b', 64), 'git_commit' => 'abcdef1234', 'published_at' => null];
        $preview['manifest']['project']['artifacts'] = [['slug' => 'new-table', 'title' => 'New table', 'status' => 'draft',
            'artifact' => ['sha256' => $sha, 'kind' => 'table', 'version' => 1, 'restricted' => false]]];
        $preview['fragments']['overview'] = ($preview['fragments']['overview'] ?? '') . "\n<p>{{artifact:new-table}}</p>\n";
        $body = ['sha256' => $sha, 'page' => ['kind' => 'table', 'title' => 'New table', 'byline' => 'A Databook reader', 'version' => 1,
            'version_date' => null, 'caption' => 'Sample caption only', 'filtered' => false, 'rows_saved' => 1, 'rows_matching' => 1, 'as_of' => null,
            'table' => ['kind' => 'table', 'id' => 'sp1', 'title' => 'New table', 'columns' => [['key' => 'v', 'label' => 'Vendor', 'format' => 'text']],
                        'rows' => [['v' => 'Sample Carting']]]]];
        $this->api(self::ANSWER, ['/project-sites/digital-services/versions/5/artifacts/' . $sha => $body,
                                  '/project-sites/digital-services/versions/5' => $preview]);
        $admin = $this->person('Ada', ['admin']);
        $doc = $this->signedInAs($admin)->get('/sites/digital-services/preview/5/overview')->assertOk()->getContent();
        $this->assertStringContainsString('Sample caption only', $doc, 'the new artifact is in the document');
        $this->assertStringNotContainsString('{{artifact:', $doc);
        $this->signedInAs($admin)->get('/sites/digital-services/preview/5/new-table')->assertOk()->assertSee('Sample caption only');
    }

    public function test_a_projects_moderation_has_manage_sites_frame_and_its_pages_one_tab_title_form(): void
    {
        // Re-review 2026-12-04 N11: Moderation in the frame Manage site and Members share (workspace/site/_head), its
        // trail Tasks / the project / Moderation, Moderation in the one tab row; one sentence of intro. N12: every page
        // of a project titled "<Page> · <Project> · Databook".
        $this->api(self::ANSWER);
        $rev = $this->person('Rev', []);
        foreach (['digital-services', 'civil-service-reform'] as $slug)
            DB::connection('accounts')->table('grants')->insert(['person_id' => $rev, 'role' => 'manager', 'scope' => "project:$slug", 'granted_at' => now()]);
        $eyebrow = fn (string $html) => preg_match('#<div class="db-eyebrow">(.*?)</div>#s', $html, $m)
            ? trim(preg_replace('/\s+/', ' ', strip_tags($m[1]))) : null;
        $siteTabs = function (string $html): array {
            preg_match('#<div class="db-tabs-wrap is-scroll[^"]*"[^>]*>(.*?)</div>#s', $html, $m);
            preg_match_all('#<a href="[^"]+"([^>]*)>([^<]+)#', $m[1] ?? '', $t, PREG_SET_ORDER);
            return array_map(fn ($x) => (str_contains($x[1], 'is-active') ? '*' : '') . trim($x[2]), $t);
        };
        $mod = $this->signedInAs($rev)->get('/my/projects/digital-services/moderation')->assertOk()->getContent();
        $this->assertSame('Tasks / Digital Services / Moderation', $eyebrow($mod));
        $this->assertSame(['Dashboard', 'Pages', 'Questions', 'Menu', 'Members', '*Moderation', 'History'], $siteTabs($mod));
        $this->assertStringContainsString('<p class="db-ws-hub-intro">Check what volunteers contributed to Digital Services before it counts.</p>', $mod);
        $this->assertStringNotContainsString('and nothing else', $mod);
        $this->assertStringNotContainsString('aria-label="Your work: ', $mod);
        $this->assertStringNotContainsString('<nav class="db-ws-tabs"', $mod, 'no project row over it');
        $this->assertStringContainsString('<title>Moderation · Digital Services · Databook</title>', $mod);
        // Members: the same row, Moderation in it, and the same title form
        $mem = $this->signedInAs($rev)->get('/my/projects/digital-services/members')->assertOk()->getContent();
        $this->assertSame(['Dashboard', 'Pages', 'Questions', 'Menu', '*Members', 'Moderation', 'History'], $siteTabs($mem));
        $this->assertSame('Tasks / Digital Services / Manage site / Members', $eyebrow($mem));
        $this->assertStringContainsString('<title>Members · Digital Services · Databook</title>', $mem);
        // a project with no moderation queue has no Moderation tab
        $this->assertNotContains('Moderation', $siteTabs($this->signedInAs($rev)->get('/my/projects/civil-service-reform/members')->assertOk()->getContent()));
        // the project's Your work: the same form
        $this->signedInAs($rev)->get('/my/projects/digital-services')->assertOk()
            ->assertSee('<title>Tasks · Digital Services · Databook</title>', false);
        // a project name that holds "Databook" still gets the site's name (the m3 rule left it bare)
        $this->assertSame('Members · Improve Databook AI · Databook', \App\Custom\TabTitle::project('Members', 'Improve Databook AI'));
        $this->assertSame('Members · Improve Databook AI · Databook', \App\Custom\TabTitle::workspace(\App\Custom\TabTitle::project('Members', 'Improve Databook AI')));
        // the site's 404 is a public page: the public form (TabTitle::page)
        $this->get('/no-such-page-here')->assertNotFound()->assertSee('<title>Page not found · Databook NYC</title>', false);
    }
}
