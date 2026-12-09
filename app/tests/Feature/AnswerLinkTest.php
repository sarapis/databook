<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Tests\TestCase;

/**
 * The one-click sign-in link in a suggestion to answer (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §8.1;
 * AnswerLink). The GET mints nothing; the POST asks Authentik, as the service account, for a
 * 5-minute recovery link for exactly the address's account and goes there; an admin, an unknown
 * address and every failure get the ordinary sign-in back to the question; /a/continue starts
 * OIDC back to it. Authentik's side is the harness's checks/answer_link.py.
 */
class AnswerLinkTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const TOKEN = 'lnk_abcdefghijklmnopqrstuvwxyz0123456789';
    private const SUB = '11111111-2222-4333-8444-555555555555';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';
    private array $akCalls = [];
    private bool $akDown = false;

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.issuer' => self::ISS, 'identity.internal_base' => null,
                'identity.authentik_api_token' => 'sync-token', 'apis.fapi_entry' => 'http://127.0.0.1:1',
                'cache.default' => 'array', 'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_10_20_000000_pro_grant.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
        Http::fake(function ($request) {
            $this->akCalls[] = [$request->method(), preg_replace('#^https://accounts\.test/api/v3#', '', $request->url()), $request->data()];
            if ($this->akDown)
                return Http::response('down', 500);
            if (str_contains($request->url(), '/core/users/?'))
                return Http::response(['results' => [['pk' => 42]]]);
            if (str_contains($request->url(), '/core/users/42/recovery/'))
                return Http::response(['link' => 'https://accounts.test/if/flow/databook-answer-link/?flow_token=abc']);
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
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode($routes));
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec'),
                                     'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function jordan(?string $role = null): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => 'jordan@example.org', 'display_name' => 'Jordan', 'created_at' => now()]);
        $db->table('identity')->insert(['person_id' => $id, 'issuer' => self::ISS, 'subject' => self::SUB, 'email' => 'jordan@example.org',
            'email_verified_at' => now(), 'last_seen_at' => now()]);
        if ($role)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'granted_at' => now()]);
        return $id;
    }

    private const LINK = ['project' => 'digital-services', 'number' => 1, 'email' => 'jordan@example.org', 'sign_in' => true, 'public' => true];

    public function test_the_get_mints_nothing_and_posts_itself(): void
    {
        $this->api(['/project-sites/_recommendations/answer-link' => self::LINK]);
        $this->get('/a/' . self::TOKEN)->assertOk()->assertSee('id="answerOpen"', false)
            ->assertSee(route('answer.link.go', ['token' => self::TOKEN]), false)
            ->assertDontSee('googletagmanager.com', false)->assertSee('<meta name="referrer" content="no-referrer">', false)  // review 2026-11-20 M1
            ;
        $this->assertSame([], $this->akCalls);
        $this->assertSame('', (string) file_get_contents($this->log), 'the api is not even asked');
    }

    public function test_the_post_signs_in_exactly_the_addresss_account_through_authentik_and_comes_back_to_the_question(): void
    {
        $this->jordan();
        $this->api(['/project-sites/_recommendations/answer-link' => self::LINK]);
        $this->post('/a/' . self::TOKEN)->assertRedirect('https://accounts.test/if/flow/databook-answer-link/?flow_token=abc')
            ->assertSessionHas('answer_link_return', '/sites/digital-services/questions/1');
        $this->assertSame(['POST', '/core/users/42/recovery/', ['token_duration' => 'minutes=5']], $this->akCalls[1]);
        $this->assertSame(['uuid' => self::SUB], $this->akCalls[0][2], 'the user by the identity it signed in with, never by email');
        $this->withSession(['answer_link_return' => '/sites/digital-services/questions/1'])->get('/a/continue')
            ->assertRedirect(route('identity.signin', ['return' => '/sites/digital-services/questions/1']));
        $this->withSession(['answer_link_return' => 'https://evil.example/'])->get('/a/continue')->assertRedirect(route('identity.signin'));
    }

    public function test_an_admin_an_unknown_address_and_an_authentik_failure_get_the_ordinary_sign_in(): void
    {
        $ordinary = route('identity.signin', ['return' => '/sites/digital-services/questions/1']);
        $this->api(['/project-sites/_recommendations/answer-link' => self::LINK]);
        $this->post('/a/' . self::TOKEN)->assertRedirect($ordinary);           // no account for the address
        $this->assertSame([], $this->akCalls);
        $this->jordan('admin');
        $this->post('/a/' . self::TOKEN)->assertRedirect($ordinary);           // an admin: their passkey
        $this->assertSame([], $this->akCalls, 'no link is ever minted for an admin');
        DB::connection('accounts')->table('grants')->delete();
        $this->akDown = true;
        $this->post('/a/' . self::TOKEN)->assertRedirect($ordinary);
    }

    public function test_an_expired_link_says_so_and_an_answered_one_only_opens_the_page(): void
    {
        $this->api(['/project-sites/_recommendations/answer-link' => ['__status' => 404, '__body' => ['detail' => 'expired']]]);
        $this->post('/a/' . self::TOKEN)->assertStatus(410)->assertSee('This link has expired');
        $this->jordan();
        $this->api(['/project-sites/_recommendations/answer-link' => array_merge(self::LINK, ['sign_in' => false])]);
        $this->post('/a/' . self::TOKEN)->assertRedirect('/sites/digital-services/questions/1');
        $this->assertSame([], $this->akCalls);
    }

    /**
     * §10.4: "Not you?" on the question signs out everywhere (as /sign-out) and then opens the
     * email's "Not the right person?" page at "Suggest someone instead", by the link's own key.
     */
    public function test_the_link_is_remembered_for_not_you_which_signs_out_and_opens_pass_it_on(): void
    {
        $this->jordan();
        $this->api(['/project-sites/_recommendations/answer-link' => self::LINK]);
        $this->post('/a/' . self::TOKEN)->assertSessionHas('answer_link', ['token' => self::TOKEN, 'email' => 'jordan@example.org',
            'question' => '/sites/digital-services/questions/1']);
        $this->flushSession();
        $this->withSession(['identity' => ['person_id' => 1, 'id_token' => 'idt'], 'answer_link' => ['token' => self::TOKEN,
                'email' => 'jordan@example.org', 'question' => '/sites/digital-services/questions/1']])
            ->post('/a/not-you')->assertRedirect(route('identity.signedout'))       // no end-session endpoint here
            ->assertSessionMissing('identity')->assertSessionMissing('answer_link')
            ->assertSessionHas('after_sign_out', route('recommend.link', ['token' => self::TOKEN]) . '#pass-on');
        $this->get('/signed-out')->assertRedirect(route('recommend.link', ['token' => self::TOKEN]) . '#pass-on');
        $this->get('/signed-out')->assertOk();                                   // once
        // only ever on to /r/ on this site
        $this->withSession(['after_sign_out' => 'https://evil.example/r/x'])->get('/signed-out')->assertOk();
    }

    public function test_with_identity_off_every_door_is_a_404(): void
    {
        // The smoke baseline's row for /a/continue (scripts/frontend-smoke-baseline.tsv) is this.
        config(['identity.enabled' => false]);
        $this->get('/a/continue')->assertNotFound();
        $this->get('/a/' . self::TOKEN)->assertNotFound();
        $this->post('/a/' . self::TOKEN)->assertNotFound();
    }
}
