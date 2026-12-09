<?php

namespace Tests\Feature;

use App\Custom\GrantWords;
use App\Custom\TabTitle;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Blade;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * The Workspace's chrome (design review 2026-12-03, m1 m2 m3 m4 m9 m17 m20): the row's names, one tab-title
 * format, standing in words, no scrollbar on the row, no row on the welcome step, and a 404 inside /my that
 * keeps the row and offers the Feed.
 */
class WorkspaceChromeTest extends TestCase
{
    private const ISS = 'https://accounts.test/';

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
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_20_000000_pro_grant.php',
                  '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
    }

    private function person(string $name, array $grants = []): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org', 'display_name' => "$name Person", 'created_at' => now()]);
        foreach ($grants as [$role, $scope, $extra])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()] + $extra);
        return $id;
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
    }

    public function test_one_tab_title_format_on_every_workspace_page(): void
    {
        foreach (['Feed - Databook.nyc' => 'Feed · Databook', 'Your account - Databook.nyc' => 'Your account · Databook',
                  'Tasks · Databook' => 'Tasks · Databook', 'My feedback | Databook' => 'My feedback · Databook',
                  'Page not found - NYC Databook' => 'Page not found · Databook', 'Contributions' => 'Contributions · Databook',
                  'Program names | Databook Ops' => 'Program names | Databook Ops', '' => 'Databook'] as $in => $out)
            $this->assertSame($out, TabTitle::workspace((string) $in), (string) $in);
        $this->assertSame('Databook', TabTitle::workspace(null));
        $id = $this->person('Val');
        foreach (['/my/account' => 'My account', '/my/contributions' => 'Contributions', '/my/about' => 'About Me', '/my/ai-tools' => 'AI tools'] as $path => $page) {
            $html = $this->as($id)->get($path)->getContent();
            $this->assertStringContainsString("<title>$page · Databook</title>", $html, $path);
            // One rule (m2): no eyebrow on a Workspace page, and the H1 is the page's name.
            $this->assertStringContainsString("<h1 class=\"db-my-welcome\">$page</h1>", $html, $path);
            $this->assertStringNotContainsString('<div class="db-eyebrow">', $html, $path);
        }
    }

    public function test_the_row_says_contributions_and_shows_no_scrollbar_on_a_phone(): void
    {
        $row = Blade::render('<x-db.workspace-row section="contributions" />');
        $this->assertStringContainsString('aria-current="page">Contributions</a>', $row);
        $this->assertStringNotContainsString('My Contributions', $row);
        $this->assertStringContainsString("row.classList.toggle('has-more-right'", $row, 'the cut edge fades');
        $css = file_get_contents(public_path('css/databook-components.css'));
        $this->assertStringContainsString('.db-wsrow .db-subnav-list::-webkit-scrollbar { display: none; }', $css);
        $this->assertStringContainsString('.db-tabs-wrap.is-scroll::-webkit-scrollbar { display: none; }', $css);
        $this->assertStringNotContainsString('.db-tabs-wrap.is-scroll::-webkit-scrollbar-thumb', $css);
    }

    public function test_standing_reads_in_words_never_the_grant_strings(): void
    {
        $this->assertSame(['Databook admin'], GrantWords::badges(['admin']));
        $this->assertSame(['Project manager'], GrantWords::badges(['ai', 'manager', 'pro']), 'ai is the Chat icon; pro opens nothing');
        $this->assertSame(['Manager of Improve Databook AI', 'Ask Databook: the Chat'],
            GrantWords::lines([['role' => 'pro', 'scope' => null], ['role' => 'manager', 'scope' => 'project:databook-ai'], ['role' => 'ai', 'scope' => null]]));
        $id = $this->person('Pat', [['manager', 'project:databook-ai', []]]);
        $html = $this->as($id)->get('/my/account')->assertOk()->getContent();
        $this->assertStringContainsString('<li>Manager of Improve Databook AI</li>', $html);
        $this->assertStringContainsString('<span class="db-ws-role">Project manager</span>', $html);
        $this->assertStringNotContainsString('<span class="db-ws-role">manager</span>', $html);
        $this->assertStringNotContainsString('(Project: ', $html);
    }

    public function test_a_missing_page_inside_my_keeps_the_row_and_offers_the_feed(): void
    {
        $id = $this->person('Val');
        foreach (['/my/nonsense', '/my/projects/nope'] as $path) {
            $html = $this->as($id)->get($path)->assertNotFound()->getContent();
            $this->assertStringContainsString('aria-label="Your workspace"', $html, $path);
            $this->assertStringContainsString('href="' . route('my.dashboard') . '" class="db-btn db-btn-primary"', $html, $path);
            $this->assertStringContainsString('<title>Page not found · Databook</title>', $html, $path);
        }
        // Outside /my, and signed out, the site's own 404 as before.
        $this->as($id)->get('/no-such-page-here')->assertNotFound()->assertDontSee('aria-label="Your workspace"', false)->assertSee('Go home');
        $this->flushSession();
        $this->get('/my/nonsense')->assertNotFound()->assertDontSee('aria-label="Your workspace"', false)->assertSee('Go home');
    }

    public function test_the_welcome_step_has_no_workspace_row(): void
    {
        $me = ['id' => 1, 'name' => 'Val', 'email' => 'val@example.org', 'roles' => [], 'labels' => [], 'grants' => [], 'approved' => true];
        \Illuminate\Support\Facades\View::share('me', $me);    // as LoadIdentity shares it
        $welcome = Blade::render('<x-db.workspace section="welcome">x</x-db.workspace>');
        $this->assertStringNotContainsString('aria-label="Your workspace"', $welcome, 'a signup step, before the workspace (m17)');
        $work = Blade::render('<x-db.workspace section="work">x</x-db.workspace>');
        $this->assertStringContainsString('aria-label="Your workspace"', $work);
    }
}
