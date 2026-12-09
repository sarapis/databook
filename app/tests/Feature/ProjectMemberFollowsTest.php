<?php

namespace Tests\Feature;

use App\Identity\Grants;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * A Member follows their project (owner, 2026-12-04: "always in your feed while you're a member";
 * App\Identity\ProjectFollows). The properties: every project grant, Member, Manager or Project admin, asks the
 * api for the person's membership follow (via=member); a site level asks nothing; revoking a grant ends the
 * follow only when it was the person's LAST grant on that project; a private project (the api's 404) is no
 * error and never undoes the grant; an api that is down never undoes a grant or a revocation; the backfill
 * (`follows:project-members`) writes nothing without --apply and fails when the api answered none. The api
 * side is api/tests/test_member_project_follow.py.
 */
class ProjectMemberFollowsTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const DS = 'digital-services';
    private const CSR = 'civil-service-reform';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.issuer' => 'https://accounts.test/', 'identity.internal_base' => null,
                'identity.authentik_api_token' => 'sync-token', 'cache.default' => 'array',
                'database.connections.accounts' => self::accountsConnection(), 'apis.fapi_entry' => 'http://127.0.0.1:1']);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php',
                  '2026_10_03_000000_add_trusted_role.php', '2026_10_20_000000_pro_grant.php',
                  '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php',
                  '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Http::fake(function ($request) {
            $url = $request->url();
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

    private function api(array $routes): void
    {
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
            $this->server = null;
        }
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    /** The follow calls the api received, as [path, body]. */
    private function calls(): array
    {
        if ($this->log === '' || !file_exists($this->log))
            return [];
        $out = [];
        foreach (array_filter(explode("\n", (string) file_get_contents($this->log))) as $l) {
            $r = json_decode($l, true);
            if (str_starts_with($r['uri'], '/restricted/follows/project-grant') || str_starts_with($r['uri'], '/restricted/follows/project-leave'))
                $out[] = [$r['uri'], $r['body']];
        }
        return $out;
    }

    private function person(string $email): int
    {
        return DB::connection('accounts')->table('person')->insertGetId(['email' => $email,
            'display_name' => ucfirst(strtok($email, '@')), 'created_at' => now()]);
    }

    private function grants(): Grants
    {
        return app(Grants::class);
    }

    private const OK = ['/restricted/follows/project-grant' => ['ok' => true, 'made' => true, 'id' => 1],
                        '/restricted/follows/project-leave' => ['ok' => true, 'stopped' => 1]];

    public function test_every_project_grant_follows_the_project_and_a_site_level_asks_nothing(): void
    {
        $this->api(self::OK);
        $mgr = $this->person('Mgr@Example.org');
        $this->grants()->grant($mgr, 'manager', 'project:' . self::DS, null, 'test');
        $this->grants()->grant($mgr, 'project-admin', 'project:' . self::CSR, null, 'test');
        $this->grants()->grant($mgr, 'member', 'project:' . self::CSR, null, 'test');
        $this->grants()->grant($mgr, 'ai', null, null, 'test');
        $calls = $this->calls();
        $this->assertSame(array_fill(0, 3, '/restricted/follows/project-grant'), array_column($calls, 0),
            'a Manager and a Project admin follow as a Member does; a site level (ai) asks nothing');
        $this->assertSame(['project' => self::DS, 'email' => 'mgr@example.org', 'person_id' => $mgr, 'delivery' => 'digest', 'via' => 'member'],
            $calls[0][1]);
        $this->assertSame(self::CSR, $calls[1][1]['project']);
    }

    public function test_only_the_last_grant_on_a_project_ends_its_follow(): void
    {
        $this->api(self::OK);
        $val = $this->person('val@example.org');
        $member = $this->grants()->grant($val, 'member', 'project:' . self::DS, null, 'test');
        $manager = $this->grants()->grant($val, 'manager', 'project:' . self::DS, null, 'test');
        $other = $this->grants()->grant($val, 'member', 'project:' . self::CSR, null, 'test');
        $this->api(self::OK);
        $this->grants()->revoke($member, null);
        $this->assertSame([], $this->calls(), 'still a Manager of it: the follow stays');
        $this->grants()->revoke($manager, null);
        $this->assertSame([['/restricted/follows/project-leave', ['project' => self::DS, 'person_id' => $val]]], $this->calls(),
            'their last grant on the project: its membership follow ends, and only that project\'s');
        $this->assertNull(DB::connection('accounts')->table('grants')->where('id', $other)->value('revoked_at'));
    }

    public function test_a_private_project_or_an_api_that_is_down_never_undoes_a_grant_or_a_revocation(): void
    {
        $this->api(['/restricted/follows/project-grant' => ['__status' => 404, '__body' => ['code' => 'no_target']]]);
        $val = $this->person('val@example.org');
        $id = $this->grants()->grant($val, 'member', 'project:' . self::DS, null, 'test');
        $this->assertCount(1, $this->calls(), 'asked; a private project answers 404, which is no error');
        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        $id2 = $this->grants()->grant($val, 'member', 'project:' . self::CSR, null, 'test');
        $this->grants()->revoke($id, null);
        $db = DB::connection('accounts');
        $this->assertNull($db->table('grants')->where('id', $id2)->value('revoked_at'), 'the grant stands');
        $this->assertNotNull($db->table('grants')->where('id', $id)->value('revoked_at'), 'the revocation stands');
    }

    public function test_the_backfill_counts_both_sides_without_apply_and_ends_follows_of_people_no_longer_members(): void
    {
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_11_02_000000_email_subscription.php', '--force' => true]);
        $db = DB::connection('accounts');
        $a = $this->person('a@example.org');              // live Manager + Member of DS: one membership
        $b = $this->person('b@example.org');              // Project admin of CSR (private here); an admin site-wide
        $sub = $this->person('sub@example.org');          // Member of DS who stopped its updates
        $exp = $this->person('exp@example.org');          // their DS grant was revoked, the api down then: their follow ends
        $off = $this->person('off@example.org');          // disabled, still holds a DS grant: their follow ends
        $db->table('person')->where('id', $off)->update(['disabled_at' => now()]);
        foreach ([[$a, 'manager', self::DS], [$a, 'member', self::DS], [$b, 'project-admin', self::CSR], [$sub, 'member', self::DS],
                  [$off, 'member', self::DS]] as [$p, $role, $proj])
            $db->table('grants')->insert(['person_id' => $p, 'role' => $role, 'scope' => "project:$proj", 'granted_at' => now()]);
        // A project grant cannot expire (Grants refuses it, and Postgres' `grants_pro_term` CHECK allows an expiry on a
        // pro grant only), so "no live grant" is a revocation whose leave call never reached the api.
        $db->table('grants')->insert(['person_id' => $exp, 'role' => 'member', 'scope' => 'project:' . self::DS, 'granted_at' => now()->subYear(),
                                      'revoked_at' => now()->subDay()]);
        $db->table('grants')->insert(['person_id' => $b, 'role' => 'member', 'scope' => 'project:' . self::DS, 'granted_at' => now(), 'revoked_at' => now()]);
        $db->table('grants')->insert(['person_id' => $b, 'role' => 'admin', 'scope' => null, 'granted_at' => now()]);
        $db->table('email_subscription')->insert(['list' => 'project:' . self::DS, 'email' => 'sub@example.org', 'source' => 'project:' . self::DS,
            'created_at' => now(), 'subscribed_at' => now()->subMonth(), 'unsubscribed_at' => now()->subWeek()]);
        // The store: a, exp and off each hold a live membership follow of DS.
        $store = ['follows' => [['project' => self::DS, 'person_id' => $a], ['project' => self::DS, 'person_id' => $exp],
                                ['project' => self::DS, 'person_id' => $off]],
                  'followable' => [self::DS => true, self::CSR => false]];
        $this->api(self::OK + ['/restricted/follows/member-follows' => $store,
            '/restricted/follows/project-followers' => ['following' => 3, 'by_email' => 3, 'waiting' => 0, 'stopped' => 0]]);

        $this->artisan('follows:project-members')->assertSuccessful()
            ->expectsOutputToContain('Project membership follows: DRY RUN, nothing is written.')
            ->expectsOutputToContain('Memberships: 3 (person × project: a live member, manager or project-admin grant, not revoked, not expired) in 2 project(s).')
            ->expectsOutputToContain('Not counted: 1 membership(s) of disabled accounts;')
            ->expectsOutputToContain('PRIVATE or no live site: skipped')
            ->expectsOutputToContain('To follow: 2 membership(s) in followable projects.')
            ->expectsOutputToContain('already have their membership follow: 1')
            ->expectsOutputToContain('stopped their subscription to the project (kept stopped): 1')
            ->expectsOutputToContain('to ask the api: 0')
            ->expectsOutputToContain('Skipped, private or no live site: 1 membership(s) in 1 project(s): ' . self::CSR)
            ->expectsOutputToContain('To end: 2 membership follow(s) whose person is no longer a Member of the project.')
            ->expectsOutputToContain('no live grant on it (revoked or expired): 1')
            ->expectsOutputToContain('disabled account: 1')
            ->expectsOutputToContain('Dry run: nothing written.');
        $this->assertSame([], $this->calls(), 'a dry run makes and ends nothing');

        $this->artisan('follows:project-members', ['--apply' => true])->assertSuccessful()
            ->expectsOutputToContain('Ended: 2 stopped, 0 already gone, 0 failed.');
        $this->assertEqualsCanonicalizing([['/restricted/follows/project-leave', $exp], ['/restricted/follows/project-leave', $off]],
            array_map(fn ($c) => [$c[0], $c[1]['person_id']], $this->calls()),
            'the expired grant and the disabled account lose the follow; the live Member keeps theirs; nobody stopped is followed again');

        config(['apis.fapi_entry' => 'http://127.0.0.1:1']);
        $this->artisan('follows:project-members')->assertFailed()->expectsOutputToContain('The follow store could not be read');
    }

    public function test_the_backfill_follows_each_member_once_and_fails_when_the_api_answered_none(): void
    {
        $db = DB::connection('accounts');
        $a = $this->person('a@example.org');
        $c = $this->person('c@example.org');
        foreach ([[$a, 'manager', self::DS], [$a, 'member', self::DS], [$c, 'project-admin', self::CSR]] as [$p, $role, $proj])
            $db->table('grants')->insert(['person_id' => $p, 'role' => $role, 'scope' => "project:$proj", 'granted_at' => now()]);
        $this->api(self::OK + ['/restricted/follows/member-follows' => ['follows' => [], 'followable' => [self::DS => true, self::CSR => true]],
            '/restricted/follows/project-followers' => ['following' => 0, 'by_email' => 0, 'waiting' => 0, 'stopped' => 0]]);
        $this->artisan('follows:project-members', ['--apply' => true])->assertSuccessful()
            ->expectsOutputToContain('Followed: 2 made, 0 already followed');
        $this->assertEqualsCanonicalizing([[self::DS, $a], [self::CSR, $c]],
            array_map(fn ($x) => [$x[1]['project'], $x[1]['person_id']], $this->calls()));
        $this->api(['/restricted/follows/member-follows' => ['follows' => [], 'followable' => [self::DS => true, self::CSR => true]],
            '/restricted/follows/project-grant' => ['__status' => 503, '__body' => []]]);
        $this->artisan('follows:project-members', ['--apply' => true])->assertFailed()
            ->expectsOutputToContain('the api answered none');
    }

    public function test_following_lists_a_members_project_first_with_its_note_and_no_stop(): void
    {
        $pat = $this->person('pat@example.org');
        DB::connection('accounts')->table('grants')->insert(['person_id' => $pat, 'role' => 'manager', 'scope' => 'project:' . self::DS, 'granted_at' => now()]);
        $card = fn ($id, $kind, $target, $label, $since, $via = null) => ['id' => $id, 'kind' => $kind, 'target' => $target, 'label' => $label,
            'url' => 'https://databook.nyc/x', 'delivery' => 'digest', 'options' => [], 'params' => [], 'since' => $since, 'via' => $via];
        $this->api(['/follows/mine/updates' => ['items' => []], '/follows/mine' => ['cadence' => 'daily', 'cadences' => [], 'deliveries' => [], 'options' => [], 'margins' => [25],
            'follows' => [$card(5, 'project', self::DS, 'Digital Services', '2026-10-01T00:00:00+00:00', 'member'),
                          $card(6, 'title', '20215', 'Civil Engineer', '2026-12-01T00:00:00+00:00'),
                          $card(7, 'project', self::CSR, 'Civil Service Reform', '2026-11-01T00:00:00+00:00', 'member')]]]);
        $html = $this->withSession(['identity' => ['person_id' => $pat, 'access_token' => 'token-pat', 'access_expires_at' => time() + 3600]])
            ->get('/my/following')->assertOk()->getContent();
        $at = fn ($s) => strpos($html, $s);
        $this->assertTrue($at('id="f5"') < $at('id="f6"') && $at('id="f6"') < $at('id="f7"'), 'their project first, then newest first');
        $this->assertSame(1, substr_count($html, 'Always in your Feed while you&#039;re a member'));
        $this->assertSame(1, substr_count($html, 'Ends when you leave the project'));
        $this->assertStringNotContainsString('name="stop[5]"', $html, 'a Member\'s follow ends with membership, not here');
        $this->assertStringContainsString('name="stop[6]"', $html);
        $this->assertStringContainsString('name="stop[7]"', $html, 'no longer a Member of it: it is an ordinary follow');
        $this->assertStringContainsString('name="delivery[5]" value="none"', $html, 'email or Feed only is still theirs to choose');
    }
}
