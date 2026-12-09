<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * Manage site laid out like WordPress (docs/MANAGE-SITE-REDESIGN-PLAN.md): it opens on its
 * Dashboard, a Project admin has Members and Settings, every manager the content tabs and
 * History. The api is a stub; it decides every save, and this proves what the app sends
 * and offers.
 */
class ManageSiteTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const SITE = '/my/projects/undata/site';
    private const API = '/project-sites/undata';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array',
                'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_16_000000_create_invitation.php',
                  '2026_10_16_100000_add_invitation_authentik.php', '2026_10_16_200000_add_invitation_project.php',
                  '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php',
                  '2026_11_02_000000_email_subscription.php'] as $m)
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

    private function api(array $routes): void
    {
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    private function as(string $name, array $grants = []): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($grants as [$role, $scope])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private function manager(): self
    {
        return $this->as('Manny', [['reviewer', 'project:undata']]);
    }

    private function projectAdmin(): self
    {
        return $this->as('Pat', [['project-admin', 'project:undata']]);
    }

    private function content(): array
    {
        return ['project' => 'undata',
                'config' => ['project' => ['name' => 'UN Data Commons', 'tagline' => 'Data for the UN.', 'tools' => 'closed']],
                'pages' => [['slug' => 'explorer', 'title' => 'Explorer', 'route' => 'undata.explorer', 'status' => 'public', 'position' => 0]],
                'documents' => [['slug' => 'start', 'kind' => 'about', 'status' => 'published', 'title' => 'About', 'body_md' => 'About us.', 'updated_at' => '2026-10-30 10:00'],
                                ['slug' => 'plan', 'kind' => 'document', 'status' => 'draft', 'title' => 'The plan', 'body_md' => '## Plan {#plan}', 'updated_at' => '2026-11-01 10:00']],
                'questions' => [['slug' => 'q-one', 'number' => 1, 'status' => 'open', 'body_md' => 'Who uses it?', 'audience' => 'public'],
                                ['slug' => 'q-two', 'number' => 2, 'status' => 'open', 'body_md' => 'What next?', 'audience' => 'public']]];
    }

    // ── the tabs ──────────────────────────────────────────────────────────────

    public function test_it_opens_on_the_dashboard_with_drafts_open_questions_and_named_changes(): void
    {
        $pat = DB::connection('accounts')->table('person')->insertGetId(['email' => 'p@example.org', 'display_name' => 'Pat Writer', 'created_at' => now()]);
        $this->api([self::API . '/content' => $this->content(),
                    self::API . '/content/revisions' => ['revisions' => [
                        ['id' => 9, 'kind' => 'document', 'key' => 'plan', 'reason' => 'edited', 'at' => now()->subHours(2)->toIso8601String(), 'by' => "person:$pat"]]]]);
        $this->manager()->get(self::SITE)->assertOk()
            ->assertSee('aria-current="page">Dashboard</a>', false)
            ->assertSee('The plan')                    // the one draft
            ->assertSee('<span class="fs-4 fw-semibold">2</span> open', false)
            ->assertSee('Pat Writer')->assertDontSee("person:$pat")
            ->assertSee('2 hours ago');
        $asked = collect($this->recorded())->pluck('uri')->first(fn ($u) => str_contains($u, '/revisions'));
        $this->assertSame(self::API . '/content/revisions?limit=8', $asked);
    }

    public function test_a_manager_has_the_content_tabs_history_and_members_but_not_settings(): void
    {
        $this->api([self::API . '/content' => $this->content(), self::API . '/content/revisions' => ['revisions' => []]]);
        // Members is every Manager's (ProjectMembers::index lets them read it and decide join
        // requests), so its tab is too (design review 2026-12-03, m19).
        $html = $this->manager()->get(self::SITE)->assertOk()
            ->assertSee('>Questions</a>', false)->assertSee('>History</a>', false)
            ->assertSee('>Members</a>', false)->assertDontSee('>Settings</a>', false)
            ->assertSeeInOrder(['<div class="db-eyebrow">', '>Tasks</a>', '/my/projects/undata"', 'Manage site', '</div>'], false)
            ->getContent();
        $this->assertSame(1, substr_count($html, 'View the site</a>'), 'the live site is linked once, in the head');
        $this->manager()->get(self::SITE . '/settings')->assertForbidden();
        $this->projectAdmin()->get(self::SITE)->assertOk()
            ->assertSee('>Members</a>', false)->assertSee('>Settings</a>', false);
    }

    public function test_the_new_page_form_says_what_an_address_may_be(): void
    {
        // The browser's own "Please match the requested format" says nothing (design review p5).
        $this->api([self::API . '/content' => $this->content(), self::API . '/content/revisions' => ['revisions' => []]]);
        $this->manager()->get(self::SITE . '/documents/new')->assertOk()
            ->assertSee('pattern="[a-z0-9][a-z0-9\-]{0,62}"', false)
            ->assertSee("setCustomValidity(s.validity.valueMissing ? 'Give the page an address.'", false)
            ->assertSee('Use only lowercase letters, digits and hyphens, starting with a letter or digit (up to 63).', false);
    }

    // ── Settings › General ───────────────────────────────────────────────────

    public function test_settings_shows_the_sites_name_tagline_home_and_tools(): void
    {
        $this->api([self::API . '/content' => $this->content()]);
        $this->projectAdmin()->get(self::SITE . '/settings')->assertOk()
            ->assertSee('value="UN Data Commons"', false)
            ->assertSee('Data for the UN.')
            ->assertSee('<option value="undata.explorer" >Explorer</option>', false)
            ->assertSee('id="set-tools-closed" value="closed" checked', false)
            ->assertSee('Make it private')
            ->assertSee('Turn tasks on');
    }

    public function test_saving_general_sends_the_four_settings_and_lands_back_on_settings(): void
    {
        $this->api([self::API . '/content/settings' => ['ok' => true, 'item' => ['settings' => ['name' => 'UN Data']]]]);
        $this->projectAdmin()->withoutMiddleware(VerifyCsrfToken::class)
            ->post(self::SITE . '/settings', ['name' => ' UN Data ', 'tagline' => 'Data.', 'home' => 'undata.explorer', 'tools' => 'open'])
            ->assertRedirect(self::SITE . '/settings')
            ->assertSessionHas('siteNotice', fn ($m) => str_starts_with($m, 'Saved the settings.'));
        $put = collect($this->recorded())->firstWhere('method', 'PUT');
        $this->assertSame([self::API . '/content/settings', ['name' => 'UN Data', 'tagline' => 'Data.', 'home' => 'undata.explorer', 'tools' => 'open']],
                          [$put['uri'], $put['body']]);
    }

    public function test_the_apis_refusal_is_said_and_nothing_is_claimed_saved(): void
    {
        $this->api([self::API . '/content/settings' => ['__status' => 422, '__body' => ['detail' => ['errors' => ['the site needs a name']]]]]);
        $this->projectAdmin()->withoutMiddleware(VerifyCsrfToken::class)
            ->post(self::SITE . '/settings', ['name' => ''])
            ->assertRedirect(self::SITE . '/settings')
            ->assertSessionHas('siteError', 'the site needs a name');
    }

    public function test_public_or_private_and_tasks_land_back_on_settings(): void
    {
        $this->api([]);
        $this->projectAdmin()->withoutMiddleware(VerifyCsrfToken::class)
            ->post(self::SITE . '/read', ['read' => 'private'])->assertRedirect(self::SITE . '/settings');
        $this->projectAdmin()->withoutMiddleware(VerifyCsrfToken::class)
            ->post(self::SITE . '/tasks', ['tasks' => 'on'])->assertRedirect(self::SITE . '/settings');
        $puts = collect($this->recorded())->where('method', 'PUT')->map(fn ($r) => [$r['uri'], $r['body']])->values()->all();
        $this->assertSame([[self::API . '/content/read', ['read' => 'private']], [self::API . '/content/tasks', ['tasks' => 'on']]], $puts);
    }

    // ── Pages and Menu (step 2) ──────────────────────────────────────────────

    public function test_the_old_tab_addresses_move_to_their_new_homes(): void
    {
        $this->api([]);
        $this->manager()->get(self::SITE . '/documents')->assertStatus(301)->assertRedirect(self::SITE . '/pages');
        $this->manager()->get(self::SITE . '/about')->assertStatus(301)->assertRedirect(self::SITE . '/documents/edit?doc=start');
        $this->manager()->get(self::SITE . '/get-involved')->assertStatus(301)->assertRedirect(self::SITE . '/documents/edit?doc=get-involved');
    }

    public function test_pages_pins_about_and_filters_the_rest_by_status(): void
    {
        $this->api([self::API . '/content' => $this->content()]);
        $this->manager()->get(self::SITE . '/pages')->assertOk()
            ->assertSee('On every site')->assertSee('>About</a>', false)
            ->assertSee('All <span class="db-list-filters-n">(1)</span>', false)
            ->assertSee('Drafts <span class="db-list-filters-n">(1)</span>', false)
            ->assertDontSee('Archived <span', false)          // an empty filter is left out
            ->assertSee('The plan');
        $this->manager()->get(self::SITE . '/pages?show=published')->assertOk()->assertDontSee('The plan');
    }

    public function test_saving_topics_drops_empty_and_removed_ones_and_keeps_the_order_given(): void
    {
        $this->api([self::API . '/content/sections' => ['ok' => true, 'item' => []]]);
        $this->manager()->withoutMiddleware(VerifyCsrfToken::class)->post(self::SITE . '/menu/topics', ['topics' => [
            ['position' => 2, 'title' => 'Data', 'slug' => 'data', 'pages' => ['explorer', 'questions']],
            ['position' => 1, 'title' => 'Who it is for', 'slug' => '', 'pages' => ['about']],
            ['position' => 3, 'title' => 'Gone', 'slug' => 'gone', 'pages' => ['explorer'], 'remove' => '1'],
            ['position' => 4, 'title' => '', 'pages' => []],
        ]])->assertRedirect(self::SITE . '/menu#topics');
        $put = collect($this->recorded())->firstWhere('method', 'PUT');
        $this->assertSame([self::API . '/content/sections', ['sections' => [
            ['slug' => 'who-it-is-for', 'title' => 'Who it is for', 'pages' => ['about']],
            ['slug' => 'data', 'title' => 'Data', 'pages' => ['explorer', 'questions']]]]], [$put['uri'], $put['body']]);
    }

    public function test_the_menu_offers_its_pages_and_the_tools_and_names_published_once(): void
    {
        $c = $this->content();
        $c['config']['project']['sections'] = [['slug' => 'data', 'title' => 'Data', 'pages' => ['questions', 'explorer']]];
        $this->api([self::API . '/content' => $c]);
        $html = $this->manager()->get(self::SITE . '/menu')->assertOk()
            ->assertSee('value="Data"', false)->assertSee('Questions (tool)')
            ->assertSee('<option value="public" selected>Published</option>', false)
            ->assertDontSee('>Public<', false)->getContent();
        // A topic's own pages first, in its order: saving it again keeps that order.
        $this->assertLessThan(strpos($html, 'id="tp-0-explorer"'), strpos($html, 'id="tp-0-questions"'));
    }

    // ── the publish box (step 3) ─────────────────────────────────────────────

    public function test_a_draft_offers_save_draft_and_publish_and_a_live_page_update(): void
    {
        $c = $this->content();
        $c['documents'][1]['updated_by'] = 'person:999';
        $this->api([self::API . '/content' => $c]);
        $this->manager()->get(self::SITE . '/documents/edit?doc=plan')->assertOk()
            ->assertSee('aria-label="Publish"', false)
            ->assertSee('value="draft" class="db-btn db-btn-ghost flex-fill"', false)->assertSee('>Publish</button>', false)
            ->assertSee('The project\'s members only')
            ->assertSee('Delete draft')->assertDontSee('>Update</button>', false)
            ->assertSee('data-md="bold"', false);
        $this->manager()->get(self::SITE . '/documents/edit?doc=start')->assertOk()
            ->assertSee('Published (always)')->assertSee('>Update</button>', false)
            ->assertDontSee('Save draft')->assertDontSee('Delete draft');
    }

    public function test_each_button_sends_the_status_it_says(): void
    {
        $this->api([self::API . '/content/documents' => ['ok' => true, 'item' => ['status' => 'members']]]);
        $post = fn (array $form) => $this->manager()->withoutMiddleware(VerifyCsrfToken::class)
            ->post(self::SITE . '/documents/save', $form + ['doc' => 'plan', 'title' => 'The plan', 'body_md' => 'Text.']);
        $post(['intent' => 'publish', 'visibility' => 'members']);
        $post(['intent' => 'publish']);
        $post(['intent' => 'draft', 'status' => 'published']);       // Save draft wins over a stale select
        $post(['intent' => 'update', 'status' => 'archived']);
        $post(['intent' => 'update', 'status' => 'secret']);         // not a status: left as it is
        $sent = collect($this->recorded())->where('method', 'PATCH')->map(fn ($r) => $r['body']['status'] ?? null)->values()->all();
        $this->assertSame(['members', 'published', 'draft', 'archived', null], $sent);
    }

    public function test_publishing_a_question_opens_it(): void
    {
        $this->api([self::API . '/content/questions' => ['ok' => true, 'item' => ['status' => 'open']]]);
        $this->manager()->withoutMiddleware(VerifyCsrfToken::class)
            ->post(self::SITE . '/questions/q-one', ['intent' => 'publish', 'body_md' => 'Who uses it?'])->assertRedirect();
        $this->assertSame('open', collect($this->recorded())->firstWhere('method', 'PATCH')['body']['status']);
    }

    // ── History (step 4) ─────────────────────────────────────────────────────

    public function test_history_lists_every_change_names_who_and_restores_only_older_ones(): void
    {
        $pat = DB::connection('accounts')->table('person')->insertGetId(['email' => 'h@example.org', 'display_name' => 'Hana', 'created_at' => now()]);
        $rev = fn ($id, $kind, $key, $reason) => ['id' => $id, 'kind' => $kind, 'key' => $key, 'reason' => $reason,
                                                   'at' => now()->subMinutes($id)->toIso8601String(), 'by' => "person:$pat"];
        $revs = [$rev(1, 'document', 'plan', 'edited'), $rev(2, 'content', 'undata', 'settings: name'),
                 $rev(3, 'document', 'plan', 'first draft'),
                 // The one-time move from git, and a job: named for a reader, never their raw actor (m19).
                 ['id' => 4, 'kind' => 'document', 'key' => 'plan', 'reason' => 'imported from git', 'at' => now()->subMinutes(4)->toIso8601String(), 'by' => 'import'],
                 ['id' => 5, 'kind' => 'document', 'key' => 'plan', 'reason' => 'figures', 'at' => now()->subMinutes(5)->toIso8601String(), 'by' => 'civil_service_figures.py']];
        $this->api([self::API . '/content' => $this->content(), self::API . '/content/revisions' => ['revisions' => $revs]]);
        $html = $this->manager()->get(self::SITE . '/history')->assertOk()
            ->assertSee('aria-current="page">History</a>', false)
            ->assertSee('Databook (moved from git)')->assertSee('Databook (an automatic job)')
            ->assertDontSee('civil_service_figures.py')
            ->assertSee('The plan')->assertSee('Site settings')->assertSee('Hana')
            ->assertDontSee('Older changes')->getContent();
        $this->assertSame(1, substr_count($html, '/history/3/restore'), 'an older revision of the plan can be restored');
        $this->assertStringNotContainsString('/history/1/restore', $html, 'its newest is what it is now');
        $this->assertStringNotContainsString('/history/2/restore', $html, 'settings are restored by saving them');
        $asked = collect($this->recorded())->pluck('uri')->first(fn ($u) => str_contains($u, '/revisions'));
        $this->assertSame(self::API . '/content/revisions?limit=51', $asked);
    }

    public function test_a_full_page_of_history_links_to_older_changes(): void
    {
        $revs = array_map(fn ($i) => ['id' => 100 - $i, 'kind' => 'question', 'key' => 'q-one', 'reason' => 'edited',
                                      'at' => now()->subMinutes($i)->toIso8601String(), 'by' => null], range(0, 50));
        $this->api([self::API . '/content' => $this->content(), self::API . '/content/revisions' => ['revisions' => $revs]]);
        $this->manager()->get(self::SITE . '/history?kind=question')->assertOk()
            ->assertSee('href="http://localhost' . self::SITE . '/history?kind=question&amp;before=51"', false);
    }

    // ── Updates (step 5) ─────────────────────────────────────────────────────

    public function test_the_updates_tab_shows_only_where_the_site_posts(): void
    {
        $this->api([self::API . '/content' => $this->content(), self::API . '/content/revisions' => ['revisions' => []]]);
        $this->manager()->get(self::SITE)->assertOk()->assertDontSee('>Updates</a>', false);
        $c = $this->content();
        $c['config']['project']['updates'] = ['posts' => 'on'];
        $c['documents'][] = ['slug' => 'updates/2026-11-02-hello', 'kind' => 'update', 'status' => 'draft', 'title' => 'Hello',
                             'date' => '2026-11-02', 'body_md' => 'Hi.'];
        $this->api([self::API . '/content' => $c, self::API . '/content/revisions' => ['revisions' => []]]);
        $this->manager()->get(self::SITE)->assertOk()->assertSee('>Updates</a>', false);
        $this->manager()->get(self::SITE . '/updates')->assertOk()->assertSee('Write a post')->assertSee('Hello');
        $this->manager()->get(self::SITE . '/documents/edit?doc=' . urlencode('updates/2026-11-02-hello'))->assertOk()
            ->assertSee('Edit post')->assertSee('Send me a test')
            ->assertDontSee('Also email it', false);            // emailing is off, and a manager is not a Project admin
    }

    public function test_settings_updates_sends_the_switches_that_are_on(): void
    {
        $this->api([self::API . '/content/settings' => ['ok' => true, 'item' => []]]);
        $this->projectAdmin()->withoutMiddleware(VerifyCsrfToken::class)
            ->post(self::SITE . '/settings/updates', ['subscribe' => '1', 'posts' => '1'])
            ->assertRedirect(self::SITE . '/settings#updates');
        $put = collect($this->recorded())->firstWhere('method', 'PUT');
        $this->assertSame(['updates' => ['subscribe' => 'on', 'posts' => 'on']], $put['body']);
    }

    public function test_the_subscriber_download_needs_a_databook_admins_switch(): void
    {
        // D5, owner 2026-12-03: the download is the project's followers who get email, read from the api.
        $this->api(['/restricted/follows/project-export' => ['ok' => true, 'emails' => ['follower@example.org']]]);
        $this->projectAdmin()->get(self::SITE . '/subscribers.csv')->assertForbidden();
        app(\App\Identity\Subscriptions::class)->setExportAllowed('project:undata', true);
        app(\App\Identity\Subscriptions::class)->subscribePerson(['id' => null, 'email' => 'sub@example.org'], 'undata', 'project:undata');
        $this->projectAdmin()->get(self::SITE . '/subscribers.csv')->assertOk()->assertSee('follower@example.org')
            ->assertDontSee('sub@example.org');                 // the old sign-up rows are no longer the list
        $asked = collect($this->recorded())->filter(fn ($r) => str_starts_with($r['uri'] ?? '', '/restricted/follows/project-export?project=undata'));
        $this->assertCount(1, $asked, 'only the switch-on download asks the api');
        $this->assertNotNull($asked->first()['user'], 'the api checks the PERSON is this project\'s Project admin');
        $this->manager()->get(self::SITE . '/subscribers.csv')->assertForbidden();
        $this->projectAdmin()->withoutMiddleware(VerifyCsrfToken::class)->post(self::SITE . '/settings/export', ['export' => '0'])->assertForbidden();
    }

    public function test_the_subscriber_download_is_never_a_partial_file(): void
    {
        $this->api(['/restricted/follows/project-export' => ['ok' => false]]);
        app(\App\Identity\Subscriptions::class)->setExportAllowed('project:undata', true);
        $this->projectAdmin()->get(self::SITE . '/subscribers.csv')->assertStatus(503);
    }

    public function test_the_subscriber_download_never_hands_a_spreadsheet_a_formula(): void
    {
        // review 2026-11-20 L8: "=1+2@example.org" is a valid address and a formula to a spreadsheet.
        $this->api(['/restricted/follows/project-export' => ['ok' => true, 'emails' => ['=1+2@example.org', '-2+3@example.org', 'plain@example.org']]]);
        app(\App\Identity\Subscriptions::class)->setExportAllowed('project:undata', true);
        $lines = explode("\n", trim($this->projectAdmin()->get(self::SITE . '/subscribers.csv')->assertOk()->getContent()));
        $this->assertSame('email', $lines[0]);
        $this->assertEqualsCanonicalizing(['"\'=1+2@example.org"', '"\'-2+3@example.org"', '"plain@example.org"'], array_slice($lines, 1));
    }

    // ── an artifact as a page (design study 2026-11-21, D2; D3's Update page) ───────────────────

    public function test_the_menu_offers_the_managers_own_artifacts_and_sends_only_the_choice(): void
    {
        config(['ask.enabled' => true]);
        $c = $this->content();
        $c['pages'][] = ['slug' => 'vendors', 'title' => 'Vendors', 'route' => null, 'status' => 'draft', 'position' => 1,
            'artifact' => ['sha256' => str_repeat('a', 64), 'kind' => 'table', 'artifact_id' => 'Ab3dEf6hIj9kLm2n', 'version' => 2, 'restricted' => false]];
        $this->api([self::API . '/content' => $c, '/ask/artifacts' => ['artifacts' => [
            ['id' => 'Ab3dEf6hIj9kLm2n', 'kind' => 'table', 'title' => 'Sample <b>vendors</b>', 'head_version' => 3, 'restricted' => false],
            ['id' => 'Zz3dEf6hIj9kLm2n', 'kind' => 'doc', 'title' => 'Sample note', 'head_version' => 1, 'restricted' => true]]]]);
        $html = $this->manager()->get(self::SITE . '/menu')->assertOk()->getContent();
        $this->assertStringContainsString('Add an artifact as a page', $html);
        $this->assertStringContainsString('Sample &lt;b&gt;vendors&lt;/b&gt; · table · version 3', $html);
        $this->assertStringContainsString('Sample note · document · version 1 · members-only material', $html);
        $this->assertStringContainsString('Table artifact · version 2', $html);
        $this->assertStringContainsString('A newer version exists (3): Update page', $html);

        $this->api([self::API . '/content/artifacts' => ['ok' => true, 'item' => ['slug' => 'vendors', 'status' => 'draft']]]);
        $this->manager()->post(self::SITE . '/menu/artifact', ['artifact_id' => 'Ab3dEf6hIj9kLm2n', 'slug' => 'vendors', 'title' => 'Vendors'])
            ->assertRedirect(self::SITE . '/menu');
        $post = collect($this->recorded())->firstWhere('method', 'POST');
        $this->assertSame([self::API . '/content/artifacts', ['artifact_id' => 'Ab3dEf6hIj9kLm2n', 'slug' => 'vendors', 'title' => 'Vendors']],
                          [$post['uri'], $post['body']]);
        $this->manager()->post(self::SITE . '/menu/artifact', ['artifact_id' => 'not an id', 'slug' => 'x'])
            ->assertSessionHas('siteError', 'Choose one of your saved artifacts.');
    }

    public function test_a_managers_copy_of_a_page_is_offered_on_that_pages_row(): void
    {
        // Review 2026-11-22 U10: after "Make a copy to edit" no Update button appeared (a copy has a
        // new id) and the form that did it said "Add as draft" while it replaced a live page.
        config(['ask.enabled' => true]);
        $c = $this->content();
        $c['pages'][] = ['slug' => 'vendors', 'title' => 'Vendors', 'route' => null, 'status' => 'public', 'position' => 1,
            'artifact' => ['sha256' => str_repeat('a', 64), 'kind' => 'table', 'artifact_id' => 'Ab3dEf6hIj9kLm2n', 'version' => 2, 'restricted' => false]];
        $this->api([self::API . '/content' => $c, '/ask/artifacts' => ['artifacts' => [
            ['id' => 'Cp3dEf6hIj9kLm2n', 'kind' => 'table', 'title' => 'Copy of vendors', 'head_version' => 2, 'restricted' => false]]],
            self::API . '/artifacts/' => ['artifact' => ['id' => 'Cp3dEf6hIj9kLm2n', 'title' => 'Copy of vendors']]]);
        $this->manager()->post('/sites/undata/artifact-copy/' . str_repeat('a', 64), ['slug' => 'vendors'])
            ->assertRedirect(route('ask.artifact', ['artifact' => 'Cp3dEf6hIj9kLm2n']))
            ->assertSessionHas('site_copies.undata.vendors', 'Cp3dEf6hIj9kLm2n');
        $html = $this->manager()->get(self::SITE . '/menu')->assertOk()->getContent();
        $this->assertStringContainsString('Replace with your copy (Copy of vendors, version 2) · stays published', $html);
        $this->assertStringContainsString("A page's own address replaces that page and keeps its status", $html);
        $this->assertStringNotContainsString('>Add as draft<', $html);
    }

    public function test_a_preview_of_the_drafts_sends_the_choice_and_shows_the_link_once(): void
    {
        $c = $this->content();
        $this->api([self::API . '/content/previews' => ['previews' => [['id' => 2, 'label' => 'For <b>Pat</b>', 'audience' => 'members',
            'expires_at' => '2026-11-30T15:00:00+00:00', 'revoked' => false, 'expired' => false, 'last_opened_at' => null, 'opens' => 0]]],
                    self::API . '/content' => $c]);
        $html = $this->manager()->get(self::SITE . '/pages')->assertOk()->getContent();
        $this->assertStringContainsString('Preview your drafts', $html);
        $this->assertStringContainsString('name="include[]" value="plan"', $html, 'the draft is offered');
        $this->assertStringContainsString('For &lt;b&gt;Pat&lt;/b&gt; · as members · Expires November 30, 2026 · not opened yet', $html);

        $token = 'Pr3vi3wT0k3nSampleOnly0aaaaaaaaaaaaaaaaaaaa';
        $this->api([self::API . '/content/previews' => ['preview' => ['id' => 3], 'token' => $token]]);
        $this->manager()->post(self::SITE . '/previews', ['include' => ['plan'], 'status' => ['plan' => 'members', 'other' => 'members'],
            'audience' => 'public', 'days' => '30', 'label' => 'For Pat'])
            ->assertSessionHasNoErrors()->assertSessionMissing('siteError')
            ->assertSessionHas('sitePreviewLink', route('shared.preview', ['token' => $token]));
        $post = collect($this->recorded())->firstWhere('method', 'POST');
        $this->assertSame([self::API . '/content/previews', ['include' => ['plan'], 'statuses' => ['plan' => 'members'],
            'audience' => 'public', 'days' => 30, 'label' => 'For Pat']], [$post['uri'], $post['body']]);
        $this->manager()->post(self::SITE . '/previews', [])->assertSessionHas('siteError', 'Tick at least one draft to preview.');
    }

    // ── D5: review before publishing ──────────────────────────────────────────────────────────

    public function test_the_publishing_setting_is_sent_and_a_waiting_save_says_it_is_not_live(): void
    {
        $this->api([self::API . '/content/settings' => ['ok' => true, 'item' => ['settings' => ['publishing' => 'manual']]]]);
        $this->projectAdmin()->post(self::SITE . '/settings', ['publishing' => 'manual'])->assertRedirect(self::SITE . '/settings');
        $put = collect($this->recorded())->firstWhere('method', 'PUT');
        $this->assertSame([self::API . '/content/settings', ['publishing' => 'manual']], [$put['uri'], $put['body']]);

        $this->api([self::API . '/content/settings' => ['ok' => true, 'item' => ['settings' => ['tools' => 'open']],
                                                       'published' => ['published' => false, 'unchanged' => false]]]);
        $this->projectAdmin()->post(self::SITE . '/settings', ['tools' => 'open'])
            ->assertSessionHas('siteNotice', 'Saved the settings. It goes live when a manager publishes the site (Dashboard).');
    }

    public function test_every_tab_says_what_is_waiting_and_the_dashboard_offers_preview_and_publish(): void
    {
        $c = $this->content();
        $c['publishing'] = 'manual';
        $c['unpublished'] = ['pending' => true, 'changes' => 3, 'since' => '2026-11-20T15:00:00+00:00', 'version_id' => 88,
                             'edits' => [['kind' => 'document', 'key' => 'overview', 'at' => '2026-11-21T15:00:00+00:00', 'by' => 'person:999']]];
        $this->api([self::API . '/content' => $c]);
        $dash = $this->manager()->get(self::SITE)->assertOk()->getContent();
        $this->assertStringContainsString('3 unpublished changes since November 20, 2026. Readers still see the site as last published.', $dash);
        $this->assertStringContainsString('action="' . route('my.project.site.publish', ['project' => 'undata']) . '"', $dash);
        // Review 2026-11-22 U11: a private preview (no link key), the waiting edits listed, Publish confirmed.
        $this->assertStringContainsString('href="' . route('project-site.preview', ['project' => 'undata', 'version' => 88]) . '"', $dash);
        $this->assertStringContainsString('Preview the waiting changes', $dash);
        $this->assertStringNotContainsString('name="pending"', $dash, 'no public preview key is minted to look');
        // U2 (re-review 2026-11-23): the page's own name; an unknown actor is never shown raw.
        $this->assertMatchesRegularExpression('/Page: (<a [^>]*>)?[^<·]+(<\/a>)? · November 21, 2026/', $dash);
        $this->assertStringNotContainsString('person:', $dash);
        $this->assertStringContainsString('data-confirm="Publish 3 changes? Readers see them at once."', $dash);
        $pages = $this->manager()->get(self::SITE . '/pages')->assertOk()->getContent();
        $this->assertStringContainsString('3 unpublished changes', $pages);
        $this->assertStringContainsString('Preview or publish them on the Dashboard', $pages);

        $c['unpublished']['pending'] = false;
        $this->api([self::API . '/content' => $c]);
        $this->assertStringNotContainsString('unpublished change', $this->manager()->get(self::SITE)->getContent());
        unset($c['publishing']);
        $c['unpublished']['pending'] = true;
        $this->api([self::API . '/content' => $c]);
        $this->assertStringNotContainsString('unpublished change', $this->manager()->get(self::SITE)->getContent(), 'a site that publishes on save');
    }

    public function test_publish_goes_through_the_managers_route_and_says_what_happened(): void
    {
        $this->api([self::API . '/content/publish' => ['ok' => true, 'published' => ['published' => true, 'unchanged' => false]]]);
        $this->manager()->post(self::SITE . '/publish')->assertSessionHas('siteNotice', 'Published: the site is updated.');
        $this->assertSame('POST', collect($this->recorded())->firstWhere('uri', self::API . '/content/publish')['method']);
        $this->api([self::API . '/content/publish' => ['__status' => 422, '__body' => ['detail' => ['errors' => ['a figure drifted']]]]]);
        $this->manager()->post(self::SITE . '/publish')->assertSessionHas('siteError');
    }
}
