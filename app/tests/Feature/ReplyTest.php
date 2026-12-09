<?php

namespace Tests\Feature;

use App\Identity\People;
use App\Mail\RecommendationMail;
use App\Mail\ReplyReceiptMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * Answering by replying to a suggestion email (docs/QUESTIONS-ANSWER-FLOW-PLAN.md §10; PR 5). The api
 * decides every check (routers/site_questions.py, modules/sitereplies); these pin the app's part:
 * nothing happens while the reply domain is off; a signed webhook's message is fetched from Resend
 * and handed to the api; a reply to post gets its person (the address's account, or one made with
 * no sign-in, E1, whose first sign-in names it) and its receipt with "Take it down"; a held one its
 * own receipt; a duplicate none; the managers' held replies post under the sender or decline; and
 * the suggestion email carries the reply address, printed and as Reply-To, only when receiving is on.
 */
class ReplyTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const SECRET = '0123456789abcdef0123456789abcdef';
    private const REPLY = 'q24.0123456789abcdef0123456789abcdef@reply.databook.nyc';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['identity.enabled' => true, 'identity.issuer' => 'https://accounts.test/', 'apis.fapi_entry' => 'http://127.0.0.1:1',
                'cache.default' => 'array', 'database.connections.accounts' => self::accountsConnection(),
                'services.resend.receiving_key' => 're_test', 'services.resend.reply_domain' => 'reply.databook.nyc',
                'services.resend.webhook_secret' => 'whsec_' . base64_encode(self::SECRET)]);
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_10_20_000000_pro_grant.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
        Mail::fake();
        Http::swap(new \Illuminate\Http\Client\Factory());      // TestCase's refuse-everything fake answers first otherwise
        Http::fake(['api.resend.com/emails/receiving/*' => Http::response([
            'id' => 'em_12345678', 'message_id' => '<m1@example.org>', 'from' => 'Jordan R <jordan@example.org>',
            'to' => ['Databook <' . self::REPLY . '>'], 'cc' => [], 'text' => "Two deployments.\n\nOn Mon wrote:\n> q",
            'html' => '', 'headers' => [['name' => 'Authentication-Results', 'value' => 'dmarc=pass header.from=example.org']]])]);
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

    private function recorded(): array
    {
        return array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function webhook(string $type = 'email.received')
    {
        $body = json_encode(['type' => $type, 'data' => ['email_id' => 'em_12345678', 'to' => [self::REPLY]]]);
        $ts = (string) time();
        $sig = base64_encode(hash_hmac('sha256', "msg_1.$ts.$body", self::SECRET, true));
        return $this->call('POST', '/hooks/resend', [], [], [], ['CONTENT_TYPE' => 'application/json', 'HTTP_SVIX_ID' => 'msg_1',
            'HTTP_SVIX_TIMESTAMP' => $ts, 'HTTP_SVIX_SIGNATURE' => "v1,$sig"], $body);
    }

    private const DECIDED_POST = ['action' => 'post', 'reason' => null, 'receipt' => 'posted', 'receipt_to' => 'jordan@example.org',
                                  'answer' => 'Two deployments.', 'recommendation_id' => 7, 'project' => 'digital-services', 'number' => 1,
                                  'site' => 'Digital Services'];

    public function test_a_reply_is_fetched_decided_posted_under_a_new_person_and_receipted(): void
    {
        $this->api(['/project-sites/_replies/received' => self::DECIDED_POST,
                    '/project-sites/_replies/post' => ['action' => 'posted', 'comment_id' => 501, 'takedown_token' => 'tdk_abcdefghijklmnopqrstuvwxyz',
                                                       'project' => 'digital-services', 'number' => 1, 'site' => 'Digital Services']]);
        $this->webhook()->assertOk();
        $received = collect($this->recorded())->firstWhere('uri', '/project-sites/_replies/received')['body'];
        $this->assertSame('<m1@example.org>', $received['message_id']);
        $this->assertSame(['Authentication-Results' => 'dmarc=pass header.from=example.org'], $received['headers'], 'headers as name => value');
        $person = DB::connection('accounts')->table('person')->where('email', 'jordan@example.org')->first();
        $this->assertNotNull($person, 'E1: a person for the address, no sign-in yet');
        $this->assertSame('', $person->display_name);
        $this->assertSame(0, DB::connection('accounts')->table('identity')->count());
        $post = collect($this->recorded())->firstWhere('uri', '/project-sites/_replies/post')['body'];
        $this->assertSame(['recommendation_id' => 7, 'person_id' => (int) $person->id, 'answer' => 'Two deployments.',
                           'message_id' => '<m1@example.org>'], $post);
        Mail::assertSent(ReplyReceiptMail::class, function (ReplyReceiptMail $m) {
            $this->assertTrue($m->hasTo('jordan@example.org'));
            $this->assertSame('Your answer to Q1 is up', $m->envelope()->subject);
            $this->assertSame(self::REPLY, $m->envelope()->replyTo[0]->address, 'replying again adds to the answer');
            $text = $m->render();
            $this->assertStringContainsString('Two deployments.', $text);
            $this->assertStringContainsString('/reply/takedown/tdk_abcdefghijklmnopqrstuvwxyz', $text);
            $this->assertStringContainsString('Whether it shows your name or "a Databook User" is set on your account (sign in with this email address)', $text);
            return true;
        });
        // their first sign-in with that address IS this person, and names them
        $signed = app(People::class)->signIn('https://accounts.test/', (object) ['sub' => 'u-1', 'email' => 'jordan@example.org',
                                                                             'email_verified' => true, 'name' => 'Jordan R']);
        $this->assertSame((int) $person->id, (int) $signed->id);
        $this->assertSame('Jordan R', $signed->display_name);
    }

    public function test_a_held_reply_gets_its_receipt_and_a_duplicate_none(): void
    {
        $this->api(['/project-sites/_replies/received' => ['action' => 'hold', 'reason' => 'dmarc', 'receipt' => 'held',
                    'receipt_to' => 'jordan@example.org', 'answer' => 'x', 'recommendation_id' => 7, 'project' => 'digital-services',
                    'number' => 1, 'site' => 'Digital Services']]);
        $this->webhook()->assertOk();
        Mail::assertSent(ReplyReceiptMail::class, fn ($m) => $m->kind === 'held' && $m->hasTo('jordan@example.org') && $m->envelope()->replyTo === []);
        $this->assertNull(collect($this->recorded())->firstWhere('uri', '/project-sites/_replies/post'));
        $this->assertSame(0, DB::connection('accounts')->table('person')->count(), 'no person for a held reply');

        Mail::fake();
        $this->api(['/project-sites/_replies/received' => self::DECIDED_POST, '/project-sites/_replies/post' => ['action' => 'duplicate']]);
        $this->webhook()->assertOk();
        Mail::assertNothingSent();
    }

    /**
     * Review 2026-11-20 M3: a reply the api could not decide or post (it restarts at 04:00 UTC and at
     * every deploy) is a 503, so Resend delivers it again, and no receipt goes out until it is done.
     */
    public function test_a_reply_the_api_could_not_take_is_a_503_and_its_redelivery_posts_it(): void
    {
        $this->api(['/project-sites/_replies/received' => ['__status' => 503, '__body' => ['detail' => 'warming']]]);
        $this->webhook()->assertStatus(503);
        Mail::assertNothingSent();

        $this->api(['/project-sites/_replies/received' => self::DECIDED_POST,
                    '/project-sites/_replies/post' => ['__status' => 500, '__body' => ['detail' => 'x']]]);
        $this->webhook()->assertStatus(503);
        Mail::assertNothingSent();

        $this->api(['/project-sites/_replies/received' => self::DECIDED_POST,
                    '/project-sites/_replies/post' => ['action' => 'posted', 'comment_id' => 501, 'takedown_token' => 'tdk_abcdefghijklmnopqrstuvwxyz',
                                                       'project' => 'digital-services', 'number' => 1, 'site' => 'Digital Services']]);
        $this->webhook()->assertOk();
        Mail::assertSent(ReplyReceiptMail::class, 1);
    }

    /**
     * Review 2026-11-22 C9: a reply whose address belongs to a disabled account cannot get a person,
     * and a retry finds the same. It is held for the managers (reason no_person) and acknowledged; it
     * is retried only while the hold itself fails.
     */
    public function test_a_reply_no_person_can_be_found_for_is_held_not_retried_until_lost(): void
    {
        DB::connection('accounts')->table('person')->insert(['email' => 'jordan@example.org', 'display_name' => 'Jordan R',
                                                              'created_at' => now(), 'disabled_at' => now()]);
        $this->api(['/project-sites/_replies/received' => self::DECIDED_POST,
                    '/project-sites/_replies/hold' => ['__status' => 503, '__body' => ['detail' => 'warming']]]);
        $this->webhook()->assertStatus(503);

        $this->api(['/project-sites/_replies/received' => self::DECIDED_POST,
                    '/project-sites/_replies/hold' => ['action' => 'hold', 'reason' => 'no_person']]);
        $this->webhook()->assertOk();
        $this->assertSame(['recommendation_id' => 7, 'answer' => 'Two deployments.', 'message_id' => '<m1@example.org>'],
                          collect($this->recorded())->firstWhere('uri', '/project-sites/_replies/hold')['body']);
        $this->assertNull(collect($this->recorded())->firstWhere('uri', '/project-sites/_replies/post'), 'never posted under nobody');
        Mail::assertNothingSent();
    }

    public function test_a_repeated_header_reaches_the_api_in_order_never_last_one_wins(): void
    {
        // review 2026-11-20 M2: the receiving server's Authentication-Results is the FIRST; a sender
        // can add its own below it, so keeping the last let a planted dmarc=pass through.
        Http::swap(new \Illuminate\Http\Client\Factory());
        Http::fake(['api.resend.com/emails/receiving/*' => Http::response([
            'id' => 'em_12345678', 'message_id' => '<m1@example.org>', 'from' => 'Jordan R <jordan@example.org>',
            'to' => ['Databook <' . self::REPLY . '>'], 'cc' => [], 'text' => 'x', 'html' => '',
            'headers' => [['name' => 'Authentication-Results', 'value' => 'mx.resend.com; dmarc=fail header.from=example.org'],
                          ['name' => 'Subject', 'value' => 'Re: q'],
                          ['name' => 'Authentication-Results', 'value' => 'evil; dmarc=pass header.from=example.org']]])]);
        $this->api(['/project-sites/_replies/received' => ['action' => 'hold', 'reason' => 'dmarc', 'receipt' => null,
                    'receipt_to' => null, 'answer' => 'x', 'recommendation_id' => 7, 'project' => 'digital-services',
                    'number' => 1, 'site' => 'Digital Services']]);
        $this->webhook()->assertOk();
        $received = collect($this->recorded())->firstWhere('uri', '/project-sites/_replies/received')['body'];
        $this->assertSame(['mx.resend.com; dmarc=fail header.from=example.org', 'evil; dmarc=pass header.from=example.org'],
            $received['headers']['Authentication-Results']);
        $this->assertSame('Re: q', $received['headers']['Subject']);
    }

    public function test_while_the_reply_domain_is_off_nothing_is_fetched_or_decided(): void
    {
        config(['services.resend.reply_domain' => '']);
        $this->api([]);
        $this->webhook()->assertOk();
        Http::assertNothingSent();
        $this->assertSame([], $this->recorded());
    }

    /**
     * The reply handler reads its OWN key: RESEND_API_KEY alone (the contact sync's) fetches nothing,
     * and the receiving key alone never turns the contact sync on (ResendContacts::enabled).
     */
    public function test_replies_use_their_own_key_never_the_contact_syncs(): void
    {
        config(['services.resend.receiving_key' => '', 'services.resend.key' => 're_contacts']);
        $this->api([]);
        // Not fetched, so a 503: Resend sends it again once the key is set (review 2026-11-20 M3).
        $this->webhook()->assertStatus(503);
        Http::assertNothingSent();
        config(['services.resend.receiving_key' => 're_test', 'services.resend.key' => '']);
        $this->assertFalse(app(\App\Custom\ResendContacts::class)->enabled());
    }

    public function test_take_it_down_asks_on_get_and_hides_on_post(): void
    {
        $this->api(['/project-sites/_replies/takedown' => ['ok' => true, 'project' => 'digital-services']]);
        $this->get('/reply/takedown/tdk_abcdefghijklmnopqrstuvwxyz')->assertOk()->assertSee('Take your answer down?')
            ->assertDontSee('googletagmanager.com', false)->assertSee('<meta name="referrer" content="no-referrer">', false)  // review 2026-11-20 M1
            ;
        $this->assertSame([], $this->recorded(), 'a GET records nothing');
        $this->post('/reply/takedown/tdk_abcdefghijklmnopqrstuvwxyz')->assertOk()->assertSee('Your answer is down');
        $this->assertSame(['token' => 'tdk_abcdefghijklmnopqrstuvwxyz'], $this->recorded()[0]['body']);
        $this->api(['/project-sites/_replies/takedown' => ['__status' => 404, '__body' => ['detail' => 'down']]]);
        $this->post('/reply/takedown/tdk_abcdefghijklmnopqrstuvwxyz')->assertStatus(410);
    }

    public function test_the_suggestion_email_offers_replying_only_when_receiving_is_on(): void
    {
        $item = ['id' => 7, 'project' => 'p', 'token' => 't', 'name' => null, 'note' => null, 'by' => 'Sam', 'passed_on' => false,
                 'link' => 'https://x/a/1', 'signed_up' => true, 'not_me_url' => 'https://x/r/1', 'reply_address' => self::REPLY,
                 'question' => ['number' => 24, 'html' => '<p>Q?</p>', 'for' => [], 'resolution' => null, 'site' => 'Civil Service Reform',
                                'moves' => [], 'affects' => [], 'answers' => 0]];
        $m = new RecommendationMail([$item], 'https://x/stop');
        $this->assertSame(self::REPLY, $m->envelope()->replyTo[0]->address);
        $this->assertStringContainsString('Or simply reply to this email.', $m->render());
        $this->assertStringContainsString('Your reply is posted publicly on the question\'s page as your answer. Whether it shows your name is up to you', $m->render(), 'says it is public before they reply');
        $this->assertStringContainsString('Your reply goes to ' . self::REPLY, $m->render(), 'printed, so a forward carries it');
        $off = new RecommendationMail([array_merge($item, ['reply_address' => null])], 'https://x/stop');
        $this->assertSame([], $off->envelope()->replyTo);
        $this->assertStringNotContainsString('Or simply reply', $off->render());
    }
}
