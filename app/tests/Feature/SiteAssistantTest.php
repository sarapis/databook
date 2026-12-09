<?php

namespace Tests\Feature;

use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

/**
 * A project site's public assistant (owner, 2026-10-28): the corner chat on /sites/{project}
 * (project-site/_assistant, js/site-assistant.js, App\Http\Controllers\SiteAssistant). The api
 * holds every check (routers/ask.py public_ticket, test_ask_public.py); here: the box renders
 * only with both switches on, never on a private site, and the ticket proxy hands the api
 * a device id, the reader's address, the site and the Turnstile token, keeping the device id
 * in its cookie.
 */
class SiteAssistantTest extends TestCase
{
    use \Tests\Concerns\StartsStubApi;

    /** @var resource|null */
    private $server;
    private array $files = [];
    private string $log = '';

    protected function setUp(): void
    {
        parent::setUp();
        config(['cache.default' => 'array', 'ask.enabled' => true, 'ask.public' => true,
                'services.turnstile.site_key' => '0x4AAAAtest']);
        Cache::flush();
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

    private function calls(): array
    {
        return array_map(fn ($l) => json_decode($l, true), array_values(array_filter(explode("\n", (string) file_get_contents($this->log)))));
    }

    private function live(): array
    {
        return json_decode(file_get_contents(base_path('tests/stubs/project-site-live.json')), true);
    }

    public function test_the_box_renders_on_a_public_site_with_turnstile_for_a_signed_out_reader(): void
    {
        $this->api(['/project-sites/sample-site' => $this->live()]);
        $html = $this->get('/sites/sample-site')->assertOk()->getContent();
        $this->assertStringContainsString('id="psAsk"', $html);
        $this->assertStringContainsString('Ask about this site', $html);
        $this->assertStringContainsString('data-ticket-url="' . route('project-site.ask.ticket', ['project' => 'sample-site']) . '"', $html);
        $this->assertStringContainsString('data-turnstile="0x4AAAAtest"', $html);
        $this->assertStringContainsString('js/site-assistant.js', $html);
        // The conversation is remembered per site, in the reader's browser, and can be cleared.
        $this->assertStringContainsString('data-site="sample-site"', $html);
        $this->assertStringContainsString('id="psAskClear"', $html);
        // ...and says each answered question is also filed with Databook, never "this browser only"
        // (review 2026-11-14 L11, the owner's exact words)
        $this->assertStringContainsString('title="New conversation. This one is kept in this browser; each answered question is also filed privately with Databook."', $html);
        $this->assertStringNotContainsString('this browser only', $html);
    }

    public function test_on_a_phone_the_chat_keeps_the_question_box_above_the_keyboard(): void
    {
        // Owner, 2026-11-01 ("a little off" on a phone). Rendered by scripts/headless/verify_site_mobile.py.
        $css = file_get_contents(public_path('css/databook-components.css'));
        $phone = substr($css, strpos($css, '@media (max-width: 575.98px) {', strpos($css, '.ps-ask-fine')));
        $phone = substr($phone, 0, strpos($phone, "\n}\n"));
        $this->assertStringContainsString('height: var(--ps-ask-vh, 100dvh)', $phone, 'the open chat is as tall as the VISIBLE screen');
        $this->assertStringContainsString('.ps-ask-compose textarea { font-size: 16px; }', $phone, 'under 16px, iOS zooms the page on focus');
        $this->assertStringContainsString('env(safe-area-inset-bottom', $phone);
        $js = file_get_contents(public_path('js/site-assistant.js'));
        $this->assertStringContainsString("window.visualViewport.addEventListener('resize', fit)", $js);
        $this->assertStringContainsString('if (memory.open && !phone.matches)', $js, 'a phone does not reopen the full-screen chat over the next page');
    }

    public function test_no_box_with_either_switch_off_or_on_a_private_site(): void
    {
        $this->api(['/project-sites/sample-site' => $this->live()]);
        config(['ask.public' => false]);
        $this->assertStringNotContainsString('id="psAsk"', $this->get('/sites/sample-site')->getContent());
        config(['ask.public' => true, 'ask.enabled' => false]);
        $this->assertStringNotContainsString('id="psAsk"', $this->get('/sites/sample-site')->getContent());
        // A private site (or a preview) never shows it: its pages are members-only, and the api's
        // public ticket refuses a site a signed-out reader cannot see.
        $frame = file_get_contents(resource_path('views/project-site/_frame.blade.php'));
        $this->assertStringContainsString("@if(!\$preview && empty(\$f['private']) && \\App\\Http\\Controllers\\SiteAssistant::enabled())", $frame);
    }

    public function test_the_ticket_proxy_sends_device_ip_site_and_token_and_keeps_the_device(): void
    {
        $this->api(['/ask/public/ticket' => ['ticket' => str_repeat('t', 43), 'questions_left' => 4, 'daily_questions' => 5]]);
        $r = $this->postJson('/sites/sample-site/ask/ticket', ['turnstile' => 'tok'])->assertOk()
            ->assertJson(['ticket' => str_repeat('t', 43), 'questions_left' => 4])->assertCookie('db_ask_device');
        $this->assertSame('no-store, private', $r->headers->get('Cache-Control'));
        $body = $this->calls()[0]['body'];
        $this->assertSame('sample-site', $body['project']);
        $this->assertSame('tok', $body['turnstile']);
        $this->assertMatchesRegularExpression('/^[A-Za-z0-9_-]{32}$/', $body['device']);
        $this->assertNotEmpty($body['ip']);
        // The same device the next time: its cookie is read back.
        $device = $body['device'];
        $this->withCredentials()->withCookie('db_ask_device', $device)->postJson('/sites/sample-site/ask/ticket', [])->assertOk();
        $this->assertSame($device, $this->calls()[1]['body']['device']);
        $this->assertArrayNotHasKey('turnstile', $this->calls()[1]['body']);
    }

    public function test_the_apis_refusal_passes_through_with_its_reason_and_the_switch_is_a_404(): void
    {
        $this->api(['/ask/public/ticket' => ['__status' => 429, '__body' => ['code' => 'quota_exhausted', 'detail' => 'This device has asked its 5 questions for today.']]]);
        $this->postJson('/sites/sample-site/ask/ticket', [])->assertStatus(429)
            ->assertJson(['code' => 'quota_exhausted', 'detail' => 'This device has asked its 5 questions for today.']);
        config(['ask.public' => false]);
        $this->postJson('/sites/sample-site/ask/ticket', [])->assertStatus(404);
    }
}
