<?php

namespace Tests\Feature;

use App\Custom\ResendContacts;
use App\Http\Middleware\VerifyCsrfToken;
use App\Identity\Subscriptions;
use App\Mail\ProjectPostMail;
use App\Mail\UpdatesConfirmMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Mail;
use Illuminate\Support\Sleep;
use Tests\TestCase;

/**
 * Project updates (docs/PROJECT-UPDATES-PLAN.md): Keep me updated, its confirmation and stop
 * links, the person's Email settings, sign-in confirming a waiting signup, Resend's webhook,
 * and emailing a post once. The api is a stub; mail is faked; Resend is off unless a test
 * turns it on.
 */
class ProjectUpdatesTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const P = 'digital-services';
    private const API = '/project-sites/digital-services';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'apis.fapi_entry' => 'http://127.0.0.1:1', 'cache.default' => 'array',
                'services.resend.key' => '', 'services.turnstile.site_key' => 'site-key',
                'identity.signup_url' => 'https://accounts.example/signup',
                'database.connections.accounts' => self::accountsConnection()]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_16_000000_create_invitation.php',
                  '2026_10_16_100000_add_invitation_authentik.php', '2026_10_16_200000_add_invitation_project.php',
                  '2026_10_20_000000_pro_grant.php', '2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php',
                  '2026_11_02_000000_email_subscription.php', '2026_12_02_000000_email_send_status.php'] as $m)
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

    private function recorded(): array
    {
        return array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function live(array $updates = ['subscribe' => 'on', 'posts' => 'on', 'email' => 'on'], array $extraDocs = []): array
    {
        $live = json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
        if ($updates)
            $live['manifest']['project']['updates'] = $updates;
        foreach ($extraDocs as $d) {
            $live['manifest']['docs'][] = $d['doc'];
            $live['fragments'][$d['doc']['slug']] = $d['html'];
        }
        return $live;
    }

    private function person(string $email, array $grants = []): int
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => $email, 'display_name' => ucfirst(strtok($email, '@')), 'created_at' => now()]);
        foreach ($grants as [$role, $scope])
            $db->table('grants')->insert(['person_id' => $id, 'role' => $role, 'scope' => $scope, 'granted_at' => now()]);
        return $id;
    }

    private function as(int $id): self
    {
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-$id", 'access_expires_at' => time() + 3600]]);
    }

    private function rows(): array
    {
        return DB::connection('accounts')->table('email_subscription')->orderBy('list')->get()->all();
    }

    // ── signing up ────────────────────────────────────────────────────────────

    public function test_a_site_that_collects_no_subscribers_has_no_form(): void
    {
        $this->api([self::API => $this->live([])]);
        $this->get('/sites/' . self::P . '/keep-updated')->assertNotFound();
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/sites/' . self::P . '/keep-updated', ['email' => 'a@example.org'])->assertNotFound();
    }

    public function test_signed_out_a_signup_is_checked_by_turnstile_and_waits_for_its_click(): void
    {
        $this->api([self::API => $this->live(), '/turnstile/check' => ['ok' => true]]);
        $this->get('/sites/' . self::P . '/keep-updated')->assertOk()
            ->assertSee('data-action="project-updates"', false)
            ->assertSee('You\'ll also get Databook\'s occasional newsletter. You can stop either one at any time.', false);
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/sites/' . self::P . '/keep-updated',
                ['email' => ' Ana@Example.org ', 'cf-turnstile-response' => 'tok'])
            ->assertRedirect()->assertSessionHas('updates_ok', fn ($m) => str_contains($m, 'Check your email'));
        $check = collect($this->recorded())->firstWhere('uri', '/turnstile/check');
        $this->assertSame(['token' => 'tok', 'ip' => '127.0.0.1', 'action' => 'project-updates'], $check['body']);
        $rows = $this->rows();
        $this->assertSame([['databook', 'project:digital-services'], ['project:digital-services', 'project:digital-services']],
            array_map(fn ($r) => [$r->list, $r->source], $rows), 'D6: the Databook list too, with where they came from');
        $this->assertNull($rows[0]->subscribed_at);
        $this->assertNull($rows[1]->subscribed_at);
        Mail::assertSent(UpdatesConfirmMail::class, function ($m) {
            $env = $m->envelope();
            return $m->hasTo('ana@example.org') && $env->from->address === 'updates@databook.nyc'
                && $env->from->name === 'Digital Services via Databook';
        });
    }

    public function test_a_failed_or_missing_turnstile_writes_nothing_and_sends_nothing(): void
    {
        $this->api([self::API => $this->live(), '/turnstile/check' => ['ok' => false]]);
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/sites/' . self::P . '/keep-updated', ['email' => 'a@example.org', 'cf-turnstile-response' => 'x'])
            ->assertSessionHas('updates_error');
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/sites/' . self::P . '/keep-updated', ['email' => 'a@example.org'])
            ->assertSessionHas('updates_error');
        $this->assertSame([], $this->rows());
        Mail::assertNothingSent();
    }

    public function test_confirming_subscribes_both_lists_and_signs_a_new_reader_up_with_the_address_proved(): void
    {
        $token = app(Subscriptions::class)->request(self::P, 'new@example.org', 'project:' . self::P);
        $page = $this->get('/updates/confirm/' . $token)->assertOk()->assertSee('Confirm')
            ->assertHeader('Cache-Control', 'no-store, private');
        // Review 2026-11-23 S1: a key's page sends no Referer and loads no analytics.
        $page->assertSee('<meta name="referrer" content="no-referrer">', false);
        $this->assertStringNotContainsString('googletagmanager.com', $page->getContent());
        $this->assertNull($this->rows()[0]->subscribed_at, 'opening the link (a mail scanner) confirms nothing');
        $r = $this->withoutMiddleware(VerifyCsrfToken::class)->post('/updates/confirm/' . $token);
        $r->assertRedirect();
        $this->assertStringStartsWith('https://accounts.example/signup', $r->headers->get('Location'));
        foreach ($this->rows() as $row) {
            $this->assertNotNull($row->subscribed_at, $row->list);
            $this->assertNotNull($row->confirmed_at, $row->list);
        }
        $this->assertSame(1, DB::connection('accounts')->table('invitation')->where('email', 'new@example.org')->count(),
            'an invitation with no email sent, so sign-up takes the address as proved');
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/updates/confirm/' . $token)->assertNotFound();
    }

    public function test_someone_with_an_account_confirms_then_signs_in(): void
    {
        $this->person('has@example.org');
        $token = app(Subscriptions::class)->request(self::P, 'has@example.org', 'project:' . self::P);
        $this->withoutMiddleware(VerifyCsrfToken::class)->post('/updates/confirm/' . $token)
            ->assertRedirect(route('identity.signin', ['return' => '/sites/' . self::P]));
    }

    public function test_signed_in_one_click_subscribes_their_own_address_with_no_email(): void
    {
        $id = $this->person('me@example.org');
        $this->api([self::API => $this->live()]);
        $this->as($id)->withoutMiddleware(VerifyCsrfToken::class)->post('/sites/' . self::P . '/keep-updated')
            ->assertSessionHas('updates_ok');
        $this->assertSame(2, collect($this->rows())->whereNotNull('subscribed_at')->where('person_id', $id)->count());
        Mail::assertNothingSent();
        $this->as($id)->get('/sites/' . self::P . '/keep-updated')->assertOk()->assertSee('You get Digital Services&#039; updates by email.', false);
    }

    public function test_signing_in_confirms_a_waiting_signup_and_lands_on_its_project(): void
    {
        $subs = app(Subscriptions::class);
        $subs->request(self::P, 'late@example.org', 'project:' . self::P);
        $id = $this->person('late@example.org');
        $landing = $subs->onSignIn(DB::connection('accounts')->table('person')->find($id));
        $this->assertSame(route('project-site', ['project' => self::P]), $landing);
        $this->assertSame(2, collect($this->rows())->whereNotNull('subscribed_at')->where('person_id', $id)->count());
    }

    // ── stopping ──────────────────────────────────────────────────────────────

    public function test_a_stop_link_ends_only_its_own_list(): void
    {
        $id = $this->person('me@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'me@example.org'], self::P, 'project:' . self::P);
        $row = collect($this->rows())->firstWhere('list', 'project:' . self::P);
        $url = Subscriptions::stopUrl($row->id);
        $this->get($url)->assertOk()->assertSee('Stop Digital Services updates');
        $this->assertNull(collect($this->rows())->firstWhere('list', 'project:' . self::P)->unsubscribed_at);
        $this->post($url)->assertOk()->assertSee('Emails stopped');        // one-click: no session, no token
        $rows = collect($this->rows())->keyBy('list');
        $this->assertSame('link', $rows['project:' . self::P]->unsubscribe_via);
        $this->assertNull($rows['databook']->unsubscribed_at, 'the Databook list is untouched');
        $this->get('/updates/stop/' . $row->id . '/' . str_repeat('0', 32))->assertNotFound();
    }

    public function test_notifications_lists_each_list_with_its_source_and_switches_it(): void
    {
        $id = $this->person('me@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'me@example.org'], self::P, 'project:' . self::P);
        $this->api(['/notices/settings' => ['deliveries' => [], 'kinds' => [], 'projects' => [], 'reminders' => [], 'title_follows' => []]]);
        $this->as($id)->get('/my/notifications')->assertOk()
            ->assertSee('Databook Updates, the newsletter and project updates')
            ->assertSee('Databook&#039;s newsletter', false)->assertSee('Digital Services updates')
            ->assertSee('from Digital Services&#039; site', false)->assertSee('Stop every one of these');
        $this->as($id)->get('/my/account')->assertOk()->assertSee('/my/notifications#lists', false);
        $this->as($id)->withoutMiddleware(VerifyCsrfToken::class)
            ->post('/my/account/email', ['list' => 'databook', 'on' => '0'])->assertRedirect('/my/notifications#lists');
        $this->assertSame('settings', collect($this->rows())->firstWhere('list', 'databook')->unsubscribe_via);
        $this->as($id)->withoutMiddleware(VerifyCsrfToken::class)->post('/my/account/email', ['all' => 'off']);
        $this->assertSame(0, collect($this->rows())->whereNull('unsubscribed_at')->count());
    }

    // ── Resend ────────────────────────────────────────────────────────────────

    public function test_the_webhook_refuses_an_unsigned_call_and_a_bounce_ends_every_row(): void
    {
        config(['services.resend.webhook_secret' => 'whsec_' . base64_encode('0123456789abcdef0123456789abcdef')]);
        $id = $this->person('b@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'b@example.org'], self::P, 'project:' . self::P);
        $body = json_encode(['type' => 'email.bounced', 'data' => ['to' => ['b@example.org']]]);
        $this->call('POST', '/hooks/resend', [], [], [], ['CONTENT_TYPE' => 'application/json'], $body)->assertStatus(401);
        $this->assertSame(0, collect($this->rows())->whereNotNull('unsubscribed_at')->count());
        $this->api(['/project-sites/_recommendations/optout' => ['ok' => true]]);
        $this->signedHook($body)->assertOk()->assertJson(['ended' => 2]);
        $this->assertSame(['bounce', 'bounce'], collect($this->rows())->pluck('unsubscribe_via')->all());
        $this->assertSame(['email' => 'b@example.org', 'source' => 'bounce'],
                          collect($this->recorded())->firstWhere('uri', '/project-sites/_recommendations/optout')['body']);
    }

    /** Review 2026-11-22 C10: a bounce Resend marks transient (a full mailbox) stops nothing; a
     *  permanent one still ends every row and tells the api. */
    public function test_a_transient_bounce_stops_nothing_and_a_permanent_one_still_does(): void
    {
        config(['services.resend.webhook_secret' => 'whsec_' . base64_encode('0123456789abcdef0123456789abcdef')]);
        $id = $this->person('b@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'b@example.org'], self::P, 'project:' . self::P);
        $this->api(['/project-sites/_recommendations/optout' => ['ok' => true]]);
        $soft = json_encode(['type' => 'email.bounced', 'data' => ['to' => ['b@example.org'],
            'bounce' => ['type' => 'Transient', 'subType' => 'MailboxFull', 'message' => 'Mailbox full']]]);
        $this->signedHook($soft)->assertOk()->assertJson(['ended' => 0]);
        $this->assertSame(0, collect($this->rows())->whereNotNull('unsubscribed_at')->count());
        $this->assertNull(collect($this->recorded())->firstWhere('uri', '/project-sites/_recommendations/optout'),
                          'the api is not told to stop the address');
        $hard = json_encode(['type' => 'email.bounced', 'data' => ['to' => ['b@example.org'],
            'bounce' => ['type' => 'Permanent', 'subType' => 'General', 'message' => 'No such user']]]);
        $this->signedHook($hard)->assertOk()->assertJson(['ended' => 2]);
    }

    private function signedHook(string $body)
    {
        $ts = (string) time();
        $sig = base64_encode(hash_hmac('sha256', "msg_1.$ts.$body", '0123456789abcdef0123456789abcdef', true));
        return $this->call('POST', '/hooks/resend', [], [], [], ['CONTENT_TYPE' => 'application/json', 'HTTP_SVIX_ID' => 'msg_1',
            'HTTP_SVIX_TIMESTAMP' => $ts, 'HTTP_SVIX_SIGNATURE' => "v1,$sig"], $body);
    }

    /**
     * Review 2026-11-20 M3/M6: a 2xx tells Resend the event is done. A complaint the api could not
     * record (it also stops suggestions and notices there) is a 503, so Resend sends it again;
     * the rows ended here stay ended and the redelivery ends nothing twice.
     */
    public function test_a_complaint_the_api_did_not_record_is_a_503_and_its_redelivery_finishes_it(): void
    {
        config(['services.resend.webhook_secret' => 'whsec_' . base64_encode('0123456789abcdef0123456789abcdef')]);
        $id = $this->person('c@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'c@example.org'], self::P, 'project:' . self::P);
        $body = json_encode(['type' => 'email.complained', 'data' => ['to' => ['c@example.org']]]);
        $this->api(['/project-sites/_recommendations/optout' => ['__status' => 503, '__body' => ['detail' => 'restarting']]]);
        $this->signedHook($body)->assertStatus(503);
        $this->assertSame(['complaint', 'complaint'], collect($this->rows())->pluck('unsubscribe_via')->all());
        $this->api(['/project-sites/_recommendations/optout' => ['ok' => true]]);
        $this->signedHook($body)->assertOk()->assertJson(['ended' => 0]);
        $this->assertSame('complaint', collect($this->recorded())->firstWhere('uri', '/project-sites/_recommendations/optout')['body']['source']);
    }

    // ── a stop stays stopped (review 2026-11-20 M5) ───────────────────────────

    public function test_being_made_a_member_never_resubscribes_an_ended_row_or_a_bounced_address(): void
    {
        $id = $this->person('me@example.org');
        $subs = app(Subscriptions::class);
        $subs->subscribePerson(['id' => $id, 'email' => 'me@example.org'], self::P, 'project:' . self::P);
        $row = collect($this->rows())->firstWhere('list', 'project:' . self::P);
        $subs->stop($row->id, 'link');
        $subs->subscribePerson(['id' => $id, 'email' => 'me@example.org'], self::P, 'member');
        $rows = collect($this->rows())->keyBy('list');
        $this->assertNotNull($rows['project:' . self::P]->unsubscribed_at, 'their stop stands');
        $this->assertNull($rows['databook']->unsubscribed_at, 'the list they never left is untouched');

        $bounced = $this->person('gone@example.org');
        $subs->subscribePerson(['id' => $bounced, 'email' => 'gone@example.org'], null, 'footer');
        $subs->stopAddress('gone@example.org', 'bounce');
        $subs->subscribePerson(['id' => $bounced, 'email' => 'gone@example.org'], self::P, 'member');
        $theirs = collect($this->rows())->where('email', 'gone@example.org');
        $this->assertSame(['databook'], $theirs->pluck('list')->all(), 'no new list row for an address Resend bounced');
        $this->assertSame(1, $theirs->whereNotNull('unsubscribed_at')->count());

        // their OWN click, signed in, still subscribes them again
        $subs->subscribePerson(['id' => $id, 'email' => 'me@example.org'], self::P, 'project:' . self::P);
        $this->assertNull(collect($this->rows())->firstWhere('list', 'project:' . self::P)->unsubscribed_at);
    }

    public function test_a_form_never_asks_a_bounced_or_complained_address_and_a_sign_in_never_undoes_a_stop(): void
    {
        $subs = app(Subscriptions::class);
        foreach (['bounce' => 'b@example.org', 'complaint' => 'c@example.org'] as $via => $email) {
            $subs->subscribePerson(['id' => null, 'email' => $email], self::P, 'project:' . self::P);
            $subs->stopAddress($email, $via);
            $this->assertNull($subs->request(self::P, $email, 'project:' . self::P), "$via: no confirmation is sent");
            $this->assertSame(0, DB::connection('accounts')->table('email_subscription')->where('email', $email)
                ->whereNotNull('requested_at')->count());
        }

        // Someone types an address that unsubscribed: its owner's next sign-in does not re-subscribe it...
        $subs->subscribePerson(['id' => null, 'email' => 'me@example.org'], self::P, 'project:' . self::P);
        $subs->stopAddress('me@example.org', 'link');
        $token = $subs->request(self::P, 'me@example.org', 'project:' . self::P);
        $this->assertNotNull($token);
        $id = $this->person('me@example.org');
        $subs->onSignIn(DB::connection('accounts')->table('person')->find($id));
        $mine = collect($this->rows())->where('email', 'me@example.org');
        $this->assertSame(2, $mine->whereNotNull('unsubscribed_at')->count(), 'a sign-in is not the owner asking again');
        // ...the emailed link, clicked, does
        $this->assertNotNull($subs->confirm($token));
        $this->assertSame(0, collect($this->rows())->where('email', 'me@example.org')->whereNotNull('unsubscribed_at')->count());
    }

    public function test_resend_is_touched_only_with_a_key_and_never_unsubscribes_a_contact_account_wide(): void
    {
        $this->assertFalse(app(ResendContacts::class)->enabled());
        config(['services.resend.key' => 're_test', 'services.resend.segment' => 'seg_1']);
        Http::swap(new \Illuminate\Http\Client\Factory());      // setUp's refuse-everything fake answers first otherwise
        Http::fake(['api.resend.com/topics' => Http::response(['id' => 'top_1']), 'api.resend.com/*' => Http::response(['id' => 'c_1'])]);
        $id = $this->person('r@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'r@example.org'], null, 'footer');
        Http::assertSent(fn ($r) => $r->url() === 'https://api.resend.com/contacts' && $r['email'] === 'r@example.org'
            && $r['properties'] === ['databook_source' => 'footer'] && $r['segments'] === [['id' => 'seg_1']]);
        Http::assertSent(fn ($r) => str_ends_with($r->url(), '/contacts/r%40example.org/topics') && $r->data() === [['id' => 'top_1', 'subscription' => 'opt_in']]);
        Http::assertNotSent(fn ($r) => array_key_exists('unsubscribed', $r->data()));
        // Databook Updates carries its own source (owner, 2026-11-25: followers are marked `follower`).
        config(['services.resend.updates_key' => 're_updates', 'services.resend.updates_segment' => 'seg_u']);
        $f = $this->person('f@example.org');
        app(Subscriptions::class)->onFollowAccount((object) ['id' => $f, 'email' => 'f@example.org', 'disabled_at' => null]);
        Http::assertSent(fn ($r) => $r->url() === 'https://api.resend.com/contacts' && $r['email'] === 'f@example.org'
            && $r['properties'] === ['databook_updates_source' => 'follower'] && $r['segments'] === [['id' => 'seg_u']]);
    }

    // ── Resend's rate limit: a 429 waits and tries again, nothing else does ──

    private function resendFake($contacts): void
    {
        config(['services.resend.key' => 're_test', 'services.resend.segment' => 'seg_1']);
        Http::swap(new \Illuminate\Http\Client\Factory());
        Sleep::fake();
        Http::fake(['api.resend.com/topics' => Http::response(['id' => 'top_1']),
            'api.resend.com/contacts' => $contacts, 'api.resend.com/*' => Http::response(['id' => 'c_1'])]);
    }

    private function contactPosts(): int
    {
        return count(Http::recorded(fn ($r) => $r->url() === 'https://api.resend.com/contacts'));
    }

    public function test_a_429_from_resend_waits_its_retry_after_and_the_row_still_syncs(): void
    {
        $this->resendFake(Http::sequence()->push(['message' => 'slow down'], 429, ['Retry-After' => '2'])->push(['id' => 'c_1']));
        $id = $this->person('r@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'r@example.org'], null, 'footer');
        $this->assertSame(2, $this->contactPosts(), 'the 429 was tried again once');
        Sleep::assertSleptTimes(1);
        $row = DB::connection('accounts')->table('email_subscription')->where('email', 'r@example.org')->first();
        $this->assertNull($row->sync_error);
        $this->assertNotNull($row->synced_at);
    }

    public function test_a_429_that_never_clears_stops_after_the_last_try_and_marks_the_row(): void
    {
        $this->resendFake(Http::response(['message' => 'slow down'], 429));
        $id = $this->person('r@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'r@example.org'], null, 'footer');
        $this->assertSame(ResendContacts::TRIES, $this->contactPosts());
        $this->assertSame('resend contact 429', DB::connection('accounts')->table('email_subscription')->where('email', 'r@example.org')->value('sync_error'));
    }

    public function test_any_other_failure_is_not_tried_again(): void
    {
        $this->resendFake(Http::response(['message' => 'down'], 500));
        $id = $this->person('r@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'r@example.org'], null, 'footer');
        $this->assertSame(1, $this->contactPosts());
        Sleep::assertNeverSlept();
        $this->assertSame('resend contact 500', DB::connection('accounts')->table('email_subscription')->where('email', 'r@example.org')->value('sync_error'));
    }

    // ── review 2026-11-20 L7: a row is synced only when Resend has its topic and segment ──

    public function test_a_stop_is_not_marked_synced_when_the_lists_topic_could_not_be_made(): void
    {
        config(['services.resend.key' => 're_test', 'services.resend.segment' => 'seg_1']);
        Http::swap(new \Illuminate\Http\Client\Factory());
        Http::fake(['api.resend.com/topics' => Http::response(['message' => 'down'], 500),
            'api.resend.com/*' => Http::response(['id' => 'c_1'])]);
        $subs = app(Subscriptions::class);
        $id = $this->person('r@example.org');
        $subs->subscribePerson(['id' => $id, 'email' => 'r@example.org'], null, 'footer');
        $row = DB::connection('accounts')->table('email_subscription')->where('email', 'r@example.org')->first();
        $subs->stop($row->id, 'settings');
        $row = DB::connection('accounts')->table('email_subscription')->find($row->id);
        $this->assertNotNull($row->unsubscribed_at);
        $this->assertSame('resend topic unavailable', $row->sync_error, 'the reconcile tries it again');
        Http::assertNotSent(fn ($r) => str_ends_with($r->url(), '/topics') && $r->method() === 'PATCH');
    }

    public function test_a_failed_segment_add_for_an_existing_contact_is_the_rows_error(): void
    {
        config(['services.resend.key' => 're_test', 'services.resend.segment' => 'seg_1']);
        Http::swap(new \Illuminate\Http\Client\Factory());
        Http::fake(['api.resend.com/topics' => Http::response(['id' => 'top_1']),
            'api.resend.com/contacts' => Http::response(['message' => 'exists'], 409),
            'api.resend.com/contacts/*/segments/*' => Http::response(['message' => 'down'], 500),
            'api.resend.com/*' => Http::response(['id' => 'c_1'])]);
        $id = $this->person('r@example.org');
        app(Subscriptions::class)->subscribePerson(['id' => $id, 'email' => 'r@example.org'], null, 'footer');
        $row = DB::connection('accounts')->table('email_subscription')->where('email', 'r@example.org')->first();
        $this->assertSame('resend segment add 500', $row->sync_error);
        $this->assertNull($row->synced_at);
    }

    // ── review 2026-11-20 L9: sign-in never waits on Resend ──

    public function test_deferred_pushes_wait_until_the_response_has_gone(): void
    {
        config(['services.resend.key' => '', 'services.resend.updates_key' => 're_updates', 'services.resend.updates_segment' => 'seg_upd']);
        Http::swap(new \Illuminate\Http\Client\Factory());
        Http::fake(['api.resend.com/topics' => Http::response(['id' => 'top_upd']), 'api.resend.com/*' => Http::response(['id' => 'c_1'])]);
        $holder = $this->person('h@example.org');
        $this->signedUp($holder);
        $subs = app(Subscriptions::class);
        $subs->deferPushes();
        $subs->onAccount(DB::connection('accounts')->table('person')->find($holder));
        $this->assertTrue(DB::connection('accounts')->table('email_subscription')->where('email', 'h@example.org')->exists());
        Http::assertNothingSent();
        app()->terminate();
        Http::assertSent(fn ($r) => $r->url() === 'https://api.resend.com/contacts' && $r['email'] === 'h@example.org');
        $this->assertNotNull(DB::connection('accounts')->table('email_subscription')->where('email', 'h@example.org')->value('synced_at'));
    }

    public function test_the_wait_follows_retry_after_capped_and_falls_back_to_the_attempt(): void
    {
        $e = fn (array $h) => new \Illuminate\Http\Client\RequestException(new \Illuminate\Http\Client\Response(
            new \GuzzleHttp\Psr7\Response(429, $h)));
        $this->assertSame(2000, ResendContacts::waitMs(1, $e(['Retry-After' => '2'])));
        $this->assertSame(ResendContacts::MAX_WAIT * 1000, ResendContacts::waitMs(1, $e(['Retry-After' => '3600'])));
        $this->assertSame(3000, ResendContacts::waitMs(3, $e([])));
        $this->assertSame(1000, ResendContacts::waitMs(1, $e(['Retry-After' => 'Wed, 21 Oct 2026 07:28:00 GMT'])));
    }

    // ── Databook Updates: every account holder, a segment they can leave (owner, 2026-11-15) ──

    private function signedUp(int $personId): void
    {
        DB::connection('accounts')->table('identity')->insert(['person_id' => $personId, 'issuer' => 'https://accounts.test/',
            'subject' => 'sub-' . $personId, 'email' => 'x' . $personId . '@example.org', 'email_verified_at' => now()]);
    }

    public function test_an_account_holder_joins_databook_updates_once_and_a_reply_address_only_once_it_signs_in(): void
    {
        $subs = app(Subscriptions::class);
        $db = DB::connection('accounts');
        $holder = $this->person('h@example.org');
        $this->signedUp($holder);
        $subs->onAccount($db->table('person')->find($holder));
        $row = $db->table('email_subscription')->where('list', Subscriptions::UPDATES)->where('email', 'h@example.org')->first();
        $this->assertSame('account', $row->source);
        $this->assertNotNull($row->subscribed_at);
        $subs->stop((int) $row->id, 'settings');
        $subs->onAccount($db->table('person')->find($holder));          // signing in again never undoes a stop
        $this->assertSame(1, $db->table('email_subscription')->where('list', Subscriptions::UPDATES)->count());
        $this->assertNotNull($db->table('email_subscription')->where('id', $row->id)->value('unsubscribed_at'));
        // a person made for a reply address (People::forReplyAddress, E1) has no sign-in: not on it
        $reply = $db->table('person')->insertGetId(['email' => 'r@example.org', 'display_name' => '', 'created_at' => now()]);
        $subs->onAccount($db->table('person')->find($reply));
        $this->assertFalse($db->table('email_subscription')->where('email', 'r@example.org')->exists());
        $this->signedUp($reply);                                          // ...until they sign in
        $subs->onAccount($db->table('person')->find($reply));
        $this->assertTrue($db->table('email_subscription')->where('list', Subscriptions::UPDATES)->where('email', 'r@example.org')->exists());
        $this->assertSame('Databook Updates', \App\Http\Controllers\ProjectUpdates::labelFor(Subscriptions::UPDATES));
    }

    public function test_databook_updates_syncs_on_its_own_key_into_its_own_segment_and_leaving_takes_them_out(): void
    {
        config(['services.resend.key' => '', 'services.resend.updates_key' => 're_updates', 'services.resend.updates_segment' => 'seg_upd',
                'services.resend.segment' => 'seg_news']);
        Http::swap(new \Illuminate\Http\Client\Factory());
        Http::fake(['api.resend.com/topics' => Http::response(['id' => 'top_upd']), 'api.resend.com/*' => Http::response(['id' => 'c_1'])]);
        $subs = app(Subscriptions::class);
        $news = $this->person('n@example.org');
        $subs->subscribePerson(['id' => $news, 'email' => 'n@example.org'], null, 'footer');
        Http::assertNothingSent();                                       // the newsletter's sync stays off
        $holder = $this->person('h@example.org');
        $this->signedUp($holder);
        $subs->onAccount(DB::connection('accounts')->table('person')->find($holder));
        Http::assertSent(fn ($r) => $r->url() === 'https://api.resend.com/topics' && $r['name'] === 'Databook Updates'
            && $r->hasHeader('Authorization', 'Bearer re_updates'));
        Http::assertSent(fn ($r) => $r->url() === 'https://api.resend.com/contacts' && $r['email'] === 'h@example.org'
            && $r['segments'] === [['id' => 'seg_upd']]);
        $id = (int) DB::connection('accounts')->table('email_subscription')->where('list', Subscriptions::UPDATES)->value('id');
        $subs->stop($id, 'settings');
        Http::assertSent(fn ($r) => $r->method() === 'DELETE' && str_ends_with($r->url(), '/contacts/h%40example.org/segments/seg_upd'));
        Http::assertSent(fn ($r) => str_ends_with($r->url(), '/contacts/h%40example.org/topics') && $r->data() === [['id' => 'top_upd', 'subscription' => 'opt_out']]);
        Http::assertNotSent(fn ($r) => array_key_exists('unsubscribed', $r->data()));
        Http::assertNotSent(fn ($r) => str_contains($r->url(), 'n%40example.org') || ($r['email'] ?? null) === 'n@example.org');
    }

    public function test_the_nightly_job_puts_every_account_holder_on_once_and_takes_off_the_rest(): void
    {
        $db = DB::connection('accounts');
        $a = $this->person('a@example.org');
        $this->signedUp($a);
        $off = $this->person('off@example.org');
        $this->signedUp($off);
        app(Subscriptions::class)->onAccount($db->table('person')->find($off));
        $db->table('person')->where('id', $off)->update(['disabled_at' => now()]);
        $this->artisan('subscriptions:account-holders', ['--dry-run' => true])->assertSuccessful()
            ->expectsOutputToContain('1 account holder(s); 1 to join, 1 to take off.');
        $this->assertSame(1, $db->table('email_subscription')->count(), 'a dry run changes nothing');
        $this->artisan('subscriptions:account-holders')->assertSuccessful();
        $rows = $db->table('email_subscription')->where('list', Subscriptions::UPDATES)->orderBy('email')->get()->keyBy('email');
        $this->assertNull($rows['a@example.org']->unsubscribed_at);
        $this->assertSame('not_an_account', $rows['off@example.org']->unsubscribe_via);
        $this->artisan('subscriptions:account-holders')->expectsOutputToContain('0 to join, 0 to take off.');
    }

    // ── posts ─────────────────────────────────────────────────────────────────

    public function test_a_post_becomes_one_follow_event_once_and_no_post_email_is_sent(): void
    {
        // Phase 4 (docs/TASKS-PLAN.md §4): publishing a post with "send it" ticked hands the api ONE
        // follow event (title, public address); each follower's next daily email carries it. The
        // `email_send` row (status 'followed') is the once-only guard; ProjectPostMail is not sent.
        $admin = $this->person('pat@example.org', [['project-admin', 'project:' . self::P]]);
        $post = ['doc' => ['slug' => 'updates/2026-11-02-hello', 'title' => 'Hello', 'type' => 'update', 'date' => '2026-11-02',
                           'status' => 'published', 'partial' => false, 'headings' => []], 'html' => '<p>The first post.</p>'];
        $content = ['project' => self::P, 'config' => ['project' => ['name' => 'Digital Services', 'updates' => ['subscribe' => 'on', 'posts' => 'on', 'email' => 'on']]],
                    'pages' => [], 'questions' => [], 'documents' => [['slug' => 'updates/2026-11-02-hello', 'kind' => 'update', 'status' => 'draft', 'title' => 'Hello', 'body_md' => 'The first post.']]];
        $this->api([self::API => $this->live(extraDocs: [$post]), self::API . '/content' => $content,
                    self::API . '/content/documents' => ['ok' => true, 'item' => ['status' => 'published']],
                    '/restricted/follows/project-followers' => ['following' => 3, 'by_email' => 2, 'waiting' => 0, 'stopped' => 0], '/restricted/follows/project-post' => ['ok' => true]]);
        $form = ['doc' => 'updates/2026-11-02-hello', 'title' => 'Hello', 'body_md' => 'The first post.', 'intent' => 'publish', 'email_post' => '1'];
        $this->as($admin)->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/' . self::P . '/site/documents/save', $form)
            ->assertSessionHas('siteNotice', fn ($m) => str_contains($m, 'goes to 2 followers in the next daily email'));
        $sent = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] === 'POST' && $r['uri'] === '/restricted/follows/project-post'));
        $this->assertCount(1, $sent, 'one event');
        $this->assertSame(['project' => self::P, 'slug' => 'updates/2026-11-02-hello', 'title' => 'Hello'],
                          array_intersect_key($sent[0]['body'], array_flip(['project', 'slug', 'title'])));
        $this->assertStringEndsWith('/sites/' . self::P . '/updates/2026-11-02-hello', $sent[0]['body']['url'], 'the public address');
        $row = app(\App\Custom\ProjectPosts::class)->sent(self::P, 'updates/2026-11-02-hello');
        $this->assertSame(['followed', 2, true], [$row['status'], $row['recipients'], $row['followed']]);
        $this->assertSame([0, 0, 0], app(\App\Custom\ProjectPosts::class)->sendQueued(), 'nothing left for the old mailer');
        $this->as($admin)->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/' . self::P . '/site/documents/save', $form)
            ->assertSessionHas('siteError', fn ($m) => str_contains($m, 'already sent'));
        $this->assertCount(1, array_filter($this->recorded(), fn ($r) => $r['uri'] === '/restricted/follows/project-post'), 'never twice');
        Mail::assertNotSent(ProjectPostMail::class);
    }

    public function test_a_post_the_api_refuses_is_not_marked_sent_and_may_be_tried_again(): void
    {
        $admin = $this->person('pat@example.org', [['project-admin', 'project:' . self::P]]);
        $post = ['doc' => ['slug' => 'updates/2026-11-02-hello', 'title' => 'Hello', 'type' => 'update', 'date' => '2026-11-02',
                           'status' => 'published', 'partial' => false, 'headings' => []], 'html' => '<p>x</p>'];
        $content = ['project' => self::P, 'config' => ['project' => ['name' => 'Digital Services', 'updates' => ['subscribe' => 'on', 'posts' => 'on', 'email' => 'on']]],
                    'pages' => [], 'questions' => [], 'documents' => [['slug' => 'updates/2026-11-02-hello', 'kind' => 'update', 'status' => 'draft', 'title' => 'Hello', 'body_md' => 'x']]];
        $this->api([self::API => $this->live(extraDocs: [$post]), self::API . '/content' => $content,
                    self::API . '/content/documents' => ['ok' => true, 'item' => ['status' => 'published']],
                    '/restricted/follows/project-post' => ['__status' => 503, '__body' => ['ok' => false]]]);
        $this->as($admin)->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/' . self::P . '/site/documents/save',
            ['doc' => 'updates/2026-11-02-hello', 'title' => 'Hello', 'body_md' => 'x', 'intent' => 'publish', 'email_post' => '1'])
            ->assertSessionHas('siteError', fn ($m) => str_contains($m, 'could not be sent to followers just now'));
        $this->assertNull(app(\App\Custom\ProjectPosts::class)->sent(self::P, 'updates/2026-11-02-hello'), 'no row: it may be tried again');
    }

    public function test_a_queued_post_waits_out_an_unreadable_site_and_is_withdrawn_only_when_gone(): void
    {
        // Review 12-02: a failed fetch (timeout, 503, restart) withdrew the post for good (one row per
        // post), shown as "no longer public". Now it stays queued; only a post really gone is withdrawn.
        $admin = $this->person('pat@example.org', [['project-admin', 'project:' . self::P]]);
        app(Subscriptions::class)->subscribePerson(['id' => null, 'email' => 'a@example.org'], self::P, 'project:' . self::P);
        $post = ['doc' => ['slug' => 'updates/2026-12-02-q', 'title' => 'Q', 'type' => 'update', 'date' => '2026-12-02',
                           'status' => 'published', 'partial' => false, 'headings' => []], 'html' => '<p>Queued.</p>'];
        $content = ['project' => self::P, 'config' => ['project' => ['name' => 'Digital Services', 'updates' => ['subscribe' => 'on', 'posts' => 'on', 'email' => 'on']]],
                    'pages' => [], 'questions' => [], 'documents' => [['slug' => 'updates/2026-12-02-q', 'kind' => 'update', 'status' => 'draft', 'title' => 'Q', 'body_md' => 'x']]];
        $live = [self::API => $this->live(extraDocs: [$post]), self::API . '/content' => $content,
                 self::API . '/content/documents' => ['ok' => true, 'item' => ['status' => 'published']]];
        $this->api($live);
        // A post queued before Phase 4 (since then a post is a follow event) is still sent by the old run.
        DB::connection('accounts')->table('email_send')->insert(['list' => 'project:' . self::P, 'item' => 'updates/2026-12-02-q',
            'sent_by' => $admin, 'started_at' => now(), 'recipients' => 0, 'status' => 'queued']);
        $posts = app(\App\Custom\ProjectPosts::class);
        $this->api([]);                                             // the site cannot be read
        $this->assertSame([0, 0, 0], $posts->sendQueued());
        $this->assertSame('queued', $posts->sent(self::P, 'updates/2026-12-02-q')['status'], 'back in the queue, not withdrawn');
        Mail::assertNotSent(ProjectPostMail::class);
        $this->api($live);                                          // the next run
        $this->assertSame([1, 1, 0], $posts->sendQueued());
        $this->assertSame('sent', $posts->sent(self::P, 'updates/2026-12-02-q')['status']);
        // A post the readable site no longer has is withdrawn.
        \Illuminate\Support\Facades\DB::connection('accounts')->table('email_send')->insert(['list' => 'project:' . self::P,
            'item' => 'updates/gone', 'started_at' => now(), 'status' => 'queued']);
        $posts->sendQueued();
        $this->assertSame('withdrawn', $posts->sent(self::P, 'updates/gone')['status']);
        // The time said is New York's for the 13:20 UTC run: 8:20 am in winter, 9:20 am in daylight time.
        \Carbon\Carbon::setTestNow('2026-12-02 10:00:00');
        $this->assertSame('8:20 am', \App\Custom\ProjectPosts::dailyAt());
        \Carbon\Carbon::setTestNow('2026-07-02 10:00:00');
        $this->assertSame('9:20 am', \App\Custom\ProjectPosts::dailyAt());
        \Carbon\Carbon::setTestNow();
    }

    public function test_a_post_is_read_for_the_mail_as_the_public_and_an_inline_artifact_goes_as_a_link(): void
    {
        // Review 2026-11-22 S1 + S13: the subscriber list is open to anyone, so the post is
        // fetched with no person's token (the api then strips members-only asides), and an
        // artifact placed in it reaches the inbox as a link to its page, never as braces.
        $admin = $this->person('pat@example.org', [['project-admin', 'project:' . self::P]]);
        app(Subscriptions::class)->subscribePerson(['id' => null, 'email' => 'a@example.org'], self::P, 'project:' . self::P);
        $post = ['doc' => ['slug' => 'updates/2026-11-03-table', 'title' => 'Table', 'type' => 'update', 'date' => '2026-11-03',
                           'status' => 'published', 'partial' => false, 'headings' => []],
                 'html' => "<p>Our first table.</p>\n<p>{{artifact:sample-vendors}}</p>\n"];
        $live = $this->live(extraDocs: [$post]);
        $live['manifest']['project']['artifacts'][] = ['slug' => 'sample-vendors', 'title' => 'Sample vendors', 'status' => 'public',
                                                       'artifact' => ['sha256' => str_repeat('a', 64)]];
        $content = ['project' => self::P, 'config' => ['project' => ['name' => 'Digital Services', 'updates' => ['subscribe' => 'on', 'posts' => 'on', 'email' => 'on']]],
                    'pages' => [], 'questions' => [], 'documents' => [['slug' => 'updates/2026-11-03-table', 'kind' => 'update', 'status' => 'draft', 'title' => 'Table', 'body_md' => 'x']]];
        $this->api([self::API => $live, self::API . '/content' => $content, self::API . '/content/documents' => ['ok' => true, 'item' => ['status' => 'published']]]);
        // A post queued before Phase 4 still goes by the old mail, read as the public.
        DB::connection('accounts')->table('email_send')->insert(['list' => 'project:' . self::P, 'item' => 'updates/2026-11-03-table',
            'sent_by' => $admin, 'started_at' => now(), 'recipients' => 0, 'status' => 'queued']);
        app(\App\Custom\ProjectPosts::class)->sendQueued();
        $reads = array_values(array_filter($this->recorded(), fn ($r) => $r['method'] === 'GET' && strtok($r['uri'], '?') === self::API));
        $this->assertNotEmpty($reads, 'the post was read');
        foreach ($reads as $r)
            $this->assertNull($r['user'], 'the post is read as the public, never with the admin\'s token');
        Mail::assertSent(ProjectPostMail::class, fn ($m) => !str_contains($m->postHtml, '{{artifact')
            && str_contains($m->postHtml, '/sites/' . self::P . '/sample-vendors') && str_contains($m->postHtml, 'Sample vendors'));
    }

    public function test_an_invitation_accepted_on_first_sign_in_subscribes_only_where_the_site_collects(): void
    {
        // D3 for people invited before they had an account: the grant made on first sign-in
        // subscribes them to the project's updates, as adding them on the Members page does.
        foreach (['2026_10_02_100000_create_role_signin.php', '2026_10_03_000000_add_trusted_role.php',
                  '2026_10_08_000000_project_scoped_grants.php', '2026_11_06_000000_only_admins_sign_in_strongly.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        // 2026_10_08 just reset the scope rule, and `migrate` will not run a migration twice: the
        // access model's rules again, by hand.
        foreach (['2026_11_01_000000_project_admin_role.php', '2026_11_24_000000_access_model_roles.php'] as $m)
            (require base_path("database/migrations/$m"))->up();
        $this->api([self::API => $this->live(), '/project-sites/civil-service-reform' => $this->live([])]);
        $db = DB::connection('accounts');
        foreach (['digital-services', 'civil-service-reform'] as $n => $project)
            $db->table('invitation')->insert(['email' => 'inv@example.org', 'token_hash' => str_repeat((string) $n, 64),
                'role' => 'volunteer', 'scope' => 'project:' . $project, 'created_at' => now()]);
        $id = $this->person('inv@example.org');
        $granted = app(\App\Identity\Invitations::class)->applyOnSignIn($db->table('person')->find($id));
        $this->assertSame(['volunteer', 'volunteer'], $granted, 'both invitations granted');
        $lists = array_map(fn ($r) => $r->list, $this->rows());
        $this->assertSame(['databook', 'project:' . self::P], $lists, 'only the site that collects subscribers');
        foreach ($this->rows() as $row) {
            $this->assertSame($id, (int) $row->person_id);
            $this->assertNotNull($row->subscribed_at, 'their sign-in proved the address');
        }
    }

    public function test_a_project_subscription_is_carried_to_its_follow_one_way(): void
    {
        // Phase 4 (docs/TASKS-PLAN.md §4): the row stays the signup; each change reaches the follow store.
        $this->api(['/restricted/follows/project-grant' => ['ok' => true, 'made' => true],
                    '/restricted/follows/project-stop' => ['ok' => true, 'stopped' => 1]]);
        $subs = app(Subscriptions::class);
        $subs->subscribePerson(['id' => null, 'email' => 'a@example.org'], self::P, 'project:' . self::P);
        $grants = array_values(array_filter($this->recorded(), fn ($r) => $r['uri'] === '/restricted/follows/project-grant'));
        $this->assertCount(1, $grants, 'the project row only, never the newsletter row');
        $this->assertSame(['project' => self::P, 'email' => 'a@example.org', 'delivery' => 'digest'],
                          array_intersect_key($grants[0]['body'], array_flip(['project', 'email', 'delivery'])));
        $row = DB::connection('accounts')->table('email_subscription')->where('list', 'project:' . self::P)->first();
        $subs->stop((int) $row->id, 'link');
        $stops = array_values(array_filter($this->recorded(), fn ($r) => $r['uri'] === '/restricted/follows/project-stop'));
        $this->assertCount(1, $stops);
        $this->assertSame('a@example.org', $stops[0]['body']['email']);
    }

    public function test_a_failed_sync_never_breaks_the_signup_and_the_command_repairs_it(): void
    {
        $this->api(['/restricted/follows/project-grant' => ['__status' => 503, '__body' => []]]);
        $subs = app(Subscriptions::class);
        $subs->subscribePerson(['id' => null, 'email' => 'a@example.org'], self::P, 'project:' . self::P);
        $this->assertNotNull(DB::connection('accounts')->table('email_subscription')->where('list', 'project:' . self::P)->value('subscribed_at'),
            'the signup stands');
        $this->artisan('follows:project-subscriptions', ['--dry-run' => true])->assertSuccessful()
            ->expectsOutputToContain('1 live project subscription(s) in 1 project(s).');
        $this->artisan('follows:project-subscriptions')->assertFailed();
        $this->api(['/restricted/follows/project-grant' => ['ok' => true, 'made' => true],
                    '/restricted/follows/project-followers' => ['following' => 1, 'by_email' => 1, 'waiting' => 0, 'stopped' => 0]]);
        $this->artisan('follows:project-subscriptions')->assertSuccessful()
            ->expectsOutputToContain('1 follow(s) made, 0 failed')->expectsOutputToContain('followers after: 1 (1 by email)');
    }

    public function test_a_manager_cannot_email_a_post(): void
    {
        $mgr = $this->person('m@example.org', [['reviewer', 'project:' . self::P]]);
        $this->api([self::API . '/content/documents' => ['ok' => true, 'item' => ['status' => 'published']]]);
        $this->as($mgr)->withoutMiddleware(VerifyCsrfToken::class)->post('/my/projects/' . self::P . '/site/documents/save',
            ['doc' => 'updates/x', 'title' => 'X', 'body_md' => 'x', 'intent' => 'publish', 'email_post' => '1'])->assertForbidden();
        Mail::assertNothingSent();
    }
}
