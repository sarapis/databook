<?php

namespace Tests\Feature;

use App\Custom\WorkspaceNav;
use App\Custom\WorkspaceProjects;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * Grants scoped to a Workspace PROJECT (owner, 2026-10-08), in the app: the grant
 * form offers none / a project / one queue and refuses what does not exist
 * (App\Identity\GrantScopes); a project reviewer's Workspace shows what they can
 * now moderate and work (WorkspaceNav, WorkspaceProjects); an ordinary volunteer's
 * menu is byte-identical to main's (ONLY ADD). The api enforces the same rules:
 * api/tests/test_project_grants.py.
 */
class ProjectGrantsTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const UUID = '7f1c3a2e-4b5d-4e6f-8a9b-0c1d2e3f4a5b';

    private $server;
    private array $files = [];
    private array $calls = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.internal_base' => null,
            'identity.authentik_api_token' => 'sync-token',
            'cache.default' => 'array',
            'ask.enabled' => false,
            'database.connections.accounts' => self::accountsConnection(),
            'apis.fapi_entry' => 'http://127.0.0.1:1',          // nothing listens: the api is down
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_000000_add_vendor_review_role.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_08_000000_project_scoped_grants.php',
                  '2026_10_20_000000_pro_grant.php',
                  '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Http::fake(function ($request) {
            $url = $request->url();
            $this->calls[] = $request->method() . ' ' . preg_replace('#^https://accounts\.test/api/v3#', '', $url);
            if (str_contains($url, '/core/users/?'))
                return Http::response(['results' => [['pk' => 42]]]);
            if (preg_match('#/core/groups/\?name=([a-z-]+)#', $url, $m))
                return Http::response(['results' => [['pk' => 'pk-' . $m[1]]]]);
            if (str_contains($url, '/add_user/') || str_contains($url, '/remove_user/'))
                return Http::response('', 204);
            return Http::response('not faked', 500);
        });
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

    /** The stub api: `$routes` answers by path prefix (tests/stubs/api-recorder.php). */
    private function api(array $routes): void
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $file = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($file, json_encode($routes));
        $env = ['API_RECORDER_LOG' => $log, 'API_RECORDER_ROUTES' => $file];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    /** A person with these [role, scope] grants. */
    private function person(string $name, array $grants, string $subject = self::UUID): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => $subject,
            'email' => strtolower($name) . '@example.org', 'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        foreach ($grants as [$role, $scope])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $id;
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id",
            'access_expires_at' => time() + 3600]]);
    }

    private function grants(int $id): array
    {
        return DB::connection('accounts')->table('grants')->where('person_id', $id)->whereNull('revoked_at')
            ->orderBy('id')->get(['role', 'scope'])->map(fn ($g) => [$g->role, $g->scope])->all();
    }

    /** The api's queue list as an admin sees it (every queue). */
    private const QUEUES = ['queues' => [
        ['queue' => 'org-matching', 'kind' => 'data', 'awaiting' => 0],
        ['queue' => 'program-names', 'kind' => 'data', 'awaiting' => 122],
        ['queue' => 'license-replacements', 'kind' => 'data', 'awaiting' => 9],
        ['queue' => 'contract-annotations', 'kind' => 'moderation', 'awaiting' => 3],
        ['queue' => 'data-answers', 'kind' => 'moderation', 'awaiting' => 2],
        ['queue' => 'contract-reviews', 'kind' => 'moderation', 'awaiting' => 1],
    ]];

    // ── the grant form ─────────────────────────────────────────────────────

    public function test_the_form_offers_the_whole_site_or_a_project_and_labels_existing_grants(): void
    {
        $this->api(['/review/queues' => self::QUEUES, '/review/track-record' => ['people' => []]]);
        $admin = $this->person('Ada', [['admin', null]], 'a1111111-1111-4111-8111-111111111111');
        $this->person('Rey', [['manager', 'project:digital-services'], ['reviewer', 'program-names'], ['ai', null]]);
        $html = $this->as($admin)->get('/admin/people')->assertOk()
            ->assertSeeInOrder(['<select name="scope"', '<option value="">Whole site (site levels)</option>',
                '<optgroup label="A project (project levels)">',
                '<option value="project:digital-services">Project: Digital Services</option>',
                '<option value="project:ops">Project: Databook Ops</option>'], false)
            ->getContent();
        $this->assertStringNotContainsString('<input name="scope"', $html, 'no free-text scope');
        $this->assertStringNotContainsString('<optgroup label="One queue', $html, 'D11: no queue scopes');
        // the roles offered: the grantable ones, never a retired one
        foreach (['admin', 'moderator', 'ai', 'member', 'manager', 'project-admin', 'pro'] as $r)
            $this->assertStringContainsString('<option value="' . $r . '">', $html);
        foreach (['volunteer', 'reviewer', 'trusted', 'vendor-review'] as $r)
            $this->assertStringNotContainsString('<option value="' . $r . '">', $html);
        // existing grants: new ones by their level, a legacy row marked so
        $this->assertStringContainsString('<span class="db-badge">Manager (Project: Digital Services)</span>', $html);
        $this->assertStringContainsString('<span class="db-badge">Reviewer (legacy) (program-names)</span>', $html);
        $this->assertStringContainsString('<span class="db-badge">AI (Ask Databook)</span>', $html);
    }


    public static function scopeCases(): array
    {
        return [
            'member on a project' => ['member', 'project:digital-services', true],
            'manager on a project' => ['manager', 'project:ops', true],
            'project admin on a project' => ['project-admin', 'project:digital-services', true],
            'ai, site-wide' => ['ai', '', true],
            'moderator, site-wide' => ['moderator', '', true],
            'manager on a queue (D11: no queue scopes)' => ['manager', 'program-names', false],
            'member, a project that does not exist' => ['member', 'project:digital-service', false],
            'admin on a project' => ['admin', 'project:digital-services', false],
            'ai on a project' => ['ai', 'project:digital-services', false],
            'moderator on a project' => ['moderator', 'project:ops', false],
            'a retired role: reviewer' => ['reviewer', 'project:digital-services', false],
            'a retired role: volunteer' => ['volunteer', 'project:digital-services', false],
            'a retired role: trusted' => ['trusted', 'project:ops', false],
            'a retired role: vendor HQ' => ['vendor-review', '', false],
        ];
    }

    /** @dataProvider scopeCases */
    #[\PHPUnit\Framework\Attributes\DataProvider('scopeCases')]
    public function test_a_scope_is_written_only_if_it_exists_and_fits_the_role(string $role, string $scope, bool $ok): void
    {
        $this->api(['/review/queues' => self::QUEUES, '/review/queue-names' => self::QUEUES]);
        $admin = $this->person('Ada', [['admin', null]], 'a1111111-1111-4111-8111-111111111111');
        $val = $this->person('Val', []);
        $r = $this->as($admin)->post("/admin/people/$val/grants", ['role' => $role, 'scope' => $scope])
            ->assertRedirect('/admin/people');
        if ($ok) {
            $r->assertSessionHas('people_ok');
            $this->assertSame([[$role, $scope === '' ? null : $scope]], $this->grants($val));
        } else {
            $r->assertSessionHas('people_error');
            $this->assertSame([], $this->grants($val), "$role @ $scope must not be written");
        }
    }

    public function test_a_project_grant_needs_no_api(): void
    {
        // The projects are in the shared file: granting never waits on the api.
        $admin = $this->person('Ada', [['admin', null]], 'a1111111-1111-4111-8111-111111111111');
        $val = $this->person('Val', []);
        $this->as($admin)->post("/admin/people/$val/grants", ['role' => 'manager', 'scope' => 'project:digital-services'])
            ->assertSessionHas('people_ok', 'Granted manager (Project: Digital Services).');
    }

    public function test_only_an_admin_grant_puts_anyone_in_a_strong_group(): void
    {
        // Owner, 2026-11-06 (D13): "only site admins should need a passkey". Every project
        // level, AI and Moderator touch no group; an admin grant goes through databook-admins first.
        $admin = $this->person('Ada', [['admin', null]], 'a1111111-1111-4111-8111-111111111111');
        $people = [['Rey', 'manager', 'project:digital-services', 'b2222222-2222-4222-8222-222222222222'],
                   ['Pia', 'project-admin', 'project:ops', 'c3333333-3333-4333-8333-333333333333'],
                   ['Mo', 'moderator', null, 'd4444444-4444-4444-8444-444444444444'],
                   ['Al', 'ai', null, 'f6666666-6666-4666-8666-666666666666']];
        foreach ($people as [$name, $role, $scope, $sub]) {
            $id = $this->person($name, [], $sub);
            $this->as($admin)->post("/admin/people/$id/grants", ['role' => $role, 'scope' => $scope ?? '']);
            $this->assertSame([[$role, $scope]], $this->grants($id), "the $role grant is written");
        }
        $this->assertSame([], array_values(array_filter($this->calls, fn ($c) => str_contains($c, '/add_user/'))));
        $ada2 = $this->person('Ada2', [], 'e5555555-5555-4555-8555-555555555555');
        $this->as($admin)->post("/admin/people/$ada2/grants", ['role' => 'admin']);
        $this->assertSame(['POST /core/groups/pk-databook-admins/add_user/'],
            array_values(array_filter($this->calls, fn ($c) => str_contains($c, '/add_user/'))));
    }

    // ── the Workspace of a project-scoped person ──────────────────────────

    /** What the api answers a reviewer for Digital Services (api/tests/test_project_grants.py). */
    private const DS_REVIEWER = ['/review/queues' => ['queues' => [
            ['queue' => 'org-matching', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 4],
            ['queue' => 'program-names', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 122],
            ['queue' => 'license-replacements', 'kind' => 'data', 'mode' => 'decide', 'awaiting' => 9],
            ['queue' => 'contract-annotations', 'kind' => 'moderation', 'mode' => 'decide', 'awaiting' => 3,
             'by_project' => ['digital-services' => 3]],
            ['queue' => 'data-answers', 'kind' => 'moderation', 'mode' => 'decide', 'awaiting' => 1,
             'by_project' => ['digital-services' => 1]],
            ['queue' => 'contract-reviews', 'kind' => 'moderation', 'mode' => 'decide', 'awaiting' => 1,
             'by_project' => ['digital-services' => 1]]]],
        '/admin/vendor-hq' => ['counts' => ['queue' => 31], 'queue' => []]];

    public function test_a_digital_services_reviewer_moderates_its_queues_and_works_vendor_hq(): void
    {
        $this->api(self::DS_REVIEWER);
        $rey = $this->person('Rey', [['reviewer', 'project:digital-services']]);
        // Moderation is the project's own task since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §2):
        // the old section's address sends a non-admin to their projects
        $this->as($rey)->get('/review/moderation')->assertStatus(302)->assertRedirect(route('my.tasks'));
        $this->as($rey)->get('/my/projects/digital-services/moderation')->assertOk()
            ->assertSee('<h1 class="mb-0">Digital Services</h1>', false)
            ->assertSeeInOrder(['Contract notes', '<span class="db-ws-hub-count">3</span>', 'Data answers', 'Contract reviews', 'Opinions'], false)
            ->assertSee('href="' . route('review.queue', ['queue' => 'data-answers', 'project' => 'digital-services']) . '"', false)
            ->assertDontSee('data-tool="moderation"', false);
        // a Manager of Digital Services moderates nothing of Databook Ops'
        $this->as($rey)->get('/my/projects/ops/moderation')->assertNotFound();
        $page = $this->as($rey)->get('/my/projects/digital-services')->assertOk();
        $page->assertSeeInOrder(['>Moderation</a>', '<td class="text-end">5</td>'], false);   // 3 + 1 + 1
        // Opportunities plan step 6: two tasks; the assessments task carries its folded queue's 9.
        $page->assertSeeInOrder(['Opportunities', 'Open-source and AI-coding assessments', '<td class="text-end">9</td>',
                'Tech Vendor HQ map', '<td class="text-end">31</td>'], false)
            ->assertDontSee('License replacements');
        // A member's Your work is reached from the account menu's Your projects, never the left
        // menu (owner, 2026-11-04); the page itself offers a manager Manage site.
        $page->assertSee('data-label="Projects" aria-expanded="true"', false)
            ->assertDontSee('data-label="Your work"', false)->assertDontSee('data-label="Manage site"', false)
            ->assertSee('href="' . route('my.project.site.home', ['project' => 'digital-services']) . '"', false);
        $this->as($rey)->get('/my/account')->assertOk()->assertSee('Reviewer of Digital Services');
        // Vendor HQ is theirs in the app's gate too (the implied vendor-review role)
        $this->assertNotSame(403, $this->as($rey)->get('/admin/vendor-hq')->getStatusCode());
    }

    public function test_a_maintenance_reviewer_gets_neither_vendor_hq_nor_opinions(): void
    {
        $this->api(['/review/queues' => ['queues' => [
            ['queue' => 'org-matching', 'kind' => 'data', 'mode' => 'decide', 'awaiting' => 4],
            ['queue' => 'program-names', 'kind' => 'data', 'mode' => 'decide', 'awaiting' => 122],
            ['queue' => 'data-answers', 'kind' => 'moderation', 'mode' => 'decide', 'awaiting' => 1,
             'by_project' => ['ops' => 1]]]]]);
        $mo = $this->person('Mo', [['reviewer', 'project:ops']]);
        $this->as($mo)->get('/my/projects/ops/moderation')->assertOk()
            ->assertSee('Data answers')->assertDontSee('Opinions');
        $this->as($mo)->get('/my/projects/digital-services/moderation')->assertNotFound();
        $this->as($mo)->get('/my/projects/digital-services')->assertOk()
            ->assertDontSee('Tech Vendor HQ map');
        $this->as($mo)->get('/admin/vendor-hq')->assertForbidden();
    }

    public function test_project_access_shows_the_closed_task_in_its_project(): void
    {
        // the api lists license-replacements to a volunteer with access to Digital Services
        $this->api(['/review/queues' => ['queues' => [
            ['queue' => 'license-replacements', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 9],
            ['queue' => 'program-names', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 122],
            ['queue' => 'org-matching', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 4]]]]);
        $vic = $this->person('Vic', [['volunteer', null], ['volunteer', 'project:digital-services']]);
        // (since step 6 the queue is counted on the assessments task, never listed on its own)
        $this->as($vic)->get('/my/projects/digital-services')->assertOk()
            ->assertSeeInOrder(['Open-source and AI-coding assessments', '<td class="text-end">9</td>'], false)
            ->assertDontSee('License replacements')->assertDontSee('Tech Vendor HQ map')
            // a member (project access), not a manager: no Manage site on their work's page
            ->assertDontSee('href="' . route('my.project.site.home', ['project' => 'digital-services']) . '"', false);
        // a Member moderates nothing (D11)
        $this->as($vic)->get('/review/moderation')->assertRedirect(route('my.tasks'));
        $this->as($vic)->get('/my/projects/digital-services/moderation')->assertNotFound();
    }

    // ── the one menu of a volunteer with no project grant ──────────────────

    /**
     * The one left menu (docs/ONE-MENU-PLAN.md §2) of an approved volunteer with no project
     * grant: Data, Projects, About, as everyone's (owner, 2026-11-04); Chat in the app bar,
     * the dashboard and Data health in the account menu; no Moderation or Admin anywhere.
     * Its Resources page has gone and 301s (WorkspaceMoves). It replaced a byte fixture of
     * the old Workspace menu, which the one menu replaced.
     */
    public function test_an_ordinary_volunteer_gets_the_one_menu_with_no_project_children(): void
    {
        $this->api(['/review/queues' => ['queues' => [
            ['queue' => 'program-names', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 122],
            ['queue' => 'org-matching', 'kind' => 'data', 'mode' => 'answer', 'awaiting' => 4]]]]);
        config(['ask.enabled' => true]);
        $val = $this->person('Val', [['volunteer', null]]);
        $html = $this->as($val)->get('/my/projects/digital-services')->assertOk()->getContent();
        $rail = substr($html, strpos($html, 'id="wsRail"'));
        $rail = substr($rail, 0, strpos($rail, '</nav>'));
        foreach (['City Government', 'Projects', 'Maps', 'About'] as $label)
            $this->assertStringContainsString('data-label="' . $label . '"', $rail, $label);
        foreach (['Dashboard', 'Chat', 'Workspace', 'Resources', 'Moderation', 'Admin', 'Your work', 'Manage site', 'View site', 'Data health'] as $label)
            $this->assertStringNotContainsString('data-label="' . $label . '"', $rail, $label);
        $this->assertStringContainsString('aria-label="Chat"', $html);
        $this->assertStringNotContainsString('data-tool=', $html, 'no Moderation or Admin in the bar');
        $this->assertSame(301, $this->as($val)->get('/my/resources')->getStatusCode());
        $this->as($val)->get('/review/moderation')->assertRedirect(route('my.tasks'));
        foreach (['digital-services', 'ops', 'databook-ai'] as $slug)
            $this->as($val)->get("/my/projects/$slug/moderation")->assertNotFound();
    }
}
