<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\DB;
use Tests\TestCase;

/**
 * "Share more information about this contract" (owner, 2026-10-21): the box on every
 * public contract page (signed out), what the app forwards to the api, and the admins'
 * view of a sender's address (/admin/reports/{id}/reply-to; the messages themselves are
 * triaged in the Workspace queue page-reports). The api holds Turnstile, the limits and
 * the table (api/tests/test_page_reports.py); these pin the app's half.
 */
class ContractShareTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    private const ISS = 'https://accounts.test/';
    private const PAGE = '/procurement/contract/5820807';
    private const EMAIL = 'tipster@example.org';

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config([
            'cache.default' => 'array',
            'identity.enabled' => true,
            'identity.issuer' => self::ISS,
            'services.turnstile.site_key' => '1x00000000000000000000AA',
            'database.connections.accounts' => self::accountsConnection(),
        ]);
        DB::purge('accounts');
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_01_000000_create_accounts_tables.php', '--force' => true]);
        Artisan::call('migrate', ['--database' => 'accounts', '--path' => 'database/migrations/2026_10_20_000000_pro_grant.php', '--force' => true]);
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

    private function tmp(string $prefix, ?string $content = null): string
    {
        $f = tempnam(sys_get_temp_dir(), $prefix);
        if ($content !== null)
            file_put_contents($f, $content);
        return $this->files[] = $f;
    }

    private function api(array $routes = []): void
    {
        $env = ['API_RECORDER_LOG' => $this->tmp('apirec'),
                'API_RECORDER_ROUTES' => $this->tmp('apiroutes', json_encode($routes + self::CONTRACT))];
        $port = $this->startStubApi($env);
        config(['apis.fapi_entry' => "http://127.0.0.1:$port"]);
        $this->log = $env['API_RECORDER_LOG'];
    }

    private function recorded(string $prefix): array
    {
        $lines = array_filter(explode("\n", (string) file_get_contents($this->log)));
        return array_values(array_filter(array_map(fn ($l) => json_decode($l, true), array_values($lines)),
            fn ($c) => str_starts_with($c['uri'], $prefix)));
    }

    private function as(string $name, array $roles): self
    {
        $db = DB::connection('accounts');
        $id = $db->table('person')->insertGetId(['email' => strtolower($name) . '@example.org',
            'display_name' => $name, 'created_at' => now()]);
        foreach ($roles as $r)
            $db->table('grants')->insert(['person_id' => $id, 'role' => $r, 'granted_at' => now()]
                + ($r === 'pro' ? ['expires_at' => now()->addYear(), 'source' => 'complimentary'] : []));   // prod's grants_pro_term
        return $this->withSession(['identity' => ['person_id' => $id, 'access_token' => "token-of-$name",
            'access_expires_at' => time() + 3600]]);
    }

    private const CONTRACT = [
        '/oce/contract/' => ['contract' => ['contract_id' => 'CT1-856-20238800377', 'ctr_id' => '5820807',
            'contract_title' => 'Network maintenance', 'vendor_name' => 'ACME NETWORKS INC',
            'agency' => 'OFFICE OF TECHNOLOGY AND INNOVATION', 'award_amount' => 1200000.0,
            'current_amount' => 1200000.0]],
        '/oce/digital-reform/review/' => [],
        '/oce/review-priority/' => ['available' => false],
    ];

    private const QUEUE = ['/restricted/page-reports' => [
        'status' => 'pending', 'verbs' => ['keep' => 'Useful — keep', 'not-useful' => 'Not useful', 'spam' => 'Spam'],
        'counts' => ['pending' => 1, 'kept' => 0, 'not-useful' => 0, 'spam' => 0],
        'messages' => [[
            'id' => 41, 'contract_ref' => '5820807', 'contract_id' => 'CT1-856-20238800377',
            'message' => "The vendor subcontracted the whole job to a second firm in 2024.\nSee the minutes.",
            'email' => self::EMAIL, 'submitted_at' => '2026-10-21T14:05:00+00:00', 'status' => 'pending',
            'decided_by' => null, 'decided_at' => null, 'decision_note' => '', 'same_network' => 2,
            'contract_title' => 'Network maintenance', 'vendor_name' => 'ACME NETWORKS INC',
            'agency' => 'OFFICE OF TECHNOLOGY AND INNOVATION']]]];

    // ── the box on the contract page ────────────────────────────────────────

    public function test_a_signed_out_reader_sees_the_box_in_the_left_column_with_turnstile_and_sign_in(): void
    {
        $this->api();
        $html = $this->get(self::PAGE)->assertOk()->getContent();
        $left = substr($html, strpos($html, 'db-share-col'), strpos($html, 'db-share-main') - strpos($html, 'db-share-col'));
        $card = substr($left, strpos($left, '<section id="share"'), strpos($left, '</section>') - strpos($left, '<section id="share"'));
        // Owner, 2026-10-22: the rail holds a small card; its button opens the form in a modal.
        $this->assertStringContainsString('Share more information about this contract', $card, 'in the LEFT column');
        $this->assertStringContainsString('data-bs-toggle="modal" data-bs-target="#shareModal"', $card);
        $this->assertStringNotContainsString('name="message"', $card, 'the form is in the modal, not the rail');
        $this->assertStringContainsString('to help collect and organize information about NYC government', $card);
        $this->assertStringContainsString('href="' . e(route('identity.signin', ['return' => self::PAGE])) . '"', $card,
            'the sign-in returns to this contract');
        // The modal (moved to <body> by its script on load) carries the form and the widget.
        $modal = substr($html, strpos($html, 'id="shareModal"'));
        $this->assertStringContainsString('action="' . route('procurement.contract.share', ['id' => '5820807']) . '"', $modal);
        $this->assertStringContainsString('name="message"', $modal);
        $this->assertStringContainsString('name="email" type="email"', $modal);
        $this->assertStringContainsString('name="_token"', $modal);
        $this->assertStringContainsString('data-sitekey="1x00000000000000000000AA" data-action="contract-share"', $modal);
        $this->assertStringContainsString('data-theme="light" data-size="flexible" data-appearance="interaction-only"', $modal);
        $this->assertStringContainsString('https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit', $modal);
        $tag = substr($modal, 0, strpos($modal, '>'));
        $this->assertStringNotContainsString('data-share-reopen', $tag, 'a plain visit does not pop the form open');
    }

    public function test_a_refused_send_reopens_the_modal_with_the_error_and_the_input(): void
    {
        $this->api(['/contract-messages/' => ['__status' => 429, '__body' => ['code' => 'rate_limited',
            'detail' => 'Several messages have come from this network recently. Please try again later.']]]);
        $this->post(self::PAGE . '/share', ['message' => 'The vendor subcontracted the whole job.', 'email' => self::EMAIL])
            ->assertRedirect();
        $html = $this->get(self::PAGE)->assertOk()->getContent();
        $modal = substr($html, strpos($html, 'id="shareModal"'));
        $this->assertStringContainsString('data-share-reopen', substr($modal, 0, strpos($modal, '>')), 'on the modal tag');
        $this->assertStringContainsString('Several messages have come from this network recently.', $modal, 'the error is in the modal');
        $this->assertStringContainsString('The vendor subcontracted the whole job.</textarea>', $modal, 'the message is kept');
        $card = substr($html, strpos($html, '<section id="share"'), strpos($html, '</section>', strpos($html, '<section id="share"')) - strpos($html, '<section id="share"'));
        $this->assertStringNotContainsString('Several messages have come', $card, 'shown once, in the modal');
    }

    public function test_with_no_site_key_the_form_is_not_offered_and_the_box_says_so(): void
    {
        config(['services.turnstile.site_key' => '']);
        $this->api();
        $this->get(self::PAGE)->assertOk()
            ->assertSee('Share more information about this contract')
            ->assertSee('Sending a message from this page is temporarily unavailable.')
            ->assertDontSee('name="message"', false)->assertDontSee('challenges.cloudflare.com', false);
    }

    public function test_a_signed_in_person_still_may_send_and_is_not_asked_to_sign_in(): void
    {
        $this->api();
        $this->as('Vee', ['volunteer'])->get(self::PAGE)->assertOk()
            ->assertSee('name="message"', false)
            ->assertDontSee(e(route('identity.signin', ['return' => self::PAGE])), false);
    }

    // ── the POST ──────────────────────────────────────────────────────────

    public function test_the_form_is_forwarded_with_the_token_and_the_address_and_lands_back_on_the_page(): void
    {
        $this->api(['/contract-messages/' => ['ok' => true]]);
        $this->post(self::PAGE . '/share', ['message' => 'The vendor subcontracted the whole job.',
            'email' => self::EMAIL, 'cf-turnstile-response' => 'XXXX.DUMMY.TOKEN.XXXX'])
            ->assertRedirect(route('procurement.contract', ['id' => '5820807']) . '#share')
            ->assertSessionHas('share_ok', 'Thank you. Your message was sent to the Databook team.');
        [$call] = $this->recorded('/contract-messages/');
        $this->assertSame('POST', $call['method']);
        $this->assertSame('/contract-messages/5820807', $call['uri']);
        $this->assertSame(['message' => 'The vendor subcontracted the whole job.', 'email' => self::EMAIL,
            'ip' => '127.0.0.1', 'turnstile' => 'XXXX.DUMMY.TOKEN.XXXX'], $call['body']);
        $this->assertNull($call['user'], 'a signed-out sender is anonymous');
    }

    public function test_the_apis_refusal_is_shown_and_the_form_kept(): void
    {
        $this->api(['/contract-messages/' => ['__status' => 429, '__body' => ['code' => 'rate_limited',
            'detail' => 'Several messages have come from this network recently. Please try again later.']]]);
        $this->post(self::PAGE . '/share', ['message' => 'The vendor subcontracted the whole job.', 'email' => self::EMAIL])
            ->assertRedirect()->assertSessionHas('share_error', 'Several messages have come from this network recently. Please try again later.')
            ->assertSessionHasInput('message', 'The vendor subcontracted the whole job.');
    }

    public function test_a_machine_failure_reads_as_unavailable_never_as_the_apis_words(): void
    {
        $this->api(['/contract-messages/' => ['__status' => 401, '__body' => ['detail' => 'authentication required: Bearer token or X-API-Key']]]);
        $this->post(self::PAGE . '/share', ['message' => 'The vendor subcontracted the whole job.', 'email' => self::EMAIL])
            ->assertSessionHas('share_error', 'This form is temporarily unavailable. Please try again later.');
    }

    public function test_an_empty_form_never_reaches_the_api(): void
    {
        $this->api();
        $this->post(self::PAGE . '/share', ['message' => '  ', 'email' => ''])
            ->assertSessionHas('share_error', 'Please write a message and give your email address.');
        $this->assertSame([], $this->recorded('/contract-messages/'));
    }

    public function test_the_email_is_never_on_the_contract_page(): void
    {
        $this->api(self::QUEUE);
        $this->get(self::PAGE)->assertOk()->assertDontSee(self::EMAIL)->assertDontSee('subcontracted the whole job');
        $this->assertSame([], $this->recorded('/restricted/'), 'the public page never asks the restricted api');
    }

    // ── the admins' view of a sender's address (the messages are triaged in page-reports) ──

    private const REPLY = '/admin/reports/41/reply-to';
    private const ADDRESS = ['/restricted/page-reports/41/reply-to' => [
        'id' => 41, 'page_path' => '/procurement/contract/5820807', 'email' => self::EMAIL,
        'submitted_at' => '2026-10-21T14:05:00+00:00']];

    public function test_signed_out_is_sent_to_sign_in_and_no_one_but_an_admin_gets_in(): void
    {
        $this->api(self::ADDRESS);
        $this->get(self::REPLY)->assertRedirect(route('identity.signin', ['return' => self::REPLY]));
        foreach (['volunteer', 'reviewer', 'trusted', 'pro'] as $r)
            $this->as("P$r", [$r])->get(self::REPLY)->assertForbidden();
        $this->assertSame([], $this->recorded('/restricted/'), 'a refused visitor costs the restricted api nothing');
    }

    public function test_an_admin_reads_the_address_as_themself_never_cached(): void
    {
        $this->api(self::ADDRESS);
        $this->as('Ada', ['admin'])->get(self::REPLY)->assertOk()
            ->assertHeader('Cache-Control', 'no-store, private')->assertHeader('X-Robots-Tag', 'noindex, nofollow')
            ->assertSee('Restricted. Do not share this page.')
            ->assertSee('href="mailto:' . self::EMAIL . '"', false)
            ->assertSee('href="' . route('review.item', ['queue' => 'page-reports', 'item' => 41]) . '"', false);
        $calls = $this->recorded('/restricted/');
        $this->assertSame(['/restricted/page-reports/41/reply-to'], array_column($calls, 'uri'));
        $this->assertSame(['token-of-Ada'], array_values(array_unique(array_column($calls, 'user'))),
            'the api sees the admin, not just the app');
    }

    public function test_the_old_queue_page_moves_to_the_workspace_queue(): void
    {
        $this->api();
        $this->as('Ada', ['admin'])->get('/admin/contract-messages')
            ->assertStatus(301)->assertRedirect(route('review.queue', ['queue' => 'page-reports']));
    }

    public function test_identity_off_is_refused_before_the_api(): void
    {
        $this->api(self::ADDRESS);
        config(['identity.enabled' => false]);
        $this->get(self::REPLY)->assertForbidden();
        $this->assertSame([], $this->recorded('/restricted/'));
    }
}
