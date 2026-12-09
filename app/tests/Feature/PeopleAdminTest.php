<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * /admin/people and identity:grant (App\Identity\Grants, AuthentikGroups).
 *
 * The property under test is ORDER: a reviewer/admin grant is written only after
 * the person was added to the Authentik group that stops them signing in by email
 * link (decision 17), and a revoke happens even if taking them out fails.
 * Authentik's API is faked; each test can make any call fail.
 */
class PeopleAdminTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const UUID = '0b5c4b1e-6a53-4c63-9d2f-7c0d1f0a9e11';

    private array $fail = [];      // substrings of URLs to answer with 500
    private array $calls = [];
    /** @var resource|null the stub api, for the track record */
    private $server;
    private array $files = [];

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'identity.internal_base' => null,
            'identity.authentik_api_token' => 'sync-token',
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        // The track record comes from the api; nothing listens here, so a test
        // that does not start the stub sees it unavailable at once.
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        // role_signin too: a grant asks SigninStrength which group it needs, and
        // without the table it fails closed (no grant at all).
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php',
                  '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);

        Http::fake(function ($request) {
            $url = $request->url();
            $this->calls[] = $request->method() . ' ' . preg_replace('#^https://accounts\.test/api/v3#', '', $url);
            foreach ($this->fail as $f)
                if (str_contains($url, $f))
                    return Http::response('nope', 500);
            if (str_contains($url, '/core/users/?'))
                return Http::response(['results' => str_contains($url, self::UUID) ? [['pk' => 42]] : []]);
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

    // ── helpers ────────────────────────────────────────────────────────────

    /** A stub api answering $answer to every path; requests go to the returned log. */
    private function api(array $answer): string
    {
        $log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $body = $this->files[] = tempnam(sys_get_temp_dir(), 'apibody');
        file_put_contents($body, json_encode($answer));
        $env = ['API_RECORDER_LOG' => $log, 'API_RECORDER_BODY' => $body];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        return $log;
    }

    private function person(string $email, string $subject = self::UUID): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => $email, 'display_name' => ucfirst(strtok($email, '@')), 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => $subject,
            'email' => $email, 'email_verified_at' => now(), 'linked_at' => now(), 'last_seen_at' => now()]);
        return $id;
    }

    private function asPerson(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_expires_at' => time() + 3600]]);
    }

    private function admin(): int
    {
        $id = $this->person('ada@example.org', '11111111-1111-4111-8111-111111111111');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $id, 'role' => 'admin', 'granted_at' => now()]);
        return $id;
    }

    private function grantsFor(int $id)
    {
        return DB::connection('accounts')->table('grants')->where('person_id', $id)->whereNull('revoked_at')->pluck('role')->all();
    }

    private function adds(): array
    {
        return array_values(array_filter($this->calls, fn ($c) => str_contains($c, '/add_user/')));
    }

    // ── who may reach it ───────────────────────────────────────────────────

    public function test_the_page_404s_while_identity_is_off(): void
    {
        config(['identity.enabled' => false]);
        $this->get('/admin/people')->assertNotFound();
    }

    public function test_signed_out_goes_to_sign_in(): void
    {
        $this->get('/admin/people')->assertRedirect('/sign-in?return=%2Fadmin%2Fpeople');
    }

    public function test_a_reviewer_is_not_an_admin(): void
    {
        $rev = $this->person('rev@example.org');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $rev, 'role' => 'reviewer', 'granted_at' => now()]);
        $target = $this->person('t@example.org', '22222222-2222-4222-8222-222222222222');
        $this->asPerson($rev)->get('/admin/people')->assertForbidden();
        $this->asPerson($rev)->post("/admin/people/$target/grants", ['role' => 'volunteer'])->assertForbidden();
        $this->assertSame([], $this->grantsFor($target));
    }

    public function test_a_pending_person_cannot_approve_themselves(): void
    {
        $me = $this->person('me@example.org');
        $this->asPerson($me)->post("/admin/people/$me/grants", ['role' => 'admin'])->assertForbidden();
        $this->assertSame([], $this->grantsFor($me));
    }

    public function test_an_admin_sees_everyone_and_says_when_followers_cannot_be_read(): void
    {
        $admin = $this->admin();
        $this->person('val@example.org');
        // No stub api: the followers cannot be read, so none are shown or counted.
        $this->asPerson($admin)->get('/admin/people')->assertOk()
            ->assertSee('2 people')->assertSee('val@example.org')->assertSee('No roles')
            ->assertSee('Followers could not be read just now');
    }

    // ── one list of everyone: accounts, followers, waiting (owner, 2026-11-24) ──

    private function follower(string $email, ?int $personId = null, int $active = 1, int $waiting = 0): array
    {
        return ['email' => $email, 'person_id' => $personId, 'active' => $active, 'waiting' => $waiting, 'stopped' => 0,
                'first_at' => '2026-11-20T10:00:00+00:00', 'last_at' => '2026-11-24T10:00:00+00:00',
                'follows' => [['kind' => 'title', 'label' => 'Oiler', 'status' => $waiting ? 'waiting' : 'active']]];
    }

    public function test_followers_join_their_account_or_stand_on_their_own(): void
    {
        $admin = $this->admin();
        $this->person('val@example.org');
        $this->person('zed@example.org', '22222222-2222-4222-8222-222222222222');
        // val's follow was made signed out, so it matches by address (any case); reader has no account.
        $log = $this->api(['people' => [], 'followers' => [$this->follower('Val@Example.org'),
            $this->follower('reader@example.net', null, 0, 1)]]);
        $this->asPerson($admin)->get('/admin/people')->assertOk()
            ->assertSee('4 people')->assertSee('Follows 1')
            ->assertSee('Followers without an account')->assertSee('reader@example.net')->assertSee('not confirmed yet');
        $this->asPerson($admin)->get('/admin/people?show=followers')->assertOk()
            ->assertSee('val@example.org')->assertSee('reader@example.net')->assertDontSee('zed@example.org');
        $this->asPerson($admin)->get('/admin/people?show=accounts')->assertOk()
            ->assertSee('zed@example.org')->assertDontSee('reader@example.net');
        $uris = array_map(fn ($l) => json_decode($l, true)['uri'], array_filter(explode("\n", file_get_contents($log))));
        $this->assertContains('/restricted/follows/followers', $uris);
    }

    // ── who follows what (owner, 2026-12-07) ──────────────────────────────

    private function overview(): array
    {
        $k = fn ($kind, $name, $active, $top = [], $ranked = true) => ['kind' => $kind, 'name' => $name, 'active' => $active,
            'waiting' => 1, 'stopped' => 2, 'by_email' => 1, 'signed_in' => $active - 1, 'feed_only' => 0, 'readers' => $active,
            'targets' => count($top) ?: 1, 'started_7d' => 1, 'stopped_7d' => 0, 'ranked' => $ranked, 'top' => $top];
        return ['kinds' => [
                $k('title', 'Title', 5, [['target' => '70467', 'label' => 'Captain', 'followers' => 3]]),
                $k('org', 'Organization', 2, [['target' => '12', 'label' => 'Department of Correction', 'followers' => 2]]),
                $k('near', 'Near a place', 1, [], false)],
            'totals' => ['active' => 8, 'waiting' => 3, 'stopped' => 6, 'by_email' => 3, 'signed_in' => 5, 'feed_only' => 0,
                'started_7d' => 3, 'stopped_7d' => 0],
            'readers' => ['readers' => 4, 'with_account' => 3, 'without_account' => 1, 'daily' => 3, 'weekly' => 1, 'no_email' => 0,
                'one_follow' => 2, 'two_to_five' => 2, 'over_five' => 0, 'several_kinds' => 1, 'most_follows' => 3, 'waiting_only' => 1],
            'weeks' => [['week' => '2026-11-30', 'started' => 4, 'stopped' => 1, 'active' => 6, 'new_readers' => 2],
                ['week' => '2026-12-07', 'started' => 3, 'stopped' => 0, 'active' => 8, 'new_readers' => 1]],
            'top_n' => 10, 'unranked' => ['near'], 'unconfirmed_days' => 7];
    }

    public function test_who_follows_what_is_an_admins_page_and_never_cached(): void
    {
        config(['identity.enabled' => false]);
        $this->get('/admin/usage/following')->assertForbidden();   // workspace:admin refuses while identity is off
        config(['identity.enabled' => true]);
        $this->get('/admin/usage/following')->assertRedirect('/sign-in?return=%2Fadmin%2Fusage%2Ffollowing');
        $rev = $this->person('rev@example.org');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $rev, 'role' => 'moderator', 'granted_at' => now()]);
        $this->asPerson($rev)->get('/admin/usage/following')->assertForbidden();
    }

    public function test_who_follows_what_counts_by_kind_week_and_account_and_ranks_no_ones_place(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org', '22222222-2222-4222-8222-222222222222');
        DB::connection('accounts')->table('person')->where('id', $val)->update(['last_sign_in_at' => now()]);
        $this->person('new@example.org', '33333333-3333-4333-8333-333333333333');
        $log = $this->api(['people' => [], 'overview' => $this->overview(), 'followers' => [
            $this->follower('val@example.org', $val), $this->follower('new@example.org'),
            $this->follower('reader@example.net'), $this->follower('late@example.net', null, 0, 1)]]);
        $res = $this->asPerson($admin)->get('/admin/usage/following')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')
            ->assertSee('Who follows what')->assertSee('Captain')->assertSee('Department of Correction')
            ->assertSee('Near a place is counted above but never ranked')
            ->assertSee('1 signed in')->assertSee('1 never signed in · 1 no account')
            ->assertSee('1 more waiting to confirm')->assertSee('3 daily');
        // No address on this page: who follows what by person is /admin/people's.
        $res->assertDontSee('val@example.org')->assertDontSee('reader@example.net');
        $uris = array_map(fn ($l) => json_decode($l, true)['uri'], array_filter(explode("\n", file_get_contents($log))));
        $this->assertContains('/restricted/follows/overview', $uris);
    }

    public function test_an_unreadable_overview_says_so_rather_than_zero(): void
    {
        $admin = $this->admin();
        $this->asPerson($admin)->get('/admin/usage/following')->assertOk()
            ->assertSee('The follow counts could not be read just now')->assertDontSee('Most followed');
        $this->asPerson($admin)->get('/admin/people')->assertOk()->assertDontSee('Who follows what');
    }

    public function test_the_people_list_sums_up_following_and_shows_each_persons_kinds_and_follows(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org', '22222222-2222-4222-8222-222222222222');
        $f = $this->follower('val@example.org', $val);
        $f['kinds'] = ['title' => 1, 'org' => 1];
        $f['active'] = 2;
        $f['follows'][] = ['kind' => 'org', 'label' => 'Department of Correction', 'status' => 'active'];
        $this->api(['people' => [], 'overview' => $this->overview(), 'followers' => [$f]]);
        $this->asPerson($admin)->get('/admin/people')->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')
            ->assertSee('readers follow', false)->assertSee('Who follows what')
            ->assertSee('Title 1 · Organization 1')->assertSee('Their follows')->assertSee('Department of Correction');
    }

    public function test_waiting_shows_only_people_who_asked_for_something(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $zed = $this->person('zed@example.org', '22222222-2222-4222-8222-222222222222');
        $db = DB::connection('accounts');
        $db->table('ai_request')->insert(['person_id' => $val, 'reason' => 'research', 'requested_at' => now()]);
        $db->table('project_join_request')->insert(['project' => 'civil-service-reform', 'person_id' => $zed,
            'release_version' => 'v1', 'requested_at' => now()]);
        $this->person('quiet@example.org', '33333333-3333-4333-8333-333333333333');
        $this->asPerson($admin)->get('/admin/people?show=waiting')->assertOk()
            ->assertSee('Waiting: AI access')->assertSee('Waiting: To join civil-service-reform')
            ->assertSee('val@example.org')->assertSee('zed@example.org')->assertDontSee('quiet@example.org');
        $this->asPerson($admin)->get('/admin/people?show=bogus')->assertOk()->assertSee('quiet@example.org');
    }

    /** A volunteer application from $id, with the table it lives in. */
    private function application(int $id, string $status = 'pending'): void
    {
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_07_000000_create_volunteer_application.php', '--force' => true]);
        DB::connection('accounts')->table('volunteer_application')->insert(['person_id' => $id, 'first_name' => 'Val',
            'last_name' => 'Example', 'reason' => 'to help', 'release_version' => 'v1', 'release_accepted_at' => now(), 'status' => $status]);
    }

    public function test_an_application_waits_only_until_the_person_holds_a_role_that_settles_it(): void
    {
        // Owner, 2026-11-24: an admin's test application sat in "Waiting for a decision" with
        // nothing that could clear it but a Member grant they did not need.
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->application($val);
        $this->asPerson($admin)->get('/admin/people?show=waiting')->assertOk()
            ->assertSee('Waiting: Volunteer application')->assertSee('Volunteer application: waiting')->assertSee('Close application');
        $db = DB::connection('accounts');
        // Pro is no work in a project: still waiting.
        $db->table('grants')->insert(['person_id' => $val, 'role' => 'pro', 'granted_at' => now(), 'expires_at' => now()->addYear(), 'source' => 'complimentary']);
        $this->asPerson($admin)->get('/admin/people?show=waiting')->assertSee('val@example.org');
        foreach (['admin' => null, 'member' => 'project:ops'] as $role => $scope) {
            $db->table('grants')->where('person_id', $val)->where('role', '<>', 'pro')->delete();
            $db->table('grants')->insert(['person_id' => $val, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
            $this->asPerson($admin)->get('/admin/people?show=waiting')->assertOk()->assertDontSee('val@example.org');
            $this->asPerson($admin)->get('/admin/people')->assertSee('Volunteer application: not needed: already holds a role');
        }
        // A revoked grant settles nothing.
        $db->table('grants')->where('person_id', $val)->where('role', 'member')->update(['revoked_at' => now()]);
        $this->asPerson($admin)->get('/admin/people?show=waiting')->assertSee('val@example.org');
    }

    public function test_an_admin_closes_an_application_without_granting_anything(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->application($val);
        $this->asPerson($val)->post("/admin/people/$val/application/close")->assertStatus(403);
        $this->assertSame('pending', DB::connection('accounts')->table('volunteer_application')->value('status'), 'only an admin closes one');
        $this->asPerson($admin)->post("/admin/people/$val/application/close")->assertRedirect('/admin/people');
        $row = DB::connection('accounts')->table('volunteer_application')->first();
        $this->assertSame('closed', $row->status);
        $this->assertNotNull($row->decided_at);
        $this->assertSame([], $this->grantsFor($val));
        $this->asPerson($admin)->get('/admin/people?show=waiting')->assertDontSee('val@example.org');
        $this->asPerson($admin)->get('/admin/people')->assertSee('Volunteer application: closed')->assertDontSee('Close application');
    }

    public function test_the_sign_up_answers_render_labelled_and_escaped(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        DB::connection('accounts')->table('person')->where('id', $val)->update([
            'affiliation' => '<script>alert(1)</script>', 'interests' => 'procurement', 'motivation' => null]);
        $this->asPerson($admin)->get('/admin/people')->assertOk()
            ->assertSee('Affiliation:')->assertSee('&lt;script&gt;alert(1)&lt;/script&gt;', false)
            ->assertDontSee('<script>alert(1)</script>', false)
            ->assertSee('Knows about:')->assertDontSee('Why:');
    }

    // ── track record (docs/VOLUNTEER-TRUST-TIERS-PLAN.md §3.5) ─────────────

    public function test_each_persons_track_record_shows_per_queue(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $zero = ['answers' => 0, 'accepted' => 0, 'rejected' => 0, 'waiting' => 0, 'counted' => 0,
                 'checks_passed' => 0, 'checks_failed' => 0];
        $log = $this->api(['people' => [(string) $val => [
            'org-vendors' => ['answers' => 7, 'accepted' => 4, 'rejected' => 1, 'waiting' => 2] + $zero,
            'program-names' => ['answers' => 5, 'counted' => 5, 'checks_passed' => 2, 'checks_failed' => 1] + $zero,
        ]]]);
        $this->asPerson($admin)->get('/admin/people')->assertOk()
            ->assertSee('Track record')
            ->assertSee('7 answered · 4 accepted · 1 rejected · 2 waiting')
            ->assertSee('5 answered · 5 counted (trusted) · checks 2 passed, 1 failed')
            ->assertSee('No tasks yet');                 // the admin has none
        $uris = array_map(fn ($l) => json_decode($l, true)['uri'], array_filter(explode("\n", file_get_contents($log))));
        $this->assertContains('/review/track-record', $uris);
    }

    public function test_an_unavailable_track_record_says_so_rather_than_none(): void
    {
        $admin = $this->admin();
        $this->person('val@example.org');
        $this->asPerson($admin)->get('/admin/people')->assertOk()
            ->assertSee('unavailable')->assertDontSee('No tasks yet');
    }

    // ── granting ───────────────────────────────────────────────────────────

    public function test_a_member_grant_touches_no_group(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'member', 'scope' => 'project:digital-services'])
            ->assertRedirect('/admin/people');
        $this->assertSame(['member'], $this->grantsFor($val));
        $this->assertSame([], $this->adds());
        $this->assertSame($admin, DB::connection('accounts')->table('grants')->where('person_id', $val)->value('granted_by'));
    }

    public function test_a_manager_grant_touches_no_group_and_an_admin_grant_joins_the_admins(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'manager', 'scope' => 'project:ops']);
        $this->assertSame(['manager'], $this->grantsFor($val));
        // Owner, 2026-11-06 (D13): only site admins need strong sign-in.
        $this->assertSame([], $this->adds(), 'a manager signs in by email link like anyone else');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'admin']);
        $this->assertSame(['POST /core/groups/pk-databook-admins/add_user/'], $this->adds());
        Http::assertSent(fn ($r) => str_contains($r->url(), '/add_user/') && $r['pk'] === 42
            && $r->hasHeader('Authorization', 'Bearer sync-token'));
    }

    public function test_an_admin_grant_adds_them_to_the_admins_group(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'admin']);
        $this->assertSame(['POST /core/groups/pk-databook-admins/add_user/'], $this->adds());
    }

    public function test_if_the_group_cannot_be_set_no_privileged_grant_is_made(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->fail = ['/add_user/'];
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'admin'])
            ->assertRedirect('/admin/people')->assertSessionHas('people_error');
        $this->assertSame([], $this->grantsFor($val), 'an admin grant without the group = email-link sign-in stays open');
    }

    public function test_without_a_sync_token_no_privileged_grant_is_made(): void
    {
        config(['identity.authentik_api_token' => '']);
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'admin']);
        $this->assertSame([], $this->grantsFor($val));
    }

    public function test_a_person_the_sync_cannot_find_gets_no_privileged_grant(): void
    {
        $admin = $this->admin();
        // A pre-user_uuid hashed subject: not a UUID, so it is never looked up.
        $old = $this->person('old@example.org', str_repeat('ab', 32));
        $this->asPerson($admin)->post("/admin/people/$old/grants", ['role' => 'admin']);
        $this->assertSame([], $this->grantsFor($old));
        $this->assertSame([], array_filter($this->calls, fn ($c) => str_contains($c, 'abab')),
            'a hashed subject must never be sent as a uuid');
    }

    public function test_only_a_reviewer_grant_can_be_limited_to_a_queue(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'volunteer', 'scope' => 'contracts']);
        $this->assertSame([], $this->grantsFor($val));
    }

    // ── trusted volunteers (docs/VOLUNTEER-TRUST-TIERS-PLAN.md PR 2) ─────────

    public function test_a_project_level_must_name_its_project_and_a_site_level_none(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        foreach (['member', 'manager', 'project-admin'] as $role)
            $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => $role, 'scope' => ''])
                ->assertSessionHas('people_error', fn ($m) => str_contains($m, 'must name the project'));
        foreach (['ai', 'moderator'] as $role)
            $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => $role, 'scope' => 'project:ops'])
                ->assertSessionHas('people_error', fn ($m) => str_contains($m, 'covers the whole site'));
        $this->assertSame([], $this->grantsFor($val));
        $this->assertSame([], $this->adds(), 'a refused grant moves nobody into a group');
    }

    public function test_the_retired_roles_are_never_written_again(): void
    {
        // docs/ACCESS-MODEL-PLAN.md §6: legacy rows are read until the migration, never granted.
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        foreach ([['volunteer', ''], ['reviewer', 'project:ops'], ['trusted', 'project:ops'], ['vendor-review', '']] as [$role, $scope])
            $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => $role, 'scope' => $scope])
                ->assertSessionHas('people_error', fn ($m) => str_contains($m, "$role is retired"));
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'manager', 'scope' => 'program-names'])
            ->assertSessionHas('people_error', fn ($m) => str_contains($m, 'never one queue'));
        $this->assertSame([], $this->grantsFor($val));
    }

    public function test_ai_and_moderator_are_site_levels_and_standard_sign_in(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        foreach (['ai', 'moderator'] as $role)
            $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => $role])->assertSessionHas('people_ok');
        $this->assertSame(['ai', 'moderator'], $this->grantsFor($val));
        $this->assertSame([], $this->adds(), 'D13: only admins sign in strongly');
    }

    public function test_a_project_admin_grant_names_its_project_and_is_standard_sign_in(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'project-admin', 'scope' => ''])
            ->assertSessionHas('people_error', fn ($m) => str_contains($m, 'must name the project'));
        $this->assertSame([], $this->grantsFor($val));
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'project-admin', 'scope' => 'project:digital-services'])
            ->assertSessionHas('people_ok');
        $this->assertSame(['project-admin'], $this->grantsFor($val));
        // Standard sign-in (owner, 2026-11-06): the email link is enough, so no group.
        $this->assertSame([], $this->adds());
    }

    // ── revoking ───────────────────────────────────────────────────────────

    public function test_revoking_an_admin_takes_them_out_of_the_group(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'admin']);
        $gid = DB::connection('accounts')->table('grants')->where('person_id', $val)->value('id');
        $this->asPerson($admin)->post("/admin/people/grants/$gid/revoke")->assertRedirect('/admin/people');
        $this->assertSame([], $this->grantsFor($val));
        $this->assertContains('POST /core/groups/pk-databook-admins/remove_user/', $this->calls);
    }

    public function test_a_revoke_stands_even_when_the_group_cannot_be_updated(): void
    {
        $admin = $this->admin();
        $val = $this->person('val@example.org');
        $this->asPerson($admin)->post("/admin/people/$val/grants", ['role' => 'reviewer']);
        $gid = DB::connection('accounts')->table('grants')->where('person_id', $val)->value('id');
        $this->fail = ['/remove_user/'];
        $this->asPerson($admin)->post("/admin/people/grants/$gid/revoke");
        $this->assertSame([], $this->grantsFor($val), 'the revoke must not depend on the IdP answering');
    }

    public function test_the_last_admin_cannot_be_revoked(): void
    {
        $admin = $this->admin();
        $gid = DB::connection('accounts')->table('grants')->where('person_id', $admin)->value('id');
        $this->asPerson($admin)->post("/admin/people/grants/$gid/revoke")->assertSessionHas('people_error');
        $this->assertSame(['admin'], $this->grantsFor($admin));
    }

    // ── the first admin, from the command line ─────────────────────────────

    public function test_the_command_grants_the_first_admin_through_the_same_path(): void
    {
        $ada = $this->person('Ada@Example.org');
        $this->artisan('identity:grant', ['email' => 'ada@example.org', 'role' => 'admin'])->assertExitCode(0);
        $this->assertSame(['admin'], $this->grantsFor($ada));
        $this->assertSame(['POST /core/groups/pk-databook-admins/add_user/'], $this->adds());
    }

    public function test_the_command_refuses_someone_who_never_signed_in(): void
    {
        $this->artisan('identity:grant', ['email' => 'nobody@example.org', 'role' => 'admin'])->assertExitCode(1);
        $this->assertSame(0, DB::connection('accounts')->table('grants')->count());
    }

    public function test_the_command_fails_closed_too(): void
    {
        $this->person('ada@example.org');
        $this->fail = ['/add_user/'];
        $this->artisan('identity:grant', ['email' => 'ada@example.org', 'role' => 'admin'])->assertExitCode(1);
        $this->assertSame(0, DB::connection('accounts')->table('grants')->count());
    }

    // ── Pro: a year, then nothing (docs/PRODUCT-TIERS-PLAN.md §5.1) ──────────

    public function test_an_admin_grants_pro_by_hand_as_a_complimentary_year(): void
    {
        $admin = $this->admin();
        $pat = $this->person('pat@example.org');
        $this->asPerson($admin)->post("/admin/people/$pat/grants", ['role' => 'pro'])->assertRedirect('/admin/people');
        $g = DB::connection('accounts')->table('grants')->where('person_id', $pat)->first();
        $this->assertSame(['pro', 'complimentary'], [$g->role, $g->source]);
        $days = now()->diffInDays(\Illuminate\Support\Carbon::parse($g->expires_at));
        $this->assertTrue($days > 364 && $days <= 366, "a year, not $days days");
        $this->assertSame([], $this->adds(), 'Pro does not change how anyone signs in');
    }

    public function test_an_expired_pro_grant_grants_nothing_in_the_app(): void
    {
        $pat = $this->person('pat@example.org');
        $db = DB::connection('accounts');
        $gone = $db->table('grants')->insertGetId(['person_id' => $pat, 'role' => 'pro', 'granted_at' => now()->subYear(),
            'expires_at' => now()->subSecond(), 'source' => 'gift']);
        $people = app(\App\Identity\People::class);
        $this->assertSame([], $people->grants($pat), 'an expired year of Pro is not a live grant');
        $this->assertFalse(\App\Http\Middleware\RequireWorkspaceRole::holds(array_column($people->grants($pat), 'role'), 'pro'));
        // The admin page lists only live grants: no revoke button for a lapsed one.
        $admin = $this->admin();
        $this->asPerson($admin)->get('/admin/people')->assertOk()->assertDontSee("/admin/people/grants/$gone/revoke");

        $db->table('grants')->insert(['person_id' => $pat, 'role' => 'pro', 'granted_at' => now(),
            'expires_at' => now()->addYear(), 'source' => 'gift']);
        $live = $people->grants($pat);
        $this->assertSame(['pro'], array_column($live, 'role'));
        $this->assertTrue(\App\Http\Middleware\RequireWorkspaceRole::holds(['pro'], 'pro'));
    }

    public function test_pro_is_parked_only_a_pro_grant_or_admin_holds_it(): void
    {
        // D4: nothing implies Pro any more, and a year of Pro opens nothing else.
        $holds = fn (array $grants, string $verb) => \App\Http\Middleware\RequireWorkspaceRole::holds(
            \App\Identity\Access::of($grants)->roles(), $verb);
        $this->assertTrue($holds([['role' => 'pro', 'scope' => null]], 'pro'));
        $this->assertTrue($holds([['role' => 'admin', 'scope' => null]], 'pro'));
        foreach ([['volunteer', null], ['trusted', 'project:ops'], ['reviewer', null], ['ai', null], ['manager', 'project:ops']] as [$r, $sc])
            $this->assertFalse($holds([['role' => $r, 'scope' => $sc]], 'pro'), $r);
        foreach (['reviewer', 'manager', 'vendor-review', 'admin', 'ai', 'moderator'] as $verb)
            $this->assertFalse($holds([['role' => 'pro', 'scope' => null]], $verb), $verb);
    }

    public function test_a_supporter_with_only_pro_is_not_an_approved_volunteer(): void
    {
        $pat = $this->person('pat@example.org');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $pat, 'role' => 'pro', 'granted_at' => now(),
            'expires_at' => now()->addYear(), 'source' => 'complimentary']);
        $this->asPerson($pat)->get('/my/account')->assertOk()->assertSee('An admin will approve your account as a volunteer');
    }

    public function test_the_grant_writer_holds_the_shape_of_a_pro_grant(): void
    {
        $pat = $this->person('pat@example.org');
        $grants = app(\App\Identity\Grants::class);
        foreach ([
            [null, null, 'a pro grant needs an expiry'],
            [now()->addYear()->toIso8601String(), null, 'a pro grant needs an expiry'],
            [now()->addYear()->toIso8601String(), 'stripe', 'unknown pro source'],
            [now()->subDay()->toIso8601String(), 'gift', 'must expire in the future'],
        ] as [$exp, $src, $why]) {
            try {
                $grants->grant($pat, 'pro', null, null, '', $exp, $src);
                $this->fail("granted pro with expiry=$exp source=$src");
            } catch (\RuntimeException $e) {
                $this->assertStringContainsString($why, $e->getMessage());
            }
        }
        try {
            $grants->grant($pat, 'ai', null, null, '', now()->addYear()->toIso8601String(), 'gift');
            $this->fail('an ai grant took an expiry');
        } catch (\RuntimeException $e) {
            $this->assertStringContainsString('only a pro grant expires', $e->getMessage());
        }
        $this->assertSame(0, DB::connection('accounts')->table('grants')->count());
    }

    public function test_the_command_grants_a_complimentary_year_of_pro(): void
    {
        $this->person('pat@example.org');
        $this->artisan('identity:grant', ['email' => 'pat@example.org', 'role' => 'pro'])->assertExitCode(0);
        $g = DB::connection('accounts')->table('grants')->first();
        $this->assertSame(['pro', 'complimentary'], [$g->role, $g->source]);
        $this->assertNotNull($g->expires_at);
    }
}
