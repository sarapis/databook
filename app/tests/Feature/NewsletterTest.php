<?php

namespace Tests\Feature;

use App\Mail\UpdatesConfirmMail;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Mail;
use Tests\TestCase;

/**
 * The footer newsletter (/api/newsletter_subscription, App\Custom\NewsletterAPI).
 * The address travels in a POST body: as a GET query string it was written to
 * every access log on the way (nginx, Cloudflare). Since docs/PROJECT-UPDATES-PLAN.md it
 * waits for its owner's click (D9) in App\Identity\Subscriptions; the old JSON file is
 * never written again. Since review 2026-11-14 L14 (owner) it needs a Cloudflare Turnstile
 * token, checked by the api (a stub here) BEFORE the caps are counted, failing closed.
 */
class NewsletterTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private string $file;
    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['services.airtable' => null, 'services.resend.key' => '', 'cache.default' => 'array',
                'apis.fapi_entry' => 'http://127.0.0.1:1', 'services.turnstile.site_key' => 'site-key',
                'database.connections.accounts' => self::accountsConnection()]);
        putenv('AIRTABLE_KEY=');
        DB::purge('accounts');
        foreach (['2026_10_01_000000_create_accounts_tables.php', '2026_11_02_000000_email_subscription.php'] as $m)
            Artisan::call('migrate', ['--database' => 'accounts', '--path' => "database/migrations/$m", '--force' => true]);
        Cache::flush();
        Mail::fake();
        $this->file = storage_path('app/newsletter_subscribers.json');
        @unlink($this->file);
    }

    protected function tearDown(): void
    {
        @unlink($this->file);
        if ($this->server) {
            proc_terminate($this->server);
            proc_close($this->server);
        }
        foreach ($this->files as $f)
            if (file_exists($f))
                unlink($f);
        parent::tearDown();
    }

    /** The api's answer to /turnstile/check. */
    private function turnstile(array $answer): void
    {
        $r = $this->files[] = tempnam(sys_get_temp_dir(), 'apiroutes');
        file_put_contents($r, json_encode(['/turnstile/check' => $answer]));
        $this->log = $this->files[] = tempnam(sys_get_temp_dir(), 'apirec');
        $port = $this->startStubApi(['API_RECORDER_LOG' => $this->log, 'API_RECORDER_ROUTES' => $r]);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
    }

    private function recorded(): array
    {
        return array_map(fn ($l) => json_decode($l, true),
            array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function rows(): int
    {
        return DB::connection('accounts')->table('email_subscription')->count();
    }

    public function test_a_get_with_the_address_in_the_query_is_refused_and_stores_nothing(): void
    {
        $status = $this->get('/api/newsletter_subscription?email=reader@example.org')->getStatusCode();
        $this->assertContains($status, [404, 405], "a GET was answered with $status");
        $this->assertFileDoesNotExist($this->file);
    }

    public function test_a_post_with_a_good_token_asks_its_owner_to_confirm_and_subscribes_nobody_yet(): void
    {
        $this->turnstile(['ok' => true]);
        $this->post('/api/newsletter_subscription', ['email' => 'Reader@Example.org', 'cf-turnstile-response' => 'tok'])
            ->assertOk()->assertSee('"success":true', false)->assertSee('Check your email', false);
        $check = collect($this->recorded())->firstWhere('uri', '/turnstile/check');
        $this->assertSame(['token' => 'tok', 'ip' => '127.0.0.1', 'action' => 'newsletter'], $check['body']);
        $row = DB::connection('accounts')->table('email_subscription')->first();
        $this->assertSame(['databook', 'reader@example.org', 'footer'], [$row->list, $row->email, $row->source]);
        $this->assertNull($row->subscribed_at, 'nothing is sent until the link is clicked');
        Mail::assertSent(UpdatesConfirmMail::class, fn ($m) => $m->hasTo('reader@example.org') && $m->project === null);
        $this->assertFileDoesNotExist($this->file);
    }

    public function test_no_token_or_a_failed_one_writes_nothing_sends_nothing_and_spends_no_cap(): void
    {
        $this->turnstile(['ok' => false]);
        // No token: refused before the api is even asked.
        $this->post('/api/newsletter_subscription', ['email' => 'a@example.org'])
            ->assertOk()->assertSee('"success":false', false)->assertSee('confirm you are a person', false);
        $this->assertSame([], $this->recorded());
        // A token the api does not accept.
        $this->post('/api/newsletter_subscription', ['email' => 'a@example.org', 'cf-turnstile-response' => 'bad'])
            ->assertOk()->assertSee('"success":false', false)->assertSee('confirm you are a person', false);
        $this->assertSame(0, $this->rows());
        Mail::assertNothingSent();
        // The site-wide cap is the backstop, counted only past Turnstile: a bot never empties it.
        $this->assertNull(Cache::get('subscriptions:limit:site:all'), 'a refused request spent the site cap');
    }

    public function test_without_the_api_secret_the_signup_says_it_is_unavailable(): void
    {
        $this->turnstile(['ok' => false, 'reason' => 'not_configured']);
        $this->post('/api/newsletter_subscription', ['email' => 'a@example.org', 'cf-turnstile-response' => 'tok'])
            ->assertOk()->assertSee('"success":false', false)->assertSee('not available right now', false);
        $this->assertSame(0, $this->rows());
    }

    public function test_an_unreachable_api_fails_closed(): void
    {
        // apis.fapi_entry points at a closed port (setUp): no answer is a no.
        $this->post('/api/newsletter_subscription', ['email' => 'a@example.org', 'cf-turnstile-response' => 'tok'])
            ->assertOk()->assertSee('"success":false', false);
        $this->assertSame(0, $this->rows());
    }

    public function test_an_address_in_the_query_of_a_post_is_ignored(): void
    {
        // Only the body counts, so no caller can keep putting it in the URL.
        $this->post('/api/newsletter_subscription?email=reader@example.org', ['cf-turnstile-response' => 'tok'])
            ->assertOk()->assertSee('"success":false', false);
        $this->assertSame(0, $this->rows());
    }

    public function test_the_footer_script_posts_with_the_turnstile_token(): void
    {
        $js = file_get_contents(public_path('js/script.js'));
        $start = strpos($js, 'function subscribe_newsletter');
        $body = substr($js, $start, strpos($js, "\n}", $start) - $start);
        $this->assertStringContainsString("\$.post('/api/newsletter_subscription'", $body);
        $this->assertStringNotContainsString('$.get', $body);
        $this->assertStringContainsString('#newsletter-status', $body);
        $this->assertStringContainsString("'cf-turnstile-response': token", $body);
        $this->assertStringContainsString('turnstile.reset', $body, 'a token is single-use');
    }

    public function test_both_footers_carry_the_turnstile_slot_when_a_site_key_is_set(): void
    {
        foreach (['components.db.site-footer', 'layout'] as $view)
            $this->assertStringContainsString("@include('sub.newsletter-turnstile')",
                file_get_contents(resource_path('views/' . str_replace('.', '/', $view) . '.blade.php')), $view);
        $html = view('sub.newsletter-turnstile')->render();
        $this->assertStringContainsString('id="newsletter-turnstile"', $html);
        $this->assertStringContainsString('data-sitekey="site-key"', $html);
        $this->assertStringContainsString('data-action="newsletter"', $html);
        config(['services.turnstile.site_key' => '']);
        $this->assertStringNotContainsString('newsletter-turnstile', view('sub.newsletter-turnstile')->render());
    }
}
