<?php

namespace Tests\Feature;

use App\Custom\SiteNav;
use App\Custom\SiteShell;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The one site shell's trial (docs/SITE-SHELL-AND-CHAT-PLAN.md §5, C1): off by
 * default; for signed-in people only, never a signed-out reader; admins first when
 * SITE_SHELL=admin; a person can step back to the classic layout; a shell page is
 * never shared by a cache; and its nav comes from the one owner, App\Custom\SiteNav.
 *
 * /glossary is the page under test: it makes no api call of its own.
 */
class SiteShellTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private $server;
    private string $body = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => 'https://accounts.test/',
            'cache.default' => 'array',
            'site.shell' => 'off',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        // WorkspaceNav memoises each person's sites for the request; one test process
        // serves many tests (and person ids restart at 1), so start from none.
        (new \ReflectionProperty(\App\Custom\WorkspaceNav::class, 'sitesMemo'))->setValue(null, []);
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        // The menus read the Workspace's queues and the project sites: one stub answers both.
        $this->body = tempnam(sys_get_temp_dir(), 'apibody');
        file_put_contents($this->body, json_encode(['queues' => [], 'projects' => [
            ['project' => 'digital-services', 'name' => 'Digital Services', 'tagline' => 'How the City buys technology'],
            ['project' => 'civil-service-reform', 'name' => 'Civil Service Reform', 'tagline' => 'Hiring'],
        ]]));
        $port = $this->startStubApi(['API_RECORDER_LOG' => '/dev/null', 'API_RECORDER_STATUS' => '200',
                                     'API_RECORDER_BODY' => $this->body]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        if ($this->body && file_exists($this->body))
            unlink($this->body);
        parent::tearDown();
    }

    private function person(string $name, array $roles): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]);
        return $id;
    }

    private function signedInAs(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id",
            'access_expires_at' => time() + 3600]]);
    }

    private function assertShell($page): void
    {
        $page->assertOk()->assertSee('class="db-ws db-site-shell is-topnav"', false)
            ->assertDontSee('class="container db-header-inner"', false)->assertDontSee('class="db-footer"', false)
            ->assertSee('id="registered-amount"', false)                   // the page itself is unchanged
            // the shell's footer (owner, 2026-10-27): light, the newsletter, Sources and methods
            ->assertSee('class="db-site-footer"', false)->assertSee('id="newsletter-email"', false)
            ->assertSee('href="' . route('about.methods') . '"', false)->assertDontSee('class="db-ws-footnote"', false);
        $cc = (string) $page->headers->get('Cache-Control');
        $this->assertStringContainsString('private', $cc);
        $this->assertStringContainsString('no-store', $cc);
    }

    private function assertClassic($page): void
    {
        $page->assertOk()->assertSee('class="container db-header-inner"', false)->assertSee('class="db-footer"', false)
            ->assertDontSee('db-site-shell', false)->assertSee('id="registered-amount"', false)
            // the classic layout keeps its header, no left menu, for now (owner, 2026-10-29)
            ->assertDontSee('id="wsRail"', false);
        $this->assertStringNotContainsString('no-store', (string) $page->headers->get('Cache-Control'));
    }

    public function test_the_shell_keeps_a_key_pages_no_transform(): void
    {
        // Review 2026-11-22 S6: the shell replaced Cache-Control, dropping a key page's
        // no-transform, so Cloudflare could inject its beacon into a preview page.
        config(['site.shell' => 'signed_in']);
        $req = \Illuminate\Http\Request::create('/preview/' . str_repeat('k', 43));
        $req->attributes->set('me', ['id' => 1, 'roles' => []]);
        $out = (new \App\Http\Middleware\SiteShellPrivate)->handle($req,
            fn () => \App\Custom\SharedPage::headers(response('x')));
        $cc = (string) $out->headers->get('Cache-Control');
        foreach (['private', 'no-store', 'no-transform'] as $d)
            $this->assertStringContainsString($d, $cc);
    }

    public function test_the_shell_is_off_by_default_for_everyone(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $this->assertClassic($this->signedInAs($ada)->get('/glossary'));
        $this->assertClassic($this->get('/glossary'));
        $this->signedInAs($ada)->get('/glossary')->assertDontSee(route('site-layout'), false);
        config(['site.shell' => 'everyone']);                                 // a typo is not an open door
        $this->assertSame('off', SiteShell::rollout());
        $this->assertClassic($this->signedInAs($ada)->get('/glossary'));
    }

    public function test_signed_in_people_get_the_shell_and_a_signed_out_reader_never_does(): void
    {
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        $this->assertShell($this->signedInAs($vol)->get('/glossary'));
        $this->flushSession();                     // withSession carries over: sign out first
        $this->assertClassic($this->get('/glossary'));
        // Identity off: nobody is signed in, so nobody gets it.
        config(['identity.enabled' => false]);
        $this->assertClassic($this->signedInAs($vol)->get('/glossary'));
    }

    public function test_the_admin_rollout_is_admins_only(): void
    {
        config(['site.shell' => 'admin']);
        $this->assertShell($this->signedInAs($this->person('Ada', ['admin']))->get('/glossary'));
        $this->assertClassic($this->signedInAs($this->person('Vic', ['volunteer']))->get('/glossary'));
    }

    public function test_a_person_steps_back_to_the_classic_layout_and_forward_again(): void
    {
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        // The switch is on the Account page (owner, 2026-11-09), never in the account menu.
        $this->signedInAs($vol)->get('/glossary')->assertDontSee(route('site-layout'), false)
            ->assertDontSee('Back to the classic layout');
        // Two choices (owner, 2026-11-13: the left menu is retired): the new layout (its top menu), classic.
        $this->signedInAs($vol)->get('/my/account')
            ->assertSee('action="' . route('site-layout') . '"', false)
            ->assertSee('value="new" id="layout-new" checked', false)
            ->assertDontSee('id="layout-top"', false)->assertDontSee('menu on the left')
            ->assertSee('value="classic" id="layout-classic"', false);
        $r = $this->signedInAs($vol)->from('/my/account')->post(route('site-layout'), ['layout' => 'classic']);
        $r->assertRedirect('/my/account')->assertCookie(SiteShell::COOKIE, SiteShell::CLASSIC)->assertCookieExpired(SiteShell::NAV_COOKIE);
        $this->assertClassic($this->signedInAs($vol)->withCookie(SiteShell::COOKIE, SiteShell::CLASSIC)->get('/glossary'));
        $this->signedInAs($vol)->withCookie(SiteShell::COOKIE, SiteShell::CLASSIC)->get('/my/account')
            ->assertSee('value="classic" id="layout-classic" checked', false);
        $this->signedInAs($vol)->post(route('site-layout'), ['layout' => 'new'])
            ->assertCookieExpired(SiteShell::COOKIE)->assertCookieExpired(SiteShell::NAV_COOKIE);
        // an old form's `top` is the new layout now, and the old opt-in cookie is cleared
        $this->signedInAs($vol)->post(route('site-layout'), ['layout' => 'top'])
            ->assertCookieExpired(SiteShell::COOKIE)->assertCookieExpired(SiteShell::NAV_COOKIE);
        $this->signedInAs($vol)->post(route('site-layout'), ['layout' => 'shiny'])->assertStatus(422);
        // Off-site referrers never become a redirect target.
        $this->signedInAs($vol)->from('https://elsewhere.example/x')->post(route('site-layout'), ['layout' => 'classic'])
            ->assertRedirect(route('root'));
    }

    public function test_the_top_menu_prototype_puts_data_projects_and_about_in_the_app_bar(): void
    {
        // Owner, 2026-11-09: Data, Projects and About in the app bar left of the search; under it
        // a row of the open one's children, always shown (the home page shows every Data section);
        // a section's pages drop down from that row. The left rail steps aside on a laptop.
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        // Owner, 2026-11-13: "we should deprecate the left side menu": the top menu without any cookie
        $plain = $this->signedInAs($vol)->get('/procurement/contracts')->getContent();
        $this->assertStringContainsString('class="db-topnav"', $plain, 'the top menu is the menu, no opt-in');
        $this->assertStringContainsString('class="db-ws db-site-shell is-topnav"', $plain, 'the rail steps aside at laptop width');
        $top = fn (string $u) => $this->signedInAs($vol)->withCookie(SiteShell::NAV_COOKIE, SiteShell::TOP)->get($u)->assertOk()->getContent();
        $html = $top('/procurement/contracts');
        $bar = substr($html, strpos($html, '<header class="db-appbar'), strpos($html, '</header>') - strpos($html, '<header class="db-appbar'));
        $this->assertStringContainsString('db-appbar db-site-appbar is-topnav', $bar);
        $this->assertLessThan(strpos($bar, 'class="db-appbar-search"'), strpos($bar, 'class="db-topnav"'), 'left of the search');
        foreach (['City Government', 'Projects', 'Maps', 'About'] as $label)
            $this->assertMatchesRegularExpression('#class="db-topnav-link[^"]*"[^>]*>' . $label . '</a>#', $bar);
        $this->assertMatchesRegularExpression('#class="db-topnav-link is-current"[^>]*>City Government</a>#', $bar);
        // the second row: Data's sections, shown without a click, Procurement current with its pages
        $row = substr($html, strpos($html, '<nav class="db-subnav"'));
        $this->assertLessThan(strpos($html, 'id="wsMain"'), strpos($html, '<nav class="db-subnav"'), 'under the app bar, above the page');
        foreach (['News', 'Organizations', 'Jobs', 'Districts', 'Finances', 'Procurement'] as $section)
            $this->assertMatchesRegularExpression('#<a href="[^"]*"[^>]*>\s*' . $section . '\b#', $row, $section);
        $this->assertMatchesRegularExpression('#<li class="db-subnav-item is-current has-pages">\s*<a href="[^"]*/procurement"#', $row);
        $this->assertMatchesRegularExpression('#<ul class="db-subnav-pages">.*?<li class="is-current"><a href="[^"]*/procurement/contracts" aria-current="page">Contracts</a>#s', $row);
        $this->assertStringContainsString('class="db-ws db-site-shell is-topnav"', $html, 'the rail steps aside (CSS, laptop width)');
        // the home page opens Data: its sections are the row
        $home = $top('/');
        $this->assertStringContainsString('<nav class="db-subnav" aria-label="City Government">', $home);
        // About's pages are its row
        $this->assertStringContainsString('<nav class="db-subnav" aria-label="About">', $top('/about/methods'));
        // without the shell (classic) the cookie does nothing
        $classic = $this->signedInAs($vol)->withCookie(SiteShell::COOKIE, SiteShell::CLASSIC)->withCookie(SiteShell::NAV_COOKIE, SiteShell::TOP)->get('/procurement/contracts')->getContent();
        $this->assertStringNotContainsString('class="db-topnav"', $classic);
    }

    public function test_the_top_menus_data_row_puts_the_most_read_sections_first_and_only_there(): void
    {
        // Owner, 2026-11-09: in the TOP menu, Data's sections by reading time (SiteNav::TOP_DATA_ORDER);
        // the classic header and the left rail keep their order. News leads, left of Jobs (owner, 2026-12-08).
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        $html = $this->signedInAs($vol)->withCookie(SiteShell::NAV_COOKIE, SiteShell::TOP)->get('/')->assertOk()->getContent();
        $row = substr($html, strpos($html, '<nav class="db-subnav" aria-label="City Government">'));
        $row = substr($row, 0, strpos($row, '</nav>'));
        preg_match_all('#<li class="db-subnav-item[^"]*">\s*<a href="[^"]*"[^>]*>\s*([A-Z][A-Za-z ]+?)\s*(?:<i|</a>)#', $row, $m);
        $this->assertSame(['News', 'Jobs', 'Organizations', 'Procurement', 'Capital Projects', 'People',
            'Districts', 'Schools', 'Finances'], $m[1]);
        // the one shared list is untouched: the rail (and classic header) still read it in its order,
        // so a signed-out reader's header is as it was: News, Organizations, People, Jobs, …
        $this->assertSame('notices', \App\Custom\SiteNav::dataSections()[0][0]);
        $this->assertSame(['News', 'Organizations', 'People', 'Jobs'], array_slice(array_column(\App\Custom\SiteNav::headerNav(), 0), 0, 4));
        // every Data section is in the order, so none falls to the end by accident
        $this->assertEqualsCanonicalizing(array_column(\App\Custom\SiteNav::dataSections(), 0), \App\Custom\SiteNav::TOP_DATA_ORDER);
    }

    public function test_hovering_a_top_menu_item_shows_its_row_over_the_pages_own(): void
    {
        // Owner, 2026-11-13: hovering a bar item shows its submenu "as an overlay of the same horizontal
        // menu that is used when a user clicks": ITS row, drawn from the row's own partial, over the
        // page's row; a section's pages drop down from it as the row's do. Maps has none.
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        $html = $this->signedInAs($vol)->get('/about/methods')->assertOk()->getContent();
        $bar = substr($html, strpos($html, '<nav class="db-topnav"'));
        $bar = substr($bar, 0, strpos($bar, '</nav>'));
        // Maps has a row since it has a second map (2026-11-18: the overview and Capital Planning)
        $this->assertSame(4, substr_count($bar, 'class="db-topnav-item has-menu"'), 'City Government, Projects, Maps and About');
        $this->assertSame(4, substr_count($bar, 'class="db-subnav db-subnav-peek"'));
        $gov = substr($bar, strpos($bar, '<div class="db-subnav db-subnav-peek" role="group" aria-label="City Government">'));
        $gov = substr($gov, 0, strpos($gov, 'class="db-topnav-item'));
        preg_match_all('#<li class="db-subnav-item[^"]*">\s*<a href="[^"]*"[^>]*>\s*([A-Z][A-Za-z ]+?)\s*(?:<i|</a>)#', $gov, $m);
        $this->assertSame(['News', 'Jobs'], array_slice($m[1], 0, 2), "the row's order: News, then the most read (2026-12-08)");
        $this->assertStringContainsString('<ul class="db-subnav-pages">', $gov, "a section's pages drop down");
        $this->assertStringContainsString('aria-label="Maps">', $bar, "Maps' row lists its other maps");
        // About's overlay IS the row this page draws: one partial, the same markup
        $about = substr($bar, strpos($bar, 'aria-label="About">') + strlen('aria-label="About">'));
        $about = trim(substr($about, 0, strpos($about, '</div>')));
        $row = substr($html, strpos($html, '<nav class="db-subnav" aria-label="About">') + strlen('<nav class="db-subnav" aria-label="About">'));
        $row = trim(substr($row, 0, strpos($row, '</nav>')));
        $this->assertSame(preg_replace('/\s+/', ' ', $row), preg_replace('/\s+/', ' ', $about), 'the overlay is the same row');
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString('.db-topnav-item:hover > .db-subnav-peek, .db-topnav-item:focus-within > .db-subnav-peek', $css);
    }

    public function test_maps_draws_its_row_of_maps_and_its_title_lines_up(): void
    {
        // Owner, 2026-11-13: Map's title sat 46px higher than Projects' and About's (Maps had no row
        // under the bar, so it drew an empty band of the row's height); the page reads "Maps", the
        // menu's word. Since 2026-11-18 Maps has a second map (Capital Planning), so it draws a real row,
        // as Projects and About do, and the title lines up for the same reason theirs does.
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        $map = $this->signedInAs($vol)->get('/maps')->assertOk()->getContent();
        $this->assertStringContainsString('<nav class="db-subnav" aria-label="Maps">', $map);
        $this->assertStringContainsString('Capital Planning', $map);
        $this->assertStringNotContainsString('db-subnav-empty', $map);
        // What's here leads the row and is lit on /maps, the default map (owner, 2026-11-19)
        $row = explode('</nav>', explode('<nav class="db-subnav" aria-label="Maps">', $map)[1])[0];
        $this->assertLessThan(strpos($row, 'Capital Planning'), strpos($row, 'What&#039;s here'));
        $this->assertMatchesRegularExpression('/aria-current="page"[^>]*>\s*What&#039;s here|What&#039;s here[^<]*<\/a>/', $row);
        // Since 2026-11-19 /maps is What's here, the default map, headed by its map shell's card
        $this->assertStringContainsString('<h1 class="db-mapshell-title"><i class="bi bi-geo-alt" aria-hidden="true"></i>What&#039;s here</h1>', $map);
        $this->assertStringContainsString('<title>What&#039;s here · Maps', $map);
        // an area with a row draws the row, never the empty band
        $about = $this->signedInAs($vol)->get('/about')->assertOk()->getContent();
        $this->assertStringNotContainsString('db-subnav-empty', $about);
        $this->assertStringContainsString('<nav class="db-subnav" aria-label="About">', $about);
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString('.db-subnav.db-subnav-empty { position: static; }', $css);
    }

    public function test_the_top_menu_works_by_touch_tucks_its_row_and_drops_the_repeated_trail(): void
    {
        // Owner, 2026-11-09: a tablet (no hover) opens a section's pages on the first tap and
        // follows the link on the second; the row slides away scrolling down and back scrolling
        // up; with the rows on, the Data trail above a title would repeat them, so it hides.
        $view = file_get_contents(resource_path('views/components/db/top-menu.blade.php'));
        $this->assertStringContainsString("window.matchMedia('(hover: none)')", $view);
        $this->assertStringContainsString("if (li.classList.contains('is-open')) return;          // second tap: go", $view);
        $this->assertStringContainsString("e.preventDefault();", $view);
        $this->assertStringContainsString("row.classList.toggle('is-tucked', y > last && y > row.offsetHeight * 2);", $view);
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString(".db-subnav-item.is-open > .db-subnav-pages { display: block; }", $css);
        $this->assertStringContainsString(".db-subnav.is-tucked { transform: translateY(-100%); }", $css);
        $this->assertStringContainsString("@media (min-width: 992px) { body:has(.db-topnav) .db-page-head-trail { display: none; } }", $css);
        // the script rides only with the top menu (never on the classic layout's pages)
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        // (the default first: a test's withCookie stays on for the requests after it)
        $this->assertStringContainsString("'(hover: none)'", $this->signedInAs($vol)->get('/procurement/contracts')->getContent());
        $this->assertStringNotContainsString("'(hover: none)'", $this->signedInAs($vol)->withCookie(SiteShell::COOKIE, SiteShell::CLASSIC)->get('/procurement/contracts')->getContent());
    }

    public function test_the_app_bar_has_no_menus_and_the_left_menu_shows_the_current_page(): void
    {
        // One left menu (docs/ONE-MENU-PLAN.md): the app bar keeps the menu button, the brand,
        // search, the person's own tools and the account; City Government · Projects · Maps · About are the
        // left menu's, the same for every viewer (owner, 2026-11-04).
        config(['site.shell' => 'signed_in']);
        $html = $this->signedInAs($this->person('Vic', ['volunteer']))->get('/glossary')->getContent();
        $this->assertStringNotContainsString('db-appbar-link', $html);
        $rail = substr($html, strpos($html, 'id="wsRail"'));
        $rail = substr($rail, 0, strpos($rail, '</nav>'));
        $this->assertStringContainsString('aria-label="Databook"', $html);
        $this->assertMatchesRegularExpression('#class="db-ws-link db-ws-child db-ws-depth-1 is-active" href="' . preg_quote(route('glossary'), '#') . '" aria-current="page" data-label="Glossary"#', $rail);
        $this->assertStringNotContainsString('data-label="Workspace"', $rail);
        $this->assertStringNotContainsString('data-label="Dashboard"', $rail, "the dashboard is the bar's (and the Workspace row's)");
        $this->assertMatchesRegularExpression('#href="' . preg_quote(route('my.dashboard'), '#') . '"[^>]*>\s*<span>Feed</span>#', $html);
    }

    public function test_the_capital_storys_tab_is_first_and_marked_on_its_page(): void
    {
        // "Introduction" (was "Capital", last): its active test read the retired
        // /projects/capital path, so it never lit on /projects/about.
        $this->railAt('/projects/about');
        $items = SiteNav::sections()['projects']['items'];
        $this->assertSame(['Introduction', route('capital')], [$items[0][0], $items[0][1]]);
        $this->assertTrue($items[0][2]);
        $this->assertSame(1, count(array_filter($items, fn ($i) => $i[1] === route('capital'))), 'listed once');
    }

    /** The one left menu (signed out), for a request at `$path`. */
    private function railAt(string $path, ?array $frame = null): array
    {
        $req = Request::create($path);
        $route = app('router')->getRoutes()->match($req);
        $route->bind($req);
        $req->setRouteResolver(fn () => $route);
        $this->app->instance('request', $req);
        \Illuminate\Support\Facades\Request::clearResolvedInstance('request');
        return SiteNav::menu($frame);
    }

    private static function item(array $items, string $key): ?array
    {
        foreach ($items as $i) {
            if ($i['key'] === $key)
                return $i;
            if ($hit = self::item($i['children'] ?? [], $key))
                return $hit;
        }
        return null;
    }

    public function test_the_data_menu_is_the_sections_with_the_current_one_open(): void
    {
        $menu = $this->railAt('/procurement/contracts');
        $data = self::item($menu['items'], 'data');
        // Finances before Procurement (owner, 2026-10-27; docs/FINANCES-SECTION-PLAN.md).
        $this->assertSame(['News', 'Organizations', 'People', 'Jobs', 'Capital Projects', 'Schools', 'Districts', 'Finances', 'Procurement'],
            array_column($data['children'], 'label'));
        $this->assertSame(['data', 'data:procurement', 'data:procurement:2'], $menu['trail']);
        $proc = $data['children'][8];
        $this->assertSame('Contracts', $proc['children'][1]['label'], "Procurement's Dashboard is the section item itself");
        // The Digital Services analysis is a project: under Projects, never under Procurement.
        $this->assertNotContains('Digital Services Analysis', array_column($proc['children'], 'label'));
        // Every other section page is in the menu, same href: one owner.
        foreach (SiteNav::sections() as $key => $section) {
            if ($key === 'about')
                continue;
            $item = self::item($menu['items'], "data:$key");
            // ...but a section's overview, which is the section's own item (OneMenuTest), and the
            // Digital Services analysis (a project). A page with pages of its own (News › Notices) is listed.
            $pages = array_values(array_filter($section['items'], fn ($p) => $p[1] !== route('research.digital-reform')
                && $p[0] !== (['notices' => 'Front page', 'jobs' => 'Dashboard', 'projects' => 'Introduction', 'finances' => 'Overview', 'procurement' => 'Dashboard'][$key] ?? null)));
            $this->assertSame(array_map(fn ($p) => $p[1], $pages), array_column($item['children'], 'href'), $key);
        }
        $this->assertSame('data', SiteNav::area());
        $this->railAt('/sites/digital-services/products');
        $this->assertSame('projects', SiteNav::area());
    }

    public function test_the_menu_opens_the_framed_project_and_leaves_its_tools_to_the_site(): void
    {
        // The open project is the FRAME's, so an artifact without a {project} route parameter
        // (Civil Service Reform's Titles explorer) marks its site too. Its tools stay in the
        // site's grey rail (#1083), never in the left menu (docs/ONE-MENU-PLAN.md §2).
        $csr = ['slug' => 'civil-service-reform', 'name' => 'Civil Service Reform'];
        $menu = $this->railAt('/sites/civil-service-reform/titles', $csr);
        $this->assertSame(['projects', 'site:civil-service-reform'], $menu['trail']);
        $this->assertNull(self::item($menu['items'], 'site:civil-service-reform')['children'], 'signed out: no children, no tools');
        $menu = $this->railAt('/sites/civil-service-reform/questions', $csr + ['canEdit' => true]);
        $this->assertSame(['projects', 'site:civil-service-reform'], $menu['trail']);
        // Unframed (the api down), Digital Services' own routes still mark it, with its pages.
        $menu = $this->railAt('/sites/digital-services/products');
        $this->assertSame(['projects', 'site:digital-services', 'ds:' . route('research.digital-reform.products')], $menu['trail']);
        $this->assertSame('Home', self::item($menu['items'], 'site:digital-services')['children'][0]['label']);
    }

    public function test_in_the_shell_a_project_sites_way_back_reads_projects(): void
    {
        $f = ['slug' => 'civil-service-reform', 'name' => 'Civil Service Reform', 'active' => 'home', 'isHome' => true,
              'artifacts' => [['slug' => 'home', 'title' => 'Home', 'status' => 'public',
                               'href' => route('project-site', ['project' => 'civil-service-reform'])]]];
        $me = ['person_id' => $this->person('Vic', ['volunteer']), 'roles' => ['volunteer']];
        $render = fn () => view('project-site._frame', ['f' => $f, 'yieldName' => 'none', 'sideActive' => 'home', 'me' => $me])->render();

        config(['site.shell' => 'signed_in']);
        $html = $render();
        $this->assertStringContainsString('<a href="' . SiteNav::projectsHome($me) . '" class="ps-crumb-root" title="All projects"><span aria-hidden="true">&larr;</span> Projects</a>', $html);
        $this->assertStringNotContainsString('> Workspace</a>', $html);

        config(['site.shell' => 'off']);           // the classic layout reads the same (owner, 2026-10-23)
        $this->assertStringContainsString('class="ps-crumb-root" title="All projects"><span aria-hidden="true">&larr;</span> Projects</a>', $render());
        // The frame's grey Tools column draws in the shell too (owner, 2026-10-29): no shell rule hides it.
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertDoesNotMatchRegularExpression('/\.db-site[^{]*\.ps-tools[^{]*\{[^}]*display:\s*none/', $css);
        $this->assertStringContainsString('class="ps-tools-link', view('project-site._frame', ['f' => $f, 'yieldName' => 'none', 'sideActive' => 'home', 'me' => $me])->render());
    }

    public function test_all_projects_leads_to_the_projects_page_for_everyone(): void
    {
        $this->assertSame(route('sites'), SiteNav::projectsHome(null));
        $this->assertSame(route('sites'), SiteNav::projectsHome(['person_id' => 1]));
        $projects = self::item(SiteNav::menu(null)['items'], 'projects');
        $this->assertSame(route('sites'), $projects['href']);
        $this->assertNotContains(route('sites'), array_column($projects['children'], 'href'), 'the Projects item is its own home');
    }

    public function test_signed_in_the_projects_page_is_in_the_projects_area_and_never_shared(): void
    {
        config(['site.shell' => 'signed_in']);
        $page = $this->signedInAs($this->person('Vic', ['volunteer']))->get('/sites')->assertOk();
        $page->assertSee('class="db-ws db-site-shell is-topnav"', false)
            ->assertSee('aria-current="page" data-label="Projects"', false)
            ->assertSeeInOrder(['Digital Services', 'Civil Service Reform'])
            ->assertDontSee('Want to take part?')->assertSee('Answer a question');
        $this->assertStringContainsString('private', (string) $page->headers->get('Cache-Control'));
        $this->assertStringContainsString('no-store', (string) $page->headers->get('Cache-Control'));
    }

    public function test_the_data_sections_are_one_list_every_nav_reads(): void
    {
        $d = SiteNav::dataSections();
        $this->assertCount(9, $d);  // Finances, 2026-10-27
        // the classic header: the sections, then About
        $this->assertSame(array_map(fn ($x) => [$x[1], $x[2]], $d),
            array_map(fn ($h) => [$h[0], $h[1]], array_slice(SiteNav::headerNav(), 0, -1)));
        // the one left menu's Data: the same sections by key and href, labels as listed
        $data = self::item($this->railAt('/procurement/contracts')['items'], 'data');
        $this->assertSame(array_map(fn ($k) => "data:$k", array_column($d, 0)), array_column($data['children'], 'key'));
        // ...each opening its overview where it has one (Capital Projects: its Introduction)
        $this->assertSame(route('orgs'), $d[1][2], 'Organizations opens its overview, in the classic header too');
        $this->assertSame(array_replace(array_column($d, 2), [3 => '/jobs-dashboard', 4 => route('capital')]),
            array_column($data['children'], 'href'));
        $this->assertSame('Capital Projects', $data['children'][4]['label']);
    }

    public function test_digital_services_pages_read_as_the_site_names_them(): void
    {
        $ds = array_values(array_filter(SiteNav::sections()['procurement']['items'], fn ($i) => !empty($i[3])))[0][3];
        $this->assertSame(['Home', 'Story', 'Contracts', 'Products', 'Data', 'Master agreements', 'Opportunities', 'Agencies', 'Vendors'],
            array_column($ds, 0));
        $this->assertSame(route('research.digital-reform.story'), $ds[1][1]);
    }

    public function test_the_bar_has_a_search_icon_for_phones_and_sign_in_when_signed_out(): void
    {
        // owner, 2026-10-27: search and Sign in in the phone bar (the account icon when signed in)
        config(['identity.enabled' => true]);
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.appbar :me="null" />');
        $this->assertStringContainsString('class="db-appbar-icon db-appbar-phone-search" aria-label="Search Databook"', $out);
        $this->assertStringContainsString('href="' . route('search') . '"', $out);
        $this->assertStringContainsString('<a class="db-appbar-signin" href="' . route('identity.signin') . '">Sign in</a>', $out);
        config(['identity.enabled' => false]);
        $this->assertStringNotContainsString('Sign in', \Illuminate\Support\Facades\Blade::render('<x-db.appbar :me="null" />'),
            'identity off: nothing to sign in to');
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertMatchesRegularExpression('/@media \(max-width: 991\.98px\) \{[^}]*\}[^@]*\.db-appbar-icon \{ display: inline-flex; \}/s', $css,
            'the icon shows exactly where the bar hides its search');
    }

    public function test_nycha_is_an_organization_and_vendors_are_listed_once(): void
    {
        // owner, 2026-10-27: NYCHA leaves Procurement for Organizations (its pages are its org
        // profile); City Vendors leaves Organizations (it was Procurement's Vendors twice).
        $s = SiteNav::sections();
        $orgs = array_column($s['organizations']['items'], 1, 0);
        $this->assertSame(['City Agencies', 'City Org Chart', 'All Organizations', 'NYCHA'], array_keys($orgs));
        $this->assertSame(route('orgProfile', ['id' => 170020034, 'orgslug' => 'nyc-housing-authority']), $orgs['NYCHA']);
        $proc = array_column($s['procurement']['items'], 0);
        $this->assertNotContains('NYCHA', $proc);
        $hrefs = [];
        foreach ($s as $sec)
            foreach ($sec['items'] as $i)
                $hrefs[] = $i[1];
        $this->assertSame(1, count(array_keys($hrefs, route('procurement.vendors'))), 'Vendors is in one menu');
    }

    public function test_about_holds_its_pages_and_the_glossary_and_no_menu_holds_data_health(): void
    {
        $about = array_column(self::item(SiteNav::menu(null)['items'], 'about')['children'], 'label');
        // every About page but About's own home, which is the About item itself
        $this->assertSame(array_column(array_slice(SiteNav::aboutLinks(), 1), 'label'), $about);
        $this->assertSame(route('about'), SiteNav::aboutLinks()[0]['href']);
        $this->assertContains('Glossary', $about);
        $this->assertNotContains('Data health', $about);
        // Data health is a members-only page of the Ops site (owner, 2026-11-04), in no menu here
        $out = \Illuminate\Support\Facades\Blade::render('<x-db.account-menu :me="$me" />',
            ['me' => ['id' => 7, 'name' => 'V', 'email' => 'v@example.org', 'roles' => [], 'grants' => []]]);
        $this->assertStringNotContainsString('Data health', $out);
    }

    public function test_one_rule_shows_breadcrumbs_in_both_layouts_and_no_view_writes_its_own(): void
    {
        $trail = [[route('orgs'), 'Organizations'], ['', 'x']];
        $this->railAt('/organizations/agencies');                 // a section with its own page menu
        $this->assertFalse(SiteNav::showCrumbs($trail));
        $this->railAt('/organizations/agencies?from=civil-service-reform');
        $this->assertTrue(SiteNav::showCrumbs($trail), 'from a project site they lead back');
        $this->railAt('/procurement/contracts');
        $this->assertTrue(SiteNav::showCrumbs($trail));
        $this->assertFalse(SiteNav::showCrumbs([]));
        // both layouts ask SiteNav and draw the trail through ONE partial; only it writes one
        foreach (['sub/menubar', 'components/db/site-shell'] as $v) {
            $src = file_get_contents(resource_path("views/$v.blade.php"));
            $this->assertStringContainsString('SiteNav::showCrumbs(', $src, $v);
            $this->assertStringContainsString("@include('partials.page-crumbs'", $src, $v);
        }
        $writers = [];
        foreach (new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator(resource_path('views'))) as $f)
            if (str_ends_with($f->getFilename(), '.blade.php') && str_contains(file_get_contents($f->getPathname()), 'class="db-breadcrumb'))
                $writers[] = str_replace(resource_path('views') . '/', '', $f->getPathname());
        sort($writers);
        // ...and the Data pages' header (<x-db.page-head>, owner 2026-10-30), whose trail
        // replaces the chrome's: the chrome's is hidden while one shows (databook-components.css).
        $this->assertSame(['components/db/page-head.blade.php', 'partials/page-crumbs.blade.php'], $writers);
    }

    public function test_the_capital_trail_is_the_navs(): void
    {
        $B = \App\Custom\Breadcrumbs::class;
        $this->assertSame([[route('projects'), 'Capital Projects']], $B::projects());
        $capitalTab = collect(SiteNav::sections()['projects']['items'])->firstWhere(1, route('capital'))[0];
        $this->assertSame([[route('projects'), 'Capital Projects'], [route('capital'), $capitalTab]], $B::capital());
        $this->assertSame([route('projects'), 'Capital Projects'], $B::prjTypes()[0]);
        $this->assertSame([route('projects'), 'Capital Projects'], $B::orgPrj(1, 'Org', 's', 'S', 'P1', 'Proj')[0]);
        $this->assertSame('City Agencies', $B::orgs()[1][1]);
        // a district type's label is the Districts submenu's
        $this->assertSame([route('districtsPresetType', ['type' => 'nta']), 'Neighborhoods (NTA)'], $B::districtType('nta')[1]);
    }

    public function test_capital_projects_is_called_that_in_every_menu(): void
    {
        // "Projects" is the project sites' area (/sites); the classic header called the capital
        // section "Projects" too, so its link and "← Projects" led to two different pages.
        $data = self::item(SiteNav::menu(null)['items'], 'data');
        $this->assertSame([route('capital'), 'Capital Projects'], [$data['children'][4]['href'], $data['children'][4]['label']]);
        $this->assertSame([route('projects'), 'Capital Projects'], [SiteNav::headerNav()[4][1], SiteNav::headerNav()[4][0]], "the classic header's link is unchanged");
        $this->assertNotContains('Projects', array_column($data['children'], 'label'));
        $this->assertSame('Capital Projects', SiteNav::sections()['projects']['title']);
        $nav = SiteNav::headerNav();
        $this->assertSame([route('projects'), 'Capital Projects'], [$nav[4][1], $nav[4][0]]);
        $this->assertNotContains('Projects', array_column($nav, 0));
        $html = $this->get('/glossary')->assertOk()->getContent();                  // the classic header
        $this->assertMatchesRegularExpression('#<a href="' . preg_quote(route('projects'), '#') . '" class="db-nav-link[^"]*">Capital Projects</a>#', $html);
        // and the home page's Our Data tile (owner, 2026-11-05: "Projects" are the project sites)
        $root = file_get_contents(resource_path('views/root.blade.php'));
        $this->assertMatchesRegularExpression('#href="\{\{ route\(\'capital\'\) \}\}" class="home-card">.*?<h5[^>]*>Capital Projects</h5>#s', $root);
        $this->assertDoesNotMatchRegularExpression('#<h5[^>]*>Projects</h5>#', $root);
    }

    public function test_every_public_page_reaches_the_switch_through_the_one_layout(): void
    {
        // A view that fills `menubar` draws today's header: it must extend the layout
        // that branches on SiteShell (directly, or through project-site.layout).
        $views = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator(resource_path('views')));
        $n = 0;
        foreach ($views as $f) {
            if (!str_ends_with($f->getFilename(), '.blade.php'))
                continue;
            $src = file_get_contents($f->getPathname());
            if (!preg_match("/@section\\(\\s*'menubar'/", $src))
                continue;
            $n++;
            $this->assertMatchesRegularExpression("/@extends\\(\\s*'(layout|project-site\\.layout)'\\s*\\)/", $src, $f->getPathname());
        }
        $this->assertGreaterThan(100, $n, 'the scan found the public views');
        $this->assertStringContainsString('@extends(\'layout\')', file_get_contents(resource_path('views/project-site/layout.blade.php')));
        // The header's sections live in SiteNav, never re-typed in the view; the shell draws its one menu.
        $menubar = file_get_contents(resource_path('views/sub/menubar.blade.php'));
        $this->assertStringContainsString('SiteNav::headerNav()', $menubar);
        $this->assertStringNotContainsString("route('noticesSection'", $menubar);
        $this->assertStringContainsString('SiteNav::menu(', file_get_contents(resource_path('views/components/db/site-shell.blade.php')));
    }

    public function test_a_signed_in_persons_404_is_drawn_in_their_layout(): void
    {
        // A URL no route matches never ran the `web` group (no session, no LoadIdentity),
        // so a signed-in person got the signed-out classic 404. Route::fallback runs it.
        config(['site.shell' => 'signed_in']);
        $vol = $this->person('Vic', ['volunteer']);
        $page = $this->signedInAs($vol)->get('/zz-no-such-page/at-all');
        $page->assertStatus(404)->assertSee('class="db-ws db-site-shell is-topnav"', false)->assertSee('Page not found', false);
        $this->assertStringContainsString('private', (string) $page->headers->get('Cache-Control'));
        // a controller's own abort(404) was already fine; a signed-out reader keeps the classic page
        $this->flushSession();
        $this->get('/zz-no-such-page')->assertStatus(404)->assertDontSee('db-site-shell', false);
        // every method answers as it did before the fallback: a wrong method on a real route
        // is 405 naming the right one, an unknown path is 404 for any method, never a 419
        $this->post('/glossary')->assertStatus(405)->assertHeader('Allow', 'GET, HEAD');
        $this->post('/zz-no-such-page')->assertStatus(404);
        $fallback = collect(\Illuminate\Support\Facades\Route::getRoutes()->getRoutes())->first(fn ($r) => $r->isFallback);
        $this->assertContains(\App\Http\Middleware\VerifyCsrfToken::class, $fallback->excludedMiddleware());
    }

    public function test_every_view_on_the_layout_fills_its_header(): void
    {
        // The menubar guard above only scanned views that fill `menubar`, so a view that
        // forgot it was never checked, and drew an empty header in the classic layout
        // (project-site/reminders-stop did).
        $missing = [];
        foreach (new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator(resource_path('views'))) as $f) {
            if (!str_ends_with($f->getFilename(), '.blade.php'))
                continue;
            $src = file_get_contents($f->getPathname());
            if (preg_match("/@extends\\(\\s*'layout'\\s*\\)/", $src) && !preg_match("/@section\\(\\s*'menubar'/", $src))
                $missing[] = str_replace(resource_path('views') . '/', '', $f->getPathname());
        }
        $this->assertSame([], $missing);
    }
}
