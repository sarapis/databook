<?php

namespace Tests\Feature;

use App\Mail\FollowWelcomeMail;
use App\Identity\People;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * Every follower has an account (docs/FOLLOW-ACCOUNTS-PLAN.md, owner 2026-11-25). Confirming a follow
 * by email makes the address's Databook account (or finds it), puts the follow on it, and the page
 * and the welcome say so; identity off says nothing about an account. A signed-in follow that sends
 * email gets the welcome too, "No email" none. A follower's account joins Databook Updates marked
 * `follower` and stays there nightly; it is kept when its follows stop (owner, 2026-11-25). The
 * followers from before accounts get one by `follows:make-accounts`, without an email.
 * Accounts on sqlite and, in CI, Postgres 17 (self::accountsConnection()).
 */
class FollowAccountsTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    private const CONFIRMED = ['ok' => true, 'first' => true, 'kind' => 'title', 'target' => '91232', 'label' => "Steam Fitter's Helper",
        'url' => 'https://databook.nyc/t/91232', 'manage' => ['h' => 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'sig' => 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'],
        'chosen' => ['A new eligible list is established'], 'delivery' => 'digest', 'cadence' => 'weekly', 'email' => 'Sam@Example.org',
        'stop' => ['id' => 2, 'sig' => 'cccccccccccccccccccccccccccccccc'], 'lately' => []];

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array', 'database.connections.accounts' => self::accountsConnection(),
                'services.resend.key' => '', 'services.resend.updates_key' => '']);
        Cache::flush();
        Mail::fake();
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php',
                  '2026_11_24_000000_access_model_roles.php', '2026_11_20_000000_person_email_unique.php', '2026_11_25_000000_person_made_by.php',
                  '2026_10_16_000000_create_invitation.php', '2026_10_16_100000_add_invitation_authentik.php', '2026_10_16_200000_add_invitation_project.php',
                  '2026_11_02_000000_email_subscription.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
    }

    protected function tearDown(): void
    {
        if ($this->server)
            self::stopStubApi($this->server);
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    private function api(array $routes): void
    {
        $this->files[] = $this->log = tempnam(sys_get_temp_dir(), 'apirec');
        $this->files[] = $r = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function calls(string $uri): array
    {
        $all = array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
        return array_values(array_filter($all, fn ($c) => $c['uri'] === $uri));
    }

    private function db()
    {
        return DB::connection('accounts');
    }

    public function test_confirming_makes_the_account_puts_the_follow_on_it_and_says_so(): void
    {
        config(['identity.enabled' => true]);
        $this->api(['/follows/confirm' => self::CONFIRMED, '/restricted/follows/attach' => ['ok' => true, 'attached' => 1]]);
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()
            // A /follow/ page is a bearer link and loads no GA (IdentityTest), so GA's sign_up waits
            // for the next page that does (App\Custom\AccountEvent, asserted below); no address.
            ->assertDontSee('googletagmanager.com', false)->assertDontSee('Sam@Example.org', false)
            ->assertSee('You now have a Databook account with this email address.')->assertSee('You will also get Databook Updates')
            ->assertSee(route('identity.signin', ['return' => '/my/following']), false)
            ->assertSee('neither needs you to sign in');
        $p = $this->db()->table('person')->first();
        $this->assertSame(['sam@example.org', 'follow', ''], [$p->email, $p->made_by, $p->display_name]);
        $this->assertNull($p->last_sign_in_at);
        $this->assertSame(0, $this->db()->table('grants')->count(), 'an account made by following holds no role');
        config(['apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array']);
        $this->get('/glossary')->assertOk()->assertSee("gtag('event', 'sign_up', {method: \"follow\"});", false);
        $this->assertSame(0, $this->db()->table('identity')->count(), 'and no sign-in: the first one links to it');
        $u = $this->db()->table('email_subscription')->where('list', 'databook-updates')->first();
        $this->assertSame(['sam@example.org', 'follower', (int) $p->id], [$u->email, $u->source, (int) $u->person_id], 'on Databook Updates, marked a follower');
        $this->assertNotNull($u->subscribed_at);
        [$a] = $this->calls('/restricted/follows/attach');
        $this->assertSame(['email' => 'Sam@Example.org', 'person_id' => (int) $p->id], $a['body']);
        Mail::assertSent(FollowWelcomeMail::class, function ($m) {
            $m->assertSeeInHtml('You now have a Databook account with this email address.')->assertSeeInHtml('You will also get Databook Updates')->assertSeeInHtml('Sign in to Databook')
                ->assertSeeInHtml(route('follow.manage', ['h' => str_repeat('a', 64), 'sig' => str_repeat('b', 32)]), false);
            $m->assertSeeInText('You now have a Databook account with this email address.')
                ->assertSeeInText('Sign in to Databook: ' . route('identity.signin', ['return' => '/my/following']));
            return true;
        });
        // A second press makes nothing more and sends nothing more.
        $this->api(['/follows/confirm' => ['first' => false] + array_diff_key(self::CONFIRMED, ['email' => 1, 'stop' => 1, 'lately' => 1])]);
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertDontSee('You now have a Databook account')
            ->assertDontSee("'sign_up'", false);
        $this->assertSame(1, $this->db()->table('person')->count());
        Mail::assertSent(FollowWelcomeMail::class, 1);
    }

    public function test_an_address_with_an_account_gets_the_follow_on_it_and_no_second_person(): void
    {
        config(['identity.enabled' => true]);
        $id = $this->db()->table('person')->insertGetId(['email' => 'sam@example.org', 'display_name' => 'Sam', 'created_at' => now(),
            'last_sign_in_at' => now()]);
        $this->api(['/follows/confirm' => self::CONFIRMED, '/restricted/follows/attach' => ['ok' => true, 'attached' => 1]]);
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertSee('This follow is on your Databook account.')
            ->assertDontSee('You now have a Databook account')->assertDontSee("'sign_up'", false);
        $this->assertSame(1, $this->db()->table('person')->count());
        $this->assertNull($this->db()->table('person')->value('made_by'), 'a signed-up account is never the tidy-up\'s');
        $this->assertSame($id, $this->calls('/restricted/follows/attach')[0]['body']['person_id']);
        $this->assertSame('follower', $this->db()->table('email_subscription')->where('email', 'sam@example.org')->value('source'),
            'not on Databook Updates yet (never signed in here): joins now, as a follower');
    }

    public function test_with_identity_off_or_a_failed_attach_the_follow_still_stands_and_no_account_is_claimed(): void
    {
        config(['identity.enabled' => false]);
        $this->api(['/follows/confirm' => self::CONFIRMED]);
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk()->assertSee("You are following Steam Fitter's Helper")
            ->assertDontSee('Databook account');
        $this->assertSame(0, $this->db()->table('person')->count());
        $this->assertSame([], $this->calls('/restricted/follows/attach'));
        Mail::assertSent(FollowWelcomeMail::class, fn ($m) => !str_contains($m->render(), 'Databook account'));
    }

    public function test_a_signed_in_follow_that_sends_email_gets_the_welcome_and_no_email_gets_none(): void
    {
        config(['identity.enabled' => true]);
        $welcome = array_diff_key(self::CONFIRMED, ['ok' => 1]);
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 9, 'label' => "Steam Fitter's Helper"], 'welcome' => $welcome]]);
        $this->withSession(['identity.access_token' => 'person-token'])->post('/t/91232/follow', ['delivery' => 'digest'])
            ->assertSessionHas('follow_ok');
        Mail::assertSent(FollowWelcomeMail::class, function ($m) {
            $m->assertSeeInHtml('It is listed under Following on your Databook account')
                ->assertSeeInHtml(route('my.following'))->assertDontSeeInHtml('Sign in to Databook');
            return $m->hasTo('Sam@Example.org');
        });
        Mail::fake();
        $this->api(['/follows/mine' => ['ok' => true, 'follow' => ['id' => 10, 'label' => 'Police Officer']]]);
        $this->withSession(['identity.access_token' => 'person-token'])->post('/t/70210/follow', ['delivery' => 'none'])
            ->assertSessionHas('follow_ok');
        Mail::assertNothingSent();
    }

    public function test_a_stopped_updates_row_is_never_restarted_by_another_follow(): void
    {
        config(['identity.enabled' => true]);
        $this->db()->table('email_subscription')->insert(['list' => 'databook-updates', 'email' => 'sam@example.org', 'source' => 'account',
            'created_at' => now(), 'subscribed_at' => now(), 'unsubscribed_at' => now(), 'unsubscribe_via' => 'link']);
        $this->api(['/follows/confirm' => self::CONFIRMED, '/restricted/follows/attach' => ['ok' => true, 'attached' => 1]]);
        $this->post('/follow/confirm/tok_abcdefghijkl')->assertOk();
        $rows = $this->db()->table('email_subscription')->get();
        $this->assertCount(1, $rows);
        $this->assertNotNull($rows[0]->unsubscribed_at, 'their stop stands');
    }

    public function test_the_nightly_job_keeps_follower_accounts_on_databook_updates(): void
    {
        $id = $this->db()->table('person')->insertGetId(['email' => 'f@example.org', 'display_name' => '', 'made_by' => 'follow', 'created_at' => now()]);
        $reply = $this->db()->table('person')->insertGetId(['email' => 'reply@example.org', 'display_name' => '', 'created_at' => now()]);
        $this->artisan('subscriptions:account-holders')->assertSuccessful();
        $rows = $this->db()->table('email_subscription')->where('list', 'databook-updates')->get();
        $this->assertSame([[$id, 'follower']], $rows->map(fn ($r) => [(int) $r->person_id, $r->source])->all(),
            'a follower account joins as a follower; a reply address (no sign-in, not a follower) does not');
        $this->artisan('subscriptions:account-holders')->assertSuccessful();
        $this->assertNull($this->db()->table('email_subscription')->where('person_id', $id)->value('unsubscribed_at'),
            'and is never taken off as "not an account"');
        $this->assertNotNull($reply);
    }

    public function test_the_followers_from_before_accounts_get_one_without_an_email(): void
    {
        config(['identity.enabled' => true]);
        $had = $this->db()->table('person')->insertGetId(['email' => 'had@example.org', 'display_name' => 'H', 'created_at' => now(), 'last_sign_in_at' => now()]);
        $this->api(['/restricted/follows/without-account' => ['ok' => true, 'emails' => ['New@Example.org', 'had@example.org', 'not-an-address']],
            '/restricted/follows/attach' => ['ok' => true, 'attached' => 1]]);
        $this->artisan('follows:make-accounts')->assertSuccessful();
        $this->assertSame(1, $this->db()->table('person')->count(), 'a dry run makes nothing');
        $this->artisan('follows:make-accounts', ['--apply' => true])->assertSuccessful()
            ->expectsOutputToContain('1 made, 1 already had one, 1 skipped, of 3');
        $new = $this->db()->table('person')->where('email', 'new@example.org')->first();
        $this->assertSame('follow', $new->made_by);
        $this->assertSame([(int) $new->id, $had], array_map(fn ($c) => $c['body']['person_id'], $this->calls('/restricted/follows/attach')));
        $this->assertSame(['follower', 'follower'], $this->db()->table('email_subscription')->orderBy('id')->pluck('source')->all());
        Mail::assertNothingSent();
    }

    public function test_making_accounts_needs_the_apis_list(): void
    {
        config(['identity.enabled' => true]);
        $this->api(['/restricted/follows/without-account' => ['ok' => false]]);
        $this->artisan('follows:make-accounts', ['--apply' => true])->assertFailed();
        $this->assertSame(0, $this->db()->table('person')->count());
    }

    private const MANAGE = ['follows' => [['id' => 7, 'kind' => 'title', 'label' => 'Police Officer', 'url' => 'https://databook.nyc/t/70210',
        'delivery' => 'digest', 'params' => []]], 'cadence' => 'weekly', 'cadences' => [['cadence' => 'weekly', 'label' => 'Weekly, on Monday']],
        'deliveries' => [['delivery' => 'digest', 'label' => 'In my digest']]];

    public function test_the_manage_link_opened_by_its_own_reader_signed_in_goes_to_following(): void
    {
        config(['identity.enabled' => true]);
        $this->api(['/follows/manage' => self::MANAGE + ['yours' => true]]);
        $h = str_repeat('a', 64); $sig = str_repeat('b', 32);
        $this->withSession(['identity.access_token' => 'person-token'])->get("/follow/manage/$h/$sig")->assertRedirect(route('my.following'));
        $this->assertSame('person-token', $this->calls('/follows/manage')[0]['user'], 'the api decides whose link it is');
    }

    public function test_the_manage_link_works_signed_out_and_says_it_is_on_their_account(): void
    {
        config(['identity.enabled' => true]);
        $this->api(['/follows/manage' => self::MANAGE + ['yours' => false]]);
        $h = str_repeat('a', 64); $sig = str_repeat('b', 32);
        $this->get("/follow/manage/$h/$sig")->assertOk()->assertSee('Police Officer')
            ->assertSee('This is on your Databook account.')->assertSee('change it here without signing in');
        // Signed in as someone else: the link still works, as it is, with no account line.
        $this->withSession(['identity.access_token' => 'other-token'])->get("/follow/manage/$h/$sig")->assertOk()
            ->assertSee('Police Officer')->assertDontSee('This is on your Databook account.');
        // A change is never redirected, whoever is signed in.
        $this->api(['/follows/manage' => self::MANAGE + ['yours' => false]]);
        $this->post("/follow/manage/$h/$sig", ['cadence' => 'weekly'])->assertOk()->assertSee('Saved.');
    }
}
