<?php

namespace Tests\Feature;

use App\Custom\SiteReminders;
use App\Identity\Invitations;
use App\Mail\InvitationMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * "Still waiting for you" reminders (decision 48): `php artisan sites:remind`, which asks
 * the api who is due (a stub here) and emails them, and the signed stop link.
 */
class SiteRemindersTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'identity.enabled' => true,
            'identity.signup_url' => 'https://accounts.test/if/flow/databook-enrollment/',
            'identity.authentik_api_token' => '',
            'apis.fapi_entry' => 'http://127.0.0.1:1',
            'cache.default' => 'array',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_16_000000_create_invitation.php', '2026_10_16_100000_add_invitation_authentik.php',
                  '2026_10_16_200000_add_invitation_project.php', '2026_10_20_000000_pro_grant.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
        Mail::fake();
        Http::fake(fn () => Http::response('not faked', 500));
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

    private function recorded(string $uri): array
    {
        $all = array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
        return array_values(array_filter($all, fn ($e) => $e['uri'] === $uri));
    }

    private function due(string $email, bool $account): array
    {
        return ['project' => 'undata', 'site' => 'UN Data Commons', 'email' => $email, 'has_account' => $account,
                'as' => ['Platform team'], 'waiting' => 2, 'slugs' => ['a', 'b'],
                'questions' => [['number' => 1, 'slug' => 'a', 'text' => 'Is A right?', 'url' => 'https://databook.test/sites/undata/questions#q1'],
                                ['number' => 2, 'slug' => 'b', 'text' => 'Is B right?', 'url' => 'https://databook.test/sites/undata/questions#q2']]];
    }

    public function test_a_member_gets_a_sign_in_link_and_an_invitee_a_fresh_invitation_and_both_are_recorded(): void
    {
        // The invitee was invited to answer earlier (decision 46) and has not joined.
        app(Invitations::class)->inviteToAnswer(['una@un.test'], ['project' => 'undata', 'site' => 'UN Data Commons',
            'addressee' => 'Platform team', 'waiting' => 1, 'questions' => []], ['id' => null, 'name' => 'Ed', 'email' => 'ed@databook.test']);
        $oldHash = DB::connection('accounts')->table('invitation')->value('token_hash');
        Mail::fake();
        $this->api(['/project-sites/_reminders/sent' => ['recorded' => 2],
                    '/project-sites/_reminders' => ['reminders' => [$this->due('ben@un.test', true), $this->due('una@un.test', false)]]]);

        $this->artisan('sites:remind')->expectsOutput('2 due, 2 sent.')->assertExitCode(0);

        Mail::assertSent(InvitationMail::class, function (InvitationMail $m) {
            if (!$m->hasTo('ben@un.test'))
                return false;
            $this->assertTrue($m->signedUp);
            $this->assertSame('Still waiting for you on UN Data Commons: 2 questions', $m->envelope()->subject);
            $this->assertStringContainsString('/sign-in?return=', $m->link);
            $this->assertSame(SiteReminders::stopUrl('undata', 'ben@un.test'), $m->stopUrl);
            $this->assertSame('<' . $m->stopUrl . '>', $m->headers()->text['List-Unsubscribe']);
            $html = $m->render();
            $this->assertStringContainsString('2 questions on <strong>UN Data Commons</strong> are still waiting on Platform team', $html);
            $this->assertStringContainsString('Stop emails about UN Data Commons', $html);
            return true;
        });
        Mail::assertSent(InvitationMail::class, fn ($m) => $m->hasTo('una@un.test') && !$m->signedUp && str_contains($m->link, '/invite/'));
        $this->assertNotSame($oldHash, DB::connection('accounts')->table('invitation')->value('token_hash'), 'a fresh link');
        $sent = $this->recorded('/project-sites/_reminders/sent')[0]['body']['items'];
        $this->assertSame([['project' => 'undata', 'email' => 'ben@un.test', 'slugs' => ['a', 'b']],
                           ['project' => 'undata', 'email' => 'una@un.test', 'slugs' => ['a', 'b']]], $sent);
    }

    public function test_an_invitee_without_an_open_invitation_gets_nothing_and_it_is_not_recorded(): void
    {
        $this->api(['/project-sites/_reminders/sent' => ['recorded' => 0],
                    '/project-sites/_reminders' => ['reminders' => [$this->due('nobody@un.test', false)]]]);
        $this->artisan('sites:remind')->assertExitCode(1);
        Mail::assertNothingSent();
        $this->assertSame([], $this->recorded('/project-sites/_reminders/sent'));
    }

    public function test_a_dry_run_lists_and_sends_nothing(): void
    {
        $this->api(['/project-sites/_reminders' => ['reminders' => [$this->due('ben@un.test', true)]]]);
        $this->artisan('sites:remind', ['--dry-run' => true])
            ->expectsOutput('due: ben@un.test on undata, 2 waiting (account)')->assertExitCode(0);
        Mail::assertNothingSent();
        $this->assertSame([], $this->recorded('/project-sites/_reminders/sent'));
    }

    public function test_when_the_api_cannot_say_who_is_due_nothing_is_sent_and_it_fails(): void
    {
        $this->api(['/project-sites/_reminders' => ['__status' => 503, '__body' => ['detail' => 'down']]]);
        $this->artisan('sites:remind')->assertExitCode(1);
        Mail::assertNothingSent();
    }

    public function test_the_signed_link_stops_one_addresss_emails_about_one_project(): void
    {
        $this->api(['/project-sites/_reminders/stop' => ['ok' => true]]);
        $url = SiteReminders::stopUrl('undata', 'Ben@UN.test');
        $this->get($url)->assertOk()->assertSee('Stop these emails');
        // What a mail client's one-click unsubscribe sends: a POST to the same URL, no session.
        $this->app['env'] = 'local';                         // CSRF is skipped under 'testing'
        $this->post($url)->assertOk()->assertSee('Emails stopped');
        $this->assertSame(['project' => 'undata', 'email' => 'ben@un.test'], $this->recorded('/project-sites/_reminders/stop')[0]['body']);
    }

    public function test_a_tampered_link_stops_nothing(): void
    {
        $this->api(['/project-sites/_reminders/stop' => ['ok' => true]]);
        $sig = SiteReminders::signature('undata', 'ben@un.test');
        $this->get('/sites/undata/reminders/stop?e=eve@un.test&s=' . $sig)->assertForbidden();
        $this->post('/sites/other/reminders/stop?e=ben@un.test&s=' . $sig)->assertForbidden();
        $this->assertSame([], $this->recorded('/project-sites/_reminders/stop'));
    }
}
