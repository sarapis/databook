<?php

namespace Tests\Feature;

use App\Http\Middleware\VerifyCsrfToken;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * /review and /admin/orgs onto grants (RequireWorkspaceRole; Review and
 * OrgAdmin with identity on). The api enforces the same roles on every call;
 * these pin what the APP will render and send.
 *
 * ⚠ The gate must fail closed in BOTH modes: identity on needs the role;
 * identity off refuses everyone (review 2026-11-14 L30: PHP fills PHP_AUTH_USER
 * from ANY `Authorization: Basic` header, so it proves nothing). Nothing reaches
 * the api without a person holding the role.
 */
class ReviewGateTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';

    /** @var resource|null */
    private $server;
    private string $log = '';
    private string $body = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        foreach (['2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php',
                  '2026_11_24_000000_access_model_roles.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    protected function tearDown(): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ([$this->log, $this->body] as $f)
            if ($f && file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(?array $answer = null, int $status = 200): void
    {
        $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $env = ['API_RECORDER_LOG' => $this->log, 'API_RECORDER_STATUS' => (string) $status];
        if ($answer !== null) {
            $this->body = tempnam(sys_get_temp_dir(), 'apibody');
            file_put_contents($this->body, json_encode($answer));
            $env['API_RECORDER_BODY'] = $this->body;
        }
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function recorded(): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_map(fn ($l) => json_decode($l, true), array_values($lines));
    }

    /** A signed-in person holding $roles (a role, or [role, scope]), with a live access token. */
    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => is_array($r) ? $r[0] : $r,
                'scope' => is_array($r) ? $r[1] : null, 'granted_at' => now()]);
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    // ── identity OFF: nothing opens, whatever the request carries ──────────

    public function test_identity_off_without_the_nginx_credential_nothing_opens(): void
    {
        config(['identity.enabled' => false]);
        $this->api();
        $this->get('/review')->assertForbidden();
        $this->get('/sites/ops/org-register')->assertForbidden();
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/review/program-names/x', ['verb' => 'accept'])->assertForbidden();
        $this->assertSame([], $this->recorded());
    }

    public function test_identity_off_a_basic_header_opens_nothing(): void
    {
        // review 2026-11-14 L30 (owner ruling): with identity off the workspace refuses, and
        // an `Authorization: Basic` header is no way in. Under php-fpm PHP itself turns that
        // header into PHP_AUTH_USER, unverified, so both forms are sent here.
        config(['identity.enabled' => false]);
        $this->api();
        $basic = ['Authorization' => 'Basic ' . base64_encode('anyone:anything')];
        $as = ['PHP_AUTH_USER' => 'anyone', 'PHP_AUTH_PW' => 'anything', 'REMOTE_USER' => 'anyone'];
        foreach (['/review', '/sites/ops/org-register', '/sites/ops/security', '/admin', '/maps', '/maps/capital-planning', '/maps/city-facilities', '/maps/city-council', '/maps/housing-development', '/maps/buildings-lots', '/maps/schools', '/maps/public-safety'] as $url)
            $this->assertSame(403, $this->withHeaders($basic)->withServerVariables($as)->get($url)->status(), $url);
        $this->withoutMiddleware(VerifyCsrfToken::class)->withHeaders($basic)->withServerVariables($as)
            ->post('/review/program-names/x', ['verb' => 'accept'])->assertForbidden();
        $this->withoutMiddleware(VerifyCsrfToken::class)->withHeaders($basic)->withServerVariables($as)
            ->postJson('/sites/ops/org-register/170100340/unretire', ['actor' => 'mallory'])->assertForbidden();
        $this->assertSame([], $this->recorded(), 'a Basic header reached the api with identity off');
    }

    public function test_a_review_failure_renders_the_review_error_page_with_the_workspace_nav(): void
    {
        // (moved from WorkspaceTest, which reached /review through the retired Basic path)
        config(['apis.fapi_entry' => 'http://127.0.0.1:9']);   // port 9, "discard": refuses
        $res = $this->as('Rev', ['reviewer'])->get('/review');
        $res->assertStatus(503);
        $res->assertSee('The review queues could not be read');
        $res->assertSee('The API could not be reached');
        $res->assertDontSee('The register could not be read');
        // the one left menu (docs/ONE-MENU-PLAN.md): the queues are Databook Ops's work
        // (the project a queue no project names lands in), listed under Projects (owner, 2026-10-30)
        $res->assertSee('data-label="Projects" aria-expanded="true"', false);
    }

    // ── identity ON: the role decides ──────────────────────────────────────

    public function test_signed_out_a_post_is_refused_not_redirected(): void
    {
        $this->api();
        $this->withoutMiddleware(VerifyCsrfToken::class)
            ->post('/review/program-names/x', ['verb' => 'accept'])->assertStatus(401);
        $this->assertSame([], $this->recorded());
    }

    public function test_pending_and_volunteers_cannot_review(): void
    {
        $this->api();
        $this->as('Pending', [])->get('/review')->assertForbidden();
        $this->as('Vol', ['volunteer'])->get('/review')->assertForbidden();
        $this->assertSame([], $this->recorded());
    }

    public function test_another_projects_manager_reviews_but_never_opens_the_org_register(): void
    {
        // The register is Databook Ops' since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §4):
        // "may judge a Digital Services queue" never grants "may rename an agency".
        $this->api();
        $ds = ['reviewer', 'project:digital-services'];
        $this->as('Rev', [$ds])->get('/review')->assertOk();
        $this->as('Rev2', [$ds])->get('/sites/ops/org-register')->assertNotFound();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Rev3', [$ds])->postJson('/sites/ops/org-register/170100340/retire', [])->assertNotFound();
        // an Ops MEMBER reads it, and still never writes it
        $this->as('Mem', [['member', 'project:ops']])->get('/sites/ops/org-register')->assertOk()
            ->assertDontSee('id="newOrgBtn"', false);
        $this->as('Mem2', [['member', 'project:ops']])->postJson('/sites/ops/org-register/170100340/retire', [])->assertNotFound();
        $this->as('Mem3', [['member', 'project:ops']])->postJson('/sites/ops/org-register/170100340/audit/9/revert', [])->assertNotFound();
        $this->assertSame([], array_filter(array_column($this->recorded(), 'uri'), fn ($u) => str_contains($u, '/retire') || str_contains($u, '/revert')),
            'a refused write costs the api nothing');
    }

    public function test_an_admin_and_an_ops_manager_reach_both(): void
    {
        $this->api();
        $this->as('Ada', ['admin'])->get('/review')->assertOk();
        $this->as('Ada2', ['admin'])->get('/sites/ops/org-register')->assertOk()->assertSee('id="newOrgBtn"', false);
        $this->as('Opm', [['manager', 'project:ops']])->get('/sites/ops/org-register')->assertOk()->assertSee('id="newOrgBtn"', false);
        // the old address moved, query string and all
        $this->get('/admin/orgs?q=hiring')->assertStatus(301)->assertRedirect(route('maintenance.org-register') . '?q=hiring');
        $this->get('/admin/orgs/170100340')->assertStatus(301)->assertRedirect(route('maintenance.org-register.edit', ['id' => 170100340]));
    }

    public function test_a_decision_sends_the_persons_token_and_no_name(): void
    {
        $this->api();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        // A basic-auth name ALSO present (nginx still in front during the move):
        // it must not be sent as the actor.
        $this->as('Rev', ['reviewer'])->withServerVariables(['PHP_AUTH_USER' => 'shared-htpasswd-user'])
            ->post('/review/program-names/item-1', ['verb' => 'accept', 'actor' => 'mallory']);
        $calls = $this->recorded();
        $this->assertSame('/review/queues/program-names/decisions', $calls[0]['uri']);
        $this->assertSame('token-of-Rev', $calls[0]['user']);
        $this->assertArrayNotHasKey('actor', array_filter($calls[0]['body'] ?? [], fn ($v) => $v !== null),
            'with identity on, no name may be sent beside the token');
    }

    public function test_a_decision_sends_the_proposal_the_page_showed(): void
    {
        // review 2026-11-14 M8: the api refuses (409) a decision on a proposal that changed.
        $this->api(['ok' => true]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Rev', ['reviewer'])
            ->post('/review/program-names/item-1', ['verb' => 'accept', 'proposal_sig' => '0123456789abcdef'])
            ->assertRedirect(route('review.queue', ['program-names']));
        $this->assertSame('0123456789abcdef', $this->recorded()[0]['body']['proposal_sig'] ?? null);
    }

    public function test_a_recorded_decision_whose_effect_is_unconfirmed_stays_on_the_item_and_says_so(): void
    {
        // review 2026-11-14 L22: org-names records the answer when the normalizer timed out.
        $this->api(['ok' => true, 'applied' => ['applied' => false, 'unconfirmed' => true,
            'warning' => 'The answer is recorded, but the normalizer did not confirm the re-match']]);
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Rev', ['reviewer'])
            ->post('/review/org-names/abc', ['verb' => 'accept', 'proposal_sig' => 'x', 'next' => 'def'])
            ->assertRedirect(route('review.item', ['org-names', 'abc']))
            ->assertSessionHas('error', 'The answer is recorded, but the normalizer did not confirm the re-match');
    }

    public function test_an_org_edit_sends_the_persons_token_and_no_name(): void
    {
        $this->api();
        $this->withoutMiddleware(VerifyCsrfToken::class);
        $this->as('Ada', ['admin'])->withServerVariables(['PHP_AUTH_USER' => 'shared-htpasswd-user'])
            ->postJson('/sites/ops/org-register/170100340/unretire', ['actor' => 'mallory']);
        $calls = $this->recorded();
        $this->assertSame('token-of-Ada', $calls[0]['user']);
        $this->assertArrayNotHasKey('actor', $calls[0]['body'] ?? []);
    }

    // ── what the reviewer sees ─────────────────────────────────────────────

    public function test_decisions_show_the_reviewers_name_not_their_id(): void
    {
        $db = DB::connection('accounts');
        $other = $db->table('person')->insertGetId(['email' => 'o@example.org', 'display_name' => 'Olu Other', 'created_at' => now()]);
        $this->api(['queue' => 'program-names', 'question' => 'Q', 'verbs' => ['accept'], 'total' => 1,
            'items' => [['item_id' => 'item-1', 'subject' => 'PASSPort',
                'decision' => ['verb' => 'accept', 'actor' => "person:$other", 'decided_at' => '2026-09-30'],
                'history' => [['verb' => 'accept', 'actor' => "person:$other", 'decided_at' => '2026-09-30'],
                              ['verb' => 'reject', 'actor' => 'legacy-htpasswd-name', 'decided_at' => '2026-09-01']]]]]);
        $html = $this->as('Rev', ['reviewer'])->get('/review/program-names')->assertOk()->getContent();
        $this->assertStringContainsString('Olu Other', $html);
        $this->assertStringNotContainsString("person:$other", $html);
    }

    public function test_a_queue_the_api_refuses_this_person_says_so_as_a_403(): void
    {
        $this->api(['detail' => 'this needs the reviewer (org-vendors) role'], 403);
        $this->as('Rev', ['reviewer'])->get('/review/org-vendors')->assertForbidden()
            ->assertSee('You do not review this queue')
            ->assertSee('this needs the reviewer (org-vendors) role')
            ->assertDontSee('credential is missing');
    }

    public function test_a_queue_the_api_does_not_know_is_a_404_not_an_outage(): void
    {
        // Live check 2026-11-23: /review/queues/ask-feedback (the api's address typed into the
        // app) read "queues" as a queue name; the api's 404 rendered as a 502 outage page.
        $this->api(['detail' => "unknown queue 'queues'"], 404);
        $this->as('Rev', ['reviewer'])->get('/review/queues/ask-feedback')->assertNotFound()
            ->assertDontSee('could not be read');
        $this->as('Rev', ['reviewer'])->get('/review/no-such-queue')->assertNotFound();
    }

    public function test_a_reviewers_nav_hides_the_admin_only_sections(): void
    {
        $this->api();
        // Admin is the app bar's (owner, 2026-11-04): a dropdown of its pages an admin sees and
        // a reviewer never does.
        $html = $this->as('Rev', ['reviewer'])->get('/review')->getContent();
        $this->assertStringNotContainsString('data-tool="admin"', $html);
        // no Moderation tool since 2026-11-24 (docs/WORKSPACE-REGROUP-PLAN.md §2): a project's is its task
        $this->assertStringNotContainsString('data-tool="moderation"', $html);
        $this->assertStringNotContainsString('Org register', $html);      // Databook Ops' since 2026-11-24
        // ⚠ Not '>People<': the site's main header has its own People link.
        $this->assertStringNotContainsString('/admin/people', $html);
        $html = $this->as('Ada', ['admin'])->get('/review')->getContent();
        $this->assertStringContainsString('<a href="' . route('admin.home') . '">Admin home</a>', $html);
        $this->assertStringContainsString('<summary class="db-appbar-tool" aria-label="Administration" title="Administration">', $html, 'not the current tool on /review');
        $html = $this->as('Ada2', ['admin'])->get('/admin/people')->getContent();
        $this->assertStringNotContainsString('Org register', $html, "the register left Administration for Databook Ops (2026-11-24)");
        $this->assertStringContainsString('/admin/people', $html);
        $this->assertStringContainsString('href="' . route('admin.moderation') . '"', $html, "Administration's sitewide Moderation");
    }
}
