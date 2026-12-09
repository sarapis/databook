<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * View as (owner, 2026-11-13; App\Identity\ViewAs, the Grasp design): an admin sees
 * Databook as one person sees it.
 *
 * What matters most:
 * 1. Only an admin can start it, checked server-side; never as another admin or yourself.
 * 2. It is exactly their view: `me` is theirs, so every gate, menu and button is theirs,
 *    and every admin surface is closed while viewing.
 * 3. It is read-only: every write is refused but ending the view and signing out, and
 *    every api call says so (X-Databook-View-As) beside the ADMIN's own token.
 * 4. A bar on every page says whose view it is and ends it in one click.
 * 5. It is recorded: start and end, and how it ended (stopped, expired, no longer admin...).
 */
class ViewAsTest extends TestCase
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
                  '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_13_000000_create_view_as_log.php'] as $m)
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

    // ── helpers ────────────────────────────────────────────────────────────

    private function person(string $name, array $roles = []): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            // Trusted and project-admin grants name a project (Postgres checks grants_*_names_a_project).
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now(),
                'scope' => in_array($r, ['trusted', 'project-admin'], true) ? 'project:digital-services' : null]);
        return $id;
    }

    /** Signed in as $id, optionally already viewing as $viewing (expiring at $expires). */
    private function asPerson(int $id, ?int $viewing = null, ?int $expires = null, ?int $logId = null): self
    {
        $identity = ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600];
        if ($viewing !== null) {
            $logId ??= DB::connection('accounts')->table('view_as_log')->insertGetId([
                'admin_person_id' => $id, 'target_person_id' => $viewing, 'started_at' => now()]);
            $identity['view_as'] = ['person_id' => $viewing, 'log_id' => $logId,
                'by' => ['id' => $id, 'name' => 'Ada'], 'expires_at' => $expires ?? time() + 3600];
        }
        return $this->withSession(['identity' => $identity]);
    }

    private function api(array $routes = []): void
    {
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes ?: (object) []));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function recorded(): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        return array_map(fn ($l) => json_decode($l, true),
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function logRows(): array
    {
        return DB::connection('accounts')->table('view_as_log')->orderBy('id')->get()->map(fn ($r) => (array) $r)->all();
    }

    // ── 1. who can start it ────────────────────────────────────────────────

    public function test_only_an_admin_may_open_the_picker_or_start_a_view(): void
    {
        $nora = $this->person('Nora');
        $this->get('/admin/view-as')->assertRedirect('/sign-in?return=%2Fadmin%2Fview-as');
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)
            ->post('/admin/view-as', ['person_id' => $nora])->assertStatus(401);
        foreach (['volunteer', 'reviewer', 'trusted', 'vendor-review', 'project-admin'] as $r) {
            $p = $this->person("P-$r", [$r]);
            $this->asPerson($p)->get('/admin/view-as')->assertForbidden();
            $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->asPerson($p)
                ->post('/admin/view-as', ['person_id' => $nora])->assertForbidden();
        }
        $this->assertSame([], $this->logRows(), 'a refused start recorded a view');
    }

    public function test_it_is_refused_while_identity_is_off_whatever_basic_header_arrives(): void
    {
        // review 2026-11-14 L30: the workspace gate refuses outright with identity off
        config(['identity.enabled' => false]);
        $this->withServerVariables(['PHP_AUTH_USER' => 'ops'])->get('/admin/view-as')->assertForbidden();
    }

    public function test_the_picker_lists_people_and_says_who_cannot_be_viewed_as(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $this->person('Nora');
        $this->person('Vic', ['volunteer']);
        $this->person('Otto', ['admin']);
        $html = $this->asPerson($ada)->get('/admin/view-as')->assertOk()
            ->assertSee('Registered, no grant')->assertSee('Volunteer')->getContent();
        $this->assertSame(2, substr_count($html, 'name="person_id"'), 'only Nora and Vic can be picked');
        $this->assertStringContainsString('>Admin</span>', $html, 'another admin is listed, not pickable');
        $this->assertStringContainsString('>You</span>', $html);
        $this->asPerson($ada)->get('/admin/view-as?q=vic')->assertOk()->assertSee('vic@example.org')
            ->assertDontSee('nora@example.org');
    }

    public function test_never_as_another_admin_yourself_or_a_turned_off_account(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $otto = $this->person('Otto', ['admin']);
        $gone = $this->person('Gone');
        DB::connection('accounts')->table('person')->where('id', $gone)->update(['disabled_at' => now()]);
        foreach ([$otto, $ada, $gone, 999999] as $target)
            $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->asPerson($ada)
                ->post('/admin/view-as', ['person_id' => $target])
                ->assertRedirect('/admin/view-as')->assertSessionHas('view_as_error')
                ->assertSessionMissing('identity.view_as');
        $this->assertSame([], $this->logRows());
    }

    // ── 2–5. starting, seeing, writing, stopping ────────────────────────────

    public function test_an_admin_views_as_a_registered_person_and_sees_their_view(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->asPerson($ada)
            ->post('/admin/view-as', ['person_id' => $nora])->assertRedirect('/my')
            ->assertSessionHas('identity.view_as.person_id', $nora);
        [$row] = $this->logRows();
        $this->assertSame([$ada, $nora, '', null], [(int) $row['admin_person_id'], (int) $row['target_person_id'],
            $row['target_roles'], $row['ended_at']], 'the start is recorded, with their grants then');

        // What a registered person with no grant can open, they open; with the bar.
        $my = $this->asPerson($ada, $nora, logId: $row['id'])->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString('Viewing as <strong>Nora</strong> (registered, no grant)', $my);
        $this->assertStringContainsString(route('view-as.stop'), $my, 'the bar has its one-click exit');
        $this->assertStringContainsString('Stop viewing', $my);

        // Every admin surface is closed, the picker included: `me` is Nora.
        foreach (['/admin', '/admin/people', '/admin/access', '/admin/view-as', '/admin/moderation', '/admin/emails'] as $path)
            $this->asPerson($ada, $nora, logId: $row['id'])->get($path)->assertForbidden();
        // ...and so is what needs a level she does not hold (an open queue is open to her: D10).
        $this->asPerson($ada, $nora, logId: $row['id'])->get('/review')->assertForbidden();
        // The 403 she would get is drawn as she would get it, under the bar.
        $this->asPerson($ada, $nora, logId: $row['id'])->get('/admin')->assertSee('Viewing as')
            ->assertSee("This page needs a role your account doesn't have", false);
    }

    public function test_viewing_as_a_volunteer_opens_what_a_volunteer_opens_and_no_more(): void
    {
        $this->api(['/review/queues' => ['queues' => []]]);
        $ada = $this->person('Ada', ['admin']);
        $vic = $this->person('Vic', ['volunteer']);
        $this->asPerson($ada, $vic)->get('/my')->assertOk()->assertSee('Viewing as')->assertSee('grants: volunteer');
        $this->assertNotSame(403, $this->asPerson($ada, $vic)->get('/review/program-names')->status(),
            'a volunteer works a queue');
        foreach (['/admin', '/admin/people', '/review'] as $path)
            $this->asPerson($ada, $vic)->get($path)->assertForbidden();
    }

    public function test_the_menu_is_theirs_not_the_admins(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        $own = $this->asPerson($ada)->get('/my')->assertOk()->getContent();
        $this->assertStringContainsString(route('admin.people'), $own, 'the admin sees the admin menu as themself');
        $viewed = $this->asPerson($ada, $nora)->get('/my')->assertOk()->getContent();
        $this->assertStringNotContainsString(route('admin.people'), $viewed, 'the admin menu showed in Nora\'s view');
        $this->assertStringNotContainsString(route('admin.view-as'), $viewed);
    }

    public function test_writes_are_refused_while_viewing_and_change_nothing(): void
    {
        $this->api();
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        $vic = $this->person('Vic');
        $csrf = \App\Http\Middleware\VerifyCsrfToken::class;
        // Her own credit switch: it writes the SIGNED-IN person's row, so it would be hers.
        $this->withoutMiddleware($csrf)->asPerson($ada, $nora)->post('/my/account/credit', ['public' => '1'])
            ->assertForbidden()->assertSee('Nothing can be changed while viewing as Nora');
        $this->assertFalse((bool) DB::connection('accounts')->table('person')->where('id', $nora)->value('public_attribution'));
        // A volunteer application, an AI key, a follow, a review answer, starting another view.
        foreach (['/my/volunteer', '/my/ai-tools/keys', '/t/12345/follow', '/review/program-names/x/answer', '/admin/view-as',
                  '/my/volunteer-interest'] as $path)
            $this->withoutMiddleware($csrf)->asPerson($ada, $nora)->post($path, ['person_id' => $vic])->assertForbidden();
        $this->withoutMiddleware($csrf)->asPerson($ada, $nora)->postJson('/my/account/credit', ['public' => '1'])
            ->assertForbidden()->assertJson(['view_as' => true]);
        foreach (['put', 'patch', 'delete'] as $verb)
            $this->withoutMiddleware($csrf)->asPerson($ada, $nora)->$verb('/my/account/credit')->assertForbidden();
        $this->assertSame([], array_filter($this->recorded(), fn ($c) => $c['method'] !== 'GET'),
            'a write reached the api while viewing');
        $this->assertSame([], array_filter($this->logRows(), fn ($r) => (int) $r['target_person_id'] !== $nora),
            'a second view was started from inside one');
        $this->assertSame(0, DB::connection('accounts')->table('volunteer_application')->count());
    }

    public function test_every_api_call_while_viewing_carries_the_marker_and_the_admins_own_token(): void
    {
        $this->api(['/review/queues' => ['queues' => []]]);
        $ada = $this->person('Ada', ['admin']);
        $vic = $this->person('Vic', ['volunteer']);
        $this->asPerson($ada, $vic)->get('/my')->assertOk();
        $calls = array_filter($this->recorded(), fn ($c) => $c['user'] !== null);
        $this->assertNotEmpty($calls, '/my asked the api nothing as a person');
        foreach ($calls as $c) {
            $this->assertSame("token-$ada", $c['user'], 'a token other than the admin\'s own was sent');
            $this->assertSame((string) $vic, $c['view_as'], "{$c['uri']} went without the view-as marker");
        }
        // As themself, no marker.
        $this->log = '';
        $this->api(['/review/queues' => ['queues' => []]]);
        $this->asPerson($ada)->get('/my')->assertOk();
        $this->assertSame([], array_filter($this->recorded(), fn ($c) => $c['view_as'] !== null));
    }

    public function test_a_link_read_while_viewing_is_the_publics_never_the_admins(): void
    {
        // Review 2026-11-22 S12: a key read carried the ADMIN's token (and the api refuses every
        // POST while viewing as), so View as showed more, or nothing. It now reads as the public,
        // and a link that needs a sign-in says it cannot be opened as the person here.
        $token = str_repeat('k', 43);
        $this->api(['/project-sites/_preview' => ['__status' => 401, '__body' => ['detail' => 'signin']]]);
        $ada = $this->person('Ada', ['admin']);
        $vic = $this->person('Vic', ['volunteer']);
        $this->asPerson($ada, $vic)->get('/preview/' . $token)->assertStatus(401)
            ->assertSee('cannot be opened as them here')->assertDontSee('Sign in to Databook</a>', false);
        $read = collect($this->recorded())->firstWhere('uri', '/project-sites/_preview');
        $this->assertNotNull($read, 'the preview was read');
        $this->assertNull($read['user'], 'no admin token on a key read while viewing');
        $this->assertNull($read['view_as'], 'a public read carries no view-as marker');
    }

    public function test_a_view_never_opens_the_persons_saved_address(): void
    {
        // Review 2026-11-14 M2: /my and /my/place read the address by the VIEWED person's id.
        $this->api();
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        \App\Identity\YourPlace::save($nora, ['label' => '12 Secret Lane, Brooklyn', 'bin' => '3000001', 'bbl' => '3000010001']);
        foreach (['/my', '/my/places'] as $path)
            $this->asPerson($ada, $nora)->get($path)->assertOk()
                ->assertDontSee('12 Secret Lane')->assertSee('a saved address is private to the person');
        // Nora herself still sees it.
        $this->asPerson($nora)->get('/my/places')->assertOk()->assertSee('12 Secret Lane');
    }

    public function test_a_view_marks_no_updates_seen(): void
    {
        // Review 2026-11-14 M1: GET /my (and /my/updates, folded into it 2026-12-03) sent mark_seen=1, a write on the admin's account.
        $this->api();
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        $this->asPerson($ada, $nora)->get('/my')->assertOk();
        $this->asPerson($ada, $nora)->get('/my/map')->assertOk();
        $updates = array_filter($this->recorded(), fn ($c) => str_starts_with($c['uri'], '/follows/mine/updates'));
        $this->assertNotEmpty($updates, 'the update feed was never asked for');
        foreach ($updates as $c)
            $this->assertStringNotContainsString('mark_seen', $c['uri']);
        // As themself, opening /my still marks them seen.
        $this->log = '';
        $this->api();
        $this->asPerson($ada)->get('/my')->assertOk();
        $this->assertNotEmpty(array_filter($this->recorded(), fn ($c) => str_contains($c['uri'], 'mark_seen=1')));
    }

    public function test_stopping_ends_the_view_records_it_and_returns_the_admin(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->asPerson($ada, $nora)
            ->post('/view-as/stop')->assertRedirect('/admin/view-as')->assertSessionMissing('identity.view_as');
        [$row] = $this->logRows();
        $this->assertNotNull($row['ended_at']);
        $this->assertSame('stopped', $row['end_reason']);
        $this->asPerson($ada)->get('/admin/view-as')->assertOk()->assertDontSee('Viewing as <strong>', false)
            ->assertSee('Stopped');
    }

    public function test_signing_out_ends_the_view(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        $this->withoutMiddleware(\App\Http\Middleware\VerifyCsrfToken::class)->asPerson($ada, $nora)->post('/sign-out');
        $this->assertSame('signed_out', $this->logRows()[0]['end_reason']);
    }

    public function test_it_ends_after_an_hour_or_when_its_footing_goes(): void
    {
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        $db = DB::connection('accounts');

        // The hour runs out: the next page is the admin's own again.
        $this->asPerson($ada, $nora, time() - 1)->get('/admin/view-as')->assertOk()->assertDontSee('Viewing as <strong>', false);
        $this->assertSame('expired', $this->logRows()[0]['end_reason']);

        // The admin loses the admin grant mid-view: it ends, and they are no one special.
        $db->table('grants')->where('person_id', $ada)->update(['revoked_at' => now()]);
        $this->asPerson($ada, $nora)->get('/my')->assertOk()->assertDontSee('Viewing as <strong>', false);
        $this->assertSame('no_longer_admin', $this->logRows()[1]['end_reason']);
        $db->table('grants')->insert(['person_id' => $ada, 'role' => 'admin', 'granted_at' => now()]);

        // The person is made an admin, or turned off, mid-view: it ends.
        $db->table('grants')->insert(['person_id' => $nora, 'role' => 'admin', 'granted_at' => now()]);
        $this->asPerson($ada, $nora)->get('/admin/view-as')->assertOk();
        $this->assertSame('target_unavailable', $this->logRows()[2]['end_reason']);
        $db->table('grants')->where('person_id', $nora)->delete();
        $db->table('person')->where('id', $nora)->update(['disabled_at' => now()]);
        $this->asPerson($ada, $nora)->get('/admin/view-as')->assertOk();
        $this->assertSame('target_unavailable', $this->logRows()[3]['end_reason']);
    }

    public function test_a_view_belongs_to_the_admin_who_started_it(): void
    {
        // A session whose view names someone else as the looker is not honoured.
        $ada = $this->person('Ada', ['admin']);
        $bea = $this->person('Bea', ['admin']);
        $nora = $this->person('Nora');
        $log = DB::connection('accounts')->table('view_as_log')->insertGetId([
            'admin_person_id' => $bea, 'target_person_id' => $nora, 'started_at' => now()]);
        $this->withSession(['identity' => ['person_id' => $ada, 'access_token' => 't', 'access_expires_at' => time() + 3600,
            'view_as' => ['person_id' => $nora, 'log_id' => $log, 'by' => ['id' => $bea, 'name' => 'Bea'],
                          'expires_at' => time() + 3600]]])
            ->get('/admin/view-as')->assertOk()->assertDontSee('Viewing as <strong>', false);
    }

    /** The cache keys the array store holds now. */
    private function cacheKeys(): array
    {
        $store = Cache::getStore();
        return array_keys((fn () => $this->storage)->call($store));
    }

    public function test_a_views_menu_counts_are_never_cached_as_the_persons_own(): void
    {
        // Review 2026-11-20 L29: computed with the ADMIN's token, the counts were stored under the
        // person's own key, so the person saw the admin's counts for a minute after the view.
        $this->api(['/follows/mine/unseen' => ['unseen' => 5], '/project-sites/_tasks/mine' => ['projects' => ['p' => 3]],
                    '/review/queues' => ['queues' => []]]);
        $ada = $this->person('Ada', ['admin']);
        $vic = $this->person('Vic', ['volunteer']);
        $this->asPerson($ada, $vic)->get('/my')->assertOk();
        $vics = array_filter($this->cacheKeys(), fn ($k) => str_contains($k, "follows-unseen:$vic")
            || str_contains($k, "workspace-nav:v4:person:$vic:"));
        $this->assertNotEmpty($vics, 'the view cached no menu counts at all');
        foreach ($vics as $k)
            $this->assertStringEndsWith(":viewed-by:$ada", $k, "a view's count was cached as the person's own: $k");
        // Vic as himself reads (and caches) his own, under his own key.
        Cache::flush();
        $this->asPerson($vic)->get('/my')->assertOk();
        $this->assertSame([], array_filter($this->cacheKeys(), fn ($k) => str_contains($k, 'viewed-by')));
    }

    public function test_a_view_never_lists_the_persons_email_lists(): void
    {
        // Review 2026-11-20 L29: /my/notifications read the viewed person's subscriptions, which
        // ViewAs says the app never shows; like the saved address, they are private to the person.
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_02_000000_email_subscription.php', '--force' => true]);
        $this->api();                                   // follows and notice settings unread: the page says so
        $ada = $this->person('Ada', ['admin']);
        $nora = $this->person('Nora');
        DB::connection('accounts')->table('email_subscription')->insert(['list' => \App\Identity\Subscriptions::UPDATES,
            'email' => 'nora@example.org', 'person_id' => $nora, 'source' => 'footer', 'subscribed_at' => now()]);
        $this->asPerson($ada, $nora)->get('/my/notifications')->assertOk()
            ->assertDontSee('from the newsletter form')->assertSee('the lists an address is on are private to the person');
        $this->asPerson($nora)->get('/my/notifications')->assertOk()->assertSee('from the newsletter form');
    }
}
